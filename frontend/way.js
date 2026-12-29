/*
 * The plan of a building for everybody, flat and in 3D, with the way drawn into it: from an entrance, or from the door whose code was
 * scanned, to a room. And outside: which building is where from here. The position of the phone is worked with in this page alone; it
 * is never sent to OmniSpace.
 */
window.way = (() => {
  const { WALKS, SHAFTS, doorEnds } = planView;
  let shown = { building_id: "", model: null };
  let floor = 1;
  let solid = false;
  let goal = ""; // the room that is looked for
  let asked = ""; // the one that buildings.js named last
  let found = null; // the answer of the server for it
  const open = () => $("tab-wayfinding").classList.contains("active");
  const isRoom = (p) => !WALKS.includes(p.kind) && !SHAFTS.includes(p.kind);
  const roomPart = () => shown.model?.parts.find((p) => p.space_id && p.space_id === goal);
  const mine = () => found?.parts.find((p) => p.building_id === shown.building_id);
  const minutes = (n) => `about ${plural(n, "minute")}`;
  const far = (m) => (m < 950 ? `${Math.max(10, Math.round(m / 10) * 10)} m` : `${(m / 1000).toFixed(1)} km`);

  // ---- the plan -------------------------------------------------------------------------
  /** Called by buildings.js when another building is chosen, or its rooms have changed. */
  async function show(buildingId, target) {
    if (buildingId !== shown.building_id || target !== asked) [goal, asked] = [target, target]; // not when only something live has changed
    const got = await api(`/api/v1/buildings/${encodeURIComponent(buildingId)}/model?tenant_id=${here()}`);
    if (shown.building_id !== got.building_id) floor = 1;
    const same = shown.model && shown.building_id === got.building_id && JSON.stringify(shown.model) === JSON.stringify(got.model);
    if (!same) shown = got; // an unchanged plan stays the same object, so that the detailed 3D view does not build everything anew
    $("buildingPlan").classList.toggle("hidden", !got.model);
    $("noBuildingPlan").classList.toggle("hidden", Boolean(got.model));
    $("noBuildingPlan").textContent = may("tab-building-plans") ? "Nobody has published a plan of this building yet. Draw it under Plan a building; then everybody sees it here and finds the way inside."
      : "There is no plan of this building yet, so the way inside is only described in words.";
    fillStarts();
    await find();
  }
  function fillStarts() {
    const entrances = shown.model?.entrances || [];
    const at = roomById(window.doorScan.at());
    const ways = entrances.length > 1 ? [["", "the best entrance"], ...entrances.map((e) => [`in:${e.number}`, e.name])] : [["", "the entrance"]];
    fillSelect("wayFrom", [...(at ? [[at.space_id, `here, at the door of ${at.code}`]] : []), ...ways, ...state.data.spaces.map((s) => [s.space_id, `${s.code}, ${s.building_name}`])]);
    fillSelect("wayTo", [["", "Choose a room"], ...state.data.spaces.map((s) => [s.space_id, `${s.code}, ${s.building_name}`])]);
    $("wayTo").value = goal;
  }
  async function find() {
    found = goal ? await api(`/api/v1/way?${new URLSearchParams({ tenant_id: state.tenantId, to: goal, start: $("wayFrom").value, step_free: $("wayStepFree").checked })}`) : null;
    floor = mine()?.lines[0]?.floor || roomPart()?.floor || floor;
    draw();
  }
  function steps() {
    if (!found) return '<p class="muted">Choose a room above, or press one on the plan.</p>';
    const inside = (p) => `<li><strong>${esc(p.building)}</strong><ol>${p.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>${p.metres ? `<p class="muted small">${plural(p.metres, "metre")}, ${minutes(Math.max(1, Math.round(p.seconds / 60)))}</p>` : ""}</li>`;
    const out = found.outside;
    const outside = out ? `<li><strong>From ${esc(out.from)} to ${esc(out.to)}</strong><p>${out.minutes ? `On foot ${minutes(out.minutes)}.` : "Nobody has entered how far it is."}</p>${out.map_link ? `<a class="btn" target="_blank" rel="noopener" href="${esc(safeUrl(out.map_link))}">Show this part in Google Maps</a>` : ""}</li>` : "";
    return `<ul class="way-steps">${found.parts.map((p, n) => inside(p) + (n ? "" : outside)).join("")}</ul>`;
  }
  function draw() {
    fill("waySteps", steps());
    if (!shown.model) return;
    const { floors, size, parts, entrances } = shown.model;
    const lines = mine()?.lines || [];
    fill("wayFloors", floors.map((f) => `<button type="button" class="pill" data-act="wayFloor" data-floor="${f.number}" aria-pressed="${f.number === floor}">${esc(f.name)}${lines.some((l) => l.floor === f.number) ? " •" : ""}</button>`).join(""));
    document.querySelectorAll("#buildingPlan [data-view]").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.view === "3d") === solid)));
    $("waySvg").classList.toggle("hidden", solid);
    $("waySolid").classList.toggle("hidden", !solid);
    if (solid) return view.draw();
    const svg = $("waySvg");
    svg.setAttribute("viewBox", `-1.5 -2 ${size.w + 3} ${size.d + 4}`);
    fill(svg, parts.filter((p) => p.floor === floor).map((p) => {
      const label = p.code || p.name;
      const text = Math.min(1.5, Math.max(0.55, (p.w / Math.max(4, label.length)) * 1.5));
      const room = isRoom(p) && p.space_id;
      const live = room ? roomById(p.space_id)?.live_state : "";
      const words = { AVAILABLE: ", free now", BOOKED: ", in use now", OCCUPIED: ", in use now" }[live] || "";
      return `<g class="part kind-${esc(p.kind)} ${isRoom(p) ? "is-room" : ""} ${live === "AVAILABLE" ? "is-free" : ""} ${p.space_id && p.space_id === goal ? "is-chosen" : ""}" ${room ? `data-act="wayPart" data-id="${esc(p.space_id)}" tabindex="0" role="button" aria-label="${esc(`${label}, ${p.name}${words}. Show the way`)}"` : 'aria-hidden="true"'}>
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.d}" /><text x="${p.x + p.w / 2}" y="${p.y + p.d / 2}" font-size="${text}">${esc(label)}</text>
        ${p.doors.map((door) => { const [x1, y1, x2, y2] = doorEnds(p, door); return `<line class="${door.out ? "way-in" : "door"}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" />`; }).join("")}</g>`;
    }).join("") + entrances.filter((e) => e.floor === floor && entrances.length > 1).map((e) => `<circle class="entrance" cx="${e.x}" cy="${e.y}" r="0.9" /><text x="${e.x}" y="${e.y}" font-size="1.1">${e.number}</text>`).join("")
      + lines.filter((l) => l.floor === floor).map((l) => `<polyline class="way-line" points="${l.points.map((p) => p.join()).join(" ")}" /><circle class="way-start" cx="${l.points[0][0]}" cy="${l.points[0][1]}" r="0.6" />`).join(""));
    return undefined;
  }
  function choose(id) {
    if (id && roomById(id).building_id !== shown.building_id) return actions.showInBuilding({ id });
    goal = id;
    $("wayTo").value = id;
    return find();
  }
  const view = planView.both("way", () => ({
    parts: shown.model.parts, storey: shown.model.storey, floors: shown.model.floors.length, size: shown.model.size, title: state.data.buildings.find((b) => b.building_id === shown.building_id)?.name || "", only: $("wayOneFloor").checked ? floor : 0, floor, isFree: (p) => Boolean(p.space_id) && roomById(p.space_id)?.live_state === "AVAILABLE",
    chosen: roomPart()?.id || "", lines: mine()?.lines || [] }), (hit) => {
    if (hit) floor = hit.floor;
    if (hit?.space_id) choose(hit.space_id).catch((err) => toast(err.message, true));
    else draw();
  });
  actions.wayFloor = ({ floor: n }) => { floor = Number(n); view.open(); draw(); };
  actions.wayView = ({ view: v }) => { solid = v === "3d"; if (!solid) view.close(); draw(); };
  actions.wayTurn = ({ move }) => view.move(move);
  actions.wayPart = ({ id }) => choose(id);
  $("waySvg").addEventListener("keydown", (e) => {
    const part = e.target.closest?.("[data-act]");
    if (part && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); choose(part.dataset.id).catch((err) => toast(err.message, true)); }
  });
  onChange("wayTo", (id) => choose(id));
  onChange("wayFrom", () => find());
  onChange("wayStepFree", () => find());
  $("wayOneFloor").addEventListener("change", draw);
  window.addEventListener("resize", () => { if (shown.model && solid && open()) view.draw(); });

  // ---- outside: where am I? -----------------------------------------------------------------
  let watching = null;
  const R = 6371000;
  const rad = (deg) => (deg * Math.PI) / 180;
  function apart(a, b) { // metres and direction from a to b
    const [la, lb, dl] = [rad(a.latitude), rad(b.latitude), rad(b.longitude - a.longitude)];
    const h = Math.sin((lb - la) / 2) ** 2 + Math.cos(la) * Math.cos(lb) * Math.sin(dl / 2) ** 2;
    const angle = (Math.atan2(Math.sin(dl) * Math.cos(lb), Math.cos(la) * Math.sin(lb) - Math.sin(la) * Math.cos(lb) * Math.cos(dl)) * 180) / Math.PI;
    return { metres: 2 * R * Math.asin(Math.sqrt(h)), to: ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][Math.round(((angle + 360) % 360) / 45) % 8] };
  }
  function stop(text = "") {
    if (watching !== null) navigator.geolocation.clearWatch(watching);
    watching = null;
    $("btnWhereAmI").textContent = "Where am I?";
    fill("nearMe", text ? `<p class="muted">${esc(text)}</p>` : "");
  }
  function near({ coords }) {
    if (!open()) return stop();
    const known = state.data.buildings.filter((b) => typeof b.latitude === "number" && typeof b.longitude === "number");
    const list = known.map((b) => ({ b, ...apart(coords, b) })).sort((a, b) => a.metres - b.metres).slice(0, 5);
    fill("nearMe", `<ul class="rows">${list.map(({ b, metres, to }) => `<li><div><strong>${esc(b.name)}</strong><div class="muted">${metres <= Math.max(35, coords.accuracy) ? "You are at it" : `${far(metres)} to the ${to}`}</div></div>
      <span class="inline-actions"><a class="btn small" target="_blank" rel="noopener" href="${esc(`https://www.google.com/maps/dir/?api=1&destination=${b.latitude},${b.longitude}&travelmode=walking`)}">Go there</a>
      <button type="button" class="btn small" data-act="chooseBuilding" data-id="${esc(b.building_id)}">Look inside</button></span></li>`).join("")}</ul>
      <p class="muted small">Your phone knows the place to about ${plural(Math.round(coords.accuracy), "metre")}. Inside a building that is not enough: scan the code at a door, then the way begins there. Your position stays on this device.</p>`);
    return undefined;
  }
  const refused = (err) => stop(err.code === 1 ? "Your browser did not allow it. You can allow the location for this page in its settings." : "Your device does not know where it is just now. Try again outside.");
  function position() {
    if (!navigator.geolocation) throw new Error("This browser cannot say where you are.");
    return new Promise((done, fail) => { navigator.geolocation.getCurrentPosition((p) => done(p.coords), (err) => fail(new Error(err.code === 1 ? "Your browser did not allow it. You can allow the location for this page in its settings." : "Your device does not know where it is just now. Try again outside.")), { enableHighAccuracy: true, timeout: 20000, maximumAge: 5000 }); });
  }
  actions.whereAmI = () => {
    if (watching !== null) return stop();
    if (!navigator.geolocation) throw new Error("This browser cannot say where you are.");
    if (!state.data.buildings.some((b) => typeof b.latitude === "number")) return stop("No building has a map position yet. An admin can enter it under Manage this building.");
    fill("nearMe", '<p class="muted">Looking for your position...</p>');
    $("btnWhereAmI").textContent = "Stop";
    watching = navigator.geolocation.watchPosition(near, refused, { enableHighAccuracy: true, timeout: 20000, maximumAge: 5000 });
    return undefined;
  };
  actions.positionHere = async () => { // for the admin who stands at the entrance
    const c = await position();
    document.querySelector("dialog.window [name=position]").value = `${c.latitude.toFixed(6)}, ${c.longitude.toFixed(6)}`;
    return `Entered, to about ${plural(Math.round(c.accuracy), "metre")}. Save it when that is close enough.`;
  };
  document.addEventListener("institution-changed", () => { stop(); shown = { building_id: "", model: null }; goal = ""; asked = ""; found = null; solid = false; });
  return { show };
})();
