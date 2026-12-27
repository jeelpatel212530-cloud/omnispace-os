/*
 * Attendance: who of the staff is here, a teacher's classes with their students, reports, and for the admin the groups,
 * the lists and the switch. Off until the admin switches it on; roles.js knows who sees which part.
 */
(() => {
  const TAB = "tab-attendance";
  const MARKS = { P: "Present", L: "Late", E: "Excused", A: "Absent" };
  const view = { name: "", day: "", staffDay: "" };
  let open = null; // the class on the screen: what the server said, and the marks chosen since
  let classes = [];
  let groups = [];
  let courses = [];
  let teachers = [];
  let people = [];
  let file = null; // the list of students that was looked at and can now be saved
  const address = (rest = "") => `/api/v1/attendance/${here()}${rest}`;
  const today = () => campusParts().date;

  // ---- which part --------------------------------------------------------------
  function show(name) {
    const visible = [...document.querySelectorAll("#attendanceViews button:not(.hidden)")].map((b) => b.dataset.view);
    view.name = visible.includes(name) ? name : visible[0];
    if (!state.data.attendance.students && !state.data.attendance.staff) view.name = "settings";
    document.querySelectorAll("#attendanceViews button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view.name)));
    document.querySelectorAll(`#${TAB} [data-attendance]`).forEach((el) => el.classList.toggle("hidden", el.dataset.attendance !== view.name));
    $("attendanceViews").classList.toggle("hidden", visible.length < 2);
    return PARTS[view.name]();
  }
  const draw = () => show(view.name);
  actions.attendanceView = ({ view: name }) => show(name);

  // ---- today: I am here ------------------------------------------------------------
  async function drawToday() {
    view.day ||= today();
    if (open) {
      ["classesCard", "hereCard"].forEach((x) => $(x).classList.add("hidden"));
      $("classCard").classList.remove("hidden");
    }
    await Promise.all([!open && drawRequests(), may("staffHere") && !open && drawHere(), may("myAttendance") && drawMine(), may("takeAttendance") && !open && drawClasses()]);
  }
  async function drawHere() {
    const { today: now, days } = await api(address("/staff/mine"));
    const isHere = now.came_at && !now.went_at;
    $("hereState").textContent = isHere ? "Here" : now.went_at ? "Left" : "Not yet";
    $("hereState").className = `badge ${isHere ? "AVAILABLE" : "plain"}`;
    $("hereText").textContent = isHere ? `You are here since ${clock(now.came_at)}.` : now.went_at ? `You came at ${clock(now.came_at)} and left at ${clock(now.went_at)}.` : "Say when you come and when you go.";
    fill("hereButtons", isHere ? '<button type="button" class="btn" data-act="iAmHere" data-here="">I am leaving</button>'
      : `<button type="button" class="btn primary" data-act="iAmHere" data-here="yes">${now.went_at ? "I am back" : "I am here"}</button>`);
    fill("myDays", days.map((d) => `<li><span>${esc(dayName(d.day, true))}</span><span>${esc(timesOf(d))}</span></li>`).join("") || '<li class="muted">Nothing yet.</li>');
  }
  const timesOf = (d) => (d.came_at ? `${clock(d.came_at)} to ${d.went_at ? clock(d.went_at) : "–"}` : "–");
  actions.iAmHere = async ({ here: yes }) => {
    await send("POST", address("/staff/here"), { here: Boolean(yes) });
    await drawHere();
    return yes ? "Noted. Have a good day." : "Noted. See you.";
  };

  // ---- today: a student's own ----------------------------------------------------------
  async function drawMine() {
    const mine = await api(address("/mine"));
    fill("myAttendance", mine.courses.length ? `<ul class="rows">${mine.courses.map((c) => `<li><div><strong>${esc(c.course)}</strong><div class="muted">${esc([`${c.present + c.late} of ${plural(c.classes - c.excused, "class", "classes")}`, c.late && `${c.late} late`, c.excused && `${c.excused} excused`].filter(Boolean).join(" · "))}</div></div>
        <span class="badge ${c.percent === null ? "plain" : c.percent < mine.enough ? "WARNING" : "AVAILABLE"}">${c.percent === null ? "–" : `${c.percent}%`}</span></li>`).join("")}</ul>
      ${mine.courses.map((c) => (c.needed ? `<p>${esc(c.course)}: ${c.outlook.left && !c.outlook.can_reach ? `the ${plural(c.outlook.left, "class", "classes")} left in the timetable are not enough for ${mine.enough}%. Talk to your teacher.` : `come to the next ${plural(c.needed, "class", "classes")} and you have ${mine.enough}%.${c.needed > 60 ? " That is a lot: talk to your teacher." : ""}`}</p>`
        : c.outlook.left && c.percent !== null ? `<p>${esc(c.course)}: ${plural(c.outlook.left, "class", "classes")} left.${c.can_miss < c.outlook.left ? ` You can miss ${c.can_miss || "none"} of the next ones and still have ${mine.enough}%.` : ""}</p>` : "")).join("")}
      <p class="muted">You need ${mine.enough}% in each course. Is something wrong? Your teacher can correct it for 7 days, and your office for 30.</p>
      <details><summary>My last classes</summary><ul class="rows plain">${mine.classes.map((c) => `<li><span>${esc(c.course)}, ${esc(when(c.start_time))}</span><span>${MARKS[c.mark]}${c.asked ? ` <span class="badge ${c.asked === "WAITING" ? "WARNING" : "plain"}">${ASKED[c.asked]}</span>` : ""}
        ${c.can_ask && c.mark !== "P" && c.asked !== "WAITING" ? `<button type="button" class="btn small" data-act="askCorrection" data-record="${esc(c.record_id)}" data-mark="${c.mark}" data-course="${esc(c.course)}, ${esc(when(c.start_time))}">This is wrong</button>` : ""}</span></li>`).join("")}</ul></details>`
      : '<p class="muted">Nothing has been recorded about you yet. If your class is already taking attendance here, ask your office whether your email address is in the list.</p>');
  }

  const ASKED = { WAITING: "You asked", ACCEPTED: "Corrected", DECLINED: "Not changed" };
  const WISHES = { P: "I was there", L: "I came late", E: "I was excused" };
  actions.askCorrection = ({ record, mark, course }) => {
    askForm("Ask for a correction", `<p class="full">${esc(course)}: you are marked as ${MARKS[mark].toLowerCase()}.</p>
      <label class="full">What is right? <select name="wants" autofocus>${Object.entries(WISHES).filter(([m]) => m !== mark).map(([m, text]) => `<option value="${m}">${text}</option>`).join("")}</select></label>
      <p class="muted full">Your teacher decides. If you were ill, show them your note: OmniSpace does not ask why, and does not keep it.</p>`, "Ask my teacher", async (f) => {
      await send("POST", address("/mine/ask"), { record_id: record, wants: f.wants });
      await drawMine();
      return "Your teacher sees it now.";
    });
  };

  // ---- today: corrections that students ask for ------------------------------------------------
  async function drawRequests() {
    const found = may("takeAttendance") ? (await api(address("/requests"))).requests : [];
    $("requestsCard").classList.toggle("hidden", !found.length);
    fill("requestList", found.map((r) => `<li><div><strong>${esc(r.name || r.roll)}</strong> <span class="muted">${esc(r.group)}</span>
      <div>${esc(r.course)}, ${esc(when(r.start_time))}: marked as ${MARKS[r.was].toLowerCase()}, says "${WISHES[r.wants]}".${r.came_at ? ` Seen at ${esc(clock(r.came_at))}.` : ""}</div></div>
      <div class="inline-actions"><button type="button" class="btn small primary" data-act="decideCorrection" data-id="${esc(r.request_id)}" data-yes="yes">Correct it</button><button type="button" class="btn small" data-act="decideCorrection" data-id="${esc(r.request_id)}" data-yes="">Leave it</button></div></li>`).join(""));
  }
  actions.decideCorrection = async ({ id, yes }) => {
    await send("POST", address(`/requests/${encodeURIComponent(id)}`), { accept: Boolean(yes) });
    await Promise.all([drawRequests(), drawClasses(), countAlerts()]);
    return yes ? "Corrected." : "It stays as it is. The student sees that.";
  };
  /** A number at the word Attendance in the menu: what waits for me. */
  async function countAlerts() {
    const button = document.querySelector(`[data-tab="${TAB}"]`);
    button.querySelector(".tab-count")?.remove();
    if (!state.data?.attendance?.students || !(may("myAttendance") || may("takeAttendance"))) return;
    const a = await api(address("/alerts")).catch(() => null);
    const many = a ? a.waiting + a.low.length : 0;
    button.querySelector(".tab-count")?.remove();
    if (many) button.insertAdjacentHTML("beforeend", ` <span class="tab-count">${many}<span class="sr-only"> ${a.waiting ? "corrections to decide" : "courses below the limit"}</span></span>`);
  }

  // ---- today: classes --------------------------------------------------------------------
  const counted = (c) => `${c.counts.P + c.counts.L} of ${c.counts.P + c.counts.L + c.counts.E + c.counts.A} present`;
  function classRow(c) {
    const [text, look] = c.state === "TAKEN" ? [counted(c), "AVAILABLE"] : c.state === "PARTLY" ? [`${c.missing.join(", ")} not taken yet`, "WARNING"] : c.state === "MACHINE" ? ["From the machine, not confirmed", "WARNING"] : new Date(c.start_time) > new Date() ? ["Not yet", "plain"] : ["Not taken", "WARNING"];
    return `<li><div><strong>${esc(c.course)}</strong>${c.group ? `, ${esc(c.group)}` : c.groups > 1 ? `, ${c.groups} groups` : ""} <span class="badge ${look}">${esc(text)}</span>
      <div class="muted">${esc(span(c.start_time, c.end_time))} · room ${esc(c.room)}</div></div>
      <button type="button" class="btn ${c.state === "TAKEN" || c.why_not ? "" : "primary"}" data-act="openClass" data-id="${esc(c.event_id)}">${c.why_not ? "Look" : c.state === "TAKEN" ? "Correct" : "Take attendance"}</button></li>`; // PARTLY: opens with the group that is still missing
  }
  async function drawClasses() {
    $("attendanceDate").value = view.day;
    $("classCard").classList.add("hidden");
    $("classesCard").classList.remove("hidden");
    $("hereCard").classList.toggle("hidden", !may("staffHere"));
    ({ classes } = await api(address(`/today?day=${view.day}`)));
    const isAdmin = may("manageAttendance");
    const everyClass = state.data.my_rights.take_attendance; // allowed by the admin on top: all classes, for a student those of their group
    const theirs = classes.filter((c) => c.theirs);
    const rest = classes.filter((c) => !c.theirs);
    const list = (rows) => `<ul class="rows">${rows.map(classRow).join("")}</ul>`;
    const taken = classes.filter((c) => c.state === "TAKEN").length;
    fill("attendanceClasses", !classes.length ? `<p class="muted">${isAdmin ? "No class on this day has a group of students. Add the groups and their courses first." : everyClass ? "No class on this day." : "None of your classes is on this day. Your admin says which courses you teach."}</p>`
      : isAdmin ? `<p class="muted">Attendance was taken in ${taken} of ${plural(classes.length, "class", "classes")}.</p>${list(rest)}`
        : theirs.length ? list(theirs) + (rest.length ? `<details><summary>${everyClass ? "Classes of others" : "Courses without a named teacher"} (${rest.length})</summary>${list(rest)}</details>` : "") : list(rest));
  }
  actions.attendanceDay = ({ by }) => { view.day = by === "0" ? today() : addDays(view.day, Number(by)); return drawClasses(); };
  $("attendanceDate").addEventListener("change", (e) => { if (e.target.value) { view.day = e.target.value; drawClasses().catch((err) => toast(err.message, true)); } });

  // ---- one class ----------------------------------------------------------------------------
  async function openClass(id, group = "") {
    const shown = await api(address(`/classes/${encodeURIComponent(id)}${group ? `?group_id=${encodeURIComponent(group)}` : ""}`));
    open = { ...shown, marks: new Map(shown.students.map((s) => [s.roll, s.mark])) };
    ["classesCard", "hereCard"].forEach((x) => $(x).classList.add("hidden"));
    $("classCard").classList.remove("hidden");
    $("classTitle").textContent = [open.course, open.group].filter(Boolean).join(", ");
    const corrected = open.changes?.at(-1);
    const from = open.taken_by === "MACHINE" ? "the machine" : open.taken_by;
    $("classInfo").textContent = [`${dayName(campusParts(open.start_time).date)}, ${span(open.start_time, open.end_time)}, room ${open.room}.`,
      open.state === "TAKEN" && `Taken by ${from}, ${when(open.taken_at)}.`, corrected && `Last corrected by ${corrected.by}, ${when(corrected.at)}.`,
      open.state === "MACHINE" && `These marks are from ${open.by_code ? "the code on the screen" : "the machine"}. Check them and save.`, open.why_not].filter(Boolean).join(" ");
    fill("classGroups", open.choices.length > 1 ? `<span>${open.group ? "Group:" : "Which group is in this class?"}</span>${open.choices.map((g) => `<button type="button" class="pill" data-act="openClass" data-id="${esc(id)}" data-group="${esc(g.group_id)}" aria-pressed="${g.group_id === open.group_id}">${esc(g.name)}${g.taken ? " ✓<span class=\"sr-only\">, taken</span>" : ""}</button>`).join("")}` : "");
    $("btnShowCode").classList.toggle("hidden", Boolean(open.why_not) || !open.students.length || !(may("manageAttendance") || state.role === "INSTRUCTOR") || new Date(open.end_time) <= new Date());
    const locked = open.why_not ? "disabled" : "";
    fill("classList", open.students.map((s) => `<li><span class="who"><strong>${esc(s.name || s.roll)}</strong> <span class="muted">${esc([s.name && s.roll, s.came_at && `came ${clock(s.came_at)}`].filter(Boolean).join(" · "))}</span></span>
      <span class="mark-buttons" role="group" aria-label="${esc(s.name || s.roll)}">${Object.entries(MARKS).map(([m, word]) => `<button type="button" class="mark ${m}" data-act="mark" data-roll="${esc(s.roll)}" data-mark="${m}" aria-pressed="${s.mark === m}" aria-label="${word}" title="${word}" ${locked}>${word[0]}<span class="rest">${word.slice(1)}</span></button>`).join("")}</span></li>`).join("")
      || (open.group ? '<li class="muted">This group has no students yet. The admin adds them.</li>' : ""));
    $("classForm").elements.rest.value = open.state === "MACHINE" ? "A" : "P";
    $("classForm").classList.toggle("hidden", !open.students.length || Boolean(open.why_not));
    count();
    $("classTitle").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  // the code that students scan: a new one every few seconds, as long as this window is open
  actions.showCode = async () => {
    const { event_id: id, group_id: group } = open;
    const path = address(`/classes/${encodeURIComponent(id)}/code`);
    await send("PUT", path, { on: true });
    const dialog = openDialog('<h2 id="codeTitle"></h2><p>Scan this with your phone. You have to be signed in to OmniSpace there.</p><svg id="codePicture" role="img" aria-label="The code to scan. It changes every 20 seconds."></svg><p id="codeCount" class="big-line" aria-live="polite"></p><div class="inline-actions"><button type="button" class="btn primary" data-close>Stop and look at the list</button></div>', "Check in with a code");
    let timer = 0;
    const next = async () => {
      try {
        const c = await api(path);
        if (!dialog.open) return;
        $("codeTitle").textContent = c.title;
        $("codePicture").setAttribute("viewBox", `-4 -4 ${c.size + 8} ${c.size + 8}`);
        $("codePicture").innerHTML = `<path d="${c.path}" />`;
        $("codePicture").dataset.link = c.link;
        $("codeCount").textContent = `${c.came} of ${c.of} have checked in`;
        timer = setTimeout(next, Math.min(4000, c.seconds * 1000 + 100));
      } catch (err) {
        if (!dialog.open) return;
        $("codeCount").textContent = err.message;
        timer = setTimeout(next, 5000);
      }
    };
    dialog.addEventListener("close", async () => {
      clearTimeout(timer);
      await send("PUT", path, { on: false }).catch(() => undefined); // the class may be over
      await openClass(id, group).catch((err) => toast(err.message, true));
    }, { once: true });
    await next();
  };
  /** A student scanned the code of a class, with the camera of the phone or under QR codes. */
  window.checkInToClass = async (code) => {
    const done = await send("POST", address("/mine/scan"), { code });
    return `You are checked in: ${done.course}, ${clock(done.at)}.`;
  };
  function count() {
    const chosen = [...open.marks.values()];
    const others = chosen.filter((m) => !m).length;
    const n = Object.fromEntries(Object.keys(MARKS).map((m) => [m, chosen.filter((x) => x === m).length]));
    $("classRest").classList.toggle("hidden", !others);
    n[$("classForm").elements.rest.value] += others;
    $("classCounts").textContent = Object.entries(n).filter(([, many]) => many).map(([m, many]) => `${many} ${MARKS[m].toLowerCase()}`).join(", ");
  }
  $("classForm").addEventListener("change", count);
  actions.openClass = ({ id, group }) => openClass(id, group);
  actions.closeClass = () => { open = null; return drawToday(); }; // also "Are you here?", which was not kept up to date meanwhile
  actions.mark = ({ roll, mark }, button) => {
    const next = open.marks.get(roll) === mark && open.state !== "TAKEN" ? null : mark; // a second press takes it back, until it is saved
    open.marks.set(roll, next);
    button.parentElement.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mark === next)));
    count();
  };
  onSubmit("classForm", async (f) => {
    const marks = Object.fromEntries([...open.marks].filter(([, m]) => m));
    const done = await send("PUT", address(`/classes/${encodeURIComponent(open.event_id)}`), { group_id: open.group_id, marks, rest: f.rest });
    const [next] = done.missing; // another group that sits in the same class
    const id = open.event_id;
    if (next) {
      await openClass(id, next.group_id);
    } else {
      open = null;
      await drawClasses();
    }
    toast(`Saved: ${done.course}, ${done.group}, ${counted(done)}.${next ? ` Now ${next.name}.` : ""}`);
    await refreshState();
  });
  /** The assistant opens the class it talks about. */
  window.openClassAttendance = async (id, group) => {
    view.name = "today";
    openSection(TAB);
    await openClass(id, group);
  };

  // ---- staff -----------------------------------------------------------------------------------
  async function drawStaff() {
    view.staffDay ||= today();
    $("staffDate").value = view.staffDay;
    $("staffMonth").elements.month.value ||= view.staffDay.slice(0, 7);
    const shown = await api(address(`/staff/today?day=${view.staffDay}`));
    people = shown.people;
    const isToday = view.staffDay === today();
    $("staffTitle").textContent = isToday ? `${shown.here} of ${plural(people.length, "person", "people")} here now` : `${shown.came} of ${plural(people.length, "person", "people")} came ${dayName(view.staffDay)}`;
    fill("staffList", people.map((p, i) => {
      const [text, look] = !p.came_at ? [isToday ? "Not yet" : "Did not come", "plain"] : p.went_at || !isToday ? ["Left", "plain"] : ["Here", "AVAILABLE"];
      return `<li><div><strong>${esc(p.name)}</strong> <span class="badge ${look}">${text}</span><div class="muted">${esc([p.came_at && timesOf(p), words(ROLE_WORDS[p.role] || p.role), p.number && `number ${p.number}`].filter(Boolean).join(" · "))}</div></div>
        ${may("manageAttendance") ? `<div class="inline-actions"><button type="button" class="btn small" data-act="correctDay" data-n="${i}">Correct</button><button type="button" class="btn small" data-act="staffNumber" data-n="${i}">Number</button></div>` : ""}</li>`;
    }).join("") || '<li class="muted">Nobody of the staff is on the list of people yet.</li>');
  }
  const ROLE_WORDS = { CENTRAL_ADMIN: "Admin", FACILITY_MANAGER: "Facility manager", INSTRUCTOR: "Teacher" };
  actions.staffDay = ({ by }) => { view.staffDay = addDays(view.staffDay, Number(by)); return drawStaff(); };
  $("staffDate").addEventListener("change", (e) => { if (e.target.value) { view.staffDay = e.target.value; drawStaff().catch((err) => toast(err.message, true)); } });
  actions.correctDay = ({ n }) => {
    const p = people[Number(n)];
    askForm(`${p.name}, ${dayName(view.staffDay, true)}`, `<label>Came <input name="came" type="time" value="${p.came_at ? clock(p.came_at) : ""}" autofocus /></label><label>Went <input name="went" type="time" value="${p.went_at ? clock(p.went_at) : ""}" /></label>
      <p class="muted full">Leave both empty if they were not here.</p>`, "Save", async (f) => {
      await send("PUT", address("/staff/day"), { email: p.email, day: view.staffDay, came: f.came, went: f.went });
      await drawStaff();
      return "Corrected.";
    });
  };
  actions.staffNumber = ({ n }) => {
    const p = people[Number(n)];
    askForm(`${p.name}'s number`, `<label class="full">The number that the attendance machine sends for this person <input name="number" maxlength="60" value="${esc(p.number || "")}" autofocus /></label>`, "Save", async (f) => {
      const { numbers } = await api(address("/settings"));
      const next = Object.fromEntries(Object.entries(numbers).filter(([, email]) => email !== p.email));
      if (f.number.trim()) next[f.number.trim()] = p.email;
      await send("PUT", address("/staff/numbers"), { numbers: next });
      await drawStaff();
      return "Saved.";
    });
  };
  onSubmit("staffMonth", (f) => download(address(`/staff/month.csv?month=${f.month}`), `staff-${f.month}.csv`));

  // ---- reports ------------------------------------------------------------------------------------
  async function drawReports() {
    const found = (await api(address("/reports"))).groups;
    fillSelect("reportGroup", found.map((g) => [g.group_id, `${g.name} (${g.count})`]));
    if (!$("registerForm").elements.last.value) {
      $("registerForm").elements.last.value = today();
      $("registerForm").elements.first.value = `${today().slice(0, 7)}-01`;
    }
    $("registerForm").classList.toggle("hidden", !found.length);
    if (!found.length) return fill("reportTable", '<p class="muted">There is no group of students yet.</p>');
    const r = await api(address(`/groups/${encodeURIComponent($("reportGroup").value)}/report`));
    const cell = (n) => `<td class="${n !== null && n < r.enough ? "is-low" : ""}">${n === null || n === undefined ? "–" : `${n}%`}</td>`;
    const low = r.students.filter((s) => s.percent !== null && s.percent < r.enough).length;
    return fill("reportTable", r.courses.length ? `<p>${low ? `${plural(low, "student")} below ${r.enough}%.` : `Everybody has at least ${r.enough}%.`}</p>
      <div class="table-wrap"><table class="table"><thead><tr><th>Student</th><th>All</th>${r.courses.map((c) => `<th>${esc(c.course)}<div class="small">${plural(c.classes, "class", "classes")}</div></th>`).join("")}</tr></thead>
      <tbody>${r.students.map((s) => `<tr><td>${esc(s.name || s.roll)}${s.name ? `<div class="muted small">${esc(s.roll)}</div>` : ""}</td>${cell(s.percent)}${r.courses.map((c) => cell(s.courses[c.course])).join("")}</tr>`).join("")}</tbody></table></div>`
      : '<p class="muted">Attendance of this group has not been taken yet.</p>');
  }
  $("reportGroup").addEventListener("change", () => drawReports().catch((err) => toast(err.message, true)));
  const ofGroup = (rest) => address(`/groups/${encodeURIComponent($("reportGroup").value)}/${rest}`);
  actions.reportCsv = () => download(ofGroup("report.csv"), "attendance.csv");
  onSubmit("registerForm", (f) => download(ofGroup(`register.csv?first=${f.first}&last=${f.last}`), "register.csv"));

  // ---- worth a look -----------------------------------------------------------------------------------
  async function drawInsights() {
    const found = (await api(address("/reports"))).groups;
    fillSelect("insightGroup", found.map((g) => [g.group_id, `${g.name} (${g.count})`]));
    if (!found.length) return fill("insightList", '<p class="muted">There is no group of students yet.</p>');
    const r = await api(address(`/groups/${encodeURIComponent($("insightGroup").value)}/insights`));
    const classLine = (c) => `<strong>${esc(c.course)}</strong>, ${esc(when(c.start_time))}`;
    const ends = (o) => (o.chance === undefined ? "" : ` If they go on as they did, they end between ${o.low}% and ${o.high}%.`);
    const toReach = (c) => `${esc(c.course)}: ${c.percent}%. ${c.outlook.left && !c.outlook.can_reach ? `Only ${plural(c.outlook.left, "class is", "classes are")} left, not enough for ${r.enough}%.` : `The next ${plural(c.needed, "class", "classes")} without a break bring them to ${r.enough}%.${ends(c.outlook)}`}`;
    const part = (title, rows) => (rows.length ? `<h4>${title}</h4><ul class="rows">${rows.join("")}</ul>` : "");
    const changed = r.students.filter((s) => s.findings.length);
    const low = r.students.filter((s) => s.low.length);
    const person = (s, lines) => `<li><div><strong>${esc(s.name || s.roll)}</strong>${s.name ? ` <span class="muted">${esc(s.roll)}</span>` : ""}${lines.map((l) => `<div>${l}</div>`).join("")}</div></li>`;
    return fill("insightList", (r.enough_classes ? "" : `<p class="muted">Attendance of ${plural(r.classes, "class", "classes")} was taken in the last ${r.days} days. Changes can only be seen after a few weeks.</p>`)
      + (part("Something has changed", changed.map((s) => person(s, s.findings.map((f) => esc(f.text)))))
      + part(`Below ${r.enough}% in a course`, low.map((s) => person(s, s.low.map(toReach))))
      + part(`Enough now, but perhaps not at the end`, r.close.map((s) => person(s, s.courses.map((c) => `${esc(c.course)}: ${c.percent}% now, ${plural(c.outlook.left, "class", "classes")} left.${ends(c.outlook)}`))))
      + part("Classes with unusually few students", r.empty_classes.map((c) => `<li><div>${classLine(c)}<div class="muted">${c.there} of ${c.of} came. Usually ${c.usual}% do. They are left out when looking for changes above, but they do count in the percentages.</div></div></li>`))
      + part("The machine and the list do not agree", r.please_check.map((c) => `<li><div>${classLine(c)}
        ${c.absent_but_seen.length ? `<div>Marked absent, but the machine saw them: ${esc(c.absent_but_seen.join(", "))}</div>` : ""}${c.present_but_not_seen.length ? `<div>Marked present, but the machine did not see them: ${esc(c.present_but_not_seen.join(", "))}</div>` : ""}
        <div class="muted">Either can be wrong. Please ask before you change anything.</div></div></li>`))
      || '<p class="muted">Nothing stands out.</p>'));
  }
  $("insightGroup").addEventListener("change", () => drawInsights().catch((err) => toast(err.message, true)));

  // ---- compare --------------------------------------------------------------------------------------
  const CLEAR = { LOWER: '<span class="badge WARNING">clearly lower</span>', HIGHER: '<span class="badge AVAILABLE">clearly higher</span>' };
  const asked = (more) => { const f = $("compareForm").elements; return new URLSearchParams({ ...more, first: f.first.value, last: f.last.value, group_id: f.group_id.value }); };
  async function drawCompare() {
    const f = $("compareForm").elements;
    const found = (await api(address("/reports"))).groups;
    const before = f.group_id.value;
    fillSelect("compareGroup", [["", "All groups"], ...found.map((g) => [g.group_id, g.name])]);
    f.group_id.value = found.some((g) => g.group_id === before) ? before : "";
    f.by.querySelector('[value="teacher"]').hidden = !(may("manageAttendance") || state.data.my_rights.see_attendance);
    const [time, side] = await Promise.all([api(address(`/over-time?${asked({ step: f.step.value })}`)), api(address(`/compare?${asked({ by: f.by.value })}`))]);
    f.first.value ||= time.first;
    f.last.value ||= time.last;
    $("overTimeText").textContent = time.classes ? `${plural(time.classes, "class", "classes")}, ${time.percent}% on average.` : "No attendance was taken in this time.";
    drawLine(time);
    const c = time.forecast;
    $("forecastText").textContent = !time.classes ? "" : !c.enough ? c.why : !c.points.length ? "The term is over, so there is no forecast."
      : `The forecast is ${c.in_words}. Tried on ${c.tried} numbers of the past it was off by ${c.off} points on average${c.method === c.simplest ? "; nothing more complicated was better." : `, and the simplest guess by ${c.simplest_off}.`} In ${c.sure} of 100 cases the number should lie in the light band, as long as things go on as before.`;
    fill("compareTable", side.rows.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>${esc(side.title)}</th><th>Classes</th><th>Attendance</th><th>Compared with the rest</th></tr></thead><tbody>${side.rows.map((r) => `<tr><td>${esc(r.name)}</td><td>${r.classes}</td>
      <td class="${r.percent < side.enough ? "is-low" : ""}">${r.percent}%${r.low === null ? "" : `<div class="muted small">${r.low}% to ${r.high}%</div>`}</td><td>${CLEAR[r.clear] || (r.low === null ? '<span class="muted">too few classes to say</span>' : '<span class="muted">can be chance</span>')}</td></tr>`).join("")}</tbody></table></div>` : '<p class="muted">Nothing to compare yet.</p>');
  }
  /** One line for what was counted, a dashed one with a band for the forecast. The table below says the same in numbers. */
  function drawLine(time) {
    const ahead = time.forecast.points;
    const all = [...time.points.map((p) => ({ ...p, value: p.percent })), ...ahead.map((p) => ({ ...p, isAhead: true }))];
    $("overTime").classList.toggle("hidden", all.length < 2);
    fill("overTimeTable", `<table class="table"><thead><tr><th>From</th><th>Classes</th><th>Attendance</th></tr></thead><tbody>${all.map((p) => `<tr><td>${esc(dayName(p.from, true))}</td><td>${p.isAhead ? "forecast" : p.classes}</td><td>${p.value}%${p.isAhead ? ` (${p.low}% to ${p.high}%)` : ""}</td></tr>`).join("")}</tbody></table>`);
    if (all.length < 2) return;
    const [W, H, left, right, top, low] = [760, 240, 44, 16, 14, 28];
    const least = Math.max(0, Math.floor((Math.min(time.enough, ...all.map((p) => p.low ?? p.value)) - 5) / 10) * 10);
    const x = (n) => left + (n * (W - left - right)) / (all.length - 1);
    const y = (v) => top + ((100 - v) * (H - top - low)) / (100 - least);
    const path = (points) => points.map(([a, b], n) => `${n ? "L" : "M"}${a.toFixed(1)} ${b.toFixed(1)}`).join("");
    const counted = time.points.map((p, n) => [x(n), y(p.percent)]);
    const start = counted.length - 1;
    const dashed = [counted[start], ...ahead.map((p, n) => [x(start + 1 + n), y(p.value)])];
    const band = [counted[start], ...ahead.map((p, n) => [x(start + 1 + n), y(p.high)]), ...ahead.map((p, n) => [x(start + 1 + n), y(p.low)]).reverse()];
    const lines = [];
    for (let v = least; v <= 100; v += least < 50 ? 25 : 10) lines.push(`<line class="grid" x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}" /><text x="${left - 8}" y="${y(v) + 4}" text-anchor="end">${v}%</text>`);
    const every = Math.ceil(all.length / 7);
    $("overTimeChart").setAttribute("viewBox", `0 0 ${W} ${H}`);
    $("overTimeChart").innerHTML = `${lines.join("")}${all.map((p, n) => (n % every ? "" : `<text x="${x(n)}" y="${H - 8}" text-anchor="${n ? n > all.length - 2 ? "end" : "middle" : "start"}">${esc(dayName(p.from, true).replace(/^\w+,? /, ""))}</text>`)).join("")}
      <line class="limit" x1="${left}" x2="${W - right}" y1="${y(time.enough)}" y2="${y(time.enough)}" /><text x="${left + 4}" y="${y(time.enough) + 14}">needed: ${time.enough}%</text>
      ${ahead.length ? `<path class="band" d="${path(band)}Z" /><path class="line ahead" d="${path(dashed)}" />` : ""}<path class="line" d="${path(counted)}" />
      <line class="cross hidden" y1="${top}" y2="${H - low}" /><circle class="spot hidden" r="5" />`;
    const chart = $("overTimeChart");
    const point = (n) => {
      const p = all[n];
      const at = [x(n), y(p.value)];
      chart.querySelector(".cross").setAttribute("x1", at[0]);
      chart.querySelector(".cross").setAttribute("x2", at[0]);
      chart.querySelector(".spot").setAttribute("cx", at[0]);
      chart.querySelector(".spot").setAttribute("cy", at[1]);
      chart.querySelectorAll(".cross, .spot").forEach((el) => el.classList.remove("hidden"));
      $("overTimeNow").textContent = `From ${dayName(p.from, true)}: ${p.isAhead ? `probably ${p.value}%, between ${p.low}% and ${p.high}%` : `${p.value}% in ${plural(p.classes, "class", "classes")}`}`;
    };
    chart.onpointermove = (e) => {
      const box = chart.getBoundingClientRect();
      point(Math.max(0, Math.min(all.length - 1, Math.round((((e.clientX - box.left) / box.width) * W - left) / ((W - left - right) / (all.length - 1))))));
    };
    point(start);
  }
  $("compareForm").addEventListener("change", () => drawCompare().catch((err) => toast(err.message, true)));
  $("compareForm").addEventListener("submit", (e) => e.preventDefault());
  actions.compareCsv = () => download(address(`/compare.csv?${asked({ by: $("compareForm").elements.by.value })}`), "attendance-compared.csv");
  actions.overTimeCsv = () => download(address(`/over-time.csv?${asked({ step: $("compareForm").elements.step.value })}`), "attendance-over-time.csv");

  // ---- groups ---------------------------------------------------------------------------------------
  async function drawGroups() {
    const found = await api(address("/groups"));
    ({ groups, courses_in_timetable: courses } = found);
    teachers = found.teachers.map((t) => [t.email, t.name]);
    fill("groupNames", groups.map((g) => `<option value="${esc(g.name)}"></option>`).join(""));
    fill("groupList", groups.map((g) => `<li><div><strong>${esc(g.name)}</strong> <span class="badge plain">${plural(g.count, "student")}</span>${g.department ? ` <span class="muted">${esc(g.department)}</span>` : ""}
      <div class="muted">${g.courses.length ? esc(g.courses.map((c) => (c.teacher ? `${c.course} (${teachers.find(([email]) => email === c.teacher)?.[1] || c.teacher})` : c.course)).join(", ")) : "No courses yet, so it is in no class."}</div></div>
      <div class="inline-actions"><button type="button" class="btn small" data-act="editGroup" data-id="${esc(g.group_id)}">Courses</button><button type="button" class="btn small" data-act="showStudents" data-id="${esc(g.group_id)}">Students</button>
      <button type="button" class="btn small danger" data-act="deleteGroup" data-id="${esc(g.group_id)}">Delete</button></div></li>`).join("") || '<li class="muted">No groups yet. Bring in a list of students below, or add a group.</li>');
  }
  const courseLine = (c = { course: "", teacher: "" }) => `<div class="course-line"><label><span class="sr-only">Course</span><input name="course" maxlength="120" list="courseNames" value="${esc(c.course)}" placeholder="Course, as in the timetable" /></label>
    <label><span class="sr-only">Teacher</span><select name="teacher"><option value="">Any teacher</option>${[...teachers, ...(c.teacher && !teachers.some(([email]) => email === c.teacher) ? [[c.teacher, c.teacher]] : [])].map(([email, name]) => `<option value="${esc(email)}" ${email === c.teacher ? "selected" : ""}>${esc(name)}</option>`).join("")}</select></label></div>`;
  actions.editGroup = ({ id }) => {
    const g = groups.find((x) => x.group_id === id);
    askForm(g ? g.name : "Add a group", `<label class="full">Name of the group <input name="name" required maxlength="80" value="${esc(g?.name || "")}" placeholder="CSE 4A" autofocus /></label>
      <label class="full">Department, to compare them <input name="department" maxlength="80" list="departmentNames" value="${esc(g?.department || "")}" placeholder="Computer Science" /></label><datalist id="departmentNames">${[...new Set(groups.map((x) => x.department).filter(Boolean))].map((d) => `<option value="${esc(d)}"></option>`).join("")}</datalist>
      <div class="full"><h4>Its courses, and who teaches them</h4><div id="courseLines">${[...(g?.courses || []), undefined].map((c) => courseLine(c)).join("")}</div>
      <button type="button" class="btn small" data-act="addCourseLine">One more course</button><datalist id="courseNames">${courses.map((c) => `<option value="${esc(c)}"></option>`).join("")}</datalist></div>
      <p class="muted full">Write each course as it is in the timetable. With a named teacher, only they and you can take attendance. Empty lines are left out.</p>`, "Save", async (_f, form) => {
      const chosen = [...form.querySelectorAll(".course-line")].map((line) => ({ course: line.querySelector("input").value, teacher: line.querySelector("select").value })).filter((c) => c.course.trim());
      const saved = await send(g ? "PUT" : "POST", address(g ? `/groups/${encodeURIComponent(id)}` : "/groups"), { name: form.elements.name.value, department: form.elements.department.value, courses: chosen });
      await drawGroups();
      return `${saved.name} is saved.`;
    });
  };
  actions.addCourseLine = () => { $("courseLines").insertAdjacentHTML("beforeend", courseLine()); $("courseLines").lastElementChild.querySelector("input").focus(); };
  actions.deleteGroup = async ({ id }) => {
    const g = groups.find((x) => x.group_id === id);
    if (!await ask(`Delete ${g.name}?`, `Its ${plural(g.count, "student")} and all of their attendance are deleted, also older ones. This cannot be undone.`, "Delete it")) return undefined;
    await api(address(`/groups/${encodeURIComponent(id)}`), { method: "DELETE" });
    await drawGroups();
    return `${g.name} is deleted.`;
  };

  // ---- the students of one group --------------------------------------------------------------------------
  const studentRows = (id, students) => students.map((s) => `<tr><td>${esc(s.roll)}</td><td>${esc(s.name)}${s.email ? `<div class="muted small">${esc(s.email)}</div>` : ""}</td>
    <td class="tight"><button type="button" class="btn small" data-act="editStudent" data-id="${esc(id)}" data-roll="${esc(s.roll)}" data-name="${esc(s.name)}" data-email="${esc(s.email)}">Change</button></td></tr>`).join("");
  const refill = (id, shown) => { fill("studentRows", studentRows(id, shown.students)); $("studentsTitle").textContent = `${shown.name}, ${plural(shown.count, "student")}`; return drawGroups(); };
  actions.showStudents = async ({ id }) => {
    const shown = await api(address(`/groups/${encodeURIComponent(id)}/students`));
    openDialog(`<h2 id="studentsTitle">${esc(shown.name)}, ${plural(shown.count, "student")}</h2><div class="table-wrap scroll tall"><table class="table"><thead><tr><th>Roll number</th><th>Name</th><th><span class="sr-only">Change</span></th></tr></thead><tbody id="studentRows">${studentRows(id, shown.students)}</tbody></table></div>
      <div class="inline-actions"><button type="button" class="btn" data-act="editStudent" data-id="${esc(id)}">Add a student</button><button type="button" class="btn" data-close>Close</button></div>`, shown.name);
  };
  actions.editStudent = ({ id, roll, name, email }) => {
    const save = (more) => send("POST", address(`/groups/${encodeURIComponent(id)}/student`), more).then((shown) => refill(id, shown));
    const dialog = askForm(roll ? name || roll : "Add a student", `<label>Roll number <input name="roll" required maxlength="30" value="${esc(roll || "")}" ${roll ? "readonly" : "autofocus"} /></label><label>Name <input name="name" maxlength="100" value="${esc(name || "")}" ${roll ? "autofocus" : ""} /></label>
      <label class="full">Email they sign in with, so that they can see their own attendance <input name="email" type="email" maxlength="200" value="${esc(email || "")}" /></label>
      ${roll ? '<div class="inline-actions full"><button type="button" class="btn small" data-gone="remove">Take off the list</button><button type="button" class="btn small danger" data-gone="forget">Forget completely</button></div>' : ""}`, "Save", async (f) => { await save(f); return "Saved."; });
    dialog.querySelectorAll("[data-gone]").forEach((b) => b.addEventListener("click", async () => {
      const forget = b.dataset.gone === "forget";
      if (!await ask(`${forget ? "Forget" : "Take off"} ${name || roll}?`, forget ? "Their name and all of their attendance are deleted. This cannot be undone." : "Their name is deleted. The attendance recorded so far stays, under the roll number only.", forget ? "Forget them" : "Take off the list")) return;
      try {
        await save({ roll, remove: true, forget });
        dialog.close();
        toast(forget ? "Everything about them is deleted." : "They are off the list.");
      } catch (err) { toast(err.message, true); }
    }));
  };

  // ---- a list from a file ------------------------------------------------------------------------------------
  const forgetFile = () => { file = null; $("btnSaveStudents").classList.add("hidden"); };
  $("studentsForm").addEventListener("input", (e) => { forgetFile(); if (e.target.name === "file") { fill("studentColumns", ""); $("studentsOutput").classList.add("hidden"); } });
  onSubmit("studentsForm", async (f, form) => {
    forgetFile();
    const chosen = form.elements.file.files[0];
    const columns = Object.fromEntries(["roll", "name", "email", "group"].map((c) => [c, f[`col_${c}`]]).filter(([, column]) => column));
    const body = { file_name: chosen.name, file_base64: await readFile(chosen, "readAsDataURL"), group: f.group, columns };
    const r = await send("POST", address("/students"), body);
    if (!r.columns.roll) {
      fill("studentColumns", `<p class="full">OmniSpace did not find the roll numbers. Which column is what?</p>${[["roll", "Roll number"], ["name", "Name"], ["email", "Email"], ["group", "Section or batch"]].map(([c, label]) => `<label>${label} <select name="col_${c}"><option value="">Not there</option>${r.all_columns.map((x) => `<option>${esc(x)}</option>`).join("")}</select></label>`).join("")}`);
      showBox("studentsOutput", "Choose the columns above and look again.", true);
      return;
    }
    if (r.needs_group) {
      showBox("studentsOutput", "This list does not say which group the students are in. Write the name of the group above, for example CSE 4A, and look again. Nothing has been saved yet.", true);
      form.elements.group.focus();
      return;
    }
    file = body;
    showBox("studentsOutput", { html: describe(r, false) });
    $("btnSaveStudents").classList.toggle("hidden", !r.count);
  });
  function describe(r, done) {
    return `<p><strong>${done ? "Saved" : "This is what OmniSpace found"}:</strong> ${plural(r.count, "student")} in ${plural(r.groups.length, "group")}.</p>
      <ul>${r.groups.slice(0, 40).map((g) => `<li>${esc(g.name)}: ${plural(g.count, "student")}${g.is_new ? ", a new group" : g.new || g.gone ? `, ${g.new} new, ${g.gone} no longer in the list` : ", nobody new"}</li>`).join("")}</ul>
      ${!done && r.sample.length ? `<p class="muted">For example: ${esc(r.sample.map((s) => [s.roll, s.name, s.email].filter(Boolean).join(" ")).join("; "))}.</p>` : ""}
      ${r.left_out_count ? `<h4>Lines left out or without email (${r.left_out_count})</h4><ul>${r.left_out.slice(0, 20).map((l) => `<li>Line ${l.line}: ${esc(l.why)}</li>`).join("")}</ul>` : ""}
      ${done && r.groups.some((g) => g.is_new) ? "<p>Now say which courses each new group has: press Courses.</p>" : done ? "" : '<p class="muted">Nothing has been saved yet.</p>'}`;
  }
  actions.saveStudents = async () => {
    const r = await send("POST", address("/students"), { ...file, apply: true });
    forgetFile();
    $("studentsForm").reset();
    fill("studentColumns", "");
    showBox("studentsOutput", { html: describe(r, true) });
    await drawGroups();
    return `${plural(r.count, "student")} saved.`;
  };

  // ---- settings --------------------------------------------------------------------------------------------------
  async function drawSettings() {
    const s = await api(address("/settings"));
    const f = $("attendanceSettings").elements;
    for (const name of ["students", "staff", "by_itself"]) f[name].checked = s[name];
    for (const name of ["late_after", "enough", "keep_days", "term_first", "term_last"]) f[name].value = s[name];
    $("machineInstitution").textContent = state.tenantId;
    $("machineAddress").textContent = `${location.origin}/api/v1/connectors/${state.tenantId}/attendance`;
    $("machineExample").textContent = `{"events": [{"person": "21CS045", "at": "${today()}T09:03:00", "room": "${state.data.spaces[0]?.code || "A101"}"}]}`;
  }
  onSubmit("attendanceSettings", async (f) => {
    await send("PUT", address("/settings"), {
      students: f.students === "on", staff: f.staff === "on", by_itself: f.by_itself === "on", late_after: Number(f.late_after), enough: Number(f.enough), keep_days: Number(f.keep_days), term_first: f.term_first, term_last: f.term_last });
    view.name = "settings";
    return changed(f.students === "on" ? "Saved. Next: the groups of students." : "Saved.");
  });
  actions.deleteAttendance = async () => {
    if (!await ask("Delete all attendance data?", "All groups, students and attendance of your institution, also of the staff and also older ones. This cannot be undone, and attendance is switched off.", "Delete everything")) return undefined;
    await api(address("/everything"), { method: "DELETE" });
    return changed("All attendance data is deleted, and attendance is switched off.");
  };

  const PARTS = { today: drawToday, staff: drawStaff, reports: drawReports, insights: drawInsights, compare: drawCompare, groups: drawGroups, settings: drawSettings };
  sections[TAB] = () => { countAlerts(); return draw(); };
  document.addEventListener("institution-changed", () => {
    Object.assign(view, { name: "", day: "", staffDay: "" });
    open = file = null;
    classes = groups = courses = teachers = people = [];
    ["studentsForm", "staffMonth", "registerForm", "compareForm"].forEach((id) => $(id).reset());
    forgetFile();
    ["classCard", "classForm"].forEach((id) => $(id).classList.add("hidden"));
  });
})();
