/*
 * Pictures of an architect to stand in and to walk through: a 360 degree picture all around, a usual one with every point it has. Points in them lead to
 * the next picture. The picture itself is never made smaller: of a large one around, only the pieces at which somebody looks are on the graphics card,
 * each of them as sharp as in the file.
 */
const architectPictures = (() => {
  const PIECE = 1024; // points of the picture in one piece of the sphere
  const MOST = matchMedia("(pointer: coarse)").matches ? 16 : 36; // pieces at once
  const WIDE = 82; // degrees from top to bottom at the start

  function make(box, { onPoint = () => {}, onPlace = () => {}, onStop = () => {} } = {}) {
    const T = () => window.THREE_MODELS;
    const canvas = box.querySelector("canvas");
    const flat = box.querySelector("img");
    const over = box.querySelector(".spots");
    const cross = box.appendChild(Object.assign(document.createElement("span"), { className: "arch-cross" })); // where Enter puts a point
    const goal = { x: 0, y: 0 };
    let now = null; // {about, img, points, dots}
    let round = null; // what belongs to the picture around
    const look = { yaw: 0, pitch: 0, wide: WIDE };
    const place = { x: 0, y: 0, by: 1, least: 1 };
    let waiting = 0;
    let choosing = false;
    let asked = 0;

    const again = () => { waiting ||= requestAnimationFrame(frame); };
    function frame() {
      waiting = 0;
      if (!now) return;
      if (now.about.around) drawRound(); else drawFlat();
    }

    // ---- all around -----------------------------------------------------------------------------------------------------------------------------------
    /** Where a place of the picture (0 to 1, from the left and from the top) is when somebody stands in it. */
    const towards = (u, v) => { const a = (u - 0.5) * 2 * Math.PI; const b = (0.5 - v) * Math.PI; return [Math.sin(a) * Math.cos(b), Math.sin(b), -Math.cos(a) * Math.cos(b)]; };
    function patch(u0, v0, u1, v1, far) {
      const [nx, ny] = [Math.max(2, Math.ceil((u1 - u0) * 96)), Math.max(2, Math.ceil((v1 - v0) * 48))];
      const [points, uv, faces] = [[], [], []];
      for (let j = 0; j <= ny; j += 1) for (let i = 0; i <= nx; i += 1) {
        points.push(...towards(u0 + ((u1 - u0) * i) / nx, v0 + ((v1 - v0) * j) / ny).map((n) => n * far));
        uv.push(i / nx, 1 - j / ny);
        if (i < nx && j < ny) { const a = j * (nx + 1) + i; faces.push(a, a + nx + 1, a + 1, a + 1, a + nx + 1, a + nx + 2); }
      }
      const shape = new (T().BufferGeometry)();
      shape.setAttribute("position", new (T().Float32BufferAttribute)(points, 3));
      shape.setAttribute("uv", new (T().Float32BufferAttribute)(uv, 2));
      shape.setIndex(faces);
      return shape;
    }
    function part(img, sx, sy, sw, sh, w, h) {
      const paper = document.createElement("canvas");
      paper.width = w;
      paper.height = h;
      paper.getContext("2d").drawImage(img, sx, sy, sw, sh, 0, 0, w, h);
      const picture = new (T().CanvasTexture)(paper);
      picture.colorSpace = T().SRGBColorSpace;
      picture.anisotropy = round.most;
      picture.onUpdate = () => { paper.width = paper.height = 0; picture.onUpdate = null; }; // it is on the graphics card now
      return picture;
    }
    function startRound(img) {
      const t = T();
      if (!round) {
        const renderer = new t.WebGLRenderer({ canvas, antialias: true });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2.5));
        round = { renderer, world: new t.Scene(), camera: new t.PerspectiveCamera(WIDE, 1, 0.1, 300), most: renderer.capabilities.getMaxAnisotropy(), pieces: [] };
      }
      const [w, h] = [img.naturalWidth, img.naturalHeight];
      const small = Math.min(1, 4096 / w, round.renderer.capabilities.maxTextureSize / w);
      const all = new t.Mesh(patch(0, 0, 1, 1, 100), new t.MeshBasicMaterial({ map: part(img, 0, 0, w, h, Math.round(w * small), Math.round(h * small)), side: t.DoubleSide }));
      round.world.add(all);
      round.all = all;
      round.sharp = (w * small) / 360; // points for a degree
      round.pieces = [];
      if (small < 1) for (let y = 0; y < h; y += PIECE) for (let x = 0; x < w; x += PIECE) {
        const [sw, sh] = [Math.min(PIECE, w - x), Math.min(PIECE, h - y)];
        const middle = towards((x + sw / 2) / w, (y + sh / 2) / h);
        const corners = [[x, y], [x + sw, y], [x, y + sh], [x + sw, y + sh]].map(([a, b]) => towards(a / w, b / h));
        round.pieces.push({ x, y, sw, sh, middle, reach: Math.max(...corners.map((c) => Math.acos(Math.min(1, c[0] * middle[0] + c[1] * middle[1] + c[2] * middle[2])))), mesh: null, seen: 0 });
      }
      look.yaw = 0;
      look.pitch = 0;
      look.wide = canvas.clientWidth < canvas.clientHeight ? 92 : WIDE;
    }
    function endRound() {
      if (!round) return;
      for (const mesh of [round.all, ...round.pieces.map((p) => p.mesh)]) if (mesh) drop(mesh);
      round.pieces = [];
      round.all = null;
    }
    function drop(mesh) { round.world.remove(mesh); mesh.geometry.dispose(); mesh.material.map.dispose(); mesh.material.dispose(); }
    function aimRound() {
      const [w, h] = [canvas.clientWidth, canvas.clientHeight];
      const ratio = round.renderer.getPixelRatio();
      if (canvas.width !== Math.floor(w * ratio) || canvas.height !== Math.floor(h * ratio)) round.renderer.setSize(w, h, false);
      round.camera.aspect = w / h;
      round.camera.fov = look.wide;
      round.camera.lookAt(Math.sin(look.yaw) * Math.cos(look.pitch), Math.sin(look.pitch), -Math.cos(look.yaw) * Math.cos(look.pitch));
      round.camera.updateProjectionMatrix();
      round.camera.updateMatrixWorld();
      return { w, h, ratio };
    }
    function drawRound() {
      if (!canvas.clientWidth || !round?.all) return;
      const { w, h, ratio } = aimRound();
      const ahead = [Math.sin(look.yaw) * Math.cos(look.pitch), Math.sin(look.pitch), -Math.cos(look.yaw) * Math.cos(look.pitch)];
      const reach = Math.atan(Math.tan((look.wide * Math.PI) / 360) * Math.hypot(1, w / h));
      if ((h * ratio) / look.wide > round.sharp * 0.75) {
        const wanted = round.pieces.map((p) => ({ p, far: Math.acos(Math.max(-1, Math.min(1, p.middle[0] * ahead[0] + p.middle[1] * ahead[1] + p.middle[2] * ahead[2]))) })).filter(({ p, far }) => far < reach + p.reach).sort((a, b) => a.far - b.far).slice(0, MOST);
        let made = 0;
        for (const { p } of wanted) {
          p.seen = performance.now();
          if (p.mesh) continue;
          if (made >= 2) { again(); break; } // two at a time, so that turning stays smooth
          made += 1;
          const { naturalWidth: iw, naturalHeight: ih } = now.img;
          p.mesh = new (T().Mesh)(patch(p.x / iw, p.y / ih, (p.x + p.sw) / iw, (p.y + p.sh) / ih, 99), new (T().MeshBasicMaterial)({ map: part(now.img, p.x, p.y, p.sw, p.sh, p.sw, p.sh), side: T().DoubleSide }));
          round.world.add(p.mesh);
        }
        const there = round.pieces.filter((p) => p.mesh).sort((a, b) => b.seen - a.seen);
        for (const p of there.slice(MOST)) { drop(p.mesh); p.mesh = null; }
      }
      round.renderer.render(round.world, round.camera);
      for (const dot of now.dots) {
        const v = new (T().Vector3)(...towards(dot.point.x, dot.point.y));
        const before = v.dot(new (T().Vector3)(...ahead)) > 0.05;
        v.multiplyScalar(50).project(round.camera);
        put(dot, before && Math.abs(v.x) < 1.1 && Math.abs(v.y) < 1.1, ((v.x + 1) / 2) * w, ((1 - v.y) / 2) * h);
      }
    }

    // ---- a usual picture --------------------------------------------------------------------------------------------------------------------------------
    function fit() {
      const [w, h] = [box.clientWidth, box.clientHeight];
      place.least = Math.min(w / now.img.naturalWidth, h / now.img.naturalHeight);
      place.by = place.least;
      place.x = (w - now.img.naturalWidth * place.by) / 2;
      place.y = (h - now.img.naturalHeight * place.by) / 2;
    }
    function keepInside() {
      const [w, h] = [box.clientWidth, box.clientHeight];
      const [pw, ph] = [now.img.naturalWidth * place.by, now.img.naturalHeight * place.by];
      place.x = pw <= w ? (w - pw) / 2 : Math.max(w - pw, Math.min(0, place.x));
      place.y = ph <= h ? (h - ph) / 2 : Math.max(h - ph, Math.min(0, place.y));
    }
    function drawFlat() {
      if (!box.clientWidth) return;
      if (now.seenIn !== `${box.clientWidth}x${box.clientHeight}`) { now.seenIn = `${box.clientWidth}x${box.clientHeight}`; fit(); }
      keepInside();
      flat.style.width = `${now.img.naturalWidth}px`;
      flat.style.height = `${now.img.naturalHeight}px`;
      flat.style.transform = `translate(${place.x}px, ${place.y}px) scale(${place.by})`;
      flat.style.imageRendering = place.by * (window.devicePixelRatio || 1) > 3 ? "pixelated" : "auto"; // so close that single points are seen
      for (const dot of now.dots) {
        const [x, y] = [place.x + dot.point.x * now.img.naturalWidth * place.by, place.y + dot.point.y * now.img.naturalHeight * place.by];
        put(dot, x > -20 && y > -20 && x < box.clientWidth + 20 && y < box.clientHeight + 20, x, y);
      }
    }
    function put(dot, seen, x, y) {
      dot.button.classList.toggle("hidden", !seen);
      if (seen) dot.button.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
    }

    // ---- hands ------------------------------------------------------------------------------------------------------------------------------------------
    const fingers = new Map();
    let moved = 0;
    let spread = 0;
    function zoom(by, x = box.clientWidth / 2, y = box.clientHeight / 2) {
      if (!now) return;
      if (now.about.around) look.wide = Math.max(8, Math.min(105, look.wide / by));
      else {
        const next = Math.max(place.least, Math.min(8, place.by * by));
        place.x = x - ((x - place.x) * next) / place.by;
        place.y = y - ((y - place.y) * next) / place.by;
        place.by = next;
      }
      again();
    }
    function turn(dx, dy) {
      if (now.about.around) {
        const by = ((look.wide * Math.PI) / 180) / (box.clientHeight || 1);
        look.yaw -= dx * by;
        look.pitch = Math.max(-1.55, Math.min(1.55, look.pitch + dy * by));
      } else { place.x += dx; place.y += dy; }
      again();
    }
    /** The place of the picture under a finger, 0 to 1. */
    function under(px, py) {
      const at = box.getBoundingClientRect();
      const [x, y] = [px - at.left, py - at.top];
      if (!now.about.around) return { x: (x - place.x) / (now.img.naturalWidth * place.by), y: (y - place.y) / (now.img.naturalHeight * place.by) };
      aimRound();
      const v = new (T().Vector3)((x / box.clientWidth) * 2 - 1, 1 - (y / box.clientHeight) * 2, 0.5).unproject(round.camera).normalize();
      return { x: (((Math.atan2(v.x, -v.z) / (2 * Math.PI) + 0.5) % 1) + 1) % 1, y: 0.5 - Math.asin(Math.max(-1, Math.min(1, v.y))) / Math.PI };
    }
    /** The cross goes where the arrow keys say. At the edge the picture comes to meet it, and it never leaves the picture. */
    function aim(dx, dy) {
      const [w, h, edge] = [box.clientWidth, box.clientHeight, 36];
      const wanted = { x: goal.x + dx, y: goal.y + dy };
      const over = { x: wanted.x - Math.max(edge, Math.min(w - edge, wanted.x)), y: wanted.y - Math.max(edge, Math.min(h - edge, wanted.y)) };
      let [left, top, right, bottom] = [edge, edge, w - edge, h - edge];
      if (!now.about.around) {
        const was = { ...place };
        place.x -= over.x;
        place.y -= over.y;
        keepInside();
        wanted.x += place.x - was.x;
        wanted.y += place.y - was.y;
        [left, top] = [Math.max(0, place.x), Math.max(0, place.y)];
        [right, bottom] = [Math.min(w, place.x + now.img.naturalWidth * place.by), Math.min(h, place.y + now.img.naturalHeight * place.by)];
        again();
      } else if (over.x || over.y) turn(-over.x, -over.y);
      goal.x = Math.max(left, Math.min(right, wanted.x));
      goal.y = Math.max(top, Math.min(bottom, wanted.y));
      cross.style.transform = `translate(${goal.x}px, ${goal.y}px)`;
    }
    const on = {
      pointerdown(e) {
        if (!now || e.target.closest("button")) return;
        box.focus({ preventScroll: true });
        fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        try { box.setPointerCapture(e.pointerId); } catch { /* it has ended already */ }
        if (fingers.size === 1) moved = 0; else { moved = 99; spread = 0; }
      },
      pointermove(e) {
        const was = fingers.get(e.pointerId);
        if (!was) return;
        const [dx, dy] = [e.clientX - was.x, e.clientY - was.y];
        fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        moved += Math.abs(dx) + Math.abs(dy);
        if (moved < 5) return;
        if (fingers.size === 2) {
          const [a, b] = [...fingers.values()];
          const far = Math.hypot(a.x - b.x, a.y - b.y);
          const at = box.getBoundingClientRect();
          if (spread) zoom(far / spread, (a.x + b.x) / 2 - at.left, (a.y + b.y) / 2 - at.top);
          spread = far;
          turn(dx / 2, dy / 2);
        } else turn(dx, dy);
      },
      pointerup(e) {
        fingers.delete(e.pointerId);
        spread = 0;
      },
      click(e) { // and not when the finger goes up: a phone sends this one afterwards, and it would close the window that has just opened
        if (!choosing || moved >= 5 || e.target.closest("button")) return;
        const at = under(e.clientX, e.clientY);
        if (at.x >= 0 && at.x <= 1 && at.y >= 0 && at.y <= 1) { choose(false); onPlace(at.x, at.y); }
      },
      pointercancel(e) { fingers.delete(e.pointerId); spread = 0; },
      dblclick(e) { if (!now || e.target.closest("button")) return; const at = box.getBoundingClientRect(); if (!now.about.around && place.by > place.least * 1.5) { fit(); again(); } else zoom(2.2, e.clientX - at.left, e.clientY - at.top); },
      wheel(e) {
        if (!now || (!e.ctrlKey && !box.contains(document.activeElement))) return;
        e.preventDefault();
        const at = box.getBoundingClientRect();
        zoom(Math.exp(Math.max(-0.3, Math.min(0.3, -e.deltaY * 0.0018))), e.clientX - at.left, e.clientY - at.top);
      },
      keydown(e) {
        const go = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] }[e.key];
        if (!now || e.target.closest("button")) return;
        if (choosing && e.key === "Escape") { e.stopPropagation(); choose(false); onStop(); return; } // and the large picture stays large
        if (choosing && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          const box_ = box.getBoundingClientRect();
          const at = under(box_.left + goal.x, box_.top + goal.y);
          choose(false);
          onPlace(Math.max(0, Math.min(1, at.x)), Math.max(0, Math.min(1, at.y)));
          return;
        }
        if (go) {
          e.preventDefault();
          if (choosing) { box.classList.add("is-aiming"); aim(...go.map((n) => -Math.sign(n) * (e.shiftKey ? 2 : 16))); } else turn(...go);
        } else if (e.key === "+" || e.key === "=") zoom(1.2); else if (e.key === "-") zoom(0.83);
      },
    };
    for (const [name, does] of Object.entries(on)) box.addEventListener(name, does, name === "wheel" ? { passive: false } : undefined);
    const watch = new ResizeObserver(again);
    watch.observe(box);

    /** Waits for the place of a point. Who has asked for it with the keyboard sees a cross for it. */
    function choose(yes) {
      const keys = yes && Boolean(document.activeElement?.matches(":focus-visible"));
      choosing = yes;
      box.classList.toggle("is-choosing", yes);
      box.classList.toggle("is-aiming", keys);
      if (!yes || !now) return;
      [goal.x, goal.y] = [box.clientWidth / 2, box.clientHeight / 2];
      aim(0, 0);
      box.focus({ preventScroll: true });
      if (keys) box.scrollIntoView({ block: "nearest" });
    }
    function setPoints(points, nameOf) {
      over.replaceChildren();
      now.dots = points.map((point) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `spot${point.to ? "" : " is-note"}`;
        const said = point.text || (point.to ? `To ${nameOf(point.to)}` : "");
        button.innerHTML = `<span aria-hidden="true">${point.to ? "➜" : "i"}</span>`;
        button.append(Object.assign(document.createElement("span"), { className: "spot-name", textContent: said }));
        button.setAttribute("aria-label", said);
        button.addEventListener("click", () => onPoint(point));
        over.append(button);
        return { point, button };
      });
      again();
    }
    /** `address` of the picture itself; `about` says whether it goes all around. */
    async function show(address, about, points, nameOf) {
      const mine = (asked += 1);
      const img = about.around ? new Image() : flat;
      img.src = address;
      await img.decode();
      if (mine !== asked) return false;
      endRound();
      choose(false);
      now = { about, img, dots: [] };
      canvas.classList.toggle("hidden", !about.around);
      flat.classList.toggle("hidden", about.around);
      if (about.around) startRound(img);
      setPoints(points, nameOf);
      return true;
    }
    return {
      show, setPoints, choose, zoom: (by) => zoom(by), turn: (dx, dy) => now && turn(dx, dy), get choosing() { return choosing; },
      lookAt(x, y, wide) { look.yaw = (x - 0.5) * 2 * Math.PI; look.pitch = (0.5 - y) * Math.PI; if (wide) look.wide = wide; again(); },
      numbers: () => (now ? { w: now.img.naturalWidth, h: now.img.naturalHeight, pieces: round?.pieces.filter((p) => p.mesh).length || 0, of: round?.pieces.length || 0, wide: look.wide, by: place.by } : null),
      hide() { asked += 1; endRound(); now = null; over.replaceChildren(); flat.removeAttribute("src"); choose(false); },
      stop() { this.hide(); cross.remove(); watch.disconnect(); cancelAnimationFrame(waiting); for (const [name, does] of Object.entries(on)) box.removeEventListener(name, does); round?.renderer.dispose(); round = null; },
    };
  }
  return { make };
})();
