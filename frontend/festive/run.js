"use strict";
(() => {
  /** How much a device draws. The last level is a still picture. A device that turns out to be slow goes down one by one and is remembered. */
  const LEVELS = [{ dots: 1, less: 1, light: 2 }, { dots: 0.7, less: 0.7, light: 2.5 }, { dots: 0.5, less: 0.45, light: 3 }]; R.LEVELS = LEVELS; R.level = 0;
  const BLOOM = 12;
  /** what: scene, colours, night or year, after (it was touched before), now (what has happened to it), page (not a strip). `kept`: what was drawn once, for the same shape. */
  R.prepare = (canvas, what, width, height, dots, less = LEVELS[0], kept = {}) => {
    const s = R.S[what.scene], colours = what.colours?.length ? what.colours : s.colours; dots *= less.dots;
    canvas.width = Math.max(1, Math.round(width * dots)); canvas.height = Math.max(1, Math.round(height * dots));
    const c = canvas.getContext("2d"), scale = canvas.height / 100, W = canvas.width / scale; c.imageSmoothingQuality = "high";
    const know = (b) => { b.what = what; b.now = what.now ||= {}; b.act = (t) => (b.now.gone === undefined ? (what.after ? 99 : -1) : Math.max(0, t - b.now.gone)); b.says = (r) => r.test(what.words || ""); return b; };
    const b = know(R.brush(c, W, scale, colours, kept.own ||= new Map())); let [lit, held, light] = [false, false, null]; Object.defineProperty(b, "L", { get() { lit = true; return light; }, set(v) { light = v; } });
    const L = R.canvas(canvas.width / less.light, canvas.height / less.light), l = L.getContext("2d"), M = R.canvas(canvas.width / BLOOM, canvas.height / BLOOM), m = M.getContext("2d"); m.imageSmoothingQuality = "high";
    const pokes = []; const layers = [...s.layers, ["live", (b, t) => { for (let i = pokes.length - 1; i >= 0; i -= 1) { const k = pokes[i]; if (t - k.t > 4 || t < k.t) pokes.splice(i, 1); else (s.poke || R.K.poke)?.(b, t - k.t, k.x, k.y, k.n); } }]].map(([kind, draw, drift = 0, show, hold], n) => { if (kind !== "still") return { live: draw, show, hold }; kept.stills ||= []; const p = kept.stills[n] ||= (() => { const p = R.canvas(canvas.width + drift * 2 * scale, canvas.height), q = p.getContext("2d"); q.scale(scale, scale); q.translate(drift, 0); draw(know(R.brush(q, W, scale, colours))); return p; })(); return { p, drift, show }; });
    return { W, touch(x, y, t) { if (b.now.gone !== undefined || what.after || !s.opening?.page) return false; b.now.gone = t; what.touched?.(); return true; }, poke(x, y, t, n) { if (this.touch(x, y, t)) return; pokes.push({ x: (x / width) * W, y: (y / height) * 100, t, n }); if (pokes.length > 5) pokes.shift(); }, paint(t) {
      c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = "source-over"; c.save(); for (const y of layers) { if (y === layers[layers.length - 1] && !pokes.length) continue;
        c.setTransform(1, 0, 0, 1, 0, 0); c.restore(); c.save(); if (y.show) { c.setTransform(scale, 0, 0, scale, 0, 0); if (!y.show(b, t, c)) continue; c.setTransform(1, 0, 0, 1, 0, 0); }
        if (y.p) { c.drawImage(y.p, (-y.drift + y.drift * 0.9 * Math.sin(t * 0.13)) * scale, 0, (W + y.drift * 2) * scale, canvas.height); continue; }
        if (!held) { l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 1; l.globalCompositeOperation = "source-over"; l.clearRect(0, 0, L.width, L.height); l.setTransform(scale / less.light, 0, 0, scale / less.light, 0, 0); l.globalCompositeOperation = "lighter"; lit = false; }
        b.L = l; b.less = less.less; c.setTransform(scale, 0, 0, scale, 0, 0); y.live(b, t); c.setTransform(1, 0, 0, 1, 0, 0); held = !!y.hold; if (held || !lit) continue; // light that nobody made costs nothing; held light is laid on with the next layer's
        m.globalCompositeOperation = "copy"; m.drawImage(L, 0, 0, M.width, M.height);
        l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 0.5; l.drawImage(M, 0, 0, L.width, L.height); c.save(); c.imageSmoothingQuality = "low"; c.globalCompositeOperation = "lighter"; c.drawImage(L, 0, 0, canvas.width, canvas.height); c.restore();
      }
      c.restore(); if (W > 200 && !what.page) { c.setTransform(1, 0, 0, 1, 0, 0); c.fillStyle = b.once(`words ${canvas.width}`, () => R.linear(c, 0, 0, canvas.width * 0.5, 0, [[0, "rgba(4,6,16,.62)"], [0.45, "rgba(4,6,16,.4)"], [1, "rgba(4,6,16,0)"]])); c.fillRect(0, 0, canvas.width * 0.5, canvas.height); }
    } };
  };
  /** The surprise over the whole page. paint(t) gives false when it is over. */
  R.opening = (canvas, what, width, height, dots, less = LEVELS[0], kept = {}) => {
    const s = R.S[what.scene].opening; if (s.page) { const now = what.now ||= {}, view = R.prepare(canvas, { ...what, page: true, own: undefined }, width, height, dots, less, kept), at = 40; let title = null;
      return { page: true, touch(t, x, y) { if (t < 0.25 || (now.done && t - now.done < 1.2)) return true; if (now.done) return false; now.done = t; view.touch(x, y, t + at); return true; }, get touched() { return now.done; }, paint(t) { view.paint(t + at); if (what.words && s.title !== false) { title ||= (() => { const c = canvas.getContext("2d"), q = R.brush(c, view.W, canvas.height / 100, R.S[what.scene].colours); const at = s.title || {}, y = q.tall ? at.tall ?? 82 : at.y ?? 88.5, high = q.tall ? 15 : 14, dark = R.linear(c, 0, y - high, 0, y + high, [[0, "rgba(8,3,20,0)"], [0.36, "rgba(8,3,20,.5)"], [0.72, "rgba(8,3,20,.5)"], [1, y > 75 ? "rgba(8,3,20,.62)" : "rgba(8,3,20,0)"]]); return (u) => { c.setTransform(canvas.height / 100, 0, 0, canvas.height / 100, 0, 0); c.globalAlpha = R.clamp((u - 0.2) / 0.7); c.fillStyle = dark; c.fillRect(0, y - high, view.W, high * 2); if (y > 75) c.fillRect(0, y + high, view.W, 100); c.globalAlpha = 1; R.K.title(q, what.words, what.more, u, { most: q.tall ? 9 : 10.5, small: 3, wide: q.tall ? 0.82 : 0.9, from: 0.4, ...at, y }); }; })(); title(what.still ? 99 : t); } return t < (now.done ? now.done + s.after : s.seconds); } }; }
    dots *= less.dots; canvas.width = Math.round(width * dots); canvas.height = Math.round(height * dots); const c = canvas.getContext("2d"), scale = canvas.height / 100, W = canvas.width / scale; const b = R.brush(c, W, scale, R.S[what.scene].colours, kept.own ||= new Map()); const L = R.canvas(canvas.width / less.light, canvas.height / less.light), l = L.getContext("2d"), M = R.canvas(canvas.width / BLOOM, canvas.height / BLOOM), m = M.getContext("2d");
    const light = (draw) => { l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 1; l.globalCompositeOperation = "source-over"; l.clearRect(0, 0, L.width, L.height); l.setTransform(scale / less.light, 0, 0, scale / less.light, 0, 0); l.globalCompositeOperation = "lighter"; b.L = l; c.setTransform(scale, 0, 0, scale, 0, 0); draw(); c.setTransform(1, 0, 0, 1, 0, 0); m.globalCompositeOperation = "copy"; m.drawImage(L, 0, 0, M.width, M.height); l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 0.5; l.drawImage(M, 0, 0, L.width, L.height); c.save(); c.globalCompositeOperation = "lighter"; c.drawImage(L, 0, 0, canvas.width, canvas.height); c.restore(); };
    return { seconds: s.seconds, paint(t) { c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.clearRect(0, 0, canvas.width, canvas.height); b.less = less.less; light(() => s.draw(b, t)); const go = R.ease((t - s.seconds + 1.5) / 0.9); if (go < 1) { c.save(); light(() => { b.c.globalAlpha = 1; b.fade = 1 - go; R.K.title(b, what.words, what.more, t, { ...s.title, tones: s.tones, glow: s.glow, fade: 1 - go }); }); c.restore(); } return t < s.seconds; } };
  };
  const middle = (list) => [...list].sort((a, d) => a - d)[list.length >> 1];
  /** Runs a scene in a canvas on the page. It does less where the device is slow. */
  R.run = (canvas, what, { still = false, limit = 1400000 } = {}) => {
    let [view, timer, last, began, w, h, dots, slow, alive, n, kept, went] = [null, 0, 0, performance.now(), 0, 0, 1, [], true, 0, {}, 0]; const now = () => 40 + (performance.now() - began) / 1000; if (still) what = { ...what, still: true };
    const size = (same) => { const box = canvas.getBoundingClientRect(); if (!box.width || !box.height) return; [w, h] = [box.width, box.height]; dots = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(limit / (w * h))); if (!same) kept = {}; view = R.prepare(canvas, what, w, h, dots, LEVELS[Math.min(R.level, 2)], kept); view.paint(now()); };
    const tick = (at) => { if (!alive) return; timer = requestAnimationFrame(tick); if (document.hidden || R.busy || !view || at - last < 24) return; const gap = last ? at - last : 0; last = at; view.paint(now()); if (gap && gap < 1500) slow.push(gap); if (slow.length > 24) { const usual = middle(slow); slow = []; if (usual > 48 && R.level < 2) { R.level += 1; size(true); } } };
    const seen = new ResizeObserver(() => { const box = canvas.getBoundingClientRect(); if (Math.abs(box.width - w) > 1 || Math.abs(box.height - h) > 1) size(); }); seen.observe(canvas); size(); if (!still) timer = requestAnimationFrame(tick); void went;
    return { poke(x, y) { if (still) { if (view?.touch(x, y, now() - 9)) view.paint(now()); return; } view?.poke(x, y, now(), n += 1); }, stop() { alive = false; cancelAnimationFrame(timer); seen.disconnect(); }, get dots() { return dots; } };
  };
  /** Plays the opening over the whole page once. The first touch belongs to the picture, the next one lets it go. */
  R.open = (canvas, what, done) => {
    const [w, h] = [window.innerWidth, window.innerHeight], dots = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(1300000 / (w * h))), kept = {}; let [t, last, off, over, slow, view, calm] = [0, 0, 0, false, [], null, false];
    const make = () => { view = R.opening(canvas, what, w, h, dots, LEVELS[Math.min(R.level, 2)], kept); }; const from = performance.now(); make(); view.paint(0); const took = performance.now() - from; if (took > 420 && R.level < 1) { R.level = 1; make(); view.paint(0); }
    const end = () => { if (over) return; over = true; R.busy = false; canvas.style.opacity = ""; done?.(); };
    /** For the slowest devices: one picture, and a soft change to the next. */
    const picture = () => { what.still = true; const at = view.touched ? 60 : 3; view.paint(at); };
    const tick = (at) => { if (over) return; const gap = last ? Math.min(100, at - last) : 16, real = last ? at - last : 0; last = at; t += gap / 1000; let on = true;
      if (!calm) { on = view.paint(t); if (real && t > 0.2) slow.push(real); if (slow.length > 7) { const usual = middle(slow); slow = []; if (usual > 42) { if (R.level < 2) { R.level += 1; make(); on = view.paint(t); } else if (usual > 95) { calm = true; R.level = 3; picture(); } } } }
      else on = t < (view.touched ? view.touched + 4 : 7);
      if (off) { off += Math.max(gap, 16); canvas.style.opacity = String(Math.max(0, 1 - off / 260)); if (off > 270) return end(); } else if (!on) off = 1; requestAnimationFrame(tick); };
    R.busy = true; requestAnimationFrame(tick);
    return { away(x = w / 2, y = h / 2, key) { if (!key && view.touch?.(t, x, y)) { if (calm) { canvas.style.transition = "opacity .45s"; canvas.style.opacity = "0.05"; setTimeout(() => { if (over) return; picture(); canvas.style.opacity = "1"; setTimeout(() => { canvas.style.transition = ""; }, 460); }, 460); } return; } canvas.style.transition = ""; off ||= 1; }, stop: end, get calm() { return calm; } };
  };
})();
