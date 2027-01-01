/*
 * The start of the page: who is signed in, which institution, what the server says about it, and the menu.
 * Nothing about an institution is asked for before the page knows who is signed in.
 */
const state = {
  tenantId: "", // unknown until somebody is signed in
  role: "STANDARD_USER",
  section: "tab-command",
  selectedSpaceId: null,
  data: null, // the last answer of /api/v1/state
  access: null, // for the platform's own team: whether this institution is open to them
  hiddenTabs: [], // sections this type of institution does not use
  authUser: null,
  requireAuth: true,
  roleSwitch: { eligible: false, enabled: false },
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

/** Section id -> what draws it. Runs when the section is opened, and again after every change. */
const sections = {};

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

/** What went wrong, as one plain sentence. */
function errorText(status, body) {
  const detail = body && body.detail;
  if (Array.isArray(detail)) {
    const fields = detail.map((d) => String((d.loc || []).slice(-1)[0] || "").replace(/_/g, " ")).filter(Boolean);
    return fields.length ? `Please check: ${fields.join(", ")}.` : "Something in this form is missing or not right.";
  }
  const text = typeof detail === "string" ? detail.replace(/^\d{3} [A-Za-z ]+: /, "").trim() : "";
  if (status === 403 && (!text || /'[A-Z]+(_[A-Z]+)*'|Violation|Firewall|RBAC/.test(text))) return "You don't have permission to do this. Ask your institution's admin.";
  if (text && !/^Not Found$|^Method Not Allowed$/.test(text)) return text;
  if (status === 401) return "Please sign in again.";
  if (status === 404) return "This could not be found. It may have been removed.";
  return status >= 500 ? "Something went wrong on our side. Please try again." : "That did not work. Please try again.";
}

/** Not every address says which branch it is about. Without this, something meant for London would be done at home. */
const isAway = () => Boolean(state.authUser && state.tenantId && !isPlatformRole(state.authUser.role) && state.tenantId !== state.authUser.tenant_id);
const whichBranch = () => (isAway() ? { "X-Branch": state.tenantId } : {});

async function api(url, opts = {}) {
  const method = String(opts.method || "GET").toUpperCase();
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...whichBranch() },
    ...(method === "GET" ? { cache: "no-store" } : {}),
    ...opts,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(errorText(res.status, body));
    err.status = res.status;
    err.reason = res.headers?.get?.("X-Access-Reason") || "";
    err.institutionClosed = err.reason === "institution-closed";
    err.retryAfterSeconds = parseRetryAfterSeconds(res.headers?.get?.("Retry-After"), body.retry_after_seconds);
    throw err;
  }
  if (method !== "GET" && typeof window.notifyOmniSpaceCrossTab === "function") {
    window.notifyOmniSpaceCrossTab(state.tenantId, `API_${method}`, body.space_id || body.booked_event?.space_id || null, body.event_id || null);
  }
  return body;
}

/** Send something with the institution and the role filled in. */
function send(method, url, body = {}) {
  return api(url, { method, body: JSON.stringify({ tenant_id: state.tenantId, role: state.role, ...body }) });
}

/** The address of an institution's own data, with the role this person is using. */
function withRole(url) {
  return `${url}${url.includes("?") ? "&" : "?"}tenant_id=${encodeURIComponent(state.tenantId)}&role=${encodeURIComponent(state.role)}`;
}
const here = () => encodeURIComponent(state.tenantId);

// ---- the institution's data ------------------------------------------
let refreshStateInFlight = false;
let refreshStatePending = false;
let refreshStateSeq = 0;
let latestAppliedStateSeq = 0;
const INITIAL_429_MAX_AUTO_RETRY_SECONDS = 15;
let refreshStatePendingManual = false;
let refreshStateRetryTimer = null;
let refreshStateRetryCount = 0;
let refreshStateBlockedUntil = 0;
let refreshStateNext = null; // whoever asks while the data is on its way waits for the run after this one: what is on its way may be from before their change

