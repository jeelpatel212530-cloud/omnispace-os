/*
 * Our institution: about us and links, who works here, reading materials, tasks, and everybody's own private notes.
 */
(() => {
  const TAB = "tab-org-vault";
  const ws = () => `/api/v1/org-workspace/${here()}`;
  const LINKS = { linkedin: "LinkedIn", instagram: "Instagram", youtube: "YouTube", twitter_x: "X", facebook: "Facebook", github: "GitHub" };
  const PRIORITY = { LOW: "Low", MEDIUM: "Normal", HIGH: "High", CRITICAL: "Critical", URGENT: "Urgent" };
  let stages = [];

  async function draw() {
    const [bundle, profile, directory, notes] = await Promise.all([
      api(withRole(ws())), api(withRole(`/api/v1/org-profile/${here()}`)),
      api(`/api/auth/directory?tenant_id=${here()}`),
      may("myFiles") ? api(withRole(`/api/v1/storage/${here()}/personal-vault?owner_id=me&requester_id=me`)) : { items: [] },
    ]);
    window.drawComputers().catch((err) => toast(err.message, true));
    window.festiveEdit.ours()?.catch((err) => toast(err.message, true));
    drawProfile(profile);
    drawDirectory(directory.members);
    drawMaterials(bundle.reading_materials);
    drawTasks(bundle.tasks, bundle.workflow_schema);
    fill("ovPersonalVaultList", notes.items.map((n) => `<li><div><strong>${esc(n.title)}</strong><div class="note-text">${esc(n.content)}</div></div><span class="badge plain">${esc(words(n.category))}</span></li>`).join("") || '<li class="muted">You have no notes yet.</li>');
  }

  // ---- about us --------------------------------------------------------------
  function drawProfile(p) {
    const links = [[p.website_url, "Website"], ...(p.whatsapp_links || []).map((w) => [w.url, `WhatsApp: ${w.label}`]), ...Object.entries(LINKS).map(([k, name]) => [p.social_links?.[k], name])].filter(([url]) => url);
    fill("ovProfilePreview", `<h2>${esc(p.display_name)}</h2>${p.tagline ? `<p class="muted">${esc(p.tagline)}</p>` : ""}${p.about_summary ? `<p>${esc(p.about_summary)}</p>` : ""}
      ${links.length ? `<p>${links.map(([url, name]) => `<a href="${esc(safeUrl(url))}" target="_blank" rel="noopener">${esc(name)}</a>`).join(" · ")}</p>` : ""}`);
    const form = $("ovOrgProfileForm");
    if (form.contains(document.activeElement)) return; // somebody is typing in it
    const f = form.elements;
    Object.assign(f.display_name, { value: p.display_name || "" });
    f.tagline.value = p.tagline || "";
    f.about_summary.value = p.about_summary || "";
    f.website_url.value = p.website_url || "";
    f.wa_label.value = p.whatsapp_links?.[0]?.label || "";
    f.wa_url.value = p.whatsapp_links?.[0]?.url || "";
    Object.keys(LINKS).forEach((k) => { f[k].value = p.social_links?.[k] || ""; });
  }
  onSubmit("ovOrgProfileForm", async (f) => {
    if (Boolean(f.wa_label.trim()) !== Boolean(f.wa_url.trim())) throw new Error("Give both the name and the link of the WhatsApp group, or neither.");
    await send("PUT", `/api/v1/org-profile/${here()}`, {
      display_name: f.display_name, tagline: f.tagline, about_summary: f.about_summary, website_url: f.website_url,
      whatsapp_links: f.wa_url.trim() ? [{ label: f.wa_label.trim(), url: f.wa_url.trim(), audience: "All Members" }] : [],
      social_links: Object.fromEntries(Object.keys(LINKS).map((k) => [k, f[k]])),
    });
    document.activeElement?.blur();
    await draw();
    return "Saved. Everybody in your institution sees it.";
  });

  // ---- who works here ------------------------------------------------------------
  function drawDirectory(people) {
    fill("orgDirectory", people.map((m) => `<li><div><strong>${esc(m.name)}</strong>${m.is_self ? " (you)" : ""}${m.email ? `<div class="muted">${esc(m.email)}</div>` : ""}</div>
      ${m.show_role_publicly === false ? '<span class="badge plain">role hidden</span>' : formatRoleBadge(m.role)}</li>`).join("") || '<li class="muted">Nobody shows their role yet.</li>');
    $("roleVisibilityWrap").classList.toggle("hidden", !state.authUser);
    settle("myRoleVisibilityToggle", state.authUser?.show_role_publicly !== false);
  }
  onChange("myRoleVisibilityToggle", async (on) => {
    await api("/api/auth/me/visibility", { method: "PATCH", body: JSON.stringify({ show_role_publicly: on }) });
    state.authUser.show_role_publicly = on;
    await draw();
    return on ? "Others can see your role." : "Your role is hidden from others.";
  });

  // ---- reading materials ------------------------------------------------------------
  const WHERE = { ON_PREMISE: () => "on our own server", PERSONAL: (m) => `ask ${m.uploaded_by} for it` };
  function drawMaterials(items) {
    fill("ovMaterialsList", items.map((m) => `<li><div><strong>${/^https?:/i.test(m.resource_url || "") ? `<a href="${esc(safeUrl(m.resource_url))}" target="_blank" rel="noopener">${esc(m.title)}</a>` : esc(m.title)}</strong>
      <div class="muted">${esc([words(m.category), m.discipline, m.summary, /^https?:/i.test(m.resource_url || "") ? "" : m.resource_url, WHERE[m.storage_target]?.(m)].filter(Boolean).join(" · "))}</div></div>
      ${may("removeMaterial") ? `<button type="button" class="btn small danger" data-act="removeMaterial" data-id="${esc(m.material_id)}" data-title="${esc(m.title)}">Remove</button>` : ""}</li>`).join("") || '<li class="muted">Nothing here yet.</li>');
  }
  onSubmit("ovAddMaterialForm", async (f, form) => {
    await send("POST", `${ws()}/materials`, { ...f, uploaded_by: state.authUser?.name || "" });
    form.reset();
    await draw();
    return `${f.title} is added.`;
  });
  actions.removeMaterial = async ({ id, title }) => {
    if (!await ask(`Remove ${title}?`, "Nobody can open it here any more.", "Remove")) return undefined;
    await api(withRole(`${ws()}/materials/${encodeURIComponent(id)}`), { method: "DELETE" });
    await draw();
    return `${title} is removed.`;
  };

  // ---- tasks -----------------------------------------------------------------------------
  function drawTasks(tasks, schema) {
    stages = schema.stages || [];
    if (document.activeElement !== $("ovWorkflowStagesInput")) $("ovWorkflowStagesInput").value = stages.join(", ");
    fill("ovTasksList", tasks.map((t) => {
      const late = /^\d{4}-\d\d-\d\d$/.test(t.due_date) && t.due_date < campusParts().date && t.stage !== stages.at(-1);
      return `<li><div><strong>${esc(t.title)}</strong> ${["HIGH", "CRITICAL", "URGENT"].includes(t.priority) ? `<span class="badge WARNING">${esc(PRIORITY[t.priority])}</span>` : ""}
        <div class="muted">${esc([words(t.item_type), t.assignee && t.assignee !== "Unassigned" && `for ${t.assignee}`, t.due_date && `${late ? "was due" : "due"} ${/^\d{4}-\d\d-\d\d$/.test(t.due_date) ? dayName(t.due_date) : t.due_date}`, t.custom_values?.note].filter(Boolean).join(" · "))}</div></div>
        ${may("addMaterial") ? `<div><label class="sr-only" for="stage-${esc(t.task_id)}">Stage of ${esc(t.title)}</label><select id="stage-${esc(t.task_id)}" data-task="${esc(t.task_id)}">${stages.map((s) => `<option ${s === t.stage ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></div>`
          : `<span class="badge plain">${esc(t.stage)}</span>`}</li>`;
    }).join("") || '<li class="muted">No tasks yet.</li>');
  }
  $("ovTasksList").addEventListener("change", async (e) => {
    if (!e.target.dataset.task) return;
    try {
      await send("PATCH", `${ws()}/tasks/${encodeURIComponent(e.target.dataset.task)}`, { stage: e.target.value });
      toast(`Moved to ${e.target.value}.`);
      await draw();
    } catch (err) { toast(err.message, true); }
  });
  onSubmit("ovAddTaskForm", async (f, form) => {
    const { note, ...task } = f;
    await send("POST", `${ws()}/tasks`, { ...task, custom_values: note ? { note } : {}, created_by: state.authUser?.name || "" });
    form.reset();
    await draw();
    return `${f.title} is added.`;
  });
  onSubmit("stagesForm", async (f) => {
    const wanted = f.stages.split(",").map((s) => s.trim()).filter(Boolean);
    if (!wanted.length) throw new Error("Give at least one stage.");
    await send("PUT", `${ws()}/workflow-schema`, { stages: wanted });
    await draw();
    return "Saved.";
  });

  // ---- my notes ------------------------------------------------------------------------------
  onSubmit("ovAddPersonalForm", async (f, form) => {
    await send("POST", `/api/v1/storage/${here()}/personal-vault`, { ...f, owner_id: "me", requester_id: "me" });
    form.reset();
    await draw();
    return "Saved. Only you can see it.";
  });

  sections[TAB] = draw;
})();
