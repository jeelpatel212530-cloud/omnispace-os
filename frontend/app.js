const state = {
  tenantId: "horizon-univ",
  role: "CENTRAL_ADMIN",
  selectedSpaceId: null,
  selectedFloorKey: "ALL",
  selectedWayfindingBuildingId: null,
  selectedWayfindingFloor: "ALL",
  wayfindingTargetSpaceId: null,
  data: null,
  authUser: null,
  roleSwitch: {
    eligible: false,
    enabled: false,
    verified_role: null,
    can_assume_master_owner: false,
    allowed_roles: [],
  },
  demoMasterIdentity: null,
  demoRoleSwitchEnabled: true,
  roleBadges: {
    MASTER_OWNER: { role: "MASTER_OWNER", label: "Master Owner", emblem_name: "Shadow Wolf", logo_url: "/static/badges/shadow-wolf.svg", customizable: true },
    MASTER_ADMIN: { role: "MASTER_ADMIN", label: "Master Admin", emblem_name: "Service Provider Crest", logo_url: "/static/badges/master-admin.svg", customizable: true },
    PLATFORM_ADMIN: { role: "PLATFORM_ADMIN", label: "Platform Admin", emblem_name: "Cloud Control Shield", logo_url: "/static/badges/platform-admin.svg", customizable: false },
    ON_PREM_ADMIN: { role: "ON_PREM_ADMIN", label: "On-Prem Admin", emblem_name: "Edge Fortress Shield", logo_url: "/static/badges/on-prem-admin.svg", customizable: false },
    CENTRAL_ADMIN: { role: "CENTRAL_ADMIN", label: "Org Admin", emblem_name: "Institutional Crown", logo_url: "/static/badges/org-admin.svg", customizable: false },
    FACILITY_MANAGER: { role: "FACILITY_MANAGER", label: "Manager", emblem_name: "Operations Gear", logo_url: "/static/badges/manager.svg", customizable: false },
    INSTRUCTOR: { role: "INSTRUCTOR", label: "Teacher", emblem_name: "Academic Crest", logo_url: "/static/badges/teacher.svg", customizable: false },
    STANDARD_USER: { role: "STANDARD_USER", label: "Member", emblem_name: "Verified Member", logo_url: "/static/badges/member.svg", customizable: false },
  },
};

function toast(msg, isErr = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.borderColor = isErr ? "#ef4444" : "#3b82f6";
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 4000);
}

function parseRetryAfterSeconds(headerVal, bodyVal) {
  const raw = headerVal == null ? "" : String(headerVal).trim();
  if (raw) {
    if (/^\d+(?:\.\d+)?$/.test(raw)) {
      const sec = Number(raw);
      if (Number.isFinite(sec) && sec >= 0) return sec;
    }
    const parsedMs = typeof Date.parse === "function" ? Date.parse(raw) : new Date(raw).getTime();
    if (Number.isFinite(parsedMs)) {
      return Math.max(0, (parsedMs - Date.now()) / 1000);
    }
  }
  const bodySec = Number(bodyVal || 0);
  return Number.isFinite(bodySec) && bodySec > 0 ? bodySec : 0;
}

async function api(url, opts = {}) {
  const method = String(opts.method || "GET").toUpperCase();
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...(method === "GET" ? { cache: "no-store" } : {}),
    ...opts,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(`${res.status}: ${body.detail || res.statusText}`);
    err.status = res.status;
    err.institutionClosed = res.headers?.get?.("X-Access-Reason") === "institution-closed";
    const raHdr = res.headers && typeof res.headers.get === "function" ? res.headers.get("Retry-After") : null;
    if (typeof parseRetryAfterSeconds === "function") {
      err.retryAfterSeconds = parseRetryAfterSeconds(raHdr, body.retry_after_seconds);
    } else {
      const raw = raHdr == null ? "" : String(raHdr).trim();
      let sec = 0;
      if (raw && /^\d+(?:\.\d+)?$/.test(raw)) {
        sec = Number(raw);
      } else if (raw) {
        const ms = typeof Date.parse === "function" ? Date.parse(raw) : new Date(raw).getTime();
        if (Number.isFinite(ms)) sec = Math.max(0, (ms - Date.now()) / 1000);
        else sec = Number(body.retry_after_seconds || 0);
      } else {
        sec = Number(body.retry_after_seconds || 0);
      }
      err.retryAfterSeconds = Number.isFinite(sec) && sec > 0 ? sec : 0;
    }
    throw err;
  }
  if (
    ["POST", "PATCH", "PUT", "DELETE"].includes(method) &&
    typeof window.notifyOmniSpaceCrossTab === "function"
  ) {
    let reqSpaceId = null;
    if (typeof opts.body === "string" && opts.body.trim().startsWith("{")) {
      try {
        const parsedReq = JSON.parse(opts.body);
        if (parsedReq && parsedReq.space_id) reqSpaceId = parsedReq.space_id;
      } catch (_e) {}
    }
    const resolvedSpaceId =
      (body && (body.space_id || (body.booked_event && body.booked_event.space_id) || (body.work_order && body.work_order.space_id))) ||
      reqSpaceId ||
      null;
    const resolvedEventId = (body && body.event_id) || null;
    window.notifyOmniSpaceCrossTab(state.tenantId, `API_${method}`, resolvedSpaceId, resolvedEventId);
  }
  return body;
}

function showBox(id, obj, isErr = false) {
  const el = document.getElementById(id);
  if (!el) return;
  el.style.borderColor = isErr ? "#ef4444" : "";
  el.textContent = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2);
  el.classList.remove("hidden");
}

function parseFilenameFromDisposition(headerVal, fallback) {
  if (!headerVal) return fallback;
  const utf8Match = headerVal.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match && utf8Match[1]) {
    try { return decodeURIComponent(utf8Match[1].trim()); } catch (_e) {}
  }
  const plainMatch = headerVal.match(/filename="?([^";]+)"?/i);
  if (plainMatch && plainMatch[1]) return plainMatch[1].trim();
  return fallback;
}

function triggerBlobDownload(blob, filename) {
  const objectUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = objectUrl;
  a.download = filename;
  a.rel = "noopener";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  setTimeout(() => {
    a.remove();
    URL.revokeObjectURL(objectUrl);
  }, 1500);
}

async function downloadFromApi(url, {
  buttonEl = null,
  busyLabel = "Exporting...",
  fallbackFilename = "download.bin",
  outputBoxId = null,
  method = "GET",
  body = undefined,
} = {}) {
  const origLabel = buttonEl ? buttonEl.textContent : "";
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = busyLabel;
  }
  try {
    const fetchOpts = { method, credentials: "same-origin" };
    if (body !== undefined) {
      fetchOpts.headers = { "Content-Type": "application/json" };
      fetchOpts.body = typeof body === "string" ? body : JSON.stringify(body);
    }
    const res = await fetch(url, fetchOpts);
    if (!res.ok) {
      const errText = await res.text();
      let detail = errText || res.statusText;
      try {
        const parsed = JSON.parse(errText);
        if (parsed && parsed.detail) detail = parsed.detail;
      } catch (_e) {}
      throw new Error(`${res.status}: ${detail}`);
    }
    const blob = await res.blob();
    const filename = parseFilenameFromDisposition(
      res.headers.get("Content-Disposition"),
      fallbackFilename
    );
    triggerBlobDownload(blob, filename);
    const result = {
      status: "downloaded",
      filename,
      bytes: blob.size,
      content_type: res.headers.get("Content-Type") || blob.type || "application/octet-stream",
    };
    if (outputBoxId) showBox(outputBoxId, result, false);
    toast(`Downloaded ${filename} (${blob.size} bytes).`);
    return { ...result, blob };
  } catch (err) {
    if (outputBoxId) showBox(outputBoxId, { error: err.message }, true);
    toast(`Export failed: ${err.message}`, true);
    return null;
  } finally {
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = origLabel;
    }
  }
}

function openUrlInNewTabOrSelf(url) {
  const win = window.open(url, "_blank", "noopener");
  if (!win) window.location.assign(url);
}

window.toast = toast;
window.omnispaceParseFilename = parseFilenameFromDisposition;
window.omnispaceTriggerBlobDownload = triggerBlobDownload;
window.omnispaceDownloadFromApi = downloadFromApi;

let refreshStateInFlight = false;
let refreshStatePending = false;
let refreshStateSeq = 0;
let latestAppliedStateSeq = 0;
const INITIAL_429_MAX_AUTO_RETRY_SECONDS = 15;
let refreshStatePendingManual = false;
let refreshStateRetryTimer = null;
let refreshStateRetryCount = 0;
let refreshStateBlockedUntil = 0;

function clearRefreshRetryTimer() {
  if (refreshStateRetryTimer) {
    clearTimeout(refreshStateRetryTimer);
    refreshStateRetryTimer = null;
  }
}

function setRetryableDbBadge(label, title) {
  const dbBadge = document.getElementById("dbBadge");
  if (!dbBadge) return;
  dbBadge.textContent = label;
  dbBadge.className = "badge MAINTENANCE_ACTIVE";
  dbBadge.style.cursor = "pointer";
  dbBadge.title = title || "Click to retry loading dashboard state";
  dbBadge.onclick = () => {
    const now = Date.now();
    if (refreshStateBlockedUntil > now) {
      const remainingMs = Math.max(500, refreshStateBlockedUntil - now);
      const remainingSec = Math.max(1, Math.ceil(Math.max(0, remainingMs - 150) / 1000));
      dbBadge.textContent = `DB: Rate limited — wait ${remainingSec}s & click to retry`;
      dbBadge.title = `Retry available in ${remainingSec}s`;
      toast(`Rate limited — wait ${remainingSec}s before retrying.`, true);
      return;
    }
    dbBadge.onclick = null;
    dbBadge.style.cursor = "";
    dbBadge.textContent = "DB: Retrying...";
    dbBadge.className = "badge WARNING";
    refreshState({ manual: true });
  };
}

async function refreshState(opts = {}) {
  const forceManual = Boolean(opts && opts.manual);
  const now = Date.now();
  // Coordinate ALL refresh paths (including manual retry clicks) under one Retry-After cooldown
  if (refreshStateBlockedUntil > now) {
    if (forceManual) {
      const remainingMs = Math.max(500, refreshStateBlockedUntil - now);
      const remainingSec = Math.max(1, Math.ceil(Math.max(0, remainingMs - 150) / 1000));
      setRetryableDbBadge(
        `DB: Rate limited — wait ${remainingSec}s & click to retry`,
        `Retry available in ${remainingSec}s`,
      );
      toast(`Rate limited — wait ${remainingSec}s before retrying.`, true);
    }
    return;
  }
  if (refreshStateInFlight) {
    if (forceManual) {
      refreshStatePending = true;
      refreshStatePendingManual = true;
    } else if (refreshStateBlockedUntil <= now) {
      refreshStatePending = true;
    }
    return;
  }
  if (forceManual) {
    clearRefreshRetryTimer();
  }
  refreshStateInFlight = true;
  const reqSeq = ++refreshStateSeq;
  try {
    const nextData = await api(`/api/v1/state?tenant_id=${encodeURIComponent(state.tenantId)}`);
    if (reqSeq >= latestAppliedStateSeq) {
      latestAppliedStateSeq = reqSeq;
      refreshStateRetryCount = 0;
      refreshStateBlockedUntil = 0;
      clearRefreshRetryTimer();
      const dbBadge = document.getElementById("dbBadge");
      if (dbBadge) {
        dbBadge.className = "badge HEALTHY";
        dbBadge.style.cursor = "";
        dbBadge.title = "";
        dbBadge.onclick = null;
      }
      state.data = nextData;
      if (typeof window !== "undefined") window.platformAccess?.hideClosed();
      if (typeof syncTenantOptions === "function") syncTenantOptions(nextData.organizations);
      renderAll();
      await loadOrgDirectory();
    }
  } catch (err) {
    if (err && err.institutionClosed) {
      state.data = null;
      state.selectedSpaceId = null;
      if (typeof window !== "undefined") window.platformAccess?.showClosed();
    } else if (err && err.status === 429) {
      const waitSec = err.retryAfterSeconds > 0 ? Math.ceil(err.retryAfterSeconds) : 2;
      const retryMs = Math.max(500, waitSec * 1000 + 150);
      const nextDeadline = Date.now() + retryMs;
      // Always advance deadline monotonically and clear any earlier timer/pending refresh
      refreshStateBlockedUntil = Math.max(refreshStateBlockedUntil, nextDeadline);
      refreshStatePending = false;
      refreshStatePendingManual = false;
      clearRefreshRetryTimer();

      const remainingMs = Math.max(500, refreshStateBlockedUntil - Date.now());
      const remainingSec = Math.max(1, Math.ceil(Math.max(0, remainingMs - 150) / 1000));
      const dbBadge = document.getElementById("dbBadge");
      if (!state.data) {
        if (!forceManual && remainingSec <= INITIAL_429_MAX_AUTO_RETRY_SECONDS && refreshStateRetryCount < 1) {
          refreshStateRetryCount += 1;
          if (dbBadge) {
            dbBadge.textContent = `DB: Rate limited — retrying in ${remainingSec}s...`;
            dbBadge.className = "badge WARNING";
            dbBadge.style.cursor = "";
            dbBadge.title = "";
            dbBadge.onclick = null;
          }
          refreshStateRetryTimer = setTimeout(() => {
            refreshStateRetryTimer = null;
            refreshState();
          }, remainingMs);
          toast(`Rate limited on initial load — retrying automatically in ${remainingSec}s.`, true);
        } else {
          refreshStateRetryCount = Math.max(refreshStateRetryCount, 1);
          setRetryableDbBadge(
            `DB: Rate limited — wait ${remainingSec}s & click to retry`,
            "Click to retry loading dashboard state",
          );
          toast(`Rate limited (Retry-After ${remainingSec}s). Wait ${remainingSec}s then click the DB badge to retry.`, true);
        }
      } else {
        setRetryableDbBadge(
          `DB: Rate limited — wait ${remainingSec}s & click to retry`,
          "Click to retry refreshing dashboard state",
        );
        toast(`Rate limited — pausing background refreshes for ${remainingSec}s.`, true);
      }
    } else {
      clearRefreshRetryTimer();
      refreshStatePending = false;
      refreshStatePendingManual = false;
      const statusLabel = err && err.status === 401
        ? "Sign in required"
        : err && err.status
        ? `DB: Unavailable (${err.status}) — click to retry`
        : "DB: Connection error — click to retry";
      setRetryableDbBadge(statusLabel, "Click to retry loading dashboard state");
      toast((err && err.message) || "Failed to load dashboard state", true);
    }
  } finally {
    refreshStateInFlight = false;
    if (refreshStatePending) {
      const runManual = refreshStatePendingManual;
      refreshStatePending = false;
      refreshStatePendingManual = false;
      if (refreshStateBlockedUntil <= Date.now()) {
        refreshState(runManual ? { manual: true } : {});
      }
    }
  }
}
window.refreshOmniSpaceState = refreshState;

function escapeSvg(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// A value used as an argument inside an inline onclick/onchange attribute.
function jsArg(val) {
  return escapeSvg(JSON.stringify(String(val ?? "")));
}

function truncateSvg(val, maxLen) {
  const s = String(val ?? "");
  return s.length > maxLen ? `${s.slice(0, maxLen - 1)}…` : s;
}

function renderFloorWiseDigitalTwin(d) {
  const svg = document.getElementById("floorplanSvg");
  const filterBar = document.getElementById("floorFilterBar");
  if (!svg) return;

  // Group spaces floor-wise by (building_name + floor_name)
  const floorMap = new Map();
  (d.spaces || []).forEach((s) => {
    const floorName = s.floor_name || "Floor 1";
    const bldgName = s.building_name || "Campus Block";
    const key = `${s.building_id || bldgName}::${s.floor_id || floorName}`;
    if (!floorMap.has(key)) {
      floorMap.set(key, {
        key,
        floorName,
        bldgName,
        spaces: [],
      });
    }
    floorMap.get(key).spaces.push(s);
  });

  // Sort floors cleanly: Floor 1, Floor 2, ... then by building name
  const floorGroups = Array.from(floorMap.values()).sort((a, b) => {
    const na = parseInt((a.floorName.match(/\d+/) || ["0"])[0], 10);
    const nb = parseInt((b.floorName.match(/\d+/) || ["0"])[0], 10);
    if (na !== nb) return na - nb;
    return a.bldgName.localeCompare(b.bldgName);
  });

  if (state.selectedFloorKey !== "ALL" && !floorGroups.some((g) => g.key === state.selectedFloorKey)) {
    state.selectedFloorKey = "ALL";
  }

  // Render Floor Filter Pills
  if (filterBar) {
    const totalRooms = (d.spaces || []).length;
    const pills = [
      `<button type="button" class="floor-pill ${state.selectedFloorKey === "ALL" ? "active" : ""}" data-floor-key="ALL">All Floors (${totalRooms})</button>`,
      ...floorGroups.map((g) => `
        <button type="button" class="floor-pill ${state.selectedFloorKey === g.key ? "active" : ""}" data-floor-key="${escapeSvg(g.key)}">
          ${escapeSvg(g.floorName)} — ${escapeSvg(g.bldgName)} (${g.spaces.length})
        </button>
      `),
    ];
    filterBar.innerHTML = pills.join("");
    filterBar.querySelectorAll(".floor-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedFloorKey = btn.dataset.floorKey;
        renderFloorWiseDigitalTwin(state.data);
      });
    });
  }

  const visibleGroups = state.selectedFloorKey === "ALL"
    ? floorGroups
    : floorGroups.filter((g) => g.key === state.selectedFloorKey);

  // Guaranteed zero-overlap architectural grid constants (viewBox width = 960)
  const svgW = 960;
  const outerPad = 18;
  const bandX = outerPad;
  const bandW = svgW - outerPad * 2; // 924
  const bandPadX = 18;
  const headerH = 44;
  const cols = 3;
  const gapX = 16;
  const gapY = 16;
  const cardW = Math.floor((bandW - bandPadX * 2 - gapX * (cols - 1)) / cols); // 285
  const cardH = 148;
  const bandPadBottom = 18;
  const bandGapY = 18;

  let curY = outerPad;
  const fragments = [];

  if (visibleGroups.length === 0) {
    const emptyH = 140;
    fragments.push(`
      <g class="floor-band">
        <rect x="${bandX}" y="${curY}" width="${bandW}" height="${emptyH}" rx="12"
              fill="#0c1426" stroke="#223456" stroke-width="1.25" />
        <text x="${svgW / 2}" y="${curY + 62}" text-anchor="middle" fill="#e2e8f0" font-size="16" font-weight="600">
          No spaces configured yet for this institution.
        </text>
        <text x="${svgW / 2}" y="${curY + 90}" text-anchor="middle" fill="#94a3b8" font-size="13">
          Add rooms in Grid Builder or Organization Vault to populate the live digital twin.
        </text>
      </g>
    `);
    curY += emptyH + bandGapY;
  }

  visibleGroups.forEach((grp) => {
    const rooms = [...grp.spaces].sort((a, b) => a.code.localeCompare(b.code));
    const rows = Math.max(1, Math.ceil(rooms.length / cols));
    const bandH = headerH + 14 + rows * cardH + (rows - 1) * gapY + bandPadBottom;

    const availCount = rooms.filter((r) => r.live_state === "AVAILABLE").length;
    const occCount = rooms.filter((r) => r.live_state === "OCCUPIED").length;
    const maintCount = rooms.filter((r) => r.live_state === "MAINTENANCE_ACTIVE").length;
    const statsText = `${rooms.length} room${rooms.length === 1 ? "" : "s"}  •  ${availCount} available  •  ${occCount} occupied${maintCount ? `  •  ${maintCount} maint` : ""}`;

    // Floor Section Container & Header Bar
    fragments.push(`
      <g class="floor-band">
        <rect x="${bandX}" y="${curY}" width="${bandW}" height="${bandH}" rx="12"
              fill="#0c1426" stroke="#223456" stroke-width="1.25" />
        <rect x="${bandX}" y="${curY}" width="${bandW}" height="${headerH}" rx="12"
              fill="#111e38" />
        <rect x="${bandX}" y="${curY + headerH - 10}" width="${bandW}" height="10" fill="#111e38" />
        <line x1="${bandX}" y1="${curY + headerH}" x2="${bandX + bandW}" y2="${curY + headerH}" stroke="#223456" stroke-width="1" />
        <rect x="${bandX + 14}" y="${curY + 11}" width="72" height="22" rx="11" fill="#1d355e" stroke="#3b82f6" stroke-width="1" />
        <text x="${bandX + 50}" y="${curY + 26}" text-anchor="middle" fill="#e0f2fe" font-size="11.5" font-weight="700">${escapeSvg(grp.floorName)}</text>
        <text x="${bandX + 98}" y="${curY + 27}" fill="#f8fafc" font-size="14" font-weight="700">${escapeSvg(grp.bldgName)}</text>
        <text x="${bandX + bandW - 16}" y="${curY + 26}" text-anchor="end" fill="#94a3b8" font-size="11.5" font-weight="500">${escapeSvg(statsText)}</text>
      </g>
    `);

    // Room Cards Grid inside this Floor Band
    const gridStartY = curY + headerH + 14;
    rooms.forEach((s, idx) => {
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      const x = bandX + bandPadX + col * (cardW + gapX);
      const y = gridStartY + row * (cardH + gapY);
      const isSelected = s.space_id === state.selectedSpaceId;
      const strokeColor = isSelected ? "#ffffff" : s.color_hex;
      const strokeW = isSelected ? 3 : 1.5;

      const stateLabel = s.live_state.replace(/_/g, " ");
      const pin = s.open_work_orders > 0
        ? `<circle cx="${x + cardW - 18}" cy="${y + 24}" r="10" fill="#ef4444" stroke="#fff" stroke-width="1.5"/>
           <text x="${x + cardW - 18}" y="${y + 28}" text-anchor="middle" fill="#fff" font-size="12" font-weight="800">!</text>`
        : "";
      const excl = s.bms_exclusion_zone
        ? `<rect x="${x + cardW - 186}" y="${y + cardH - 29}" width="86" height="20" rx="10" fill="rgba(245,158,11,0.18)" stroke="rgba(245,158,11,0.55)" stroke-width="1" />
           <text x="${x + cardW - 143}" y="${y + cardH - 15.5}" text-anchor="middle" fill="#fcd34d" font-size="9" font-weight="700">BMS EXCL</text>`
        : "";
      const navBtn = `
        <g class="svg-nav-btn" data-nav-space="${escapeSvg(s.space_id)}">
          <rect x="${x + cardW - 92}" y="${y + cardH - 29}" width="80" height="20" rx="10" fill="rgba(59,130,246,0.22)" stroke="#3b82f6" stroke-width="1" />
          <text x="${x + cardW - 52}" y="${y + cardH - 15.5}" text-anchor="middle" fill="#e0f2fe" font-size="9.5" font-weight="700">Navigate ↗</text>
        </g>`;

      fragments.push(`
        <g class="room-group" data-space-id="${escapeSvg(s.space_id)}">
          <rect class="room-card-bg" x="${x}" y="${y}" width="${cardW}" height="${cardH}" rx="10"
                fill="${s.color_hex}24" stroke="${strokeColor}" stroke-width="${strokeW}" />
          <rect x="${x}" y="${y}" width="${cardW}" height="7" rx="3" fill="${escapeSvg(s.color_hex)}" />
          <text x="${x + 14}" y="${y + 34}" fill="#f8fafc" font-size="18" font-weight="800">${escapeSvg(s.code)}</text>
          <text x="${x + 14}" y="${y + 56}" fill="#e2e8f0" font-size="13" font-weight="500">${escapeSvg(truncateSvg(s.name, 28))}</text>
          <text x="${x + 14}" y="${y + 78}" fill="#94a3b8" font-size="12">Cap: ${escapeSvg(s.capacity)}  •  Devices: ${escapeSvg(s.anon_device_count)}</text>
          <text x="${x + 14}" y="${y + 98}" fill="#64748b" font-size="11">${escapeSvg(truncateSvg(s.zone_name || s.type, 32))}</text>
          <text x="${x + 14}" y="${y + cardH - 14}" fill="${escapeSvg(s.color_hex)}" font-size="10.5" font-weight="700">${escapeSvg(truncateSvg(stateLabel, 14))}</text>
          ${excl}
          ${navBtn}
          ${pin}
        </g>
      `);
    });

    curY += bandH + bandGapY;
  });

  const totalH = Math.max(460, curY);
  svg.setAttribute("viewBox", `0 0 ${svgW} ${totalH}`);
  svg.innerHTML = fragments.join("");

  svg.querySelectorAll("[data-nav-space]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      openNavModalForRoom(btn.dataset.navSpace);
    });
  });
  svg.querySelectorAll(".room-group").forEach((g) => {
    g.addEventListener("click", () => {
      state.selectedSpaceId = g.dataset.spaceId;
      renderFloorWiseDigitalTwin(state.data);
      loadRoomInspector(state.selectedSpaceId);
    });
  });
}

