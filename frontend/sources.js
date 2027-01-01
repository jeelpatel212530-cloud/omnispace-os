/*
 * An institution connects the data it already has: a file, a Google Sheet, a database, or a program inside the campus.
 * First say where it is, then see which column is what, then see what would happen, and only then import.
 */
(() => {
  const WHERE = {
    FILE: "An Excel or CSV file on this computer", WEB: "A Google Sheet or a link to a file", MYSQL: "A database: MySQL or MariaDB", POSTGRESQL: "A database: PostgreSQL",
    SQL_SERVER: "A database: SQL Server", CAMPUS_PROGRAM: "A database that only our campus can reach",
  };
  const COLUMNS = {
    TIMETABLE: [["course_code", "Course or subject"], ["room_code", "Room"], ["day", "Day of the week"], ["date", "Or the date"], ["start_time", "Begins"], ["end_time", "Ends"],
      ["time_range", "Or both in one, like 9:00-10:00"], ["period", "Or the number of the period"], ["expected_headcount", "Number of people"], ["group", "Group of students, like CSE 4A"], ["building", "Building, if several have a room 101"]],
    ROOMS: [["code", "Room number"], ["name", "Name of the room"], ["building", "Building"], ["floor", "Floor"], ["capacity", "Seats"], ["type", "Kind of room"]],
  };
  const STATES = { OK: ["Up to date", "AVAILABLE"], FAILED: ["Could not be read", "MAINTENANCE_ACTIVE"], WAITING_FOR_YOU: ["Needs you", "WARNING"], WAITING_FOR_DATA: ["Waiting for its first data", "plain"] };
  let sources = [];
  let given = null; // where the data is
  let tables = [];
  let plan = null; // what was shown and can now be imported
  const address = (rest = "") => `/api/v1/sources/${here()}${rest}`;
  const form = (id) => $(id).elements;

  // ---- what is connected -------------------------------------------------------
  async function draw() {
    if (!may("connectData")) return;
    sources = (await api(withRole(address()))).sources;
    fill("sourceList", sources.map((s) => {
      const [text, look] = STATES[s.state];
      const r = s.last_result;
      const found = r ? (s.plan.what === "ROOMS" ? `${plural(r.rows_processed, "room")} read` : `${plural(r.classes_to_add + r.already_there, "class", "classes")}`) + (r.left_out ? `, ${plural(r.left_out, "line")} left out` : "") : "";
      return `<li><div><strong>${esc(s.name)}</strong> <span class="badge ${look}">${text}</span>
        <div class="muted">${esc(s.plan.what === "ROOMS" ? "Rooms" : "Timetable")} · ${esc((WHERE[s.kind] || "").replace("A database: ", ""))}${s.last_read_at ? ` · read ${esc(when(s.last_read_at))}` : ""}${found ? ` · ${found}` : ""}</div>
        ${s.problem ? `<p class="result is-error">${esc(s.problem)}</p>` : ""}
        ${s.kind === "CAMPUS_PROGRAM" && s.state === "WAITING_FOR_DATA" ? howToInstall(s) : ""}</div>
        <div class="inline-actions">${s.state === "WAITING_FOR_YOU" || s.kind !== "CAMPUS_PROGRAM" ? `<button type="button" class="btn small" data-act="readSource" data-id="${esc(s.source_id)}">${s.state === "WAITING_FOR_YOU" ? "Look at it" : "Read it now"}</button>` : ""}
          ${s.kind === "CAMPUS_PROGRAM" ? "" : `<label class="small">Every <select data-source-hours="${esc(s.source_id)}" aria-label="How often ${esc(s.name)} is read">${[[1, "hour"], [6, "6 hours"], [24, "day"], [168, "week"], [0, "time I ask"]].map(([h, t]) => `<option value="${h}" ${h === s.every_hours ? "selected" : ""}>${t}</option>`).join("")}</select></label>`}
          <button type="button" class="btn small danger" data-act="stopSource" data-id="${esc(s.source_id)}">Stop</button></div></li>`;
    }).join(""));
    $("sourceList").classList.toggle("hidden", !sources.length);
    const saved = sources.filter((s) => s.kind !== "CAMPUS_PROGRAM").map((s) => [`SAVED:${s.source_id}`, `The same place as "${s.name}"`]);
    const kind = form("sourceWhere").kind;
    const chosen = kind.value;
    fillSelect(kind, [...Object.entries(WHERE), ...saved]);
    if (kind.value !== chosen) askWhere(); // otherwise somebody may be busy with the form: the list may arrive late
  }

  /** The form can be used before the list of connected places has arrived. */
  function firstKinds() {
    fillSelect(form("sourceWhere").kind, Object.entries(WHERE));
    askWhere();
  }

  const howToInstall = (s) => `<ol class="steps"><li><button type="button" class="link" data-act="campusProgram">Save the program</button> on a computer inside the campus that is always on. It needs Python.</li>
    <li>Make a key for it under <button type="button" class="link" data-act="openSensors">Room sensors</button>. Choose <em>Timetable and other lists</em>.</li>
    <li>Run <code>python omnispace_campus.py --setup</code>. It asks for: institution <code>${esc(s.tenant_id)}</code> and source <code>${esc(s.source_id)}</code>.</li></ol>
    <p class="muted">The password of the database stays on that computer. Only courses, rooms and times are sent, never a name of a teacher or a student.</p>`;
  actions.campusProgram = () => download(withRole(address("/campus-program.py")), "omnispace_campus.py");
  actions.openSensors = () => document.querySelector('#phaseTabs [data-tab="tab-telemetry"]').click();

  document.addEventListener("change", (e) => {
    const id = e.target.dataset?.sourceHours;
    if (id) send("PATCH", address(`/${id}`), { every_hours: Number(e.target.value) }).then(() => toast("Saved.")).catch((err) => { toast(err.message, true); draw(); });
  });
  actions.readSource = async ({ id }) => {
    const s = sources.find((x) => x.source_id === id);
    let done = await send("POST", address(`/${id}/read`), {});
    let question = "";
    while (done.source.state === "WAITING_FOR_YOU") { // the yes counts only for what was shown; if something else waits by then, it is asked again
      question += `Cancel ${plural(done.result.classes_to_cancel, "class", "classes")}?`;
      if (!await ask(question, done.source.problem, "Yes, take it over")) { await draw(); return "Nothing was changed."; }
      done = await send("POST", address(`/${id}/read`), { anyway: true, change: done.source.waiting.id });
      question = "It has changed in the meantime. ";
    }
    await draw();
    return changed(`${s.name} was read. ${summary(done.result, s.plan.what, true)}`);
  };
  actions.stopSource = async ({ id }) => {
    const s = sources.find((x) => x.source_id === id);
    if (!await ask(`Stop reading ${s.name}?`, "OmniSpace forgets the connection and its password. What was already imported stays.", "Stop it")) return;
    await api(withRole(address(`/${id}`)), { method: "DELETE" });
    await draw();
    return "Stopped.";
  };

  // ---- 1: where is it? -----------------------------------------------------------
  function askWhere() {
    const f = form("sourceWhere");
    const kind = f.kind.value;
    const isDatabase = ["MYSQL", "POSTGRESQL", "SQL_SERVER"].includes(kind);
    const shown = { file: kind === "FILE", url: kind === "WEB", database: isDatabase, campus: kind === "CAMPUS_PROGRAM" };
    document.querySelectorAll("#sourceWhere [data-for]").forEach((el) => {
      const on = shown[el.dataset.for];
      el.classList.toggle("hidden", !on);
      el.querySelectorAll("input, select").forEach((input) => { input.disabled = !on; });
    });
    f.port.placeholder = { MYSQL: "3306", POSTGRESQL: "5432", SQL_SERVER: "1433" }[kind] || "";
    $("btnFindData").textContent = kind === "CAMPUS_PROGRAM" ? "Prepare it" : "Find my data";
    startAgain();
  }
  let turn = 0; // the number of the latest look or change: an answer about something older is not shown
  function forgetPreview() {
    plan = null;
    turn += 1;
    ["sourceConnect", "sourceOutput"].forEach((id) => $(id).classList.add("hidden"));
  }
  function startAgain() {
    forgetPreview();
    given = null;
    ["sourceColumns", "sourceConnect"].forEach((id) => $(id).classList.add("hidden"));
    showBox("sourceOutput", "");
    $("sourceOutput").classList.add("hidden");
    document.querySelectorAll("#sourceWhere .form-msg, #sourceColumns .form-msg, #sourceConnect .form-msg").forEach((el) => el.remove());
  }
  $("sourceWhere").elements.kind.addEventListener("change", askWhere);
  $("sourceWhere").addEventListener("input", (e) => { if (e.target.name !== "kind") startAgain(); });

  onSubmit("sourceWhere", async (f) => {
    startAgain();
    const what = f.what;
    if (f.kind === "CAMPUS_PROGRAM") {
      const made = await send("POST", address("/connect"), { name: f.name || "Our database", given: { kind: f.kind }, plan: { what, first_day: f.first_day, last_day: f.last_day } });
      startAgain();
      await draw();
      return `${made.source.name} is prepared. Follow the three steps above.`;
    }
    const mine = turn;
    const [kind, sourceId] = f.kind.split(":");
    const asked = { kind, source_id: sourceId };
    if (kind === "FILE") {
      const file = form("sourceWhere").file.files[0];
      Object.assign(asked, { file_name: file.name, file_base64: await readFile(file, "readAsDataURL") });
    } else {
      for (const name of ["url", "host", "port", "database", "user", "password"]) if (f[name]) asked[name] = name === "port" ? Number(f[name]) : f[name];
      asked.own_certificate = f.own_certificate === "on";
    }
    const found = await send("POST", address("/look"), { what, given: asked });
    if (mine !== turn) return undefined;
    given = asked;
    tables = found.tables;
    fillSelect(form("sourceColumns").table, tables.map((t) => [t.name, t.sheets ? `All ${t.sheets.length} sheets together` : t.grid ? `${t.name} (drawn as a week)` : t.name]));
    form("sourceColumns").table.value = tables[0].name;
    chooseTable();
    $("sourceColumns").classList.remove("hidden");
    $("sourceColumns").scrollIntoView({ block: "nearest" });
    return tables[0].sheets ? `Found ${tables[0].sheets.length} sheets that belong together. All of them are chosen.` : found.count === 1 ? "Found it." : `Found ${found.count} tables. The one that fits best is chosen.`;
  });

  // ---- 2: which column is what? ------------------------------------------------------
  function chooseTable() {
    const what = form("sourceWhere").what.value;
    const f = form("sourceColumns");
    const t = tables.find((x) => x.name === f.table.value);
    const choices = t.columns.filter((c) => !c.personal);
    const personal = t.columns.filter((c) => c.personal && !t.teachers?.includes(c.name)).map((c) => c.name);
    const note = t.sheets ? `These sheets are read together, each for its own ${what === "ROOMS" ? "building or floor" : "section, room or day"}: ${esc(t.sheets.slice(0, 20).join(", "))}${t.sheets.length > 20 ? ` and ${t.sheets.length - 20} more` : ""}. To read only one, choose it above.`
      : t.grid ? "This sheet is drawn as a week, with days on one side and times on the other. OmniSpace reads it as it is." : "Please check what OmniSpace guessed.";
    fill("sourceMeaning", `<p class="muted full">${note}${personal.length ? ` Not read, because it is personal: ${esc(personal.join(", "))}.` : ""}</p>
      ${what !== "TIMETABLE" || !t.teachers?.length ? "" : t.grid
        ? '<label class="check full"><input type="checkbox" name="col_teacher" value="class" checked /> Also read who teaches: names in the cells with Dr., Prof., Mr., Ms. or Mrs. Everybody who can open the timetable sees them.</label>'
        : `<label>Teacher. Everybody who can open the timetable sees the names. <select name="col_teacher">${t.teachers.map((c) => `<option>${esc(c)}</option>`).join("")}<option value="">Do not read it</option></select></label>`}
      ${t.grid ? "" : COLUMNS[what].map(([name, label]) => `<label>${label} <select name="col_${name}"><option value="">Not there</option>${choices.map((c) => `<option ${t.suggested[name] === c.name ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select></label>`).join("")}
      ${what === "ROOMS" ? `<label id="wholeBuilding" class="full">In which building are these rooms? <input name="building" maxlength="120" value="${esc(t.building || "")}" placeholder="${t.sheets ? "Leave it empty if the sheets are called like the buildings" : "Block C"}" /></label>` : ""}
      ${Object.entries(t.links).map(([column, l]) => `<label class="check full"><input type="checkbox" name="link_${esc(column)}" checked /> ${esc(column)} is only a number. Take the text from ${esc(l.table)}, column ${esc(l.text)}.</label>`).join("")}`);
    document.querySelectorAll("#sourceColumns [data-timetable]").forEach((el) => {
      el.classList.toggle("hidden", what !== "TIMETABLE");
      el.querySelectorAll("input").forEach((i) => { i.disabled = what !== "TIMETABLE"; });
    });
    f.same_number.value = "";
    $("sameNumber").classList.add("hidden");
    checkColumns();
  }
  function checkColumns() {
    const f = form("sourceColumns");
    $("sourcePeriods").classList.toggle("hidden", !f.col_period?.value);
    $("wholeBuilding")?.classList.toggle("hidden", Boolean(f.col_building?.value));
    const everyDate = Boolean(f.col_date?.value);
    ["first_day", "last_day"].forEach((name) => { f[name].required = !everyDate && !f[name].disabled; });
    forgetPreview();
  }
  form("sourceColumns").table.addEventListener("change", chooseTable);
  $("sourceColumns").addEventListener("input", checkColumns);
  form("sourceColumns").same_number.addEventListener("change", () => $("sourceColumns").requestSubmit());

  function summary(r, what, done = false) {
    if (what === "ROOMS") return `${plural(r.rooms_to_add, "room")} ${done ? "added" : "to add"}, ${r.rooms_to_change} ${done ? "changed" : "to change"}, ${r.already_there} already there${r.buildings_to_add ? `, ${plural(r.buildings_to_add, "new building")}` : ""}.`;
    return `${plural(r.classes_to_add, "class", "classes")} ${done ? "added" : "to add"}, ${r.already_there} already there${r.classes_to_change ? ` (${r.classes_to_change} ${done ? "with corrections" : "to correct"})` : ""}, ${r.classes_to_cancel} ${done ? "cancelled" : "to cancel"}.${r.on_days_off ? ` ${plural(r.on_days_off, "more is", "more are")} on days without classes.` : ""}`;
  }
  function details(r, what) {
    const list = (left) => r.anomalies_flagged.filter((a) => a.left_out === left).map((a) => (a.line ? `Line ${a.line}: ${a.detail}` : a.detail));
    const part = (items, title) => (items.length ? `<h4>${title} (${items.length})</h4><ul>${items.slice(0, 30).map((l) => `<li>${esc(l)}</li>`).join("")}${items.length > 30 ? `<li>and ${items.length - 30} more</li>` : ""}</ul>` : "");
    const seen = what === "TIMETABLE" && !r.applied ? r.sanitized_preview.filter((l) => l.mapped_space_id).slice(0, 4) : [];
    return `${seen.length ? `<p class="muted">For example: ${esc(seen.map((l) => `${l.course_code} in ${l.room_code}, ${l.day || l.date} ${l.start_time} to ${l.end_time}${l.end_time <= l.start_time ? " on the next day" : ""}${l.group ? `, ${l.group}` : ""}${l.teacher ? `, ${l.teacher}` : ""}`).join("; "))}.</p>` : ""}
      ${(r.notes || []).map((n) => `<p class="muted">${esc(n)}</p>`).join("")}${what === "ROOMS" && r.new_buildings.length ? `<p class="muted">New buildings: ${esc(r.new_buildings.join(", "))}.</p>` : ""}
      ${part((r.to_cancel || []).map((c) => `${c.course} in ${c.room_code}, ${c.times === 1 ? "once" : `${c.times} times`}`), r.applied ? "Cancelled, because they are no longer there" : "To be cancelled, because they are no longer there")}
      ${part(list(true), "Lines left out")}${part(list(false), "Worth a look")}${part((r.overlaps || []).map((o) => `${o.room_code}: ${o.classes.join(" and ")}, first ${when(o.first_time)}${o.times > 1 ? `, ${o.times} times` : ""}`), "Classes at the same time in one room")}`;
  }

  onSubmit("sourceColumns", async (f) => {
    const what = form("sourceWhere").what.value;
    const t = tables.find((x) => x.name === f.table);
    const columns = { ...(t.grid ? t.suggested : Object.fromEntries(COLUMNS[what].map(([name]) => [name, f[`col_${name}`]]).filter(([, column]) => column))), ...(what === "TIMETABLE" && f.col_teacher ? { teacher: f.col_teacher } : {}) };
    const periods = Object.fromEntries((f.periods || "").split("\n").map((l) => l.match(/^\s*(.+?)\s*[=:]?\s+(\d{1,2}[:.]\d{2})\s*(?:-|–|to)\s*(\d{1,2}[:.]\d{2})\s*$/)).filter(Boolean).map((m) => [m[1], [m[2], m[3]]]));
    const next = {
      what, table: t.name, columns, periods, first_day_number: f.first_day_number || "MONDAY_1", first_day: f.first_day || null, last_day: f.last_day || null, same_number: f.same_number || null, building: columns.building ? "" : f.building || "",
      links: Object.fromEntries(Object.entries(t.links).filter(([column]) => f[`link_${column}`] && Object.values(columns).includes(column))),
    };
    const mine = turn += 1;
    const r = await send("POST", address("/preview"), { given, plan: next });
    if (mine !== turn) return;
    plan = next;
    $("sameNumber").classList.toggle("hidden", !r.elsewhere);
    if (r.elsewhere) form("sourceColumns").same_number.value = r.elsewhere.as;
    const something = r.classes_to_add || r.classes_to_cancel || r.already_there || r.rooms_to_add || r.rooms_to_change;
    showBox("sourceOutput", { html: `<p><strong>This is what would happen:</strong> ${plural(r.rows_processed, "line")} read, ${summary(r, what)}</p>${details(r, what)}<p class="muted">Nothing has been changed yet.</p>` });
    $("sourceConnect").classList.toggle("hidden", !something);
    document.querySelectorAll("#sourceConnect [data-again]").forEach((el) => el.classList.toggle("hidden", given.kind === "FILE"));
    $("btnConnectSource").textContent = given.kind === "FILE" ? "Import it" : "Import it and keep it up to date";
    $("sourceOutput").scrollIntoView({ block: "nearest" });
  });

  // ---- 3: do it ---------------------------------------------------------------------
  onSubmit("sourceConnect", async (f) => {
    const what = plan.what;
    const done = await send("POST", address("/connect"), { name: f.name || "", given, plan, every_hours: Number(f.every_hours) });
    const r = done.result;
    $("sourceWhere").reset();
    askWhere();
    await draw();
    showBox("sourceOutput", { html: `<p><strong>Imported.</strong> ${summary(r, what, true)}</p>${details(r, what)}` });
    return changed(what === "ROOMS" ? "The rooms are imported." : "The timetable is imported.");
  });

  document.addEventListener("click", (e) => { if (e.target.closest('#bookingViews [data-view="import"]')) draw().catch((err) => toast(err.message, true)); });
  document.addEventListener("institution-changed", () => { sources = []; fill("sourceList", ""); $("sourceWhere").reset(); firstKinds(); });
  firstKinds();
})();
