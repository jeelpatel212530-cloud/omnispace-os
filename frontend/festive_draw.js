/*
 * What is needed to show an animation: the list of all of them, what an institution puts together itself, what flies dim behind the page, and what runs
 * a drawing in a canvas. The 32 large drawings are files of their own in frontend/festive/, and only the one that is to be seen is loaded. All of this is loaded
 * only on a day when something is to be shown, and each device draws for itself.
 *
 * Where everything is follows from the time alone: the same moment always gives the same picture. So it can stand still, go on, and be checked.
 * Everything is measured in hundredths of the height, so that a strip on a phone and one on a large screen look alike.
 * Rules for whoever adds one: nothing flashes (no spot becomes lighter and darker more than three times a second), a place for the words that stays dark enough, a
 * festival is shown the way those who keep it show it (no person is drawn for Ramadan, Eid and Hanukkah), no brands and nobody else's characters.
 * tests/test_festive.py and tests/e2e/test_festive.py check what can be checked.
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
      houses(tone, windows, y = 100, tall = [14, 30]) { for (let x = 0; x < W;) { const w = 9 + b.rnd() * 13; const h = tall[0] + b.rnd() * (tall[1] - tall[0]); c.fillStyle = tone; c.fillRect(x, y - h, w + 0.6, h); if (windows) { c.fillStyle = windows; for (let i = 2; i < w - 2; i += 3.4) for (let j = 3; j < h - 2; j += 4.4) if (b.rnd() < 0.42) c.fillRect(x + i, y - h + j, 1.4, 2); } x += w; } },
    };
    return b;
  }

  // ---- the large drawings: name, kind, colours, and what flies behind the page. Each is a file in frontend/festive/ ------------------------------
  const BRIGHT = ["#ff5d73", "#ffb627", "#38c793", "#4aa8ff", "#b483ff"];
  const SCENES = {
    diwali: ["Festival of lights: lamps, fireworks and rangoli", "festival", ["#ff9f1c", "#ffd23f", "#ee4266", "#b06bff"], { shapes: ["lamp", "dot"], move: "rise", count: 16, size: [1.2, 3.2] }],
    holi: ["Festival of colours: friends, powder and water", "festival", ["#ff2f7e", "#ffc400", "#14b871", "#1f8fff", "#9b4dff", "#ff6a1f"], { shapes: ["dot"], move: "float", count: 34, size: [1, 5] }],
    kites: ["Kites over the terraces: Uttarayan, Makar Sankranti", "festival", ["#e8263f", "#ffd23c", "#1f8fe0", "#17a672"], { shapes: ["kite"], move: "rise", count: 9, size: [3, 7] }],
    dance: ["Nine nights of the goddess, then the pandal: Navratri", "festival", ["#e8283e", "#ffb31e", "#1c9a68", "#d9307c", "#ff7a1a", "#2a6fd0"], { shapes: ["marigold", "dot"], move: "fall", count: 14, size: [1.4, 3] }],
    drums: ["Ganesha in his mandap, lamps, modaks and dhol: Ganesh Chaturthi", "festival", ["#ff8c1a", "#ffd23f", "#e63950", "#ff5f3c"], { shapes: ["petal", "marigold"], move: "fall", count: 18, size: [1.4, 3] }],
    feathers: ["Krishna with his flute, a peacock and the pot of curd: Janmashtami", "festival", ["#ffc21e", "#5d8fe4", "#e8384a"], { shapes: ["feather"], move: "fall", count: 8, size: [3, 6], spin: 0.25 }],
    boats: ["A snake boat race and flower carpets: Onam", "festival", ["#ffb31e", "#ff5a3c", "#fff6e6", "#d9307c", "#ff8a1e", "#8a4ad0"], { shapes: ["petal", "marigold"], move: "fall", count: 16, size: [1.4, 3] }],
    moon: ["Crescent, mosque and lanterns: Ramadan and Eid", "festival", ["#e8b84a", "#2ec4a6", "#e8506a", "#5a8cf0"], { shapes: ["star", "dot"], move: "float", count: 26, size: [0.7, 2], tones: ["#ffe9b0", "#ffffff"] }],
    christmas: ["A great fir with lights, gifts and a sleigh: Christmas", "festival", ["#e8283e", "#ffc42e", "#2f8fe0", "#c94ad0", "#ff7a2e"], { shapes: ["snowflake", "dot"], move: "fall", count: 34, size: [0.8, 2.6], tones: ["#ffffff"] }],
    eggs: ["Painted eggs in the meadow, a rabbit and chicks: Easter", "festival", ["#ff8fb1", "#ffd166", "#5fc8e8", "#a98bff", "#8fd86a", "#ff9f6a"], { shapes: ["petal", "flower"], move: "fall", count: 18, size: [1.2, 2.6] }],
    harvest: ["The pot boils over in the ripe fields, with bhangra: Pongal, Vaisakhi, Bihu, harvest", "festival", ["#f4b63f", "#ffd772", "#e2712c"], { shapes: ["leaf"], move: "fall", count: 14, size: [1.4, 3] }],
    river: ["Lamps on the water: Guru Nanak Jayanti, Dev Deepavali, Chhath, Loy Krathong", "festival", ["#ff9f1c", "#ffd23f", "#ff7bac"], { shapes: ["lamp", "dot"], move: "rise", count: 14, size: [1.2, 3] }],
    lotus: ["Under the tree at full moon, lotuses on the pond: Buddha Purnima, Vesak, Mahavir Jayanti", "festival", ["#ff9ec4", "#ff7aa8", "#ffc0dc", "#f7f0ff"], { shapes: ["petal"], move: "fall", count: 18, size: [1.2, 2.8], tones: ["#ff9ec4", "#ffc9dc"] }],
    candles: ["Eight lights and the helper, one more each evening: Hanukkah", "festival", ["#5a9cf0", "#f4f1e6", "#e8b84a"], { shapes: ["dot"], move: "float", count: 30, size: [0.8, 2.4], tones: ["#8ec5ff", "#f4f1e6"] }],
    lanterns: ["A dragon in the street of lanterns, with crackers: Lunar New Year", "festival", ["#d3182e", "#ffcf4a", "#ff7a3c"], { shapes: ["petal", "lantern"], move: "fall", count: 14, size: [1.4, 3.4], tones: ["#ffb3c1", "#e63946"] }],
    fullmoon: ["The full moon of autumn and sky lanterns: Mid-Autumn, Chuseok, Sharad Purnima", "festival", ["#ffd98a", "#ff9a4a", "#8fb0ff"], { shapes: ["lantern"], move: "rise", count: 11, size: [2, 4.4] }],
    sprouts: ["The haft-sin table, hyacinths and goldfish: Nowruz", "festival", ["#58c26a", "#ff9ec4", "#ffd23c", "#8a6ae0"], { shapes: ["petal", "flower"], move: "fall", count: 16, size: [1.2, 2.6], tones: ["#ff7eb6", "#ffc4dd"] }],
    newyear: ["The new year in sparks over the city: New Year", "festival", ["#ffd76a", "#ff6a9a", "#7ac8ff", "#c08aff", "#8af0c0"], { shapes: ["confetti", "star"], move: "fall", count: 26, size: [0.9, 2.2], flat: true }],
    national: ["The flag in the wind, with jets and doves: national days", "festival", ["#ff9933", "#ffffff", "#138808"], { shapes: ["balloon"], move: "rise", count: 10, size: [3, 6] }],
    winter: ["A cabin by the frozen lake, with northern lights: winter", "season", ["#7af0c0", "#8ab8ff", "#ffffff"], { shapes: ["snowflake", "dot"], move: "fall", count: 38, size: [0.8, 2.6] }],
    spring: ["A blossom tree, tulips and butterflies: spring", "season", ["#ff94ba", "#ffd23c", "#8ad86a"], { shapes: ["petal"], move: "fall", count: 26, size: [1.2, 2.6] }],
    summer: ["Beach, sails and dolphins: summer", "season", ["#ffd23c", "#2fb8e0", "#ff7a5a"], { shapes: ["dot"], move: "float", count: 22, size: [1, 3.4], tones: ["#ffd766", "#fff1c0"] }],
    monsoon: ["A peacock dances in the rain: monsoon", "season", ["#2f9ae0", "#1fa88a", "#ffd76a"], { shapes: ["drop"], move: "fall", count: 22, size: [0.8, 1.8], tones: ["#9fd0ee", "#c5e4f5"], spin: 0, speed: 20 }],
    autumn: ["A golden maple, a deer and a gust of leaves: autumn", "season", ["#ff8a1e", "#f0502a", "#ffc42e"], { shapes: ["leaf"], move: "fall", count: 22, size: [1.6, 3.2] }],
    stage: ["The big evening on stage: annual function, prize giving", "event", ["#ffc93c", "#ff4d8d", "#5aa9ff", "#ffffff"], { shapes: ["confetti", "star"], move: "fall", count: 22, size: [1, 2.2], flat: true }],
    sports: ["Sprinters under the stadium lights: sports day", "event", ["#ffc42e", "#2f8af0", "#f0404e", "#2fc47a"], { shapes: ["ball", "star"], move: "float", count: 14, size: [1.4, 3.4] }],
    tech: ["A robot wakes and builds a globe of light: tech fest, science day, hackathon", "event", ["#3ae0ff", "#ff4ac8", "#8aff6a"], { shapes: ["dot"], move: "rise", count: 30, size: [0.8, 1.8] }],
    music: ["The band, the big wheel and hands in the air: concert, cultural fest", "event", ["#ff3a8a", "#3ad0ff", "#ffc42e", "#8a5aff", "#3aff9a"], { shapes: ["note"], move: "rise", count: 16, size: [1.8, 4] }],
    caps: ["Graduates throw their caps: convocation, graduation, farewell", "event", ["#d9304e", "#ffc42e", "#2f8af0", "#2fc47a"], { shapes: ["cap", "confetti"], move: "fall", count: 14, size: [1.4, 3.6], tones: ["#3f5688", "#ffd23f"], spin: 0.3 }],
    house: ["The main building lights up, with fountains and fireworks: foundation day, anniversary", "event", ["#ffd76a", "#ff7ab8", "#7ac8ff", "#b08aff"], { shapes: ["balloon", "confetti"], move: "rise", count: 14, size: [1.6, 4.4] }],
    welcome: ["Hot-air balloons over the open gate: welcome week, orientation, reunion", "event", ["#ff5a6e", "#ffc42e", "#2fa8e8", "#3ac88a"], { shapes: ["balloon", "plane"], move: "rise", count: 11, size: [2.4, 5.4] }],
    talks: ["A great book opens and ideas rise: seminar, conference, teachers' day, book fair", "event", ["#ffd27a", "#7ae0ff", "#ff9ac8"], { shapes: ["book", "dot"], move: "float", count: 16, size: [1, 3] }],
  };
  /** The goddesses of the nine nights, for the words beside the drawing. frontend/festive/figures.js draws them in the same order. */
  const DEVI = ["Shailaputri", "Brahmacharini", "Chandraghanta", "Kushmanda", "Skandamata", "Katyayani", "Kalaratri", "Mahagauri", "Siddhidatri"];
  const ORDER = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth"];

  // ---- loading: what all share, the figures if there are any, and the one drawing --------------------------------------------------------------------
  const here = globalThis.document?.currentScript?.src || "";
  const at = (name) => here.replace("festive_draw.js", `festive/${name}`);
  const WITH_FIGURES = ["dance", "drums", "feathers", "lotus", "monsoon"];
  const loaded = new Map();
  const part = (name) => {
    if (!loaded.has(name)) loaded.set(name, new Promise((done) => { const s = document.createElement("script"); s.async = false; s.src = at(name); s.onload = s.onerror = done; document.head.append(s); })); // async = false: they run in this order
    return loaded.get(name);
  };
  let letters = null;
  /** The letters of the titles. Without them it takes others that look much the same. */
  const font = () => { if (!letters) { letters = Promise.resolve(); try { const f = new FontFace("Festive", `url(${at("letters.woff2")})`, { weight: "700" }); document.fonts.add(f); letters = f.load().catch(() => 0); } catch { /* an old browser */ } } return letters; };
  const there = (scene) => Boolean(globalThis.R?.run && (!scene || globalThis.R.S[scene]));
  /** Gets everything for one drawing, or for an own one if there is no name. */
  async function ready(scene) {
    if (there(scene)) return;
    font();
    const names = ["engine.js", "kit.js", "more.js", ...(WITH_FIGURES.includes(scene) ? ["figures.js"] : []), "run.js", ...(scene ? [`${scene}.js`] : [])];
    await Promise.all(names.map(part));
    if (there(scene)) return;
    loaded.clear(); // one of them did not come: all again the next time
    throw new Error("The drawings could not be loaded. Check your connection.");
  }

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
    const large = things.some((s) => typeof s === "object" || ["balloon", "kite", "lantern", "lamp", "lotus", "cap", "ball", "trophy", "book", "feather", "note", "plane", "egg", "bulb"].includes(s));
    return {
      things, large, big,
      label: own.name, kind: "own", colours: own.colours.length ? own.colours : BRIGHT,
      still(b) { b.sky(night(own.sky[0] || "#14203c"), night(own.sky[1] || own.sky[0] || "#24406b")); edge[1](b); },
      move(b, t) {
        const more = b.W < 200 ? 2.6 : 1; // on a whole page there is more room above and below
        if (!things.length) return;
        if (own.move === "hang") { b.along(56 / count / more, (x, n) => { const r = chance(n * 13 + 1); const s = (6 + r() * 3) * big; const d = 8 + r() * 24; const a = sin(t * 0.7 + n * 1.9) * 0.08; b.c.strokeStyle = "rgba(255,255,255,.4)"; line(b.c, [[x, 0], [x + sin(a) * d, d]], 0.4); b.put(things[n % things.length], b.k(n), x + sin(a) * (d + s), d + s, s, -a); }); return; }
        if (own.move !== "hang") b.flying({ shapes: things, count: (large ? 26 : 50) * count * more, size: large ? [1.6 * big, 3 * big] : [0.6 * big, 1.2 * big], move: own.move, speed: 3, spin: 0.3, a: 0.45 }, t + 90); // the same far away
        b.flying({ shapes: things, count: (large ? 20 : 48) * count * more, size: large ? [5 * big, 9 * big] : [1.4 * big, 2.8 * big], move: own.move, speed: large ? 5 : 6, flat: own.move === "fall" && !large, spin: large ? 0.15 : 0.6, top: own.move === "cross" ? 10 : -12, low: own.move === "cross" ? 90 : 112 }, t);
      },
      edge: edge[2],
      behind: { shapes: things.length ? things : ["dot"], move: own.move === "hang" ? "float" : own.move, count: 14 * count, size: [1.6 * big, 3.8 * big] },
    };
  }
  /** The pictures of an own animation, ready to be drawn. One that cannot be read is left out. */
  const loadPictures = (own) => Promise.all((own?.pictures || []).map((p) => (p.drawn ? 0 : new Promise((done) => { const img = new Image(); img.onload = () => { p.drawn = img; done(); }; img.onerror = done; img.src = p.data; }))));

  // ---- one picture, and one after the other --------------------------------------------------------------------------------------------------------
  /** Only what flies, for the space behind the page. `quiet` keeps it so dim that the words of the page can be read over it. */
  function behindPage(canvas, what, width, height, dots) {
    const s = what.own ? ownScene(what.own) : { colours: SCENES[what.scene][2], behind: SCENES[what.scene][3] };
    const colours = what.colours?.length ? what.colours : s.colours;
    canvas.width = max(1, Math.round(width * dots));
    canvas.height = max(1, Math.round(height * dots));
    const c = canvas.getContext("2d");
    const scale = max(3.2, min(width, height) / 100) * dots;
    const W = canvas.width / scale;
    const H = canvas.height / scale;
    const b = brush(c, W, scale, colours, 7);
    const f = s.behind;
    const tones = what.colours?.length || !f.tones ? colours : f.tones;
    // muted text (#9fb0c6) keeps a contrast of 4.5 to 1 as long as what is behind it is no lighter than 0.05
    const dim = what.quiet ? min(...tones.map((k) => min(0.5, dimmest(k)))) : 0.85;
    return {
      paint(t, less = 1) {
        c.setTransform(1, 0, 0, 1, 0, 0);
        c.clearRect(0, 0, canvas.width, canvas.height);
        c.setTransform(scale, 0, 0, scale, 0, 0);
        b.flying({ ...f, count: (f.count * 400 * less * max(0.5, H / 130)) / max(W, 130), tones, a: dim, low: H + 8, speed: (f.speed || 6) }, t);
      },
    };
  }
  const PAGE = "#0b1120";
  /** How clear something in this colour must be, so that it stays dark enough behind words. */
  function dimmest(colour) { let a = 0.5; while (a > 0.04 && light(mix(PAGE, colour, a)) > 0.036) a -= 0.02; return a; }

  /** The name under which an own animation stands among the large ones: the same sky, edge and things, with the light, the touch and the opening of the others. */
  function ownName(own) {
    const name = `own ${own.own_id || ""}`;
    const s = ownScene(own);
    const old = new WeakMap();
    const brushOf = (b) => { if (!old.has(b)) old.set(b, brush(b.c, b.W, b.scale, Array.from({ length: b.many }, (_, n) => b.k(n)), 7)); return old.get(b); };
    R.scene(name, { label: s.label, kind: "own", colours: s.colours, layers: [
      ["still", (b) => { s.still(brushOf(b)); b.glow(b.hero, 104, b.wide ? 170 : 110, s.colours[0], 0.34, 0.55); b.glow(b.hero, 104, b.wide ? 90 : 60, "#fff1d0", 0.2, 0.5); }],
      ["live", (b, t) => { R.K.motes(b, t, { count: 26, tones: [b.k(0), b.k(1), "#fff1d0"], a: 0.7 }); s.edge(brushOf(b), t); }],
      ["live", (b, t) => s.move(brushOf(b), t)],
      ["live", (b, t) => { const g = b.act(t); if (g >= 0) burst(brushOf(b), b, g, s); }],
    ] });
    return name;
  }
  /** At a touch everything flies out of the middle, and confetti comes down. */
  function burst(q, b, g, s) {
    const y = 46;
    b.glow(b.hero, y, 40 + g * 20, "#ffe9b0", 0.7 * max(0, 1 - g / 1.4));
    R.K.confetti(b, g, { count: 90, tones: [b.k(0), b.k(1), b.k(2), "#ffffff"], a: min(1, g) });
    if (g > 5 || !s.things.length) return;
    for (let n = 0; n < 46 * (b.less || 1); n += 1) {
      const r = chance(n * 29 + 7);
      const [a, far, size] = [r() * TAU, (1 - Math.exp(-1.7 * g)) * (22 + r() * 62), (s.large ? 3 + r() * 4 : 1.2 + r() * 1.8) * s.big];
      q.put(s.things[n % s.things.length], b.k(n), b.hero + cos(a) * far, y + sin(a) * far * 0.8 + g * g * 2.2, size, r() * 6 + g * (r() - 0.5) * 2, 1, min(1, (5 - g) * 0.7));
    }
  }
  /**
   * Gets a canvas ready, once ready() is through. `what`: { scene or own, colours, words, more, night, after, touched, page, still }. Gives { paint(t), touch, poke }.
   * `kept` holds what was drawn once for this shape. `page`: a whole page and not a strip.
   */
  function prepare(canvas, what, width, height, dots, kept = {}) {
    kept.name ||= what.own ? ownName(what.own) : what.scene;
    return R.prepare(canvas, { ...what, scene: kept.name, own: undefined, now: (what.now ||= {}) }, width, height, dots, R.LEVELS[min(R.level, 2)], kept);
  }

  const MOVES_FOR = 60; // seconds. Then it stands still until somebody opens another section, touches it or comes back
  const DOTS = 1_400_000; // of one picture at most
  const turns = new WeakMap(); // who draws in a canvas last: a picture that comes late does not paint over the next one
  const turn = (canvas) => { const n = (turns.get(canvas) || 0) + 1; turns.set(canvas, n); return () => turns.get(canvas) === n; };
  const middle = (list) => list.sort((a, d) => a - d)[list.length >> 1];

  /**
   * Runs in a canvas on the page. `on.slow()` is told when the device is too slow and it stands still for good, `on.rest()` when it rests, `on.lost()` when
   * the drawing did not come. What a device can do is found out once and holds for all: R.level.
   */
  function run(canvas, what, on = {}) {
    const behind = Boolean(what.behind);
    const mine = turn(canvas);
    const each = behind ? 1000 / 24 - 4 : 24; // milliseconds: 24 pictures a second behind the page, 30 in front. More would not look better, and cost battery
    let [timer, view, began, slept, less, dots, kept, taps] = [0, null, 40, 0, 1, min(window.devicePixelRatio || 1, behind ? 1 : 2), {}, 0];
    let [shown, moving, tooSlow, left, gone, wide, high] = [true, !what.still, false, MOVES_FOR, false, 0, 0];
    const stats = { frames: 0, spent: 0, slowest: 0, level: 0, ready: false };
    let last = 0;
    let recent = [];
    const start = performance.now();
    const now = () => (performance.now() - start) / 1000 - slept + 40; // from the middle of the drawing, so that it is never empty at first
    const again = (same = false) => {
      const box = canvas.getBoundingClientRect();
      if (gone || !stats.ready || !box.width || !box.height || !mine()) return;
      [wide, high] = [box.width, box.height];
      if (!same) kept = {};
      view = behind ? behindPage(canvas, what, wide, high, dots) : prepare(canvas, what, wide, high, min(dots, Math.sqrt(DOTS / (wide * high))), kept);
      stats.level = behind ? stats.level : R.level;
      view.paint(began, less);
    };
    function slower(usual, took) {
      if (behind) {
        if (usual < 14) return;
        stats.level += 1;
        if (stats.level > 2) return true;
        dots = min(dots, stats.level > 1 ? 0.75 : 1); less = 0.5;
      } else {
        if (usual < 8 && took < 20) return; // slower than 20 pictures a second
        if (R.level > 1) return usual > 66 || took > 45; // slower than 9
        R.level += 1;
      }
      again(true);
      return false;
    }
    function frame(at) {
      timer = 0;
      if (!moving || !shown || document.hidden || !view) return;
      timer = requestAnimationFrame(frame);
      if (globalThis.document?.body?.classList.contains("has-large")) { last = 0; return; } // something lies over the page, like a building in 3D, and needs the device for itself
      if (at - last < each || globalThis.R?.busy) return;
      const gap = last ? at - last : 0;
      if (gap < 500) left -= gap / 1000;
      last = at;
      const before = performance.now();
      began = now();
      view.paint(began, less);
      const took = performance.now() - before;
      stats.frames += 1; stats.spent += took; stats.slowest = max(stats.slowest, took);
      if (gap < 1500) recent.push([max(took, gap - each - 20), took]); // the picture may be slow to appear although this script was quick
      if (recent.length >= 24) { // slow device: less in the picture first, then a still one
        const [usual, spent] = [middle(recent.map((r) => r[0])), middle(recent.map((r) => r[1]))];
        recent = [];
        if (slower(usual, spent)) { tooSlow = true; moving = false; on.slow?.(); return; }
      }
      if (left <= 0) { moving = false; asleep = performance.now(); on.rest?.(); }
    }
    let asleep = what.still ? performance.now() : 0;
    const go = () => {
      if (tooSlow || what.still || gone) return;
      left = MOVES_FOR;
      if (asleep) { slept += (performance.now() - asleep) / 1000; asleep = 0; }
      moving = true; last = 0;
      if (!timer) timer = requestAnimationFrame(frame);
    };
    const halt = () => { if (moving) asleep = performance.now(); moving = false; };
    const seen = () => { if (document.hidden) { if (moving && !asleep) asleep = performance.now(); } else if (moving) go(); };
    document.addEventListener("visibilitychange", seen);
    const size = new ResizeObserver(() => { const box = canvas.getBoundingClientRect(); if (abs(box.width - wide) > 1 || abs(box.height - high) > 1) again(); });
    size.observe(canvas);
    const inSight = new IntersectionObserver(([e]) => { shown = e.isIntersecting; if (shown && moving && !timer) { last = 0; timer = requestAnimationFrame(frame); } });
    inSight.observe(canvas);
    const begin = () => { if (gone) return; stats.ready = true; again(); if (moving) go(); };
    if (behind || there(what.own ? "" : what.scene)) begin();
    else ready(what.own ? "" : what.scene).then(begin).catch(() => { if (!gone) on.lost?.(); });
    return {
      go, halt, stats, isMoving: () => moving && !tooSlow,
      /** Somebody touches the drawing there. The first time its surprise comes. Where nothing moves, the picture after it is shown. */
      poke(x, y) {
        if (!view?.poke) return;
        if (moving) { view.poke(x, y, now(), taps += 1); left = MOVES_FOR; } else if (view.touch(x, y, began)) { began += 9; view.paint(began); }
      },
      stop() { gone = true; moving = false; cancelAnimationFrame(timer); size.disconnect(); inSight.disconnect(); document.removeEventListener("visibilitychange", seen); if (mine()) { canvas.width = 1; canvas.height = 1; } },
    };
  }

  /** One still picture, for the choice of the admin. It comes when its drawing is there. */
  async function still(canvas, what, width, height, t = 45) {
    const mine = turn(canvas);
    await ready(what.own ? "" : what.scene);
    if (mine()) prepare(canvas, { ...what, still: true }, width, height, min(globalThis.devicePixelRatio || 1, 2)).paint(t);
  }

  /** The surprise over the whole page. `canvas` lies over everything. Resolves to { away(x, y, key), stop() }: the first touch belongs to the drawing, the next one ends it. */
  async function open(canvas, what, done) {
    await ready(what.own ? "" : what.scene);
    await Promise.race([font(), new Promise((r) => setTimeout(r, 900))]);
    return R.open(canvas, { ...what, scene: what.own ? ownName(what.own) : what.scene, own: undefined, now: {} }, done);
  }

  /**
   * Which evening it is, for the drawings that have one for each: the goddess of the norta, the lights of Hanukkah. `run.nights_from` is the day of the first one, ""
   * if nobody knows. `run.nights`: "long-5" if the fifth lasts two days, "short-5" if the fifth and the sixth fall on one day.
   */
  function evening(run, today) {
    if (run.scene !== "dance" && run.scene !== "candles") return {};
    const most = run.scene === "dance" ? 9 : 8;
    const day = run.nights_from ? Math.round((Date.parse(today) - Date.parse(run.nights_from)) / 864e5) + 1 : 0;
    const [how, which] = (run.nights || "").split("-");
    const n = day - (how === "long" && day > Number(which) ? 1 : 0) + (how === "short" && day > Number(which) ? 1 : 0);
    const night = max(1, min(most, n || 1));
    if (n < 1 || n > most) return { night: run.nights_from || run.scene === "dance" ? night : most, line: "", more: "" };
    return run.scene === "dance" ? { night, line: `${ORDER[night - 1]} norta, Maa ${DEVI[night - 1]}`, more: `${ORDER[night - 1]} norta of Navratri` } : { night, line: `${ORDER[night - 1]} evening`, more: `${ORDER[night - 1]} evening` };
  }

  /** One of the small drawings alone, in a colour of its own. */
  function thing(canvas, shape) {
    const c = canvas.getContext("2d");
    c.setTransform(canvas.width / 2.2, 0, 0, canvas.height / 2.2, canvas.width / 2, canvas.height / 2);
    SHAPES[shape][1](c, BRIGHT[Object.keys(SHAPES).indexOf(shape) % BRIGHT.length]);
  }

  const list = (from) => Object.fromEntries(Object.entries(from).map(([key, v]) => [key, Array.isArray(v) ? v[0] : v]));
  globalThis.festiveDraw = {
    run, still, open, ready, thing, prepare, behindPage, loadPictures, light, night, evening, goddesses: DEVI,
    scenes: Object.fromEntries(Object.entries(SCENES).map(([key, [label, kind, colours]]) => [key, { label, kind, colours }])),
    shapes: list(SHAPES), edges: list(EDGES), moves: MOVES, amounts: Object.keys(AMOUNT),
    withCanvas(make) { newCanvas = make; globalThis.R?.setCanvas(make); },
  };
})();
