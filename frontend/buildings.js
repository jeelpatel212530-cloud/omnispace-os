/*
 * Find your way: buildings, their entrance and map links, where each room is, and for those who may, changing
 * buildings and rooms. The plan and the way inside are in way.js.
 */
(() => {
  const TAB = "tab-wayfinding";
  let chosen = ""; // building
  let drawn = ""; // the one whose rooms are on the page; until the answer for another one is there, nobody can open a room of this one by mistake
  function waiting(yes) {
    $("buildingCard").inert = yes;
    $("buildingCard").setAttribute("aria-busy", String(yes));
  }
  let target = ""; // the room somebody is looking for

  const MAPS = {
    google_maps_walking: "Google Maps, on foot", google_maps_driving: "Google Maps, by car", google_maps_transit: "Google Maps, by bus or train",
    apple_maps: "Apple Maps, on foot", apple_maps_driving: "Apple Maps, by car", waze: "Waze", openstreetmap: "OpenStreetMap", geo_uri: "The map app of this phone",
  };
  const mapLinks = (links) => (links
    ? `<div class="link-grid">${Object.entries(MAPS).filter(([k]) => links[k]).map(([k, name]) => `<a class="btn" target="_blank" rel="noopener" href="${esc(safeUrl(links[k]))}">${name}</a>`).join("")}</div>`
    : '<p class="muted">There is no map position for this building yet.</p>');

  // ---- how to get to a room -----------------------------------------------
  async function directions(id) {
    const n = await api(`/api/v1/spaces/${encodeURIComponent(id)}/navigation?tenant_id=${here()}`);
    openDialog(`<h2>How to get to ${esc(n.code)}</h2><p class="lead">${esc(n.step_by_step)}</p>
      <dl class="facts">${n.address ? `<dt>Address</dt><dd>${esc(n.address)}</dd>` : ""}${n.accessibility_notes ? `<dt>Step-free access</dt><dd>${esc(n.accessibility_notes)}</dd>` : ""}</dl>
      ${mapLinks(n.navigation_links)}
      <div class="inline-actions"><button type="button" class="btn primary" data-act="showInBuilding" data-id="${esc(id)}" data-close>Show the way in the building</button>
      <button type="button" class="btn" data-act="openRoom" data-id="${esc(id)}" data-close>See when it is free</button>
      <button type="button" class="btn" data-act="copy" data-text="${esc([n.step_by_step, n.address].filter(Boolean).join(" "))}">Copy the directions</button>
      <button type="button" class="btn" data-close>Close</button></div>`, `How to get to ${n.code}`);
  }
  actions.directions = ({ id }) => directions(id);
  window.openNavModalForRoom = (id) => directions(id).catch((err) => toast(err.message, true));
  actions.showInBuilding = ({ id }) => {
    chosen = roomById(id).building_id;
    target = id;
    openSection(TAB);
  };

  // ---- the section ----------------------------------------------------------
  async function draw() {
    const { buildings, spaces } = state.data;
    if (!buildingById(chosen)) { chosen = buildings[0]?.building_id || ""; target = ""; }
    const [places, houses] = [buildings.filter((b) => b.place), buildings.filter((b) => !b.place)];
    $("otherPlaces").classList.toggle("hidden", !places.length);
    fill("placeStrip", places.map((b) => `<button type="button" class="bldg-card" data-act="chooseBuilding" data-id="${esc(b.building_id)}" aria-pressed="${b.building_id === chosen}">
      <strong>${esc(b.name)}</strong><span class="muted">${esc(window.places.words(b))}</span></button>`).join(""));
    fill("wayfindingBuildingStrip", houses.map((b) => {
      const rooms = spaces.filter((s) => s.building_id === b.building_id);
      return `<button type="button" class="bldg-card" data-act="chooseBuilding" data-id="${esc(b.building_id)}" aria-pressed="${b.building_id === chosen}">
        <strong>${esc(b.name)}</strong><span class="muted">${rooms.length ? `${rooms.filter((s) => s.live_state === "AVAILABLE").length} of ${plural(rooms.length, "room")} free` : "No rooms yet"}</span></button>`;
    }).join(""));
    $("buildingCard").classList.toggle("hidden", !chosen);
    drawSearch();
    drawManage();
    if (!chosen) return;
    waiting(drawn !== chosen);
    $("wayfindingBldgTitle").textContent = drawn === chosen ? buildingById(chosen).name : `${buildingById(chosen).name}, one moment …`;
    const b = await api(`/api/v1/buildings/${encodeURIComponent(chosen)}/wayfinding?tenant_id=${here()}`);
    if (b.building.building_id !== chosen) return;
    const { place } = b;
    $("wayInsideCard").classList.toggle("hidden", place.outdoor);
    $("roomsHere").classList.toggle("hidden", place.is_place && !b.corridor_rooms.length);
    $("roomsHere").querySelector("h3").textContent = place.is_place ? "What is in it" : "Its rooms";
    if (drawn !== chosen) drawn = ""; // from here on the page belongs to neither, until all of it is there
    if (!place.outdoor) await window.way.show(chosen, target);
    if (b.building.building_id !== chosen) return; // another one was chosen meanwhile
    $("wayfindingBldgTitle").textContent = b.building.name;
    fill("wayfindingMetaBox", `${tagList(b.building.labels)}<dl class="facts">${place.is_place ? `
      <dt>What it is</dt><dd>${esc(place.title)}${place.holds ? `, for ${esc(place.holds)}` : ""}</dd>
      <dt>Open</dt><dd>${place.hours ? `${esc(place.hours)} <span class="badge ${place.open_now ? "AVAILABLE" : "plain"}">${place.open_now ? "Open now" : "Closed now"}</span>` : "Not entered yet"}</dd>` : ""}
      <dt>Address</dt><dd>${esc(b.building.address || "Not entered yet")}</dd>${b.building.department ? `
      <dt>Department</dt><dd>${esc(b.building.department)}</dd>` : ""}
      <dt>Entrance</dt><dd>${esc(b.building.entrance_landmark || "Not entered yet")}</dd>
      <dt>Step-free access</dt><dd>${esc(b.building.accessibility_notes || "Not entered yet. Please ask before you rely on it.")}</dd></dl>${mapLinks(b.navigation_links)}`);
    fill("corridorMap", [...groupBy(b.corridor_rooms, (r) => r.floor_name)].map(([floor, rooms]) => {
      const known = rooms.every((r) => r.corridor_side);
      const side = (name) => rooms.filter((r) => r.corridor_side === name).map(roomDoor).join("");
      return `<h3>${esc(floor)}</h3>${known
        ? `<div class="corridor"><ol><li class="muted">On the left</li>${side("LEFT")}</ol><ol><li class="muted">On the right</li>${side("RIGHT")}</ol></div>`
        : `<ol class="doors">${rooms.map(roomDoor).join("")}</ol>`}`;
    }).join("") || '<p class="muted">This building has no rooms yet.</p>');
    fill("wayfindingTransitList", b.inter_building_transit.length ? `<h3>On foot from here</h3><ul class="rows">${b.inter_building_transit.map((t) => `<li><span>${esc(t.to_building_name)}</span><span class="muted">about ${plural(t.walk_time_mins, "minute")}</span></li>`).join("")}</ul>` : "");
    drawn = chosen;
    waiting(false);
  }

  const roomDoor = (r) => `<li><button type="button" class="room ${esc(r.live_state)}" data-act="directions" data-id="${esc(r.space_id)}" ${r.space_id === target ? 'aria-current="true"' : ""}>
    <strong>${esc(r.code)}</strong><span class="room-name">${esc(r.name)}</span>${r.door_order ? `<span class="room-seats">door ${esc(r.door_order)}</span>` : ""}</button></li>`;

  function drawSearch() {
    const text = $("wayfindingRoomSearch").value.trim().toLowerCase();
    const hits = text ? state.data.spaces.filter((s) => `${s.code} ${s.name} ${s.building_name} ${(s.labels || []).join(" ")}`.toLowerCase().includes(text)).slice(0, 12) : [];
    const found = text ? state.data.buildings.filter((b) => `${b.name} ${b.place?.title || ""} ${(b.labels || []).join(" ")}`.toLowerCase().includes(text)).slice(0, 6) : [];
    fill("wayfindingRoomResults", !text ? "" : found.map((b) => `<li><div><strong>${esc(b.name)}</strong><div class="muted">${esc([b.place ? window.places.words(b) : "Building", ...(b.labels || [])].join(" · "))}</div></div>
      <button type="button" class="btn" data-act="showPlace" data-id="${esc(b.building_id)}">Show it</button></li>`).join("") + hits.map((s) => `<li><div><strong>${esc(s.code)}</strong> ${esc(s.name)} ${roomStateBadge(s.live_state)}<div class="muted">${esc(s.building_name)}, ${esc(s.floor_name)}</div></div>
      <button type="button" class="btn" data-act="directions" data-id="${esc(s.space_id)}">How to get there</button></li>`).join("") || (found.length ? "" : '<li class="muted">No room or place has this code or name.</li>'));
  }
  actions.showPlace = ({ id }) => { chosen = id; target = ""; return openSection(TAB); };
  $("wayfindingRoomSearch").addEventListener("input", drawSearch);
  actions.chooseBuilding = ({ id }) => { chosen = id; target = ""; return draw(); };

  // ---- changing buildings and rooms ---------------------------------------------
  const MODES = { BASELINE_ONLY: "only write it down", SHADOW_RECOMMEND: "mark it as empty", ACTIVE_RELEASE: "free it automatically" };
  const ROOM_TYPES = [
    ["ROOM", "Rooms", { classroom: "Classroom", seminar_room: "Seminar room", lecture_hall: "Lecture hall", computer_lab: "Computer lab", wet_lab: "Wet lab", study_room: "Study room", boardroom: "Meeting room", auditorium: "Auditorium", exam_hall: "Examination hall", library: "Library", office: "Office", canteen: "Canteen", guest_room: "Guest room", hostel_room: "Hostel room", washroom: "Washroom", icu: "Intensive care bay", operating_theatre: "Operating theatre", flat_unit: "Flat" }],
    ["ROOM", "Sport and events", { sports_court: "Sports court", playing_field: "Playing field", swimming_pool: "Swimming pool", gym: "Gym", open_air_stage: "Open-air stage", event_lawn: "Lawn or square" }],
    ["STORAGE", "Stores", { storage_room: "Store room", cold_storage: "Cold store", archive_vault: "Archive", equipment_store: "Equipment store", pharmacy_store: "Pharmacy store", janitor_closet: "Cleaning cupboard" }],
    ["UTILITY", "Technical rooms", { electrical_room: "Electrical room", hvac_ahu: "Air conditioning plant", ups_battery: "Battery room", fire_pump_room: "Fire pump room", water_utility: "Water room", telecom_idf: "Network cupboard" }],
  ];
  const EQUIPMENT = { projector: "Projector", smartboard: "Smartboard", av_mic: "Microphone", workstations: "Computers", exam_desks: "Exam desks", lab_apparatus: "Lab equipment", fume_hood: "Fume hood", video_call: "Video calls", air_conditioning: "Air conditioning" };
  const categoryOf = (type) => ROOM_TYPES.find(([, , types]) => type in types)?.[0] || "ROOM";
  const typeSelect = (current) => `<select name="space_type">${ROOM_TYPES.map(([, title, types]) => `<optgroup label="${title}">${Object.entries(types).map(([v, t]) => `<option value="${v}" ${v === current ? "selected" : ""}>${t}</option>`).join("")}</optgroup>`).join("")}
    ${current && !ROOM_TYPES.some(([, , types]) => current in types) ? `<option value="${esc(current)}" selected>${esc(words(current))}</option>` : ""}</select>`;
  const floorOf = (sp) => state.data.floors.find((f) => f.floor_id === sp.floor_id)?.level ?? 1;

  function drawManage() {
    const b = buildingById(chosen);
    if (!b) return fill("manageBuilding", "");
    const rooms = state.data.spaces.filter((s) => s.building_id === chosen);
    const floors = state.data.floors.filter((f) => f.building_id === chosen).map((f) => f.floor_id);
    const wings = state.data.zones.filter((z) => floors.includes(z.floor_id));
    fill("manageBuilding", `
      ${may("editCampus") ? `<div class="inline-actions"><button type="button" class="btn" data-act="editBuilding" data-id="${esc(chosen)}">Change ${esc(b.name)}</button>
        <button type="button" class="btn danger" data-act="deleteBuilding" data-id="${esc(chosen)}">Delete ${esc(b.name)}</button></div>` : ""}
      ${may("buildingMode") ? `<label>When a booked room here stays empty <select id="bldgModeSelect" data-id="${esc(chosen)}">${Object.entries(MODES).map(([v, t]) => `<option value="${v}" ${v === b.operational_mode ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <div class="inline-actions"><button type="button" class="btn small" data-act="modeForAll">Do the same in all buildings</button></div>
        <p class="muted">Automatically means: 15 minutes after the class began, and only if a sensor in the room saw nobody, or if this class always checks in and today did not. The teacher is asked first and can take the room back with one press. Exams, wet labs, server rooms and other protected rooms are never freed.</p>` : ""}
      ${may("walkingTimes") && state.data.buildings.length > 1 ? `<div class="inline-actions"><button type="button" class="btn small" data-act="walkingTimes" data-id="${esc(chosen)}">Enter walking times to other buildings</button></div>` : ""}
      ${may("closeWing") && wings.length ? `<details ${wings.some((z) => z.status !== "ACTIVE") ? "open" : ""}><summary>Close the building, a floor or a wing for repairs</summary><ul class="rows">${wings.length > 1 ? `<li><span>The whole building</span>
        <button type="button" class="btn ${wings.some((z) => z.status === "ACTIVE") ? "danger" : ""}" data-act="${wings.some((z) => z.status === "ACTIVE") ? "closeWholeBuilding" : "openWholeBuilding"}" data-id="${esc(chosen)}">${wings.some((z) => z.status === "ACTIVE") ? "Close it" : "Open it again"}</button></li>` : ""}${wings.map((z) => `<li><span>${esc(z.name)} ${z.status === "ACTIVE" ? "" : '<span class="badge MAINTENANCE_ACTIVE">Closed</span>'}</span>
        <button type="button" class="btn ${z.status === "ACTIVE" ? "danger" : ""}" data-act="${z.status === "ACTIVE" ? "closeWing" : "openWing"}" data-id="${esc(z.zone_id)}">${z.status === "ACTIVE" ? "Close it" : "Open it again"}</button></li>`).join("")}</ul></details>` : ""}
      ${may("editCampus") && rooms.length ? `<h3>${plural(rooms.length, "room")} in ${esc(b.name)}</h3><div class="table-wrap"><table class="table"><thead><tr><th>Code</th><th>Name</th><th>Seats</th><th>Floor</th><th><span class="sr-only">Change</span></th></tr></thead>
        <tbody>${rooms.map((s) => `<tr><td>${esc(s.code)}</td><td>${esc(s.name)}</td><td>${esc(s.capacity)}</td><td>${floorOf(s) || "Ground"}</td>
          <td class="cell-actions"><button type="button" class="btn small" data-act="editRoom" data-id="${esc(s.space_id)}" aria-label="Change ${esc(s.code)}">Change</button>
          <button type="button" class="btn small danger" data-act="deleteRoom" data-id="${esc(s.space_id)}" aria-label="Delete ${esc(s.code)}">Delete</button></td></tr>`).join("")}</tbody></table></div>` : ""}`);
    settle("bldgModeSelect", b.operational_mode);
  }
  actions.modeForAll = async () => {
    const mode = $("bldgModeSelect").value;
    if (!await ask("Do the same in all buildings?", `When a booked room stays empty: ${MODES[mode]}. This also counts for buildings that you add later.`, "Yes, everywhere")) return undefined;
    const res = await send("PUT", "/api/v1/buildings/empty-rooms", { operational_mode: mode });
    return changed(`Saved for ${plural(res.buildings, "building")}.`);
  };
  // This list is drawn again and again, so its change is heard from outside.
  $("manageBuilding").addEventListener("change", async (e) => {
    if (e.target.id !== "bldgModeSelect") return;
    try {
      await api(`/api/v1/buildings/${encodeURIComponent(e.target.dataset.id)}/mode`, { method: "PATCH", body: JSON.stringify({ tenant_id: state.tenantId, operational_mode: e.target.value }) });
      toast(`Saved. When a booked room stays empty: ${MODES[e.target.value]}.`);
      await refreshState();
    } catch (err) {
      e.target.value = e.target.settled;
      toast(err.message, true);
    }
  });

  const buildingFields = (b = {}) => `
    <label class="full">Name <input name="name" value="${esc(b.name)}" required maxlength="120" autofocus /></label>
    ${b.building_id ? "" : '<label>Floors <input name="floors_count" type="number" min="1" max="60" value="2" required /><small>Above the ground floor. The ground floor is added with its first room.</small></label>'}
    <label class="full">Address <input name="address" value="${esc(b.address)}" /></label>
    <label class="full">Map position <input name="position" value="${esc(b.latitude === null || b.latitude === undefined ? "" : `${b.latitude}, ${b.longitude}`)}" placeholder="23.03650, 72.54620" />
      <small>In Google Maps, press and hold on the entrance and copy the two numbers. Or stand at the entrance: <button type="button" class="link" data-act="positionHere">take the position of this device</button></small></label>
    <label class="full">Where is the entrance? <input name="entrance_landmark" value="${esc(b.entrance_landmark)}" placeholder="For example: glass doors facing the bus stop" /></label>
    <label class="full">Department <input name="department" value="${esc(b.department)}" maxlength="80" placeholder="Whose building it is, if it belongs to one" /></label>
    <label class="full">Step-free access <input name="accessibility_notes" value="${esc(b.accessibility_notes)}" placeholder="For example: ramp at the north door, lift to all floors" />
      <small>Only what you have checked. People in wheelchairs rely on it.</small></label>
    ${b.building_id ? tagField(b.labels) : ""}`;

  window.places.position = position;
  window.places.show = (id) => { chosen = id; };
  function position(text) {
    const numbers = text.trim() ? text.split(/[,\s]+/).filter(Boolean).map(Number) : [null, null];
    if (numbers.length !== 2 || numbers.some(Number.isNaN)) throw new Error("Write the map position as two numbers, like 23.03650, 72.54620.");
    return { latitude: numbers[0], longitude: numbers[1] };
  }
  function buildingBody(f) {
    const { position: map, floors_count: floors, labels, ...rest } = f;
    return { ...rest, ...(labels === undefined ? {} : { labels: tagsOf(labels) }), ...position(map), ...(floors ? { floors_count: Number(floors) } : {}) };
  }
  actions.addBuilding = () => askForm("Add a building", buildingFields(), "Add the building", async (f) => {
    const res = await send("POST", `/api/v1/campus/${here()}/buildings`, buildingBody(f));
    chosen = res.building.building_id;
    return changed(`${res.building.name} is added. Now add its rooms.`);
  });
  actions.editBuilding = ({ id }) => (buildingById(id).place ? window.places.edit(buildingById(id)) : askForm(`Change ${buildingById(id).name}`, buildingFields(buildingById(id)), "Save", async (f) => {
    const res = await send("PATCH", `/api/v1/campus/${here()}/buildings/${encodeURIComponent(id)}`, buildingBody(f));
    return changed(`${res.name} is saved.`);
  }));
  actions.walkingTimes = async ({ id }) => {
    const { inter_building_transit: known } = await api(withRole(`/api/v1/buildings/${encodeURIComponent(id)}/wayfinding`));
    const minutes = Object.fromEntries(known.map((t) => [t.to_building_id, t.walk_time_mins]));
    askForm(`On foot from ${buildingById(id).name}`, `<p class="muted full">In minutes, the same in both directions. Leave it empty if you do not know. A class that has to move gets this time added.</p>
      ${state.data.buildings.filter((b) => b.building_id !== id).map((b) => `<label>To ${esc(b.name)} <input name="${esc(b.building_id)}" type="number" min="1" max="120" value="${esc(minutes[b.building_id] ?? "")}" /></label>`).join("")}`,
    "Save", async (f) => {
      await send("PUT", `/api/v1/buildings/${encodeURIComponent(id)}/walking-times`, { minutes: Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v === "" ? null : Number(v)])) });
      return changed("The walking times are saved.");
    });
  };
  actions.deleteBuilding = async ({ id }) => {
    const { name, place } = buildingById(id);
    if (!await ask(`Delete ${name}?`, `This cannot be undone. A ${place ? "place" : "building"} that still has rooms cannot be deleted.`, `Delete the ${place ? "place" : "building"}`)) return undefined;
    await api(`/api/v1/campus/${here()}/buildings/${encodeURIComponent(id)}`, { method: "DELETE" });
    return changed(`${name} is deleted.`);
  };

  const roomFields = (s = {}) => `
    <label>Code <input name="code" value="${esc(s.code)}" required maxlength="32" autofocus placeholder="As on the door sign" /></label>
    <label>Name <input name="name" value="${esc(s.name)}" required maxlength="120" /></label>
    <label>Seats <input name="capacity" type="number" min="1" max="5000" value="${esc(s.capacity || 30)}" required /></label>
    <label>Kind of room ${typeSelect(s.type || "classroom")}</label>`;
  const buildingAndFloor = (buildingId, floor) => `
    <label>Building <select name="building_id">${buildingOptions().map(([v, t]) => `<option value="${esc(v)}" ${v === buildingId ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
    <label>Floor <input name="floor_number" type="number" min="0" max="60" value="${floor}" required /><small>0 is the ground floor.</small></label>`;

  actions.addRoom = () => {
    if (!state.data.buildings.length) return actions.addBuilding();
    if (!may("editCampus")) { // a facility manager's rooms go to the first building; the admin can move them
      askForm("Add a room", `<p class="muted full">It is added to ${esc(state.data.buildings[0].name)}. Your admin can move it to another building.</p>${roomFields()}`, "Add the room", async (f) => {
        const res = await send("POST", "/api/v1/grid-builder/spaces", { code: f.code, name: f.name, type: f.space_type, capacity: Number(f.capacity) });
        return changed(`Room ${res.code} is added.`);
      });
      return undefined;
    }
    askForm("Add a room", `${buildingAndFloor(chosen || state.data.buildings[0].building_id, 1)}${roomFields()}
      <details class="full"><summary>Place and size on the plan</summary><div class="form-grid">
        <label>Side of the corridor <select name="wing"><option value="NORTH">North side</option><option value="SOUTH">South side</option></select></label>
        <label>Width in metres <input name="width_m" type="number" step="0.1" min="1.8" max="12" /></label>
        <label>Depth in metres <input name="depth_m" type="number" step="0.1" min="1.8" max="8" /></label>
        <label class="check full"><input type="checkbox" name="protect" /> Never turn down air or power here automatically</label></div></details>`,
    "Add the room", async (f) => {
      const res = await send("POST", `/api/v1/spatial/${here()}/units`, {
        building_id: f.building_id, floor_number: Number(f.floor_number), code: f.code, name: f.name, space_type: f.space_type, unit_category: categoryOf(f.space_type),
        capacity: Number(f.capacity), wing: f.wing, width_m: f.width_m ? Number(f.width_m) : null, depth_m: f.depth_m ? Number(f.depth_m) : null, bms_exclusion_zone: Boolean(f.protect),
      });
      chosen = f.building_id;
      return changed(`Room ${(res.space || res).code} is added.`);
    });
    return undefined;
  };
  actions.editRoom = ({ id }) => {
    const sp = roomById(id);
    const has = [...(sp.tags || []), ...(sp.has_projector ? ["projector"] : [])];
    askForm(`Change room ${sp.code}`, `${roomFields(sp)}${buildingAndFloor(sp.building_id, floorOf(sp))}
      <label>Department <input name="department" maxlength="80" value="${esc(sp.department)}" /><small>Whose room it is. General for everybody.</small></label>
      <fieldset class="full"><legend>In the room</legend><div class="form-grid three">${Object.entries(EQUIPMENT).map(([key, label]) => `<label class="check"><input type="checkbox" name="equipment" value="${key}" ${has.includes(key) ? "checked" : ""} /> ${label}</label>`).join("")}</div></fieldset>
      ${tagField(sp.labels)}
      <label class="check"><input type="checkbox" name="step_free" ${sp.step_free ? "checked" : ""} /> Step-free, also with a wheelchair</label>
      <label class="check"><input type="checkbox" name="exam_grade" ${sp.exam_grade ? "checked" : ""} /> Good for exams</label>`, "Save", async (f, form) => {
      const res = await send("PATCH", `/api/v1/spatial/${here()}/units/${encodeURIComponent(id)}`, {
        code: f.code, name: f.name, space_type: f.space_type, building_id: f.building_id, department: f.department, capacity: Number(f.capacity), floor_number: Number(f.floor_number),
        step_free: Boolean(f.step_free), exam_grade: Boolean(f.exam_grade), labels: tagsOf(f.labels), equipment: [...form.querySelectorAll("[name=equipment]:checked")].map((i) => i.value) });
      return changed(`Room ${res.code} is saved.`);
    });
  };
  actions.deleteRoom = async ({ id }) => {
    const { code } = roomById(id);
    if (!await ask(`Delete room ${code}?`, "This cannot be undone. A room with coming classes or an open repair cannot be deleted.", "Delete the room")) return undefined;
    await api(`/api/v1/spatial/${here()}/units/${encodeURIComponent(id)}`, { method: "DELETE" });
    return changed(`Room ${code} is deleted.`);
  };

  async function wing(id, status, kind = "zones") {
    const res = await send("POST", `/api/v1/hierarchy/${kind}/${encodeURIComponent(id)}/status`, { status });
    const classes = res.reallocation_flagged_events;
    showBox("cascadeOutput", { html: `<p>${esc(res.zone_name)} is ${status === "ACTIVE" ? "open again" : "closed"}: ${esc(res.cascaded_spaces.join(", ") || "no rooms")}.</p>
      ${status !== "ACTIVE" && classes.length ? `<p>${plural(classes.length, "coming class needs", "coming classes need")} another room: ${esc([...new Set(classes)].slice(0, 12).join(", "))}${new Set(classes).size > 12 ? " and more" : ""}. They are not moved automatically.</p>` : ""}` });
    return changed();
  }
  actions.closeWing = async ({ id }) => {
    const z = state.data.zones.find((x) => x.zone_id === id);
    const rooms = state.data.spaces.filter((s) => s.zone_id === id);
    if (!await ask(`Close ${z.name}?`, `${plural(rooms.length, "room")} cannot be booked or used until you open it again: ${rooms.map((s) => s.code).join(", ")}.`, "Close the wing")) return undefined;
    return wing(id, "MAINTENANCE_CLOSED");
  };
  actions.openWing = ({ id }) => wing(id, "ACTIVE");
  actions.closeWholeBuilding = async ({ id }) => {
    const b = state.data.buildings.find((x) => x.building_id === id);
    const floors = state.data.floors.filter((f) => f.building_id === id).map((f) => f.floor_id);
    const zones = state.data.zones.filter((z) => floors.includes(z.floor_id)).map((z) => z.zone_id);
    const count = state.data.spaces.filter((s) => zones.includes(s.zone_id)).length;
    if (!await ask(`Close ${b.name}?`, `${plural(count, "room")} cannot be booked or used until you open the building again. Coming classes stay in the timetable and are listed, so that you can move them.`, "Close the building")) return undefined;
    return wing(id, "MAINTENANCE_CLOSED", "buildings");
  };
  actions.openWholeBuilding = ({ id }) => wing(id, "ACTIVE", "buildings");

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { chosen = ""; drawn = ""; target = ""; $("wayfindingRoomSearch").value = ""; $("wayfindingBldgTitle").textContent = ""; });
})();
