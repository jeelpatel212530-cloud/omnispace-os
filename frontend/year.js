/*
 * The year at a glance: days without classes, extra working days, weekly days off and events, with the animation that an entry brings along.
 * Whether a day has classes is said by dayOff() in app.js, the same rule as on the server. backend/year.py decides everything else.
 */
"use strict";

(() => {
  const TAB = "tab-year";
  const WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const KIND = { holiday: "Holiday, no classes", vacation: "Vacation, no classes", working: "Extra working day", event: "Event" };
  const NTH = ["", "1st", "2nd", "3rd", "4th", "5th"];
  const at = (rest = "") => `/api/v1/year/${here()}${rest}`;
  const put = (method, url, body) => api(url, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
  const span = (e) => `${dayName(e.first_day, true)}${e.last_day === e.first_day ? "" : ` to ${dayName(e.last_day, true)}`}`;
  let [year, data, labels] = [0, null, {}];
  document.addEventListener("institution-changed", () => { year = 0; data = null; });

  async function draw() {
    const [tenant, asked] = [state.tenantId, year];
    const found = await api(`${at()}?year=${asked}`);
    if (tenant !== state.tenantId || asked !== year) return;
    data = found;
    year = data.year;
    const several = data.first_day.slice(0, 4) !== data.last_day.slice(0, 4);
    $("yearName").textContent = several ? `${MONTHS[data.year_begins - 1]} ${data.year} to ${MONTHS[(data.year_begins + 10) % 12]} ${data.year + 1}` : String(data.year);
    const some = Object.entries(data.rest_some).map(([d, weeks]) => `${weeks.map((w) => NTH[w]).join(" and ")} ${WEEK[d]} of a month`);
    $("yearWeek").textContent = data.rest_days.length || some.length ? `Weekly days off: ${[...data.rest_days.map((d) => WEEK[d]), ...some].join(", ")}` : may("daysOff") ? "No weekly day off is chosen yet." : "";
    fill("yearMonths", Array.from({ length: 12 }, (_, n) => month(new Date(Date.UTC(data.year, data.year_begins - 1 + n, 1)))).join(""));
    if (data.entries.some((e) => e.animation && e.animation.scene) && may("editProfile")) labels = (await window.festive.drawings()).scenes;
    drawList();
  }

  const on = (date) => data.entries.filter((e) => e.first_day <= date && date <= e.last_day);
  function month(first) {
    const m = first.getUTCMonth();
    const before = (first.getUTCDay() + 6) % 7;
    const count = new Date(Date.UTC(first.getUTCFullYear(), m + 1, 0)).getUTCDate();
    const cells = [...Array(before).fill("<td></td>"), ...Array.from({ length: count }, (_, n) => day(new Date(Date.UTC(first.getUTCFullYear(), m, n + 1)).toISOString().slice(0, 10)))];
    while (cells.length % 7) cells.push("<td></td>");
    const rows = Array.from({ length: cells.length / 7 }, (_, n) => `<tr>${cells.slice(n * 7, n * 7 + 7).join("")}</tr>`);
    return `<table class="year-month"><caption>${MONTHS[m]} ${first.getUTCFullYear()}</caption><thead><tr>${WEEK.map((d) => `<th scope="col"><abbr title="${d}">${d.slice(0, 2)}</abbr></th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
  }
  function day(date) {
    const [there, off] = [on(date), dayOff(date)];
    const classes = [off === "weekly day off" ? "rest" : off ? "off" : "", there.some((e) => e.kind === "working") ? "work" : "", there.some((e) => e.kind === "event") ? "event" : "", date === data.today ? "today" : ""].filter(Boolean).join(" ");
    const n = Number(date.slice(8));
    const said = [dayName(date, true), there.map((e) => `${e.name}, ${KIND[e.kind].toLowerCase()}`).join("; ") || (off && "weekly day off")].filter(Boolean).join(": ");
    // A day with something on it can be opened by everybody. An empty one adds something, which the button above does too, so the keyboard skips it
    const button = there.length ? `<button type="button" data-act="yearDay" data-date="${date}" title="${esc(said)}" aria-label="${esc(said)}">${n}</button>` : may("daysOff") ? `<button type="button" tabindex="-1" data-act="yearAdd" data-date="${date}" aria-label="${esc(said)}">${n}</button>` : n;
    return `<td${classes ? ` class="${classes}"` : ""}>${button}</td>`;
  }

  const details = (e) => [span(e), e.start && `${e.start}${e.end ? ` to ${e.end}` : ""}`, e.place].filter(Boolean).join(", ");
  const row = (e) => `<li><div><strong>${esc(e.name)}</strong> <span class="badge">${esc(KIND[e.kind])}</span><div class="muted">${esc(details(e))}${e.animation && may("editProfile") ? `. Animation${e.animation.on ? "" : ", switched off"}: ${esc(e.animation.own ? "your own" : labels[e.animation.scene]?.label || "yes")}` : ""}</div></div>
      ${may("daysOff") ? `<span class="inline-actions"><button type="button" class="btn small" data-act="yearChange" data-id="${esc(e.day_id)}" aria-label="Change ${esc(e.name)}">Change</button><button type="button" class="btn small" data-act="yearRemove" data-id="${esc(e.day_id)}" aria-label="Take ${esc(e.name)} off the calendar">Take off</button></span>` : ""}</li>`;
  function drawList() {
    const months = groupBy(data.entries, (e) => (e.first_day < data.first_day ? data.first_day : e.first_day).slice(0, 7));
    fill("yearList", [...months].map(([m, list]) => `<li class="year-list-month">${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}</li>${list.map(row).join("")}`).join("") || `<li class="muted">Nothing yet.${may("daysOff") ? " Add the holidays and events of the year, or take festivals from the list with checked dates." : ""}</li>`);
  }

  /** After a change: the timetable, the assistant and the animations follow. */
  async function after(sentence) {
    await refreshState();
    if (state.section !== TAB) await draw();
    window.festive.load(state.tenantId, true);
    return sentence;
  }
  const classesSaid = (done, kind) => {
    if (kind === "event") return "";
    const [stop, back] = kind === "working" ? [0, done.classes || 0] : [done.classes ?? done.paused ?? 0, done.back || 0];
    return [stop && ` ${plural(stop, "class does", "classes do")} not take place.`, back && ` ${plural(back, "class takes", "classes take")} place again.`, done.stay && kind !== "working" && ` ${plural(done.stay, "class or booking that was", "classes or bookings that were")} planned for that very day ${done.stay === 1 ? "stays" : "stay"}.`, done.overlaps?.length && ` ${plural(done.overlaps.length, "room is", "rooms are")} booked twice now: see Timetable.`].filter(Boolean).join("");
  };

  // ---- one entry --------------------------------------------------------------------------------------------------------------------------
  async function edit(entry) {
    const [old, animates] = [entry.day_id ? entry : null, may("editProfile")];
    const own = animates ? (await window.festiveEdit.load("ours")).own : [];
    const draws = animates ? await window.festive.drawings() : null;
    let chosen = entry.animation ? { scene: entry.animation.scene, own: entry.animation.own } : { scene: "", own: "" };
    const dialog = askForm(old ? `Change ${old.name}` : "Add a day or an event", `${old ? "" : `<label class="full">What is it <select name="kind"><option value="event">Event: classes go on</option><option value="holiday">Holiday: no classes</option><option value="vacation">Vacation: no classes</option><option value="working">Extra working day: classes take place although it is a day off</option></select></label>`}
      <label class="full">Name <input name="name" required maxlength="80" value="${esc(entry.name || "")}" placeholder="For example: Annual function" /></label>
      <label>First day <input name="first_day" type="date" required value="${esc(entry.first_day || "")}" /></label><label>Last day, if it is longer <input name="last_day" type="date" value="${esc(entry.last_day && entry.last_day !== entry.first_day ? entry.last_day : "")}" /></label>
      <label data-event>Begins at <input name="start" type="time" value="${esc(entry.start || "")}" /></label><label data-event>Ends at <input name="end" type="time" value="${esc(entry.end || "")}" /></label>
      <label class="full" data-event>Place <input name="place" maxlength="120" list="yearPlaces" value="${esc(entry.place || "")}" placeholder="For example: Main auditorium" /></label><datalist id="yearPlaces">${[...state.data.buildings.map((b) => b.name), ...state.data.spaces.map((s) => `${s.code}, ${s.name}`)].slice(0, 400).map((n) => `<option value="${esc(n)}"></option>`).join("")}</datalist>
      ${animates ? `<fieldset class="full"><legend>Animation</legend><p data-look-name></p><canvas class="scene-look hidden" data-look aria-hidden="true"></canvas><div class="inline-actions"><button type="button" class="btn" data-choose>Choose an animation</button><button type="button" class="btn hidden" data-fits></button><button type="button" class="btn hidden" data-none>No animation</button></div>
        <label data-before class="hidden">Begin so many days earlier <input name="before" type="number" min="0" max="30" value="${old?.animation ? "" : 3}" ${old?.animation ? 'placeholder="as it is"' : ""} /></label></fieldset>` : ""}
      <p class="muted full">Everybody in your institution sees the calendar.</p>`, old ? "Save" : "Add it", async (f) => {
      const kind = old?.kind || f.kind;
      const body = { kind, name: f.name, first_day: f.first_day, last_day: f.last_day || f.first_day, ...(kind === "event" ? { start: f.start, end: f.end, place: f.place } : {}) };
      const done = await put(old ? "PUT" : "POST", at(`/entries${old ? `/${encodeURIComponent(old.day_id)}` : ""}`), body);
      if (animates) await follow(done.entry.day_id, entry.animation, chosen, f.before);
      return after(`${done.entry.name} is ${old ? "changed" : "in the calendar"}.${classesSaid(done, kind)}`);
    });
    const form = dialog.querySelector("form");
    const kind = () => old?.kind || form.elements.kind.value;
    let run = null;
    const arrange = () => form.querySelectorAll("[data-event]").forEach((x) => x.classList.toggle("hidden", kind() !== "event"));
    const show = async () => {
      if (!animates) return;
      const is = chosen.scene || chosen.own;
      form.querySelector("[data-look-name]").textContent = is ? (chosen.own ? own.find((o) => o.own_id === chosen.own)?.name : draws.scenes[chosen.scene].label) : "None. Nothing is shown for this entry.";
      for (const what of ["[data-look]", "[data-none]", "[data-before]"]) form.querySelector(what).classList.toggle("hidden", !is);
      run?.stop();
      run = null;
      if (!is) return;
      const mine = own.find((o) => o.own_id === chosen.own);
      await draws.loadPictures(mine);
      run = draws.run(form.querySelector("[data-look]"), { scene: chosen.scene, own: mine, still: window.matchMedia("(prefers-reduced-motion: reduce)").matches });
    };
    const fits = () => { // a drawing that fits the name is offered, never taken by itself
      if (!animates) return;
      const key = fitting(form.elements.name.value);
      const b = form.querySelector("[data-fits]");
      b.classList.toggle("hidden", !key || key === chosen.scene);
      if (key) { b.dataset.key = key; b.textContent = `Use: ${draws.scenes[key].label}`; }
    };
    form.addEventListener("change", arrange);
    form.elements.name.addEventListener("input", fits);
    form.querySelector("[data-choose]")?.addEventListener("click", async () => { const got = await window.festiveEdit.choose({ own, chosen, none: true, first: kind() === "event" ? "event" : "" }); if (got) { chosen = got; show(); fits(); } });
    form.querySelector("[data-none]")?.addEventListener("click", () => { chosen = { scene: "", own: "" }; show(); fits(); });
    form.querySelector("[data-fits]")?.addEventListener("click", (e) => { chosen = { scene: e.target.dataset.key, own: "" }; show(); fits(); });
    dialog.addEventListener("close", () => run?.stop());
    arrange();
    show();
    fits();
  }
  /** The animation of an entry: a new one, another one, or none any more. */
  async function follow(dayId, old, chosen, before) {
    const base = `/api/v1/animations/${here()}/runs`;
    const is = chosen.scene || chosen.own;
    if (!is) { if (old) await put("DELETE", `${base}/${encodeURIComponent(old.run_id)}`); return; }
    const known = old && (await window.festiveEdit.load("ours")).runs.find((r) => r.run_id === old.run_id);
    if (known && known.scene === chosen.scene && known.own === chosen.own && before === "") return;
    await put(old ? "PUT" : "POST", old ? `${base}/${encodeURIComponent(old.run_id)}` : base, { ...(known ? { words: known.words, strip: known.strip, behind: known.behind, doors: known.doors, after: known.after, on: known.on, before: known.before } : { strip: true, doors: true, after: 0, before: 3 }), ...(before !== "" ? { before: Number(before) } : {}), scene: chosen.scene, own: chosen.own, entry: dayId });
  }
  /** Which drawing fits a name. The words are the names of the entries that the list with checked dates and the server know; see SCENES in backend/festive.py. */
  const FITS = { diwali: "diwali|deepavali|dipavali|festival of lights", holi: "\\bholi\\b|dhuleti|dol ?yatra", kites: "uttarayan|sankranti|kite", dance: "navra(?:t|tr)i|garba|durga|dussehra|dasara|vijaya ?dashami", drums: "ganesh|vinayak", feathers: "janmashtami|krishna", boats: "onam", moon: "\\be?id\\b|ramadan|ramzan|bakrid|zuha|milad", christmas: "christmas|x-?mas|nativity", eggs: "easter", harvest: "pongal|vaisakhi|baisakhi|bihu|vishu|lohri|harvest|thanksgiving", river: "guru ?nanak|gur ?purab|dev deepavali|loy krathong|chhath", lotus: "buddha|vesak|mahavir|paryushan", candles: "hanukk?ah|chanukah", lanterns: "lunar new year|chinese new year|spring festival|\\btet\\b|seollal", fullmoon: "mid-?autumn|chuseok|moon festival", sprouts: "nowruz|navroz|persian new year", newyear: "new year", national: "republic day|independence|national day|constitution day|liberation|statehood", winter: "winter", spring: "spring", summer: "summer", monsoon: "monsoon|rain", autumn: "autumn|\\bfall\\b", stage: "annual (?:function|day|event|gathering)|farewell|talent|drama|theatre|gala|show\\b|prize|award", sports: "sport|athletic|marathon|tournament|cricket|football|games|\\bmatch\\b", tech: "tech|hackathon|robot|coding|science (?:fair|day)|innovation|engineer", music: "cultural|music|concert|dance|choir|festival\\b", caps: "convocation|graduation|commencement|degree", house: "found(?:ing|ation|er)|jubilee|anniversary|alumni|reunion|inauguration", welcome: "welcome|orientation|fresh|induction|open day|admission", talks: "conference|seminar|symposium|workshop|exhibition|book|lecture|summit|expo|meeting" };
  const fitting = (name) => Object.keys(FITS).find((key) => new RegExp(FITS[key], "i").test(name)) || "";

  actions.yearAdd = async ({ date }) => {
    if (!data) await draw(); // pressed before the year had arrived
    edit({ first_day: date || (data.today >= data.first_day && data.today <= data.last_day ? data.today : data.first_day) });
  };
  actions.yearChange = ({ id }) => edit(data.entries.find((e) => e.day_id === id));
  actions.yearRemove = async ({ id }) => {
    const e = data.entries.find((x) => x.day_id === id);
    const what = { event: "Nothing about classes changes.", working: "If it is a day off, its classes do not take place." }[e.kind] || "The weekly classes of these days take place again.";
    if (!await ask(`Take ${e.name} off the calendar?`, `${what}${e.animation ? " Its animation goes too." : ""}`, "Take it off")) return undefined;
    const done = await put("DELETE", at(`/entries/${encodeURIComponent(id)}`));
    return after(`${e.name} is off the calendar.${e.kind === "working" ? classesSaid(done, "holiday") : classesSaid({ back: done.classes, overlaps: done.overlaps }, "holiday")}`);
  };
  actions.yearDay = ({ date }) => {
    openDialog(`<h2>${esc(dayName(date, true))}</h2><ul class="rows">${on(date).map(row).join("")}</ul><div class="inline-actions">${may("daysOff") ? `<button type="button" class="btn" data-act="yearAdd" data-date="${date}">Add something on this day</button>` : ""}<button type="button" class="btn" data-close>Close</button></div>`, dayName(date, true));
  };
  actions.yearStep = async ({ by }) => { year = Number(by) ? data.year + Number(by) : 0; await draw(); };

  // ---- the pattern of the week --------------------------------------------------------------------------------------------------------------
  actions.yearPattern = () => {
    const every = (d) => (data.rest_days.includes(d) ? "every" : data.rest_some[d] ? "some" : "");
    const dialog = askForm("Weekly days off", `<p class="muted full">On these days the weekly timetable makes a pause. An extra working day in the calendar beats them. Classes that have their own date, bookings and exams stay.</p>
      ${WEEK.map((name, d) => `<div class="full filters"><label>${name} <select name="day${d}"><option value="">Classes</option><option value="every" ${every(d) === "every" ? "selected" : ""}>Always off</option><option value="some" ${every(d) === "some" ? "selected" : ""}>Off in some weeks</option></select></label>
        <span class="checks" data-weeks="${d}">${[1, 2, 3, 4, 5].map((w) => `<label class="check"><input type="checkbox" data-week="${w}" ${data.rest_some[d]?.includes(w) ? "checked" : ""} /> ${NTH[w]}</label>`).join("")}</span></div>`).join("")}
      <label class="full">Our year begins in <select name="begins">${MONTHS.map((m, n) => `<option value="${n + 1}" ${n + 1 === data.year_begins ? "selected" : ""}>${m}</option>`).join("")}</select></label>`, "Save", async (f, form) => {
      const some = Object.fromEntries(WEEK.map((_, d) => [d, [...form.querySelectorAll(`[data-weeks="${d}"] :checked`)].map((x) => Number(x.dataset.week))]).filter(([d, weeks]) => f[`day${d}`] === "some" && weeks.length));
      const done = await put("PUT", at(), { year_begins: Number(f.begins), rest_days: WEEK.map((_, d) => d).filter((d) => f[`day${d}`] === "every"), rest_some: some });
      year = 0;
      return after(`Saved.${classesSaid({ classes: done.paused, back: done.back, overlaps: done.overlaps }, "holiday")}`);
    });
    const form = dialog.querySelector("form");
    const arrange = () => WEEK.forEach((_, d) => form.querySelector(`[data-weeks="${d}"]`).classList.toggle("hidden", form.elements[`day${d}`].value !== "some"));
    form.addEventListener("change", arrange);
    arrange();
  };

  // ---- festivals and holidays from the list with checked dates ---------------------------------------------------------------------------------
  actions.yearTake = () => {
    const ideas = data.ideas || [];
    const animates = may("editProfile");
    const dialog = askForm("Festivals and holidays", `<p class="muted full">Choose what counts for you. Dates that follow the moon can differ by a day from place to place, and you can change every date afterwards. The dates were read on ${esc(dayName(data.read_on, true))}. After ${esc(dayName(data.known_until, true))} only days that never move are here.</p>
      <ul class="rows full">${ideas.map((i, n) => `<li><div><strong>${esc(i.name)}</strong>, ${esc(span(i))}${i.there ? ' <span class="badge">In your calendar</span>' : ""}<div class="muted small">${esc(i.source)}${i.source_url ? ` (<a href="${esc(safeUrl(i.source_url))}" target="_blank" rel="noopener">open</a>)` : ""}. ${esc(i.note)}${i.off ? " A holiday of the Government of India." : ""}</div></div>
        <span class="inline-actions"><label><span class="sr-only">What ${esc(i.name)} is for you</span><select name="kind${n}" ${i.there ? "disabled" : ""}><option value="">Leave it out</option><option value="holiday">No classes</option><option value="event">Only mark it</option></select></label>${animates && i.scene ? `<label class="check"><input type="checkbox" name="animate${n}" ${i.there ? "disabled" : ""} /> Animation</label>` : ""}</span></li>`).join("") || '<li class="muted">No checked dates for this year.</li>'}</ul>`, "Add them to the calendar", async (f) => {
      const items = ideas.map((i, n) => ({ key: i.key, year: Number(i.first_day.slice(0, 4)), kind: f[`kind${n}`] || "", animate: Boolean(f[`animate${n}`]) })).filter((i) => i.kind);
      if (!items.length) throw new Error("Choose at least one: no classes, or only mark it.");
      const done = await put("POST", at("/take"), { items });
      return after(`${plural(done.added.length, "day is", "days are")} in the calendar.${done.classes ? ` ${plural(done.classes, "class does", "classes do")} not take place.` : ""}`);
    });
    dialog.classList.add("is-wide");
  };

  sections[TAB] = draw;
})();
