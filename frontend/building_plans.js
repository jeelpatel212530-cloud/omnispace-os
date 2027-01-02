/*
 * Plans of buildings: from a description to a drawing that can be changed by hand, flat or in 3D, and then into the campus.
 * The server reads, draws and checks (backend/building_plans.py). The flat plan is SVG, so every room is an element that can be
 * reached with the keyboard; the 3D view is in plan_view.js.
 */
(() => {
  const TAB = "tab-building-plans";
  const { WALKS, SHAFTS, doorEnds } = planView;
  const STEP = 0.5; // metres that dragging and the arrow keys move
  let all = { plans: [], kinds: [], others: {}, note: "", sees: {} };
  let plan = null;
  let floor = 1;
  let chosen = ""; // the id of a part
  let solid = false; // 3D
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
    const { own, outside } = all.sees || {};
    $("designSees").textContent = own ? `Names and numbers are read on this server. Those that are hard to read are read once more by ${own}, the AI model of your institution. The picture stays with you.`
      : `Names and numbers are read on this server, and the picture stays here. What cannot be read is marked, and you fill it in${outside ? ", or you allow the service below to read it" : ""}.`;
    $("designOutsideBox").classList.toggle("hidden", Boolean(own) || !outside);
    $("designOutside").checked = false;
    $("designOutsideText").textContent = `Send this one drawing to ${outside || ""}, outside of your institution, so that it reads the names. Leave it empty if the plan is confidential.`;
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
    $("designPlan").querySelectorAll(".form-msg").forEach((m) => m.remove()); // they were about the last plan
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

  // ---- from a drawing: the plan is there at once, then a model reads the names in the picture, some rooms at a time --------
  let mayGoOutside = ""; // the plan whose drawing somebody has allowed to be sent to a service outside
  onSubmit("designDrawing", async (f, form) => {
    const file = $("designDrawingFile").files[0];
    if (!file) throw new Error("Choose the floor plan first.");
    if (file.size > 10e6) throw new Error("This file is too large. At most 10 MB, please.");
    say(form, "Looking for the walls. This takes up to a minute.");
    const outside = $("designOutside").checked && !$("designOutsideBox").classList.contains("hidden");
    const next = await send("POST", address("/drawing"), { filename: file.name, file_base64: await readFile(file, "readAsDataURL"), length: Number(f.length) || 0, outside });
    form.reset();
    mayGoOutside = outside ? next.plan_id : "";
    await open(Promise.resolve(next));
    if ((all.sees.own || outside) && left()) readNames().catch((err) => toast(err.message, true));
    return `${plural(next.rooms, "room")} found. Compare them with the drawing.`;
  });
  const left = () => Object.values(plan?.to_ask || {}).reduce((sum, n) => sum + n, 0);
  let reading = "";
  async function readNames() {
    const id = plan.plan_id;
    if (reading) return "";
    reading = id;
    try {
      while (plan?.plan_id === id && left()) {
        drawUnsure();
        const [n] = Object.entries(plan.to_ask).find(([, some]) => some);
        const before = left();
        try {
          const next = await send("POST", address(`/${encodeURIComponent(id)}/names`), { version: plan.version, floor: Number(n), outside: mayGoOutside === id });
          if (plan?.plan_id !== id) return "";
          take(next);
        } catch (err) {
          if (err.status !== 409 || plan?.plan_id !== id) throw err;
          const now = await api(ofPlan()); // somebody has changed the plan meanwhile: go on from there
          const same = now.version === plan.version;
          take(now);
          if (same) throw err;
          continue;
        }
        if (left() >= before) break;
      }
    } finally {
      reading = "";
      if (plan?.plan_id === id) drawUnsure();
    }
    return "The names are read. Compare them with the drawing.";
  }
  actions.readNames = async () => {
    if (!all.sees.own && mayGoOutside !== plan.plan_id) {
      if (!await ask(`Send this drawing to ${all.sees.outside}?`, "The picture of the floor plan leaves your institution, so that a language model there reads the names of the rooms. Only this drawing is sent.", "Send it")) return undefined;
      mayGoOutside = plan.plan_id;
    }
    return readNames();
  };
  const unsure = () => plan.layout.parts.filter((p) => p.unsure?.length);
  function drawUnsure() {
    const from = Boolean(plan.drawing);
    $("designFromDrawing").classList.toggle("hidden", !from);
    if (!from) return;
    const n = unsure().length;
    $("designUnsure").textContent = reading === plan.plan_id && left() ? `Reading the names in the picture, ${plural(left(), "room")} left. You can go on meanwhile.`
      : n ? `${plural(n, "place")} to look at: something was guessed there. They have a dashed edge.` : "Everything has been looked at.";
    $("designNextUnsure").classList.toggle("hidden", !n);
    $("designReadNames").classList.toggle("hidden", !left() || Boolean(reading) || !(all.sees.own || all.sees.outside));
    $("designSizeGuessed").classList.toggle("hidden", !plan.size_guessed);
    if (document.activeElement !== $("designScale").elements.w) $("designScale").elements.w.value = metres(plan.size.w);
  }
  actions.nextUnsure = () => {
    const some = unsure();
    const p = some[(some.findIndex((one) => one.id === chosen) + 1) % some.length];
    chosen = p.id;
    floor = p.floor;
    solid = false;
    show();
    $("designChosen").scrollIntoView({ block: "nearest" });
  };
  actions.partIsRight = async () => { await change([{ do: "set", id: chosen }]); const n = unsure().length; if (n) actions.nextUnsure(); };
  onSubmit("designScale", async (f) => { await change([{ do: "scale", w: Number(f.w) }]); return "Every room has its new size now."; });
  $("designUnder").addEventListener("change", () => drawFlat());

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
    drawUnsure();
    $("designNotice").textContent = plan.drawing ? `Read from ${plan.drawing} by a program, which makes mistakes. Nothing of it is in the campus before you have compared it with the drawing.`
      : "A first idea, not an architect's plan. Nobody has checked it against building, fire, structural or accessibility rules. Before anybody builds, an architect and the authority have to.";
    const wrong = plan.problems.filter((p) => p.wrong).length;
    $("designChecks").textContent = wrong ? `${plural(wrong, "thing")} to correct before this can be published` : plan.drawing ? "Nothing overlaps, and every room has a number of its own" : "Nothing overlaps, every room has a door and enough space";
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
  actions.designFloor = ({ floor: n }) => { floor = Number(n); chosen = ""; solidView.open(); show(); };
  actions.designView = ({ view }) => { solid = view === "3d"; if (!solid) solidView.close(); show(); };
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
    const built = Boolean(plan.drawing);
    const guessed = (p.unsure || []).map((u) => ({ kind: "what it is", code: "its number", seats: "its seats", shape: "its shape, because it has more corners than a rectangle", words: "what is written in it: read twice, and it was not the same both times" })[u]);
    const kinds = [...all.kinds.map((k) => [k.kind, k.title]), ...(built ? Object.entries(all.others) : [])].map(([k, t]) => `<option value="${k}" ${k === p.kind ? "selected" : ""}>${esc(t)}</option>`).join("");
    fill("designChosen", `<h3>${esc(nameOf(p))}</h3>${guessed.length ? `<p><span class="badge WARNING">Guessed</span> ${esc(guessed.join(", "))}. <button type="button" class="btn small" data-act="partIsRight">It is right</button></p>` : ""}<form id="designPartForm" class="form-grid">
      ${room ? `<label>Code <input name="code" maxlength="20" value="${esc(p.code)}" required /></label><label>Name <input name="name" maxlength="100" value="${esc(p.name)}" /></label>
        <label>Kind <select name="kind">${kinds}</select></label>
        <label>Seats <input name="seats" type="number" min="0" max="5000" value="${p.seats}" required /></label><label class="full">Department <input name="department" maxlength="80" value="${esc(p.department || "")}" /></label>` : `${built ? `<label class="full">Kind <select name="kind">${kinds}</select></label>` : ""}<p class="muted full">${p.shaft ? "It stands at the same place on every floor, so a change counts for all of them." : "Rooms need a door to a corridor or an entrance hall."}</p>`}
      ${[["x", "From the left, metres"], ["y", "From the top, metres"], ["w", "Width, metres"], ["d", "Depth, metres"]].map(([k, t]) => `<label>${t} <input name="${k}" type="number" step="0.1" min="${k === "x" || k === "y" ? 0 : 1}" max="250" value="${metres(p[k])}" required /></label>`).join("")}
      ${room ? `<label>Door in the wall <select name="side">${[["N", "above"], ["S", "below"], ["W", "on the left"], ["E", "on the right"]].map(([v, t]) => `<option value="${v}" ${door?.side === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <label>Door, metres from the left or upper corner <input name="at" type="number" step="0.1" min="0" value="${door ? metres(door.at) : ""}" /></label>` : ""}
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
    if (!isRoom(p) && f.kind && f.kind.value !== p.kind) does.push({ do: "set", id: p.id, kind: f.kind.value });
    if (isRoom(p)) {
      const says = { code: f.code.value, name: f.name.value, kind: f.kind.value, seats: Number(f.seats.value), department: f.department.value };
      const words = Object.fromEntries(Object.entries(says).filter(([k, v]) => v !== (p[k] ?? "")));
      if (Object.keys(words).length) does.push({ do: "set", id: p.id, ...words });
      const door = p.doors[0];
      if (f.at.value !== "" && (f.side.value !== door?.side || Number(f.at.value) !== door?.at)) does.push({ do: "door", id: p.id, side: f.side.value, at: Number(f.at.value) });
    }
    if (p.unsure?.length && !does.some((d) => d.do === "set")) does.push({ do: "set", id: p.id }); // saved as it is: somebody has looked at it
    if (!does.length) return;
    try { await change(does); } catch (err) { toast(err.message, true); }
  });
  actions.dropPart = async () => { const id = chosen; chosen = ""; await change([{ do: "remove", id }]); return "Removed. Undo brings it back."; };

  // ---- the flat plan --------------------------------------------------------------------------
  const wrongParts = () => new Set(plan.problems.filter((p) => p.wrong).flatMap((p) => p.parts));
  const hold = (id) => $("designSvg").querySelector(`[data-part="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
  function drawFlat() {
    const svg = $("designSvg");
    const wrong = wrongParts();
    const parts = plan.layout.parts.filter((p) => p.floor === floor).sort((a, b) => (a.id === chosen) - (b.id === chosen));
    const held = svg.contains(document.activeElement) ? document.activeElement.dataset.part : ""; // a key that comes next must not get lost
    svg.setAttribute("viewBox", `-1.5 -1.5 ${plan.size.w + 3} ${plan.size.d + 6}`);
    const under = plan.drawing && plan.pictures.includes(floor) && $("designUnder").checked ? plan.layout.pictures?.[floor] : null;
    svg.classList.toggle("has-drawing", Boolean(under));
    svg.innerHTML = (under ? `<image class="under" href="${esc(ofPlan(`/drawing.jpg?floor=${floor}`))}" x="${under.x}" y="${under.y}" width="${under.w}" height="${under.h}" preserveAspectRatio="none" />` : "") + parts.map((p) => {
      const label = nameOf(p);
      const size = Math.min(1.5, Math.max(0.3, Math.min((p.w / Math.max(4, label.length)) * 1.5, p.d * 0.6)));
      const [cx, cy] = [p.x + p.w / 2, p.y + p.d / 2];
      const below = `${metres(p.w)} × ${metres(p.d)} m${p.seats > 1 ? `, ${p.seats}` : ""}`;
      const sized = isRoom(p) && p.w > 4 && p.d > size * 2.1; // both lines fit between the walls
      return `<g class="part kind-${esc(p.kind)} ${isRoom(p) ? "is-room" : ""} ${wrong.has(p.id) ? "is-wrong" : ""} ${p.unsure?.length ? "is-unsure" : ""} ${p.id === chosen ? "is-chosen" : ""}" data-part="${esc(p.id)}" tabindex="0" role="button" aria-pressed="${p.id === chosen}"
          aria-label="${esc(`${label}, ${titleOf(p.kind)}, ${metres(p.w)} by ${metres(p.d)} metres${p.seats ? `, ${p.seats} seats` : ""}${wrong.has(p.id) ? ", something is wrong" : ""}${p.unsure?.length ? ", guessed" : ""}`)}">
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.d}" /><text x="${cx}" y="${sized ? cy - size * 0.35 : cy}" font-size="${size}">${esc(label)}</text>
        ${sized ? `<text class="part-size" x="${cx}" y="${cy + size * 0.65}" font-size="${Math.min(size * 0.55, (p.w * 1.45) / below.length)}">${below}</text>` : ""}
        ${p.doors.map((door) => { const [x1, y1, x2, y2] = doorEnds(p, door); return `<line class="${door.out ? "way-in" : door.open ? "gap" : "door"}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" />`; }).join("")}
        ${p.id === chosen ? [["W", p.x, cy], ["E", p.x + p.w, cy], ["N", cx, p.y], ["S", cx, p.y + p.d]].map(([side, x, y]) => `<circle class="handle" data-side="${side}" cx="${x}" cy="${y}" r="0.6" />`).join("") : ""}</g>`;
    }).join("");
    if (held) hold(held);
  }
  const snap = (n) => Math.round(n / STEP) * STEP;
  let drag = null;
  const at = (e) => { const svg = $("designSvg"); const m = svg.getScreenCTM().inverse(); return new DOMPoint(e.clientX, e.clientY).matrixTransform(m); };
  $("designSvg").addEventListener("pointerdown", (e) => {
    const group = e.target.closest("[data-part]");
    if (!group || e.button) return;
    const side = e.target.dataset.side || "";
    if (chosen !== group.dataset.part) { chosen = group.dataset.part; show(); }
    hold(chosen); // so that the arrow keys go on from here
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
  let sending = false; // one step after the other. What is pressed meanwhile goes together into the next one
  let pressed = null;
  $("designSvg").addEventListener("keydown", async (e) => {
    const id = e.target.dataset?.part;
    if (!id) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); chosen = id; show(); }
    const way = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] }[e.key];
    if (!way || id !== chosen) return;
    e.preventDefault();
    const more = pressed?.size === e.shiftKey ? pressed : { size: e.shiftKey, x: 0, y: 0 };
    pressed = { ...more, x: more.x + way[0], y: more.y + way[1] };
    if (sending) return;
    sending = true;
    try {
      while (pressed && chosen === id) {
        const [{ size, x, y }, p] = [pressed, partOf(id)];
        pressed = null;
        const box = size ? { x: p.x, y: p.y, w: Math.max(1, p.w + x), d: Math.max(1, p.d + y) } : { x: Math.max(0, p.x + x), y: Math.max(0, p.y + y), w: p.w, d: p.d };
        if (isNew(box, p)) await place(box, size ? "E" : "");
      }
    } finally {
      pressed = null;
      sending = false;
    }
  });

  // ---- 3D ---------------------------------------------------------------------------------------
  const solidView = planView.both("design", () => {
    const wrong = wrongParts();
    return { parts: plan.layout.parts, storey: plan.layout.storey, floors: plan.layout.floors, size: plan.size, title: plan.name, only: $("designOneFloor").checked ? floor : 0, floor, chosen, isWrong: (p) => wrong.has(p.id) };
  }, (hit) => {
    chosen = hit ? hit.id : "";
    if (hit) floor = hit.floor;
    show();
  });
  const drawSolid = () => solidView.draw();
  actions.designTurn = ({ move }) => solidView.move(move);
  ["designOneFloor", "designApart"].forEach((id) => $(id).addEventListener("input", () => { solidView.look.apart = Number($("designApart").value); drawSolid(); }));
  window.addEventListener("resize", () => { if (plan && solid && !$(TAB).classList.contains("hidden") && $("designSolid").offsetWidth) drawSolid(); });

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
    const into = async (more = {}) => {
      const done = await send("POST", ofPlan("/publish"), { version: plan.version, ...more });
      take(await api(ofPlan()));
      await changed();
      return `In the campus: ${plural(done.created, "new room")}, ${done.updated} updated.${done.not_in_plan.length ? ` Still there, but not in this plan: ${done.not_in_plan.slice(0, 6).join(", ")}. Delete them under Find your way if they are gone.` : ""}`;
    };
    if (plan.size_guessed) { $("designScale").elements.w.focus(); throw new Error("The size of this building was only guessed. Set its real length first. If the length there is right already, press Set it."); }
    if (plan.drawing) {
      const n = unsure().length;
      askForm(`${there ? `Change ${plan.name} in` : `Add ${plan.name} to`} the campus?`, `<p class="full">${there ? "Rooms get the size, seats and names of this plan, and new rooms are added. No room is deleted." : `The building with its ${plural(plan.layout.floors, "floor")} and ${plural(plan.rooms, "room")} can be seen and booked from now on.`}</p>
        ${n ? `<p class="full"><span class="badge WARNING">Guessed</span> Nobody has looked at ${n} of its ${plural(plan.layout.parts.length, "place")} yet: rooms, corridors and stairs.</p>` : ""}<label class="check full"><input type="checkbox" name="compared" required /> I have compared this plan with the drawing</label>`, "Publish", () => into({ compared: true }));
      return undefined;
    }
    if (!await ask(`${there ? `Change ${plan.name} in` : `Add ${plan.name} to`} the campus?`, there ? "Rooms get the size, seats and names of this plan, and new rooms are added. No room is deleted." : `The building with its ${plural(plan.layout.floors, "floor")} and ${plural(plan.rooms, "room")} can be seen and booked from now on.`, "Publish")) return undefined;
    return into();
  };
  actions.deleteDesign = async () => {
    if (!await ask(`Delete the plan of ${plan.name}?`, "The plan and all of its versions are gone. Rooms that are in the campus already stay there.", "Delete it")) return undefined;
    await api(ofPlan(), { method: "DELETE" });
    plan = null;
    await draw();
    return "Deleted.";
  };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { plan = null; chosen = ""; all = { plans: [], kinds: [], others: {}, note: "", sees: {} }; });
})();
