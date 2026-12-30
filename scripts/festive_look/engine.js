"use strict";
(() => {
  const TAU = Math.PI * 2, { sin, cos, abs, min, max, floor, PI, sqrt, exp, hypot, atan2 } = Math;
  let newCanvas = (w, h) => Object.assign(document.createElement("canvas"), { width: max(1, Math.ceil(w)), height: max(1, Math.ceil(h)) });
  function chance(seed) { let a = seed >>> 0; return () => { a = (a + 0x6d2b79f5) | 0; let n = Math.imul(a ^ (a >>> 15), 1 | a); n = (n + Math.imul(n ^ (n >>> 7), 61 | n)) ^ n; return ((n ^ (n >>> 14)) >>> 0) / 4294967296; }; }
  const parts = (hex) => [1, 3, 5].map((n) => parseInt(hex.slice(n, n + 2), 16));
  const clear = (hex, a) => `rgba(${parts(hex).join(",")},${a})`;
  const mix = (a, b, t) => { const q = parts(b); return `#${parts(a).map((v, n) => Math.round(v + (q[n] - v) * t).toString(16).padStart(2, "0")).join("")}`; };
  const dark = (hex, t) => mix(hex, "#000000", t), pale = (hex, t) => mix(hex, "#ffffff", t);
  const clamp = (v, a = 0, b = 1) => max(a, min(b, v)), ease = (q) => { q = clamp(q); return q * q * (3 - 2 * q); }, out = (q) => 1 - (1 - clamp(q)) ** 3;
  /** Gusts: smooth, never the same twice in a while. */
  const wind = (t, n = 0) => sin(t * 0.61 + n) * 0.5 + sin(t * 1.13 + n * 2.3) * 0.3 + sin(t * 0.23 + n * 0.7) * 0.6;

  // ---- textures, made once ------------------------------------------------------------------------------------------------
  /** Cloudy noise between 0 and 1, repeating every `size`. */
  function noise(size, first, octaves, seed) {
    const out = new Float32Array(size * size); let [much, total] = [1, 0];
    for (let o = 0, cells = first; o < octaves; o += 1, cells *= 2, much *= 0.55) {
      const r = chance(seed + o * 17), grid = Float32Array.from({ length: cells * cells }, r); total += much;
      const at = Array.from({ length: size }, (_, i) => { const q = (i / size) * cells, a = floor(q), f = q - a; return [a, (a + 1) % cells, f * f * (3 - 2 * f)]; });
      for (let y = 0; y < size; y += 1) { const [y0, y1, fy] = at[y]; for (let x = 0; x < size; x += 1) { const [x0, x1, fx] = at[x]; const p = grid[y0 * cells + x0], q = grid[y0 * cells + x1], s = grid[y1 * cells + x0], u = grid[y1 * cells + x1]; out[y * size + x] += much * ((p + (q - p) * fx) * (1 - fy) + (s + (u - s) * fx) * fy); } }
    }
    for (let i = 0; i < out.length; i += 1) out[i] /= total;
    return out;
  }
  const kept = new Map(), keep = (key, make) => { if (!kept.has(key)) kept.set(key, make()); return kept.get(key); };
  /** A puff of smoke, powder or cloud: soft edges, billows inside. White; three kinds. */
  const puff = (n) => keep(`puff${n}`, () => { const s = 128, c = newCanvas(s, s), q = c.getContext("2d"), d = q.createImageData(s, s), f = noise(s, 4, 5, 40 + n * 9);
    for (let y = 0; y < s; y += 1) for (let x = 0; x < s; x += 1) { const r = hypot(x - 63.5, y - 63.5) / 64, v = f[y * s + x]; const edge = clamp((1 - r) * 1.5); const a = clamp((v - 0.34 - r * 0.24) * 3.4) * edge; const i = (y * s + x) * 4, tone = 178 + 77 * clamp((v - 0.3) * 1.9 + (63 - y) / 260); d.data[i] = d.data[i + 1] = d.data[i + 2] = tone; d.data[i + 3] = a * 255; }
    q.putImageData(d, 0, 0); return c; });
  /** The puff in a colour, with light from above and a darker side below. */
  const tinted = (n, colour, low = 0.4) => keep(`tint${n}${colour}${low}`, () => { const c = newCanvas(128, 128), q = c.getContext("2d"); q.drawImage(puff(n), 0, 0); q.globalCompositeOperation = "multiply"; const g = q.createLinearGradient(0, 0, 0, 128); g.addColorStop(0, pale(colour, 0.3)); g.addColorStop(0.55, colour); g.addColorStop(1, dark(colour, low)); q.fillStyle = g; q.fillRect(0, 0, 128, 128); q.globalCompositeOperation = "destination-in"; q.drawImage(puff(n), 0, 0); return c; });
  const halo = (colour) => keep(`halo${colour}`, () => { const c = newCanvas(128, 128), q = c.getContext("2d"), g = q.createRadialGradient(64, 64, 0, 64, 64, 64); for (let n = 0; n <= 10; n += 1) { const r = n / 10; g.addColorStop(r, clear(colour, ((1 - r) ** 2.6).toFixed(4))); } q.fillStyle = g; q.fillRect(0, 0, 128, 128); return c; });
  const bokeh = (colour) => keep(`bokeh${colour}`, () => { const c = newCanvas(96, 96), q = c.getContext("2d"), g = q.createRadialGradient(48, 48, 0, 48, 48, 46); [[0, 0.34], [0.72, 0.42], [0.88, 0.62], [0.95, 0.3], [1, 0]].forEach(([r, a]) => g.addColorStop(r, clear(colour, a))); q.fillStyle = g; q.fillRect(0, 0, 96, 96); return c; });
  const oval = (c, x, y, rx, ry = rx, turn = 0) => { c.beginPath(); c.ellipse(x, y, rx, ry, turn, 0, TAU); c.fill(); };
  const path = (c, pts) => { c.beginPath(); pts.forEach((p, n) => (n ? (p.length > 4 ? c.bezierCurveTo(...p) : p.length > 2 ? c.quadraticCurveTo(...p) : c.lineTo(...p)) : c.moveTo(...p))); };
  const linear = (c, x0, y0, x1, y1, stops) => { const g = c.createLinearGradient(x0, y0, x1, y1); stops.forEach(([at, k]) => g.addColorStop(at, k)); return g; };
  const radial = (c, x, y, r, stops, x1 = x, y1 = y) => { const g = c.createRadialGradient(x1, y1, 0, x, y, r); stops.forEach(([at, k]) => g.addColorStop(at, k)); return g; };

  // ---- the brush ----------------------------------------------------------------------------------------------------------
  function brush(c, W, scale, colours, own = new Map()) {
    const once = (key, make) => { if (!own.has(key)) own.set(key, make()); return own.get(key); };
    const b = {
      c, W, scale, H: 100, rnd: chance(7), k: (n) => colours[((n % colours.length) + colours.length) % colours.length], many: colours.length, L: null,
      wide: W > 200, tall: W < 75, big: W > 200 ? 1.5 : 1,
      /** Where the main thing stands: to the right of the words on a strip, in the middle of a page. */
      hero: W > 200 ? W * 0.7 : W * 0.5,
      sky(stops, h = 100) { c.fillStyle = linear(c, 0, 0, 0, h, stops.map(([at, k]) => [at, k])); c.fillRect(-20, 0, W + 40, h); },
      stars(count, y = 60) { for (let n = 0; n < count * W / 100; n += 1) { const s = b.rnd() ** 4; c.fillStyle = `rgba(${b.rnd() < 0.2 ? "255,225,190" : "225,235,255"},${0.25 + b.rnd() * 0.6})`; oval(c, b.rnd() * W, (b.rnd() ** 1.3) * y, (0.16 + s * 0.42) * min(1, 1.6 / scale + 0.25)); } },
      puff(x, y, r, colour, a, n = 0, turn = 0, flat = 1, low = 0.4) { if (a <= 0.004) return; c.save(); c.globalAlpha = a; c.translate(x, y); c.rotate(turn); c.scale(1, flat); c.drawImage(tinted(((n % 3) + 3) % 3, colour, low), -r, -r, r * 2, r * 2); c.restore(); },
      /** Light goes on a layer of its own, which is laid over the picture so that it shines. */
      glow(x, y, r, colour, a = 1, flat = 1) { if (a <= 0.004) return; const q = b.L || c; q.save(); if (!b.L) q.globalCompositeOperation = "lighter"; q.globalAlpha = min(1, a); q.drawImage(halo(colour), x - r, y - r * flat, r * 2, r * 2 * flat); q.restore(); },
      bokeh(x, y, r, colour, a) { const q = b.L || c; q.globalAlpha = a; q.drawImage(bokeh(colour), x - r, y - r, r * 2, r * 2); q.globalAlpha = 1; },
      /** Drawn once in full detail, then only copied. w and h in units, 0, 0 is the middle. `soft`: out of focus. */
      piece(key, w, h, draw, big = 1, soft = 0) { const name = `${key} ${soft ? "soft" : ""}`, need = Math.ceil(Math.log2(max(1, big * scale))); for (let n = need; n < need + 3; n += 1) if (own.has(name + n)) return own.get(name + n); return once(name + need, () => { const q = min(big * scale, 640 / max(w, h)), s = newCanvas(w * q, h * q), g = s.getContext("2d"); g.scale(q, q); g.translate(w / 2, h / 2); draw(g); const p = soft ? blurred(s, soft * q) : s; return { p, w, h }; }); },
      place(piece, x, y, turn = 0, sx = 1, sy = sx, a = 1) { c.save(); c.globalAlpha = a; c.translate(x, y); if (turn) c.rotate(turn); c.scale(sx, sy); c.drawImage(piece.p, -piece.w / 2, -piece.h / 2, piece.w, piece.h); c.restore(); },
      once,
    };
    return b;
  }
  /** Out of focus, without filters, which not every browser has: made small in steps and large again. */
  function blurred(s, px) { let [w, h, p] = [s.width, s.height, s]; const steps = max(1, Math.round(Math.log2(max(2, px)))); const list = []; for (let n = 0; n < steps; n += 1) { w = max(2, w / 2); h = max(2, h / 2); const d = newCanvas(w, h), q = d.getContext("2d"); q.imageSmoothingQuality = "high"; q.drawImage(p, 0, 0, d.width, d.height); list.push(d); p = d; }
    for (let n = steps - 2; n >= 0; n -= 1) { const t = newCanvas(list[n].width, list[n].height), q = t.getContext("2d"); q.imageSmoothingQuality = "high"; q.drawImage(p, 0, 0, t.width, t.height); p = t; } const r = newCanvas(s.width, s.height), q = r.getContext("2d"); q.imageSmoothingQuality = "high"; q.drawImage(p, 0, 0, r.width, r.height); return r; }

  Object.assign(globalThis, { R: { TAU, chance, clear, mix, dark, pale, clamp, ease, out, wind, noise, puff, tinted, halo, bokeh, oval, path, linear, radial, brush, blurred, setCanvas: (f) => { newCanvas = f; }, canvas: (w, h) => newCanvas(w, h), S: {} } });
})();