function clearRefreshRetryTimer() {
  if (refreshStateRetryTimer) {
    clearTimeout(refreshStateRetryTimer);
    refreshStateRetryTimer = null;
  }
}

/** The line at the top that is only there when the data could not be loaded. Pressing it tries again. */
function setRetryableDbBadge(label) {
  const dbBadge = document.getElementById("dbBadge");
  if (!dbBadge) return;
  dbBadge.textContent = label;
  dbBadge.className = "badge MAINTENANCE_ACTIVE";
  dbBadge.onclick = () => {
    const waitSec = cooldownSeconds();
    if (refreshStateBlockedUntil > Date.now()) {
      dbBadge.textContent = `Too many requests. Wait ${waitSec}s, then press here`;
      return;
    }
    dbBadge.onclick = null;
    dbBadge.textContent = "Trying again...";
    dbBadge.className = "badge WARNING";
    refreshState({ manual: true });
  };
}

function cooldownSeconds() {
  return Math.max(1, Math.ceil(Math.max(0, refreshStateBlockedUntil - Date.now() - 150) / 1000));
}

async function refreshState(opts = {}) {
  const forceManual = Boolean(opts && opts.manual);
  const now = Date.now();
  // After "too many requests" nothing is asked, by hand or by itself, until the time the server gave is over.
  if (refreshStateBlockedUntil > now) {
    if (forceManual) setRetryableDbBadge(`Too many requests. Wait ${cooldownSeconds()}s, then press here`);
    return;
  }
  if (refreshStateInFlight) {
    refreshStatePending = true;
    refreshStatePendingManual = refreshStatePendingManual || forceManual;
    if (!refreshStateNext) {
      refreshStateNext = {};
      refreshStateNext.done = new Promise((resolve) => { refreshStateNext.resolve = resolve; });
    }
    return refreshStateNext.done;
  }
  if (forceManual) clearRefreshRetryTimer();
  refreshStateInFlight = true;
  const reqSeq = ++refreshStateSeq;
  const askedFor = state.tenantId;
  try {
    const nextData = await api(`/api/v1/state?classes=false&tenant_id=${encodeURIComponent(askedFor)}`);
    if (reqSeq >= latestAppliedStateSeq && askedFor === state.tenantId) {
      latestAppliedStateSeq = reqSeq;
      refreshStateRetryCount = 0;
      refreshStateBlockedUntil = 0;
      clearRefreshRetryTimer();
      const dbBadge = document.getElementById("dbBadge");
      if (dbBadge) {
        dbBadge.className = "badge HEALTHY";
        dbBadge.textContent = "";
        dbBadge.onclick = null;
      }
      state.data = nextData;
      renderAll();
    }
  } catch (err) {
    if (err && err.status === 403 && isAway()) { // it was closed, or this person was taken off its list
      toast(err.message, true);
      setTimeout(() => chooseInstitution(state.authUser.tenant_id)); // after this run is over
    } else if (err && err.institutionClosed) {
      window.platformAccess?.showClosed();
    } else if (err && err.status === 401 && state.authUser) {
      window.location.reload(); // signed out elsewhere, or the session is over: start again at the sign-in
    } else if (err && err.status === 429) {
      const waitSec = err.retryAfterSeconds > 0 ? Math.ceil(err.retryAfterSeconds) : 2;
      refreshStateBlockedUntil = Math.max(refreshStateBlockedUntil, Date.now() + Math.max(500, waitSec * 1000 + 150));
      refreshStatePending = false;
      refreshStatePendingManual = false;
      clearRefreshRetryTimer();
      const remainingSec = cooldownSeconds();
      if (!state.data && !forceManual && remainingSec <= INITIAL_429_MAX_AUTO_RETRY_SECONDS && refreshStateRetryCount < 1) {
        refreshStateRetryCount += 1;
        const dbBadge = document.getElementById("dbBadge");
        if (dbBadge) {
          dbBadge.textContent = `Too many requests. Trying again in ${remainingSec}s`;
          dbBadge.className = "badge WARNING";
          dbBadge.onclick = null;
        }
        refreshStateRetryTimer = setTimeout(() => {
          refreshStateRetryTimer = null;
          refreshState();
        }, Math.max(500, refreshStateBlockedUntil - Date.now()));
      } else {
        refreshStateRetryCount = Math.max(refreshStateRetryCount, 1);
        setRetryableDbBadge(`Too many requests. Wait ${remainingSec}s, then press here`);
      }
    } else {
      clearRefreshRetryTimer();
      refreshStatePending = false;
      refreshStatePendingManual = false;
      setRetryableDbBadge(err && err.status ? `Could not load (${err.status}). Press to try again` : "Connection error. Press to try again");
      if (err && !err.status) console.warn(err);
    }
  } finally {
    refreshStateInFlight = false;
    const next = refreshStateNext;
    refreshStateNext = null;
    if (refreshStatePending) {
      const runManual = refreshStatePendingManual;
      refreshStatePending = false;
      refreshStatePendingManual = false;
      if (refreshStateBlockedUntil <= Date.now()) refreshState(runManual ? { manual: true } : {}).finally(() => next?.resolve());
      else next?.resolve();
    } else next?.resolve();
  }
}
window.refreshOmniSpaceState = refreshState;

