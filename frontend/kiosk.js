/* OmniSpace Room Kiosk Mode — Live SSE + Idempotent Offline Queue */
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
  let lastSelfSyncAt = 0;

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

  let campusTimeZone = "Asia/Kolkata";
  function clock(iso) {
    return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: campusTimeZone });
  }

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
    el.style.background = isErr ? "#450a0a" : "#0c4a6e";
    el.style.borderColor = isErr ? "#ef4444" : "#38bdf8";
    el.classList.remove("hidden");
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

  function renderQueue() {
    const q = loadQueue();
    const badge = $("kioskQueueBadge");
    if (badge) badge.textContent = `Queued: ${q.length}`;
    const list = $("kioskQueueList");
    if (!list) return;
    if (!q.length) {
      list.textContent = "No pending offline actions. All room operations are synced.";
      return;
    }
    list.replaceChildren(...q.map((item) => {
      const row = document.createElement("div");
      row.style.cssText = "padding:6px 0;border-bottom:1px solid #1e293b";
      row.textContent = `${item.action_type} (${item.client_timestamp})`;
      return row;
    }));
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

  function renderStatus(data) {
    if (!data || !data.space) return;
    lookAgainAt(data.changes_at);
    campusTimeZone = data.timezone || campusTimeZone;
    const sp = data.space;
    $("kioskVerticalBadge").textContent = data.vertical_display_name || data.vertical_id;
    $("kioskRoomCode").textContent = `${sp.code} — ${sp.name}`;
    $("kioskRoomMeta").textContent = `${sp.building_name || ""} • ${sp.floor_name || ""} • Capacity: ${sp.capacity} • Zero-PII Count: ${sp.anon_device_count}`;
    const pill = $("kioskStatusPill");
    pill.textContent = sp.live_state || "AVAILABLE";
    pill.style.background = sp.color_hex || "#10b981";
    pill.style.color = "#020617";
    $("kioskHero").style.borderColor = sp.color_hex || "#10b981";

    const bookingsBox = $("kioskBookingsBox");
    // Checked against the clock here too, because the data can be from before the connection was lost.
    const bookings = [data.current_booking, data.next_booking].filter(Boolean);
    const cur = bookings.find((b) => new Date(b.start_time) <= serverNow() && serverNow() < new Date(b.end_time));
    const nxt = bookings.find((b) => new Date(b.start_time) > serverNow());
    bookingsBox.innerHTML = `
      <div style="margin-bottom:8px"><strong>Current:</strong> ${cur ? `${esc(cur.title)} (${clock(cur.start_time)}–${clock(cur.end_time)})` : "Open / Unscheduled"}</div>
      <div><strong>Next:</strong> ${nxt ? `${esc(nxt.title)} (${clock(nxt.start_time)}–${clock(nxt.end_time)})` : "No upcoming booking"}</div>
    `;

    const woBox = $("kioskWorkOrdersBox");
    const wos = data.open_work_orders || [];
    woBox.innerHTML = wos.length
      ? wos.map((w) => `<div style="margin-bottom:6px"><strong>${esc(w.ticket_id)}</strong> (${esc(w.sla_status || w.status)}): ${esc(w.description)}</div>`).join("")
      : "No active maintenance work orders.";
  }

  function updateLastSyncedBadge(isoTimestamp) {
    const el = $("kioskLastSyncedBadge");
    if (!el) return;
    const ts = isoTimestamp || new Date().toISOString();
    el.dataset.lastSynced = ts;
    el.textContent = `Last synced: ${clock(ts)}`;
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
      if (res.status === 401 || res.status === 403) {
        localStorage.removeItem(CACHE_KEY);
        $("kioskRoomCode").textContent = "This screen is not set up yet";
        $("kioskRoomMeta").textContent = "Ask an administrator to open this room in OmniSpace and choose Set Up Door Kiosk.";
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (reqSeq >= latestAppliedFetchSeq) {
        latestAppliedFetchSeq = reqSeq;
        clockOffsetMs = new Date(data.timestamp) - Date.now();
        localStorage.setItem(CACHE_KEY, JSON.stringify(data));
        renderStatus(data);
        updateLastSyncedBadge(new Date().toISOString());
      }
    } catch {
      const cached = localStorage.getItem(CACHE_KEY);
      if (cached) renderStatus(JSON.parse(cached));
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
      showToast(`Offline mode: queued ${actionType} (${item.idempotency_key}) for automatic sync.`);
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
        body: JSON.stringify({ actions: q }),
      });
      if (res.status === 401 || res.status === 403) {
        authBlocked = true;
        if (syncRetryTimer) {
          clearTimeout(syncRetryTimer);
          syncRetryTimer = null;
        }
        showToast("This screen is not set up for this room. Ask an administrator for a new setup link.", true);
        return;
      }
      if (!res.ok) throw new Error(`Sync failed (${res.status})`);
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
      showToast(`Synced ${appliedCount} action(s) (${dedupCount === true ? q.length : dedupCount} deduplicated).`);
      lastSelfSyncAt = Date.now();
      if (fetchTimer) {
        clearTimeout(fetchTimer);
        fetchTimer = null;
      }
      const lastEventId = emittedIds.length ? emittedIds[emittedIds.length - 1] : null;
      broadcastKioskUpdate(q[q.length - 1]?.action_type || "KIOSK_SYNC", lastEventId);
      await fetchStatus();
    } catch (err) {
      showToast(`Offline sync deferred (${err.message}). Queue preserved in localStorage.`, true);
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
    const badge = $("kioskNetBadge");
    try {
      sse = new EventSource(`/api/v1/stream/${encodeURIComponent(tenantId)}`);
      sse.onopen = () => {
        retryMs = 1000;
        if (badge) {
          badge.textContent = "Online • Live SSE";
          badge.className = "badge AVAILABLE";
        }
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
        if (badge) {
          badge.textContent = navigator.onLine ? "Reconnecting SSE..." : "Offline (Queue Active)";
          badge.className = "badge WARNING";
        }
        setTimeout(connectSSE, retryMs);
        retryMs = Math.min(retryMs * 2, 30000);
      };
    } catch {
      // Fallback gracefully
    }
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  }

  window.addEventListener("online", () => {
    syncQueue();
    connectSSE();
  });
  window.addEventListener("offline", () => {
    const badge = $("kioskNetBadge");
    if (badge) {
      badge.textContent = "Offline (Queue Active)";
      badge.className = "badge WARNING";
    }
  });

  $("btnKioskCheckIn").addEventListener("click", () => enqueueOrExecute("QR_CHECK_IN"));
  $("btnKioskRelease").addEventListener("click", () => enqueueOrExecute("EARLY_RELEASE", { reason_code: "FINISHED_EARLY" }));
  $("btnKioskTurnover").addEventListener("click", () => enqueueOrExecute("TURNOVER_COMPLETE"));
  $("btnKioskFault").addEventListener("click", () => {
    const desc = window.prompt("Describe the room fault (zero PII/PHI):", "HVAC / AV Equipment Fault") || "Kiosk Fault Report";
    enqueueOrExecute("REPORT_FAULT", { description: desc, priority: "HIGH", sla_category: "classroom_ac_fault" });
  });
  $("btnKioskSyncNow").addEventListener("click", () => syncQueue(true));

  renderQueue();
  registerDevice().catch(() => undefined).then(() => {
    fetchStatus();
    connectSSE();
    syncQueue();
  });
})();
