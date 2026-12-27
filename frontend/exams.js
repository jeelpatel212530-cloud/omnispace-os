/*
 * Exams. Whoever plans them gives the exams, the days and the starting times; the server looks for times, rooms and invigilators
 * (backend/exams.py). Everybody else sees the plans that are published.
 */
(() => {
  const TAB = "tab-exams";
  const STATUS = { DRAFT: ["Not worked out yet", "plain"], PLANNED: ["Worked out, not published", "WARNING"], PUBLISHED: ["Published", "AVAILABLE"] };
  let shown = { plans: [], teachers: [], defaults: {}, may_plan: false };
  let open = ""; // the plan on the screen, "new" for one that is not saved yet
  let edited = false;
  const address = (rest = "") => `/api/v1/exams/${here()}${rest}`;
  const ofPlan = (rest = "") => address(`/plans/${encodeURIComponent(open)}${rest}`);
  const current = () => shown.plans.find((p) => p.plan_id === open);
  const days = (p) => (p.first_day === p.last_day ? dayName(p.first_day, true) : `${dayName(p.first_day, true)} to ${dayName(p.last_day, true)}`);

  async function load() {
    shown = await api(address());
    if (open !== "new" && !current()) open = "";
  }
  async function draw() {
    if (edited) return; // the data changed somewhere else, but somebody is typing here
    await load();
    show();
  }
  function show() {
    $("examList").classList.toggle("hidden", Boolean(open));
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
  actions.newExams = () => actions.openExams({ id: "new" });
  actions.closeExams = async () => {
    if (edited && !await ask("Leave without saving?", "What you have changed in this plan is lost.", "Leave")) return undefined;
    open = "";
    edited = false;
    return draw();
  };

  // ---- one plan ---------------------------------------------------------------------
  const examLine = (e = {}) => `<tr class="exam-line">
    <td><input name="code" maxlength="60" value="${esc(e.code)}" aria-label="Course" /></td>
    <td><input name="title" maxlength="120" value="${esc(e.title)}" aria-label="Name" /></td>
    <td><input name="groups" maxlength="600" value="${esc((e.groups || []).join(", "))}" aria-label="Groups" /></td>
    <td><input name="students" type="number" min="0" max="20000" value="${esc(e.students || "")}" aria-label="Students" /></td>
    <td><input name="minutes" type="number" min="15" max="480" value="${esc(e.minutes || 180)}" aria-label="Minutes" /></td>
    <td><input name="day" type="date" value="${esc(e.day)}" aria-label="Only on this day" /></td>
    <td class="tight"><button type="button" class="btn small" data-act="dropExam" aria-label="Remove this exam">Remove</button></td></tr>`;

  function drawPlan() {
    const p = current();
    const planner = shown.may_plan;
    const published = p?.status === "PUBLISHED";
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
      for (const name of ["per_day", "room_fill", "seats_per_invigilator"]) f[name].value = s[name];
      for (const name of ["sundays", "only_exam_rooms"]) f[name].checked = s[name];
      fill("examTeachers", shown.teachers.map((t) => `<label class="check"><input type="checkbox" name="invigilator" value="${esc(t.email)}" ${s.invigilators.includes(t.email) ? "checked" : ""} /> ${esc(t.name)}</label>`).join("")
        || '<p class="muted">No teachers have joined yet.</p>');
      $("examLines").innerHTML = (p?.exams.length ? p.exams : [{}, {}, {}]).map(examLine).join("");
    }
    $("btnSolveExams").classList.toggle("hidden", !planner || published);
    drawResult(p, planner);
  }

  function drawResult(p, planner) {
    const r = p?.result;
    $("examResult").classList.toggle("hidden", !r);
    if (!r) return;
    const names = new Map(shown.teachers.map((t) => [t.email, t.name]));
    const byDay = groupBy(r.sittings, (s) => campusParts(s.start_time).date);
    const wanted = $("examGroup").value;
    const groups = [...new Map(r.sittings.flatMap((s) => s.groups).map((g) => [g.toLowerCase(), g])).values()].sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
    fillSelect("examGroup", [["", "All groups"], ...groups.map((g) => [g, g])]);
    const chosen = groups.includes(wanted) ? wanted : "";
    const rooms = (s) => s.rooms.map((room) => `<li><strong>${esc(room.code)}</strong>${room.cancelled ? ' <span class="badge CRITICAL">Cancelled</span>' : ""}, ${plural(room.students, "student")}${planner
      ? `<div class="muted small">${esc(room.invigilators.map((w) => names.get(w) || w).join(", ") || "Nobody looks after it yet")}</div>` : room.you ? ' <span class="badge WARNING">You look after this room</span>' : ""}</li>`).join("");
    const table = [...byDay].map(([day, sittings]) => {
      const rows = sittings.filter((s) => !chosen || s.groups.some((g) => g.toLowerCase() === chosen.toLowerCase()));
      return rows.length ? `<h4>${esc(dayName(day, true))}</h4><div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Exam</th><th>Groups</th><th>Rooms</th></tr></thead>
        <tbody>${rows.map((s) => `<tr><td>${esc(span(s.start_time, s.end_time))}</td><td><strong>${esc(s.code)}</strong>${s.title && s.title !== s.code ? `<div class="muted">${esc(s.title)}</div>` : ""}</td>
          <td>${esc(s.groups.join(", "))}</td><td><ul class="plain-list">${rooms(s)}</ul></td></tr>`).join("")}</tbody></table></div>` : "";
    }).join("");
    fill("examNotes", planner ? [...r.notes, ...(r.best_possible ? [] : ["This plan keeps every rule. With more time a better spread of the days might be found."])].map((n) => `<li>${esc(n)}</li>`).join("") : "");
    $("examNotes").classList.toggle("hidden", !$("examNotes").innerHTML);
    fill("examTable", table);
    fill("examButtons", !planner ? "" : `${p.status === "PLANNED" ? '<button type="button" class="btn primary" data-act="publishExams">Publish: into the timetable</button>' : ""}
      ${p.status === "PUBLISHED" ? '<button type="button" class="btn danger" data-act="withdrawExams">Take it back</button>' : ""}
      <button type="button" class="btn" data-act="examsCsv">Save as a spreadsheet</button>`);
  }
  $("examGroup").addEventListener("change", () => drawResult(current(), shown.may_plan));

  // ---- changing a plan -----------------------------------------------------------------
  const lines = () => [...document.querySelectorAll("#examLines .exam-line")].map((line) => Object.fromEntries([...line.querySelectorAll("input")].map((i) => [i.name, i.value.trim()])))
    .filter((e) => e.code || e.title || e.groups)
    .map((e) => ({ ...e, groups: e.groups.split(/[,;]/).map((g) => g.trim()).filter(Boolean), students: Number(e.students) || 0, minutes: Number(e.minutes) || 180 }));
  $("examForm").addEventListener("input", () => { edited = true; });
  actions.addExam = () => { edited = true; $("examLines").insertAdjacentHTML("beforeend", examLine()); $("examLines").lastElementChild.querySelector("input").focus(); };
  actions.dropExam = (_d, button) => { edited = true; button.closest("tr").remove(); };

  async function save() {
    const f = $("examForm").elements;
    const body = {
      name: f.name.value, first_day: f.first_day.value, last_day: f.last_day.value, exams: lines(),
      settings: {
        sessions: f.sessions.value.split(/[,;\s]+/).filter(Boolean), per_day: Number(f.per_day.value), room_fill: Number(f.room_fill.value), seats_per_invigilator: Number(f.seats_per_invigilator.value),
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
    return "Here is the plan. Look at it, then publish it.";
  };
  onChange("examFile", async (_name, input) => {
    const file = input.files[0];
    if (!file) return undefined;
    const r = await send("POST", address("/read-file"), { file_name: file.name, file_base64: (await readFile(file, "readAsDataURL")).split(",").pop() });
    input.value = "";
    edited = true;
    $("examLines").innerHTML = [...lines(), ...r.exams].map(examLine).join("");
    return `${plural(r.exams.length, "exam")} read.${r.left_out_in_all ? ` ${plural(r.left_out_in_all, "line")} left out: ${r.left_out.slice(0, 3).map((l) => `line ${l.line}, ${l.why}`).join(" ")}` : ""} Look at them, then save.`;
  });

  // ---- publishing --------------------------------------------------------------------------
  actions.publishExams = async () => {
    const done = await send("POST", ofPlan("/publish"), { revision: current().result.revision });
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
    shown = { plans: [], teachers: [], defaults: {}, may_plan: false };
    $("examForm").reset();
    $("examLines").innerHTML = "";
  });
})();