/** After a change: the data again, and with it the section on the screen. */
async function changed(sentence) {
  await refreshState();
  return sentence;
}

/** Why there are no classes on a day: "Uttarayan", or nothing on an ordinary day. The same rule as names_on() in backend/days_off.py. */
function dayOff(date) {
  const org = state.data?.active_org || {};
  const on = (list) => (list || []).filter((d) => d.first_day <= date && date <= d.last_day);
  if (on(org.work_days).length) return "";
  const [day, week] = [(new Date(`${date}T12:00:00Z`).getUTCDay() + 6) % 7, Math.ceil(Number(date.slice(8)) / 7)];
  const rests = (org.rest_days || []).includes(day) || (org.rest_some?.[day] || []).includes(week);
  return on(org.days_off).map((d) => d.name).join(", ") || (rests ? "weekly day off" : "");
}
const roomById = (id) => state.data?.spaces.find((s) => s.space_id === id);
const buildingById = (id) => state.data?.buildings.find((b) => b.building_id === id);
const roomOptions = (rooms = state.data.spaces) => rooms.map((s) => [s.space_id, `${s.code}, ${s.name} (${roomSize(s)})`]);
const buildingOptions = () => state.data.buildings.map((b) => [b.building_id, b.name]);

// ---- the menu and the sections ----------------------------------------
function openSection(id, { focus = false } = {}) {
  if (!$(id)?.classList.contains("panel")) return;
  if (!may(id) || isClosed(id)) {
    toast("You don't have this section.", true);
    return;
  }
  state.section = id;
  document.querySelectorAll("#phaseTabs .tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.tab === id);
    if (tab.dataset.tab === id) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  });
  document.querySelectorAll(".panel").forEach((panel) => panel.classList.toggle("active", panel.id === id));
  document.querySelectorAll(".panel:not(.active) dialog:modal").forEach((dialog) => dialog.close()); // left open there it is not seen, and no tap counts any more
  closeMenu();
  if (location.hash.slice(1) !== id) history.pushState(null, "", `#${id}`);
  drawSection();
  window.scrollTo(0, 0);
  if (focus) $(id).querySelector("h2")?.focus({ preventScroll: true });
}
window.omnispaceSwitchTab = (id) => { // the voice assistant opens a section, also while a window is open
  document.querySelectorAll("dialog.window[open]").forEach((dialog) => dialog.close());
  openSection(id);
};

function drawSection() {
  window.festive?.place(state.section);
  const needsData = state.section !== "tab-governance" && state.section !== "tab-devops";
  if (needsData && !state.data) return;
  Promise.resolve(sections[state.section]?.()).catch((err) => { if (!err.institutionClosed) toast(err.message, true); });
}

