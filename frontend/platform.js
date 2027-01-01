/*
 * For the platform's own team: the institutions, making a new one, and the people who run the platform.
 * An institution's data stays closed here until its admin allows it (platform_access.js).
 */
(() => {
  const ACCESS = {
    OPEN: ["Open to you", "AVAILABLE"], SAMPLE: ["Demo, no real people", "plain"], PENDING: ["You asked, waiting for its admin", "WARNING"],
    REFUSED: ["Its admin refused", "MAINTENANCE_ACTIVE"], CLOSED: ["Closed to you", "plain"],
  };
  const HOSTING = { SAAS: "our cloud", BYOC: "their own cloud", ON_PREM: "their own server" };
  const q = () => `role=${encodeURIComponent(state.role)}`;
  const status = (s) => (s === "ACTIVE" ? "" : '<span class="badge WARNING">Suspended</span>');

  /** All institutions. The owner has an overview; a platform admin finds the list in the demo institution they belong to. */
  async function loadInstitutions() {
    const dash = may("platformOwner") ? await api(`/api/v1/governance/master-owner/dashboard?${q()}`) : null;
    state.institutions = dash ? dash.organisation_registry : (await api(`/api/v1/state?classes=false&tenant_id=${encodeURIComponent(state.authUser?.tenant_id || state.tenantId)}`)).organizations;
    renderInstitutionName();
    return dash;
  }

  async function draw() {
    window.festiveEdit.site()?.catch((err) => toast(err.message, true));
    const [control, dash] = await Promise.all([api(`/api/v1/governance/personal-control?${q()}`), loadInstitutions()]);
    fill("govOrgRegistryList", state.institutions.map((o) => {
      const [text, look] = ACCESS[o.your_access] || [];
      const open = !o.your_access || ["OPEN", "SAMPLE"].includes(o.your_access);
      return `<li><div><strong>${esc(o.name)}</strong> ${text ? `<span class="badge ${look}">${text}</span>` : ""}<div class="muted">On ${esc(HOSTING[o.deployment_tier] || o.deployment_tier)}</div></div>
        <button type="button" class="btn ${open ? "primary" : ""}" data-act="chooseInstitution" data-id="${esc(o.tenant_id)}">${open ? "Open" : "Ask for access"}</button>
        ${may("platformOwner") ? `<button type="button" class="btn small" data-act="institutionPlan" data-id="${esc(o.tenant_id)}" data-name="${esc(o.name)}">Plan and limits</button>` : ""}</li>`;
    }).join("") || '<li class="muted">No institution yet. Create the first one.</li>');

    const buttons = (kind, id, active, name) => `<div class="inline-actions"><button type="button" class="btn small" data-act="${kind}Status" data-id="${esc(id)}" data-name="${esc(name)}" data-to="${active ? "SUSPENDED" : "ACTIVE"}">${active ? "Suspend" : "Let back in"}</button>
      <button type="button" class="btn small danger" data-act="${kind}Remove" data-id="${esc(id)}" data-name="${esc(name)}">Remove</button></div>`;
    fill("personalMasterAdminList", control.master_admins.map((m) => `<li><div><strong>${esc(m.display_name)}</strong> ${status(m.status)}<div class="muted">${esc([m.title.replace(/^Chosen Master Admin — /, ""), m.email].filter(Boolean).join(" · "))}</div></div>
      ${may("platformOwner") ? buttons("teamAdmin", m.master_admin_id, m.status === "ACTIVE", m.display_name) : ""}</li>`).join("") || '<li class="muted">Nobody yet.</li>');
    const admins = dash ? dash.platform_admins : control.lower_admins;
    fill("personalLowerAdminList", admins.map((a) => `<li><div><strong>${esc(a.display_name)}</strong> ${formatRoleBadge(a.admin_type)} ${status(a.status)}
      <div class="muted">${esc([a.org_name, a.deployment_scope, a.email && !a.email.startsWith("Private") && a.email, a.phone && !a.phone.startsWith("Private") && a.phone].filter(Boolean).join(" · "))}</div></div>
      ${buttons("orgAdmin", a.admin_id, a.status === "ACTIVE", a.display_name)}</li>`).join("") || '<li class="muted">Nobody yet.</li>');
    fillSelect("lowerAdminOrg", state.institutions.map((o) => [o.tenant_id, o.name]));
    fill("govProviderTeamList", (dash?.service_provider_team || []).map((p) => `<li><div><strong>${esc(inPlainWords(p.display_name))}</strong><div class="muted">${esc(p.title.replace(/^Chosen Master Admin — /, ""))}</div></div></li>`).join(""));
    fill("govPlatformAuditList", (dash?.platform_audit_log || []).slice(0, 40).map((e) => `<li><span>${esc(inPlainWords(e.summary))}</span>${e.timestamp ? ` <span class="muted">${esc(when(e.timestamp))}</span>` : ""}</li>`).join(""));
    settle("masterRoleSwitchToggle", state.roleSwitch.enabled);
    drawEmblems();
  }

  actions.chooseInstitution = async ({ id }) => {
    await chooseInstitution(id);
    if (state.data) openSection("tab-command");
  };

  onSubmit("ovProvisionOrgForm", async (f, form) => {
    const same = (state.institutions || []).some((o) => o.name.trim().toLowerCase() === f.name.trim().toLowerCase());
    if (same && !await ask(`Create a second institution called ${f.name.trim()}?`, "There already is one with this name.", "Create another one")) return undefined;
    const res = await api("/api/v1/orgs/provision", {
      method: "POST", body: JSON.stringify({ ...f, campus_name: f.campus_name || null }),
    });
    form.reset();
    await draw();
    return `${res.organization.name} is created. ${f.admin_email} can sign in now and is its first admin. Its data is closed to you until they allow it.`;
  });

  // ---- people who run the platform ---------------------------------------------
  const change = async (path, method, body, done) => { await api(path, { method, body: body && JSON.stringify({ role: state.role, ...body }) }); await draw(); return done; };
  onSubmit("personalAddMasterAdminForm", async (f, form) => {
    const done = await change("/api/v1/governance/master-admins", "POST", { ...f, title: f.title || "Platform admin" }, `${f.display_name} is a platform admin now.`);
    form.reset();
    return done;
  });
  onSubmit("personalAddLowerAdminForm", async (f, form) => {
    const done = await change("/api/v1/governance/platform-admins", "POST", { ...f, share_email_with_owner: false, share_contact_with_owner: false }, `${f.display_name} is appointed. Their contact details stay private until they share them.`);
    form.reset();
    return done;
  });
  onSubmit("govAddProviderForm", async (f, form) => {
    const done = await change("/api/v1/governance/service-provider-team", "POST", f, `${f.display_name} is on the team list.`);
    form.reset();
    return done;
  });
  const statusChange = (path) => async ({ id, name, to }) => {
    if (to === "SUSPENDED" && !await ask(`Suspend ${name}?`, "They cannot use their admin rights until you let them back in.", "Suspend")) return undefined;
    return change(`${path}/${encodeURIComponent(id)}/status`, "PATCH", { status: to }, `${name} is ${to === "ACTIVE" ? "back in" : "suspended"}.`);
  };
  const removal = (path) => async ({ id, name }) => {
    if (!await ask(`Remove ${name}?`, "They lose their admin rights at once.", "Remove")) return undefined;
    return change(`${path}/${encodeURIComponent(id)}?${q()}`, "DELETE", null, `${name} is removed.`);
  };
  actions.teamAdminStatus = statusChange("/api/v1/governance/master-admins");
  actions.teamAdminRemove = removal("/api/v1/governance/master-admins");
  actions.orgAdminStatus = statusChange("/api/v1/governance/platform-admins");
  actions.orgAdminRemove = removal("/api/v1/governance/platform-admins");

  onChange("masterRoleSwitchToggle", async (on) => {
    const res = await api("/api/auth/me/role-switch", { method: "PATCH", body: JSON.stringify({ enabled: on }) });
    state.roleSwitch = res.role_switch;
    if (!on) state.role = state.authUser.role;
    renderRoleSelect();
    await findAccess();
    applyRoles();
    return on ? "You can now choose a role under your name, to see a demo institution as somebody else." : "You see the app as yourself again.";
  });

  // ---- the emblems beside the roles ----------------------------------------------
  function drawEmblems() {
    fill("govBadgeGallery", Object.values(state.roleBadges).map((b) => `<li><img src="${esc(safeUrl(b.logo_url))}" alt="" width="40" height="40" /><div><strong>${esc(roleName(b.role))}</strong><div class="muted">${esc(b.emblem_name)}</div></div></li>`).join(""));
    fillSelect("govBadgeTargetSelect", (may("platformOwner") ? ["MASTER_OWNER", "MASTER_ADMIN"] : ["MASTER_ADMIN"]).map((r) => [r, roleName(r)]));
  }
  onSubmit("emblemForm", async (f, form) => {
    const file = $("govBadgeFileInput").files[0];
    if (file && file.size > 240 * 1024) throw new Error("Choose a picture smaller than 240 KB.");
    const picture = file ? await readFile(file, "readAsDataURL") : f.logo_url.trim();
    if (!picture) throw new Error("Choose a picture, or give its web address.");
    state.roleBadges[f.target] = await api(`/api/v1/governance/badges/${encodeURIComponent(f.target)}`, {
      method: "PATCH", body: JSON.stringify({ role: state.role, logo_url: picture, emblem_name: f.emblem_name.trim() || null }),
    });
    form.reset();
    renderAccount();
    drawEmblems();
    return "The emblem is changed.";
  });
  actions.emblemReset = async () => {
    const target = $("govBadgeTargetSelect").value;
    if (!await ask(`Put back the first emblem of ${roleName(target)}?`, "", "Put it back")) return undefined;
    state.roleBadges[target] = await api(`/api/v1/governance/badges/${encodeURIComponent(target)}/reset?${q()}`, { method: "POST" });
    renderAccount();
    drawEmblems();
    return "The first emblem is back.";
  };

  // ---- an institution's platform or on-premise administrator: their own contact details -----
  let own = null;
  async function drawOwnPrivacy() {
    const list = own ? [own] : (await api("/api/v1/governance/personal-control?role=MASTER_OWNER").catch(() => ({ lower_admins: [] }))).lower_admins;
    own = list.find((a) => a.org_id === state.tenantId && a.admin_type === state.role) || null;
    if (!own) return say($("adminPrivacyForm"), "Your administrator profile was not found. The platform owner can make one.", true);
    const p = await api(`/api/v1/governance/platform-admins/${encodeURIComponent(own.admin_id)}/self-privacy?${q()}`);
    const f = $("adminPrivacyForm").elements;
    f.email.value = p.email || "";
    f.phone.value = p.phone || "";
    f.residential_address.value = p.residential_address || "";
    f.share_email.checked = p.share_email_with_owner;
    f.share_phone.checked = p.share_contact_with_owner;
    return undefined;
  }
  onSubmit("adminPrivacyForm", async (f) => {
    if (!own) throw new Error("Your administrator profile was not found.");
    await api(`/api/v1/governance/platform-admins/${encodeURIComponent(own.admin_id)}/privacy`, { method: "PATCH", body: JSON.stringify({
      role: state.role, email: f.email, phone: f.phone, residential_address: f.residential_address, share_email_with_owner: Boolean(f.share_email), share_contact_with_owner: Boolean(f.share_phone),
    }) });
    return "Saved. Your home address is never shown to the platform owner.";
  });

  window.platformPage = { draw, drawOwnPrivacy, loadInstitutions };
})();
