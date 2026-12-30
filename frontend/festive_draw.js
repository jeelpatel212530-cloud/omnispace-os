/*
 * Draws the animations for festivals, seasons and events. It is loaded only on a day when something is to be shown, and each device draws for itself.
 *
 * Where everything is follows from the time alone: the same moment always gives the same picture. So it can stand still, go on, and be checked.
 * Everything is measured in hundredths of the height, so that a strip on a phone and one on a large screen look alike.
 * Rules for whoever adds a scene: nothing flashes (whatever becomes lighter and darker takes at least two seconds), a dark sky so that white words can be
 * read on it, no gods, prophets or holy persons, no flags, no characters or brands. tests/test_festive.py and tests/e2e/test_festive.py check what can be checked.
 */
"use strict";

(() => {
  const TAU = Math.PI * 2;
  const { sin, cos, abs, min, max, floor, PI } = Math;
  let newCanvas = (w, h) => Object.assign(document.createElement("canvas"), { width: max(1, Math.ceil(w)), height: max(1, Math.ceil(h)) });

  /** Numbers by chance that are the same every time. */
  function chance(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) | 0;
      let n = Math.imul(a ^ (a >>> 15), 1 | a);
      n = (n + Math.imul(n ^ (n >>> 7), 61 | n)) ^ n;
      return ((n ^ (n >>> 14)) >>> 0) / 4294967296;
    };
  }
  const parts = (hex) => [1, 3, 5].map((n) => parseInt(hex.slice(n, n + 2), 16));
  const clear = (hex, a) => `rgba(${parts(hex).join(",")},${a})`;
  const mix = (a, b, t) => { const q = parts(b); return `#${parts(a).map((v, n) => Math.round(v + (q[n] - v) * t).toString(16).padStart(2, "0")).join("")}`; };
  const darker = (hex, t) => mix(hex, "#000000", t);
  const lighter = (hex, t) => mix(hex, "#ffffff", t);
  /** How light a colour is, 0 to 1, as WCAG defines it. */
  const light = (hex) => parts(hex).map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((sum, v, n) => sum + v * [0.2126, 0.7152, 0.0722][n], 0);
  /** Slowly up and down between 0 and 1. */
  const breath = (t, seconds, phase = 0) => 0.5 + 0.5 * sin((t / max(seconds, 2)) * TAU + phase);

  // ---- small drawings, each about 2 wide around 0, 0 -------------------------------------------------------------------------------
  const oval = (c, x, y, rx, ry = rx, turn = 0) => { c.beginPath(); c.ellipse(x, y, rx, ry, turn, 0, TAU); c.fill(); };
  const poly = (c, points) => { c.beginPath(); points.forEach(([x, y], n) => (n ? c.lineTo(x, y) : c.moveTo(x, y))); c.closePath(); c.fill(); };
  const line = (c, points, wide) => { c.lineWidth = wide; c.beginPath(); points.forEach(([x, y], n) => (n ? c.lineTo(x, y) : c.moveTo(x, y))); c.stroke(); };
  const round = (c, x, y, w, h, r) => { c.beginPath(); c.roundRect(x, y, w, h, r); c.fill(); };
  const petals = (c, count, far, rx, ry) => { for (let n = 0; n < count; n += 1) { const a = (n / count) * TAU; oval(c, cos(a) * far, sin(a) * far, rx, ry, a); } };

  const SHAPES = {
    dot: ["Dot", (c, k) => { c.fillStyle = k; oval(c, 0, 0, 0.8); }],
    snowflake: ["Snowflake", (c, k) => { c.strokeStyle = k; c.lineCap = "round"; for (let n = 0; n < 6; n += 1) { c.save(); c.rotate((n * PI) / 3); line(c, [[0, 0], [0, -0.95]], 0.13); line(c, [[-0.26, -0.8], [0, -0.52], [0.26, -0.8]], 0.11); c.restore(); } }],
    petal: ["Petal", (c, k) => { c.fillStyle = k; c.beginPath(); c.moveTo(0, 0.9); c.bezierCurveTo(-0.95, 0.2, -0.6, -0.85, 0, -0.6); c.bezierCurveTo(0.6, -0.85, 0.95, 0.2, 0, 0.9); c.fill(); c.fillStyle = clear(darker(k, 0.35), 0.35); oval(c, 0, 0.35, 0.16, 0.42); }],
    leaf: ["Leaf", (c, k) => {
      c.fillStyle = k; c.beginPath(); c.moveTo(0, -0.95); c.bezierCurveTo(0.85, -0.45, 0.65, 0.5, 0, 0.65); c.bezierCurveTo(-0.65, 0.5, -0.85, -0.45, 0, -0.95); c.fill();
      c.strokeStyle = clear(darker(k, 0.5), 0.6); c.lineCap = "round"; line(c, [[0, -0.7], [0, 0.95]], 0.09); for (const y of [-0.35, 0, 0.3]) line(c, [[-0.36, y - 0.18], [0, y + 0.08], [0.36, y - 0.18]], 0.05);
    }],
    drop: ["Raindrop", (c, k) => { c.fillStyle = k; c.beginPath(); c.moveTo(0, -0.95); c.bezierCurveTo(0.2, -0.3, 0.6, 0.05, 0.6, 0.35); c.arc(0, 0.35, 0.6, 0, PI); c.bezierCurveTo(-0.6, 0.05, -0.2, -0.3, 0, -0.95); c.fill(); c.fillStyle = "rgba(255,255,255,.5)"; oval(c, -0.2, 0.35, 0.12, 0.24, 0.3); }],
    star: ["Star", (c, k) => { c.fillStyle = k; poly(c, Array.from({ length: 10 }, (_, n) => { const r = n % 2 ? 0.42 : 0.95; const a = (n * PI) / 5 - PI / 2; return [cos(a) * r, sin(a) * r]; })); }],
    heart: ["Heart", (c, k) => { c.fillStyle = k; c.beginPath(); c.moveTo(0, 0.85); c.bezierCurveTo(-1.3, -0.05, -0.75, -1.05, 0, -0.42); c.bezierCurveTo(0.75, -1.05, 1.3, -0.05, 0, 0.85); c.fill(); }],
    confetti: ["Confetti", (c, k) => { c.fillStyle = k; c.fillRect(-0.55, -0.32, 1.1, 0.64); }],
    balloon: ["Balloon", (c, k) => {
      c.strokeStyle = "rgba(255,255,255,.45)"; c.lineWidth = 0.05; c.beginPath(); c.moveTo(0, 0.45); c.quadraticCurveTo(0.2, 0.7, 0, 0.98); c.stroke();
      c.fillStyle = k; oval(c, 0, -0.25, 0.58, 0.7); poly(c, [[-0.12, 0.55], [0.12, 0.55], [0, 0.4]]); c.fillStyle = "rgba(255,255,255,.4)"; oval(c, -0.2, -0.5, 0.11, 0.2, 0.4);
    }],
    kite: ["Kite", (c, k) => {
      c.fillStyle = k; poly(c, [[0, -0.9], [0.72, -0.1], [0, 0.72], [-0.72, -0.1]]); c.fillStyle = lighter(k, 0.45); poly(c, [[0, -0.9], [0.72, -0.1], [0, -0.1]]); poly(c, [[-0.72, -0.1], [0, -0.1], [0, 0.72]]);
      c.fillStyle = darker(k, 0.3); poly(c, [[0, 0.62], [0.24, 0.98], [-0.24, 0.98]]); c.strokeStyle = "rgba(40,30,30,.6)"; line(c, [[0, -0.9], [0, 0.72]], 0.04); c.beginPath(); c.moveTo(-0.72, -0.1); c.quadraticCurveTo(0, -0.62, 0.72, -0.1); c.stroke();
    }],
    lantern: ["Paper lantern", (c, k) => {
      c.fillStyle = "#e9b949"; round(c, -0.3, -0.72, 0.6, 0.13, 0.03); round(c, -0.3, 0.5, 0.6, 0.13, 0.03); c.fillStyle = k; oval(c, 0, -0.05, 0.72, 0.58); c.fillStyle = clear(lighter(k, 0.6), 0.55); oval(c, 0, -0.05, 0.26, 0.5);
      c.strokeStyle = clear(darker(k, 0.45), 0.55); c.lineWidth = 0.04; for (const r of [0.26, 0.5]) { c.beginPath(); c.ellipse(0, -0.05, r, 0.57, 0, 0, TAU); c.stroke(); } c.strokeStyle = "#e9b949"; for (const x of [-0.08, 0, 0.08]) line(c, [[x, 0.62], [x, 0.97]], 0.04);
    }],
    lamp: ["Oil lamp", (c, k) => {
      c.fillStyle = "#ffb52e"; c.beginPath(); c.moveTo(0, -0.95); c.bezierCurveTo(0.34, -0.45, 0.3, 0, 0, 0.05); c.bezierCurveTo(-0.3, 0, -0.34, -0.45, 0, -0.95); c.fill(); c.fillStyle = "#fff3c4"; oval(c, 0, -0.2, 0.11, 0.24);
      c.fillStyle = k; c.beginPath(); c.moveTo(-0.95, 0.05); c.quadraticCurveTo(0, 0.3, 0.95, 0.05); c.quadraticCurveTo(0.6, 0.85, 0, 0.85); c.quadraticCurveTo(-0.6, 0.85, -0.95, 0.05); c.fill(); c.fillStyle = lighter(k, 0.45); for (const x of [-0.45, -0.15, 0.15, 0.45]) oval(c, x, 0.42 - abs(x) * 0.12, 0.07);
    }],
    marigold: ["Marigold", (c, k) => { c.fillStyle = darker(k, 0.18); petals(c, 11, 0.62, 0.32, 0.22); c.fillStyle = k; petals(c, 9, 0.42, 0.28, 0.2); c.fillStyle = lighter(k, 0.25); petals(c, 6, 0.2, 0.2, 0.15); c.fillStyle = darker(k, 0.1); oval(c, 0, 0, 0.13); }],
    flower: ["Blossom", (c, k) => { c.fillStyle = k; petals(c, 5, 0.5, 0.42, 0.34); c.fillStyle = lighter(k, 0.4); petals(c, 5, 0.36, 0.2, 0.1); c.fillStyle = "#f6c945"; oval(c, 0, 0, 0.17); }],
    lotus: ["Lotus", (c, k) => {
      const leaf = (a, r, wide, tone) => { c.save(); c.translate(0, 0.45); c.rotate(a); c.fillStyle = tone; c.beginPath(); c.moveTo(0, 0); c.bezierCurveTo(-wide, -r * 0.45, -wide * 0.55, -r * 0.85, 0, -r); c.bezierCurveTo(wide * 0.55, -r * 0.85, wide, -r * 0.45, 0, 0); c.fill(); c.restore(); };
      for (const a of [-1.25, 1.25, -0.95, 0.95]) leaf(a, 1.0, 0.34, darker(k, 0.22)); for (const a of [-0.62, 0.62]) leaf(a, 1.15, 0.36, k); for (const a of [-0.3, 0.3]) leaf(a, 1.22, 0.34, lighter(k, 0.18)); leaf(0, 1.3, 0.34, lighter(k, 0.36));
    }],
    note: ["Music note", (c, k) => { c.fillStyle = k; c.strokeStyle = k; oval(c, -0.45, 0.6, 0.3, 0.22, -0.35); oval(c, 0.42, 0.4, 0.3, 0.22, -0.35); line(c, [[-0.18, 0.55], [-0.18, -0.62], [0.69, -0.82], [0.69, 0.35]], 0.12); poly(c, [[-0.24, -0.66], [0.75, -0.89], [0.75, -0.6], [-0.24, -0.37]]); }],
    cap: ["Graduation cap", (c, k) => { c.fillStyle = darker(k, 0.3); c.beginPath(); c.moveTo(-0.5, -0.02); c.lineTo(-0.5, 0.42); c.quadraticCurveTo(0, 0.72, 0.5, 0.42); c.lineTo(0.5, -0.02); c.fill(); c.fillStyle = k; poly(c, [[0, -0.6], [0.98, -0.16], [0, 0.28], [-0.98, -0.16]]); c.strokeStyle = "#f3c34a"; line(c, [[0, -0.16], [0.72, 0.02], [0.72, 0.5]], 0.07); c.fillStyle = "#f3c34a"; oval(c, 0.72, 0.6, 0.1, 0.18); }],
    ball: ["Ball", (c, k) => { c.fillStyle = k; oval(c, 0, 0, 0.88); c.strokeStyle = clear(darker(k, 0.65), 0.85); c.lineWidth = 0.08; c.beginPath(); c.moveTo(-0.88, 0); c.lineTo(0.88, 0); c.moveTo(0, -0.88); c.lineTo(0, 0.88); c.stroke(); for (const x of [-1.05, 1.05]) { c.beginPath(); c.arc(x, 0, 0.68, x < 0 ? -0.9 : PI - 0.9, x < 0 ? 0.9 : PI + 0.9); c.stroke(); } }],
    bulb: ["Coloured light", (c, k) => { c.fillStyle = "#5b6470"; round(c, -0.22, -0.95, 0.44, 0.42, 0.06); c.fillStyle = k; c.beginPath(); c.moveTo(-0.25, -0.55); c.bezierCurveTo(-0.85, 0.05, -0.4, 0.75, 0, 0.92); c.bezierCurveTo(0.4, 0.75, 0.85, 0.05, 0.25, -0.55); c.fill(); c.fillStyle = "rgba(255,255,255,.55)"; oval(c, -0.17, 0, 0.1, 0.26, 0.3); }],
    egg: ["Painted egg", (c, k) => { c.fillStyle = k; c.beginPath(); c.moveTo(0, -0.95); c.bezierCurveTo(0.6, -0.9, 0.95, 0.85, 0, 0.88); c.bezierCurveTo(-0.95, 0.85, -0.6, -0.9, 0, -0.95); c.fill(); c.save(); c.clip(); c.strokeStyle = lighter(k, 0.65); line(c, Array.from({ length: 9 }, (_, n) => [-0.8 + n * 0.2, n % 2 ? -0.18 : 0.04]), 0.1); c.fillStyle = lighter(k, 0.65); for (const x of [-0.45, -0.15, 0.15, 0.45]) oval(c, x, 0.42, 0.08); c.restore(); }],
    feather: ["Peacock feather", (c) => { c.strokeStyle = "#8a7a3a"; c.beginPath(); c.lineWidth = 0.06; c.moveTo(0, -0.4); c.quadraticCurveTo(0.12, 0.4, -0.08, 0.98); c.stroke(); for (const [rx, ry, k, y] of [[0.5, 0.62, "#2f8f5b", -0.36], [0.36, 0.46, "#c9a227", -0.36], [0.28, 0.35, "#1f9fb0", -0.33], [0.17, 0.2, "#1a2f86", -0.27]]) { c.fillStyle = k; oval(c, 0, y, rx, ry); } }],
    plane: ["Paper plane", (c, k) => { c.fillStyle = k; poly(c, [[-0.95, -0.35], [0.95, -0.05], [-0.35, 0.18]]); c.fillStyle = darker(k, 0.3); poly(c, [[-0.35, 0.18], [0.95, -0.05], [-0.2, 0.7]]); c.fillStyle = lighter(k, 0.4); poly(c, [[-0.35, 0.18], [0.95, -0.05], [-0.05, 0.36]]); }],
    book: ["Open book", (c, k) => { c.fillStyle = k; round(c, -0.98, -0.5, 1.96, 1.12, 0.08); c.fillStyle = "#f7f1e3"; for (const side of [-1, 1]) { c.beginPath(); c.moveTo(0, -0.4); c.quadraticCurveTo(side * 0.45, -0.68, side * 0.86, -0.46); c.lineTo(side * 0.86, 0.42); c.quadraticCurveTo(side * 0.45, 0.22, 0, 0.5); c.fill(); } c.strokeStyle = "#a99f8a"; for (const y of [-0.25, 0, 0.2]) for (const side of [-1, 1]) line(c, [[side * 0.18, y], [side * 0.68, y - 0.06]], 0.045); }],
    trophy: ["Trophy", (c, k) => { c.strokeStyle = k; c.lineWidth = 0.13; for (const side of [-1, 1]) { c.beginPath(); c.ellipse(side * 0.52, -0.42, 0.26, 0.3, 0, 0, TAU); c.stroke(); } c.fillStyle = k; c.beginPath(); c.moveTo(-0.55, -0.9); c.lineTo(0.55, -0.9); c.quadraticCurveTo(0.55, 0.12, 0, 0.22); c.quadraticCurveTo(-0.55, 0.12, -0.55, -0.9); c.fill(); c.fillRect(-0.09, 0.15, 0.18, 0.4); c.fillStyle = darker(k, 0.45); round(c, -0.42, 0.55, 0.84, 0.35, 0.05); c.fillStyle = "rgba(255,255,255,.4)"; oval(c, -0.28, -0.5, 0.08, 0.28); }],
  };

  // ---- pieces of a scene. H is always 100, W the width in the same measure -----------------------------------------------------------------
  function brush(c, W, scale, colours, seed) {
    const kept = new Map();
    const keep = (key, make) => { if (!kept.has(key)) kept.set(key, make()); return kept.get(key); };
    const b = {
      c, W, k: (n) => colours[n % colours.length], many: colours.length,
      rnd: chance(seed),
      sky(...tones) { const g = c.createLinearGradient(0, 0, 0, 100); tones.forEach((tone, n) => g.addColorStop(n / (tones.length - 1), tone)); c.fillStyle = g; c.fillRect(0, 0, W, 100); },
      /** One of the small drawings or an own picture, drawn once in its size and then only copied. */
      put(shape, colour, x, y, size, turn = 0, flat = 1, a = 1) {
        if (a <= 0.01) return;
        const px = max(2, size * scale);
        const own = typeof shape === "object";
        const step = own ? 1 : max(1, Math.round(px / 4) * 4);
        const pic = own ? shape : keep(`${shape}${colour}${step}`, () => {
          const s = newCanvas(step * 2.1, step * 2.1);
          const q = s.getContext("2d");
          q.translate(s.width / 2, s.height / 2);
          q.scale(step, step);
          SHAPES[shape][1](q, colour);
          return s;
        });
        const w = own ? size * 2 * min(1, pic.width / pic.height) : size * 2.1;
        const h = own ? size * 2 * min(1, pic.height / pic.width) : size * 2.1;
        c.save();
        c.globalAlpha *= a;
        c.translate(x, y);
        if (turn) c.rotate(turn);
        if (flat !== 1) c.scale(flat, 1);
        c.drawImage(pic, -w / 2, -h / 2, w, h);
        c.restore();
      },
      /** A piece of a scene that comes again and again, drawn once. `draw` gets a brush of its own with 0, 0 at the top left. */
      stamp(key, w, h, draw) { return keep(`stamp${key}`, () => { const s = newCanvas(w * scale, h * scale); const q = s.getContext("2d"); q.scale(scale, scale); draw(q); return s; }); },
      /** Soft light. */
      glow(x, y, r, colour, a = 1) {
        const pic = keep(`glow${colour}`, () => {
          const s = newCanvas(64, 64);
          const q = s.getContext("2d");
          const g = q.createRadialGradient(32, 32, 0, 32, 32, 32);
          [[0, 0.85], [0.35, 0.36], [0.7, 0.09], [1, 0]].forEach(([at, much]) => g.addColorStop(at, clear(colour, much)));
          q.fillStyle = g;
          q.fillRect(0, 0, 64, 64);
          return s;
        });
        c.globalAlpha = a;
        c.drawImage(pic, x - r, y - r, r * 2, r * 2);
        c.globalAlpha = 1;
      },
      /** The same thing again and again along the strip. */
      along(gap, draw, from = 0.5) { const count = max(1, Math.round(W / gap)); for (let n = 0; n < count; n += 1) draw(((n + from) / count) * W, n, count); },
      hills(y, high, tone, turn = 0, wave = 90) { c.fillStyle = tone; c.beginPath(); c.moveTo(0, 100); for (let x = 0; x <= W + 6; x += 6) c.lineTo(x, y + sin(x / wave + turn) * high + sin(x / (wave * 0.37) + turn * 2) * high * 0.35); c.lineTo(W, 100); c.fill(); },
      stars(count, y = 60) { for (let n = 0; n < count; n += 1) { c.fillStyle = `rgba(255,255,255,${0.25 + b.rnd() * 0.5})`; oval(c, b.rnd() * W, b.rnd() * y, 0.3 + b.rnd() * 0.5); } },
      /** Hanging strings between points at the top. `each` gets every place on them. */
      swags(span, drop, y, gap, each) { b.along(span, (_x, n, count) => { const wide = W / count; const steps = max(2, Math.round(wide / gap)); for (let s = 0; s < steps; s += 1) { const q = s / steps; each((n + q) * wide, y + 4 * drop * q * (1 - q), n * steps + s); } }); },
      wire(span, drop, y, tone, wide = 0.5) { c.strokeStyle = tone; c.lineWidth = wide; b.along(span, (_x, n, count) => { const w = W / count; c.beginPath(); c.moveTo(n * w, y); c.quadraticCurveTo((n + 0.5) * w, y + drop * 2, (n + 1) * w, y); c.stroke(); }); },
      garland(tones, span = 62, drop = 7, y = 1) { b.swags(span, drop, y, 4.6, (x, at, n) => b.put("marigold", tones[floor(n / 3) % tones.length], x, at, 3.1)); },
      bunting(span = 90, drop = 6, y = 2, size = 8) { b.wire(span, drop, y, "rgba(255,255,255,.55)"); b.swags(span, drop, y, size * 1.25, (x, at, n) => { c.fillStyle = b.k(n); poly(c, [[x - size / 2, at], [x + size / 2, at], [x, at + size * 1.15]]); }); },
      lights(t, span = 80, drop = 7, y = 1) { b.swags(span, drop, y, 11, (x, at, n) => { b.glow(x, at + 4, 7, b.k(n), 0.25 + 0.4 * breath(t, 4 + (n % 3), n * 2.1)); b.put("bulb", b.k(n), x, at + 3, 2.6); }); },
      flame(x, y, size, t, n = 0) {
        const lean = sin(t * 2.1 + n * 1.7) * 0.12 + sin(t * 3.3 + n) * 0.06;
        const high = size * (1 + 0.08 * sin(t * 2.7 + n * 2.3));
        b.glow(x, y - high * 0.5, size * 2.6, "#ffb347", 0.5 + 0.08 * sin(t * 1.9 + n));
        for (const [much, tone] of [[1, "#ff9d2e"], [0.62, "#ffd76a"], [0.32, "#fff6d8"]]) {
          const h = high * much; const w = h * 0.36; c.fillStyle = tone;
          c.beginPath(); c.moveTo(x + lean * h, y - h); c.bezierCurveTo(x + w * 1.1, y - h * 0.45, x + w, y, x, y); c.bezierCurveTo(x - w, y, x - w * 1.1, y - h * 0.45, x + lean * h, y - h); c.fill();
        }
      },
      bowl(x, y, size, tone) { c.fillStyle = tone; c.beginPath(); c.moveTo(x - size, y); c.quadraticCurveTo(x, y + size * 0.28, x + size, y); c.quadraticCurveTo(x + size * 0.62, y + size * 0.85, x, y + size * 0.85); c.quadraticCurveTo(x - size * 0.62, y + size * 0.85, x - size, y); c.fill(); c.fillStyle = lighter(tone, 0.4); for (const q of [-0.45, -0.15, 0.15, 0.45]) oval(c, x + q * size, y + size * (0.42 - abs(q) * 0.12), size * 0.07); },
      pine(x, y, size, tone, snow = "") { c.fillStyle = "#3d2a1d"; c.fillRect(x - size * 0.05, y - size * 0.12, size * 0.1, size * 0.14); for (let n = 0; n < 3; n += 1) { const top = y - size + n * size * 0.24; const w = size * (0.2 + n * 0.1); const low = top + size * 0.4; c.fillStyle = tone; poly(c, [[x, top], [x + w, low], [x - w, low]]); if (snow) { c.fillStyle = snow; poly(c, [[x, top], [x + w * 0.42, top + size * 0.17], [x, top + size * 0.12], [x - w * 0.42, top + size * 0.17]]); } } },
      tree(x, y, size, tone) { c.strokeStyle = "#3a271c"; c.lineCap = "round"; line(c, [[x, y], [x, y - size * 0.5]], size * 0.07); for (const [dx, dy, r] of [[0, -0.72, 0.28], [-0.22, -0.55, 0.22], [0.22, -0.56, 0.22]]) { c.fillStyle = dx > 0 ? darker(tone, 0.12) : tone; oval(c, x + dx * size, y + dy * size, r * size); } },
      palm(x, y, size, lean = 0) { c.strokeStyle = "#0b2a22"; c.lineCap = "round"; c.lineWidth = size * 0.045; c.beginPath(); c.moveTo(x, y); c.quadraticCurveTo(x + lean * 0.2, y - size * 0.6, x + lean, y - size); c.stroke(); for (let n = 0; n < 7; n += 1) { const a = PI + (n / 6) * PI; c.lineWidth = size * 0.035; c.beginPath(); c.moveTo(x + lean, y - size); c.quadraticCurveTo(x + lean + cos(a) * size * 0.3, y - size + sin(a) * size * 0.32 - size * 0.05, x + lean + cos(a) * size * 0.46, y - size + size * 0.16 + sin(a) * size * 0.2); c.stroke(); } },
      cloud(x, y, size, tone) { c.fillStyle = tone; for (const [dx, dy, r] of [[-0.8, 0.12, 0.42], [-0.25, -0.12, 0.6], [0.4, -0.02, 0.5], [0.92, 0.16, 0.36]]) oval(c, x + dx * size, y + dy * size, r * size, r * size * 0.72); },
      branch(x, y, size, side, tone, flowers) { c.save(); c.translate(x, y); c.scale(side, 1); c.strokeStyle = tone; c.lineCap = "round"; const twigs = [[[0, 0], [28, 9], [62, 8]], [[22, 8], [36, 20], [52, 24]], [[38, 9.5], [54, 1], [70, 0]]]; twigs.forEach((pts, n) => line(c, pts.map(([a, d]) => [(a * size) / 60, (d * size) / 60]), size * (n ? 0.022 : 0.036))); c.restore(); for (let n = 0; n < 17; n += 1) { const twig = twigs[n % 3]; const q = b.rnd() * 1.7 + 0.3; const s = min(1, floor(q)); const f = q - s; const at = twig[s].map((v, i) => v + ((twig[s + 1] || twig[s])[i] - v) * min(f, 1)); b.put("flower", flowers[n % flowers.length], x + (side * at[0] * size) / 60, y + (at[1] * size) / 60 + (b.rnd() - 0.5) * 4, 2.6 + b.rnd() * 1.6, b.rnd() * 6); } },
      /** Things that fly through the strip, each on a way of its own. */
      flying({ shapes, count, size = [1.4, 2.6], move = "fall", speed = 6, tones = colours, a = 0.95, wide = 0, spin = 0.5, flat = false, top = -8, low = 108 }, t) {
        const total = Math.round((count * W) / 400);
        const high = low - top;
        for (let n = 0; n < total; n += 1) {
          const r = keep(`way${n}${move}`, () => { const q = chance(seed * 31 + n * 97 + move.length); return Array.from({ length: 8 }, q); });
          const fast = speed * (0.65 + r[0] * 0.7);
          const s = size[0] + (size[1] - size[0]) * r[1];
          const swing = sin(t * (0.4 + r[2] * 0.5) + r[3] * TAU);
          let x = r[4] * W + swing * (move === "rain" ? 0 : 5);
          let y = top + r[5] * high;
          if (move === "fall" || move === "rain") y = top + ((r[5] * high + fast * t) % high);
          if (move === "rise") y = low - ((r[5] * high + fast * t) % high);
          if (move === "cross") { x = ((r[4] * (W + 30) + fast * t) % (W + 30)) - 15; y = top + r[5] * high + swing * 3; }
          if (move === "float") y += sin(t * 0.45 + r[6] * TAU) * 5;
          if (wide) x = (x + wide * t * (0.7 + r[0] * 0.5)) % (W + 20);
          const turn = move === "rise" || move === "cross" || move === "float" ? swing * 0.16 : r[6] * TAU + t * spin * (r[7] - 0.5) * 2;
          b.put(shapes[n % shapes.length], tones[n % tones.length], x, y, s, turn, flat ? cos(t * (0.8 + r[2]) + r[3] * 6) : 1, a);
        }
      },
      /** A flower of light that opens, stays a moment and goes. One after the other, never fast. */
      blossoms(t, count, y = [12, 48], tones = colours) {
        for (let n = 0; n < count; n += 1) {
          const long = 8 + (n % 3) * 1.5;
          const now = t / long + n / count + 0.13 * n;
          const q = now % 1;
          const r = chance(seed + n * 7 + floor(now) * 131);
          const [x, high, size] = [W * ((n + 0.2 + r() * 0.6) / count), y[0] + r() * (y[1] - y[0]), 13 + r() * 9];
          const open = 1 - (1 - min(1, q * 2.2)) ** 3;
          const a = min(1, q * 5) * max(0, min(1, (0.95 - q) * 2.4));
          if (a <= 0.02) continue;
          c.fillStyle = clear(tones[(n + floor(now)) % tones.length], a * 0.85);
          for (const [rays, far] of [[14, 1], [10, 0.66], [6, 0.34]]) for (let s = 0; s < rays; s += 1) { const w = (s / rays) * TAU + far; oval(c, x + cos(w) * size * far * open, high + sin(w) * size * far * open + q * q * 7, 0.75 - q * 0.3); }
        }
      },
      hanging(shape, t, { gap = 70, size = [6, 9], drop = [12, 26], tones = colours, light = "" } = {}) {
        b.along(gap, (x, n) => {
          const r = chance(seed + n * 13);
          const [s, d] = [size[0] + r() * (size[1] - size[0]), drop[0] + r() * (drop[1] - drop[0])];
          const a = sin(t * 0.7 + n * 1.9) * 0.07;
          const [px, py] = [x + sin(a) * (d + s), cos(a) * (d + s)];
          c.strokeStyle = "rgba(255,255,255,.4)"; line(c, [[x, 0], [x + sin(a) * d, cos(a) * d]], 0.4);
          if (light) b.glow(px, py, s * 2.5, light, 0.45 + 0.15 * breath(t, 5, n));
          b.put(shape, tones[n % tones.length], px, py, s, -a);
        });
      },
      houses(tone, windows, y = 100, tall = [14, 30]) { for (let x = 0; x < W;) { const w = 9 + b.rnd() * 13; const h = tall[0] + b.rnd() * (tall[1] - tall[0]); c.fillStyle = tone; c.fillRect(x, y - h, w + 0.6, h); if (windows) { c.fillStyle = windows; for (let i = 2; i < w - 2; i += 3.4) for (let j = 3; j < h - 2; j += 4.4) if (b.rnd() < 0.42) c.fillRect(x + i, y - h + j, 1.4, 2); } x += w; } },
      water(t, y, tone, shine) { c.fillStyle = tone; c.fillRect(0, y, W, 100 - y); c.strokeStyle = shine; c.lineCap = "round"; for (let n = 0; n < W / 13; n += 1) { const r = chance(n * 71 + 5); const [x, d] = [r() * W, y + 3 + r() * (94 - y)]; const w = 3 + r() * 6 + sin(t * 0.9 + n) * 1.5; line(c, [[x - w, d], [x + w, d]], 0.45); } },
      gear(x, y, r, turn, tone) { c.save(); c.translate(x, y); c.rotate(turn); c.fillStyle = tone; for (let n = 0; n < 8; n += 1) { c.save(); c.rotate((n * PI) / 4); c.fillRect(-r * 0.17, -r * 1.22, r * 0.34, r * 0.5); c.restore(); } c.beginPath(); c.arc(0, 0, r, 0, TAU); c.arc(0, 0, r * 0.42, 0, TAU, true); c.fill(); c.restore(); },
      drum(x, y, size, tone, beat) { c.save(); c.translate(x, y + beat); c.fillStyle = tone; c.beginPath(); c.moveTo(-size, -size * 0.5); c.bezierCurveTo(-size * 0.5, -size * 0.85, size * 0.5, -size * 0.85, size, -size * 0.5); c.lineTo(size, size * 0.5); c.bezierCurveTo(size * 0.5, size * 0.85, -size * 0.5, size * 0.85, -size, size * 0.5); c.fill(); c.strokeStyle = "#f4e3bd"; line(c, Array.from({ length: 7 }, (_, n) => [-size + (n * size) / 3, (n % 2 ? 1 : -1) * size * 0.55]), 0.6); c.fillStyle = "#f4e3bd"; oval(c, -size, 0, size * 0.2, size * 0.52); c.fillStyle = "#e3cfa2"; oval(c, size, 0, size * 0.2, size * 0.52); c.restore(); },
      candle(x, y, w, h, tone, t, n) { c.fillStyle = tone; round(c, x - w / 2, y - h, w, h, w * 0.2); c.fillStyle = "rgba(255,255,255,.3)"; c.fillRect(x - w * 0.3, y - h + 1, w * 0.18, h - 2); b.flame(x, y - h, w * 1.9, t, n); },
    };
    return b;
  }

  // ---- the scenes: a name, its kind, its own colours, what stands still, what moves, and what flies behind the page -------------------------------------------
  const WARM = ["#ff9f1c", "#ffd23f", "#ee4266", "#ff7b54"];
  const BRIGHT = ["#ff5d73", "#ffb627", "#38c793", "#4aa8ff", "#b483ff"];
  const FLOWERS = ["#ff9f1c", "#ffc93c"];
  const S = {};
  const scene = (key, label, kind, colours, still, move, behind) => { S[key] = { label, kind, colours, still, move, behind }; };

  scene("diwali", "Festival of lights: oil lamps, marigolds and rangoli", "festival", WARM, (b) => {
    b.sky("#140a30", "#2f1240", "#54203c"); b.stars(40, 45);
    b.along(68, (x, n) => { for (let r = 5; r > 0; r -= 1) { b.c.fillStyle = [b.k(n), "#8e44ad", b.k(n + 1), "#1f9e8f", "#ffe8b0"][r - 1]; b.c.beginPath(); for (let s = 0; s <= 40; s += 1) { const a = PI + (s / 40) * PI; const far = r * 4.4 * (1 + 0.1 * cos(a * 10)); b.c.lineTo(x + cos(a) * far, 100 + sin(a) * far); } b.c.fill(); } });
    b.garland(FLOWERS); b.along(68, (x, n) => b.bowl(x, 86, 7.5, n % 2 ? "#a8492a" : "#b9572f"), 0);
  }, (b, t) => { b.along(68, (x, n) => b.flame(x, 88, 12, t, n), 0); b.flying({ shapes: ["dot"], count: 26, size: [0.4, 0.9], move: "rise", speed: 5, tones: ["#ffd98a", "#ffb84d"], a: 0.75 }, t); }, { shapes: ["lamp", "dot"], move: "rise", count: 16, size: [1.2, 3.2] });

  scene("holi", "Festival of colours: powder in the air", "festival", ["#ff3d81", "#ffc300", "#19c37d", "#2d9cff", "#a55eea", "#ff7a2f"], (b) => {
    b.sky("#241247", "#3b1a5c", "#51225f");
    b.along(54, (x, n) => { b.c.fillStyle = b.k(n); b.c.beginPath(); b.c.moveTo(x - 9, 88); b.c.quadraticCurveTo(x, 68, x + 9, 88); b.c.fill(); b.bowl(x, 87, 11, "#8a4b2f"); });
    for (let n = 0; n < b.W / 5; n += 1) { b.c.fillStyle = clear(b.k(n), 0.7); oval(b.c, b.rnd() * b.W, b.rnd() * 92, 0.4 + b.rnd() * 1.3); }
  }, (b, t) => {
    b.along(48, (x, n) => { const q = (t / 11 + n * 0.37) % 1; const a = sin(q * PI); const r = 14 + q * 26; b.glow(x + sin(n * 3) * 9, 66 - q * 34, r, b.k(n * 2 + 1), a * 0.8); b.glow(x + 11 + q * 9, 58 - q * 24, r * 0.7, b.k(n * 2 + 4), a * 0.7); });
    b.flying({ shapes: ["dot"], count: 44, size: [0.5, 1.3], move: "rise", speed: 5, a: 0.9 }, t);
  }, { shapes: ["dot"], move: "float", count: 34, size: [1, 5] });

  scene("kites", "Kites over the roofs: Uttarayan, Makar Sankranti", "festival", ["#ff4d5e", "#ffc21a", "#26c281", "#ff7f2a", "#c56cf0", "#f5f0e6"], (b) => {
    b.sky("#0f4479", "#1c639b", "#2c719c"); for (let n = 0; n < b.W / 130 + 1; n += 1) b.cloud(b.rnd() * b.W, 18 + b.rnd() * 22, 11 + b.rnd() * 7, "rgba(255,255,255,.13)"); b.houses("#15324b", "#e8b45a88", 100, [8, 19]);
  }, (b, t) => {
    b.along(74, (x, n) => { const r = chance(n * 17 + 3); const kx = x + sin(t * 0.5 + n * 2) * 9; const ky = 24 + r() * 26 + sin(t * 0.8 + n) * 5; const s = 8 + r() * 4; const lean = sin(t * 0.6 + n * 2) * 0.25; b.c.strokeStyle = "rgba(255,255,255,.4)"; b.c.lineWidth = 0.3; b.c.beginPath(); b.c.moveTo(kx, ky); b.c.quadraticCurveTo(kx - 14, ky + 34, x - 34, 88); b.c.stroke(); b.put("kite", b.k(n), kx, ky, s, lean); });
  }, { shapes: ["kite"], move: "rise", count: 9, size: [3, 7] });

  scene("dance", "Nights of dance: Navratri, Garba and Durga Puja", "festival", ["#ffb627", "#ff4f79", "#33c6a5", "#ff7b2e", "#8f6bff"], (b) => {
    b.sky("#3b0a2a", "#5c1236", "#701d33"); b.along(13, (x, n) => { b.c.fillStyle = b.k(n); poly(b.c, [[x - 6.4, 0], [x + 6.4, 0], [x, 11]]); b.c.fillStyle = "#f2f6ff"; oval(b.c, x, 4, 1.4); }); b.c.fillStyle = "#f3c34a"; b.c.fillRect(0, 0, b.W, 1.6);
    b.along(96, (x) => { b.c.fillStyle = "#a5502b"; b.c.beginPath(); b.c.ellipse(x, 82, 14, 15, 0, 0, TAU); b.c.fill(); b.c.fillStyle = "#c0643a"; round(b.c, x - 8, 64, 16, 5, 2); });
  }, (b, t) => {
    b.along(96, (x, n) => { b.glow(x, 82, 32, "#ffb347", 0.5 + 0.12 * breath(t, 4, n)); for (let r = 0; r < 3; r += 1) for (let s = 0; s < 7; s += 1) { const a = (s / 7) * TAU + t * 0.35 + r * 0.4; if (cos(a) > -0.15) { b.c.fillStyle = `rgba(255,232,160,${0.25 + 0.75 * max(0, cos(a))})`; oval(b.c, x + sin(a) * (12.5 - abs(r - 1) * 2.4), 75 + r * 6.6, 1.15, 1.5); } } b.flame(x, 64, 7, t, n); });
    b.along(96, (x, n) => { const hit = (1 - abs(sin(t * 0.9 + n))) * 0.55; for (const side of [-1, 1]) { b.c.save(); b.c.translate(x + side * 7, 80); b.c.rotate(side * (0.25 + hit)); round2(b, b.k(n + (side > 0 ? 1 : 3))); b.c.restore(); } }, 0);
  }, { shapes: ["marigold", "dot"], move: "fall", count: 14, size: [1.4, 3] });
  function round2(b, tone) { b.c.fillStyle = tone; round(b.c, -1.3, -26, 2.6, 34, 1.3); b.c.fillStyle = "#ffe8b0"; for (const y of [-22, -14, -6, 2]) b.c.fillRect(-1.3, y, 2.6, 1.6); }

  scene("drums", "Drums, bells and sweets: Ganesh Chaturthi", "festival", ["#ff8c1a", "#ffd23f", "#e63950", "#ff5f3c"], (b) => {
    b.sky("#4a1413", "#6b2417", "#7d3a16"); b.garland(["#ff8c1a", "#ffd23f", "#ff8c1a", "#fff3dc"], 70, 8);
    b.along(118, (x) => { b.c.fillStyle = "#cfa64a"; b.c.beginPath(); b.c.ellipse(x, 93, 23, 4.4, 0, 0, TAU); b.c.fill(); for (const [dx, dy] of [[-12, 0], [0, 0], [12, 0], [-6, -9], [6, -9]]) { const [px, py] = [x + dx, 92 + dy]; b.c.fillStyle = "#f7ead0"; b.c.beginPath(); b.c.moveTo(px, py - 12); b.c.bezierCurveTo(px + 2, py - 7, px + 6.6, py - 6, px + 6, py - 1); b.c.quadraticCurveTo(px, py + 2, px - 6, py - 1); b.c.bezierCurveTo(px - 6.6, py - 6, px - 2, py - 7, px, py - 12); b.c.fill(); b.c.strokeStyle = "rgba(150,110,60,.55)"; for (const q of [-3, 0, 3]) line(b.c, [[px + q * 0.25, py - 9], [px + q, py - 0.6]], 0.4); } });
  }, (b, t) => {
    b.along(118, (x, n) => { b.drum(x, 78, 13, n % 2 ? "#b8322f" : "#c65a1e", -abs(sin(t * 1.4 + n)) * 2.2); }, 0);
    b.along(118, (x, n) => { const a = sin(t * 0.8 + n * 1.3) * 0.13; b.c.save(); b.c.translate(x, 0); b.c.rotate(a); b.c.strokeStyle = "#e9c46a"; line(b.c, [[0, 0], [0, 20]], 0.5); b.c.fillStyle = "#e0a92e"; b.c.beginPath(); b.c.moveTo(0, 19); b.c.bezierCurveTo(6, 20, 5, 30, 8.5, 34); b.c.lineTo(-8.5, 34); b.c.bezierCurveTo(-5, 30, -6, 20, 0, 19); b.c.fill(); oval(b.c, 0, 35.4, 1.8); b.c.restore(); }, 0.5);
    b.flying({ shapes: ["petal"], count: 26, size: [1, 2], speed: 6, tones: ["#ff5470", "#ff9f1c", "#ffd23f"] }, t);
  }, { shapes: ["petal", "marigold"], move: "fall", count: 18, size: [1.4, 3] });

  scene("feathers", "Hanging pots, a flute and peacock feathers: Janmashtami", "festival", ["#d9793b", "#e9a13b", "#c2572e"], (b) => {
    b.sky("#081a3d", "#0f2c5c", "#1b4a63"); b.stars(60, 60); b.c.strokeStyle = "#e6d3a3"; line(b.c, [[0, 7], [b.W, 7]], 0.8); b.along(9, (x) => b.put("leaf", "#3e9b55", x, 11, 3.4, PI)); b.hills(90, 3, "#0c2a33", 1);
    b.along(150, (x) => { b.c.save(); b.c.translate(x + 40, 86); b.c.rotate(-0.16); b.c.fillStyle = "#c98f3d"; round(b.c, -24, -2, 48, 4, 2); b.c.fillStyle = "#6b431a"; for (let n = 0; n < 6; n += 1) oval(b.c, -10 + n * 5, 0, 0.9); b.c.fillStyle = "#e6c06a"; b.c.fillRect(-18, -2, 2, 4); b.c.fillRect(20, -2, 2, 4); b.c.restore(); });
  }, (b, t) => {
    b.along(75, (x, n) => { const a = sin(t * 0.75 + n * 1.7) * 0.1; b.c.save(); b.c.translate(x, 7); b.c.rotate(a); b.c.strokeStyle = "#e6d3a3"; line(b.c, [[0, 0], [-7, 22]], 0.5); line(b.c, [[0, 0], [7, 22]], 0.5); b.c.fillStyle = b.k(n); oval(b.c, 0, 33, 12, 11); b.c.fillStyle = lighter(b.k(n), 0.2); round(b.c, -7.5, 20, 15, 4, 2); b.c.fillStyle = "#fffaf0"; oval(b.c, 0, 20, 6.6, 2.4); b.c.fillStyle = "#fff0cf"; for (const q of [-7, -2.4, 2.4, 7]) oval(b.c, q, 33, 1.1); b.c.restore(); });
    b.along(150, (x, n) => { for (const q of [-1, 0, 1]) b.put("feather", "#000000", x + q * 8, 74 + abs(q) * 3, 15, q * 0.32 + sin(t * 0.7 + n + q) * 0.06); }, 0.12);
  }, { shapes: ["feather"], move: "fall", count: 8, size: [3, 6], spin: 0.25 });

  scene("boats", "Flower carpets and long boats: Onam", "festival", ["#ffb627", "#ff5d5d", "#fff1d0", "#ff8c2e", "#b04ad8"], (b) => {
    b.sky("#0d3b36", "#14564b", "#1c6656"); b.along(130, (x, n) => { b.palm(x, 62, 44 + (n % 2) * 8, 6); b.palm(x + 12, 62, 34, -5); }, 0.8); b.hills(60, 3, "#0d3a2f", 2);
  }, (b, t) => {
    b.water(t, 62, "#0f4a55", "rgba(190,235,230,.3)");
    const x = ((t * 7) % (b.W + 170)) - 120; const y = 74 + sin(t * 1.1) * 0.7; b.c.fillStyle = "#2a1712"; b.c.beginPath(); b.c.moveTo(x - 54, y - 22); b.c.quadraticCurveTo(x - 46, y + 1, x, y + 1); b.c.quadraticCurveTo(x + 42, y + 1, x + 54, y - 9); b.c.quadraticCurveTo(x + 42, y + 8, x, y + 8); b.c.quadraticCurveTo(x - 52, y + 9, x - 54, y - 22); b.c.fill(); b.c.fillStyle = "#e9b949"; oval(b.c, x - 53, y - 17, 1.6, 3);
    for (let n = 0; n < 9; n += 1) { const px = x - 34 + n * 8.4; const pull = sin(t * 1.6) * 3.4; b.c.fillStyle = "#fff4e0"; oval(b.c, px, y - 3, 2.2, 3.6); b.c.fillStyle = "#6b3d28"; oval(b.c, px, y - 8, 1.7); b.c.strokeStyle = "#c99a57"; line(b.c, [[px + 1, y - 4], [px + 4 + pull, y + 12]], 0.7); }
    b.along(112, (cx, n) => { const rings = [["#7b2d8e", 21], [b.k(0), 18], [b.k(1), 14.6], [b.k(2), 11], [b.k(3), 7.6], ["#fff1d0", 3.8]]; for (const [tone, r] of rings) { b.c.fillStyle = tone; b.c.beginPath(); for (let s = 0; s <= 48; s += 1) { const a = PI + (s / 48) * PI; const far = r * (1 + 0.07 * cos(a * 12 + n)); b.c.lineTo(cx + cos(a) * far * 1.5, 101 + sin(a) * far * 0.72); } b.c.fill(); } });
    b.flying({ shapes: ["petal"], count: 14, size: [1, 1.8], speed: 4 }, t);
  }, { shapes: ["petal", "marigold"], move: "fall", count: 16, size: [1.4, 3] });

  scene("moon", "Crescent moon and lanterns: Ramadan and Eid", "festival", ["#e8b84a", "#48b6a3", "#c9724a", "#7f9cf0"], (b) => {
    b.sky("#0a1236", "#14265a", "#24406b"); b.stars(80, 70);
    const x = b.W * 0.8; b.glow(x, 32, 40, "#ffe9b0", 0.45); const g = newCanvas(200, 200); const q = g.getContext("2d"); q.fillStyle = "#ffe9b0"; q.beginPath(); q.arc(100, 100, 88, 0, TAU); q.fill(); q.globalCompositeOperation = "destination-out"; q.beginPath(); q.arc(134, 82, 76, 0, TAU); q.fill(); b.c.drawImage(g, x - 18, 14, 36, 36);
    b.c.fillStyle = "#091531"; b.c.fillRect(0, 93, b.W, 7);
    b.along(120, (m) => { b.c.fillStyle = "#091531"; b.c.beginPath(); b.c.moveTo(m - 15, 94); b.c.bezierCurveTo(m - 19, 80, m - 5, 76, m, 66); b.c.bezierCurveTo(m + 5, 76, m + 19, 80, m + 15, 94); b.c.fill(); b.c.fillRect(m - 34, 84, 68, 16); for (const s of [-38, 38]) { b.c.fillRect(m + s - 2, 62, 4, 38); poly(b.c, [[m + s - 3, 62], [m + s + 3, 62], [m + s, 52]]); } b.c.fillStyle = "#f6cf7a"; for (const s of [-26, -13, 0, 13, 26]) { b.c.beginPath(); b.c.moveTo(m + s - 2.6, 97); b.c.lineTo(m + s - 2.6, 91.5); b.c.quadraticCurveTo(m + s, 86, m + s + 2.6, 91.5); b.c.lineTo(m + s + 2.6, 97); b.c.fill(); } }, 0.35);
  }, (b, t) => {
    b.along(56, (x, n) => { if (abs(x - b.W * 0.8) < 25) return; const r = chance(n * 23 + 9); const d = 8 + r() * 22; const s = 5.4 + r() * 2.4; const a = sin(t * 0.7 + n * 1.7) * 0.08; b.c.save(); b.c.translate(x, 0); b.c.rotate(a); b.c.strokeStyle = "rgba(255,233,176,.55)"; line(b.c, [[0, 0], [0, d]], 0.4); b.glow(0, d + s * 1.6, s * 3, "#ffcf6b", 0.45 + 0.15 * breath(t, 5, n)); const k = b.k(n); b.c.fillStyle = k; b.c.beginPath(); b.c.moveTo(0, d); b.c.quadraticCurveTo(s * 0.9, d + s * 0.4, s, d + s); b.c.lineTo(-s, d + s); b.c.quadraticCurveTo(-s * 0.9, d + s * 0.4, 0, d); b.c.fill(); b.c.fillStyle = "#ffe2a0"; poly(b.c, [[-s * 0.82, d + s], [s * 0.82, d + s], [s * 0.6, d + s * 2.5], [-s * 0.6, d + s * 2.5]]); b.c.strokeStyle = k; for (const q of [-0.82, -0.28, 0.28, 0.82]) line(b.c, [[q * s, d + s], [q * s * 0.73, d + s * 2.5]], 0.8); b.c.fillStyle = k; round(b.c, -s * 0.72, d + s * 2.45, s * 1.44, s * 0.4, 0.6); b.c.restore(); });
  }, { shapes: ["star", "dot"], move: "float", count: 26, size: [0.7, 2], tones: ["#ffe9b0", "#ffffff"] });

  scene("christmas", "Fir trees, lights and snow: Christmas", "festival", ["#ff4d4d", "#ffd23f", "#3ddc84", "#4aa8ff", "#ff8ad4"], (b) => {
    b.sky("#071a30", "#0f3048", "#1a4a5c"); b.stars(50, 55); b.hills(80, 4, "#5f88a0", 0.5); b.along(40, (x, n) => b.pine(x, 90, 34 + ((n * 7) % 5) * 5, n % 2 ? "#0f4a38" : "#14593f", "#dfeaf0")); b.hills(90, 2.5, "#c3d6e2", 2.4);
  }, (b, t) => {
    b.along(40, (x, n) => { const s = 34 + ((n * 7) % 5) * 5; for (let r = 0; r < 3; r += 1) for (let q = 0; q <= r + 1; q += 1) { const [px, py] = [x + (q / (r + 1) - 0.5) * s * (0.26 + r * 0.17), 90 - s + s * (0.33 + r * 0.24)]; b.glow(px, py, 4.4, b.k(n + r + q), 0.3 + 0.5 * breath(t, 4 + ((q + r) % 3), q * 2 + r + n)); b.c.fillStyle = b.k(n + r + q); oval(b.c, px, py, 1.15); } b.put("star", "#ffe27a", x, 90 - s, 3); });
    b.lights(t, 96, 7); b.flying({ shapes: ["dot"], count: 90, size: [0.4, 1.1], speed: 7, tones: ["#ffffff"], a: 0.85 }, t);
  }, { shapes: ["snowflake", "dot"], move: "fall", count: 34, size: [0.8, 2.6], tones: ["#ffffff"] });

  scene("eggs", "Painted eggs and tulips: Easter", "festival", ["#ff8fb1", "#ffd166", "#7bdff2", "#b79cff", "#9be27a"], (b) => {
    b.sky("#1d4a63", "#2a6a6c", "#357a58"); b.cloud(b.W * 0.3, 20, 12, "rgba(255,255,255,.14)"); b.cloud(b.W * 0.85, 26, 14, "rgba(255,255,255,.12)"); b.hills(74, 5, "#28683f", 0.4); b.hills(86, 3, "#2f7d45", 2);
    b.along(58, (x, n) => { b.put("egg", b.k(n), x, 88, 9, 0.1); b.put("egg", b.k(n + 2), x + 13, 91, 7.4, -0.15); });
    b.c.strokeStyle = "#1f5a33"; b.c.lineCap = "round"; for (let n = 0; n < b.W / 2.4; n += 1) { const x = n * 2.4 + b.rnd() * 2; line(b.c, [[x, 101], [x + (b.rnd() - 0.5) * 3, 92 + b.rnd() * 4]], 0.7); }
  }, (b, t) => {
    b.along(58, (x, n) => { for (const q of [0, 1]) { const s = sin(t * 0.8 + n + q) * 1.2; const [px, py] = [x + q * 8, 74 - q * 5]; b.c.strokeStyle = "#3c9a50"; b.c.lineWidth = 0.9; b.c.beginPath(); b.c.moveTo(px, 98); b.c.quadraticCurveTo(px, 86, px + s, py); b.c.stroke(); b.c.fillStyle = b.k(n * 2 + q + 1); poly(b.c, [[px + s - 4, py - 7], [px + s - 2, py - 4], [px + s, py - 8], [px + s + 2, py - 4], [px + s + 4, py - 7], [px + s + 3.2, py + 1], [px + s, py + 3], [px + s - 3.2, py + 1]]); } }, 0);
    b.along(170, (x, n) => { const [px, py] = [x + sin(t * 0.35 + n * 2) * 38, 40 + sin(t * 0.7 + n) * 12]; const f = 0.55 + 0.45 * abs(sin(t * 1.5 + n)); b.c.fillStyle = b.k(n + 1); for (const s of [-1, 1]) { oval(b.c, px + s * 2.8 * f, py - 1.4, 3 * f, 2.8, s * 0.5); oval(b.c, px + s * 2.1 * f, py + 2, 2 * f, 1.9, -s * 0.4); } b.c.fillStyle = "#2b2230"; oval(b.c, px, py, 0.6, 3); });
  }, { shapes: ["petal", "flower"], move: "fall", count: 18, size: [1.2, 2.6] });

  scene("harvest", "Ripe fields in the evening sun: Vaisakhi, Pongal, Bihu, harvest festivals", "festival", ["#f4b63f", "#ffd772", "#e2912c"], (b) => {
    b.sky("#3f2145", "#7a3a38", "#a45a24"); b.glow(b.W * 0.78, 62, 58, "#ffcf6b", 0.8); b.c.fillStyle = "#ffdc8a"; oval(b.c, b.W * 0.78, 62, 12); b.hills(70, 4, "#5b3320", 0.8); b.hills(80, 3, "#8a5a1e", 2.2);
    b.along(150, (x) => { b.tree(x, 74, 24, "#4a3a1c"); }, 0.1);
  }, (b, t) => {
    b.along(5.4, (x, n) => { const s = sin(t * 0.8 + x * 0.045) * 2.6 + sin(n * 7) * 1.4; const y = 66 + ((n * 13) % 9); const k = b.k(n); b.c.strokeStyle = darker(k, 0.25); b.c.lineWidth = 0.7; b.c.beginPath(); b.c.moveTo(x, 101); b.c.quadraticCurveTo(x, y + 14, x + s, y); b.c.stroke();
      const ear = b.stamp(`ear${n % b.many}`, 6, 15, (q) => { q.fillStyle = k; for (let g = 0; g < 4; g += 1) for (const d of [-1, 1]) oval(q, 3 + d * 1.1, 4.4 + g * 2.7, 0.85, 1.7, d * 0.5); oval(q, 3, 2.2, 0.8, 1.8); }); b.c.drawImage(ear, x + s - 3, y - 4.4, 6, 15); });
    b.along(190, (x, n) => { const [px, py] = [((x + t * 6) % (b.W + 20)) - 10, 22 + n * 3 + sin(t * 0.6 + n) * 3]; const f = sin(t * 1.7 + n) * 2; b.c.strokeStyle = "rgba(40,20,20,.7)"; b.c.lineCap = "round"; line(b.c, [[px - 5, py - f], [px, py], [px + 5, py - f]], 0.8); });
  }, { shapes: ["leaf"], move: "fall", count: 14, size: [1.4, 3] });

  scene("river", "Lamps on the water: Guru Nanak Jayanti, Dev Deepavali, Loy Krathong", "festival", ["#ff9f1c", "#ffd23f", "#ff7bac"], (b) => {
    b.sky("#0a1030", "#1a1c4d", "#3b2a55"); b.stars(70, 45); b.c.fillStyle = "#ffeec4"; oval(b.c, b.W * 0.82, 22, 9); b.glow(b.W * 0.82, 22, 34, "#ffeec4", 0.4); b.houses("#0c1230", "#ffcf6b99", 56, [5, 16]);
  }, (b, t) => {
    b.water(t, 56, "#101a40", "rgba(255,214,140,.28)");
    b.along(34, (x, n) => { const r = chance(n * 41 + 3); const deep = r(); const [px, py, s] = [((x + t * (1.2 + deep * 1.6) + 20) % (b.W + 40)) - 20, 66 + deep * 26 + sin(t * 0.9 + n) * 0.9, 4 + deep * 3.6]; b.glow(px, py + s * 1.8, s * 2, "#ffb347", 0.4); b.c.fillStyle = "#2f7d4f"; oval(b.c, px, py + s * 0.5, s * 1.5, s * 0.42); b.put("lotus", b.k(n), px, py, s * 0.8); b.flame(px, py - s * 0.35, s * 1.05, t, n); });
  }, { shapes: ["lamp", "dot"], move: "rise", count: 14, size: [1.2, 3] });

  scene("lotus", "Lotus pond and soft light: Buddha Purnima, Vesak, Mahavir Jayanti", "festival", ["#ff9ec4", "#ffc9dc", "#f7f0ff", "#ffd28a"], (b) => {
    b.sky("#123248", "#1d4f5a", "#2b665b"); b.glow(b.W * 0.7, 30, 70, "#fff1c4", 0.35); b.hills(60, 4, "#17473f", 1.1);
  }, (b, t) => {
    b.water(t, 62, "#164a50", "rgba(200,240,230,.25)"); b.hanging("lantern", t, { gap: 90, size: [6, 8.5], drop: [5, 18], tones: ["#ffd28a", "#ff9ec4", "#a8d8ff"], light: "#ffdf9e" });
    b.along(46, (x, n) => { const r = chance(n * 37 + 1); const [y, s] = [78 + r() * 13 + sin(t * 0.7 + n) * 0.7, 7 + r() * 4]; b.c.fillStyle = "#2f8a5a"; oval(b.c, x - s * 1.3, y + s * 0.55, s * 1.05, s * 0.32); oval(b.c, x + s * 1.2, y + s * 0.7, s * 0.9, s * 0.28); b.put("lotus", b.k(n), x, y, s); });
  }, { shapes: ["petal"], move: "fall", count: 18, size: [1.2, 2.8], tones: ["#ff9ec4", "#ffc9dc"] });

  scene("candles", "Nine candles: Hanukkah", "festival", ["#8ec5ff", "#f4f1e6"], (b) => {
    b.sky("#0b1c46", "#16336b", "#24497c"); b.stars(60, 80); b.c.fillStyle = "#0a1735"; b.c.fillRect(0, 95, b.W, 5);
    b.along(230, (x) => { b.c.strokeStyle = "#d9b04c"; for (let n = 1; n < 5; n += 1) { b.c.lineWidth = 1.8; b.c.beginPath(); b.c.ellipse(x, 62, n * 11, n * 7.4, 0, 0, PI); b.c.stroke(); } b.c.fillStyle = "#d9b04c"; b.c.fillRect(x - 1.2, 50, 2.4, 45); round(b.c, x - 15, 93, 30, 4, 2); for (let n = -4; n < 5; n += 1) round(b.c, x + n * 11 - 2.6, n ? 60 : 49, 5.2, 2.6, 1); }, 0.72);
  }, (b, t) => { b.along(230, (x) => { for (let n = -4; n < 5; n += 1) b.candle(x + n * 11, n ? 60 : 49, 3.4, 15, b.k(abs(n)), t, n + 4); }, 0.72); b.flying({ shapes: ["dot"], count: 24, size: [0.4, 0.9], move: "float", tones: ["#cfe4ff", "#ffe9b0"], a: 0.7 }, t); }, { shapes: ["dot"], move: "float", count: 30, size: [0.8, 2.4], tones: ["#8ec5ff", "#f4f1e6"] });

  scene("lanterns", "Red lanterns and plum blossom: Lunar New Year", "festival", ["#e63946", "#ff5a4f", "#d62839"], (b) => {
    b.sky("#4a0d18", "#6e1420", "#7d1f22"); b.c.strokeStyle = "rgba(244,196,90,.3)"; for (let y = 0; y < 3; y += 1) b.along(24, (x) => { for (const r of [11, 7.4, 3.8]) { b.c.lineWidth = 0.6; b.c.beginPath(); b.c.arc(x + (y % 2) * 12, 104 - y * 7, r, PI, TAU); b.c.stroke(); } }); b.branch(b.W + 2, 40, 74, -1, "#2b1712", ["#ffb3c1", "#ffd6de", "#ff8fa3"]); if (b.W > 700) b.branch(b.W * 0.55, -4, 60, -1, "#2b1712", ["#ffb3c1", "#ffd6de"]);
  }, (b, t) => { b.hanging("lantern", t, { gap: 58, size: [7, 11], drop: [4, 22], light: "#ffb347" }); b.flying({ shapes: ["petal"], count: 26, size: [0.9, 1.8], speed: 5, tones: ["#ffb3c1", "#ffd6de"], wide: 3 }, t); }, { shapes: ["petal", "lantern"], move: "fall", count: 14, size: [1.4, 3.4], tones: ["#ffb3c1", "#e63946"] });

  scene("fullmoon", "Full moon and paper lanterns: Mid-Autumn Festival", "festival", ["#ffb14e", "#ff7e5f", "#ffd479", "#f59bb0"], (b) => {
    b.sky("#101a3f", "#23305f", "#4a3f63"); b.stars(50, 60); const x = b.W * 0.76; b.glow(x, 42, 66, "#fff0c2", 0.6); b.c.fillStyle = "#fbe7b2"; oval(b.c, x, 42, 24); b.c.fillStyle = "rgba(214,185,120,.4)"; for (const [dx, dy, r] of [[-8, -6, 5], [6, 4, 6.4], [-4, 11, 3.4], [11, -9, 3]]) oval(b.c, x + dx, 42 + dy, r); b.hills(84, 5, "#151b38", 0.9); b.hills(92, 3, "#0e1329", 2.8); b.branch(-2, 14, 60, 1, "#1b130f", ["#ffc65a", "#ffdf94"]);
  }, (b, t) => { b.along(52, (x, n) => { const r = chance(n * 19 + 7); const [px, py, s] = [x + sin(t * 0.3 + n) * 7, 24 + r() * 44 + sin(t * 0.5 + n * 2) * 4, 4 + r() * 4.4]; b.glow(px, py, s * 2.8, "#ffb347", 0.5 + 0.12 * breath(t, 5, n)); b.put("lantern", b.k(n), px, py, s, sin(t * 0.5 + n) * 0.08); }); }, { shapes: ["lantern"], move: "rise", count: 11, size: [2, 4.4] });

  scene("sprouts", "Green sprouts, hyacinths and goldfish: Nowruz", "festival", ["#a06cd5", "#ff7eb6", "#5fb0ff"], (b) => {
    b.sky("#14424a", "#1f5f58", "#2f7454"); b.glow(b.W * 0.65, 20, 60, "#fff3b8", 0.35); b.c.fillStyle = "#6d2f3f"; b.c.fillRect(0, 88, b.W, 12); b.c.fillStyle = "#e9b949"; b.c.fillRect(0, 88, b.W, 1.4); b.along(12, (x) => { b.c.fillStyle = "#e9b949"; poly(b.c, [[x - 3, 94.5], [x, 92], [x + 3, 94.5], [x, 97]]); });
    b.along(150, (x) => { b.c.fillStyle = "#f2efe4"; b.c.beginPath(); b.c.moveTo(x - 20, 78); b.c.quadraticCurveTo(x - 16, 89, x - 9, 89); b.c.lineTo(x + 9, 89); b.c.quadraticCurveTo(x + 16, 89, x + 20, 78); b.c.fill(); }, 0.62);
  }, (b, t) => {
    b.along(150, (x, n) => {
      b.c.lineCap = "round"; for (let s = 0; s < 34; s += 1) { const r = chance(s * 11 + n); const px = x - 16 + (s / 33) * 32; const h = 15 + r() * 9; b.c.strokeStyle = s % 3 ? "#5fc45a" : "#8be071"; b.c.lineWidth = 0.9; b.c.beginPath(); b.c.moveTo(px, 80); b.c.quadraticCurveTo(px, 80 - h * 0.6, px + sin(t * 0.8 + s * 0.3) * 1.6 + (r() - 0.5) * 3, 80 - h); b.c.stroke(); } b.c.fillStyle = "#d7263d"; b.c.fillRect(x - 17.4, 76, 34.8, 3);
      const f = x + 48; b.c.fillStyle = "rgba(190,230,255,.28)"; oval(b.c, f, 74, 15, 14.4); b.c.save(); b.c.beginPath(); b.c.ellipse(f, 74, 15, 14.4, 0, 0, TAU); b.c.clip(); b.c.fillStyle = "rgba(110,190,235,.45)"; b.c.fillRect(f - 16, 68, 32, 22); const a = t * 0.5 + n; const [gx, gy, way] = [f + sin(a) * 7.4, 77 + sin(a * 1.7) * 2.6, cos(a)]; b.c.fillStyle = "#ff7a2f"; oval(b.c, gx, gy, 3.6 * max(0.35, abs(way)), 2); const s = way > 0 ? -1 : 1; poly(b.c, [[gx + s * 2.8, gy], [gx + s * 6, gy - 2.4], [gx + s * 6, gy + 2.4]]); b.c.restore(); b.c.strokeStyle = "rgba(230,245,255,.6)"; b.c.lineWidth = 0.7; b.c.beginPath(); b.c.ellipse(f, 74, 15, 14.4, 0, 0, TAU); b.c.stroke();
      const h = x - 44; b.c.fillStyle = "#c8693d"; poly(b.c, [[h - 9, 77], [h + 9, 77], [h + 6.6, 89], [h - 6.6, 89]]); for (const q of [-1, 0, 1]) { const lean = q * 7 + sin(t * 0.7 + q + n) * 0.9; b.c.strokeStyle = "#4aa84f"; line(b.c, [[h + q * 2, 77], [h + lean, 57]], 1.1); b.c.fillStyle = b.k(n + q + 1); for (let g = 0; g < 7; g += 1) for (const s2 of [-1, 1]) oval(b.c, h + lean + s2 * 1.7 * (1 - g * 0.08), 63 - g * 2.7, 1.8, 1.5); }
    }, 0.62);
  }, { shapes: ["petal", "flower"], move: "fall", count: 16, size: [1.2, 2.6], tones: ["#ff7eb6", "#ffc4dd"] });

  scene("newyear", "Flowers of light over the town: New Year", "festival", ["#ffd23f", "#ff5d8f", "#4ad9d9", "#b28dff", "#ff9f1c"], (b) => { b.sky("#0a0a2a", "#171742", "#2b2358"); b.stars(60, 60); b.houses("#0d0d28", "#ffd98a99"); }, (b, t) => { b.blossoms(t, max(4, Math.round(b.W / 90))); b.flying({ shapes: ["confetti"], count: 34, size: [0.8, 1.6], speed: 7, flat: true }, t); }, { shapes: ["confetti", "star"], move: "fall", count: 26, size: [0.9, 2.2], flat: true });

  scene("national", "Bunting, balloons and birds in your colours: national days", "festival", ["#ff9933", "#f5f5f0", "#1f9d45"], (b) => { b.sky("#123b63", "#1c5480", "#2b6787"); b.cloud(b.W * 0.25, 40, 14, "rgba(255,255,255,.12)"); b.cloud(b.W * 0.9, 50, 13, "rgba(255,255,255,.12)"); b.houses("#143249", "#ffe0a066", 100, [7, 16]); b.bunting(88, 7, 1, 9); }, (b, t) => {
    b.flying({ shapes: ["balloon"], count: 17, size: [6, 9], move: "rise", speed: 5, top: 16, low: 122 }, t);
    b.along(160, (x, n) => { const [px, py] = [((x + t * 8) % (b.W + 20)) - 10, 34 + (n % 3) * 7 + sin(t * 0.7 + n) * 3]; const f = sin(t * 1.8 + n) * 2.6; b.c.fillStyle = "#f7fbff"; oval(b.c, px, py, 4, 1.4); poly(b.c, [[px - 1.6, py], [px + 1.6, py], [px - 1.4, py - 3 - f]]); poly(b.c, [[px - 3.4, py], [px - 6.4, py - 1.2], [px - 6.4, py + 1.2]]); });
  }, { shapes: ["balloon"], move: "rise", count: 10, size: [3, 6] });

  // seasons
  scene("winter", "Winter: snow over the hills", "season", ["#ffffff"], (b) => { b.sky("#14263f", "#2a4a68", "#46697f"); b.hills(66, 8, "#5d7f96", 0.3, 120); b.along(27, (x, n) => b.pine(x + ((n * 11) % 7), 84, 17 + ((n * 5) % 7) * 3, "#1d4450", "#d5e3ec")); b.hills(84, 3.4, "#b9cddb", 1.7); b.hills(93, 2, "#d5e2ea", 3); }, (b, t) => { b.flying({ shapes: ["dot"], count: 120, size: [0.4, 1.2], speed: 8, a: 0.85, wide: 2 }, t); b.flying({ shapes: ["snowflake"], count: 16, size: [1.6, 3], speed: 6, a: 0.9, spin: 0.4 }, t); }, { shapes: ["snowflake", "dot"], move: "fall", count: 38, size: [0.8, 2.6] });
  scene("spring", "Spring: branches in blossom", "season", ["#ffb7d0", "#ffd9e6", "#ff94b8"], (b) => { b.sky("#1b4560", "#2c6470", "#3d7a63"); b.hills(76, 6, "#2b6a4a", 1.4, 110); b.hills(88, 3, "#37804f", 0.2); b.along(110, (x, n) => { b.c.strokeStyle = "#3a271c"; line(b.c, [[x, 86], [x, 66]], 1.8); for (const [dx, dy, r] of [[0, -28, 9], [-8, -21, 7.4], [8, -22, 7.8]]) { b.c.fillStyle = clear(b.k(n + (dx > 0 ? 2 : 0)), 0.9); oval(b.c, x + dx, 84 + dy, r, r * 0.85); } }, 0.3); b.branch(b.W + 2, 12, 80, -1, "#2f2019", ["#ffb7d0", "#ffd9e6", "#ff94b8"]); }, (b, t) => { b.flying({ shapes: ["petal"], count: 46, size: [0.9, 1.9], speed: 5, wide: 5, spin: 1 }, t); }, { shapes: ["petal"], move: "fall", count: 26, size: [1.2, 2.6] });
  scene("summer", "Summer: sun, sea and sails", "season", ["#ff7f50", "#ffffff", "#ffd23f"], (b) => { b.sky("#11507e", "#1f6f97", "#2f7f95"); b.cloud(b.W * 0.35, 22, 11, "rgba(255,255,255,.16)"); }, (b, t) => {
    const x = b.W * 0.82; b.glow(x, 26, 48, "#ffe08a", 0.65); b.c.save(); b.c.translate(x, 26); b.c.rotate(t * 0.05); b.c.fillStyle = "rgba(255,214,102,.75)"; for (let n = 0; n < 12; n += 1) { b.c.rotate(TAU / 12); poly(b.c, [[-1.6, -14.4], [1.6, -14.4], [0, -21]]); } b.c.restore(); b.c.fillStyle = "#ffd766"; oval(b.c, x, 26, 12);
    b.water(t, 64, "#0f5673", "rgba(220,245,255,.3)"); b.along(180, (sx, n) => { const [px, py] = [((sx + t * 3.4) % (b.W + 40)) - 20, 70 + (n % 2) * 8 + sin(t * 0.9 + n) * 0.9]; b.c.fillStyle = "#f4f7fa"; poly(b.c, [[px, py - 24], [px, py - 3], [px + 13, py - 3]]); b.c.fillStyle = b.k(n); poly(b.c, [[px - 1.4, py - 19], [px - 1.4, py - 3], [px - 10, py - 3]]); b.c.fillStyle = "#5b2f1c"; poly(b.c, [[px - 13, py - 1.4], [px + 15, py - 1.4], [px + 9, py + 4], [px - 8, py + 4]]); }); for (let w = 0; w < 2; w += 1) { b.c.fillStyle = w ? "#cfa96b" : "#1a6c86"; b.c.beginPath(); b.c.moveTo(0, 100); for (let q = 0; q <= b.W + 5; q += 5) b.c.lineTo(q, 87 + w * 6 + sin(q / 21 + t * (0.7 - w * 0.4) + w) * 1.7); b.c.lineTo(b.W, 100); b.c.fill(); }
  }, { shapes: ["dot"], move: "float", count: 22, size: [1, 3.4], tones: ["#ffd766", "#fff1c0"] });
  scene("monsoon", "Rainy season: showers, green hills and umbrellas", "season", ["#ff5d5d", "#ffc23c", "#4aa8ff", "#b483ff"], (b) => { b.sky("#16283a", "#23404a", "#2f564c"); b.hills(66, 7, "#1f5a40", 0.9, 130); b.hills(80, 4, "#287049", 2.3); for (let n = 0; n < b.W / 60 + 1; n += 1) b.cloud(n * 60 + b.rnd() * 30, 4 + b.rnd() * 9, 17 + b.rnd() * 6, n % 2 ? "#33475a" : "#3d5266"); b.c.fillStyle = "#31464f"; b.c.fillRect(0, 91, b.W, 9); }, (b, t) => {
    b.c.strokeStyle = "rgba(190,220,240,.45)"; b.c.lineCap = "round"; b.c.lineWidth = 0.45; b.c.beginPath(); for (let n = 0; n < b.W / 4; n += 1) { const r = chance(n * 53 + 11); const fast = 62 + r() * 24; const [x0, at, long] = [r() * (b.W + 30), r() * 84, 4 + r() * 4]; const y = 12 + ((at + fast * t) % 84); const x = x0 - (y - 12) * 0.2; b.c.moveTo(x, y); b.c.lineTo(x - long * 0.2, y + long); } b.c.stroke();
    b.along(34, (x, n) => { const q = (t * 0.55 + n * 0.37) % 1; b.c.strokeStyle = `rgba(200,225,240,${0.5 * (1 - q)})`; b.c.lineWidth = 0.4; b.c.beginPath(); b.c.ellipse(x + (n % 3) * 7, 95 + (n % 2) * 2, 1 + q * 6, 0.4 + q * 1.5, 0, 0, TAU); b.c.stroke(); });
    b.along(96, (sx, n) => { const px = ((sx + t * (3 + (n % 3))) % (b.W + 40)) - 20; const py = 72 + abs(sin(t * 1.9 + n)) * -1; b.c.strokeStyle = "#1b2833"; line(b.c, [[px, py - 13], [px, py + 8]], 0.8); b.c.fillStyle = "#22313d"; round(b.c, px - 4, py + 2, 8, 13, 3.4); oval(b.c, px, py - 1.6, 3); const step = sin(t * 2.4 + n) * 2.4; b.c.strokeStyle = "#1b2833"; line(b.c, [[px - 1.4, py + 14], [px - 1.4 + step, py + 21]], 1.5); line(b.c, [[px + 1.4, py + 14], [px + 1.4 - step, py + 21]], 1.5); const k = b.k(n); b.c.fillStyle = k; b.c.beginPath(); b.c.arc(px, py - 7, 13, PI, TAU); for (const q of [8.7, 0, -8.7]) b.c.quadraticCurveTo(px + q, py - 11, px + q - 4.35, py - 7); b.c.fill(); b.c.fillStyle = clear(lighter(k, 0.5), 0.6); b.c.beginPath(); b.c.moveTo(px - 4.3, py - 8.4); b.c.quadraticCurveTo(px - 4, py - 17, px, py - 20); b.c.quadraticCurveTo(px + 4, py - 17, px + 4.3, py - 8.4); b.c.fill(); });
  }, { shapes: ["drop"], move: "fall", count: 22, size: [0.8, 1.8], tones: ["#9fd0ee", "#c5e4f5"], spin: 0, speed: 20 });
  scene("autumn", "Autumn: falling leaves", "season", ["#e8762d", "#f2b134", "#c8402e", "#a65a2a"], (b) => { b.sky("#2c2440", "#5a3440", "#7c4a34"); b.glow(b.W * 0.8, 40, 60, "#ffcf87", 0.45); b.hills(74, 6, "#5a3524", 0.6, 120); b.along(56, (x, n) => b.tree(x, 88, 30 + ((n * 7) % 4) * 6, b.k(n))); b.hills(88, 2.6, "#46291c", 1.9); for (let n = 0; n < b.W / 6; n += 1) b.put("leaf", b.k(n), b.rnd() * b.W, 92 + b.rnd() * 7, 1.6 + b.rnd(), b.rnd() * 6); }, (b, t) => { b.flying({ shapes: ["leaf"], count: 36, size: [1.6, 3], speed: 6, wide: 4, spin: 1.1, flat: true }, t); }, { shapes: ["leaf"], move: "fall", count: 22, size: [1.6, 3.2] });

  // an institution's own days
  scene("stage", "Stage with curtains and lights: annual function", "event", ["#ffd23f", "#ff5d8f", "#58c7ff", "#b483ff"], (b) => {
    b.sky("#12091f", "#1d0f30", "#2a1440"); b.c.fillStyle = "#5a3320"; b.c.fillRect(0, 86, b.W, 14); b.c.strokeStyle = "rgba(0,0,0,.3)"; for (let x = 0; x < b.W; x += 14) line(b.c, [[x, 86], [x - 4, 100]], 0.5); b.c.fillStyle = "#7c4529"; b.c.fillRect(0, 86, b.W, 1.6);
    const wide = min(74, b.W * 0.16); for (const side of [0, 1]) for (let n = 0; n < 7; n += 1) { const q = (n + 0.5) / 7; b.c.fillStyle = n % 2 ? "#8f1530" : "#a91c3b"; const x = side ? b.W - wide * (1 - n / 7) : (wide * n) / 7; b.c.fillRect(x, 0, wide / 7 + 0.4, 88 - (side ? 1 - q : q) * 5); }
    b.along(26, (x, n) => { b.c.fillStyle = n % 2 ? "#8f1530" : "#a91c3b"; oval(b.c, x, 1, 14, 11); }); b.c.fillStyle = "#e9b949"; b.along(26, (x) => { b.c.fillRect(x - 13, 0, 26, 1.4); oval(b.c, x, 12, 1.3); });
  }, (b, t) => {
    b.along(150, (x, n) => { const a = sin(t * 0.32 + n * 2) * 34; const g = b.c.createLinearGradient(0, 6, 0, 90); g.addColorStop(0, clear(b.k(n), 0.42)); g.addColorStop(1, clear(b.k(n), 0.08)); b.c.fillStyle = g; poly(b.c, [[x - 2, 8], [x + 2, 8], [x + a + 23, 88], [x + a - 23, 88]]); b.c.fillStyle = clear(lighter(b.k(n), 0.5), 0.28); oval(b.c, x + a, 89, 23, 3.6); });
    b.along(13, (x, n) => { b.c.fillStyle = "#ffe9a8"; oval(b.c, x, 97, 1); b.glow(x, 97, 5, "#ffd76a", 0.25 + 0.4 * breath(t, 4, n * 0.55)); }); b.flying({ shapes: ["confetti"], count: 30, size: [0.8, 1.7], speed: 6, flat: true, a: 0.9 }, t);
  }, { shapes: ["confetti", "star"], move: "fall", count: 22, size: [1, 2.2], flat: true });
  scene("sports", "Track, balls and trophies: sports day", "event", ["#ff6b35", "#ffd23f", "#2ec4b6", "#4aa8ff"], (b) => { b.sky("#12395c", "#1b557a", "#25686f"); b.along(3.3, (x, n) => { b.c.fillStyle = clear(b.k(n * 7), 0.55); for (const y of [55, 60, 65]) oval(b.c, x + (y % 2), y + (n % 2), 1.3); }); b.c.fillStyle = "#2a7a4a"; b.c.fillRect(0, 69, b.W, 10); b.c.fillStyle = "#b34a2e"; b.c.fillRect(0, 78, b.W, 22); b.c.fillStyle = "rgba(255,255,255,.75)"; for (const y of [78, 84.6, 92]) b.c.fillRect(0, y, b.W, 0.7); b.bunting(90, 6, 1, 8); }, (b, t) => {
    b.along(84, (x, n) => { const q = (t * 0.42 + n * 0.31) % 1; const y = 84 - 52 * 4 * q * (1 - q) - 4; b.c.fillStyle = "rgba(0,0,0,.25)"; oval(b.c, x, 90, 6 - 3 * 4 * q * (1 - q), 1.4); b.put("ball", ["#ff8a3c", "#f5f5f0", "#d7f25c"][n % 3], x, y, 6.6, t * 0.8 + n); });
    b.along(168, (x, n) => b.put("trophy", "#f3c34a", x, 58 + sin(t * 0.6 + n), 14), 0); b.flying({ shapes: ["confetti"], count: 24, size: [0.8, 1.5], speed: 6, flat: true }, t);
  }, { shapes: ["ball", "star"], move: "float", count: 14, size: [1.4, 3.4] });
  scene("tech", "Circuits, gears and small robots: tech fest", "event", ["#22d3ee", "#a3e635", "#f472b6", "#fbbf24"], (b) => { b.sky("#07131f", "#0b2230", "#0f2f3a"); b.c.strokeStyle = "rgba(90,200,220,.13)"; for (let x = 0; x < b.W; x += 10) line(b.c, [[x, 0], [x, 100]], 0.3); for (let y = 0; y < 100; y += 10) line(b.c, [[0, y], [b.W, y]], 0.3); WIRES(b).forEach((w) => { b.c.strokeStyle = "rgba(100,220,235,.38)"; line(b.c, w, 0.8); b.c.fillStyle = "rgba(140,235,245,.75)"; oval(b.c, ...w[0], 1.3); oval(b.c, ...w[w.length - 1], 1.3); }); }, (b, t) => {
    WIRES(b).forEach((w, n) => { const q = (t * 0.16 + n * 0.23) % 1; const lens = w.slice(1).map(([x, y], i) => Math.hypot(x - w[i][0], y - w[i][1])); let far = q * lens.reduce((a, l) => a + l, 0); let i = 0; while (i < lens.length - 1 && far > lens[i]) { far -= lens[i]; i += 1; } const f = far / lens[i]; const [x, y] = [0, 1].map((d) => w[i][d] + (w[i + 1][d] - w[i][d]) * f); b.glow(x, y, 6, b.k(n), 0.8 * sin(q * PI)); b.c.fillStyle = clear(lighter(b.k(n), 0.5), sin(q * PI)); oval(b.c, x, y, 1.1); });
    b.along(210, (x, n) => { b.gear(x, 76, 12, t * 0.25 + n, "#2c5c6b"); b.gear(x + 21.4, 67, 8, -t * 0.375 + n + 0.35, "#3a7686"); }, 0.24);
    b.along(210, (x, n) => { const y = 72 + sin(t * 0.8 + n) * 1.6; const k = b.k(n); const wave = 0.5 + sin(t * 1.3 + n) * 0.35; b.c.strokeStyle = "#9fb6c0"; b.c.lineCap = "round"; line(b.c, [[x + 12, y + 8], [x + 12 + cos(wave) * 9, y + 8 - sin(wave) * 13]], 2.2); line(b.c, [[x - 12, y + 8], [x - 18, y + 17]], 2.2); line(b.c, [[x, y - 17], [x, y - 24]], 0.9); b.c.fillStyle = k; oval(b.c, x, y - 25, 1.9); b.c.fillStyle = "#dbe7ec"; round(b.c, x - 11, y - 17, 22, 16, 4.4); round(b.c, x - 12, y + 1, 24, 20, 4); b.c.fillStyle = "#0d2430"; round(b.c, x - 8.4, y - 14, 16.8, 10, 3); b.c.fillStyle = k; for (const s of [-3.7, 3.7]) oval(b.c, x + s, y - 9, 1.5, 1.5 * (((t + n * 1.7) % 6) < 0.25 ? 0.2 : 1)); b.c.fillStyle = clear(k, 0.9); round(b.c, x - 6, y + 6, 12, 7, 1.6); }, 0.74);
  }, { shapes: ["dot"], move: "rise", count: 30, size: [0.8, 1.8] });
  function WIRES(b) { const r = chance(77); const all = []; for (let x = 6; x < b.W; x += 34) { const y = 12 + r() * 74; const s = r() < 0.5 ? -1 : 1; const a = 12 + r() * 14; const d = 8 + r() * 12; all.push([[x, y], [x + a, y], [x + a + d, y + s * d], [x + a + d + 14 + r() * 16, y + s * d]]); } return all; }
  scene("music", "Drums, notes and coloured scarves: cultural fest", "event", ["#ff5d8f", "#ffb627", "#2ec4b6", "#8f6bff", "#ff7b2e"], (b) => { b.sky("#2a0f3d", "#451a4e", "#5c2546"); b.garland(["#ffb627", "#ff5d8f", "#fff1d0"], 74, 7); b.c.fillStyle = "#1c0b28"; b.c.fillRect(0, 93, b.W, 7); }, (b, t) => {
    for (let n = 0; n < 4; n += 1) { b.c.fillStyle = clear(b.k(n), 0.42); b.c.beginPath(); const y = (x, up) => 52 + n * 8 + sin(x / 46 + t * 0.7 + n * 1.4) * 9 + up * (3.4 + sin(x / 70 + n) * 2.2); for (let x = 0; x <= b.W + 8; x += 8) b.c.lineTo(x, y(x, -1)); for (let x = b.W + 8; x >= 0; x -= 8) b.c.lineTo(x, y(x, 1)); b.c.fill(); }
    b.along(104, (x, n) => b.drum(x, 82, 13, ["#b8322f", "#1f7a74", "#7a3fb0"][n % 3], -abs(sin(t * 1.5 + n)) * 2.2)); b.flying({ shapes: ["note"], count: 17, size: [3, 5], move: "rise", speed: 6, top: 6, low: 96, a: 0.95 }, t);
  }, { shapes: ["note"], move: "rise", count: 16, size: [1.8, 4] });
  scene("caps", "Caps in the air: convocation", "event", ["#26324f", "#6b1f3a", "#1f5547"], (b) => { b.sky("#142a4a", "#24446a", "#3d5a72"); b.glow(b.W * 0.7, 80, 80, "#ffd88a", 0.35); b.c.fillStyle = "#1a2c44"; b.along(230, (x) => { poly(b.c, [[x - 58, 62], [x + 58, 62], [x, 40]]); b.c.fillRect(x - 56, 62, 112, 4.4); b.c.fillRect(x - 60, 92, 120, 8); for (let n = 0; n < 7; n += 1) b.c.fillRect(x - 51 + n * 16, 66, 6.4, 27); }, 0.7); b.c.fillRect(0, 96, b.W, 4); }, (b, t) => {
    b.along(42, (x, n) => { const r = chance(n * 29 + 5); const long = 7 + r() * 3; const q = (t / long + r()) % 1; const y = 104 - (56 + r() * 34) * 4 * q * (1 - q); b.put("cap", b.k(n), x + (q - 0.5) * 18 * (r() - 0.5), y, 8 + r() * 4, (q - 0.5) * 1.4 * (r() < 0.5 ? -1 : 1)); }); b.flying({ shapes: ["confetti", "star"], count: 40, size: [0.8, 1.7], speed: 6, tones: ["#ffd23f", "#f5f5f0", "#ff8fa3", "#8ecbff"], flat: true }, t);
  }, { shapes: ["cap", "confetti"], move: "fall", count: 14, size: [1.4, 3.6], tones: ["#3f5688", "#ffd23f"], spin: 0.3 });
  scene("house", "Your house with bunting and lit windows: founding day", "event", ["#ffd23f", "#ff6b6b", "#4ad9a5", "#6cb4ff"], (b) => { b.sky("#1a1f4a", "#3a3468", "#6b4a62"); b.stars(40, 40); b.hills(88, 3, "#1d2344", 0.8); b.along(250, (x) => { b.c.fillStyle = "#2b335f"; b.c.fillRect(x - 62, 58, 124, 42); poly(b.c, [[x - 66, 58], [x + 66, 58], [x + 54, 50], [x - 54, 50]]); b.c.fillRect(x - 12, 28, 24, 72); poly(b.c, [[x - 14, 28], [x + 14, 28], [x, 14]]); b.c.fillStyle = "#f7ecc8"; oval(b.c, x, 38, 6); b.c.strokeStyle = "#2b335f"; line(b.c, [[x, 34], [x, 38], [x + 3, 40]], 0.9); b.c.fillStyle = "#ffd98a"; for (let r = 0; r < 2; r += 1) for (const n of [-54, -43, -32, -21, 17, 28, 39, 50]) round(b.c, x + n, 63 + r * 15, 5.6, 9, 1); round(b.c, x - 4.6, 84, 9.2, 16, 4); }, 0.7); b.along(90, (x) => b.tree(x, 98, 26, "#1f4a45"), 0.05); }, (b, t) => { b.lights(t, 100, 8); b.flying({ shapes: ["balloon"], count: 12, size: [5, 7.4], move: "rise", speed: 5, top: 12, low: 122 }, t); b.flying({ shapes: ["confetti"], count: 22, size: [0.8, 1.5], speed: 6, flat: true }, t); }, { shapes: ["balloon", "confetti"], move: "rise", count: 14, size: [1.6, 4.4] });
  scene("welcome", "Balloons and paper planes: welcome, orientation, open day", "event", ["#ff6b6b", "#ffc23c", "#34d1a5", "#4aa8ff", "#b483ff"], (b) => { b.sky("#123e66", "#1e5f80", "#2a7080"); for (let n = 0; n < b.W / 120 + 1; n += 1) b.cloud(b.rnd() * b.W, 24 + b.rnd() * 48, 12 + b.rnd() * 7, "rgba(255,255,255,.13)"); b.bunting(88, 6, 1, 8); }, (b, t) => { b.flying({ shapes: ["balloon"], count: 21, size: [6, 10], move: "rise", speed: 5, top: 14, low: 122 }, t); b.flying({ shapes: ["plane"], count: 7, size: [4.6, 7], move: "cross", speed: 9, top: 26, low: 82, tones: ["#ffffff", "#e6f1fa"] }, t); }, { shapes: ["balloon", "plane"], move: "rise", count: 11, size: [2.4, 5.4] });
  scene("talks", "Books, ideas and a full hall: conference, seminar, exhibition", "event", ["#4aa8ff", "#ffb627", "#34d1a5", "#ff7eb6"], (b) => { b.sky("#13223c", "#1f3a57", "#2a4c62"); b.c.fillStyle = "#0e1a2e"; b.along(12, (x, n) => { oval(b.c, x, 90 + (n % 2) * 3, 3.6); round(b.c, x - 5.4, 94 + (n % 2) * 3, 10.8, 12, 4.4); }); }, (b, t) => {
    b.along(74, (x, n) => { const r = chance(n * 31 + 2); const y = 26 + r() * 30 + sin(t * 0.6 + n * 1.7) * 3.4; const s = 9 + r() * 4; if (n % 2) return b.put("book", b.k(n), x, y + 6, s, sin(t * 0.5 + n) * 0.08); b.c.fillStyle = b.k(n); round(b.c, x - s * 1.3, y - s * 0.75, s * 2.6, s * 1.5, s * 0.5); poly(b.c, [[x - s * 0.6, y + s * 0.7], [x - s * 0.05, y + s * 0.7], [x - s * 0.7, y + s * 1.35]]); b.c.fillStyle = "rgba(255,255,255,.88)"; for (let q = 0; q < 3; q += 1) oval(b.c, x + (q - 1) * s * 0.62, y, s * 0.15 * (0.8 + 0.35 * breath(t, 3, -q * 0.9))); return 0; });
    b.flying({ shapes: ["dot"], count: 24, size: [0.5, 1.2], move: "rise", speed: 4, a: 0.7 }, t);
  }, { shapes: ["book", "dot"], move: "float", count: 16, size: [1, 3] });

  // ---- what an institution puts together itself: only choices from lists, its colours and its pictures ------------------------------------------------
  const EDGES = {
    none: ["Nothing", () => 0, () => 0],
    marigolds: ["A garland of marigolds", (b) => b.garland([b.k(0), b.k(1)]), () => 0],
    bunting: ["Bunting", (b) => b.bunting(), () => 0],
    lights: ["Coloured lights", () => 0, (b, t) => b.lights(t)],
    lamps: ["Oil lamps along the bottom", (b) => b.along(60, (x, n) => b.bowl(x, 87, 7, n % 2 ? "#a8492a" : "#b9572f")), (b, t) => b.along(60, (x, n) => b.flame(x, 89, 11, t, n))],
    hills: ["Hills", (b) => { b.hills(80, 5, "rgba(0,0,0,.25)", 0.5); b.hills(90, 3, "rgba(0,0,0,.3)", 2.1); }, () => 0],
    houses: ["Houses with lit windows", (b) => b.houses("rgba(8,12,30,.75)", "#ffd98a99"), () => 0],
  };
  const MOVES = { fall: "Fall down", rise: "Rise up", float: "Float in the air", cross: "Fly across", hang: "Hang and swing" };
  const AMOUNT = { few: 0.5, some: 1, many: 1.8 };
  /** A colour for the sky on which white words can be read: made darker until they can. */
  const night = (hex) => { let k = hex; while (light(k) > 0.14) k = darker(k, 0.12); return k; };
  function ownScene(own) {
    const edge = EDGES[own.edge] || EDGES.none;
    const things = [...own.pictures.map((p) => p.drawn).filter(Boolean), ...own.shapes.filter((s) => SHAPES[s])];
    const [count, big] = [AMOUNT[own.amount] || 1, own.size === "large" ? 1.7 : own.size === "small" ? 0.6 : 1];
    return {
      label: own.name, kind: "own", colours: own.colours.length ? own.colours : BRIGHT,
      still(b) { b.sky(night(own.sky[0] || "#14203c"), night(own.sky[1] || own.sky[0] || "#24406b")); edge[1](b); },
      move(b, t) {
        edge[2](b, t);
        if (!things.length) return;
        if (own.move === "hang") { b.along(56 / count, (x, n) => { const r = chance(n * 13 + 1); const s = (6 + r() * 3) * big; const d = 8 + r() * 24; const a = sin(t * 0.7 + n * 1.9) * 0.08; b.c.strokeStyle = "rgba(255,255,255,.4)"; line(b.c, [[x, 0], [x + sin(a) * d, d]], 0.4); b.put(things[n % things.length], b.k(n), x + sin(a) * (d + s), d + s, s, -a); }); return; }
        const large = things.some((s) => typeof s === "object" || ["balloon", "kite", "lantern", "lamp", "lotus", "cap", "ball", "trophy", "book", "feather", "note", "plane", "egg", "bulb"].includes(s));
        b.flying({ shapes: things, count: (large ? 20 : 48) * count, size: large ? [5 * big, 9 * big] : [1.4 * big, 2.8 * big], move: own.move, speed: large ? 5 : 6, flat: own.move === "fall" && !large, spin: large ? 0.15 : 0.6, top: own.move === "cross" ? 10 : -12, low: own.move === "cross" ? 90 : 112 }, t);
      },
      behind: { shapes: things.length ? things : ["dot"], move: own.move === "hang" ? "float" : own.move, count: 14 * count, size: [1.6 * big, 3.8 * big] },
    };
  }
  /** The pictures of an own animation, ready to be drawn. One that cannot be read is left out. */
  const loadPictures = (own) => Promise.all((own?.pictures || []).map((p) => (p.drawn ? 0 : new Promise((done) => { const img = new Image(); img.onload = () => { p.drawn = img; done(); }; img.onerror = done; img.src = p.data; }))));

  // ---- one picture, and one after the other --------------------------------------------------------------------------------------------------------
  /**
   * Gets a canvas ready. `what`: { scene, colours, own, behind, quiet }. `behind`: only what flies, for the space behind the page; `quiet` keeps it so dim
   * there that the words of the page can be read over it. Gives { paint(t) }.
   */
  function prepare(canvas, what, width, height, dots) {
    const s = what.own ? ownScene(what.own) : S[what.scene] || S.newyear;
    const colours = what.colours?.length ? what.colours : s.colours;
    canvas.width = max(1, Math.round(width * dots));
    canvas.height = max(1, Math.round(height * dots));
    const c = canvas.getContext("2d");
    const scale = (what.behind ? max(3.2, min(width, height) / 100) : height / 100) * dots;
    const W = canvas.width / scale;
    const H = canvas.height / scale;
    const ground = what.behind ? null : newCanvas(canvas.width, canvas.height);
    if (ground) { const q = ground.getContext("2d"); q.scale(scale, scale); s.still(brush(q, W, scale, colours, 7)); }
    const b = brush(c, W, scale, colours, 7);
    const f = s.behind;
    const tones = what.colours?.length || !f.tones ? colours : f.tones;
    // muted text (#9fb0c6) keeps a contrast of 4.5 to 1 as long as what is behind it is no lighter than 0.05
    const dim = what.quiet ? min(...tones.map((k) => min(0.5, dimmest(k)))) : 0.85;
    return {
      paint(t, less = 1) {
        c.setTransform(1, 0, 0, 1, 0, 0);
        if (ground) c.drawImage(ground, 0, 0);
        else c.clearRect(0, 0, canvas.width, canvas.height);
        c.setTransform(scale, 0, 0, scale, 0, 0);
        if (ground) s.move(b, t);
        else b.flying({ ...f, count: (f.count * 400 * less * max(0.5, H / 130)) / max(W, 130), tones, a: dim, low: H + 8, speed: (f.speed || 6) }, t);
      },
    };
  }
  const PAGE = "#0b1120";
  /** How clear something in this colour must be, so that it stays dark enough behind words. */
  function dimmest(colour) { let a = 0.5; while (a > 0.04 && light(mix(PAGE, colour, a)) > 0.036) a -= 0.02; return a; }

  const A_SECOND = 24; // pictures. More would not look better at this speed, and cost battery
  const MOVES_FOR = 60; // seconds. Then it stands still until somebody opens another section or comes back

  /** Runs in a canvas on the page. `on.slow()` is told when the device is too slow and it stands still for good. */
  function run(canvas, what, on = {}) {
    let [timer, view, began, slept, less, dots] = [0, null, 0, 0, 1, min(window.devicePixelRatio || 1, what.behind ? 1 : 2)];
    let [shown, moving, tooSlow, left] = [true, !what.still, false, MOVES_FOR];
    const stats = { frames: 0, spent: 0, slowest: 0, level: 0 };
    let last = 0;
    let recent = [];
    const start = performance.now();
    const now = () => (performance.now() - start) / 1000 - slept + 40; // from the middle of the scene, so that it is never empty at first
    const resize = () => { const box = canvas.getBoundingClientRect(); if (!box.width || !box.height) return; view = prepare(canvas, what, box.width, box.height, dots); view.paint(began || 40, less); };
    function frame(at) {
      timer = 0;
      if (!moving || !shown || document.hidden || !view) return;
      timer = requestAnimationFrame(frame);
      if (at - last < 1000 / A_SECOND - 4) return;
      const gap = last ? at - last : 0;
      if (gap < 500) left -= gap / 1000;
      last = at;
      const before = performance.now();
      began = now();
      view.paint(began, less);
      const took = performance.now() - before;
      stats.frames += 1; stats.spent += took; stats.slowest = max(stats.slowest, took);
      recent.push(max(took, gap - 1000 / A_SECOND - 20)); // the picture may be slow to appear although this script was quick
      if (recent.length >= 24) { // slow device: fewer points first, then a still picture
        const usual = recent.sort((a, d) => a - d)[12];
        recent = [];
        if (usual > 14) {
          stats.level += 1;
          if (stats.level > 2) { tooSlow = true; moving = false; on.slow?.(); return; }
          dots = min(dots, stats.level > 1 ? 0.75 : 1); less = 0.5; resize();
        }
      }
      if (left <= 0) { moving = false; asleep = performance.now(); on.rest?.(); }
    }
    let asleep = what.still ? performance.now() : 0;
    const go = () => {
      if (tooSlow || what.still) return;
      left = MOVES_FOR;
      if (asleep) { slept += (performance.now() - asleep) / 1000; asleep = 0; }
      moving = true; last = 0;
      if (!timer) timer = requestAnimationFrame(frame);
    };
    const halt = () => { if (moving) asleep = performance.now(); moving = false; };
    const seen = () => { if (document.hidden) { if (moving && !asleep) asleep = performance.now(); } else if (moving) go(); };
    document.addEventListener("visibilitychange", seen);
    const size = new ResizeObserver(resize);
    size.observe(canvas);
    const inSight = new IntersectionObserver(([e]) => { shown = e.isIntersecting; if (shown && moving && !timer) { last = 0; timer = requestAnimationFrame(frame); } });
    inSight.observe(canvas);
    resize();
    if (moving) go();
    return { go, halt, stats, isMoving: () => moving && !tooSlow, stop() { moving = false; cancelAnimationFrame(timer); size.disconnect(); inSight.disconnect(); document.removeEventListener("visibilitychange", seen); canvas.width = 1; canvas.height = 1; } };
  }

  /** One still picture, for the choice of the admin. */
  const still = (canvas, what, width, height, t = 43) => prepare(canvas, what, width, height, min(globalThis.devicePixelRatio || 1, 2)).paint(t);

  /** One of the small drawings alone, in a colour of its own. */
  function thing(canvas, shape) {
    const c = canvas.getContext("2d");
    c.setTransform(canvas.width / 2.2, 0, 0, canvas.height / 2.2, canvas.width / 2, canvas.height / 2);
    SHAPES[shape][1](c, BRIGHT[Object.keys(SHAPES).indexOf(shape) % BRIGHT.length]);
  }

  const list = (from) => Object.fromEntries(Object.entries(from).map(([key, v]) => [key, Array.isArray(v) ? v[0] : v]));
  globalThis.festiveDraw = {
    run, still, thing, prepare, loadPictures, light, night,
    scenes: Object.fromEntries(Object.entries(S).map(([key, s]) => [key, { label: s.label, kind: s.kind, colours: s.colours }])),
    shapes: list(SHAPES), edges: list(EDGES), moves: MOVES, amounts: Object.keys(AMOUNT),
    withCanvas(make) { newCanvas = make; },
  };
})();
