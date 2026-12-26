/*
 * Assistant and energy: questions in words, empty rooms that use power, what the timetable could do better, and the
 * overview for an emergency. The settings of the voice assistant are filled in by voice_assistant.js.
 */
(() => {
  const TAB = "tab-ai";

  async function draw() {
    const { ai_copilot: ai, active_org: org, spaces } = state.data;
    $("geminiStatusBadge").textContent = org.ai_copilot_mode === "COPILOT_DISABLED" ? "Switched off by your admin" : ai.configured && org.ai_copilot_mode !== "LOCAL_BUILT_IN" ? "Answers with Gemini" : "Answers from your own data";
    const first = spaces[0]?.code;
    const asks = ["Which rooms are free now?", "Find a room for 40 people", first && `Directions to ${first}`, may("energy") && "How is the campus doing now?", may("advice") && "Which rooms are booked but not used?"].filter(Boolean);
    fill("askChips", asks.map((text) => `<button type="button" class="pill" data-act="askThis" data-text="${esc(text)}">${esc(text)}</button>`).join(""));
    if (first) $("voiceDirChip").dataset.voiceCmd = `Hey OmniSpace, directions to ${first}`;
    if (may("voiceSettings")) loadVoice();
    if (!may("energy")) return;
    const free = spaces.filter((s) => s.live_state === "AVAILABLE" && !s.bms_exclusion_zone);
    fillSelect("energyRoom", free.map((s) => [s.space_id, `${s.code}, ${s.name}`]));
    fillSelect("savingRoom", roomOptions(spaces.filter((s) => !s.bms_exclusion_zone)));
    const [board, bms] = await Promise.all([api(`/api/v1/sustainability/${here()}/dashboard`), api(`/api/v1/bms/evaluate?tenant_id=${here()}`)]);
    const t = board.totals || {};
    const tiles = [
      [t.logged_kwh_saved, "kWh", "Saved so far, written down"], [t.logged_co2_avoided_kg, "kg", "CO₂ not emitted"],
      [t.live_throttleable_peak_kw, "kW", "Empty rooms could save now (estimate)"], [t.estimated_monthly_cost_saved_inr, "₹", "A month like now could save (estimate)"],
    ].filter(([n]) => n !== undefined && n !== null);
    const amount = (n, unit) => (unit === "₹" ? `₹${Math.round(n).toLocaleString("en-IN")}` : `${Number(n).toLocaleString("en-IN")} ${unit}`);
    fill("voEsgSummary", tiles.map(([n, unit, text]) => `<div class="fact-tile"><span class="muted">${esc(text)}</span><strong>${esc(amount(n, unit))}</strong></div>`).join(""));
    const locked = board.hard_locked_critical_zones || [];
    fill("energyProtected", locked.length ? `Never turned down automatically: ${locked.map((s) => esc(s.code)).join(", ")}.` : "");
    const rooms = bms.rooms || [];
    fill("bmsRooms", rooms.length ? `<ul class="rows">${rooms.slice(0, 40).map((r) => `<li><div><strong>${esc(r.room_code)}</strong><div class="muted">${esc(r.note || words(r.status))}</div></div></li>`).join("")}</ul>`
      : '<p class="muted">No room is connected to a building control system, so nothing can be switched from here yet.</p>');
    const automatic = bms.bms_mode === "AUTOMATED_THROTTLE";
    $("bmsMode").textContent = automatic ? "Turning down empty rooms is allowed." : "OmniSpace only gives advice. It does not switch anything.";
    $("btnUnlockBms").classList.toggle("hidden", automatic);
  }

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
  async function askAssistant(prompt) {
    note(prompt, "user");
    const waiting = note("One moment...", "bot");
    try {
      const res = await send("POST", "/api/v1/copilot/chat", { prompt });
      waiting.textContent = res.response;
      const steps = (res.tool_traces || []).filter((s) => s.tool && s.tool !== "typed_command_guard").map((s) => words(s.tool));
      if (steps.length && may("energy")) waiting.insertAdjacentHTML("beforeend", `<div class="muted small">Looked at: ${esc(steps.join(", "))}</div>`);
      if ((res.tool_traces || []).some((s) => !/find|status|query|navigate|guard|evaluate|directions/i.test(s.tool || ""))) refreshState();
    } catch (err) {
      waiting.textContent = err.message;
      waiting.classList.add("is-error");
    }
  }
  onSubmit("chatForm", async (f, form) => { form.reset(); await askAssistant(f.prompt); $("chatPrompt").focus(); });
  actions.askThis = ({ text }) => askAssistant(text);

  // ---- energy -----------------------------------------------------------------------
  actions.turnDown = async () => {
    const sp = roomById($("energyRoom").value);
    if (!sp) throw new Error("No room is empty now.");
    if (!await ask(`Turn down ${sp.code} now?`, "Air conditioning goes to a saving temperature and lights are dimmed, if the room is connected.", "Turn it down")) return undefined;
    const res = await api(withRole(`/api/v1/bms/spaces/${encodeURIComponent(sp.space_id)}/throttle`), { method: "POST" });
    showBox("bmsOutput", `${res.room_code || sp.code}: ${res.action || res.message || words(res.status)}`);
    return changed();
  };
  actions.unlockEnergy = () => {
    askForm("Allow turning down empty rooms", `<p class="full">From then on, staff can turn down air conditioning and lights in empty rooms from here. Labs and other protected rooms are never touched.</p>
      <label class="full">Who checked the connection, and when? <input name="pilot_ref" required maxlength="120" autofocus placeholder="For example: checked by the electrical engineer on 12 January" /></label>`, "Allow it", async (f) => {
      await send("POST", "/api/v1/bms/unlock", { pilot_ref: f.pilot_ref });
      return changed("Allowed.");
    });
  };
  onSubmit("savingForm", async (f, form) => {
    await send("POST", `/api/v1/sustainability/${here()}/record`, { space_id: f.space_id, idle_hours: Number(f.idle_hours) });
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
    const rooms = [...res.rooms].sort((a, b) => Number(b.recent_occupancy_signal) - Number(a.recent_occupancy_signal) || a.building_name.localeCompare(b.building_name) || a.room_code.localeCompare(b.room_code));
    showBox("triageOutput", { html: `<p class="muted">As of ${esc(clock(new Date()))}. Without a check-in or a sensor, a room can be full although it says nothing here.</p>
      <div class="table-wrap"><table class="table"><thead><tr><th>Room</th><th>Building</th><th>People seen</th><th>Booked now</th></tr></thead><tbody>${rooms.map((r) => {
        const sp = roomById(r.space_id);
        const seen = r.recent_occupancy_signal ? `Yes${r.anon_device_count ? `, ${r.anon_device_count} devices` : ""}${sp?.last_telemetry_at ? `, last at ${when(sp.last_telemetry_at)}` : ""}` : "No sign";
        return `<tr class="${r.recent_occupancy_signal ? "is-strong" : ""}"><td>${esc(r.room_code)}</td><td>${esc(r.building_name)}</td><td>${esc(seen)}</td><td>${esc(sp?.now ? `${sp.now.title}, until ${clock(sp.now.end_time)}` : "–")}</td></tr>`;
      }).join("")}</tbody></table></div>` });
  };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { $("chatHistory").textContent = ""; for (const id of ["analyticsOutput", "triageOutput", "bmsOutput"]) $(id).classList.add("hidden"); });
})();