function switchActiveTab(tabId) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === tabId));
}
window.omnispaceSwitchTab = switchActiveTab;
window.getOmniSpaceContext = () => ({ tenantId: state.tenantId, role: state.role, spaceId: state.selectedSpaceId });

window.openBuildingWayfinding = (buildingId, spaceId = null) => {
  state.selectedWayfindingBuildingId = buildingId;
  state.wayfindingTargetSpaceId = spaceId;
  if (spaceId && state.data) {
    const sp = state.data.spaces.find((s) => s.space_id === spaceId);
    state.selectedWayfindingFloor = sp ? (sp.floor_name || "Floor 1") : "ALL";
  } else {
    state.selectedWayfindingFloor = "ALL";
  }
  switchActiveTab("tab-wayfinding");
  if (state.data) renderBuildingWayfinding(state.data);
};

function buildExternalNavLinks(target) {
  const hasLat = target && target.latitude != null && target.latitude !== "" && Number.isFinite(Number(target.latitude));
  const hasLng = target && target.longitude != null && target.longitude !== "" && Number.isFinite(Number(target.longitude));
  if (!hasLat || !hasLng) {
    return { hasCoords: false, lat: null, lng: null };
  }
  const lat = Number(target.latitude);
  const lng = Number(target.longitude);
  const name = target.label || target.name || "Campus Destination";
  const address = target.address || "";
  const qName = encodeURIComponent(name);
  const qLabel = encodeURIComponent(`${name}${address ? ", " + address : ""}`);
  return {
    hasCoords: true,
    lat,
    lng,
    googleWalk: `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}&travelmode=walking`,
    googleDrive: `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}&travelmode=driving`,
    googleTransit: `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}&travelmode=transit`,
    appleWalk: `https://maps.apple.com/?daddr=${lat},${lng}&dirflg=w&q=${qName}`,
    appleDrive: `https://maps.apple.com/?daddr=${lat},${lng}&dirflg=d&q=${qName}`,
    waze: `https://waze.com/ul?ll=${lat},${lng}&navigate=yes`,
    osm: `https://www.openstreetmap.org/directions?to=${lat}%2C${lng}`,
    geo: `geo:${lat},${lng}?q=${lat},${lng}(${qLabel})`,
  };
}

function renderNavProviderButtonsHtml(nav) {
  if (!nav || !nav.hasCoords) {
    return `<div class="muted" style="grid-column:1/-1;font-size:0.8rem">No GPS coordinates configured for this building yet.</div>`;
  }
  return `
    <a class="nav-btn google" target="_blank" rel="noopener" href="${escapeSvg(nav.googleWalk)}">Google Maps (Walk)</a>
    <a class="nav-btn google" target="_blank" rel="noopener" href="${escapeSvg(nav.googleDrive)}">Google Maps (Drive)</a>
    <a class="nav-btn google" target="_blank" rel="noopener" href="${escapeSvg(nav.googleTransit)}">Google Maps (Transit)</a>
    <a class="nav-btn apple" target="_blank" rel="noopener" href="${escapeSvg(nav.appleWalk)}">Apple Maps (Walk)</a>
    <a class="nav-btn apple" target="_blank" rel="noopener" href="${escapeSvg(nav.appleDrive)}">Apple Maps (Drive)</a>
    <a class="nav-btn waze" target="_blank" rel="noopener" href="${escapeSvg(nav.waze)}">Waze Navigation</a>
    <a class="nav-btn osm" target="_blank" rel="noopener" href="${escapeSvg(nav.osm)}">OpenStreetMap</a>
    <a class="nav-btn" href="${escapeSvg(nav.geo)}">Any Installed Maps App (geo:)</a>
  `;
}

function openUniversalNavModal({ title, subtitle, indoorHtml, nav, buildingId, spaceId, copyText }) {
  const modal = document.getElementById("navModal");
  if (!modal) return;
  document.getElementById("navModalTitle").textContent = title;
  document.getElementById("navModalSub").textContent = subtitle;
  document.getElementById("navModalIndoorGuide").innerHTML = indoorHtml;
  document.getElementById("navModalLinks").innerHTML = renderNavProviderButtonsHtml(nav);
  const corrBtn = document.getElementById("btnNavModalCorridor");
  corrBtn.onclick = () => {
    modal.classList.add("hidden");
    openBuildingWayfinding(buildingId, spaceId || null);
  };
  const copyBtn = document.getElementById("btnNavModalCopy");
  copyBtn.onclick = async () => {
    try {
      await navigator.clipboard.writeText(copyText);
      toast("Copied address & directions!");
    } catch (_e) {
      toast(copyText);
    }
  };
  modal.classList.remove("hidden");
}

window.openNavModalForBuilding = (buildingId) => {
  if (!state.data) return;
  const bldg = state.data.buildings.find((b) => b.building_id === buildingId);
  if (!bldg) return;
  const nav = buildExternalNavLinks(bldg);
  const gpsText = nav.hasCoords ? `GPS: ${nav.lat.toFixed(5)}, ${nav.lng.toFixed(5)}` : "GPS: Not set";
  const subParts = [bldg.address || "", gpsText].filter(Boolean);
  openUniversalNavModal({
    title: `Navigate to ${bldg.name}`,
    subtitle: subParts.join(" • "),
    indoorHtml: `<strong>Main Entrance:</strong> ${escapeSvg(bldg.entrance_landmark || "Not specified")}<br/><strong>Accessibility &amp; Lifts:</strong> ${escapeSvg(bldg.accessibility_notes || "Not specified")}`,
    nav,
    buildingId: bldg.building_id,
    spaceId: null,
    copyText: `${bldg.name}${bldg.address ? ` — ${bldg.address}` : ""}${nav.hasCoords ? ` (${nav.lat.toFixed(5)}, ${nav.lng.toFixed(5)})` : ""}${bldg.entrance_landmark ? ` | Entrance: ${bldg.entrance_landmark}` : ""}`,
  });
};

window.openNavModalForRoom = (spaceId) => {
  if (!state.data) return;
  const sp = state.data.spaces.find((s) => s.space_id === spaceId);
  if (!sp) return;
  const bldg = state.data.buildings.find((b) => b.building_id === sp.building_id) || state.data.buildings[0];
  const bldgSpaces = state.data.spaces.filter((s) => s.building_id === sp.building_id).sort((a, b) => a.code.localeCompare(b.code));
  const idx = Math.max(0, bldgSpaces.findIndex((s) => s.space_id === spaceId));
  const side = idx % 2 === 0 ? "LEFT" : "RIGHT";
  const doorNum = Math.floor(idx / 2) + 1;
  const distM = doorNum * 14;
  const hasBldgCoords = bldg && bldg.latitude != null && bldg.longitude != null && Number.isFinite(Number(bldg.latitude)) && Number.isFinite(Number(bldg.longitude));
  const lat = hasBldgCoords ? Number((Number(bldg.latitude) + 0.00003 * doorNum).toFixed(6)) : null;
  const lng = hasBldgCoords ? Number((Number(bldg.longitude) + (side === "LEFT" ? -0.00003 : 0.00003)).toFixed(6)) : null;
  const nav = hasBldgCoords
    ? buildExternalNavLinks({ latitude: lat, longitude: lng, label: `${sp.code} (${sp.name}) - ${bldg.name}`, address: bldg.address })
    : { hasCoords: false, lat: null, lng: null };
  const entrancePart = bldg.entrance_landmark ? ` via ${bldg.entrance_landmark}` : "";
  const stepText = `Enter ${bldg.name}${entrancePart} -> Go to ${sp.floor_name || "Floor 1"} -> Walk ~${distM}m down Central Corridor -> ${sp.code} is Door #${doorNum} on your ${side}.`;
  const subParts = [bldg.name, sp.floor_name || "Floor 1", bldg.address || "", nav.hasCoords ? `GPS: ${lat.toFixed(5)}, ${lng.toFixed(5)}` : ""].filter(Boolean);
  openUniversalNavModal({
    title: `Navigate to ${sp.code} — ${sp.name}`,
    subtitle: subParts.join(" • "),
    indoorHtml: `<strong>Indoor Corridor Directions:</strong><br/>1. Enter <strong>${escapeSvg(bldg.name)}</strong>${bldg.entrance_landmark ? ` via <strong>${escapeSvg(bldg.entrance_landmark)}</strong>` : ""}.<br/>2. Go to <strong>${escapeSvg(sp.floor_name || "Floor 1")}</strong>.<br/>3. Walk ~<strong>${distM}m</strong> down Central Corridor — <strong>${escapeSvg(sp.code)}</strong> is <strong>Door #${doorNum} on your ${side}</strong>.`,
    nav,
    buildingId: bldg.building_id,
    spaceId: sp.space_id,
    copyText: `${sp.code} (${sp.name}), ${bldg.name}, ${sp.floor_name || "Floor 1"}${nav.hasCoords ? ` (${lat.toFixed(5)}, ${lng.toFixed(5)})` : ""} | ${stepText}`,
  });
};

document.getElementById("btnCloseNavModal")?.addEventListener("click", () => {
  document.getElementById("navModal")?.classList.add("hidden");
});
document.getElementById("navModal")?.addEventListener("click", (e) => {
  if (e.target && e.target.id === "navModal") e.target.classList.add("hidden");
});

function renderBuildingWayfinding(d) {
  const strip = document.getElementById("wayfindingBuildingStrip");
  const svg = document.getElementById("corridorMapSvg");
  if (!strip || !svg || !d || !d.buildings || !d.buildings.length) return;

  if (!state.selectedWayfindingBuildingId || !d.buildings.some((b) => b.building_id === state.selectedWayfindingBuildingId)) {
    state.selectedWayfindingBuildingId = d.buildings[0].building_id;
  }
  const bldg = d.buildings.find((b) => b.building_id === state.selectedWayfindingBuildingId) || d.buildings[0];
  const allBldgSpaces = d.spaces.filter((s) => s.building_id === bldg.building_id).sort((a, b) => a.code.localeCompare(b.code));

  strip.innerHTML = d.buildings.map((b) => {
    const bSpaces = d.spaces.filter((s) => s.building_id === b.building_id);
    const avail = bSpaces.filter((s) => s.live_state === "AVAILABLE").length;
    const isActive = b.building_id === bldg.building_id;
    return `
      <div class="bldg-card ${isActive ? "active" : ""}" data-bldg-id="${escapeSvg(b.building_id)}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
          <strong style="font-size:0.94rem">${escapeSvg(b.name)}</strong>
          <span class="badge AVAILABLE">${avail}/${bSpaces.length} free</span>
        </div>
        <div class="muted" style="font-size:0.76rem;margin-top:4px">${escapeSvg(b.entrance_landmark || b.address || "")}</div>
        <div style="margin-top:8px;display:flex;gap:6px">
          <button type="button" class="btn primary" style="padding:4px 10px;font-size:0.74rem" onclick="event.stopPropagation(); openNavModalForBuilding(${jsArg(b.building_id)})">Navigate (Maps) ↗</button>
        </div>
      </div>
    `;
  }).join("");
  strip.querySelectorAll(".bldg-card").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedWayfindingBuildingId = btn.dataset.bldgId;
      state.selectedWayfindingFloor = "ALL";
      state.wayfindingTargetSpaceId = null;
      renderBuildingWayfinding(state.data);
    });
  });

  const titleEl = document.getElementById("wayfindingBldgTitle");
  const subEl = document.getElementById("wayfindingBldgSub");
  if (titleEl) titleEl.textContent = `${bldg.name} — Corridor & Room Map`;
  if (subEl) subEl.textContent = bldg.corridor_layout || "Central corridor with rooms on left & right sides.";

  const nav = buildExternalNavLinks(bldg);
  const metaBox = document.getElementById("wayfindingMetaBox");
  if (metaBox) {
    metaBox.innerHTML = `
      <div style="font-weight:700;font-size:0.95rem;margin-bottom:4px">${escapeSvg(bldg.name)}</div>
      <div class="muted" style="margin-bottom:6px">${escapeSvg(bldg.address || "")}</div>
      <div style="font-size:0.8rem;margin-bottom:4px"><strong>Main Entrance:</strong> ${escapeSvg(bldg.entrance_landmark || "Not specified")}</div>
      <div style="font-size:0.8rem;margin-bottom:4px"><strong>Accessibility &amp; Lifts:</strong> ${escapeSvg(bldg.accessibility_notes || "Not specified")}</div>
      <div class="muted" style="font-size:0.75rem">GPS: ${nav.hasCoords ? `<code>${nav.lat.toFixed(5)}, ${nav.lng.toFixed(5)}</code>` : "Not set"}</div>
    `;
  }
  const navBox = document.getElementById("wayfindingNavLinks");
  if (navBox) {
    navBox.innerHTML = `
      ${renderNavProviderButtonsHtml(nav)}
      ${nav.hasCoords || bldg.address ? `<button type="button" class="nav-btn" style="grid-column:1/-1" id="btnCopyBldgCoords">Copy Building Address${nav.hasCoords ? " &amp; GPS Coordinates" : ""}</button>` : ""}
    `;
    document.getElementById("btnCopyBldgCoords")?.addEventListener("click", async () => {
      const txt = `${bldg.name}${bldg.address ? ` — ${bldg.address}` : ""}${nav.hasCoords ? ` (${nav.lat.toFixed(5)}, ${nav.lng.toFixed(5)})` : ""}`;
      try {
        await navigator.clipboard.writeText(txt);
        toast("Copied building details!");
      } catch (_e) {
        toast(txt);
      }
    });
  }

  const floorNames = Array.from(new Set(allBldgSpaces.map((s) => s.floor_name || "Floor 1"))).sort((a, b) => {
    const na = parseInt((a.match(/\d+/) || ["0"])[0], 10);
    const nb = parseInt((b.match(/\d+/) || ["0"])[0], 10);
    return na - nb;
  });
  if (state.selectedWayfindingFloor !== "ALL" && !floorNames.includes(state.selectedWayfindingFloor)) {
    state.selectedWayfindingFloor = "ALL";
  }
  const floorBar = document.getElementById("wayfindingFloorBar");
  if (floorBar) {
    floorBar.innerHTML = [
      `<button type="button" class="floor-pill ${state.selectedWayfindingFloor === "ALL" ? "active" : ""}" data-wf-floor="ALL">All Floors (${allBldgSpaces.length} rooms)</button>`,
      ...floorNames.map((fn) => {
        const cnt = allBldgSpaces.filter((s) => (s.floor_name || "Floor 1") === fn).length;
        return `<button type="button" class="floor-pill ${state.selectedWayfindingFloor === fn ? "active" : ""}" data-wf-floor="${escapeSvg(fn)}">${escapeSvg(fn)} (${cnt})</button>`;
      }),
    ].join("");
    floorBar.querySelectorAll(".floor-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedWayfindingFloor = btn.dataset.wfFloor;
        renderBuildingWayfinding(state.data);
      });
    });
  }

  const visibleSpaces = state.selectedWayfindingFloor === "ALL"
    ? allBldgSpaces
    : allBldgSpaces.filter((s) => (s.floor_name || "Floor 1") === state.selectedWayfindingFloor);

  const svgW = 960;
  const leftX = 24;
  const roomW = 334;
  const corridorX = 384;
  const corridorW = 192;
  const corridorCenterX = corridorX + corridorW / 2;
  const rightX = 602;
  const roomH = 114;
  const rowGap = 20;
  const entryY = 20;
  const entryH = 66;
  const startY = entryY + entryH + 28;
  const pairCount = Math.max(1, Math.ceil(visibleSpaces.length / 2));
  const corridorBottomY = startY + pairCount * roomH + (pairCount - 1) * rowGap + 24;
  const totalH = Math.max(500, corridorBottomY + 26);

  let targetRoomMeta = null;
  const roomSvgs = [];
  const distMarkers = [];

  for (let rowIdx = 0; rowIdx < pairCount; rowIdx++) {
    const rowY = startY + rowIdx * (roomH + rowGap);
    const doorMidY = rowY + roomH / 2;
    const distM = (rowIdx + 1) * 14;
    distMarkers.push(`
      <circle cx="${corridorCenterX}" cy="${doorMidY}" r="16" fill="#0f1b33" stroke="#2c426b" stroke-width="1.2" />
      <text x="${corridorCenterX}" y="${doorMidY + 4}" text-anchor="middle" fill="#94a3b8" font-size="10.5" font-weight="700">${distM}m</text>
    `);
  }

  visibleSpaces.forEach((s, idx) => {
    const isLeft = idx % 2 === 0;
    const rowIdx = Math.floor(idx / 2);
    const doorNum = rowIdx + 1;
    const distM = doorNum * 14;
    const x = isLeft ? leftX : rightX;
    const y = startY + rowIdx * (roomH + rowGap);
    const doorMidY = y + roomH / 2;
    const isTarget = s.space_id === state.wayfindingTargetSpaceId;
    const strokeColor = isTarget ? "#38bdf8" : s.color_hex;
    const strokeW = isTarget ? 3.2 : 1.5;

    const doorX = isLeft ? (x + roomW - 4) : (x - 8);
    const sideLabel = isLeft ? `LEFT • Door #${doorNum}` : `RIGHT • Door #${doorNum}`;

    if (isTarget) {
      targetRoomMeta = { space: s, isLeft, doorNum, distM, doorMidY, doorEdgeX: isLeft ? (x + roomW) : x };
    }

    roomSvgs.push(`
      <g class="room-group" data-wf-space="${escapeSvg(s.space_id)}">
        <rect class="room-card-bg" x="${x}" y="${y}" width="${roomW}" height="${roomH}" rx="10"
              fill="${s.color_hex}22" stroke="${strokeColor}" stroke-width="${strokeW}" />
        <rect x="${x}" y="${y}" width="${roomW}" height="6" rx="3" fill="${escapeSvg(s.color_hex)}" />
        <rect x="${doorX}" y="${doorMidY - 16}" width="12" height="32" rx="3" fill="#080e1c" stroke="${strokeColor}" stroke-width="1.5" />
        <text x="${x + 14}" y="${y + 30}" fill="#f8fafc" font-size="17" font-weight="800">${escapeSvg(s.code)}</text>
        <text x="${x + roomW - 14}" y="${y + 28}" text-anchor="end" fill="#94a3b8" font-size="10.5" font-weight="700">${escapeSvg(sideLabel)}</text>
        <text x="${x + 14}" y="${y + 52}" fill="#e2e8f0" font-size="12.5" font-weight="500">${escapeSvg(truncateSvg(s.name, 34))}</text>
        <text x="${x + 14}" y="${y + 74}" fill="#94a3b8" font-size="11.5">${escapeSvg(s.floor_name || "Floor 1")}  •  Cap: ${escapeSvg(s.capacity)}  •  Devices: ${escapeSvg(s.anon_device_count)}</text>
        <text x="${x + 14}" y="${y + roomH - 12}" fill="${escapeSvg(s.color_hex)}" font-size="10.5" font-weight="700">${escapeSvg(truncateSvg(s.live_state.replace(/_/g, " "), 15))}</text>
        <text x="${x + roomW - 92}" y="${y + roomH - 12}" text-anchor="end" fill="#64748b" font-size="10">~${distM}m</text>
        <g class="svg-nav-btn" data-wf-nav="${escapeSvg(s.space_id)}">
          <rect x="${x + roomW - 84}" y="${y + roomH - 27}" width="72" height="20" rx="10" fill="rgba(59,130,246,0.22)" stroke="#3b82f6" stroke-width="1" />
          <text x="${x + roomW - 48}" y="${y + roomH - 13.5}" text-anchor="middle" fill="#e0f2fe" font-size="9.5" font-weight="700">Maps ↗</text>
        </g>
      </g>
    `);
  });

  const routeSvg = targetRoomMeta
    ? `
      <polyline points="${corridorCenterX},${entryY + entryH} ${corridorCenterX},${escapeSvg(targetRoomMeta.doorMidY)} ${escapeSvg(targetRoomMeta.doorEdgeX)},${escapeSvg(targetRoomMeta.doorMidY)}"
                fill="none" stroke="#38bdf8" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="10 7" />
      <circle cx="${corridorCenterX}" cy="${entryY + entryH}" r="6" fill="#38bdf8" />
      <circle cx="${escapeSvg(targetRoomMeta.doorEdgeX)}" cy="${escapeSvg(targetRoomMeta.doorMidY)}" r="7" fill="#38bdf8" stroke="#fff" stroke-width="2" />
    `
    : "";

  svg.setAttribute("viewBox", `0 0 ${svgW} ${totalH}`);
  svg.innerHTML = `
    <rect x="${corridorX}" y="${entryY + entryH - 4}" width="${corridorW}" height="${corridorBottomY - (entryY + entryH - 4)}" rx="12"
          fill="#0d182d" stroke="#243a61" stroke-width="1.5" />
    <line x1="${corridorCenterX}" y1="${entryY + entryH + 10}" x2="${corridorCenterX}" y2="${corridorBottomY - 18}"
          stroke="#1e3357" stroke-width="2" stroke-dasharray="8 8" />
    <text x="${corridorCenterX}" y="${corridorBottomY - 6}" text-anchor="middle" fill="#64748b" font-size="11" font-weight="700">CENTRAL WALKING CORRIDOR</text>

    <rect x="${corridorX - 64}" y="${entryY}" width="${corridorW + 128}" height="${entryH}" rx="12"
          fill="#13274a" stroke="#3b82f6" stroke-width="1.8" />
    <text x="${corridorCenterX}" y="${entryY + 26}" text-anchor="middle" fill="#f8fafc" font-size="13.5" font-weight="800">${bldg.accessibility_notes ? "MAIN ENTRANCE • ACCESSIBLE" : "MAIN ENTRANCE"}</text>
    <text x="${corridorCenterX}" y="${entryY + 47}" text-anchor="middle" fill="#93c5fd" font-size="11">${escapeSvg(truncateSvg(bldg.entrance_landmark || "Start Here", 44))}</text>

    <text x="${leftX + roomW / 2}" y="${entryY + 44}" text-anchor="middle" fill="#64748b" font-size="11.5" font-weight="700">← LEFT SIDE OF CORRIDOR</text>
    <text x="${rightX + roomW / 2}" y="${entryY + 44}" text-anchor="middle" fill="#64748b" font-size="11.5" font-weight="700">RIGHT SIDE OF CORRIDOR →</text>

    ${distMarkers.join("")}
    ${roomSvgs.join("")}
    ${routeSvg}
  `;

  svg.querySelectorAll("[data-wf-nav]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      openNavModalForRoom(btn.dataset.wfNav);
    });
  });
  svg.querySelectorAll("[data-wf-space]").forEach((g) => {
    g.addEventListener("click", () => {
      state.wayfindingTargetSpaceId = g.dataset.wfSpace;
      renderBuildingWayfinding(state.data);
    });
  });

  const banner = document.getElementById("wayfindingDirectionsBanner");
  if (banner) {
    if (targetRoomMeta) {
      const sp = targetRoomMeta.space;
      const sideWord = targetRoomMeta.isLeft ? "LEFT" : "RIGHT";
      banner.innerHTML = `
        <strong>Step-by-Step Route to ${escapeSvg(sp.code)} (${escapeSvg(sp.name)}):</strong><br/>
        1. Enter <strong>${escapeSvg(bldg.name)}</strong>${bldg.entrance_landmark ? ` via <strong>${escapeSvg(bldg.entrance_landmark)}</strong>` : ""}.<br/>
        2. Go to <strong>${escapeSvg(sp.floor_name || "Floor 1")}</strong>.<br/>
        3. Walk straight ~<strong>${escapeSvg(targetRoomMeta.distM)}m</strong> down the Central Corridor — <strong>${escapeSvg(sp.code)}</strong> is <strong>Door #${escapeSvg(targetRoomMeta.doorNum)} on your ${sideWord}</strong>.
      `;
    } else {
      banner.textContent = "Click any room on the left or right corridor (or search on the right) to highlight step-by-step indoor directions from the Main Entrance.";
    }
  }

  const searchEl = document.getElementById("wayfindingRoomSearch");
  const resBox = document.getElementById("wayfindingRoomResults");
  if (resBox) {
    const q = (searchEl ? searchEl.value : "").trim().toLowerCase();
    const matches = d.spaces.filter((s) => {
      if (!q) return s.building_id === bldg.building_id;
      return (
        s.code.toLowerCase().includes(q) ||
        s.name.toLowerCase().includes(q) ||
        (s.building_name || "").toLowerCase().includes(q) ||
        (s.floor_name || "").toLowerCase().includes(q)
      );
    }).slice(0, 12);
    resBox.innerHTML = matches.map((s) => `
      <div class="item-row">
        <div>
          <strong>${escapeSvg(s.code)}</strong> — ${escapeSvg(s.name)}<br/>
          <span class="muted">${escapeSvg(s.building_name)} • ${escapeSvg(s.floor_name || "Floor 1")}</span>
        </div>
        <div style="display:flex;gap:6px">
          <button type="button" class="btn secondary" style="padding:5px 8px;font-size:0.74rem" onclick="openBuildingWayfinding(${jsArg(s.building_id)}, ${jsArg(s.space_id)})">Corridor</button>
          <button type="button" class="btn primary" style="padding:5px 8px;font-size:0.74rem" onclick="openNavModalForRoom(${jsArg(s.space_id)})">Navigate ↗</button>
        </div>
      </div>
    `).join("") || `<div class="muted">No matching rooms found.</div>`;
  }

  const transitBox = document.getElementById("wayfindingTransitList");
  if (transitBox) {
    const links = (d.building_transit_matrix || []).filter(
      (t) => t.from_building_id === bldg.building_id && t.to_building_id !== bldg.building_id
    );
    transitBox.innerHTML = links.map((t) => {
      const dest = d.buildings.find((b) => b.building_id === t.to_building_id);
      return `
        <div class="item-row">
          <div>
            <strong>${escapeSvg(dest ? dest.name : t.to_building_id)}</strong><br/>
            <span class="muted">~${escapeSvg(t.walk_time_mins)} min campus walk from ${escapeSvg(bldg.name)}</span>
          </div>
          <div style="display:flex;gap:6px">
            <button type="button" class="btn" style="padding:5px 8px;font-size:0.74rem" onclick="openBuildingWayfinding(${jsArg(t.to_building_id)})">Corridor</button>
            <button type="button" class="btn primary" style="padding:5px 8px;font-size:0.74rem" onclick="openNavModalForBuilding(${jsArg(t.to_building_id)})">Navigate ↗</button>
          </div>
        </div>
      `;
    }).join("") || `<div class="muted">Single-building campus — all rooms are inside ${escapeSvg(bldg.name)}.</div>`;
  }
}

