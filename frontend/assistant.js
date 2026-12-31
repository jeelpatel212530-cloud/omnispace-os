/*
 * Assistant and energy: questions in words, empty rooms that use power, what the timetable could do better, and the
 * overview for an emergency. The settings of the voice assistant are filled in by voice_assistant.js.
 */
(() => {
  const TAB = "tab-ai";

  async function draw() {
    const { ai_copilot: ai, active_org: org, spaces } = state.data;
    const service = ai.services.find((s) => s.choice === org.ai_copilot_mode);
    $("geminiStatusBadge").textContent = org.ai_copilot_mode === "COPILOT_DISABLED" ? "Switched off by your admin" : org.ai_copilot_mode === "LOCAL_LLM" ? (ai.local.working ? `Answers with ${ai.local.model}, on your own server` : "The model does not answer, so from your own data")
      : service?.configured ? `Answers with ${service.title}` : "Answers from your own data";
    const outside = [org.ai_copilot_mode, org.ai_stand_in].map((choice) => ai.services.find((s) => s.choice === choice && s.configured)?.title).filter(Boolean);
    $("askOutside").classList.toggle("hidden", !outside.length || org.ai_copilot_mode === "COPILOT_DISABLED");
    $("askOutside").textContent = `Open questions about rooms may go to ${outside.join(" or ")} on the internet. Questions that may be about a person stay here.`;
    const first = spaces[0]?.code;
    const asks = ["Which rooms are free now?", "Find a room for 40 people", first && `Directions to ${first}`, may("takeAttendance") && "Take attendance", may("myAttendance") && "What is my attendance?", may("energy") && "Give me a campus overview", may("advice") && "Which rooms are booked but not used?"].filter(Boolean);
    fill("askChips", asks.map((text) => `<button type="button" class="pill" data-act="askThis" data-text="${esc(text)}">${esc(text)}</button>`).join(""));
    drawDocuments().catch((err) => toast(err.message, true));
    if (first) $("voiceDirChip").dataset.voiceCmd = `Hey OmniSpace, directions to ${first}`;
    if (!may("energy")) return;
    fillSelect("savingRoom", roomOptions(spaces.filter((s) => !s.bms_exclusion_zone)));
    const [board, bms] = await Promise.all([api(`/api/v1/sustainability/${here()}/dashboard`), api(`/api/v1/bms/evaluate?tenant_id=${here()}`)]);
    const { recorded_idle_hours: hours, logged_kwh_saved: kwh, logged_co2_avoided_kg: co2 } = board.totals;
    const known = (n) => n !== undefined && n !== null;
    fill("energyMessage", hours ? "" : esc(board.message || ""));
    fill("voEsgSummary", !hours ? "" : [[hours, "h", "Rooms were off"], [kwh, "kWh", "Saved"], [co2, "kg", "CO₂ not emitted"]].filter(([n]) => known(n))
      .map(([n, unit, text]) => `<div class="fact-tile"><span class="muted">${esc(text)}</span><strong>${esc(Number(n).toLocaleString("en-IN"))} ${unit}</strong></div>`).join(""));
    const locked = board.hard_locked_critical_zones || [];
    fill("energyProtected", locked.length ? `Never turned down: ${locked.map((s) => esc(s.code)).join(", ")}.` : "");
    const rooms = bms.rooms || [];
    fill("bmsRooms", `<p>${esc(bms.summary || "")}</p>${rooms.length ? `<ul class="rows scroll">${rooms.map((r) => `<li><div><strong>${esc(r.room_code)}</strong><div class="muted">${esc(r.note || words(r.status))}</div></div></li>`).join("")}</ul>` : ""}`);
    const allowed = bms.bms_mode === "AUTOMATED_THROTTLE";
    $("bmsMode").textContent = allowed ? "Staff may turn down empty rooms from here." : "OmniSpace only gives advice. It does not switch anything.";
    $("btnUnlockBms").classList.toggle("hidden", allowed);
    $("btnLockBms").classList.toggle("hidden", !allowed);
    const empty = spaces.filter((s) => s.bms_relay_id && s.live_state === "AVAILABLE" && !s.bms_exclusion_zone);
    fillSelect("energyRoom", empty.map((s) => [s.space_id, `${s.code}, ${s.name}`]));
    $("turnDownBox").classList.toggle("hidden", !allowed || !empty.length);
  }

  $("voiceConfigCard").addEventListener("toggle", (e) => { if (e.target.open) loadVoice().catch((err) => toast(err.message, true)); });

  // ---- questions -----------------------------------------------------------------
  function note(text, who, extra = "") {
    const el = document.createElement("div");
    el.className = `msg ${who}`;
    el.textContent = text;
    if (extra) el.insertAdjacentHTML("beforeend", extra);
    $("chatHistory").append(el);
    el.scrollIntoView({ block: "nearest" });
    return el;
  }
  async function askAssistant(prompt, confirms = null) {
    note(prompt, "user");
    const waiting = note("One moment...", "bot");
    try {
      const res = await send("POST", "/api/v1/copilot/chat", { prompt, space_id_context: state.selectedSpaceId || null, confirms });
      waiting.textContent = res.response;
      if (res.changed) refreshState();
      const by = state.data.ai_copilot.services.find((s) => s.id === res.llm_provider);
      if (by) waiting.insertAdjacentHTML("beforeend", `<div class="muted small">Written by ${esc(by.title)}</div>`);
      if (res.sources?.length) waiting.insertAdjacentHTML("beforeend", `<div class="muted small">From: ${esc(res.sources.join("; "))}</div>`);
      if (res.suggestion) waiting.insertAdjacentHTML("beforeend", `<div class="inline-actions"><button type="button" class="btn small" data-act="askThis" data-text="${esc(res.suggestion)}">${esc(res.suggestion)}</button></div>`);
      if (res.confirms) waiting.insertAdjacentHTML("beforeend", ` <div class="inline-actions"><button type="button" class="btn small" data-act="askThis" data-text="Yes" data-confirms="${esc(res.confirms)}">Yes, do it</button></div>`);
      if (res.ui_action?.type === "open_class") waiting.insertAdjacentHTML("beforeend", ` <button type="button" class="btn small" data-act="openClassFromChat" data-id="${esc(res.ui_action.event_id)}" data-group="${esc(res.ui_action.group_id)}">Open the list</button>`);
      if (res.ui_action?.type === "open_branch") waiting.insertAdjacentHTML("beforeend", ` <button type="button" class="btn small" data-act="openBranch" data-id="${esc(res.ui_action.tenant_id)}" data-name="${esc(res.ui_action.name)}">Open ${esc(res.ui_action.name)}</button>`);
      if (res.ui_action?.type === "start_task") waiting.insertAdjacentHTML("beforeend", ` <div class="inline-actions"><button type="button" class="btn small primary" data-act="startTask" data-text="${esc(res.ui_action.text)}">Start the task</button></div>`);
      if (res.ui_action?.type === "change_3d") waiting.insertAdjacentHTML("beforeend", ` <div class="inline-actions"><button type="button" class="btn small primary" data-act="tryInside" data-building="${esc(res.ui_action.building_id)}" data-text="${esc(res.ui_action.text)}">Try it in 3D</button></div>`);
      if (res.needs_answer) $("chatPrompt").focus();
    } catch (err) {
      waiting.textContent = err.message;
      waiting.classList.add("is-error");
    }
    waiting.scrollIntoView({ block: "nearest" });
  }
  onSubmit("chatForm", async (f, form) => { form.reset(); await askAssistant(f.prompt); $("chatPrompt").focus(); });
  actions.openClassFromChat = ({ id, group }) => window.openClassAttendance(id, group);
  actions.askThis = ({ text, confirms }) => askAssistant(text, confirms || null);

  // ---- documents it answers from ------------------------------------------------------
  async function drawDocuments() {
    if (!may("documents")) return;
    const { documents, reads_meaning: meaning } = await api(`/api/v1/knowledge/${here()}`);
    $("documentsCard").classList.toggle("hidden", !documents.length && !may("addDocuments"));
    fill("documentList", documents.map((d) => `<li><div><strong>${esc(d.name)}</strong> ${d.audience === "STAFF" ? '<span class="badge plain">Staff only</span>' : ""}
      <div class="muted">${esc([d.pages && plural(d.pages, "page"), `added ${when(d.added_at)}`].filter(Boolean).join(" · "))}</div></div>
      ${d.may_delete && may("addDocuments") ? `<button type="button" class="btn small danger" data-act="deleteDocument" data-id="${esc(d.doc_id)}" data-name="${esc(d.name)}">Delete</button>` : ""}</li>`).join("")
      || '<li class="muted">No documents yet.</li>');
    $("documentsHow").textContent = meaning ? "They are found by their words and by their meaning." : "They are found by their words.";
  }
  onSubmit("documentForm", async (f, form) => {
    const file = form.elements.file.files[0];
    const done = await api(`/api/v1/knowledge/${here()}`, { method: "POST", body: JSON.stringify({ file_name: file.name, file_base64: (await readFile(file, "readAsDataURL")).split(",").pop(), audience: f.audience }) });
    form.reset();
    await drawDocuments();
    return `${done.replaced ? "The newer version replaces the old one." : "Added."} ${done.note}`.trim();
  });
  actions.deleteDocument = async ({ id, name }) => {
    if (!await ask(`Delete ${name}?`, "The assistant can no longer answer from it.", "Delete it")) return undefined;
    await api(`/api/v1/knowledge/${here()}/${encodeURIComponent(id)}`, { method: "DELETE" });
    await drawDocuments();
    return "Deleted.";
  };

  // ---- energy -----------------------------------------------------------------------
  actions.turnDown = async () => {
    const sp = roomById($("energyRoom").value);
    if (!await ask(`Turn down ${sp.code} now?`, "Air conditioning goes to a saving temperature and lights are dimmed.", "Turn it down")) return undefined;
    const res = await api(withRole(`/api/v1/bms/spaces/${encodeURIComponent(sp.space_id)}/throttle`), { method: "POST" });
    showBox("bmsOutput", res.message || `The order for ${sp.code} was given.`);
    return changed();
  };
  actions.connectRoom = () => {
    const rooms = state.data.spaces.filter((s) => !s.bms_exclusion_zone);
    askForm("Connect a room", `<label class="full">Room <select name="space_id" id="deviceRoom" autofocus>${rooms.map((s) => `<option value="${esc(s.space_id)}">${esc(s.code)}, ${esc(s.name)}${s.bms_relay_id ? ` (${esc(s.bms_relay_id)})` : ""}</option>`).join("")}</select></label>
      <label class="full">Its number in the building control system <input name="device_id" maxlength="80" /></label><p class="muted full">Whoever looks after the air conditioning knows it. Leave it empty to disconnect the room.</p>`, "Save", async (f) => {
      await api(`/api/v1/bms/spaces/${encodeURIComponent(f.space_id)}/device`, { method: "PUT", body: JSON.stringify({ tenant_id: state.tenantId, device_id: f.device_id.trim() }) });
      return changed(`${roomById(f.space_id).code} is ${f.device_id.trim() ? "connected" : "not connected any more"}.`);
    });
  };
  actions.unlockEnergy = () => {
    askForm("Allow turning down empty rooms", `<p class="full">From then on, staff can turn down air conditioning and lights in empty rooms from here. Labs and other protected rooms are never touched.</p>
      <label class="full">Who checked the connection, and when? <input name="pilot_ref" required maxlength="120" autofocus placeholder="For example: checked by the electrical engineer on 12 January" /></label>`, "Allow it", async (f) => {
      await send("POST", "/api/v1/bms/unlock", { pilot_ref: f.pilot_ref });
      return changed("Allowed.");
    });
  };
  actions.lockEnergy = async () => {
    if (!await ask("Only give advice again?", "Nobody can turn rooms down from here until it is allowed again.", "Only give advice")) return undefined;
    await send("POST", "/api/v1/bms/lock");
    return changed("OmniSpace only gives advice now.");
  };
  onSubmit("savingForm", async (f, form) => {
    const kw = (value) => (value === "" ? null : Number(value));
    await send("POST", `/api/v1/sustainability/${here()}/record`, { space_id: f.space_id, idle_hours: Number(f.idle_hours), hvac_kw: kw(f.hvac_kw), lighting_kw: kw(f.lighting_kw) });
    form.reset();
    await draw();
    return "Written down.";
  });

  // ---- what could be better -------------------------------------------------------------
  actions.unusedRooms = async () => {
    const res = await api(`/api/v1/analytics/space-hoarding?tenant_id=${here()}`, { method: "POST" });
    const found = res.overflow_pool || [];
    showBox("analyticsOutput", { html: found.length
      ? `<p>These rooms are usually booked and empty at these hours. They are offered to others now:</p><ul>${found.map((b) => `<li><strong>${esc(b.room_code)}</strong>, ${esc(String(b.weekly_window).replace(" - ", "–"))}: empty on ${esc(b.idle_rate_pct)}% of ${esc(b.samples ?? "the")} days</li>`).join("")}</ul>`
      : "<p>No room is regularly booked and empty. This needs at least three days on which people checked in or sensors reported.</p>" });
  };
  actions.betterRooms = async () => {
    const { recommendations: found = [] } = await api(`/api/v1/analytics/right-sizing?tenant_id=${here()}`);
    showBox("analyticsOutput", { html: found.length ? `<ul>${found.map((r) => `<li>${esc(r.suggested_action)}</li>`).join("")}</ul>`
      : "<p>Nothing to suggest yet. This needs classes that ended early at least three times, or rooms that were counted on several days.</p>" });
  };

  // ---- emergency -----------------------------------------------------------------------------
  actions.emergency = async () => {
    const { statutory_disclaimer: warning } = await api("/api/v1/triage/disclaimer");
    const dialog = openDialog(`<h2>Before you look</h2><p>${esc(warning)}</p><div class="inline-actions">
      <button type="button" class="btn danger" data-act="showEmergency" data-close>I understand, show the rooms</button><button type="button" class="btn" data-close autofocus>Cancel</button></div>`, "Emergency overview");
    return dialog && undefined;
  };
  actions.showEmergency = async () => {
    const res = await api(withRole("/api/v1/triage/overlay?acknowledged=true"));
    showBox("triageOutput", { html: `<p class="muted">As of ${esc(clock(res.as_of || new Date()))}. “Unknown” means that nothing was measured: the room can be full.</p>
      <div class="table-wrap scroll tall"><table class="table"><thead><tr><th>Room</th><th>What is known</th></tr></thead><tbody>${res.rooms.map((r) => `<tr class="${r.recent_occupancy_signal ? "is-strong" : ""}">
        <td>${esc(r.room_code)}<div class="muted">${esc([r.building_name, r.floor_name].filter(Boolean).join(", "))}</div></td><td>${esc(r.summary || (r.recent_occupancy_signal ? "People seen" : "Unknown"))}</td></tr>`).join("")}</tbody></table></div>` });
  };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { $("chatHistory").textContent = ""; });
})();
