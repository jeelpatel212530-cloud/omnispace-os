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
    const res = await fetch(url, Object.assign({ credentials: "same-origin", headers: { "Content-Type": "application/json" } }, opts || {}));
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

  function triggerFileDownload(blob, filename) {
    if (typeof window.omnispaceTriggerBlobDownload === "function") {
      window.omnispaceTriggerBlobDownload(blob, filename);
      return;
    }
    const objectUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objectUrl;
    a.download = filename;
    a.rel = "noopener";
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      a.remove();
      URL.revokeObjectURL(objectUrl);
    }, 1500);
  }

  function notifyToast(msg, isErr) {
    if (typeof window.toast === "function") window.toast(msg, Boolean(isErr));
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
  // WAVE 2 + STAGE 5.1-5.4: 3D ARCHITECTURAL DIGITAL TWIN & SPATIAL AI
  // =========================================================================
  let s5Yaw = 0.62;      // Horizontal orbit angle (radians)
  let s5Pitch = 0.56;    // Vertical tilt: +1.48 = Top Plan, 0 = Eye-Level, -1.48 = Bottom Underside
  let s5Zoom = 1.05;     // Camera zoom scale
  let s5PanX = 0;        // Screen-space pan X (Shift+Drag or Right-Drag)
  let s5PanY = 0;        // Screen-space pan Y
  let s5FloorFilter = "ALL";
  let s5Cutaway = true;
  let s5ExplodeFloors = false;
  let s5ShowWashrooms = true;
  let s5ShowUtilities = true;
  let s5SceneCache = null;
  let s5HitRegions = [];
  let s5SelectedKey = null;

  function clampPitch(p) {
    return Math.max(-1.48, Math.min(1.48, p));
  }

  function clampZoom(z) {
    return Math.max(0.55, Math.min(2.4, z));
  }

  function hexToRgb(hex) {
    const clean = String(hex || "#38bdf8").replace("#", "");
    const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean.padEnd(6, "0");
    const n = parseInt(full.slice(0, 6), 16);
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
  }

  function shadeHex(hex, factor, alpha) {
    const c = hexToRgb(hex);
    const r = Math.max(0, Math.min(255, Math.round(c.r * factor)));
    const g = Math.max(0, Math.min(255, Math.round(c.g * factor)));
    const b = Math.max(0, Math.min(255, Math.round(c.b * factor)));
    return `rgba(${r},${g},${b},${alpha == null ? 1 : alpha})`;
  }

  async function refreshSpatialStage5Tab() {
    const tid = currentTenant();
    const role = currentRole();
    try {
      const [overview, scene] = await Promise.all([
        apiReq(`/api/v1/campus/${tid}/overview?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(role)}`),
        apiReq(`/api/v1/spatial/${tid}/scene-3d`),
      ]);
      s5SceneCache = scene;
      populateFloorFilter(scene);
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
  window.refreshOmniSpace3D = refreshSpatialStage5Tab;

  function populateFloorFilter(scene) {
    if (!scene) return;
    const sel = $("s5FloorFilter");
    let maxFloors = 1;
    (scene.buildings_3d || []).forEach((b) => {
      if ((b.floor_count || 1) > maxFloors) maxFloors = b.floor_count;
    });
    if (sel) {
      const prev = sel.value || "ALL";
      let html = `<option value="ALL">All Floors (Stacked)</option>`;
      for (let i = 0; i < maxFloors; i++) {
        html += `<option value="${i}">Floor ${i + 1} Only</option>`;
      }
      sel.innerHTML = html;
      if (prev !== "ALL" && Number(prev) < maxFloors) {
        sel.value = prev;
        s5FloorFilter = prev;
      } else {
        sel.value = "ALL";
        s5FloorFilter = "ALL";
      }
    }
    const bSel = $("s5UnitBuildingSelect");
    if (bSel) {
      const prevB = bSel.value;
      const bldgs = scene.buildings_3d || [];
      bSel.innerHTML = bldgs.length
        ? bldgs.map((b) => `<option value="${esc(b.building_id)}">${esc(b.name)} (${b.floor_count || 1}F)</option>`).join("")
        : `<option value="">No buildings yet</option>`;
      if (prevB && bldgs.some((b) => b.building_id === prevB)) bSel.value = prevB;
    }
  }

  // True 3D camera projection supporting full Yaw (left/right) and Pitch (top & bottom rotation)
  function project3D(x, y, z, cx, cy, scale) {
    const cosY = Math.cos(s5Yaw);
    const sinY = Math.sin(s5Yaw);
    const cosP = Math.cos(s5Pitch);
    const sinP = Math.sin(s5Pitch);

    // Center slightly vertically around mid-building height
    const yc = y - 2.6;
    // Rotate around Y axis (yaw)
    const rx = x * cosY - z * sinY;
    const rz = x * sinY + z * cosY;
    // Rotate around X axis (pitch: +top, -bottom)
    const ry2 = yc * cosP - rz * sinP;
    const rz2 = yc * sinP + rz * cosP;

    // Gentle perspective foreshortening for architectural clarity
    const camDist = 115.0;
    const persp = camDist / Math.max(35.0, camDist - rz2);
    return {
      sx: cx + rx * scale * persp,
      sy: cy - ry2 * scale * persp,
      depth: rz2,
      persp,
    };
  }

  function drawQuad(ctx, pts, fillStyle, strokeStyle, lineWidth) {
    ctx.beginPath();
    ctx.moveTo(pts[0].sx, pts[0].sy);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].sx, pts[i].sy);
    ctx.closePath();
    if (fillStyle) {
      ctx.fillStyle = fillStyle;
      ctx.fill();
    }
    if (strokeStyle) {
      ctx.strokeStyle = strokeStyle;
      ctx.lineWidth = lineWidth || 1;
      ctx.stroke();
    }
  }

  function drawLine3D(ctx, x1, y1, z1, x2, y2, z2, cx, cy, scale, stroke, lw) {
    const a = project3D(x1, y1, z1, cx, cy, scale);
    const b = project3D(x2, y2, z2, cx, cy, scale);
    ctx.beginPath();
    ctx.moveTo(a.sx, a.sy);
    ctx.lineTo(b.sx, b.sy);
    ctx.strokeStyle = stroke;
    ctx.lineWidth = lw || 1;
    ctx.stroke();
  }

  function drawInteriorDetails(ctx, item, cx, cy, scale) {
    const { x, y, z, w, d } = item;
    const fy = y + 0.08;
    const ftype = item.furniture_type;

    if (item.kind === "WASHROOM") {
      // Draw tiled floor lines + cubicle partitions + sink counter
      const stalls = item.gender_type === "ACCESSIBLE" ? 1 : 3;
      const hw = w / 2 - 0.15;
      const hd = d / 2 - 0.15;
      // Sink counter along east wall
      drawLine3D(ctx, x + hw - 0.35, fy, z - hd, x + hw - 0.35, fy, z + hd, cx, cy, scale, "rgba(224,242,254,0.85)", 1.3);
      // Stall dividers along north/south
      for (let s = 1; s <= stalls; s++) {
        const sx = x - hw + ((w - 0.65) * s) / (stalls + 1);
        drawLine3D(ctx, sx, fy, z - hd, sx, fy, z + hd * 0.35, cx, cy, scale, "rgba(186,230,253,0.75)", 1.1);
      }
      // Door marker on west side (corridor facing)
      drawLine3D(ctx, x - w / 2, fy + 0.05, z - 0.35, x - w / 2, fy + 0.05, z + 0.35, cx, cy, scale, "#fef08a", 2.4);
      return;
    }

    if (item.kind === "CORE") {
      const hw = w / 2 - 0.18;
      const hd = d / 2 - 0.18;
      if (item.core_type === "STAIRWELL") {
        // Stepped stair treads
        for (let i = -2; i <= 2; i++) {
          const sz = z + (i * hd) / 2.6;
          drawLine3D(ctx, x - hw, fy, sz, x + hw, fy, sz, cx, cy, scale, "rgba(241,245,249,0.78)", 1.2);
        }
      } else {
        // Elevator X-shaft cross
        drawLine3D(ctx, x - hw, fy, z - hd, x + hw, fy, z + hd, cx, cy, scale, "rgba(226,232,240,0.75)", 1.1);
        drawLine3D(ctx, x + hw, fy, z - hd, x - hw, fy, z + hd, cx, cy, scale, "rgba(226,232,240,0.75)", 1.1);
      }
      return;
    }

    if (item.kind !== "ROOM" && item.kind !== "STORAGE" && item.kind !== "UTILITY") return;
    const hw = Math.max(0.25, w / 2 - 0.22);
    const hd = Math.max(0.2, d / 2 - 0.2);

    // Corridor-facing door opening highlight
    if (item.door_side === "NORTH" || item.door_side === "SOUTH") {
      const doorZ = item.door_side === "SOUTH" ? z + d / 2 : z - d / 2;
      drawLine3D(ctx, x - 0.42, fy + 0.05, doorZ, x + 0.42, fy + 0.05, doorZ, cx, cy, scale, "#fde047", 2.5);
    } else if (item.kind === "STORAGE" || item.kind === "UTILITY") {
      drawLine3D(ctx, x + w / 2, fy + 0.05, z - 0.22, x + w / 2, fy + 0.05, z + 0.22, cx, cy, scale, "#fde047", 2.2);
    }

    // Realistic interior schematics for Storages, MEP Utilities & Vertical Rooms
    if (ftype === "storage_racks" || ftype === "archive_vault") {
      for (let i = -1; i <= 1; i++) {
        const sx = x + i * (hw * 0.55);
        drawLine3D(ctx, sx, fy, z - hd * 0.85, sx, fy, z + hd * 0.85, cx, cy, scale, "rgba(254,243,199,0.85)", 1.8);
      }
      drawLine3D(ctx, x - hw * 0.75, fy, z, x + hw * 0.75, fy, z, cx, cy, scale, "rgba(251,191,36,0.55)", 1.0);
    } else if (ftype === "cold_storage") {
      drawLine3D(ctx, x - hw * 0.7, fy, z - hd * 0.7, x + hw * 0.7, fy, z + hd * 0.7, cx, cy, scale, "#bae6fd", 1.6);
      drawLine3D(ctx, x + hw * 0.7, fy, z - hd * 0.7, x - hw * 0.7, fy, z + hd * 0.7, cx, cy, scale, "#bae6fd", 1.6);
      drawLine3D(ctx, x - hw * 0.8, fy, z, x + hw * 0.8, fy, z, cx, cy, scale, "#38bdf8", 1.6);
    } else if (ftype === "electrical_panel" || ftype === "ups_battery") {
      drawLine3D(ctx, x - hw * 0.65, fy, z - hd * 0.5, x + hw * 0.15, fy, z, cx, cy, scale, "#fde047", 2.0);
      drawLine3D(ctx, x + hw * 0.15, fy, z, x - hw * 0.15, fy, z, cx, cy, scale, "#fde047", 2.0);
      drawLine3D(ctx, x - hw * 0.15, fy, z, x + hw * 0.65, fy, z + hd * 0.5, cx, cy, scale, "#fde047", 2.0);
    } else if (ftype === "hvac_ahu" || ftype === "pump_room") {
      drawLine3D(ctx, x - hw * 0.75, fy, z - hd * 0.4, x + hw * 0.75, fy, z - hd * 0.4, cx, cy, scale, "#a7f3d0", 1.8);
      drawLine3D(ctx, x - hw * 0.75, fy, z + hd * 0.4, x + hw * 0.75, fy, z + hd * 0.4, cx, cy, scale, "#a7f3d0", 1.8);
      drawLine3D(ctx, x, fy, z - hd * 0.65, x, fy, z + hd * 0.65, cx, cy, scale, "#34d399", 1.6);
    } else if (ftype === "server_racks") {
      for (let r = -1; r <= 1; r++) {
        const rz = z + r * (hd * 0.55);
        drawLine3D(ctx, x - hw * 0.65, fy, rz, x + hw * 0.65, fy, rz, cx, cy, scale, "#c4b5fd", 2.2);
      }
    } else if (ftype === "hospital_beds") {
      [-0.45, 0.45].forEach((ox) => {
        [-0.45, 0.45].forEach((oz) => {
          const bx = x + ox * hw;
          const bz = z + oz * hd;
          drawLine3D(ctx, bx - 0.32, fy, bz, bx + 0.32, fy, bz, cx, cy, scale, "rgba(255,255,255,0.85)", 2.2);
        });
      });
    } else if (ftype === "ot_table") {
      drawLine3D(ctx, x - 0.55, fy, z, x + 0.55, fy, z, cx, cy, scale, "#fecaca", 2.6);
      drawLine3D(ctx, x, fy, z - 0.45, x, fy, z + 0.45, cx, cy, scale, "#fecaca", 2.6);
    } else if (ftype === "conference_table") {
      const p1 = project3D(x - hw * 0.55, fy, z - hd * 0.3, cx, cy, scale);
      const p2 = project3D(x + hw * 0.55, fy, z - hd * 0.3, cx, cy, scale);
      const p3 = project3D(x + hw * 0.55, fy, z + hd * 0.3, cx, cy, scale);
      const p4 = project3D(x - hw * 0.55, fy, z + hd * 0.3, cx, cy, scale);
      drawQuad(ctx, [p1, p2, p3, p4], "rgba(226,232,240,0.45)", "rgba(255,255,255,0.75)", 1);
    } else if (ftype === "apartment_suite") {
      drawLine3D(ctx, x, fy, z - hd, x, fy, z + hd * 0.5, cx, cy, scale, "rgba(241,245,249,0.75)", 1.3);
      drawLine3D(ctx, x - hw, fy, z, x + hw * 0.5, fy, z, cx, cy, scale, "rgba(241,245,249,0.75)", 1.3);
    } else if (ftype === "refuge_zone") {
      drawLine3D(ctx, x - hw, fy, z - hd, x + hw, fy, z + hd, cx, cy, scale, "#fef08a", 1.8);
      drawLine3D(ctx, x + hw, fy, z - hd, x - hw, fy, z + hd, cx, cy, scale, "#fef08a", 1.8);
    } else {
      for (let r = -1; r <= 1; r++) {
        const rz = z + r * (hd * 0.52);
        drawLine3D(ctx, x - hw * 0.72, fy, rz, x + hw * 0.72, fy, rz, cx, cy, scale, "rgba(226,232,240,0.68)", 1.5);
      }
    }
  }

  function drawArchitecturalBox(ctx, item, cx, cy, scale) {
    const { x, y, z, w, h, d, color } = item;
    const hw = w / 2;
    const hd = d / 2;
    const cutawayRoom = s5Cutaway && (item.kind === "ROOM" || item.kind === "WASHROOM" || item.kind === "CORE" || item.kind === "STORAGE" || item.kind === "UTILITY");
    const drawH = cutawayRoom ? Math.min(h, 1.35) : h;

    const p = [
      project3D(x - hw, y, z - hd, cx, cy, scale),         // 0: bottom-NW
      project3D(x + hw, y, z - hd, cx, cy, scale),         // 1: bottom-NE
      project3D(x + hw, y, z + hd, cx, cy, scale),         // 2: bottom-SE
      project3D(x - hw, y, z + hd, cx, cy, scale),         // 3: bottom-SW
      project3D(x - hw, y + drawH, z - hd, cx, cy, scale), // 4: top-NW
      project3D(x + hw, y + drawH, z - hd, cx, cy, scale), // 5: top-NE
      project3D(x + hw, y + drawH, z + hd, cx, cy, scale), // 6: top-SE
      project3D(x - hw, y + drawH, z + hd, cx, cy, scale), // 7: top-SW
    ];

    const isSelected = s5SelectedKey && item.hitKey === s5SelectedKey;
    const strokeCol = isSelected ? "#facc15" : (item.stroke || "rgba(226,232,240,0.55)");
    const strokeW = isSelected ? 2.2 : (item.kind === "SLAB" ? 1.1 : 1.0);

    // 6 faces with depth + directional shading (supports both Top and Bottom views cleanly!)
    const faces = [
      { idx: [0, 3, 2, 1], shade: 0.48, alpha: item.alphaBottom || 0.92, role: "BOTTOM" },
      { idx: [4, 5, 6, 7], shade: 1.08, alpha: cutawayRoom ? 0.16 : (item.alphaTop || 0.9), role: "TOP" },
      { idx: [0, 1, 5, 4], shade: 0.72, alpha: cutawayRoom ? 0.56 : 0.78, role: "NORTH" },
      { idx: [1, 2, 6, 5], shade: 0.85, alpha: cutawayRoom ? 0.56 : 0.82, role: "EAST" },
      { idx: [2, 3, 7, 6], shade: 0.65, alpha: cutawayRoom ? 0.56 : 0.75, role: "SOUTH" },
      { idx: [3, 0, 4, 7], shade: 0.78, alpha: cutawayRoom ? 0.56 : 0.8, role: "WEST" },
    ];

    // Sort faces back-to-front by average projected depth
    faces.forEach((f) => {
      f.avgDepth = (p[f.idx[0]].depth + p[f.idx[1]].depth + p[f.idx[2]].depth + p[f.idx[3]].depth) / 4;
    });
    faces.sort((a, b) => a.avgDepth - b.avgDepth);

    // Draw interior floor pad first if cutaway and viewing from above
    if (cutawayRoom && s5Pitch >= -0.05) {
      drawQuad(ctx, [p[0], p[1], p[2], p[3]], shadeHex(color, 0.88, 0.75), strokeCol, strokeW);
      drawInteriorDetails(ctx, item, cx, cy, scale);
    }

    faces.forEach((f) => {
      if (cutawayRoom && f.role === "TOP") {
        // Draw crisp open-top wall rim only so interior stays clear
        drawQuad(ctx, f.idx.map((i) => p[i]), null, isSelected ? "#facc15" : shadeHex(color, 1.35, 0.9), isSelected ? 2.2 : 1.3);
        return;
      }
      if (cutawayRoom && f.role === "BOTTOM" && s5Pitch >= -0.05) {
        return; // Already painted as interior floor pad
      }
      const pts = f.idx.map((i) => p[i]);
      drawQuad(ctx, pts, shadeHex(color, f.shade, f.alpha), strokeCol, strokeW);
    });

    // Register clickable hit region using bounding screen box
    if (item.clickable) {
      const xs = p.map((pt) => pt.sx);
      const ys = p.map((pt) => pt.sy);
      s5HitRegions.push({
        minX: Math.min(...xs), maxX: Math.max(...xs),
        minY: Math.min(...ys), maxY: Math.max(...ys),
        depth: item.depth,
        item,
      });
    }

    // Crisp pill label
    if (item.label) {
      const labelY = s5Pitch < -0.25 ? y - 0.35 : y + drawH + 0.32;
      const anchor = project3D(x, labelY, z, cx, cy, scale);
      const isCompact = item.kind === "WASHROOM" || item.kind === "STORAGE" || item.kind === "UTILITY";
      ctx.font = isCompact ? "bold 9.5px system-ui, sans-serif" : "bold 10.5px system-ui, sans-serif";
      const tw = ctx.measureText(item.label).width;
      const padX = 5;
      const bh = 15;
      let pillBg = "rgba(2,6,23,0.84)";
      if (isSelected) pillBg = "rgba(250,204,21,0.95)";
      else if (item.kind === "WASHROOM") pillBg = "rgba(8,145,178,0.92)";
      else if (item.kind === "STORAGE") pillBg = "rgba(180,83,9,0.92)";
      else if (item.kind === "UTILITY") pillBg = "rgba(109,40,217,0.92)";
      ctx.fillStyle = pillBg;
      ctx.beginPath();
      ctx.roundRect(anchor.sx - tw / 2 - padX, anchor.sy - bh / 2, tw + padX * 2, bh, 4);
      ctx.fill();
      ctx.strokeStyle = isSelected ? "#fef08a" : "rgba(148,163,184,0.45)";
      ctx.lineWidth = 0.8;
      ctx.stroke();
      ctx.fillStyle = isSelected ? "#0f172a" : "#f8fafc";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(item.label, anchor.sx, anchor.sy);
    }
  }

  function render3DCampusCanvas(scene) {
    const canvas = $("spatial3dCanvas");
    if (!canvas || !scene) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const cssW = canvas.clientWidth || 1040;
    const cssH = canvas.clientHeight || 540;
    if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
      canvas.width = Math.round(cssW * dpr);
      canvas.height = Math.round(cssH * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    // Subtle radial architectural backdrop
    const grad = ctx.createRadialGradient(cssW * 0.5, cssH * 0.45, 40, cssW * 0.5, cssH * 0.5, cssW * 0.72);
    grad.addColorStop(0, "#0b1528");
    grad.addColorStop(1, "#020617");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, cssW, cssH);

    const cx = cssW / 2 + s5PanX;
    const cy = cssH * 0.54 + s5PanY;
    const scale = 12.2 * s5Zoom;
    s5HitRegions = [];

    // Ground architectural grid (y = 0)
    ctx.strokeStyle = s5Pitch < 0 ? "rgba(56,189,248,0.16)" : "rgba(51,65,85,0.48)";
    ctx.lineWidth = 1;
    for (let g = -36; g <= 36; g += 6) {
      drawLine3D(ctx, g, 0, -28, g, 0, 28, cx, cy, scale, ctx.strokeStyle, 1);
      drawLine3D(ctx, -36, 0, g, 36, 0, g, cx, cy, scale, ctx.strokeStyle, 1);
    }

    const drawables = [];
    const pushBox = (obj) => {
      obj.depth = project3D(obj.x, obj.y + obj.h * 0.5, obj.z, cx, cy, scale).depth;
      drawables.push(obj);
    };

    // 1. Outdoor & Common Campus Areas (Gardens, Cafeteria, OAT, Sports Complex)
    (scene.campus_areas_3d || []).forEach((a) => {
      const c = a.coords_3d || { x: 0, y: 0, z: 18, w: 12, d: 8, h: 2 };
      pushBox({
        kind: "AREA",
        hitKey: `area:${a.area_id || a.name}`,
        clickable: true,
        meta: a,
        x: c.x, y: c.y || 0, z: c.z, w: c.w, h: c.h || 2, d: c.d,
        color: a.color || "#22C55E",
        label: a.name,
      });
    });

    // 2. Detailed Multi-Floor Building Architecture (Slabs, Columns, Corridors, Rooms, Storages, Utilities, Washrooms, Cores)
    let totalWashrooms = 0;
    let totalRooms = 0;
    let totalStorages = 0;
    let totalUtilities = 0;
    const buildingHeaders = [];
    const explodeStep = s5ExplodeFloors && s5FloorFilter === "ALL" ? 3.4 : 0;

    (scene.buildings_3d || []).forEach((b) => {
      const floorsArch = b.floors_architecture || [];
      totalWashrooms += b.washrooms_count || 0;
      const fp = b.footprint || { w: 18, d: 12.6, floor_height: 4.2, total_height: 8.6 };
      const orig = b.origin || { x: 0, z: 0 };

      // Structural Foundation Plinth (clearly visible when rotating to Bottom View!)
      pushBox({
        kind: "PLINTH",
        clickable: false,
        x: orig.x, y: -0.55, z: orig.z, w: fp.w + 0.8, h: 0.55, d: fp.d + 0.8,
        color: b.facade_color || "#1E293B",
        stroke: "#38bdf8",
        alphaTop: 0.85,
        alphaBottom: 0.96,
      });

      floorsArch.forEach((fl) => {
        if (s5FloorFilter !== "ALL" && Number(s5FloorFilter) !== fl.floor_index) return;
        const yLift = fl.floor_index * explodeStep;

        // Floor Slab
        const sb = fl.slab_box;
        pushBox({
          kind: "SLAB",
          clickable: false,
          x: sb.x, y: sb.y + yLift, z: sb.z, w: sb.w, h: sb.h, d: sb.d,
          color: fl.is_refuge_floor ? "#7f1d1d" : (b.slab_color || "#334155"),
          stroke: fl.is_refuge_floor ? "#ef4444" : "#64748b",
          alphaTop: 0.88,
          alphaBottom: 0.92,
        });

        // Structural Perimeter Columns (realistic RCC architectural pillars)
        const colH = s5Cutaway ? 1.5 : fp.floor_height - 0.32;
        const colOffsetsX = [-sb.w / 2 + 0.35, 0, sb.w / 2 - 0.35];
        const colOffsetsZ = [-sb.d / 2 + 0.35, sb.d / 2 - 0.35];
        colOffsetsX.forEach((ox) => {
          colOffsetsZ.forEach((oz) => {
            pushBox({
              kind: "COLUMN",
              clickable: false,
              x: sb.x + ox, y: sb.y + sb.h + yLift, z: sb.z + oz, w: 0.42, h: colH, d: 0.42,
              color: "#64748b",
              stroke: "rgba(203,213,225,0.65)",
              alphaTop: 0.95,
            });
          });
        });

        // Central Corridor Strip
        const cb = fl.corridor_box;
        pushBox({
          kind: "CORRIDOR",
          clickable: false,
          x: cb.x, y: cb.y + yLift, z: cb.z, w: cb.w, h: cb.h, d: cb.d,
          color: b.corridor_color || "#475569",
          stroke: "#94a3b8",
          alphaTop: 0.92,
        });

        // Detailed Rooms + Custom Placed Storages & Utilities
        (fl.rooms || []).forEach((r) => {
          const ucat = String(r.unit_category || "ROOM").toUpperCase();
          if ((ucat === "STORAGE" || ucat === "UTILITY") && !s5ShowUtilities) return;
          if (ucat === "STORAGE") totalStorages += 1;
          else if (ucat === "UTILITY") totalUtilities += 1;
          else totalRooms += 1;
          const bx = r.box;
          pushBox({
            kind: ucat,
            hitKey: `room:${r.space_id}`,
            clickable: true,
            meta: Object.assign({ building_name: b.name, vertical_id: b.vertical_id }, r),
            x: bx.x, y: bx.y + yLift, z: bx.z, w: bx.w, h: bx.h, d: bx.d,
            color: r.bms_exclusion_zone ? "#EF4444" : (r.color_hex || (ucat === "STORAGE" ? "#D97706" : ucat === "UTILITY" ? "#7C3AED" : "#10B981")),
            door_side: r.door_side,
            furniture_type: r.furniture_type,
            label: `${r.code}${r.bms_exclusion_zone ? " 🔒" : ""}`,
          });
        });

        // Dedicated Floor MEP Utilities & Supply Storages
        if (s5ShowUtilities) {
          (fl.utilities_and_storages || []).forEach((us) => {
            const ucat = String(us.unit_category || "UTILITY").toUpperCase();
            if (ucat === "STORAGE") totalStorages += 1;
            else totalUtilities += 1;
            const bx = us.box;
            pushBox({
              kind: ucat,
              hitKey: `us:${us.unit_id}`,
              clickable: true,
              meta: Object.assign({ building_name: b.name, vertical_id: b.vertical_id }, us),
              x: bx.x, y: bx.y + yLift, z: bx.z, w: bx.w, h: bx.h, d: bx.d,
              color: us.color_hex || (ucat === "STORAGE" ? "#D97706" : "#7C3AED"),
              furniture_type: us.furniture_type,
              label: `${us.code}${us.bms_exclusion_zone ? " ⚡" : ""}`,
            });
          });
        }

        // Dedicated Washrooms (Men, Women, Accessible/Unisex) & Elevator/Stair Cores
        if (s5ShowWashrooms) {
          (fl.washrooms || []).forEach((wc) => {
            const bx = wc.box;
            pushBox({
              kind: "WASHROOM",
              hitKey: `wc:${wc.washroom_id}`,
              clickable: true,
              meta: Object.assign({ building_name: b.name, vertical_id: b.vertical_id }, wc),
              x: bx.x, y: bx.y + yLift, z: bx.z, w: bx.w, h: bx.h, d: bx.d,
              color: wc.color_hex || "#06B6D4",
              gender_type: wc.gender_type,
              label: wc.code,
            });
          });
          (fl.vertical_core || []).forEach((vc) => {
            const bx = vc.box;
            pushBox({
              kind: "CORE",
              hitKey: `core:${vc.core_id}`,
              clickable: true,
              meta: Object.assign({ building_name: b.name, vertical_id: b.vertical_id }, vc),
              x: bx.x, y: bx.y + yLift, z: bx.z, w: bx.w, h: bx.h, d: bx.d,
              color: vc.color_hex || "#64748B",
              core_type: vc.core_type,
              label: vc.code,
            });
          });
        }
      });

      const maxExplodeLift = Math.max(0, (b.floor_count || 1) - 1) * explodeStep;
      const visibleTopY = s5FloorFilter === "ALL"
        ? fp.total_height + maxExplodeLift + 1.0
        : (Number(s5FloorFilter) + 1) * fp.floor_height + 0.6;
      buildingHeaders.push({
        name: `${b.name} (${b.architecture_label || b.vertical_id || "Building"})`,
        x: orig.x,
        y: s5Pitch < -0.25 ? -1.4 : visibleTopY,
        z: orig.z,
      });
    });

    // Global painter's sort (back-to-front)
    drawables.sort((a, b) => a.depth - b.depth);
    drawables.forEach((item) => drawArchitecturalBox(ctx, item, cx, cy, scale));

    // Building title banners
    buildingHeaders.forEach((bh) => {
      const pt = project3D(bh.x, bh.y, bh.z, cx, cy, scale);
      ctx.font = "bold 12px system-ui, sans-serif";
      const tw = ctx.measureText(bh.name).width;
      ctx.fillStyle = "rgba(15,23,42,0.92)";
      ctx.beginPath();
      ctx.roundRect(pt.sx - tw / 2 - 10, pt.sy - 11, tw + 20, 22, 6);
      ctx.fill();
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1.2;
      ctx.stroke();
      ctx.fillStyle = "#e0f2fe";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(bh.name, pt.sx, pt.sy);
    });

    // 3D Camera Orientation HUD (Top-Left)
    const yawDeg = Math.round((((s5Yaw * 180) / Math.PI) % 360 + 360) % 360);
    const pitchDeg = Math.round((s5Pitch * 180) / Math.PI);
    const viewMode = pitchDeg > 55 ? "TOP PLAN" : (pitchDeg < -18 ? "BOTTOM UNDERSIDE" : (Math.abs(pitchDeg) <= 12 ? "FRONT ELEVATION" : "3D ISO"));
    const hudText = `${viewMode}  •  Yaw ${yawDeg}°  •  Pitch ${pitchDeg}°  •  Zoom ${s5Zoom.toFixed(2)}x${s5ExplodeFloors ? "  •  EXPLODED" : ""}  •  ${(scene.vertical_id || "academic").toUpperCase()}`;
    ctx.font = "600 11px system-ui, sans-serif";
    const hudW = ctx.measureText(hudText).width + 18;
    ctx.fillStyle = "rgba(15,23,42,0.88)";
    ctx.beginPath();
    ctx.roundRect(12, 12, hudW, 24, 6);
    ctx.fill();
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = "#7dd3fc";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(hudText, 21, 24);

    // Live 3D Orientation Compass Gizmo (Top-Right — shows E, UP, N axes rotating in real time)
    const gx = cssW - 48;
    const gy = 48;
    const gr = 24;
    ctx.fillStyle = "rgba(15,23,42,0.86)";
    ctx.beginPath();
    ctx.arc(gx, gy, gr + 8, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 1;
    ctx.stroke();
    const cosY = Math.cos(s5Yaw), sinY = Math.sin(s5Yaw);
    const cosP = Math.cos(s5Pitch), sinP = Math.sin(s5Pitch);
    const axes = [
      { vx: 1, vy: 0, vz: 0, lbl: "E", col: "#f87171" },
      { vx: 0, vy: 1, vz: 0, lbl: "UP", col: "#4ade80" },
      { vx: 0, vy: 0, vz: -1, lbl: "N", col: "#38bdf8" },
    ];
    axes.forEach((ax) => {
      const rx = ax.vx * cosY - ax.vz * sinY;
      const rz = ax.vx * sinY + ax.vz * cosY;
      const ry2 = ax.vy * cosP - rz * sinP;
      const ex = gx + rx * gr;
      const ey = gy - ry2 * gr;
      ctx.beginPath();
      ctx.moveTo(gx, gy);
      ctx.lineTo(ex, ey);
      ctx.strokeStyle = ax.col;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.font = "bold 9px system-ui, sans-serif";
      ctx.fillStyle = ax.col;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(ax.lbl, gx + rx * (gr + 6), gy - ry2 * (gr + 6));
    });

    if ($("s5LegendStrip")) {
      $("s5LegendStrip").innerHTML =
        `<span><strong>Vertical:</strong> ${esc(scene.vertical_architecture_label || scene.vertical_id || "Academic")}</span>` +
        `<span><strong>Buildings:</strong> ${(scene.buildings_3d || []).length}</span>` +
        `<span><strong>Rooms:</strong> ${totalRooms}</span>` +
        `<span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#D97706;margin-right:4px"></span><strong>Storages:</strong> ${totalStorages}</span>` +
        `<span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#7C3AED;margin-right:4px"></span><strong>MEP Utilities:</strong> ${totalUtilities}</span>` +
        `<span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#06B6D4;margin-right:4px"></span><strong>Washrooms:</strong> ${totalWashrooms}</span>` +
        `<span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#EF4444;margin-right:4px"></span><strong>BMS Locked</strong></span>` +
        `<span><strong>Outdoor Areas:</strong> ${(scene.campus_areas_3d || []).length}</span>`;
    }
  }

  function showSelected3DItem(item) {
    const el = $("s5SelectedInspector");
    if (!el || !item) return;
    const m = item.meta || {};
    if (item.kind === "WASHROOM") {
      el.innerHTML =
        `<strong>${esc(m.name)}</strong> <span class="badge AVAILABLE">${esc(m.code)}</span> <span class="badge OCCUPIED">${esc(m.gender_type)}</span>` +
        ` — <span>${esc(m.building_name)} • ${esc(m.floor_name)}</span>` +
        `<div class="muted" style="margin-top:3px">Plumbing &amp; Accessibility Spec: ${esc(m.fixtures || "Standard washroom core")} • Corridor Access: ${esc(m.door_side || "WEST")}</div>`;
    } else if (item.kind === "CORE") {
      el.innerHTML =
        `<strong>${esc(m.name)}</strong> <span class="badge OCCUPIED">${esc(m.code)}</span>` +
        ` — <span>${esc(m.building_name)} • Vertical Circulation Core (${esc(m.core_type)})</span>`;
    } else if (item.kind === "STORAGE" || item.kind === "UTILITY") {
      el.innerHTML =
        `<strong>${esc(m.name)}</strong> <span class="badge WARNING">${esc(m.code)}</span> <span class="badge OCCUPIED">${esc(item.kind)} • ${esc(m.type || m.utility_type || "core")}</span>` +
        `${m.bms_exclusion_zone ? ' <span class="badge MAINTENANCE_ACTIVE">HARD BMS LOCK</span>' : ""}` +
        ` — <span>${esc(m.building_name)} • ${esc(m.floor_name)}</span>` +
        `<div class="muted" style="margin-top:3px">Architecture Spec: ${esc(m.spec || ("Interior: " + (m.furniture_type || "utility") + (m.capacity != null ? " • Capacity: " + m.capacity : "")))}</div>`;
    } else if (item.kind === "ROOM") {
      el.innerHTML =
        `<strong>${esc(m.name)}</strong> <span class="badge AVAILABLE">${esc(m.code)}</span> <span class="badge OCCUPIED">${esc(m.type)}</span>` +
        `${m.bms_exclusion_zone ? ' <span class="badge MAINTENANCE_ACTIVE">HARD BMS LOCK</span>' : ""}` +
        ` — <span>${esc(m.building_name)} • ${esc(m.floor_name)} (${esc(m.wing || "Main")} Wing)</span>` +
        `<div class="muted" style="margin-top:3px">Capacity: ${esc(m.capacity)} • Status: ${esc(m.live_state)} • Interior Architecture: ${esc(m.furniture_type || "standard")} • Door Facing: ${esc(m.door_side || "Corridor")}</div>`;
    } else {
      el.innerHTML =
        `<strong>${esc(m.name)}</strong> <span class="badge AVAILABLE">${esc(m.area_type || "Outdoor Area")}</span>` +
        ` — <span>Capacity: ${esc(m.capacity)} • Hours: ${esc(m.operating_hours || "Open")}</span>`;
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
    if ($("btnS5RotateLeft")) $("btnS5RotateLeft").addEventListener("click", () => { s5Yaw -= 0.28; render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5RotateRight")) $("btnS5RotateRight").addEventListener("click", () => { s5Yaw += 0.28; render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5TiltTop")) $("btnS5TiltTop").addEventListener("click", () => { s5Pitch = clampPitch(s5Pitch + 0.24); render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5TiltBottom")) $("btnS5TiltBottom").addEventListener("click", () => { s5Pitch = clampPitch(s5Pitch - 0.24); render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5ViewTop")) $("btnS5ViewTop").addEventListener("click", () => { s5Pitch = 1.44; s5Yaw = 0.0; s5Zoom = 1.15; s5PanX = 0; s5PanY = 0; render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5ViewIso")) $("btnS5ViewIso").addEventListener("click", () => { s5Pitch = 0.56; s5Yaw = 0.62; s5Zoom = 1.05; s5PanX = 0; s5PanY = 0; render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5ViewFront")) $("btnS5ViewFront").addEventListener("click", () => { s5Pitch = 0.04; s5Yaw = 0.0; s5Zoom = 1.12; s5PanX = 0; s5PanY = 0; render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5ViewBottom")) $("btnS5ViewBottom").addEventListener("click", () => { s5Pitch = -1.12; s5Yaw = 0.48; s5Zoom = 1.05; s5PanX = 0; s5PanY = 0; render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5ZoomIn")) $("btnS5ZoomIn").addEventListener("click", () => { s5Zoom = clampZoom(s5Zoom + 0.16); render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5ZoomOut")) $("btnS5ZoomOut").addEventListener("click", () => { s5Zoom = clampZoom(s5Zoom - 0.16); render3DCampusCanvas(s5SceneCache); });
    if ($("btnS5ResetView")) $("btnS5ResetView").addEventListener("click", () => { s5Yaw = 0.62; s5Pitch = 0.56; s5Zoom = 1.05; s5PanX = 0; s5PanY = 0; s5SelectedKey = null; render3DCampusCanvas(s5SceneCache); });

    if ($("s5FloorFilter")) {
      $("s5FloorFilter").addEventListener("change", (e) => {
        s5FloorFilter = e.target.value;
        render3DCampusCanvas(s5SceneCache);
      });
    }
    if ($("s5CutawayToggle")) {
      $("s5CutawayToggle").addEventListener("change", (e) => {
        s5Cutaway = Boolean(e.target.checked);
        render3DCampusCanvas(s5SceneCache);
      });
    }
    if ($("s5ExplodeFloorsToggle")) {
      $("s5ExplodeFloorsToggle").addEventListener("change", (e) => {
        s5ExplodeFloors = Boolean(e.target.checked);
        render3DCampusCanvas(s5SceneCache);
      });
    }
    if ($("s5ShowWashroomsToggle")) {
      $("s5ShowWashroomsToggle").addEventListener("change", (e) => {
        s5ShowWashrooms = Boolean(e.target.checked);
        render3DCampusCanvas(s5SceneCache);
      });
    }
    if ($("s5ShowUtilitiesToggle")) {
      $("s5ShowUtilitiesToggle").addEventListener("change", (e) => {
        s5ShowUtilities = Boolean(e.target.checked);
        render3DCampusCanvas(s5SceneCache);
      });
    }

    // Exact Architectural Unit Builder (Add any Room, Storage, or Utility to any Floor)
    const unitForm = $("s5AddUnitForm");
    if (unitForm) {
      unitForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(unitForm);
        const wVal = fd.get("width_m");
        const dVal = fd.get("depth_m");
        try {
          const res = await apiReq(`/api/v1/spatial/${encodeURIComponent(currentTenant())}/units`, {
            method: "POST",
            body: JSON.stringify({
              tenant_id: currentTenant(),
              role: currentRole(),
              building_id: fd.get("building_id"),
              floor_number: Number(fd.get("floor_number") || 1),
              unit_category: fd.get("unit_category") || "ROOM",
              space_type: fd.get("space_type") || "classroom",
              code: fd.get("code"),
              name: fd.get("name"),
              wing: fd.get("wing") || "NORTH",
              capacity: Number(fd.get("capacity") || 0),
              width_m: wVal ? Number(wVal) : null,
              depth_m: dVal ? Number(dVal) : null,
              bms_exclusion_zone: Boolean(fd.get("bms_exclusion_zone")),
            }),
          });
          showBox("s5AddUnitOutput", res, false);
          notifyToast(`Placed ${res.code} (${res.unit_category}) into 3D Digital Twin.`, false);
          unitForm.reset();
          await refreshSpatialStage5Tab();
        } catch (err) {
          showBox("s5AddUnitOutput", err.message, true);
          notifyToast(`Unit placement failed: ${err.message}`, true);
        }
      });
    }

    // Full 3D Orbit (Mouse & Touch: Left/Right Yaw + Top/Bottom Pitch + Shift/Right-Drag Pan + Wheel Zoom + Click Inspect)
    const c3d = $("spatial3dCanvas");
    if (c3d) {
      let dragging = false;
      let panning = false;
      let moved = false;
      let lastX = 0;
      let lastY = 0;

      c3d.addEventListener("contextmenu", (e) => e.preventDefault());
      c3d.addEventListener("mousedown", (e) => {
        dragging = true;
        panning = e.button === 2 || e.shiftKey;
        moved = false;
        lastX = e.clientX;
        lastY = e.clientY;
        c3d.style.cursor = panning ? "move" : "grabbing";
      });
      window.addEventListener("mouseup", () => { dragging = false; panning = false; c3d.style.cursor = "grab"; });
      window.addEventListener("mousemove", (e) => {
        if (!dragging) return;
        const dx = e.clientX - lastX;
        const dy = e.clientY - lastY;
        if (Math.abs(dx) > 2 || Math.abs(dy) > 2) moved = true;
        if (panning) {
          s5PanX += dx;
          s5PanY += dy;
        } else {
          s5Yaw += dx * 0.01;
          s5Pitch = clampPitch(s5Pitch + dy * 0.01);
        }
        lastX = e.clientX;
        lastY = e.clientY;
        render3DCampusCanvas(s5SceneCache);
      });

      // Touch drag support (Yaw + Top/Bottom Pitch)
      c3d.addEventListener("touchstart", (e) => {
        if (e.touches.length === 1) {
          dragging = true;
          moved = false;
          lastX = e.touches[0].clientX;
          lastY = e.touches[0].clientY;
        }
      }, { passive: true });
      c3d.addEventListener("touchmove", (e) => {
        if (!dragging || e.touches.length !== 1) return;
        const dx = e.touches[0].clientX - lastX;
        const dy = e.touches[0].clientY - lastY;
        if (Math.abs(dx) > 2 || Math.abs(dy) > 2) moved = true;
        s5Yaw += dx * 0.01;
        s5Pitch = clampPitch(s5Pitch + dy * 0.01);
        lastX = e.touches[0].clientX;
        lastY = e.touches[0].clientY;
        render3DCampusCanvas(s5SceneCache);
      }, { passive: true });
      c3d.addEventListener("touchend", () => { dragging = false; });

      // Wheel Zoom
      c3d.addEventListener("wheel", (e) => {
        e.preventDefault();
        s5Zoom = clampZoom(s5Zoom + (e.deltaY < 0 ? 0.1 : -0.1));
        render3DCampusCanvas(s5SceneCache);
      }, { passive: false });

      // Click to inspect room / washroom / core / outdoor area
      c3d.addEventListener("click", (e) => {
        if (moved) return;
        const rect = c3d.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;
        // Pick front-most matching hit region
        let best = null;
        for (let i = 0; i < s5HitRegions.length; i++) {
          const hr = s5HitRegions[i];
          if (mx >= hr.minX && mx <= hr.maxX && my >= hr.minY && my <= hr.maxY) {
            if (!best || hr.depth > best.depth) best = hr;
          }
        }
        if (best) {
          s5SelectedKey = best.item.hitKey;
          showSelected3DItem(best.item);
          render3DCampusCanvas(s5SceneCache);
        }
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
      $("btnOvExportBackup").addEventListener("click", async (e) => {
        const btn = e.currentTarget;
        const origLabel = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Exporting Backup...";
        try {
          const tid = currentTenant();
          const r = await apiReq(`/api/v1/vault/${encodeURIComponent(tid)}/backup?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(currentRole())}`, { method: "POST" });
          const filename = `omnispace-encrypted-backup-${tid}-${r.backup_id || "snapshot"}.json`;
          const blob = new Blob([JSON.stringify(r, null, 2)], { type: "application/json; charset=utf-8" });
          triggerFileDownload(blob, filename);
          showBox("ovVaultOutput", {
            status: "downloaded",
            filename,
            bytes: blob.size,
            backup_id: r.backup_id,
            key_version: r.key_version,
            contains_plaintext_kek: r.contains_plaintext_kek,
            ciphertext_sha256: r.ciphertext_sha256,
          }, false);
          notifyToast(`Downloaded ${filename} (${blob.size} bytes).`, false);
        } catch (err) {
          showBox("ovVaultOutput", { error: err.message }, true);
          notifyToast(`Backup export failed: ${err.message}`, true);
        } finally {
          btn.disabled = false;
          btn.textContent = origLabel;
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
      $("btnS5DownloadDataset").addEventListener("click", async (e) => {
        const btn = e.currentTarget;
        const origLabel = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Exporting JSONL...";
        try {
          const tid = currentTenant();
          const url = `/api/v1/spatial/${encodeURIComponent(tid)}/training-dataset.jsonl?tenant_id=${encodeURIComponent(tid)}&role=${encodeURIComponent(currentRole())}`;
          const res = await fetch(url, { credentials: "same-origin" });
          if (!res.ok) {
            const errText = await res.text();
            let detail = errText || res.statusText;
            try {
              const parsed = JSON.parse(errText);
              if (parsed && parsed.detail) detail = parsed.detail;
            } catch (_err) {}
            throw new Error(`${res.status}: ${detail}`);
          }
          const text = await res.text();
          const recordsCount = text.trim() ? text.trim().split(/\r?\n/).length : 0;
          const fallback = `omnispace-spatial-7b-${tid}.jsonl`;
          const filename = typeof window.omnispaceParseFilename === "function"
            ? window.omnispaceParseFilename(res.headers.get("Content-Disposition"), fallback)
            : fallback;
          const blob = new Blob([text], { type: res.headers.get("Content-Type") || "application/x-ndjson; charset=utf-8" });
          triggerFileDownload(blob, filename);
          const summary = {
            status: "downloaded",
            filename,
            bytes: blob.size,
            verified_records_exported: recordsCount,
          };
          if (recordsCount === 0) {
            summary.note = "0 verified training pairs logged for this tenant yet. Enable Opt-In above and publish a layout to populate pairs.";
          }
          showBox("s5Tier3Output", summary, false);
          notifyToast(`Downloaded ${filename} (${recordsCount} record${recordsCount === 1 ? "" : "s"}, ${blob.size} bytes).`, false);
        } catch (err) {
          showBox("s5Tier3Output", { error: err.message }, true);
          notifyToast(`Dataset export failed: ${err.message}`, true);
        } finally {
          btn.disabled = false;
          btn.textContent = origLabel;
        }
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindEvents);
  } else {
    bindEvents();
  }
})();
