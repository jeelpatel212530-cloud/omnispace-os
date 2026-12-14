/* OmniSpace Wave 1 + Wave 2 + Stage 5.1-5.4 Frontend Module
 * Handles:
 * - Multi-Org Provisioning, CMEK Vault, AWS/Azure/GCP/On-Prem Cloud Connections,
 *   Personal Private Vault, Private Org Profile/Links, Reading Materials & Custom Tasks
 * - Stage 5.1 Interactive 3D Campus Digital Twin Canvas (buildings + rooms + outdoor areas)
 * - Multi-Discipline, CoE, Buildings & Outdoor/Common Area Manual Builder
 * - Stage 5.2 Text-to-Campus AI Generator & Stage 5.3 2D Blueprint Extractor
 * - Stage 5.4 Proprietary Tier 3 OmniSpace-Spatial-7B Opt-In Logger & JSONL Export
 */

(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const currentTenant = () => ($("tenantSelect") ? $("tenantSelect").value : "horizon-univ");
  const currentRole = () => ($("roleSelect") ? $("roleSelect").value : "CENTRAL_ADMIN");

  function showBox(id, data, isError) {
    const el = $(id);
    if (!el) return;
    el.classList.remove("hidden");
    el.style.borderColor = isError ? "#ef4444" : "";
    el.textContent = typeof data === "string" ? data : JSON.stringify(data, null, 2);
  }

  async function apiReq(url, opts) {
    const res = await fetch(url, Object.assign({ headers: { "Content-Type": "application/json" } }, opts || {}));
    const text = await res.text();
    let json = null;
    try { json = JSON.parse(text); } catch (_) { json = { detail: text }; }
    if (!res.ok) {
      const err = new Error(json.detail || ("HTTP " + res.status));
      err.status = res.status;
      throw err;
    }
    return json;
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  // =========================================================================
  // WAVE 1 + WAVE 2: ORG VAULT, CLOUD CONNECTIONS, PROFILE, MATERIALS & TASKS
  // =========================================================================
  async function refreshOrgVaultTab() {
    const tid = currentTenant();
    const role = currentRole();
    const locked = $("ovLockedBanner");
    const badge = $("ovFirewallBadge");
    if (locked) locked.classList.add("hidden");

    try {
      const [vault, storage, ws, profile] = await Promise.all([
        apiReq(`/api/v1/vault/${tid}/status?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(role)}`),
        apiReq(`/api/v1/storage/${tid}/connections?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(role)}`),
        apiReq(`/api/v1/org-workspace/${tid}?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(role)}`),
        apiReq(`/api/v1/org-profile/${tid}?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(role)}`),
      ]);
      if (badge) {
        badge.textContent = `CMEK v${vault.key_version} • ${vault.kms_provider}`;
        badge.className = "badge AVAILABLE";
      }
      renderVaultSummary(vault);
      renderStorageConnections(storage.connections || []);
      renderOrgProfile(profile);
      renderMaterials(ws.reading_materials || []);
      renderTasks(ws.tasks || [], ws.workflow_schema || {});
    } catch (err) {
      if (badge) {
        badge.textContent = err.status === 403 ? "403 Zero-Visibility Blocked" : "Access Restricted";
        badge.className = "badge MAINTENANCE_ACTIVE";
      }
      if (locked) {
        locked.classList.remove("hidden");
        locked.textContent = `Zero-Visibility Firewall (${err.status || 403}): ${err.message}`;
      }
      if ($("ovVaultSummary")) $("ovVaultSummary").textContent = "Blocked by Zero-Visibility Firewall for current role.";
      if ($("ovStorageList")) $("ovStorageList").innerHTML = "";
      if ($("ovMaterialsList")) $("ovMaterialsList").innerHTML = "";
      if ($("ovTasksList")) $("ovTasksList").innerHTML = "";
    }
  }

  function renderVaultSummary(v) {
    const el = $("ovVaultSummary");
    if (!el) return;
    const grants = (v.emergency_grants || []).filter((g) => g.status === "ACTIVE").length;
    el.innerHTML =
      `<div><strong>KMS Provider:</strong> ${esc(v.kms_provider)} &nbsp;|&nbsp; <strong>Key Version:</strong> v${esc(v.key_version)}</div>` +
      `<div><strong>KMS URI:</strong> <code>${esc(v.kms_key_uri)}</code></div>` +
      `<div><strong>Cipher:</strong> ${esc(v.encryption_algorithm)} &nbsp;|&nbsp; <strong>Master Admin Default:</strong> <span class="badge MAINTENANCE_ACTIVE">${esc(v.master_admin_access_default)}</span></div>` +
      `<div><strong>Emergency Break-Glass:</strong> ${v.emergency_access_enabled ? "Enabled (" + grants + " active grants)" : "Disabled by Default"} &nbsp;|&nbsp; <strong>Audit Events:</strong> ${(v.security_audit_log || []).length}</div>`;
  }

  function renderStorageConnections(conns) {
    const el = $("ovStorageList");
    if (!el) return;
    if (!conns.length) {
      el.innerHTML = `<div class="muted">No cloud/on-prem connections configured yet.</div>`;
      return;
    }
    const statusBadgeClass = (st) => {
      if (st === "HEALTHY" || st === "ACTIVE") return "AVAILABLE";
      if (st === "FAILED" || st === "UNREACHABLE") return "MAINTENANCE_ACTIVE";
      return "WARNING";
    };
    el.innerHTML = conns.map((c) => `
      <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222">
        <div>
          <strong>${esc(c.name)}</strong> <span class="badge OCCUPIED">${esc(c.provider)}</span> <span class="badge ${statusBadgeClass(c.status)}">${esc(c.status || "UNVERIFIED")}</span> ${c.is_primary ? '<span class="badge AVAILABLE">PRIMARY</span>' : ""}
          <div class="muted" style="font-size:0.75rem">Bucket/Container: <code>${esc(c.bucket_or_container || "isolated-default")}</code> • Scope: ${esc(c.storage_scope)} • Creds: ${esc(c.credential_type || (c.credentials_encrypted_with_cmek ? "CONFIGURED" : "NONE"))} • CMEK Encrypted: ${c.credentials_encrypted_with_cmek ? "Yes" : "N/A"}</div>
        </div>
        <button type="button" class="btn" data-test-conn="${esc(c.connection_id)}" style="padding:4px 8px;font-size:0.72rem">Test</button>
      </div>
    `).join("");
    el.querySelectorAll("[data-test-conn]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const cid = btn.getAttribute("data-test-conn");
        btn.disabled = true;
        btn.textContent = "Testing...";
        try {
          const r = await apiReq(`/api/v1/storage/${currentTenant()}/connections/${cid}/test?tenant_id=${encodeURIComponent(currentTenant())}&role=${encodeURIComponent(currentRole())}`, { method: "POST" });
          showBox("ovStorageOutput", r, r.status !== "HEALTHY");
          refreshOrgVaultTab();
        } catch (e) {
          showBox("ovStorageOutput", e.message, true);
          btn.disabled = false;
          btn.textContent = "Test";
        }
      });
    });
  }

  function renderOrgProfile(p) {
    if ($("ovProfName")) $("ovProfName").value = p.display_name || "";
    if ($("ovProfTagline")) $("ovProfTagline").value = p.tagline || "";
    if ($("ovProfAbout")) $("ovProfAbout").value = p.about_summary || "";
    if ($("ovProfWebsite")) $("ovProfWebsite").value = p.website_url || "";
    const wa = (p.whatsapp_links || [])[0] || {};
    if ($("ovProfWaLabel")) $("ovProfWaLabel").value = wa.label || "";
    if ($("ovProfWaUrl")) $("ovProfWaUrl").value = wa.url || "";
    const sl = p.social_links || {};
    if ($("ovProfLinkedin")) $("ovProfLinkedin").value = sl.linkedin || "";
    if ($("ovProfInstagram")) $("ovProfInstagram").value = sl.instagram || "";
    if ($("ovProfYoutube")) $("ovProfYoutube").value = sl.youtube || "";
    if ($("ovProfTwitter")) $("ovProfTwitter").value = sl.twitter_x || "";
    if ($("ovProfFacebook")) $("ovProfFacebook").value = sl.facebook || "";
    if ($("ovProfGithub")) $("ovProfGithub").value = sl.github || "";

    const prev = $("ovProfilePreview");
    if (!prev) return;
    const links = [];
    if (p.website_url) links.push(`<a href="${esc(p.website_url)}" target="_blank" rel="noopener">Website</a>`);
    (p.whatsapp_links || []).forEach((w) => links.push(`<a href="${esc(w.url)}" target="_blank" rel="noopener">WhatsApp: ${esc(w.label)}</a>`));
    Object.entries(sl).forEach(([k, v]) => {
      if (typeof v === "string" && v) links.push(`<a href="${esc(v)}" target="_blank" rel="noopener">${esc(k)}</a>`);
    });
    prev.innerHTML =
      `<div><strong>${esc(p.display_name)}</strong> — <span class="muted">${esc(p.tagline || "")}</span></div>` +
      `<div style="margin:6px 0">${esc(p.about_summary || "")}</div>` +
      `<div style="display:flex;gap:10px;flex-wrap:wrap;font-size:0.8rem">${links.length ? links.join(" • ") : '<span class="muted">No links added yet.</span>'}</div>`;
  }

  function renderMaterials(items) {
    const el = $("ovMaterialsList");
    if (!el) return;
    if (!items.length) {
      el.innerHTML = `<div class="muted">No reading materials published yet.</div>`;
      return;
    }
    el.innerHTML = items.map((m) => `
      <div style="padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222">
        <div><strong>${esc(m.title)}</strong> <span class="badge OCCUPIED">${esc(m.category)}</span> <span class="badge AVAILABLE">${esc(m.storage_target)}</span></div>
        <div class="muted" style="font-size:0.76rem">${esc(m.discipline)} • ${esc(m.summary || "")}</div>
        ${m.resource_url ? `<div style="font-size:0.76rem;margin-top:3px"><a href="${esc(m.resource_url)}" target="_blank" rel="noopener">${esc(m.resource_url)}</a></div>` : ""}
      </div>
    `).join("");
  }

  function renderTasks(tasks, schema) {
    if ($("ovWorkflowStagesInput") && Array.isArray(schema.stages)) {
      $("ovWorkflowStagesInput").value = schema.stages.join(", ");
    }
    const el = $("ovTasksList");
    if (!el) return;
    if (!tasks.length) {
      el.innerHTML = `<div class="muted">No tasks or assignments yet.</div>`;
      return;
    }
    el.innerHTML = tasks.map((t) => `
      <div style="padding:8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222">
        <div style="display:flex;justify-content:space-between;gap:6px">
          <strong>${esc(t.title)}</strong>
          <span><span class="badge OCCUPIED">${esc(t.item_type)}</span> <span class="badge WARNING">${esc(t.stage)}</span></span>
        </div>
        <div class="muted" style="font-size:0.76rem">Priority: ${esc(t.priority)} • Assignee: ${esc(t.assignee)} ${t.due_date ? "• Due: " + esc(t.due_date) : ""}</div>
      </div>
    `).join("");
  }

  // =========================================================================
  // WAVE 2 + STAGE 5.1-5.4: 3D CAMPUS DIGITAL TWIN & SPATIAL AI
  // =========================================================================
  let s5Angle = 0.65;
  let s5SceneCache = null;

  async function refreshSpatialStage5Tab() {
    const tid = currentTenant();
    const role = currentRole();
    try {
      const [overview, scene] = await Promise.all([
        apiReq(`/api/v1/campus/${tid}/overview?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(role)}`),
        apiReq(`/api/v1/spatial/${tid}/scene-3d`),
      ]);
      s5SceneCache = scene;
      render3DCampusCanvas(scene);
      renderDisciplinesAndCoes(overview);
      renderCampusAreas(overview.campus_areas || []);
      renderTier3Config(overview.tier3_spatial_model || {});
    } catch (err) {
      if ($("s5LegendStrip")) {
        $("s5LegendStrip").textContent = `Zero-Visibility / Access Notice: ${err.message}`;
      }
    }
  }

  function projectIso(x, y, z, cx, cy, scale, angle) {
    const cosA = Math.cos(angle);
    const sinA = Math.sin(angle);
    const rx = x * cosA - z * sinA;
    const rz = x * sinA + z * cosA;
    return {
      sx: cx + rx * scale,
      sy: cy + rz * scale * 0.52 - y * scale * 0.95,
      depth: rz,
    };
  }

  function draw3DBox(ctx, x, y, z, w, h, d, color, label, cx, cy, scale, angle) {
    const hw = w / 2;
    const hd = d / 2;
    const pts = [
      projectIso(x - hw, y, z - hd, cx, cy, scale, angle),
      projectIso(x + hw, y, z - hd, cx, cy, scale, angle),
      projectIso(x + hw, y, z + hd, cx, cy, scale, angle),
      projectIso(x - hw, y, z + hd, cx, cy, scale, angle),
      projectIso(x - hw, y + h, z - hd, cx, cy, scale, angle),
      projectIso(x + hw, y + h, z - hd, cx, cy, scale, angle),
      projectIso(x + hw, y + h, z + hd, cx, cy, scale, angle),
      projectIso(x - hw, y + h, z + hd, cx, cy, scale, angle),
    ];
    // Top face
    ctx.beginPath();
    ctx.moveTo(pts[4].sx, pts[4].sy);
    ctx.lineTo(pts[5].sx, pts[5].sy);
    ctx.lineTo(pts[6].sx, pts[6].sy);
    ctx.lineTo(pts[7].sx, pts[7].sy);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.globalAlpha = 0.85;
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Front faces
    [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]].forEach((face) => {
      ctx.beginPath();
      ctx.moveTo(pts[face[0]].sx, pts[face[0]].sy);
      ctx.lineTo(pts[face[1]].sx, pts[face[1]].sy);
      ctx.lineTo(pts[face[2]].sx, pts[face[2]].sy);
      ctx.lineTo(pts[face[3]].sx, pts[face[3]].sy);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.globalAlpha = 0.42;
      ctx.fill();
      ctx.globalAlpha = 0.7;
      ctx.strokeStyle = "#0f172a";
      ctx.stroke();
    });
    ctx.globalAlpha = 1;

    const topCenter = projectIso(x, y + h + 0.6, z, cx, cy, scale, angle);
    ctx.fillStyle = "#f8fafc";
    ctx.font = "bold 11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(label, topCenter.sx, topCenter.sy);
  }

  function render3DCampusCanvas(scene) {
    const canvas = $("spatial3dCanvas");
    if (!canvas || !scene) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    ctx.clearRect(0, 0, W, H);

    // Subtle ground grid
    const cx = W / 2;
    const cy = H * 0.56;
    const scale = 10.5;
    ctx.strokeStyle = "#1e293b";
    ctx.lineWidth = 1;
    for (let g = -36; g <= 36; g += 6) {
      const a = projectIso(g, 0, -30, cx, cy, scale, s5Angle);
      const b = projectIso(g, 0, 30, cx, cy, scale, s5Angle);
      ctx.beginPath(); ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy); ctx.stroke();
      const c = projectIso(-36, 0, g, cx, cy, scale, s5Angle);
      const d = projectIso(36, 0, g, cx, cy, scale, s5Angle);
      ctx.beginPath(); ctx.moveTo(c.sx, c.sy); ctx.lineTo(d.sx, d.sy); ctx.stroke();
    }

    const drawables = [];
    (scene.campus_areas_3d || []).forEach((a) => {
      const c = a.coords_3d || { x: 0, y: 0, z: 16, w: 12, d: 8, h: 2 };
      drawables.push({
        x: c.x, y: c.y || 0, z: c.z, w: c.w, h: c.h || 2, d: c.d,
        color: a.color || "#22C55E",
        label: a.name,
        depth: projectIso(c.x, 0, c.z, cx, cy, scale, s5Angle).depth,
      });
    });
    (scene.buildings_3d || []).forEach((b) => {
      (b.rooms || []).forEach((r) => {
        const bx = r.box;
        drawables.push({
          x: bx.x, y: bx.y - 1.6, z: bx.z, w: bx.w, h: bx.h, d: bx.d,
          color: r.color_hex || "#10B981",
          label: `${r.code} (${r.capacity})`,
          depth: projectIso(bx.x, bx.y, bx.z, cx, cy, scale, s5Angle).depth,
        });
      });
    });

    drawables.sort((a, b) => a.depth - b.depth);
    drawables.forEach((item) => {
      draw3DBox(ctx, item.x, item.y, item.z, item.w, item.h, item.d, item.color, item.label, cx, cy, scale, s5Angle);
    });

    if ($("s5LegendStrip")) {
      $("s5LegendStrip").innerHTML =
        `<span><strong>Buildings:</strong> ${(scene.buildings_3d || []).length}</span>` +
        `<span><strong>Campus Areas (Gardens/Cafeteria/OAT/Sports):</strong> ${(scene.campus_areas_3d || []).length}</span>` +
        `<span><strong>Disciplines:</strong> ${scene.disciplines_count || 0}</span>` +
        `<span><strong>CoEs:</strong> ${scene.coes_count || 0}</span>`;
    }
  }

  function renderDisciplinesAndCoes(overview) {
    const dEl = $("s5DisciplinesList");
    if (dEl) {
      const discs = overview.disciplines || [];
      dEl.innerHTML = discs.length
        ? discs.map((d) => `<div style="padding:6px 8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><strong>${esc(d.name)}</strong> <span class="badge OCCUPIED">${esc(d.code)}</span></div>`).join("")
        : `<div class="muted">No disciplines yet.</div>`;
    }
    const cEl = $("s5CoesList");
    if (cEl) {
      const coes = overview.centers_of_excellence || [];
      cEl.innerHTML = coes.length
        ? coes.map((c) => `<div style="padding:6px 8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><strong>${esc(c.name)}</strong> <span class="badge AVAILABLE">Cap ${esc(c.capacity)}</span><div class="muted" style="font-size:0.74rem">${esc((c.focus_areas || []).join(" • "))}</div></div>`).join("")
        : `<div class="muted">No Centers of Excellence yet.</div>`;
    }
  }

  function renderCampusAreas(areas) {
    const el = $("s5AreasList");
    if (!el) return;
    el.innerHTML = areas.length
      ? areas.map((a) => `
        <div style="padding:6px 8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222;display:flex;justify-content:space-between;align-items:center">
          <div><strong>${esc(a.name)}</strong> <span class="badge OCCUPIED">${esc(a.area_type)}</span></div>
          <span class="muted" style="font-size:0.74rem">${a.outdoor ? "Outdoor" : "Indoor"} • Cap ${esc(a.capacity)} • ${esc(a.operating_hours)}</span>
        </div>
      `).join("")
      : `<div class="muted">No outdoor/common campus areas added yet.</div>`;
  }

  function renderTier3Config(t3) {
    if ($("s5TrainingOptInToggle")) $("s5TrainingOptInToggle").checked = Boolean(t3.training_opt_in);
    if ($("s5LocalLlmUrl")) $("s5LocalLlmUrl").value = t3.local_llm_url || "";
    if ($("s5LocalLlmModel")) $("s5LocalLlmModel").value = t3.local_llm_model || "omnispace-spatial-7b";
    if ($("s5Tier3Badge")) {
      $("s5Tier3Badge").textContent = `${t3.verified_training_pairs_count || 0} Verified Pairs`;
      $("s5Tier3Badge").className = t3.training_opt_in ? "badge AVAILABLE" : "badge WARNING";
    }
  }

  // =========================================================================
  // EVENT WIRING
  // =========================================================================
  function bindEvents() {
    document.querySelectorAll("#phaseTabs .tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.getAttribute("data-tab");
        if (target === "tab-org-vault") refreshOrgVaultTab();
        if (target === "tab-spatial-stage5") refreshSpatialStage5Tab();
      });
    });

    ["tenantSelect", "roleSelect"].forEach((id) => {
      const el = $(id);
      if (el) {
        el.addEventListener("change", () => {
          if ($("tab-org-vault") && $("tab-org-vault").classList.contains("active")) refreshOrgVaultTab();
          if ($("tab-spatial-stage5") && $("tab-spatial-stage5").classList.contains("active")) refreshSpatialStage5Tab();
        });
      }
    });

    if ($("btnRefreshOrgVault")) $("btnRefreshOrgVault").addEventListener("click", refreshOrgVaultTab);
    if ($("btnS5Refresh")) $("btnS5Refresh").addEventListener("click", refreshSpatialStage5Tab);
    if ($("btnS5RotateLeft")) $("btnS5RotateLeft").addEventListener("click", () => { s5Angle -= 0.25; render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5RotateRight")) $("btnS5RotateRight").addEventListener("click", () => { s5Angle += 0.25; render3DCampusCanvas(s5SceneCache); });

    // Drag to orbit 3D canvas
    const c3d = $("spatial3dCanvas");
    if (c3d) {
      let dragging = false;
      let lastX = 0;
      c3d.addEventListener("mousedown", (e) => { dragging = true; lastX = e.clientX; c3d.style.cursor = "grabbing"; });
      window.addEventListener("mouseup", () => { dragging = false; c3d.style.cursor = "grab"; });
      window.addEventListener("mousemove", (e) => {
        if (!dragging) return;
        s5Angle += (e.clientX - lastX) * 0.01;
        lastX = e.clientX;
        render3DCampusCanvas(s5SceneCache);
      });
    }

    // Provision new org
    const provForm = $("ovProvisionOrgForm");
    if (provForm) {
      provForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(provForm);
        try {
          const res = await apiReq("/api/v1/orgs/provision", {
            method: "POST",
            body: JSON.stringify({
              name: fd.get("name"),
              deployment_tier: fd.get("deployment_tier"),
              preferred_cloud: fd.get("preferred_cloud"),
              campus_name: fd.get("campus_name") || null,
            }),
          });
          showBox("ovProvisionOutput", res, false);
          const sel = $("tenantSelect");
          if (sel && res.organization) {
            const opt = document.createElement("option");
            opt.value = res.organization.tenant_id;
            opt.textContent = `${res.organization.name} (${res.organization.deployment_tier})`;
            sel.appendChild(opt);
            sel.value = res.organization.tenant_id;
            sel.dispatchEvent(new Event("change"));
          }
          provForm.reset();
        } catch (err) {
          showBox("ovProvisionOutput", err.message, true);
        }
      });
    }

    // Configure CMEK
    const cmekForm = $("ovCmekForm");
    if (cmekForm) {
      cmekForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(cmekForm);
        try {
          const r = await apiReq(`/api/v1/vault/${currentTenant()}/cmek`, {
            method: "PUT",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              kms_provider: fd.get("kms_provider"),
              kms_key_uri: fd.get("kms_key_uri"),
            }),
          });
          showBox("ovVaultOutput", r, false);
          renderVaultSummary(r);
        } catch (err) {
          showBox("ovVaultOutput", err.message, true);
        }
      });
    }

    if ($("btnOvRotateKey")) {
      $("btnOvRotateKey").addEventListener("click", async () => {
        try {
          const r = await apiReq(`/api/v1/vault/${currentTenant()}/rotate-key?tenant_id=${encodeURIComponent(currentTenant())}&role=${encodeURIComponent(currentRole())}`, { method: "POST" });
          showBox("ovVaultOutput", r, false);
          renderVaultSummary(r);
        } catch (err) {
          showBox("ovVaultOutput", err.message, true);
        }
      });
    }

    if ($("btnOvExportBackup")) {
      $("btnOvExportBackup").addEventListener("click", async () => {
        try {
          const r = await apiReq(`/api/v1/vault/${currentTenant()}/backup?tenant_id=${encodeURIComponent(currentTenant())}&role=${encodeURIComponent(currentRole())}`, { method: "POST" });
          showBox("ovVaultOutput", { backup_id: r.backup_id, key_version: r.key_version, contains_plaintext_kek: r.contains_plaintext_kek, ciphertext_sha256: r.ciphertext_sha256 }, false);
        } catch (err) {
          showBox("ovVaultOutput", err.message, true);
        }
      });
    }

    if ($("btnOvIssueBreakGlass")) {
      $("btnOvIssueBreakGlass").addEventListener("click", async () => {
        try {
          const r = await apiReq(`/api/v1/vault/${currentTenant()}/emergency-grants`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              grantee_role: "MASTER_ADMIN",
              reason: "Org-approved emergency troubleshooting window",
              scopes: ["workspace_read", "storage_read"],
              ttl_minutes: 30,
            }),
          });
          showBox("ovVaultOutput", r, false);
          refreshOrgVaultTab();
        } catch (err) {
          showBox("ovVaultOutput", err.message, true);
        }
      });
    }

    // Add Cloud / On-Prem Storage Connection
    const stForm = $("ovAddStorageForm");
    if (stForm) {
      stForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(stForm);
        const prov = String(fd.get("provider") || "AWS");
        const regOrAcct = String(fd.get("region_or_acct") || "");
        const ak = String(fd.get("aws_access_key_id") || "").trim();
        const sk = String(fd.get("aws_secret_access_key") || "").trim();
        const st = String(fd.get("aws_session_token") || "").trim();
        let credentials = null;
        if (ak || sk || st) {
          credentials = {
            access_key_id: ak,
            secret_access_key: sk,
          };
          if (st) credentials.session_token = st;
        }
        try {
          const r = await apiReq(`/api/v1/storage/${currentTenant()}/connections`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              name: fd.get("name"),
              provider: prov,
              storage_scope: prov === "ON_PREMISE" ? "ON_PREMISE" : "ORG_CLOUD",
              bucket_or_container: fd.get("bucket_or_container"),
              region: prov === "AWS" || prov === "S3_COMPATIBLE" ? regOrAcct : "",
              storage_account: prov === "AZURE" ? regOrAcct : "",
              project_id: prov === "GCP" ? regOrAcct : "",
              endpoint_url: fd.get("endpoint_url") || "",
              dedicated_db_dsn: fd.get("dedicated_db_dsn") || "",
              auth_mode: st ? "IAM_ROLE_STS" : (ak ? "SCOPED_ACCESS_KEYS" : ""),
              credentials,
            }),
          });
          showBox("ovStorageOutput", r, false);
          stForm.reset();
          refreshOrgVaultTab();
        } catch (err) {
          showBox("ovStorageOutput", err.message, true);
        }
      });
    }

    // Personal Private Vault
    async function loadPersonalVault() {
      const owner = ($("ovPersonalOwnerInput") || {}).value || "member@horizon.edu";
      const el = $("ovPersonalVaultList");
      if (!el) return;
      try {
        const r = await apiReq(`/api/v1/storage/${currentTenant()}/personal-vault?owner_id=${encodeURIComponent(owner)}&requester_id=${encodeURIComponent(owner)}&tenant_id=${encodeURIComponent(currentTenant())}&role=${encodeURIComponent(currentRole())}`);
        el.innerHTML = (r.items || []).length
          ? r.items.map((it) => `<div style="padding:6px 8px;border:1px solid #1e293b;border-radius:8px;background:#0a1222"><strong>${esc(it.title)}</strong> <span class="badge AVAILABLE">${esc(it.category)}</span><div class="muted" style="font-size:0.75rem">${esc(it.content)}</div></div>`).join("")
          : `<div class="muted">Your private vault is empty.</div>`;
      } catch (err) {
        el.innerHTML = `<div style="color:#fca5a5">${esc(err.message)}</div>`;
      }
    }
    if ($("btnLoadPersonalVault")) $("btnLoadPersonalVault").addEventListener("click", loadPersonalVault);

    const pvForm = $("ovAddPersonalForm");
    if (pvForm) {
      pvForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(pvForm);
        const owner = ($("ovPersonalOwnerInput") || {}).value || "member@horizon.edu";
        try {
          await apiReq(`/api/v1/storage/${currentTenant()}/personal-vault`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              owner_id: owner,
              requester_id: owner,
              title: fd.get("title"),
              category: fd.get("category"),
              content: fd.get("content"),
            }),
          });
          pvForm.reset();
          loadPersonalVault();
        } catch (err) {
          alert(err.message);
        }
      });
    }

    // Org Profile (About, WhatsApp & Social Links)
    const profForm = $("ovOrgProfileForm");
    if (profForm) {
      profForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const waLinks = [];
        const waLabel = ($("ovProfWaLabel") || {}).value || "";
        const waUrl = ($("ovProfWaUrl") || {}).value || "";
        if (waLabel.trim() && waUrl.trim()) {
          waLinks.push({ label: waLabel.trim(), url: waUrl.trim(), audience: "All Members" });
        }
        try {
          const r = await apiReq(`/api/v1/org-profile/${currentTenant()}`, {
            method: "PUT",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              display_name: ($("ovProfName") || {}).value || "",
              tagline: ($("ovProfTagline") || {}).value || "",
              about_summary: ($("ovProfAbout") || {}).value || "",
              website_url: ($("ovProfWebsite") || {}).value || "",
              whatsapp_links: waLinks,
              social_links: {
                linkedin: ($("ovProfLinkedin") || {}).value || "",
                instagram: ($("ovProfInstagram") || {}).value || "",
                youtube: ($("ovProfYoutube") || {}).value || "",
                twitter_x: ($("ovProfTwitter") || {}).value || "",
                facebook: ($("ovProfFacebook") || {}).value || "",
                github: ($("ovProfGithub") || {}).value || "",
              },
            }),
          });
          renderOrgProfile(r);
        } catch (err) {
          alert(err.message);
        }
      });
    }

    // Reading Materials
    const matForm = $("ovAddMaterialForm");
    if (matForm) {
      matForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(matForm);
        try {
          await apiReq(`/api/v1/org-workspace/${currentTenant()}/materials`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              title: fd.get("title"),
              discipline: fd.get("discipline"),
              category: fd.get("category"),
              storage_target: fd.get("storage_target"),
              resource_url: fd.get("resource_url") || "",
              summary: fd.get("summary") || "",
            }),
          });
          matForm.reset();
          refreshOrgVaultTab();
        } catch (err) {
          alert(err.message);
        }
      });
    }

    // Workflow Stages & Custom Tasks
    if ($("btnSaveWorkflowStages")) {
      $("btnSaveWorkflowStages").addEventListener("click", async () => {
        const stages = String(($("ovWorkflowStagesInput") || {}).value || "").split(",").map((s) => s.trim()).filter(Boolean);
        try {
          await apiReq(`/api/v1/org-workspace/${currentTenant()}/workflow-schema`, {
            method: "PUT",
            body: JSON.stringify({ tenant_id: currentTenant(), role: currentRole(), stages }),
          });
          refreshOrgVaultTab();
        } catch (err) {
          alert(err.message);
        }
      });
    }

    const taskForm = $("ovAddTaskForm");
    if (taskForm) {
      taskForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(taskForm);
        try {
          await apiReq(`/api/v1/org-workspace/${currentTenant()}/tasks`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              title: fd.get("title"),
              item_type: fd.get("item_type"),
              assignee: fd.get("assignee"),
              due_date: fd.get("due_date") || "",
              priority: fd.get("priority"),
              custom_values: { note: fd.get("custom_note") || "" },
            }),
          });
          taskForm.reset();
          refreshOrgVaultTab();
        } catch (err) {
          alert(err.message);
        }
      });
    }

    // Stage 5 Manual Builders: Discipline, CoE, Campus Area, Building
    const discForm = $("s5AddDisciplineForm");
    if (discForm) {
      discForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(discForm);
        try {
          await apiReq(`/api/v1/campus/${currentTenant()}/disciplines`, {
            method: "POST",
            body: JSON.stringify({ tenant_id: currentTenant(), role: currentRole(), name: fd.get("name"), code: fd.get("code") }),
          });
          discForm.reset();
          refreshSpatialStage5Tab();
        } catch (err) { alert(err.message); }
      });
    }

    const coeForm = $("s5AddCoeForm");
    if (coeForm) {
      coeForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(coeForm);
        const focus = String(fd.get("focus_areas") || "").split(",").map((s) => s.trim()).filter(Boolean);
        try {
          await apiReq(`/api/v1/campus/${currentTenant()}/coes`, {
            method: "POST",
            body: JSON.stringify({ tenant_id: currentTenant(), role: currentRole(), name: fd.get("name"), focus_areas: focus }),
          });
          coeForm.reset();
          refreshSpatialStage5Tab();
        } catch (err) { alert(err.message); }
      });
    }

    const areaForm = $("s5AddAreaForm");
    if (areaForm) {
      areaForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(areaForm);
        try {
          await apiReq(`/api/v1/campus/${currentTenant()}/areas`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              name: fd.get("name"),
              area_type: fd.get("area_type"),
              capacity: Number(fd.get("capacity") || 100),
              operating_hours: fd.get("operating_hours") || "06:00 - 21:00",
            }),
          });
          areaForm.reset();
          refreshSpatialStage5Tab();
        } catch (err) { alert(err.message); }
      });
    }

    const bldgForm = $("s5AddBuildingForm");
    if (bldgForm) {
      bldgForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(bldgForm);
        try {
          await apiReq(`/api/v1/campus/${currentTenant()}/buildings`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              name: fd.get("name"),
              floors_count: Number(fd.get("floors_count") || 2),
            }),
          });
          bldgForm.reset();
          refreshSpatialStage5Tab();
        } catch (err) { alert(err.message); }
      });
    }

    // Stage 5.2 Text-to-Campus
    async function runTextToCampus(autoPublish) {
      try {
        const r = await apiReq(`/api/v1/spatial/${currentTenant()}/generate-from-prompt`, {
          method: "POST",
          body: JSON.stringify({
            tenant_id: currentTenant(),
            role: currentRole(),
            prompt: ($("s5PromptInput") || {}).value || "",
            auto_publish: autoPublish,
          }),
        });
        showBox("s5PromptOutput", r, false);
        if (autoPublish) refreshSpatialStage5Tab();
      } catch (err) {
        showBox("s5PromptOutput", err.message, true);
      }
    }
    if ($("btnS5GenerateDraft")) $("btnS5GenerateDraft").addEventListener("click", () => runTextToCampus(false));
    if ($("btnS5GeneratePublish")) $("btnS5GeneratePublish").addEventListener("click", () => runTextToCampus(true));

    // Stage 5.3 Blueprint Extractor
    async function runBlueprintExtract(autoPublish) {
      const fileInput = $("s5BlueprintFile");
      const file = fileInput && fileInput.files && fileInput.files[0];
      let b64 = "";
      let fname = "campus-blueprint.png";
      if (file) {
        fname = file.name;
        b64 = await new Promise((resolve) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || "").split(",").pop() || "");
          reader.readAsDataURL(file);
        });
      }
      try {
        const r = await apiReq(`/api/v1/spatial/${currentTenant()}/extract-blueprint`, {
          method: "POST",
          body: JSON.stringify({
            tenant_id: currentTenant(),
            role: currentRole(),
            filename: fname,
            blueprint_notes: ($("s5BlueprintNotes") || {}).value || "",
            blueprint_base64: b64,
            auto_publish: autoPublish,
          }),
        });
        showBox("s5BlueprintOutput", r, false);
        if (autoPublish) refreshSpatialStage5Tab();
      } catch (err) {
        showBox("s5BlueprintOutput", err.message, true);
      }
    }
    if ($("btnS5ExtractDraft")) $("btnS5ExtractDraft").addEventListener("click", () => runBlueprintExtract(false));
    if ($("btnS5ExtractPublish")) $("btnS5ExtractPublish").addEventListener("click", () => runBlueprintExtract(true));

    // Stage 5.4 Tier 3 OmniSpace-Spatial-7B Config & Dataset Export
    if ($("btnS5SaveTier3Config")) {
      $("btnS5SaveTier3Config").addEventListener("click", async () => {
        try {
          const r = await apiReq(`/api/v1/spatial/${currentTenant()}/tier3-config`, {
            method: "PUT",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              training_opt_in: Boolean(($("s5TrainingOptInToggle") || {}).checked),
              local_llm_url: ($("s5LocalLlmUrl") || {}).value || "",
              local_llm_model: ($("s5LocalLlmModel") || {}).value || "omnispace-spatial-7b",
            }),
          });
          showBox("s5Tier3Output", r, false);
          renderTier3Config(r);
        } catch (err) {
          showBox("s5Tier3Output", err.message, true);
        }
      });
    }

    if ($("btnS5DownloadDataset")) {
      $("btnS5DownloadDataset").addEventListener("click", () => {
        const url = `/api/v1/spatial/${encodeURIComponent(currentTenant())}/training-dataset.jsonl?tenant_id=${encodeURIComponent(currentTenant())}&role=${encodeURIComponent(currentRole())}`;
        window.open(url, "_blank");
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindEvents);
  } else {
    bindEvents();
  }
})();