function closeMenu() {
  document.body.classList.remove("menu-open");
  $("btnMenu")?.setAttribute("aria-expanded", "false");
}

$("phaseTabs").addEventListener("click", (e) => {
  const tab = e.target.closest(".tab");
  if (tab) openSection(tab.dataset.tab, { focus: true });
});
actions.menu = () => {
  const open = document.body.classList.toggle("menu-open");
  $("btnMenu").setAttribute("aria-expanded", String(open));
  if (open) document.querySelector("#phaseTabs .tab.active, #phaseTabs .tab:not(.hidden)")?.focus();
};
actions.section = ({ tab }) => { openSection(tab, { focus: true }); };
$("menuShade").addEventListener("click", closeMenu);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && document.body.classList.contains("menu-open")) {
    closeMenu();
    $("btnMenu").focus();
  }
});
window.addEventListener("popstate", () => {
  const id = location.hash.slice(1);
  if (id && id !== state.section && $(id)?.classList.contains("panel") && may(id)) openSection(id);
});

// ---- drawing ------------------------------------------------------------
function renderAll() {
  if (!state.data) return;
  window.platformAccess?.hideClosed();
  takeRoleHere();
  applyRoles();
  renderInstitutionName();
  window.drawBranchButton?.();
  renderFirstStep();
  if (!may(state.section) || isClosed(state.section)) openSection("tab-command");
  else drawSection();
  window.omnispaceLive?.connect(state.tenantId);
  window.platformAccess?.renderCard();
  window.drawRoomWishes?.();
  window.omnispaceVoice?.syncFromState(state.data);
}

/** Somebody can be the admin of one branch and a visitor in the next. */
function takeRoleHere() {
  const there = state.data.branch;
  if (!there?.several || !state.authUser || isPlatformRole(state.authUser.role) || state.roleOf === state.tenantId) return;
  state.roleOf = state.tenantId;
  state.ownRole = state.role = there.my_role;
  renderRoleSelect();
  renderAccount();
}

/** The institution's name. Only the platform's own team can choose another one. */
function renderInstitutionName() {
  const list = state.institutions || state.data?.organizations || [];
  const choosing = isPlatformRole(state.authUser?.role) || (!state.authUser && !state.requireAuth);
  const items = list.map((o) => [o.tenant_id, o.name]);
  if (state.tenantId && !items.some(([id]) => id === state.tenantId)) items.push([state.tenantId, state.data?.active_org.name || state.tenantId]);
  fillSelect("tenantSelect", choosing && !state.tenantId ? [["", "Choose an institution"], ...items] : items);
  $("tenantSelect").value = state.tenantId;
  $("tenantPick").classList.toggle("hidden", !choosing);
  $("tenantName").classList.toggle("hidden", choosing);
  $("tenantName").textContent = state.data?.active_org.name || "";
  window.drawLook?.();
  window.festive?.load(state.data ? state.tenantId : "");
}

/** An institution without a building or a room gets one clear next step. */
function renderFirstStep() {
  const { buildings, spaces } = state.data;
  const box = $("firstStep");
  document.body.classList.toggle("no-rooms", !spaces.length);
  box.classList.toggle("hidden", Boolean(spaces.length));
  if (spaces.length) return;
  const canAdd = may("editCampus");
  fill(box, `<h2>${!canAdd ? "No rooms yet" : buildings.length ? "Next step: add the rooms" : "First step: add your first building"}</h2>
    <p class="muted">${canAdd
    ? (buildings.length ? `${esc(buildings[0].name)} has no rooms yet. Rooms, bookings and repairs appear here as soon as there is one.`
      : "Then add its rooms. Rooms, bookings and repairs appear here as soon as there is one.")
    : "Your institution's admin adds the buildings and rooms first. Then you see here which rooms are free."}</p>
    ${canAdd ? `<div class="inline-actions">
      <button type="button" class="btn primary" data-act="${buildings.length ? "addRoom" : "addBuilding"}">${buildings.length ? "Add a room" : "Add a building"}</button>
      <button type="button" class="btn" data-act="section" data-tab="tab-spatial-stage5">Or describe it in words, or upload a plan</button></div>` : ""}`);
}

