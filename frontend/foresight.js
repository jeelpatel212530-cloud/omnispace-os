/* Look ahead: how many rooms will be needed, and what if there were more students or a building less. backend/foresight.py counts. */
"use strict";

(() => {
  const TAB = "tab-foresight";
  const address = (rest = "") => `/api/v1/foresight/${here()}${rest}`;
  const form = () => $("aheadForm").elements;
  const UNITS = { hours: (n) => `${n} hours a day`, peak: (n) => plural(n, "room"), empty: (n) => `${n}%` };

  async function draw() {
    const chosen = form().scope.value;
    const wanted = form().measure.value;
    const a = await api(address(`?${new URLSearchParams({ measure: wanted, scope: wanted === "empty" ? "" : chosen })}`));
    const n = UNITS[a.measure];
    fillSelect("aheadScope", a.scopes.map((s) => [s.id, s.name]));
    form().scope.value = a.scope;
    form().scope.disabled = a.measure === "empty";
    const f = a.forecast; // no decimals that pretend to know more
    for (const p of f.points) for (const key of ["value", "low", "high"]) p[key] = Math.round(p[key]);
    const all = [...a.points, ...f.points.map((p) => ({ ...p, isAhead: true }))];
    const last = a.points.at(-1);
    $("aheadText").textContent = last ? `Last week: ${n(last.value)}${a.measure === "peak" ? ` of ${a.rooms}` : ""}.${f.points.length ? ` The next weeks: probably ${n(f.points[0].value)}, between ${f.points[0].low} and ${f.points[0].high}.` : ""}`
      : a.measure === "empty" ? "No sensor has watched enough booked hours yet." : "There is no finished week with classes yet.";
    lineChart("aheadChart", "aheadNow", all, {
      unit: a.measure === "empty" ? "%" : "", most: a.measure === "empty" ? 100 : Infinity,
      say: (p) => (p.isAhead ? `probably ${n(p.value)}, between ${p.low} and ${p.high}${p.booked === null ? "" : `. In the timetable already: ${n(p.booked)}`}` : n(p.value)),
    });
    $("ahead").classList.toggle("hidden", all.length < 2);
    $("aheadHow").textContent = !last ? "" : !f.enough ? f.why : `The forecast is ${f.in_words}. Tried on ${f.tried} numbers of the past it was off by ${f.off} on average${f.method === f.simplest ? "; nothing more complicated was better." : `, and the simplest guess by ${f.simplest_off}.`} Weeks without classes are left out. A new term, an event or a strike is not in it.`;
    const w = a.word;
    $("aheadWord").textContent = !w || !w.checked ? "" : !w.enough ? `${plural(w.checked, "forecast")} could be compared with what happened so far. After 6, this says how good they are.`
      : w.drifted ? `Do not trust this forecast at the moment: only ${w.held} of the last ${w.checked} were right within their range. Something has changed.` : `${w.held} of the last ${w.checked} forecasts were right within their range.`;
    $("aheadWord").classList.toggle("notice", Boolean(w?.drifted));
    fill("aheadTable", `<table class="table"><thead><tr><th>Week from</th><th>${esc(a.title)}</th><th>In the timetable already</th></tr></thead><tbody>${all.map((p) => `<tr><td>${esc(dayName(p.from, true))}</td><td>${p.value}${p.isAhead ? ` (${p.low} to ${p.high}, forecast)` : ""}</td><td>${p.isAhead ? p.booked ?? "–" : ""}</td></tr>`).join("")}</tbody></table>`);
  }

  function drawChoices() {
    const w = $("whatIfForm").elements;
    const before = w.closed.value;
    fillSelect("whatIfClosed", [["", "None"], ...(state.data.buildings || []).map((b) => [b.building_id, b.name])]);
    w.closed.value = before;
    if (w.closed.selectedIndex < 0) w.closed.value = "";
    w.week.value ||= addDays(campusParts().date, 7);
  }

  const lookAhead = untilChanged("whatIfForm", () => $("whatIfOutput").classList.add("hidden"));
  onSubmit("whatIfForm", async (f) => {
    const still = lookAhead();
    const r = await send("POST", address("/what-if"), {
      week: f.week, more_students: Number(f.more_students), closed: f.closed ? [f.closed] : [], new_rooms: Number(f.count) ? [{ count: Number(f.count), seats: Number(f.seats) }] : [],
    });
    if (!still()) return;
    const more = r.then.without - r.now.without;
    const missing = r.then.missing.map((m) => `<li>${plural(m.count, "room")} more (${esc(m.kind)}), for ${m.seats.join(", ")}${m.count > m.seats.length ? " and more" : ""} students</li>`).join("");
    const row = (name, get) => `<tr><td>${name}</td><td>${get(r.now)}</td><td>${get(r.then)}</td></tr>`;
    showBox("whatIfOutput", { html: `<p><strong>${r.then.without ? `${plural(r.then.without, "class", "classes")} of ${r.classes} would find no room${more > 0 && r.now.without ? `, ${more} more than today` : ""}.` : `All ${r.classes} classes would find a room with enough seats.`}</strong></p>
      <div class="table-wrap"><table class="table"><thead><tr><th>Week from ${esc(dayName(r.week, true))}</th><th>As it is</th><th>What if</th></tr></thead><tbody>
      ${row("Classes without a room", (x) => x.without)}${row("Rooms for classes and labs", (x) => x.rooms)}${row("Seats in them", (x) => x.seats)}${row("Most classes at once", (x) => `${x.fullest.in_use}${x.fullest.at ? ` (${esc(when(x.fullest.at))})` : ""}`)}</tbody></table></div>
      ${missing ? `<h4>Rooms that are missing</h4><ul class="notes">${missing}</ul>` : ""}
      ${r.then.shown.length ? `<details><summary>The classes without a room</summary><ul class="rows">${r.then.shown.map((c) => `<li><span>${esc(c.title)}, ${esc(when(c.start_time))}</span><span>${plural(c.students, "student")}</span></li>`).join("")}</ul></details>` : ""}
      <ul class="notes muted">${r.notes.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` });
  });

  onSubmit("aheadForm", draw);
  $("aheadForm").addEventListener("change", () => draw().catch((err) => toast(err.message, true)));
  sections[TAB] = () => { drawChoices(); return draw(); };
  document.addEventListener("institution-changed", () => { $("aheadForm").reset(); $("whatIfForm").reset(); $("whatIfOutput").classList.add("hidden"); });
})();
