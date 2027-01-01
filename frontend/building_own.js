/*
 * What an institution has put into its buildings itself (backend/interiors.py), drawn in the detailed 3D view: its logo, pictures, notices, screens
 * with pictures or a video, stands and furniture. Used by building_3d.js. Nothing of it is a program: a picture is drawn on a canvas and
 * becomes the surface of a flat body, and a video is played by the browser.
 */
const buildingOwn = (() => {
  const PRINT = "system-ui, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
  const POINTS = 420; // of a drawn surface for each metre
  const MOST = 1400;
  const DEFAULT = "#1c3a57";
  const rgbOf = (hex) => parseInt(String(hex || DEFAULT).slice(1), 16);
  /** Dark or light writing, whatever can be read on this colour. */
  const inkOn = (hex) => { const [r, g, b] = [16, 8, 0].map((n) => ((rgbOf(hex) >> n) & 255) / 255); return r * 0.3 + g * 0.59 + b * 0.11 > 0.6 ? "#14202e" : "#ffffff"; };

  /** How high something is for its width: what a file says, or what fits its kind. */
  function shapeOf(item, files = {}) {
    if (item.kind === "logo") return files.logo ? files.logo.h / files.logo.w : 0.5;
    const file = files[item.file] || files[item.files?.[0]];
    if (item.kind === "picture" && file?.w) return Math.max(0.2, Math.min(3, file.h / file.w));
    if (item.kind === "screen") return 0.5625;
    return item.kind === "text" ? 0.62 : 0.6;
  }
  /** Lines that fit into `wide`, with what is left over cut off after `most`. */
  function lines(g, text, wide, most = 99) {
    const found = [];
    for (const piece of String(text || "").split("\n")) {
      let line = "";
      for (const word of piece.split(/\s+/)) {
        const next = line ? `${line} ${word}` : word;
        if (line && g.measureText(next).width > wide) { found.push(line); line = word; } else line = next;
      }
      found.push(line);
    }
    if (found.length > most) { found.length = most; found[most - 1] = `${found[most - 1].replace(/\s*\S*$/, "")} …`; }
    return found;
  }
  function fitted(g, image, x, y, w, h, how = "contain") {
    const [iw, ih] = [image.naturalWidth || image.videoWidth || image.width, image.naturalHeight || image.videoHeight || image.height];
    if (!iw || !ih) return;
    const k = how === "cover" ? Math.max(w / iw, h / ih) : Math.min(w / iw, h / ih);
    g.save();
    g.beginPath(); g.rect(x, y, w, h); g.clip();
    g.drawImage(image, x + (w - iw * k) / 2, y + (h - ih * k) / 2, iw * k, ih * k);
    g.restore();
  }
  /** Writing on a coloured ground, with the logo in the corner if there is one. */
  function writing(g, w, h, { title, text, color, logo, small = "" }) {
    const ground = color || DEFAULT;
    const ink = inkOn(ground);
    const pad = Math.min(w, h) * 0.09;
    g.fillStyle = ground; g.fillRect(0, 0, w, h);
    g.fillStyle = ink; g.globalAlpha = 0.16; g.fillRect(0, h - pad * 0.35, w, pad * 0.35); g.globalAlpha = 1;
    let y = pad;
    if (logo) { const high = h * 0.17; g.fillStyle = "#ffffff"; g.beginPath(); if (g.roundRect) g.roundRect(w - pad - high * 1.9, pad * 0.7, high * 1.9, high, 8); else g.rect(w - pad - high * 1.9, pad * 0.7, high * 1.9, high); g.fill(); fitted(g, logo, w - pad - high * 1.82, pad * 0.7 + high * 0.07, high * 1.74, high * 0.86); }
    g.fillStyle = ink;
    g.textBaseline = "top";
    let size = h * (text ? 0.15 : 0.22);
    g.font = `800 ${size}px ${PRINT}`;
    const wide = w - 2 * pad - (logo ? h * 0.36 : 0);
    let head = lines(g, title, wide, 3);
    while (size > h * 0.07 && (head.length > 2 || head.some((l) => g.measureText(l).width > wide))) { size *= 0.88; g.font = `800 ${size}px ${PRINT}`; head = lines(g, title, wide, 3); }
    if (title) for (const l of head) { g.fillText(l, pad, y); y += size * 1.14; }
    if (!text && !small) return;
    y += h * 0.03;
    let body = h * 0.088;
    const left = () => Math.max(1, Math.floor((h - y - pad * 0.7 - (small ? h * 0.08 : 0)) / (body * 1.32)));
    g.font = `400 ${body}px ${PRINT}`;
    while (body > h * 0.045 && lines(g, text, w - 2 * pad).length > left()) { body *= 0.92; g.font = `400 ${body}px ${PRINT}`; }
    for (const l of lines(g, text, w - 2 * pad, left())) { g.fillText(l, pad, y); y += body * 1.32; }
    if (small) { g.globalAlpha = 0.75; g.font = `500 ${h * 0.05}px ${PRINT}`; g.fillText(small, pad, h - pad * 0.7 - h * 0.05); g.globalAlpha = 1; }
  }

  /**
   * `scene`: {THREE, canvasOf, geometryOf, dressed, bodyOf, world, plan(), bright(floor, part, x, h, y, nx, ny), again()}. `hooks`: {url(fileId) or a full address -> where the browser gets it,
   * roomLines(part) -> {title, text} for a screen that shows what is on in its room}.
   */
  function make(scene, hooks = {}) {
    const { THREE } = scene;
    const { Solids } = buildingFurniture;
    const pictures = new Map(); // address -> image, promise or null
    const videos = new Map(); // address -> {video, bad}
    let own = null;
    let placed = []; // {item, spot, group, face, texture, canvas, video, slide, light}
    const root = new THREE.Group();
    let looked = { floor: 0, inside: false, room: "" };

    function image(address, then) {
      if (!address) return null;
      const known = pictures.get(address);
      if (known && !known.then) return known;
      if (known === null) return null;
      if (hooks.image) { const got = hooks.image(address); pictures.set(address, got); return got; }
      const wait = known || new Promise((resolve) => {
        const img = new Image();
        if (/^https:/.test(address)) img.crossOrigin = "anonymous"; // otherwise the graphics chip may not have it
        img.onload = () => { pictures.set(address, img); resolve(img); };
        img.onerror = () => { pictures.set(address, null); resolve(null); };
        img.src = address;
      });
      pictures.set(address, wait);
      wait.then((img) => { if (img) then(); });
      return null;
    }
    /** Where the browser gets a file: one of the institution's from OmniSpace, or its own web address as it is. */
    const url = (id) => (/^https:/.test(id || "") ? id : id ? (hooks.url ? hooks.url(id, later) : id) : "");
    const later = () => { placed.forEach((o) => o.canvas && face(o)); scene.again(); };
    function videoOf(address) {
      if (!videos.has(address)) {
        const video = document.createElement("video");
        Object.assign(video, { muted: true, loop: true, playsInline: true, preload: "metadata" });
        video.setAttribute("muted", ""); video.setAttribute("playsinline", "");
        if (/^https:/.test(address)) video.crossOrigin = "anonymous";
        const entry = { video, bad: false };
        video.addEventListener("error", () => { entry.bad = true; scene.again(); });
        video.src = address;
        videos.set(address, entry);
      }
      return videos.get(address);
    }

    /** Draws the face of one item again. */
    function face(one) {
      const { item, canvas } = one;
      const g = canvas.getContext("2d");
      const [w, h] = [canvas.width, canvas.height];
      const again = () => { if (placed.includes(one)) { face(one); scene.again(); } };
      const color = item.color || own.look?.colour || DEFAULT;
      const logo = image(own.look?.logo, again);
      g.globalAlpha = 1;
      g.clearRect(0, 0, w, h);
      if (item.kind === "logo") {
        if (item.plate !== "none") { g.fillStyle = item.plate === "colour" ? color : "#ffffff"; g.fillRect(0, 0, w, h); }
        const pad = item.plate === "none" ? 0 : Math.min(w, h) * 0.1;
        if (logo) fitted(g, logo, pad, pad, w - 2 * pad, h - 2 * pad);
        else writing(g, w, h, { title: own.name || "Your logo", text: "", color });
      } else if (item.kind === "text" || (item.kind === "stand" && !item.file && !item.url) || (item.kind === "screen" && item.shows === "text")) writing(g, w, h, { title: item.title, text: item.text, color, logo: item.withLogo === false ? null : logo });
      else if (item.kind === "screen" && item.shows === "room") { const now = hooks.roomLines?.(one.spot.part) || { title: item.name, text: "" }; writing(g, w, h, { ...now, color, logo }); }
      else if (item.kind === "screen" && item.shows === "logo") { g.fillStyle = color; g.fillRect(0, 0, w, h); if (logo) { g.fillStyle = "#ffffff"; g.fillRect(w * 0.24, h * 0.22, w * 0.52, h * 0.56); fitted(g, logo, w * 0.27, h * 0.26, w * 0.46, h * 0.48); } }
      else if (item.kind === "screen" && item.shows === "video") { // what is there before the video plays, or instead of it
        const first = image(url(item.poster), again);
        g.fillStyle = "#0b1120"; g.fillRect(0, 0, w, h);
        if (first) fitted(g, first, 0, 0, w, h, "cover");
        else { g.fillStyle = "#e5e7eb"; g.textAlign = "center"; g.textBaseline = "middle"; g.font = `600 ${h * 0.09}px ${PRINT}`; g.fillText(item.name || "Video", w / 2, h * 0.72, w * 0.8); g.textAlign = "left"; }
        const r = h * 0.13; g.fillStyle = "rgba(255, 255, 255, 0.92)"; g.beginPath(); g.arc(w / 2, h * 0.44, r, 0, Math.PI * 2); g.fill();
        g.fillStyle = "#0b1120"; g.beginPath(); g.moveTo(w / 2 - r * 0.36, h * 0.44 - r * 0.5); g.lineTo(w / 2 + r * 0.56, h * 0.44); g.lineTo(w / 2 - r * 0.36, h * 0.44 + r * 0.5); g.fill();
      } else {
        const all = item.files?.length ? item.files : [item.file || item.url];
        const img = image(url(all[(one.slide || 0) % all.length]), again);
        g.fillStyle = item.kind === "screen" ? "#0b1120" : "#f4f1ea"; g.fillRect(0, 0, w, h);
        if (img) fitted(g, img, 0, 0, w, h, item.kind === "screen" ? "contain" : "cover");
        else { g.fillStyle = "#8b98a8"; g.textAlign = "center"; g.textBaseline = "middle"; g.font = `500 ${h * 0.1}px ${PRINT}`; g.fillText(item.name || "Picture", w / 2, h / 2, w * 0.9); g.textAlign = "left"; }
        if (item.text && item.kind !== "screen") { g.fillStyle = "rgba(11, 17, 32, 0.78)"; g.fillRect(0, h * 0.87, w, h * 0.13); g.fillStyle = "#ffffff"; g.textBaseline = "middle"; g.font = `500 ${h * 0.055}px ${PRINT}`; g.fillText(item.text, w * 0.04, h * 0.935, w * 0.92); }
      }
      one.texture.needsUpdate = true;
    }
    /** The flat face at its place, seen from the side it looks to. */
    function sheetAt(spot, base, away) {
      const s = new Solids();
      const { along, at, look, from, to, low, high } = spot;
      const c = at + look * away;
      const p = (t, y) => (along ? [t, base + y, c] : [c, base + y, t]);
      const flip = along ? look > 0 : look < 0;
      const [a, b] = flip ? [from, to] : [to, from];
      s.face([p(a, low), p(b, low), p(b, high), p(a, high)], along ? [0, 0, look] : [look, 0, 0], 0xffffff, [[0, 0], [1, 0], [1, 1], [0, 1]]);
      return s;
    }
    function put(item) {
      const plan = scene.plan();
      const wide = item.wide || (item.kind === "logo" ? 1.2 : item.kind === "screen" ? 1.8 : 1.2);
      const shape = item.kind === "stand" ? 2 : shapeOf(item, own.files);
      const spot = buildingLive.spotOf({ ...item, wide }, plan, wide * shape);
      const one = { item, spot, group: null, light: [1, 1, 1] };
      if (!spot) return one;
      const base = (spot.floor - 1) * plan.storey;
      one.group = new THREE.Group();
      one.group.userData = { floor: spot.floor, outside: Boolean(spot.outside) };
      if (item.kind === "thing") {
        if (!buildingFurniture.THINGS[item.thing] && !buildingFine.FINE[item.thing]) return { ...one, spot: null };
        const { geometry, material, key } = scene.bodyOf(item.thing, item);
        const mesh = new THREE.Mesh(geometry, material);
        mesh.scale.setScalar(item.size || 1);
        one.body = key;
        mesh.position.set(spot.x, base, spot.y);
        mesh.rotation.y = spot.turn;
        mesh.castShadow = true; mesh.receiveShadow = true;
        one.group.add(mesh);
        one.shared = true;
      } else {
        let flat = spot;
        const body = new Solids();
        if (item.kind === "stand") { // a banner on a foot, with its two sides
          const turned = Math.abs(Math.sin(spot.turn)) > 0.7;
          const look = turned ? Math.sign(Math.sin(spot.turn)) : Math.sign(Math.cos(spot.turn));
          flat = { along: !turned, at: turned ? spot.x : spot.y, look, from: (turned ? spot.y : spot.x) - 0.425, to: (turned ? spot.y : spot.x) + 0.425, low: 0.12, high: 1.95 };
          const bar = (t0, t1, c0, c1, y0, y1, color) => (flat.along ? body.box(t0, base + y0, flat.at + c0, t1, base + y1, flat.at + c1, color) : body.box(flat.at + c0, base + y0, t0, flat.at + c1, base + y1, t1, color));
          body.as("steel"); bar(flat.from - 0.02, flat.to + 0.02, -0.13, 0.13, 0.0, 0.05, 0xaab2b9); bar(flat.from - 0.01, flat.to + 0.01, -0.03, 0.03, 0.05, 0.12, 0xaab2b9); bar(flat.from - 0.01, flat.to + 0.01, -0.012, 0.012, 1.95, 1.98, 0xaab2b9); bar((flat.from + flat.to) / 2 - 0.012, (flat.from + flat.to) / 2 + 0.012, -0.03 * look - 0.008, -0.03 * look + 0.008, 0.05, 1.97, 0x8d969f);
          body.as("things"); bar(flat.from, flat.to, -0.004, 0.004, 0.12, 1.95, 0xe6e8ea);
        } else {
          const deep = item.kind === "screen" ? 0.055 : 0.02;
          const rim = item.kind === "screen" ? 0.022 : item.kind === "picture" && item.frame !== "none" ? 0.035 : 0;
          const [c0, c1] = [Math.min(flat.at, flat.at + flat.look * deep), Math.max(flat.at, flat.at + flat.look * deep)];
          const bar = (t0, t1, y0, y1, out, color) => { const [a, b] = flat.look > 0 ? [c0, c1 + out] : [c0 - out, c1]; return flat.along ? body.box(t0, base + y0, a, t1, base + y1, b, color) : body.box(a, base + y0, t0, b, base + y1, t1, color); };
          const color = item.kind === "screen" ? 0x14181d : item.kind === "logo" && item.plate === "none" ? 0 : { black: 0x20252b, white: 0xf0eeea }[item.frame] || (item.kind === "picture" ? 0x7a5434 : 0xb9c0c7);
          if (!(item.kind === "logo" && item.plate === "none")) { body.as(item.kind === "picture" && !item.frame ? "wood" : item.kind === "screen" ? "gloss" : "steel"); bar(flat.from, flat.to, flat.low, flat.high, 0, color); }
          if (rim) for (const [t0, t1, y0, y1] of [[flat.from - rim, flat.to + rim, flat.low - rim, flat.low], [flat.from - rim, flat.to + rim, flat.high, flat.high + rim], [flat.from - rim, flat.from, flat.low, flat.high], [flat.to, flat.to + rim, flat.low, flat.high]]) bar(t0, t1, y0, y1, 0.012, color);
          one.deep = deep;
          if (spot.outside) { body.as("steel"); for (const t of [flat.from + 0.12, flat.to - 0.16]) bar(t, t + 0.04, 2.82, flat.low, 0, 0x59636f); }
        }
        one.flat = flat;
        const parts = body.order.length ? scene.dressed(body) : null;
        if (parts) { const mesh = new THREE.Mesh(parts.geometry, parts.material); mesh.castShadow = true; mesh.receiveShadow = true; one.group.add(mesh); }
        const canvas = scene.canvasOf();
        const k = Math.min(POINTS, MOST / Math.max(flat.to - flat.from, flat.high - flat.low));
        canvas.width = Math.max(64, Math.round((flat.to - flat.from) * k));
        canvas.height = Math.max(64, Math.round((flat.high - flat.low) * k));
        one.canvas = canvas;
        one.texture = textureOf(canvas);
        const glows = item.kind === "screen";
        const see = item.kind === "logo" && item.plate === "none";
        const material = glows ? new THREE.MeshBasicMaterial({ map: one.texture, toneMapped: false }) : new THREE.MeshStandardMaterial({ map: one.texture, roughness: 0.6, transparent: see, alphaTest: see ? 0.05 : 0 });
        const mesh = new THREE.Mesh(scene.geometryOf(sheetAt(flat, base, one.deep !== undefined ? one.deep + 0.002 : 0.006)), material);
        mesh.receiveShadow = !glows;
        one.face = mesh;
        one.group.add(mesh);
        placed.push(one);
        face(one);
        placed.pop();
      }
      root.add(one.group);
      return one;
    }
    function textureOf(from) {
      const t = new THREE.Texture(from);
      t.colorSpace = THREE.SRGBColorSpace; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearFilter; t.generateMipmaps = false; t.needsUpdate = true;
      return t;
    }
    function drop(one) {
      if (!one.group) return;
      root.remove(one.group);
      if (one.shared) return;
      one.group.traverse((m) => m.geometry?.dispose());
      one.face?.material.dispose(); one.texture?.dispose(); one.moving?.dispose();
    }
    /** Another set of things: what is the same stays as it is. */
    function set(next, always = false) {
      const old = placed;
      const same = (a, b) => !always && own && next && a.spot && JSON.stringify(a.item) === JSON.stringify(b) && own.look === next.look;
      own = next;
      placed = [];
      for (const item of next?.items || []) { const was = old.find((o) => same(o, item)); if (was) { old.splice(old.indexOf(was), 1); placed.push(was); } else placed.push(put(item)); }
      old.forEach(drop);
      const used = new Set((next?.items || []).filter((i) => i.shows === "video").map((i) => url(i.file || i.url)));
      for (const [address, { video }] of videos) if (!used.has(address)) { video.pause(); video.removeAttribute("src"); videos.delete(address); }
      show(looked);
    }
    /** What is seen from here, and how much light it gets. */
    function show({ floor, inside, outside, room = "" }) {
      looked = { floor, inside, outside, room };
      for (const one of placed) {
        if (!one.group) continue;
        const { floor: f, outside: out } = one.group.userData;
        one.group.visible = outside ? out : !out && f === floor;
        if (!one.group.visible) { stop(one); continue; }
        if (one.face && one.item.kind !== "screen") {
          const { flat, spot } = one;
          const k = inside && !out ? scene.bright(floor, spot.part, flat.along ? (flat.from + flat.to) / 2 : flat.at + flat.look * 0.05, (flat.low + flat.high) / 2, flat.along ? flat.at + flat.look * 0.05 : (flat.from + flat.to) / 2, flat.along ? 0 : flat.look, flat.along ? flat.look : 0) : [1, 1, 1];
          one.face.material.color.setRGB(...k);
        }
      }
    }

    // ---- what moves on the screens ------------------------------------------------------------------
    function start(one) {
      const address = url(one.item.file || one.item.url);
      if (!address || hooks.image) return false;
      const entry = videoOf(address);
      if (entry.bad) return false;
      one.video = entry.video;
      entry.video.play()?.catch(() => { one.held = true; }); // some browsers want a press first
      if (!one.moving) { one.moving = textureOf(entry.video); }
      return true;
    }
    function stop(one) { if (one.video) { one.video.pause(); one.video = null; if (one.face && one.texture) { one.face.material.map = one.texture; one.face.material.needsUpdate = true; } } }
    let since = 0;
    /** Called for every picture. Says whether something on a screen goes on moving. */
    function frame(dt, here) {
      since += dt;
      let moving = false;
      for (const one of placed) {
        if (!one.group?.visible || one.item.kind !== "screen") continue;
        const { spot, item } = one;
        const near = here && here.floor === spot.floor && here.room === spot.part && Math.hypot((spot.along ? (spot.from + spot.to) / 2 : spot.at) - here.x, (spot.along ? spot.at : (spot.from + spot.to) / 2) - here.y) < 16;
        if (item.shows === "video") {
          const wanted = near && (one.wanted ?? item.auto !== false) && (!item.url || one.wanted); // a video from another place begins only when somebody wants it
          if (wanted && !one.video && !one.held) start(one);
          if (!wanted && one.video) stop(one);
          const v = one.video;
          if (v && v.readyState >= 2 && !v.paused && v.videoWidth) {
            if (v.width !== v.videoWidth) Object.assign(v, { width: v.videoWidth, height: v.videoHeight }); // Three.js reads the size of the element, which is 0 by itself
            if (one.face.material.map !== one.moving) { one.face.material.map = one.moving; one.face.material.needsUpdate = true; }
            if (since > 0.055) one.moving.needsUpdate = true;
            moving = true;
          } else if (v && !v.paused) moving = true;
        } else if (near && (item.files?.length || 0) > 1) {
          one.time = (one.time || 0) + dt;
          if (one.time > (item.seconds || 8)) { one.time = 0; one.slide = (one.slide || 0) + 1; face(one); }
          moving = moving || "slow";
        } else if (near && item.shows === "room") { one.time = (one.time || 0) + dt; if (one.time > 20) { one.time = 0; face(one); } }
      }
      if (since > 0.055) since = 0;
      return moving;
    }
    /** Somebody wants a video on a screen to play, or to stop. Says whether it can. */
    function play(id, on) {
      const one = placed.find((o) => o.item.id === id);
      if (!one || one.item.shows !== "video") return false;
      one.wanted = on;
      one.held = false;
      if (on) start(one); else stop(one);
      scene.again();
      return !videos.get(url(one.item.file || one.item.url))?.bad;
    }

    return { root, set, show, frame, play, again: () => placed.forEach((o) => o.canvas && face(o)),
      isPlaying: (id) => { const o = placed.find((p) => p.item.id === id); return Boolean(o?.video && !o.video.paused); },
      /** For buildingLive.find() and for walking around it. */
      on: (f) => placed.filter((o) => o.spot && !o.spot.outside && o.spot.floor === f).map((o) => ({ item: o.item, spot: o.spot })),
      standing: () => placed.filter((o) => o.spot && (o.item.kind === "thing" || o.item.kind === "stand")).map((o) => ({ name: o.item.kind === "stand" ? "stand" : o.item.thing, x: o.spot.x, y: o.spot.y, turn: o.spot.turn, size: o.item.size || 1, floor: o.spot.floor })),
      /** The middle of each thing, for what happens near it. */
      places: () => placed.filter((o) => o.spot && !o.spot.outside).map(({ item, spot }) => ({ id: item.id, floor: spot.floor, room: spot.part, x: spot.look ? (spot.along ? (spot.from + spot.to) / 2 : spot.at) : spot.x, y: spot.look ? (spot.along ? spot.at : (spot.from + spot.to) / 2) : spot.y })),
      lost: () => placed.filter((o) => !o.spot).map((o) => o.item.id),
      /** Whether one of its things is drawn with this body, see bodyOf() in building_3d.js. */
      uses: (key) => placed.some((o) => o.body === key),
      dispose() { placed.forEach(drop); placed = []; for (const { video } of videos.values()) { video.pause(); video.removeAttribute("src"); } videos.clear(); } };
  }

  return { make, shapeOf, lines, writing, inkOn, rgbOf };
})();
