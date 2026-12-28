/*
 * The "Advanced" part of the menu: room sensors, older records, messages, settings, encryption, storage, moving to
 * an own server, and the backups of the whole platform.
 */
(() => {
  // ---- room sensors -------------------------------------------------------------
  async function drawSensors() {
    settle("wifiToggle", state.data.active_org.wifi_polling_enabled);
    fillSelect("mapRoom", roomOptions());
    fillSelect("testRoom", roomOptions());
    const [maps, keys] = await Promise.all([
      api(`/api/v1/connectors/wifi-snmp/mappings?tenant_id=${here()}`),
      may("sensorKeys") ? api(withRole(`/api/v1/connectors/${here()}/keys`)) : { keys: [] },
    ]);
    fill("accessPoints", maps.mappings.map((m) => `<li><span><strong>${esc(m.ap_id)}</strong> counts people in ${esc(m.room_code)}</span></li>`).join("") || '<li class="muted">No access point is linked to a room yet.</li>');
    fill("sensorKeys", keys.keys.map((k) => `<li><div><strong>${esc(k.label)}</strong><div class="muted">${esc([MAY_SEND[k.purpose], k.expires_at && `good until ${dayName(campusParts(k.expires_at).date, true)}`, k.last_used_at ? `last used ${when(k.last_used_at)}` : "not used yet"].filter(Boolean).join(" · "))}</div></div>
      <button type="button" class="btn small danger" data-act="endKey" data-id="${esc(k.key_id)}" data-label="${esc(k.label)}">End this key</button></li>`).join("") || '<li class="muted">No key yet. Each device that sends something here needs one.</li>');
  }
  onChange("wifiToggle", async (on) => {
    await send("PATCH", "/api/v1/organization/settings", { wifi_polling_enabled: on });
    return changed(on ? "Counting by Wi-Fi is on." : "Counting by Wi-Fi is off.");
  });
  const MAY_SEND = { counts: "sends how many people are in a room", attendance: "sends attendance", lists: "sends timetables and other lists", computing: "does heavy work for you" };
  onSubmit("sensorKeyForm", async (f, form) => {
    const k = await api(`/api/v1/connectors/${here()}/keys`, { method: "POST", body: JSON.stringify({ role: state.role, label: f.label, purpose: f.purpose }) });
    form.reset();
    await drawSensors();
    openDialog(`<h2>Key for ${esc(k.label)}</h2><p>Copy it now. For safety it is never shown again.</p><p><code class="secret">${esc(k.key)}</code></p>
      <p class="muted">A device with this key only ${esc(MAY_SEND[k.purpose])}. It sends the key along every time, in the header <code>X-Connector-Key</code>.</p>
      <div class="inline-actions"><button type="button" class="btn primary" data-act="copy" data-text="${esc(k.key)}">Copy the key</button><button type="button" class="btn" data-close>I have saved it</button></div>`, "Device key");
  });
  actions.endKey = async ({ id, label }) => {
    if (!await ask(`End the key ${label}?`, "The device that uses it cannot send anything any more, at once.", "End the key")) return undefined;
    await api(withRole(`/api/v1/connectors/${here()}/keys/${encodeURIComponent(id)}`), { method: "DELETE" });
    await drawSensors();
    return "The key no longer works.";
  };
  onSubmit("mapForm", async (f, form) => {
    const res = await send("POST", "/api/v1/connectors/wifi-snmp/mappings", f);
    form.elements.ap_id.value = "";
    await drawSensors();
    return `${res.ap_id} now counts for ${res.room_code}.`;
  });
  actions.collectorScript = () => download(`/api/v1/connectors/wifi-snmp/collector-script?tenant_id=${here()}`, "omnispace_collector.py");
  onSubmit("testReadingForm", async (f) => {
    const devices = Number(f.devices);
    const res = f.kind === "wifi"
      ? await api(`/api/v1/connectors/wifi-snmp/ingest?tenant_id=${here()}`, { method: "POST", body: JSON.stringify({ readings: [{ space_id: f.space_id, client_count: devices }] }) })
      : await api(`/api/v1/telemetry/webhook?tenant_id=${here()}`, { method: "POST", body: JSON.stringify({ space_id: f.space_id, anon_device_count: devices, active_session_mins: Number(f.minutes) }) });
    const room = res.room || res.updated?.[0]?.room_code;
    return changed(`Received. ${room} now shows as ${devices ? "in use" : "empty"}.`);
  });

  // ---- older records ------------------------------------------------------------------
  const COLUMNS = {
    schedules: [["title", "Class"], ["room", "Room"], ["start_time", "Start"], ["end_time", "End"], ["status", "Result"]],
    work_orders: [["ticket_id", "Ticket"], ["room", "Room"], ["description", "Problem"], ["created_at", "Reported"], ["resolved_at", "Repaired"]],
    gatepasses: [["visitor_badge_ref", "Visitor"], ["host_label", "Host"], ["checked_in_at", "In"], ["checked_out_at", "Out"], ["status", "Result"]],
    guest_tokens: [["label", "For"], ["created_at", "Made"], ["expires_at", "Expired"]],
  };
  const RESULT = { ACTIVE: "Took place", RELEASED_EARLY: "Ended early", RELEASED_GHOST: "Nobody came", CANCELLED: "Cancelled" };
  let older = { kind: "schedules", search: "", rows: [], next: null, total: 0 };

  async function loadOlder(before = "") {
    const page = await api(`/api/v1/records/${here()}/older?${new URLSearchParams({ kind: older.kind, search: older.search, before, limit: "50" })}`);
    older = { ...older, rows: before ? [...older.rows, ...page.records] : page.records, next: page.next, total: page.total };
    const columns = COLUMNS[older.kind];
    fill("olderRecords", older.rows.length ? `<p class="muted">${older.rows.length} of ${older.total}, newest first</p>
      <div class="table-wrap"><table class="table"><thead><tr>${columns.map(([, name]) => `<th>${name}</th>`).join("")}</tr></thead><tbody>${older.rows.map((r) => `<tr>${columns.map(([key]) => `<td>${esc(key === "title" ? r.title || r.course_or_dept_code : key === "status" ? RESULT[r[key]] || words(r[key]) : factText(r[key]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      ${older.next ? '<button type="button" class="btn" data-act="olderMore">Show more</button>' : ""}`
      : `<p class="muted">${older.search ? "Nothing matches." : "Nothing here yet. Finished records move here after one to three months."}</p>`);
  }
  onSubmit("olderForm", async (f) => { older = { ...older, kind: f.kind, search: f.search.trim() }; await loadOlder(); });
  actions.olderMore = () => loadOlder(older.next);
  actions.olderCsv = () => download(`/api/v1/records/${here()}/older.csv?kind=${encodeURIComponent($("olderForm").elements.kind.value)}`, "older-records.csv");

  // ---- who changed what -------------------------------------------------------------
  let audit = { search: "", lines: [], older: null };
  const ENDED = { done: "Done", refused: "Refused", downloaded: "Saved a list" };
  async function loadAudit(before = null) {
    const page = await api(`/api/v1/audit/${here()}?${new URLSearchParams({ search: audit.search, ...(before === null ? {} : { before }) })}`);
    audit = { ...audit, lines: before === null ? page.lines : [...audit.lines, ...page.lines], older: page.older };
    fill("auditLines", audit.lines.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>When</th><th>Who</th><th>Request</th><th>About</th><th>Result</th></tr></thead><tbody>${audit.lines.map((l) => `<tr><td>${esc(when(l.timestamp))}</td><td>${esc(l.who)}</td><td>${esc(l.did.replace("/api/v1/", "").replace(/\/?\{(target_)?tenant_id\}/, ""))}</td>
      <td>${esc([...Object.values(l.about), ...l.changed.map((c) => words(c))].join(", "))}</td><td>${esc(ENDED[l.result] || l.result)}</td></tr>`).join("")}</tbody></table></div>
      ${audit.older === null ? "" : '<button type="button" class="btn" data-act="auditMore">Show more</button>'}` : `<p class="muted">${audit.search ? "Nothing matches." : "Nothing here yet."}</p>`);
  }
  onSubmit("auditForm", async (f) => { audit = { ...audit, search: f.search.trim() }; await loadAudit(); });
  actions.auditMore = () => loadAudit(audit.older);
  actions.auditCsv = () => download(`/api/v1/audit/${here()}/list.csv`, "who-changed-what.csv");
  actions.auditCheck = async () => {
    const found = await api(`/api/v1/audit/${here()}/check`);
    showBox("auditResult", { html: `<p><strong>${found.fine ? `All ${plural(found.lines, "line")} are as they were written.` : found.problems.length ? "This list was changed outside OmniSpace." : "Nothing wrong was found, but not everything could be checked."}</strong></p>
      ${found.problems.length ? `<ul>${found.problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}${found.note ? `<p class="muted">${esc(found.note)}</p>` : ""}` });
  };

  async function drawKeep() {
    const { keep_days: days, titles } = await api(`/api/v1/records/${here()}/keep`);
    fillSelect($("olderForm").elements.kind, Object.entries(titles));
    fill("keepList", may("keepDays")
      ? Object.entries(titles).map(([k, title]) => `<label>${esc(title)}, days <input name="${esc(k)}" type="number" min="90" max="3650" value="${esc(days[k])}" required /></label>`).join("")
      : `<dl class="facts full">${Object.entries(titles).map(([k, title]) => `<dt>${esc(title)}</dt><dd>${plural(days[k], "day")}</dd>`).join("")}</dl>`);
  }
  onSubmit("keepForm", async (f) => {
    const wanted = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, Number(v)]));
    if (!await ask("Change how long records are kept?", "Records older than this are deleted for good, tonight and every night.", "Change it")) return undefined;
    await api(`/api/v1/records/${here()}/keep`, { method: "PUT", body: JSON.stringify({ tenant_id: state.tenantId, keep_days: wanted }) });
    return "Saved.";
  });

  // ---- messages ---------------------------------------------------------------------------
  const ABOUT = { AGENT_REPORT: "the operations agent found or solved something", CLASS_MOVED: "a class was moved (an email to its teacher alone)", SLA_BREACH_ESCALATION: "a repair is late", GHOST_ROOM_RELEASED: "a booked room looks empty or was freed", CLASS_NOT_CHECKED_IN: "nobody has checked in to a class (an email to its teacher alone)", GATEPASS_REQUESTED: "a visitor pass waits for approval", GATEPASS_APPROVED: "a visitor pass was approved", DATA_SOURCE_NEEDS_YOU: "a connected source needs you", CLOUD_BACKUP_FAILED: "the backup in your own cloud does not work" };
  const WAY = { webhook: "Slack, Teams or Discord", email: "Email", whatsapp: "WhatsApp", sse_in_app: "Only shown in OmniSpace", all: "All" };
  async function drawMessages() {
    const [c, log] = await Promise.all([api(withRole(`/api/v1/notifications/${here()}/config`)), api(withRole(`/api/v1/notifications/${here()}/log`))]);
    const form = $("s6NotifyConfigForm");
    if (!form.contains(document.activeElement)) {
      const f = form.elements;
      f.webhook_url.value = c.webhook.url;
      f.webhook_secret.placeholder = c.webhook.signing_secret ? "Saved. Leave empty to keep it" : "";
      f.smtp_host.value = c.email.smtp_host;
      f.smtp_port.value = c.email.smtp_port || 587;
      f.smtp_user.value = c.email.smtp_user;
      f.smtp_password.placeholder = c.email.smtp_password ? "Saved. Leave empty to keep it" : "";
      f.from_email.value = c.email.from_email;
      f.to_emails.value = c.email.to_emails.join(", ");
      f.whatsapp_url.value = c.whatsapp.api_url;
      f.whatsapp_recipient.value = c.whatsapp.recipient_id;
      f.whatsapp_token.placeholder = c.whatsapp.bearer_token ? "Saved. Leave empty to keep it" : "";
      fill("messageKinds", Object.entries(ABOUT).map(([k, text]) => `<label class="check"><input type="checkbox" name="about_${k}" ${c.enabled_events.includes(k) ? "checked" : ""} /> ${text}</label>`).join(""));
      form.querySelectorAll("input, button[type=submit]").forEach((el) => { el.disabled = !may("editMessages"); });
    }
    fill("messagesMissing", (c.missing || []).map((text) => `<li>${esc(text)}</li>`).join(""));
    const how = (m) => (m.deliveries || []).map((d) => `${WAY[d.channel] || words(d.channel)}: ${d.status === "FAILED" ? `did not arrive (${d.error || "no reason given"})` : d.status === "DELIVERED" ? "arrived" : "not sent out"}`).join(". ");
    fill("waitingMessages", log.waiting.length ? `<h3>${plural(log.waiting.length, "message is", "messages are")} waiting</h3><ul class="rows">${log.waiting.map((m) => `<li><div><strong>${esc(m.title)}</strong><div class="muted">${esc(m.message)}</div><div class="muted">Tried ${plural(m.tries, "time")}, next try ${esc(when(m.next_try_at))}. ${esc(how(m))}</div></div></li>`).join("")}</ul>` : "");
    fill("messageLog", log.dispatches.map((m) => `<li><div><strong>${esc(m.title)}</strong> <span class="muted">${esc(when(m.timestamp))}</span><div class="muted">${esc(m.message)}</div><div class="muted">${esc(how(m))}</div></div></li>`).join("") || '<li class="muted">No message yet.</li>');
  }
  onSubmit("s6NotifyConfigForm", async (f) => {
    const to = f.to_emails.split(",").map((s) => s.trim()).filter(Boolean);
    if (Boolean(f.smtp_host.trim()) !== Boolean(to.length)) throw new Error("For email, give both the mail server and who gets the messages.");
    await send("PUT", `/api/v1/notifications/${here()}/config`, {
      enabled: true, enabled_events: [...Object.keys(ABOUT).filter((k) => f[`about_${k}`]), "TEST_NOTIFICATION"],
      webhook: { enabled: Boolean(f.webhook_url.trim()), url: f.webhook_url.trim(), ...(f.webhook_secret ? { signing_secret: f.webhook_secret } : {}) },
      email: { enabled: Boolean(f.smtp_host.trim() && to.length), smtp_host: f.smtp_host.trim(), smtp_port: Number(f.smtp_port || 587), smtp_user: f.smtp_user.trim(), from_email: f.from_email.trim(), to_emails: to,
        ...(f.smtp_password ? { smtp_password: f.smtp_password } : {}) },
      whatsapp: { enabled: Boolean(f.whatsapp_url.trim()), api_url: f.whatsapp_url.trim(), recipient_id: f.whatsapp_recipient.trim(), ...(f.whatsapp_token ? { bearer_token: f.whatsapp_token } : {}) },
    });
    document.activeElement?.blur();
    for (const name of ["webhook_secret", "smtp_password", "whatsapp_token"]) $("s6NotifyConfigForm").elements[name].value = "";
    await drawMessages();
    return "Saved. Send a test message to be sure.";
  });
  actions.testMessage = async () => {
    const m = await send("POST", `/api/v1/notifications/${here()}/test`, { title: "Test message", message: "If you can read this, messages from OmniSpace arrive." });
    await drawMessages();
    const failed = m.deliveries.filter((d) => d.status === "FAILED");
    showBox("s6NotifyOutput", failed.length ? `It did not arrive by ${failed.map((d) => `${WAY[d.channel]} (${d.error})`).join(", ")}.`
      : m.deliveries.some((d) => d.status === "DELIVERED") ? "The test message arrived." : "No way to send messages is set up yet, so it was only shown here.", Boolean(failed.length));
  };

  // ---- settings ---------------------------------------------------------------------------------
  function drawSettings() {
    const org = state.data.active_org;
    settle("tierSelect", org.deployment_tier);
    settle("aiModeSelect", org.ai_copilot_mode);
    settle("aiStandIn", org.ai_stand_in || "NOBODY");
    const { local, services } = state.data.ai_copilot;
    const there = { LOCAL_LLM: local.configured, ...Object.fromEntries(services.map((s) => [s.choice, s.configured && org.deployment_tier !== "ON_PREM"])) };
    for (const id of ["aiModeSelect", "aiStandIn"]) for (const option of $(id).options) option.disabled = there[option.value] === false || (id === "aiStandIn" && option.value === org.ai_copilot_mode);
    $("aiStandIn").disabled = !(org.ai_copilot_mode in there);
    if ($("aiUsed").open) drawUsed().catch((err) => toast(err.message, true));
  }
  async function drawUsed() {
    if (!may("settings")) return;
    const u = await api(`/api/v1/organization/${here()}/language-models`);
    const n = (x) => Number(x).toLocaleString();
    if (document.activeElement !== $("aiCallsPerDay")) settle("aiCallsPerDay", u.calls_per_day);  // somebody is typing
    fill("aiUsedList", `<p class="muted">Today ${plural(u.left_today, "more question")} can go to a service outside. The last ${plural(u.days, "day")}:</p>${u.rows.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Service</th><th>For</th><th>Asked</th><th>No answer</th><th>Usual time</th><th>Tokens in and out</th><th>Cost, estimated</th></tr></thead><tbody>${u.rows.map((r) => `<tr><td>${esc(r.service)}<div class="muted small">${esc(r.model)}</div></td><td>${esc(r.task)}</td><td>${n(r.calls)}</td><td>${n(r.failed)}</td>
      <td>${r.usual_seconds === null ? "" : `${esc(r.usual_seconds)} s`}</td><td>${n(r.tokens_in)} / ${n(r.tokens_out)}</td><td>${r.cost_usd === null ? "No price is set" : `$${esc(r.cost_usd)}`}</td></tr>`).join("")}</tbody></table></div>` : '<p class="muted">No language model was asked.</p>'}`);
  }
  $("aiUsed").addEventListener("toggle", () => { if ($("aiUsed").open) drawUsed().catch((err) => toast(err.message, true)); });
  // What goes to a service outside, said before it does
  const goesOut = (el) => ask(`Let ${el.selectedOptions[0].textContent} answer?`, "Open questions about rooms, and overviews to be put into words, then go to this service on the internet, together with the list of rooms and whether they are free. A question with any word that may be a name, an illness or a number of a person stays on this server. Attendance and your documents are never sent. Descriptions and pictures of buildings are sent as they are when you make a plan, so leave names of people out of them.", "Allow it");
  const isOutside = (choice) => state.data.ai_copilot.services.some((s) => s.choice === choice);
  onChange("tierSelect", async (tier, el) => {
    if (!await ask(`Change hosting to: ${el.selectedOptions[0].textContent}?`, "This only tells OmniSpace where it runs, and which services it may use. It moves no data.", "Change it")) { settle("tierSelect", state.data.active_org.deployment_tier); return undefined; }
    await send("PATCH", "/api/v1/organization/settings", { deployment_tier: tier });
    return changed("Saved.");
  });
  onChange("aiModeSelect", async (mode, el) => {
    if (isOutside(mode) && !await goesOut(el)) { settle("aiModeSelect", state.data.active_org.ai_copilot_mode); return undefined; }
    await send("PATCH", "/api/v1/organization/settings", { ai_copilot_mode: mode, ...(state.data.active_org.ai_stand_in === mode ? { ai_stand_in: "NOBODY" } : {}) });
    return changed("Saved.");
  });
  onChange("aiStandIn", async (choice, el) => {
    if (isOutside(choice) && !await goesOut(el)) { settle("aiStandIn", state.data.active_org.ai_stand_in || "NOBODY"); return undefined; }
    await send("PATCH", "/api/v1/organization/settings", { ai_stand_in: choice });
    return changed("Saved.");
  });
  onSubmit("aiLimitForm", async (f) => {
    await send("PATCH", "/api/v1/organization/settings", { ai_calls_per_day: Number(f.ai_calls_per_day) });
    document.activeElement?.blur();
    await drawUsed();
    return "Saved.";
  });

  // ---- encryption, storage, moving ------------------------------------------------------------------
  async function drawVault() {
    const [vault, storage] = await Promise.all([api(withRole(`/api/v1/vault/${here()}/status`)), api(withRole(`/api/v1/storage/${here()}/connections`))]);
    fill("ovVaultSummary", `<p>Your data is encrypted with a key of its own, which this server protects. It is version ${esc(vault.key_version)}, made ${esc(when(vault.rotated_at))}.</p>
      <p class="muted">Keys kept at AWS, Azure, Google or HashiCorp are not possible yet.</p>`);
    const NAMES = { AWS: "Amazon", AZURE: "Microsoft Azure", GCP: "Google Cloud", S3_COMPATIBLE: "S3-compatible", ON_PREMISE: "Own server" };
    const good = (s) => ["HEALTHY", "ACTIVE"].includes(s);
    fill("ovStorageList", storage.connections.map((c) => `<li><div><strong>${esc(c.name)}</strong> <span class="badge ${good(c.status) ? "AVAILABLE" : /FAIL|UNREACH/.test(c.status) ? "MAINTENANCE_ACTIVE" : "WARNING"}">${good(c.status) ? "Works" : /FAIL|UNREACH/.test(c.status) ? "Does not work" : "Not tested"}</span>
      <div class="muted">${esc([NAMES[c.provider] || c.provider, c.bucket_or_container].filter(Boolean).join(" · "))}${c.backups?.on ? ` · Backup every day, last ${esc(when(c.backups.last_at))}` : ""}</div>
      ${c.backups?.problem ? `<p class="result is-error">${esc(c.backups.problem)} OmniSpace tries again every hour.</p>` : ""}</div>
      ${may("editVault") ? `<div class="inline-actions">${["AWS", "S3_COMPATIBLE", "GCP", "AZURE"].includes(c.provider) ? `<button type="button" class="btn small" data-act="cloudBackups" data-id="${esc(c.connection_id)}" data-on="${c.backups?.on ? "" : "yes"}">${c.backups?.on ? "No more backups here" : "Keep a backup here every day"}</button>` : ""}<button type="button" class="btn small" data-act="testStorage" data-id="${esc(c.connection_id)}">Test</button>
      <button type="button" class="btn small danger" data-act="removeStorage" data-id="${esc(c.connection_id)}" data-name="${esc(c.name)}">Remove</button></div>` : ""}</li>`).join("") || '<li class="muted">None. Files are kept with OmniSpace.</li>');
  }
  actions.newKey = async () => {
    if (!await ask("Make a new encryption key?", "New data is encrypted with it. Everything saved before stays readable.", "Make a new key")) return undefined;
    await api(withRole(`/api/v1/vault/${here()}/rotate-key`), { method: "POST" });
    await drawVault();
    return "The new key is in use.";
  };
  actions.saveBackup = async () => {
    const file = await api(withRole(`/api/v1/vault/${here()}/backup`), { method: "POST" });
    const name = `omnispace-backup-${state.tenantId}-${campusParts().date}.json`;
    saveFile(JSON.stringify(file), name);
    showBox("ovVaultOutput", `Saved ${name}: ${file.record_count} records, encrypted. Only this OmniSpace server can open it.`);
  };
  onSubmit("ovAddStorageForm", async (f, form) => {
    const place = { AWS: "region", S3_COMPATIBLE: "region", AZURE: "storage_account", GCP: "project_id" }[f.provider];
    const [id, secret, session] = [f.aws_access_key_id.trim(), f.aws_secret_access_key.trim(), f.aws_session_token.trim()];
    await send("POST", `/api/v1/storage/${here()}/connections`, {
      name: f.name, provider: f.provider, storage_scope: f.provider === "ON_PREMISE" ? "ON_PREMISE" : "ORG_CLOUD", bucket_or_container: f.bucket_or_container,
      ...(place ? { [place]: f.region_or_acct } : {}), endpoint_url: f.endpoint_url, auth_mode: session ? "IAM_ROLE_STS" : id ? "SCOPED_ACCESS_KEYS" : "",
      credentials: id || secret || session ? { access_key_id: id, secret_access_key: secret, ...(session ? { session_token: session } : {}) } : null,
    });
    form.reset();
    await drawVault();
    return `${f.name} is saved. Test it now.`;
  });
  actions.testStorage = async ({ id }) => {
    const r = await api(withRole(`/api/v1/storage/${here()}/connections/${encodeURIComponent(id)}/test`), { method: "POST" });
    await drawVault();
    const works = r.status === "HEALTHY";
    showBox("ovStorageOutput", works ? `The storage answers, the connection works.${r.credential_type === "STATIC_ACCESS_KEY" ? " Its key never expires. A key that is good for a short time is safer." : ""}`
      : r.credential_type === "NONE" ? "This connection has no key, so it cannot be tested. Remove it, and connect the storage again with an access key."
        : r.verification_mode === "CMEK_ONLY_NO_LIVE_PROBE" ? "The connection is saved and encrypted. OmniSpace cannot test this provider yet, only Amazon and S3-compatible storage."
          : `The storage ${r.status === "UNREACHABLE" ? "did not answer" : "did not accept the connection"}. ${r.detail}`, !works);
  };
  actions.cloudBackups = async ({ id, on }) => {
    if (!on && !await ask("Stop the backups in your own cloud?", "The copies that are already there stay, and their key still opens them.", "Stop them")) return undefined;
    const r = await send("POST", `/api/v1/storage/${here()}/connections/${encodeURIComponent(id)}/backups`, { on: Boolean(on) });
    await drawVault();
    if (!r.on) return "Stopped.";
    showBox("ovStorageOutput", { html: `<p><strong>The first backup is there.</strong> ${plural(r.records, "record")}, in ${esc(r.name)}. From now on one is made every day.</p>
      <p>This key opens them, and is shown only now. Keep it safe: nobody can open the backups without it, not even OmniSpace.</p><p><code class="secret">${esc(r.key)}</code></p>
      <button type="button" class="btn primary" data-act="copy" data-text="${esc(r.key)}">Copy the key</button>` });
    return undefined;
  };
  actions.removeStorage = async ({ id, name }) => {
    if (!await ask(`Remove the connection ${name}?`, "Files that are there stay there, but OmniSpace can no longer open them.", "Remove")) return undefined;
    await api(withRole(`/api/v1/storage/${here()}/connections/${encodeURIComponent(id)}`), { method: "DELETE" });
    $("ovStorageOutput").classList.add("hidden");
    await drawVault();
    return `${name} is removed.`;
  };
  onSubmit("moveForm", async (f) => {
    const res = await send("POST", "/api/v1/migration/snapshot", { target_tier: f.target_tier });
    const name = `omnispace-move-${state.tenantId}-${res.snapshot_id}.json`;
    saveFile(JSON.stringify(res.file), name);
    const s = res.summary;
    showBox("migrationOutput", { html: `<p><strong>Saved ${esc(name)}.</strong> This key opens it, and is shown only now:</p><p><code class="secret">${esc(res.move_key)}</code></p>
      <button type="button" class="btn primary" data-act="copy" data-text="${esc(res.move_key)}">Copy the key</button>
      <p>In the file: ${plural(s.rooms, "room")}, ${plural(s.classes, "class", "classes")}, ${plural(s.equipment, "piece")} of equipment, ${plural(s.accounts, "account")}, ${plural(s.records, "record")} in all.</p>
      <ol>${res.steps.map((step) => `<li>${esc(step)}</li>`).join("")}</ol>` });
  });

  // ---- the report on empty rooms ------------------------------------------------------------------------
  onSubmit("spotCheckForm", async (f) => {
    const empty = f.found === "empty";
    await send("POST", "/api/v1/pilot/spot-check", { space_id: f.space_id, manual_spot_check_empty: empty, wasted_hours_recovered: Number(f.hours || 0) });
    return "Written down. It counts in the report.";
  });
  actions.emptyRoomReport = async () => {
    const r = await api(`/api/v1/pilot/audit-report?tenant_id=${here()}`);
    const share = (pct, known) => (known ? `${pct}%` : "Not known yet");
    const freed = r.rooms_freed ? `<p>In the last month ${plural(r.rooms_freed, "room")} ${r.rooms_freed === 1 ? "was" : "were"} freed automatically. In ${plural(r.freed_by_mistake, "case")} the class was there after all and took its room back.</p>` : "";
    showBox("pilotOutput", { html: freed + (r.spot_checks_logged ? `<p><strong>${esc(r.wasted_room_hours_recovered)} room hours</strong> could be used again.</p>
      <dl class="facts"><dt>Visits written down</dt><dd>${esc(r.spot_checks_logged)}</dd><dt>OmniSpace said empty, and it was</dt><dd>${esc(r.true_positives)}</dd><dt>OmniSpace said empty, but it was not</dt><dd>${esc(r.false_positives)}</dd>
      <dt>Right when it says empty</dt><dd>${esc(share(r.precision_pct, r.true_positives + r.false_positives))}</dd><dt>Empty rooms it finds</dt><dd>${esc(share(r.recall_pct, r.true_positives))}</dd></dl>
      <p>${r.promotion_gate_passed ? "This is good enough to free empty rooms automatically." : "Keep checking by hand before you let it free rooms automatically."}</p>`
      : "<p>No visits have been written down yet. Go past some booked rooms, and write down here whether they were empty.</p>") });
  };

  // ---- the whole platform: backups --------------------------------------------------------------------------
  async function drawBackups() {
    const { snapshots } = await api(`/api/v1/ops/db-snapshots?role=${encodeURIComponent(state.role)}`);
    fill("backupList", snapshots.slice(0, 20).map((s) => `<li><div><strong>${esc(when(s.created_at))}</strong><div class="muted">${esc([s.record_count !== undefined && plural(s.record_count, "record"), s.snapshot_id].filter(Boolean).join(" · "))}</div></div>
      <button type="button" class="btn small" data-act="checkBackup" data-id="${esc(s.snapshot_id)}">Try to restore it</button></li>`).join("") || '<li class="muted">No backup has been made yet.</li>');
  }
  const post = (path, body = {}) => api(path, { method: "POST", body: JSON.stringify({ role: state.role, ...body }) });
  actions.makeBackup = async () => {
    const s = await post("/api/v1/ops/db-snapshot", { label: "by hand" });
    showBox("s6BackupOutput", `Backup made: ${s.snapshot_id}.`);
    await drawBackups();
  };
  actions.checkBackup = async ({ id }) => {
    const r = await post("/api/v1/ops/db-verify-restore", id ? { snapshot_id: id } : {});
    showBox("s6BackupOutput", r.verified ? `The backup ${r.snapshot_id} was restored into a test database and is complete.` : "This backup could not be restored.", !r.verified);
  };
  actions.securityStatus = async () => {
    const s = await api("/api/v1/ops/security-status");
    const rows = [
      ["Requests a minute, for one person", s.rate_limiting.enabled ? `${s.rate_limiting.default_rpm} to look, ${s.rate_limiting.write_rpm} to change, ${s.rate_limiting.auth_rpm} to sign in` : "No limit"],
      ["Your network address, as this server sees it", `${s.your_address.taken}${s.your_address.passed_on.length ? ` (it was given: ${s.your_address.passed_on.join(", ")})` : ""}. If this is not your own, TRUSTED_PROXY_HOPS is wrong.`],
      ["Signing out ends the session at once", s.jwt_refresh_and_revocation],
      ["Database", s.persistence.backend],
      ["Institutions are kept apart in the database", s.rls_role_audit.note || s.rls_role_audit.safe],
      ["Licence of an own server", `${s.license.key_pinned ? "checked with the built-in key" : "no key built in"}, last check: ${words(s.license.last_validation_status).toLowerCase()}`],
      ["Websites that may use this server", s.cors_allowed_origins.join(", ")],
      ["Protection in the browser", s.security_headers.join(", ")],
    ];
    showBox("s6BackupOutput", { html: `<dl class="facts">${rows.map(([name, value]) => `<dt>${name}</dt><dd>${esc(factText(value))}</dd>`).join("")}</dl>` });
  };

  sections["tab-telemetry"] = drawSensors;
  sections["tab-devops"] = () => {
    const open = Boolean(state.data);
    if (open) { drawSettings(); fillSelect("spotRoom", roomOptions()); }
    return Promise.all([
      open && window.drawParts(),
      open && may("olderRecords") && drawKeep().then(() => (older.rows.length ? null : loadOlder())),
      open && may("auditTrail") && loadAudit(),
      open && may("messages") && drawMessages(),
      open && may("vault") && drawVault(),
      open && may("buildingModel") && window.buildingModel.load(),
      may("platform") && drawBackups(),
    ]);
  };
  document.addEventListener("institution-changed", () => {
    older = { kind: "schedules", search: "", rows: [], next: null, total: 0 };
    audit = { search: "", lines: [], older: null };
  });
})();
