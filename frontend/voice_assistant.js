/* ==========================================================================
   OmniSpace 3-Tier Alexa-Like Voice Assistant
   Supports:
     - Tier 1 (SAAS): Browser Web Speech API + Optional Gemini Multimodal Audio STT
     - Tier 2 (BYOC): Private VPC STT/TTS endpoints + Browser fallback
     - Tier 3 (ON_PREM): 100% Air-Gapped Local Whisper + Piper TTS + Offline Browser fallback
   Works on both Main Dashboard (index.html) and Room Kiosk (kiosk.html).
   ========================================================================== */
(function () {
  "use strict";

  const SpeechRecognitionCtor =
    window.SpeechRecognition || window.webkitSpeechRecognition || null;
  const SpeechGrammarListCtor =
    window.SpeechGrammarList || window.webkitSpeechGrammarList || null;

  const state = {
    config: null,
    tierAdapter: null,
    auditEvents: [],
    knownRoomCodes: [],
    mode: "idle", // idle | wake | listening | processing | speaking | error
    wakeWordActive: false,
    wakeFollowUpUntil: 0,
    recognition: null,
    mediaRecorder: null,
    recordedChunks: [],
    recordingStream: null,
    isRecordingAudio: false,
    activeAudio: null,
    muted: false,
    isKiosk: window.location.pathname.startsWith("/kiosk/"),
    kioskTenantId: null,
    kioskSpaceId: null,
    hudTimer: null,
    restartTimer: null,
    interimCommitTimer: null,
    followUpTimer: null,
    isPushToTalkActive: false,
    recognitionGen: 0,
    lastCommittedKey: "",
    lastCommittedSpaceId: null,
    lastCommittedAt: 0,
    lastCancelledKey: "",
    lastCancelledSpaceId: null,
    lastCancelledAt: 0,
    recentMutatingInterims: [],
    suppressedReplayKeys: new Map(),
    pendingMutationTimer: null,
    pendingMutation: null,
    answerExpected: false,
  };

  if (state.isKiosk) {
    const parts = window.location.pathname.split("/").filter(Boolean);
    // /kiosk/{tenant_id}/{space_id}
    if (parts.length >= 3) {
      state.kioskTenantId = decodeURIComponent(parts[1]);
      state.kioskSpaceId = decodeURIComponent(parts[2]);
    }
  }

  function getContext() {
    if (state.isKiosk) {
      return {
        tenantId: state.kioskTenantId || "",
        role: "STANDARD_USER",
        spaceId: state.kioskSpaceId || null,
        source: "VOICE_KIOSK",
      };
    }
    if (typeof window.getOmniSpaceContext === "function") {
      const ctx = window.getOmniSpaceContext();
      return {
        tenantId: ctx.tenantId || "",
        role: ctx.role || "",
        spaceId: ctx.spaceId || null,
        source: "VOICE_WEB",
      };
    }
    const tenantEl = document.getElementById("tenantSelect");
    const roleEl = document.getElementById("roleSelect");
    return {
      tenantId: (tenantEl && tenantEl.value) || "",
      role: (roleEl && roleEl.value) || "",
      spaceId: null,
      source: "VOICE_WEB",
    };
  }

  function getAuthHeaders() {
    const headers = { "Content-Type": "application/json" };
    try {
      const tok =
        localStorage.getItem("omnispace_jwt") ||
        localStorage.getItem("omnispace_token") ||
        sessionStorage.getItem("omnispace_jwt");
      if (tok) headers["Authorization"] = `Bearer ${tok}`;
    } catch (_) {}
    return headers;
  }

  async function apiRequest(url, options = {}) {
    const res = await fetch(url, {
      ...options,
      headers: { ...getAuthHeaders(), ...(options.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = data.detail || data.message || `HTTP ${res.status}`;
      throw new Error(msg);
    }
    return data;
  }

  // ---- Alexa-Style Web Audio Chimes ----
  let audioCtx = null;
  function playChime(type) {
    if (state.config && state.config.chimes_enabled === false) return;
    if (state.muted) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      if (!audioCtx) audioCtx = new AudioCtx();
      if (audioCtx.state === "suspended") audioCtx.resume();

      const now = audioCtx.currentTime;
      const playTone = (freq, startOffset, duration, gainVal = 0.08) => {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + startOffset);
        gain.gain.setValueAtTime(0.001, now + startOffset);
        gain.gain.exponentialRampToValueAtTime(gainVal, now + startOffset + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + startOffset + duration);
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start(now + startOffset);
        osc.stop(now + startOffset + duration + 0.02);
      };

      if (type === "wake") {
        // Ascending two-tone Alexa-like chime
        playTone(587.33, 0.0, 0.14, 0.09); // D5
        playTone(880.0, 0.09, 0.2, 0.09);  // A5
      } else if (type === "done") {
        // Soft descending confirmation chime
        playTone(783.99, 0.0, 0.12, 0.07); // G5
        playTone(523.25, 0.08, 0.16, 0.06); // C5
      } else if (type === "error") {
        playTone(311.13, 0.0, 0.18, 0.08);
        playTone(233.08, 0.14, 0.22, 0.08);
      }
    } catch (_) {}
  }

  // ---- Client-Side Zero-PII Scrubber (mirrors backend scrub_transcript_pii) ----
  function scrubPiiClient(text) {
    let s = String(text || "");
    s = s.replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "[REDACTED_EMAIL]");
    s = s.replace(/\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b/g, "[REDACTED_CARD]");
    s = s.replace(/\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b/g, "[REDACTED_AADHAAR]");
    s = s.replace(/(?:\+91[\s.-]?)?\b[6-9]\d{4}[\s.-]?\d{5}\b/g, "[REDACTED_PHONE]");
    s = s.replace(/\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b/g, "[REDACTED_PHONE]");
    s = s.replace(/\b[A-Za-z]{5}\d{4}[A-Za-z]\b/g, "[REDACTED_PAN]");
    return s;
  }

  // ---- UI State & HUD Rendering ----
  function setMode(mode, statusText, transcriptText, responseText) {
    state.mode = mode;

    // Topbar button & status
    const topBtn = document.getElementById("voiceTopbarBtn");
    const topStatus = document.getElementById("voiceTopbarStatus");
    const wakeBtn = document.getElementById("voiceWakeToggleBtn");
    const hud = document.getElementById("voiceHudOverlay");
    const hudOrb = document.getElementById("voiceHudOrb");
    const hudState = document.getElementById("voiceHudState");
    const hudTranscript = document.getElementById("voiceHudTranscript");
    const hudResponse = document.getElementById("voiceHudResponse");
    const kioskOrb = document.getElementById("kioskVoiceOrb");
    const kioskStatus = document.getElementById("kioskVoiceStatus");

    const modeLabels = {
      idle: "Voice Ready",
      wake: `Listening for "${(state.config && state.config.wake_word) || "Hey OmniSpace"}"`,
      listening: "Listening...",
      processing: "Thinking...",
      speaking: "Speaking...",
      error: "Voice Notice",
    };

    const label = statusText || modeLabels[mode] || "Voice Ready";

    if (topBtn) {
      topBtn.dataset.voiceState = mode;
      topBtn.className = `voice-topbar-btn voice-state-${mode}`;
    }
    if (topStatus) {
      topStatus.textContent = label;
    }
    if (wakeBtn) {
      wakeBtn.classList.toggle("active", state.wakeWordActive);
      wakeBtn.textContent = state.wakeWordActive ? "Hands-Free: ON" : "Hands-Free";
    }
    if (kioskOrb) {
      kioskOrb.className = `kiosk-voice-orb voice-state-${mode}`;
    }
    if (kioskStatus) {
      kioskStatus.textContent = label;
    }

    if (hud) {
      if (mode === "listening" || mode === "processing" || mode === "speaking" || mode === "error") {
        hud.classList.remove("hidden");
        if (state.hudTimer) {
          clearTimeout(state.hudTimer);
          state.hudTimer = null;
        }
      }
      if (hudOrb) hudOrb.className = `voice-hud-orb voice-state-${mode}`;
      if (hudState) hudState.textContent = label;
      if (transcriptText !== undefined && hudTranscript) {
        const safeTranscript = scrubPiiClient(transcriptText).trim();
        hudTranscript.textContent = safeTranscript ? `"${safeTranscript}"` : "";
      }
      if (responseText !== undefined && hudResponse) {
        hudResponse.textContent = responseText ? scrubPiiClient(responseText) : "";
      }
      if (mode === "idle" && !state.wakeWordActive) {
        state.hudTimer = setTimeout(() => {
          if (state.mode === "idle") hud.classList.add("hidden");
        }, 4500);
      }
    }
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function renderVoiceConfigUI() {
    const cfg = state.config;
    if (!cfg) return;

    const tierBadge = document.getElementById("voiceTierBadge");
    const adapterInfo = document.getElementById("voiceAdapterInfo");
    if (tierBadge) {
      const tier = cfg.deployment_tier || (state.tierAdapter && state.tierAdapter.tier) || "SAAS";
      tierBadge.textContent = `Tier: ${tier} • STT: ${cfg.stt_provider} • TTS: ${cfg.tts_provider}`;
    }
    const ta = cfg.tier_adapter || state.tierAdapter;
    if (adapterInfo && ta) {
      adapterInfo.textContent = `${ta.tier_label} — STT: ${ta.stt_adapter} | TTS: ${ta.tts_adapter} | ${ta.privacy_boundary}`;
    }

    const setVal = (id, val) => {
      const el = document.getElementById(id);
      if (!el) return;
      if (el.type === "checkbox") el.checked = Boolean(val);
      else el.value = val !== undefined && val !== null ? String(val) : "";
    };

    setVal("voiceEnabledInput", cfg.enabled);
    setVal("voiceWakeWordInput", cfg.wake_word || "hey omnispace");
    setVal("voiceLanguageInput", cfg.language || "en-US");
    setVal("voiceSpeechRateInput", cfg.speech_rate || 1.0);
    setVal("voiceSpeakResponsesInput", cfg.speak_responses);
    setVal("voiceChimesEnabledInput", cfg.chimes_enabled);
    setVal("voiceSttProviderInput", cfg.stt_provider || "BROWSER_WEB_SPEECH");
    setVal("voiceTtsProviderInput", cfg.tts_provider || "BROWSER_SPEECH_SYNTHESIS");
    setVal("voiceSttEndpointInput", cfg.stt_endpoint_url || "");
    setVal("voiceTtsEndpointInput", cfg.tts_endpoint_url || "");
    setVal("voiceSttModelInput", cfg.stt_model || "");
    setVal("voiceTtsVoiceInput", cfg.tts_voice || "");
    const rateLabel = document.getElementById("voiceSpeechRateVal");
    if (rateLabel) rateLabel.textContent = `${Number(cfg.speech_rate || 1.0).toFixed(1)}x`;
  }

  function renderVoiceAuditUI() {
    const listEl = document.getElementById("voiceAuditList");
    if (!listEl) return;
    const events = state.auditEvents || [];
    if (!events.length) {
      listEl.innerHTML = `<div class="muted small">Nobody has spoken to the assistant yet. Say "Hey OmniSpace, which rooms are free now?"</div>`;
      return;
    }
    listEl.innerHTML = events
      .slice(0, 12)
      .map((ev) => {
        const badgeClass = ev.rbac_blocked ? "MAINTENANCE_ACTIVE" : "AVAILABLE";
        const piiNote =
          ev.pii_redactions > 0
            ? `<span class="badge WARNING">Zero-PII: ${escapeHtml(ev.pii_redactions)} redacted</span>`
            : "";
        return `
          <div class="voice-audit-row">
            <div class="voice-audit-head">
              <span class="badge ${badgeClass}">${escapeHtml(ev.intent || ev.status)}</span>
              <span class="muted small">${escapeHtml(ev.role)} • ${escapeHtml(ev.deployment_tier || ev.tier || "")} • ${escapeHtml(ev.source)}</span>
              ${piiNote}
            </div>
            <div class="voice-audit-transcript"><strong>Heard:</strong> "${escapeHtml(scrubPiiClient(ev.transcript_sanitized))}"</div>
            <div class="voice-audit-reply muted small">${escapeHtml(scrubPiiClient(ev.spoken_response || ev.response_preview || ""))}</div>
          </div>
        `;
      })
      .join("");
  }

  // ---- Server Sync ----
  async function loadVoiceConfig() {
    const ctx = getContext();
    if (!ctx.tenantId || state.isKiosk) return; // no institution chosen yet; a door tablet has no settings of its own
    try {
      const data = await apiRequest(
        `/api/v1/voice/${encodeURIComponent(ctx.tenantId)}/config?tenant_id=${encodeURIComponent(
          ctx.tenantId
        )}&role=${encodeURIComponent(ctx.role)}`
      );
      state.config = data.config || data;
      state.tierAdapter = data.tier_adapter || null;
      renderVoiceConfigUI();
      if (!state.isKiosk) {
        loadVoiceAudit();
      }
    } catch (err) {
      console.warn("OmniSpace Voice config load failed:", err.message);
    }
  }

  // Only staff may see what others said
  const LOG_ROLES = ["CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "MASTER_OWNER", "MASTER_ADMIN"];

  async function loadVoiceAudit() {
    const ctx = getContext();
    if (!ctx.tenantId || !LOG_ROLES.includes(ctx.role)) return;
    try {
      const data = await apiRequest(
        `/api/v1/voice/${encodeURIComponent(ctx.tenantId)}/audit?tenant_id=${encodeURIComponent(
          ctx.tenantId
        )}&role=${encodeURIComponent(ctx.role)}&limit=15`
      );
      state.auditEvents = data.events || [];
      renderVoiceAuditUI();
    } catch (_) {}
  }

  function syncFromState(dashboardState) {
    if (!dashboardState) return;
    if (Array.isArray(dashboardState.spaces)) {
      state.knownRoomCodes = dashboardState.spaces
        .map((s) => String((s && s.code) || "").trim())
        .filter(Boolean);
    }
    if (dashboardState.voice_config) {
      state.config = dashboardState.voice_config;
      renderVoiceConfigUI();
    }
    if (Array.isArray(dashboardState.voice_audit)) {
      state.auditEvents = dashboardState.voice_audit;
      renderVoiceAuditUI();
    }
  }

  // ---- TTS Playback (3-Tier: Server BYOC/Piper Audio or Browser SpeechSynthesis) ----
  function stopSpeaking() {
    try {
      if (window.speechSynthesis) window.speechSynthesis.cancel();
    } catch (_) {}
    if (state.activeAudio) {
      try {
        state.activeAudio.pause();
        state.activeAudio = null;
      } catch (_) {}
    }
  }

  // The next sentence counts without the wake phrase: after "Hey OmniSpace" alone, and after a question from the assistant
  function openFollowUp() {
    state.wakeFollowUpUntil = Date.now() + 12000;
    if (state.followUpTimer) clearTimeout(state.followUpTimer);
    state.followUpTimer = setTimeout(() => {
      state.followUpTimer = null;
      if (Date.now() >= state.wakeFollowUpUntil) {
        state.wakeFollowUpUntil = 0;
        if (state.mode === "listening" && !state.isPushToTalkActive) {
          setMode(state.wakeWordActive ? "wake" : "idle");
        }
        if (state.wakeWordActive && !state.recognition && !state.isPushToTalkActive && state.mode !== "speaking") {
          startContinuousWakeWord();
        }
      }
    }, 12050);
  }

  function finishSpeaking() {
    if (state.answerExpected) {
      state.answerExpected = false;
      openFollowUp();
    }
    if (Date.now() < state.wakeFollowUpUntil) {
      setMode("listening", "Yes? Go ahead...");
    } else {
      setMode(state.wakeWordActive ? "wake" : "idle");
    }
    if (state.wakeWordActive && !state.recognition) {
      if (state.restartTimer) {
        clearTimeout(state.restartTimer);
        state.restartTimer = null;
      }
      state.restartTimer = setTimeout(() => {
        state.restartTimer = null;
        if (state.wakeWordActive && !state.isPushToTalkActive && state.mode !== "speaking") {
          startContinuousWakeWord();
        }
      }, 150);
    }
  }

  async function speakText(text, speechRateOverride, transcriptText, shownText) {
    if (!text || state.muted) return;
    if (state.config && state.config.speak_responses === false) return;

    stopSpeaking();
    // Pause continuous wake-word mic while TTS speaks to prevent self-echo
    if (state.wakeWordActive && state.recognition) {
      stopBrowserRecognition();
    }
    const ctx = getContext();
    const rate = speechRateOverride || (state.config && state.config.speech_rate) || 1.0;
    const provider = (state.config && state.config.tts_provider) || "BROWSER_SPEECH_SYNTHESIS";

    if (provider === "DISABLED") return;

    setMode("speaking", "Speaking...", transcriptText, shownText || text);

    // Tier 2 (BYOC_HTTP_TTS) or Tier 3 (LOCAL_PIPER_TTS) server audio
    if (provider === "VPC_OPENAI_COMPAT" || provider === "LOCAL_PIPER") {
      try {
        const ttsRes = await apiRequest(
          `/api/v1/voice/${encodeURIComponent(ctx.tenantId)}/speak`,
          {
            method: "POST",
            body: JSON.stringify({
              tenant_id: ctx.tenantId,
              role: ctx.role,
              text: text,
              voice: (state.config && state.config.tts_voice) || undefined,
            }),
          }
        );
        if (!ttsRes.use_browser_tts && ttsRes.audio_b64) {
          const mime = ttsRes.mime_type || "audio/wav";
          const audio = new Audio(`data:${mime};base64,${ttsRes.audio_b64}`);
          audio.playbackRate = Math.max(0.5, Math.min(2.0, Number(rate) || 1.0));
          state.activeAudio = audio;
          audio.onended = () => {
            state.activeAudio = null;
            finishSpeaking();
          };
          audio.onerror = () => {
            state.activeAudio = null;
            speakWithBrowser(text, rate);
          };
          await audio.play();
          return;
        }
      } catch (err) {
        console.warn("Server TTS fallback to browser:", err.message);
      }
    }

    speakWithBrowser(text, rate);
  }

  function speakWithBrowser(text, rate) {
    if (!window.speechSynthesis) {
      finishSpeaking();
      return;
    }
    try {
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = (state.config && state.config.language) || "en-US";
      utter.rate = Math.max(0.5, Math.min(2.0, Number(rate) || 1.0));
      utter.onend = () => {
        finishSpeaking();
      };
      utter.onerror = () => {
        finishSpeaking();
      };
      window.speechSynthesis.speak(utter);
    } catch (_) {
      finishSpeaking();
    }
  }

  // ---- Command Execution ----
  async function executeVoiceCommand(transcript, requireWakeWord = false, alternatives = [], options = {}) {
    const clean = String(transcript || "").trim();
    if (!clean) return;
    const startedAt = Date.now();
    const ctx = getContext();
    const boundSpaceId =
      options && Object.prototype.hasOwnProperty.call(options, "spaceIdContext")
        ? options.spaceIdContext
        : ctx.spaceId;
    const cleanAlts = Array.isArray(alternatives)
      ? alternatives.map((a) => String(a || "").trim()).filter((a) => a && a !== clean).slice(0, 6)
      : [];

    if (!requireWakeWord) {
      setMode("processing", "Processing command...", clean, "");
    }

    try {
      const res = await apiRequest(
        state.isKiosk
          ? `/api/v1/kiosk/${encodeURIComponent(ctx.tenantId)}/${encodeURIComponent(ctx.spaceId)}/voice` // with the tablet's own key
          : `/api/v1/voice/${encodeURIComponent(ctx.tenantId)}/command`,
        {
          method: "POST",
          body: JSON.stringify({
            tenant_id: ctx.tenantId,
            role: ctx.role,
            transcript: clean,
            source: ctx.source,
            require_wake_word: Boolean(requireWakeWord),
            space_id_context: boundSpaceId || undefined,
            alternatives: cleanAlts.length ? cleanAlts : undefined,
            allow_mutations: options && options.allowMutations === false ? false : true,
          }),
        }
      );

      if (res.status === "IGNORED_NO_WAKE_WORD") {
        // Silent ignore in continuous wake-word mode
        return res;
      }

      if (res.intent === "CANCELLED_ACTION") {
        state.wakeFollowUpUntil = 0;
        if (state.followUpTimer) {
          clearTimeout(state.followUpTimer);
          state.followUpTimer = null;
        }
      }

      const hudTranscriptText = res.transcript_sanitized || clean;
      const ttsProvider = (state.config && state.config.tts_provider) || "BROWSER_SPEECH_SYNTHESIS";
      const willSpeak =
        Boolean(res.speak_responses && res.spoken_response) &&
        !state.muted &&
        ttsProvider !== "DISABLED";

      if (res.status === "WAKE_ACK") {
        // If the user cancelled while WAKE_ACK was in flight, do not re-arm the follow-up window
        if (state.lastCancelledAt >= startedAt) {
          state.wakeFollowUpUntil = 0;
          if (state.followUpTimer) {
            clearTimeout(state.followUpTimer);
            state.followUpTimer = null;
          }
          if (state.mode === "listening") {
            setMode(state.wakeWordActive ? "wake" : "idle");
          }
          return res;
        }
        playChime("wake");
        openFollowUp();
        setMode("listening", "Yes? Go ahead...", hudTranscriptText, res.spoken_response || res.response);
        if (willSpeak) {
          speakText(res.spoken_response, res.speech_rate, hudTranscriptText);
        }
        return res;
      }

      if (res.rbac_blocked) {
        playChime("error");
      } else {
        playChime("done");
      }

      const displayResponse = res.response || res.spoken_response;
      const simOut = document.getElementById("voiceSimOutput");
      if (simOut) {
        simOut.classList.remove("hidden");
        simOut.textContent = scrubPiiClient(displayResponse);
      }

      // Execute UI Navigation Action if returned
      if (res.ui_action && res.ui_action.type === "switch_tab" && res.ui_action.tab_id) {
        if (typeof window.omnispaceSwitchTab === "function") {
          window.omnispaceSwitchTab(res.ui_action.tab_id);
        }
      } else if (res.ui_action?.type === "open_class") {
        window.openClassAttendance?.(res.ui_action.event_id, res.ui_action.group_id).catch((err) => window.toast(err.message, true));
      } else if (res.ui_action?.type === "change_3d" && typeof actions === "object") { // only a draft: it is saved by a press
        actions.tryInside?.({ building: res.ui_action.building_id, text: res.ui_action.text }).catch((err) => window.toast(err.message, true));
      } else if (res.ui_action && res.ui_action.type === "open_nav" && res.ui_action.space_id) {
        if (typeof window.openNavModalForRoom === "function") {
          window.openNavModalForRoom(res.ui_action.space_id);
        }
      }

      // Refresh main dashboard or kiosk if state mutated
      if (res.refresh_state) {
        if (typeof window.refreshOmniSpaceState === "function") {
          window.refreshOmniSpaceState();
        } else if (state.isKiosk && typeof window.loadKiosk === "function") {
          window.loadKiosk();
        }
      }

      if (!state.isKiosk) loadVoiceAudit();

      state.answerExpected = Boolean(res.needs_answer) && state.wakeWordActive;
      if (willSpeak) {
        await speakText(res.spoken_response, res.speech_rate, hudTranscriptText, displayResponse);
      } else {
        const label = res.rbac_blocked ? "Not allowed" : "Done";
        if (state.answerExpected) finishSpeaking();
        setMode(state.wakeFollowUpUntil > Date.now() ? "listening" : state.wakeWordActive ? "wake" : "idle", label, hudTranscriptText, displayResponse);
      }

      return res;
    } catch (err) {
      playChime("error");
      setMode("error", "Voice Error", clean, err.message);
      const simOut = document.getElementById("voiceSimOutput");
      if (simOut) {
        simOut.classList.remove("hidden");
        simOut.textContent = `Error: ${scrubPiiClient(err.message)}`;
      }
      return null;
    }
  }

  // ---- Server-Side Audio Recording (Tier 1 Gemini Audio / Tier 2 BYOC / Tier 3 Local Whisper) ----
  function shouldUseServerStt() {
    const prov = (state.config && state.config.stt_provider) || "BROWSER_WEB_SPEECH";
    return (
      prov === "GEMINI_AUDIO" ||
      prov === "VPC_OPENAI_COMPAT" ||
      prov === "LOCAL_WHISPER"
    );
  }

  async function startServerAudioCapture() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setMode("error", "Microphone unavailable", "", "Browser microphone permission is required.");
      return;
    }
    try {
      stopSpeaking();
      playChime("wake");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.recordingStream = stream;
      state.recordedChunks = [];
      const mimeType = MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : "audio/mp4";
      const recorder = new MediaRecorder(stream, { mimeType });
      const capturedSpaceId = getCurrentSpaceId();
      state.mediaRecorder = recorder;
      state.isRecordingAudio = true;

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) state.recordedChunks.push(e.data);
      };
      recorder.onstop = async () => {
        state.isRecordingAudio = false;
        if (state.recordingStream) {
          state.recordingStream.getTracks().forEach((t) => t.stop());
          state.recordingStream = null;
        }
        const blob = new Blob(state.recordedChunks, { type: mimeType });
        await sendAudioToServerStt(blob, mimeType, capturedSpaceId);
      };

      recorder.start();
      setMode("listening", "Recording audio... Click orb to stop", "", "");

      // Auto-stop after 8 seconds for Alexa-like command capture
      setTimeout(() => {
        if (state.isRecordingAudio && state.mediaRecorder && state.mediaRecorder.state === "recording") {
          state.mediaRecorder.stop();
        }
      }, 8000);
    } catch (err) {
      playChime("error");
      setMode("error", "Mic Access Denied", "", err.message);
    }
  }

  function stopServerAudioCapture() {
    if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
      state.mediaRecorder.stop();
    }
  }

  async function sendAudioToServerStt(blob, mimeType, capturedSpaceId = getCurrentSpaceId()) {
    const ctx = getContext();
    setMode("processing", "Transcribing audio...", "", "");
    try {
      const b64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onloadend = () => {
          const dataUrl = String(reader.result || "");
          resolve(dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl);
        };
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });

      const res = await apiRequest(
        `/api/v1/voice/${encodeURIComponent(ctx.tenantId)}/transcribe`,
        {
          method: "POST",
          body: JSON.stringify({
            tenant_id: ctx.tenantId,
            role: ctx.role,
            audio_b64: b64,
            mime_type: mimeType,
            language: (state.config && state.config.language) || "en-US",
          }),
        }
      );

      if (res.transcript) {
        await executeVoiceCommand(res.transcript, false, [], { spaceIdContext: capturedSpaceId });
      } else {
        setMode("error", "No speech detected", "", "Try speaking closer to your microphone.");
      }
    } catch (err) {
      playChime("error");
      setMode("error", "Transcription Failed", "", err.message);
    }
  }

  // ---- Browser Web Speech API (Push-to-Talk & Continuous Alexa Wake Word) ----
  function stopBrowserRecognition() {
    state.isPushToTalkActive = false;
    if (state.restartTimer) {
      clearTimeout(state.restartTimer);
      state.restartTimer = null;
    }
    if (state.interimCommitTimer) {
      clearTimeout(state.interimCommitTimer);
      state.interimCommitTimer = null;
    }
    if (state.recognition) {
      state.recognitionGen += 1;
      try {
        state.recognition.onresult = null;
        state.recognition.onerror = null;
        state.recognition.onend = null;
        state.recognition.stop();
      } catch (_) {}
      state.recognition = null;
    }
  }

  function applyVoiceGrammar(rec) {
    if (!SpeechGrammarListCtor || !rec) return;
    try {
      const wake = (state.config && state.config.wake_word) || "hey omnispace";
      const rooms = (state.knownRoomCodes || []).slice(0, 30);
      const terms = [
        wake,
        "hey omnispace",
        "campus status",
        "open 3D twin",
        "directions to",
        "check in",
        "release room",
        "ghost room scan",
        ...rooms,
      ]
        .map((t) => String(t).replace(/[;|#<>]/g, " ").trim())
        .filter(Boolean);
      if (!terms.length) return;
      const grammar = `#JSGF V1.0; grammar omnispace; public <cmd> = ${terms.join(" | ")} ;`;
      const list = new SpeechGrammarListCtor();
      list.addFromString(grammar, 1);
      rec.grammars = list;
    } catch (_) {}
  }

  const WAKE_HINT_RE =
    /\b(?:omnis?[\s-]?spaces?|omny\s+spaces?|omnie\s+spaces?|amni\s+spaces?|only\s+spaces?|how\s+many\s+spaces?|on\s+(?:my|the|a)\s+spaces?|all\s+my\s+spaces?|army\s+spaces?|harmony\s+spaces?|homey\s+spaces?|hominy\s+spaces?|mini\s+spaces?|any\s+spaces?|honest\s+spaces?|emily\s+spaces?|own\s+spaces?|home\s+spaces?|am\s+i\s+spaces?|i['’]?m\s+(?:in|a)\s+spaces?|(?:hey|ok|okay|hi)\s+omni|space[\s-]?tractions?)\b/i;
  const ROOM_CODE_HINT_RE = /\b(?!(?:at|to|for|in|of|no|am|pm|and|or|by)\b)[a-z]{1,4}[\s-]?\d{1,4}\b/i;
  const KIOSK_CMD_HINT_RE = /\b(?:check[\s-]*in|release|book|free|occupy|claim)\b/i;
  const WEB_CMD_HINT_RE =
    /\b(?:3[\s-]?d|three\s+d|twin|direction|navigate|take\s+me|walk\s+to|locate|campus\s+status|check[\s-]*in|ghost|building\s+view|vault)\b/i;

  function collectAlternatives(result) {
    const out = [];
    for (let a = 0; a < result.length; a++) {
      const alt = String((result[a] && result[a].transcript) || "").trim();
      if (alt && !out.includes(alt)) out.push(alt);
    }
    return out;
  }

  const TOP_NEGATION_RE =
    /(?:\b(?:do\s+not|don['’‘ʼ`′]?t|dont|did\s+not|didn['’‘ʼ`′]?t|will\s+not|won['’‘ʼ`′]?t|would\s+not|wouldn['’‘ʼ`′]?t|wouldnt|should\s+not|shouldn['’‘ʼ`′]?t|shouldnt|could\s+not|couldn['’‘ʼ`′]?t|couldnt|must\s+not|mustn['’‘ʼ`′]?t|mustnt|cannot|can['’‘ʼ`′]?t|cant|never\s*mind|never|stop|cancel|abort|undo|forget|scratch|disregard|hold\s+(?:on|off)|belay|skip(?:\s+that)?|avoid|wait|nope|nah)\b|\bnot\b(?!\s+(?:working|functioning|responding|turning|booting|cooling|heating|connecting|displaying|showing|available|occupied|empty|free)\b)|\bno\b(?!\s*-?\s*shows?\b|\.?\s*\d))/i;
  // "The AC does not work" and "there is no light" report a fault, and "cancel my booking" is a command: none of them takes back what was said.
  const NOT_WORKING_RE =
    /\b(do\s+|please\s+)?((?:not|(?:is|does|has|did|are|wo|ca|was)n'?t|cannot|never)\s+(?:\w+\s+){0,2}?(?:work|function|respond|turn|switch|start|cool|heat|boot|connect|display|open|close|lock|flush|charge)(?:s|es|ing)?)\b/gi;
  const NOTHING_THERE_RE =
    /\b(?:no|without)\s+(?:power|electricity|current|lights?|water|signal|sound|audio|network|internet|wi-?fi|cooling|heating|ac|chairs?)\b/gi;
  const CANCEL_BOOKING_RE =
    /\b(?:cancel|delete|remove)\b(?=.*\b(?:bookings?|reservations?|class|lecture|meeting|exam|session|seminar|today|tomorrow|tonight|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b)/gi;

  function isTakenBack(txt) {
    const s = String(txt || "")
      .replace(/[’‘ʼ`′]/g, "'")
      .replace(NOT_WORKING_RE, (all, before) => (before ? all : "faulty"))
      .replace(NOTHING_THERE_RE, "faulty")
      .replace(CANCEL_BOOKING_RE, "book");
    return TOP_NEGATION_RE.test(s);
  }

  const REVISION_MUTATION_RE =
    /\b(?:actually|i\s+mean|i\s+meant|sorry|oops|instead|rather|make\s+that|change\s+that|correction)\b/i;
  const MUTATING_ALT_GUARD_RE =
    /\b(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?|releas(?:e|ed|es|ing)|book(?:\s+for|ing|ed|s)?|work\s+orders?|throttl(?:e|ed|es|ing)|report(?:ing|ed|s)?|broken|fault(?:y|s)?|damaged?|not\s+working|hoard(?:ing|er|ers|s)?|idle|overflow|underutilized|ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|ghost\s+rooms?|no[\s-]?shows?|assign(?:ing|ment|s)?|prep(?:are|aring|aration|ped|s)?|tech\s+team|maintenance|tickets?|fix(?:ing)?|repair(?:ing)?|close|reopen|lock|unlock|reset)\b/i;
  const READ_ONLY_EQUIP_SEARCH_RE =
    /\b(?:find|available|availability|free|which|list|search|show\s+me|has|have|with|does)\b.*\b(?:room|rooms|space|spaces|hall|lab|projector|ac)\b/i;
  const EQUIP_NOUN_RE = /\b(?:projector|ac)\b/i;

  const SHARED_READ_ONLY_INTERIM_RE =
    /\b(?:3[\s-]?d|three[\s-]*d|free[\s-]*d|digital\s+twin|architectural|spatial|stage\s*5|building\s+view|campus\s+map|floor\s+plan|live\s+twin|dashboard|home|scheduler|timetable|calendar|grid\s+builder|analytics|telemetry|qr|kiosk|governance|rbac|roles|master\s+owner|admin\s+panel|sustainability|bookings|audit|compliance|pilot|migration|license|vault|cmek|cloud\s+storage|org\s+profile|copilot|co-pilot|bms|energy|voice\s+settings|triage|vertical|gatepass|esg|sla|ops|overview|directions?(?:\s+(?:to|for))?|route\s+to|wayfinding(?:\s+to)?|guide\s+me(?:\s+to)?|direct\s+me(?:\s+to)?|navigate(?:\s+to)?|take\s+me(?:\s+to)?|walk\s+to|way\s+to|how\s+(?:do\s+i|to)\s+get\s+to|where\s+is|locate|find\s+room|show\s+me\s+room|campus\s+status|status\s+briefing|daily\s+briefing|campus\s+summary|campus\s+overview|occupancy\s+summary|how\s+many\s+rooms|room\s+summary|what['’‘ʼ`′]?s\s+the\s+status)\b/i;

  function isMutatingText(txt) {
    const s = String(txt || "").trim();
    if (!s) return false;
    if (MUTATING_ALT_GUARD_RE.test(s) || s.search(CANCEL_BOOKING_RE) >= 0) return true;
    if (EQUIP_NOUN_RE.test(s) && !READ_ONLY_EQUIP_SEARCH_RE.test(s)) return true;
    return false;
  }

  function getMutatingActionTags(txt) {
    const q = String(txt || "").toLowerCase();
    const tags = new Set();
    if (/\b(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?)\b/.test(q)) tags.add("check_in");
    if (/\breleas(?:e|ed|es|ing)\b/.test(q)) tags.add("release");
    if (
      /\b(?:broken|fault(?:y|s)?|damaged?|not\s+working|work\s+orders?|tickets?|fix(?:ing)?|repair(?:ing)?|prep(?:are|aring|aration|ped|s)?|assign(?:ing|ment|s)?|tech\s+team|maintenance)\b/.test(q) ||
      (/\breport(?:ing|ed|s)?\b/.test(q) && !/\b(?:status|summary|briefing)\b/.test(q))
    ) {
      tags.add("maintenance");
    }
    if (/\b(?:ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|ghost\s+rooms?|no[\s-]?shows?)\b/.test(q)) tags.add("ghost_scan");
    if (/\b(?:hoard(?:ing|er|ers|s)?|throttl(?:e|ed|es|ing))\b/.test(q)) tags.add("hoarding_or_bms");
    return tags;
  }

  function normalizeSpokenRoomTokens(txt) {
    let s = String(txt || "")
      .toLowerCase()
      .replace(/['’‘ʼ`′]/g, "'");
    // Collapse dotted/spaced single-letter room prefixes (e.g. "s.h.", "s h", "l h")
    s = s.replace(/\b([a-z])\s*\.\s*([a-z])\s*\.?(?=\s|\d|$)/g, "$1$2");
    s = s.replace(/\b(?:l|el|ell)\s+h\b/g, "lh");
    s = s.replace(/\b(?:s|es)\s+h\b/g, "sh");
    s = s.replace(/\bw\s+h\b/g, "wh");
    s = s.replace(/\bc\s+r\b/g, "cr");
    s = s.replace(/\bl\s+a\s+b\b/g, "lab");
    // Convert spoken hundreds (e.g. "two hundred and one" -> "201", "two hundred four" -> "204")
    const hOnes = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9 };
    const hTeens = { ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19 };
    const hTens = { twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90 };
    s = s.replace(
      /\b(one|two|three|four|five|six|seven|eight|nine)\s+hundred(?:(?:\s+and)?\s+(?:(ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)|(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[\s-]+(one|two|three|four|five|six|seven|eight|nine))?|(one|two|three|four|five|six|seven|eight|nine)))?\b/g,
      (_, h, teen, ten, tenOne, one) => {
        let base = hOnes[h] * 100;
        if (teen) base += hTeens[teen];
        else if (ten) base += hTens[ten] + (tenOne ? hOnes[tenOne] : 0);
        else if (one) base += hOnes[one];
        return String(base);
      }
    );
    // Convert spoken 3-digit triples (e.g. "two oh one" -> "201", "two zero four" -> "204")
    const dWords = {
      zero: "0", oh: "0", o: "0",
      one: "1", won: "1",
      two: "2", to: "2", too: "2",
      three: "3", four: "4", for: "4",
      five: "5", six: "6", seven: "7", eight: "8", nine: "9",
    };
    s = s.replace(
      /\b(zero|oh|o|one|won|two|to|too|three|four|for|five|six|seven|eight|nine)\s+(zero|oh|o|one|won|two|to|too|three|four|for|five|six|seven|eight|nine)\s+(zero|oh|o|one|won|two|to|too|three|four|for|five|six|seven|eight|nine)\b/g,
      (_, a, b, c) => dWords[a] + dWords[b] + dWords[c]
    );
    // Collapse spaced 3-digit room numbers after a prefix/preposition (e.g. "lh 2 0 4" -> "lh 204")
    s = s.replace(
      /\b(lh|sh|lab|wet|srv|wh|cr|ap|room|hall|to|into|for|at|in|number|no)\s+([1-9])\s+(\d)\s+(\d)\b/g,
      "$1 $2$3$4"
    );
    // Map spoken room-type phrases to canonical room-code prefixes (e.g. "seminar hall 201" -> "sh201")
    s = s.replace(/\bseminar\s+hall(?:\s+(?:room|number|no\.?|#))?\s+(\d{2,4})\b/g, "sh$1");
    s = s.replace(/\blecture\s+hall(?:\s+(?:room|number|no\.?|#))?\s+(\d{2,4})\b/g, "lh$1");
    s = s.replace(/\bwet\s+lab(?:\s+(?:room|number|no\.?|#))?\s+(\d{2,4})\b/g, "wet$1");
    s = s.replace(/\bserver\s+room(?:\s+(?:room|number|no\.?|#))?\s+(\d{2,4})\b/g, "srv$1");
    s = s.replace(/\bclassroom(?:\s+(?:room|number|no\.?|#))?\s+(\d{2,4})\b/g, "cr$1");
    s = s.replace(/\blab(?:oratory)?(?:\s+(?:room|number|no\.?|#))?\s+(\d{2,4})\b/g, "lab$1");
    // Collapse prefix + digits (e.g. "sh-201" / "sh 201" -> "sh201")
    s = s.replace(/\b(lh|sh|lab|wet|srv|wh|cr|ap|zz|ls)[\s-]+(\d{2,4})\b/g, "$1$2");
    // Normalize "room number 201" / "room no. 201" -> "room 201"
    s = s.replace(/\broom\s+(?:number|no\.?|#)\s+(\d{2,4})\b/g, "room $1");
    return s;
  }

  function extractExplicitRoomCodes(txt) {
    const norm = normalizeSpokenRoomTokens(txt);
    const codes = new Set();
    const rx = /\b([a-z]{2,4})(\d{2,4})\b/g;
    let m;
    while ((m = rx.exec(norm)) !== null) {
      codes.add(m[1] + m[2]);
    }
    return codes;
  }

  const CONTEXT_ROOM_REF_RE =
    /\b(?:this\s+room|this\s+space|current\s+room|selected\s+room|the\s+room|here)\b/i;

  function getCurrentSpaceId() {
    try {
      const ctx = getContext();
      return (ctx && ctx.spaceId) || null;
    } catch (_) {
      return null;
    }
  }

  function extractSpaceTokensFromId(spaceId) {
    const raw = String(spaceId || "").trim().toLowerCase();
    if (!raw) return null;
    const stripped = raw.replace(/^sp[-_]?/, "").replace(/[^a-z0-9]/g, "");
    const m = stripped.match(/^([a-z]{1,4})(\d{2,4})$/);
    return {
      ctx: `ctx:${raw}`,
      code: m ? m[1] + m[2] : stripped || null,
      num: m && m[2].length === 3 ? m[2] : null,
    };
  }

  function extractSemanticMutationSig(txt, ctxSpaceId = null) {
    const norm = normalizeSpokenRoomTokens(txt);
    const tags = getMutatingActionTags(norm);
    if (norm.includes("checkin")) tags.add("check_in");
    if (norm.includes("workorder")) tags.add("maintenance");
    if (norm.includes("noshow")) tags.add("ghost_scan");
    const codes = new Set();
    const nums = new Set();
    const ctxTokens = new Set();
    let m;
    const codeRx = /\b([a-z]{2,4})(\d{2,4})\b/g;
    while ((m = codeRx.exec(norm)) !== null) {
      codes.add(m[1] + m[2]);
      if (m[2].length === 3) nums.add(m[2]);
    }
    const numRx = /\b(\d{3})\b/g;
    while ((m = numRx.exec(norm)) !== null) {
      nums.add(m[1]);
    }
    const hasExplicitTarget = codes.size > 0 || nums.size > 0;
    const hasContextRef = CONTEXT_ROOM_REF_RE.test(norm);
    if (!hasExplicitTarget && (hasContextRef || tags.size > 0)) {
      const tok = extractSpaceTokensFromId(ctxSpaceId);
      if (tok) {
        ctxTokens.add(tok.ctx);
        if (tok.code) codes.add(tok.code);
        if (tok.num) nums.add(tok.num);
      } else if (hasContextRef) {
        ctxTokens.add("ctx:__current__");
      }
    }
    return { tags, codes, nums, ctxTokens, hasExplicitTarget };
  }

  function hasDisjointContextTarget(bodyA, bodyB, ctxA, ctxB) {
    if (!ctxA || !ctxB || ctxA === ctxB) return false;
    const sigA = extractSemanticMutationSig(bodyA, ctxA);
    const sigB = extractSemanticMutationSig(bodyB, ctxB);
    if (!sigA.hasExplicitTarget && !sigB.hasExplicitTarget) {
      return true;
    }
    return false;
  }

  function semanticSignaturesOverlap(textA, textB, ctxA = null, ctxB = null) {
    const sigA = extractSemanticMutationSig(textA, ctxA);
    const sigB = extractSemanticMutationSig(textB, ctxB);
    if (sigA.tags.size === 0 || sigB.tags.size === 0) return false;
    const sharedTag = Array.from(sigA.tags).some((t) => sigB.tags.has(t));
    if (!sharedTag) return false;
    if (sigA.codes.size > 0 && sigB.codes.size > 0) {
      return Array.from(sigA.codes).some((c) => sigB.codes.has(c));
    }
    if (sigA.nums.size > 0 && sigB.nums.size > 0) {
      return Array.from(sigA.nums).some((n) => sigB.nums.has(n));
    }
    if (sigA.ctxTokens.size > 0 && sigB.ctxTokens.size > 0) {
      return Array.from(sigA.ctxTokens).some((c) => sigB.ctxTokens.has(c));
    }
    return false;
  }

  function isRevisedOrMultiActionMutation(phrase, alts) {
    const candidates = [phrase, ...(Array.isArray(alts) ? alts : [])];
    for (const c of candidates) {
      const s = String(c || "").trim();
      if (!s) continue;
      if (isMutatingText(s) && REVISION_MUTATION_RE.test(s)) return true;
      if (getMutatingActionTags(s).size > 1) return true;
    }
    return false;
  }

  function isMutatingTargetRevision(prevText, nextText) {
    if (!isMutatingText(prevText) || !isMutatingText(nextText)) return false;
    const prevCodes = extractExplicitRoomCodes(prevText);
    const nextCodes = extractExplicitRoomCodes(nextText);
    if (prevCodes.size > 0 && nextCodes.size > 0) {
      const sameCode = Array.from(prevCodes).some((c) => nextCodes.has(c));
      if (!sameCode) return true;
    }
    const prevTags = getMutatingActionTags(prevText);
    const nextTags = getMutatingActionTags(nextText);
    if (prevTags.size > 0 && nextTags.size > 0) {
      const sameTag = Array.from(prevTags).some((t) => nextTags.has(t));
      if (!sameTag) return true;
    }
    return false;
  }

  function normalizeUtteranceKey(text) {
    return normalizeSpokenRoomTokens(text)
      .replace(/\bomni[\s-]+space\b/g, "omnispace")
      .replace(/\b(?:checking\s+in(?:to|\s+to)?|check[\s-]+into|check[\s-]+in(?:\s+to)?)\b/g, "checkin")
      .replace(/\bwork[\s-]+orders?\b/g, "workorder")
      .replace(/\bno[\s-]+shows?\b/g, "noshow")
      .replace(/[^a-z0-9\s']/g, " ")
      .replace(/\b(?:please|a|an|the|to|in|at|for|and)\b/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function stripWakePrefixForKey(normalizedKey) {
    return String(normalizedKey || "")
      .replace(/^(?:(?:hey|ok|okay|hi)\s+)?(?:omnispace|omni\s+space|how\s+many\s+space|only\s+space)\s*/i, "")
      .trim();
  }

  const COMMIT_DEDUPE_WINDOW_MS = 2000;

  function isDuplicateRecentCommit(cleanPhrase, now, hasWakeHint, spaceId = getCurrentSpaceId()) {
    const key = normalizeUtteranceKey(cleanPhrase);
    if (!key || !state.lastCommittedKey || now - state.lastCommittedAt >= COMMIT_DEDUPE_WINDOW_MS) {
      return false;
    }
    const body = stripWakePrefixForKey(key);
    const prevBody = stripWakePrefixForKey(state.lastCommittedKey);
    // Do not let a bare wake-word acknowledgement ("hey omnispace") suppress the follow-up command
    if (!body || !prevBody) return false;
    if (hasDisjointContextTarget(body, prevBody, spaceId, state.lastCommittedSpaceId)) {
      return false;
    }
    if (key === state.lastCommittedKey) return true;
    if (body === prevBody) return true;
    if (body.length >= 6 && prevBody.startsWith(body)) return true;
    if (prevBody.length >= 6 && body.startsWith(prevBody)) return true;
    if (!hasWakeHint && body.length >= 6 && prevBody.endsWith(body)) return true;
    if (prevBody.length >= 6 && body.endsWith(prevBody)) return true;
    if (semanticSignaturesOverlap(body, prevBody, spaceId, state.lastCommittedSpaceId)) return true;
    return false;
  }

  const STANDALONE_NOT_RE = /^\s*not\s*[.!?\,\s]*$/i;
  const REPLAY_SUPPRESSION_MS = 2500;
  const RECENT_MUTATING_WINDOW_MS = 3000;

  function isNegatedOrStandaloneNot(txt) {
    const s = String(txt || "").trim();
    if (!s) return false;
    return isTakenBack(s) || STANDALONE_NOT_RE.test(s);
  }

  function keysOverlap(a, b, ctxA = null, ctxB = null) {
    if (!a || !b) return false;
    const bodyA = stripWakePrefixForKey(a);
    const bodyB = stripWakePrefixForKey(b);
    if (!bodyA || !bodyB) return false;
    if (hasDisjointContextTarget(bodyA, bodyB, ctxA, ctxB)) return false;
    if (a === b || bodyA === bodyB) return true;
    if (bodyA.length >= 6 && (bodyB.startsWith(bodyA) || bodyB.endsWith(bodyA))) return true;
    if (bodyB.length >= 6 && (bodyA.startsWith(bodyB) || bodyA.endsWith(bodyB))) return true;
    if (semanticSignaturesOverlap(bodyA, bodyB, ctxA, ctxB)) return true;
    return false;
  }

  function pruneReplayState(now) {
    state.recentMutatingInterims = state.recentMutatingInterims.filter(
      (entry) => entry && now - entry.at <= RECENT_MUTATING_WINDOW_MS
    );
    for (const [k, rec] of Array.from(state.suppressedReplayKeys.entries())) {
      const exp = typeof rec === "number" ? rec : rec && rec.exp;
      if (!exp || now >= exp) state.suppressedReplayKeys.delete(k);
    }
  }

  function recordMutatingInterim(text, now, spaceId = getCurrentSpaceId()) {
    const key = normalizeUtteranceKey(text);
    if (!key || !isMutatingText(text)) return;
    pruneReplayState(now);
    const sid = spaceId || null;
    const existing = state.recentMutatingInterims.find((e) => e.key === key && (e.spaceId || null) === sid);
    if (existing) {
      existing.at = now;
    } else {
      state.recentMutatingInterims.push({ key, spaceId: sid, at: now });
    }
  }

  function suppressReplayKey(textOrKey, now, ttlMs = REPLAY_SUPPRESSION_MS, spaceId = getCurrentSpaceId()) {
    const key = normalizeUtteranceKey(textOrKey);
    if (!key) return;
    pruneReplayState(now);
    const sid = spaceId || null;
    state.suppressedReplayKeys.set(`${key}@@${sid || ""}`, { key, spaceId: sid, exp: now + ttlMs });
  }

  function suppressRecentMutatingInterims(now, ttlMs = REPLAY_SUPPRESSION_MS) {
    pruneReplayState(now);
    for (const entry of state.recentMutatingInterims) {
      if (entry && entry.key) {
        const sid = entry.spaceId || null;
        state.suppressedReplayKeys.set(`${entry.key}@@${sid || ""}`, { key: entry.key, spaceId: sid, exp: now + ttlMs });
      }
    }
    state.recentMutatingInterims = [];
  }

  function isSuppressedReplay(cleanPhrase, now, spaceId = getCurrentSpaceId()) {
    const key = normalizeUtteranceKey(cleanPhrase);
    if (!key) return false;
    pruneReplayState(now);
    const sid = spaceId || null;
    if (now - state.lastCancelledAt < REPLAY_SUPPRESSION_MS && state.lastCancelledKey) {
      if (keysOverlap(key, state.lastCancelledKey, sid, state.lastCancelledSpaceId)) return true;
    }
    for (const rec of state.suppressedReplayKeys.values()) {
      if (rec && now < rec.exp && keysOverlap(key, rec.key, sid, rec.spaceId)) {
        return true;
      }
    }
    return false;
  }

  const MUTATION_COMMIT_GRACE_MS = 1100;
  const NAV_PREFIX_MUTATION_COLLISION_RE =
    /^\s*(?:please\s+)?(?:open(?:\s+the)?|show(?:\s+(?:me|the))?|go\s+to(?:\s+the)?|switch\s+to(?:\s+the)?|launch(?:\s+the)?|view(?:\s+the)?|load(?:\s+the)?|directions?(?:\s+(?:to|for))?|route(?:\s+to)?|wayfinding(?:\s+to)?|navigate(?:\s+to)?)\b[\s,.:;!?-]*(?:the\s+)?(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?|releas(?:e|ed|es|ing)|book(?:\s+for|ing|ed|s)?|report(?:ing|ed|s)?|broken|fault(?:y|s)?|throttl(?:e|ed|es|ing)|run\s+(?:a\s+)?(?:ghost|space\s+hoarding|hoarding)|ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|hoard(?:ing|er|ers|s)?|assign(?:ing|ment|s)?|prep(?:are|aring|aration|ped|s)?|fix(?:ing)?|repair(?:ing)?|close|reopen|lock|unlock|reset)\b/i;

  function stripLeadingWakePhrase(txt) {
    let s = String(txt || "").trim();
    const customWake = String((state.config && state.config.wake_word) || "")
      .trim()
      .replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (customWake) {
      s = s.replace(new RegExp(`^${customWake}[\\s,.:;!?-]+`, "i"), "");
    }
    return s
      .replace(
        /^(?:(?:hey|ok|okay|hi)\s+)?(?:omnis?[\s-]?spaces?|omny\s+spaces?|omnie\s+spaces?|amni\s+spaces?|only\s+spaces?|how\s+many\s+spaces?|on\s+(?:my|the|a)\s+spaces?|all\s+my\s+spaces?|army\s+spaces?|harmony\s+spaces?|homey\s+spaces?|hominy\s+spaces?|mini\s+spaces?|any\s+spaces?|honest\s+spaces?|emily\s+spaces?|own\s+spaces?|home\s+spaces?|am\s+i\s+spaces?|i['’]?m\s+(?:in|a)\s+spaces?|omni)[\s,.:;!?-]+/i,
        ""
      )
      .trim();
  }

  function isCombinedNavMutationSmuggling(phrase, alts) {
    const candidates = [phrase, ...(Array.isArray(alts) ? alts : [])];
    for (const c of candidates) {
      const body = stripLeadingWakePhrase(c);
      if (body && NAV_PREFIX_MUTATION_COLLISION_RE.test(body)) {
        return true;
      }
    }
    return false;
  }

  function cancelPendingMutation(now = Date.now(), suppress = true) {
    if (state.pendingMutationTimer) {
      clearTimeout(state.pendingMutationTimer);
      state.pendingMutationTimer = null;
    }
    const pending = state.pendingMutation;
    state.pendingMutation = null;
    if (pending && suppress) {
      state.lastCancelledKey = pending.key;
      state.lastCancelledSpaceId = pending.spaceId || getCurrentSpaceId();
      state.lastCancelledAt = now;
      suppressReplayKey(pending.phrase, now, REPLAY_SUPPRESSION_MS, pending.spaceId || getCurrentSpaceId());
    }
    return Boolean(pending);
  }

  function schedulePendingMutation(phrase, alts, inFollowUp, now = Date.now(), slotIndex = undefined, capturedSpaceId = undefined) {
    const cleanPhrase = String(phrase || "").replace(/\s+/g, " ").trim();
    if (!cleanPhrase) return;
    const key = normalizeUtteranceKey(cleanPhrase);
    const spaceId = capturedSpaceId !== undefined ? capturedSpaceId : getCurrentSpaceId();
    if (state.pendingMutation && keysOverlap(key, state.pendingMutation.key, spaceId, state.pendingMutation.spaceId)) {
      // Keep the existing pending timer and original bound room while adopting refined phrasing
      state.pendingMutation.phrase = cleanPhrase;
      state.pendingMutation.alts = Array.isArray(alts) ? alts.slice(0, 6) : state.pendingMutation.alts;
      if (slotIndex !== undefined) state.pendingMutation.slotIndex = slotIndex;
      return;
    }
    if (state.pendingMutation) {
      const prevPending = state.pendingMutation;
      // Replace prior pending mutation without stamping lastCancelledAt so the new command is not self-cancelled
      cancelPendingMutation(now, false);
      if (prevPending && prevPending.phrase && !keysOverlap(key, prevPending.key, spaceId, prevPending.spaceId)) {
        suppressReplayKey(prevPending.phrase, now, REPLAY_SUPPRESSION_MS, prevPending.spaceId);
      }
    }
    const entry = {
      phrase: cleanPhrase,
      alts: Array.isArray(alts) ? alts.slice(0, 6) : [],
      key,
      spaceId,
      inFollowUp: Boolean(inFollowUp),
      scheduledAt: now,
      slotIndex,
    };
    state.pendingMutation = entry;
    state.pendingMutationTimer = setTimeout(() => {
      state.pendingMutationTimer = null;
      if (state.pendingMutation !== entry) return;
      state.pendingMutation = null;
      const fireNow = Date.now();
      if (!state.wakeWordActive || state.isPushToTalkActive) return;
      if (state.lastCancelledAt > entry.scheduledAt) return;
      if (isSuppressedReplay(entry.phrase, fireNow, entry.spaceId)) return;
      if (isDuplicateRecentCommit(entry.phrase, entry.scheduledAt, WAKE_HINT_RE.test(entry.phrase), entry.spaceId)) {
        return;
      }
      state.lastCommittedKey = entry.key;
      state.lastCommittedSpaceId = entry.spaceId;
      // Anchor dedupe timestamp to when the utterance finalized so the 1.1s cancel window never blocks deliberate repeats
      state.lastCommittedAt = entry.scheduledAt;
      if (entry.inFollowUp) {
        state.wakeFollowUpUntil = 0;
        executeVoiceCommand(entry.phrase, false, entry.alts, { allowMutations: true, spaceIdContext: entry.spaceId });
      } else {
        executeVoiceCommand(entry.phrase, true, entry.alts, { allowMutations: true, spaceIdContext: entry.spaceId });
      }
    }, MUTATION_COMMIT_GRACE_MS);
  }

  function isSharedReadOnlyInterim(txt) {
    const s = String(txt || "").trim();
    if (!s || isNegatedOrStandaloneNot(s) || isMutatingText(s)) return false;
    return SHARED_READ_ONLY_INTERIM_RE.test(s);
  }

  function hasMultipleRoomNumbers(txt) {
    const cleaned = String(txt || "")
      .toLowerCase()
      .replace(/\b\d{1,2}:\d{2}\b/g, " ")
      .replace(
        /\b\d{1,4}\s*(?:minutes?|mins?|hours?|hrs?|seconds?|secs?|seats?|people|persons?|students?|capacity|am|pm|%|percent|degrees?|kwh|kw|metres?|meters?|ft|feet|floors?|floor)\b/gi,
        " "
      );
    const nums = (cleaned.match(/\d+/g) || []).filter((n) => n.length >= 2 && n.length <= 4);
    return nums.length > 1;
  }

  function pickBestAlternative(result, isWakeMode) {
    const topText = String((result[0] && result[0].transcript) || "").trim();
    const topIsMutating = isMutatingText(topText);
    let anyMutating = topIsMutating;
    let firstNegated = topText && isTakenBack(topText) ? topText : "";
    for (let a = 1; a < result.length; a++) {
      const alt = String((result[a] && result[a].transcript) || "").trim();
      if (!alt) continue;
      if (isMutatingText(alt)) anyMutating = true;
      if (!firstNegated && isTakenBack(alt)) firstNegated = alt;
    }
    // If any alternative is negated while any alternative is mutating, return the negated alternative so it cancels safely
    if (firstNegated && anyMutating) {
      return firstNegated;
    }
    // Never promote a lower-ranked alternative over a negated, mutating, or multi-number ambiguous top result
    if (topText && (isTakenBack(topText) || topIsMutating || hasMultipleRoomNumbers(topText))) {
      return topText;
    }
    let bestText = topText;
    let bestScore = -1;
    for (let a = 0; a < result.length; a++) {
      const alt = String((result[a] && result[a].transcript) || "").trim();
      if (!alt) continue;
      // Never promote a lower-ranked mutating alternative when the top result was not mutating
      if (a > 0 && isMutatingText(alt) && !topIsMutating) {
        continue;
      }
      let score = typeof result[a].confidence === "number" ? result[a].confidence : 0;
      if (WAKE_HINT_RE.test(alt)) score += isWakeMode ? 4 : 1.5;
      if (ROOM_CODE_HINT_RE.test(alt)) score += 3;
      if (state.isKiosk ? KIOSK_CMD_HINT_RE.test(alt) : WEB_CMD_HINT_RE.test(alt)) score += 2;
      if (score > bestScore) {
        bestScore = score;
        bestText = alt;
      }
    }
    return bestText;
  }

  function startBrowserPushToTalk() {
    if (!SpeechRecognitionCtor) {
      setMode(
        "error",
        "Cannot listen",
        "",
        "This browser cannot listen. Use Chrome, Edge or Safari, or type your question."
      );
      return;
    }
    stopSpeaking();
    cancelPendingMutation(Date.now(), true);
    stopBrowserRecognition();
    playChime("wake");

    const rec = new SpeechRecognitionCtor();
    rec.lang = (state.config && state.config.language) || "en-US";
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 5;
    applyVoiceGrammar(rec);
    const myGen = ++state.recognitionGen;
    state.recognition = rec;
    state.isPushToTalkActive = true;

    setMode("listening", "Listening...", "", "");

    const finalSlots = new Map();
    const interimSlots = new Map();
    const pttRetractedKeys = new Map();
    const pttSeenMutatingTexts = [];
    let finalTranscript = "";
    let lastInterim = "";
    let finalAlternatives = [];
    let hadError = false;
    let hadCancellation = false;
    let lastHeardText = "";

    function recordPttRetraction(txt, spaceId = getCurrentSpaceId()) {
      const s = String(txt || "").trim();
      if (s && isMutatingText(s)) {
        const key = normalizeUtteranceKey(s);
        const sid = spaceId || null;
        if (key) pttRetractedKeys.set(`${key}@@${sid || ""}`, { key, spaceId: sid });
      }
    }

    function trackPttMutatingRevision(txt) {
      const s = String(txt || "").trim();
      if (!s || !isMutatingText(s)) return;
      if (pttSeenMutatingTexts.some((prev) => isMutatingTargetRevision(prev, s))) {
        hadCancellation = true;
      }
      pttSeenMutatingTexts.push(s);
    }

    rec.onresult = (event) => {
      if (hadError || state.recognition !== rec || state.recognitionGen !== myGen) return;
      const curSpaceId = getCurrentSpaceId();
      if (!event.results || event.results.length === 0) {
        for (const v of finalSlots.values()) recordPttRetraction(v && v.text, v && v.spaceId);
        for (const v of interimSlots.values()) recordPttRetraction(v && v.text, v && v.spaceId);
        recordPttRetraction(finalTranscript, curSpaceId);
        recordPttRetraction(lastInterim, curSpaceId);
        finalSlots.clear();
        interimSlots.clear();
        pttSeenMutatingTexts.length = 0;
        finalTranscript = "";
        finalAlternatives = [];
        lastInterim = "";
        setMode("listening", "Listening...", "");
        return;
      }
      const startIdx = typeof event.resultIndex === "number" ? Math.max(0, event.resultIndex) : 0;
      for (const k of Array.from(finalSlots.keys())) {
        if (k >= event.results.length) {
          const oldF = finalSlots.get(k);
          recordPttRetraction(oldF && oldF.text, oldF && oldF.spaceId);
          finalSlots.delete(k);
        }
      }
      for (const k of Array.from(interimSlots.keys())) {
        if (k >= event.results.length) {
          const oldI = interimSlots.get(k);
          recordPttRetraction(oldI && oldI.text, oldI && oldI.spaceId);
          interimSlots.delete(k);
        }
      }
      for (let i = 0; i < event.results.length; i++) {
        const res = event.results[i];
        if (!res) {
          if (i >= startIdx) {
            const oldF = finalSlots.get(i);
            const oldI = interimSlots.get(i);
            recordPttRetraction(oldF && oldF.text, oldF && oldF.spaceId);
            recordPttRetraction(oldI && oldI.text, oldI && oldI.spaceId);
            finalSlots.delete(i);
            interimSlots.delete(i);
          }
          continue;
        }
        const alts = collectAlternatives(res);
        const prevFinalSlot = finalSlots.get(i) || null;
        const prevSlotObj = prevFinalSlot || interimSlots.get(i) || null;
        const prevSlotText = (prevSlotObj && prevSlotObj.text) || "";
        const prevSlotSpaceId = prevSlotObj && prevSlotObj.spaceId !== undefined ? prevSlotObj.spaceId : curSpaceId;
        if (res.isFinal) {
          interimSlots.delete(i);
          const best = pickBestAlternative(res, false);
          if (prevSlotText && isMutatingText(prevSlotText) && (!best || !keysOverlap(normalizeUtteranceKey(best), normalizeUtteranceKey(prevSlotText), curSpaceId, prevSlotSpaceId))) {
            recordPttRetraction(prevSlotText, prevSlotSpaceId);
          }
          if (best) {
            lastHeardText = best;
            trackPttMutatingRevision(best);
            if (
              isNegatedOrStandaloneNot(best) ||
              alts.some((a) => isNegatedOrStandaloneNot(a)) ||
              isRevisedOrMultiActionMutation(best, alts)
            ) {
              hadCancellation = true;
            }
            const boundFinalSlotSpaceId =
              prevFinalSlot &&
              prevFinalSlot.spaceId !== undefined &&
              keysOverlap(normalizeUtteranceKey(best), normalizeUtteranceKey(prevFinalSlot.text), prevFinalSlot.spaceId, prevFinalSlot.spaceId)
                ? prevFinalSlot.spaceId
                : curSpaceId;
            finalSlots.set(i, { text: best, alts, spaceId: boundFinalSlotSpaceId });
          } else {
            finalSlots.delete(i);
          }
        } else {
          finalSlots.delete(i);
          const topInterim = String((res[0] && res[0].transcript) || "").trim();
          if (prevSlotText && isMutatingText(prevSlotText) && (!topInterim || !keysOverlap(normalizeUtteranceKey(topInterim), normalizeUtteranceKey(prevSlotText), curSpaceId, prevSlotSpaceId))) {
            recordPttRetraction(prevSlotText, prevSlotSpaceId);
          }
          if (topInterim) {
            lastHeardText = topInterim;
            trackPttMutatingRevision(topInterim);
            if (
              isNegatedOrStandaloneNot(topInterim) ||
              alts.some((a) => isNegatedOrStandaloneNot(a)) ||
              isRevisedOrMultiActionMutation(topInterim, alts)
            ) {
              hadCancellation = true;
            }
            interimSlots.set(i, { text: topInterim, spaceId: curSpaceId });
          } else {
            interimSlots.delete(i);
          }
        }
      }
      const orderedKeys = Array.from(finalSlots.keys()).sort((a, b) => a - b);
      finalTranscript = orderedKeys.map((k) => finalSlots.get(k).text).join(" ").trim();
      if (orderedKeys.length === 1) {
        finalAlternatives = finalSlots.get(orderedKeys[0]).alts;
      } else if (orderedKeys.length > 1) {
        const prefix = orderedKeys
          .slice(0, -1)
          .map((k) => finalSlots.get(k).text)
          .join(" ");
        const tailAlts = finalSlots.get(orderedKeys[orderedKeys.length - 1]).alts;
        finalAlternatives = tailAlts.map((a) => `${prefix} ${a}`);
      } else {
        finalAlternatives = [];
      }
      const orderedInterimKeys = Array.from(interimSlots.keys()).sort((a, b) => a - b);
      lastInterim = orderedInterimKeys.map((k) => interimSlots.get(k).text).join(" ").trim();
      setMode("listening", "Listening...", finalTranscript || lastInterim);
    };

    rec.onerror = (event) => {
      if (state.recognition !== rec || state.recognitionGen !== myGen) return;
      hadError = true;
      rec.onresult = null;
      state.isPushToTalkActive = false;
      state.wakeFollowUpUntil = 0;
      const now = Date.now();
      const errFinalKeys = Array.from(finalSlots.keys()).sort((a, b) => a - b);
      const errInterimKeys = Array.from(interimSlots.keys()).sort((a, b) => a - b);
      const boundErrSpaceId = errFinalKeys.length
        ? finalSlots.get(errFinalKeys[0]).spaceId
        : errInterimKeys.length
          ? interimSlots.get(errInterimKeys[0]).spaceId
          : getCurrentSpaceId();
      const abortedText = (finalTranscript || lastInterim || lastHeardText).trim();
      if (abortedText) {
        state.lastCancelledKey = normalizeUtteranceKey(abortedText);
        state.lastCancelledSpaceId = boundErrSpaceId;
        state.lastCancelledAt = now;
        suppressReplayKey(abortedText, now, REPLAY_SUPPRESSION_MS, boundErrSpaceId);
      }
      finalSlots.clear();
      interimSlots.clear();
      finalTranscript = "";
      lastInterim = "";
      finalAlternatives = [];
      playChime("error");
      setMode("error", `Mic: ${event.error}`, "", "Check microphone permissions or use Voice Simulator.");
    };

    rec.onend = () => {
      if (state.recognition !== rec || state.recognitionGen !== myGen) return;
      rec.onresult = null;
      rec.onerror = null;
      rec.onend = null;
      state.recognition = null;
      state.isPushToTalkActive = false;
      const now = Date.now();
      const curSpaceId = getCurrentSpaceId();
      const orderedFinalKeys = Array.from(finalSlots.keys()).sort((a, b) => a - b);
      const orderedInterimKeys = Array.from(interimSlots.keys()).sort((a, b) => a - b);
      const boundFinalSpaceId = orderedFinalKeys.length
        ? finalSlots.get(orderedFinalKeys[0]).spaceId
        : curSpaceId;
      const boundInterimSpaceId = orderedInterimKeys.length
        ? interimSlots.get(orderedInterimKeys[0]).spaceId
        : curSpaceId;
      const boundSpaceId = orderedFinalKeys.length ? boundFinalSpaceId : boundInterimSpaceId;
      const cleanFinal = finalTranscript.trim();
      const cleanInterim = lastInterim.trim();
      const wasSplitFinal = finalSlots.size > 1;
      const hasTrailingInterim = Boolean(cleanInterim);
      const finalCancelled = Boolean(
        cleanFinal &&
          (isNegatedOrStandaloneNot(cleanFinal) || finalAlternatives.some((a) => isNegatedOrStandaloneNot(a)))
      );
      const interimCancelled = Boolean(cleanInterim && isNegatedOrStandaloneNot(cleanInterim));
      const cleanFinalKey = normalizeUtteranceKey(cleanFinal);
      const isPttRetractedReplay = Boolean(
        cleanFinalKey &&
          isMutatingText(cleanFinal) &&
          Array.from(pttRetractedKeys.values()).some((rk) => keysOverlap(cleanFinalKey, rk.key, boundFinalSpaceId, rk.spaceId))
      );
      if (hadError || hadCancellation || finalCancelled || interimCancelled) {
        state.wakeFollowUpUntil = 0;
        const cancelSeed = cleanFinal || cleanInterim || lastHeardText;
        if (cancelSeed) {
          state.lastCancelledKey = normalizeUtteranceKey(cancelSeed);
          state.lastCancelledSpaceId = boundSpaceId;
          state.lastCancelledAt = now;
          suppressReplayKey(cancelSeed, now, REPLAY_SUPPRESSION_MS, boundSpaceId);
        }
        if (state.mode === "listening") {
          setMode(state.wakeWordActive ? "wake" : "idle");
        }
      } else if (cleanFinal) {
        if (wasSplitFinal || hasTrailingInterim) {
          const allSlotKeys = Array.from(new Set([...finalSlots.keys(), ...interimSlots.keys()])).sort((a, b) => a - b);
          const combinedPtt = allSlotKeys
            .map((k) => (finalSlots.has(k) ? finalSlots.get(k).text : (interimSlots.get(k) && interimSlots.get(k).text)))
            .filter(Boolean)
            .join(" ")
            .trim();
          // Split-final or final+interim PTT utterances are strictly read-only
          if (
            !isMutatingText(cleanFinal) &&
            !isMutatingText(cleanInterim) &&
            isSharedReadOnlyInterim(combinedPtt) &&
            !isDuplicateRecentCommit(combinedPtt, now, WAKE_HINT_RE.test(combinedPtt), boundSpaceId)
          ) {
            state.lastCommittedKey = normalizeUtteranceKey(combinedPtt);
            state.lastCommittedSpaceId = boundSpaceId;
            state.lastCommittedAt = now;
            executeVoiceCommand(
              combinedPtt,
              false,
              hasTrailingInterim ? [] : finalAlternatives,
              { allowMutations: false, spaceIdContext: boundSpaceId }
            );
          } else if (state.mode === "listening") {
            setMode(state.wakeWordActive ? "wake" : "idle");
          }
        } else if (
          isCombinedNavMutationSmuggling(cleanFinal, finalAlternatives) ||
          isRevisedOrMultiActionMutation(cleanFinal, finalAlternatives)
        ) {
          suppressReplayKey(cleanFinal, now, REPLAY_SUPPRESSION_MS, boundFinalSpaceId);
          if (state.mode === "listening") {
            setMode(state.wakeWordActive ? "wake" : "idle");
          }
        } else if (isPttRetractedReplay) {
          if (state.mode === "listening") {
            setMode(state.wakeWordActive ? "wake" : "idle");
          }
        } else if (isDuplicateRecentCommit(cleanFinal, now, WAKE_HINT_RE.test(cleanFinal), boundFinalSpaceId)) {
          if (state.mode === "listening") {
            setMode(state.wakeWordActive ? "wake" : "idle");
          }
        } else {
          state.lastCommittedKey = normalizeUtteranceKey(cleanFinal);
          state.lastCommittedSpaceId = boundFinalSpaceId;
          state.lastCommittedAt = now;
          executeVoiceCommand(cleanFinal, false, finalAlternatives, { allowMutations: true, spaceIdContext: boundFinalSpaceId });
        }
      } else if (
        cleanInterim &&
        isSharedReadOnlyInterim(cleanInterim) &&
        !isDuplicateRecentCommit(cleanInterim, now, WAKE_HINT_RE.test(cleanInterim), boundInterimSpaceId)
      ) {
        state.lastCommittedKey = normalizeUtteranceKey(cleanInterim);
        state.lastCommittedSpaceId = boundInterimSpaceId;
        state.lastCommittedAt = now;
        executeVoiceCommand(cleanInterim, false, [], { allowMutations: false, spaceIdContext: boundInterimSpaceId });
      } else if (state.mode === "listening") {
        setMode(state.wakeWordActive ? "wake" : "idle");
      }
      if (state.wakeWordActive) {
        if (state.restartTimer) {
          clearTimeout(state.restartTimer);
          state.restartTimer = null;
        }
        state.restartTimer = setTimeout(() => {
          state.restartTimer = null;
          if (state.wakeWordActive && !state.isPushToTalkActive && state.mode !== "speaking") {
            startContinuousWakeWord();
          }
        }, 450);
      }
    };

    try {
      rec.start();
    } catch (err) {
      state.recognition = null;
      state.isPushToTalkActive = false;
      setMode("error", "Mic Busy", "", err.message);
    }
  }

  function startContinuousWakeWord() {
    if (!SpeechRecognitionCtor) {
      state.wakeWordActive = false;
      setMode(
        "error",
        "Hands-Free Unavailable",
        "",
        "This browser cannot listen for the wake phrase. Use Chrome, Edge or Safari."
      );
      return;
    }
    stopBrowserRecognition();
    const rec = new SpeechRecognitionCtor();
    rec.lang = (state.config && state.config.language) || "en-US";
    // Enable interimResults so Chrome clips that stall without emitting isFinal still trigger after brief silence
    rec.interimResults = true;
    rec.continuous = true;
    rec.maxAlternatives = 5;
    applyVoiceGrammar(rec);
    const myGen = ++state.recognitionGen;
    state.recognition = rec;

    if (Date.now() < state.wakeFollowUpUntil) {
      setMode("listening", "Yes? Go ahead...");
    } else {
      setMode("wake");
    }

    // Only buffer read-only navigation/wayfinding tails for split-result joining (never mutating check-in/release prefixes)
    const INCOMPLETE_WAKE_CMD_RE =
      /\b(?:open(?:\s+the)?|show(?:\s+(?:me|the))?|go\s+to(?:\s+the)?|switch\s+to(?:\s+the)?|launch(?:\s+the)?|view(?:\s+the)?|load(?:\s+the)?|directions?(?:\s+(?:to|for))?|route(?:\s+to)?|wayfinding(?:\s+to)?|navigate(?:\s+to)?|guide\s+me(?:\s+to)?|direct\s+me(?:\s+to)?|take\s+me(?:\s+to)?|walk(?:\s+to)?|way(?:\s+to)?|where\s+is|find(?:\s+room)?|locate|space[\s-]?tractions?(?:\s+(?:to|for))?)\s*$/i;
    const MUTATING_VOICE_CMD_RE = MUTATING_ALT_GUARD_RE;
    // Strict read-only allowlist for unfinalized interims and split-result joins (never allow Co-Pilot or state mutations)
    const READ_ONLY_INTERIM_OR_SPLIT_RE = SHARED_READ_ONLY_INTERIM_RE;
    const SPLIT_JOIN_WINDOW_MS = 1500;

    const interimSlots = new Map();
    let splitWakePrefix = null; // { phrase, alts, at } when an incomplete read-only wake command finalized early
    let hadError = false;

    function clearInterimTimer() {
      if (state.interimCommitTimer) {
        clearTimeout(state.interimCommitTimer);
        state.interimCommitTimer = null;
      }
    }

    function clearBufferedUtterance() {
      clearInterimTimer();
      interimSlots.clear();
      splitWakePrefix = null;
    }

    function matchesWakeHint(txt) {
      if (!txt) return false;
      if (WAKE_HINT_RE.test(txt)) return true;
      const customWake = String((state.config && state.config.wake_word) || "")
        .trim()
        .toLowerCase();
      return Boolean(customWake && txt.toLowerCase().includes(customWake));
    }

    function hasAnyWakeHint(phrase, alts) {
      return matchesWakeHint(phrase) || (alts || []).some((a) => matchesWakeHint(a));
    }

    function isCancelledPhrase(phrase, alts) {
      return isNegatedOrStandaloneNot(phrase) || (alts || []).some((a) => isNegatedOrStandaloneNot(a));
    }

    function isMutatingPhrase(phrase, alts) {
      return (
        isMutatingText(phrase || "") ||
        (alts || []).some((a) => isMutatingText(a || ""))
      );
    }

    function isStrictlyReadOnlyCommand(phrase, alts) {
      if (isMutatingPhrase(phrase, alts) || isCancelledPhrase(phrase, alts)) return false;
      return (
        READ_ONLY_INTERIM_OR_SPLIT_RE.test(phrase || "") ||
        (alts || []).some((a) => READ_ONLY_INTERIM_OR_SPLIT_RE.test(a || ""))
      );
    }

    function combineSegments(segments) {
      const valid = segments.filter((s) => s && s.phrase);
      if (!valid.length) return { phrase: "", alts: [], wasSplit: false };
      const phrase = valid
        .map((s) => String(s.phrase).trim())
        .filter(Boolean)
        .join(" ")
        .replace(/\s+/g, " ")
        .trim();
      const alts = [];
      if (phrase) alts.push(phrase);
      if (valid.length === 1) {
        for (const a of valid[0].alts || []) {
          if (a && !alts.includes(a)) alts.push(a);
        }
      } else {
        // Pair top alternatives from the first and last segments (bounded to 6)
        const head = valid[0];
        const midText = valid
          .slice(1, -1)
          .map((s) => s.phrase)
          .join(" ");
        const tail = valid[valid.length - 1];
        const headOpts = [head.phrase, ...(head.alts || []).slice(0, 2)];
        const tailOpts = [tail.phrase, ...(tail.alts || []).slice(0, 2)];
        for (const h of headOpts) {
          for (const t of tailOpts) {
            const joined = [h, midText, t]
              .filter(Boolean)
              .join(" ")
              .replace(/\s+/g, " ")
              .trim();
            if (joined && !alts.includes(joined)) alts.push(joined);
            if (alts.length >= 6) break;
          }
          if (alts.length >= 6) break;
        }
      }
      const wasSplit = valid.length > 1;
      // Split-result joining is strictly read-only allowlisted: never combine multiple segments into non-read-only or mutating commands
      if (wasSplit && !isStrictlyReadOnlyCommand(phrase, alts)) {
        return { phrase: "", alts: [], wasSplit: true };
      }
      return { phrase, alts: alts.slice(0, 6), wasSplit };
    }

    function buildPendingCombined(now) {
      const rawParts = [];
      if (splitWakePrefix) rawParts.push(splitWakePrefix);
      const keys = Array.from(interimSlots.keys()).sort((a, b) => a - b);
      for (const k of keys) {
        const slot = interimSlots.get(k);
        if (slot) rawParts.push(slot);
      }
      if (!rawParts.length) return { phrase: "", alts: [], wasSplit: false };
      const last = rawParts[rawParts.length - 1];
      if (now - last.at > SPLIT_JOIN_WINDOW_MS) {
        return { phrase: "", alts: [], wasSplit: false };
      }
      const parts = [last];
      for (let idx = rawParts.length - 2; idx >= 0; idx--) {
        const prev = rawParts[idx];
        const next = parts[0];
        if (next.at - prev.at <= SPLIT_JOIN_WINDOW_MS) {
          parts.unshift(prev);
        } else {
          break;
        }
      }
      return combineSegments(parts);
    }

    function commitUtterance(phrase, alts, isFinalCommit, wasSplitJoin = false, slotIndex = undefined) {
      const cleanPhrase = String(phrase || "").replace(/\s+/g, " ").trim();
      if (!cleanPhrase) return;
      const now = Date.now();
      const curSpaceId = getCurrentSpaceId();
      const key = normalizeUtteranceKey(cleanPhrase);

      // Never submit cancelled utterances; close any active wake follow-up session and suppress late isFinal replays
      if (isCancelledPhrase(cleanPhrase, alts)) {
        cancelPendingMutation(now, true);
        state.wakeFollowUpUntil = 0;
        if (state.followUpTimer) {
          clearTimeout(state.followUpTimer);
          state.followUpTimer = null;
        }
        state.lastCancelledKey = key;
        state.lastCancelledSpaceId = curSpaceId;
        state.lastCancelledAt = now;
        suppressRecentMutatingInterims(now);
        if (state.mode === "listening") {
          setMode(state.wakeWordActive ? "wake" : "idle");
        }
        return;
      }
      if (isSuppressedReplay(cleanPhrase, now, curSpaceId)) {
        return;
      }
      if (
        isCombinedNavMutationSmuggling(cleanPhrase, alts) ||
        isRevisedOrMultiActionMutation(cleanPhrase, alts)
      ) {
        cancelPendingMutation(now, true);
        suppressReplayKey(cleanPhrase, now, REPLAY_SUPPRESSION_MS, curSpaceId);
        return;
      }

      // Unfinalized interims and split-joined commands are strictly allowlisted to read-only navigation/wayfinding/briefings
      if ((!isFinalCommit || wasSplitJoin) && !isStrictlyReadOnlyCommand(cleanPhrase, alts)) {
        return;
      }

      // Deduplicate when Chrome emits isFinal (whole, split, or punctuation/restart replay) right after a recent commit
      if (isDuplicateRecentCommit(cleanPhrase, now, matchesWakeHint(cleanPhrase), curSpaceId)) {
        return;
      }

      const inFollowUp = now < state.wakeFollowUpUntil;
      const anyWakeHint = hasAnyWakeHint(cleanPhrase, alts);
      if (!inFollowUp && !anyWakeHint) {
        return;
      }
      const allowMutations = Boolean(isFinalCommit && !wasSplitJoin);
      if (allowMutations && isMutatingText(cleanPhrase)) {
        schedulePendingMutation(cleanPhrase, alts, inFollowUp, now, slotIndex, curSpaceId);
        return;
      }
      state.lastCommittedKey = key;
      state.lastCommittedSpaceId = curSpaceId;
      state.lastCommittedAt = now;
      if (inFollowUp) {
        state.wakeFollowUpUntil = 0;
        executeVoiceCommand(cleanPhrase, false, alts, { allowMutations, spaceIdContext: curSpaceId });
      } else {
        executeVoiceCommand(cleanPhrase, true, alts, { allowMutations, spaceIdContext: curSpaceId });
      }
    }

    function flushPendingInterim(isFromEnd) {
      clearInterimTimer();
      const now = Date.now();
      const curSpaceId = getCurrentSpaceId();
      const combined = buildPendingCombined(now);
      const hadOnlySplitFinal = Boolean(splitWakePrefix) && interimSlots.size === 0;
      splitWakePrefix = null;
      interimSlots.clear();

      if (!combined.phrase) return;
      if (isCancelledPhrase(combined.phrase, combined.alts)) {
        state.wakeFollowUpUntil = 0;
        state.lastCancelledKey = normalizeUtteranceKey(combined.phrase);
        state.lastCancelledSpaceId = curSpaceId;
        state.lastCancelledAt = now;
        if (state.mode === "listening") {
          setMode(state.wakeWordActive ? "wake" : "idle");
        }
        return;
      }
      // Never flush a dangling incomplete prefix (e.g. "hey omni space open") with no trailing destination
      if (hadOnlySplitFinal && INCOMPLETE_WAKE_CMD_RE.test(combined.phrase)) {
        return;
      }
      // On recognition end/restart, never flush unfinalized non-read-only commands
      if (isFromEnd && !isStrictlyReadOnlyCommand(combined.phrase, combined.alts)) {
        return;
      }
      commitUtterance(combined.phrase, combined.alts, false, Boolean(combined.wasSplit || hadOnlySplitFinal));
    }

    function suppressBufferedMutatingSlots(now, excludePhrase = "") {
      const exKey = normalizeUtteranceKey(excludePhrase);
      for (const slot of interimSlots.values()) {
        if (slot && slot.phrase && isMutatingPhrase(slot.phrase, slot.alts)) {
          const slotKey = normalizeUtteranceKey(slot.phrase);
          if (!exKey || !keysOverlap(slotKey, exKey)) {
            suppressReplayKey(slot.phrase, now);
          }
        }
      }
    }

    rec.onresult = (event) => {
      if (hadError || state.recognition !== rec || state.recognitionGen !== myGen) return;
      if (state.mode === "speaking") return;
      const now = Date.now();
      if (!event.results || event.results.length === 0) {
        cancelPendingMutation(now, true);
        suppressBufferedMutatingSlots(now);
        suppressRecentMutatingInterims(now);
        clearBufferedUtterance();
        return;
      }
      const inFollowUp = now < state.wakeFollowUpUntil;

      // Prune stale interim slots (and cancel pending mutation) if event.results shrank
      if (
        state.pendingMutation &&
        state.pendingMutation.slotIndex !== undefined &&
        state.pendingMutation.slotIndex >= event.results.length
      ) {
        cancelPendingMutation(now, true);
        suppressRecentMutatingInterims(now);
      }
      for (const k of Array.from(interimSlots.keys())) {
        if (k >= event.results.length) {
          const oldSlot = interimSlots.get(k);
          if (oldSlot && isMutatingPhrase(oldSlot.phrase, oldSlot.alts)) {
            suppressReplayKey(oldSlot.phrase, now);
          }
          interimSlots.delete(k);
        }
      }

      // Pre-scan all slots in this event before committing so a same-event cancel
      // (e.g. final check-in at index 0 followed by "cancel" at index 1) aborts the entire batch.
      const entries = [];
      let batchCancelled = false;
      let firstNonCancelledPhrase = "";
      let firstCancelledPhrase = "";
      const startIdx = typeof event.resultIndex === "number" ? Math.max(0, event.resultIndex) : 0;
      for (let i = startIdx; i < event.results.length; i++) {
        const res = event.results[i];
        if (!res) {
          const oldSlot = interimSlots.get(i);
          if (oldSlot && isMutatingPhrase(oldSlot.phrase, oldSlot.alts)) {
            suppressReplayKey(oldSlot.phrase, now);
          }
          interimSlots.delete(i);
          continue;
        }
        const alts = collectAlternatives(res);
        const bestPhrase = pickBestAlternative(res, !inFollowUp);
        entries.push({ idx: i, res, alts, bestPhrase });
        if (bestPhrase) {
          if (isCancelledPhrase(bestPhrase, alts)) {
            batchCancelled = true;
            if (!firstCancelledPhrase) firstCancelledPhrase = bestPhrase;
          } else if (!firstNonCancelledPhrase) {
            firstNonCancelledPhrase = bestPhrase;
          }
        }
      }

      if (batchCancelled) {
        cancelPendingMutation(now, true);
        state.wakeFollowUpUntil = 0;
        if (state.followUpTimer) {
          clearTimeout(state.followUpTimer);
          state.followUpTimer = null;
        }
        const curSpaceId = getCurrentSpaceId();
        const prevCombined = buildPendingCombined(now);
        const cancelSeed = firstNonCancelledPhrase || prevCombined.phrase || firstCancelledPhrase;
        state.lastCancelledKey = normalizeUtteranceKey(cancelSeed);
        state.lastCancelledSpaceId = curSpaceId;
        state.lastCancelledAt = now;
        if (firstNonCancelledPhrase) suppressReplayKey(firstNonCancelledPhrase, now, REPLAY_SUPPRESSION_MS, curSpaceId);
        if (prevCombined.phrase) suppressReplayKey(prevCombined.phrase, now, REPLAY_SUPPRESSION_MS, curSpaceId);
        suppressBufferedMutatingSlots(now);
        suppressRecentMutatingInterims(now);
        clearBufferedUtterance();
        if (state.mode === "listening") {
          setMode(state.wakeWordActive ? "wake" : "idle");
        }
        return;
      }

      const curSpaceId = getCurrentSpaceId();
      for (let pos = 0; pos < entries.length; pos++) {
        const { idx: i, res, alts, bestPhrase } = entries[pos];
        if (!bestPhrase) {
          const oldSlot = interimSlots.get(i);
          if (oldSlot && isMutatingPhrase(oldSlot.phrase, oldSlot.alts)) {
            suppressReplayKey(oldSlot.phrase, now, REPLAY_SUPPRESSION_MS, curSpaceId);
          }
          interimSlots.delete(i);
          if (
            state.pendingMutation &&
            (state.pendingMutation.slotIndex === undefined || state.pendingMutation.slotIndex === i)
          ) {
            cancelPendingMutation(now, true);
            suppressRecentMutatingInterims(now);
          }
          if (interimSlots.size === 0 && !splitWakePrefix) clearInterimTimer();
          continue;
        }

        const segHasWake = hasAnyWakeHint(bestPhrase, alts);
        const segIsMutating = isMutatingPhrase(bestPhrase, alts);
        // If a non-wake trailing fragment (e.g. "or LH-204") arrives while a hands-free write is in its grace window, cancel the pending write
        if (state.pendingMutation && !segHasWake && !keysOverlap(normalizeUtteranceKey(bestPhrase), state.pendingMutation.key, curSpaceId, state.pendingMutation.spaceId)) {
          cancelPendingMutation(now, true);
          state.wakeFollowUpUntil = 0;
          if (state.followUpTimer) {
            clearTimeout(state.followUpTimer);
            state.followUpTimer = null;
          }
        }

        if (res.isFinal) {
          const replacedSlot = interimSlots.get(i);
          let wasMutatingTargetRevision = false;
          if (replacedSlot && isMutatingPhrase(replacedSlot.phrase, replacedSlot.alts)) {
            const prevKey = normalizeUtteranceKey(replacedSlot.phrase);
            const newKey = normalizeUtteranceKey(bestPhrase);
            if (!keysOverlap(newKey, prevKey, curSpaceId, curSpaceId)) {
              suppressReplayKey(replacedSlot.phrase, now, REPLAY_SUPPRESSION_MS, curSpaceId);
            }
            if (isMutatingTargetRevision(replacedSlot.phrase, bestPhrase)) {
              wasMutatingTargetRevision = true;
              suppressReplayKey(bestPhrase, now, REPLAY_SUPPRESSION_MS, curSpaceId);
            }
          }
          interimSlots.delete(i);
          if (wasMutatingTargetRevision) {
            cancelPendingMutation(now, true);
            suppressBufferedMutatingSlots(now);
            clearBufferedUtterance();
            continue;
          }
          // If a later non-wake fragment follows in the same event (e.g. final check-in + interim "or LH-204"),
          // do not commit the mutating segment while speech is still continuing.
          const hasTrailingSameEventFragment = entries
            .slice(pos + 1)
            .some((next) => next.bestPhrase && !hasAnyWakeHint(next.bestPhrase, next.alts));
          if (segIsMutating && hasTrailingSameEventFragment) {
            suppressReplayKey(bestPhrase, now, REPLAY_SUPPRESSION_MS, curSpaceId);
            suppressBufferedMutatingSlots(now);
            clearBufferedUtterance();
            continue;
          }
          const hasValidSplitPrefix = Boolean(
            splitWakePrefix && now - splitWakePrefix.at <= SPLIT_JOIN_WINDOW_MS
          );
          const earlierInterims = Array.from(interimSlots.keys())
            .filter((k) => k < i)
            .sort((a, b) => a - b)
            .map((k) => interimSlots.get(k))
            .filter((slot) => slot && now - slot.at <= SPLIT_JOIN_WINDOW_MS);
          const canJoinSplit =
            (hasValidSplitPrefix || earlierInterims.length > 0) &&
            !segHasWake &&
            !segIsMutating;

          if (canJoinSplit) {
            const joinParts = [
              ...(hasValidSplitPrefix ? [splitWakePrefix] : []),
              ...earlierInterims,
              { phrase: bestPhrase, alts },
            ];
            const joined = combineSegments(joinParts);
            suppressBufferedMutatingSlots(now, joined.phrase);
            clearBufferedUtterance();
            if (joined.phrase) commitUtterance(joined.phrase, joined.alts, true, true);
          } else {
            // Discard any abandoned/stale incomplete prefix rather than committing it out of context
            if (splitWakePrefix) {
              splitWakePrefix = null;
            }
            if (
              !inFollowUp &&
              segHasWake &&
              !segIsMutating &&
              INCOMPLETE_WAKE_CMD_RE.test(bestPhrase)
            ) {
              suppressBufferedMutatingSlots(now, bestPhrase);
              splitWakePrefix = { phrase: bestPhrase, alts, at: now };
              clearInterimTimer();
              state.interimCommitTimer = setTimeout(() => flushPendingInterim(false), SPLIT_JOIN_WINDOW_MS);
            } else {
              suppressBufferedMutatingSlots(now, bestPhrase);
              clearBufferedUtterance();
              commitUtterance(bestPhrase, alts, true, false, i);
            }
          }
        } else {
          // If any recent mutating interim (even after an earlier flush) is superseded by a non-overlapping interim, suppress its late replay
          const curInterimKey = normalizeUtteranceKey(bestPhrase);
          pruneReplayState(now);
          for (const prevMut of state.recentMutatingInterims) {
            if (prevMut && prevMut.key && curInterimKey && !keysOverlap(curInterimKey, prevMut.key, curSpaceId, prevMut.spaceId)) {
              suppressReplayKey(prevMut.key, now, REPLAY_SUPPRESSION_MS, prevMut.spaceId);
            }
          }
          if (segIsMutating) {
            recordMutatingInterim(bestPhrase, now, curSpaceId);
          }
          // If a non-wake mutating fragment arrives after a prior wake prefix/slot, invalidate the buffer so they never combine
          if (!segHasWake && segIsMutating && (splitWakePrefix || interimSlots.size > 0)) {
            suppressReplayKey(bestPhrase, now);
            suppressBufferedMutatingSlots(now);
            clearBufferedUtterance();
            continue;
          }
          // If this interim starts a fresh wake phrase, drop unrelated prior slots and stale split prefixes
          if (segHasWake) {
            for (const k of Array.from(interimSlots.keys())) {
              if (k < i) {
                const dropped = interimSlots.get(k);
                if (dropped && isMutatingPhrase(dropped.phrase, dropped.alts)) {
                  const dropKey = normalizeUtteranceKey(dropped.phrase);
                  const curKey = normalizeUtteranceKey(bestPhrase);
                  if (!keysOverlap(curKey, dropKey)) {
                    suppressReplayKey(dropped.phrase, now);
                  }
                }
                interimSlots.delete(k);
              }
            }
            if (splitWakePrefix && normalizeUtteranceKey(splitWakePrefix.phrase) !== normalizeUtteranceKey(bestPhrase)) {
              splitWakePrefix = null;
            }
          } else {
            // Prune expired slots so unrelated older utterances are never joined
            for (const [k, slot] of Array.from(interimSlots.entries())) {
              if (now - slot.at > SPLIT_JOIN_WINDOW_MS) interimSlots.delete(k);
            }
          }
          // In-place revision of slot i always replaces any stale hypothesis; suppress replaced mutating target
          const prevSlot = interimSlots.get(i);
          if (prevSlot && isMutatingPhrase(prevSlot.phrase, prevSlot.alts)) {
            const prevKey = normalizeUtteranceKey(prevSlot.phrase);
            const newKey = normalizeUtteranceKey(bestPhrase);
            if (!keysOverlap(newKey, prevKey)) {
              suppressReplayKey(prevSlot.phrase, now);
            }
          }
          interimSlots.set(i, { phrase: bestPhrase, alts, at: now });
          clearInterimTimer();
          state.interimCommitTimer = setTimeout(() => flushPendingInterim(false), 1100);
        }
      }
    };

    rec.onerror = (event) => {
      if (state.recognition !== rec || state.recognitionGen !== myGen) return;
      hadError = true;
      rec.onresult = null;
      cancelPendingMutation(Date.now(), true);
      state.wakeFollowUpUntil = 0;
      if (state.followUpTimer) {
        clearTimeout(state.followUpTimer);
        state.followUpTimer = null;
      }
      const now = Date.now();
      const abortedCombined = buildPendingCombined(now);
      const abortedText =
        abortedCombined.phrase ||
        (splitWakePrefix && splitWakePrefix.phrase) ||
        Array.from(interimSlots.values())
          .map((s) => s && s.phrase)
          .filter(Boolean)
          .join(" ");
      if (abortedText) {
        const curSpaceId = getCurrentSpaceId();
        state.lastCancelledKey = normalizeUtteranceKey(abortedText);
        state.lastCancelledSpaceId = curSpaceId;
        state.lastCancelledAt = now;
        suppressReplayKey(abortedText, now, REPLAY_SUPPRESSION_MS, curSpaceId);
      }
      suppressBufferedMutatingSlots(now);
      suppressRecentMutatingInterims(now);
      clearBufferedUtterance();
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        state.wakeWordActive = false;
        setMode("error", "Mic Permission Denied", "", "Allow microphone access for Hands-Free mode.");
      } else if (state.mode === "listening") {
        setMode(state.wakeWordActive ? "wake" : "idle");
      }
    };

    rec.onend = () => {
      if (state.recognition !== rec || state.recognitionGen !== myGen) return;
      rec.onresult = null;
      rec.onerror = null;
      rec.onend = null;
      if (!hadError && state.wakeWordActive && state.mode !== "speaking") {
        flushPendingInterim(true);
      } else {
        clearBufferedUtterance();
      }
      state.recognition = null;
      if (state.wakeWordActive) {
        if (state.restartTimer) {
          clearTimeout(state.restartTimer);
          state.restartTimer = null;
        }
        state.restartTimer = setTimeout(() => {
          state.restartTimer = null;
          if (state.wakeWordActive && !state.isPushToTalkActive && state.mode !== "speaking") {
            startContinuousWakeWord();
          }
        }, 300);
      }
    };

    try {
      rec.start();
    } catch (_) {
      clearInterimTimer();
      state.recognition = null;
      if (state.wakeWordActive) {
        if (state.restartTimer) {
          clearTimeout(state.restartTimer);
          state.restartTimer = null;
        }
        state.restartTimer = setTimeout(() => {
          state.restartTimer = null;
          if (state.wakeWordActive && !state.isPushToTalkActive && state.mode !== "speaking") {
            startContinuousWakeWord();
          }
        }, 600);
      }
    }
  }

  function togglePushToTalk() {
    if (state.config && state.config.enabled === false) {
      setMode("error", "Voice Disabled", "", "Your admin has switched it off.");
      return;
    }
    if (state.isRecordingAudio) {
      stopServerAudioCapture();
      return;
    }
    if (state.mode === "listening") {
      stopBrowserRecognition();
      setMode(state.wakeWordActive ? "wake" : "idle");
      return;
    }
    if (shouldUseServerStt()) {
      startServerAudioCapture();
    } else {
      startBrowserPushToTalk();
    }
  }

  function toggleWakeWordMode() {
    if (state.config && state.config.enabled === false) {
      setMode("error", "Voice Disabled", "", "Your admin has switched it off.");
      return;
    }
    state.wakeWordActive = !state.wakeWordActive;
    if (state.wakeWordActive) {
      playChime("wake");
      startContinuousWakeWord();
    } else {
      cancelPendingMutation(Date.now(), true);
      state.wakeFollowUpUntil = 0;
      if (state.followUpTimer) {
        clearTimeout(state.followUpTimer);
        state.followUpTimer = null;
      }
      stopBrowserRecognition();
      setMode("idle", "Voice Ready");
    }
  }

  // ---- Kiosk Floating Orb Injection ----
  function mountKioskVoiceWidget() {
    if (!state.isKiosk || document.getElementById("kioskVoiceDock")) return;
    const dock = document.createElement("div");
    dock.id = "kioskVoiceDock";
    dock.className = "kiosk-voice-dock";
    dock.innerHTML = `
      <button id="kioskVoiceOrb" type="button" class="kiosk-voice-orb voice-state-idle" title="Tap to speak to OmniSpace">
        <span class="voice-orb-core"></span>
      </button>
      <div class="kiosk-voice-meta">
        <div id="kioskVoiceStatus" class="kiosk-voice-status">Say "Hey OmniSpace" or Tap</div>
        <div class="kiosk-voice-hint">Try: "Check in", "Release this room", "The projector is broken" or "What is on here today?"</div>
      </div>
    `;
    document.body.appendChild(dock);

    const hud = document.createElement("div");
    hud.id = "voiceHudOverlay";
    hud.className = "voice-hud-overlay hidden";
    hud.innerHTML = `
      <div class="voice-hud-card">
        <div id="voiceHudOrb" class="voice-hud-orb voice-state-idle"></div>
        <div class="voice-hud-body">
          <div id="voiceHudState" class="voice-hud-state">Voice Ready</div>
          <div id="voiceHudTranscript" class="voice-hud-transcript"></div>
          <div id="voiceHudResponse" class="voice-hud-response"></div>
        </div>
        <button id="voiceHudClose" type="button" class="voice-hud-close" aria-label="Close">×</button>
      </div>
    `;
    document.body.appendChild(hud);

    document.getElementById("kioskVoiceOrb").addEventListener("click", togglePushToTalk);
    document.getElementById("voiceHudClose").addEventListener("click", () => {
      stopSpeaking();
      hud.classList.add("hidden");
    });
  }

  // ---- Dashboard Event Wiring ----
  function bindDashboardControls() {
    const topBtn = document.getElementById("voiceTopbarBtn");
    const wakeBtn = document.getElementById("voiceWakeToggleBtn");
    const hudClose = document.getElementById("voiceHudClose");
    const hudMute = document.getElementById("voiceHudMute");
    const configForm = document.getElementById("voiceConfigForm");
    const simForm = document.getElementById("voiceSimForm");
    const rateInput = document.getElementById("voiceSpeechRateInput");

    if (topBtn) topBtn.addEventListener("click", togglePushToTalk);
    if (wakeBtn) wakeBtn.addEventListener("click", toggleWakeWordMode);
    if (hudClose) {
      hudClose.addEventListener("click", () => {
        stopSpeaking();
        const hud = document.getElementById("voiceHudOverlay");
        if (hud) hud.classList.add("hidden");
      });
    }
    if (hudMute) {
      hudMute.addEventListener("click", () => {
        state.muted = !state.muted;
        if (state.muted) stopSpeaking();
        hudMute.textContent = state.muted ? "Unmute" : "Mute";
      });
    }
    if (rateInput) {
      rateInput.addEventListener("input", () => {
        const lbl = document.getElementById("voiceSpeechRateVal");
        if (lbl) lbl.textContent = `${Number(rateInput.value || 1).toFixed(1)}x`;
      });
    }

    if (configForm) {
      configForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const ctx = getContext();
        const msgEl = document.getElementById("voiceConfigMsg");
        const payload = {
          tenant_id: ctx.tenantId,
          role: ctx.role,
          enabled: document.getElementById("voiceEnabledInput")?.checked,
          wake_word: document.getElementById("voiceWakeWordInput")?.value.trim() || "hey omnispace",
          language: document.getElementById("voiceLanguageInput")?.value.trim() || "en-US",
          speech_rate: parseFloat(document.getElementById("voiceSpeechRateInput")?.value || "1.0"),
          speak_responses: document.getElementById("voiceSpeakResponsesInput")?.checked,
          chimes_enabled: document.getElementById("voiceChimesEnabledInput")?.checked,
          stt_provider: document.getElementById("voiceSttProviderInput")?.value,
          tts_provider: document.getElementById("voiceTtsProviderInput")?.value,
          stt_endpoint_url: document.getElementById("voiceSttEndpointInput")?.value.trim() || "",
          tts_endpoint_url: document.getElementById("voiceTtsEndpointInput")?.value.trim() || "",
          stt_model: document.getElementById("voiceSttModelInput")?.value.trim() || "",
          tts_voice: document.getElementById("voiceTtsVoiceInput")?.value.trim() || "",
        };
        const bearerVal = document.getElementById("voiceBearerTokenInput")?.value.trim();
        if (bearerVal) payload.api_bearer_token = bearerVal;

        try {
          const res = await apiRequest(
            `/api/v1/voice/${encodeURIComponent(ctx.tenantId)}/config`,
            {
              method: "PUT",
              body: JSON.stringify(payload),
            }
          );
          state.config = res.config || res;
          renderVoiceConfigUI();
          if (msgEl) {
            msgEl.textContent = "Saved.";
            msgEl.className = "small voice-msg-ok";
          }
        } catch (err) {
          if (msgEl) {
            msgEl.textContent = `Save failed: ${err.message}`;
            msgEl.className = "small voice-msg-err";
          }
        }
      });
    }

    if (simForm) {
      simForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const inp = document.getElementById("voiceSimInput");
        if (!inp || !inp.value.trim()) return;
        const raw = inp.value.trim();
        // Immediately redact any PII from the visible simulator input (Zero-PII HUD)
        inp.value = scrubPiiClient(raw);
        await executeVoiceCommand(raw, false);
      });
    }

    document.querySelectorAll(".voice-quick-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const cmd = chip.getAttribute("data-voice-cmd") || chip.textContent;
        const inp = document.getElementById("voiceSimInput");
        if (inp) inp.value = scrubPiiClient(cmd);
        executeVoiceCommand(cmd, false);
      });
    });

    // Reload config whenever tenant or role changes
    const tenantEl = document.getElementById("tenantSelect");
    const roleEl = document.getElementById("roleSelect");
    if (tenantEl) tenantEl.addEventListener("change", () => setTimeout(loadVoiceConfig, 150));
    if (roleEl) roleEl.addEventListener("change", () => setTimeout(loadVoiceConfig, 150));

    // Keyboard shortcut: Alt+V for Push-to-Talk
    document.addEventListener("keydown", (e) => {
      if (e.altKey && (e.key === "v" || e.key === "V") && may("voice")) {
        e.preventDefault();
        togglePushToTalk();
      }
    });
  }

  function init() {
    if (state.isKiosk) {
      mountKioskVoiceWidget();
    } else {
      bindDashboardControls();
    }
    loadVoiceConfig();
  }

  window.omnispaceVoice = {
    init,
    loadVoiceConfig,
    loadVoiceAudit,
    syncFromState,
    executeVoiceCommand,
    togglePushToTalk,
    toggleWakeWordMode,
    speakText,
    stopSpeaking,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
