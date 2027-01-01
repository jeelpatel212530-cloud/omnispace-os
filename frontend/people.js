/*
 * People and permissions, for the institution's admin: members and their roles, the institution's own extra roles,
 * and what somebody may do in the end. Whoever only helps with the people sees the list and can invite and remove.
 */
(() => {
  const TAB = "tab-governance";
  const org = () => `/api/v1/governance/org/${here()}`;
  const memberRoles = () => (may("people") ? ["CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"] : ["INSTRUCTOR", "STANDARD_USER"]);
  let members = [];
  const permissionNames = (keys) => keys.map((key) => roles.data.permission_catalog.find((p) => p.key === key)?.label || words(key)).join(", ");
  const ROLE_CHANGES = { // what is in the history of the extra roles, see "Changes to roles"
    CUSTOM_ROLE_CREATED: (h) => `${h.target_name} was made`,
    CUSTOM_ROLE_UPDATED: (h) => `${h.target_name} was changed`,
    CUSTOM_ROLE_DUPLICATED: (h) => `${h.target_name} was made as a copy`,
    CUSTOM_ROLE_DELETED: (h) => `${h.target_name} was deleted`,
    MULTI_ROLE_POLICY_UPDATED: () => "Whether one person can have several extra roles was changed",
    ORG_SECURITY_RESTRICTIONS_UPDATED: (h) => (h.permissions_denied.length ? `Forbidden for the whole institution: ${permissionNames(h.permissions_denied)}` : "Nothing is forbidden for the whole institution any more"),
    MEMBER_CUSTOM_ROLES_ASSIGNED: (h) => `The extra roles of ${h.target_name} were set${h.permissions_granted.length ? `. Allowed now: ${permissionNames(h.permissions_granted)}` : ""}`,
    CUSTOM_ROLES_INITIALIZED: () => "Extra roles can be used",
  };

  async function draw() {
    if (may("platform")) return window.platformPage.draw();
    if (may("adminPrivacy")) return window.platformPage.drawOwnPrivacy();
    if (!may("peopleList")) return may("makeRoles") ? drawRoles() : undefined;
    const ws = await api(withRole(`${org()}/workspace`));
    members = ws.members;
    if (state.passwords) $("inviteEmailLabel").textContent = "Their email";
    fill("govOrgMembersList", members.map((m) => {
      const self = m.email === state.authUser?.email;
      return `<li><div><strong>${esc(m.display_name)}</strong>${self ? " (you)" : ""}
        <div class="muted">${esc([m.email, m.department, m.in_charge && `in the charge of ${m.in_charge === state.authUser?.email ? "you" : members.find((x) => x.email === m.in_charge)?.display_name || m.in_charge}`, !m.joined && "invited, has not signed in yet"].filter(Boolean).join(" · "))}</div></div>
        ${!may("people") && (self || !memberRoles().includes(m.role)) ? `<span class="muted">${esc(roleName(m.role))}</span>` : `<div class="inline-actions"><label class="sr-only" for="role-${esc(m.member_id)}">Role of ${esc(m.display_name)}</label>
        <select id="role-${esc(m.member_id)}" data-member="${esc(m.member_id)}">${memberRoles().map((r) => `<option value="${r}" ${r === m.role ? "selected" : ""}>${esc(roleName(r))}</option>`).join("")}</select>
        ${state.passwords && may("people") ? `<button type="button" class="btn" data-act="signInCode" data-id="${esc(m.member_id)}" aria-label="Code for ${esc(m.display_name)} to sign in">Code</button>` : ""}
        <button type="button" class="btn danger" data-act="removeMember" data-id="${esc(m.member_id)}" aria-label="Remove ${esc(m.display_name)}">Remove</button></div>`}</li>`;
    }).join("") || '<li class="muted">Nobody yet.</li>');
    fillSelect("inviteRole", memberRoles().reverse().map((r) => [r, roleName(r)]));
    if (!may("people")) return may("makeRoles") ? drawRoles() : undefined;
    fill("govOrgActivityList", ws.private_activity.filter((a) => !ROLE_CHANGES[a.action]).slice(0, 30).map((a) => `<li><span>${esc(inPlainWords(a.summary))}</span>${a.timestamp ? ` <span class="muted">${esc(when(a.timestamp))}</span>` : ""}</li>`).join("") || '<li class="muted">Nothing yet.</li>');
    if (window.platformAccess) await window.platformAccess.renderCard();
    return drawRoles();
  }

  $("govOrgMembersList").addEventListener("change", async (e) => {
    const { member } = e.target.dataset;
    if (!member) return;
    const person = members.find((m) => m.member_id === member);
    try {
      if (!await ask(`Make ${person.display_name} ${roleName(e.target.value).toLowerCase()}?`, "What they can see and do changes at once.", "Change the role")) {
        e.target.value = person.role;
        return;
      }
      await send("PATCH", `${org()}/members/${encodeURIComponent(member)}`, { member_role: e.target.value });
      toast(`${person.display_name} is now ${roleName(e.target.value).toLowerCase()}.`);
      await draw();
    } catch (err) {
      e.target.value = person.role;
      toast(err.message, true);
    }
  });
  actions.signInCode = async ({ id }) => {
    const { display_name: name } = members.find((m) => m.member_id === id);
    if (!await ask(`Make a code for ${name}?`, "With it they choose a new password. A password they have now works until then.", "Make the code")) return undefined;
    const made = await send("POST", `/api/v1/auth/${here()}/codes/${encodeURIComponent(id)}`);
    showBox("signInCodeBox", { html: `<p>Code for ${esc(name)}:</p><p><strong class="code">${esc(made.code)}</strong></p><p>Give it to them personally. It is shown only now and works until ${esc(when(made.valid_until))}.</p><p class="muted">On the sign-in page they press "I have a code".</p>` });
    return undefined;
  };
  actions.removeMember = async ({ id }) => {
    const { display_name: name } = members.find((m) => m.member_id === id);
    if (!await ask(`Remove ${name}?`, "They are signed out and can no longer open your institution. Their bookings stay.", "Remove")) return undefined;
    await api(withRole(`${org()}/members/${encodeURIComponent(id)}`), { method: "DELETE" });
    await draw();
    return `${name} is removed.`;
  };
  onSubmit("govAddOrgMemberForm", async (f, form) => {
    const res = await send("POST", `${org()}/members`, { ...f, department: f.department || "General" });
    form.reset();
    await draw();
    return `${res.display_name} is invited. ${state.passwords ? "Press \"Code\" next to their name so that they can choose a password." : `They sign in with the Google account ${res.email}.`}`;
  });

  // ---- the institution's own roles ---------------------------------------------
  const roles = { data: null, draft: {}, editing: "", seen: "", preview: "", filter: "ALL", people: new Set() };
  /** What is allowed and does nothing at the moment, because its part of OmniSpace is switched off. */
  const waiting = (keys) => {
    const found = roles.data.permission_catalog.filter((p) => p.waits_for && keys.includes(p.key));
    return found.length ? `${found.map((p) => p.label).join(", ")}: does nothing yet. ${[...new Set(found.map((p) => p.waits_for))].join(" ")}` : "";
  };
  const allowedIn = (r) => Object.entries(r.permissions || {}).filter(([, effect]) => effect === "ALLOW").map(([key]) => key);
  const EFFECT = { ALLOW: "Allow", DENY: "Forbid", INHERIT: "Not set" };
  const RULE = { // why the answer is what it is, strongest first
    0: "An admin may do everything", 1: "Not active", 2: "Forbidden for everybody but the admins", 3: "Forbidden for this person", 4: "Forbidden by an extra role",
    5: "Allowed for this person", 6: "Allowed by an extra role", 7: "From the role above", 8: "Basic role",
  };
  const emptyDraft = (value = "INHERIT") => Object.fromEntries(roles.data.permission_catalog.map((p) => [p.key, value]));

  /** Without the list of rights, the example and the forms would make a role that allows nothing. So they come with it. */
  function rolesShown(on) {
    const first = on && $("rolesReady").classList.contains("hidden");
    $("rolesReady").classList.toggle("hidden", !on);
    $("rolesLoading").classList.toggle("hidden", on);
    if (first && roles.wanted) $("crRoleName").focus({ preventScroll: true });
    roles.wanted = false;
  }
  async function drawRoles() {
    if (!roles.data && !may("peopleList")) $("extraRoles").open = true; // the only thing here for a head of department
    const mine = roles.asked = (roles.asked || 0) + 1;
    const d = await api(withRole(`${org()}/custom-roles`));
    if (mine !== roles.asked) return; // asked again meanwhile: this answer may be older than what was just saved
    roles.data = d;
    rolesShown(true);
    if (!Object.keys(roles.draft).length) roles.draft = emptyDraft();
    settle("crMultiRoleToggle", d.allow_multiple_custom_roles);
    drawParents();
    drawPermissions();
    drawRolePeople();
    fillSelect("crInCharge", bosses());
    fillSelect("crSeveralBoss", bosses());
    fill("crSeveralPeople", d.members.filter((m) => m.role !== "CENTRAL_ADMIN").map((m) => `<label class="check"><input type="checkbox" value="${esc(m.member_id)}" /> ${esc(m.display_name)} <span class="muted">${esc([roleName(m.role), m.in_charge && `now: ${d.members.find((x) => x.email === m.in_charge)?.display_name || m.in_charge}`].filter(Boolean).join(", "))}</span></label>`).join(""));
    drawRestrictions();
    fill("crRoleList", d.roles.map((r) => {
      const act = (name, text, look = "") => `<button type="button" class="btn small ${look}" data-act="${name}" data-id="${esc(r.role_id)}">${text}</button>`;
      const active = r.status === "ACTIVE";
      return `<li><div><strong>${esc(r.name)}</strong> ${active ? "" : '<span class="badge plain">Switched off</span>'}
        <div class="muted">${esc([r.description, r.in_charge && `in the charge of ${r.in_charge === state.authUser?.email ? "you" : r.in_charge_name || "somebody who left"}`, r.parent_role_name && `builds on ${r.parent_role_name}`, `${plural(r.allowed_count, "right")}`, plural(r.assigned_member_count, "person", "people")].filter(Boolean).join(" · "))}</div>${r.not_counting.length ? `<div class="muted">Does not count now, because ${esc(r.in_charge === state.authUser?.email ? "you" : r.in_charge_name || "whoever made it")} may not do it any more: ${esc(permissionNames(r.not_counting))}.</div>` : ""}</div>
        <div class="inline-actions">${act("roleShow", "What it allows")}${act("roleEdit", "Change")}${act("roleCopy", "Copy")}${act(active ? "roleOff" : "roleOn", active ? "Switch off" : "Switch on")}${act("roleDelete", "Delete", "danger")}</div></li>`;
    }).join("") || '<li class="muted">No roles of your own yet. Make the first one below.</li>');
    drawAssignment();
    fill("crHistoryList", d.permission_change_history.slice(0, 40).map((h) => `<li><span>${esc(ROLE_CHANGES[h.action] ? ROLE_CHANGES[h.action](h) : inPlainWords(h.summary))}</span> <span class="muted">${esc([h.by || roleName(h.authorized_by || h.actor_role), h.timestamp && when(h.timestamp)].filter(Boolean).join(", "))}</span></li>`).join("") || '<li class="muted">Nothing has been changed yet.</li>');
    if (roles.preview && d.roles.some((r) => r.role_id === roles.preview)) await showRole(roles.preview);
  }

  /** Who can be in charge: the admins together, or one person. The server refuses whoever may do less. */
  const bosses = (but) => [["", "The admins"], ...roles.data.members.filter((m) => m.email !== but && m.role !== "CENTRAL_ADMIN").map((m) => [m.email, m.display_name])];

  function drawRolePeople() {
    const wanted = $("crPeopleSearch").value.trim().toLowerCase();
    $("crPeopleFind").classList.toggle("hidden", roles.data.members.length < 12);
    const shown = roles.data.members.filter((m) => `${m.display_name} ${m.email} ${m.department || ""}`.toLowerCase().includes(wanted));
    fill("crRolePeople", shown.slice(0, 200).map((m) => `<label class="check"><input type="checkbox" value="${esc(m.member_id)}" ${roles.people.has(m.member_id) ? "checked" : ""} /> ${esc(m.display_name)} <span class="muted">${esc([roleName(m.role), m.department !== "General" && m.department].filter(Boolean).join(", "))}</span></label>`).join("")
      || `<p class="muted">${wanted ? "Nobody by this name." : "Nobody is in your charge yet. Invite somebody, or ask the admin to put people in your charge."}</p>`);
  }
  $("crPeopleSearch").addEventListener("input", drawRolePeople);
  $("crRolePeople").addEventListener("change", (e) => roles.people[e.target.checked ? "add" : "delete"](e.target.value));

  function drawParents() {
    fillSelect("crParentRoleSelect", [["", "No other role"], ...roles.data.roles.filter((r) => r.role_id !== roles.editing).map((r) => [r.role_id, r.name])]);
  }

  /** What a permission gets from the roles above, when the role itself says nothing. */
  function fromAbove(key) {
    const byId = new Map(roles.data.roles.map((r) => [r.role_id, r]));
    const seen = new Set();
    for (let r = byId.get($("crParentRoleSelect").value); r && r.status === "ACTIVE" && !seen.has(r.role_id); r = byId.get(r.parent_role_id)) {
      seen.add(r.role_id);
      const effect = (r.permissions || {})[key];
      if (effect === "ALLOW" || effect === "DENY") return `${EFFECT[effect].toLowerCase()}, from ${r.name}`;
    }
    return "";
  }

  /** Which basic roles have a right without any extra role. A part of it is in its description. */
  function anyway(p) {
    const who = Object.keys(p.basic).filter((role) => p.basic[role] === "YES").map((role) => ({ STANDARD_USER: "students and members", INSTRUCTOR: "teachers", FACILITY_MANAGER: "facility managers" }[role]));
    return !who.length ? "" : who.length === 3 ? "Everybody can do this anyway." : `${who.join(" and ").replace(/^./, (c) => c.toUpperCase())} can do this anyway.`;
  }

  function drawPermissions() {
    const blocked = new Set(roles.data.org_security_restrictions), three = $("crForbidToo").checked;
    const choice = (p, value) => (three
      ? `<div class="choice" role="group" aria-labelledby="perm-${esc(p.key)}">${Object.entries(EFFECT).map(([effect, text]) => `<button type="button" class="${effect}" data-act="permission" data-key="${esc(p.key)}" data-effect="${effect}" aria-pressed="${value === effect}" ${effect === "ALLOW" && !p.mine ? "disabled" : ""}>${text}</button>`).join("")}</div>`
      : `<input type="checkbox" class="tick" data-key="${esc(p.key)}" aria-labelledby="perm-${esc(p.key)}" ${value === "ALLOW" ? "checked" : ""} ${p.mine || value === "ALLOW" ? "" : "disabled"} />`);
    fill("crPermissionCategories", [...groupBy(roles.data.permission_catalog, (p) => p.category)].map(([category, items]) => `
      <h4>${esc(category)}</h4>${items.map((p) => {
        const value = roles.draft[p.key] || "INHERIT";
        const above = value === "INHERIT" ? fromAbove(p.key) : "";
        return `<${three ? "div" : "label"} class="permission"><div><span id="perm-${esc(p.key)}">${esc(p.label)}</span><div class="muted">${p.mine ? "" : "You may not do all of this yourself, so you cannot give it. "}${esc(p.description)} ${esc(anyway(p))}${above ? ` (${esc(above)})` : ""}${blocked.has(p.key) ? " Forbidden for the whole institution." : ""}${p.waits_for ? ` <strong>Does nothing yet.</strong> ${esc(p.waits_for)}` : ""}</div></div>
          ${choice(p, value)}</${three ? "div" : "label"}>`;
      }).join("")}`).join(""));
  }
  $("crPermissionCategories").addEventListener("change", (e) => { if (e.target.dataset.key) roles.draft[e.target.dataset.key] = e.target.checked ? "ALLOW" : "INHERIT"; });
  $("crForbidToo").addEventListener("change", drawPermissions);
  actions.permission = ({ key, effect }) => { roles.draft[key] = effect; drawPermissions(); };
  actions.permissionAll = ({ effect }) => { roles.draft = emptyDraft(effect); drawPermissions(); };
  $("crParentRoleSelect").addEventListener("change", drawPermissions);

  function editRole(role) {
    roles.editing = role?.role_id || "";
    roles.seen = role?.updated_at || ""; // so that a second window cannot wipe out what was changed in the first
    $("crEditorHeading").textContent = role ? `Change the role ${role.name}` : "Make a new role";
    $("btnCrSaveRole").textContent = role ? "Save the role" : "Make the role";
    $("crRoleName").value = role?.name || "";
    $("crRoleDesc").value = role?.description || "";
    drawParents();
    $("crParentRoleSelect").value = role?.parent_role_id || "";
    roles.draft = { ...emptyDraft(), ...(role?.permissions || {}) };
    $("crForbidToo").checked = Object.values(roles.draft).includes("DENY");
    $("crInCharge").value = role?.in_charge || "";
    $("crPeopleSearch").value = "";
    roles.people = new Set(roles.data.members.filter((m) => role && m.custom_role_ids.includes(role.role_id)).map((m) => m.member_id));
    drawPermissions();
    drawRolePeople();
  }
  actions.roleNew = () => { editRole(null); $("crRoleName").focus(); };
  actions.roleExample = () => { // a class representative, as a start
    editRole(null);
    $("crRoleName").value = "Class representative";
    $("crRoleDesc").value = "A student who books rooms and takes attendance for their own group.";
    const mine = new Set(roles.data.permission_catalog.filter((p) => p.mine).map((p) => p.key));
    ["book_rooms", "take_attendance", "add_material"].filter((key) => mine.has(key)).forEach((key) => { roles.draft[key] = "ALLOW"; });
    drawPermissions();
  };
  actions.roleEdit = ({ id }) => { editRole(roles.data.roles.find((r) => r.role_id === id)); $("crRoleName").focus(); };
  onSubmit("crRoleForm", async () => {
    const body = {
      name: $("crRoleName").value.trim(), description: $("crRoleDesc").value.trim(), scope_label: "Whole institution",
      parent_role_id: $("crParentRoleSelect").value || (roles.editing ? "" : null), permissions: roles.draft, ...(roles.editing && may("people") ? { in_charge: $("crInCharge").value } : {}),
    };
    const chosen = [...roles.people];
    const later = waiting(allowedIn(body));
    const saved = roles.editing
      ? await send("PATCH", `${org()}/custom-roles/${encodeURIComponent(roles.editing)}`, { ...body, seen: roles.seen || null })
          .catch(async (err) => { await drawRoles(); throw err; })
      : await send("POST", `${org()}/custom-roles`, body);
    const isNew = !roles.editing;
    Object.assign(roles, { editing: saved.role_id, seen: saved.updated_at }); // if the next step fails, pressing again goes on from here
    if (isNew && may("people") && $("crInCharge").value) roles.seen = (await send("PATCH", `${org()}/custom-roles/${encodeURIComponent(saved.role_id)}`, { in_charge: $("crInCharge").value })).updated_at;
    // A new role that nobody was chosen for: nothing to say. Somebody may have got it already in the list below, and would lose it.
    const given = isNew && !chosen.length ? { people: 0 } : await send("PUT", `${org()}/custom-roles/${encodeURIComponent(saved.role_id)}/people`, { member_ids: chosen });
    roles.preview = saved.role_id;
    editRole(null);
    await drawRoles();
    return `The role ${saved.name} is saved. ${given.people ? `${plural(given.people, "person has", "people have")} it now.` : "Nobody has it yet."}${later ? ` ${later}` : ""}`;
  });

  const roleName2 = (id) => roles.data.roles.find((r) => r.role_id === id)?.name;
  actions.roleCopy = async ({ id }) => {
    const res = await send("POST", `${org()}/custom-roles/${encodeURIComponent(id)}/duplicate`);
    await drawRoles();
    return `Copied as ${res.name}.`;
  };
  async function switchRole(id, status) {
    await send("PATCH", `${org()}/custom-roles/${encodeURIComponent(id)}/status`, { status });
    await drawRoles();
    return `${roleName2(id)} is switched ${status === "ACTIVE" ? "on" : "off"}.`;
  }
  actions.roleOn = ({ id }) => switchRole(id, "ACTIVE");
  actions.roleOff = async ({ id }) => (await ask(`Switch off ${roleName2(id)}?`, "Everybody with this role loses what it allows, until you switch it on again.", "Switch it off") ? switchRole(id, "INACTIVE") : undefined);
  actions.roleDelete = async ({ id }) => {
    const name = roleName2(id);
    if (!await ask(`Delete the role ${name}?`, "It is taken away from everybody who has it. This cannot be undone.", "Delete the role")) return undefined;
    await api(withRole(`${org()}/custom-roles/${encodeURIComponent(id)}`), { method: "DELETE" });
    if (roles.editing === id) editRole(null);
    await drawRoles();
    return `The role ${name} is deleted.`;
  };

  async function showRole(id) {
    roles.preview = id;
    const p = await api(withRole(`${org()}/custom-roles/${encodeURIComponent(id)}/preview`));
    const names = (list) => (list?.length ? `<ul>${list.map((x) => `<li>${esc(x.label)}${x.is_inherited ? ` <span class="muted">from ${esc(x.source)}</span>` : ""}</li>`).join("")}</ul>` : '<p class="muted">Nothing.</p>');
    fill("crPreviewBox", `<h3>What ${esc(p.name)} allows</h3><div class="two"><div><h4>Allowed</h4>${names(p.allowed_permissions)}</div>
      <div><h4>Forbidden</h4>${names(p.explicit_deny_permissions)}<p class="muted">Everything else stays as the basic role says.</p></div></div>`);
  }
  actions.roleShow = ({ id }) => showRole(id);

  function drawRestrictions() {
    const blocked = new Set(roles.data.org_security_restrictions);
    fill("crOrgRestrictionsGrid", roles.data.permission_catalog.map((p) => `<label class="check"><input type="checkbox" name="restricted" value="${esc(p.key)}" ${blocked.has(p.key) ? "checked" : ""} /> ${esc(p.label)}</label>`).join(""));
  }
  onSubmit("restrictionForm", async () => {
    const chosen = [...document.querySelectorAll('#crOrgRestrictionsGrid input:checked')].map((el) => el.value);
    const names = roles.data.permission_catalog.filter((p) => chosen.includes(p.key)).map((p) => p.label).join(", ");
    if (!await (names ? ask("Forbid this for everybody except the admins?", `${names}. It counts at once and is stronger than every extra role.`, "Save")
      : ask("Forbid nothing for the whole institution?", "Everybody can do again what their basic role, their extra roles and what is set for them alone allow.", "Save"))) return undefined;
    await send("PATCH", `${org()}/security-restrictions`, { restricted_permissions: chosen });
    await drawRoles();
    return "Saved.";
  });
  onChange("crMultiRoleToggle", async (on) => {
    await send("PATCH", `${org()}/custom-roles-policy`, { allow_multiple_custom_roles: on });
    await drawRoles();
    return on ? "A person can have several extra roles." : "A person can have one extra role.";
  });

  // ---- what one person may do ------------------------------------------------------
  const chosenMember = () => roles.data.members.find((m) => m.member_id === $("crAssignMemberSelect").value) || roles.data.members[0];
  async function drawAssignment() {
    const d = roles.data;
    fillSelect("crAssignMemberSelect", d.members.map((m) => [m.member_id, m.display_name]));
    fillSelect("crBoss", bosses(chosenMember()?.email));
    fillSelect("crIndivPermKey", [["", "None"], ...d.permission_catalog.map((p) => [p.key, p.label])]);
    const m = chosenMember();
    if (!m) return;
    const mine = new Set(m.custom_role_ids);
    $("crBoss").value = m.in_charge || "";
    fill("crAssignRoleCheckboxes", d.roles.map((r) => `<label class="check"><input type="${d.allow_multiple_custom_roles ? "checkbox" : "radio"}" name="cr_assign_role" value="${esc(r.role_id)}" ${mine.has(r.role_id) ? "checked" : ""} /> ${esc(r.name)}</label>`).join("") || '<p class="muted">Make an extra role first.</p>');
    const own = Object.entries(m.individual_permissions || {}).map(([k, v]) => `${d.permission_catalog.find((p) => p.key === k)?.label || words(k)}: ${EFFECT[v]?.toLowerCase()}`);
    if (!roles.data.members.length) return;
    const { effective } = await api(withRole(`${org()}/members/${encodeURIComponent(m.member_id)}/permission-evaluation`));
    if (m !== chosenMember()) return; // somebody else was chosen meanwhile
    const later = waiting(effective.evaluation.filter((r) => r.decision !== "DENY" && r.priority_level !== 8).map((r) => r.key));
    fill("crMemberEffectiveBox", (own.length ? `<p class="muted">Set for ${esc(m.display_name)} alone: ${esc(own.join(", "))}.</p>` : "") + (later ? `<p class="notice">${esc(later)}</p>` : ""));
    const rows = effective.evaluation.filter((r) => ({ ALLOW: r.decision !== "DENY", DENY: r.decision === "DENY", INHERITED: r.priority_level === 7, CONFLICT: r.has_conflict }[roles.filter] ?? true));
    document.querySelectorAll("#crEvalFilterBar button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.filter === roles.filter)));
    fill("crEvalTableBody", rows.map((r) => `<tr><td>${esc(r.label)}</td><td><span class="badge ${r.decision === "DENY" ? "plain" : "AVAILABLE"}">${{ ALLOW: "Yes", PART: "In part", DENY: "No" }[r.decision]}</span></td>
      <td>${esc(RULE[r.priority_level] || words(r.winning_rule))}${r.source && r.priority_level > 3 && r.priority_level !== 5 ? ` <span class="muted">(${esc(r.source)})</span>` : ""}${r.has_conflict ? '<div class="muted">Two rules disagree. The stronger one counts.</div>' : ""}</td></tr>`).join("") || '<tr><td colspan="3" class="muted">None.</td></tr>');
  }
  $("crAssignMemberSelect").addEventListener("change", drawAssignment);
  actions.evalFilter = ({ filter }) => { roles.filter = filter; drawAssignment(); };
  onSubmit("assignForm", async (f) => {
    const m = chosenMember();
    const own = { ...(m.individual_permissions || {}) };
    if (may("people") && f.in_charge !== (m.in_charge || "")) await send("PATCH", `${org()}/members/${encodeURIComponent(m.member_id)}`, { in_charge: f.in_charge });
    if (f.own_key) {
      if (f.own_effect) own[f.own_key] = f.own_effect;
      else delete own[f.own_key];
    }
    await send("PUT", `${org()}/members/${encodeURIComponent(m.member_id)}/custom-roles`, {
      custom_role_ids: [...document.querySelectorAll("#crAssignRoleCheckboxes input:checked")].map((el) => el.value), ...(may("people") ? { individual_permissions: own } : {}),
    });
    $("crIndivPermKey").value = "";
    await drawRoles();
    return `Saved for ${m.display_name}. It counts at once.`;
  });

  onSubmit("severalForm", async () => {
    const chosen = [...document.querySelectorAll("#crSeveralPeople input:checked")].map((el) => el.value);
    if (!chosen.length) throw new Error("Tick the people first.");
    const done = await send("PUT", `${org()}/in-charge`, { member_ids: chosen, in_charge: $("crSeveralBoss").value });
    await draw();
    return `${plural(done.people, "person is", "people are")} in the charge of ${done.name} now.`;
  });
  actions.openRoles = () => { $("extraRoles").open = true; $("extraRoles").scrollIntoView({ block: "start" }); roles.wanted = !roles.data; $("crRoleName").focus({ preventScroll: true }); };

  sections[TAB] = draw;
  window.loadGovernanceView = draw;
  document.addEventListener("institution-changed", () => { Object.assign(roles, { data: null, draft: {}, editing: "", seen: "", preview: "", people: new Set() }); members = []; rolesShown(false); });
})();
