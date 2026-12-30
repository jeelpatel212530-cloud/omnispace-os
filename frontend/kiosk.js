/*
 * The tablet at the door of a room: what is on, check in, free the room, report a fault. Without a connection it keeps
 * what was pressed and sends it later, each thing once.
 */
(() => {
  const parts = window.location.pathname.split("/").filter(Boolean);
  const tenantId = parts[1] || "";
  const spaceId = parts[2] || "";
  const QUEUE_KEY = `omnispace_kiosk_queue_${tenantId}_${spaceId}`;
  const CACHE_KEY = `omnispace_kiosk_status_${tenantId}_${spaceId}`;
  const CROSS_TAB_CHANNEL = "omnispace_live_sync_v1";
  const CROSS_TAB_STORAGE_KEY = "omnispace_live_sync_pulse";
  const KIOSK_TAB_ID = `kiosk-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const seenSyncKeys = new Set();
  const TENANT_WIDE_EVENTS = new Set([
    "HIERARCHY_CASCADE",
    "GHOST_EVALUATION",
    "WIFI_SNMP_BATCH_INGESTED",
    "SPATIAL_LAYOUT_PUBLISHED",
    "VERTICAL_PROFILE_UPDATED",
  ]);
  let crossTabChannel = null;
  let fetchTimer = null;
  let fetchInFlight = false;
  let fetchPending = false;
  let fetchSeq = 0;
  let latestAppliedFetchSeq = 0;
  let syncInFlight = false;
  let syncPending = false;
  let syncRetryMs = 2000;
  let syncRetryTimer = null;
  let authBlocked = false;

  let sse = null;
  let retryMs = 1000;
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

  const $ = (id) => document.getElementById(id);

  function rememberSyncKey(key) {
    if (!key) return false;
    const str = String(key);
    if (seenSyncKeys.has(str)) return true;
    seenSyncKeys.add(str);
    if (seenSyncKeys.size > 400) {
      const oldest = seenSyncKeys.values().next().value;
      if (oldest) seenSyncKeys.delete(oldest);
    }
    return false;
  }

  function isRelevantToThisRoom(eventSpaceId, eventType) {
    if (eventSpaceId) {
      return String(eventSpaceId) === String(spaceId);
    }
    return TENANT_WIDE_EVENTS.has(String(eventType || ""));
  }

  // A setup link carries the device token after "#". Swap it once for a cookie that page
  // scripts cannot read, then remove it from the address bar.
  async function registerDevice() {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (!token) return;
    history.replaceState(null, "", window.location.pathname);
    const res = await fetch(`/api/v1/kiosk/${encodeURIComponent(tenantId)}/${encodeURIComponent(spaceId)}/session`, {
      method: "POST",
      headers: { "X-Kiosk-Token": token },
    });
    if (res.ok) authBlocked = false;
    showToast(res.ok ? "This screen is now set up for this room." : "This setup link is not valid. Ask an administrator for a new one.", !res.ok);
  }
  // The setup link pasted into a tab that already shows this room changes only the part after "#".
  window.addEventListener("hashchange", start);

  let campusTimeZone = "Asia/Kolkata";
  function clock(iso) {
    return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: campusTimeZone });
  }
  const dayOf = (moment) => new Date(moment).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: campusTimeZone });
  /** "14:30", with the day when it is not today. */
  const when = (iso) => (dayOf(iso) === dayOf(serverNow()) ? clock(iso) : `${dayOf(iso)}, ${clock(iso)}`);

  function scheduleStatusFetch(delayMs = 100) {
    if (fetchTimer) clearTimeout(fetchTimer);
    fetchTimer = setTimeout(() => {
      fetchTimer = null;
      fetchStatus();
    }, delayMs);
  }

  function broadcastKioskUpdate(eventType, eventId = null) {
    const nonce = `${KIOSK_TAB_ID}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const payload = {
      tenant_id: tenantId,
      event_type: eventType || "KIOSK_SYNC",
      space_id: spaceId,
      event_id: eventId || null,
      origin: KIOSK_TAB_ID,
      nonce,
      ts: Date.now(),
    };
    rememberSyncKey(nonce);
    if (eventId) rememberSyncKey(`evt:${eventId}`);
    try {
      if (crossTabChannel) crossTabChannel.postMessage(payload);
    } catch {
      // ignore BroadcastChannel errors
    }
    try {
      localStorage.setItem(CROSS_TAB_STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // ignore storage errors
    }
  }

  function handleCrossTabMessage(msg) {
    if (!msg || msg.origin === KIOSK_TAB_ID) return;
    if (msg.tenant_id && msg.tenant_id !== tenantId) return;
    if (msg.nonce && rememberSyncKey(msg.nonce)) return;
    if (msg.event_id && rememberSyncKey(`evt:${msg.event_id}`)) return;
    if (!isRelevantToThisRoom(msg.space_id || null, msg.event_type)) return;
    scheduleStatusFetch(100);
  }

  if (typeof BroadcastChannel !== "undefined") {
    try {
      crossTabChannel = new BroadcastChannel(CROSS_TAB_CHANNEL);
      crossTabChannel.onmessage = (ev) => handleCrossTabMessage(ev.data);
    } catch {
      crossTabChannel = null;
    }
  }
  window.addEventListener("storage", (ev) => {
    if (ev.key !== CROSS_TAB_STORAGE_KEY || !ev.newValue) return;
    try {
      handleCrossTabMessage(JSON.parse(ev.newValue));
    } catch {
      // ignore malformed storage value
    }
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      scheduleStatusFetch(80);
      if (!sse || sse.readyState === EventSource.CLOSED) {
        connectSSE();
      }
    }
  });

  function showToast(msg, isErr = false) {
    const el = $("kioskToast");
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle("is-error", isErr);
    el.classList.remove("hidden");
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => el.classList.add("hidden"), 12000);
  }

  function loadQueue() {
    try {
      return JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]");
    } catch {
      return [];
    }
  }

  function saveQueue(q) {
    localStorage.setItem(QUEUE_KEY, JSON.stringify(q));
    renderQueue();
  }

  const ACTIONS = { QR_CHECK_IN: "Check in", CLASS_IS_HERE: "The class is here", EARLY_RELEASE: "Free the room", TURNOVER_COMPLETE: "Room is ready", REPORT_FAULT: "Fault" };
  function renderQueue() {
    const q = loadQueue();
    $("kioskQueueBadge").textContent = q.length;
    $("kioskQueueCard").classList.toggle("hidden", !q.length);
    $("kioskQueueList").innerHTML = q.map((item) => `<li><span>${esc(ACTIONS[item.action_type] || "Something")}${item.payload?.description ? `: ${esc(item.payload.description)}` : ""}</span> <span class="muted">${esc(when(item.client_timestamp))}</span></li>`).join("");
  }

  // The server's clock counts, not the tablet's.
  let clockOffsetMs = 0;
  const serverNow = () => Date.now() + clockOffsetMs;

  let changeTimer = null;
  function lookAgainAt(changesAt) {
    clearTimeout(changeTimer);
    const waitMs = changesAt ? new Date(changesAt) - serverNow() : Infinity;
    // When a class begins or ends, and at least every five minutes in case the timetable was edited.
    changeTimer = setTimeout(fetchStatus, waitMs > 0 ? Math.min(waitMs + 300, 300000) : 30000);
  }

  const STATES = { AVAILABLE: ["Free", "#10b981"], BOOKED: ["Booked", "#a78bfa"], OCCUPIED: ["In use", "#60a5fa"], GHOST_CANDIDATE: ["Booked", "#f59e0b"], MAINTENANCE_ACTIVE: ["Closed for repair", "#f87171"] };
  let connected = true;
  function showConnection(ok) {
    connected = ok;
    $("kioskNetBadge").textContent = ok ? "Connected" : "No connection. What you press is kept and sent later";
    $("kioskNetBadge").className = `badge ${ok ? "AVAILABLE" : "WARNING"}`;
  }

  function renderStatus(data) {
    if (!data || !data.space) return;
    document.body.classList.remove("not-set-up");
    lookAgainAt(data.changes_at);
    campusTimeZone = data.timezone || campusTimeZone;
    const sp = data.space;
    // Checked against the clock here too, because the data can be from before the connection was lost.
    const bookings = [data.current_booking, data.next_booking].filter(Boolean);
    const cur = bookings.find((b) => new Date(b.start_time) <= serverNow() && serverNow() < new Date(b.end_time));
    const nxt = bookings.find((b) => new Date(b.start_time) > serverNow());
    const outdated = data.changes_at && new Date(data.changes_at) <= serverNow() && sp.live_state !== "MAINTENANCE_ACTIVE";
    const live = outdated ? (cur ? "BOOKED" : "AVAILABLE") : sp.live_state;
    const [text, colour] = STATES[live] || STATES.AVAILABLE;

    $("kioskRoomCode").textContent = sp.name.includes(sp.code) ? sp.name : `${sp.code}, ${sp.name}`;
    $("kioskRoomMeta").textContent = [sp.building_name, sp.floor_name, `${sp.capacity} ${sp.capacity_in || "seats"}`].filter(Boolean).join(" · ");
    $("kioskStatusPill").textContent = text;
    $("kioskStatusPill").style.background = colour;
    $("kioskHero").style.borderColor = colour;
    $("btnKioskCheckIn").classList.toggle("hidden", live === "OCCUPIED" || live === "MAINTENANCE_ACTIVE");
    const freed = !cur && live === "AVAILABLE" && sp.freed && new Date(sp.freed.end_time) > serverNow() ? sp.freed : null;
    $("btnKioskCheckIn").textContent = cur && cur.title !== "Booked" ? `Check in to ${cur.title}` : freed ? "Use this room" : "Check in";
    $("btnKioskClassHere").classList.toggle("hidden", !freed);
    $("btnKioskClassHere").textContent = freed ? `${freed.title === "Booked" ? "We booked it" : `We are ${freed.title}`}: give the room back` : "";
    $("btnKioskRelease").classList.toggle("hidden", live !== "OCCUPIED" && !cur);
    $("kioskBookingsBox").innerHTML = `<dl class="facts"><dt>Now</dt><dd>${cur ? `<strong>${esc(cur.title)}</strong>, until ${esc(when(cur.end_time))}${sp.frees_at && live !== "OCCUPIED" ? `. Nobody has checked in: without a check-in the room is free for others from ${esc(clock(sp.frees_at))}` : ""}` : freed ? `Free. Nobody checked in to ${freed.title === "Booked" ? "the booking" : esc(freed.title)}` : "Nothing booked"}</dd>
      <dt>Next</dt><dd>${nxt ? `${esc(nxt.title)}, ${esc(when(nxt.start_time))}–${esc(clock(nxt.end_time))}` : "Nothing in the next 24 hours"}</dd></dl>`;
    const repairs = data.open_work_orders || [];
    $("kioskWorkOrdersBox").innerHTML = repairs.length
      ? `<ul class="rows plain">${repairs.map((w) => `<li><span>${esc(w.description)}</span> <span class="muted">${!w.sla_due_at ? "" : new Date(w.sla_due_at) < serverNow() ? "late" : `by ${esc(when(w.sla_due_at))}`}</span></li>`).join("")}</ul>`
      : '<p class="muted">Nothing to repair.</p>';
  }

  function updateLastSyncedBadge(isoTimestamp) {
    const el = $("kioskLastSyncedBadge");
    el.dataset.lastSynced = isoTimestamp;
    el.textContent = `As of ${clock(isoTimestamp)}`;
  }

  async function fetchStatus() {
    if (fetchInFlight) {
      fetchPending = true;
      return;
    }
    fetchInFlight = true;
    const reqSeq = ++fetchSeq;
    try {
      const res = await fetch(
        `/api/v1/kiosk/${encodeURIComponent(tenantId)}/${encodeURIComponent(spaceId)}/status`,
        { cache: "no-store" }
      );
      if (res.status === 401 || res.status === 403 || res.status === 404) {
        localStorage.removeItem(CACHE_KEY);
        document.body.classList.add("not-set-up");
        showConnection(true);
        $("kioskRoomCode").textContent = res.status === 404 ? "This room does not exist any more" : "This screen is not set up yet";
        $("kioskRoomMeta").textContent = "An administrator or facility manager opens the room in OmniSpace, chooses “Set up a door tablet”, and opens the link here.";
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (reqSeq >= latestAppliedFetchSeq) {
        latestAppliedFetchSeq = reqSeq;
        clockOffsetMs = new Date(data.timestamp) - Date.now();
        localStorage.setItem(CACHE_KEY, JSON.stringify(data));
        showConnection(true);
        renderStatus(data);
        updateLastSyncedBadge(new Date(serverNow()).toISOString());
        window.festive?.door(tenantId, spaceId);
      }
    } catch {
      showConnection(false);
      const cached = JSON.parse(localStorage.getItem(CACHE_KEY) || "null");
      if (cached) {
        renderStatus(cached);
        updateLastSyncedBadge(cached.timestamp);
      } else {
        lookAgainAt(null);
      }
    } finally {
      fetchInFlight = false;
      if (fetchPending) {
        fetchPending = false;
        fetchStatus();
      }
    }
  }

  async function enqueueOrExecute(actionType, payload = {}) {
    const item = {
      action_type: actionType,
      idempotency_key: `kiosk-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      payload,
      client_timestamp: new Date().toISOString(),
    };
    const q = loadQueue();
    q.push(item);
    saveQueue(q);
    if (navigator.onLine) {
      await syncQueue();
    } else {
      showConnection(false);
      showToast("No connection. It is kept here and sent as soon as the connection is back.");
    }
  }

  function scheduleSyncRetry() {
    if (authBlocked || syncRetryTimer || !navigator.onLine || !loadQueue().length) return;
    const delay = syncRetryMs;
    syncRetryMs = Math.min(syncRetryMs * 2, 60000);
    syncRetryTimer = setTimeout(() => {
      syncRetryTimer = null;
      syncQueue();
    }, delay);
  }

  /** One sentence about what the server did with the things that were pressed. */
  function whatHappened(out, sent) {
    const done = (out.results || []).map((r) => {
      const { action_type: type, outcome = {}, client_timestamp: pressed } = r.result || {};
      if (outcome.skipped) return `${ACTIONS[type]} from ${clock(pressed)} came too late and was not counted.`;
      if (type === "REPORT_FAULT") return `Fault reported.${outcome.work_order?.sla_due_at ? ` It should be repaired by ${when(outcome.work_order.sla_due_at)}.` : ""}`;
      return { QR_CHECK_IN: "Checked in.", CLASS_IS_HERE: "Good. The room is yours again.", EARLY_RELEASE: "The room is free again.", TURNOVER_COMPLETE: "Marked as ready." }[type] || "Done.";
    });
    return done.join(" ") || `${sent.length} sent.`;
  }

  async function syncQueue(manual = false) {
    if (syncInFlight) {
      syncPending = true;
      return;
    }
    if (authBlocked && !manual) return;
    const q = loadQueue();
    if (!q.length) return;
    if (syncRetryTimer) {
      clearTimeout(syncRetryTimer);
      syncRetryTimer = null;
    }
    syncInFlight = true;
    let succeeded = false;
    const sentKeys = new Set(q.map((item) => item.idempotency_key));
    const batchIdempotencyKey = q.length === 1
      ? q[0].idempotency_key
      : `batch-${q.map((item) => item.idempotency_key).join(",").slice(0, 96)}`;
    try {
      const res = await fetch(`/api/v1/kiosk/${encodeURIComponent(tenantId)}/${encodeURIComponent(spaceId)}/sync`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": batchIdempotencyKey,
        },
        body: JSON.stringify({ actions: q, sent_at: new Date().toISOString() }), // so that a wrong clock here does no harm
      });
      if (res.status === 401 || res.status === 403) {
        authBlocked = true;
        if (syncRetryTimer) {
          clearTimeout(syncRetryTimer);
          syncRetryTimer = null;
        }
        showToast("This screen is not set up for this room any more. Ask an administrator for a new setup link.", true);
        fetchStatus();
        return;
      }
      if (!res.ok) {
        const { detail } = await res.json().catch(() => ({}));
        throw Object.assign(new Error(typeof detail === "string" ? detail : "This did not work. Ask the staff."), { status: res.status });
      }
      const out = await res.json();
      succeeded = true;
      authBlocked = false;
      syncRetryMs = 2000;
      const emittedIds = Array.isArray(out.emitted_event_ids) ? out.emitted_event_ids : [];
      emittedIds.forEach((eid) => rememberSyncKey(`evt:${eid}`));
      const remaining = loadQueue().filter((item) => !sentKeys.has(item.idempotency_key));
      saveQueue(remaining);
      updateLastSyncedBadge(new Date().toISOString());
      const appliedCount = out.applied ?? out.processed_count ?? 0;
      const dedupCount = out.deduplicated ?? out.deduplicated_count ?? 0;
      showToast(appliedCount || !dedupCount ? whatHappened(out, q) : "This had already arrived.");
      if (fetchTimer) {
        clearTimeout(fetchTimer);
        fetchTimer = null;
      }
      const lastEventId = emittedIds.length ? emittedIds[emittedIds.length - 1] : null;
      broadcastKioskUpdate(q[q.length - 1]?.action_type || "KIOSK_SYNC", lastEventId);
      await fetchStatus();
    } catch (err) {
      const refused = /^4/.test(err.status) && err.status !== 408 && err.status !== 429;
      if (refused) saveQueue(loadQueue().filter((item) => !sentKeys.has(item.idempotency_key))); // asking again would not change the answer
      else showConnection(false);
      showToast(refused ? err.message : "It could not be sent yet. It is kept here and sent later.", true);
      scheduleSyncRetry();
    } finally {
      syncInFlight = false;
      if (succeeded && (syncPending || loadQueue().length > 0)) {
        syncPending = false;
        if (navigator.onLine) {
          await syncQueue();
        }
      } else {
        syncPending = false;
      }
    }
  }

  function handleSseEvent(ev) {
    try {
      const parsed = JSON.parse(ev.data);
      if (!parsed || parsed.event_type === "HEARTBEAT" || parsed.event_type === "STREAM_CONNECTED") return;
      const eventId = parsed.id || ev.lastEventId || null;
      if (eventId && rememberSyncKey(`evt:${eventId}`)) return;
      const evSpaceId = parsed.space_id || (parsed.payload && parsed.payload.space_id) || null;
      if (!isRelevantToThisRoom(evSpaceId, parsed.event_type)) return;
      scheduleStatusFetch(100);
    } catch {
      // ignore non-JSON SSE keepalives
    }
  }

  function connectSSE() {
    if (sse) sse.close();
    if (document.body.classList.contains("not-set-up")) return; // it would only be refused
    try {
      sse = new EventSource(`/api/v1/stream/${encodeURIComponent(tenantId)}`);
      sse.onopen = () => {
        retryMs = 1000;
        if (!connected) fetchStatus(); // the connection is back: find out what happened in the meantime
      };
      sse.onmessage = handleSseEvent;
      [
        "QR_CHECK_IN", "QR_CLAIM_ADHOC", "EARLY_RELEASE", "QR_EARLY_RELEASE", "QR_ACTION",
        "IOT_WEBHOOK", "GHOST_EVALUATION", "GHOST_ROOM_RELEASED",
        "WIFI_SNMP_BATCH_INGESTED", "SCHEDULE_BOOKED", "ROOM_TURNOVER_COMPLETE",
        "WORK_ORDER_CREATED", "WORK_ORDER_RESOLVED", "SLA_ESCALATION_ALERT",
        "HIERARCHY_CASCADE", "BMS_THROTTLE_EXECUTED", "SPATIAL_LAYOUT_PUBLISHED",
      ].forEach((ev) => {
        sse.addEventListener(ev, handleSseEvent);
      });
      sse.onerror = () => {
        sse.close();
        fetchStatus(); // says whether the server can be reached
        setTimeout(connectSSE, retryMs);
        retryMs = Math.min(retryMs * 2, 30000);
      };
    } catch {
      // Fallback gracefully
    }
  }

  if ("serviceWorker" in navigator) {
    // Keep this page itself too, so that the tablet can start again without a connection.
    navigator.serviceWorker.register("/sw.js").then(() => navigator.serviceWorker.ready).then(async () => {
      const [name] = await caches.keys();
      if (name) await (await caches.open(name)).add(window.location.pathname);
    }).catch(() => undefined);
  }

  window.addEventListener("online", () => {
    fetchStatus();
    syncQueue();
    connectSSE();
  });
  window.addEventListener("offline", () => showConnection(false));

  $("btnKioskCheckIn").addEventListener("click", () => enqueueOrExecute("QR_CHECK_IN"));
  $("btnKioskClassHere").addEventListener("click", () => enqueueOrExecute("CLASS_IS_HERE"));
  $("btnKioskRelease").addEventListener("click", () => enqueueOrExecute("EARLY_RELEASE", { reason_code: "FINISHED_EARLY" }));
  $("btnKioskTurnover").addEventListener("click", () => enqueueOrExecute("TURNOVER_COMPLETE"));
  $("btnKioskFault").addEventListener("click", () => $("faultDialog").showModal());
  $("btnFaultCancel").addEventListener("click", () => $("faultDialog").close());
  $("faultDialog").addEventListener("close", () => $("faultForm").reset());
  $("faultForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const description = new FormData(e.target).get("description").trim();
    $("faultDialog").close();
    if (description) enqueueOrExecute("REPORT_FAULT", { description, priority: "HIGH" });
  });
  $("btnKioskSyncNow").addEventListener("click", () => syncQueue(true));

  async function start() {
    await registerDevice().catch(() => undefined);
    await fetchStatus();
    renderQueue();
    connectSSE();
    syncQueue();
  }
  window.loadKiosk = fetchStatus; // the voice assistant calls this after a command
  start();
})();