function renderAll() {
  const d = state.data;
  if (!d) return;

  // Sync top selectors & persistence status badge
  document.getElementById("tierSelect").value = d.active_org.deployment_tier;
  document.getElementById("wifiToggle").checked = Boolean(d.active_org.wifi_polling_enabled);
  document.getElementById("aiModeSelect").value = d.active_org.ai_copilot_mode;
  const gemBadge = document.getElementById("geminiStatusBadge");
  if (gemBadge && d.ai_copilot) {
    if (d.ai_copilot.configured) {
      gemBadge.textContent = `Gemini Connected (${d.ai_copilot.model})`;
      gemBadge.className = "badge HEALTHY";
    } else {
      gemBadge.textContent = "Gemini Key Not Set";
      gemBadge.className = "badge WARNING";
    }
  }
  const dbBadge = document.getElementById("dbBadge");
  if (dbBadge && d.persistence) {
    dbBadge.textContent = d.persistence.backend === "neon_postgresql" ? "DB: Neon PostgreSQL" : "DB: Local SQLite";
  }
  const firstBldgName = (d.buildings && d.buildings[0] && d.buildings[0].name) || "Building";
  const firstRoomCode = (d.spaces && d.spaces[0] && d.spaces[0].code) || "Room 101";
  const bldgModeLabel = document.getElementById("bldgModeLabel");
  if (bldgModeLabel) bldgModeLabel.textContent = `${firstBldgName} Mode:`;
  if (d.buildings[0]) {
    document.getElementById("bldgModeSelect").value = d.buildings[0].operational_mode;
  }
  const chipSeminar = document.getElementById("chipSeminarPrep");
  if (chipSeminar) {
    const p = `Find available rooms in ${firstBldgName} right now`;
    chipSeminar.dataset.prompt = p;
    chipSeminar.textContent = `Available in ${firstBldgName}`;
  }
  const chipFault = document.getElementById("chipFaultHook");
  if (chipFault) {
    const p = `Release ${firstRoomCode}`;
    chipFault.dataset.prompt = p;
    chipFault.textContent = `Release ${firstRoomCode}`;
  }
  const voiceDirChip = document.getElementById("voiceDirChip");
  if (voiceDirChip) {
    const p = `Directions to ${firstRoomCode}`;
    voiceDirChip.dataset.prompt = p;
    voiceDirChip.textContent = `Directions to ${firstRoomCode}`;
  }
  const btnThrottleEligible = document.getElementById("btnThrottleSh201");
  if (btnThrottleEligible) {
    const eligible = (d.spaces || []).find(
      (s) => s.status === "ACTIVE" && !s.bms_exclusion_zone && s.live_state !== "OCCUPIED" && s.live_state !== "MAINTENANCE_ACTIVE"
    );
    btnThrottleEligible.textContent = eligible ? `Throttle Empty ${eligible.code} HVAC` : "Throttle Empty Eligible Room";
  }

  // KPIs
  const counts = { AVAILABLE: 0, OCCUPIED: 0, GHOST_CANDIDATE: 0, MAINTENANCE_ACTIVE: 0 };
  d.spaces.forEach((s) => { counts[s.live_state] = (counts[s.live_state] || 0) + 1; });
  document.getElementById("kpiRow").innerHTML = `
    <div class="kpi"><div class="label">Total Spaces (${escapeSvg(d.active_org.tenant_id)})</div><div class="val">${d.spaces.length}</div></div>
    <div class="kpi"><div class="label">Available (Green)</div><div class="val" style="color:#10b981">${escapeSvg(counts.AVAILABLE)}</div></div>
    <div class="kpi"><div class="label">Occupied (Blue)</div><div class="val" style="color:#3b82f6">${escapeSvg(counts.OCCUPIED)}</div></div>
    <div class="kpi"><div class="label">Ghost Flagged (Amber)</div><div class="val" style="color:#f59e0b">${escapeSvg(counts.GHOST_CANDIDATE)}</div></div>
    <div class="kpi"><div class="label">Maintenance (Red)</div><div class="val" style="color:#ef4444">${escapeSvg(counts.MAINTENANCE_ACTIVE)}</div></div>
  `;

  // Interactive Floor-Wise SVG Digital Twin (zero-overlap responsive grid)
  renderFloorWiseDigitalTwin(d);

  if (state.selectedSpaceId && d.spaces.some((s) => s.space_id === state.selectedSpaceId)) {
    loadRoomInspector(state.selectedSpaceId);
  } else if (d.spaces[0]) {
    state.selectedSpaceId = d.spaces[0].space_id;
    loadRoomInspector(state.selectedSpaceId);
  } else {
    state.selectedSpaceId = null;
    const insp = document.getElementById("roomInspector");
    if (insp) insp.innerHTML = `<div class="muted" style="padding:12px 0">No rooms available for this institution yet.</div>`;
  }

  // Adapter Summary
  const ad = d.adapters;
  document.getElementById("adapterSummary").innerHTML = `
    <div class="kv-item"><strong>Mode:</strong> ${escapeSvg(ad.deployment_mode)}</div>
    <div class="kv-item"><strong>StorageAdapter:</strong> ${escapeSvg(ad.storage_adapter)}</div>
    <div class="kv-item"><strong>AIInferenceAdapter:</strong> ${escapeSvg(ad.ai_inference_adapter)}</div>
    <div class="kv-item"><strong>IngestionAdapter:</strong> ${escapeSvg(ad.ingestion_adapter)}</div>
    <div class="kv-item"><strong>VoiceAdapter:</strong> ${escapeSvg(ad.voice_adapter || "3-Tier Alexa Voice Engine")}</div>
    <div class="kv-item"><strong>IP Protection:</strong> ${escapeSvg(ad.ip_protection)}</div>
  `;

  // Event Feed
  document.getElementById("eventFeed").innerHTML = d.events.slice(0, 10).map((e) => `
    <div class="item-row">
      <span><strong>${escapeSvg(e.event_type)}</strong> — ${escapeSvg(JSON.stringify(e.payload))}</span>
    </div>
  `).join("");

  // Scheduler room dropdown
  const schedSel = document.getElementById("schedRoomSelect");
  schedSel.innerHTML = `<option value="">Auto-Match Best Room</option>` + d.spaces.map(
    (s) => `<option value="${escapeSvg(s.space_id)}">${escapeSvg(s.code)} (${escapeSvg(s.capacity)} seats, ${escapeSvg(s.live_state)})</option>`
  ).join("");

  // Assets & Predictive Alerts
  document.getElementById("assetList").innerHTML = d.assets.map((a) => `
    <div class="item-row">
      <div>
        <strong>${escapeSvg(a.name)}</strong> (${escapeSvg(a.category)})<br/>
        <span class="muted">Runtime: ${escapeSvg(a.cumulative_runtime_hrs)} / ${escapeSvg(a.maintenance_threshold_hrs)} hrs</span>
      </div>
      <span class="badge ${escapeSvg(a.health_status)}">${escapeSvg(a.health_status)}</span>
    </div>
  `).join("") || `<div class="muted">No assets indexed for this tenant.</div>`;

  document.getElementById("alertList").innerHTML = d.predictive_alerts.map((al) => `
    <div class="item-row">
      <span>${escapeSvg(al.message)}</span>
      <span class="badge ${escapeSvg(al.severity)}">${escapeSvg(al.severity)}</span>
    </div>
  `).join("") || `<div class="muted">Click "+25 Hr Verified Runtime Tick" to trigger predictive alerts.</div>`;

  // Work Orders
  const formatSlaDueIst = (isoStr) => {
    if (!isoStr) return "";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return String(isoStr);
    try {
      return dt.toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }) + " IST";
    } catch (_e) {
      return dt.toISOString().slice(0, 16).replace("T", " ");
    }
  };
  document.getElementById("workOrderList").innerHTML = d.work_orders.map((w) => {
    const slaStatus = w.sla_status || "";
    const slaDueText = w.sla_due_at ? formatSlaDueIst(w.sla_due_at) : "";
    const slaBadgeCls = slaStatus === "BREACHED" || slaStatus === "OVERDUE" ? "MAINTENANCE_ACTIVE" : slaStatus === "ON_TRACK" ? "AVAILABLE" : "WARNING";
    const slaHtml = slaDueText || slaStatus
      ? `<div class="muted" style="font-size:0.74rem;margin-top:3px">${slaDueText ? `SLA Due: <strong>${escapeSvg(slaDueText)}</strong>` : ""}${slaStatus ? ` <span class="badge ${slaBadgeCls}" style="margin-left:4px">${escapeSvg(slaStatus)}</span>` : ""}</div>`
      : "";
    return `
    <div class="item-row">
      <div>
        <strong>${escapeSvg(w.ticket_id)} — ${escapeSvg(w.space_code)}</strong> (${escapeSvg(w.assigned_role)})<br/>
        <span class="muted">${escapeSvg(w.description)} [${escapeSvg(w.source)}]</span>
        ${slaHtml}
      </div>
      ${w.status === "OPEN"
        ? `<button class="btn secondary" onclick="resolveWO(${jsArg(w.ticket_id)})">Resolve</button>`
        : `<span class="badge HEALTHY">RESOLVED</span>`}
    </div>
  `;
  }).join("") || `<div class="muted">No active work orders. Trigger an EQUIPMENT_FAULT early release or ask the AI Co-Pilot!</div>`;

  // Student / Employee Routing View
  document.getElementById("routingList").innerHTML = d.schedules.map((ev) => {
    const sp = d.spaces.find((s) => s.space_id === ev.space_id);
    return `
      <div class="item-row">
        <div>
          <strong>${escapeSvg(ev.course_or_dept_code)}</strong> (Priority ${escapeSvg(ev.priority_weight)})<br/>
          <span class="muted">${sp ? `${escapeSvg(sp.building_name)} → ${escapeSvg(sp.floor_name || "Floor 1")} → ${escapeSvg(sp.code)}` : escapeSvg(ev.space_id)} • Buffer: ${escapeSvg(ev.buffer_mins)}m</span>
          ${ev.relocated_from ? `<div style="color:#fcd34d;font-size:0.74rem">Relocated from ${escapeSvg(ev.relocated_from)}</div>` : ""}
        </div>
        <div style="display:flex;align-items:center;gap:6px">
          ${sp ? `<button type="button" class="btn primary" style="padding:4px 8px;font-size:0.72rem" onclick="openNavModalForRoom(${jsArg(sp.space_id)})">Navigate ↗</button>` : ""}
          <span class="badge ${sp ? sp.live_state : "AVAILABLE"}">${escapeSvg(ev.status)}</span>
        </div>
      </div>
    `;
  }).join("");

  // Populate Home Page QR Generator/Printer selectors & apply role-based visibility
  const qrRoomSel = document.getElementById("homeQrRoomSelect");
  if (qrRoomSel) {
    const prevRoom = qrRoomSel.value || state.selectedSpaceId || (d.spaces[0] && d.spaces[0].space_id) || "";
    qrRoomSel.innerHTML = d.spaces.map(
      (s) => `<option value="${escapeSvg(s.space_id)}">${escapeSvg(s.code)} — ${escapeSvg(s.name)} (${escapeSvg(s.capacity)} seats)</option>`
    ).join("");
    if (d.spaces.some((s) => s.space_id === prevRoom)) qrRoomSel.value = prevRoom;
  }
  const qrBldgSel = document.getElementById("homeQrBuildingSelect");
  if (qrBldgSel) {
    const prevBldg = qrBldgSel.value || "";
    qrBldgSel.innerHTML = `<option value="">All Campus Blocks (${d.spaces.length} rooms)</option>` + d.buildings.map(
      (b) => `<option value="${escapeSvg(b.building_id)}">${escapeSvg(b.name)}</option>`
    ).join("");
    if (prevBldg && d.buildings.some((b) => b.building_id === prevBldg)) qrBldgSel.value = prevBldg;
  }
  updateHomeQrRoleVisibility();
  renderBuildingWayfinding(d);
  if (window.omnispaceVoice && typeof window.omnispaceVoice.syncFromState === "function") {
    window.omnispaceVoice.syncFromState(d);
  }
}

function canUseHomeQrScanner() {
  return ["CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"].includes(state.role);
}

function canUseHomeQrPrinter() {
  return state.role === "CENTRAL_ADMIN";
}

function buildPlaqueQuery() {
  return `tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`;
}

function refreshHomeQrPreview() {
  if (!canUseHomeQrPrinter()) return;
  const roomSel = document.getElementById("homeQrRoomSelect");
  const img = document.getElementById("homeQrPreviewImg");
  if (!roomSel || !img || !roomSel.value) return;
  img.src = `/api/v1/connectors/qr-plaque/${encodeURIComponent(roomSel.value)}.svg?${buildPlaqueQuery()}&_t=${Date.now()}`;
}

function updateHomeQrRoleVisibility() {
  const row = document.getElementById("homeQrOpsRow");
  const scanCard = document.getElementById("homeQrScannerCard");
  const printCard = document.getElementById("homeQrPrinterCard");
  const tab3SheetBtn = document.getElementById("btnOpenQrSheet");
  const allowScan = canUseHomeQrScanner();
  const allowPrint = canUseHomeQrPrinter();

  if (scanCard) scanCard.classList.toggle("hidden", !allowScan);
  if (printCard) printCard.classList.toggle("hidden", !allowPrint);
  if (row) row.classList.toggle("hidden", !allowScan && !allowPrint);
  if (tab3SheetBtn) tab3SheetBtn.classList.toggle("hidden", !allowPrint);

  if (!allowScan) stopHomeQrCamera();
  if (allowPrint) refreshHomeQrPreview();
}

