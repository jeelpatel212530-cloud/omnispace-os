/*
 * Timetable and booking: the timetable by day or week, my bookings, a free room for a time, booking and
 * cancelling, and bringing a timetable in from a calendar or CSV file.
 */
(() => {
  const TAB = "tab-scheduler";
  const view = { name: "timetable", span: "day", date: "", building: "", room: "", shift: "", group: "" };
  let classes = []; // what the timetable shows now
  let asked = 0;

  // ---- which part of the section is open -----------------------------------
  function show(name) {
    view.name = name;
    document.querySelectorAll("#bookingViews button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === name)));
    $("viewTimetable").classList.toggle("hidden", !["timetable", "mine"].includes(name));
    $("timetableTools").classList.toggle("hidden", name === "mine");
    $("viewBook").classList.toggle("hidden", name !== "book");
    $("viewImport").classList.toggle("hidden", name !== "import");
    return draw();
  }
  actions.bookingView = ({ view: name }) => show(name);

  async function draw() {
    if (!state.data) return;
    view.date ||= campusParts().date;
    document.querySelector('#bookingViews [data-view="book"]').textContent = may("book") ? "Find or book a room" : "Find a free room";
    fillSelect("ttBuilding", [["", "All buildings"], ...buildingOptions()]);
    fillSelect("bookBuilding", [["", "Any building"], ...buildingOptions()]);
    $("ttBuilding").value = view.building;
    const rooms = state.data.spaces.filter((s) => !view.building || s.building_id === view.building);
    fillSelect("ttRoom", [["", "All rooms"], ...rooms.map((s) => [s.space_id, `${s.code}, ${s.name}`])]);
    if (view.room && !rooms.some((s) => s.space_id === view.room)) view.room = "";
    $("ttRoom").value = view.room;
    drawGroups();
    fillSelect("bookRoom", [["", "The smallest free room that fits"], ...roomOptions()]);
    if (["timetable", "mine"].includes(view.name)) await drawTimetable();
    if (!$("bookingForm").elements.date.value) proposeTime();
  }

  // ---- the timetable ----------------------------------------------------------
  const monday = (date) => addDays(date, -((new Date(`${date}T12:00:00Z`).getUTCDay() + 6) % 7));

  function shownDays() {
    if (view.name === "mine") return { from: campusParts().date, days: 90 };
    return view.span === "week" ? { from: monday(view.date), days: 7 } : { from: view.date, days: 1 };
  }

  async function drawTimetable() {
    const { from, days } = shownDays();
    $("ttDate").value = view.date;
    document.querySelectorAll("#ttSpan button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.span === view.span)));
    $("ttTitle").textContent = view.name === "mine" ? "My bookings from today on"
      : days === 1 ? dayName(from, true) : `${dayName(from, true)} to ${dayName(addDays(from, 6), true)}`;
    const mine = ++asked;
    const mineOnly = view.name === "mine";
    drawShifts(mineOnly);
    const extra = !mineOnly && shift() && windowOf(shift())[1] > 1440 ? 1 : 0; // a night shift ends on the next morning
    const query = new URLSearchParams({ tenant_id: state.tenantId, start_time: `${from}T00:00`, end_time: `${addDays(from, days + extra)}T00:00` });
    if (view.name === "mine") query.set("mine", "true");
    else if (view.room) query.set("space_id", view.room);
    const answer = await api(`/api/v1/scheduler/classes?${query}`);
    if (mine !== asked) return; // somebody chose something else in the meantime
    classes = answer.classes.filter((c) => c.status !== "CANCELLED" && (view.name === "mine" || ((!view.building || roomById(c.space_id)?.building_id === view.building) && (!view.group || (c.groups || []).includes(view.group)))));
    fill("timetable", view.name === "mine" ? myList() : view.span === "week" ? week(from) : day(from));
    lookForSameNames();
  }

  // ---- one class of students, and the colours of its subjects: backend/subject_colours.py ---------
  let [groups, groupsAreOf] = [[], null];
  async function drawGroups() {
    if (groupsAreOf !== state.data) {
      const now = groupsAreOf = state.data;
      const found = state.data.branch?.visiting ? null : await api(`/api/v1/scheduler/subjects?tenant_id=${here()}`).catch(() => null);
      if (groupsAreOf !== now) return;
      groups = found?.groups || [];
    }
    fillSelect("ttGroup", [["", "All groups"], ...groups.map((g) => [g, g])]);
    $("ttGroup").closest("label").classList.toggle("hidden", !groups.length);
    if (view.group && !groups.includes(view.group)) { view.group = ""; drawTimetable(); }
    $("ttGroup").value = view.group;
  }
  $("ttGroup").addEventListener("change", (e) => {
    view.group = e.target.value;
    if (view.group) Object.assign(view, { span: "week", room: "", building: "" }); // the timetable of one class is its week
    draw();
  });
  const COLOUR_NAMES = ["Red", "Brown", "Ochre", "Olive", "Green", "Pine", "Petrol", "Sea blue", "Blue", "Indigo", "Purple", "Plum",
    "Light red", "Light brown", "Light ochre", "Light olive", "Light green", "Turquoise", "Light petrol", "Sky blue", "Light indigo", "Violet", "Orchid", "Rose"];
  /** Every colour for one subject. Those of the other subjects of its classes cannot be chosen, and say whose they are. */
  window.chooseSubjectColour = async (course, after) => {
    const { subject } = await api(`/api/v1/scheduler/subjects?${new URLSearchParams({ tenant_id: state.tenantId, course })}`);
    if (!subject) throw new Error("This subject is not in the timetable any more.");
    const dialog = openDialog(`<h2>The colour of ${esc(subject.course)}</h2><p class="muted">It counts for everybody, in the timetable and in the exams. A crossed out colour belongs to another subject of the same class.</p>
      <div class="colours" role="group" aria-label="Colours">${COLOUR_NAMES.map((name, n) => {
        const by = subject.taken[n];
        const said = by ? `${name}, belongs to ${by}` : name;
        return `<button type="button" class="swatch sc${n}" data-n="${n}" aria-pressed="${n === subject.colour}" ${by ? "disabled" : ""} title="${esc(said)}" aria-label="${esc(said)}">${by ? "✕" : n === subject.colour ? "✓" : ""}</button>`;
      }).join("")}</div>
      <p class="form-msg error hidden" role="alert"></p><div class="inline-actions"><button type="button" class="btn" data-close>Close</button></div>`, `The colour of ${subject.course}`);
    dialog.querySelector(".colours").addEventListener("click", async (e) => {
      const button = e.target.closest("[data-n]");
      if (!button) return;
      try {
        await send("PUT", "/api/v1/scheduler/subjects/colour", { course, colour: Number(button.dataset.n) });
      } catch (err) { // somebody else was faster
        const msg = dialog.querySelector(".form-msg");
        msg.textContent = err.message;
        msg.classList.remove("hidden");
        return;
      }
      dialog.close();
      toast(`${subject.course} has its new colour.`);
      await after();
    });
  };
  actions.subjectColour = ({ course }) => window.chooseSubjectColour(course, drawTimetable);

  // ---- shifts and breaks: what belongs to them is said by backend/day_plan.py ---------
  const dayPlan = () => ({ shifts: [], breaks: [], ...state.data.active_org.day_plan });
  const shift = () => dayPlan().shifts.find((s) => s.name === view.shift);
  const inMinutes = (time) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));
  /** Begin and end in minutes after midnight; more than 1440 is on the next day. */
  const windowOf = (s) => { const [a, b] = [inMinutes(s.start), inMinutes(s.end)]; return [a, b > a ? b : b + 1440]; };
  /** A moment in minutes after this day began. */
  const minuteOf = (date, moment) => {
    const p = campusParts(moment);
    return Math.round((Date.parse(`${p.date}T00:00:00Z`) - Date.parse(`${date}T00:00:00Z`)) / 60000) + inMinutes(p.time);
  };
  /** The classes of a day, or of its chosen shift: every class that takes place during it, so none is lost between two shifts. */
  const onDay = (date) => {
    if (!shift()) return classes.filter((c) => campusParts(c.start_time).date === date);
    const [a, b] = windowOf(shift());
    return classes.filter((c) => minuteOf(date, c.start_time) < b && minuteOf(date, c.end_time) > a);
  };
  /** The breaks that count for what is shown, each with its minutes of this day. */
  const breaksShown = () => dayPlan().breaks.filter((b) => !shift() || !b.shift || b.shift === view.shift).flatMap((b) => {
    const [from, to] = shift() ? windowOf(shift()) : [0, 1440];
    return [0, 1440].map((more) => ({ ...b, from: windowOf(b)[0] + more, to: windowOf(b)[1] + more })).filter((x) => x.from < to && x.to > from);
  }).sort((x, y) => x.from - y.from);
  const breakName = (b) => `${b.name}${b.shift && !shift() ? `, ${b.shift}` : ""}`;

  function drawShifts(hide) {
    if (view.shift && !shift()) view.shift = ""; // it was taken off
    const { shifts } = dayPlan();
    $("ttShift").classList.toggle("hidden", hide || !shifts.length);
    fill("ttShift", shifts.length ? [{ name: "", label: "Whole day" }, ...shifts].map((s) => `<button type="button" class="pill" data-act="ttShift" data-shift="${esc(s.name)}" aria-pressed="${s.name === view.shift}">${esc(s.label || s.name)}${s.start ? ` <small>${esc(s.start)}–${esc(s.end)}</small>` : ""}</button>`).join("") : "");
    const breaks = hide ? [] : breaksShown();
    fill("ttBreaks", breaks.length ? `<p class="breaks"><strong>${breaks.length > 1 ? "Breaks" : "Break"}</strong> ${breaks.map((b) => `<span><i aria-hidden="true"></i>${esc(b.name)} ${esc(b.start)}–${esc(b.end)}${b.shift && !shift() ? ` (${esc(b.shift)})` : ""}</span>`).join(" ")}</p>` : "");
  }
  actions.ttShift = ({ shift: name }) => { view.shift = name; return draw(); };

  const SHIFTS = [["Morning", "07:00", "12:00"], ["Noon", "12:00", "17:00"], ["Night", "18:00", "23:00"]];
  const timeFields = (e, what) => `<label><span class="sr-only">Name of the ${what}</span><input name="name" required maxlength="40" value="${esc(e.name)}" placeholder="${what === "break" ? "Lunch" : "Morning"}" /></label>
    <label>from <input name="start" type="time" required value="${esc(e.start)}" /></label><label>to <input name="end" type="time" required value="${esc(e.end)}" /></label>`;
  const shiftLine = (s = { name: "", start: "", end: "" }) => `<li class="plan-line">${timeFields(s, "shift")}<button type="button" class="btn small" data-drop aria-label="Remove this shift">Remove</button></li>`;
  const breakLine = (b = { name: "", start: "", end: "", shift: "" }, shifts = []) => `<li class="plan-line">${timeFields(b, "break")}
    <label><span class="sr-only">For which shift</span><select name="shift">${["", ...shifts].map((s) => `<option value="${esc(s)}" ${s === b.shift ? "selected" : ""}>${esc(s || "For everybody")}</option>`).join("")}</select></label>
    <button type="button" class="btn small" data-drop aria-label="Remove this break">Remove</button></li>`;
  actions.dayPlan = () => {
    const plan = dayPlan();
    const dialog = openDialog(`<h2>Shifts and breaks</h2>
      <form id="dayPlanForm"><h3>Shifts</h3><p class="muted">Only for an institution that teaches in shifts. A shift that ends earlier than it begins goes on until the next morning.</p>
        <ul id="planShifts" class="rows">${plan.shifts.map(shiftLine).join("")}</ul>
        <div class="inline-actions"><button type="button" class="btn" data-more="shift">Add a shift</button><button type="button" class="btn" data-more="three">Morning, noon and night</button></div>
        <h3>Breaks</h3><p class="muted">The timetable shows them with their times. No class is moved.</p>
        <ul id="planBreaks" class="rows">${plan.breaks.map((b) => breakLine(b, plan.shifts.map((s) => s.name))).join("")}</ul>
        <div class="inline-actions"><button type="button" class="btn" data-more="break">Add a break</button></div>
        <div class="inline-actions"><button type="submit" class="btn primary">Save</button><button type="button" class="btn" data-close>Close</button></div></form>`, "Shifts and breaks");
    const [shifts, breaks] = [dialog.querySelector("#planShifts"), dialog.querySelector("#planBreaks")];
    const values = (list) => [...list.children].map((li) => Object.fromEntries([...li.querySelectorAll("input, select")].map((i) => [i.name, i.value.trim()])));
    const names = () => values(shifts).map((s) => s.name).filter(Boolean);
    const three = dialog.querySelector('[data-more="three"]');
    const look = () => { // the breaks can only belong to a shift that is there
      three.classList.toggle("hidden", shifts.children.length > 0);
      breaks.querySelectorAll("select").forEach((s) => { const chosen = s.value; s.innerHTML = ["", ...names()].map((n) => `<option value="${esc(n)}">${esc(n || "For everybody")}</option>`).join(""); s.value = names().includes(chosen) ? chosen : ""; });
    };
    look();
    shifts.addEventListener("change", (e) => {
      if (e.target.name !== "name") return;
      const before = e.target.defaultValue; // a shift with a new name keeps its breaks
      const theirs = [...breaks.querySelectorAll("select")].filter((s) => before && s.value === before);
      e.target.defaultValue = e.target.value.trim();
      look();
      theirs.forEach((s) => { s.value = e.target.value.trim(); });
    });
    dialog.addEventListener("click", (e) => {
      const button = e.target.closest("[data-more], [data-drop]");
      if (!button) return;
      if (button.dataset.more === "break") breaks.insertAdjacentHTML("beforeend", breakLine(undefined, names()));
      else if (button.dataset.more === "shift") shifts.insertAdjacentHTML("beforeend", shiftLine());
      else if (button.dataset.more === "three") shifts.innerHTML = SHIFTS.map(([name, start, end]) => shiftLine({ name, start, end })).join("");
      else button.closest("li").remove();
      look();
      if (button.dataset.more && button.dataset.more !== "three") (button.dataset.more === "break" ? breaks : shifts).lastElementChild.querySelector("input").focus();
    });
    onSubmit("dayPlanForm", async () => {
      const done = await send("PUT", "/api/v1/scheduler/day-plan", { shifts: values(shifts), breaks: values(breaks) });
      await refreshState();
      dialog.close();
      if (!done.run_into.length) { toast("Saved."); return undefined; }
      openDialog(`<h2>Saved. ${plural(done.run_into.length, "class runs", "classes run")} into a break</h2><p class="muted">In the next two weeks. Nothing was moved: a practical may well go on over a break.</p>
        <ul class="rows scroll">${done.run_into.map((c) => `<li><div><strong>${esc(c.title)}</strong><div class="muted">${esc(c.days.join(", "))}, ${esc(c.start)}–${esc(c.end)}: ${esc(c.break)}</div></div></li>`).join("")}</ul>
        <div class="inline-actions"><button type="button" class="btn" data-close>Close</button></div>`, "Classes during a break");
      return undefined;
    });
  };

  // ---- two teachers with the same name ----------------------------------------------
  let names = { same: [], to_do: 0, others: [] };
  let namesAreOf = null; // the state they were asked for with: asked again only after something has changed
  let namesTurn = 0; // an answer from before somebody saved may arrive after it, and is then left out
  async function lookForSameNames() {
    if (!may("teacherNames")) return fill("sameNames", "");
    if (namesAreOf !== state.data) {
      const turn = ++namesTurn;
      namesAreOf = state.data;
      const found = await api(withRole("/api/v1/scheduler/teachers")).catch(() => null);
      if (turn !== namesTurn) return undefined;
      if (found) names = found;
      else namesAreOf = null;
    }
    return drawSameNames();
  }
  function drawSameNames() {
    const open = names.same.filter((s) => !s.done);
    fill("sameNames", open.length ? `<div class="notice" role="status"><strong>${open.length === 1 ? `${esc(open[0].name)} may be two teachers with the same name.` : `${open.length} names may each belong to two teachers: ${esc(open.slice(0, 4).map((s) => s.name).join(", "))}${open.length > 4 ? " and others" : ""}.`}</strong>
        Please give each teacher a short name of their own, so that everybody can tell them apart. <button type="button" class="btn small" data-act="shortNames">Give short names</button></div>`
      : names.same.length || names.others.length ? '<p class="muted"><button type="button" class="link" data-act="shortNames">Short names for teachers with the same name</button></p>' : "");
  }
  const WHY = { ACCOUNTS: "Two people have joined with this name.", SAME_TIME: "This name has two different classes at the same time.", TOLD: "You have said that these are several teachers." };
  actions.shortNames = ({ key }) => {
    const all = [...names.same, ...names.others];
    const one = all.find((s) => s.key === key) || all[0];
    if (!one) return;
    const choice = (list, title) => (list.length ? `<optgroup label="${title}">${list.map((s) => `<option value="${esc(s.key)}" ${s.key === one.key ? "selected" : ""}>${esc(s.name)}${s.done ? ", done" : ""}</option>`).join("")}</optgroup>` : "");
    const everyName = () => choice(names.same, "May be two teachers") + choice(names.others, "Other names in the timetable");
    const dialog = openDialog(`<h2>Short names for teachers</h2>
      <label>Name <select id="sameName">${everyName()}</select></label>
      <p>${one.why ? `${WHY[one.why]} ` : ""}Type a short name for each teacher, for example with their department. The timetable then shows it in place of the name.</p>
      <p class="muted">Is it the same person on several lines? Give those lines the same short name.</p>
      <form id="shortNameForm"><ul class="rows">${one.lines.map((l, n) => `<li><label class="short-name"><span><strong>${esc(l.what)}</strong>${l.when ? ` <span class="muted">first ${esc(l.when)}</span>` : l.account ? ' <span class="muted">account</span>' : ""}</span>
          <input name="${n}" maxlength="16" value="${esc(l.short)}" autocomplete="off" aria-label="Short name for ${esc(one.name)}, ${esc(l.what)}" /></label></li>`).join("")}</ul>
        <div class="inline-actions"><button type="submit" class="btn primary">Save</button><button type="button" class="btn" data-close>Close</button></div></form>`, "Short names for teachers");
    $("sameName").addEventListener("change", (e) => { dialog.close(); actions.shortNames({ key: e.target.value }); });
    onSubmit("shortNameForm", async (f) => {
      const saved = await send("POST", "/api/v1/scheduler/teachers", { key: one.key, short: Object.fromEntries(one.lines.map((l, n) => [l.id, f[n]])) });
      namesTurn += 1;
      names = saved;
      namesAreOf = null;
      await drawTimetable();
      drawSameNames();
      const left = saved.same.find((s) => s.key === one.key && !s.done);
      if (!left) { dialog.close(); toast(`Saved. ${names.to_do ? `${plural(names.to_do, "name")} left.` : "Every teacher can be told apart now."}`); return undefined; }
      fill("sameName", everyName()); // the window stays open: what was done may not be done any more
      return "Saved. Some lines have no short name yet.";
    });
  };
  const taughtBy = (c) => (c.teachers || []).map((t) => t.short || t.name).join(", ");
  const taughtByInFull = (c) => (c.teachers || []).map((t) => (t.short ? `${t.name} (${t.short})` : t.name)).join(", ");

  const label = (c) => `${c.title}, ${span(c.start_time, c.end_time)}, room ${roomById(c.space_id)?.code || "removed"}${c.teachers?.length ? `, ${taughtByInFull(c)}` : ""}`;
  const entry = (c, inside, style = "") => `<li ${style ? `data-style="${style}"` : ""}>
    <button type="button" class="class ${c.status === "ACTIVE" ? colourOf(c.colour) : "is-over"}" data-act="showClass" data-id="${esc(c.event_id)}" title="${esc(label(c))}">${inside}</button></li>`;

  const who = (c) => (taughtBy(c) ? ` <span class="teacher">${esc(taughtBy(c))}</span>` : "");

  /** Classes at the same time in one room would lie on top of each other: each gets the first line that is free. */
  function inLines(list) {
    const free = []; // until when each line is taken
    const placed = [...list].sort((a, b) => new Date(a.start_time) - new Date(b.start_time)).map((c) => {
      const begins = new Date(c.start_time);
      const at = free.findIndex((until) => until <= begins);
      const line = at < 0 ? free.length : at;
      free[line] = new Date(c.end_time);
      return [c, line];
    });
    return { placed, lines: Math.max(1, free.length) };
  }

  /** In a list, a break stands between the classes before and after it. On the time scale it is a stripe instead. */
  function withBreaks(placed, pauses, begins, ends, draws) {
    if (!placed.length) return "";
    const [first, last] = [Math.min(...placed.map(([c]) => begins(c))), Math.max(...placed.map(([c]) => ends(c)))];
    return [...placed.map((p) => [begins(p[0]), draws(p)]), ...pauses.filter((b) => b.from >= first && b.to <= last)
      .map((b) => [b.from, `<li class="pause"><span>${esc(b.start)}–${esc(b.end)}</span> ${esc(breakName(b))}</li>`])].sort((a, b) => a[0] - b[0]).map((x) => x[1]).join("");
  }

  /** One day: a line for each room. On a wide screen the classes lie on a time scale. */
  function day(date) {
    const all = shift() ? onDay(date) : classes; // the whole day also shows what began the evening before
    const [opens, closes] = shift() ? windowOf(shift()) : [8 * 60, 18 * 60];
    const minutes = (moment) => Math.min(shift() ? 2880 : 1440, Math.max(0, minuteOf(date, moment)));
    const first = Math.min(opens, ...all.map((c) => minutes(c.start_time)));
    const last = Math.max(closes, ...all.map((c) => minutes(c.end_time)));
    const from = Math.floor(first / 60) * 60;
    const to = Math.ceil(last / 60) * 60;
    const at = (m) => ((100 * (m - from)) / (to - from)).toFixed(2);
    const byRoom = groupBy(all, (c) => c.space_id);
    const rooms = state.data.spaces.filter((s) => (!view.building || s.building_id === view.building) && (!view.room || s.space_id === view.room));
    const shown = rooms.length > 80 || view.group ? rooms.filter((s) => byRoom.has(s.space_id)) : rooms;
    const why = dayOff(date) ? `<p class="notice"><strong>${esc(dayOff(date))}.</strong> The weekly timetable makes a pause on this day.</p>` : "";
    if (!all.length) return `${why}<p class="muted">Nothing is booked ${view.room || view.building ? "here " : ""}${shift() ? `in the shift ${esc(view.shift)} ` : ""}on this day.</p>`;
    const pauses = dayOff(date) ? [] : breaksShown().filter((b) => b.to > from && b.from < to);
    const step = 60; // every hour has room for the times of a class; a longer day is moved sideways
    const hours = [];
    for (let m = from; m < to; m += step) hours.push(m);
    const now = campusParts();
    const nowAt = date === now.date ? minutes(new Date()) : -1;
    return `${why}<div class="day-scroll"><div class="day ${all.some(taughtBy) ? "has-teachers" : ""} ${nowAt >= from && nowAt <= to ? "has-now" : ""}" data-style="--now:${at(nowAt)}%;--hours:${(to - from) / 60}">
      <div class="day-hours" aria-hidden="true">${hours.map((m) => `<span data-style="left:${at(m)}%">${String(Math.floor(m / 60) % 24).padStart(2, "0")}:00</span>`).join("")}</div>
      ${pauses.length ? `<div class="day-breaks" aria-hidden="true">${pauses.map((b) => `<span title="${esc(`${breakName(b)}, ${b.start}–${b.end}`)}" data-style="left:${at(Math.max(from, b.from))}%;width:${(at(Math.min(to, b.to)) - at(Math.max(from, b.from))).toFixed(2)}%"></span>`).join("")}</div>` : ""}
      ${shown.map((s) => {
        const own = byRoom.get(s.space_id) || [];
        const { placed, lines } = inLines(own);
        return `<div class="day-room ${own.length ? "" : "is-free"}"><button type="button" class="link" data-act="openRoom" data-id="${esc(s.space_id)}">${esc(s.code)}</button>
          <ol data-style="--lines:${lines}">${withBreaks(placed, pauses, (c) => minuteOf(date, c.start_time), (c) => minuteOf(date, c.end_time), ([c, line]) => entry(c, `<strong>${esc(c.title)}</strong> <span>${span(c.start_time, c.end_time)}</span>${who(c)}`,
    `--line:${line};left:${at(minutes(c.start_time))}%;width:${(at(minutes(c.end_time)) - at(minutes(c.start_time))).toFixed(2)}%`))
            || `<li class="muted">${shift() ? "Free in this shift" : "Free all day"}</li>`}</ol></div>`;
      }).join("")}</div></div>`;
  }

  function week(from) {
    const today = campusParts().date;
    return `<div class="week">${[0, 1, 2, 3, 4, 5, 6].map((n) => {
      const date = addDays(from, n);
      const own = onDay(date);
      const pauses = dayOff(date) ? [] : breaksShown();
      return `<section class="${date === today ? "is-today" : ""}"><h4>${esc(dayName(date, true))}</h4>${dayOff(date) ? `<p class="muted">${esc(dayOff(date))}, no classes</p>` : ""}
        <ol>${withBreaks(own.map((c) => [c]), pauses, (c) => minuteOf(date, c.start_time), (c) => minuteOf(date, c.end_time), ([c]) => entry(c, `<span>${span(c.start_time, c.end_time)}</span> <strong>${esc(c.title)}</strong>${view.room ? "" : ` <span>${esc(roomById(c.space_id)?.code)}</span>`}${who(c)}`))
          || '<li class="muted">Nothing booked</li>'}</ol></section>`;
    }).join("")}</div>`;
  }

  function myList() {
    if (!classes.length) return `<p class="muted">You have no bookings. ${may("book") ? '<button type="button" class="link" data-act="bookingView" data-view="book">Book a room</button>' : ""}</p>`;
    return `<ul class="rows">${classes.map((c) => `<li><div><strong>${esc(c.title)}</strong><div class="muted">${esc(roomById(c.space_id)?.code)}, ${esc(when(c.start_time))}–${clock(c.end_time)}${c.status === "ACTIVE" ? "" : ", freed early"}</div></div>
      <div class="inline-actions"><button type="button" class="btn" data-act="openRoom" data-id="${esc(c.space_id)}">Open the room</button>${cancelButton(c)}</div></li>`).join("")}</ul>`;
  }

  const mayCancel = (c) => c.status === "ACTIVE" && new Date(c.end_time) > new Date()
    && (may("cancelAny") || (Boolean(c.created_by) && c.created_by === state.authUser?.email) || view.name === "mine");
  const cancelButton = (c) => (mayCancel(c) ? `<button type="button" class="btn danger" data-act="cancelBooking" data-id="${esc(c.event_id)}">Cancel it</button>` : "");

  actions.showClass = ({ id }) => {
    const c = classes.find((x) => x.event_id === id);
    const sp = roomById(c.space_id);
    openDialog(`<h2>${esc(c.title)}</h2>
      <dl class="facts"><dt>When</dt><dd>${esc(when(c.start_time))}–${clock(c.end_time)}${campusParts(c.end_time).date > campusParts(c.start_time).date ? ` on ${esc(dayName(campusParts(c.end_time).date, true))}` : ""}</dd>
        <dt>Room</dt><dd>${esc(sp ? `${sp.code}, ${sp.name}, ${sp.building_name}` : "This room was removed")}</dd>
        ${c.teachers?.length ? `<dt>${c.teachers.length > 1 ? "Teachers" : "Teacher"}</dt><dd>${esc(taughtByInFull(c))}</dd>` : ""}
        ${c.groups?.length ? `<dt>For</dt><dd>${esc(c.groups.join(", "))}</dd>` : ""}
        ${c.attendee_count ? `<dt>People</dt><dd>${esc(c.attendee_count)}</dd>` : ""}
        ${c.created_by ? `<dt>Booked by</dt><dd>${esc(c.created_by)}</dd>` : ""}
        ${c.priority_weight >= 100 ? "<dt>Important</dt><dd>Exam or board meeting, other classes make room for it</dd>" : ""}
        ${c.buffer_mins ? `<dt>Afterwards</dt><dd>The room stays free for ${plural(c.buffer_mins, "minute")}</dd>` : ""}
        ${c.relocated_from ? `<dt>Moved from</dt><dd>${esc(c.relocated_from)}</dd>` : ""}
        ${c.status === "ACTIVE" ? "" : "<dt>Note</dt><dd>The room was freed early</dd>"}</dl>
      <div class="inline-actions">${sp ? `<button type="button" class="btn" data-act="openRoom" data-id="${esc(sp.space_id)}" data-close>Open the room</button>
        <button type="button" class="btn" data-act="directions" data-id="${esc(sp.space_id)}" data-close>How to get there</button>` : ""}
        ${may("subjectColour") && c.colour != null ? `<button type="button" class="btn" data-close data-act="subjectColour" data-course="${esc(c.course_or_dept_code)}">Change the colour</button>` : ""}
        ${cancelButton(c).replace("data-act", "data-close data-act")}<button type="button" class="btn" data-close>Close</button></div>`, c.title);
  };

  actions.cancelBooking = async ({ id, title, text }) => {
    const c = classes.find((x) => x.event_id === id);
    const what = c ? `${c.title}, ${roomById(c.space_id)?.code}, ${when(c.start_time)}` : text;
    if (!await ask(`Cancel ${c?.title || title}?`, `${what}. The people who come to it are not told automatically.`, "Cancel the booking")) return undefined;
    await api(`/api/v1/scheduler/events/${encodeURIComponent(id)}?tenant_id=${here()}`, { method: "DELETE" });
    $("bookingResult").classList.add("hidden");
    return changed("The booking is cancelled.");
  };

  actions.ttSpan = ({ span: chosen }) => {
    view.span = chosen;
    // A week of every room at once is too much to read, so it starts with one room.
    if (chosen === "week" && !view.room && !view.group) view.room = state.selectedSpaceId || state.data.spaces.find((s) => !view.building || s.building_id === view.building)?.space_id || "";
    return draw();
  };
  actions.ttMove = ({ by }) => {
    view.date = by === "0" ? campusParts().date : addDays(view.date, Number(by) * (view.span === "week" ? 7 : 1));
    return draw();
  };
  $("ttDate").addEventListener("change", (e) => { if (e.target.value) { view.date = e.target.value; draw(); } });
  $("ttBuilding").addEventListener("change", (e) => { view.building = e.target.value; draw(); });
  $("ttRoom").addEventListener("change", (e) => { view.room = e.target.value; draw(); });

  // ---- holidays and vacations ------------------------------------------------------
  const drawDaysOff = () => fill("dayOffList", (state.data.active_org.days_off || []).filter((d) => d.last_day >= campusParts().date).map((d) => `<li><div><strong>${esc(d.name)}</strong>
      <div class="muted">${esc(dayName(d.first_day, true))}${d.last_day === d.first_day ? "" : ` to ${esc(dayName(d.last_day, true))}`}</div></div>
      <button type="button" class="btn small" data-act="removeDayOff" data-id="${esc(d.day_id)}" data-name="${esc(d.name)}" aria-label="Take ${esc(d.name)} off the list">Take off the list</button></li>`).join("")
    || '<li class="muted">None yet. Enter the holidays of the term, then no room looks booked on them.</li>');
  actions.daysOff = () => {
    openDialog(`<h2>Days without classes</h2><p class="muted">On these days the weekly timetable makes a pause: the rooms are free, and nobody waits for attendance. What is planned for that very day stays: bookings, exams, and classes that have their own date.</p>
      <ul id="dayOffList" class="rows"></ul>
      <form id="dayOffForm" class="form-grid three"><label>Name <input name="name" required maxlength="80" placeholder="Uttarayan" /></label>
        <label>First day <input name="first_day" type="date" required min="${campusParts().date}" value="${view.date >= campusParts().date ? view.date : campusParts().date}" /></label>
        <label>Last day, if it is longer <input name="last_day" type="date" min="${campusParts().date}" /></label>
        <div class="inline-actions full"><button type="submit" class="btn primary">Add it</button><button type="button" class="btn" data-close>Close</button></div></form>`, "Days without classes");
    drawDaysOff();
    onSubmit("dayOffForm", async (f, form) => {
      const done = await send("POST", "/api/v1/scheduler/days-off", f);
      form.reset();
      await refreshState();
      drawDaysOff();
      return `${done.day_off.name} is on the list. ${done.classes ? `${plural(done.classes, "class does", "classes do")} not take place.` : "No weekly class was planned then."}${done.stay ? ` ${plural(done.stay, "class or booking that was", "classes or bookings that were")} planned for that very day ${done.stay === 1 ? "stays" : "stay"}.` : ""}`;
    });
  };
  actions.removeDayOff = async ({ id, name }) => {
    if (!await ask(`Take ${name} off the list?`, "The weekly classes of these days take place again.", "Take it off the list")) return undefined;
    const done = await api(`/api/v1/scheduler/days-off/${encodeURIComponent(id)}?tenant_id=${here()}`, { method: "DELETE" });
    await refreshState();
    drawDaysOff();
    const shared = done.overlaps.map((o) => `${o.room_code} (${o.classes.join(" and ")})`);
    return `${name} is off the list. ${plural(done.classes, "class takes", "classes take")} place again.${shared.length ? ` Two at the same time in: ${shared.slice(0, 5).join(", ")}. Please move one of them.` : ""}`;
  };

  actions.roomTimetable = ({ id }) => {
    Object.assign(view, { room: id, building: "", span: "week", date: campusParts().date, name: "timetable", group: "", shift: "" });
    openSection(TAB);
    show("timetable");
  };

  // ---- a free room, and booking it -----------------------------------------------
  /** The next half hour, for one hour. */
  function proposeTime(from = null) {
    const f = $("bookingForm").elements;
    const start = campusParts(from || new Date(Math.ceil(Date.now() / 1800000) * 1800000));
    const end = campusParts(new Date(new Date(from || Math.ceil(Date.now() / 1800000) * 1800000).getTime() + 3600000));
    f.date.value = start.date;
    f.start.value = start.time;
    f.end.value = end.time;
    forgetFree();
  }

  /** The times of the form. An evening booking may end after midnight. */
  function chosenTimes(f) {
    const nextDay = f.end <= f.start && f.start >= "18:00";
    return { start_time: `${f.date}T${f.start}`, end_time: `${nextDay ? addDays(f.date, 1) : f.date}T${f.end}` };
  }
  const inWords = (f) => `${dayName(f.date)}, ${f.start}–${f.end}`;

  const freeRooms = (f) => api(`/api/v1/scheduler/free-rooms?${new URLSearchParams({
    tenant_id: state.tenantId, ...chosenTimes(f), min_capacity: f.people || 1, ...(f.building ? { building_id: f.building } : {}),
  })}`).then((r) => r.rooms);

  // A list of free rooms is about one time, one number of people and one building. "Book" in it takes the time of the form, so it goes when they change.
  const wanted = () => JSON.stringify(["date", "start", "end", "people", "building"].map((name) => $("bookingForm").elements[name].value));
  let listIsFor = ""; // empty: what is shown is no list
  function forgetFree() {
    if (listIsFor && listIsFor !== wanted()) $("bookingResult").classList.add("hidden");
  }
  $("bookingForm").addEventListener("input", forgetFree);

  const freeRow = (r) => `<li><div><strong>${esc(r.code)}</strong> ${esc(r.name)}<div class="muted">${esc(r.building_name)}, ${esc(r.floor_name)}, ${plural(r.capacity, "seat")}${r.free_until ? `, free until ${esc(until(r.free_until))}` : ""}</div></div>
    <div class="inline-actions">${may("book") ? `<button type="button" class="btn primary" data-act="bookThis" data-id="${esc(r.space_id)}">Book ${esc(r.code)}</button>` : ""}
    <button type="button" class="btn" data-act="openRoom" data-id="${esc(r.space_id)}">Open the room</button></div></li>`;

  const fields = () => Object.fromEntries(new FormData($("bookingForm")));
  function checked() { // the browser points at the first field that is missing or wrong; the name is only needed for a booking
    const form = $("bookingForm");
    return ["date", "start", "end", "people"].every((name) => form.elements[name].reportValidity());
  }

  actions.showFree = async () => {
    if (!checked()) return;
    const f = fields();
    const asked = wanted();
    const rooms = await freeRooms(f);
    if (asked !== wanted()) return; // changed meanwhile: this list is about the old time
    listIsFor = asked;
    showBox("bookingResult", { html: rooms.length
      ? `<h3>${plural(rooms.length, "room")} free ${esc(inWords(f))}</h3><ul class="rows">${rooms.slice(0, 30).map(freeRow).join("")}</ul>${rooms.length > 30 ? `<p class="muted">And ${rooms.length - 30} more. Choose a building to see fewer.</p>` : ""}`
      : `<p>No room for ${plural(Number(f.people || 1), "person", "people")} is free ${esc(inWords(f))}. Try another time or building.</p>` });
    $("bookingResult").scrollIntoView({ block: "nearest" });
  };

  async function book(f, spaceId, anyway = false) {
    const asked = wanted();
    listIsFor = "";
    try {
      const res = await send("POST", "/api/v1/scheduler/book", {
        ...chosenTimes(f), title: f.title, course_code: f.title, min_capacity: Number(f.people), preferred_space_id: spaceId || null,
        priority_weight: may("moveOthers") && f.important ? 100 : 50, although_in_use: anyway,
      });
      const ev = res.booked_event;
      const text = `${ev.title}, ${res.assigned_room}, ${when(ev.start_time)}–${clock(ev.end_time)}`;
      showBox("bookingResult", { html: `<h3>Booked: ${esc(text)}</h3>
        ${res.preempted_and_relocated.length ? `<ul>${res.preempted_and_relocated.map((m) => `<li>${esc(m.notification)}</li>`).join("")}</ul>` : ""}
        <div class="inline-actions"><button type="button" class="btn" data-act="openRoom" data-id="${esc(ev.space_id)}">Open the room</button>
        <button type="button" class="btn" data-act="bookingView" data-view="mine">My bookings</button>
        <button type="button" class="btn danger" data-act="cancelBooking" data-id="${esc(ev.event_id)}" data-title="${esc(ev.title)}" data-text="${esc(text)}">Cancel this booking</button></div>` });
      return changed(`${res.assigned_room} is booked.`);
    } catch (err) {
      if (err.reason === "room-in-use") {
        if (await ask(err.message, "If you book it anyway and we know who is in there, they are told.", "Book it anyway")) return await book(f, spaceId, true);
        showBox("bookingResult", { html: "<p>Nothing was booked.</p>" });
        return undefined;
      }
      // A colleague is in there: they are told that somebody would like the room.
      const told = err.reason === "room-held" && (await send("POST", "/api/v1/scheduler/ask-for-room", { space_id: spaceId, ...chosenTimes(f) }).catch(() => ({}))).told;
      const [reason, others] = err.message.split(/ (?=Free then: |No other suitable room)/);
      const free = others?.startsWith("Free then") ? (await freeRooms({ ...f, building: "" })).slice(0, 3) : [];
      listIsFor = free.length ? asked : "";
      showBox("bookingResult", { html: `<p>${esc(reason)}${told ? " We told them that you would like it." : ""}</p>${free.length ? `<p>These rooms are free then:</p><ul class="rows">${free.map(freeRow).join("")}</ul>`
        : others ? "<p>No other suitable room is free then. Try another time.</p>" : ""}` }, true);
      forgetFree();
      return undefined;
    } finally {
      $("bookingResult").scrollIntoView({ block: "nearest" });
    }
  }

  // ---- somebody would like the room I am using without a booking ------------------
  const seenWishes = new Set();
  window.roomWishes = (room = null) => [...(window.classNotices?.(room) || []), ...(state.data.room_wishes || []).filter((w) => !seenWishes.has(w.id) && (!room || w.space_id === room))
    .map((w) => {
      const time = `${when(w.start_time)}–${clock(w.end_time)}`;
      const seen = (text) => `<button type="button" class="btn" data-act="wishSeen" data-id="${esc(w.id)}">${text}</button>`;
      return w.kind === "BOOKED"
        ? `<h2>${esc(w.room)} is booked now</h2><p>The booking is for ${esc(time)}. Please finish in time.</p><div class="inline-actions">${seen("OK")}</div>`
        : `<h2>A colleague would like ${esc(w.room)}</h2><p>For ${esc(time)}. Are you done there?</p>
          <div class="inline-actions"><button type="button" class="btn primary" data-act="finishRoom" data-id="${esc(w.space_id)}">Yes, free the room</button>${seen("I still need it")}</div>`;
    })].join("");
  window.drawRoomWishes = () => {
    fill("roomWishes", window.roomWishes());
    $("roomWishes").classList.toggle("hidden", !window.roomWishes());
  };
  actions.wishSeen = ({ id }) => { seenWishes.add(id); renderAll(); };

  $("bookingForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const f = fields();
    busy(e.submitter, () => book(f, f.room).then((done) => done && toast(done)).catch((err) => toast(err.message, true)));
  });
  actions.bookThis = ({ id }) => {
    const form = $("bookingForm");
    chooseRoom(id);
    return form.reportValidity() ? book(fields(), id) : undefined;
  };
  actions.bookRoom = ({ id }) => {
    const sp = roomById(id);
    openSection(TAB);
    show("book");
    proposeTime(sp.now ? sp.now.end_time : null);
    const f = $("bookingForm").elements;
    chooseRoom(id);
    if (!f.people.value) f.people.value = Math.min(sp.capacity, 30);
    f.title.focus();
  };
  $("bookRoom").addEventListener("change", (e) => { $("bookingForm").elements.people.max = roomById(e.target.value)?.capacity || 5000; });
  function chooseRoom(id) { // like a person does it, so that the number of seats goes with the room
    $("bookRoom").value = id;
    $("bookRoom").dispatchEvent(new Event("change", { bubbles: true }));
  }

  // ---- a timetable from a file --------------------------------------------------------
  const overlaps = (list) => (list.length ? `<h4>Classes at the same time in one room</h4><ul>${list.slice(0, 20).map((o) => `<li>${esc(o.room_code)}: ${esc(o.classes.join(" and "))}, first ${esc(when(o.first_time))}${o.times > 1 ? `, ${o.times} times` : ""}</li>`).join("")}</ul>` : "");
  const leftOut = (list, text) => (list.length ? `<h4>${text}</h4><ul>${list.slice(0, 30).map((l) => `<li>${esc(l)}</li>`).join("")}${list.length > 30 ? `<li>and ${list.length - 30} more</li>` : ""}</ul>` : "");

  /** What a calendar file says, read here so that it can be looked at before anything is imported. */
  function readCalendar(text) {
    const events = [];
    let ev = null;
    let inside = 0; // reminders inside an event have a name of their own
    for (const line of text.replace(/\r?\n[ \t]/g, "").split(/\r?\n/)) {
      const [, name, value] = /^([A-Z-]+)[^:]*:(.*)$/.exec(line) || [];
      if (name === "BEGIN" && value === "VEVENT") { ev = {}; inside = 0; }
      else if (name === "BEGIN" && ev) inside += 1;
      else if (name === "END" && value === "VEVENT" && ev) { events.push(ev); ev = null; }
      else if (name === "END" && ev) inside -= 1;
      else if (ev && !inside && ["SUMMARY", "LOCATION", "DTSTART", "RRULE", "STATUS"].includes(name)) ev[name] = value.replace(/\\([,;\\])/g, "$1");
    }
    return events;
  }
  function roomNamed(location) {
    const parts = [location, ...String(location || "").split(/\s-\s|[,;/|()]/)].map((p) => String(p || "").trim().toUpperCase()).filter(Boolean);
    return state.data.spaces.find((s) => parts.includes(s.code.toUpperCase())) || state.data.spaces.find((s) => parts.includes(s.name.toUpperCase()));
  }

  let calendarText = "";
  $("icsFile").addEventListener("change", async (e) => {
    calendarText = "";
    $("btnImportIcs").classList.add("hidden");
    $("icsOutput").classList.add("hidden");
    const file = e.target.files[0];
    if (!file) return;
    const text = await readFile(file);
    if (file !== e.target.files[0]) return; // another file was chosen meanwhile
    const events = readCalendar(text);
    if (!events.length) return showBox("icsOutput", "This is not a calendar file, or it is empty.", true);
    const known = events.filter((v) => roomNamed(v.LOCATION));
    const unknown = [...new Set(events.filter((v) => !roomNamed(v.LOCATION)).map((v) => v.LOCATION || "no room given"))];
    const days = events.map((v) => (v.DTSTART || "").slice(0, 8)).filter((d) => /^\d{8}$/.test(d)).sort().map((d) => `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}`);
    showBox("icsOutput", { html: `<p><strong>${plural(events.length, "entry", "entries")}</strong>${days.length ? `, starting between ${esc(dayName(days[0], true))} and ${esc(dayName(days.at(-1), true))}` : ""}. ${known.length} of them name a room of yours.${events.some((v) => v.RRULE) ? " Some repeat every week and become several classes." : ""}</p>
      ${leftOut(unknown, "These places are not a room here, so their entries will be left out")}<p class="muted">Nothing has been imported yet.</p>` });
    calendarText = text;
    $("btnImportIcs").classList.toggle("hidden", !known.length);
  });

  async function importCalendar(body) {
    const r = await send("POST", "/api/v1/connectors/calendar/ics-import", body);
    showBox("icsOutput", { html: `<p><strong>Imported.</strong> ${plural(r.imported, "class", "classes")} added, ${r.updated} already there or changed, ${r.cancelled} cancelled.</p>
      ${leftOut(r.unmapped_events.map((u) => `${u.summary || u.uid}${u.times > 1 ? ` (${u.times} times)` : ""}: ${u.reason.replace(/^Left out: /, "")}`), "Left out")}${overlaps(r.overlaps)}` });
    $("btnImportIcs").classList.add("hidden");
    return changed("The calendar is imported.");
  }
  actions.importIcs = () => importCalendar({ ics_text: calendarText });
  onSubmit("icsLinkForm", (f) => importCalendar({ ics_url: f.url }));
  actions.exportIcs = () => download(`/api/v1/connectors/calendar/export.ics?tenant_id=${here()}`, "timetable.ics");

  // What was looked at, and the number of the latest look or change. Only what was looked at can be imported.
  let [looked, csvTurn] = [null, 0];
  function forgetCsv() {
    looked = null;
    csvTurn += 1;
    $("etlOutput").classList.add("hidden");
    $("btnApplyCsv").classList.add("hidden");
  }
  $("csvFile").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const text = await readFile(file);
    if (file !== e.target.files[0]) return; // another file was chosen meanwhile
    $("csvForm").elements.csv_text.value = text;
    forgetCsv();
  });
  actions.csvExample = () => {
    const [a, b] = [...state.data.spaces, ...state.data.spaces];
    saveFile(`course_code,room_code,day,start_time,end_time,expected_headcount,teacher\nPHY-101,${a.code},Mon/Wed,09:00,10:30,${Math.min(a.capacity, 40)},Dr. A. Example\nECO-201,${b.code},Friday,14:00,15:00,${Math.min(b.capacity, 25)},Prof. B. Example\n`, "timetable-example.csv", "text/csv");
    return "Saved timetable-example.csv.";
  };
  async function readCsv(f, apply) {
    if (!apply) forgetCsv();
    const turn = csvTurn;
    const r = await send("POST", "/api/v1/etl/sanitize-csv", { csv_text: f.csv_text, first_day: f.first_day, last_day: f.last_day, apply });
    if (!apply && turn !== csvTurn) return; // the rows were changed meanwhile: this is about the old ones
    looked = apply ? null : f;
    const flagged = (left) => r.anomalies_flagged.filter((a) => a.left_out === left).map((a) => `Line ${a.line}: ${a.detail}`);
    showBox("etlOutput", { html: `<p><strong>${apply ? "Imported." : "This is what would happen:"}</strong> ${plural(r.rows_processed, "line")} read,
      ${plural(r.classes_to_add, "class", "classes")} ${apply ? "added" : "to add"}, ${r.already_there} already there${r.classes_to_change ? ` (${r.classes_to_change} ${apply ? "with corrections" : "to correct"})` : ""}, ${r.classes_to_cancel} ${apply ? "cancelled" : "to cancel"} because they are no longer in the file.${r.on_days_off ? ` ${plural(r.on_days_off, "more is", "more are")} on days without classes.` : ""}</p>
      ${r.dropped_pii_columns.length ? `<p class="muted">Columns with personal details were left out: ${esc(r.dropped_pii_columns.join(", "))}. To show who teaches, call that one column "teacher".</p>` : ""}
      ${r.notes.map((n) => `<p class="muted">${esc(n)}</p>`).join("")}${leftOut(r.to_cancel.map((c) => `${c.course} in ${c.room_code}, ${c.times === 1 ? "once" : `${c.times} times`}`), apply ? "Cancelled" : "To be cancelled")}${leftOut(flagged(true), "Lines left out")}${leftOut(flagged(false), "Worth a look")}${overlaps(r.overlaps)}
      ${apply ? "" : '<p class="muted">Nothing has been imported yet.</p>'}` });
    $("btnApplyCsv").classList.toggle("hidden", apply || !(r.classes_to_add || r.classes_to_change || r.classes_to_cancel));
  }
  onSubmit("csvForm", async (f) => { await readCsv(f, false); });
  $("csvForm").addEventListener("input", forgetCsv);
  actions.applyCsv = async () => {
    if (!looked) return undefined;
    await readCsv(looked, true);
    return changed("The timetable is imported.");
  };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => {
    Object.assign(view, { name: "timetable", building: "", room: "", date: "" });
    classes = [];
    $("bookingForm").reset();
    chooseRoom("");
    forgetCsv();
    show("timetable");
  });
})();
