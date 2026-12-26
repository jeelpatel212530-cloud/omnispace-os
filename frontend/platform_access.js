/*
 * An institution's data is closed to the platform owner and platform admins until its admin
 * allows them. This file holds both sides of that: the "closed" screen where the platform
 * team asks, and the card where the institution's admin allows, refuses or takes back access.
 */
(() => {
  const WHO = { OWNER: "The platform owner", TEAM: "The platform owner and their admins" };
  const HOURS = [[4, "4 hours"], [24, "1 day"], [168, "7 days"], [720, "30 days"]];
  const EVENTS = { ASKED: "asked for access", ALLOWED: "allowed access", REFUSED: "refused", TAKEN_BACK: "took access back", USED: "opened", CHANGED: "changed" };

  const url = (tail = "") => `/api/v1/platform-access/${here()}${tail}`;
  const howLong = (h) => (HOURS.find(([n]) => n === h) || [h, `${h} hours`])[1];
  const isPlatform = () => isPlatformRole(state.role) || isPlatformRole(state.authUser?.role);

  // ---- the platform team's side ------------------------------------
  async function showClosed() {
    if (state.data) document.dispatchEvent(new Event("institution-changed")); // it was open until now
    const mine = await api(url(`?role=${encodeURIComponent(state.role)}`)).catch(() => ({ status: "CLOSED" }));
    state.access = mine;
    state.data = null;
    state.selectedSpaceId = null;
    applyRoles();
    if (!may(state.section)) openSection("tab-governance");
    const name = (state.institutions || []).find((o) => o.tenant_id === state.tenantId)?.name || "This institution";
    $("institutionClosedTitle").textContent = `${name} has not opened its data to you`;
    $("institutionClosedText").textContent = {
      PENDING: "You asked for access. Its admin has not answered yet.",
      REFUSED: "Its admin refused your last request. You can ask again with a new reason.",
    }[mine.status] || "Rooms, plans, people and documents belong to the institution. Its admin can allow you to see them.";
    $("institutionClosed").classList.remove("hidden");
    window.scrollTo(0, 0);
    $("institutionClosedTitle").focus({ preventScroll: true });
  }

  function hideClosed() {
    $("institutionClosed").classList.add("hidden");
  }

  onSubmit("askAccessForm", async (f) => {
    await api(url("/ask"), {
      method: "POST", body: JSON.stringify({ role: state.role, reason: f.reason, hours: Number(f.hours), can_change: Boolean(f.can_change) }),
    });
    $("institutionClosedText").textContent = "You asked for access. Its admin has not answered yet.";
    return "Sent. The institution's admin sees it on their first screen.";
  });

  // ---- the institution admin's side ---------------------------------
  function drawWaiting(d) {
    return d.waiting.map((r) => `<li><div><strong>${esc(WHO[r.who])}</strong> asks to ${r.can_change ? "see and change" : "see"} your data for ${esc(howLong(r.hours))}
        <div class="muted">“${esc(r.reason)}” (${esc(r.asked_by)}, ${esc(when(r.created_at))})</div></div>
      <div class="inline-actions"><button type="button" class="btn primary" data-act="allowAccess" data-id="${esc(r.access_id)}" data-who="${esc(r.who)}" data-hours="${esc(r.hours)}" data-change="${r.can_change}">Allow</button>
      <button type="button" class="btn" data-act="refuseAccess" data-id="${esc(r.access_id)}">Refuse</button></div></li>`).join("");
  }

  /** The card under People and permissions, and the notice on the first screen while a request waits. */
  async function renderCard() {
    if (!may("people") || !state.data) { $("accessNotice").classList.add("hidden"); return; }
    const d = await api(url(`?role=${encodeURIComponent(state.role)}`)).catch(() => null);
    if (!d) return;
    $("accessNotice").classList.toggle("hidden", !d.waiting.length);
    fill("accessNotice", d.waiting.length ? `<h2>The platform team asks for access to your data</h2><ul class="rows">${drawWaiting(d)}</ul>` : "");
    $("platformAccessBadge").textContent = d.open ? "Open" : "Closed";
    $("platformAccessBadge").className = `badge ${d.open ? "WARNING" : "AVAILABLE"}`;
    fill("platformAccessNow", d.open
      ? `<p>${esc(WHO[d.open.who])} can ${d.open.can_change ? "see and change your data" : "see your data, but not change it"} until ${esc(when(d.open.expires_at))}.</p>
        <button type="button" class="btn danger" data-act="takeBackAccess" data-id="${esc(d.open.access_id)}">Take back access</button>`
      : "<p>Nobody from the platform can see your rooms, plans, people or documents.</p>");
    fill("platformAccessWaiting", drawWaiting(d));
    fill("platformAccessLog", d.log.map((e) => `<li><span>${esc(e.who)} ${esc(EVENTS[e.event] || words(e.event).toLowerCase())}${e.what ? `: ${esc(e.what)}` : ""}${e.times > 1 ? ` (${esc(e.times)} times)` : ""}</span>
      <span class="muted">${esc(when(e.at))}</span></li>`).join("") || '<li class="muted">Nothing yet.</li>');
  }

  async function decide(path, method, body, done) {
    await api(url(path), { method, body: body && JSON.stringify({ role: state.role, ...body }) });
    await renderCard();
    return done;
  }
  actions.allowAccess = ({ id, who, hours, change }) => decide("/allow", "POST", { request_id: id, who, hours: Number(hours), can_change: change === "true" }, "Access allowed.");
  actions.refuseAccess = ({ id }) => decide("/refuse", "POST", { request_id: id }, "Request refused.");
  actions.takeBackAccess = async ({ id }) => {
    if (!await ask("Take back access now?", "The platform team can no longer see your data from this moment.", "Take it back")) return undefined;
    return decide(`/${encodeURIComponent(id)}?role=${encodeURIComponent(state.role)}`, "DELETE", null, "Access taken back.");
  };
  onSubmit("allowAccessForm", (f) => decide("/allow", "POST", { who: f.who, hours: Number(f.hours), can_change: Boolean(f.can_change) }, "Access allowed."));

  document.querySelectorAll("select[data-hours]").forEach((el) => { el.innerHTML = HOURS.map(([n, text]) => `<option value="${n}" ${n === 24 ? "selected" : ""}>${text}</option>`).join(""); });

  window.platformAccess = { showClosed, hideClosed, renderCard, isPlatform };
})();
