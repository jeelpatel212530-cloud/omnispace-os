/*
 * 3D campus: a model of buildings, floors and rooms to turn and look into, and the tools that build it: a
 * description in words, a plan, departments, centres and other places.
 */
(() => {
  const TAB = "tab-spatial-stage5";
  let s5Yaw = 0.62;      // Horizontal orbit angle (radians)
  let s5Pitch = 0.56;    // Vertical tilt: +1.48 = Top Plan, 0 = Eye-Level, -1.48 = Bottom Underside
  let s5Zoom = 0.92;     // Camera zoom scale
  let s5PanX = 0;        // Screen-space pan X (Shift+Drag or Right-Drag)
  let s5PanY = 0;        // Screen-space pan Y
  let s5Fit = { x: 0, z: 0, by: 1, top: 0.96 }; // the middle of a wide campus, how much smaller it is drawn so that all of it can be seen, and the zoom from above
  let s5ActivePreset = "ISO";
  let s5FloorFilter = "ALL";
  let s5MaxFloors = 1;
  let s5AvailableFloors = [1];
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
    return Math.max(s5Fit.by < 1 ? 0.3 : 0.55, Math.min(2.4 / s5Fit.by, z)); // on a wide campus one comes as close to a building as on a small one
  }

  /** A few buildings are drawn as they always were. A campus that reaches further is moved to the middle and made smaller. */
  function fitTo(scene) {
    const corners = (at, size) => [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => [at.x + a * size.w / 2, at.z + b * size.d / 2]);
    const points = [...(scene.buildings_3d || []).flatMap((b) => b.outline || corners(b.origin || { x: 0, z: 0 }, b.footprint || { w: 18, d: 12.6 })),
      ...(scene.campus_areas_3d || []).flatMap((a) => (a.coords_3d ? a.coords_3d.outline || corners(a.coords_3d, a.coords_3d) : []))];
    const ends = (values) => values.reduce(([low, high], v) => [Math.min(low, v), Math.max(high, v)], [Infinity, -Infinity]);
    const [west, east] = ends(points.map(([x]) => x));
    const [north, south] = ends(points.map(([, z]) => z));
    if (!points.length || Math.max(-west, east, -north, south) <= 60) return { x: 0, z: 0, by: 1, top: 0.96 };
    const middle = { x: (west + east) / 2, z: (north + south) / 2 };
    const far = (of) => Math.max(...ends(points.map(([x, z]) => of(x - middle.x, z - middle.z))).map(Math.abs), 1);
    const by = Math.min(1, 38 / far((x, z) => x * Math.cos(0.62) - z * Math.sin(0.62)), 32 / far((x, z) => x * Math.sin(0.62) + z * Math.cos(0.62))); // at an angle, as the page opens
    return { ...middle, by, top: Math.min(0.96, 40 / (((east - west) / 2) * by), 20 / (((south - north) / 2) * by)) };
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

  function syncS5ViewButtons() {
    document.querySelectorAll(".s5-view-btn[data-view-preset]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-view-preset") === s5ActivePreset);
    });
    const banner = $("s5ViewModeBanner");
    if (!banner) return;
    const floorLabel = s5FloorFilter === "ALL" ? "all floors" : floorWord(s5FloorFilter);
    banner.textContent = s5Pitch > 1.05 ? `From above, ${floorLabel}. Choose a floor to see its rooms clearly.`
      : s5Pitch < -0.35 ? "From below: foundations, water, power and lift shafts."
        : Math.abs(s5Pitch) <= 0.2 ? "From the side. Pull the floors apart to look between them."
          : `The whole campus, ${floorLabel}. Drag to turn, use + and − to come closer, press a room to see it.`;
  }

  const floorWord = (n) => (Number(n) ? `floor ${n}` : "ground floor");
  function renderFloorPills() {
    fill("s5FloorPillBar", ["ALL", ...s5AvailableFloors].map((fn) => `<button type="button" class="pill" data-act="floor3d" data-floor="${esc(fn)}" aria-pressed="${s5FloorFilter === String(fn)}">${fn === "ALL" ? "All floors" : Number(fn) ? `Floor ${esc(fn)}` : "Ground floor"}</button>`).join(""));
  }
  actions.floor3d = ({ floor }) => setS5FloorFilter(floor);

  function setS5FloorFilter(val) {
    s5FloorFilter = String(val == null ? "ALL" : val);
    renderFloorPills();
    syncS5ViewButtons();
    render3DCampusCanvas(s5SceneCache);
  }

  function applyS5ViewPreset(preset) {
    s5ActivePreset = preset;
    s5PanX = 0;
    s5PanY = 0;
    if (preset === "TOP") {
      s5Pitch = 1.48;
      s5Yaw = 0.0;
      s5Zoom = s5Fit.top;
      // Auto-focus the lowest real floor when switching to Top View from All Floors so multi-floor slabs & labels don't pile up
      if (s5FloorFilter === "ALL" && s5AvailableFloors.length > 1) {
        const firstFloor = String(s5AvailableFloors[0]);
        s5FloorFilter = firstFloor;
        renderFloorPills();
      }
    } else if (preset === "BOTTOM") {
      s5Pitch = -1.22;
      s5Yaw = 0.42;
      s5Zoom = 0.84;
      if (s5FloorFilter !== "ALL") {
        s5FloorFilter = "ALL";
        renderFloorPills();
      }
    } else if (preset === "FRONT") {
      s5Pitch = 0.04;
      s5Yaw = 0.0;
      s5Zoom = 1.02;
    } else if (preset === "SIDE") {
      s5Pitch = 0.06;
      s5Yaw = Math.PI / 2;
      s5Zoom = 1.0;
    } else {
      s5ActivePreset = "ISO";
      s5Pitch = 0.56;
      s5Yaw = 0.62;
      s5Zoom = 0.92;
    }
    syncS5ViewButtons();
    render3DCampusCanvas(s5SceneCache);
  }

  async function draw() {
    const [scene, overview] = await Promise.all([
      api(`/api/v1/spatial/${here()}/scene-3d`),
      may("campusLists") ? api(withRole(`/api/v1/campus/${here()}/overview`)) : null,
    ]);
    s5SceneCache = scene;
    s5Fit = fitTo(scene);
    populateFloorFilter(scene);
    syncS5ViewButtons();
    render3DCampusCanvas(scene);
    if (overview) drawLists(overview);
  }
  window.refreshOmniSpace3D = draw;

  function populateFloorFilter(scene) {
    if (!scene) return;
    const floorSet = new Set();
    if (Array.isArray(scene.available_floors) && scene.available_floors.length) {
      scene.available_floors.forEach((fn) => {
        const n = Number(fn);
        if (Number.isFinite(n) && n >= 0) floorSet.add(n);
      });
    } else {
      (scene.buildings_3d || []).forEach((b) => {
        (b.floors_architecture || []).forEach((fl) => {
          const n = fl.floor_number != null ? Number(fl.floor_number) : (Number(fl.floor_index || 0) + 1);
          if (Number.isFinite(n) && n >= 0) floorSet.add(n);
        });
      });
    }
    if (!floorSet.size) {
      let maxFloors = 1;
      (scene.buildings_3d || []).forEach((b) => {
        if ((b.floor_count || 1) > maxFloors) maxFloors = b.floor_count;
      });
      for (let i = 1; i <= maxFloors; i++) floorSet.add(i);
    }
    const floorNums = Array.from(floorSet).sort((a, b) => a - b);
    s5AvailableFloors = floorNums;
    s5MaxFloors = floorNums.length ? floorNums[floorNums.length - 1] : 1;
    if (s5FloorFilter !== "ALL" && !floorNums.includes(Number(s5FloorFilter))) s5FloorFilter = "ALL";
    renderFloorPills();
  }

  // True 3D camera projection supporting full Yaw (left/right) and Pitch (top & bottom rotation)
  function project3D(x, y, z, cx, cy, scale) {
    const cosY = Math.cos(s5Yaw);
    const sinY = Math.sin(s5Yaw);
    const cosP = Math.cos(s5Pitch);
    const sinP = Math.sin(s5Pitch);

    // Center slightly vertically around mid-building height
    const yc = (y - 2.6) * s5Fit.by;
    const xc = (x - s5Fit.x) * s5Fit.by;
    const zc = (z - s5Fit.z) * s5Fit.by;
    // Rotate around Y axis (yaw)
    const rx = xc * cosY - zc * sinY;
    const rz = xc * sinY + zc * cosY;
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

  function drawFoundationUnderside(ctx, b, cx, cy, scale, labelQueue) {
    const fp = b.footprint || { w: 18, d: 12.6, total_height: 8.6 };
    const orig = b.origin || { x: 0, z: 0 };
    const hw = fp.w / 2;
    const hd = fp.d / 2;
    const fy = -0.58;

    // Translucent foundation perimeter outline
    const c0 = project3D(orig.x - hw, fy, orig.z - hd, cx, cy, scale);
    const c1 = project3D(orig.x + hw, fy, orig.z - hd, cx, cy, scale);
    const c2 = project3D(orig.x + hw, fy, orig.z + hd, cx, cy, scale);
    const c3 = project3D(orig.x - hw, fy, orig.z + hd, cx, cy, scale);
    drawQuad(ctx, [c0, c1, c2, c3], "rgba(14,116,144,0.16)", "rgba(56,189,248,0.85)", 1.5);

    // RCC Grade / Strip Foundation Beams (cross-braced grid)
    const xBeams = [-hw + 0.4, 0, hw - 0.4];
    const zBeams = [-hd + 0.4, 0, hd - 0.4];
    xBeams.forEach((ox) => {
      drawLine3D(ctx, orig.x + ox, fy, orig.z - hd + 0.4, orig.x + ox, fy, orig.z + hd - 0.4, cx, cy, scale, "rgba(56,189,248,0.62)", 2.0);
    });
    zBeams.forEach((oz) => {
      drawLine3D(ctx, orig.x - hw + 0.4, fy, orig.z + oz, orig.x + hw - 0.4, fy, orig.z + oz, cx, cy, scale, "rgba(56,189,248,0.62)", 2.0);
    });

    // Column Pad Footings at beam intersections
    xBeams.forEach((ox) => {
      zBeams.forEach((oz) => {
        const fx = orig.x + ox;
        const fz = orig.z + oz;
        const p0 = project3D(fx - 0.65, fy - 0.08, fz - 0.65, cx, cy, scale);
        const p1 = project3D(fx + 0.65, fy - 0.08, fz - 0.65, cx, cy, scale);
        const p2 = project3D(fx + 0.65, fy - 0.08, fz + 0.65, cx, cy, scale);
        const p3 = project3D(fx - 0.65, fy - 0.08, fz + 0.65, cx, cy, scale);
        drawQuad(ctx, [p0, p1, p2, p3], "rgba(56,189,248,0.34)", "#7dd3fc", 1.1);
      });
    });

    // Glowing Vertical Plumbing, MEP Electrical & Elevator Shaft Risers
    const risers = b.structural_risers || [
      { code: "PLUMB-STACK", label: "Plumbing & Drain Stack", x: orig.x + hw - 1.3, z: orig.z, color: "#06B6D4" },
      { code: "MEP-RISER", label: "Electrical & UPS Riser", x: orig.x - hw + 1.4, z: orig.z + hd * 0.25, color: "#A855F7" },
      { code: "ELV-PIT", label: "Elevator Pit & Core Shaft", x: orig.x - hw + 1.4, z: orig.z - hd * 0.22, color: "#F59E0B" },
    ];
    risers.forEach((r) => {
      const topY = Math.min(fp.total_height || 8.4, 12);
      drawLine3D(ctx, r.x, fy - 0.35, r.z, r.x, topY, r.z, cx, cy, scale, r.color || "#38bdf8", 2.8);
      const footPt = project3D(r.x, fy - 0.45, r.z, cx, cy, scale);
      ctx.beginPath();
      ctx.arc(footPt.sx, footPt.sy, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = r.color || "#38bdf8";
      ctx.fill();
      ctx.strokeStyle = "#f8fafc";
      ctx.lineWidth = 1.1;
      ctx.stroke();
      if (labelQueue) {
        const riserLabel = r.code || r.label || r.id || "RISER";
        labelQueue.push({
          sx: footPt.sx,
          sy: footPt.sy + 12,
          anchorX: footPt.sx,
          anchorY: footPt.sy,
          text: riserLabel,
          kind: "RISER",
          color: r.color || "#38bdf8",
          priority: 95,
          isSelected: false,
        });
      }
    });
  }

  /** A place from the map of the campus has the outline that it has there: its walls, the far ones first, and its roof. */
  function drawOutline(ctx, item, cx, cy, scale) {
    const isSelected = s5SelectedKey && item.hitKey === s5SelectedKey;
    const line = isSelected ? "#facc15" : (item.stroke || "rgba(226,232,240,0.55)");
    const ring = (y) => item.outline.map(([x, z]) => project3D(x, y, z, cx, cy, scale));
    const [low, high] = [ring(item.y), ring(item.y + item.h)];
    const walls = low.map((a, i) => { const n = (i + 1) % low.length; return { pts: [a, low[n], high[n], high[i]], depth: (a.depth + low[n].depth) / 2, shade: 0.62 + 0.26 * Math.abs(Math.sin(i * 1.7)) }; });
    walls.sort((a, b) => a.depth - b.depth).forEach((w) => drawQuad(ctx, w.pts, shadeHex(item.color, w.shade, 0.95), line, 0.7));
    drawQuad(ctx, s5Pitch < 0 ? low : high, shadeHex(item.color, 1.08, item.alphaTop || 0.95), line, isSelected ? 2.2 : 1);
    return [...low, ...high];
  }

  function drawArchitecturalBox(ctx, item, cx, cy, scale, labelQueue) {
    const { x, y, z, w, h, d, color } = item;
    const hw = w / 2;
    const hd = d / 2;
    const isBottomView = s5Pitch < -0.35;
    const cutawayRoom = s5Cutaway && (item.kind === "ROOM" || item.kind === "WASHROOM" || item.kind === "CORE" || item.kind === "STORAGE" || item.kind === "UTILITY");
    const drawH = cutawayRoom ? Math.min(h, 1.35) : h;

    const p = item.outline ? drawOutline(ctx, item, cx, cy, scale) : [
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

    // In Bottom View, make floor slabs and plinth translucent x-ray so rooms & MEP risers remain clearly visible
    const bottomSlabAlpha = isBottomView && (item.kind === "SLAB" || item.kind === "PLINTH" || item.kind === "CORRIDOR") ? 0.24 : null;

    // 6 faces with depth + directional shading (supports both Top and Bottom views cleanly!)
    const faces = [
      { idx: [0, 3, 2, 1], shade: 0.56, alpha: bottomSlabAlpha != null ? bottomSlabAlpha : (item.alphaBottom || 0.92), role: "BOTTOM" },
      { idx: [4, 5, 6, 7], shade: 1.08, alpha: cutawayRoom ? 0.16 : (bottomSlabAlpha != null ? bottomSlabAlpha : (item.alphaTop || 0.9)), role: "TOP" },
      { idx: [0, 1, 5, 4], shade: 0.72, alpha: cutawayRoom ? 0.54 : (bottomSlabAlpha != null ? 0.35 : 0.78), role: "NORTH" },
      { idx: [1, 2, 6, 5], shade: 0.85, alpha: cutawayRoom ? 0.54 : (bottomSlabAlpha != null ? 0.35 : 0.82), role: "EAST" },
      { idx: [2, 3, 7, 6], shade: 0.65, alpha: cutawayRoom ? 0.54 : (bottomSlabAlpha != null ? 0.35 : 0.75), role: "SOUTH" },
      { idx: [3, 0, 4, 7], shade: 0.78, alpha: cutawayRoom ? 0.54 : (bottomSlabAlpha != null ? 0.35 : 0.8), role: "WEST" },
    ];

    if (item.outline) faces.length = 0; // it is drawn already
    faces.forEach((f) => {
      f.avgDepth = (p[f.idx[0]].depth + p[f.idx[1]].depth + p[f.idx[2]].depth + p[f.idx[3]].depth) / 4;
    });
    faces.sort((a, b) => a.avgDepth - b.avgDepth);

    // Draw interior floor pad + furniture schematics (works in both Top/Iso and Bottom X-Ray views)
    if (cutawayRoom) {
      drawQuad(ctx, [p[0], p[1], p[2], p[3]], shadeHex(color, 0.88, isBottomView ? 0.42 : 0.75), strokeCol, strokeW);
      drawInteriorDetails(ctx, item, cx, cy, scale);
    }

    faces.forEach((f) => {
      if (cutawayRoom && f.role === "TOP") {
        drawQuad(ctx, f.idx.map((i) => p[i]), null, isSelected ? "#facc15" : shadeHex(color, 1.35, 0.9), isSelected ? 2.2 : 1.3);
        return;
      }
      if (cutawayRoom && f.role === "BOTTOM") {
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

    // Queue crisp pill label for collision-free post-pass rendering
    if (item.label && labelQueue) {
      const labelY = isBottomView ? y - 0.15 : y + drawH + 0.28;
      const anchor = project3D(x, labelY, z, cx, cy, scale);
      const basePriority = isSelected ? 200 : (item.kind === "AREA" ? 80 : (item.kind === "ROOM" ? 60 : (item.kind === "WASHROOM" || item.kind === "STORAGE" || item.kind === "UTILITY" ? 45 : 35)));
      labelQueue.push({
        sx: anchor.sx,
        sy: anchor.sy,
        text: item.label,
        kind: item.kind,
        priority: basePriority + (item.floorOrder || 0) * 5,
        isSelected,
      });
    }
  }

  function renderCollisionFreeLabels(ctx, labelQueue, cssW, cssH) {
    if (!labelQueue || !labelQueue.length) return;
    // Higher priority labels win; selected & outdoor/room labels stay legible without pill-soup overlaps
    labelQueue.sort((a, b) => b.priority - a.priority);
    const placed = [];
    const padX = 5;
    const bh = 15;
    const marginX = 8;
    const marginTop = 42;
    const marginBottom = 8;

    labelQueue.forEach((lbl) => {
      const labelText = lbl.text == null ? "" : String(lbl.text).trim();
      if (!labelText) return;
      const isCompact = lbl.kind === "WASHROOM" || lbl.kind === "STORAGE" || lbl.kind === "UTILITY" || lbl.kind === "RISER";
      ctx.font = isCompact ? "bold 9.5px system-ui, sans-serif" : "bold 10.5px system-ui, sans-serif";
      const tw = ctx.measureText(labelText).width;
      const bw = tw + padX * 2;

      // Skip anchors that are far outside the visible viewport (e.g. zoomed/panned away)
      if (cssW && cssH) {
        if (lbl.sx < -bw || lbl.sx > cssW + bw || lbl.sy < -bh || lbl.sy > cssH + bh) return;
      }

      let x0 = lbl.sx - bw / 2;
      let y0 = lbl.sy - bh / 2;
      if (cssW && cssH) {
        const maxX0 = Math.max(marginX, cssW - marginX - bw);
        const maxY0 = Math.max(marginTop, cssH - marginBottom - bh);
        x0 = Math.max(marginX, Math.min(maxX0, x0));
        y0 = Math.max(marginTop, Math.min(maxY0, y0));
      }
      const x1 = x0 + bw;
      const y1 = y0 + bh;
      const cxLbl = x0 + bw / 2;
      const cyLbl = y0 + bh / 2;

      if (!lbl.isSelected) {
        const collides = placed.some((r) => !(x1 + 2 < r.x0 || x0 - 2 > r.x1 || y1 + 2 < r.y0 || y0 - 2 > r.y1));
        if (collides) return;
      }
      placed.push({ x0, y0, x1, y1 });

      // If a riser label was clamped inward from the viewport edge, draw a subtle leader line to its riser foot
      if (lbl.kind === "RISER" && lbl.anchorX != null && lbl.anchorY != null) {
        const movedDist = Math.hypot(cxLbl - lbl.sx, cyLbl - lbl.sy);
        if (movedDist > 2) {
          ctx.beginPath();
          ctx.moveTo(lbl.anchorX, lbl.anchorY);
          ctx.lineTo(cxLbl, cyLbl);
          ctx.strokeStyle = lbl.color || "#38bdf8";
          ctx.lineWidth = 1;
          ctx.stroke();
        }
      }

      let pillBg = "rgba(2,6,23,0.86)";
      if (lbl.isSelected) pillBg = "rgba(250,204,21,0.96)";
      else if (lbl.kind === "WASHROOM") pillBg = "rgba(8,145,178,0.92)";
      else if (lbl.kind === "STORAGE") pillBg = "rgba(180,83,9,0.92)";
      else if (lbl.kind === "UTILITY") pillBg = "rgba(109,40,217,0.92)";
      else if (lbl.kind === "RISER") pillBg = "rgba(15,23,42,0.94)";

      ctx.fillStyle = pillBg;
      ctx.beginPath();
      ctx.roundRect(x0, y0, bw, bh, 4);
      ctx.fill();
      ctx.strokeStyle = lbl.isSelected ? "#fef08a" : (lbl.kind === "RISER" ? (lbl.color || "#38bdf8") : "rgba(148,163,184,0.45)");
      ctx.lineWidth = lbl.kind === "RISER" ? 1.1 : 0.8;
      ctx.stroke();
      ctx.fillStyle = lbl.isSelected ? "#0f172a" : "#f8fafc";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(labelText, cxLbl, cyLbl);
    });
  }

  function render3DCampusCanvas(scene) {
    const canvas = $("spatial3dCanvas");
    if (!canvas || !scene) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const cssW = canvas.clientWidth || 1120;
    const cssH = canvas.clientHeight || 560;
    if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
      canvas.width = Math.round(cssW * dpr);
      canvas.height = Math.round(cssH * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    const isBottomView = s5Pitch < -0.35;
    const isTopView = s5Pitch > 1.05;

    // Subtle radial architectural backdrop (blueprint cyan tint in Bottom X-Ray mode)
    const grad = ctx.createRadialGradient(cssW * 0.5, cssH * 0.45, 40, cssW * 0.5, cssH * 0.5, cssW * 0.72);
    grad.addColorStop(0, isBottomView ? "#071b2e" : "#0b1528");
    grad.addColorStop(1, "#020617");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, cssW, cssH);

    const cx = cssW / 2 + s5PanX;
    const cy = cssH * (isTopView || isBottomView ? 0.48 : 0.54) + s5PanY;
    const scale = 12.2 * s5Zoom * Math.min(1, cssW / 760); // the whole campus also fits on a phone
    s5HitRegions = [];

    // Ground architectural grid (y = 0)
    ctx.strokeStyle = isBottomView ? "rgba(56,189,248,0.18)" : "rgba(51,65,85,0.44)";
    ctx.lineWidth = 1;
    const { x: mx, z: mz, by } = s5Fit;
    for (let g = -36; g <= 36; g += 6) {
      drawLine3D(ctx, mx + g / by, 0, mz - 28 / by, mx + g / by, 0, mz + 32 / by, cx, cy, scale, ctx.strokeStyle, 1);
      drawLine3D(ctx, mx - 36 / by, 0, mz + g / by, mx + 36 / by, 0, mz + g / by, cx, cy, scale, ctx.strokeStyle, 1);
    }

    // The roads of the map: what lies between them stays free
    (scene.roads_3d || []).forEach((road) => {
      ctx.beginPath();
      [road.line, ...road.holes].forEach((line) => {
        line.map(([x, z]) => project3D(x, 0, z, cx, cy, scale)).forEach((p, i) => (i ? ctx.lineTo(p.sx, p.sy) : ctx.moveTo(p.sx, p.sy)));
        ctx.closePath();
      });
      ctx.fillStyle = "rgba(148,163,184,0.38)";
      ctx.fill("evenodd");
    });

    const drawables = [];
    const labelQueue = [];
    const layerRankFor = (kind) => {
      if (kind === "PLINTH") return 0;
      if (kind === "AREA") return 1;
      if (kind === "SLAB") return 2;
      if (kind === "CORRIDOR") return 3;
      if (kind === "COLUMN") return 4;
      return 5;
    };
    const pushBox = (obj) => {
      obj.depth = project3D(obj.x, obj.y + obj.h * 0.5, obj.z, cx, cy, scale).depth;
      obj.floorOrder = obj.floorOrder == null ? -1 : obj.floorOrder;
      obj.layerRank = layerRankFor(obj.kind);
      drawables.push(obj);
    };

    // 1. Outdoor & Common Campus Areas (Gardens, Cafeteria, OAT, Sports Complex)
    (scene.campus_areas_3d || []).forEach((a) => {
      const c = a.coords_3d || { x: 0, y: 0, z: 18, w: 12, d: 8, h: 2 };
      pushBox({
        kind: "AREA",
        floorOrder: -1,
        hitKey: `area:${a.area_id || a.name}`,
        clickable: true,
        meta: a,
        x: c.x, y: c.y || 0, z: c.z, w: c.w, h: c.h || 2, d: c.d,
        color: a.color || "#22C55E",
        label: a.name,
        outline: c.outline,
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

      // Structural Foundation Plinth (translucent x-ray in Bottom View)
      if (!b.outline) pushBox({
        kind: "PLINTH",
        floorOrder: -2,
        clickable: false,
        x: orig.x, y: -0.55, z: orig.z, w: fp.w + 0.8, h: 0.55, d: fp.d + 0.8,
        color: b.facade_color || "#1E293B",
        stroke: "#38bdf8",
        alphaTop: 0.85,
        alphaBottom: 0.94,
      });

      floorsArch.forEach((fl) => {
        const flNum = fl.floor_number != null ? Number(fl.floor_number) : (fl.floor_index + 1);
        if (s5FloorFilter !== "ALL" && Number(s5FloorFilter) !== flNum) return;
        const yLift = fl.floor_index * explodeStep;
        const flOrd = fl.floor_index;

        // Floor Slab
        const sb = fl.slab_box;
        pushBox({
          kind: "SLAB",
          floorOrder: flOrd,
          clickable: Boolean(b.outline),
          hitKey: `building:${b.building_id}`,
          meta: b,
          outline: b.outline,
          x: sb.x, y: sb.y + yLift, z: sb.z, w: sb.w, h: sb.h, d: sb.d,
          color: fl.is_refuge_floor ? "#7f1d1d" : (b.outline ? b.kind_color : b.slab_color || "#334155"),
          stroke: fl.is_refuge_floor ? "#ef4444" : "#64748b",
          alphaTop: 0.88,
          alphaBottom: 0.9,
        });

        if (b.outline) return; // from the map, and no rooms in it yet
        // Structural Perimeter Columns (realistic RCC architectural pillars)
        const colH = s5Cutaway ? 1.5 : fp.floor_height - 0.32;
        const colOffsetsX = [-sb.w / 2 + 0.35, 0, sb.w / 2 - 0.35];
        const colOffsetsZ = [-sb.d / 2 + 0.35, sb.d / 2 - 0.35];
        colOffsetsX.forEach((ox) => {
          colOffsetsZ.forEach((oz) => {
            pushBox({
              kind: "COLUMN",
              floorOrder: flOrd,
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
          floorOrder: flOrd,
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
            floorOrder: flOrd,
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
              floorOrder: flOrd,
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
              floorOrder: flOrd,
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
              floorOrder: flOrd,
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
      const matchedFl = s5FloorFilter === "ALL"
        ? null
        : floorsArch.find((fl) => (fl.floor_number != null ? Number(fl.floor_number) : (fl.floor_index + 1)) === Number(s5FloorFilter));
      const visibleTopY = s5FloorFilter === "ALL"
        ? fp.total_height + maxExplodeLift + 1.0
        : (matchedFl ? (matchedFl.floor_index + 1) * fp.floor_height + 0.6 : fp.total_height + 0.6);
      buildingHeaders.push({
        name: s5Fit.by < 1 && s5Zoom * s5Fit.by < 0.5 && b.name.length > 24 ? `${b.name.slice(0, 22).trim()}…` : b.name, // on a wide campus long names would hide the houses
        tags: (buildingById(b.building_id)?.labels || []).slice(0, 4).join(" · "), // the institution's own
        x: orig.x,
        y: isBottomView ? -1.45 : visibleTopY + (isTopView ? 0 : 3.4), // above the rooms, not over their names
        z: isTopView ? orig.z - fp.d / 2 - 1.35 : orig.z,
      });
    });

    // Architectural layer-ordered painter's sort prevents slab-over-room clipping in Top, Iso, and Bottom views
    drawables.sort((a, b) => {
      if (isBottomView) {
        if (a.floorOrder !== b.floorOrder) return b.floorOrder - a.floorOrder;
        if (a.layerRank !== b.layerRank) return b.layerRank - a.layerRank;
        return a.depth - b.depth;
      }
      if (isTopView || s5Pitch > 0.22) {
        if (a.floorOrder !== b.floorOrder) return a.floorOrder - b.floorOrder;
        if (a.layerRank !== b.layerRank) return a.layerRank - b.layerRank;
        return a.depth - b.depth;
      }
      return a.depth - b.depth;
    });
    drawables.forEach((item) => drawArchitecturalBox(ctx, item, cx, cy, scale, labelQueue));

    // In Bottom View, paint translucent foundation strip beams, pad footings & glowing vertical risers on top of underside
    if (isBottomView) {
      (scene.buildings_3d || []).forEach((b) => drawFoundationUnderside(ctx, b, cx, cy, scale, labelQueue));
    }

    // Render collision-free unit & riser labels as a clean final pass (viewport-clamped so labels never clip)
    renderCollisionFreeLabels(ctx, labelQueue, cssW, cssH);

    // Building title banners (viewport-clamped so titles never clip off canvas edges)
    const titles = []; // among many buildings a title that would lie on another one waits until one comes closer
    buildingHeaders.forEach((bh) => {
      const pt = project3D(bh.x, bh.y, bh.z, cx, cy, scale);
      ctx.font = "bold 11.5px system-ui, sans-serif";
      const tw = ctx.measureText(bh.name).width;
      ctx.font = "10px system-ui, sans-serif";
      const bw = Math.max(tw, bh.tags ? ctx.measureText(bh.tags).width : 0) + 20;
      const bhPx = bh.tags ? 36 : 22;
      if (pt.sx < -bw || pt.sx > cssW + bw || pt.sy < -bhPx || pt.sy > cssH + bhPx) return;
      const bx0 = Math.max(10, Math.min(Math.max(10, cssW - bw - 10), pt.sx - bw / 2));
      const by0 = Math.max(42, Math.min(Math.max(42, cssH - bhPx - 8), pt.sy - bhPx / 2));
      if (s5Fit.by < 1 && titles.some((o) => bx0 < o[0] + o[2] + 2 && o[0] < bx0 + bw + 2 && by0 < o[1] + o[3] + 2 && o[1] < by0 + bhPx + 2)) return;
      titles.push([bx0, by0, bw, bhPx]);
      ctx.fillStyle = "rgba(15,23,42,0.92)";
      ctx.beginPath();
      ctx.roundRect(bx0, by0, bw, bhPx, 6);
      ctx.fill();
      ctx.strokeStyle = isBottomView ? "#22d3ee" : "#38bdf8";
      ctx.lineWidth = 1.2;
      ctx.stroke();
      ctx.fillStyle = "#e0f2fe";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      if (bh.tags) { ctx.fillStyle = "#bae6fd"; ctx.fillText(bh.tags, bx0 + bw / 2, by0 + 26); ctx.fillStyle = "#e0f2fe"; }
      ctx.font = "bold 11.5px system-ui, sans-serif";
      ctx.fillText(bh.name, bx0 + bw / 2, by0 + 11);
    });

    // 3D Camera Orientation HUD (Top-Left)
    const pitchDeg = Math.round((s5Pitch * 180) / Math.PI);
    const viewMode = pitchDeg > 58 ? "From above" : pitchDeg < -20 ? "From below" : Math.abs(pitchDeg) <= 12 ? "From the side" : "From an angle";
    const hudText = `${viewMode}, ${s5FloorFilter === "ALL" ? "all floors" : floorWord(s5FloorFilter)}, ${Math.round(s5Zoom * 100)}%`;
    ctx.font = "600 11px system-ui, sans-serif";
    const hudW = ctx.measureText(hudText).width + 18;
    ctx.fillStyle = "rgba(15,23,42,0.88)";
    ctx.beginPath();
    ctx.roundRect(12, 12, hudW, 24, 6);
    ctx.fill();
    ctx.strokeStyle = isBottomView ? "#22d3ee" : "#334155";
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

    const box = (colour, text) => `<span><i data-style="background:${colour}"></i>${text}</span>`;
    fill("s5LegendStrip", [`<span>${plural((scene.buildings_3d || []).length, "building")}</span>`, `<span>${plural(totalRooms, "room")}</span>`,
      totalStorages ? box("#D97706", plural(totalStorages, "store")) : "", totalUtilities ? box("#7C3AED", plural(totalUtilities, "technical room")) : "",
      totalWashrooms ? box("#06B6D4", plural(totalWashrooms, "washroom")) : "", box("#EF4444", "cooling and power always stay on"),
      (scene.campus_areas_3d || []).length ? `<span>${plural(scene.campus_areas_3d.length, "place outside", "places outside")}</span>` : ""].join(""));
  }

  /** What was pressed in the model. */
  function showItem(item) {
    const m = item.meta || {};
    const place = [m.building_name, m.floor_name].filter(Boolean).join(", ");
    const room = roomById(m.space_id || m.room_id || item.id) || state.data.spaces.find((s) => s.code === m.code && s.building_name === m.building_name);
    showBox("s5SelectedInspector", { html: room
      ? `<strong>${esc(room.code)}</strong> ${esc(room.name)} ${roomStateBadge(room.live_state)}<p class="muted">${esc(place)}, ${roomSize(room)}</p>
        <button type="button" class="btn" data-act="openRoom" data-id="${esc(room.space_id)}">Open the room</button>`
      : `<strong>${esc(m.name || words(item.kind))}</strong><p class="muted">${esc([place, m.kind_color && `${m.title}, ${plural(m.floor_count, "floor")}`, m.fixtures, m.spec, m.area_type && words(m.area_type), m.capacity && `room for ${m.capacity}`, m.operating_hours].filter(Boolean).join(", "))}</p>` });
  }

  // ---- turning and looking ----------------------------------------------------
  const view = { TOP: "TOP", BOTTOM: "BOTTOM", ISO: "ISO", FRONT: "FRONT", SIDE: "SIDE" };
  actions.view3d = ({ viewPreset }) => applyS5ViewPreset(view[viewPreset]);
  const MOVES = {
    left: () => { s5Yaw -= 0.28; }, right: () => { s5Yaw += 0.28; }, up: () => { s5Pitch = clampPitch(s5Pitch + 0.24); }, down: () => { s5Pitch = clampPitch(s5Pitch - 0.24); },
    closer: () => { s5Zoom = clampZoom(s5Zoom + 0.16 * Math.max(1, s5Zoom)); }, further: () => { s5Zoom = clampZoom(s5Zoom - 0.16 * Math.max(1, s5Zoom / 1.16)); },
  };
  function move(name) {
    MOVES[name]();
    if (!["closer", "further"].includes(name)) s5ActivePreset = "CUSTOM";
    syncS5ViewButtons();
    render3DCampusCanvas(s5SceneCache);
  }
  actions.move3d = ({ move: name }) => move(name);
  actions.reset3d = () => { s5SelectedKey = null; $("s5SelectedInspector").classList.add("hidden"); setS5FloorFilter("ALL"); applyS5ViewPreset("ISO"); };
  const layer = (id, set) => $(id).addEventListener("change", (e) => { set(e.target.checked); render3DCampusCanvas(s5SceneCache); });
  layer("s5CutawayToggle", (on) => { s5Cutaway = on; });
  layer("s5ExplodeFloorsToggle", (on) => { s5ExplodeFloors = on; });
  layer("s5ShowWashroomsToggle", (on) => { s5ShowWashrooms = on; });
  layer("s5ShowUtilitiesToggle", (on) => { s5ShowUtilities = on; });

  const canvas = $("spatial3dCanvas");
  let drag = null; // { x, y, pan, moved }
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey, moved: false };
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const [dx, dy] = [e.clientX - drag.x, e.clientY - drag.y];
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 5) return;
    Object.assign(drag, { x: e.clientX, y: e.clientY, moved: true });
    if (drag.pan) { s5PanX += dx; s5PanY += dy; } else {
      s5ActivePreset = "CUSTOM";
      s5Yaw += dx * 0.01;
      if (e.pointerType !== "touch") s5Pitch = clampPitch(s5Pitch + dy * 0.01); // a finger moving up or down scrolls the page
      syncS5ViewButtons();
    }
    render3DCampusCanvas(s5SceneCache);
  });
  canvas.addEventListener("pointercancel", () => { drag = null; });
  canvas.addEventListener("pointerup", (e) => {
    const pressed = drag && !drag.moved;
    drag = null;
    if (!pressed) return;
    const box = canvas.getBoundingClientRect();
    const [x, y] = [e.clientX - box.left, e.clientY - box.top];
    const hit = s5HitRegions.filter((r) => x >= r.minX && x <= r.maxX && y >= r.minY && y <= r.maxY).sort((a, b) => b.depth - a.depth)[0];
    if (!hit) return;
    s5SelectedKey = hit.item.hitKey;
    showItem(hit.item);
    render3DCampusCanvas(s5SceneCache);
  });
  canvas.addEventListener("wheel", (e) => {
    if (!e.ctrlKey && document.activeElement !== canvas) return; // the wheel scrolls the page until the model is chosen
    e.preventDefault();
    move(e.deltaY < 0 ? "closer" : "further");
  }, { passive: false });
  canvas.addEventListener("keydown", (e) => {
    const name = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", "+": "closer", "=": "closer", "-": "further" }[e.key];
    if (!name) return;
    e.preventDefault();
    move(name);
  });
  window.addEventListener("resize", () => { if (state.section === TAB) render3DCampusCanvas(s5SceneCache); });

  // ---- departments, centres and other places ---------------------------------------
  function drawLists(overview) {
    fill("s5DisciplinesList", overview.disciplines.map((d) => `<li><strong>${esc(d.name)}</strong> <span class="muted">${esc(d.code)}</span></li>`).join("") || '<li class="muted">None yet.</li>');
    fill("s5CoesList", overview.centers_of_excellence.map((c) => `<li><div><strong>${esc(c.name)}</strong><div class="muted">${esc((c.focus_areas || []).join(", "))}</div></div></li>`).join("") || '<li class="muted">None yet.</li>');
    const places = state.data.buildings.filter((b) => b.place);
    fill("s5AreasList", [
      ...places.map((b) => `<li><div><strong>${esc(b.name)}</strong><div class="muted">${esc([window.places.words(b), ...(b.labels || [])].join(" · "))}</div></div><button type="button" class="btn small" data-act="showPlace" data-id="${esc(b.building_id)}">Show</button></li>`),
      ...overview.campus_areas.map((a) => `<li><div><strong>${esc(a.name)}</strong><div class="muted">${esc([words(a.area_type), a.capacity && `room for ${a.capacity}`].filter(Boolean).join(" · "))}</div></div>${may("editCampus")
        ? `<button type="button" class="btn small" data-act="addPlace" data-area="${esc(a.area_id)}" data-name="${esc(a.name)}" data-kind="${esc(a.area_type)}" data-holds="${esc(a.capacity)}">Let people find it</button>` : ""}</li>`),
    ].join("") || '<li class="muted">None yet.</li>');
  }
  const add = (id, path, body) => onSubmit(id, async (f, form) => {
    await send("POST", `/api/v1/campus/${here()}/${path}`, body(f));
    form.reset();
    await draw();
    return `${f.name} is added.`;
  });
  add("s5AddDisciplineForm", "disciplines", (f) => f);
  add("s5AddCoeForm", "coes", (f) => ({ name: f.name, focus_areas: f.focus_areas.split(",").map((s) => s.trim()).filter(Boolean) }));

  // ---- a plan from words or from a drawing -----------------------------------------------
  let plan = null; // the plan that was looked at and can be added to the campus: { layout, source_type, source_prompt }
  function showPlan(box, res, source) {
    const l = res.draft_layout;
    const rooms = l.rooms || [];
    const others = [...(l.disciplines || []), ...(l.centers_of_excellence || []), ...(l.campus_areas || [])].map((x) => x.name);
    plan = { layout: l, ...source };
    forgetPlans();
    showBox(box, { html: `<h4>${esc(l.building?.name || "No new building")}${l.building?.floors_count ? `, ${plural(Number(l.building.floors_count), "floor")}` : ""}</h4>
      ${rooms.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Code</th><th>Name</th><th>Floor</th><th>Seats</th></tr></thead><tbody>${rooms.slice(0, 60).map((r) => `<tr><td>${esc(r.code)}</td><td>${esc(r.name)}</td><td>${esc(r.floor_number || "Ground")}</td><td>${esc(r.capacity)}</td></tr>`).join("")}</tbody></table></div>${rooms.length > 60 ? `<p class="muted">And ${rooms.length - 60} more.</p>` : ""}` : "<p>No rooms were found.</p>"}
      ${others.length ? `<p>Also: ${esc(others.join(", "))}.</p>` : ""}<p class="muted">Nothing has been added to your campus yet.</p>
      ${rooms.length || others.length ? `<button type="button" class="btn primary" data-act="publishPlan" data-box="${box}">Add this to the campus</button>` : ""}` });
  }
  const forgetPlans = () => ["s5PromptOutput", "s5BlueprintOutput"].forEach((id) => $(id).classList.add("hidden"));
  const lookAtWords = untilChanged("planWordsForm", () => $("s5PromptOutput").classList.add("hidden"));
  const lookAtDrawing = untilChanged("planDrawingForm", () => $("s5BlueprintOutput").classList.add("hidden"));
  onSubmit("planWordsForm", async (f) => {
    const still = lookAtWords();
    const res = await send("POST", `/api/v1/spatial/${here()}/generate-from-prompt`, { prompt: f.prompt, auto_publish: false });
    if (still()) showPlan("s5PromptOutput", res, { source_type: "TEXT_PROMPT", source_prompt: f.prompt });
  });
  onSubmit("planDrawingForm", async (f) => {
    const still = lookAtDrawing();
    const file = $("s5BlueprintFile").files[0];
    if (!file && !f.notes.trim()) throw new Error("Choose a file, or write what the plan shows.");
    const res = await send("POST", `/api/v1/spatial/${here()}/extract-blueprint`, {
      filename: file?.name || "notes.txt", blueprint_notes: f.notes, blueprint_base64: file ? (await readFile(file, "readAsDataURL")).split(",").pop() : "", auto_publish: false, picture_outside: Boolean(f.outside),
    });
    if (still()) showPlan("s5BlueprintOutput", res, { source_type: "BLUEPRINT_2D", source_prompt: f.notes, blueprint_fingerprint: res.blueprint_fingerprint || "" });
  });
  actions.publishPlan = async ({ box }) => {
    const res = await send("POST", `/api/v1/spatial/${here()}/publish`, plan);
    const n = [[res.spaces_created, "new room"], [res.spaces_updated, "changed room"], [res.campus_areas_created, "outdoor area"], [res.disciplines_created, "department"], [res.coes_created, "centre"]].filter(([count]) => count);
    showBox(box, `Added to your campus: ${n.map(([count, name]) => plural(count, name)).join(", ") || "nothing new"}.${(res.remarks || []).map((t) => ` ${t}`).join("")}`);
    return changed();
  };

  // ---- the institution's own model for reading plans (under Advanced) -------------------------
  function renderTier3Config(t3) {
    const pairsCount = Number(t3.verified_training_pairs_count || 0);
    settle("s5TrainingOptInToggle", t3.training_opt_in);
    $("s5LocalLlmUrl").value = t3.local_llm_url || "";
    $("s5LocalLlmModel").value = t3.local_llm_model || "";
    const outEl = $("s5Tier3Output");
    if (outEl.dataset.mode !== "export") {
      showBox("s5Tier3Output", {
        html: `<p>Plans are read by ${esc(t3.local_llm_configured ? `your model ${t3.local_llm_model}` : t3.outside_service || "the built-in reader")}. ${plural(pairsCount, "checked example")} collected so far.</p>`,
        verified_training_pairs_count: pairsCount,
      });
    }
  }
  onSubmit("buildingModelForm", async (f) => {
    const r = await send("PUT", `/api/v1/spatial/${here()}/tier3-config`, { training_opt_in: Boolean(f.training_opt_in), local_llm_url: f.local_llm_url, local_llm_model: f.local_llm_model });
    $("s5Tier3Output").dataset.mode = "config";
    renderTier3Config(r);
    return "Saved.";
  });
  actions.trainingFile = () => {
    $("s5Tier3Output").dataset.mode = "export";
    return download(withRole(`/api/v1/spatial/${here()}/training-dataset.jsonl`), "omnispace-plan-examples.jsonl");
  };
  window.buildingModel = { load: async () => renderTier3Config(await api(withRole(`/api/v1/spatial/${here()}/tier3-config`))) };

  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => {
    s5SceneCache = null;
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    plan = null;
  });
})();