async function loadRoomInspector(spaceId) {
  const sp = state.data.spaces.find((s) => s.space_id === spaceId);
  if (!sp) return;
  const qr = await api(`/api/v1/telemetry/qr/${spaceId}?tenant_id=${state.tenantId}`).catch(() => null);
  const q = buildPlaqueQuery();
  const adminPrintLinks = canUseHomeQrPrinter()
    ? `
    <div class="inline-actions" style="margin-top:8px">
      <a class="btn" style="text-decoration:none" target="_blank" href="/api/v1/connectors/qr-plaque/${escapeSvg(sp.space_id)}.svg?${q}">Print Door Plaque (SVG)</a>
      <a class="btn" style="text-decoration:none" target="_blank" href="/api/v1/connectors/qr-plaque/${escapeSvg(sp.space_id)}.png?${q}">Download QR (PNG)</a>
      <a class="btn secondary" style="text-decoration:none" target="_blank" href="/api/v1/connectors/qr-plaques/sheet.html?${q}&building_id=${encodeURIComponent(sp.building_id)}">Block Print Sheet</a>
    </div>`
    : "";
  document.getElementById("roomInspector").innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center">
      <strong>${escapeSvg(sp.code)} — ${escapeSvg(sp.name)}</strong>
      <span class="badge ${escapeSvg(sp.live_state)}">${escapeSvg(sp.live_state)}</span>
    </div>
    <div class="muted" style="margin:6px 0">
      ${escapeSvg(sp.building_name)} • ${escapeSvg(sp.floor_name || "Floor 1")} • ${escapeSvg(sp.zone_name)} • Capacity: ${escapeSvg(sp.capacity)} • Source: ${escapeSvg(sp.state_source)}
    </div>
    <div class="muted">Rotating QR Token: <code>${escapeSvg(qr ? qr.rotating_qr_token : "N/A")}</code> (Zero-PII)</div>
    <div class="inline-actions">
      <button class="btn secondary" onclick="qrAct(${jsArg(sp.space_id)}, 'CHECK_IN')">QR Check-In</button>
      <button class="btn" onclick="qrAct(${jsArg(sp.space_id)}, 'EARLY_RELEASE', 'FINISHED_EARLY')">End Session &amp; Release</button>
      <button class="btn danger" onclick="qrAct(${jsArg(sp.space_id)}, 'EARLY_RELEASE', 'EQUIPMENT_FAULT')">Release (EQUIPMENT_FAULT)</button>
      <button class="btn primary" onclick="openNavModalForRoom(${jsArg(sp.space_id)})">Navigate to Room (Maps) ↗</button>
      ${["MASTER_OWNER", "MASTER_ADMIN", "CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "FACILITY_MANAGER"].includes(state.role)
        ? `<button class="btn" onclick="setUpDoorKiosk(${jsArg(sp.space_id)})">Set Up Door Kiosk</button>` : ""}
      <button class="btn" onclick="openBuildingWayfinding(${jsArg(sp.building_id)}, ${jsArg(sp.space_id)})">Building Corridor Map</button>
    </div>
    ${adminPrintLinks}
  `;
}

window.qrAct = async (spaceId, action, reason = "FINISHED_EARLY") => {
  try {
    const res = await api("/api/v1/telemetry/qr-action", {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, space_id: spaceId, action, reason_code: reason }),
    });
    toast(res.auto_work_order
      ? `Released ${res.room} & auto-created ticket ${res.auto_work_order.ticket_id}!`
      : `QR ${action} applied to ${res.room}.`);
    await refreshState();
    if (typeof window.refreshOmniSpace3D === "function") window.refreshOmniSpace3D();
  } catch (err) { toast(err.message, true); }
};

window.resolveWO = async (ticketId) => {
  try {
    const res = await api(`/api/v1/work-orders/${ticketId}/resolve?tenant_id=${state.tenantId}&role=${state.role}`, { method: "POST" });
    toast(`Resolved ${ticketId}; room reverted to ${res.reverted_space_state}.`);
    await refreshState();
  } catch (err) { toast(err.message, true); }
};

// Tabs
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "tab-governance" && typeof loadGovernanceView === "function") {
      loadGovernanceView();
    }
  });
});

// List the organisations this person can choose. A member of one organisation only sees that one.
function syncTenantOptions(orgs) {
  if (!orgs || !orgs.length) return;
  const sel = document.getElementById("tenantSelect");
  if (sel) {
    sel.innerHTML = orgs.map((o) => `<option value="${escapeSvg(o.tenant_id)}" data-name="${escapeSvg(o.name)}">${escapeSvg(o.name)} (${escapeSvg(o.deployment_tier)})</option>`).join("");
    sel.value = state.tenantId;
  }
  const orgSelects = document.querySelectorAll('#personalAddLowerAdminForm select[name="org_id"], #govAddAdminForm select[name="org_id"]');
  orgSelects.forEach((el) => {
    const prev = el.value;
    el.innerHTML = orgs.map((o) => `<option value="${escapeSvg(o.tenant_id)}">${escapeSvg(o.name)}</option>`).join("");
    if (orgs.some((o) => o.tenant_id === prev)) {
      el.value = prev;
    } else if (orgs.some((o) => o.tenant_id === state.tenantId)) {
      el.value = state.tenantId;
    }
  });
}

// Global selectors
document.getElementById("wayfindingRoomSearch")?.addEventListener("input", () => {
  if (state.data) renderBuildingWayfinding(state.data);
});

document.getElementById("tenantSelect").addEventListener("change", (e) => {
  state.tenantId = e.target.value;
  state.selectedSpaceId = null;
  state.selectedFloorKey = "ALL";
  state.selectedWayfindingBuildingId = null;
  state.selectedWayfindingFloor = "ALL";
  state.wayfindingTargetSpaceId = null;
  refreshState();
  loadGovernanceView();
});
function refreshViewsForRoleSwitch() {
  renderTopbarRoleBadge();
  updatePersonalControlTopbarBtn();
  updateHomeQrRoleVisibility();
  if (state.data && state.selectedSpaceId) loadRoomInspector(state.selectedSpaceId);
  loadGovernanceView();
  loadOrgDirectory();
  if (typeof window.refreshOrgVault === "function") window.refreshOrgVault();
  if (typeof window.refreshOmniSpace3D === "function") window.refreshOmniSpace3D();
}

function applyRoleSwitchUI() {
  const wrap = document.getElementById("masterRoleSwitchWrap");
  const toggle = document.getElementById("masterRoleSwitchToggle");
  const text = document.getElementById("masterRoleSwitchText");
  const testingBadge = document.getElementById("masterTestingAsBadge");
  const tenantSel = document.getElementById("tenantSelect");
  const roleSel = document.getElementById("roleSelect");
  const ownerOpt = roleSel ? roleSel.querySelector('option[value="MASTER_OWNER"]') : null;
  const masterAdminOpt = roleSel ? roleSel.querySelector('option[value="MASTER_ADMIN"]') : null;

  if (state.authUser) {
    const verifiedRole = state.authUser.role;
    const isMaster = ["MASTER_OWNER", "MASTER_ADMIN"].includes(verifiedRole);
    const isCentralAdmin = verifiedRole === "CENTRAL_ADMIN";
    const switchEnabled = Boolean(isMaster && state.roleSwitch && state.roleSwitch.enabled);

    if (wrap) wrap.classList.toggle("hidden", !isMaster);
    if (toggle) toggle.checked = switchEnabled;
    if (text) text.textContent = switchEnabled ? "Role Test: ON" : "Role Test: OFF";

    // Strictly hide & disable MASTER_OWNER for MASTER_ADMIN (and both master roles for CENTRAL_ADMIN)
    if (ownerOpt) {
      const blockOwner = verifiedRole !== "MASTER_OWNER";
      ownerOpt.disabled = blockOwner;
      ownerOpt.hidden = blockOwner;
    }
    if (masterAdminOpt) {
      const blockMasterAdmin = !isMaster;
      masterAdminOpt.disabled = blockMasterAdmin;
      masterAdminOpt.hidden = blockMasterAdmin;
    }

    // Snap back if current role is no longer permitted
    if (verifiedRole === "MASTER_ADMIN" && state.role === "MASTER_OWNER") {
      state.role = "MASTER_ADMIN";
    }
    if (isMaster && !switchEnabled) {
      state.role = verifiedRole;
    } else if (!isMaster && !isCentralAdmin) {
      state.role = verifiedRole;
      state.tenantId = state.authUser.tenant_id;
    }

    const canSwitch = isMaster ? switchEnabled : isCentralAdmin;
    if (tenantSel) {
      if (![...tenantSel.options].some((o) => o.value === state.tenantId)) tenantSel.add(new Option(state.tenantId, state.tenantId));
      tenantSel.value = state.tenantId;
      tenantSel.disabled = !isMaster;
    }
    if (roleSel) {
      roleSel.value = state.role;
      roleSel.disabled = !canSwitch;
    }
    if (testingBadge) {
      const isTestingOther = isMaster && switchEnabled && state.role !== verifiedRole;
      testingBadge.classList.toggle("hidden", !isTestingOther);
      if (isTestingOther) testingBadge.textContent = `Testing as ${state.role}`;
    }
    return;
  }

  // Unauthenticated local demo mode
  const isDemoMaster = Boolean(state.demoMasterIdentity);
  if (wrap) wrap.classList.toggle("hidden", !isDemoMaster);
  if (toggle) toggle.checked = Boolean(state.demoRoleSwitchEnabled);
  if (text) text.textContent = state.demoRoleSwitchEnabled ? "Role Test: ON" : "Role Test: OFF";

  if (ownerOpt) {
    const blockOwner = state.demoMasterIdentity === "MASTER_ADMIN";
    ownerOpt.disabled = blockOwner;
    ownerOpt.hidden = blockOwner;
  }
  if (masterAdminOpt) {
    masterAdminOpt.disabled = false;
    masterAdminOpt.hidden = false;
  }
  if (roleSel) {
    roleSel.disabled = isDemoMaster && !state.demoRoleSwitchEnabled;
    roleSel.value = state.role;
  }
  if (tenantSel) {
    tenantSel.disabled = isDemoMaster && !state.demoRoleSwitchEnabled;
  }
  if (testingBadge) {
    const isTestingOther = isDemoMaster && state.demoRoleSwitchEnabled && state.role !== state.demoMasterIdentity;
    testingBadge.classList.toggle("hidden", !isTestingOther);
    if (isTestingOther) testingBadge.textContent = `Testing as ${state.role}`;
  }
}

document.getElementById("masterRoleSwitchToggle")?.addEventListener("change", async (e) => {
  const nextEnabled = Boolean(e.target.checked);
  if (state.authUser) {
    try {
      const res = await api("/api/auth/me/role-switch", {
        method: "PATCH",
        body: JSON.stringify({ enabled: nextEnabled }),
      });
      state.roleSwitch = res.role_switch || state.roleSwitch;
      if (!nextEnabled) {
        state.role = state.authUser.role;
      }
      applyRoleSwitchUI();
      refreshViewsForRoleSwitch();
      if (!nextEnabled) refreshState();
      toast(nextEnabled
        ? `Role Testing Mode ENABLED (${state.authUser.role}). You can now switch to any permitted role.`
        : `Role Testing Mode DISABLED. Locked back to ${state.authUser.role}.`);
    } catch (err) {
      e.target.checked = !nextEnabled;
      toast(err.message, true);
    }
  } else if (state.demoMasterIdentity) {
    state.demoRoleSwitchEnabled = nextEnabled;
    if (!nextEnabled) {
      state.role = state.demoMasterIdentity;
    }
    applyRoleSwitchUI();
    refreshViewsForRoleSwitch();
    toast(nextEnabled
      ? `Demo Role Testing Mode ENABLED (${state.demoMasterIdentity}).`
      : `Demo Role Testing Mode DISABLED. Locked to ${state.demoMasterIdentity}.`);
  }
});

document.getElementById("roleSelect").addEventListener("change", (e) => {
  const targetRole = e.target.value;
  const verifiedRole = state.authUser ? state.authUser.role : state.demoMasterIdentity;
  if (verifiedRole === "MASTER_ADMIN" && targetRole === "MASTER_OWNER") {
    e.target.value = state.role;
    toast("Blocked: MASTER_ADMIN cannot assume the MASTER_OWNER role.", true);
    return;
  }
  if (state.authUser && state.authUser.role === "CENTRAL_ADMIN" && ["MASTER_OWNER", "MASTER_ADMIN"].includes(targetRole)) {
    e.target.value = state.role;
    toast("Blocked: Organisation Admin cannot assume a Master role.", true);
    return;
  }
  if (!state.authUser && ["MASTER_OWNER", "MASTER_ADMIN"].includes(targetRole)) {
    if (!(state.demoMasterIdentity === "MASTER_ADMIN" && targetRole === "MASTER_OWNER")) {
      state.demoMasterIdentity = targetRole;
    }
  }
  state.role = targetRole;
  applyRoleSwitchUI();
  refreshViewsForRoleSwitch();
  toast(`Switched active RBAC role to ${state.role}`);
});
document.getElementById("tierSelect").addEventListener("change", async (e) => {
  await api("/api/v1/organization/settings", {
    method: "PATCH",
    body: JSON.stringify({ tenant_id: state.tenantId, deployment_tier: e.target.value }),
  });
  toast(`Switched DEPLOYMENT_MODE to ${e.target.value}`);
  refreshState();
});
window.setUpDoorKiosk = async function setUpDoorKiosk(spaceId) {
  try {
    const res = await api("/api/v1/auth/kiosk-tokens", {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, space_id: spaceId }),
    });
    const link = `${window.location.origin}/kiosk/${encodeURIComponent(res.tenant_id)}/${encodeURIComponent(res.space_id)}#token=${encodeURIComponent(res.kiosk_token)}`;
    window.prompt("Open this link once on the door tablet. Anyone with the link can run this room's kiosk, so do not share it.", link);
  } catch (err) {
    toast(err.message, true);
  }
};

// Phase 1 actions
document.getElementById("btnCloseWing").addEventListener("click", async () => {
  try {
    const zoneId = state.data.zones[0].zone_id;
    const res = await api(`/api/v1/hierarchy/zones/${zoneId}/status`, {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, status: "MAINTENANCE_CLOSED" }),
    });
    showBox("cascadeOutput", res);
    refreshState();
  } catch (err) { toast(err.message, true); }
});
document.getElementById("btnReopenWing").addEventListener("click", async () => {
  try {
    const zoneId = state.data.zones[0].zone_id;
    const res = await api(`/api/v1/hierarchy/zones/${zoneId}/status`, {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, status: "ACTIVE" }),
    });
    showBox("cascadeOutput", res);
    refreshState();
  } catch (err) { toast(err.message, true); }
});
document.getElementById("btnIssueGuest").addEventListener("click", async () => {
  try {
    const scope = state.data.spaces.slice(0, 2).map((s) => s.space_id);
    const res = await api("/api/v1/auth/guest-tokens", {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, room_scope: scope, ttl_minutes: 120 }),
    });
    showBox("cascadeOutput", res);
    toast(`Issued auto-expiring guest token ${res.token_id}`);
  } catch (err) { toast(err.message, true); }
});

// Phase 2 actions
document.getElementById("schedulerForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const res = await api("/api/v1/scheduler/book", {
      method: "POST",
      body: JSON.stringify({
        tenant_id: state.tenantId,
        role: state.role,
        course_code: fd.get("course_code"),
        min_capacity: Number(fd.get("min_capacity")),
        priority_weight: Number(fd.get("priority_weight")),
        preferred_space_id: fd.get("preferred_space_id") || null,
      }),
    });
    showBox("schedulerOutput", res);
    toast(`Booked ${res.assigned_room} (${res.preempted_and_relocated.length} relocated)`);
    refreshState();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("gridForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    // Pick a non-overlapping floor-plan slot below the existing seeded rows
    const existing = (state.data && state.data.spaces) ? state.data.spaces : [];
    const customIdx = existing.filter((s) => (s.rect && s.rect.y >= 400)).length;
    const slotX = 28 + (customIdx % 4) * 215;
    const slotY = 404 + Math.floor(customIdx / 4) * 132;
    const res = await api("/api/v1/grid-builder/spaces", {
      method: "POST",
      body: JSON.stringify({
        tenant_id: state.tenantId,
        role: state.role,
        code: fd.get("code"),
        name: fd.get("name"),
        capacity: Number(fd.get("capacity")),
        type: fd.get("type"),
        x: slotX, y: slotY, w: 195, h: 110,
      }),
    });
    showBox("schedulerOutput", res);
    const gapMsg = res.spacing_check?.clear_spacing_confirmed
      ? ` (clear spacing verified: ${res.spacing_check.min_clearance_px ?? 16}px gap)`
      : "";
    toast(`Published ${res.code} to SVG Digital Twin!${gapMsg}`);
    refreshState();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("btnRunEtl").addEventListener("click", async () => {
  try {
    const res = await api("/api/v1/etl/sanitize-csv", {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, csv_text: document.getElementById("etlCsvInput").value }),
    });
    showBox("etlOutput", res);
    toast(`Scrubbed ${res.dropped_pii_columns.length} PII cols + ${res.inline_pii_redactions} inline redactions`);
  } catch (err) { toast(err.message, true); }
});

// Phase 3 actions
document.getElementById("wifiToggle").addEventListener("change", async (e) => {
  await api("/api/v1/organization/settings", {
    method: "PATCH",
    body: JSON.stringify({ tenant_id: state.tenantId, wifi_polling_enabled: e.target.checked }),
  });
  toast(`Optional Wi-Fi Polling ${e.target.checked ? "ENABLED" : "DISABLED"}`);
  refreshState();
});
document.getElementById("bldgModeSelect").addEventListener("change", async (e) => {
  const bldgId = state.data.buildings[0].building_id;
  await api(`/api/v1/buildings/${bldgId}/mode`, {
    method: "PATCH",
    body: JSON.stringify({ tenant_id: state.tenantId, operational_mode: e.target.value }),
  });
  toast(`Building operational_mode set to ${e.target.value}`);
  refreshState();
});
document.getElementById("btnEvalGhosts").addEventListener("click", async () => {
  const res = await api(`/api/v1/telemetry/evaluate-ghosts?tenant_id=${state.tenantId}`, { method: "POST" });
  showBox("ghostOutput", res);
  refreshState();
});
document.getElementById("btnSendWebhook").addEventListener("click", async () => {
  try {
    const payload = JSON.parse(document.getElementById("webhookJson").value);
    const res = await api(`/api/v1/telemetry/webhook?tenant_id=${state.tenantId}`, {
      method: "POST", body: JSON.stringify(payload),
    });
    showBox("webhookOutput", res);
    refreshState();
  } catch (err) { showBox("webhookOutput", err.message); toast(err.message, true); }
});
document.getElementById("btnSendPiiWebhook").addEventListener("click", async () => {
  const targetSpaceId = state.selectedSpaceId || (state.data && state.data.spaces && state.data.spaces[0] && state.data.spaces[0].space_id) || "sp-01";
  try {
    await api(`/api/v1/telemetry/webhook?tenant_id=${state.tenantId}`, {
      method: "POST",
      body: JSON.stringify({ space_id: targetSpaceId, student_name: "Sample Name", mac_address: "AA:BB:CC:11:22:33" }),
    });
  } catch (err) {
    showBox("webhookOutput", { expected_zero_pii_rejection: err.message });
    toast("Zero-PII policy blocked forbidden fields (HTTP 422)!");
  }
});

