/*
 * Shows a building of an architect in space: what architect_shapes.js has raised from drawings, or a 3D file exactly as it came. Turn it, walk in it,
 * switch layers and floors, cut it open, press a thing, measure. Drawn with Three.js (frontend/vendor/architect-three-*.min.js), and only when something changes.
 */
const architectView = (() => {
  const SKY = { light: 0xffffff, ground: 0x8fa0b5 };
  const EYE = 1.6;
  const STEP_UP = 0.62; // a stair or a step, and no wall
  const MOST_FOR_WALLS = 900_000; // triangles; above that somebody walks without bumping into things
  const PASS = /\b(doors?|t(ü|ue)r(en)?|portes?|puertas?)\b/i;
  const SEEN_THROUGH = new Set(["walls", "floor", "windows", "doors", "columns", "stairs"]);
  const RUNS = new Set(["pipe", "wire", "duct"]);

  function make(canvas, { onPress = () => {}, onMeasure = () => {}, onMode = () => {} } = {}) {
    const T = window.THREE_MODELS;
    const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2.5));
    const most = renderer.capabilities.getMaxAnisotropy();
    const world = new T.Scene();
    const camera = new T.PerspectiveCamera(45, 1, 0.05, 1000);
    const sun = new T.DirectionalLight(0xffffff, 1.6);
    const thin = { value: 0 }; // how much wider a run is drawn for each metre it is away: a wire stays visible from far off
    const sky = new T.HemisphereLight(SKY.light, SKY.ground, 1.9);
    sun.position.set(0.55, 1, 0.75);
    world.add(sun, sky);
    const cutter = new T.Plane(new T.Vector3(0, -1, 0), 0);
    const mark = new T.Group(); // what is pressed, measured
    const signs = new T.Group(); // names of rooms, places of pictures
    world.add(mark, signs);

    let shown = null; // {root, meshes: [{mesh, key, level, owners, name, says}], groups: Map, box, floors}
    let off = new Set();
    let level = null;
    let through = false;
    let mode = "turn";
    let cut = 1;
    let chosen = null;
    let measured = [];
    let waiting = 0;
    let grid = null;
    let gone = false;
    const eye = { yaw: -0.6, pitch: 0.7, far: 20, at: new T.Vector3() }; // turning
    const feet = { x: 0, y: 0, z: 0, yaw: 0, pitch: 0 }; // walking
    const held = new Set();

    // ---- drawing ------------------------------------------------------------------------------------------------------------------------------------
    function again() {
      if (!waiting && !gone) waiting = requestAnimationFrame(frame);
    }
    let last = 0;
    function frame(now) {
      waiting = 0;
      if (gone) return;
      const dt = Math.min(0.1, (now - last) / 1000 || 0.016);
      last = now;
      if (held.size) { move(dt); again(); }
      size();
      aim();
      renderer.render(world, camera);
    }
    function size() {
      const [w, h] = [canvas.clientWidth, canvas.clientHeight];
      if (!w || !h) return;
      const ratio = renderer.getPixelRatio();
      if (canvas.width !== Math.floor(w * ratio) || canvas.height !== Math.floor(h * ratio)) renderer.setSize(w, h, false);
      camera.aspect = w / h;
    }
    function aim() {
      for (const s of signs.children) if (s.userData.isName) {
        const { wide, high, y } = s.userData;
        const by = mode === "walk" ? 0.28 : 1;
        s.scale.set(wide * by, high * by, 1);
        s.position.y = mode === "walk" ? y + 0.9 : y;
        s.material.opacity = mode === "walk" && Math.hypot(s.position.x - feet.x, s.position.z - feet.z) < 1 ? 0 : 1;
      } else s.scale.setScalar(mode === "walk" ? 0.4 : Math.max(0.55, eye.far * 0.05)); // large enough for a finger, from far off too
      if (mode === "walk") {
        camera.fov = canvas.clientWidth < canvas.clientHeight ? 78 : 65;
        camera.position.set(feet.x, feet.y + EYE, feet.z);
        camera.lookAt(feet.x + Math.sin(feet.yaw) * Math.cos(feet.pitch), feet.y + EYE + Math.sin(feet.pitch), feet.z - Math.cos(feet.yaw) * Math.cos(feet.pitch));
      } else {
        camera.fov = 45;
        const out = Math.cos(eye.pitch) * eye.far;
        camera.position.set(eye.at.x + Math.sin(eye.yaw) * out, eye.at.y + Math.sin(eye.pitch) * eye.far, eye.at.z + Math.cos(eye.yaw) * out);
        camera.lookAt(eye.at);
      }
      const wide = shown ? shown.size : 20;
      camera.near = mode === "walk" ? 0.05 : Math.max(0.02, eye.far / 400);
      camera.far = Math.max(60, wide * 6 + eye.far * 2);
      camera.updateProjectionMatrix();
      thin.value = (2 * Math.tan((camera.fov * Math.PI) / 360) * (through ? 1.5 : 0.8)) / (canvas.clientHeight || 520);
    }
    function wider(material) {
      material.onBeforeCompile = (shader) => {
        shader.uniforms.thin = thin;
        shader.vertexShader = `uniform float thin;\n${shader.vertexShader.replace("#include <begin_vertex>", "#include <begin_vertex>\ntransformed += normal * thin * max(0.0, -(modelViewMatrix * vec4(position, 1.0)).z);")}`;
      };
      material.customProgramCacheKey = () => "wider";
      return material;
    }

    // ---- what is shown --------------------------------------------------------------------------------------------------------------------------------
    function clear() {
      unmark();
      signs.clear();
      if (shown) {
        world.remove(shown.root);
        shown.root.traverse((o) => {
          o.geometry?.dispose();
          for (const m of [o.material].flat()) if (m) { for (const v of Object.values(m)) if (v?.isTexture) v.dispose(); m.dispose(); }
        });
      }
      shown = null;
      grid = null;
      chosen = null;
      world.environment?.dispose();
      world.environment = null;
    }
    function keepView(how) {
      const box = new T.Box3().setFromObject(shown.root);
      shown.box = box;
      shown.size = Math.max(1, box.getSize(new T.Vector3()).length());
      if (how !== "stay") home();
      applyAll();
    }
    /** What architectShapes.raise() made. `stay`: the same building after a change, so nobody is moved. */
    function showDrawing(made, { stay = false } = {}) {
      clear();
      renderer.toneMapping = T.NoToneMapping;
      sun.intensity = 1.6;
      sky.intensity = 1.9;
      const root = new T.Group();
      const groups = new Map();
      const seams = seamsOf(made.parts.filter((p) => p.fills));
      shown = { root, meshes: [], groups, floors: made.floors, drawing: true };
      for (const part of made.parts) {
        const shape = new T.BufferGeometry();
        shape.setAttribute("position", new T.Float32BufferAttribute(part.points, 3));
        shape.setAttribute("normal", new T.Float32BufferAttribute(part.normals, 3));
        const glass = part.how === "glass";
        const paint = new T.MeshLambertMaterial({ color: part.color, side: T.DoubleSide, transparent: glass, opacity: glass ? 0.45 : 1, depthWrite: !glass });
        const mesh = new T.Mesh(shape, RUNS.has(part.how) ? wider(paint) : paint);
        root.add(mesh);
        const key = part.how === "floor" ? "floor_plate" : part.kind;
        if (["wall", "column", "stairs", "furniture"].includes(part.how) && shape.attributes.position.count < 400_000) {
          const edges = new T.EdgesGeometry(shape, 30);
          if (part.how === "wall") edges.setAttribute("position", new T.Float32BufferAttribute(withoutSeams(edges.attributes.position.array, part.fills ? null : seams), 3));
          mesh.add(new T.LineSegments(edges, new T.LineBasicMaterial({ color: 0x1f2a3a, transparent: true, opacity: 0.45 })));
        }
        shown.meshes.push({ mesh, key, level: part.level, owners: part.owners, part, clear: part.how === "floor" ? "floor" : part.kind, run: RUNS.has(part.how) || part.how === "symbol", solid: !RUNS.has(part.how) && part.how !== "flat" });
        if (!groups.has(key)) groups.set(key, { key, title: part.how === "floor" ? "Floors" : part.kind, color: part.color });
      }
      world.add(root);
      for (const name of made.names) signs.add(label(name));
      keepView(stay ? "stay" : "home");
    }
    const isUpright = (p, i) => Math.abs(p[i] - p[i + 3]) < 1e-4 && Math.abs(p[i + 2] - p[i + 5]) < 1e-4;
    /** The wall above and below a window is a piece of its own. Where it meets the wall beside it, nobody would see a line: [x, z, from, to]. */
    function seamsOf(parts) {
      const list = [];
      for (const { points } of parts) {
        const shape = new T.BufferGeometry();
        shape.setAttribute("position", new T.Float32BufferAttribute(points, 3));
        const p = new T.EdgesGeometry(shape, 30).attributes.position.array;
        for (let i = 0; i < p.length; i += 6) if (isUpright(p, i)) list.push([p[i], p[i + 2], Math.min(p[i + 1], p[i + 4]), Math.max(p[i + 1], p[i + 4])]);
      }
      return list;
    }
    function withoutSeams(p, seams) {
      const kept = [];
      for (let i = 0; i < p.length; i += 6) {
        if (!isUpright(p, i)) { kept.push(...p.slice(i, i + 6)); continue; }
        if (!seams) continue; // the piece itself: all of its upright lines are seams
        let left = [[Math.min(p[i + 1], p[i + 4]), Math.max(p[i + 1], p[i + 4])]];
        for (const [x, z, low, high] of seams) if (Math.abs(x - p[i]) < 0.03 && Math.abs(z - p[i + 2]) < 0.03) left = left.flatMap(([a, b]) => [[a, Math.min(b, low)], [Math.max(a, high), b]].filter(([c, d]) => d - c > 0.01));
        for (const [a, b] of left) kept.push(p[i], a, p[i + 2], p[i], b, p[i + 2]);
      }
      return kept;
    }
    function label({ text, x, y, z, level: of }) {
      const paper = document.createElement("canvas");
      const pen = paper.getContext("2d");
      const font = "600 44px system-ui, sans-serif";
      pen.font = font;
      paper.width = Math.ceil(Math.max(...text.map((t) => pen.measureText(t).width))) + 36;
      paper.height = text.length * 52 + 16;
      pen.font = font;
      pen.fillStyle = "rgb(255 255 255 / 0.88)";
      pen.beginPath();
      pen.roundRect(0, 0, paper.width, paper.height, 16);
      pen.fill();
      pen.fillStyle = "#1e293b";
      pen.textAlign = "center";
      text.forEach((t, i) => pen.fillText(t, paper.width / 2, 48 + i * 52));
      return sign(paper, x, y + 1.3, z, paper.width / 150, paper.height / 150, { level: of, isName: true });
    }
    function sign(paper, x, y, z, wide, high, about) {
      const picture = new T.CanvasTexture(paper);
      picture.colorSpace = T.SRGBColorSpace;
      const sprite = new T.Sprite(new T.SpriteMaterial({ map: picture, depthTest: true, transparent: true }));
      sprite.position.set(x, y, z);
      sprite.scale.set(wide, high, 1);
      sprite.userData = { ...about, wide, high, y };
      return sprite;
    }
    /** Where pictures were taken: [{id, name, level, x, z}]. Pressing one opens it. */
    function setPictures(list) {
      signs.children.filter((s) => s.userData.picture).forEach((s) => { s.material.map.dispose(); s.material.dispose(); signs.remove(s); });
      if (!shown?.drawing) return;
      for (const p of list) {
        const floor = shown.floors.find((f) => f.level === p.level);
        if (!floor) continue;
        const paper = document.createElement("canvas");
        paper.width = paper.height = 96;
        const pen = paper.getContext("2d");
        pen.fillStyle = "#2563eb";
        pen.beginPath(); pen.arc(48, 48, 46, 0, 7); pen.fill();
        pen.strokeStyle = "#fff"; pen.lineWidth = 7;
        pen.strokeRect(22, 34, 52, 34);
        pen.beginPath(); pen.arc(48, 51, 9, 0, 7); pen.stroke();
        signs.add(sign(paper, p.x, floor.at + 1.55, p.z, 0.55, 0.55, { picture: p.id, name: p.name, level: p.level }));
      }
      applyAll();
    }

    /** A GLB, as it is. Resolves with what is in it. */
    async function showModel(bytes) {
      const loader = new T.GLTFLoader();
      loader.register((parser) => { // pictures come through <img>, which the security rules of the page allow, in their full size
        parser.textureLoader = new T.TextureLoader(parser.options.manager);
        return { name: "own-pictures" };
      });
      const file = await new Promise((resolve, reject) => { loader.parse(bytes, "", resolve, reject); });
      if (gone) return null;
      clear();
      renderer.toneMapping = T.NeutralToneMapping; // leaves the colors of materials as they are
      const room = new T.PMREMGenerator(renderer);
      world.environment = room.fromScene(new T.RoomEnvironment(), 0.04).texture; // metal and glass have something to mirror
      room.dispose();
      const storeys = file.scene.userData.storeys || [];
      const isIfc = Boolean(file.scene.userData.storeys);
      sun.intensity = isIfc ? 1.2 : 1;
      sky.intensity = isIfc ? 0.9 : 0.3;
      const root = new T.Group();
      root.add(file.scene);
      const groups = new Map();
      shown = { root, meshes: [], groups, drawing: false, floors: storeys.map((s, n) => ({ level: n, at: s.at, name: s.name })), isIfc };
      const branches = top(file.scene);
      file.scene.updateMatrixWorld(true);
      file.scene.traverse((mesh) => {
        if (!mesh.isMesh) return;
        let named = mesh;
        while (named.parent && named.parent !== file.scene && !named.userData.class && (!named.name || (named.parent.isGroup && named.parent.children.length > 1 && named.parent.userData.class))) named = named.parent;
        const about = named.userData.class ? named : mesh;
        const key = about.userData.system || branches.get(branch(mesh, branches)) || "Everything";
        for (const m of [mesh.material].flat()) {
          for (const v of Object.values(m)) if (v?.isTexture) v.anisotropy = most;
          if (isIfc) m.flatShading = true;
        }
        shown.meshes.push({ mesh, key, level: about.userData.storey ?? null, owners: null, name: about.name || named.name || mesh.parent?.name || "", about: about.userData, clear: about.userData.system || "", solid: !["cold_water", "hot_water", "drainage", "power", "lighting", "data"].includes(about.userData.system) });
        if (!groups.has(key)) groups.set(key, { key, title: key, color: `#${([mesh.material].flat()[0].color || new T.Color(0xaaaaaa)).getHexString()}` });
      });
      world.add(root);
      keepView("home");
      return { groups: groups.size, floors: shown.floors.length, clips: file.animations?.length || 0 };
    }
    /** The first place at which a model divides into several things is how its maker has ordered it. */
    function top(scene) {
      let at = scene;
      while (at.children.length === 1 && at.children[0].children.length) [at] = at.children;
      const names = new Map();
      if (at.children.length > 1 && at.children.length <= 60) at.children.forEach((c, i) => names.set(c, (c.name || `Part ${i + 1}`).replace(/_/g, " ")));
      return names;
    }
    function branch(mesh, names) {
      let at = mesh;
      while (at && !names.has(at)) at = at.parent;
      return at;
    }

    // ---- layers, floors, cutting ------------------------------------------------------------------------------------------------------------------------
    const onFloor = (one) => level === null || one.level === null || one.level === level;
    function applyAll() {
      if (!shown) return;
      for (const one of shown.meshes) {
        one.mesh.visible = !off.has(one.key) && onFloor(one);
        const weak = through && SEEN_THROUGH.has(one.clear);
        for (const m of [one.mesh.material].flat()) {
          m.userData.was ||= { opacity: m.opacity, transparent: m.transparent, depthWrite: m.depthWrite };
          const { was } = m.userData;
          const want = weak ? { opacity: Math.min(was.opacity, 0.14), transparent: true, depthWrite: false } : was;
          if (m.transparent !== want.transparent) m.needsUpdate = true;
          Object.assign(m, want);
        }
        for (const line of one.mesh.children) if (line.isLineSegments) line.material.opacity = through ? 0.13 : 0.45;
      }
      signs.children.forEach((s) => { s.visible = (level === null || s.userData.level === level) && (!s.userData.isName || !off.has("names")); });
      const box = boxNow();
      const top_ = box.min.y + (box.max.y - box.min.y) * cut + 0.001;
      cutter.constant = top_;
      renderer.clippingPlanes = cut < 1 ? [cutter] : [];
      grid = null;
      again();
    }
    function boxNow() {
      if (level === null || !shown) return shown.box;
      const box = new T.Box3();
      shown.meshes.filter((m) => m.level === level && m.solid).forEach((m) => { m.mesh.geometry.boundingBox || m.mesh.geometry.computeBoundingBox(); box.union(m.mesh.geometry.boundingBox.clone().applyMatrix4(m.mesh.matrixWorld)); });
      return box.isEmpty() ? shown.box : box;
    }
    function home() {
      if (!shown) return;
      const box = boxNow();
      box.getCenter(eye.at);
      eye.yaw = -0.55;
      eye.pitch = 0.75;
      // as near as it goes with every corner still in the picture
      const shape = (canvas.clientWidth || 800) / (canvas.clientHeight || 520);
      const up = Math.tan((45 * Math.PI) / 360) * 0.92;
      const ahead = new T.Vector3(-Math.sin(eye.yaw) * Math.cos(eye.pitch), -Math.sin(eye.pitch), -Math.cos(eye.yaw) * Math.cos(eye.pitch));
      const side = new T.Vector3().crossVectors(ahead, new T.Vector3(0, 1, 0)).normalize();
      const top_ = new T.Vector3().crossVectors(side, ahead);
      eye.far = 0.5;
      for (let i = 0; i < 8; i += 1) {
        const v = new T.Vector3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z).sub(eye.at);
        eye.far = Math.max(eye.far, Math.max(Math.abs(v.dot(top_)) / up, Math.abs(v.dot(side)) / (up * shape)) - v.dot(ahead));
      }
      again();
    }

    // ---- pressing ---------------------------------------------------------------------------------------------------------------------------------------
    const ray = new T.Raycaster();
    const beside = matchMedia("(pointer: coarse)").matches ? 16 : 7;
    /** What is under a finger. A pipe or a wire is thin, so one right beside the finger counts, unless it is behind something. */
    function under(px, py) {
      size();
      aim();
      camera.updateMatrixWorld();
      const straight = along(px, py);
      if (straight?.picture || straight?.one.run || mode === "measure") return straight;
      let best = null;
      for (const far of [beside / 2, beside]) for (let k = 0; k < 8 && !best; k += 1) {
        const hit = along(px + Math.cos((k * Math.PI) / 4) * far, py + Math.sin((k * Math.PI) / 4) * far, true);
        if (hit?.one?.run) best = hit;
      }
      return best || straight;
    }
    function along(px, py, onlyRuns = false) {
      const box = canvas.getBoundingClientRect();
      ray.setFromCamera(new T.Vector2(((px - box.left) / box.width) * 2 - 1, 1 - ((py - box.top) / box.height) * 2), camera);
      const open = (hit) => cut >= 1 || hit.point.y <= cutter.constant;
      const onSign = onlyRuns ? null : ray.intersectObjects(signs.children.filter((s) => s.visible && s.userData.picture), false)[0];
      const hits = [];
      for (const one of shown.meshes) if (one.mesh.visible) for (const hit of ray.intersectObject(one.mesh, false)) if (open(hit)) hits.push({ ...hit, one });
      hits.sort((a, b) => a.distance - b.distance);
      const first = through ? hits.find((h) => !SEEN_THROUGH.has(h.one.clear)) || hits[0] : hits.find((h) => h.one.clear !== "windows") || hits[0];
      if (onSign && (!hits[0] || onSign.distance <= hits[0].distance + 0.3)) return { picture: onSign.object.userData.picture };
      return first || null;
    }
    function press(px, py) {
      if (!shown) return;
      const hit = under(px, py);
      if (hit?.picture) { onPress({ picture: hit.picture }); return; }
      if (mode === "measure") { measure(hit, px, py); return; }
      unmark();
      if (!hit) { onPress(null); return; }
      const { one } = hit;
      const point = { x: hit.point.x, y: hit.point.y, z: hit.point.z };
      if (one.owners) {
        const owner = find(one.owners, hit.faceIndex);
        lightUp(one, owner.from, owner.to);
        chosen = owner;
        onPress({ info: owner.info, part: one.part, point });
      } else {
        lightUp(one);
        const box = new T.Box3().setFromObject(one.mesh).getSize(new T.Vector3());
        onPress({ name: one.name, about: one.about, key: one.key, size: { x: box.x, y: box.y, z: box.z }, point });
      }
    }
    function find(owners, face) {
      let [a, b] = [0, owners.length - 1];
      while (a < b) { const m = (a + b) >> 1; if (owners[m].to <= face) a = m + 1; else b = m; }
      return owners[a];
    }
    function lightUp({ mesh, run }, from, to) {
      let shape = mesh.geometry;
      if (from !== undefined) {
        shape = new T.BufferGeometry();
        for (const name of ["position", "normal"]) shape.setAttribute(name, new T.BufferAttribute(mesh.geometry.attributes[name].array.slice(from * 9, to * 9), 3));
      }
      const paint = new T.MeshBasicMaterial({ color: 0xffb020, transparent: true, opacity: run ? 0.9 : 0.5, side: T.DoubleSide, depthTest: !through, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
      const glow = new T.Mesh(shape, run ? wider(paint) : paint);
      glow.applyMatrix4(mesh.matrixWorld);
      glow.userData.own = from !== undefined;
      glow.renderOrder = 5;
      mark.add(glow);
      again();
    }
    function unmark() {
      mark.children.slice().forEach((m) => { if (m.userData.own) m.geometry.dispose(); m.material.map?.dispose(); m.material.dispose(); mark.remove(m); });
      measured = [];
      chosen = null;
      again();
    }

    // ---- measuring --------------------------------------------------------------------------------------------------------------------------------------
    function measure(hit, px, py) {
      if (!hit) return;
      if (measured.length === 2) unmark();
      const at = snapped(hit, px, py);
      measured.push(at);
      const dot = new T.Mesh(new T.SphereGeometry(Math.max(0.03, camera.position.distanceTo(at) / 160), 14, 10), new T.MeshBasicMaterial({ color: 0xff2d55, depthTest: false }));
      dot.position.copy(at);
      dot.renderOrder = 9;
      dot.userData.own = true;
      mark.add(dot);
      if (measured.length === 2) {
        const [a, b] = measured;
        const line = new T.Line(new T.BufferGeometry().setFromPoints([a, b]), new T.LineBasicMaterial({ color: 0xff2d55, depthTest: false }));
        line.renderOrder = 9;
        line.userData.own = true;
        mark.add(line);
        onMeasure({ long: a.distanceTo(b), flat: Math.hypot(a.x - b.x, a.z - b.z), up: Math.abs(a.y - b.y) });
      } else onMeasure(null);
      again();
    }
    /** To the corner beside the finger, if there is one. */
    function snapped(hit, px, py) {
      const places = hit.object.geometry.attributes.position;
      const box = canvas.getBoundingClientRect();
      let best = { d: 14, at: hit.point.clone() };
      for (const k of [hit.face.a, hit.face.b, hit.face.c]) {
        const corner = new T.Vector3().fromBufferAttribute(places, k).applyMatrix4(hit.object.matrixWorld);
        if (cut < 1 && corner.y > cutter.constant) continue;
        const seen = corner.clone().project(camera);
        const d = Math.hypot(((seen.x + 1) / 2) * box.width + box.left - px, ((1 - seen.y) / 2) * box.height + box.top - py);
        if (d < best.d) best = { d, at: corner };
      }
      return best.at;
    }

    // ---- walking ----------------------------------------------------------------------------------------------------------------------------------------
    /** Which triangles stand or lie in each square metre, so that a step only looks at those around it. */
    function squares() {
      if (grid) return grid;
      const box = shown.box;
      const list = shown.meshes.filter((m) => m.mesh.visible && m.solid && m.clear !== "doors" && !PASS.test(m.name || ""));
      const count = list.reduce((n, { mesh: { geometry: g } }) => n + (g.index ? g.index.count : g.attributes.position.count) / 3, 0);
      if (count > MOST_FOR_WALLS) { grid = { none: true }; return grid; }
      const tri = new Float32Array(count * 9);
      let at = 0;
      const v = new T.Vector3();
      for (const { mesh } of list) {
        const { index, attributes: { position } } = mesh.geometry;
        const n = index ? index.count : position.count;
        for (let i = 0; i < n; i += 1) { v.fromBufferAttribute(position, index ? index.getX(i) : i).applyMatrix4(mesh.matrixWorld); tri[at] = v.x; tri[at + 1] = v.y; tri[at + 2] = v.z; at += 3; }
      }
      const cell = Math.max(1, Math.sqrt(((box.max.x - box.min.x) * (box.max.z - box.min.z)) / 40000));
      const nx = Math.ceil((box.max.x - box.min.x) / cell) + 1;
      const nz = Math.ceil((box.max.z - box.min.z) / cell) + 1;
      const range = (i) => [0, 2].map((k) => { const low = k ? box.min.z : box.min.x; const a = Math.min(tri[i + k], tri[i + k + 3], tri[i + k + 6]); const b = Math.max(tri[i + k], tri[i + k + 3], tri[i + k + 6]); return [Math.floor((a - low) / cell), Math.floor((b - low) / cell)]; });
      const starts = new Uint32Array(nx * nz + 1);
      const each = (i, does) => { const [[x0, x1], [z0, z1]] = range(i); for (let z = Math.max(0, z0); z <= Math.min(nz - 1, z1); z += 1) for (let x = Math.max(0, x0); x <= Math.min(nx - 1, x1); x += 1) does(z * nx + x); };
      for (let i = 0; i < tri.length; i += 9) each(i, (c) => { starts[c + 1] += 1; });
      for (let c = 0; c < nx * nz; c += 1) starts[c + 1] += starts[c];
      const items = new Uint32Array(starts[nx * nz]);
      const next = starts.slice();
      for (let i = 0; i < tri.length; i += 9) each(i, (c) => { items[next[c]] = i; next[c] += 1; });
      grid = { tri, cell, nx, nz, starts, items, x: box.min.x, z: box.min.z };
      return grid;
    }
    /** The nearest hit of a ray from (x, y, z) along (dx, dy, dz), at most `long` away. */
    function hitOf(x, y, z, dx, dy, dz, long) {
      const g = squares();
      if (g.none) return Infinity;
      let best = Infinity;
      const [ex, ez] = [x + dx * long, z + dz * long];
      const c = (v, low) => Math.floor((v - low) / g.cell);
      for (let cz = Math.max(0, c(Math.min(z, ez), g.z)); cz <= Math.min(g.nz - 1, c(Math.max(z, ez), g.z)); cz += 1) {
        for (let cx = Math.max(0, c(Math.min(x, ex), g.x)); cx <= Math.min(g.nx - 1, c(Math.max(x, ex), g.x)); cx += 1) {
          for (let k = g.starts[cz * g.nx + cx]; k < g.starts[cz * g.nx + cx + 1]; k += 1) {
            const i = g.items[k];
            const t = g.tri;
            const [ax, ay, az] = [t[i + 3] - t[i], t[i + 4] - t[i + 1], t[i + 5] - t[i + 2]];
            const [bx, by, bz] = [t[i + 6] - t[i], t[i + 7] - t[i + 1], t[i + 8] - t[i + 2]];
            const [px, py, pz] = [dy * bz - dz * by, dz * bx - dx * bz, dx * by - dy * bx];
            const det = ax * px + ay * py + az * pz;
            if (Math.abs(det) < 1e-9) continue;
            const [sx, sy, sz] = [x - t[i], y - t[i + 1], z - t[i + 2]];
            const u = (sx * px + sy * py + sz * pz) / det;
            if (u < -1e-5 || u > 1.00001) continue;
            const [qx, qy, qz] = [sy * az - sz * ay, sz * ax - sx * az, sx * ay - sy * ax];
            const w = (dx * qx + dy * qy + dz * qz) / det;
            if (w < -1e-5 || u + w > 1.00001) continue;
            const d = (bx * qx + by * qy + bz * qz) / det;
            if (d > 0 && d < best && d <= long) best = d;
          }
        }
      }
      return best;
    }
    const ground = (x, y, z, deep = 4) => { const d = hitOf(x, y + STEP_UP, z, 0, -1, 0, deep + STEP_UP); return Number.isFinite(d) ? y + STEP_UP - d : null; };
    const isFree = (x, y, z, dx, dz, long) => ![STEP_UP + 0.05, 1.1, EYE].some((h) => hitOf(x, y + h, z, dx, 0, dz, long) < long);
    const steps = () => [(held.has("ahead") ? 1 : 0) - (held.has("behind") ? 1 : 0), (held.has("stepRight") ? 1 : 0) - (held.has("stepLeft") ? 1 : 0)];
    function move(dt) {
      if (mode !== "walk") {
        const by = dt * 1.6;
        if (held.has("left")) eye.yaw += by; if (held.has("right")) eye.yaw -= by;
        if (held.has("forward")) eye.pitch = Math.min(1.55, eye.pitch + by); if (held.has("back")) eye.pitch = Math.max(-1.2, eye.pitch - by);
        const [f, s] = steps();
        eye.at.x += (-Math.sin(eye.yaw) * f + Math.cos(eye.yaw) * s) * eye.far * dt * 0.5;
        eye.at.z += (-Math.cos(eye.yaw) * f - Math.sin(eye.yaw) * s) * eye.far * dt * 0.5;
        return;
      }
      if (held.has("left")) feet.yaw -= dt * 1.7;
      if (held.has("right")) feet.yaw += dt * 1.7;
      if (held.has("up")) feet.pitch = Math.min(1.3, feet.pitch + dt);
      if (held.has("down")) feet.pitch = Math.max(-1.3, feet.pitch - dt);
      let [f, s] = steps();
      f += (held.has("forward") ? 1 : 0) - (held.has("back") ? 1 : 0);
      if (!f && !s) return;
      const pace = dt * (held.has("fast") ? 5 : 2.3) / Math.hypot(f, s);
      walk((Math.sin(feet.yaw) * f + Math.cos(feet.yaw) * s) * pace, (-Math.cos(feet.yaw) * f + Math.sin(feet.yaw) * s) * pace);
    }
    function walk(dx, dz) {
      for (const [x, z] of [[dx, dz], [dx, 0], [0, dz]]) { // along the wall if not through it
        const long = Math.hypot(x, z);
        if (long < 1e-6 || !isFree(feet.x, feet.y, feet.z, x / long, z / long, long + 0.25)) continue;
        feet.x += x;
        feet.z += z;
        const y = ground(feet.x, feet.y, feet.z);
        if (y !== null) feet.y += Math.max(-0.35, Math.min(0.35, y - feet.y));
        return;
      }
    }
    /** To a place on a floor. */
    function stand(x, y, z, yaw = feet.yaw) {
      Object.assign(feet, { x, y, z, yaw, pitch: 0 });
      const on = ground(x, y, z);
      if (on !== null) feet.y = on;
      again();
    }
    function begin() {
      const box = boxNow();
      const middle = box.getCenter(new T.Vector3());
      const floor = shown.floors?.find((f) => f.level === (level ?? 0)) || shown.floors?.[0];
      const y = shown.drawing || floor ? (floor?.at ?? 0) : box.min.y;
      let best = null;
      const wide = box.getSize(new T.Vector3());
      for (let i = 0; i < 49; i += 1) { // the place with the most air around it near the middle
        const [x, z] = [middle.x + ((i % 7) - 3) * wide.x * 0.11, middle.z + (Math.floor(i / 7) - 3) * wide.z * 0.11];
        const on = ground(x, y + 0.3, z, 1.5);
        if (on === null || on > y + 1.2) continue;
        let [room, yaw, long] = [0, 0, 0];
        for (let k = 0; k < 8; k += 1) { const a = (k * Math.PI) / 4; const d = Math.min(8, hitOf(x, on + 1.3, z, Math.sin(a), 0, -Math.cos(a), 8)); room += Math.min(d, 2); if (d > long) { long = d; yaw = a; } }
        if (!best || room > best.room + 0.01) best = { x, y: on, z, room, yaw };
      }
      if (best) stand(best.x, best.y, best.z, best.yaw);
      else stand(middle.x, y, box.max.z + 3, 0);
    }
    function setMode(next) {
      if (next === mode || !shown) return;
      if (mode === "measure" || next === "measure") unmark();
      if (next === "walk") begin();
      mode = next;
      held.clear();
      canvas.style.cursor = next === "measure" ? "crosshair" : "";
      onMode(mode);
      again();
    }

    // ---- hands -------------------------------------------------------------------------------------------------------------------------------------------
    const fingers = new Map();
    let moved = 0;
    let spread = 0;
    let started = 0;
    const KEYS = { ArrowUp: "forward", ArrowDown: "back", ArrowLeft: "left", ArrowRight: "right", w: "ahead", s: "behind", a: "stepLeft", d: "stepRight", q: "left", e: "right", PageUp: "up", PageDown: "down", Shift: "fast" };
    const pan = (dx, dy) => {
      const by = (eye.far * 2 * Math.tan((45 * Math.PI) / 360)) / (canvas.clientHeight || 1);
      const side = new T.Vector3().setFromMatrixColumn(camera.matrixWorld, 0);
      const up = new T.Vector3().setFromMatrixColumn(camera.matrixWorld, 1);
      eye.at.addScaledVector(side, -dx * by).addScaledVector(up, dy * by);
    };
    const zoom = (by) => { if (mode === "walk") walk(Math.sin(feet.yaw) * (by < 1 ? 0.5 : -0.5), -Math.cos(feet.yaw) * (by < 1 ? 0.5 : -0.5)); else eye.far = Math.max(0.3, Math.min((shown?.size || 20) * 5, eye.far * by)); again(); };
    const on = {
      pointerdown(e) {
        canvas.focus({ preventScroll: true });
        fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        try { canvas.setPointerCapture(e.pointerId); } catch { /* it has ended already */ }
        if (fingers.size === 1) { moved = 0; started = performance.now(); } else { moved = 99; spread = 0; }
      },
      pointermove(e) {
        const was = fingers.get(e.pointerId);
        if (!was) return;
        const [dx, dy] = [e.clientX - was.x, e.clientY - was.y];
        fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        moved += Math.abs(dx) + Math.abs(dy);
        if (moved < 6) return;
        if (fingers.size === 2) {
          const [a, b] = [...fingers.values()];
          const now = Math.hypot(a.x - b.x, a.y - b.y);
          if (spread && mode !== "walk") eye.far = Math.max(0.3, Math.min((shown?.size || 20) * 5, (eye.far * spread) / now));
          spread = now;
          if (mode !== "walk") pan(dx / 2, dy / 2);
        } else if (mode === "walk") { feet.yaw -= dx * 0.005; feet.pitch = Math.max(-1.3, Math.min(1.3, feet.pitch + dy * 0.005)); } else if (e.buttons & 2 || e.shiftKey) pan(dx, dy);
        else { eye.yaw -= dx * 0.008; eye.pitch = Math.max(-1.2, Math.min(1.55, eye.pitch + dy * 0.006)); }
        again();
      },
      pointerup(e) {
        const was = fingers.delete(e.pointerId);
        spread = 0;
        if (was && moved < 6 && !fingers.size && performance.now() - started < 700 && e.button === 0) press(e.clientX, e.clientY);
      },
      pointercancel(e) { fingers.delete(e.pointerId); moved = 99; spread = 0; },
      dblclick(e) { // walking: go there. Otherwise: look at it
        if (!shown || mode === "measure") return;
        const hit = under(e.clientX, e.clientY);
        if (!hit || hit.picture) return;
        if (mode === "walk") { const lies = hit.face && Math.abs(hit.face.normal.y) > 0.7; const d = lies ? 0 : 0.6; const f = Math.hypot(hit.point.x - feet.x, hit.point.z - feet.z) || 1; stand(hit.point.x - ((hit.point.x - feet.x) / f) * d, lies ? hit.point.y : feet.y, hit.point.z - ((hit.point.z - feet.z) / f) * d); } else { eye.at.copy(hit.point); eye.far = Math.max(1, eye.far * 0.6); again(); }
      },
      contextmenu(e) { e.preventDefault(); },
      wheel(e) {
        if (!e.ctrlKey && document.activeElement !== canvas) return; // the wheel scrolls the page until the building is chosen
        e.preventDefault();
        zoom(Math.exp(Math.max(-0.3, Math.min(0.3, e.deltaY * 0.0015))));
      },
      keydown(e) {
        if (e.key === "+" || e.key === "=") { zoom(0.85); return; }
        if (e.key === "-") { zoom(1.18); return; }
        if (e.key === "Enter") { const box = canvas.getBoundingClientRect(); press(box.left + box.width / 2, box.top + box.height / 2); return; } // what the cross in the middle is on
        const does = KEYS[e.key] || KEYS[e.key.toLowerCase()];
        if (!does || e.metaKey || e.ctrlKey || e.altKey) return;
        e.preventDefault();
        if (!held.size) last = performance.now();
        held.add(does);
        again();
      },
      keyup(e) { const does = KEYS[e.key] || KEYS[e.key.toLowerCase()]; if (does) held.delete(does); },
      blur() { held.clear(); },
      webglcontextlost(e) { e.preventDefault(); },
      webglcontextrestored() { again(); },
    };
    for (const [name, does] of Object.entries(on)) canvas.addEventListener(name, does, name === "wheel" ? { passive: false } : undefined);
    const watch = new ResizeObserver(again);
    watch.observe(canvas);

    return {
      showDrawing, showModel, setPictures, press, home, setMode, unmark,
      get mode() { return mode; },
      get feet() { return { ...feet }; },
      looksAt: () => ({ x: eye.at.x, y: eye.at.y, z: eye.at.z }),
      get shown() { return shown; },
      groups() { // with how much of each there is on the floor one looks at
        if (!shown) return [];
        const much = new Map([...shown.groups].map(([key, g]) => [key, { ...g, on: !off.has(key), things: 0, length: 0 }]));
        for (const one of shown.meshes) {
          if (!onFloor(one)) continue;
          much.get(one.key).things += one.part ? one.part.owners.length : 1;
          much.get(one.key).length += one.part?.length || 0;
        }
        return [...much.values()];
      },
      floors: () => shown?.floors || [],
      setOn(key, on_) { if (on_) off.delete(key); else off.add(key); applyAll(); },
      only(keys) { off = new Set([...shown.groups.keys()].filter((k) => !keys.includes(k))); applyAll(); },
      setLevel(n) { level = n; applyAll(); if (mode === "walk") begin(); else home(); },
      setThrough(on_) { through = on_; applyAll(); },
      setCut(share) { cut = Math.max(0.01, Math.min(1, share)); applyAll(); return cutter.constant; },
      hold(what, on_) { if (on_) { if (!held.size) last = performance.now(); held.add(what); again(); } else held.delete(what); },
      reset() { off = new Set(); level = null; through = false; cut = 1; mode = "turn"; held.clear(); canvas.style.cursor = ""; },
      /** Where a place in the building is on the screen, for tests. */
      onScreen(x, y, z) { size(); aim(); camera.updateMatrixWorld(); const v = new T.Vector3(x, y, z).project(camera); const b = canvas.getBoundingClientRect(); return { x: b.left + ((v.x + 1) / 2) * b.width, y: b.top + ((1 - v.y) / 2) * b.height }; },
      picture() { size(); aim(); renderer.render(world, camera); return new Promise((resolve) => { canvas.toBlob(resolve, "image/png"); }); },
      numbers: () => ({ triangles: renderer.info.render.triangles, calls: renderer.info.render.calls, textures: renderer.info.memory.textures }),
      stop() {
        gone = true;
        cancelAnimationFrame(waiting);
        watch.disconnect();
        for (const [name, does] of Object.entries(on)) canvas.removeEventListener(name, does);
        clear();
        renderer.dispose();
      },
    };
  }
  return { make };
})();
