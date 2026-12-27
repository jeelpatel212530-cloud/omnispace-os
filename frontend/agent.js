/* The operations agent: what it found, what it proposes, and what it did. */
(() => {
  const TAB = "tab-agent";
  const STATUS = { DONE: "Done", DECLINED: "Declined", UNDONE: "Taken back", FAILED: "Did not work" };

  const row = (p, buttons) => `<li><div><strong>${esc(p.title)}</strong><div>${esc(p.status === "WAITING" || p.status === "NEEDS_YOU" ? p.plan : `${STATUS[p.status]}. ${["DECLINED", "UNDONE"].includes(p.status) ? "" : p.checked || ""}`)}</div>
    ${p.done_at ? `<div class="muted small">${esc(`${when(p.done_at)}, ${p.by || "by itself"}`)}</div>` : ""}</div><div class="inline-actions">${buttons}</div></li>`;
  const button = (p, decision, text, kind = "") => !may("agent") ? "" : `<button type="button" class="btn small ${kind}" data-act="agentDecide" data-id="${esc(p.proposal_id)}" data-decision="${decision}">${text}</button>`;

  async function draw() {
    const { settings, kinds, open, past } = await api(`/api/v1/agent/${here()}`);
    $("agentState").textContent = settings.mode === "OFF" ? "It is off and does not look." : settings.last_run ? `It last looked ${when(settings.last_run)}.` : "It has found nothing so far.";
    fill("agentOpen", open.map((p) => row(p, (p.status === "WAITING" ? button(p, "approve", "Do it", "primary") : "") + button(p, "decline", "Leave it as it is"))).join("") || '<li class="muted">Nothing needs a decision.</li>');
    fill("agentPast", past.map((p) => row(p, p.may_undo ? button(p, "undo", "Take it back") : "")).join("") || '<li class="muted">Nothing yet.</li>');
    fill("agentKinds", Object.entries(kinds).map(([k, name]) => `<label class="check"><input type="checkbox" name="kind_${esc(k)}" ${settings.by_itself.includes(k) ? "checked" : ""} /> ${esc(name)}</label>`).join(""));
    $("agentForm").elements.mode.value = settings.mode;
  }
  sections[TAB] = draw;

  actions.agentRun = async () => {
    const done = await api(`/api/v1/agent/${here()}/run`, { method: "POST", body: "{}" });
    await draw();
    return done.found ? `${plural(done.found, "problem")} found${done.done ? `, ${done.done} solved` : ""}.` : "Nothing is wrong in the coming week.";
  };
  actions.agentDecide = async ({ id, decision }) => {
    const p = await api(`/api/v1/agent/${here()}/proposals/${encodeURIComponent(id)}/${decision}`, { method: "POST", body: "{}" });
    await draw();
    refreshState();
    return p.status === "DECLINED" ? "Left as it is. It is not proposed again." : p.status === "UNDONE" ? "Taken back." : p.checked;
  };
  onSubmit("agentForm", async (_f, form) => {
    const by_itself = [...form.querySelectorAll('input[type="checkbox"]:checked')].map((el) => el.name.slice(5));
    await api(`/api/v1/agent/${here()}/settings`, { method: "PUT", body: JSON.stringify({ mode: form.elements.mode.value, by_itself }) });
    await draw();
    return "Saved.";
  });
})();
