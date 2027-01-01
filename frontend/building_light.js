/*
 * How light falls in the detailed 3D view, worked out once for a floor and not for every picture, so that a phone can show it:
 *  - lightIn(): lamps and windows of a room, and the darker corners, as a brightness for every point of its walls, floor and ceiling;
 *  - contactOf(): the soft shadow under and around furniture and along the walls, as one picture for the whole floor.
 * Only numbers in and out, tested without a browser. It is a look, not a calculation of lux: nobody should plan lamps with it.
 */
const buildingLight = (() => {
  const { OUT } = buildingShapes;
  const LAMP = [1.0, 0.95, 0.86];
  const DAY = [0.82, 0.93, 1.08];

  const wished = new WeakMap(); // room -> its lamps as the institution wants them
  let sun = { strong: 1, tint: DAY }; // what comes in through the windows at this time of day
  /** Changes the lamps of a room: `look(lamp, n)` gives {gone, dx, dy, size, bright, color: 0xrrggbb, as} for each. The usual ones without it. Gives those that were taken away. */
  function dressLamps(p, look = null) {
    wished.delete(p);
    if (!look) return [];
    const gone = [];
    const usual = lampsOf(p);
    const lamps = usual.flatMap((l, n) => {
      const is = look(l, n);
      if (is.gone) { gone.push(n); return []; }
      const keep = (v, a, b) => Math.max(a, Math.min(b, v));
      return [{ ...l, n, x: keep(l.x + (is.dx || 0), p.x + 0.1, p.x + p.w - 0.1), y: keep(l.y + (is.dy || 0), p.y + 0.1, p.y + p.d - 0.1), half: l.half * (is.size || 1), thin: l.thin * (is.size || 1), size: is.size || 1, bright: is.bright ?? 1, tint: is.color === undefined ? null : buildingFurniture.rgb(is.color), color: is.color, as: is.as || "" }];
    });
    lamps.usual = usual.length;
    wished.set(p, lamps);
    return gone;
  }
  /** Where the lamps of a room hang: {x, y, half: along x, thin: along y}. In rows, about three metres apart. */
  function lampsOf(p) {
    if (wished.has(p)) return wished.get(p);
    const [cols, lines] = [Math.max(1, Math.round(p.w / 3)), Math.max(1, Math.round(p.d / 3))];
    const lamps = [];
    for (let c = 0; c < cols; c += 1) for (let r = 0; r < lines; r += 1) lamps.push({ x: p.x + (p.w * (c + 0.5)) / cols, y: p.y + (p.d * (r + 0.5)) / lines, half: Math.min(0.6, p.w / 3), thin: Math.min(0.15, p.d / 6), n: lamps.length });
    return lamps;
  }

  /**
   * The light of one room. Gives at(x, height, y, nx, nh, ny): how bright a surface is there that looks along (nx, nh, ny), as red, green and blue
   * around 1. `walls` are those of the floor, `high` is the ceiling, `on`: whether the lamps are.
   */
  function lightIn(p, walls, high, on = true) {
    const lamps = on ? lampsOf(p) : [];
    const windows = [];
    for (const w of walls) {
      if (!w.side || (w.a !== p && w.b !== p)) continue;
      for (const o of w.openings) {
        if (o.kind !== "window" && o.style !== "entrance") continue;
        const [t, h] = [(o.from + o.to) / 2, (o.low + Math.min(o.high, high)) / 2];
        const area = (o.to - o.from) * (Math.min(o.high, high) - o.low);
        const inward = -OUT[w.side];
        windows.push(w.along ? { x: t, h, y: w.at, nx: 0, ny: inward, area } : { x: w.at, h, y: t, nx: inward, ny: 0, area });
      }
    }
    const strong = 1.5 * Math.sqrt(9 / Math.max(5, (p.w * p.d) / Math.max(1, lamps.usual ?? lamps.length))); // a room is lit as well with few lamps as with many
    const glow = on && lamps.length ? lamps.reduce((sum, l) => sum + (l.bright ?? 1), 0) / Math.max(1, lamps.usual ?? lamps.length) : 0;
    const top = 1.1 * Math.max(1, Math.min(1.6, glow)); // brighter lamps than usual are allowed to be seen
    const tinted = lamps.filter((l) => l.tint); // coloured light also comes back coloured from the walls
    const back = [0, 1, 2].map((c) => 1 + (tinted.length / Math.max(1, lamps.length)) * ((tinted.reduce((sum, l) => sum + l.tint[c], 0) / Math.max(1, tinted.length) || 1) - 1) * 0.55);
    const near = (d) => 1 - 0.42 * Math.exp(-Math.max(0, d) / 0.32); // darker where two surfaces meet
    const [x0, x1, y0, y1] = [p.x, p.x + p.w, p.y, p.y + p.d];
    return (x, h, y, nx, nh, ny) => {
      let day = 0;
      const lamp = [0, 0, 0];
      for (const l of lamps) {
        const [dx, dh, dy] = [l.x - x, high - 0.03 - h, l.y - y];
        const far = dx * dx + dh * dh + dy * dy + 0.35;
        if (far > 120) continue;
        const long = Math.sqrt(far);
        const face = (dx * nx + dh * nh + dy * ny) / long;
        if (face > 0) { const k = (face * Math.max(0, dh / long) * (l.bright ?? 1)) / far; const t = l.tint || LAMP; lamp[0] += k * t[0]; lamp[1] += k * t[1]; lamp[2] += k * t[2]; }
      }
      for (const w of windows) {
        const [dx, dh, dy] = [w.x - x, w.h - h, w.y - y];
        const far = dx * dx + dh * dh + dy * dy + 0.6;
        const long = Math.sqrt(far);
        const face = (dx * nx + dh * nh + dy * ny) / long;
        const from = -(dx * w.nx + dy * w.ny) / long;
        if (face > -0.15 && from > 0) day += (w.area * (face + 0.15) * from) / far;
      }
      let corner = 1;
      if (!nh) corner *= near(h) * near(high - h);
      if (!nx) corner *= near(x - x0) * near(x1 - x);
      if (!ny) corner *= near(y - y0) * near(y1 - y);
      const still = (nh < 0 ? 0.62 : 0.44) * corner * (glow > 0.01 ? 0.35 + 0.65 * Math.min(1.25, glow) : windows.length ? 0.42 : 0.2); // what comes back from all the other surfaces
      const most = Math.max(lamp[0], lamp[1], lamp[2]) * strong;
      const l = (most > 0 ? Math.min(top, most) / most : 0) * strong * (0.55 + 0.45 * corner);
      const d = Math.min(0.75, day * 0.32) * sun.strong * (0.6 + 0.4 * corner);
      return [0, 1, 2].map((c) => still * back[c] + l * lamp[c] + d * sun.tint[c]);
    };
  }

  // ---- soft shadows on the floor ------------------------------------------------------------------
  const CELL = 0.1;
  const prints = new Map();
  /** How much a thing keeps the light from the floor below it: points {x, y, dark} around its middle. */
  function printOf(name, solids) {
    if (prints.has(name)) return prints.get(name);
    const cells = new Map();
    const { points, order } = solids;
    for (let n = 0; n < order.length; n += 3) {
      const [a, b, c] = [order[n] * 3, order[n + 1] * 3, order[n + 2] * 3];
      const low = Math.min(points[a + 1], points[b + 1], points[c + 1]);
      if (low > 1.4) continue;
      const dark = 0.95 * Math.exp(-Math.max(0, low) / 0.36);
      const [xa, xb] = [Math.min(points[a], points[b], points[c]), Math.max(points[a], points[b], points[c])];
      const [ya, yb] = [Math.min(points[a + 2], points[b + 2], points[c + 2]), Math.max(points[a + 2], points[b + 2], points[c + 2])];
      const share = Math.min(1, 0.35 + ((xb - xa) * (yb - ya)) / (CELL * CELL)); // a thin leg is less than its cell
      for (let x = Math.round(xa / CELL); x <= Math.round(xb / CELL); x += 1) for (let y = Math.round(ya / CELL); y <= Math.round(yb / CELL); y += 1) { const key = `${x} ${y}`; cells.set(key, Math.max(cells.get(key) || 0, dark * share)); }
    }
    const list = [...cells].map(([key, dark]) => { const [x, y] = key.split(" ").map(Number); return { x: x * CELL, y: y * CELL, dark }; });
    prints.set(name, list);
    return list;
  }

  /**
   * One picture for the floor: {wide, deep, metres: of one point, x, y: its corner, data: 0 where it is dark, 255 where it is not}. `things` as from furnish(), `solidsOf(name)` gives their bodies.
   */
  function contactOf(parts, walls, things, boxes, solidsOf) {
    const [x0, y0] = [Math.min(...parts.map((p) => p.x)), Math.min(...parts.map((p) => p.y))];
    const [w, d] = [Math.max(...parts.map((p) => p.x + p.w)) - x0, Math.max(...parts.map((p) => p.y + p.d)) - y0];
    const metres = Math.max(CELL, Math.max(w, d) / 1500);
    const [wide, deep] = [Math.ceil(w / metres), Math.ceil(d / metres)];
    let dark = new Float32Array(wide * deep);
    const put = (x, y, much) => { const [c, r] = [Math.floor((x - x0) / metres), Math.floor((y - y0) / metres)]; if (c >= 0 && r >= 0 && c < wide && r < deep) { const n = r * wide + c; if (much > dark[n]) dark[n] = much; } };
    for (const t of things) {
      const [s, c] = [Math.sin(t.turn), Math.cos(t.turn)];
      const [kx, ky] = [(t.size || 1) * (t.stretch?.[0] || 1), (t.size || 1) * (t.stretch?.[2] || 1)];
      const all = printOf(t.name, solidsOf(t.name));
      if (kx === 1 && ky === 1) { for (const q of all) put(t.x + q.x * c + q.y * s, t.y - q.x * s + q.y * c, q.dark); continue; }
      const [mx, my] = [Math.ceil(kx), Math.ceil(ky)]; // a larger thing has no holes in its shadow
      for (const q of all) for (let i = 0; i < mx; i += 1) for (let j = 0; j < my; j += 1) { const [u, v] = [(q.x + ((i + 0.5) / mx - 0.5) * CELL) * kx, (q.y + ((j + 0.5) / my - 0.5) * CELL) * ky]; put(t.x + u * c + v * s, t.y - u * s + v * c, q.dark); }
    }
    for (const [bx, low, by, bx1, , by1] of boxes) {
      if (low > 1.2) continue;
      const much = 0.95 * Math.exp(-low / 0.36);
      if (bx1 - bx < 0.12 && by1 - by < 0.12) { put((bx + bx1) / 2, (by + by1) / 2, much * 0.5); continue; }
      for (let x = bx; x <= bx1; x += metres) for (let y = by; y <= by1; y += metres) put(x, y, much);
    }
    for (const wall of walls) {
      for (let t = wall.from; t <= wall.to; t += metres) {
        if (wall.openings.some((o) => o.low < 0.1 && t > o.from && t < o.to)) continue;
        for (const k of [-0.06, 0.06]) put(wall.along ? t : wall.at + k, wall.along ? wall.at + k : t, 0.85);
      }
    }
    const reach = Math.max(1, Math.round(0.16 / metres));
    for (let pass = 0; pass < 2; pass += 1) for (const [step, count, lines, line] of [[1, wide, deep, wide], [wide, deep, wide, 1]]) { // twice along x and along y: soft edges
      const next = new Float32Array(dark.length);
      for (let l = 0; l < lines; l += 1) {
        let sum = 0;
        const start = l * line;
        for (let n = -reach; n < count; n += 1) {
          if (n + reach < count) sum += dark[start + (n + reach) * step];
          if (n - reach - 1 >= 0) sum -= dark[start + (n - reach - 1) * step];
          if (n >= 0) next[start + n * step] = sum / (reach * 2 + 1);
        }
      }
      dark = next;
    }
    const data = new Uint8Array(wide * deep);
    dark.forEach((v, n) => { data[n] = 255 - Math.min(255, v * 1.1 * 255); });
    return { wide, deep, metres, x: x0, y: y0, data };
  }
  // ---- a thing keeps light from itself ------------------------------------------------------------
  const ROUND = new Float64Array(28 * 3); // directions all around, evenly: x, y, z, x, …
  for (let n = 0; n < 28; n += 1) { const y = 1 - (2 * n + 1) / 28; const a = n * 2.39996; const r = Math.sqrt(1 - y * y); ROUND.set([Math.cos(a) * r, y, Math.sin(a) * r], n * 3); }
  /** The colours of a thing, darker where little light comes: under a seat, between books. The floor below it counts, too. */
  function darkened(solids) {
    const { points, normals, colors, order } = solids;
    const [low, high] = [[Infinity, Infinity, Infinity], [-Infinity, -Infinity, -Infinity]];
    for (let n = 0; n < points.length; n += 1) { low[n % 3] = Math.min(low[n % 3], points[n]); high[n % 3] = Math.max(high[n % 3], points[n]); }
    const cell = Math.max(0.04, Math.max(...high.map((h, n) => h - low[n])) / 56);
    const size = high.map((h, n) => Math.ceil((h - low[n]) / cell) + 1);
    const full = new Uint8Array(size[0] * size[1] * size[2]);
    const cellOf = (x, y, z) => {
      const [a, b, c] = [Math.floor((x - low[0]) / cell), Math.floor((y - low[1]) / cell), Math.floor((z - low[2]) / cell)];
      return a < 0 || b < 0 || c < 0 || a >= size[0] || b >= size[1] || c >= size[2] ? -1 : (c * size[1] + b) * size[0] + a;
    };
    for (let n = 0; n < order.length; n += 3) {
      const [p, q, r] = [order[n] * 3, order[n + 1] * 3, order[n + 2] * 3];
      const far = (i, j) => Math.hypot(points[i] - points[j], points[i + 1] - points[j + 1], points[i + 2] - points[j + 2]);
      const parts = Math.max(1, Math.ceil(Math.max(far(p, q), far(p, r), far(q, r)) / cell));
      for (let i = 0; i <= parts; i += 1) for (let j = 0; j <= parts - i; j += 1) {
        const [u, v] = [i / parts, j / parts];
        const at = (k) => points[p + k] * (1 - u - v) + points[q + k] * u + points[r + k] * v;
        const is = cellOf(at(0), at(1), at(2));
        if (is >= 0) full[is] = 1;
      }
    }
    const REACH = 0.55;
    const steps = []; // of a way: [cells, how much what is there keeps away], further apart the further it goes
    for (let t = 1; t * cell < REACH; t += Math.max(1, t * 0.3)) steps.push(t, (1 - (t * cell) / REACH) ** 0.7);
    const floor = low[1] > -0.02 ? -low[1] / cell : -Infinity; // a clock or a fan hangs and has no floor below it
    const [wide, tall, deep] = size;
    const shades = new Float32Array(points.length / 3);
    for (let n = 0; n < shades.length; n += 1) {
      const [nx, ny, nz] = [normals[n * 3], normals[n * 3 + 1], normals[n * 3 + 2]];
      const x = (points[n * 3] - low[0]) / cell + nx * 1.6;
      const y = (points[n * 3 + 1] - low[1]) / cell + ny * 1.6;
      const z = (points[n * 3 + 2] - low[2]) / cell + nz * 1.6;
      let sum = 0;
      let kept = 0;
      for (let k = 0; k < ROUND.length; k += 3) {
        const [dx, dy, dz] = [ROUND[k], ROUND[k + 1], ROUND[k + 2]];
        const face = dx * nx + dy * ny + dz * nz;
        if (face < 0.08) continue;
        const weight = face * (1.15 + dy); // more light comes from above
        sum += weight;
        for (let i = 0; i < steps.length; i += 2) {
          const t = steps[i];
          const h = y + dy * t;
          if (h < floor) { kept += weight * steps[i + 1]; break; }
          const [a, b, c] = [Math.floor(x + dx * t), Math.floor(h), Math.floor(z + dz * t)];
          if (a < 0 || b < 0 || c < 0 || a >= wide || b >= tall || c >= deep) continue;
          if (full[(c * tall + b) * wide + a]) { kept += weight * steps[i + 1]; break; }
        }
      }
      shades[n] = 1 - 0.85 * (sum ? kept / sum : 0);
    }
    return Float32Array.from(colors, (c, n) => c * shades[Math.floor(n / 3)]);
  }
  return { lampsOf, dressLamps, daylight: (d) => { sun = { strong: d?.strong ?? 1, tint: d?.tint || DAY }; }, lightIn, printOf, contactOf, darkened };
})();
