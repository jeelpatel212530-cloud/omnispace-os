/*
 * An institution's data is closed to the platform owner and master admins until its admin
 * allows them. This file holds both sides of that: the "closed" screen where the platform
 * team asks, and the card where the institution's admin allows, refuses or takes back access.
 */
(function () {
  "use strict";

  const PLATFORM = ["MASTER_OWNER", "MASTER_ADMIN"];
  const WHO = { OWNER: "The platform owner", TEAM: "The platform owner and their admins" };
  const HOURS = [[4, "4 hours"], [24, "1 day"], [168, "7 days"], [720, "30 days"]];
  const EVENTS = { ASKED: "asked for access", ALLOWED: "allowed access", REFUSED: "refused", TAKEN_BACK: "took access back", USED: "opened", CHANGED: "changed" };

  const $ = (id) => document.getElementById(id);
  const url = (tail = "") => `/api/v1/platform-access/${encodeURIComponent(state.tenantId)}${tail}`;
  const isPlatform = () => PLATFORM.includes(state.role) || Boolean(state.authUser && PLATFORM.includes(state.authUser.role));
  const when = (iso) => new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
  const howLong = (h) => (HOURS.find(([n]) => n === h) || [h, `${h} hours`])[1];
  const hourOptions = (chosen) => HOURS.map(([n, text]) => `<option value="${n}" ${n === chosen ? "selected" : ""}>${text}</option>`).join("");

  // ---- the platform team's side ------------------------------------
  async function showClosed() {
    const box = $("institutionClosed");
    if (!box) return;
    document.body.classList.add("institution-closed");
    box.classList.remove("hidden");
    let mine = { status: "CLOSED" };
    try {
      mine = await api(url(`?role=${encodeURIComponent(state.role)}`));
    } catch (_err) {
      // The form below still works without knowing about an earlier request.
    }
    const name = $("tenantSelect").selectedOptions[0]?.dataset.name || state.tenantId;
    for (const [id, text] of [["dbBadge", "Closed to you"], ["sseLiveBadge", "Live updates: off"]]) {
      if ($(id)) { $(id).textContent = text; $(id).className = "badge"; }
    }
    $("institutionClosedTitle").textContent = `${name} has not opened its data to you`;
    $("institutionClosedText").textContent = {
      PENDING: "You asked for access. Its admin has not answered yet.",
      REFUSED: "Its admin refused your last request. You can ask again with a new reason.",
    }[mine.status] || "Rooms, campus models, people and documents belong to the institution. Its admin can allow you to see them.";
  }

  function hideClosed() {
    document.body.classList.remove("institution-closed");
    $("institutionClosed")?.classList.add("hidden");
  }

  $("askAccessForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api(url("/ask"), {
        method: "POST",
        body: JSON.stringify({ role: state.role, reason: fd.get("reason"), hours: Number(fd.get("hours")), can_change: fd.get("can_change") === "on" }),
      });
      toast("Request sent to the institution's admin.");
      showClosed();
    } catch (err) { toast(err.message, true); }
  });

  // ---- the institution admin's side ---------------------------------
  function describe(r) {
    return `${WHO[r.who]} can ${r.can_change ? "see and change your data" : "see your data, but not change it"} until ${when(r.expires_at)}.`;
  }

  async function renderCard() {
    const card = $("platformAccessCard");
    if (!card) return;
    if (isPlatform() || state.role !== "CENTRAL_ADMIN") { card.classList.add("hidden"); return; }
    let d;
    try {
      d = await api(url(`?role=${encodeURIComponent(state.role)}`));
    } catch (_err) { card.classList.add("hidden"); return; }
    card.classList.remove("hidden");

    const badge = $("platformAccessBadge");
    badge.textContent = d.open ? "Open" : "Closed";
    badge.className = `badge ${d.open ? "WARNING" : "AVAILABLE"}`;
    $("platformAccessNow").innerHTML = d.open
      ? `<p>${escapeSvg(describe(d.open))}</p><button type="button" class="btn danger" data-access="take-back" data-id="${escapeSvg(d.open.access_id)}">Take back access</button>`
      : "<p>Nobody from the platform can see your rooms, campus models, people or documents.</p>";

    $("platformAccessWaiting").innerHTML = d.waiting.map((r) => `
      <div class="item-row" style="align-items:flex-start">
        <div>
          <strong>${escapeSvg(WHO[r.who])}</strong> asks to ${r.can_change ? "see and change" : "see"} your data for ${escapeSvg(howLong(r.hours))}
          <div class="muted">“${escapeSvg(r.reason)}” (${escapeSvg(r.asked_by)}, ${escapeSvg(when(r.created_at))})</div>
        </div>
        <div class="inline-actions">
          <button type="button" class="btn primary" data-access="allow" data-id="${escapeSvg(r.access_id)}" data-who="${escapeSvg(r.who)}" data-hours="${r.hours}" data-change="${r.can_change}">Allow</button>
          <button type="button" class="btn" data-access="refuse" data-id="${escapeSvg(r.access_id)}">Refuse</button>
        </div>
      </div>`).join("");

    $("platformAccessLog").innerHTML = d.log.map((e) => `
      <div class="item-row"><span>${escapeSvg(e.who)} ${escapeSvg(EVENTS[e.event] || e.event)}${e.what ? `: ${escapeSvg(e.what)}` : ""}${e.times > 1 ? ` (${e.times} times)` : ""}</span>
      <span class="muted">${escapeSvg(when(e.at))}</span></div>`).join("") || '<div class="muted">Nothing yet.</div>';
  }

  async function decide(path, options, done) {
    try {
      await api(url(path), options);
      toast(done);
      renderCard();
    } catch (err) { toast(err.message, true); }
  }
  const post = (body) => ({ method: "POST", body: JSON.stringify({ role: state.role, ...body }) });

  $("platformAccessCard")?.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-access]");
    if (!b) return;
    const id = b.dataset.id;
    if (b.dataset.access === "allow") {
      decide("/allow", post({ request_id: id, who: b.dataset.who, hours: Number(b.dataset.hours), can_change: b.dataset.change === "true" }), "Access allowed.");
    } else if (b.dataset.access === "refuse") {
      decide("/refuse", post({ request_id: id }), "Request refused.");
    } else {
      decide(`/${encodeURIComponent(id)}?role=${encodeURIComponent(state.role)}`, { method: "DELETE" }, "Access taken back.");
    }
  });

  $("allowAccessForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    decide("/allow", post({ who: fd.get("who"), hours: Number(fd.get("hours")), can_change: fd.get("can_change") === "on" }), "Access allowed.");
  });

  document.querySelectorAll("select[data-hours]").forEach((el) => { el.innerHTML = hourOptions(24); });

  window.platformAccess = { showClosed, hideClosed, renderCard, isPlatform };
})();
