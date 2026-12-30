"use strict";
(() => {
  R.prepare = (canvas, what, width, height, dots) => {
    const s = R.S[what.scene], colours = what.colours?.length ? what.colours : s.colours;
    canvas.width = Math.max(1, Math.round(width * dots)); canvas.height = Math.max(1, Math.round(height * dots));
    const c = canvas.getContext("2d"), scale = canvas.height / 100, W = canvas.width / scale; c.imageSmoothingQuality = "high";
    const b = R.brush(c, W, scale, colours); b.what = what; b.now = what.now ||= {}; let [lit, held, light] = [false, false, null]; Object.defineProperty(b, "L", { get() { lit = true; return light; }, set(v) { light = v; } });
    const L = R.canvas(canvas.width / 2, canvas.height / 2), l = L.getContext("2d"), M = R.canvas(canvas.width / 12, canvas.height / 12), m = M.getContext("2d"); m.imageSmoothingQuality = "high";
    const pokes = []; const layers = [...s.layers, ["live", (b, t) => { for (let i = pokes.length - 1; i >= 0; i -= 1) { const k = pokes[i]; if (t - k.t > 4 || t < k.t) pokes.splice(i, 1); else s.poke?.(b, t - k.t, k.x, k.y, k.n); } }]].map(([kind, draw, drift = 0, show, hold]) => { if (kind !== "still") return { live: draw, show, hold }; const p = R.canvas(canvas.width + drift * 2 * scale, canvas.height), q = p.getContext("2d"); q.scale(scale, scale); q.translate(drift, 0); const still = R.brush(q, W, scale, colours); still.what = what; still.now = b.now; draw(still); return { p, drift, show }; });
    return { W, poke(x, y, t, n) { if (s.touch?.(b, t, (x / width) * W, (y / height) * 100)) return; pokes.push({ x: (x / width) * W, y: (y / height) * 100, t, n }); if (pokes.length > 5) pokes.shift(); }, paint(t, less = 1) {
      c.save(); for (const y of layers) { if (y === layers[layers.length - 1] && !pokes.length) continue;
        c.setTransform(1, 0, 0, 1, 0, 0); c.restore(); c.save(); if (y.show) { c.setTransform(scale, 0, 0, scale, 0, 0); if (!y.show(b, t, c)) continue; c.setTransform(1, 0, 0, 1, 0, 0); }
        if (y.p) { c.drawImage(y.p, (-y.drift + y.drift * 0.9 * Math.sin(t * 0.13)) * scale, 0); continue; }
        if (!held) { l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 1; l.globalCompositeOperation = "source-over"; l.clearRect(0, 0, L.width, L.height); l.setTransform(scale / 2, 0, 0, scale / 2, 0, 0); l.globalCompositeOperation = "lighter"; lit = false; }
        b.L = l; b.less = less; c.setTransform(scale, 0, 0, scale, 0, 0); y.live(b, t); c.setTransform(1, 0, 0, 1, 0, 0); held = !!y.hold; if (held || !lit) continue; // light that nobody made costs nothing; held light is laid on with the next layer's
        m.globalCompositeOperation = "copy"; m.drawImage(L, 0, 0, M.width, M.height);
        l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 0.5; l.drawImage(M, 0, 0, L.width, L.height); c.save(); c.imageSmoothingQuality = "low"; c.globalCompositeOperation = "lighter"; c.drawImage(L, 0, 0, canvas.width, canvas.height); c.restore();
      }
      c.restore(); if (W > 200 && !what.page) { c.setTransform(1, 0, 0, 1, 0, 0); c.fillStyle = R.linear(c, 0, 0, canvas.width * 0.5, 0, [[0, "rgba(4,6,16,.62)"], [0.45, "rgba(4,6,16,.4)"], [1, "rgba(4,6,16,0)"]]); c.fillRect(0, 0, canvas.width * 0.5, canvas.height); }
    } };
  };
  /** The surprise over the whole page. paint(t) gives false when it is over. */
  R.opening = (canvas, what, width, height, dots) => {
    const s = R.S[what.scene].opening; if (s.page) { const now = what.now ||= {}, view = R.prepare(canvas, { ...what, page: true }, width, height, dots), at = 40; return { page: true, touch(t, x, y) { if (t < 0.25 || (now.done && t - now.done < 1.2)) return true; if (now.done) return false; now.done = t; view.poke(x, y, t + at, 0); return true; }, paint(t, less) { view.paint(t + at, less); return t < (now.done ? now.done + s.after : s.seconds); } }; }
    canvas.width = Math.round(width * dots); canvas.height = Math.round(height * dots); const c = canvas.getContext("2d"), scale = canvas.height / 100, W = canvas.width / scale; const b = R.brush(c, W, scale, R.S[what.scene].colours); const L = R.canvas(canvas.width / 2, canvas.height / 2), l = L.getContext("2d"), M = R.canvas(canvas.width / 12, canvas.height / 12), m = M.getContext("2d");
    const light = (draw) => { l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 1; l.globalCompositeOperation = "source-over"; l.clearRect(0, 0, L.width, L.height); l.setTransform(scale / 2, 0, 0, scale / 2, 0, 0); l.globalCompositeOperation = "lighter"; b.L = l; c.setTransform(scale, 0, 0, scale, 0, 0); draw(); c.setTransform(1, 0, 0, 1, 0, 0); m.globalCompositeOperation = "copy"; m.drawImage(L, 0, 0, M.width, M.height); l.setTransform(1, 0, 0, 1, 0, 0); l.globalAlpha = 0.5; l.drawImage(M, 0, 0, L.width, L.height); c.save(); c.globalCompositeOperation = "lighter"; c.drawImage(L, 0, 0, canvas.width, canvas.height); c.restore(); };
    return { seconds: s.seconds, solid: s.solid, paint(t, less = 1) { c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.clearRect(0, 0, canvas.width, canvas.height); b.less = less; light(() => s.draw(b, t)); const go = R.ease((t - s.seconds + 1.5) / 0.9); if (go < 1) { c.save(); light(() => { b.c.globalAlpha = 1; b.fade = 1 - go; R.K.title(b, what.words, what.more, t, { ...s.title, tones: s.tones, glow: s.glow, fade: 1 - go }); }); c.restore(); } return t < s.seconds; } };
  };
  /** Runs a scene in a canvas on the page. It rests after a minute, and does less where the device is slow. */
  R.run = (canvas, what, { still = false, limit = 1400000 } = {}) => {
    let [view, timer, last, began, w, h, dots, less, slow, alive, n] = [null, 0, 0, performance.now(), 0, 0, 1, 1, [], true, 0]; const now = () => 40 + (performance.now() - began) / 1000;
    const size = () => { const box = canvas.getBoundingClientRect(); if (!box.width || !box.height) return; [w, h] = [box.width, box.height]; dots = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(limit / (w * h))) * (less < 0.6 ? 0.6 : 1); view = R.prepare(canvas, what, w, h, dots); view.paint(now(), less); };
    const tick = (at) => { if (!alive) return; timer = requestAnimationFrame(tick); if (document.hidden || R.busy || !view || at - last < 24) return; const gap = last ? at - last : 0; last = at; view.paint(now(), less); if (gap && gap < 400) slow.push(gap); if (slow.length > 40) { const usual = slow.sort((a, d) => a - d)[20]; slow = []; if (usual > 46 && less > 0.4) { less -= 0.25; size(); } } };
    const seen = new ResizeObserver(() => { const box = canvas.getBoundingClientRect(); if (Math.abs(box.width - w) > 1 || Math.abs(box.height - h) > 1) size(); }); seen.observe(canvas); size(); if (!still) timer = requestAnimationFrame(tick);
    return { poke(x, y) { view?.poke(x, y, now(), n += 1); }, stop() { alive = false; cancelAnimationFrame(timer); seen.disconnect(); }, get dots() { return dots; }, get less() { return less; } };
  };
  /** Plays the opening over the whole page once. away() lets it go at once. */
  R.open = (canvas, what, done) => {
    const [w, h] = [window.innerWidth, window.innerHeight]; let dots = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(1300000 / (w * h))), view = R.opening(canvas, what, w, h, dots), [t, last, off, over, less, slow] = [0, 0, 0, false, 1, 0];
    const end = () => { if (over) return; over = true; R.busy = false; canvas.style.opacity = ""; done?.(); };
    const tick = (at) => { if (over) return; const gap = last ? Math.min(100, at - last) : 16; last = at; t += gap / 1000; if (gap > 40 && t > 0.2) slow += 1; if (slow > 8 && dots > 0.6) { slow = 0; less = Math.max(0.45, less - 0.3); dots = Math.max(0.55, dots * 0.65); view = R.opening(canvas, what, w, h, dots); } if (off) { off += gap; canvas.style.opacity = String(Math.max(0, 1 - off / 260)); if (off > 270) return end(); } if (!view.paint(t, less)) { if (view.page) off ||= 1; else return end(); } requestAnimationFrame(tick); };
    R.busy = true; requestAnimationFrame(tick); return { away(x = w / 2, y = h / 2, key) { if (!key && view.touch?.(t, x, y)) return; off ||= 1; }, stop: end };
  };
})();