// Stage 4 Pilot Connector actions (Calendar/ICS, SNMP/Wi-Fi, Printable QR Plaques)
document.getElementById("btnImportIcs").addEventListener("click", async () => {
  try {
    const icsUrl = document.getElementById("icsUrlInput").value.trim();
    const icsText = document.getElementById("icsTextInput").value.trim();
    const res = await api("/api/v1/connectors/calendar/ics-import", {
      method: "POST",
      body: JSON.stringify({
        tenant_id: state.tenantId,
        role: state.role,
        ics_url: icsUrl || null,
        ics_text: icsUrl ? null : icsText,
      }),
    });
    showBox("icsOutput", res);
    toast(`ICS synced: ${res.imported} imported, ${res.updated} updated (${res.pii_properties_dropped} PII lines stripped).`);
    refreshState();
  } catch (err) { showBox("icsOutput", err.message); toast(err.message, true); }
});
document.getElementById("btnExportIcs").addEventListener("click", (e) => {
  downloadFromApi(
    `/api/v1/connectors/calendar/export.ics?tenant_id=${encodeURIComponent(state.tenantId)}`,
    {
      buttonEl: e.currentTarget,
      busyLabel: "Exporting .ICS...",
      fallbackFilename: `omnispace-${state.tenantId}.ics`,
      outputBoxId: "icsOutput",
    }
  );
});
document.getElementById("btnSendSnmpBatch").addEventListener("click", async () => {
  try {
    const payload = JSON.parse(document.getElementById("snmpBatchJson").value);
    const res = await api(`/api/v1/connectors/wifi-snmp/ingest?tenant_id=${encodeURIComponent(state.tenantId)}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showBox("snmpOutput", res);
    toast(`SNMP/Wi-Fi batch updated ${res.rooms_updated} room(s) (Zero-PII verified).`);
    refreshState();
  } catch (err) { showBox("snmpOutput", err.message); toast(err.message, true); }
});
document.getElementById("btnSendSnmpMac").addEventListener("click", async () => {
  try {
    await api(`/api/v1/connectors/wifi-snmp/ingest?tenant_id=${encodeURIComponent(state.tenantId)}`, {
      method: "POST",
      body: JSON.stringify({ readings: [{ ap_id: "AP-EAST-SH201", client_count: 5, client_mac: "AA:BB:CC:DD:EE:FF" }] }),
    });
  } catch (err) {
    showBox("snmpOutput", { expected_zero_pii_rejection: err.message });
    toast("Zero-PII policy blocked MAC address in SNMP payload (HTTP 422)!");
  }
});
document.getElementById("btnDownloadSnmpScript").addEventListener("click", (e) => {
  downloadFromApi(
    `/api/v1/connectors/wifi-snmp/collector-script?tenant_id=${encodeURIComponent(state.tenantId)}`,
    {
      buttonEl: e.currentTarget,
      busyLabel: "Downloading...",
      fallbackFilename: `omnispace_snmp_collector_${state.tenantId}.py`,
      outputBoxId: "snmpOutput",
    }
  );
});
document.getElementById("btnOpenQrSheet").addEventListener("click", () => {
  if (!canUseHomeQrPrinter()) {
    toast("QR Generator & Printer is restricted to Central Admin only.", true);
    return;
  }
  openUrlInNewTabOrSelf(`/api/v1/connectors/qr-plaques/sheet.html?${buildPlaqueQuery()}`);
});

// Home Page Dedicated QR Scanner (Admin, Faculty, Managers) & Admin-Only QR Generator/Printer
let qrCamStream = null;
let qrScanTimer = null;

function stopHomeQrCamera() {
  if (qrScanTimer) {
    clearInterval(qrScanTimer);
    qrScanTimer = null;
  }
  if (qrCamStream) {
    qrCamStream.getTracks().forEach((t) => t.stop());
    qrCamStream = null;
  }
  const video = document.getElementById("qrCameraVideo");
  const status = document.getElementById("qrCameraStatus");
  const startBtn = document.getElementById("btnStartQrCam");
  const stopBtn = document.getElementById("btnStopQrCam");
  if (video) {
    video.srcObject = null;
    video.style.display = "none";
  }
  if (status) {
    status.style.display = "block";
    status.innerHTML = "Camera idle. Click <strong>Start Camera</strong> or enter a room QR code below.";
  }
  if (startBtn) startBtn.disabled = false;
  if (stopBtn) stopBtn.disabled = true;
}

async function executeHomeQrScan(rawPayload) {
  if (!canUseHomeQrScanner()) {
    toast("Dedicated QR Scanner is restricted to Admin, Faculty, and Facility Managers.", true);
    return;
  }
  const payload = (rawPayload || document.getElementById("homeQrPayloadInput").value || "").trim();
  if (!payload) {
    toast("Scan a QR plaque or enter a room code / plaque token first.", true);
    return;
  }
  const [action, reasonCode] = (document.getElementById("homeQrActionSelect").value || "CHECK_IN|FINISHED_EARLY").split("|");
  try {
    const res = await api("/api/v1/connectors/qr-scan", {
      method: "POST",
      body: JSON.stringify({
        tenant_id: state.tenantId,
        role: state.role,
        qr_payload: payload,
        action,
        reason_code: reasonCode || "FINISHED_EARLY",
      }),
    });
    if (res.space_id) state.selectedSpaceId = res.space_id;
    showBox("homeQrScanOutput", res);
    toast(res.auto_work_order
      ? `Scanned ${res.room}: released & auto-created ticket ${res.auto_work_order.ticket_id}!`
      : `Scanned ${res.room}: ${action} applied (${state.role}).`);
    await refreshState();
    if (typeof window.refreshOmniSpace3D === "function") window.refreshOmniSpace3D();
  } catch (err) {
    showBox("homeQrScanOutput", { error: err.message });
    toast(err.message, true);
  }
}

document.getElementById("btnStartQrCam")?.addEventListener("click", async () => {
  if (!canUseHomeQrScanner()) {
    toast("Dedicated QR Scanner is restricted to Admin, Faculty, and Facility Managers.", true);
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("Camera access is unavailable in this browser; paste a QR URL or room code below.", true);
    return;
  }
  const video = document.getElementById("qrCameraVideo");
  const status = document.getElementById("qrCameraStatus");
  const startBtn = document.getElementById("btnStartQrCam");
  const stopBtn = document.getElementById("btnStopQrCam");
  try {
    qrCamStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    video.srcObject = qrCamStream;
    await video.play();
    video.style.display = "block";
    startBtn.disabled = true;
    stopBtn.disabled = false;
    if ("BarcodeDetector" in window) {
      status.textContent = "Camera active — point at an OmniSpace room QR door plaque...";
      const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
      qrScanTimer = setInterval(async () => {
        if (!qrCamStream || video.readyState < 2) return;
        try {
          const codes = await detector.detect(video);
          if (codes && codes.length && codes[0].rawValue) {
            const detected = codes[0].rawValue;
            document.getElementById("homeQrPayloadInput").value = detected;
            stopHomeQrCamera();
            await executeHomeQrScan(detected);
          }
        } catch (_e) {}
      }, 450);
    } else {
      status.textContent = "Camera preview active (native BarcodeDetector unsupported here — type/paste the plaque code below).";
    }
  } catch (err) {
    stopHomeQrCamera();
    toast(`Camera unavailable: ${err.message}`, true);
  }
});

document.getElementById("btnStopQrCam")?.addEventListener("click", stopHomeQrCamera);
document.getElementById("btnExecHomeQrScan")?.addEventListener("click", () => executeHomeQrScan());

document.getElementById("homeQrRoomSelect")?.addEventListener("change", refreshHomeQrPreview);
document.getElementById("btnGenQrPreview")?.addEventListener("click", () => {
  refreshHomeQrPreview();
  const sel = document.getElementById("homeQrRoomSelect");
  if (sel && sel.value) {
    showBox("homeQrPrinterOutput", {
      status: "preview_ready",
      space_id: sel.value,
      role_gate: "CENTRAL_ADMIN_ONLY",
      svg_url: `/api/v1/connectors/qr-plaque/${sel.value}.svg?${buildPlaqueQuery()}`,
      png_url: `/api/v1/connectors/qr-plaque/${sel.value}.png?${buildPlaqueQuery()}`,
    });
  }
});
document.getElementById("btnPrintQrSvg")?.addEventListener("click", () => {
  if (!canUseHomeQrPrinter()) return toast("Admin role required.", true);
  const spaceId = document.getElementById("homeQrRoomSelect").value;
  if (spaceId) openUrlInNewTabOrSelf(`/api/v1/connectors/qr-plaque/${encodeURIComponent(spaceId)}.svg?${buildPlaqueQuery()}`);
});
document.getElementById("btnDownloadQrPng")?.addEventListener("click", (e) => {
  if (!canUseHomeQrPrinter()) return toast("Admin role required.", true);
  const spaceId = document.getElementById("homeQrRoomSelect").value;
  if (!spaceId) return toast("Select a room first.", true);
  downloadFromApi(
    `/api/v1/connectors/qr-plaque/${encodeURIComponent(spaceId)}.png?${buildPlaqueQuery()}`,
    {
      buttonEl: e.currentTarget,
      busyLabel: "Downloading PNG...",
      fallbackFilename: `omnispace-${spaceId}-qr.png`,
      outputBoxId: "homeQrPrinterOutput",
    }
  );
});
document.getElementById("btnPrintBlockQr")?.addEventListener("click", () => {
  if (!canUseHomeQrPrinter()) return toast("Admin role required.", true);
  const bldgId = document.getElementById("homeQrBuildingSelect").value;
  const bldgParam = bldgId ? `&building_id=${encodeURIComponent(bldgId)}` : "";
  openUrlInNewTabOrSelf(`/api/v1/connectors/qr-plaques/sheet.html?${buildPlaqueQuery()}${bldgParam}`);
});

// Phase 4 actions
document.getElementById("btnRuntimeTick").addEventListener("click", async () => {
  const res = await api(`/api/v1/assets/runtime-tick?tenant_id=${state.tenantId}&hours=25`, { method: "POST" });
  toast(`Accumulated +25h runtime; ${res.new_alerts.length} predictive alert(s) generated.`);
  refreshState();
});

// Phase 5 actions
document.getElementById("aiModeSelect").addEventListener("change", async (e) => {
  await api("/api/v1/organization/settings", {
    method: "PATCH",
    body: JSON.stringify({ tenant_id: state.tenantId, ai_copilot_mode: e.target.value }),
  });
  toast(`AI Co-Pilot mode set to ${e.target.value}`);
  refreshState();
});
document.querySelectorAll(".chip").forEach((c) => {
  c.addEventListener("click", () => {
    document.getElementById("chatPrompt").value = c.dataset.prompt;
    document.getElementById("chatForm").requestSubmit();
  });
});
document.getElementById("chatForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("chatPrompt");
  const prompt = input.value.trim();
  if (!prompt) return;
  input.value = "";
  const box = document.getElementById("chatHistory");
  box.innerHTML += `<div class="msg user">${escapeSvg(prompt)}</div>`;
  try {
    const res = await api("/api/v1/copilot/chat", {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, prompt }),
    });
    const traces = res.tool_traces.map((t) => `[${t.rbac_status}] ${t.tool}(${JSON.stringify(t.args || {})})`).join(" → ");
    const engineTag = res.llm_provider === "gemini" ? `Gemini (${res.llm_model})` : "Built-In Engine";
    box.innerHTML += `<div class="msg bot">${escapeSvg(res.response)}<div class="trace">Engine: ${escapeSvg(engineTag)}${traces ? ` • Tool Trace: ${escapeSvg(traces)}` : ""}</div></div>`;
    refreshState();
  } catch (err) {
    box.innerHTML += `<div class="msg bot" style="border-color:#ef4444;color:#fca5a5">${escapeSvg(err.message)}</div>`;
  }
  box.scrollTop = box.scrollHeight;
});

document.getElementById("btnRunHoarding").addEventListener("click", async () => {
  const res = await api(`/api/v1/analytics/space-hoarding?tenant_id=${state.tenantId}`, { method: "POST" });
  showBox("analyticsOutput", res);
});
document.getElementById("btnRunRightSizing").addEventListener("click", async () => {
  const res = await api(`/api/v1/analytics/right-sizing?tenant_id=${state.tenantId}`);
  showBox("analyticsOutput", res);
});
document.getElementById("btnEvalBms").addEventListener("click", async () => {
  const res = await api(`/api/v1/bms/evaluate?tenant_id=${state.tenantId}`);
  showBox("bmsOutput", res);
});
document.getElementById("btnThrottleWetLab").addEventListener("click", async () => {
  const spaces = (state.data && state.data.spaces) || [];
  const excl = spaces.find((s) => s.bms_exclusion_zone) || spaces.find((s) => s.space_id === state.selectedSpaceId) || spaces[0];
  if (!excl) { toast("No spaces available for this institution.", true); return; }
  try {
    const res = await api(`/api/v1/bms/spaces/${encodeURIComponent(excl.space_id)}/throttle?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`, { method: "POST" });
    showBox("bmsOutput", res);
  } catch (err) { showBox("bmsOutput", { safeguard_enforced: err.message }); toast(`Hard exclusion safeguard blocked ${excl.code || excl.space_id}!`, true); }
});
document.getElementById("btnUnlockBms").addEventListener("click", async () => {
  try {
    const res = await api("/api/v1/bms/unlock", {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, pilot_ref: `${state.tenantId.toUpperCase()}-VALIDATED-2026` }),
    });
    showBox("bmsOutput", res);
    toast("Automated BMS throttling unlocked after validation.");
  } catch (err) { toast(err.message, true); }
});
document.getElementById("btnThrottleSh201").addEventListener("click", async () => {
  const spaces = (state.data && state.data.spaces) || [];
  const target = spaces.find(
    (s) => s.status === "ACTIVE" && !s.bms_exclusion_zone && s.live_state !== "OCCUPIED" && s.live_state !== "MAINTENANCE_ACTIVE"
  ) || spaces.find((s) => s.space_id === state.selectedSpaceId) || spaces[0];
  if (!target) { toast("No spaces available for this institution.", true); return; }
  try {
    const res = await api(`/api/v1/bms/spaces/${encodeURIComponent(target.space_id)}/throttle?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`, { method: "POST" });
    showBox("bmsOutput", res);
    toast(`Throttled empty ${target.code || target.space_id} HVAC/lighting!`);
  } catch (err) { showBox("bmsOutput", { blocked: err.message }); toast(err.message, true); }
});
document.getElementById("btnTriageUnack").addEventListener("click", async () => {
  try {
    await api(`/api/v1/triage/overlay?tenant_id=${state.tenantId}&role=${state.role}&acknowledged=false`);
  } catch (err) { showBox("triageOutput", { statutory_gate_enforced: err.message }); }
});
document.getElementById("btnTriageAck").addEventListener("click", async () => {
  try {
    const res = await api(`/api/v1/triage/overlay?tenant_id=${state.tenantId}&role=${state.role}&acknowledged=true`);
    showBox("triageOutput", res);
  } catch (err) { toast(err.message, true); }
});

// Phase 6 actions
document.getElementById("btnRunMigration").addEventListener("click", async () => {
  try {
    const res = await api("/api/v1/migration/snapshot", {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, target_tier: document.getElementById("migTargetTier").value }),
    });
    triggerBlobDownload(new Blob([JSON.stringify(res.file)], { type: "application/json" }), `omnispace-move-${state.tenantId}-${res.snapshot_id}.json`);
    const s = res.summary;
    const box = document.getElementById("migrationOutput");
    box.classList.remove("hidden");
    box.textContent = `Key for this file (shown only now): ${res.move_key}\n\n`
      + `In the file: ${s.rooms} rooms, ${s.classes} classes, ${s.equipment} pieces of equipment, ${s.accounts} accounts, ${s.records} records in all.\n\n`
      + res.steps.map((step, n) => `${n + 1}. ${step}`).join("\n");
    toast("File saved. Write down the key before you leave this page.");
  } catch (err) { toast(err.message, true); }
});
document.getElementById("btnPilotAudit").addEventListener("click", async () => {
  const res = await api(`/api/v1/pilot/audit-report?tenant_id=${state.tenantId}`);
  showBox("pilotOutput", res);
  toast(res.headline_metric);
});

// Google OAuth SSO Session, Special Role Badges & Same-Organization Role Directory
function formatRoleBadge(role, customLabel = null) {
  const b = (state.roleBadges && state.roleBadges[role]) || null;
  const label = customLabel || (b ? (role === "MASTER_OWNER" ? `${b.emblem_name} • ${b.label}` : b.label) : role);
  const icon = b && b.logo_url
    ? `<img class="role-badge-icon" src="${escapeSvg(b.logo_url)}" alt="${escapeSvg(b.emblem_name || label)}" />`
    : "";
  return `<span class="role-badge ${escapeSvg(role)}" title="${escapeSvg(b ? b.emblem_name : label)}">${icon}<span>${escapeSvg(label)}</span></span>`;
}

function renderTopbarRoleBadge() {
  const el = document.getElementById("topbarRoleBadge");
  if (el) el.innerHTML = formatRoleBadge(state.role);
}

async function loadRoleBadges() {
  try {
    const res = await api("/api/v1/governance/badges");
    if (res && res.badges) state.roleBadges = res.badges;
  } catch (_err) {}
  renderTopbarRoleBadge();
  renderBadgeGalleryAndControls();
}

function renderBadgeGalleryAndControls() {
  const gallery = document.getElementById("govBadgeGallery");
  const customizer = document.getElementById("govBadgeCustomizer");
  const lockedRow = document.getElementById("govBadgeLockedRow");
  const policyChip = document.getElementById("govBadgePolicyChip");
  const targetSel = document.getElementById("govBadgeTargetSelect");
  if (!gallery) return;

  const order = ["MASTER_OWNER", "MASTER_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"];
  gallery.innerHTML = order.map((rk) => {
    const b = state.roleBadges[rk];
    if (!b) return "";
    const isWolf = rk === "MASTER_OWNER";
    return `
      <div class="badge-tile ${isWolf ? "is-wolf" : ""}">
        <img class="badge-tile-img" src="${escapeSvg(b.logo_url)}" alt="${escapeSvg(b.emblem_name)}" />
        <div class="badge-tile-body">
          ${formatRoleBadge(rk, b.label)}
          <div class="badge-tile-emblem">${escapeSvg(b.emblem_name)}</div>
          <div class="badge-tile-meta ${b.customizable ? "is-custom" : ""}">${b.customizable ? "Master Customizable" : "Locked System Crest"}</div>
        </div>
      </div>
    `;
  }).join("");

  const isMasterRole = ["MASTER_OWNER", "MASTER_ADMIN"].includes(state.role);
  if (customizer) customizer.classList.toggle("hidden", !isMasterRole);
  if (lockedRow) lockedRow.classList.toggle("hidden", isMasterRole);
  if (policyChip) {
    policyChip.textContent = isMasterRole ? `Logo Edit Unlocked (${state.role})` : "Logo Edit Locked (Master Only)";
    policyChip.className = isMasterRole ? "badge AVAILABLE" : "badge WARNING";
  }
  if (isMasterRole && targetSel) {
    const editable = state.role === "MASTER_OWNER" ? ["MASTER_OWNER", "MASTER_ADMIN"] : ["MASTER_ADMIN"];
    const prev = targetSel.value;
    targetSel.innerHTML = editable.map((rk) => {
      const b = state.roleBadges[rk];
      return `<option value="${rk}">${escapeSvg(b.label)} (${escapeSvg(b.emblem_name)})</option>`;
    }).join("");
    if (editable.includes(prev)) targetSel.value = prev;
    const activeB = state.roleBadges[targetSel.value];
    const nameEl = document.getElementById("govBadgeEmblemName");
    if (activeB && nameEl) nameEl.value = activeB.emblem_name || "";
  }
}

async function loadAuthSession() {
  const params = new URLSearchParams(window.location.search);
  if (params.get("auth") === "success") {
    toast("Signed in with Google successfully!");
    window.history.replaceState({}, "", "/");
  } else if (params.get("auth_error")) {
    toast(`Sign-in error: ${params.get("auth_error")}`, true);
    window.history.replaceState({}, "", "/");
  } else if (params.get("qr_room")) {
    if (params.get("tenant")) state.tenantId = params.get("tenant");
    state.selectedSpaceId = params.get("qr_room");
    toast(`Loaded room from QR Door Plaque (${state.selectedSpaceId}).`);
  }

  try {
    const me = await api("/api/auth/me");
    state.authUser = me.authenticated ? me.user : null;
    state.requireAuth = Boolean(me.require_auth);
    applySignInGate();
    state.roleSwitch = me.role_switch || {
      eligible: false,
      enabled: false,
      verified_role: null,
      can_assume_master_owner: false,
      allowed_roles: [],
    };
    renderAuthControls(me);
    if (state.authUser) {
      state.demoMasterIdentity = null;
      state.tenantId = state.authUser.tenant_id;
      state.role = state.authUser.role;
    }
    applyRoleSwitchUI();
    renderTopbarRoleBadge();
  } catch (_err) {
    // Non-blocking fallback to demo mode
    applyRoleSwitchUI();
  }
}

// With login switched on, signed-out visitors get one clear instruction.
function applySignInGate() {
  const notice = document.getElementById("signInNotice");
  if (notice) notice.classList.toggle("hidden", !state.requireAuth || Boolean(state.authUser));
}

// Remove private data this browser may have kept for offline use.
async function clearOfflineCopies() {
  if (!("caches" in window)) return;
  try {
    const names = await caches.keys();
    await Promise.all(names.map((n) => caches.delete(n)));
  } catch (_err) {
    // Storage may be blocked; there is then nothing cached to remove.
  }
}

function renderAuthControls(me) {
  const wrap = document.getElementById("authControls");
  const visWrap = document.getElementById("roleVisibilityWrap");
  const visToggle = document.getElementById("myRoleVisibilityToggle");
  const roleText = document.getElementById("myRoleLabelText");
  if (!wrap) return;
  if (me && me.authenticated && me.user) {
    const u = me.user;
    const label = u.name || u.email;
    const initials = (label || "U").trim().charAt(0).toUpperCase();
    const avatar = u.picture
      ? `<img class="user-avatar" src="${escapeSvg(u.picture)}" alt="${escapeSvg(initials)}" referrerpolicy="no-referrer" />`
      : `<span class="user-avatar">${escapeSvg(initials)}</span>`;
    wrap.innerHTML = `
      <div class="user-pill" title="${escapeSvg(u.email)}">
        ${avatar}
        <span class="user-name">${escapeSvg(label)}</span>
        ${formatRoleBadge(u.role)}
      </div>
      <button id="btnGoogleLogout" class="btn" style="padding:5px 8px;font-size:0.74rem">Sign out</button>
    `;
    if (visWrap && visToggle) {
      visWrap.classList.remove("hidden");
      visToggle.checked = u.show_role_publicly !== false;
      const shortLabel = { MASTER_OWNER: "Shadow Wolf (Master Owner)", MASTER_ADMIN: "Master Admin", CENTRAL_ADMIN: "Admin", FACILITY_MANAGER: "Facility Manager", INSTRUCTOR: "Teacher", STANDARD_USER: "Member" }[u.role] || u.role;
      if (roleText) roleText.textContent = shortLabel;
      visToggle.onchange = async (e) => {
        try {
          await api("/api/auth/me/visibility", {
            method: "PATCH",
            body: JSON.stringify({ show_role_publicly: e.target.checked }),
          });
          state.authUser.show_role_publicly = e.target.checked;
          toast(e.target.checked ? "Your role badge is now visible to your organization." : "Your role badge is now hidden from other members.");
          loadOrgDirectory();
        } catch (err) { toast(err.message, true); }
      };
    }
    document.getElementById("btnGoogleLogout").addEventListener("click", async () => {
      await api("/api/auth/logout", { method: "POST" });
      await clearOfflineCopies();
      // A full reload is the only sure way to clear everything this person could see.
      window.location.replace("/");
    });
  } else {
    if (visWrap) visWrap.classList.add("hidden");
    wrap.innerHTML = `<a id="btnGoogleLogin" href="/api/auth/login" class="btn primary" style="padding:5px 10px;font-size:0.74rem;text-decoration:none;display:inline-flex;align-items:center;gap:5px">Sign in with Google</a>`;
  }
}

async function loadOrgDirectory() {
  const box = document.getElementById("orgDirectory");
  if (!box) return;
  try {
    const res = await api(`/api/auth/directory?tenant_id=${encodeURIComponent(state.tenantId)}`);
    const members = res.members || [];
    const isAdmin = Boolean(state.authUser && state.authUser.role === "CENTRAL_ADMIN");
    if (!members.length) {
      box.innerHTML = `<div class="muted">No visible Admins, Managers, or Teachers in this organization yet.</div>`;
      return;
    }
    box.innerHTML = members.map((m) => {
      const initials = (m.name || "U").trim().charAt(0).toUpperCase();
      const avatar = m.picture
        ? `<img class="user-avatar" src="${escapeSvg(m.picture)}" alt="${escapeSvg(initials)}" referrerpolicy="no-referrer" />`
        : `<span class="user-avatar">${escapeSvg(initials)}</span>`;
      const hiddenTag = !m.show_role_publicly ? `<span class="muted" style="font-size:0.7rem">(Hidden from org)</span>` : "";
      const adminRolePicker = isAdmin && m.email && !m.is_self
        ? `<select style="padding:3px 6px;font-size:0.72rem" onchange="updateMemberRole(${jsArg(m.email)}, this.value)">
             <option value="CENTRAL_ADMIN" ${m.role === "CENTRAL_ADMIN" ? "selected" : ""}>Admin</option>
             <option value="FACILITY_MANAGER" ${m.role === "FACILITY_MANAGER" ? "selected" : ""}>Manager</option>
             <option value="INSTRUCTOR" ${m.role === "INSTRUCTOR" ? "selected" : ""}>Teacher</option>
             <option value="STANDARD_USER" ${m.role === "STANDARD_USER" ? "selected" : ""}>Member</option>
           </select>`
        : "";
      return `
        <div class="item-row">
          <div style="display:flex;align-items:center;gap:8px">
            ${avatar}
            <div>
              <strong>${escapeSvg(m.name)}${m.is_self ? " (You)" : ""}</strong> ${hiddenTag}
              ${m.email ? `<div class="muted" style="font-size:0.72rem">${escapeSvg(m.email)}</div>` : ""}
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:6px">
            ${formatRoleBadge(m.role)}
            ${adminRolePicker}
          </div>
        </div>
      `;
    }).join("");
  } catch (_err) {
    box.innerHTML = `<div class="muted">Organization directory unavailable.</div>`;
  }
}

window.updateMemberRole = async (email, newRole) => {
  try {
    await api(`/api/auth/users/${encodeURIComponent(email)}`, {
      method: "PATCH",
      body: JSON.stringify({ role: newRole, tenant_id: state.tenantId }),
    });
    toast(`Updated ${email} to ${newRole}.`);
    loadOrgDirectory();
  } catch (err) { toast(err.message, true); }
};

// ------------------------------------------------------------------
// Master Owner & Organisation Admin Governance (3-Tier RBAC UI)
// ------------------------------------------------------------------
function updatePersonalControlTopbarBtn() {
  const btn = document.getElementById("btnOpenPersonalControl");
  if (!btn) return;
  const isMaster = ["MASTER_OWNER", "MASTER_ADMIN"].includes(state.role);
  btn.classList.toggle("hidden", !isMaster);
  btn.classList.toggle("is-master-admin", state.role === "MASTER_ADMIN");
  if (isMaster) {
    const b = state.roleBadges[state.role] || {};
    const icon = b.logo_url ? `<img class="role-badge-icon" src="${escapeSvg(b.logo_url)}" alt="" />` : "";
    const label = state.role === "MASTER_OWNER" ? "Personal Admin Control" : "Master Admin Control";
    btn.innerHTML = `${icon}<span>${label}</span>`;
  }
}

async function loadPersonalAdminControl() {
  const sec = document.getElementById("govPersonalControlSection");
  if (!sec) return;
  if (!["MASTER_OWNER", "MASTER_ADMIN"].includes(state.role)) {
    sec.classList.add("hidden");
    return;
  }
  sec.classList.remove("hidden");
  try {
    const data = await api(`/api/v1/governance/personal-control?role=${encodeURIComponent(state.role)}`);
    const isOwner = state.role === "MASTER_OWNER";
    const avatar = document.getElementById("personalControlAvatar");
    const title = document.getElementById("personalControlTitle");
    const sub = document.getElementById("personalControlSubtitle");
    const tierBadge = document.getElementById("personalControlTierBadge");
    const maHint = document.getElementById("personalMasterAdminsHint");
    const maScopeBadge = document.getElementById("personalMasterAdminsScopeBadge");
    const maList = document.getElementById("personalMasterAdminList");
    const maForm = document.getElementById("personalAddMasterAdminForm");
    const maGuard = document.getElementById("personalMasterAdminGuardBox");
    const lowerList = document.getElementById("personalLowerAdminList");

    if (avatar && data.badge && data.badge.logo_url) avatar.src = data.badge.logo_url;
    if (title) title.textContent = data.console_title || "Personal Admin Control";
    if (sub) {
      sub.textContent = isOwner
        ? "You are the immutable Master Owner (Shadow Wolf). Choose, suspend, or remove Master Admins and manage all admins below you. No Master Admin can touch you."
        : "You are a chosen Master Admin. You can appoint, suspend, or remove Platform & On-Prem Admins below you, but you cannot touch the Master Owner or peer Master Admins.";
    }
    if (tierBadge) {
      tierBadge.textContent = isOwner ? "TIER 0 • IMMUTABLE MASTER OWNER" : "TIER 1 • CHOSEN MASTER ADMIN";
      tierBadge.className = isOwner ? "badge AVAILABLE" : "badge OCCUPIED";
    }
    if (maHint) {
      maHint.textContent = isOwner
        ? "Exclusively choose, suspend, reactivate, or remove Master Admins."
        : "Read-only roster. Only Master Owner can add, suspend, or remove Master Admins.";
    }
    if (maScopeBadge) {
      maScopeBadge.textContent = isOwner ? "Owner Exclusive Control" : "Read-Only (Owner Only)";
      maScopeBadge.className = isOwner ? "badge AVAILABLE" : "badge WARNING";
    }
    if (maForm) maForm.classList.toggle("hidden", !isOwner);
    if (maGuard) maGuard.classList.toggle("hidden", isOwner);

    if (maList) {
      maList.innerHTML = (data.master_admins || []).map((m) => `
        <div class="item-row" style="align-items:flex-start">
          <div>
            <strong>${escapeSvg(m.display_name)}</strong>
            <span style="margin-left:6px">${formatRoleBadge("MASTER_ADMIN")}</span>
            <span class="badge ${m.status === "ACTIVE" ? "AVAILABLE" : "MAINTENANCE_ACTIVE"}" style="margin-left:4px">${escapeSvg(m.status)}</span>
            <div class="muted" style="font-size:0.74rem;margin-top:3px">${escapeSvg(m.title || "Chosen Master Admin")}${m.email ? ` • ${escapeSvg(m.email)}` : ""}</div>
          </div>
          ${isOwner ? `
          <div style="display:flex;flex-direction:column;gap:5px">
            <button type="button" class="btn ${m.status === "ACTIVE" ? "" : "secondary"}" style="padding:4px 8px;font-size:0.72rem" onclick="toggleMasterAdminStatus(${jsArg(m.master_admin_id)}, '${m.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE"}')">
              ${m.status === "ACTIVE" ? "Suspend" : "Reactivate"}
            </button>
            <button type="button" class="btn danger" style="padding:4px 8px;font-size:0.72rem" onclick="removeMasterAdminById(${jsArg(m.master_admin_id)})">Remove</button>
          </div>` : `<span class="badge WARNING">Protected</span>`}
        </div>
      `).join("") || `<div class="muted">No chosen Master Admins yet.</div>`;
    }

    if (lowerList) {
      lowerList.innerHTML = (data.lower_admins || []).map((a) => `
        <div class="item-row" style="align-items:flex-start">
          <div>
            <strong>${escapeSvg(a.display_name)}</strong>
            <span style="margin-left:6px">${formatRoleBadge(a.admin_type)}</span>
            <span class="badge ${a.status === "ACTIVE" ? "AVAILABLE" : "MAINTENANCE_ACTIVE"}" style="margin-left:4px">${escapeSvg(a.status)}</span>
            <div class="muted" style="font-size:0.74rem;margin-top:3px">Org: <strong>${escapeSvg(a.org_name)}</strong> • ${escapeSvg(a.deployment_scope)}</div>
          </div>
          <div style="display:flex;flex-direction:column;gap:5px">
            <button type="button" class="btn ${a.status === "ACTIVE" ? "" : "secondary"}" style="padding:4px 8px;font-size:0.72rem" onclick="togglePlatformAdminStatus(${jsArg(a.admin_id)}, '${a.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE"}')">
              ${a.status === "ACTIVE" ? "Suspend" : "Reactivate"}
            </button>
            <button type="button" class="btn danger" style="padding:4px 8px;font-size:0.72rem" onclick="removePlatformAdminById(${jsArg(a.admin_id)})">Remove</button>
          </div>
        </div>
      `).join("") || `<div class="muted">No Platform / On-Prem Admins registered yet.</div>`;
    }
  } catch (err) {
    toast(err.message, true);
  }
}

async function loadGovernanceView() {
  const roleBadge = document.getElementById("govActiveRoleBadge");
  const ownerSec = document.getElementById("govMasterOwnerSection");
  const adminPrivSec = document.getElementById("govAdminPrivacySection");
  const orgLocked = document.getElementById("govOrgLockedNotice");
  const orgLockedMsg = document.getElementById("govOrgLockedMessage");
  const masterAdminActions = document.getElementById("govMasterAdminActions");
  const orgGrid = document.getElementById("govOrgAdminGrid");
  if (!ownerSec || !adminPrivSec || !orgGrid) return;

  const role = state.role;
  renderTopbarRoleBadge();
  updatePersonalControlTopbarBtn();
  renderBadgeGalleryAndControls();
  if (roleBadge) {
    roleBadge.innerHTML = `${formatRoleBadge(role)} <span class="muted" style="margin-left:6px;font-size:0.74rem">Org: ${escapeSvg(state.tenantId)}</span>`;
    roleBadge.className = "";
  }

  ownerSec.classList.toggle("hidden", role !== "MASTER_OWNER");
  adminPrivSec.classList.toggle("hidden", !["PLATFORM_ADMIN", "ON_PREM_ADMIN"].includes(role));
  if (masterAdminActions) masterAdminActions.classList.toggle("hidden", role !== "MASTER_ADMIN");

  if (typeof window !== "undefined") window.platformAccess?.renderCard();
  await loadPersonalAdminControl();
  if (role === "MASTER_OWNER") {
    await loadMasterOwnerDashboard();
  }
  if (["PLATFORM_ADMIN", "ON_PREM_ADMIN"].includes(role)) {
    await loadAdminSelfPrivacyForm();
  }

  try {
    const wsData = await api(
      `/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/workspace?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(role)}`
    );
    if (wsData.access_mode === "ORG_ADMIN") {
      orgLocked.classList.add("hidden");
      orgGrid.classList.remove("hidden");
      renderOrgWorkspace(wsData);
      await loadOrgCustomRolesDashboard();
    }
  } catch (err) {
    orgGrid.classList.add("hidden");
    document.getElementById("govCustomRolesSection")?.classList.add("hidden");
    orgLocked.classList.remove("hidden");
    orgLocked.style.borderColor = "#ef4444";
    orgLockedMsg.innerHTML = `
      <strong>Access Denied by Organisational Privacy Firewall:</strong><br/>
      <code>${escapeSvg(err.message)}</code><br/><br/>
      This organisation's own admin manages its people and roles.
    `;
  }
}

const REGISTRY_ACCESS = {
  OPEN: "Open to you now",
  SAMPLE: "Demo organisation, no real people yet",
  PENDING: "You asked. Waiting for its admin",
  REFUSED: "Its admin refused",
  CLOSED: "Closed to you",
};

window.chooseTenant = (tenantId) => {
  const sel = document.getElementById("tenantSelect");
  sel.value = tenantId;
  sel.dispatchEvent(new Event("change"));
};

async function loadMasterOwnerDashboard() {
  try {
    const dash = await api(`/api/v1/governance/master-owner/dashboard?role=${encodeURIComponent(state.role)}`);
    syncTenantOptions(dash.organisation_registry);
    const adminList = document.getElementById("govPlatformAdminList");
    const regList = document.getElementById("govOrgRegistryList");
    const spList = document.getElementById("govProviderTeamList");
    const auditList = document.getElementById("govPlatformAuditList");

    if (adminList) {
      adminList.innerHTML = (dash.platform_admins || []).map((a) => `
        <div class="item-row" style="align-items:flex-start">
          <div>
            <strong>${escapeSvg(a.display_name)}</strong>
            <span style="margin-left:6px">${formatRoleBadge(a.admin_type)}</span>
            <span class="badge ${a.status === "ACTIVE" ? "AVAILABLE" : "MAINTENANCE_ACTIVE"}" style="margin-left:4px">${escapeSvg(a.status)}</span>
            <div class="muted" style="font-size:0.75rem;margin-top:3px">Affiliation: <strong>${escapeSvg(a.org_name)}</strong> • Scope: ${escapeSvg(a.deployment_scope)}</div>
            <div class="muted" style="font-size:0.74rem;margin-top:2px">
              Email: <code>${escapeSvg(a.email)}</code> • Contact: <code>${escapeSvg(a.phone)}</code> • Address: <code>${escapeSvg(a.residential_address)}</code>
            </div>
          </div>
          <div style="display:flex;flex-direction:column;gap:5px">
            <button type="button" class="btn ${a.status === "ACTIVE" ? "" : "secondary"}" style="padding:4px 8px;font-size:0.72rem" onclick="togglePlatformAdminStatus(${jsArg(a.admin_id)}, '${a.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE"}')">
              ${a.status === "ACTIVE" ? "Suspend" : "Reactivate"}
            </button>
            <button type="button" class="btn danger" style="padding:4px 8px;font-size:0.72rem" onclick="removePlatformAdminById(${jsArg(a.admin_id)})">Remove</button>
          </div>
        </div>
      `).join("") || `<div class="muted">No platform administrators registered yet.</div>`;
    }

    if (regList) {
      regList.innerHTML = (dash.organisation_registry || []).map((o) => `
        <div class="item-row">
          <div>
            <strong>${escapeSvg(o.name)}</strong> (${escapeSvg(o.deployment_tier)})<br/>
            <span class="muted" style="font-size:0.74rem">${REGISTRY_ACCESS[o.your_access] || REGISTRY_ACCESS.CLOSED}</span>
          </div>
          <button type="button" class="btn" style="padding:4px 8px;font-size:0.72rem" onclick="chooseTenant(${jsArg(o.tenant_id)})">${o.your_access === "OPEN" || o.your_access === "SAMPLE" ? "Open" : "Ask"}</button>
        </div>
      `).join("");
    }

    if (spList) {
      spList.innerHTML = (dash.service_provider_team || []).map((p) => `
        <div class="item-row">
          <div>
            <strong>${escapeSvg(p.display_name)}</strong>
            <div class="muted" style="font-size:0.74rem">${escapeSvg(p.title)}</div>
          </div>
          ${formatRoleBadge(p.is_master_owner ? "MASTER_OWNER" : "MASTER_ADMIN")}
        </div>
      `).join("");
    }

    if (auditList) {
      auditList.innerHTML = (dash.platform_audit_log || []).map((e) => `
        <div class="item-row">
          <span><strong>${escapeSvg(e.action)}</strong> — ${escapeSvg(e.summary)}</span>
        </div>
      `).join("");
    }
  } catch (err) {
    toast(err.message, true);
  }
}

async function loadAdminSelfPrivacyForm() {
  const sel = document.getElementById("govPrivacyAdminSelect");
  if (!sel || !sel.value) return;
  try {
    const prof = await api(
      `/api/v1/governance/platform-admins/${encodeURIComponent(sel.value)}/self-privacy?role=${encodeURIComponent(state.role)}`
    );
    document.getElementById("govPrivEmail").value = prof.email || "";
    document.getElementById("govPrivPhone").value = prof.phone || "";
    document.getElementById("govPrivAddress").value = prof.residential_address || "";
    document.getElementById("govPrivShareEmail").checked = Boolean(prof.share_email_with_owner);
    document.getElementById("govPrivShareContact").checked = Boolean(prof.share_contact_with_owner);
  } catch (err) {
    showBox("govPrivacyOutput", { error: err.message });
  }
}

function renderOrgWorkspace(wsData) {
  const titleEl = document.getElementById("govOrgWsTitle");
  const memList = document.getElementById("govOrgMembersList");
  const actList = document.getElementById("govOrgActivityList");
  if (titleEl) titleEl.textContent = wsData.workspace.workspace_name || "Independent Organisation Workspace";

  if (memList) {
    memList.innerHTML = (wsData.members || []).map((m) => `
      <div class="item-row">
        <div>
          <strong>${escapeSvg(m.display_name)}</strong>
          <span style="margin-left:6px">${formatRoleBadge(m.role, (wsData.role_labels && wsData.role_labels[m.role]) || null)}</span>
          <div class="muted" style="font-size:0.74rem">${escapeSvg(m.email)} • ${escapeSvg(m.department)}${m.joined ? "" : " • Invited, has not signed in yet"}</div>
        </div>
        <div style="display:flex;align-items:center;gap:6px">
          <select style="padding:3px 6px;font-size:0.72rem" onchange="updateOrgWorkspaceMemberRole(${jsArg(m.member_id)}, this.value)">
            <option value="CENTRAL_ADMIN" ${m.role === "CENTRAL_ADMIN" ? "selected" : ""}>Org Admin</option>
            <option value="FACILITY_MANAGER" ${m.role === "FACILITY_MANAGER" ? "selected" : ""}>Manager</option>
            <option value="INSTRUCTOR" ${m.role === "INSTRUCTOR" ? "selected" : ""}>Teacher</option>
            <option value="STANDARD_USER" ${m.role === "STANDARD_USER" ? "selected" : ""}>Member</option>
          </select>
          <button type="button" class="btn danger" style="padding:4px 8px;font-size:0.72rem" onclick="removeOrgWorkspaceMember(${jsArg(m.member_id)})">Remove</button>
        </div>
      </div>
    `).join("") || `<div class="muted">No members in this organisation workspace yet.</div>`;
  }

  if (actList) {
    actList.innerHTML = (wsData.private_activity || []).map((a) => `
      <div class="item-row">
        <span><strong>${escapeSvg(a.action)}</strong> — ${escapeSvg(a.summary)}</span>
      </div>
    `).join("") || `<div class="muted">No private organisation activity yet.</div>`;
  }
}

window.togglePlatformAdminStatus = async (adminId, newStatus) => {
  try {
    await api(`/api/v1/governance/platform-admins/${encodeURIComponent(adminId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ role: state.role, status: newStatus }),
    });
    toast(`Updated platform administrator status to ${newStatus}.`);
    loadGovernanceView();
  } catch (err) { toast(err.message, true); }
};

