/*
 * Two things that concern the whole page: the type of institution (its words and the sections it uses), and live
 * updates, from the server and from other tabs of this browser.
 */
(() => {
  // ---- type of institution --------------------------------------------------
  /** The type's own word for a role, without the technical part in brackets: "Chancellor / Dean (Org Admin)". */
  const plainRole = (label) => String(label || "").replace(/\s*\(.*\)$/, "");

  function applyType(profile) {
    const type = profile.blueprint || profile;
    // The settings are always there: without them an admin could not choose another type again.
    state.hiddenTabs = (type.hidden_tabs || []).filter((id) => id !== "tab-devops");
    // Schools and universities use our own plain names. Other types bring theirs.
    state.roleNames = profile.vertical_id === "academic" ? null : Object.fromEntries((type.default_roles || []).filter((r) => r.code && r.label).reverse().map((r) => [r.code, plainRole(r.label)]));
    const rules = type.safeguard_rules || {};
    const mustShow = Boolean(rules.mandatory_non_dismissible_refuge_overlay || rules.mandatory_refuge_floor_overlay);
    $("highRiseRefugeBanner").classList.toggle("hidden", !mustShow); // required by law in a high-rise, so it cannot be closed
    $("highRiseRefugeBanner").textContent = mustShow ? rules.refuge_floor_notice || "Refuge floors and fire stairs must always stay free." : "";
    settle("voVerticalSelect", profile.vertical_id);
    $("verticalActiveBadge").textContent = type.display_name || words(profile.vertical_id);
    applyRoles();
    renderAccount();
    renderRoleSelect();
    if (isClosed(state.section)) openSection("tab-command");
  }

  async function load() {
    const tenant = state.tenantId;
    const profile = await api(`/api/v1/org/${here()}/vertical-profile`).catch(() => null); // the screens also work without it
    if (profile && tenant === state.tenantId) applyType(profile);
  }

  onSubmit("institutionTypeForm", async (f) => {
    const chosen = $("voVerticalSelect").selectedOptions[0].textContent;
    if (!await ask(`Change the type to ${chosen}?`, "Names, the menu and the 3D model follow the type. Your rooms and people stay as they are.", "Change the type")) {
      $("voVerticalSelect").value = $("voVerticalSelect").settled;
      return undefined;
    }
    const profile = await send("PATCH", `/api/v1/org/${here()}/vertical-profile`, { vertical_id: f.vertical_id, auto_seed_custom_roles: true });
    applyType(profile);
    const added = (profile.seeded_custom_roles || []).map((r) => r.name || r).filter((r) => typeof r === "string");
    return `Your institution is now: ${profile.display_name || chosen}.${added.length ? ` Suggested extra roles were added: ${added.join(", ")}.` : ""}`;
  });

  // ---- live updates -------------------------------------------------------------
  const CROSS_TAB_CHANNEL = "omnispace_live_sync_v1";
  const CROSS_TAB_STORAGE_KEY = "omnispace_live_sync_pulse";
  const TAB = `tab-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const seen = new Set(); // what this tab has already acted on
  let channel = null;
  let source = null;
  let connectedTo = "";
  let retryMs = 1200;
  let timer = null;
  let waiting = [];

  function firstTime(key) {
    if (!key || seen.has(key)) return false;
    seen.add(key);
    if (seen.size > 400) seen.delete(seen.values().next().value);
    return true;
  }

  /** Load the data again soon, once for everything that comes in within that time. */
  function refreshSoon(eventId = null) {
    waiting.push(eventId);
    clearTimeout(timer);
    timer = setTimeout(() => {
      const known = new Set((state.data?.events || []).map((e) => e.id));
      const news = waiting.some((id) => !id || !known.has(id)); // our own changes are already on the screen
      waiting = [];
      if (news && state.tenantId && may("tab-command")) refreshState();
    }, 400);
  }

  function fromOtherTab(msg) {
    if (!msg || msg.origin === TAB || (msg.tenant_id && msg.tenant_id !== state.tenantId)) return;
    if (!firstTime(msg.nonce) || (msg.event_id && !firstTime(msg.event_id))) return;
    refreshSoon();
  }
  window.notifyOmniSpaceCrossTab = (tenantId, eventType, spaceId = null, eventId = null) => {
    const msg = { tenant_id: tenantId, event_type: eventType, space_id: spaceId, event_id: eventId, origin: TAB, nonce: `${TAB}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}` };
    channel?.postMessage(msg);
    try {
      localStorage.setItem(CROSS_TAB_STORAGE_KEY, JSON.stringify(msg)); // for browsers without a channel, and for door tablets
    } catch (_err) { /* storage is blocked or full */ }
  };
  if (typeof BroadcastChannel !== "undefined") {
    channel = new BroadcastChannel(CROSS_TAB_CHANNEL);
    channel.onmessage = (e) => fromOtherTab(e.data);
  }
  window.addEventListener("storage", (e) => {
    if (e.key === CROSS_TAB_STORAGE_KEY && e.newValue) fromOtherTab(JSON.parse(e.newValue));
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible" || !state.data) return;
    refreshSoon();
    connect(connectedTo);
  });

  const EVENTS = [
    "QR_CHECK_IN", "QR_CLAIM_ADHOC", "EARLY_RELEASE", "QR_EARLY_RELEASE", "QR_ACTION", "IOT_WEBHOOK", "GHOST_EVALUATION", "GHOST_ROOM_RELEASED", "CLASSES_NOT_CHECKED_IN",
    "WIFI_SNMP_BATCH_INGESTED", "SCHEDULE_BOOKED", "SCHEDULE_CANCELLED", "SCHEDULE_MOVED", "DAYS_OFF_CHANGED", "DAY_PLAN_CHANGED", "SUBJECT_COLOUR_CHANGED", "TEACHER_NAMES_CHANGED", "CALENDAR_ICS_SYNC", "TIMETABLE_CSV_IMPORTED", "HIERARCHY_CASCADE",
    "GRID_SPACE_PUBLISHED", "SPATIAL_LAYOUT_PUBLISHED", "ARCHITECTURAL_UNIT_ADDED", "ROOM_CHANGED", "ROOM_DELETED", "BUILDING_CHANGED", "BUILDING_DELETED",
    "BUILDING_MODE_CHANGED", "WORK_ORDER_CREATED", "WORK_ORDER_ACKNOWLEDGED", "WORK_ORDER_RESOLVED", "ROOM_TURNOVER_COMPLETE", "BMS_THROTTLE_EXECUTED",
    "GATEPASS_CREATED", "GATEPASS_APPROVED", "GATEPASS_REVOKED", "GATEPASS_EXPIRED", "GATEPASS_SCANNED", "GATE_CAPACITY_ALERT", "PARKING_CAPACITY_ALERT",
    "SLA_ESCALATION_ALERT", "ROOM_WANTED", "SUSTAINABILITY_SAVINGS_LOGGED", "VERTICAL_PROFILE_UPDATED", "PLATFORM_ACCESS_ASKED",
  ];

  function showLive(text, look) {
    $("sseLiveBadge").textContent = text;
    $("sseLiveBadge").className = `badge ${look}`;
  }

  function connect(tenantId) {
    if (!tenantId || (source && connectedTo === tenantId && source.readyState !== EventSource.CLOSED)) return;
    source?.close();
    connectedTo = tenantId;
    source = new EventSource(`/api/v1/stream/${encodeURIComponent(tenantId)}`);
    const mine = source;
    mine.onopen = () => { retryMs = 1200; showLive("Live", "AVAILABLE"); };
    const heard = (e) => {
      const event = JSON.parse(e.data);
      if (["HEARTBEAT", "STREAM_CONNECTED"].includes(event.event_type)) return;
      const id = String(event.id || e.lastEventId || "");
      if (!id || firstTime(id)) refreshSoon(id || null);
    };
    mine.onmessage = heard;
    EVENTS.forEach((name) => mine.addEventListener(name, heard));
    mine.onerror = () => {
      mine.close();
      if (mine !== source) return;
      if (window.platformAccess.isPlatform() && state.data) refreshState(); // perhaps the institution took back access
      showLive("Reconnecting", "WARNING");
      setTimeout(() => { if (state.data && state.tenantId === tenantId) connect(tenantId); }, retryMs);
      retryMs = Math.min(retryMs * 2, 30000);
    };
  }

  document.addEventListener("institution-changed", () => {
    source?.close();
    source = null;
    connectedTo = "";
    showLive("", "hidden");
    $("highRiseRefugeBanner").classList.add("hidden");
  });

  window.omnispaceLive = { connect };
  window.omnispaceType = { load };
})();
