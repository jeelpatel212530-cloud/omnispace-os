/*
 * The first section: every room as it is now, one room with what this person can do there, and the door codes.
 */
(() => {
  const STATES = { // what the server calls it: [in words, the short form for the counters]
    AVAILABLE: ["Free", "Free"],
    BOOKED: ["Booked", "Booked"],
    OCCUPIED: ["In use", "In use"],
    GHOST_CANDIDATE: ["Booked but looks empty", "Looks empty"],
    MAINTENANCE_ACTIVE: ["Closed for repair", "Closed"],
  };
  const stateBadge = (live) => `<span class="badge ${esc(live)}">${esc(STATES[live]?.[0] || words(live))}</span>`;
  const TOO_MANY_AT_ONCE = 300;
  const phone = window.matchMedia("(max-width: 980px)");
  const filter = { state: "", building: null, floor: "", text: "" };
  let door = null; // the door code this person scanned: { space_id, payload }

  function roomLine(sp) {
    if (sp.live_state === "MAINTENANCE_ACTIVE") return "Closed for repair";
    if (sp.live_state === "GHOST_CANDIDATE") return `${sp.now?.title || "Booked"}, nobody seen`;
    if (sp.now) return `${sp.now.title}, until ${until(sp.now.end_time)}`;
    if (sp.live_state === "OCCUPIED") return "In use";
    if (sp.freed) return `Free, nobody came to ${sp.freed.title}`;
    return sp.free_until ? `Free until ${until(sp.free_until)}` : "Free";
  }

  // ---- the map of all rooms ---------------------------------------------
  function draw() {
    const { spaces, buildings } = state.data;
    if (filter.building === null) filter.building = spaces.length > TOO_MANY_AT_ONCE ? buildings[0]?.building_id || "" : "";
    if (filter.building && !buildingById(filter.building)) filter.building = "";
    fillSelect("roomBuilding", [["", "All buildings"], ...buildingOptions()]);
    $("roomBuilding").value = filter.building;

    const inBuilding = spaces.filter((s) => !filter.building || s.building_id === filter.building);
    fill("kpiRow", Object.entries(STATES).map(([live, [, short]]) => `
      <button type="button" class="kpi ${live}" data-act="roomState" data-state="${live}" aria-pressed="${filter.state === live}">
        <span class="val">${inBuilding.filter((s) => s.live_state === live).length}</span><span class="label">${short}</span></button>`).join(""));

    // "Ground floor" comes before "Floor 1".
    const byFloor = (a, b) => a.replace("Ground floor", "Floor 0").localeCompare(b.replace("Ground floor", "Floor 0"), "en", { numeric: true });
    const floors = [...new Set(inBuilding.map((s) => s.floor_name))].sort(byFloor);
    if (!floors.includes(filter.floor)) filter.floor = "";
    fill("floorFilterBar", filter.building && floors.length > 1 ? ["", ...floors].map((f) => `
      <button type="button" class="pill" data-act="roomFloor" data-floor="${esc(f)}" aria-pressed="${filter.floor === f}">${esc(f || "All floors")}</button>`).join("") : "");

    const text = filter.text.trim().toLowerCase();
    const shown = inBuilding.filter((s) => (!filter.state || s.live_state === filter.state) && (!filter.floor || s.floor_name === filter.floor)
      && (!text || `${s.code} ${s.name} ${words(s.type)}`.toLowerCase().includes(text)));
    const groups = groupBy(shown, (s) => `${s.building_name}, ${s.floor_name}`);
    fill("roomMap", [...groups].sort(([a], [b]) => byFloor(a, b)).map(([name, rooms]) => `
      <h3>${esc(name)} <span class="muted">${rooms.filter((r) => r.live_state === "AVAILABLE").length} of ${rooms.length} free</span></h3>
      <div class="room-grid">${rooms.map(tile).join("")}</div>`).join("")
      || (spaces.length ? '<p class="muted">No room matches. <button type="button" class="link" data-act="roomReset">Show all rooms</button></p>' : ""));

    if (!roomById(state.selectedSpaceId)) state.selectedSpaceId = phone.matches ? null : shown[0]?.space_id || spaces[0]?.space_id || null;
    markSelected();
    drawPanel();
    drawNews();
    if (door?.arrived) {
      door.arrived = false;
      if (roomById(door.space_id)) openRoom(door.space_id);
      else toast("This door code belongs to a room that is not in your institution.", true);
    }
  }

  const tile = (s) => `
    <button type="button" class="room ${esc(s.live_state)}" data-act="openRoom" data-id="${esc(s.space_id)}">
      <strong>${esc(s.code)}</strong>${s.open_work_orders ? '<span class="fault" title="Open repair" aria-label="open repair">!</span>' : ""}
      <span class="room-name">${esc(s.name)}</span>
      <span class="room-seats">${plural(s.capacity, "seat")}</span>
      <span class="room-now">${esc(roomLine(s))}</span>
    </button>`;

  function markSelected() {
    document.querySelectorAll("#roomMap .room").forEach((el) => {
      if (el.dataset.id === state.selectedSpaceId) el.setAttribute("aria-current", "true");
      else el.removeAttribute("aria-current");
    });
  }

  actions.roomState = ({ state: live }) => { filter.state = filter.state === live ? "" : live; draw(); };
  actions.roomFloor = ({ floor }) => { filter.floor = floor; draw(); };
  actions.roomReset = () => { Object.assign(filter, { state: "", building: "", floor: "", text: "" }); $("roomSearch").value = ""; draw(); };
  $("roomBuilding").addEventListener("change", (e) => { filter.building = e.target.value; draw(); });
  $("roomSearch").addEventListener("input", (e) => { filter.text = e.target.value; draw(); });

  // ---- one room -------------------------------------------------------------
  /** Show a room: beside the map on a wide screen, over the page on a phone. */
  function openRoom(id) {
    const sp = roomById(id);
    if (!sp) return toast("This room is not in your institution.", true);
    state.selectedSpaceId = id;
    if (state.section !== "tab-command") openSection("tab-command");
    markSelected();
    drawPanel();
    const panel = $("roomPanel");
    if (phone.matches) {
      if (panel.open) panel.close();
      panel.showModal();
    } else {
      panel.scrollIntoView({ block: "nearest" });
    }
  }
  window.openRoom = openRoom;
  actions.openRoom = ({ id }) => openRoom(id);
  actions.closeRoomPanel = () => $("roomPanel").close();

  function fitPanel() {
    const panel = $("roomPanel");
    if (panel.open) panel.close();
    if (!phone.matches) panel.setAttribute("open", ""); // part of the page, not a window
  }
  phone.addEventListener("change", fitPanel);
  fitPanel();
  $("roomPanel").addEventListener("click", (e) => { if (e.target === e.currentTarget && phone.matches) e.currentTarget.close(); });

  function drawPanel() {
    const sp = roomById(state.selectedSpaceId);
    if (!sp) {
      fill("roomInspector", '<p class="muted">Choose a room to see what is on there and what you can do.</p>');
      return;
    }
    const act = (name, text, look = "", extra = "") => `<button type="button" class="btn ${look}" data-act="${name}" data-id="${esc(sp.space_id)}" ${extra}>${esc(text)}</button>`;
    const closed = sp.live_state === "MAINTENANCE_ACTIVE";
    const soon = sp.next && new Date(sp.next.start_time) - Date.now() < 15 * 60000;
    const main = [];
    if (may("useRoom") && !closed) {
      if (sp.live_state === "OCCUPIED") main.push(act("finishRoom", "Finished: free the room", "primary"));
      else if (sp.now || soon) {
        main.push(act("checkIn", `Check in to ${(sp.now || sp.next).title}`, "primary"));
        if (sp.now) main.push(act("finishRoom", "Not taking place: free the room"));
      } else main.push(act("checkIn", "Use this room now", "primary"));
      if (sp.freed) main.push(act("classIsHere", `${sp.freed.title} is here: give the room back`));
    } else if (!closed && door?.space_id === sp.space_id && sp.live_state !== "OCCUPIED") {
      main.push(act("checkInAtDoor", "Check in", "primary"));
      if (sp.freed) main.push(act("classIsHereAtDoor", `We are ${sp.freed.title}: give the room back`));
    }
    if (may("book") && !closed) main.push(act("bookRoom", "Book this room"));
    if (may("reportFault")) main.push(act("reportFault", "Report a fault"));
    main.push(act("roomTimetable", "Timetable"), act("directions", "How to get there"));

    const more = [
      may("editCampus") && act("editRoom", "Change room details"),
      may("doorCodes") && act("printDoorCode", "Print the door code"),
      may("doorCodes") && act("saveDoorCode", "Save the door code (PNG)"),
      may("doorTablet") && act("doorTablet", "Set up a door tablet"),
      may("guestCode") && act("guestCode", "Give a guest a code"),
    ].filter(Boolean);

    const moreOpen = $("roomInspector").querySelector("details")?.open;
    const wishes = window.roomWishes?.(sp.space_id); // on a phone this window covers the notice at the top of the page
    fill("roomInspector", `
      <div class="card-head"><h2 id="roomTitle">${esc(sp.code)} <span class="room-title-name">${esc(sp.name)}</span></h2>${stateBadge(sp.live_state)}</div>
      <p class="muted">${esc([sp.building_name, sp.floor_name, plural(sp.capacity, "seat"), words(sp.type)].join(" · "))}</p>
      ${wishes ? `<div class="notice only-phone">${wishes}</div>` : ""}
      <dl class="facts">
        <dt>Now</dt><dd>${esc(sp.now ? `${sp.now.title}, ${span(sp.now.start_time, sp.now.end_time)}` : sp.live_state === "OCCUPIED" ? "In use without a booking" : "Nothing booked")}</dd>
        <dt>Next</dt><dd>${esc(sp.next ? `${sp.next.title}, ${when(sp.next.start_time)}–${clock(sp.next.end_time)}` : "Nothing in the next 24 hours")}</dd>
        ${sp.freed ? `<dt>Freed</dt><dd>Nobody checked in to ${esc(sp.freed.title)}, planned until ${esc(clock(sp.freed.end_time))}.${sp.freed.look_first && !sp.is_occupied ? " Please look inside before you use the room." : ""}</dd>` : ""}
        ${sp.free_until ? `<dt>Free until</dt><dd>${esc(when(sp.free_until))}</dd>` : ""}
        ${sp.anon_device_count ? `<dt>Devices seen</dt><dd>${esc(sp.anon_device_count)}</dd>` : ""}
        ${sp.open_work_orders ? `<dt>Repairs</dt><dd><button type="button" class="link" data-act="roomRepairs" data-id="${esc(sp.space_id)}">${plural(sp.open_work_orders, "open repair")}</button></dd>` : ""}
      </dl>
      <div class="inline-actions">${main.join("")}</div>
      ${!may("useRoom") && !closed && sp.now && door?.space_id !== sp.space_id ? '<p class="muted small">To check in, scan the code on the room\'s door.</p>' : ""}
      ${more.length ? `<details class="more"><summary>More for this room</summary><div class="inline-actions">${more.join("")}</div></details>` : ""}`);
    if (moreOpen) $("roomInspector").querySelector("details").open = true;
  }

  async function roomAction(id, action) {
    const res = await send("POST", "/api/v1/telemetry/qr-action", { space_id: id, action });
    return changed(action === "EARLY_RELEASE" ? `${res.room} is free again.` : `You are checked in to ${res.room}.`);
  }
  actions.checkIn = ({ id }) => roomAction(id, roomById(id).now ? "CHECK_IN" : "CLAIM_ADHOC");
  actions.classIsHere = async ({ id }) => {
    const res = await send("POST", "/api/v1/telemetry/qr-action", { space_id: id, action: "CLASS_IS_HERE" });
    return changed(`Noted: ${res.class} is in ${res.room}.`);
  };
  actions.classIsHereAtDoor = async () => {
    const res = await send("POST", "/api/v1/connectors/qr-scan", { qr_payload: door.payload, action: "CLASS_IS_HERE" });
    return changed(`Noted: ${res.class} is in ${res.room}.`);
  };
  /** For a teacher: nobody has checked in to their class, or its room was freed. */
  const seenNotices = new Set();
  window.classNotices = (room = null) => (state.data.class_notices || []).filter((n) => !seenNotices.has(n.id) && (!room || n.space_id === room)).map((n) => {
    const here = (text) => `<button type="button" class="btn primary" data-act="classIsHere" data-id="${esc(n.space_id)}">${text}</button>`;
    return n.kind === "ASKED"
      ? `<h2>Is your class in ${esc(n.room)}?</h2><p>${esc(n.title)} began at ${esc(clock(n.start_time))}, and nobody has checked in.${n.frees_at ? ` Without an answer the room is given to others at ${esc(clock(n.frees_at))}.` : ""}</p>
        <div class="inline-actions">${here("We are here")}<button type="button" class="btn" data-act="finishRoom" data-id="${esc(n.space_id)}">It does not take place: free the room</button></div>`
      : `<h2>${esc(n.room)} was freed</h2><p>Nobody had checked in to ${esc(n.title)}. Are you there?</p>
        <div class="inline-actions">${here("We are here: give it back")}<button type="button" class="btn" data-act="noticeSeen" data-id="${esc(n.id)}">It does not take place</button></div>`;
  });
  actions.noticeSeen = ({ id }) => { seenNotices.add(id); renderAll(); };
  actions.finishRoom = async ({ id }) => {
    const sp = roomById(id);
    if (sp.now && !await ask(`Free ${sp.code} now?`, `${sp.now.title} ends for today, and others can use the room.`, "Free the room")) return undefined;
    return roomAction(id, "EARLY_RELEASE");
  };
  actions.checkInAtDoor = async () => {
    const res = await send("POST", "/api/v1/connectors/qr-scan", { qr_payload: door.payload, action: "CHECK_IN" });
    return changed(`You are checked in to ${res.room}.`);
  };

  actions.reportFault = ({ id }) => {
    const fixed = id ? roomById(id) : null;
    askForm(fixed ? `Report a fault in ${fixed.code}` : "Report a fault", `
      ${fixed ? "" : `<label class="full">Room <select name="space_id" required>${roomOptions().map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("")}</select></label>`}
      <label class="full">What is wrong? <textarea name="description" rows="3" maxlength="1000" required autofocus></textarea></label>
      <label class="check full"><input type="checkbox" name="urgent" /> It is urgent</label>
      ${may("closeRoom") ? '<label class="check full"><input type="checkbox" name="close" /> Close the room until it is repaired</label>' : ""}`,
    "Report the fault", async (f) => {
      const body = { space_id: fixed?.space_id || f.space_id, description: f.description };
      const res = f.close
        ? await send("POST", "/api/v1/work-orders", { ...body, priority: f.urgent ? "HIGH" : "MEDIUM" })
        : await send("POST", "/api/v1/work-orders/report", { ...body, urgent: Boolean(f.urgent) });
      return changed(`Reported as ${res.ticket_id}. It should be repaired by ${when(res.sla_due_at)}.`);
    });
  };

  // ---- door codes, tablets and guest codes ------------------------------------
  const plaque = (id, kind) => withRole(`/api/v1/connectors/qr-plaque/${encodeURIComponent(id)}.${kind}`);
  actions.printDoorCode = ({ id }) => openTab(plaque(id, "svg"));
  actions.saveDoorCode = ({ id }) => download(plaque(id, "png"), `door-code-${roomById(id).code}.png`);
  actions.printDoorCodes = () => openTab(withRole(`/api/v1/connectors/qr-plaques/sheet.html${filter.building ? `?building_id=${encodeURIComponent(filter.building)}` : ""}`));

  actions.doorTablet = async ({ id }) => {
    const res = await send("POST", "/api/v1/auth/kiosk-tokens", { space_id: id });
    const link = `${location.origin}/kiosk/${encodeURIComponent(res.tenant_id)}/${encodeURIComponent(res.space_id)}#token=${encodeURIComponent(res.kiosk_token)}`;
    openDialog(`<h2>Door tablet for ${esc(roomById(id).code)}</h2>
      <p>Open this link once on the tablet. Whoever has the link can use this room's screen, so do not share it. It is shown only now.</p>
      <p><code class="secret">${esc(link)}</code></p>
      <div class="inline-actions"><button type="button" class="btn primary" data-act="copy" data-text="${esc(link)}">Copy the link</button>
      <button type="button" class="btn" data-close>Done</button></div>`, "Door tablet");
  };
  actions.copy = ({ text }) => copyText(text, "Copied.");

  actions.guestCode = ({ id }) => {
    askForm(`Guest access to ${roomById(id).code}`, `
      <label class="full">Who is it for? <input name="label" maxlength="80" required autofocus placeholder="For example: visiting speaker" /></label>
      <label>For how long <select name="minutes"><option value="60">1 hour</option><option value="120" selected>2 hours</option><option value="480">8 hours</option><option value="1440">1 day</option></select></label>`,
    "Make the code", async (f) => {
      const res = await send("POST", "/api/v1/auth/guest-tokens", { room_scope: [id], ttl_minutes: Number(f.minutes), label: f.label });
      openDialog(`<h2>Guest code for ${esc(f.label)}</h2><p><code class="secret">${esc(res.token_id)}</code></p>
        <p class="muted">Good for ${esc(roomById(id).code)} until ${esc(when(res.expires_at))}. All codes are listed under Visitors.</p>
        <div class="inline-actions"><button type="button" class="btn primary" data-act="copy" data-text="${esc(res.token_id)}">Copy the code</button>
        <button type="button" class="btn" data-close>Done</button></div>`, "Guest code");
      return changed();
    });
  };

  // ---- scanning a door code -----------------------------------------------------
  /** The room a scanned or typed code stands for, or null. */
  function roomOfCode(code) {
    const raw = code.trim();
    let id = null;
    try { id = new URL(raw).searchParams.get("qr_room"); } catch (_err) { /* not a web address */ }
    if (id) return roomById(id);
    const upper = raw.toUpperCase();
    return [...state.data.spaces].sort((a, b) => b.code.length - a.code.length)
      .find((s) => upper === s.code.toUpperCase() || upper.startsWith(`PLQ-${s.code.toUpperCase()}-`) || upper.startsWith(`QR-${s.code.toUpperCase()}-`));
  }

  function found(code, dialog) {
    const sp = roomOfCode(code);
    if (!sp) throw new Error("This is not the code of a room in your institution.");
    if (code.trim().toUpperCase() !== sp.code.toUpperCase()) door = { space_id: sp.space_id, payload: code.trim() };
    dialog.close();
    openRoom(sp.space_id);
  }

  actions.scanDoor = async () => {
    const dialog = openDialog(`<form class="form-grid"><h2 class="full">Scan a door code</h2>
      <video class="full scan-video hidden" playsinline muted></video>
      <p class="muted full" data-status>Starting the camera...</p>
      <label class="full">Or type the room code <input name="code" autocomplete="off" /></label>
      <div class="inline-actions full"><button type="submit" class="btn primary">Open the room</button><button type="button" class="btn" data-close>Cancel</button></div></form>`, "Scan a door code");
    onSubmit(dialog.querySelector("form"), ({ code }) => found(code, dialog));
    const note = (text) => { dialog.querySelector("[data-status]").textContent = text; };
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
      return note("This browser cannot read door codes itself. Point your phone's camera app at the code: it opens the room here.");
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    } catch (_err) {
      return note("The camera is not available. Allow it in your browser, or type the room code.");
    }
    let timer = 0;
    dialog.addEventListener("close", () => { clearInterval(timer); stream.getTracks().forEach((track) => track.stop()); });
    if (!dialog.open) return stream.getTracks().forEach((track) => track.stop());
    const video = dialog.querySelector("video");
    video.srcObject = stream;
    video.classList.remove("hidden");
    await video.play();
    note("Point the camera at the code on the door.");
    const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
    timer = setInterval(async () => {
      const [seen] = await detector.detect(video).catch(() => []);
      if (!seen?.rawValue || !dialog.open) return;
      try { found(seen.rawValue, dialog); } catch (err) { note(err.message); }
    }, 450);
  };

  /** The page was opened by scanning a door code with the phone's own camera. */
  window.doorScan = {
    arrive(spaceId, tenantId, url) {
      if (tenantId && state.tenantId && tenantId !== state.tenantId) toast("This door belongs to another institution.", true);
      else door = { space_id: spaceId, payload: url, arrived: true };
    },
  };

  // ---- rooms that are booked and empty ----------------------------------------------
  const RESULT = { AUTO: "freed now", SHADOW: "marked as empty", LOGGED: "only recorded" };
  const whatWasDone = (text) => RESULT[text.split("_")[0]] || `not freed, ${text.split(": ")[1] || words(text)}`;
  actions.findEmpty = async () => {
    const { evaluated_ghosts: empty } = await api(`/api/v1/telemetry/evaluate-ghosts?tenant_id=${here()}`, { method: "POST" });
    showBox("emptyRooms", empty.length
      ? { html: `<p>${plural(empty.length, "booked room")} ${empty.length === 1 ? "looks" : "look"} empty.</p>${[...groupBy(empty, (g) => whatWasDone(g.action_taken))].map(([done, rooms]) => `<h4>${esc(done[0].toUpperCase() + done.slice(1))}</h4>
        <ul>${rooms.map((g) => `<li><strong>${esc(g.room)}</strong>, ${esc(g.event)}</li>`).join("")}</ul>`).join("")}` }
      : "No booked room looks empty. A room counts as empty 15 minutes after the class began, in buildings where people check in or sensors report.");
    return changed();
  };

  // ---- what just happened -------------------------------------------------------------
  const NEWS = {
    QR_CHECK_IN: (p) => `Somebody checked in to ${p.room}`,
    QR_CLAIM_ADHOC: (p) => `${p.room} is being used`,
    EARLY_RELEASE: (p) => `${p.room} was freed early`,
    GHOST_ROOM_RELEASED: (p) => `${p.room} was freed, nobody came to ${p.course}`,
    SCHEDULE_BOOKED: (p) => `${p.room} was booked for ${p.course}`,
    SCHEDULE_CANCELLED: (p) => `${p.course} was cancelled`,
    SCHEDULE_MOVED: (p) => `${p.course} moved from ${p.moved_from} to ${p.room}`,
    WORK_ORDER_CREATED: (p) => `Fault reported in ${p.room} (${p.ticket_id})`,
    WORK_ORDER_ACKNOWLEDGED: (p) => `Repair ${p.ticket_id} was taken on`,
    WORK_ORDER_RESOLVED: (p) => `Repair ${p.ticket_id} in ${p.room} is done`,
    SLA_ESCALATION_ALERT: (p) => `Repair ${p.ticket_id} is late`,
    ROOM_TURNOVER_COMPLETE: () => "A room was made ready",
    HIERARCHY_CASCADE: (p) => `${p.zone_name} was ${p.new_status === "ACTIVE" ? "opened" : "closed"}`,
    GATEPASS_CREATED: () => "A visitor pass was asked for",
    GATEPASS_APPROVED: () => "A visitor pass was approved",
    GATEPASS_REVOKED: () => "A visitor pass was taken back",
    GATEPASS_SCANNED: (p) => `A visitor was checked ${p.action === "CHECK_IN" ? "in" : "out"}`,
    CALENDAR_ICS_SYNC: (p) => `A calendar file was imported (${plural(p.imported, "new class", "new classes")})`,
    TIMETABLE_CSV_IMPORTED: (p) => `A timetable was imported (${plural(p.added, "class", "classes")})`,
    DAYS_OFF_CHANGED: (p) => `${p.name}: ${p.added ? "no classes" : "classes take place again"}, ${dayName(p.first_day)}${p.last_day === p.first_day ? "" : ` to ${dayName(p.last_day)}`}`,
    BUILDING_CHANGED: (p) => `${p.building} was changed`,
    BUILDING_DELETED: (p) => `${p.building} was deleted`,
    ROOM_CHANGED: (p) => `Room ${p.room} was changed`,
    ROOM_DELETED: (p) => `Room ${p.room} was deleted`,
    ARCHITECTURAL_UNIT_ADDED: (p) => `Room ${p.code || p.room || ""} was added`,
    GUEST_TOKEN_ISSUED: (p) => `A guest code was made for ${p.label}`,
    BMS_THROTTLE_EXECUTED: (p) => `Air conditioning in ${p.room} was turned down`,
  };
  function drawNews() {
    const known = state.data.events.filter((e) => NEWS[e.event_type]).slice(0, 8);
    fill("eventFeed", known.map((e) => `<li><span>${esc(NEWS[e.event_type](e.payload || {}))}</span> <span class="muted">${esc(when(e.timestamp))}</span></li>`).join("")
      || '<li class="muted">Nothing yet today.</li>');
  }

  sections["tab-command"] = draw;
  document.addEventListener("institution-changed", () => {
    Object.assign(filter, { state: "", building: null, floor: "", text: "" });
    $("roomSearch").value = "";
  });
  window.roomStateBadge = stateBadge;
})();