window.removePlatformAdminById = async (adminId) => {
  try {
    await api(`/api/v1/governance/platform-admins/${encodeURIComponent(adminId)}?role=${encodeURIComponent(state.role)}`, {
      method: "DELETE",
    });
    toast("Removed platform administrator.");
    loadGovernanceView();
  } catch (err) { toast(err.message, true); }
};

window.updateOrgWorkspaceMemberRole = async (memberId, newRole) => {
  try {
    await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/members/${encodeURIComponent(memberId)}`, {
      method: "PATCH",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, member_role: newRole }),
    });
    toast("Updated member role silently (zero Master Owner notification).");
    loadGovernanceView();
  } catch (err) { toast(err.message, true); }
};

window.removeOrgWorkspaceMember = async (memberId) => {
  try {
    await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/members/${encodeURIComponent(memberId)}?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`, {
      method: "DELETE",
    });
    toast("Removed member from organisation workspace (zero Master Owner notification).");
    loadGovernanceView();
  } catch (err) { toast(err.message, true); }
};

document.getElementById("btnRefreshGovernance")?.addEventListener("click", loadGovernanceView);

document.getElementById("govAddAdminForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const res = await api("/api/v1/governance/platform-admins", {
      method: "POST",
      body: JSON.stringify({
        role: state.role,
        display_name: fd.get("display_name"),
        admin_type: fd.get("admin_type"),
        org_id: fd.get("org_id"),
        deployment_scope: fd.get("deployment_scope"),
        email: fd.get("email") || "",
        phone: fd.get("phone") || "",
        share_email_with_owner: false,
        share_contact_with_owner: false,
      }),
    });
    toast(`Appointed ${res.display_name} (${res.admin_type}). Contact details private by default.`);
    e.target.reset();
    loadGovernanceView();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("govAddProviderForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const res = await api("/api/v1/governance/service-provider-team", {
      method: "POST",
      body: JSON.stringify({ role: state.role, display_name: fd.get("display_name"), title: fd.get("title") }),
    });
    toast(`Added ${res.display_name} to Service Provider Team.`);
    e.target.reset();
    loadGovernanceView();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("btnTestOwnerFirewall")?.addEventListener("click", async () => {
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/workspace?tenant_id=${encodeURIComponent(state.tenantId)}&role=MASTER_OWNER`);
    showBox("govFirewallOutput", { note: "This organisation's admin has allowed you to see its data:", response: res });
  } catch (err) {
    showBox("govFirewallOutput", { privacy_firewall_enforced: true, blocked_response: err.message });
    toast("Privacy Firewall confirmed: Master Owner blocked from org private data (403)!");
  }
});

document.getElementById("btnTestOwnerCustomRolesBlock")?.addEventListener("click", async () => {
  try {
    await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles?tenant_id=${encodeURIComponent(state.tenantId)}&role=MASTER_OWNER`);
  } catch (err) {
    showBox("govFirewallOutput", { master_owner_custom_roles_restriction_enforced: true, blocked_response: err.message });
    toast("Confirmed (403): Master Owner cannot inspect or manage any organisation's custom roles!");
  }
});

