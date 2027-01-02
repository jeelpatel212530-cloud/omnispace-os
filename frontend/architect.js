/*
 * From an architect: the drawings of a building, each with its layers, become one building in 3D. An architect's own 3D files and pictures are shown as
 * they came. The server keeps and reads them (backend/architect.py); architect_shapes.js raises the lines, architect_3d.js and architect_pictures.js show.
 */
(() => {
  const TAB = "tab-architect";
  const GROUPS = [["building", "Building"], ["water", "Water, drains and gas"], ["electricity", "Electricity and data"], ["air", "Air"], ["other", "Other"]];
  const FROM = { drawing: "from the drawing", joined: "from the pipe it joins", you: "you said it", floor: "worked out", assumed: "assumed" };
  const PART_NAMES = { floor_plate: "Floors" };
  let all = { projects: [], systems: {}, used: 0, most: 0, storey: 3.2, note: "" };
  let project = null;
  let what = ""; // "drawings", the id of a file, or "local"
  let space = null;
  let pictures = null;
  let scripts = null;
  let placing = null; // a picture whose place in the building is being chosen
  let pressed = null;
  let local = null; // a file that is only looked at
  let asked = 0;
  let level = null;
  const lines = new Map(); // what is drawn on each sheet; it never changes
  const held = new Map(); // files that are open already: their bytes or an address in this page
  const address = (rest = "") => `/api/v1/architect/${here()}${rest}`;
  const ofThis = (rest = "") => address(`/${encodeURIComponent(project.project_id)}${rest}`);
  const metres = (n) => (Math.abs(n) >= 100 ? Math.round(n).toLocaleString("en") : String(Math.round(n * 100) / 100));
  const megabytes = (n) => `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB`;
  const fileOf = (id) => project?.files.find((f) => f.file_id === id);
  const ready = () => project.files.filter((f) => f.ready);
  const titleOf = (key) => (key === "floor" && space?.shown?.isIfc ? "Floors and roofs" : PART_NAMES[key] || all.systems[key]?.title || key);
  const floorName = (n) => project?.floors[n]?.name || (n === 0 ? "Ground floor" : n > 0 ? `Floor ${n}` : `Basement ${-n}`);
  const dot = (color) => `<i class="layer-dot" data-style="background:${esc(color)}"></i>`;
  const post = (url, body) => api(url, { method: "POST", body: JSON.stringify(body) });

  /** Three.js and our files for it, one after the other, when somebody opens a building. They stand in index.html with their version. */
  function load() {
    scripts ||= [...document.querySelectorAll("script.for-architect")].reduce((before, { dataset }) => before.then(() => new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = dataset.src;
      script.onload = resolve;
      script.onerror = () => { script.remove(); reject(new Error("The 3D view could not be loaded. Check your connection and try again.")); };
      document.head.append(script);
    })), Promise.resolve()).catch((err) => { scripts = null; throw err; });
    return scripts;
  }

  // ---- the list ---------------------------------------------------------------------------------------------------------------------------------------
  async function draw() {
    all = await api(address());
    if (project && !all.projects.some((p) => p.project_id === project.project_id)) close();
    show();
  }
  function show() {
    const open = Boolean(project || local);
    $("archList").classList.toggle("hidden", open);
    $("archOne").classList.toggle("hidden", !open);
    if (open) { drawOne(); return; }
    fill("archProjects", all.projects.map((p) => `<li><div><strong>${esc(p.name)}</strong>
      <div class="muted">${[p.drawings && `${plural(p.drawings, "drawing")} on ${plural(p.floors, "floor")}`, p.models && plural(p.models, "3D model"), p.pictures && plural(p.pictures, "picture")].filter(Boolean).join(" · ") || "Nothing in it yet"}</div></div>
      <button type="button" class="btn" data-act="openArch" data-id="${esc(p.project_id)}">Open</button></li>`).join("") || '<li class="muted">Nothing here yet.</li>');
    $("archUsed").textContent = `${megabytes(all.used)} of ${megabytes(all.most)} are used.`;
  }
  function close() {
    large(false);
    for (const id of Object.keys(news)) if (!news[id]?.busy) news[id] = null; // somebody has read it
    project = null;
    local = null;
    what = "";
    placing = null;
    pressed = null;
    level = null;
    asked += 1;
    lines.clear();
    for (const one of held.values()) if (one.address) URL.revokeObjectURL(one.address);
    held.clear();
    space?.stop();
    space = null;
    pictures?.stop();
    pictures = null;
    const old = $("archCanvas"); // a canvas that has been given back cannot be used again
    if (old.dataset.used) { const next = old.cloneNode(false); delete next.dataset.used; old.replaceWith(next); }
    const round = document.querySelector("#archAround canvas");
    round.replaceWith(round.cloneNode(false));
    fill("archInfo", "");
    $("archInfo").classList.add("hidden");
  }

  // ---- one building ------------------------------------------------------------------------------------------------------------------------------------
  function take(next) {
    project = next;
    show();
  }
  function drawOne() {
    const isLocal = Boolean(local);
    $("archTitle").textContent = isLocal ? local.name : project.name;
    drawNews();
    document.querySelectorAll("#archOne [data-kept]").forEach((el) => el.classList.toggle("hidden", isLocal));
    if (isLocal) { what = "local"; fill("archWhat", ""); openWhat(); return; }
    const choices = [...(project.sheets.length ? [["drawings", "From the drawings"]] : []), ...ready().map((f) => [f.file_id, f.name, f.kind === "model" ? "3D" : f.around ? "360°" : ""])];
    if (!choices.some(([id]) => id === what)) what = choices[0]?.[0] || "";
    fill("archWhat", choices.map(([id, name, kind]) => `<button type="button" class="pill" data-act="archShow" data-id="${esc(id)}" aria-pressed="${id === what}">${esc(name)}${kind ? ` <small>${kind}</small>` : ""}</button>`).join(""));
    $("archEmpty").classList.toggle("hidden", choices.length > 0);
    $("archLook").classList.toggle("hidden", !choices.length);
    drawNotes();
    drawSheets();
    drawFiles();
    openWhat();
  }
  function openWhat() {
    $("archNote").textContent = local ? "This file stays on your device. Nothing of it is sent or kept." : project.note || all.note;
    $("archNote").classList.toggle("hidden", !local && what !== "drawings");
    const file = fileOf(what);
    const isPicture = file?.kind === "picture";
    $("archCanvas").classList.toggle("hidden", isPicture);
    $("archAround").classList.toggle("hidden", !isPicture);
    $("archTools").classList.toggle("hidden", isPicture);
    $("archPictureTools").classList.toggle("hidden", !isPicture);
    $("archLayersBox").classList.toggle("hidden", isPicture);
    if (isPicture) { $("archPad").classList.add("hidden"); drawPoints(); }
    if (!what) return;
    const mine = (asked += 1);
    const key = what === "drawings" ? `drawings ${project.version}` : what;
    if ($("archLook").dataset.shown === key && !isPicture) return;
    says(what === "drawings" ? "Raising the drawings …" : "Opening …");
    load().then(() => (mine === asked ? (what === "drawings" ? openDrawings(key, mine) : isPicture ? openPicture(file, mine) : openModel(file, key, mine)) : null))
      .catch((err) => { if (mine === asked) { $("archLook").dataset.shown = ""; says(err.message, true); } });
  }
  function says(text, wrong = false) { $("archSays").textContent = text; $("archSays").classList.toggle("is-wrong", wrong); }
  function viewer() {
    if (space) return space;
    const canvas = $("archCanvas");
    canvas.dataset.used = "1";
    try {
      space = architectView.make(canvas, { onPress: pressedOn, onMeasure: (m) => says(m ? `${metres(m.long)} m. Level: ${metres(m.flat)} m, up: ${metres(m.up)} m.` : "Now press the second place."), onMode: drawMode });
    } catch { throw new Error("This device cannot show 3D. Try another browser, or switch on hardware acceleration in its settings."); }
    return space;
  }

  // ---- from the drawings ---------------------------------------------------------------------------------------------------------------------------------
  async function openDrawings(key, mine) {
    const wanted = project.sheets.filter((s) => !lines.has(s.sheet_id));
    for (let i = 0; i < wanted.length; i += 4) {
      const some = await Promise.all(wanted.slice(i, i + 4).map(async (s) => [s.sheet_id, await api(ofThis(`/sheets/${s.sheet_id}`))]));
      some.forEach(([id, one]) => lines.set(id, one));
    }
    if (mine !== asked) return;
    const made = architectShapes.raise(project, Object.fromEntries(lines), all.systems, all.storey);
    const view = viewer();
    const stay = Boolean(view.shown?.drawing) && $("archLook").dataset.shown.startsWith("drawings");
    if (!stay) { view.reset(); level = null; }
    view.showDrawing(made, { stay });
    view.setPictures(ready().filter((f) => f.place).map((f) => ({ id: f.file_id, name: f.name, level: f.place.level, x: f.place.x, z: f.place.y })));
    $("archLook").dataset.shown = key;
    drawLayers();
    drawMode(view.mode);
    if (!stay) tell(null);
    says(placing ? `Press the place on the floor where "${placing.name}" was taken.${isCoarse ? "" : " With the keyboard: W A S D move the building until the place is under the cross, then Enter."}` : made.parts.length ? hint() : "Nothing of these drawings can be raised yet. Say below what the layers are.");
  }
  const isCoarse = matchMedia("(pointer: coarse)").matches;
  const hint = () => (space?.mode === "walk" ? (isCoarse ? "Drag to look around, hold an arrow to walk, press twice on the floor to go there." : "Arrow keys or W A S D to walk, drag or Page up and Page down to look around, press twice on the floor to go there. Enter: what the cross is on.")
    : space?.mode === "measure" ? "Press two places. Corners are found by themselves." : `Drag to turn, ${isCoarse ? "two fingers to move and come closer" : "the wheel to come closer, Shift and drag to move"}. Press anything to see what it is.${isCoarse ? "" : " With the keyboard: arrows turn, W A S D move, Enter asks what the cross is on."}`);

  // ---- a model -------------------------------------------------------------------------------------------------------------------------------------------
  async function bytesOf(file) {
    if (held.get(file.file_id)) return held.get(file.file_id).bytes;
    const res = await fetch(ofThis(`/files/${file.file_id}`), { credentials: "same-origin", headers: whichBranch() });
    if (!res.ok) throw new Error(errorText(res.status, await res.json().catch(() => ({}))));
    const size = Number(res.headers.get("Content-Length")) || 0;
    const reader = res.body.getReader();
    const parts = [];
    let there = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parts.push(value);
      there += value.length;
      if (size > 2e6 && what === file.file_id) says(`Opening: ${megabytes(there)} of ${megabytes(size)} …`);
    }
    const blob = new Blob(parts, { type: res.headers.get("Content-Type") || "" });
    const one = { bytes: blob };
    held.set(file.file_id, one);
    return blob;
  }
  async function openModel(file, key, mine) {
    const blob = file ? await bytesOf(file) : local;
    const bytes = await blob.arrayBuffer();
    if (mine !== asked) return;
    const view = viewer();
    view.reset();
    level = null;
    let made;
    try { made = await view.showModel(bytes); } catch (err) { throw new Error(`This model could not be opened${/draco|meshopt|ktx2/i.test(err?.message || "") ? ", because it is packed. Export it once more without compression: nothing is lost by that." : ". Is it a GLB file?"}`); }
    if (mine !== asked || !made) return;
    $("archLook").dataset.shown = key;
    drawLayers();
    drawMode(view.mode);
    tell(null);
    says(hint());
  }

  // ---- a picture ---------------------------------------------------------------------------------------------------------------------------------------
  async function openPicture(file, mine) {
    const blob = await bytesOf(file);
    const one = held.get(file.file_id);
    one.address ||= URL.createObjectURL(blob);
    if (mine !== asked) return;
    pictures ||= architectPictures.make($("archAround"), { onPoint: usePoint, onPlace: newPoint, onStop: () => says("") });
    if (!await pictures.show(one.address, file, project.points.filter((p) => p.file === file.file_id), (id) => fileOf(id)?.name || "")) return;
    $("archLook").dataset.shown = what;
    tell(null);
    $("archAround").setAttribute("aria-label", `${file.name}. ${file.around ? "A picture all around: the arrow keys turn you" : "The arrow keys move the picture"}, plus and minus come closer.`);
    says(file.around ? `Drag to look around. ${file.w} × ${file.h} pixels, as in the file.` : `${isCoarse ? "Two fingers" : "The wheel"} to come closer, drag to move. ${file.w} × ${file.h} pixels, as in the file.`);
  }
  function usePoint(point) {
    if (point.to) { what = point.to; show(); return; }
    says(point.text);
  }
  function newPoint(x, y) {
    const file = fileOf(what);
    const others = ready().filter((f) => f.file_id !== what);
    askForm("A point in this picture", `<label class="full">It leads to <select name="to"><option value="">nowhere, it only says something</option>${others.map((f) => `<option value="${esc(f.file_id)}">${esc(f.name)}</option>`).join("")}</select></label>
      <label class="full">What it says <input name="text" maxlength="300" placeholder="${others.length ? "Empty: the name of where it leads" : "For example: oak floor, oiled"}" /></label>`, "Put it there", async (f) => {
      await change({ do: "point", file: file.file_id, dx: x, dy: y, to: f.to, text: f.text });
    });
  }
  function drawPoints() {
    const file = fileOf(what);
    const mine = project.points.filter((p) => p.file === what);
    $("archAroundToo").checked = Boolean(file.around);
    fill("archPoints", mine.map((p) => `<li><span>${p.to ? `➜ ${esc(fileOf(p.to)?.name)}` : ""} ${esc(p.text)}</span><button type="button" class="btn small" data-act="archPointGone" data-id="${esc(p.point_id)}">Remove</button></li>`).join(""));
    $("archPlaceIt").classList.toggle("hidden", !project.sheets.length);
    $("archPlaceIt").textContent = file.place ? "Change its place in the building" : "Show where it was taken";
  }

  // ---- layers and tools --------------------------------------------------------------------------------------------------------------------------------
  function drawLayers() {
    const groups = space.groups();
    const isIfc = space.shown.isIfc;
    const known = (g) => all.systems[g.key]?.group || (g.key === "floor_plate" ? "building" : isIfc ? "other" : "own");
    const row = (g) => `<li><label class="check"><input type="checkbox" data-layer="${esc(g.key)}" ${g.on ? "checked" : ""} /> ${space.shown.drawing || isIfc ? dot(all.systems[g.key]?.color || g.color) : ""} <span>${esc(titleOf(g.key))}</span></label><span class="muted small">${g.length ? `${metres(g.length)} m` : g.things ? plural(g.things, "part") : level === null ? "" : "not on this floor"}</span></li>`;
    const order = Object.keys(all.systems);
    groups.sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
    const html = [...GROUPS, ["own", "Parts"]].map(([key, title]) => { const mine = groups.filter((g) => known(g) === key); return mine.length ? `<div><h4>${title}</h4><ul class="layers">${mine.map(row).join("")}</ul></div>` : ""; }).join("");
    fill("archLayers", html);
    $("archLayers").querySelectorAll("[data-layer]").forEach((box) => { box.checked = groups.find((g) => g.key === box.dataset.layer).on; }); // fill() leaves a box alone that somebody has pressed
    const has = (group) => groups.some((g) => known(g) === group);
    $("archPresets").classList.toggle("hidden", !(has("water") || has("electricity") || has("air")));
    document.querySelectorAll("#archPresets [data-group]").forEach((b) => b.classList.toggle("hidden", Boolean(b.dataset.group) && !has(b.dataset.group)));
    const floors = space.floors();
    $("archFloors").classList.toggle("hidden", floors.length < 2);
    fill("archFloors", [`<button type="button" class="pill" data-act="archLevel" data-level="" aria-pressed="${level === null}">All floors</button>`, ...floors.map((f) => `<button type="button" class="pill" data-act="archLevel" data-level="${f.level}" aria-pressed="${level === f.level}">${esc(f.name)}</button>`)].join(""));
    if (!$("archLook").dataset.cutFor || $("archLook").dataset.cutFor !== what) { $("archCut").value = 100; $("archThrough").checked = false; $("archLook").dataset.cutFor = what; }
  }
  function drawMode(mode) {
    document.querySelectorAll("#archModes .pill").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
    $("archPad").classList.toggle("hidden", mode !== "walk");
    if (!placing) says(hint());
  }
  const forget = () => { space?.unmark(); tell(null); }; // what was pressed may not be there any more
  actions.archMode = ({ mode }) => { if (mode === "measure" || space?.mode === "measure") forget(); space?.setMode(mode); };
  actions.archHome = () => { if (space?.mode === "walk") space.setMode("turn"); space?.home(); };
  actions.archLevel = ({ level: n }) => { level = n === "" ? null : Number(n); forget(); space.setLevel(level); drawLayers(); };
  actions.archPreset = ({ group }) => {
    const through = Boolean(group);
    forget();
    if (group) space.only(space.groups().filter((g) => g.key === "floor_plate" || ["walls", "windows", "doors", "floor", "stairs"].includes(g.key) || all.systems[g.key]?.group === group).map((g) => g.key));
    else space.only(space.groups().map((g) => g.key));
    $("archThrough").checked = through;
    space.setThrough(through);
    drawLayers();
  };
  actions.archPicture = async () => { saveFile(await space.picture(), `${(local?.name || project.name).replace(/[^\w-]+/g, "_")}.png`, "image/png"); };
  actions.archLarge = () => large();
  function large(on = !$("archLook").classList.contains("is-large")) {
    $("archLook").classList.toggle("is-large", on);
    document.body.classList.toggle("has-large", on);
    document.querySelectorAll("[data-act=archLarge]").forEach((b) => { b.textContent = on ? "Close" : "Large"; b.setAttribute("aria-pressed", String(on)); });
  }
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("archLook").classList.contains("is-large") && !document.querySelector("dialog:modal")) large(false); });
  $("archLayers").addEventListener("change", (e) => { if (!e.target.dataset.layer) return; forget(); space.setOn(e.target.dataset.layer, e.target.checked); });
  $("archThrough").addEventListener("change", (e) => space?.setThrough(e.target.checked));
  $("archCut").addEventListener("input", (e) => space?.setCut(Number(e.target.value) / 100));
  for (const button of document.querySelectorAll("#archPad [data-hold]")) { // as long as a finger is on it
    const hold = (on) => (e) => { e.preventDefault(); button.classList.toggle("is-held", on); space?.hold(button.dataset.hold, on); };
    button.addEventListener("pointerdown", (e) => { try { button.setPointerCapture(e.pointerId); } catch { /* it has ended already */ } hold(true)(e); });
    for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) button.addEventListener(end, hold(false));
    button.addEventListener("contextmenu", (e) => e.preventDefault());
    button.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) hold(true)(e); });
    button.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") hold(false)(e); });
    button.addEventListener("blur", hold(false));
  }

  // ---- what somebody has pressed --------------------------------------------------------------------------------------------------------------------------
  function pressedOn(hit) {
    if (hit?.picture) { what = hit.picture; show(); return; }
    if (placing && hit?.point) {
      const floors = space.floors().filter((f) => f.at <= hit.point.y + 0.4);
      const on = floors[floors.length - 1] || space.floors()[0];
      const file = placing;
      placing = null;
      change({ do: "file", file: file.file_id, level: on.level, dx: hit.point.x, dy: hit.point.z }).then(() => toast(`"${file.name}" has its place. Press the blue sign to open it.`), (err) => toast(err.message, true));
      return;
    }
    tell(hit);
  }
  function tell(hit) {
    pressed = hit;
    const box = $("archInfo");
    box.classList.toggle("hidden", !hit);
    if (!hit) { fill(box, ""); return; }
    const rows = [];
    const row = (name, value, from) => { if (value) rows.push(`<dt>${esc(name)}</dt><dd>${esc(value)}${from ? ` <span class="badge ${from === "assumed" ? "WARNING" : "plain"}">${FROM[from]}</span>` : ""}</dd>`); };
    let title;
    let buttons = "";
    if (hit.info) {
      const { info, part } = hit;
      const sheet = project.sheets.find((s) => s.sheet_id === part.sheet);
      const isRun = ["pipe", "wire", "duct"].includes(part.how);
      title = info.what;
      if (info.said) row("Written beside it", info.said);
      row("Length", info.long && `${metres(info.long)} m`);
      row("Size", info.size && (part.how === "duct" ? `${metres(info.size.value)} mm wide` : `${metres(info.size.value)} mm across`), info.size?.from);
      row("Cable", info.cable);
      if (info.high) row(isRun ? (info.slope ? "Height above the floor, at its highest" : "Height above the floor") : "Height", `${metres(info.high.value)} m`, info.high.from);
      if (info.high?.storey) row("How that comes", `${metres(info.high.storey)} m from floor to floor, ${info.high.said ? "you said it" : "assumed"}, less ${metres(info.high.less)} m for the floor above, assumed`);
      row("Slope", info.slope && `1 in ${metres(info.slope.value)}`, info.slope?.from);
      if (info.slope && !info.outlet) row("Runs to", "no outlet is drawn, so to the end of the longest pipe", "assumed");
      row("Bottom of the window", info.sill && `${metres(info.sill.value)} m`, info.sill?.from);
      row("Top of the window", info.head && `${metres(info.head.value)} m`, info.head?.from);
      row("Thickness", info.thick && `${metres(info.thick)} m`, info.assumed ? "assumed" : "");
      row("Steps", info.steps && String(info.steps), info.steps ? "drawing" : "");
      if (info.steps && info.from === "assumed") row("Which way up", "the drawing does not say it", "assumed");
      row("Floor", floorName(part.level));
      if (part.how !== "floor") row("Layer", `${sheet?.layers[part.layer]?.name || "without a name"} in ${sheet?.filename || ""}`);
      if (part.how !== "floor") buttons = `<button type="button" class="btn" data-act="archLayer" data-sheet="${esc(part.sheet)}" data-layer="${part.layer}">Change this layer</button>`;
    } else {
      title = hit.name || titleOf(hit.key);
      const about = hit.about || {};
      if (about.class) row("What it is", about.class.replace(/^Ifc/, "").replace(/(?<=[a-z])(?=[A-Z])/g, " "));
      if (all.systems[about.system]) row("Belongs to", titleOf(about.system));
      if (about.storey !== undefined) row("Floor", space.floors()[about.storey]?.name);
      row("Size", `${metres(hit.size.x)} × ${metres(hit.size.z)} m, ${metres(hit.size.y)} m high`);
      for (const [name, value] of Object.entries(about.says || {})) row(name, value);
    }
    fill(box, `<div class="card-head"><h3>${esc(title)}</h3><button type="button" class="btn small" data-act="archInfoClose">Close</button></div><dl class="facts">${rows.join("")}</dl>${buttons ? `<div class="inline-actions">${buttons}</div>` : ""}`);
  }
  actions.archInfoClose = forget;

  // ---- what a person says ---------------------------------------------------------------------------------------------------------------------------------
  async function change(...does) {
    const id = project.project_id;
    try {
      const next = await post(ofThis("/change"), { version: project.version, does });
      if (project?.project_id === id) take(next);
    } catch (err) {
      if (err.status === 409 && project?.project_id === id) take(await api(ofThis()));
      throw err;
    }
  }
  const kindOptions = (chosen) => GROUPS.map(([group, title]) => `<optgroup label="${title}">${Object.entries(all.systems).filter(([, s]) => s.group === group).map(([key, s]) => `<option value="${key}" ${key === chosen ? "selected" : ""}>${esc(s.title)}</option>`).join("")}</optgroup>`).join("");
  const hasSize = (kind) => ["pipe", "wire", "duct"].includes(all.systems[kind]?.how);
  actions.archLayer = ({ sheet, layer }) => {
    const one = project.sheets.find((s) => s.sheet_id === sheet).layers[Number(layer)];
    const same = project.sheets.flatMap((s) => s.layers).filter((l) => (one.name ? l.name === one.name : !l.name && l.color === one.color)).length;
    const dialog = askForm(one.name ? `Layer ${one.name}` : "Layer without a name", `<label class="full">What it is <select name="kind">${kindOptions(one.kind)}</select></label>
      <label data-run>Height above the floor, in metres <input name="height" type="number" step="0.01" min="-10" max="30" value="${one.height ?? ""}" placeholder="empty: as drawn or assumed" /></label>
      <label data-run>Size across, in millimetres <input name="size" type="number" step="1" min="2" max="3000" value="${one.size ?? ""}" placeholder="empty: as drawn or assumed" /></label>
      <p class="muted small full" data-run>What is written beside a pipe in the drawing counts more than this.</p>
      ${same > 1 ? `<label class="check full"><input type="checkbox" name="everywhere" checked /> Also for the ${same - 1} other ${same === 2 ? "layer" : "layers"} ${one.name ? "of this name" : "in this colour"}</label>` : ""}`, "Keep it", (f) => {
      const does = { do: "layer", sheet, layer: Number(layer), everywhere: Boolean(f.everywhere), kind: f.kind };
      if (hasSize(f.kind)) { does.forget = ["height", "size"].filter((k) => f[k] === ""); for (const k of ["height", "size"]) if (f[k] !== "") does[k] = Number(f[k]); }
      return change(does).then(() => { tell(null); });
    });
    const form = dialog.querySelector("form");
    const fit = () => form.querySelectorAll("[data-run]").forEach((el) => el.classList.toggle("hidden", !hasSize(form.elements.kind.value)));
    form.elements.kind.addEventListener("change", fit);
    fit();
  };
  function drawNotes() {
    const unknown = project.sheets.flatMap((s) => s.layers.map((l, n) => ({ s, l, n }))).filter(({ l }) => l.kind === "unknown");
    const seen = new Set();
    const rows = unknown.filter(({ l }) => { const k = l.name || l.color; if (seen.has(k)) return false; seen.add(k); return true; });
    $("archNotes").classList.toggle("hidden", !project.notes.length);
    fill("archNotes", `<h3>Please look at this</h3><ul class="notes">${project.notes.map((n) => `<li>${esc(n.text)}</li>`).join("")}</ul>${rows.length ? `<ul class="rows">${rows.slice(0, 30).map(({ s, l, n }) => `<li><span>${dot(l.color)} <strong>${esc(l.name || "Without a name")}</strong> <span class="muted">${plural(l.lines + l.things, "line")} in ${esc(s.filename)}</span></span>
      <label><span class="sr-only">What is ${esc(l.name || "this layer")}?</span><select data-unknown="${esc(s.sheet_id)}" data-layer="${n}"><option value="">What is it?</option>${kindOptions("")}</select></label></li>`).join("")}</ul>` : ""}`);
  }
  $("archNotes").addEventListener("change", (e) => {
    const { unknown, layer } = e.target.dataset;
    if (unknown && e.target.value) change({ do: "layer", sheet: unknown, layer: Number(layer), everywhere: true, kind: e.target.value }).catch((err) => toast(err.message, true));
  });
  function drawSheets() {
    const floors = [...new Set(project.sheets.map((s) => s.level))].sort((a, b) => b - a);
    const placed = { walls: "lies on the others by its walls", origin: "lies where it was drawn", guess: "its place is guessed", you: "you have moved it", first: "" };
    const sized = { units: "size from the file", scale: "size from its scale", guess: "its size is guessed", "no unit": "its size is guessed", "other drawing": "size from the other drawings", you: "you said its size" };
    fill("archSheets", floors.map((n) => `<li class="floor-row"><div><strong>${esc(floorName(n))}</strong> <span class="muted">${metres(project.floors[n]?.storey || all.storey)} m from floor to floor${project.floors[n]?.storey ? ", you said it" : ", assumed"}</span></div><button type="button" class="btn small" data-act="archFloor" data-level="${n}">Change</button></li>
      ${project.sheets.filter((s) => s.level === n).map((s) => `<li><div><span>${esc(s.filename)}${s.name ? `, ${esc(s.name)}` : ""}</span><div class="muted small">${[sized[s.size_from], placed[s.placed_from]].filter(Boolean).join(" · ")}</div>
        <details><summary>${plural(s.layers.length, "layer")}</summary><ul class="layers">${s.layers.map((l, i) => `<li><span>${dot(l.color)} ${esc(l.name || "Without a name")} <span class="muted small">${esc(titleOf(l.kind))}${l.again ? ", already in another drawing" : ""}</span></span><button type="button" class="btn small" data-act="archLayer" data-sheet="${esc(s.sheet_id)}" data-layer="${i}">Change</button></li>`).join("")}</ul></details></div>
        <span class="inline-actions"><button type="button" class="btn small" data-act="archSheet" data-id="${esc(s.sheet_id)}">Move</button><button type="button" class="btn small" data-act="archSheetGone" data-id="${esc(s.sheet_id)}">Remove</button></span></li>`).join("")}`).join("") || '<li class="muted">No drawings yet.</li>');
  }
  actions.archFloor = ({ level: n }) => {
    askForm(floorName(Number(n)), `<label>Name <input name="name" maxlength="100" value="${esc(project.floors[n]?.name || "")}" placeholder="${esc(floorName(Number(n)))}" /></label>
      <label>From this floor to the next, in metres <input name="storey" type="number" min="2" max="15" step="0.01" value="${project.floors[n]?.storey || ""}" placeholder="${all.storey}, assumed" /></label>`, "Keep it", async (f) => { await change({ do: "floor", level: Number(n), name: f.name, storey: Number(f.storey) || 0 }); });
  };
  actions.archSheet = ({ id }) => {
    const s = project.sheets.find((one) => one.sheet_id === id);
    const long = (s.walls ? s.walls[2] - s.walls[0] : s.size[0]) * s.scale;
    askForm(s.filename, `<label>Floor, 0 is the ground floor <input name="level" type="number" min="-5" max="60" required value="${s.level}" /></label>
      <label>Length of the building from left to right, in metres <input name="length" type="number" min="2" max="2000" step="0.01" value="${Math.round(long * 100) / 100}" /></label>
      <label>To the right, in metres <input name="dx" type="number" step="0.01" value="${s.dx}" /></label><label>Towards the lower edge of the drawing, in metres <input name="dy" type="number" step="0.01" value="${s.dy}" /></label>`, "Keep it", async (f) => {
      const does = { do: "sheet", sheet: id };
      if (Number(f.level) !== s.level) does.level = Number(f.level);
      if (f.length && Math.abs(Number(f.length) - long) > 0.006) does.length = Number(f.length);
      for (const k of ["dx", "dy"]) if (f[k] !== "" && Number(f[k]) !== s[k]) does[k] = Number(f[k]);
      if (Object.keys(does).length > 2) await change(does);
    });
  };
  actions.archSheetGone = async ({ id }) => {
    const s = project.sheets.find((one) => one.sheet_id === id);
    if (!await ask(`Remove ${s.filename}?`, "The drawing is deleted here. Your own file stays where it is.", "Remove it")) return undefined;
    await change({ do: "remove", sheet: id });
    return "The drawing is gone.";
  };

  // ---- bringing something -------------------------------------------------------------------------------------------------------------------------------
  // What is sent belongs to the building that was open when somebody chose the files. It goes on when that building is closed or another one is opened.
  const news = { archDrawings: null, archFiles: null }; // {to, text, wrong, busy}
  const isOpen = (to) => project?.project_id === to.project_id;
  const into = (to, rest) => `/api/v1/architect/${to.at}/${encodeURIComponent(to.project_id)}${rest}`; // `at`: its branch, which may not be the one on the page any more
  function drawNews() {
    for (const [id, one] of Object.entries(news)) {
      const mine = Boolean(one && project && isOpen(one.to));
      $(`${id}Say`).textContent = mine ? one.text : one?.busy ? `Files are still on their way to ${one.to.name}. After that you can add some here.` : "";
      $(`${id}Say`).classList.toggle("is-wrong", mine && one.wrong);
    }
  }
  function progress(id, to, text) { news[id] = { to, text, busy: true }; drawNews(); }
  function arrived(id, to, many, wrong) {
    news[id] = wrong.length ? { to, text: wrong.join(" "), wrong: true } : null;
    drawNews();
    if (project && isOpen(to)) return;
    toast(wrong.length ? `${to.name}: ${wrong.join(" ")}` : `${plural(many, "file")} arrived in ${to.name}.`, Boolean(wrong.length));
    if (!project && !local) draw().catch(() => {}); // the list says how many there are
  }
  window.addEventListener("beforeunload", (e) => { if (Object.values(news).some((one) => one?.busy)) e.preventDefault(); }); // the browser asks: what is on its way would be lost
  async function bringDrawings(files, to) {
    const wrong = [];
    for (const [i, file] of files.entries()) {
      progress("archDrawings", to, `Reading ${file.name}${files.length > 1 ? `, ${i + 1} of ${files.length}` : ""} …`);
      try {
        if (file.size > 11e6) throw new Error("It is larger than 11 MB. Save the layers as single drawings.");
        const text = await readFile(file, "readAsDataURL");
        const next = await post(into(to, "/drawings"), { filename: file.name, file_base64: text.slice(text.indexOf(",") + 1) });
        if (isOpen(to)) { what = "drawings"; take(next); }
      } catch (err) { wrong.push(`${file.name}: ${err.message}`); }
    }
    arrived("archDrawings", to, files.length, wrong);
  }
  async function sha256(bytes) {
    if (!window.crypto?.subtle) return ""; // a server in the house without https: then only the size is compared
    return [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  async function bringFile(file, to) {
    const says = (text) => progress("archFiles", to, text);
    says(`Looking at ${file.name} …`);
    const bytes = await file.arrayBuffer();
    const begun = await post(into(to, "/files"), { filename: file.name, bytes: bytes.byteLength, sha256: await sha256(bytes) });
    for (let n = 0; n < begun.pieces; n += 1) {
      if (begun.there.includes(n)) continue; // it arrived before the connection broke
      says(`Sending ${file.name}: ${megabytes(Math.min(bytes.byteLength, n * begun.piece))} of ${megabytes(bytes.byteLength)} …`);
      for (let tried = 1; ; tried += 1) {
        try {
          await api(into(to, `/files/${begun.file_id}/pieces/${n}`), { method: "PUT", body: bytes.slice(n * begun.piece, (n + 1) * begun.piece), headers: { "Content-Type": "application/octet-stream", ...whichBranch() } });
          break;
        } catch (err) { if (tried === 4 || (err.status && err.status < 500)) throw err; await new Promise((done) => { setTimeout(done, 1000 * tried); }); }
      }
    }
    says(/\.ifc$/i.test(file.name) ? `Building the shapes of ${file.name}. A large one takes a minute or two …` : `Looking at ${file.name} …`);
    const next = await post(into(to, `/files/${begun.file_id}/done`), {});
    if (isOpen(to)) { if (!next.refused) what = begun.file_id; take(next); }
    if (next.refused) throw new Error(next.refused);
  }
  async function bringFiles(files, to) {
    const wrong = [];
    for (const file of files) { try { await bringFile(file, to); } catch (err) { wrong.push(`${file.name}: ${err.message}`); } }
    arrived("archFiles", to, files.length, wrong);
  }
  /** One after the other, and nobody begins twice. */
  function onFiles(id, work) {
    $(id).addEventListener("change", async () => {
      const input = $(id);
      const files = [...input.files];
      if (!files.length) return;
      input.disabled = true;
      input.closest("label").setAttribute("aria-busy", "true");
      try { await work(files, project && { ...project, at: here() }); } catch (err) { toast(err.message, true); } finally { input.disabled = false; input.value = ""; input.closest("label").removeAttribute("aria-busy"); }
    });
  }
  onFiles("archDrawings", bringDrawings);
  onFiles("archFiles", bringFiles);
  onFiles("archLocal", async ([file]) => { local = file; $("archLook").dataset.shown = ""; show(); window.scrollTo(0, 0); });
  function drawFiles() {
    fill("archFileList", project.files.map((f) => `<li><div><strong>${esc(f.name)}</strong> <span class="badge plain">${f.kind === "model" ? esc(f.format || "3D") : f.around ? "360°" : "Picture"}</span>
      <div class="muted small">${f.ready ? `${f.kind === "model" ? `${f.triangles.toLocaleString("en")} triangles${f.textures ? `, ${plural(f.textures, "picture")} on its surfaces` : ""}${f.left_out ? `, ${plural(f.left_out, "thing")} without a shape left out` : ""}` : `${f.w} × ${f.h} points`} · ${megabytes(f.bytes_of_file)}, kept exactly as it came` : "Has not arrived completely"}</div></div>
      <span class="inline-actions">${f.ready ? `<button type="button" class="btn small" data-act="archShow" data-id="${esc(f.file_id)}">Look at it</button><button type="button" class="btn small" data-act="archFileSave" data-id="${esc(f.file_id)}">Save the original</button>` : ""}<button type="button" class="btn small" data-act="archFileName" data-id="${esc(f.file_id)}">Rename</button><button type="button" class="btn small" data-act="archFileGone" data-id="${esc(f.file_id)}">Remove</button></span></li>`).join("") || '<li class="muted">No models or pictures yet.</li>');
  }
  actions.archFileSave = ({ id }) => download(ofThis(`/files/${id}?original=true`), fileOf(id).filename);
  actions.archFileName = ({ id }) => { askForm("Rename", `<label class="full">Name <input name="name" maxlength="100" required value="${esc(fileOf(id).name)}" /></label>`, "Keep it", async (f) => { await change({ do: "file", file: id, name: f.name }); }); };
  actions.archFileGone = async ({ id }) => {
    if (!await ask(`Remove ${fileOf(id).name}?`, "It is deleted here, with the points that lead to it. Your own file stays where it is.", "Remove it")) return undefined;
    await change({ do: "file", file: id, gone: true });
    return "It is gone.";
  };
  actions.archShow = ({ id }) => { what = id; placing = null; show(); $("archLook").scrollIntoView({ block: "nearest" }); };
  actions.archPoint = () => { const on = !pictures?.choosing; pictures?.choose(on); says(on ? `Press the place in the picture where the point should be.${isCoarse ? "" : " With the keyboard: the arrow keys move the cross, Enter puts the point there, Escape ends it."}` : ""); };
  actions.archPointGone = async ({ id }) => { await change({ do: "point", point: id }); };
  actions.archZoom = ({ by }) => pictures?.zoom(Number(by));
  actions.archPlace = () => { placing = fileOf(what); what = "drawings"; $("archLook").dataset.shown = ""; show(); };
  $("archAroundToo").addEventListener("change", (e) => change({ do: "file", file: what, around: e.target.checked }).catch((err) => toast(err.message, true)));

  // ---- opening and closing -------------------------------------------------------------------------------------------------------------------------------
  onSubmit("archNew", async (f, form) => { const next = await post(address(), { name: f.name }); form.reset(); $("archLook").dataset.shown = ""; take(next); $("archTitle").focus({ preventScroll: true }); window.scrollTo(0, 0); });
  actions.openArch = async ({ id }) => { const next = await api(address(`/${encodeURIComponent(id)}`)); $("archLook").dataset.shown = ""; what = ""; take(next); $("archTitle").focus({ preventScroll: true }); window.scrollTo(0, 0); };
  actions.closeArch = () => { close(); return draw(); };
  actions.renameArch = () => { askForm("Rename", `<label class="full">Name <input name="name" maxlength="100" required value="${esc(project.name)}" /></label>`, "Keep it", async (f) => { await change({ do: "name", name: f.name }); }); };
  actions.deleteArch = async () => {
    if (!await ask(`Delete ${project.name}?`, "Its drawings, models and pictures are deleted here for good. Your own files stay where they are.", "Delete it")) return undefined;
    await api(ofThis(), { method: "DELETE" });
    close();
    await draw();
    return "The building is gone.";
  };
  window.architectPage = { get space() { return space; }, get pictures() { return pictures; }, get project() { return project; }, get pressed() { return pressed; } }; // for tests
  sections[TAB] = () => (project || local ? undefined : draw());
  document.addEventListener("institution-changed", () => { close(); all = { ...all, projects: [], used: 0 }; });
})();
