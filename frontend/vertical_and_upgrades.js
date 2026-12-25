/* OmniSpace Phase 1 (Vertical Blueprint Hydration) + Phase 2 (Upgrades 1-5) UI Controller */
(() => {
  const $ = (id) => document.getElementById(id);

  let activeVerticalProfile = null;
  let sseSource = null;
  let sseRetryMs = 1200;
  let sseTenant = null;

  function currentTenant() {
    return ($("tenantSelect") && $("tenantSelect").value) || "horizon-univ";
  }

  function currentRole() {
    return ($("roleSelect") && $("roleSelect").value) || "CENTRAL_ADMIN";
  }

  function esc(val) {
    return String(val ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { raw: text };
    }
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    return data;
  }

  function setOutput(id, obj) {
    const el = $(id);
    if (!el) return;
    el.textContent = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2);
    el.classList.remove("hidden");
  }

  // ------------------------------------------------------------------
  // PHASE 1: Dynamic Frontend Hydration from /api/v1/org/{tenant_id}/vertical-profile
  // ------------------------------------------------------------------
  function applyVerticalHydration(profile) {
    activeVerticalProfile = profile;
    const bp = profile.blueprint || profile;
    const term = bp.terminology || {};

    // Update topbar badge
    const vBadge = $("verticalActiveBadge");
    if (vBadge) {
      vBadge.textContent = `Vertical: ${bp.display_name || profile.vertical_id}`;
    }

    // Update vertical selector
    const vSel = $("voVerticalSelect");
    if (vSel && vSel.value !== profile.vertical_id) {
      vSel.value = profile.vertical_id;
    }

    // Relabel & show/hide tabs dynamically
    const hiddenSet = new Set(bp.hidden_tabs || []);
    const tabBtns = document.querySelectorAll("#phaseTabs .tab");
    tabBtns.forEach((btn) => {
      const tid = btn.getAttribute("data-tab");
      if (!tid || tid === "tab-vertical-ops" || tid === "tab-command" || tid === "tab-governance") {
        btn.style.display = "";
      } else {
        btn.style.display = hiddenSet.has(tid) ? "none" : "";
      }
      if (tid === "tab-scheduler" && term.tab_scheduler_title) {
        const strong = btn.querySelector("strong");
        if (strong) strong.textContent = term.tab_scheduler_title;
      }
      if (tid === "tab-assets" && term.tab_assets_title) {
        const strong = btn.querySelector("strong");
        if (strong) strong.textContent = term.tab_assets_title;
      }
    });

    // Update role dropdown option labels to match org vertical while preserving backend role values
    const roleSelect = $("roleSelect");
    if (roleSelect && Array.isArray(bp.default_roles)) {
      const mapByCode = {};
      bp.default_roles.forEach((r) => {
        if (r.code && !mapByCode[r.code]) mapByCode[r.code] = r.label || r.title;
      });
      Array.from(roleSelect.options).forEach((opt) => {
        if (mapByCode[opt.value]) {
          opt.textContent = mapByCode[opt.value];
        }
      });
    }

    // Non-dismissible High-Rise Statutory Refuge-Floor Emergency Overlay
    const refugeBanner = $("highRiseRefugeBanner");
    if (refugeBanner) {
      const rules = bp.safeguard_rules || {};
      const mandatory = Boolean(rules.mandatory_non_dismissible_refuge_overlay || rules.mandatory_refuge_floor_overlay);
      if (mandatory) {
        refugeBanner.classList.remove("hidden");
        refugeBanner.innerHTML =
          `<strong>STATUTORY HIGH-RISE SAFETY OVERLAY (NON-DISMISSIBLE):</strong> ${esc(rules.refuge_floor_notice || "Refuge Floors & Fire Stair Cores are pinned across 2D/3D Digital Twins.")}`;
      } else {
        refugeBanner.classList.add("hidden");
      }
    }

    // Render Vertical Summary, KPI Cards, Suggested Roles, and 3D Legend Icons
    const summaryEl = $("voVerticalSummary");
    if (summaryEl) {
      const rolesHtml = (bp.default_roles || [])
        .map((r) => `<span class="badge OCCUPIED" style="margin:2px">${esc(r.label || r.title)}</span>`)
        .join(" ");
      const customHtml = (bp.suggested_custom_roles || [])
        .map((r) => `<span class="badge AVAILABLE" style="margin:2px">${esc(r.name)}</span>`)
        .join(" ");
      const legendHtml = Object.entries(bp.legend_icons_3d || {})
        .map(([k, v]) => `<span class="badge" style="margin:2px;background:#0f172a;border:1px solid #334155">${esc(k)}: ${esc(v)}</span>`)
        .join(" ");
      const kpiHtml = (bp.kpi_cards || [])
        .map((c) => `<div style="padding:8px 10px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><strong>${esc(c.label)}</strong><div class="muted" style="font-size:0.75rem">${esc(c.key || c.metric || "")}</div></div>`)
        .join("");

      summaryEl.innerHTML = `
        <div style="margin-bottom:8px"><strong>Active Vertical:</strong> ${esc(bp.display_name || profile.vertical_id)} (<code>${esc(profile.vertical_id)}</code>)</div>
        <div style="margin-bottom:8px"><strong>Terminology:</strong> Spaces → <em>${esc(term.space_plural || "Spaces")}</em> • Occupants → <em>${esc(term.occupant_plural || "Occupants")}</em> • Bookings → <em>${esc(term.booking_label || "Bookings")}</em> • Tickets → <em>${esc(term.ticket_label || "Tickets")}</em></div>
        <div style="margin-bottom:8px"><strong>Auto-Assigned Roles:</strong><br/>${rolesHtml}</div>
        <div style="margin-bottom:8px"><strong>Pre-Seeded Custom Role Templates (8-Level Conflict Validated):</strong><br/>${customHtml}</div>
        <div style="margin-bottom:8px"><strong>3D Digital Twin Legend Icons:</strong><br/>${legendHtml}</div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px;margin-top:8px">${kpiHtml}</div>
      `;
    }

    // Refresh 3D architectural model so building rooms & washrooms match the active vertical
    if (typeof window.refreshOmniSpace3D === "function") {
      window.refreshOmniSpace3D();
    }
  }

  async function loadVerticalProfile() {
    try {
      const profile = await api(`/api/v1/org/${encodeURIComponent(currentTenant())}/vertical-profile`);
      applyVerticalHydration(profile);
    } catch (err) {
      console.warn("Vertical profile hydration skipped:", err);
    }
  }

  // ------------------------------------------------------------------
  // UPGRADE 1: Live Tenant-Isolated SSE + Native Chrome Cross-Tab Sync
  // ------------------------------------------------------------------
  const CROSS_TAB_CHANNEL = "omnispace_live_sync_v1";
  const CROSS_TAB_STORAGE_KEY = "omnispace_live_sync_pulse";
  const TAB_INSTANCE_ID = `tab-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const seenCrossTabNonces = new Set();
  let crossTabChannel = null;
  let sharedRefreshTimer = null;
  let sharedNeeds3DRefresh = false;

  function scheduleLiveRefresh(needs3D) {
    if (needs3D) sharedNeeds3DRefresh = true;
    if (sharedRefreshTimer) clearTimeout(sharedRefreshTimer);
    sharedRefreshTimer = setTimeout(() => {
      const run3D = sharedNeeds3DRefresh;
      sharedNeeds3DRefresh = false;
      sharedRefreshTimer = null;
      if (typeof window.refreshOmniSpaceState === "function") {
        window.refreshOmniSpaceState();
      }
      if (run3D && typeof window.refreshOmniSpace3D === "function") {
        window.refreshOmniSpace3D();
      }
    }, 120);
  }

  function handleCrossTabPulse(msg) {
    if (!msg || msg.origin === TAB_INSTANCE_ID) return;
    if (msg.tenant_id && msg.tenant_id !== currentTenant()) return;
    const nonce = String(msg.nonce || "");
    const evtKey = msg.event_id ? `evt:${msg.event_id}` : "";
    if ((nonce && seenCrossTabNonces.has(nonce)) || (evtKey && seenCrossTabNonces.has(evtKey))) return;
    if (nonce) seenCrossTabNonces.add(nonce);
    if (evtKey) seenCrossTabNonces.add(evtKey);
    while (seenCrossTabNonces.size > 300) {
      const first = seenCrossTabNonces.values().next().value;
      if (first) seenCrossTabNonces.delete(first);
      else break;
    }
    scheduleLiveRefresh(true);
  }

  function notifyOmniSpaceCrossTab(tenantId, eventType, spaceId = null, eventId = null) {
    const nonce = `${TAB_INSTANCE_ID}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const payload = {
      tenant_id: tenantId || currentTenant(),
      event_type: eventType || "STATE_UPDATED",
      space_id: spaceId || null,
      event_id: eventId || null,
      origin: TAB_INSTANCE_ID,
      nonce,
      ts: Date.now(),
    };
    seenCrossTabNonces.add(nonce);
    if (eventId) seenCrossTabNonces.add(`evt:${eventId}`);
    try {
      if (crossTabChannel) crossTabChannel.postMessage(payload);
    } catch {
      // ignore BroadcastChannel errors
    }
    try {
      localStorage.setItem(CROSS_TAB_STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // ignore storage quota/privacy mode errors
    }
  }
  window.notifyOmniSpaceCrossTab = notifyOmniSpaceCrossTab;

  if (typeof BroadcastChannel !== "undefined") {
    try {
      crossTabChannel = new BroadcastChannel(CROSS_TAB_CHANNEL);
      crossTabChannel.onmessage = (ev) => handleCrossTabPulse(ev.data);
    } catch {
      crossTabChannel = null;
    }
  }
  window.addEventListener("storage", (ev) => {
    if (ev.key !== CROSS_TAB_STORAGE_KEY || !ev.newValue) return;
    try {
      handleCrossTabPulse(JSON.parse(ev.newValue));
    } catch {
      // ignore malformed storage value
    }
  });
  function isSignedOutGateActive() {
    const notice = $("signInNotice");
    return Boolean(notice && !notice.classList.contains("hidden"));
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      if (isSignedOutGateActive()) return;
      scheduleLiveRefresh(true);
      if (!sseSource || sseSource.readyState === EventSource.CLOSED) {
        connectTenantSSE(currentTenant());
      }
    }
  });

  function connectTenantSSE(tenantId) {
    if (isSignedOutGateActive()) {
      if (sseSource) {
        sseSource.close();
        sseSource = null;
      }
      return;
    }
    if (sseSource && sseTenant === tenantId && sseSource.readyState !== EventSource.CLOSED) {
      return;
    }
    if (sseSource) {
      sseSource.close();
      sseSource = null;
    }
    sseTenant = tenantId;
    const badge = $("sseLiveBadge");
    try {
      sseSource = new EventSource(`/api/v1/stream/${encodeURIComponent(tenantId)}`);
      sseSource.onopen = () => {
        sseRetryMs = 1200;
        if (badge) {
          badge.textContent = "Live SSE: Connected";
          badge.className = "badge AVAILABLE";
        }
      };
      const SPATIAL_REFRESH_EVENTS = new Set([
        "QR_CHECK_IN", "QR_CLAIM_ADHOC", "EARLY_RELEASE", "QR_EARLY_RELEASE", "QR_ACTION",
        "IOT_WEBHOOK", "GHOST_EVALUATION", "GHOST_ROOM_RELEASED",
        "WIFI_SNMP_BATCH_INGESTED", "SCHEDULE_BOOKED", "HIERARCHY_CASCADE",
        "GRID_SPACE_PUBLISHED", "SPATIAL_LAYOUT_PUBLISHED",
        "ARCHITECTURAL_UNIT_ADDED", "WORK_ORDER_CREATED",
        "WORK_ORDER_RESOLVED", "ROOM_TURNOVER_COMPLETE", "BMS_THROTTLE_EXECUTED",
      ]);
      const seenSseIds = window.__omnispaceSeenSseIds || (window.__omnispaceSeenSseIds = new Set());
      const onLiveEvt = (ev) => {
        try {
          const parsed = JSON.parse(ev.data);
          if (parsed.event_type === "HEARTBEAT" || parsed.event_type === "STREAM_CONNECTED") return;
          const dedupKey = String(parsed.id || ev.lastEventId || `${parsed.event_type}:${parsed.timestamp || ""}:${JSON.stringify(parsed.payload || {})}`);
          if (seenSseIds.has(dedupKey)) return;
          seenSseIds.add(dedupKey);
          if (seenSseIds.size > 400) {
            const firstKey = seenSseIds.values().next().value;
            if (firstKey) seenSseIds.delete(firstKey);
          }
          const liveBox = $("voSseFeed");
          if (liveBox) {
            const row = document.createElement("div");
            row.dataset.eventId = dedupKey;
            row.style.cssText = "padding:6px 8px;border-bottom:1px solid #1e293b;font-size:0.78rem";
            row.innerHTML = `<strong>${esc(parsed.event_type)}</strong> <span class="muted">${esc((parsed.timestamp || "").slice(11, 19))}</span> — <code>${esc(JSON.stringify(parsed.payload || {}).slice(0, 120))}</code>`;
            liveBox.prepend(row);
            while (liveBox.children.length > 20) liveBox.removeChild(liveBox.lastChild);
          }
          const isSpatial = SPATIAL_REFRESH_EVENTS.has(parsed.event_type);
          scheduleLiveRefresh(isSpatial);
          if (isSpatial) {
            const evSpaceId = parsed.space_id || (parsed.payload && parsed.payload.space_id) || null;
            notifyOmniSpaceCrossTab(tenantId, parsed.event_type, evSpaceId, dedupKey);
          }
        } catch {
          // ignore parse noise
        }
      };
      sseSource.onmessage = onLiveEvt;
      [
        "QR_CHECK_IN", "QR_CLAIM_ADHOC", "EARLY_RELEASE", "QR_EARLY_RELEASE", "QR_ACTION",
        "IOT_WEBHOOK", "GHOST_EVALUATION", "GHOST_ROOM_RELEASED",
        "WIFI_SNMP_BATCH_INGESTED", "SCHEDULE_BOOKED", "HIERARCHY_CASCADE",
        "GRID_SPACE_PUBLISHED", "SPATIAL_LAYOUT_PUBLISHED",
        "ARCHITECTURAL_UNIT_ADDED", "WORK_ORDER_CREATED",
        "WORK_ORDER_RESOLVED", "ROOM_TURNOVER_COMPLETE", "BMS_THROTTLE_EXECUTED",
        "GATEPASS_CREATED", "GATEPASS_APPROVED", "GATEPASS_REVOKED",
        "GATEPASS_EXPIRED", "GATEPASS_SCANNED", "GATE_CAPACITY_ALERT",
        "PARKING_CAPACITY_ALERT", "SLA_ESCALATION_ALERT",
        "SUSTAINABILITY_SAVINGS_LOGGED", "VERTICAL_PROFILE_UPDATED",
      ].forEach((evName) => sseSource.addEventListener(evName, onLiveEvt));

      sseSource.onerror = () => {
        if (sseSource) sseSource.close();
        sseSource = null;
        if (isSignedOutGateActive() || document.body.classList.contains("institution-closed")) {
          if (badge && isSignedOutGateActive()) {
            badge.textContent = "Live SSE: Sign in required";
            badge.className = "badge WARNING";
          }
          return;
        }
        // The feed may have ended because the institution took back access; this shows the right screen.
        if (window.platformAccess?.isPlatform()) window.refreshOmniSpaceState?.();
        if (badge) {
          badge.textContent = "Live SSE: Reconnecting...";
          badge.className = "badge WARNING";
        }
        const delay = sseRetryMs;
        sseRetryMs = Math.min(sseRetryMs * 2, 30000);
        setTimeout(() => {
          if (!isSignedOutGateActive() && currentTenant() === tenantId) connectTenantSSE(tenantId);
        }, delay);
      };
    } catch {
      if (badge) badge.textContent = "Live SSE: Offline";
    }
  }

  // ------------------------------------------------------------------
  // UPGRADE 2, 3, 4, 5: Load Operations Console Data
  // ------------------------------------------------------------------
  async function loadGatepasses() {
    const tid = currentTenant();
    const data = await api(`/api/v1/gatepasses/${encodeURIComponent(tid)}`);
    const tel = data.telemetry || {};
    const telBox = $("voGateTelemetry");
    if (telBox) {
      const gates = Object.values(tel.gates || {}).map(
        (g) => `<span class="badge AVAILABLE" style="margin:2px">${esc(g.label)}: ${esc(g.active_visitor_count)}/${esc(g.gate_capacity)}</span>`
      ).join(" ");
      const bays = Object.values(tel.parking_bays || {}).map(
        (b) => `<span class="badge OCCUPIED" style="margin:2px">${esc(b.label)}: ${esc(b.occupied_slots)}/${esc(b.total_slots)}</span>`
      ).join(" ");
      telBox.innerHTML = `<div><strong>Zero-PII Gate Headcounts:</strong> ${gates}</div><div style="margin-top:6px"><strong>Parking Bays:</strong> ${bays}</div>`;
    }
    const list = $("voGatepassList");
    if (list) {
      const rows = data.gatepasses || [];
      list.innerHTML = rows.length
        ? rows.map((p) => `
            <div style="padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
              <div>
                <strong>${esc(p.visitor_badge_ref)}</strong> <span class="badge ${p.status === "checked_in" ? "AVAILABLE" : "OCCUPIED"}">${esc(p.status)}</span>
                <div class="muted" style="font-size:0.74rem">${esc(p.pass_type)} • Gate: ${esc(p.gate_id)} • Valid until: ${esc((p.valid_until || "").slice(0, 16))}</div>
                <code style="font-size:0.7rem">${esc(p.qr_token)}</code>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                ${p.status === "requested" ? `<button class="btn secondary" data-gp-approve="${esc(p.pass_id)}" style="padding:4px 8px;font-size:0.72rem">Approve</button>` : ""}
                ${p.status === "approved" ? `<button class="btn primary" data-gp-scan="${esc(p.qr_token)}" data-gp-act="CHECK_IN" style="padding:4px 8px;font-size:0.72rem">Scan Check-In</button>` : ""}
                ${p.status === "checked_in" ? `<button class="btn" data-gp-scan="${esc(p.qr_token)}" data-gp-act="CHECK_OUT" style="padding:4px 8px;font-size:0.72rem">Scan Check-Out</button>` : ""}
                <a class="btn" href="/api/v1/gatepasses/${encodeURIComponent(tid)}/${encodeURIComponent(p.pass_id)}/qr.png" target="_blank" style="padding:4px 8px;font-size:0.72rem;text-decoration:none">QR PNG</a>
              </div>
            </div>
          `).join("")
        : `<div class="muted">No visitor/contractor/delivery gatepasses yet. Create one below.</div>`;
    }
  }

  async function loadSlaAndRoster() {
    const tid = currentTenant();
    const [pol, roster] = await Promise.all([
      api(`/api/v1/sla/${encodeURIComponent(tid)}/policy`),
      api(`/api/v1/sla/${encodeURIComponent(tid)}/roster`),
    ]);
    const box = $("voRosterBox");
    if (box) {
      const sup = roster.primary_supervisor;
      const timers = Object.entries(pol.timers_minutes || {})
        .slice(0, 6)
        .map(([k, v]) => `<span class="badge WARNING" style="margin:2px">${esc(k)}: ${esc(v)}m</span>`)
        .join(" ");
      box.innerHTML = `
        <div><strong>On-Duty Shift Supervisor:</strong> ${sup ? `${esc(sup.person_name)} (${esc(sup.role_title)}, ${esc(sup.start_hour)}:00–${esc(sup.end_hour)}:00)` : "None"}</div>
        <div style="margin-top:6px"><strong>Active SLA Timers:</strong><br/>${timers}</div>
      `;
    }
  }

  async function loadSustainability() {
    const tid = currentTenant();
    const data = await api(`/api/v1/sustainability/${encodeURIComponent(tid)}/dashboard`);
    const box = $("voEsgSummary");
    if (box && data.totals) {
      const t = data.totals;
      const locked = (data.hard_locked_critical_zones || [])
        .map((s) => `<span class="badge MAINTENANCE_ACTIVE" style="margin:2px">LOCKED: ${esc(s.code)} (${esc(s.type)})</span>`)
        .join(" ");
      box.innerHTML = `
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px;margin-bottom:8px">
          <div style="padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><div class="muted" style="font-size:0.72rem">Logged kWh Saved</div><strong>${esc(t.logged_kwh_saved)} kWh</strong></div>
          <div style="padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><div class="muted" style="font-size:0.72rem">CO₂ Avoided</div><strong>${esc(t.logged_co2_avoided_kg)} kg</strong></div>
          <div style="padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><div class="muted" style="font-size:0.72rem">Live Shaveable Peak</div><strong>${esc(t.live_throttleable_peak_kw)} kW</strong></div>
          <div style="padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><div class="muted" style="font-size:0.72rem">Est. Monthly ROI</div><strong>₹${esc(t.estimated_monthly_cost_saved_inr)}</strong></div>
        </div>
        <div><strong>Hard BMS Protected Zones (Never Throttled):</strong><br/>${locked || "None"}</div>
      `;
    }
  }

  async function refreshAllVerticalOps() {
    if (isSignedOutGateActive()) return;
    await loadVerticalProfile();
    connectTenantSSE(currentTenant());
    try {
      await Promise.all([loadGatepasses(), loadSlaAndRoster(), loadSustainability()]);
    } catch (err) {
      console.warn("Vertical ops load:", err);
    }
  }

  // ------------------------------------------------------------------
  // Event Wiring
  // ------------------------------------------------------------------
  function bindEvents() {
    const tenantSel = $("tenantSelect");
    if (tenantSel) {
      tenantSel.addEventListener("change", () => setTimeout(refreshAllVerticalOps, 120));
    }

    const btnSaveVertical = $("btnVoApplyVertical");
    if (btnSaveVertical) {
      btnSaveVertical.addEventListener("click", async () => {
        try {
          const vid = $("voVerticalSelect").value;
          const res = await api(`/api/v1/org/${encodeURIComponent(currentTenant())}/vertical-profile`, {
            method: "PATCH",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              vertical_id: vid,
              auto_seed_custom_roles: true,
            }),
          });
          applyVerticalHydration(res);
          if (typeof window.loadGovernanceView === "function") {
            await window.loadGovernanceView();
          }
          setOutput("voVerticalOutput", {
            vertical_id: res.vertical_id,
            display_name: res.display_name,
            seeded_custom_roles: res.seeded_custom_roles,
            safeguard_rules: res.safeguard_rules,
          });
        } catch (err) {
          setOutput("voVerticalOutput", `Error: ${err.message}`);
        }
      });
    }

    const gpForm = $("voGatepassForm");
    if (gpForm) {
      gpForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(gpForm);
        try {
          const res = await api(`/api/v1/gatepasses/${encodeURIComponent(currentTenant())}`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              visitor_label: fd.get("visitor_label"),
              pass_type: fd.get("pass_type"),
              host_label: fd.get("host_label"),
              gate_id: fd.get("gate_id") || "MAIN_GATE",
              parking_bay_id: fd.get("parking_bay_id") || null,
              valid_minutes: Number(fd.get("valid_minutes") || 120),
              auto_approve: false,
            }),
          });
          setOutput("voGatepassOutput", res);
          gpForm.reset();
          await loadGatepasses();
        } catch (err) {
          setOutput("voGatepassOutput", `Error: ${err.message}`);
        }
      });
    }

    const gpList = $("voGatepassList");
    if (gpList) {
      gpList.addEventListener("click", async (e) => {
        const approveId = e.target.getAttribute("data-gp-approve");
        const scanTok = e.target.getAttribute("data-gp-scan");
        const scanAct = e.target.getAttribute("data-gp-act");
        try {
          if (approveId) {
            const out = await api(`/api/v1/gatepasses/${encodeURIComponent(currentTenant())}/${encodeURIComponent(approveId)}/approve`, {
              method: "POST",
              body: JSON.stringify({ tenant_id: currentTenant(), role: currentRole(), approver: currentRole() }),
            });
            setOutput("voGatepassOutput", out);
            await loadGatepasses();
          } else if (scanTok) {
            const out = await api(`/api/v1/gatepasses/${encodeURIComponent(currentTenant())}/scan`, {
              method: "POST",
              body: JSON.stringify({ tenant_id: currentTenant(), qr_token: scanTok, action: scanAct || "CHECK_IN" }),
            });
            setOutput("voGatepassOutput", out);
            await loadGatepasses();
          }
        } catch (err) {
          setOutput("voGatepassOutput", `Error: ${err.message}`);
        }
      });
    }

    const btnWatchdog = $("btnVoRunSlaWatchdog");
    if (btnWatchdog) {
      btnWatchdog.addEventListener("click", async () => {
        try {
          const out = await api(`/api/v1/sla/${encodeURIComponent(currentTenant())}/watchdog`, { method: "POST" });
          setOutput("voSlaOutput", out);
        } catch (err) {
          setOutput("voSlaOutput", `Error: ${err.message}`);
        }
      });
    }

    const btnLogEsg = $("btnVoLogEsg");
    if (btnLogEsg) {
      btnLogEsg.addEventListener("click", async () => {
        try {
          const spId = $("voEsgSpaceInput").value.trim() || "sp-sh201";
          const out = await api(`/api/v1/sustainability/${encodeURIComponent(currentTenant())}/record`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              space_id: spId,
              idle_hours: 2.0,
            }),
          });
          setOutput("voEsgOutput", out);
          await loadSustainability();
        } catch (err) {
          setOutput("voEsgOutput", `Error: ${err.message}`);
        }
      });
    }

    const btnOpenKiosk = $("btnVoOpenKiosk");
    if (btnOpenKiosk) {
      btnOpenKiosk.addEventListener("click", () => {
        const spId = ($("voKioskSpaceInput") && $("voKioskSpaceInput").value.trim()) || "sp-lh204";
        window.open(`/kiosk/${encodeURIComponent(currentTenant())}/${encodeURIComponent(spId)}`, "_blank");
      });
    }

    // Stage 6: Automated DB Snapshot & Restore Verifier
    const btnSnap = $("btnS6CreateSnapshot");
    if (btnSnap) {
      btnSnap.addEventListener("click", async () => {
        try {
          const res = await api("/api/v1/ops/db-snapshot", {
            method: "POST",
            body: JSON.stringify({ role: currentRole(), label: "ui_manual" }),
          });
          setOutput("s6BackupOutput", res);
        } catch (err) {
          setOutput("s6BackupOutput", `Error: ${err.message}`);
        }
      });
    }
    const btnVerify = $("btnS6VerifyRestore");
    if (btnVerify) {
      btnVerify.addEventListener("click", async () => {
        try {
          const res = await api("/api/v1/ops/db-verify-restore", {
            method: "POST",
            body: JSON.stringify({ role: currentRole() }),
          });
          setOutput("s6BackupOutput", res);
        } catch (err) {
          setOutput("s6BackupOutput", `Error: ${err.message}`);
        }
      });
    }
    const btnSec = $("btnS6SecurityStatus");
    if (btnSec) {
      btnSec.addEventListener("click", async () => {
        try {
          const res = await api("/api/v1/ops/security-status");
          setOutput("s6BackupOutput", res);
        } catch (err) {
          setOutput("s6BackupOutput", `Error: ${err.message}`);
        }
      });
    }

    // Stage 6: Outbound Notification Dispatch Channels
    const ntfForm = $("s6NotifyConfigForm");
    if (ntfForm) {
      ntfForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(ntfForm);
        const whUrl = String(fd.get("webhook_url") || "").trim();
        const smtpHost = String(fd.get("smtp_host") || "").trim();
        const toEmails = String(fd.get("to_emails") || "").split(",").map((s) => s.trim()).filter(Boolean);
        const waUrl = String(fd.get("whatsapp_url") || "").trim();
        try {
          const res = await api(`/api/v1/notifications/${encodeURIComponent(currentTenant())}/config`, {
            method: "PUT",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              enabled: true,
              webhook: { enabled: Boolean(whUrl), url: whUrl, signing_secret: String(fd.get("webhook_secret") || "") },
              email: { enabled: Boolean(smtpHost && toEmails.length), smtp_host: smtpHost, to_emails: toEmails },
              whatsapp: { enabled: Boolean(waUrl), api_url: waUrl, recipient_id: String(fd.get("whatsapp_recipient") || "") },
            }),
          });
          setOutput("s6NotifyOutput", res);
        } catch (err) {
          setOutput("s6NotifyOutput", `Error: ${err.message}`);
        }
      });
    }
    const btnTestNtf = $("btnS6TestNotify");
    if (btnTestNtf) {
      btnTestNtf.addEventListener("click", async () => {
        try {
          const res = await api(`/api/v1/notifications/${encodeURIComponent(currentTenant())}/test`, {
            method: "POST",
            body: JSON.stringify({ tenant_id: currentTenant(), role: currentRole() }),
          });
          setOutput("s6NotifyOutput", res);
        } catch (err) {
          setOutput("s6NotifyOutput", `Error: ${err.message}`);
        }
      });
    }
    const btnLogNtf = $("btnS6LoadNotifyLog");
    if (btnLogNtf) {
      btnLogNtf.addEventListener("click", async () => {
        try {
          const res = await api(`/api/v1/notifications/${encodeURIComponent(currentTenant())}/log?tenant_id=${encodeURIComponent(currentTenant())}&role=${encodeURIComponent(currentRole())}`);
          setOutput("s6NotifyOutput", res);
        } catch (err) {
          setOutput("s6NotifyOutput", `Error: ${err.message}`);
        }
      });
    }
  }

  // Register lightweight Service Worker for offline-first PWA shell
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  }

  window.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    refreshAllVerticalOps();
  });
})();