document.getElementById("govPrivacyAdminSelect")?.addEventListener("change", loadAdminSelfPrivacyForm);
document.getElementById("btnSaveAdminPrivacy")?.addEventListener("click", async () => {
  const adminId = document.getElementById("govPrivacyAdminSelect").value;
  try {
    const res = await api(`/api/v1/governance/platform-admins/${encodeURIComponent(adminId)}/privacy`, {
      method: "PATCH",
      body: JSON.stringify({
        role: state.role,
        email: document.getElementById("govPrivEmail").value,
        phone: document.getElementById("govPrivPhone").value,
        residential_address: document.getElementById("govPrivAddress").value,
        share_email_with_owner: document.getElementById("govPrivShareEmail").checked,
        share_contact_with_owner: document.getElementById("govPrivShareContact").checked,
      }),
    });
    showBox("govPrivacyOutput", { saved_master_owner_projection: res.master_owner_view });
    toast("Privacy preferences saved! Residential address remains permanently private.");
  } catch (err) { toast(err.message, true); }
});

document.getElementById("btnTestAdminDemoteOwner")?.addEventListener("click", async () => {
  try {
    await api(`/api/v1/governance/master-owner/guard?role=${encodeURIComponent(state.role)}&action=demote`, { method: "POST" });
  } catch (err) {
    showBox("govAdminGuardOutput", { master_owner_immutability_enforced: true, detail: err.message });
    toast("Master Owner Immutability confirmed (HTTP 403)!");
  }
});

document.getElementById("btnTestAdminCrossOrg")?.addEventListener("click", async () => {
  const orgs = (state.data && state.data.organizations) || [];
  const other = orgs.find((o) => o.tenant_id !== state.tenantId);
  const otherOrg = other ? other.tenant_id : (state.tenantId === "horizon-univ" ? "apex-coaching" : "horizon-univ");
  try {
    await api(`/api/v1/governance/org/${encodeURIComponent(otherOrg)}/workspace?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`);
  } catch (err) {
    showBox("govAdminGuardOutput", { cross_org_isolation_enforced: true, attempted_target: otherOrg, detail: err.message });
    toast(`Cross-org isolation blocked ${state.role} from ${otherOrg} (HTTP 403)!`);
  }
});

document.getElementById("btnTestMasterAdminDemoteOwner")?.addEventListener("click", async () => {
  try {
    await api(`/api/v1/governance/master-owner/guard?role=MASTER_ADMIN&action=demote`, { method: "POST" });
  } catch (err) {
    showBox("govMasterAdminOutput", { master_owner_immutability_enforced: true, detail: err.message });
    toast("Master Owner Immutability confirmed against Master Admin (HTTP 403)!");
  }
});

document.getElementById("govAddOrgMemberForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/members`, {
      method: "POST",
      body: JSON.stringify({
        tenant_id: state.tenantId,
        role: state.role,
        display_name: fd.get("display_name"),
        email: fd.get("email"),
        member_role: fd.get("member_role"),
        department: fd.get("department"),
      }),
    });
    showBox("govOrgOutput", { added_silently: res, master_owner_notified: false });
    toast(`Added ${res.display_name} privately (zero Master Owner notification).`);
    e.target.reset();
    loadGovernanceView();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("btnTestCrossOrg")?.addEventListener("click", async () => {
  const orgs = (state.data && state.data.organizations) || [];
  const other = orgs.find((o) => o.tenant_id !== state.tenantId);
  const otherOrg = other ? other.tenant_id : (state.tenantId === "horizon-univ" ? "apex-coaching" : "horizon-univ");
  try {
    await api(`/api/v1/governance/org/${encodeURIComponent(otherOrg)}/workspace?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`);
  } catch (err) {
    showBox("govOrgOutput", { cross_org_isolation_enforced: true, attempted_target: otherOrg, detail: err.message });
    toast(`Cross-org isolation confirmed: blocked access to ${otherOrg} (403)!`);
  }
});

// Special Role Badges & Master-Only Logo Customizer handlers
document.getElementById("govBadgeTargetSelect")?.addEventListener("change", (e) => {
  const b = state.roleBadges[e.target.value];
  const nameEl = document.getElementById("govBadgeEmblemName");
  if (b && nameEl) nameEl.value = b.emblem_name || "";
});

document.getElementById("btnSaveBadgeLogo")?.addEventListener("click", async () => {
  const targetRole = document.getElementById("govBadgeTargetSelect")?.value;
  const emblemName = document.getElementById("govBadgeEmblemName")?.value?.trim() || null;
  const urlInput = document.getElementById("govBadgeUrlInput")?.value?.trim() || "";
  const fileInput = document.getElementById("govBadgeFileInput");
  const file = fileInput && fileInput.files && fileInput.files[0];

  const submitLogo = async (logoUrl) => {
    try {
      const updated = await api(`/api/v1/governance/badges/${encodeURIComponent(targetRole)}`, {
        method: "PATCH",
        body: JSON.stringify({ role: state.role, logo_url: logoUrl, emblem_name: emblemName }),
      });
      state.roleBadges[targetRole] = updated;
      renderTopbarRoleBadge();
      renderBadgeGalleryAndControls();
      showBox("govBadgeOutput", { updated_badge: updated });
      toast(`Updated ${updated.label} badge logo (${updated.emblem_name})!`);
      if (fileInput) fileInput.value = "";
      await loadGovernanceView();
      await loadOrgDirectory();
    } catch (err) {
      showBox("govBadgeOutput", { error: err.message });
      toast(err.message, true);
    }
  };

  if (file) {
    if (file.size > 240 * 1024) {
      toast("Please choose a logo image under 240 KB (PNG, SVG, or WebP).", true);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => submitLogo(String(reader.result || ""));
    reader.readAsDataURL(file);
  } else if (urlInput) {
    await submitLogo(urlInput);
  } else {
    toast("Upload an image file or paste a logo URL first.", true);
  }
});

document.getElementById("btnResetBadgeLogo")?.addEventListener("click", async () => {
  const targetRole = document.getElementById("govBadgeTargetSelect")?.value;
  try {
    const reset = await api(`/api/v1/governance/badges/${encodeURIComponent(targetRole)}/reset?role=${encodeURIComponent(state.role)}`, {
      method: "POST",
    });
    state.roleBadges[targetRole] = reset;
    renderTopbarRoleBadge();
    renderBadgeGalleryAndControls();
    showBox("govBadgeOutput", { restored_default_badge: reset });
    toast(`Restored default ${reset.emblem_name} badge for ${reset.label}.`);
    await loadGovernanceView();
  } catch (err) {
    showBox("govBadgeOutput", { error: err.message });
    toast(err.message, true);
  }
});

document.getElementById("btnTestLockedBadgeEdit")?.addEventListener("click", async () => {
  try {
    await api(`/api/v1/governance/badges/MASTER_ADMIN`, {
      method: "PATCH",
      body: JSON.stringify({ role: state.role, logo_url: "/static/badges/shadow-wolf.svg" }),
    });
  } catch (err) {
    showBox("govBadgeOutput", { master_only_logo_policy_enforced: true, detail: err.message });
    toast("Badge Logo Policy enforced: non-Master role blocked (403)!");
  }
});

// Dedicated Personal Admin Control handlers (Master Owner & Chosen Master Admin)
document.getElementById("btnOpenPersonalControl")?.addEventListener("click", async () => {
  switchActiveTab("tab-governance");
  await loadGovernanceView();
  const sec = document.getElementById("govPersonalControlSection");
  if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
});

window.toggleMasterAdminStatus = async (masterAdminId, newStatus) => {
  try {
    const res = await api(`/api/v1/governance/master-admins/${encodeURIComponent(masterAdminId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ role: state.role, status: newStatus }),
    });
    showBox("personalMasterAdminOutput", { updated_master_admin: res });
    toast(`Updated Master Admin ${res.display_name} to ${newStatus}.`);
    loadGovernanceView();
  } catch (err) {
    showBox("personalMasterAdminOutput", { error: err.message });
    toast(err.message, true);
  }
};

window.removeMasterAdminById = async (masterAdminId) => {
  try {
    const res = await api(`/api/v1/governance/master-admins/${encodeURIComponent(masterAdminId)}?role=${encodeURIComponent(state.role)}`, {
      method: "DELETE",
    });
    showBox("personalMasterAdminOutput", res);
    toast(`Removed Master Admin ${res.display_name}.`);
    loadGovernanceView();
  } catch (err) {
    showBox("personalMasterAdminOutput", { error: err.message });
    toast(err.message, true);
  }
};

document.getElementById("personalAddMasterAdminForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const res = await api("/api/v1/governance/master-admins", {
      method: "POST",
      body: JSON.stringify({
        role: state.role,
        display_name: fd.get("display_name"),
        email: fd.get("email") || "",
        title: fd.get("title") || "Chosen Master Admin — Service Provider Team",
      }),
    });
    showBox("personalMasterAdminOutput", { chosen_master_admin: res });
    toast(`Chose ${res.display_name} as Master Admin!`);
    e.target.reset();
    loadGovernanceView();
  } catch (err) {
    showBox("personalMasterAdminOutput", { error: err.message });
    toast(err.message, true);
  }
});

document.getElementById("personalAddLowerAdminForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const res = await api("/api/v1/governance/platform-admins", {
      method: "POST",
      body: JSON.stringify({
        role: state.role,
        display_name: fd.get("display_name"),
        admin_type: fd.get("admin_type"),
        org_id: fd.get("org_id"),
        deployment_scope: fd.get("deployment_scope"),
      }),
    });
    showBox("personalLowerAdminOutput", { appointed_admin: res });
    toast(`Appointed ${res.display_name} (${res.admin_type}) below you.`);
    e.target.reset();
    loadGovernanceView();
  } catch (err) {
    showBox("personalLowerAdminOutput", { error: err.message });
    toast(err.message, true);
  }
});

document.getElementById("btnPersonalTestDemoteOwner")?.addEventListener("click", async () => {
  try {
    await api(`/api/v1/governance/master-owner/guard?role=${encodeURIComponent(state.role)}&action=demote`, { method: "POST" });
  } catch (err) {
    showBox("personalMasterAdminOutput", { hierarchy_guard_enforced: true, detail: err.message });
    toast("Blocked (403): Master Admin cannot touch Master Owner!");
  }
});

document.getElementById("btnPersonalTestAddMaster")?.addEventListener("click", async () => {
  try {
    await api("/api/v1/governance/master-admins", {
      method: "POST",
      body: JSON.stringify({ role: state.role, display_name: "Unauthorized Peer" }),
    });
  } catch (err) {
    showBox("personalMasterAdminOutput", { hierarchy_guard_enforced: true, detail: err.message });
    toast("Blocked (403): Only Master Owner can choose Master Admins!");
  }
});

document.getElementById("btnPersonalTestRemovePeer")?.addEventListener("click", async () => {
  try {
    await api(`/api/v1/governance/master-admins/madm-01?role=${encodeURIComponent(state.role)}`, { method: "DELETE" });
  } catch (err) {
    showBox("personalMasterAdminOutput", { hierarchy_guard_enforced: true, detail: err.message });
    toast("Blocked (403): Only Master Owner can remove Master Admins!");
  }
});

// ------------------------------------------------------------------
// Section 6 & 7: Custom Roles, Tri-State Inheritance & 8-Level Conflict Resolution UI
// ------------------------------------------------------------------
const crState = {
  dashboard: null,
  draftPerms: {},
  previewRoleId: null,
  evalFilter: "ALL",
};

function buildEmptyDraftPerms(catalog, defaultState = "INHERIT") {
  const out = {};
  (catalog || []).forEach((p) => { out[p.key] = defaultState; });
  return out;
}

function resolveDraftParentInherited(permKey) {
  if (!crState.dashboard) return null;
  const parentId = document.getElementById("crParentRoleSelect")?.value || "";
  if (!parentId) return null;
  const rolesById = new Map((crState.dashboard.roles || []).map((r) => [r.role_id, r]));
  let curId = parentId;
  const visited = new Set();
  while (curId && !visited.has(curId)) {
    visited.add(curId);
    const parent = rolesById.get(curId);
    if (!parent || parent.status !== "ACTIVE") break;
    const eff = (parent.permissions || {})[permKey];
    if (eff === "ALLOW" || eff === "DENY") {
      return { effect: eff, fromName: parent.name };
    }
    curId = parent.parent_role_id || "";
  }
  return null;
}

function populateCrParentRoleSelect(excludeRoleId = "", selectedParentId = "") {
  const sel = document.getElementById("crParentRoleSelect");
  if (!sel || !crState.dashboard) return;
  const roles = (crState.dashboard.roles || []).filter((r) => r.role_id !== excludeRoleId);
  sel.innerHTML = `<option value="">None (Standalone Root Role)</option>` + roles.map(
    (r) => `<option value="${escapeSvg(r.role_id)}">${escapeSvg(r.name)}${r.status !== "ACTIVE" ? " (Inactive)" : ""}</option>`
  ).join("");
  sel.value = selectedParentId || "";
}

function renderCrPermissionCategories() {
  const box = document.getElementById("crPermissionCategories");
  if (!box || !crState.dashboard) return;
  const catalog = crState.dashboard.permission_catalog || [];
  const orgRestricted = new Set(crState.dashboard.org_security_restrictions || []);
  const grouped = new Map();
  catalog.forEach((p) => {
    if (!grouped.has(p.category)) grouped.set(p.category, []);
    grouped.get(p.category).push(p);
  });

  box.innerHTML = Array.from(grouped.entries()).map(([cat, items]) => {
    const allowCnt = items.filter((i) => crState.draftPerms[i.key] === "ALLOW").length;
    const denyCnt = items.filter((i) => crState.draftPerms[i.key] === "DENY").length;
    return `
    <div class="cr-cat-card">
      <div class="cr-cat-head">
        <span>${escapeSvg(cat)}</span>
        <span class="muted" style="font-size:0.7rem">${allowCnt} Allow • ${denyCnt} Deny • ${items.length - allowCnt - denyCnt} Inherit</span>
      </div>
      ${items.map((p) => {
        const raw = crState.draftPerms[p.key];
        const val = (raw === "ALLOW" || raw === "DENY" || raw === "INHERIT") ? raw : "INHERIT";
        const inh = val === "INHERIT" ? resolveDraftParentInherited(p.key) : null;
        const inhBadge = inh
          ? `<span class="cr-inh-pill">Inherits ${escapeSvg(inh.effect)} ← ${escapeSvg(inh.fromName)}</span>`
          : (val === "INHERIT" ? `<span class="muted" style="font-size:0.66rem;margin-left:5px">(Default DENY)</span>` : "");
        const orgWarn = orgRestricted.has(p.key)
          ? `<span class="cr-conflict-pill">Org Restricted (P2)</span>`
          : "";
        return `
          <div class="cr-perm-row">
            <div style="min-width:0">
              <div style="font-size:0.78rem;font-weight:600">${escapeSvg(p.label)}${inhBadge}${orgWarn}</div>
              <div class="muted" style="font-size:0.7rem">${escapeSvg(p.description)}</div>
            </div>
            <div class="cr-toggle-group">
              <button type="button" class="cr-toggle-btn ${val === "ALLOW" ? "active-allow" : ""}" onclick="setCrDraftPerm(${jsArg(p.key)}, 'ALLOW')">ALLOW</button>
              <button type="button" class="cr-toggle-btn ${val === "DENY" ? "active-deny" : ""}" onclick="setCrDraftPerm(${jsArg(p.key)}, 'DENY')">DENY</button>
              <button type="button" class="cr-toggle-btn ${val === "INHERIT" ? "active-inherit" : ""}" onclick="setCrDraftPerm(${jsArg(p.key)}, 'INHERIT')">INHERIT</button>
            </div>
          </div>
        `;
      }).join("")}
    </div>
  `;
  }).join("");
}

window.setCrDraftPerm = (permKey, effect) => {
  crState.draftPerms[permKey] = effect;
  renderCrPermissionCategories();
};

function renderCrOrgRestrictions() {
  const grid = document.getElementById("crOrgRestrictionsGrid");
  const badge = document.getElementById("crOrgRestrictBadge");
  if (!grid || !crState.dashboard) return;
  const restricted = new Set(crState.dashboard.org_security_restrictions || []);
  if (badge) {
    badge.textContent = `${restricted.size} Restricted Org-Wide`;
    badge.className = restricted.size ? "badge MAINTENANCE_ACTIVE" : "badge AVAILABLE";
  }
  grid.innerHTML = (crState.dashboard.permission_catalog || []).map((p) => `
    <label class="gov-perm-item" style="padding:5px 8px;font-size:0.73rem">
      <input type="checkbox" name="cr_org_restrict" value="${escapeSvg(p.key)}" ${restricted.has(p.key) ? "checked" : ""} />
      <span><strong>${escapeSvg(p.label)}</strong></span>
    </label>
  `).join("");
}

function resetCrEditorForm() {
  const editIdEl = document.getElementById("crEditRoleId");
  const heading = document.getElementById("crEditorHeading");
  const saveBtn = document.getElementById("btnCrSaveRole");
  if (editIdEl) editIdEl.value = "";
  if (heading) heading.textContent = "1. Create Custom Role (Tri-State & Inheritance)";
  if (saveBtn) saveBtn.textContent = "Create Custom Role";
  const nameEl = document.getElementById("crRoleName");
  const scopeEl = document.getElementById("crRoleScope");
  const descEl = document.getElementById("crRoleDesc");
  if (nameEl) nameEl.value = "";
  if (scopeEl) scopeEl.value = "Assigned Scope Only";
  if (descEl) descEl.value = "";
  if (crState.dashboard) {
    populateCrParentRoleSelect("", "");
    crState.draftPerms = buildEmptyDraftPerms(crState.dashboard.permission_catalog, "INHERIT");
    renderCrPermissionCategories();
  }
}

window.editCustomRole = (roleId) => {
  if (!crState.dashboard) return;
  const role = (crState.dashboard.roles || []).find((r) => r.role_id === roleId);
  if (!role) return;
  document.getElementById("crEditRoleId").value = role.role_id;
  document.getElementById("crEditorHeading").textContent = `Edit Custom Role — ${role.name}`;
  document.getElementById("btnCrSaveRole").textContent = "Save Role Changes (Immediate Effect)";
  document.getElementById("crRoleName").value = role.name || "";
  document.getElementById("crRoleScope").value = role.scope_label || "Assigned Scope Only";
  document.getElementById("crRoleDesc").value = role.description || "";
  populateCrParentRoleSelect(role.role_id, role.parent_role_id || "");
  crState.draftPerms = {
    ...buildEmptyDraftPerms(crState.dashboard.permission_catalog, "INHERIT"),
    ...(role.permissions || {}),
  };
  renderCrPermissionCategories();
  toast(`Loaded '${role.name}' into Role Editor.`);
};

window.duplicateCustomRole = async (roleId) => {
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles/${encodeURIComponent(roleId)}/duplicate`, {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role }),
    });
    toast(`Duplicated role as '${res.name}'.`);
    await loadOrgCustomRolesDashboard();
  } catch (err) { toast(err.message, true); }
};

window.toggleCustomRoleStatus = async (roleId, newStatus) => {
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles/${encodeURIComponent(roleId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, status: newStatus }),
    });
    toast(`Set '${res.name}' to ${newStatus} (immediate effect).`);
    await loadOrgCustomRolesDashboard();
  } catch (err) { toast(err.message, true); }
};

