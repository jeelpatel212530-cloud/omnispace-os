/*
 * Rooms for many classes at once. Whoever plans gives the classes, or takes them from the timetable; the server looks for the rooms
 * and says why (backend/allocation.py). Nothing is in the timetable before somebody approves the plan.
 */
(() => {
  const TAB = "tab-allocation";
  const STATUS = { DRAFT: ["Not worked out yet", "plain"], PLANNED: ["Worked out", "WARNING"], WAITING: ["Waiting for approval", "WARNING"], PUBLISHED: ["In the timetable", "AVAILABLE"] };
  const WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const NOTHING = { plans: [], wishes: [], equipment: [], in_trouble: [], may_approve: false };
  let shown = NOTHING;
  let open = ""; // the plan on the screen, "new" for one that is not saved yet
  let edited = false;
  const address = (rest = "") => `/api/v1/room-plans/${here()}${rest}`;
  const ofPlan = (rest = "") => address(`/plans/${encodeURIComponent(open)}${rest}`);
  const current = () => shown.plans.find((p) => p.plan_id === open);
  const days = (p) => (p.first_day === p.last_day ? dayName(p.first_day, true) : `${dayName(p.first_day, true)} to ${dayName(p.last_day, true)}`);
  const buildings = () => state.data.buildings || [];

  const newest = inOrder(() => api(address()));
  async function draw() {
    if (edited) return; // the data changed somewhere else, but somebody is typing here
    shown = await newest() || shown;
    if (open !== "new" && !current()) open = "";
    show();
  }
  function show() {
    $("allocList").classList.toggle("hidden", Boolean(open));
    $("allocPlan").classList.toggle("hidden", !open);
    if (open) drawPlan();
    else drawList();
  }

  // ---- all plans, and what is wrong in the timetable ---------------------------------------
  function drawList() {
    fill("allocPlans", shown.plans.map((p) => `<li><div><strong>${esc(p.name)}</strong> <span class="badge ${STATUS[p.status][1]}">${STATUS[p.status][0]}</span>
      <div class="muted">${esc(days(p))} · ${plural(p.classes.length, "class", "classes")}</div></div>
      <button type="button" class="btn" data-act="openAlloc" data-id="${esc(p.plan_id)}">Open</button></li>`).join("") || '<li class="muted">No plans yet.</li>');
    const bad = shown.in_trouble;
    fill("allocTrouble", bad.length ? `<p>${plural(bad.length, "class", "classes")} in the next 30 days ${bad.length === 1 ? "has" : "have"} a problem with the room.</p>
      <ul class="rows">${bad.slice(0, 8).map((t) => `<li><div><strong>${esc(t.title)}</strong> <span class="muted">${esc(`${dayName(campusParts(t.start_time).date)}, ${span(t.start_time, t.end_time)}`)}</span><div>${esc(t.why)}</div></div></li>`).join("")}</ul>
      ${bad.length > 8 ? `<p class="muted">And ${bad.length - 8} more.</p>` : ""}
      ${may("giveRooms") && bad.some((t) => !t.exam) ? '<div class="inline-actions"><button type="button" class="btn primary" data-act="allocTroubled">Find other rooms for them</button></div>' : ""}
      ${bad.some((t) => t.exam) ? '<p class="muted">Exams get another room under Exams.</p>' : ""}` : '<p class="muted">Every class of the next 30 days has a room that is open, large enough and its own.</p>');
  }
  actions.openAlloc = ({ id }) => { open = id; edited = false; show(); $("allocTitle").focus({ preventScroll: true }); window.scrollTo(0, 0); };
  actions.newAlloc = async () => {
    if (shown === NOTHING) shown = await newest() || shown; // the wishes in the form come with the list
    actions.openAlloc({ id: "new" });
  };
  actions.closeAlloc = async () => {
    if (edited && !await ask("Leave without saving?", "What you have changed in this plan is lost.", "Leave")) return undefined;
    open = "";
    edited = false;
    return draw();
  };
  const fromTimetable = async (body) => {
    const plan = await send("POST", address("/from-timetable"), body);
    open = plan.plan_id;
    edited = false;
    await draw();
    return `${plural(plan.classes.length, "class", "classes")} taken from the timetable. Look at them, then press Work it out.`;
  };
  actions.allocTroubled = () => fromTimetable({ first_day: campusParts().date, last_day: addDays(campusParts().date, 30), only_trouble: true });
  actions.allocFromTimetable = () => askForm("Take classes from the timetable", `<p class="muted full">All classes between these days that have not begun yet, without exams. They keep their time and get the best rooms.</p>
    <label>First day <input name="first_day" type="date" value="${esc(addDays(campusParts().date, 1))}" required /></label>
    <label>Last day <input name="last_day" type="date" value="${esc(addDays(campusParts().date, 28))}" required /></label>`, "Take them", (f) => fromTimetable({ first_day: f.first_day, last_day: f.last_day, only_trouble: false }));

  // ---- the classes of one plan -----------------------------------------------------------------
  const KINDS = [["", "Any room for classes"], ["computer_lab", "Computer lab"], ["lecture_hall", "Lecture hall"], ["seminar_room", "Seminar room"], ["wet_lab", "Wet lab"]];
  const options = (list, chosen) => [...list, ...(chosen && !list.some(([v]) => v === chosen) ? [[chosen, words(chosen)]] : [])].map(([v, t]) => `<option value="${esc(v)}" ${v === chosen ? "selected" : ""}>${esc(t)}</option>`).join("");
  const dayText = (c) => c.date || (c.days || []).map((d) => WEEK[d]).join(", ");
  function classLine(c = {}) {
    const fixed = c.events?.length ? 'disabled title="As in the timetable"' : "";
    const extras = [...(c.needs || []).map((n) => shown.equipment.find((e) => e.key === n)?.label), c.step_free && "Step-free", c.exam && "Exam", c.department, c.building_id && "Building"].filter(Boolean);
    return `<tr class="alloc-line" data-id="${esc(c.class_id)}" data-room="${esc(c.room)}" data-title="${esc(c.title)}">
      <td><input name="code" maxlength="60" value="${esc(c.code)}" aria-label="Course" /></td>
      <td><input name="groups" maxlength="600" value="${esc((c.groups || []).join(", "))}" aria-label="Groups" /></td>
      <td><input name="students" type="number" min="0" max="5000" value="${esc(c.students || "")}" aria-label="Students" /></td>
      <td><input name="days" maxlength="60" value="${esc(dayText(c))}" placeholder="Mon, Wed" aria-label="Days of the week, or one date" ${fixed} /></td>
      <td><input name="start" type="time" value="${esc(c.start)}" aria-label="From" ${fixed} /></td>
      <td><input name="end" type="time" value="${esc(c.end)}" aria-label="To" ${fixed} /></td>
      <td><details><summary>${esc(extras.join(", ") || "Nothing special")}</summary><div class="stack">
        ${shown.equipment.map((e) => `<label class="check"><input type="checkbox" name="needs" value="${esc(e.key)}" ${(c.needs || []).includes(e.key) ? "checked" : ""} /> ${esc(e.label)}</label>`).join("")}
        <label class="check"><input type="checkbox" name="step_free" ${c.step_free ? "checked" : ""} /> Step-free</label>
        <label class="check"><input type="checkbox" name="exam" ${c.exam ? "checked" : ""} /> Good for exams</label>
        <label>Kind of room <select name="kind">${options(KINDS, c.kind || "")}</select></label>
        <label>Rather in <select name="building_id">${options([["", "Any building"], ...buildings().map((b) => [b.building_id, b.name])], c.building_id || "")}</select></label>
        <label>Department <input name="department" maxlength="80" value="${esc(c.department)}" /></label></div></details></td>
      <td class="tight"><button type="button" class="btn small" data-act="dropClass" aria-label="Remove this class">Remove</button></td></tr>`;
  }
  function lines() {
    return [...document.querySelectorAll("#allocLines .alloc-line")].map((line) => {
      const v = (name) => line.querySelector(`[name=${name}]`).value.trim();
      const on = (name) => line.querySelector(`[name=${name}]`).checked;
      const date = /^\d{4}-\d\d-\d\d$/.test(v("days")) ? v("days") : "";
      const said = date ? [] : v("days").split(/[\s,;/]+/).filter(Boolean);
      const numbers = said.map((d) => WEEK.findIndex((w) => d.length >= 3 && d.toLowerCase().startsWith(w.toLowerCase())));
      if (numbers.includes(-1)) throw new Error(`${v("code") || "A class"}: "${said[numbers.indexOf(-1)]}" is not a day of the week. Write Mon, Wed or one date like 2027-01-04.`);
      return {
        class_id: line.dataset.id, room: line.dataset.room, title: line.dataset.title, code: v("code"), groups: v("groups").split(/[,;]/).map((g) => g.trim()).filter(Boolean), students: Number(v("students")) || 0,
        date, days: [...new Set(numbers)], start: v("start"), end: v("end"), needs: [...line.querySelectorAll("[name=needs]:checked")].map((i) => i.value),
        step_free: on("step_free"), exam: on("exam"), kind: v("kind"), building_id: v("building_id"), department: v("department"),
      };
    }).filter((c) => c.code || c.groups.length || c.students);
  }

  function drawPlan() {
    const p = current();
    const changing = may("giveRooms") && (!p || p.status === "DRAFT" || p.status === "PLANNED");
    $("allocTitle").textContent = p ? p.name : "New plan";
    $("allocState").textContent = p ? STATUS[p.status][0] : "";
    $("allocState").className = `badge ${p ? STATUS[p.status][1] : "hidden"}`;
    $("allocForm").classList.toggle("hidden", !changing);
    fill("allocRemark", p?.remark ? `<p><strong>Sent back:</strong> ${esc(p.remark)}</p>` : "");
    if (changing && !edited) {
      const f = $("allocForm").elements;
      $("allocForm").querySelector(".form-msg")?.remove();
      f.name.value = p?.name || "";
      f.first_day.value = p?.first_day || "";
      f.last_day.value = p?.last_day || "";
      $("allocWishes").innerHTML = shown.wishes.map((w) => `<label>${esc(w.label)} <input name="wish_${esc(w.key)}" type="number" min="0" max="10" value="${esc(p?.weights?.[w.key] ?? w.weight)}" required /></label>`).join("");
      $("allocLines").innerHTML = (p?.classes.length ? p.classes : [{}, {}, {}]).map(classLine).join("");
    }
    drawResult(p, changing);
  }

  /** Somebody has changed the plan: what was worked out before stays to look at, and says that it is old. */
  function touched() {
    edited = true;
    $("allocOld").classList.remove("hidden");
  }
  function drawResult(p, changing) {
    const r = p?.result;
    $("allocResult").classList.toggle("hidden", !r);
    $("allocOld").classList.toggle("hidden", !edited);
    if (!r) return;
    const without = r.without_room;
    fill("allocWithout", without.length ? `<h3>${plural(without.length, "class has", "classes have")} no room</h3><ul class="rows">${without.map((c) => `<li><div><strong>${esc(c.code)}</strong> <span class="muted">${esc(c.when)}, ${plural(c.students, "student")}</span>
      <div>${esc(c.why)}</div>${c.helps.map((h) => `<div class="muted">${esc(h)}</div>`).join("")}
      ${changing && c.other_times.length ? `<div class="inline-actions"><span class="muted">A room is free on the same days at</span>${c.other_times.map((t) => `<button type="button" class="btn small" data-act="allocTime" data-id="${esc(c.class_id)}" data-start="${esc(t.start)}" data-end="${esc(t.end)}">${esc(t.start)} in ${esc(t.room)}</button>`).join("")}</div>` : ""}</div></li>`).join("")}</ul>` : "");
    const f = r.figures;
    fill("allocFigures", r.classes.length ? `${plural(r.classes.length, "class", "classes")} in ${plural(f.rooms_used, "room")}. ${f.seats_used_percent} percent of the seats are used while a room is in use.` : "");
    fill("allocNotes", [...r.notes, ...(r.best_possible || without.length ? [] : ["This plan keeps every rule. With more time a slightly better one might be found."])].map((n) => `<li>${esc(n)}</li>`).join(""));
    $("allocNotes").classList.toggle("hidden", !$("allocNotes").innerHTML);
    fill("allocTable", r.classes.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Class</th><th>When</th><th>Room</th><th>Why</th>${changing ? '<th><span class="sr-only">Change</span></th>' : ""}</tr></thead><tbody>${r.classes.map((c) => `<tr>
      <td><strong>${esc(c.code)}</strong><div class="muted">${esc(c.groups.join(", "))}</div></td><td>${esc(c.when)}<div class="muted">${plural(c.times, "time")}</div></td>
      <td><strong>${esc(c.room)}</strong><div class="muted">${esc(c.building)}</div>${c.was && c.was !== c.room ? `<div class="muted">now in ${esc(c.was)}</div>` : ""}</td>
      <td>${c.because.map((b) => `<div>${esc(b)}</div>`).join("")}</td>
      ${changing ? `<td class="tight"><button type="button" class="btn small" data-act="allocRoom" data-id="${esc(c.class_id)}" data-code="${esc(c.code)}">Change room</button></td>` : ""}</tr>`).join("")}</tbody></table></div>
      <details><summary>How well each room is used</summary><div class="table-wrap"><table class="table"><thead><tr><th>Room</th><th>Seats</th><th>Hours in this plan</th><th>Seats used</th></tr></thead>
        <tbody>${f.by_room.map((x) => `<tr><td>${esc(x.room)}</td><td>${esc(x.seats)}</td><td>${esc(x.hours)}</td><td>${esc(x.seats_used_percent)} percent</td></tr>`).join("")}</tbody></table></div></details>` : "");
    const whole = !without.length;
    const yes = shown.may_approve;
    fill("allocButtons", [
      whole && yes && (p.status === "PLANNED" || p.status === "WAITING") && '<button type="button" class="btn primary" data-act="allocApprove">Approve: into the timetable</button>',
      whole && !yes && p.status === "PLANNED" && '<button type="button" class="btn primary" data-act="allocAsk">Ask for approval</button>',
      p.status === "WAITING" && `<button type="button" class="btn" data-act="allocBack">${yes ? "Send it back" : "Change it again"}</button>`,
      yes && p.status === "PUBLISHED" && '<button type="button" class="btn danger" data-act="allocWithdraw">Take it back</button>',
    ].filter(Boolean).join(""));
  }

  // ---- changing a plan ----------------------------------------------------------------------------
  $("allocForm").addEventListener("input", () => { touched(); });
  actions.addClass = () => { touched(); $("allocLines").insertAdjacentHTML("beforeend", classLine()); $("allocLines").lastElementChild.querySelector("input").focus(); };
  actions.dropClass = (_d, button) => { touched(); button.closest("tr").remove(); };

  async function save() {
    const f = $("allocForm").elements;
    const saved = await send(open === "new" ? "POST" : "PUT", open === "new" ? address("/plans") : ofPlan(), {
      name: f.name.value, first_day: f.first_day.value, last_day: f.last_day.value, classes: lines(), weights: Object.fromEntries(shown.wishes.map((w) => [w.key, Number(f[`wish_${w.key}`].value)])),
    });
    open = saved.plan_id;
    edited = false;
    await draw();
  }
  onSubmit("allocForm", async () => { await save(); return "Saved. Press Work it out."; });
  async function solve(button) {
    const form = $("allocForm");
    if (!form.reportValidity()) return undefined;
    if (button) button.textContent = "Looking for the best rooms. This can take half a minute.";
    try {
      if (edited || open === "new") await save();
      await send("POST", ofPlan("/solve"));
    } catch (err) {
      say(form, err.message, true);
      return undefined;
    } finally {
      if (button) button.textContent = "Work it out";
    }
    await draw();
    $("allocResult").scrollIntoView({ block: "start" });
    return current().result.without_room.length ? "Not every class has a room. The reasons are at the top." : "Every class has a room. Look at the plan before it goes on.";
  }
  actions.solveAlloc = (_d, button) => solve(button);
  actions.allocTime = ({ id, start, end }) => {
    const line = document.querySelector(`#allocLines [data-id="${CSS.escape(id)}"]`);
    line.querySelector("[name=start]").value = start;
    line.querySelector("[name=end]").value = end;
    touched();
    return solve();
  };
  onChange("allocFile", async (_name, input) => {
    const file = input.files[0];
    if (!file) return undefined;
    const r = await send("POST", address("/read-file"), { file_name: file.name, file_base64: (await readFile(file, "readAsDataURL")).split(",").pop() });
    input.value = "";
    const before = lines();
    touched();
    $("allocLines").innerHTML = "";
    const known = new Map((current()?.classes || []).map((c) => [c.class_id, c]));
    $("allocLines").innerHTML = [...before.map((c) => ({ ...c, events: known.get(c.class_id)?.events })), ...r.classes].map(classLine).join("");
    return `${plural(r.classes.length, "class", "classes")} read.${r.left_out_in_all ? ` ${plural(r.left_out_in_all, "line")} left out: ${r.left_out.slice(0, 3).map((l) => `line ${l.line}, ${l.why}`).join(" ")}` : ""} Look at them, then save.`;
  });
  actions.allocRoom = async ({ id, code }) => {
    if (edited) throw new Error("Save what you have changed first.");
    const { rooms } = await api(ofPlan(`/classes/${encodeURIComponent(id)}/rooms`));
    const good = rooms.filter((r) => !r.why_not.length);
    const chosen = current().classes.find((c) => c.class_id === id).room;
    askForm(`Another room for ${code}`, `<label class="full">Room <select name="space_id"><option value="">Let OmniSpace choose</option>${good.map((r) => `<option value="${esc(r.space_id)}" ${r.space_id === chosen ? "selected" : ""}>${esc(r.code)}, ${plural(r.seats, "seat")}, ${esc(r.building)}${r.used_by.length ? `. ${esc(r.used_by.join(", "))} would move` : ""}</option>`).join("")}</select></label>
      <details class="full"><summary>Why not another one</summary><ul class="plain-list">${rooms.filter((r) => r.why_not.length).map((r) => `<li>${esc(r.why_not.join(", "))}</li>`).join("") || "<li>Every room would do.</li>"}</ul></details>`,
    "Use this room", async (f) => {
      await send("POST", ofPlan(`/classes/${encodeURIComponent(id)}/room`), { space_id: f.space_id });
      await draw();
      return "Done. Look at what else has changed.";
    });
  };
  actions.deleteAlloc = async () => {
    if (open !== "new") {
      if (!await ask(`Delete ${current().name}?`, "This cannot be undone.", "Delete it")) return undefined;
      await api(ofPlan(), { method: "DELETE" });
    }
    open = "";
    edited = false;
    await draw();
    return "Deleted.";
  };

  // ---- approval -----------------------------------------------------------------------------------------
  const ready = () => {
    if (edited) throw new Error("You have changed something. Save it and work the plan out again first.");
    return { revision: current().result.revision };
  };
  actions.allocAsk = async () => { await send("POST", ofPlan("/ask-approval"), ready()); await draw(); return "The plan waits for approval by your admin."; };
  actions.allocBack = () => (shown.may_approve
    ? askForm("Send the plan back", '<label class="full">What should change? <input name="remark" maxlength="300" /></label>', "Send it back", async (f) => { await send("POST", ofPlan("/send-back"), { remark: f.remark }); await draw(); return "Sent back."; }) && undefined
    : send("POST", ofPlan("/send-back"), { remark: "" }).then(draw));
  actions.allocApprove = async () => {
    const done = await send("POST", ofPlan("/approve"), ready());
    await draw();
    await changed();
    return `In the timetable: ${plural(done.bookings, "new booking")}, ${plural(done.moved, "class", "classes")} moved.`;
  };
  actions.allocWithdraw = async () => {
    if (!await ask(`Take ${current().name} back?`, "New bookings that have not begun yet leave the timetable. Classes that were moved go back to their old room if it is open and free.", "Take it back")) return undefined;
    const done = await send("POST", ofPlan("/withdraw"));
    await draw();
    await changed();
    return `Taken back: ${plural(done.bookings, "booking")} removed, ${plural(done.moved_back, "class", "classes")} back in the old room.${done.stay.length ? ` These stay where they are, because the old room is not free: ${done.stay.join(", ")}.` : ""}`;
  };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => {
    open = "";
    edited = false;
    shown = NOTHING;
    $("allocForm").reset();
    $("allocLines").innerHTML = "";
  });
})();
