/*
 * Exams. Whoever plans them gives the exams, the days and the starting times; the server looks for times, rooms and invigilators
 * (backend/exams.py). Everybody else sees the plans that are published.
 */
(() => {
  const TAB = "tab-exams";
  const STATUS = { DRAFT: ["Not worked out yet", "plain"], PLANNED: ["Worked out, not published", "WARNING"], WAITING: ["Waiting for approval", "WARNING"], PUBLISHED: ["Published", "AVAILABLE"] };
  const NOTHING = { plans: [], teachers: [], defaults: {}, may_plan: false, may_approve: false };
  const FIGURES = [["days", "Days with exams"], ["rooms", "Rooms, counted for each exam"], ["seats_used_percent", "Seats used, percent"], ["two_on_a_day", "Students with two exams on a day"],
    ["days_in_a_row", "Students with exams on days in a row"], ["in_two_buildings", "Exams in more than one building"], ["most_duties", "Most rooms for one invigilator"], ["invigilators_missing", "Invigilators missing"]];
  let shown = NOTHING;
  let away = []; // teachers who are not there on a day
  let open = ""; // the plan on the screen, "new" for one that is not saved yet
  let edited = false;
  const address = (rest = "") => `/api/v1/exams/${here()}${rest}`;
  const attendance = (rest) => `/api/v1/attendance/${here()}${rest}`;
  const ofPlan = (rest = "") => address(`/plans/${encodeURIComponent(open)}${rest}`);
  const current = () => shown.plans.find((p) => p.plan_id === open);
  const days = (p) => (p.first_day === p.last_day ? dayName(p.first_day, true) : `${dayName(p.first_day, true)} to ${dayName(p.last_day, true)}`);

  const newest = inOrder(() => api(address()));
  async function load() {
    shown = await newest() || shown;
    if (open !== "new" && !current()) open = "";
    const mine = may("myAttendance") && state.data.attendance.students ? (await api(attendance("/my-exams"))).exams : [];
    $("myExamsCard").classList.toggle("hidden", !mine.length);
    fill("myExams", mine.map((e) => `<li><div><strong>${esc(e.code)}</strong>${e.title && e.title !== e.code ? ` ${esc(e.title)}` : ""}${e.cancelled ? ' <span class="badge CRITICAL">Cancelled</span>' : ""}
      <div class="muted">${esc(dayName(campusParts(e.start_time).date, true))}, ${esc(span(e.start_time, e.end_time))}</div></div>
      <span>${e.room ? `Room <strong>${esc(e.room)}</strong><div class="muted">${esc(e.seat)}</div>` : esc(e.rooms.length ? `Room ${e.rooms.join(" or ")}` : "Ask your office for the room")}</span></li>`).join(""));
  }
  async function draw() {
    if (edited) return; // the data changed somewhere else, but somebody is typing here
    await load();
    show();
  }
  function show() {
    $("examList").classList.toggle("hidden", Boolean(open));
    $("btnExamNeeds").classList.toggle("hidden", !may("manageAttendance") || !state.data.attendance.students);
    if (open) $("myExamsCard").classList.add("hidden");
    $("examPlan").classList.toggle("hidden", !open);
    if (open) drawPlan();
    else drawList();
  }

  // ---- all plans -------------------------------------------------------------------
  function drawList() {
    fill("examPlans", shown.plans.map((p) => {
      const count = shown.may_plan ? p.exams.length : p.result.sittings.length;
      return `<li><div><strong>${esc(p.name)}</strong> ${shown.may_plan ? `<span class="badge ${STATUS[p.status][1]}">${STATUS[p.status][0]}</span>` : ""}
        <div class="muted">${esc(days(p))} · ${plural(count, "exam")}</div></div>
        <button type="button" class="btn" data-act="openExams" data-id="${esc(p.plan_id)}">Open</button></li>`;
    }).join("") || `<li class="muted">${shown.may_plan ? "No exams planned yet. Press New exam plan." : "No exams are published yet."}</li>`);
  }
  actions.openExams = ({ id }) => { open = id; edited = false; show(); $("examTitle").focus({ preventScroll: true }); window.scrollTo(0, 0); };
  actions.newExams = async () => {
    if (shown === NOTHING) shown = await newest() || shown; // what the form begins with comes with the list
    actions.openExams({ id: "new" });
  };
  actions.closeExams = async () => {
    if (edited && !await ask("Leave without saving?", "What you have changed in this plan is lost.", "Leave")) return undefined;
    open = "";
    edited = false;
    return draw();
  };

  // ---- one plan ---------------------------------------------------------------------
  const extras = (e) => [e.department, e.special && `${plural(e.special, "student")} in an own room${e.extra ? `, ${e.extra} minutes more` : ""}${e.step_free ? ", step-free" : ""}`].filter(Boolean).join(" · ");
  const examLine = (e = {}) => `<tr class="exam-line" data-more="${esc(JSON.stringify({ department: e.department || "", special: e.special || 0, extra: e.extra || 0, step_free: Boolean(e.step_free) }))}">
    <td><input name="code" maxlength="60" value="${esc(e.code)}" aria-label="Course" /></td>
    <td><input name="title" maxlength="120" value="${esc(e.title)}" aria-label="Name" /></td>
    <td><input name="groups" maxlength="600" value="${esc((e.groups || []).join(", "))}" aria-label="Groups" /></td>
    <td><input name="students" type="number" min="0" max="20000" value="${esc(e.students || "")}" aria-label="Students" /></td>
    <td><input name="minutes" type="number" min="15" max="480" value="${esc(e.minutes || 180)}" aria-label="Minutes" /></td>
    <td><input name="day" type="date" value="${esc(e.day)}" aria-label="Only on this day" /></td>
    <td class="tight"><button type="button" class="btn small" data-act="moreExam" title="${esc(extras(e))}">${extras(e) ? "More ✓" : "More"}</button>
      <button type="button" class="btn small" data-act="dropExam" aria-label="Remove this exam">Remove</button></td></tr>`;

  function drawPlan() {
    const p = current();
    const planner = shown.may_plan;
    const published = p?.status === "PUBLISHED" || p?.status === "WAITING";
    $("examTitle").textContent = p ? p.name : "New exam plan";
    $("examState").textContent = planner && p ? STATUS[p.status][0] : "";
    $("examState").className = `badge ${planner && p ? STATUS[p.status][1] : "hidden"}`;
    $("examForm").classList.toggle("hidden", !planner || published);
    if (planner && !published && !edited) {
      const f = $("examForm").elements;
      const s = { ...shown.defaults, ...p?.settings };
      $("examForm").querySelector(".form-msg")?.remove();
      f.name.value = p?.name || "";
      f.first_day.value = p?.first_day || "";
      f.last_day.value = p?.last_day || "";
      f.sessions.value = s.sessions.join(", ");
      for (const name of ["per_day", "room_fill", "seats_per_invigilator", "per_row"]) f[name].value = s[name];
      for (const name of ["sundays", "only_exam_rooms"]) f[name].checked = s[name];
      fill("examTeachers", shown.teachers.map((t) => `<label class="check"><input type="checkbox" name="invigilator" value="${esc(t.email)}" ${s.invigilators.includes(t.email) ? "checked" : ""} /> ${esc(t.name)}</label>`).join("")
        || '<p class="muted">No teachers have joined yet.</p>');
      away = [...s.away];
      fillSelect("examAwayWho", shown.teachers.map((t) => [t.email, t.name]));
      drawAway();
      $("examLines").innerHTML = (p?.exams.length ? p.exams : [{}, {}, {}]).map(examLine).join("");
    }
    if (planner && p?.remark) showBox("examRemark", `Sent back: ${p.remark}`);
    $("examRemark").classList.toggle("hidden", !planner || !p?.remark);
    $("btnSolveExams").classList.toggle("hidden", !planner || published);
    drawResult(p, planner);
  }

  /** Somebody has changed the plan: what was worked out before stays to look at, and says that it is old. */
  function touched() {
    edited = true;
    $("examOld").classList.remove("hidden");
  }
  function drawResult(p, planner) {
    const r = p?.result;
    $("examResult").classList.toggle("hidden", !r);
    $("examOld").classList.toggle("hidden", !edited);
    if (!r) return;
    const names = new Map(shown.teachers.map((t) => [t.email, t.name]));
    const byDay = groupBy(r.sittings, (s) => campusParts(s.start_time).date);
    const wanted = $("examGroup").value;
    const choices = [...groupsOf(r).map((g) => [`g:${g}`, g]), ...departmentsOf(r).map((d) => [`d:${d}`, `Department ${d}`])];
    fillSelect("examGroup", [["", "All groups"], ...choices]);
    const chosen = choices.some(([value]) => value === wanted) ? wanted : "";
    const rooms = (s) => s.rooms.map((room) => `<li><strong>${esc(room.code)}</strong>${room.cancelled ? ' <span class="badge CRITICAL">Cancelled</span>' : ""}, ${plural(room.students, "student")}${room.own ? ` <span class="badge plain">Own room${room.extra ? `, until ${esc(clock(room.end_time))}` : ""}</span>` : ""}${planner
      ? `<div class="muted small">${esc(room.invigilators.map((w) => names.get(w) || w).join(", ") || "Nobody looks after it yet")}</div>` : room.you ? ' <span class="badge WARNING">You look after this room</span>' : ""}</li>`).join("");
    const table = [...byDay].map(([day, sittings]) => {
      const rows = sittings.filter((s) => !chosen || isFor(s, chosen));
      return rows.length ? `<h4>${esc(dayName(day, true))}</h4><div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Exam</th><th>Groups</th><th>Rooms</th></tr></thead>
        <tbody>${rows.map((s) => `<tr><td>${esc(span(s.start_time, s.end_time))}</td><td><span class="subject ${colourOf(s.colour)}">${esc(s.code)}</span>${may("subjectColour") && s.colour != null ? ` <button type="button" class="link" data-act="examColour" data-course="${esc(s.code)}" aria-label="Change the colour of ${esc(s.code)}">Colour</button>` : ""}${s.title && s.title !== s.code ? `<div class="muted">${esc(s.title)}</div>` : ""}</td>
          <td>${esc(s.groups.join(", "))}</td><td><ul class="plain-list">${rooms(s)}</ul></td></tr>`).join("")}</tbody></table></div>` : "";
    }).join("");
    fill("examNotes", planner ? [...r.notes, ...(r.best_possible ? [] : ["This plan keeps every rule. With more time a better spread of the days might be found."])].map((n) => `<li>${esc(n)}</li>`).join("") : "");
    $("examNotes").classList.toggle("hidden", !$("examNotes").innerHTML);
    fill("examTable", table);
    const yes = shown.may_approve;
    const waiting = p.status === "WAITING";
    const looksAfter = r.sittings.some((s) => s.rooms.some((room) => room.you));
    fill("examButtons", [
      planner && yes && (p.status === "PLANNED" || waiting) && '<button type="button" class="btn primary" data-act="publishExams">Publish: into the timetable</button>',
      planner && !yes && p.status === "PLANNED" && '<button type="button" class="btn primary" data-act="askExams">Ask for approval</button>',
      planner && waiting && `<button type="button" class="btn" data-act="sendBackExams">${yes ? "Send it back" : "Change it again"}</button>`,
      planner && yes && p.status === "PUBLISHED" && '<button type="button" class="btn danger" data-act="withdrawExams">Take it back</button>',
      state.data.attendance.students && (may("manageAttendance") || looksAfter) && '<button type="button" class="btn" data-act="examSeats">Who sits where</button>',
      '<button type="button" class="btn" data-act="printExams">Print</button>',
      planner && '<button type="button" class="btn" data-act="examsCsv">Save as a spreadsheet</button>',
      planner && '<button type="button" class="btn" data-act="copyExams" data-another="yes">Look for another plan</button>',
      planner && '<button type="button" class="btn" data-act="copyExams" data-another="">Copy it to try something</button>',
    ].filter(Boolean).join(""));
    drawCompare(p, planner);
  }
  actions.examColour = ({ course }) => window.chooseSubjectColour(course, draw);
  const groupsOf = (r) => [...new Map(r.sittings.flatMap((s) => s.groups).map((g) => [g.toLowerCase(), g])).values()].sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
  const departmentsOf = (r) => [...new Set(r.sittings.map((s) => s.department).filter(Boolean))].sort();
  const isFor = (s, chosen) => (chosen.startsWith("d:") ? s.department === chosen.slice(2) : s.groups.some((g) => g.toLowerCase() === chosen.slice(2).toLowerCase()));

  // ---- two plans beside each other ---------------------------------------------------
  function drawCompare(p, planner) {
    const others = planner ? shown.plans.filter((o) => o !== p && o.result?.figures) : [];
    $("examCompare").classList.toggle("hidden", !planner || !p.result.figures);
    if (!planner || !p.result.figures) return;
    fillSelect("examOther", [["", "Nothing"], ...others.map((o) => [o.plan_id, o.name])]);
    $("examOther").closest("label").classList.toggle("hidden", !others.length);
    const other = others.find((o) => o.plan_id === $("examOther").value);
    const time = (s) => `${dayName(campusParts(s.start_time).date, true)}, ${clock(s.start_time)}`;
    const key = (s) => `${s.code}|${[...s.groups].sort().join()}`.toLowerCase();
    const there = new Map((other?.result.sittings || []).map((s) => [key(s), s]));
    const moved = p.result.sittings.filter((s) => there.has(key(s)) && time(there.get(key(s))) !== time(s));
    fill("examFigures", `<div class="table-wrap"><table class="table"><thead><tr><th></th><th>This plan</th>${other ? `<th>${esc(other.name)}</th>` : ""}</tr></thead>
      <tbody>${FIGURES.map(([name, text]) => `<tr><td>${text}</td><td>${esc(p.result.figures[name])}</td>${other ? `<td>${esc(other.result.figures[name])}</td>` : ""}</tr>`).join("")}</tbody></table></div>
      ${other ? `<p>${moved.length ? `${plural(moved.length, "exam")} at another time:` : "All exams that are in both plans are at the same time."}</p>
        <ul>${moved.map((s) => `<li><strong>${esc(s.code)}</strong>, ${esc(s.groups.join(", "))}: ${esc(time(s))} here, ${esc(time(there.get(key(s))))} there</li>`).join("")}</ul>` : ""}`);
  }
  $("examOther").addEventListener("change", () => drawCompare(current(), shown.may_plan));
  actions.copyExams = async ({ another }) => {
    if (edited) throw new Error("Save your changes first.");
    const name = current().name;
    const made = await send("POST", ofPlan("/copy"), { another: Boolean(another) });
    open = made.plan_id;
    await draw();
    window.scrollTo(0, 0);
    if (another) {
      try {
        await send("POST", ofPlan("/solve"));
      } catch (err) {
        await api(ofPlan(), { method: "DELETE" });
        open = "";
        await draw();
        throw err;
      }
      await draw();
      $("examOther").value = shown.plans.find((o) => o.name === name)?.plan_id || "";
      drawCompare(current(), true);
      $("examCompare").open = true;
    }
    return another ? `${made.name} is a different plan. Compare it with ${name} below.` : `${made.name} is a copy. Change it, then work it out.`;
  };

  // ---- who sits where, and what is printed ----------------------------------------------
  const seatTable = (e, room) => `<h3>${esc(e.code)}, room ${esc(room.code)}${room.cancelled ? " (cancelled)" : ""}</h3>
    <p>${esc(e.title === e.code ? "" : `${e.title}. `)}${esc(dayName(campusParts(e.start_time).date, true))}, ${esc(span(e.start_time, room.end_time))}. ${plural(room.seats.length, "student")}.</p>
    ${room.seats.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Seat</th><th>Roll number</th><th>Name</th><th>Signature</th></tr></thead>
    <tbody>${room.seats.map((s) => `<tr><td>${esc(s.seat)}</td><td>${esc(s.roll)}</td><td>${esc(s.name)}</td><td></td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">There is no list of students for this exam.</p>`}`;
  actions.examSeats = async () => {
    const all = await api(attendance(`/exam-seats/${encodeURIComponent(open)}`));
    const pages = all.exams.flatMap((e) => e.rooms.map((room) => `<section class="sheet-page">${seatTable(e, room)}</section>`));
    const without = all.exams.filter((e) => e.without.length).map((e) => `<li>${esc(e.code)}: no seat for ${esc(e.without.join(", "))}. Work the plan out again.</li>`).join("");
    const dialog = openDialog(`<h2>Who sits where</h2>${without ? `<ul class="notes">${without}</ul>` : ""}<div class="scroll tall">${pages.join("")}</div>
      <div class="inline-actions"><button type="button" class="btn primary" data-print>Print, one page for each room</button><button type="button" class="btn" data-close>Close</button></div>`, "Who sits where");
    dialog.querySelector("[data-print]").addEventListener("click", () => { dialog.close(); printSheet(pages.join("")); });
  };
  actions.printExams = () => {
    const p = current();
    const chosen = $("examGroup").selectedOptions[0];
    printSheet(`<h1>${esc(p.name)}</h1><p>${esc(chosen?.value ? chosen.textContent : days(p))}</p>${$("examTable").innerHTML}`);
  };

  // ---- students who need more time ----------------------------------------------------------
  const needRows = (some) => some.map((s) => `<li><div><strong>${esc(s.name || s.roll)}</strong><div class="muted">${esc([s.name && s.roll, s.group, s.extra && `${s.extra} minutes more`, s.step_free && "step-free room"].filter(Boolean).join(" · "))}</div></div>
    <button type="button" class="btn small" data-act="dropNeed" data-id="${esc(s.id)}">Remove</button></li>`).join("") || '<li class="muted">Nobody yet.</li>';
  actions.examNeeds = async () => {
    const { students } = await api(attendance("/exam-needs"));
    const dialog = openDialog(`<h2>Students who need more in exams</h2>
      <p class="muted">They write at the same time as their group, in a room of their own. Only the admin sees this list. It is encrypted, and no plan says who it is.</p>
      <ul id="needList" class="rows">${needRows(students)}</ul>
      <form id="needForm" class="form-grid"><label>Roll number <input name="roll" required maxlength="60" /></label><label>Group, if several have this number <input name="group" maxlength="80" /></label>
        <label>Minutes more <input name="extra" type="number" min="0" max="240" value="30" required /></label><label class="check"><input type="checkbox" name="step_free" /> Needs a step-free room</label>
        <div class="inline-actions full"><button type="submit" class="btn primary">Add</button><button type="button" class="btn" data-close>Close</button></div></form>`, "Students who need more in exams");
    const form = dialog.querySelector("#needForm");
    onSubmit(form, async () => {
      const f = form.elements;
      const done = await send("PUT", attendance("/exam-needs"), { roll: f.roll.value, group: f.group.value, extra: Number(f.extra.value), step_free: f.step_free.checked });
      fill("needList", needRows(done.students));
      form.reset();
      return "Added. It counts for plans that are worked out from now on.";
    });
  };
  actions.dropNeed = async ({ id }) => {
    const done = await send("PUT", attendance("/exam-needs"), { roll: id, remove: true });
    fill("needList", needRows(done.students));
    return "Removed.";
  };

  $("examGroup").addEventListener("change", () => drawResult(current(), shown.may_plan));

  // ---- changing a plan -----------------------------------------------------------------
  const lineOf = (line) => ({ ...Object.fromEntries([...line.querySelectorAll("input")].map((i) => [i.name, i.value.trim()])), ...JSON.parse(line.dataset.more) });
  const lines = () => [...document.querySelectorAll("#examLines .exam-line")].map(lineOf)
    .filter((e) => e.code || e.title || e.groups)
    .map((e) => ({ ...e, groups: e.groups.split(/[,;]/).map((g) => g.trim()).filter(Boolean), students: Number(e.students) || 0, minutes: Number(e.minutes) || 180 }));
  $("examForm").addEventListener("input", () => { touched(); });
  actions.addExam = () => { touched(); $("examLines").insertAdjacentHTML("beforeend", examLine()); $("examLines").lastElementChild.querySelector("input").focus(); };
  actions.moreExam = (_d, button) => {
    const line = button.closest("tr");
    const e = lineOf(line);
    askForm(e.code || "This exam", `<label class="full">Department <input name="department" maxlength="80" value="${esc(e.department)}" /></label>
      <p class="muted full">Some students need more time or a step-free room. They write in a room of their own. If the lists of students say who they are, those lists count, and not these numbers.</p>
      <label>Students in an own room <input name="special" type="number" min="0" max="20000" value="${esc(e.special)}" /></label><label>Minutes more for them <input name="extra" type="number" min="0" max="240" value="${esc(e.extra)}" /></label>
      <label class="check full"><input type="checkbox" name="step_free" ${e.step_free ? "checked" : ""} /> The room has to be step-free</label>`, "Done", async (_values, form) => {
      const f = form.elements;
      const more = { department: f.department.value.trim(), special: Number(f.special.value) || 0, extra: Number(f.extra.value) || 0, step_free: f.step_free.checked };
      touched();
      line.dataset.more = JSON.stringify(more);
      button.textContent = extras(more) ? "More ✓" : "More";
      button.title = extras(more);
    });
  };
  function drawAway() {
    const names = new Map(shown.teachers.map((t) => [t.email, t.name]));
    fill("examAway", away.map((a, n) => `<li><span>${esc(names.get(a.email) || a.email)}, ${esc(dayName(a.day, true))}</span><button type="button" class="btn small" data-act="dropAway" data-n="${n}">Remove</button></li>`).join(""));
  }
  actions.addAway = () => {
    const [who, day] = [$("examAwayWho").value, $("examAwayDay").value];
    if (!who || !day) throw new Error("Choose a teacher and a day.");
    if (!away.some((a) => a.email === who && a.day === day)) away.push({ email: who, day });
    touched();
    drawAway();
  };
  actions.dropAway = ({ n }) => { away.splice(Number(n), 1); touched(); drawAway(); };
  actions.dropExam = (_d, button) => { touched(); button.closest("tr").remove(); };

  async function save() {
    const f = $("examForm").elements;
    const body = {
      name: f.name.value, first_day: f.first_day.value, last_day: f.last_day.value, exams: lines(),
      settings: {
        sessions: f.sessions.value.split(/[,;\s]+/).filter(Boolean), per_day: Number(f.per_day.value), room_fill: Number(f.room_fill.value), seats_per_invigilator: Number(f.seats_per_invigilator.value), per_row: Number(f.per_row.value), away,
        sundays: f.sundays.checked, only_exam_rooms: f.only_exam_rooms.checked, invigilators: [...document.querySelectorAll("#examTeachers input:checked")].map((i) => i.value),
      },
    };
    const saved = await send(open === "new" ? "POST" : "PUT", open === "new" ? address("/plans") : ofPlan(), body);
    open = saved.plan_id;
    edited = false;
    await draw();
    return saved;
  }
  onSubmit("examForm", async () => { await save(); return "Saved. Press Work it out."; });
  actions.solveExams = async (_d, button) => {
    const form = $("examForm");
    if (!form.reportValidity()) return undefined;
    if (edited || open === "new") await save();
    button.textContent = "Looking for the best plan. This can take half a minute.";
    try {
      await send("POST", ofPlan("/solve"));
    } catch (err) {
      say(form, err.message, true);
      return undefined;
    } finally {
      button.textContent = "Work it out";
    }
    await draw();
    $("examResult").scrollIntoView({ block: "start" });
    return shown.may_approve ? "Here is the plan. Look at it, then publish it." : "Here is the plan. Look at it, then ask for approval.";
  };
  onChange("examFile", async (_name, input) => {
    const file = input.files[0];
    if (!file) return undefined;
    const r = await send("POST", address("/read-file"), { file_name: file.name, file_base64: (await readFile(file, "readAsDataURL")).split(",").pop() });
    input.value = "";
    touched();
    $("examLines").innerHTML = [...lines(), ...r.exams].map(examLine).join("");
    return `${plural(r.exams.length, "exam")} read.${r.left_out_in_all ? ` ${plural(r.left_out_in_all, "line")} left out: ${r.left_out.slice(0, 3).map((l) => `line ${l.line}, ${l.why}`).join(" ")}` : ""} Look at them, then save.`;
  });

  // ---- publishing --------------------------------------------------------------------------
  const ready = () => {
    if (edited) throw new Error("You have changed something. Save it and work the plan out again first.");
    return { revision: current().result.revision };
  };
  actions.askExams = async () => { await send("POST", ofPlan("/ask-approval"), ready()); await draw(); return "The plan waits for approval by your admin."; };
  actions.sendBackExams = () => (shown.may_approve
    ? askForm("Send the plan back", '<label class="full">What should change? <input name="remark" maxlength="300" /></label>', "Send it back", async (f) => { await send("POST", ofPlan("/send-back"), { remark: f.remark }); await draw(); return "Sent back."; }) && undefined
    : send("POST", ofPlan("/send-back"), { remark: "" }).then(draw));
  actions.publishExams = async () => {
    const done = await send("POST", ofPlan("/publish"), ready());
    await load();
    await changed();
    return `Published: ${plural(done.exams, "exam")} in ${plural(done.bookings, "room booking")}.`;
  };
  actions.withdrawExams = async () => {
    if (!await ask(`Take ${current().name} back?`, "The exams that have not begun yet leave the timetable, and nobody sees the plan any more. You can change it and publish it again.", "Take it back")) return undefined;
    await send("POST", ofPlan("/withdraw"));
    return changed("Taken back.");
  };
  actions.deleteExams = async () => {
    if (open !== "new") {
      if (!await ask(`Delete ${current().name}?`, "This cannot be undone.", "Delete it")) return undefined;
      await api(ofPlan(), { method: "DELETE" });
    }
    open = "";
    edited = false;
    await draw();
    return "Deleted.";
  };
  actions.examsCsv = () => download(ofPlan("/plan.csv"), "exams.csv");

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => {
    open = "";
    edited = false;
    shown = NOTHING;
    away = [];
    fill("myExams", "");
    $("examForm").reset();
    $("examLines").innerHTML = "";
  });
})();