// ---- who is signed in --------------------------------------------------
const ROLE_NAMES = {
  MASTER_OWNER: "Platform owner", MASTER_ADMIN: "Platform admin", PLATFORM_ADMIN: "Platform administrator", ON_PREM_ADMIN: "On-premise administrator",
  CENTRAL_ADMIN: "Admin", FACILITY_MANAGER: "Facility manager", INSTRUCTOR: "Teacher", STANDARD_USER: "Student or member",
};
const roleName = (role) => state.roleNames?.[role] || ROLE_NAMES[role] || words(role);
/** The history's names of the roles, as the rest of the page calls them. */
const HISTORY_NAMES = { "Organisation Admin": "CENTRAL_ADMIN", "Authorised Member": "STANDARD_USER", "as Manager": "FACILITY_MANAGER", "-> Manager": "FACILITY_MANAGER", "Master Owner": "MASTER_OWNER" };
const inPlainWords = (summary) => String(summary)
  .replace(/Organisation Admin|Authorised Member|(?:as|->) Manager|Master Owner/g, (name) => (/^(as|->) /.exec(name)?.[0] || "") + roleName(HISTORY_NAMES[name]))
  .replace(/\b[A-Z]+(?:_[A-Z]+)+\b/g, (code) => (ROLE_NAMES[code] ? roleName(code) : words(code).toLowerCase()))
  .replace(/ -> /g, ": ").replace(/ \(\)/g, "");

function formatRoleBadge(role, label = null) {
  const icon = state.roleBadges[role]?.logo_url;
  return `<span class="role-badge ${esc(role)}">${icon ? `<img class="role-badge-icon" src="${esc(icon)}" alt="" />` : ""}<span>${esc(label || roleName(role))}</span></span>`;
}

function renderAccount() {
  const user = state.authUser;
  const box = $("authControls");
  if (!user) {
    fill(box, state.requireAuth ? "" : '<a href="/api/auth/login" class="btn primary">Sign in with Google</a>');
    return;
  }
  const label = user.name || user.email;
  const picture = user.picture
    ? `<img class="user-avatar" src="${esc(user.picture)}" alt="" referrerpolicy="no-referrer" />`
    : `<span class="user-avatar" aria-hidden="true">${esc(label.trim()[0]?.toUpperCase())}</span>`;
  fill(box, `<div class="user-pill" title="${esc(user.email)}">${picture}<div><div class="user-name">${esc(label)}</div>${state.data?.branch?.visiting ? '<span class="role-badge">Visitor in this branch</span>' : formatRoleBadge(state.ownRole || user.role)}</div></div>
    <button type="button" class="btn small" data-act="signOut" id="btnSignOut">Sign out</button>`);
}

/** Which roles this person may look at the app with: an admin those below them, the platform's team any, in a demo institution. */
function renderRoleSelect() {
  const own = state.ownRole || state.authUser?.role;
  const testing = isPlatformRole(own) && state.roleSwitch.enabled;
  const demo = !state.authUser && !state.requireAuth;
  const all = Object.keys(ROLE_NAMES);
  const roles = demo ? all : testing ? all.slice(all.indexOf(own)) : own === "CENTRAL_ADMIN" ? all.slice(4) : [state.role];
  fillSelect("roleSelect", roles.map((role) => [role, role === own ? `${roleName(role)} (you)` : roleName(role)]));
  $("roleSelect").value = state.role;
  $("viewAs").classList.toggle("hidden", roles.length < 2);
  $("viewAsNote").classList.toggle("hidden", !own || state.role === own);
}

$("roleSelect").addEventListener("change", async (e) => {
  state.role = e.target.value;
  await findAccess();
  applyRoles();
  renderRoleSelect();
  if (state.data) renderAll();
  else drawSection();
  toast(`You now see the app as: ${roleName(state.role)}.`);
});

