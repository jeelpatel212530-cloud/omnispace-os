/*
 * Computers of the institution that do heavy work: planning rooms and exams, and its own language model. Which ones are connected,
 * what they can do, and how to connect one. The program for them is backend/campus_program.py.
 */
(() => {
  const CAN = { solve: "plans rooms and exams", chat: "answers questions", pictures: "reads pictures of plans", embed: "finds documents by their meaning" };
  async function draw() {
    if (!may("sensorKeys")) return;
    const { computers, server_limit: limit } = await api(`/api/v1/connectors/${here()}/computers`);
    fill("campusComputers", computers.map((c) => `<li><div><strong>${esc(c.name)}</strong> <span class="badge ${c.connected ? "AVAILABLE" : "plain"}">${c.connected ? "Connected" : `Last seen ${esc(when(c.seen_at))}`}</span>
      <div class="muted">${esc([c.about, ...Object.entries(CAN).filter(([k]) => c.offers[k]).map(([k, does]) => (k === "solve" ? does : `${does} (${c.offers[k]})`))].filter(Boolean).join(" · "))}</div>
      <div class="muted small">${plural(c.done, "piece")} of work done${c.failed ? `, ${c.failed} not` : ""}${c.last_job_at ? `, the last ${esc(when(c.last_job_at))}` : ""}</div></div></li>`).join("")
      || `<li class="muted">None is connected now. ${limit ? "Large plans need one: this server is too small for them." : "Everything is worked out on the server of OmniSpace."}</li>`);
    const chat = computers.find((c) => c.connected && c.offers.chat);
    $("campusModelHint").classList.toggle("hidden", !chat || state.data.active_org.ai_copilot_mode === "LOCAL_LLM");
    $("campusInstitution").textContent = state.tenantId;
  }
  actions.computersAgain = () => draw();
  onSubmit("computerForm", async (f, form) => {
    const k = await api(`/api/v1/connectors/${here()}/keys`, { method: "POST", body: JSON.stringify({ role: state.role, label: f.label, purpose: "computing" }) });
    form.reset();
    openDialog(`<h2>Key for ${esc(k.label)}</h2><p>Copy it now. For safety it is never shown again.</p><p><code class="secret">${esc(k.key)}</code></p>
      <p class="muted">The program asks for it. With this key a computer only gets work of your institution, and gives back the results.</p>
      <div class="inline-actions"><button type="button" class="btn primary" data-act="copy" data-text="${esc(k.key)}">Copy the key</button><button type="button" class="btn" data-close>I have saved it</button></div>`, "Key for a computer");
  });
  window.drawComputers = draw;
})();