window.deleteCustomRole = async (roleId) => {
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles/${encodeURIComponent(roleId)}?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`, {
      method: "DELETE",
    });
    if (document.getElementById("crEditRoleId")?.value === roleId) resetCrEditorForm();
    if (crState.previewRoleId === roleId) crState.previewRoleId = null;
    toast(`Deleted role '${res.name}' (revoked from ${res.revoked_from_members} member(s)).`);
    await loadOrgCustomRolesDashboard();
  } catch (err) { toast(err.message, true); }
};

window.previewCustomRole = async (roleId) => {
  crState.previewRoleId = roleId;
  const box = document.getElementById("crPreviewBox");
  const badge = document.getElementById("crPreviewBadge");
  if (!box) return;
  try {
    const p = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles/${encodeURIComponent(roleId)}/preview?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`);
    if (badge) {
      badge.textContent = `${p.name} • ${p.status}`;
      badge.className = p.status === "ACTIVE" ? "badge AVAILABLE" : "badge MAINTENANCE_ACTIVE";
    }
    const parentHtml = p.parent_role_name
      ? `<span class="cr-inh-pill">Inherits from: ${escapeSvg(p.parent_role_name)}</span>`
      : `<span class="muted" style="font-size:0.72rem;margin-left:6px">Standalone Root Role</span>`;
    box.innerHTML = `
      <div style="font-weight:700">${escapeSvg(p.name)} <span class="muted" style="font-weight:400">(${escapeSvg(p.scope_label)})</span> ${parentHtml}</div>
      <div class="muted" style="font-size:0.76rem;margin-top:2px">${escapeSvg(p.description)}</div>
      <div style="margin-top:6px;font-size:0.76rem"><strong>Visible Modules:</strong> ${p.visible_modules.length ? p.visible_modules.map((m) => `<span class="badge OCCUPIED" style="margin-right:4px">${escapeSvg(m)}</span>`).join("") : "<span class='muted'>None (Default Deny)</span>"}</div>
      <div class="cr-preview-cols">
        <div class="cr-preview-col" style="border-color:rgba(16,185,129,0.4)">
          <strong style="color:#6ee7b7">Effective Allow (${escapeSvg(p.allowed_count)} • ${p.inherited_count || 0} Inherited)</strong>
          <ul>${(p.allowed_permissions || []).map((x) => `<li>${escapeSvg(x.label)}${x.is_inherited ? ` <span class="cr-inh-pill">← ${escapeSvg(x.source)}</span>` : ""}</li>`).join("") || "<li class='muted'>None</li>"}</ul>
        </div>
        <div class="cr-preview-col" style="border-color:rgba(239,68,68,0.4)">
          <strong style="color:#fca5a5">Explicit Deny (${p.explicit_deny_count || 0}) &amp; Default Blocked (${escapeSvg(p.denied_count)})</strong>
          <ul>${(p.explicit_deny_permissions || []).map((x) => `<li><strong style="color:#fca5a5">[EXPLICIT DENY]</strong> ${escapeSvg(x.label)}</li>`).join("")}${(p.denied_permissions || []).filter((x) => !(p.explicit_deny_permissions || []).some((e) => e.key === x.key)).slice(0, 6).map((x) => `<li class="muted">${escapeSvg(x.label)} (${escapeSvg(x.winning_rule || "DEFAULT_DENY")})</li>`).join("") || ""}</ul>
        </div>
      </div>
      <div class="muted" style="font-size:0.71rem;margin-top:6px"><strong>Hard Guards:</strong> ${(p.hard_security_guarantees || []).map((g) => escapeSvg(g)).join(" • ")}</div>
    `;
  } catch (err) {
    box.textContent = err.message;
  }
};

function renderCrMemberEvaluationMatrix(member) {
  const sumBox = document.getElementById("crEvalSummaryBadges");
  const tbody = document.getElementById("crEvalTableBody");
  if (!tbody) return;
  const eff = (member && member.effective) || {};
  const rows = eff.evaluation || [];
  const summary = eff.summary || {};

  if (sumBox) {
    sumBox.innerHTML = `
      <span class="badge AVAILABLE">${summary.allowed_count || 0} Allow</span>
      <span class="badge OCCUPIED">${summary.inherited_allow_count || 0} Inherited</span>
      <span class="badge MAINTENANCE_ACTIVE">${summary.explicit_deny_count || 0} Explicit Deny</span>
      <span class="badge WARNING">${summary.conflict_count || 0} Conflict(s)</span>
    `;
  }

  const filtered = rows.filter((r) => {
    if (crState.evalFilter === "ALLOW") return r.decision === "ALLOW";
    if (crState.evalFilter === "DENY") return r.decision === "DENY";
    if (crState.evalFilter === "INHERITED") return Boolean(r.is_inherited);
    if (crState.evalFilter === "CONFLICT") return Boolean(r.has_conflict);
    return true;
  });

  tbody.innerHTML = filtered.map((r) => `
    <tr class="${r.has_conflict ? "is-conflict" : ""}">
      <td>
        <strong>${escapeSvg(r.label)}</strong>
        ${r.is_inherited ? `<span class="cr-inh-pill">Inherited</span>` : ""}
        ${r.has_conflict ? `<span class="cr-conflict-pill">Conflict Resolved</span>` : ""}
        <div class="muted" style="font-size:0.66rem">${escapeSvg(r.category)} • <code>${escapeSvg(r.key)}</code></div>
      </td>
      <td><span class="badge ${r.decision === "ALLOW" ? "AVAILABLE" : "MAINTENANCE_ACTIVE"}">${escapeSvg(r.decision)}</span></td>
      <td>
        <strong>P${escapeSvg(r.priority_level)}</strong>
        <div class="muted" style="font-size:0.66rem">${escapeSvg(r.winning_rule)}</div>
      </td>
      <td>
        <div><strong>${escapeSvg(r.source)}</strong></div>
        <div class="muted" style="font-size:0.67rem">${escapeSvg(r.reason)}</div>
        ${r.conflict_detail ? `<div style="color:#fcd34d;font-size:0.66rem;margin-top:2px">${escapeSvg(r.conflict_detail)}</div>` : ""}
      </td>
    </tr>
  `).join("") || `<tr><td colspan="4" class="muted" style="text-align:center;padding:12px">No permissions match this filter.</td></tr>`;
}

function renderCrMemberAssignmentPanel() {
  const d = crState.dashboard;
  if (!d) return;
  const memSel = document.getElementById("crAssignMemberSelect");
  const roleBox = document.getElementById("crAssignRoleCheckboxes");
  const indivKeySel = document.getElementById("crIndivPermKey");
  const enfPermSel = document.getElementById("crEnforcePermSelect");
  const effBox = document.getElementById("crMemberEffectiveBox");
  if (!memSel || !roleBox || !effBox) return;

  const prevMemId = memSel.value;
  memSel.innerHTML = (d.members || []).map(
    (m) => `<option value="${escapeSvg(m.member_id)}">${escapeSvg(m.display_name)} (${escapeSvg(m.department)})</option>`
  ).join("");
  if (prevMemId && (d.members || []).some((m) => m.member_id === prevMemId)) memSel.value = prevMemId;

  const catalogOpts = (d.permission_catalog || []).map(
    (p) => `<option value="${escapeSvg(p.key)}">${escapeSvg(p.category)} — ${escapeSvg(p.label)}</option>`
  ).join("");
  if (indivKeySel && !indivKeySel.options.length) indivKeySel.innerHTML = catalogOpts;
  if (enfPermSel && !enfPermSel.options.length) enfPermSel.innerHTML = catalogOpts;

  const member = (d.members || []).find((m) => m.member_id === memSel.value) || (d.members || [])[0];
  if (!member) {
    roleBox.innerHTML = `<span class="muted">No members in this organisation yet.</span>`;
    effBox.innerHTML = `<span class="muted">Add a member above to assign custom roles.</span>`;
    renderCrMemberEvaluationMatrix(null);
    return;
  }

  const assignedSet = new Set(member.custom_role_ids || []);
  const inputType = d.allow_multiple_custom_roles ? "checkbox" : "radio";
  roleBox.innerHTML = (d.roles || []).map((r) => `
    <label class="cr-assign-pill">
      <input type="${inputType}" name="cr_assign_role" value="${escapeSvg(r.role_id)}" ${assignedSet.has(r.role_id) ? "checked" : ""} />
      <span>${escapeSvg(r.name)}${r.parent_role_name ? ` (↳ ${escapeSvg(r.parent_role_name)})` : ""}${r.status !== "ACTIVE" ? " (Inactive)" : ""}</span>
    </label>
  `).join("") || `<span class="muted">Create a custom role on the left first.</span>`;

  const eff = member.effective || { allowed_keys: [], visible_modules: [], assigned_role_names: [] };
  const overrides = member.individual_permissions || {};
  const overrideText = Object.entries(overrides).map(([k, v]) => `${k}=${v}`).join(", ");
  effBox.innerHTML = `
    <div style="font-weight:700;font-size:0.82rem">Effective Access for ${escapeSvg(member.display_name)}</div>
    <div class="muted" style="font-size:0.75rem;margin-top:3px">Assigned Custom Roles: <strong>${eff.assigned_role_names.length ? escapeSvg(eff.assigned_role_names.join(", ")) : "None"}</strong>${overrideText ? ` • Individual Overrides: <code>${escapeSvg(overrideText)}</code>` : ""}</div>
    <div style="margin-top:6px;font-size:0.75rem"><strong>Visible Modules (${eff.visible_modules.length}):</strong> ${eff.visible_modules.length ? eff.visible_modules.map((mod) => `<span class="badge AVAILABLE" style="margin-right:4px">${escapeSvg(mod)}</span>`).join("") : "<span class='muted'>No custom-role modules granted</span>"}</div>
    <div class="muted" style="font-size:0.73rem;margin-top:4px">Effective Permissions (${eff.allowed_keys.length}): <code>${eff.allowed_keys.length ? escapeSvg(eff.allowed_keys.join(", ")) : "None (Default Deny)"}</code></div>
  `;
  renderCrMemberEvaluationMatrix(member);
}

window.loadGovernanceView = loadGovernanceView;
window.loadOrgCustomRolesDashboard = loadOrgCustomRolesDashboard;

async function loadOrgCustomRolesDashboard() {
  const sec = document.getElementById("govCustomRolesSection");
  if (!sec) return;
  try {
    const data = await api(
      `/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles?tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`
    );
    crState.dashboard = data;
    sec.classList.remove("hidden");
    const multiToggle = document.getElementById("crMultiRoleToggle");
    if (multiToggle) multiToggle.checked = Boolean(data.allow_multiple_custom_roles);

    const editId = document.getElementById("crEditRoleId")?.value || "";
    const curParentVal = document.getElementById("crParentRoleSelect")?.value || "";
    populateCrParentRoleSelect(editId, curParentVal);

    if (!Object.keys(crState.draftPerms).length) {
      crState.draftPerms = buildEmptyDraftPerms(data.permission_catalog, "INHERIT");
    }
    renderCrPermissionCategories();
    renderCrOrgRestrictions();

    const countBadge = document.getElementById("crRoleCountBadge");
    if (countBadge) countBadge.textContent = `${(data.roles || []).length} Role(s)`;

    const roleList = document.getElementById("crRoleList");
    if (roleList) {
      roleList.innerHTML = (data.roles || []).map((r) => `
        <div class="item-row" style="align-items:flex-start">
          <div style="min-width:0">
            <strong>${escapeSvg(r.name)}</strong>
            <span class="badge ${r.status === "ACTIVE" ? "AVAILABLE" : "MAINTENANCE_ACTIVE"}" style="margin-left:6px">${escapeSvg(r.status)}</span>
            ${r.parent_role_name ? `<span class="cr-inh-pill">Child of ${escapeSvg(r.parent_role_name)}</span>` : ""}
            <div class="muted" style="font-size:0.73rem;margin-top:2px">Scope: ${escapeSvg(r.scope_label)} • <strong>${escapeSvg(r.allowed_count)}</strong> Allow (${r.inherited_count || 0} Inherited) / ${r.explicit_deny_count || 0} Explicit Deny • ${escapeSvg(r.assigned_member_count)} member(s)</div>
            <div class="muted" style="font-size:0.72rem;margin-top:2px">${escapeSvg(r.description)}</div>
          </div>
          <div style="display:flex;flex-wrap:wrap;gap:4px;justify-content:flex-end;max-width:210px">
            <button type="button" class="btn" style="padding:3px 7px;font-size:0.7rem" onclick="previewCustomRole(${jsArg(r.role_id)})">Preview</button>
            <button type="button" class="btn" style="padding:3px 7px;font-size:0.7rem" onclick="editCustomRole(${jsArg(r.role_id)})">Edit</button>
            <button type="button" class="btn" style="padding:3px 7px;font-size:0.7rem" onclick="duplicateCustomRole(${jsArg(r.role_id)})">Duplicate</button>
            <button type="button" class="btn ${r.status === "ACTIVE" ? "" : "secondary"}" style="padding:3px 7px;font-size:0.7rem" onclick="toggleCustomRoleStatus(${jsArg(r.role_id)}, '${r.status === "ACTIVE" ? "INACTIVE" : "ACTIVE"}')">${r.status === "ACTIVE" ? "Deactivate" : "Activate"}</button>
            <button type="button" class="btn danger" style="padding:3px 7px;font-size:0.7rem" onclick="deleteCustomRole(${jsArg(r.role_id)})">Delete</button>
          </div>
        </div>
      `).join("") || `<div class="muted">No custom roles created yet.</div>`;
    }

    renderCrMemberAssignmentPanel();

    const histList = document.getElementById("crHistoryList");
    if (histList) {
      histList.innerHTML = (data.permission_change_history || []).map((h) => {
        const gCnt = (h.permissions_granted || []).length;
        const dCnt = (h.permissions_denied || []).length;
        const meta = h.authorized_by
          ? `<div class="muted" style="font-size:0.7rem;margin-top:2px">Authorized by: <strong>${escapeSvg(h.authorized_by)}</strong>${h.target_name ? ` • Target: ${escapeSvg(h.target_name)}` : ""} • +${gCnt} granted / -${dCnt} denied • ${escapeSvg((h.timestamp || "").replace("T", " ").slice(0, 19))}</div>`
          : "";
        return `
          <div class="item-row" style="flex-direction:column;align-items:flex-start;gap:2px">
            <span><strong>${escapeSvg(h.action)}</strong> — ${escapeSvg(h.summary)}</span>
            ${meta}
          </div>
        `;
      }).join("") || `<div class="muted">No permission changes recorded yet.</div>`;
    }

    if (crState.previewRoleId && (data.roles || []).some((r) => r.role_id === crState.previewRoleId)) {
      await previewCustomRole(crState.previewRoleId);
    } else if (data.roles && data.roles.length) {
      await previewCustomRole(data.roles[0].role_id);
    }
  } catch (_err) {
    sec.classList.add("hidden");
  }
}

document.getElementById("btnCrNewRole")?.addEventListener("click", resetCrEditorForm);
document.getElementById("crParentRoleSelect")?.addEventListener("change", renderCrPermissionCategories);
document.getElementById("btnCrInheritAll")?.addEventListener("click", () => {
  if (!crState.dashboard) return;
  crState.draftPerms = buildEmptyDraftPerms(crState.dashboard.permission_catalog, "INHERIT");
  renderCrPermissionCategories();
});
document.getElementById("btnCrDenyAll")?.addEventListener("click", () => {
  if (!crState.dashboard) return;
  crState.draftPerms = buildEmptyDraftPerms(crState.dashboard.permission_catalog, "DENY");
  renderCrPermissionCategories();
});
document.getElementById("btnCrAllowPresetCR")?.addEventListener("click", () => {
  if (!crState.dashboard) return;
  crState.draftPerms = {
    ...buildEmptyDraftPerms(crState.dashboard.permission_catalog, "INHERIT"),
    view_specific_info: "ALLOW",
    manage_attendance: "ALLOW",
    communicate_selected_members: "ALLOW",
    manage_assigned_tasks: "ALLOW",
    delete_info: "DENY",
  };
  if (!document.getElementById("crEditRoleId")?.value) {
    document.getElementById("crRoleName").value = "Assistant Class Representative (ACR)";
    document.getElementById("crRoleScope").value = "Assigned Class Only (CS-2026 Section B)";
    document.getElementById("crRoleDesc").value = "Assists CR with class info, attendance updates, classmate messages, and assigned class tasks only.";
  }
  renderCrPermissionCategories();
});

document.getElementById("crRoleForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const editId = document.getElementById("crEditRoleId")?.value?.trim();
  const name = document.getElementById("crRoleName")?.value?.trim();
  const parent_role_id = document.getElementById("crParentRoleSelect")?.value?.trim() || null;
  const scope_label = document.getElementById("crRoleScope")?.value?.trim() || "Assigned Scope Only";
  const description = document.getElementById("crRoleDesc")?.value?.trim() || "";
  try {
    if (editId) {
      const updated = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles/${encodeURIComponent(editId)}`, {
        method: "PATCH",
        body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, name, description, scope_label, parent_role_id, permissions: crState.draftPerms }),
      });
      showBox("crEditorOutput", { updated_role: updated });
      toast(`Updated custom role '${updated.name}' (took effect immediately).`);
      crState.previewRoleId = updated.role_id;
    } else {
      const created = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles`, {
        method: "POST",
        body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, name, description, scope_label, parent_role_id, permissions: crState.draftPerms }),
      });
      showBox("crEditorOutput", { created_role: created });
      toast(`Created custom role '${created.name}'!`);
      crState.previewRoleId = created.role_id;
      resetCrEditorForm();
    }
    await loadOrgCustomRolesDashboard();
  } catch (err) {
    showBox("crEditorOutput", { error: err.message });
    toast(err.message, true);
  }
});

document.getElementById("btnSaveOrgRestrictions")?.addEventListener("click", async () => {
  const restricted = Array.from(document.querySelectorAll('#crOrgRestrictionsGrid input[name="cr_org_restrict"]:checked')).map((el) => el.value);
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/security-restrictions`, {
      method: "PATCH",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, restricted_permissions: restricted }),
    });
    toast(`Updated Priority 2 Org Security Restrictions (${res.org_security_restrictions.length} blocked org-wide).`);
    await loadOrgCustomRolesDashboard();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("crMultiRoleToggle")?.addEventListener("change", async (e) => {
  try {
    await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/custom-roles-policy`, {
      method: "PATCH",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, allow_multiple_custom_roles: e.target.checked }),
    });
    toast(`Multi-role per member policy ${e.target.checked ? "ENABLED" : "RESTRICTED to 1 role"}.`);
    await loadOrgCustomRolesDashboard();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("crAssignMemberSelect")?.addEventListener("change", renderCrMemberAssignmentPanel);

document.getElementById("crEvalFilterBar")?.querySelectorAll("[data-eval-filter]").forEach((btn) => {
  btn.addEventListener("click", () => {
    crState.evalFilter = btn.dataset.evalFilter || "ALL";
    document.getElementById("crEvalFilterBar").querySelectorAll("[data-eval-filter]").forEach((b) => {
      b.classList.toggle("active", b.dataset.evalFilter === crState.evalFilter);
    });
    const memId = document.getElementById("crAssignMemberSelect")?.value;
    const member = (crState.dashboard?.members || []).find((m) => m.member_id === memId);
    renderCrMemberEvaluationMatrix(member || null);
  });
});

document.getElementById("btnCrSaveAssignment")?.addEventListener("click", async () => {
  const memberId = document.getElementById("crAssignMemberSelect")?.value;
  if (!memberId || !crState.dashboard) return;
  const selectedRoles = Array.from(document.querySelectorAll('#crAssignRoleCheckboxes input[name="cr_assign_role"]:checked')).map((el) => el.value);
  const member = (crState.dashboard.members || []).find((m) => m.member_id === memberId);
  const indivPerms = { ...(member && member.individual_permissions ? member.individual_permissions : {}) };
  const overrideKey = document.getElementById("crIndivPermKey")?.value;
  const overrideEff = document.getElementById("crIndivPermEffect")?.value;
  if (overrideKey) {
    if (overrideEff === "ALLOW" || overrideEff === "DENY") {
      indivPerms[overrideKey] = overrideEff;
    } else {
      delete indivPerms[overrideKey];
    }
  }
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/members/${encodeURIComponent(memberId)}/custom-roles`, {
      method: "PUT",
      body: JSON.stringify({
        tenant_id: state.tenantId,
        role: state.role,
        custom_role_ids: selectedRoles,
        individual_permissions: indivPerms,
      }),
    });
    toast(`Updated roles for ${res.display_name} (${res.effective.allowed_keys.length} effective permissions; immediate effect).`);
    await loadOrgCustomRolesDashboard();
  } catch (err) { toast(err.message, true); }
});

document.getElementById("btnTestBackendEnforce")?.addEventListener("click", async () => {
  const memberId = document.getElementById("crAssignMemberSelect")?.value;
  const permKey = document.getElementById("crEnforcePermSelect")?.value;
  if (!memberId || !permKey) return;
  try {
    const res = await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/enforce-permission`, {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, member_id: memberId, permission_key: permKey }),
    });
    showBox("crEnforceOutput", res);
    toast(`Backend Enforcement PASSED (200 OK): ${permKey} authorized via P${res.priority_level}.`);
  } catch (err) {
    showBox("crEnforceOutput", { backend_enforcement_blocked: true, member_id: memberId, permission_key: permKey, detail: err.message });
    toast(`Backend Enforcement BLOCKED (403): ${permKey}`, true);
  }
});

document.getElementById("btnTestBackendPlatformBlock")?.addEventListener("click", async () => {
  const memberId = document.getElementById("crAssignMemberSelect")?.value;
  if (!memberId) return;
  try {
    await api(`/api/v1/governance/org/${encodeURIComponent(state.tenantId)}/enforce-permission`, {
      method: "POST",
      body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, member_id: memberId, permission_key: "modify_master_owner" }),
    });
  } catch (err) {
    showBox("crEnforceOutput", { priority_1_platform_block_enforced: true, attempted_permission: "modify_master_owner", detail: err.message });
    toast("Priority 1 Platform Security Block enforced (HTTP 403)!");
  }
});

loadAuthSession().then(async () => {
  await loadRoleBadges();
  updatePersonalControlTopbarBtn();
  refreshState();
  loadGovernanceView();
});