$("tenantSelect").addEventListener("change", (e) => chooseInstitution(e.target.value));

async function findAccess() {
  state.access = null;
  if (!isPlatformRole(state.role) || !state.tenantId) return;
  state.access = await api(`/api/v1/platform-access/${here()}?role=${encodeURIComponent(state.role)}`).catch(() => ({ status: "CLOSED" }));
}

/** Open an institution: its access first (for the platform's team), then its type and its data. */
async function chooseInstitution(tenantId) {
  state.tenantId = tenantId;
  state.data = null;
  state.selectedSpaceId = null;
  state.hiddenTabs = [];
  state.roleNames = null;
  if (isPlatformRole(state.authUser?.role)) sessionStorage.setItem("omnispace_institution", tenantId);
  else if (isAway()) sessionStorage.setItem("omnispace_branch", tenantId);
  else sessionStorage.removeItem("omnispace_branch");
  document.dispatchEvent(new Event("institution-changed")); // each section forgets what it knew
  await findAccess();
  applyRoles();
  renderInstitutionName();
  if (!tenantId) return openSection("tab-governance");
  if (isPlatformRole(state.role) && !["OPEN", "SAMPLE"].includes(state.access.status)) {
    window.platformAccess.showClosed();
    return drawSection();
  }
  window.platformAccess.hideClosed();
  await Promise.all([window.omnispaceType?.load(), refreshState()]);
}
window.chooseInstitution = chooseInstitution;

actions.signOut = async () => {
  await api("/api/auth/logout", { method: "POST" });
  sessionStorage.clear();
  document.body.innerHTML = ""; // nothing of this person stays on the screen while the page starts again
  if ("caches" in window) {
    await caches.keys().then((names) => Promise.all(names.map((n) => caches.delete(n)))).catch(() => undefined);
  }
  window.location.replace("/");
};

// ---- the voice assistant, loaded when somebody uses it -----------------
let voiceScript = null;
function loadVoice() {
  voiceScript ||= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = $("voiceScript").dataset.src;
    script.onload = () => {
      if (state.data) window.omnispaceVoice.syncFromState(state.data);
      resolve(window.omnispaceVoice);
    };
    script.onerror = () => { voiceScript = null; reject(new Error("The voice assistant could not be loaded. Check your connection.")); };
    document.body.append(script);
  });
  return voiceScript;
}
/** The first press loads the assistant; from then on it handles its own buttons. */
function firstPress(id, start) {
  $(id)?.addEventListener("click", () => loadVoice().then(start).catch((err) => toast(err.message, true)), { once: true });
}
firstPress("voiceTopbarBtn", (voice) => voice.togglePushToTalk());
firstPress("voiceWakeToggleBtn", (voice) => voice.toggleWakeWordMode());
for (const id of ["voiceConfigForm", "voiceSimForm"]) {
  $(id).addEventListener("submit", (e) => { // sent before the assistant was there
    if (window.omnispaceVoice) return;
    e.preventDefault();
    loadVoice().then(() => e.target.requestSubmit()).catch((err) => toast(err.message, true));
  });
}
document.addEventListener("keydown", (e) => {
  if (e.altKey && e.key.toLowerCase() === "v" && !window.omnispaceVoice && state.data && may("voice")) loadVoice().then((voice) => voice.togglePushToTalk());
});
window.getOmniSpaceContext = () => ({ tenantId: state.tenantId, role: state.role, spaceId: state.selectedSpaceId });

actions.haveCode = (_data, button) => {
  const choosing = $("codeField").hidden;
  $("codeField").hidden = !choosing;
  $("passwordLabel").textContent = choosing ? "Choose a password (at least 10 characters)" : "Password";
  $("passwordForm").elements.password.autocomplete = choosing ? "new-password" : "current-password";
  button.textContent = choosing ? "I have a password" : "I have a code";
};
onSubmit("passwordForm", async (f) => {
  await api("/api/v1/auth/password", { method: "POST", body: JSON.stringify({ email: f.email, password: f.password, code: $("codeField").hidden ? "" : f.code }) });
  window.location.reload();
});

