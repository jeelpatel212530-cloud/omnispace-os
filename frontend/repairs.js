/*
 * Repairs: every member can report a fault; the list shows what is due first; staff take repairs on and finish them.
 * Below it, equipment that needs a service soon.
 */
(() => {
  const TAB = "tab-assets";
  const PRIORITY = { CRITICAL: "Critical", HIGH: "High", MEDIUM: "Normal", LOW: "Low" };
  const TEAMS = { GENERAL_MAINTENANCE: "Maintenance", AV_TECH_TEAM: "Projectors and sound", FACILITIES_HVAC: "Air conditioning", LAB_ENGINEERING: "Lab equipment" };
  const list = { open: true, room: "" };
  const isOpen = (w) => ["OPEN", "IN_PROGRESS"].includes(w.status);

  function due(w) {
    if (!isOpen(w)) return `Done ${when(w.resolved_at || w.created_at)}`;
    if (!w.sla_due_at) return "No due time";
    const late = Math.round((Date.now() - new Date(w.sla_due_at)) / 60000);
    return late > 0 ? `Late by ${minutesInWords(late)}` : `Due ${when(w.sla_due_at)}`;
  }

  function draw() {
    const all = state.data.work_orders;
    if (list.room && !roomById(list.room)) list.room = "";
    const shown = all.filter((w) => isOpen(w) === list.open && (!list.room || w.space_id === list.room))
      .sort((a, b) => (list.open ? (a.sla_due_at || "9").localeCompare(b.sla_due_at || "9") : (b.resolved_at || b.created_at).localeCompare(a.resolved_at || a.created_at)));
    document.querySelectorAll("#repairFilter button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.open === "true") === list.open)));
    $("openRepairs").textContent = `Open (${all.filter(isOpen).length})`;
    fill("repairRoom", list.room ? `Only ${esc(roomById(list.room).code)}. <button type="button" class="link" data-act="allRepairs">Show all</button>` : "");
    fill("workOrderList", shown.slice(0, 100).map((w) => {
      const late = isOpen(w) && w.sla_due_at && new Date(w.sla_due_at) < new Date();
      const notes = [TEAMS[w.assigned_role] || words(w.assigned_role), w.acknowledged_at && `taken on by ${w.acknowledged_by || "staff"}`, w.escalated_to && `passed on to ${w.escalated_to}`,
        isOpen(w) && w.closes_room !== false && "the room is closed until then", `reported ${when(w.created_at)}`, w.ticket_id].filter(Boolean);
      return `<li><div><strong>${esc(w.space_code)}</strong> ${esc(w.description)}
          <div><span class="badge ${late ? "MAINTENANCE_ACTIVE" : "plain"}">${esc(due(w))}</span> ${w.priority ? `<span class="badge ${["CRITICAL", "HIGH"].includes(w.priority) ? "WARNING" : "plain"}">${esc(PRIORITY[w.priority] || words(w.priority))}</span>` : ""}</div>
          <div class="muted">${esc(notes.join(" · "))}</div></div>
        ${isOpen(w) ? `<div class="inline-actions">
          ${may("acknowledge") && !w.acknowledged_at ? `<button type="button" class="btn" data-act="takeRepair" data-id="${esc(w.ticket_id)}">Take it on</button>` : ""}
          ${may("repairs") ? `<button type="button" class="btn primary" data-act="finishRepair" data-id="${esc(w.ticket_id)}">Repaired</button>` : ""}</div>` : ""}</li>`;
    }).join("") || `<li class="muted">${list.open ? "Nothing is waiting for repair." : "No finished repairs in the last months."}</li>`);

    $("equipmentCard").classList.toggle("hidden", !state.data.assets.length && !may("editEquipment"));
    $("btnAddUse").classList.toggle("hidden", !state.data.assets.length || !may("addUse"));
    fill("alertList", state.data.predictive_alerts.map((a) => `<li><span>${esc(a.message)}</span> <span class="badge ${esc(a.severity)}">${a.severity === "CRITICAL" ? "Service now" : "Service soon"}</span></li>`).join(""));
    const health = { HEALTHY: "Fine", WARNING: "Service soon", CRITICAL: "Service now", FAULTY: "Broken" };
    fill("assetList", state.data.assets.map((a) => `<li><div><strong>${esc(a.name)}</strong> ${esc(roomById(a.space_id)?.code)}
      <div class="muted">${esc(Math.round(a.cumulative_runtime_hrs - (a.last_serviced_runtime_hrs || 0)))} of ${esc(a.maintenance_threshold_hrs)} hours since the last service</div></div>
      <div class="inline-actions"><span class="badge ${esc(a.health_status)}">${esc(health[a.health_status] || words(a.health_status))}</span>
      ${may("repairs") ? `<button type="button" class="btn small" data-act="serviced" data-id="${esc(a.asset_id)}">Serviced</button>` : ""}
      ${may("editEquipment") ? `<button type="button" class="btn small danger" data-act="removeEquipment" data-id="${esc(a.asset_id)}" aria-label="Remove ${esc(a.name)}">Remove</button>` : ""}</div></li>`).join("")
      || '<li class="muted">Nothing yet. Add projectors, air conditioners or lab machines, and OmniSpace tells you when one needs a service.</li>');
  }

  actions.repairList = ({ open }) => { list.open = open === "true"; draw(); };
  actions.allRepairs = () => { list.room = ""; draw(); };
  actions.roomRepairs = ({ id }) => { list.room = id; list.open = true; openSection(TAB); };
  actions.takeRepair = async ({ id }) => {
    await api(withRole(`/api/v1/sla/${here()}/work-orders/${encodeURIComponent(id)}/acknowledge`), { method: "POST" });
    return changed(`${id} is yours. It is no longer passed on to others.`);
  };
  actions.finishRepair = async ({ id }) => {
    const w = state.data.work_orders.find((x) => x.ticket_id === id);
    if (!await ask(`Is ${w.space_code} repaired?`, `${w.description}. This closes the repair${w.closes_room !== false ? " and opens the room again" : ""}.`, "Yes, it is repaired")) return undefined;
    await api(withRole(`/api/v1/work-orders/${encodeURIComponent(id)}/resolve`), { method: "POST" });
    return changed(`${id} is done.`);
  };
  const KINDS = { AV_PROJECTOR: "Projector or sound", SMARTBOARD: "Smart board", HVAC_UNIT: "Air conditioning", LAB_APPARATUS: "Lab equipment", FURNITURE: "Something else" };
  actions.addEquipment = () => askForm("Add equipment", `
    <label class="full">What is it? <input name="name" required maxlength="100" autofocus placeholder="For example: Epson projector" /></label>
    <label>Room <select name="space_id" required>${roomOptions().map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("")}</select></label>
    <label>Kind <select name="category">${Object.entries(KINDS).map(([v, t]) => `<option value="${v}">${t}</option>`).join("")}</select></label>
    <label>Service after so many hours of use <input name="every" type="number" min="1" max="100000" value="2000" required /></label>
    <label>Hours used so far <input name="used" type="number" min="0" max="1000000" value="0" required /></label>`, "Add it", async (f) => {
    const res = await send("POST", "/api/v1/assets", { space_id: f.space_id, name: f.name, category: f.category, service_every_hours: Number(f.every), used_hours: Number(f.used) });
    return changed(`${res.name} is added to ${roomById(res.space_id).code}.`);
  });
  const equipment = (id) => state.data.assets.find((a) => a.asset_id === id);
  actions.serviced = async ({ id }) => {
    const { name } = equipment(id);
    if (!await ask(`Was ${name} serviced?`, "The hours until the next service begin again.", "Yes, it was serviced")) return undefined;
    await api(withRole(`/api/v1/assets/${encodeURIComponent(id)}/serviced`), { method: "POST" });
    return changed(`Noted: ${name} was serviced today.`);
  };
  actions.removeEquipment = async ({ id }) => {
    const { name } = equipment(id);
    if (!await ask(`Remove ${name}?`, "It is taken off the list of equipment. Finished repairs stay.", "Remove it")) return undefined;
    await api(withRole(`/api/v1/assets/${encodeURIComponent(id)}`), { method: "DELETE" });
    return changed(`${name} is removed.`);
  };
  actions.addUse = async () => {
    const res = await api(`/api/v1/assets/runtime-tick?tenant_id=${here()}&hours=25`, { method: "POST" });
    return changed(`25 hours added to ${plural(res.updated_assets.length, "piece")} of equipment in rooms that are in use now. ${plural(res.new_alerts.length, "service")} due.`);
  };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { list.room = ""; list.open = true; });
})();
