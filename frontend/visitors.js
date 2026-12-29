/*
 * Visitors and shifts: passes for visitors, deliveries and contractors, gates and parking, guest codes, who is on
 * duty, and how long a repair may take.
 */
(() => {
  const TAB = "tab-vertical-ops";
  const KIND = { visitor: "Visitor", contractor: "Contractor", delivery: "Delivery", vip_guest: "Guest of honour" };
  const STATUS = { requested: "Waiting for approval", approved: "Expected", checked_in: "Inside", checked_out: "Left", revoked: "Taken back", expired: "Expired" };
  const ORDER = ["requested", "checked_in", "approved", "checked_out", "revoked", "expired"];
  let passes = [];
  let telemetry = { gates: {}, parking_bays: {} };

  async function draw() {
    const [list, roster, rules] = await Promise.all([
      may("askPass") || may("approvePass") ? api(`/api/v1/gatepasses/${here()}`) : { gatepasses: [], telemetry: { gates: {}, parking_bays: {} } },
      may("shifts") ? api(`/api/v1/sla/${here()}/roster`) : null,
      api(`/api/v1/sla/${here()}/policy`),
    ]);
    passes = list.gatepasses;
    telemetry = list.telemetry;
    drawPasses();
    if (roster) drawShifts(roster);
    drawRules(rules.timers_minutes);
    fill("guestCodes", state.data.guest_tokens.filter((g) => new Date(g.expires_at) > new Date()).map((g) => `<li><div><strong>${esc(g.label)}</strong><div class="muted">${esc(g.room_scope.map((id) => roomById(id)?.code).filter(Boolean).join(", "))}, until ${esc(when(g.expires_at))}</div></div>
      <button type="button" class="btn small" data-act="copy" data-text="${esc(g.token_id)}">Copy the code</button></li>`).join("") || '<li class="muted">No guest codes now. Open a room to give one.</li>');
  }

  const nameOf = (label) => (label.includes("_") || label === label.toUpperCase() ? words(label) : label); // a new gate has no other name than its code
  const gateName = (id) => nameOf(telemetry.gates[id]?.label || id);
  const parkingOf = (p) => p.parking_bay_id && (telemetry.parking_bays[p.parking_bay_id] ? `parks at ${nameOf(telemetry.parking_bays[p.parking_bay_id].label)}` : "the parking place is not there any more");
  function drawPasses() {
    const gates = Object.values(telemetry.gates);
    const lots = Object.values(telemetry.parking_bays);
    fill("voGateTelemetry", [...gates.map((g) => [nameOf(g.label), g.active_visitor_count, g.gate_capacity]), ...lots.map((l) => [nameOf(l.label), l.occupied_slots, l.total_slots])]
      .map(([name, n, of]) => `<div class="fact-tile"><span class="muted">${esc(name)}</span><strong>${esc(n)} of ${esc(of)}</strong></div>`).join(""));
    fillSelect("passGate", gates.map((g) => [g.gate_id, nameOf(g.label)]));
    fillSelect("passParking", [["", "No parking"], ...lots.map((l) => [l.bay_id, `${nameOf(l.label)} (${Math.max(0, l.total_slots - l.occupied_slots)} free)`])]);
    fillSelect("passRoom", [["", "Not one room"], ...roomOptions()]);
    const sorted = [...passes].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || b.created_at.localeCompare(a.created_at));
    const row = (p) => {
      const act = (name, text, look = "") => `<button type="button" class="btn ${look}" data-act="${name}" data-id="${esc(p.pass_id)}">${text}</button>`;
      const live = ["requested", "approved", "checked_in"].includes(p.status);
      return `<li><div><strong>${esc(p.visitor_badge_ref)}</strong> <span class="badge ${{ requested: "WARNING", approved: "BOOKED", checked_in: "AVAILABLE" }[p.status] || "plain"}">${esc(STATUS[p.status] || words(p.status))}</span>
        <div class="muted">${esc([KIND[p.pass_type] || words(p.pass_type), `for ${p.host_label}`, p.destination_space_id && roomById(p.destination_space_id)?.code, gateName(p.gate_id), live && parkingOf(p), live ? `valid until ${when(p.valid_until)}` : `was valid until ${when(p.valid_until)}`].filter(Boolean).join(" · "))}</div></div>
        <div class="inline-actions">
          ${p.status === "requested" && may("approvePass") ? act("approvePass", "Approve", "primary") : ""}
          ${p.status === "approved" && may("gate") ? act("passIn", "Check in", "primary") : ""}
          ${p.status === "checked_in" && may("gate") ? act("passOut", "Check out", "primary") : ""}
          ${live && may("gate") ? act("showPass", "Show the code") : ""}
          ${live && may("revokePass") ? act("revokePass", "Take back", "danger") : ""}</div></li>`;
    };
    const [now, over] = [sorted.filter((p) => ORDER.indexOf(p.status) < 3), sorted.filter((p) => ORDER.indexOf(p.status) >= 3)];
    fill("voGatepassList", now.map(row).join("") || '<li class="muted">Nobody is expected or inside.</li>');
    $("oldPasses").classList.toggle("hidden", !over.length);
    fill("oldPassList", over.slice(0, 50).map(row).join(""));
  }
  const pass = (id) => passes.find((p) => p.pass_id === id);

  onSubmit("voGatepassForm", async (f, form) => {
    const res = await send("POST", `/api/v1/gatepasses/${here()}`, {
      visitor_label: f.visitor_label, pass_type: f.pass_type, host_label: f.host_label || state.authUser?.name || "", destination_space_id: f.destination_space_id || null,
      gate_id: f.gate_id, parking_bay_id: f.parking_bay_id || null, valid_minutes: Number(f.valid_minutes), auto_approve: false,
    });
    form.reset();
    await draw();
    return `The pass for ${res.visitor_badge_ref} is ready to be approved.`;
  });
  actions.approvePass = async ({ id }) => {
    const res = await send("POST", `/api/v1/gatepasses/${here()}/${encodeURIComponent(id)}/approve`);
    await draw();
    return `${res.visitor_badge_ref} is approved.`;
  };
  async function scan(token, action) {
    const res = await send("POST", `/api/v1/gatepasses/${here()}/scan`, { qr_token: token, action });
    await draw();
    if (!res.accepted) throw new Error("This pass has expired. Make a new one.");
    return `${res.gatepass.visitor_badge_ref} is checked ${action === "CHECK_IN" ? "in" : "out"}.${res.note ? ` ${res.note}` : ""}`;
  }
  actions.passIn = ({ id }) => scan(pass(id).qr_token, "CHECK_IN");
  actions.passOut = ({ id }) => scan(pass(id).qr_token, "CHECK_OUT");
  onSubmit("passCodeForm", async (f, form) => {
    const code = f.code.trim();
    const known = passes.find((p) => p.qr_token === code || p.pass_id === code);
    const done = await scan(code, known?.status === "checked_in" ? "CHECK_OUT" : "CHECK_IN");
    form.reset();
    return done;
  });
  actions.revokePass = async ({ id }) => {
    if (!await ask(`Take back the pass of ${pass(id).visitor_badge_ref}?`, "The code stops working at once.", "Take it back")) return undefined;
    await send("POST", `/api/v1/gatepasses/${here()}/${encodeURIComponent(id)}/revoke`, { reason: "Taken back by staff" });
    await draw();
    return "The pass is taken back.";
  };
  actions.showPass = ({ id }) => {
    const src = `/api/v1/gatepasses/${here()}/${encodeURIComponent(id)}/qr.png`;
    openDialog(`<h2>Pass for ${esc(pass(id).visitor_badge_ref)}</h2><img class="code-image" src="${src}" alt="Code to scan at the gate" />
      <p class="muted">Valid until ${esc(when(pass(id).valid_until))}, ${esc(gateName(pass(id).gate_id))}.</p>
      <div class="inline-actions"><a class="btn primary" href="${src}" download="visitor-pass-${esc(id)}.png">Save the picture</a><button type="button" class="btn" data-close>Close</button></div>`, "Visitor pass");
  };

  actions.editGates = () => {
    askForm("Gates and parking", `
      <label>What <select name="kind"><option value="gate">A gate</option><option value="lot">A parking area</option></select></label>
      <label>Its name <input name="name" list="gateNames" required maxlength="40" autofocus /></label>
      <datalist id="gateNames">${[...Object.keys(telemetry.gates), ...Object.keys(telemetry.parking_bays)].map((n) => `<option value="${esc(n)}"></option>`).join("")}</datalist>
      <label>How many fit <input name="capacity" type="number" min="1" max="100000" required /></label>
      <label>How many are there now <input name="now" type="number" min="0" value="0" required /></label>
      <p class="muted full">A new name adds a gate or parking area. A name from the list changes it.</p>`, "Save", async (f) => {
      const id = f.name.trim().toUpperCase().replace(/\s+/g, "_");
      const counts = f.kind === "gate"
        ? { gate_id: id, gate_capacity: Number(f.capacity), active_visitor_count: Number(f.now) }
        : { parking_bay_id: id, total_bays: Number(f.capacity), occupied_bays: Number(f.now) };
      await api(`/api/v1/gatepasses/${here()}/telemetry`, { method: "POST", body: JSON.stringify(counts) }); // a sensor may send this too, so nothing else is allowed in it
      await draw();
      return `${f.name} is saved.`;
    });
  };

  // ---- who is on duty -----------------------------------------------------------
  const hour = (h) => `${String(h % 24).padStart(2, "0")}:00`;
  function drawShifts(roster) {
    const onDuty = new Set(roster.on_duty_staff.map((s) => s.shift_id));
    fill("voRosterBox", `<p>${roster.primary_supervisor ? `<strong>${esc(roster.primary_supervisor.person_name)}</strong> is responsible now. Late repairs are passed on to them.` : "Nobody is responsible at this hour. Add a shift, so that late repairs reach somebody."}</p>
      <div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Job</th><th>Hours</th><th>Late repairs</th>${may("editShifts") ? '<th><span class="sr-only">Remove</span></th>' : ""}</tr></thead><tbody>${roster.all_shifts.map((s) => `
        <tr><td>${esc(s.person_name)} ${onDuty.has(s.shift_id) ? '<span class="badge AVAILABLE">On duty</span>' : ""}</td><td>${esc(s.role_title)}</td>
        <td>${s.start_hour === 0 && s.end_hour === 24 ? "All day" : `${hour(s.start_hour)}–${hour(s.end_hour)}`}</td><td>${s.is_supervisor ? (s.escalation_tier === 1 ? "First to be told" : "Told after 30 minutes") : "Not told"}</td>
        ${may("editShifts") ? `<td class="cell-actions"><button type="button" class="btn small danger" data-act="deleteShift" data-id="${esc(s.shift_id)}" data-name="${esc(s.person_name)}" aria-label="Remove the shift of ${esc(s.person_name)}">Remove</button></td>` : ""}</tr>`).join("")}</tbody></table></div>`);
  }
  onSubmit("shiftForm", async (f, form) => {
    const res = await send("POST", `/api/v1/sla/${here()}/roster`, {
      person_name: f.person_name, role_title: f.role_title, department: f.department, start_hour: Number(f.start_hour), end_hour: Number(f.end_hour),
      is_supervisor: Boolean(f.tier), escalation_tier: Number(f.tier || 1),
    });
    form.reset();
    await draw();
    return `The shift of ${res.person_name} is added.`;
  });
  actions.deleteShift = async ({ id, name }) => {
    if (!await ask(`Remove the shift of ${name}?`, "Late repairs are no longer passed on to them at these hours.", "Remove the shift")) return undefined;
    await api(withRole(`/api/v1/sla/${here()}/roster/${encodeURIComponent(id)}`), { method: "DELETE" });
    await draw();
    return `The shift of ${name} is removed.`;
  };
  actions.checkLate = async () => {
    const { escalations } = await api(`/api/v1/sla/${here()}/watchdog`, { method: "POST" });
    await refreshState();
    return escalations.length ? `${plural(escalations.length, "late repair")} passed on to ${[...new Set(escalations.map((e) => e.escalated_to))].join(", ")}.` : "No new late repairs.";
  };

  // ---- how long a repair may take ---------------------------------------------------
  const RULES = {
    critical: "Critical", high: "High", medium: "Normal", low: "Low", classroom_ac_fault: "Air conditioning in a classroom", high_rise_elevator_outage: "A lift that does not work",
    security_gate_fault: "A gate that does not work", icu_biomed_fault: "Medical equipment", sterilization_turnover: "Cleaning between patients",
  };
  function drawRules(timers) {
    const names = [...Object.keys(RULES).filter((k) => k in timers), ...Object.keys(timers).filter((k) => !(k in RULES))];
    fill("ruleList", may("editShifts")
      ? names.map((k) => `<label>${esc(RULES[k] || words(k))}, minutes <input name="${esc(k)}" type="number" min="1" max="129600" value="${esc(timers[k])}" required /></label>`).join("")
      : `<dl class="facts full">${names.map((k) => `<dt>${esc(RULES[k] || words(k))}</dt><dd>${esc(minutesInWords(timers[k]))}</dd>`).join("")}</dl>`);
  }
  onSubmit("rulesForm", async (f) => {
    const { new_name: name, new_minutes: minutes, ...known } = f;
    const timers = Object.fromEntries(Object.entries(known).map(([k, v]) => [k, Number(v)]));
    if (name?.trim()) timers[name.trim().toLowerCase().replace(/\s+/g, "_")] = Number(minutes || 240);
    await send("PUT", `/api/v1/sla/${here()}/policy`, { timers_minutes: timers });
    $("rulesForm").reset();
    await draw();
    return "Saved. The new times count for repairs reported from now on.";
  });

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { passes = []; });
})();