// ---- start ---------------------------------------------------------------
async function start() {
  const asked = new URLSearchParams(window.location.search);
  if (asked.get("auth_error")) toast(`Signing in did not work: ${asked.get("auth_error")}`, true);
  let me;
  try {
    me = await api("/api/auth/me");
  } catch (err) {
    fill("signInNotice", `<h2>OmniSpace cannot be reached</h2><p class="muted">${esc(err.status ? err.message : "Check your connection.")}</p>
      <a href="/" class="btn primary">Try again</a>`);
    $("signInNotice").classList.remove("hidden");
    return;
  }
  state.authUser = me.authenticated ? me.user : null;
  state.requireAuth = Boolean(me.require_auth);
  state.roleSwitch = me.role_switch || state.roleSwitch;
  state.passwords = Boolean(me.sign_in_with?.password);
  if (!state.authUser && state.requireAuth) {
    if (state.passwords) {
      $("signInHow").textContent = "Use the address your institution has on its list. The first time, ask your admin for a code.";
      $("passwordForm").classList.remove("hidden");
      $("googleSignIn").classList.toggle("hidden", !me.sign_in_with.google);
    }
    $("signInNotice").classList.remove("hidden");
    window.festive?.show(me.site);
    return;
  }
  document.body.classList.remove("signed-out");
  if (state.authUser) {
    state.role = state.authUser.role;
    // The platform's team belongs to no institution: they choose one, and find it again after a reload.
    state.tenantId = isPlatformRole(state.role) ? sessionStorage.getItem("omnispace_institution") || "" : sessionStorage.getItem("omnispace_branch") || state.authUser.tenant_id;
  } else { // login is switched off: the demo institution, as its admin
    state.role = "CENTRAL_ADMIN";
    state.tenantId = (await api("/api/v1/state?classes=false")).active_org.tenant_id;
  }
  const room = asked.get("qr_room");
  const attend = asked.get("attend"); // the code of a class, scanned with the camera of the phone
  const door = asked.get("tenant"); // a door in another branch of the same organisation opens that branch
  if (room && door && door !== state.tenantId && state.authUser && !isPlatformRole(state.role)) {
    const { branches } = await api(`/api/v1/branches/${here()}`).catch(() => ({ branches: [] }));
    if (branches.some((b) => b.tenant_id === door && b.may_open)) state.tenantId = door;
  }
  if (room) window.doorScan?.arrive(room, asked.get("tenant"), window.location.href);
  const wanted = location.hash.slice(1);
  if (asked.size) history.replaceState(null, "", window.location.pathname + location.hash);

  applyRoles();
  renderAccount();
  renderRoleSelect();
  state.section = !state.tenantId ? "tab-governance" : wanted && $(wanted)?.classList.contains("panel") && may(wanted) && !room ? wanted : "tab-command";
  document.querySelectorAll(".panel").forEach((panel) => panel.classList.toggle("active", panel.id === state.section));
  document.querySelector(`#phaseTabs [data-tab="${state.section}"]`)?.classList.add("active");
  document.querySelector(`#phaseTabs [data-tab="${state.section}"]`)?.setAttribute("aria-current", "page");
  if (isPlatformRole(state.role) && state.tenantId) await window.platformPage.loadInstitutions();
  await chooseInstitution(state.tenantId);
  if (attend) window.checkInToClass(`attend=${attend}`).then(async (text) => { toast(text); await refreshState(); openSection("tab-attendance"); }).catch((err) => toast(err.message, true));
  api("/api/v1/governance/badges").then((res) => { // the emblems beside the roles
    state.roleBadges = res.badges;
    renderAccount();
  }).catch(() => undefined);
}
document.addEventListener("DOMContentLoaded", start);

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => undefined);
