/*
 * Plans of buildings: from a description to a drawing that can be changed by hand, flat or in 3D, and then into the campus.
 * The server reads, draws and checks (backend/building_plans.py). The flat plan is SVG, so every room is an element that can be
 * reached with the keyboard; the 3D view is drawn here on a canvas, without a library.
 */
(() => {
  const TAB = "tab-building-plans";
  const WALKS = ["corridor", "lobby"];
  const SHAFTS = ["stairs", "lift", "washroom"];
  const STEP = 0.5; // metres that dragging and the arrow keys move
  let all = { plans: [], kinds: [], others: {}, note: "" };
  let plan = null;
  let floor = 1;
  let chosen = ""; // the id of a part
  let solid = false; // 3D
  const look = { yaw: -0.6, pitch: 0.75, zoom: 1, apart: 1 };
  const address = (rest = "") => `/api/v1/building-plans/${here()}${rest}`;
  const ofPlan = (rest = "") => address(`/${encodeURIComponent(plan.plan_id)}${rest}`);
  const metres = (n) => String(Math.round(n * 10) / 10);
  const isRoom = (p) => !WALKS.includes(p.kind) && !SHAFTS.includes(p.kind);
  const titleOf = (kind) => all.kinds.find((k) => k.kind === kind)?.title || all.others[kind] || kind;
  const partOf = (id) => plan?.layout.parts.find((p) => p.id === id);
  const nameOf = (p) => p.code || p.name;

  async function draw() {
    all = await api(address());
    if (plan && !all.plans.some((p) => p.plan_id === plan.plan_id)) plan = null;
    show();
  }
  function show() {
    $("designList").classList.toggle("hidden", Boolean(plan));
    $("designPlan").classList.toggle("hidden", !plan);
    if (plan) return drawPlan();
    fill("designPlans", all.plans.map((p) => `<li><div><strong>${esc(p.name)}</strong> <span class="badge ${p.status === "PUBLISHED" ? "AVAILABLE" : "plain"}">${p.status === "PUBLISHED" ? "In the campus" : "Not published"}</span>
      <div class="muted">${plural(p.floors, "floor")} · ${plural(p.rooms, "room")} · room for ${plural(p.capacity, "student")}</div></div>
      <button type="button" class="btn" data-act="openDesign" data-id="${esc(p.plan_id)}">Open</button></li>`).join("") || '<li class="muted">No plans yet. Describe a building above.</li>');
    fillSelect("designBuilding", (state.data.buildings || []).map((b) => [b.building_id, b.name]));
    $("designFromBuilding").classList.toggle("hidden", !(state.data.buildings || []).length);
    return undefined;
  }
  function take(next) {
    plan = next;
    floor = Math.min(floor, plan.layout.floors);
    if (!partOf(chosen)) chosen = "";
    show();
  }
  async function open(making) {
    const next = await making;
    floor = 1;
    chosen = "";
    solid = false;
    take(next);
    $("designTitle").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  actions.openDesign = ({ id }) => open(api(address(`/${encodeURIComponent(id)}`)));
  actions.closeDesign = () => { plan = null; return draw(); };
  onSubmit("designWords", async (f) => { await open(send("POST", address(), { text: f.text })); return "Here is a first plan. Change what you like."; });
  onSubmit("designFromBuilding", async () => { await open(send("POST", address(), { building_id: $("designBuilding").value })); return "The rooms are in a row. Move them to where they really are."; });
  onChange("designFile", async (_name, input) => {
    const file = input.files[0];
    if (!file) return undefined;
    input.value = "";
    let content;
    try { content = JSON.parse(await readFile(file)); } catch { throw new Error("This is not a plan saved from OmniSpace (JSON)."); }
    await open(send("POST", address(), { file: content }));
    return "The plan is here.";
  });

  // ---- one plan ---------------------------------------------------------------------------
  async function change(does, more = {}) {
    try {
      take(await send("POST", ofPlan("/change"), { version: plan.version, does, ...more }));
    } catch (err) {
      take(await api(ofPlan())); // what was dragged goes back
      throw err;
    }
  }
  function drawPlan() {
    const { layout } = plan;
    $("designTitle").textContent = plan.name;
    $("designState").textContent = plan.status === "PUBLISHED" ? "In the campus" : "Not published";
    $("designState").className = `badge ${plan.status === "PUBLISHED" ? "AVAILABLE" : "plain"}`;
    $("designUndo").disabled = !plan.can_undo;
    $("designRedo").disabled = !plan.can_redo;
    fill("designFloors", Array.from({ length: layout.floors }, (_, n) => `<button type="button" class="pill" data-act="designFloor" data-floor="${n + 1}" aria-pressed="${floor === n + 1}">${n ? `Floor ${n + 1}` : "Floor 1, entrance"}</button>`).join(""));
    document.querySelectorAll("#designPlan [data-view]").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.view === "3d") === solid)));
    $("designFlat").classList.toggle("hidden", solid);
    $("designSolid").classList.toggle("hidden", !solid);
    fillSelect("designAddKind", [...all.kinds.map((k) => [k.kind, k.title]), ...Object.entries(all.others)]);
    $("designSize").textContent = `${metres(plan.size.w)} by ${metres(plan.size.d)} m · ${plural(plan.rooms, "room")} · room for ${plural(plan.holds, "student")}${layout.capacity ? ` of ${layout.capacity} asked for` : ""}`;
    if (solid) drawSolid();
    else drawFlat();
    drawChosen();
    const wrong = plan.problems.filter((p) => p.wrong).length;
    $("designChecks").textContent = wrong ? `${plural(wrong, "thing")} to correct before this can be published` : "Nothing overlaps, every room has a door and enough space";
    $("designProblems").classList.toggle("hidden", !plan.problems.length);
    fill("designProblems", plan.problems.map((p) => `<li><span class="badge ${p.wrong ? "CRITICAL" : "WARNING"}">${p.wrong ? "Correct this" : "Worth a look"}</span> ${p.parts.length ? `<button type="button" class="link" data-act="designPart" data-id="${esc(p.parts[0])}" data-floor="${p.floor}">${esc(p.text)}</button>` : esc(p.text)}</li>`).join(""));
    fill("designNotes", plan.notes.map((n) => `<li>${n.kind === "conflict" ? '<span class="badge WARNING">Does not add up</span> ' : n.kind === "unread" ? '<span class="badge WARNING">Not understood</span> ' : ""}${esc(n.text)}</li>`).join(""));
    $("designNotesBox").classList.toggle("hidden", !plan.notes.length);
    fill("designVersions", [...plan.versions].reverse().map((v) => `<li><div>${esc(v.what)}<div class="muted small">${esc(when(v.at))}</div></div>
      ${v.number === plan.version ? '<span class="badge plain">On the screen</span>' : `<button type="button" class="btn small" data-act="designGo" data-to="${v.number}">Back to this</button>`}</li>`).join(""));
    drawWishes();
    $("btnPublishDesign").disabled = wrong > 0;
    $("btnPublishDesign").textContent = plan.published_version ? "Publish the changes" : "Publish: into the campus";
  }
  actions.designFloor = ({ floor: n }) => { floor = Number(n); chosen = ""; show(); };
  actions.designView = ({ view }) => { solid = view === "3d"; show(); };
  actions.designPart = ({ id, floor: n }) => { chosen = id; if (Number(n)) floor = Number(n); show(); };
  const go = async (to) => take(await send("POST", ofPlan("/go"), { version: plan.version, to: Number(to) }));
  const beside = (by) => { const n = plan.versions.map((v) => v.number); return n[n.indexOf(plan.version) + by]; };
  actions.designUndo = () => go(beside(-1));
  actions.designRedo = () => go(beside(1));
  actions.designGo = ({ to }) => go(to);
  actions.designAdd = async () => {
    const kind = $("designAddKind").value;
    const known = all.kinds.find((k) => k.kind === kind);
    const seats = known?.teaches ? 40 : known ? 10 : 0;
    const size = WALKS.includes(kind) ? [10, 2.4] : kind === "stairs" ? [3, 6] : kind === "lift" ? [2.4, 2.4] : [Math.max(4, Math.ceil(((known?.per_seat || 1) * seats) / 8 * 2) / 2), 8];
    await change([{ do: "add", kind, floor, seats, x: 0, y: Math.ceil(plan.size.d + 2), w: size[0], d: size[1] }]);
    chosen = plan.layout.parts.filter((p) => p.floor === floor).at(-1).id;
    show();
    return "It is below the plan. Drag it to its place.";
  };
  actions.designFloorCount = () => askForm("How many floors?", `<label>Floors <input name="count" type="number" min="1" max="20" value="${plan.layout.floors}" required autofocus /></label><p class="muted full">New floors are copies of the highest one. Fewer floors: the highest ones go. You can undo both.</p>`,
    "Change", async (f) => { await change([{ do: "floors", count: Number(f.count) }]); }) && undefined;
  actions.renameDesign = () => askForm("Name of the building", `<label class="full">Name <input name="name" maxlength="100" value="${esc(plan.name)}" required autofocus /></label>`, "Save", async (f) => { await change([], { name: f.name }); }) && undefined;

  // ---- the part that is chosen ----------------------------------------------------------------
  function drawChosen() {
    const p = partOf(chosen);
    $("designChosen").classList.toggle("hidden", !p);
    if (!p) return;
    const room = isRoom(p);
    const door = p.doors[0];
    fill("designChosen", `<h3>${esc(nameOf(p))}</h3><form id="designPartForm" class="form-grid">
      ${room ? `<label>Code <input name="code" maxlength="20" value="${esc(p.code)}" required /></label><label>Name <input name="name" maxlength="100" value="${esc(p.name)}" /></label>
        <label>Kind <select name="kind">${all.kinds.map((k) => `<option value="${k.kind}" ${k.kind === p.kind ? "selected" : ""}>${esc(k.title)}</option>`).join("")}</select></label>
        <label>Seats <input name="seats" type="number" min="0" max="5000" value="${p.seats}" required /></label><label class="full">Department <input name="department" maxlength="80" value="${esc(p.department || "")}" /></label>` : `<p class="muted full">${p.shaft ? "It stands at the same place on every floor, so a change counts for all of them." : "Rooms need a door to a corridor or an entrance hall."}</p>`}
      ${[["x", "From the left, metres"], ["y", "From the top, metres"], ["w", "Width, metres"], ["d", "Depth, metres"]].map(([k, t]) => `<label>${t} <input name="${k}" type="number" step="0.1" min="${k === "x" || k === "y" ? 0 : 1}" max="250" value="${metres(p[k])}" required /></label>`).join("")}
      ${room ? `<label>Door in the wall <select name="side">${[["N", "above"], ["S", "below"], ["W", "on the left"], ["E", "on the right"]].map(([v, t]) => `<option value="${v}" ${door?.side === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <label>Door, metres from the corner <input name="at" type="number" step="0.1" min="0" value="${door ? metres(door.at) : ""}" /></label>` : ""}
      <div class="inline-actions full"><button type="submit" class="btn primary">Save</button><button type="button" class="btn danger" data-act="dropPart">Remove${p.shaft ? " on every floor" : ""}</button></div></form>`);
  }
  document.addEventListener("submit", async (e) => {
    if (e.target.id !== "designPartForm") return;
    e.preventDefault();
    const f = e.target.elements;
    const p = partOf(chosen);
    const does = [];
    const place = Object.fromEntries(["x", "y", "w", "d"].map((k) => [k, Number(f[k].value)]).filter(([k, v]) => v !== p[k]));
    if (Object.keys(place).length) does.push({ do: "place", id: p.id, ...place, neighbours: $("designNeighbours").checked });
    if (isRoom(p)) {
      const says = { code: f.code.value, name: f.name.value, kind: f.kind.value, seats: Number(f.seats.value), department: f.department.value };
      const words = Object.fromEntries(Object.entries(says).filter(([k, v]) => v !== (p[k] ?? "")));
      if (Object.keys(words).length) does.push({ do: "set", id: p.id, ...words });
      const door = p.doors[0];
      if (f.at.value !== "" && (f.side.value !== door?.side || Number(f.at.value) !== door?.at)) does.push({ do: "door", id: p.id, side: f.side.value, at: Number(f.at.value) });
    }
    if (!does.length) return;
    try { await change(does); } catch (err) { toast(err.message, true); }
  });
  actions.dropPart = async () => { const id = chosen; chosen = ""; await change([{ do: "remove", id }]); return "Removed. Undo brings it back."; };

  // ---- the flat plan --------------------------------------------------------------------------
  const wrongParts = () => new Set(plan.problems.filter((p) => p.wrong).flatMap((p) => p.parts));
  function doorEnds(p, door) {
    const along = "NS".includes(door.side);
    const a = (along ? p.x : p.y) + door.at;
    const across = along ? p.y + (door.side === "S" ? p.d : 0) : p.x + (door.side === "E" ? p.w : 0);
    return along ? [a, across, a + door.w, across] : [across, a, across, a + door.w];
  }
  function drawFlat() {
    const svg = $("designSvg");
    const wrong = wrongParts();
    const parts = plan.layout.parts.filter((p) => p.floor === floor).sort((a, b) => (a.id === chosen) - (b.id === chosen));
    svg.setAttribute("viewBox", `-1.5 -1.5 ${plan.size.w + 3} ${plan.size.d + 6}`);
    svg.innerHTML = parts.map((p) => {
      const label = nameOf(p);
      const size = Math.min(1.5, Math.max(0.55, (p.w / Math.max(4, label.length)) * 1.5));
      const [cx, cy] = [p.x + p.w / 2, p.y + p.d / 2];
      return `<g class="part kind-${esc(p.kind)} ${isRoom(p) ? "is-room" : ""} ${wrong.has(p.id) ? "is-wrong" : ""} ${p.id === chosen ? "is-chosen" : ""}" data-part="${esc(p.id)}" tabindex="0" role="button" aria-pressed="${p.id === chosen}"
          aria-label="${esc(`${label}, ${titleOf(p.kind)}, ${metres(p.w)} by ${metres(p.d)} metres${p.seats ? `, ${p.seats} seats` : ""}${wrong.has(p.id) ? ", something is wrong" : ""}`)}">
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.d}" /><text x="${cx}" y="${cy}" font-size="${size}">${esc(label)}</text>
        ${isRoom(p) && p.w > 4 ? `<text class="part-size" x="${cx}" y="${cy + size * 1.1}" font-size="${size * 0.55}">${metres(p.w)} × ${metres(p.d)} m${p.seats > 1 ? `, ${p.seats}` : ""}</text>` : ""}
        ${p.doors.map((door) => { const [x1, y1, x2, y2] = doorEnds(p, door); return `<line class="${door.out ? "way-in" : "door"}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" />`; }).join("")}
        ${p.id === chosen ? [["W", p.x, cy], ["E", p.x + p.w, cy], ["N", cx, p.y], ["S", cx, p.y + p.d]].map(([side, x, y]) => `<circle class="handle" data-side="${side}" cx="${x}" cy="${y}" r="0.6" />`).join("") : ""}</g>`;
    }).join("");
  }
  const snap = (n) => Math.round(n / STEP) * STEP;
  let drag = null;
  const at = (e) => { const svg = $("designSvg"); const m = svg.getScreenCTM().inverse(); return new DOMPoint(e.clientX, e.clientY).matrixTransform(m); };
  $("designSvg").addEventListener("pointerdown", (e) => {
    const group = e.target.closest("[data-part]");
    if (!group || e.button) return;
    const side = e.target.dataset.side || "";
    if (chosen !== group.dataset.part) { chosen = group.dataset.part; show(); }
    const p = partOf(chosen);
    drag = { side, from: at(e), old: { x: p.x, y: p.y, w: p.w, d: p.d }, now: null };
    $("designSvg").setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  function moved(old, side, dx, dy) {
    const p = { ...old };
    const [right, low] = [old.x + old.w, old.y + old.d];
    if (!side) { p.x = Math.max(0, snap(old.x + dx)); p.y = Math.max(0, snap(old.y + dy)); if (Math.abs(p.x - old.x) < STEP) p.x = old.x; if (Math.abs(p.y - old.y) < STEP) p.y = old.y; }
    if (side === "E") p.w = Math.max(1, snap(right + dx) - old.x);
    if (side === "S") p.d = Math.max(1, snap(low + dy) - old.y);
    if (side === "W") { p.x = Math.min(right - 1, Math.max(0, snap(old.x + dx))); p.w = right - p.x; }
    if (side === "N") { p.y = Math.min(low - 1, Math.max(0, snap(old.y + dy))); p.d = low - p.y; }
    return Object.fromEntries(Object.entries(p).map(([k, v]) => [k, Math.round(v * 10) / 10]));
  }
  $("designSvg").addEventListener("pointermove", (e) => {
    if (!drag) return;
    const to = at(e);
    if (!drag.now && Math.hypot(to.x - drag.from.x, to.y - drag.from.y) < 0.3) return;
    drag.now = moved(drag.old, drag.side, to.x - drag.from.x, to.y - drag.from.y);
    const rect = $("designSvg").querySelector(".is-chosen rect");
    for (const [name, key] of [["x", "x"], ["y", "y"], ["width", "w"], ["height", "d"]]) rect?.setAttribute(name, drag.now[key]);
  });
  const isNew = (p, q) => ["x", "y", "w", "d"].some((k) => p[k] !== q[k]);
  const place = (box, side) => change([{ do: "place", id: chosen, ...box, neighbours: Boolean(side) && $("designNeighbours").checked }]).catch((err) => toast(err.message, true));
  $("designSvg").addEventListener("pointerup", () => {
    const { now, old, side } = drag || {};
    drag = null;
    if (now && isNew(now, old)) place(now, side);
  });
  $("designSvg").addEventListener("pointercancel", () => { drag = null; show(); });
  let sending = false; // one step after the other, also when a key is held
  $("designSvg").addEventListener("keydown", async (e) => {
    const id = e.target.dataset?.part;
    if (!id) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); chosen = id; show(); }
    const way = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] }[e.key];
    if (!way || id !== chosen) return;
    e.preventDefault();
    const p = partOf(id);
    const box = e.shiftKey ? { x: p.x, y: p.y, w: Math.max(1, p.w + way[0]), d: Math.max(1, p.d + way[1]) } : { x: Math.max(0, p.x + way[0]), y: Math.max(0, p.y + way[1]), w: p.w, d: p.d };
    if (sending || !isNew(box, p)) return;
    sending = true;
    await place(box, e.shiftKey ? "E" : "");
    sending = false;
    $("designSvg").querySelector(`[data-part="${CSS.escape(id)}"]`)?.focus();
  });

  // ---- 3D ---------------------------------------------------------------------------------------
  const COLORS = { corridor: [51, 65, 85], lobby: [71, 85, 105], stairs: [148, 163, 184], lift: [148, 163, 184], washroom: [14, 116, 144], wet_lab: [180, 83, 9], computer_lab: [124, 58, 237], auditorium: [190, 24, 93], library: [21, 128, 61], canteen: [194, 65, 12], office: [100, 116, 139] };
  let faces = []; // what is on the canvas, for pressing on it
  function drawSolid() {
    const canvas = $("designCanvas");
    const box = canvas.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    canvas.width = box.width * ratio;
    canvas.height = box.height * ratio;
    const g = canvas.getContext("2d");
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.clearRect(0, 0, box.width, box.height);
    const one = $("designOneFloor").checked;
    const high = plan.layout.storey;
    const lift = high * (1 + look.apart * 1.6);
    const { w, d } = plan.size;
    const floors = one ? 1 : plan.layout.floors;
    const tall = (floors - 1) * lift + high;
    const [cy, sy, cp, sp] = [Math.cos(look.yaw), Math.sin(look.yaw), Math.cos(look.pitch), Math.sin(look.pitch)];
    const reach = Math.hypot(w, d);
    const scale = Math.min(box.width / reach, box.height / (reach * sp + tall * cp)) * 0.92 * look.zoom;
    const depth = (x, y) => (x - w / 2) * sy + (y - d / 2) * cy;
    const flat = (x, y, z) => [box.width / 2 + ((x - w / 2) * cy - (y - d / 2) * sy) * scale, box.height / 2 + depth(x, y) * sp * scale - (z - tall / 2) * cp * scale];
    const area = (points, color) => { g.beginPath(); points.forEach(([x, y], n) => (n ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); g.fillStyle = color; g.fill(); g.stroke(); };
    const wrong = wrongParts();
    faces = [];
    for (let f = one ? floor : 1; f <= (one ? floor : plan.layout.floors); f += 1) {
      const z = one ? 0 : (f - 1) * lift;
      const parts = plan.layout.parts.filter((p) => p.floor === f).sort((a, b) => depth(a.x + a.w / 2, a.y + a.d / 2) - depth(b.x + b.w / 2, b.y + b.d / 2));
      for (const p of parts) {
        const walk = WALKS.includes(p.kind);
        const color = wrong.has(p.id) ? [220, 38, 38] : COLORS[p.kind] || [37, 99, 235];
        const tone = (k) => `rgb(${color.map((c) => Math.round(Math.min(255, c * k))).join()})`;
        const top = z + (walk ? 0.1 : high * 0.55);
        const corners = [[p.x, p.y], [p.x + p.w, p.y], [p.x + p.w, p.y + p.d], [p.x, p.y + p.d]];
        g.lineWidth = p.id === chosen ? 2.5 : 0.8;
        g.strokeStyle = p.id === chosen ? "#fde047" : "#020617";
        if (!walk) {
          for (let n = 0; n < 4; n += 1) {
            const [a, b] = [corners[n], corners[(n + 1) % 4]];
            const [nx, ny] = [[0, -1], [1, 0], [0, 1], [-1, 0]][n];
            if (nx * sy + ny * cy > 0) area([flat(...a, z), flat(...b, z), flat(...b, top), flat(...a, top)], tone(n % 2 ? 0.6 : 0.75));
          }
        }
        const roof = corners.map((c) => flat(...c, top));
        area(roof, tone(1));
        faces.push([p, roof]);
        g.strokeStyle = "#fb923c";
        g.lineWidth = 3;
        for (const door of p.doors) {
          const [x1, y1, x2, y2] = doorEnds(p, door);
          if (door.out) { g.strokeStyle = "#4ade80"; }
          const visible = { N: -cy, S: cy, W: -sy, E: sy }[door.side] > 0;
          if (visible || door.out) { g.beginPath(); g.moveTo(...flat(x1, y1, z + 0.1)); g.lineTo(...flat(x2, y2, z + 0.1)); g.stroke(); }
        }
        const wide = Math.hypot(roof[1][0] - roof[0][0], roof[1][1] - roof[0][1]);
        if (wide > 26 && !walk) {
          g.fillStyle = "#f8fafc";
          g.font = `${Math.min(13, Math.max(9, wide / 5))}px system-ui, sans-serif`;
          g.textAlign = "center";
          g.fillText(nameOf(p), (roof[0][0] + roof[2][0]) / 2, (roof[0][1] + roof[2][1]) / 2 + 4, wide);
        }
      }
    }
  }
  const inside = ([x, y], points) => points.reduce((is, [ax, ay], n) => { const [bx, by] = points[(n + 1) % points.length]; return (ay > y) !== (by > y) && x < ((bx - ax) * (y - ay)) / (by - ay) + ax ? !is : is; }, false);
  const canvas = $("designCanvas");
  let turning = null;
  canvas.addEventListener("pointerdown", (e) => { turning = { x: e.clientX, y: e.clientY, far: 0 }; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener("pointermove", (e) => {
    if (!turning) return;
    const [dx, dy] = [e.clientX - turning.x, e.clientY - turning.y];
    turning = { x: e.clientX, y: e.clientY, far: turning.far + Math.abs(dx) + Math.abs(dy) };
    turn(dx * 0.008, dy * 0.006);
  });
  canvas.addEventListener("pointerup", (e) => {
    const far = turning?.far ?? 9;
    turning = null;
    if (far > 5) return;
    const box = canvas.getBoundingClientRect();
    const hit = faces.findLast(([, points]) => inside([e.clientX - box.left, e.clientY - box.top], points));
    chosen = hit ? hit[0].id : "";
    if (hit) floor = hit[0].floor;
    show();
  });
  canvas.addEventListener("pointercancel", () => { turning = null; });
  function turn(yaw, pitch, zoom = 1) {
    look.yaw += yaw;
    look.pitch = Math.max(0.15, Math.min(1.5, look.pitch + pitch));
    look.zoom = Math.max(0.5, Math.min(5, look.zoom * zoom));
    drawSolid();
  }
  const MOVES = { left: [-0.2, 0], right: [0.2, 0], up: [0, 0.12], down: [0, -0.12], closer: [0, 0, 1.2], further: [0, 0, 1 / 1.2] };
  actions.designTurn = ({ move }) => { turn(...MOVES[move]); };
  canvas.addEventListener("keydown", (e) => {
    const move = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", "+": "closer", "=": "closer", "-": "further" }[e.key];
    if (move) { e.preventDefault(); turn(...MOVES[move]); }
  });
  ["designOneFloor", "designApart"].forEach((id) => $(id).addEventListener("input", () => { look.apart = Number($("designApart").value); drawSolid(); }));
  window.addEventListener("resize", () => { if (plan && solid && !$(TAB).classList.contains("hidden") && canvas.offsetWidth) drawSolid(); });

  // ---- the list of rooms, to draw it again ----------------------------------------------------------
  const wishLine = (r = {}) => `<tr class="wish-line"><td><input name="count" type="number" min="1" max="100" value="${esc(r.count || 1)}" aria-label="How many" /></td>
    <td><select name="kind" aria-label="Kind">${all.kinds.map((k) => `<option value="${k.kind}" ${k.kind === r.kind ? "selected" : ""}>${esc(k.title)}</option>`).join("")}</select></td>
    <td><input name="on" maxlength="60" value="${r.on === "each" ? "each" : esc((r.on || []).join(", "))}" placeholder="anywhere" aria-label="Floors: each, or numbers" /></td>
    <td><input name="seats" type="number" min="0" max="5000" value="${esc(r.seats || "")}" aria-label="Seats" /></td>
    <td><select name="near" aria-label="Next to"><option value="">–</option>${[["stairs", "Stairs"], ["lift", "Lift"], ["entrance", "Entrance"], ...all.kinds.map((k) => [k.kind, k.title])].map(([v, t]) => `<option value="${v}" ${v === r.near ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></td>
    <td class="tight"><button type="button" class="btn small" data-act="dropWish" aria-label="Remove this line">Remove</button></td></tr>`;
  function drawWishes() {
    const s = plan.spec;
    const own = Boolean(s) && !s.rooms.some((r) => r.given);
    $("designAgain").classList.toggle("hidden", !own);
    if (!own) return;
    const f = $("designWishes").elements;
    for (const name of ["floors", "stairs", "lifts", "entrances"]) f[name].value = s[name] ?? 0;
    f.capacity.value = s.capacity || "";
    f.accessible.checked = s.accessible;
    f.washrooms.checked = s.washrooms;
    $("wishLines").innerHTML = s.rooms.map(wishLine).join("");
  }
  actions.addWish = () => { $("wishLines").insertAdjacentHTML("beforeend", wishLine()); $("wishLines").lastElementChild.querySelector("input").focus(); };
  actions.dropWish = (_d, button) => { button.closest("tr").remove(); };
  onSubmit("designWishes", async (_values, form) => {
    const f = form.elements;
    const old = plan.spec;
    const rooms = [...document.querySelectorAll("#wishLines .wish-line")].map((line) => {
      const v = Object.fromEntries([...line.querySelectorAll("input, select")].map((i) => [i.name, i.value.trim()]));
      const on = /^(each|every|all)/i.test(v.on) ? "each" : (v.on.match(/\d+/g) || []).map(Number);
      const same = old.rooms.find((r) => r.kind === v.kind && r.w && r.d);
      return { kind: v.kind, count: Number(v.count) || 1, on: on.length ? on : null, seats: Number(v.seats) || 0, near: v.near, w: same?.w || 0, d: same?.d || 0 };
    });
    const number = (name) => Number(f[name].value) || 0;
    take(await send("POST", ofPlan("/again"), { version: plan.version, spec: { floors: number("floors") || 1, capacity: number("capacity"), stairs: number("stairs"), lifts: number("lifts"), entrances: number("entrances"), accessible: f.accessible.checked, washrooms: f.washrooms.checked, site: old.site, corridor: old.corridor, storey: old.storey, rooms } }));
    return "Drawn again. Undo brings the plan before back.";
  });

  // ---- files and publishing ------------------------------------------------------------------------------
  actions.designSave = ({ kind }) => download(ofPlan(`/plan.${kind}${kind === "svg" ? `?floor=${floor}` : ""}`), `plan.${kind}`);
  actions.publishDesign = async () => {
    const there = plan.published_version || plan.building_id;
    if (!await ask(`${there ? "Change" : "Add"} ${plan.name} in the campus?`, there ? "Rooms get the size, seats and names of this plan, and new rooms are added. No room is deleted." : `The building with its ${plural(plan.layout.floors, "floor")} and ${plural(plan.rooms, "room")} can be seen and booked from now on.`, "Publish")) return undefined;
    const done = await send("POST", ofPlan("/publish"), { version: plan.version });
    take(await api(ofPlan()));
    await changed();
    return `In the campus: ${plural(done.created, "new room")}, ${done.updated} updated.${done.not_in_plan.length ? ` Still there, but not in this plan: ${done.not_in_plan.slice(0, 6).join(", ")}. Delete them under Find your way if they are gone.` : ""}`;
  };
  actions.deleteDesign = async () => {
    if (!await ask(`Delete the plan of ${plan.name}?`, "The plan and all of its versions are gone. Rooms that are in the campus already stay there.", "Delete it")) return undefined;
    await api(ofPlan(), { method: "DELETE" });
    plan = null;
    await draw();
    return "Deleted.";
  };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { plan = null; chosen = ""; all = { plans: [], kinds: [], others: {}, note: "" }; });
})();
