/*
 * The detailed 3D view of a building: walls, floors, light, doors, windows and furniture, drawn by the graphics chip of the phone or
 * computer that shows it, with Three.js (vendor/). Loaded only when somebody opens it (planView.both in plan_view.js), and never needed:
 * a device that cannot do it, or is too slow, gets the simple view of plan_view.js.
 *
 * What is on the plan and what is made up: buildingShapes and buildingFurniture. All pictures on the surfaces are calculated here, so there
 * is nothing to load from anywhere else.
 */
const building3d = (() => {
  const { WALKS, SLAB, THICK, OUT, isAlong, holds } = buildingShapes;
  const { Solids, FLOORS } = buildingFurniture;
  const T = () => window.THREE;
  const CUT = 2.2; // walls of an open floor end here, so that one sees into the rooms
  const EYES = 1.6;
  /** From good to fast. A device goes down by itself when it is too slow, never up again. */
  const LEVELS = [{ ratio: 2, shadow: 2048, plain: false }, { ratio: 1.25, shadow: 1024, plain: false }, { ratio: 1, shadow: 0, plain: true }, { ratio: 0.66, shadow: 0, plain: true }];
  const SLOW = 45; // milliseconds for one picture while it is turned
  const TOO_SLOW = 220; // even at the lowest level: the simple view is better then

  // ---- pictures for the surfaces ------------------------------------------------------------
  const SIZE = 256;
  function random(seed) { let s = seed; return () => { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; }; }
  /** Soft noise that repeats at the edges, 0 to 1. */
  function noise(seed, cells) {
    const next = random(seed);
    const grid = Array.from({ length: cells * cells }, next);
    const at = (x, y) => grid[((y + cells) % cells) * cells + ((x + cells) % cells)];
    const ease = (t) => t * t * (3 - 2 * t);
    return (x, y) => {
      const [gx, gy] = [(x / SIZE) * cells, (y / SIZE) * cells];
      const [ix, iy, fx, fy] = [Math.floor(gx), Math.floor(gy), ease(gx % 1), ease(gy % 1)];
      return (at(ix, iy) * (1 - fx) + at(ix + 1, iy) * fx) * (1 - fy) + (at(ix, iy + 1) * (1 - fx) + at(ix + 1, iy + 1) * fx) * fy;
    };
  }
  const mix = (a, b, t) => a.map((v, n) => v + (b[n] - v) * t);
  const hex = (h) => [(h >> 16) & 255, (h >> 8) & 255, h & 255];
  const speck = (seed) => { const next = random(seed); const all = Array.from({ length: SIZE * SIZE }, next); return (x, y) => all[y * SIZE + x]; };
  const planks = (light, dark, wide, seed, gloss) => { // boards along x
    const [tone, grain, fine] = [random(seed), noise(seed + 1, 32), noise(seed + 2, 8)];
    const tones = Array.from({ length: 64 }, tone);
    return { metres: 2.4, gloss, paint: (x, y) => {
      const row = Math.floor(y / wide);
      const shift = (x + Math.floor(tones[row % 64] * SIZE)) % SIZE;
      const joint = y % wide < 1 || shift < 1;
      const c = mix(hex(light), hex(dark), tones[(row * 7 + (shift > SIZE / 2 ? 13 : 0)) % 64] * 0.55 + grain(x / 4, (y * 7) % SIZE) * 0.3 + fine(x, y) * 0.15);
      return joint ? mix(c, [40, 28, 18], 0.45) : c;
    }, high: (x, y) => (y % wide < 1 ? 0 : 1) };
  };
  const tiles = (one, two, size, joint, metres, gloss, seed = 3) => { const soft = noise(seed, 8); const dots = speck(seed + 5); return { metres, gloss, paint: (x, y) => {
    if (x % size < 1 || y % size < 1) return hex(joint);
    const c = hex((Math.floor(x / size) + Math.floor(y / size)) % 2 ? one : two);
    return mix(c, [120, 112, 100], soft(x, y) * 0.08 + dots(x, y) * 0.05);
  }, high: (x, y) => (x % size < 1 || y % size < 1 ? 0 : 1) }; };
  const cloth = (base, other, seed) => { const [dots, soft] = [speck(seed), noise(seed, 10)]; return { metres: 1.2, gloss: 0.98, paint: (x, y) => mix(hex(base), hex(other), dots(x, y) * 0.5 + soft(x, y) * 0.35) }; };
  const SURFACES = {
    terrazzo: () => { const [dots, soft] = [speck(11), noise(12, 64)]; const chips = [[120, 104, 88], [168, 150, 126], [92, 96, 100], [226, 220, 208]]; return { metres: 1.2, gloss: 0.38, paint: (x, y) => {
      if (x % 128 < 1 || y % 128 < 1) return [176, 168, 154];
      const n = soft(x, y);
      return n > 0.8 ? mix([214, 207, 194], chips[Math.floor(dots(x >> 2, y >> 2) * 4)], 0.5) : mix([216, 210, 198], [196, 188, 174], dots(x, y) * 0.45);
    } }; },
    wood: () => planks(0xd2a878, 0xa9794b, 16, 21, 0.5),
    court: () => planks(0xe3bd85, 0xcf9f62, 8, 31, 0.28),
    carpet: () => cloth(0x5b6d80, 0x43525f, 41),
    red_carpet: () => cloth(0x6e2430, 0x4c1822, 43),
    rubber: () => { const dots = speck(51); return { metres: 1, gloss: 0.9, paint: (x, y) => (dots(x, y) > 0.965 ? [96, 140, 170] : mix([46, 50, 56], [62, 66, 72], dots(y, x))) }; },
    vinyl: () => tiles(0xd7dee0, 0xd2dadc, 128, 0xbfc9cb, 1.2, 0.42, 61),
    tiles: () => tiles(0xe7e2d8, 0xc9c3b8, 64, 0xa39d92, 2.4, 0.3, 63),
    small_tiles: () => tiles(0xdfecef, 0xcfe1e6, 32, 0xf4f7f7, 1.6, 0.28, 65),
    concrete: () => { const [soft, more, dots] = [noise(71, 6), noise(72, 24), speck(73)]; return { metres: 3, gloss: 0.9, paint: (x, y) => mix([190, 187, 180], [150, 148, 143], soft(x, y) * 0.5 + more(x, y) * 0.25 + dots(x, y) * 0.15) }; },
    render: () => { const [soft, dots] = [noise(81, 5), speck(82)]; return { metres: 3, gloss: 0.95, paint: (x, y) => mix([255, 255, 255], [224, 222, 216], soft(x, y) * 0.45 + dots(x, y) * 0.3), high: (x, y) => dots(x, y) * 0.5 }; },
    brick: () => { const tone = Array.from({ length: 512 }, random(91)); const dots = speck(92); return { metres: 1, gloss: 0.92, paint: (x, y) => {
      const row = Math.floor(y / 21.34);
      const sx = (x + (row % 2) * 32) % SIZE;
      if (y % 21.34 < 2.4 || sx % 64 < 2.4) return mix([196, 188, 176], [170, 162, 150], dots(x, y));
      return mix(mix([172, 88, 62], [140, 64, 46], tone[row * 17 + Math.floor(sx / 64)]), [200, 120, 90], dots(x, y) * 0.25);
    }, high: (x, y) => { const row = Math.floor(y / 21.34); return y % 21.34 < 2.4 || ((x + (row % 2) * 32) % SIZE) % 64 < 2.4 ? 0 : 1; } }; },
    grass: () => { const [soft, more, dots] = [noise(101, 5), noise(102, 40), speck(103)]; return { metres: 9, gloss: 1, paint: (x, y) => mix(mix([112, 134, 78], [98, 121, 68], soft(x, y)), [146, 156, 102], more(x, y) * 0.35 * dots(x, y) + dots(y, x) * 0.16) }; },
    paving: () => { const tone = Array.from({ length: 512 }, random(111)); const dots = speck(112); return { metres: 1.6, gloss: 0.92, paint: (x, y) => { const row = Math.floor(y / 32); const sx = (x + (row % 2) * 32) % SIZE; return y % 32 < 1.5 || sx % 64 < 1.5 ? [128, 122, 114] : mix(mix([186, 178, 166], [164, 155, 143], tone[row * 9 + Math.floor(sx / 64)]), [140, 132, 122], dots(x, y) * 0.25); } }; },
  };
  const pictures = new Map(); // made once for the page, shared by all views
  function picture(name) {
    if (!pictures.has(name)) {
      const { metres, gloss, paint, high } = SURFACES[name]();
      const data = new Uint8Array(SIZE * SIZE * 4);
      for (let y = 0; y < SIZE; y += 1) for (let x = 0; x < SIZE; x += 1) { const c = paint(x, y); const n = (y * SIZE + x) * 4; data[n] = c[0]; data[n + 1] = c[1]; data[n + 2] = c[2]; data[n + 3] = 255; }
      let slopes = null;
      if (high) {
        slopes = new Uint8Array(SIZE * SIZE * 4);
        for (let y = 0; y < SIZE; y += 1) for (let x = 0; x < SIZE; x += 1) {
          const [dx, dy] = [high((x + SIZE - 1) % SIZE, y) - high((x + 1) % SIZE, y), high(x, (y + SIZE - 1) % SIZE) - high(x, (y + 1) % SIZE)];
          const long = Math.hypot(dx * 0.6, dy * 0.6, 1);
          slopes.set([((dx * 0.6) / long) * 127 + 128, ((dy * 0.6) / long) * 127 + 128, 127 / long + 128, 255], (y * SIZE + x) * 4);
        }
      }
      pictures.set(name, { metres, gloss, data, slopes });
    }
    return pictures.get(name);
  }

  // ---- one floor as solids, sorted by surface --------------------------------------------------
  const PAINT = 0xf4f1ea;
  const [FRAME, DOOR, CAP] = [0x39424d, 0xb07c4c, 0x59636f];
  const FACADE = [0xf1e8d8, 0xe9dcc6];
  const PANES = [0x5f7f95, 0x54748a, 0x6d8da2, 0x5a7a90, 0x8a9aa0]; // not every window reflects the same
  class Pile {
    constructor() { this.by = new Map(); }
    on(surface) { if (!this.by.has(surface)) this.by.set(surface, new Solids()); return this.by.get(surface); }
  }
  /** A box that lies along a wall: t along it, c across it. */
  const across = (solids, along, t0, t1, c0, c1, y0, y1, color, more) => (along ? solids.box(t0, y0, c0, t1, y1, c1, color, more) : solids.box(c0, y0, t0, c1, y1, t1, color, more));

  /**
   * One wall with its openings, from `base` up to `high`. `closed`: seen from outside only, so the inside is left out and the glass is dark.
   */
  function wall(pile, w, base, high, { closed = false, full = high, brick = false, tint = PAINT } = {}) {
    const { along, side } = w;
    const out = side ? OUT[side] : 0;
    const [c0, c1] = side ? [Math.min(w.at, w.at + out * THICK.outside), Math.max(w.at, w.at + out * THICK.outside)] : [w.at - THICK.inside / 2, w.at + THICK.inside / 2];
    const more = side ? w.corner.map((is) => (is ? THICK.outside : 0)) : [THICK.inside / 2, THICK.inside / 2];
    const [from, to] = [w.from - more[0], w.to + more[1]];
    const [low, up] = along ? ["z", "Z"] : ["x", "X"]; // the two long faces
    const ends = along ? "xX" : "zZ";
    const outer = out < 0 ? low : up;
    const inner = out < 0 ? up : low;
    const skin = brick ? "brick" : "render";
    const shade = (y) => 0.84 + 0.16 * Math.min(1, y / 2); // a wall is a little darker towards the floor
    const solid = (t0, t1, y0, y1) => {
      if (t1 - t0 < 0.005 || y1 - y0 < 0.005) return;
      const light = { foot: shade(y0), top: shade(y1) };
      if (side) {
        across(pile.on(skin), along, t0, t1, c0, c1, base + y0, base + y1, brick ? 0xffffff : tint, { faces: outer + ends });
        if (!closed) across(pile.on("paint"), along, t0, t1, c0, c1, base + y0, base + y1, PAINT, { faces: inner, ...light });
      } else across(pile.on("paint"), along, t0, t1, c0, c1, base + y0, base + y1, PAINT, { faces: low + up + ends, ...light });
      if (y1 >= high - 0.01 && !closed) across(pile.on("cap"), along, t0, t1, c0, c1, base + y1 - 0.01, base + y1 + 0.002, CAP, { faces: "Y" });
      else across(pile.on(side ? skin : "paint"), along, t0, t1, c0, c1, base + y0, base + y1, side && !brick ? tint : PAINT, { faces: `${y1 < high - 0.01 ? "Y" : ""}${y0 > 0.01 ? "y" : ""}` });
    };
    let t = from;
    for (const o of w.openings) {
      solid(t, o.from, 0, high);
      if (o.low > 0) solid(o.from - 0.003, o.to + 0.003, 0, Math.min(o.low, high)); // (a little wider, so that no light comes through the joint)
      if (o.high < high) solid(o.from - 0.003, o.to + 0.003, o.high, high);
      t = o.to;
      (o.kind === "window" ? glazing : doorway)(pile, w, o, base, high, c0, c1, out, closed, full);
    }
    solid(t, to, 0, high);
    if (!closed) { // a skirting board on every side that is inside, broken at the doors
      let s = w.from;
      for (const o of [...w.openings.filter((d) => d.kind === "door"), { from: w.to, to: w.to }]) {
        for (const [c, k] of side ? [[out < 0 ? c1 : c0, -out]] : [[c0, -1], [c1, 1]]) if (o.from - s > 0.05) across(pile.on("paint"), along, s, o.from, Math.min(c, c + k * 0.015), Math.max(c, c + k * 0.015), base, base + 0.1, 0x8b7a66);
        s = o.to;
      }
    }
  }
  function glazing(pile, w, o, base, high, c0, c1, out, closed) {
    const { along } = w;
    const top = Math.min(o.high, high);
    if (top - o.low < 0.1) return;
    const middle = out < 0 ? c0 + 0.09 : c1 - 0.09;
    const bar = (t0, t1, y0, y1, half = 0.03) => across(pile.on("metal"), along, t0, t1, middle - half, middle + half, base + y0, base + y1, FRAME);
    bar(o.from, o.from + 0.05, o.low, top); bar(o.to - 0.05, o.to, o.low, top); bar(o.from, o.to, o.low, o.low + 0.05);
    if (top === o.high) bar(o.from, o.to, top - 0.05, top);
    const parts = Math.max(1, Math.round((o.to - o.from) / 0.95));
    for (let n = 1; n < parts; n += 1) { const t = o.from + ((o.to - o.from) * n) / parts; bar(t - 0.02, t + 0.02, o.low, top); }
    if (top > 2.05 && o.high - o.low > 1.4) bar(o.from, o.to, 2.0, 2.04);
    const pane = closed ? pile.on("dark_glass") : pile.on("glass");
    across(pane, along, o.from, o.to, middle - 0.008, middle + 0.008, base + o.low, base + top, closed ? PANES[Math.floor(Math.abs(o.from * 7.3 + w.at * 3.1 + base)) % PANES.length] : 0xbfe0ec, { faces: along ? "zZ" : "xX" });
    const beyond = (depth) => (out < 0 ? [c0 - depth, c0 + 0.02] : [c1 - 0.02, c1 + depth]);
    across(pile.on("concrete"), along, o.from - 0.05, o.to + 0.05, ...beyond(0.07), base + o.low - 0.06, base + o.low, 0xe9e5dc); // the sill
    if (high > o.high + 0.12 && o.low > 0.5 && o.high < 2.8) across(pile.on("concrete"), along, o.from - 0.15, o.to + 0.15, ...beyond(0.45), base + o.high + 0.05, base + o.high + 0.13, 0xf0ece4); // and a shade against the sun
    if (!closed) across(pile.on("paint"), along, o.from, o.to, Math.min(w.at, middle), Math.max(w.at, middle), base + o.low - 0.02, base + o.low + 0.01, 0xe8e2d6, { faces: "Y" });
  }
  function doorway(pile, w, o, base, high, c0, c1, out, closed, full) {
    const { along } = w;
    const top = Math.min(o.high, high);
    const [a, b] = [c0 - 0.02, c1 + 0.02];
    const color = o.style === "room" ? 0x8a5f38 : FRAME;
    const metal = pile.on("metal");
    for (const [t0, t1] of [[o.from, o.from + 0.06], [o.to - 0.06, o.to]]) across(metal, along, t0, t1, a, b, base, base + top, color);
    if (top === o.high) across(metal, along, o.from, o.to, a, b, base + top - 0.06, base + top, color);
    across(pile.on("concrete"), along, o.from, o.to, c0, c1, base - 0.02, base + 0.012, 0xb9b2a6, { faces: "Y" });
    const middle = (c0 + c1) / 2;
    const [t0, t1] = [o.from + 0.06, o.to - 0.06];
    if (o.style === "lift") {
      for (const [s, e] of [[t0, (t0 + t1) / 2 - 0.005], [(t0 + t1) / 2 + 0.005, t1]]) across(metal, along, s, e, middle - 0.03, middle + 0.03, base, base + top, 0xb9c2ca);
      return;
    }
    if (o.style === "entrance") { // two leaves of glass, half open
      for (const [hinge, k] of [[t0, 1], [t1, -1]]) {
        const long = (t1 - t0) / 2;
        const [s, e] = closed ? [Math.min(hinge, hinge + k * long), Math.max(hinge, hinge + k * long)] : [Math.min(hinge, hinge + k * 0.05), Math.max(hinge, hinge + k * 0.05)];
        const [p, q] = closed ? [middle - 0.02, middle + 0.02] : [Math.min(middle, middle - out * long), Math.max(middle, middle - out * long)];
        across(pile.on(closed ? "dark_glass" : "glass"), along, s, e, p, q, base + 0.1, base + top - 0.06, closed ? PANES[0] : 0xa9d3e2);
        for (const y of [0.0, 1.0]) across(metal, along, s, e, p, q, base + y, base + y + 0.1, FRAME);
      }
      if (out && full >= o.high) { // a roof over the entrance
        const [p, q] = out < 0 ? [c0 - 1.9, c0] : [c1, c1 + 1.9];
        if (high >= 2.6) {
          across(pile.on("concrete"), along, o.from - 0.9, o.to + 0.9, p, q, base + 2.62, base + 2.82, 0xf0ece4);
          for (const t of [o.from - 0.75, o.to + 0.63]) across(metal, along, t, t + 0.12, out < 0 ? p + 0.1 : q - 0.22, out < 0 ? p + 0.22 : q - 0.1, base - 0.1, base + 2.62, FRAME);
        }
      }
      return;
    }
    // a leaf that stands open into the room
    const long = t1 - t0 > 1.3 ? (t1 - t0) / 2 : t1 - t0;
    const leaf = pile.on("paint");
    for (const [hinge, k] of t1 - t0 > 1.3 ? [[t0, 1], [t1, -1]] : [[t0, 1]]) {
      const edge = o.into > 0 ? c1 : c0;
      const [p, q] = [Math.min(edge, edge + o.into * long), Math.max(edge, edge + o.into * long)];
      const [s, e] = [Math.min(hinge, hinge + k * 0.045), Math.max(hinge, hinge + k * 0.045)];
      across(leaf, along, s, e, p, q, base + 0.01, base + top - 0.07, o.style === "stairs" ? 0x9aa9b5 : DOOR);
      across(metal, along, s - 0.03, e + 0.03, o.into > 0 ? q - 0.12 : p + 0.08, o.into > 0 ? q - 0.08 : p + 0.12, base + 0.98, base + 1.02, 0xc7ccd1);
      if (o.style === "stairs") across(pile.on("glass"), along, s - 0.002, e + 0.002, p + long * 0.3, q - long * 0.3, base + 1.1, base + 1.8, 0xbfe0ec);
    }
  }

  function stairs(pile, p, base, storey, { up, below, high }) {
    const { frame, steps, landing } = buildingShapes.stepsOf(p, storey);
    const put = (s, low) => {
      const [[x0, y0], [x1, y1]] = [frame.at(s.u0, s.v0), frame.at(s.u1, s.v1)];
      pile.on("concrete").box(Math.min(x0, x1), base + low + s.top - (s.landing ? 0.2 : 0.3), Math.min(y0, y1), Math.max(x0, x1), base + low + s.top, Math.max(y0, y1), 0xeae6de);
      if (!s.landing) { // a handrail between the flights
        const u = s.u0 < frame.wide / 2 - 0.2 ? s.u1 : s.u0;
        const [[a, b], [c, d]] = [frame.at(u - 0.02, s.v0), frame.at(u + 0.02, s.v1)];
        pile.on("metal").box(Math.min(a, c), base + low + s.top + 0.88, Math.min(b, d), Math.max(a, c), base + low + s.top + 0.93, Math.max(b, d), FRAME);
        pile.on("metal").box(Math.min(a, c), base + low + s.top, Math.min(b, d) + 0.05, Math.max(a, c), base + low + s.top + 0.9, Math.min(b, d) + 0.08, FRAME);
      }
    };
    if (up) steps.filter((s) => s.top <= high + 0.05).forEach((s) => put(s, 0));
    if (below) {
      steps.forEach((s) => put(s, -storey));
      const [[x0, y0], [x1, y1]] = [frame.at(0, 0), frame.at(frame.wide, landing)];
      pile.on("concrete").box(Math.min(x0, x1), base - SLAB, Math.min(y0, y1), Math.max(x0, x1), base, Math.max(y0, y1), 0xeae6de);
      const inner = pile.on("paint"); // the shaft goes on downwards
      inner.face([[p.x, base - storey, p.y], [p.x + p.w, base - storey, p.y], [p.x + p.w, base, p.y], [p.x, base, p.y]], [0, 0, 1], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      inner.face([[p.x + p.w, base - storey, p.y + p.d], [p.x, base - storey, p.y + p.d], [p.x, base, p.y + p.d], [p.x + p.w, base, p.y + p.d]], [0, 0, -1], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      inner.face([[p.x, base - storey, p.y + p.d], [p.x, base - storey, p.y], [p.x, base, p.y], [p.x, base, p.y + p.d]], [1, 0, 0], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      inner.face([[p.x + p.w, base - storey, p.y], [p.x + p.w, base - storey, p.y + p.d], [p.x + p.w, base, p.y + p.d], [p.x + p.w, base, p.y]], [-1, 0, 0], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      pile.on("concrete").face([[p.x, base - storey, p.y + p.d], [p.x + p.w, base - storey, p.y + p.d], [p.x + p.w, base - storey, p.y], [p.x, base - storey, p.y]], [0, 1, 0], 0x8d8a84, [[0, 0], [1, 0], [1, 1], [0, 1]]);
    }
  }

  /** The outside of one floor: outer walls, windows, the edge of the ceiling, and the roof where nothing stands on it. */
  function outsideOf(plan, f) {
    const pile = new Pile();
    const { storey, floors } = plan;
    const base = (f - 1) * storey;
    const parts = plan.on(f);
    const over = f < floors ? plan.on(f + 1) : [];
    const covered = (x, y) => over.some((p) => holds(p, x, y));
    for (const w of plan.walls(f)) {
      if (!w.side) continue;
      const p = w.a || w.b;
      const out = OUT[w.side];
      const brick = ["stairs", "lift", "washroom"].includes(p.kind);
      wall(pile, w, base, storey, { closed: true, brick, tint: FACADE[brick ? 1 : 0] });
      const edge = w.at + out * THICK.outside;
      const [t0, t1] = [w.from - (w.corner[0] ? THICK.outside + 0.04 : 0), w.to + (w.corner[1] ? THICK.outside + 0.04 : 0)];
      const strip = (depth, y0, y1, color, surface = "concrete") => across(pile.on(surface), w.along, t0, t1, Math.min(edge - out * 0.05, edge + out * depth), Math.max(edge - out * 0.05, edge + out * depth), y0, y1, color);
      if (!brick) strip(0.04, base + storey - SLAB, base + storey, 0xd9d2c4);
      if (f === 1 && !w.openings.some((o) => o.kind === "door")) strip(0.05, base - 0.15, base + 0.3, 0xa8a298);
      // a parapet where the roof is: looked at a little inside of the wall, in pieces of about a metre
      const count = Math.max(1, Math.round((w.to - w.from) / 1.0));
      const cell = (n) => w.from + ((w.to - w.from) * n) / count;
      for (let n = 0, start = -1; n <= count; n += 1) {
        const t = cell(n + 0.5);
        const open = n < count && !(w.along ? covered(t, w.at - out * 0.4) : covered(w.at - out * 0.4, t));
        if (open && start < 0) start = n;
        if (!open && start >= 0) {
          const [a, b] = [start === 0 ? t0 : cell(start), n === count ? t1 : cell(n)];
          const [c, d] = [Math.min(w.at + out * 0.1, edge), Math.max(w.at + out * 0.1, edge)];
          across(pile.on(brick ? "brick" : "render"), w.along, a, b, c, d, base + storey, base + storey + 0.75, brick ? 0xffffff : FACADE[0]);
          across(pile.on("concrete"), w.along, a, b, c - 0.04, d + 0.04, base + storey + 0.75, base + storey + 0.82, 0xe9e5dc);
          start = -1;
        }
      }
    }
    for (const p of parts) {
      if (f > 1) pile.on("concrete").box(p.x, base, p.y, p.x + p.w, base + 0.1, p.y + p.d, 0xd6d1c6, { faces: "y" }); // from below, where a floor stands over nothing
      pile.on("roof").box(p.x, base + storey - 0.1, p.y, p.x + p.w, base + storey - 0.03, p.y + p.d, 0xd6d1c6, { faces: "Y" });
      if (f === floors && floors > 1 && p.kind === "stairs") { // the stairs come out on the roof under a small house
        pile.on("brick").box(p.x, base + storey, p.y, p.x + p.w, base + storey + 2.5, p.y + p.d, 0xffffff, { faces: "xXzZ" });
        pile.on("concrete").box(p.x - 0.25, base + storey + 2.5, p.y - 0.25, p.x + p.w + 0.25, base + storey + 2.68, p.y + p.d + 0.25, 0xe9e5dc);
      }
    }
    return { pile, things: [] };
  }

  /** One floor to look into, or with `inside` to stand in: then the walls go up to the ceiling. */
  function openFloor(plan, f, inside, plain) {
    const pile = new Pile();
    const { storey, floors } = plan;
    const base = (f - 1) * storey;
    const full = storey - SLAB;
    const high = inside ? full : Math.min(CUT, full);
    const parts = plan.on(f);
    const walls = plan.walls(f);
    const things = [];
    for (const w of walls) {
      const p = w.side ? w.a || w.b : null;
      const brick = Boolean(p) && ["stairs", "lift", "washroom"].includes(p.kind);
      wall(pile, w, base, high, { full, brick, tint: FACADE[brick ? 1 : 0] });
      if (w.side) { const out = OUT[w.side]; const edge = w.at + out * THICK.outside; across(pile.on("concrete"), w.along, w.from - (w.corner[0] ? THICK.outside : 0), w.to + (w.corner[1] ? THICK.outside : 0), Math.min(w.at, edge + out * 0.03), Math.max(w.at, edge + out * 0.03), base - SLAB, base, 0xd9d2c4); }
      // the corner between wall and floor is a little darker, as it is in a real room
      for (const k of w.side ? [-OUT[w.side]] : [-1, 1]) {
        const c = w.at + (w.side ? 0 : (k * THICK.inside) / 2);
        const e = c + k * 0.55;
        const s = pile.on("shade");
        const y = base + 0.006;
        const corners = w.along ? [[w.from, y, c], [w.to, y, c], [w.to, y, e], [w.from, y, e]] : [[c, y, w.from], [c, y, w.to], [e, y, w.to], [e, y, w.from]];
        s.face(corners, [0, 1, 0], 0xffffff, [[0, 0], [1, 0], [1, 1], [0, 1]], [1, 1, 0, 0]);
      }
    }
    parts.forEach((p, n) => {
      const surface = FLOORS[p.kind] || "terrazzo";
      const below = p.kind === "stairs" && f > 1;
      if (!below) pile.on(surface).box(p.x, base - 0.05, p.y, p.x + p.w, base, p.y + p.d, 0xffffff, { faces: "Y" });
      if (p.kind === "stairs") stairs(pile, p, base, storey, { up: f < floors, below, high });
      if (inside && p.kind !== "stairs") {
        pile.on("ceiling").box(p.x, base + high, p.y, p.x + p.w, base + high + 0.05, p.y + p.d, 0xe4e1da, { faces: "y" });
        pile.on("concrete").box(p.x - 0.27, base + high + 0.02, p.y - 0.27, p.x + p.w + 0.27, base + storey, p.y + p.d + 0.27, 0xd9d2c4); // no sun through the joints
        const [cols, lines] = [Math.max(1, Math.round(p.w / 3)), Math.max(1, Math.round(p.d / 3))];
        for (let c = 0; c < cols; c += 1) for (let r = 0; r < lines; r += 1) { const [x, y] = [p.x + (p.w * (c + 0.5)) / cols, p.y + (p.d * (r + 0.5)) / lines]; const half = Math.min(0.6, p.w / 3); pile.on("lamp").box(x - half, base + high - 0.05, y - 0.12, x + half, base + high - 0.01, y + 0.12, 0xfffbef, { faces: "xXzZy" }); }
      }
      if (p.kind === "lift") pile.on("metal").box(p.x + 0.1, base + 0.01, p.y + 0.1, p.x + p.w - 0.1, base + 0.03, p.y + p.d - 0.1, 0x8d969f, { faces: "Y" });
      const what = p.kind === "corridor" ? buildingFurniture.furnishCorridor(p, walls, n) : buildingFurniture.furnish(p, buildingShapes.frameOf(p, buildingShapes.frontOf(p)), storey);
      const floor = pile.on("things");
      for (const [x0, y0, z0, x1, y1, z1, color] of what.boxes) if (y1 <= high + 0.02 || inside) floor.box(x0, base + y0, z0, x1, base + y1, z1, color); else if (y0 < high) floor.box(x0, base + y0, z0, x1, base + high, z1, color);
      things.push(...what.things.map((t) => ({ ...t, base })));
    });
    return { pile, things, plain };
  }

  /** Lawn, paths to the entrances and some trees, so that the building stands somewhere. Made up, too. */
  function ground(plan) {
    const pile = new Pile();
    const { w, d } = plan.size;
    const far = 900;
    pile.on("grass").box(-far, -0.4, -far, w + far, -0.14, d + far, 0xffffff, { faces: "Y" });
    pile.on("paving").box(-2.2, -0.16, -2.2, w + 2.2, -0.12, d + 2.2, 0xffffff, { faces: "Y" });
    const paths = [];
    for (const one of plan.walls(1)) {
      for (const o of one.openings) {
        if (o.style !== "entrance" || !one.side) continue;
        const out = OUT[one.side];
        const [c0, c1] = [one.at + out * THICK.outside, one.at + out * 14];
        const box = one.along ? [o.from - 0.8, Math.min(c0, c1), o.to + 0.8, Math.max(c0, c1)] : [Math.min(c0, c1), o.from - 0.8, Math.max(c0, c1), o.to + 0.8];
        paths.push(box);
        pile.on("paving").box(box[0], -0.16, box[1], box[2], -0.1, box[3], 0xf3eee4, { faces: "Y" });
        across(pile.on("concrete"), one.along, o.from - 0.6, o.to + 0.6, Math.min(c0, c0 + out * 1.4), Math.max(c0, c0 + out * 1.4), -0.15, -0.01, 0xd9d2c4);
      }
    }
    const things = [];
    let s = 7;
    const next = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
    const around = [];
    for (let x = -4; x < w + 6; x += 7.5) around.push([x, -7.5], [x, d + 7.5]);
    for (let y = -2; y < d + 4; y += 7.5) around.push([-8, y], [w + 8, y]);
    around.forEach(([x, y], n) => {
      const [px, py] = [x + next() * 3 - 1.5, y + next() * 3 - 1.5];
      if (paths.some((b) => px > b[0] - 2 && px < b[2] + 2 && py > b[1] - 2 && py < b[3] + 2)) return;
      things.push({ name: n % 4 === 3 ? "bush" : "tree", x: px, y: py, turn: next() * 6, size: 0.75 + next() * 0.55, base: -0.14 });
    });
    for (const [x0, y0, x1, y1] of paths) things.push({ name: "lamp", x: x1 - x0 < y1 - y0 ? x0 - 0.5 : (x0 + x1) / 2, y: x1 - x0 < y1 - y0 ? (y0 + y1) / 2 : y0 - 0.5, turn: 0, base: -0.14 });
    return { pile, things };
  }

  /** The plan of one building with what is calculated from it, kept as long as the plan is the same. */
  function planOf({ parts, storey, floors, size }) {
    const [on, walls] = [new Map(), new Map()];
    const plan = { parts, storey, floors, size,
      on: (f) => { if (!on.has(f)) on.set(f, parts.filter((p) => p.floor === f)); return on.get(f); },
      walls: (f) => { if (!walls.has(f)) walls.set(f, buildingShapes.wallsOf(plan.on(f), storey - SLAB)); return walls.get(f); } };
    return plan;
  }

  // ---- drawing ------------------------------------------------------------------------------------
  /**
   * `canvas`: for the graphics chip, `names`: a second one over it for the words. `scene`: as for planView.solid, and {floor, outside, isFree}.
   * `press`: gets the part that somebody pressed, or null. `tell({where, slow, lost})`: what the page should say.
   */
  function solid(canvas, names, scene, press, tell = () => {}, options = {}) {
    const THREE = T();
    const renderer = options.renderer || new THREE.WebGLRenderer({ canvas, antialias: true });
    const gl = renderer.getContext();
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    const chip = String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER) || "");
    const noChip = /swiftshader|llvmpipe|softpipe|basic render|software/i.test(chip);
    let level = options.level ?? (noChip ? 3 : (navigator.deviceMemory || 8) <= 2 || (navigator.hardwareConcurrency || 8) <= 2 ? 2 : 0);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.shadowMap.autoUpdate = false;
    renderer.info.autoReset = false;
    const world = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 2000);
    const sun = new THREE.DirectionalLight(0xfff1d8, 3.1);
    const sky = new THREE.HemisphereLight(0xdcebff, 0x9c8f7a, 0.9);
    const fill = new THREE.DirectionalLight(0xe6eeff, 0.45); // so that two walls in the shade do not look the same
    fill.position.set(0.7, 0.35, -0.6);
    world.add(sun, sun.target, sky, fill);
    world.fog = new THREE.Fog(new THREE.Color().setRGB(0.8, 0.88, 0.95, THREE.SRGBColorSpace), 100, 1000);

    // the sky, also what windows and floors reflect
    const dome = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.ShaderMaterial({ side: THREE.DoubleSide, depthWrite: false, fog: false, toneMapped: false,
      vertexShader: "varying vec3 way; void main() { way = position; vec4 p = projectionMatrix * vec4(mat3(modelViewMatrix) * position, 1.0); gl_Position = p.xyww; }",
      uniforms: { below: { value: new THREE.Color(0.8, 0.88, 0.95) } },
      fragmentShader: "varying vec3 way; uniform vec3 below; void main() { float h = normalize(way).y; vec3 c = mix(vec3(0.80, 0.88, 0.95), vec3(0.30, 0.52, 0.80), pow(clamp(h, 0.0, 1.0), 0.6)); if (h < 0.0) c = mix(vec3(0.80, 0.88, 0.95), below, clamp(-h * 5.0, 0.0, 1.0)); gl_FragColor = vec4(c, 1.0); }" }));
    dome.geometry = geometryOf(new Solids().ball(0, 0, 0, 1, 1, 1, 0xffffff, { rows: 16, sides: 24 }), false);
    dome.frustumCulled = false;
    dome.renderOrder = -1;
    world.add(dome);
    {
      const around = new THREE.Scene();
      const copy = dome.clone();
      copy.material = dome.material.clone();
      copy.material.uniforms.below.value.setRGB(0.5, 0.52, 0.45); // the lawn, in what windows reflect
      around.add(copy);
      const maker = new THREE.PMREMGenerator(renderer);
      world.environment = maker.fromScene(around, 0, 0.1, 10).texture;
      world.environmentIntensity = 0.42;
      maker.dispose();
    }

    function geometryOf(solids, withUv = true) {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(solids.points), 3));
      g.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(solids.normals), 3));
      g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(solids.colors), 3));
      if (withUv) g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(solids.uv), 2));
      g.setIndex(new THREE.BufferAttribute(solids.points.length / 3 > 65535 ? new Uint32Array(solids.order) : new Uint16Array(solids.order), 1));
      return g;
    }
    const materials = new Map();
    function materialOf(surface) {
      if (materials.has(surface)) return materials.get(surface);
      const plainOnes = {
        paint: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9 }), things: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.62 }),
        cap: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 1 }), metal: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.42, metalness: 0.55 }),
        glass: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.06, metalness: 0.1, transparent: true, opacity: 0.28, depthWrite: false }),
        dark_glass: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.12, metalness: 0.9, envMap: world.environment, envMapIntensity: 1.15 }),
        ceiling: () => new THREE.MeshBasicMaterial({ vertexColors: true }), lamp: () => new THREE.MeshBasicMaterial({ color: 0xfffaf0, toneMapped: false }),
        shade: () => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1,
          vertexShader: "attribute vec3 color; varying float dark; void main() { dark = color.r; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }", fragmentShader: "varying float dark; void main() { gl_FragColor = vec4(0.05, 0.04, 0.03, dark * dark * 0.42); }" }),
      };
      let m;
      if (plainOnes[surface]) m = plainOnes[surface]();
      else {
        const p = picture(surface === "roof" ? "concrete" : surface);
        const texture = (data, space) => { const t = new THREE.DataTexture(data, SIZE, SIZE); t.wrapS = THREE.RepeatWrapping; t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true; t.colorSpace = space; t.anisotropy = Math.min(noChip ? 1 : 4, renderer.capabilities.getMaxAnisotropy()); t.repeat.set(1 / p.metres, 1 / p.metres); t.needsUpdate = true; return t; };
        m = new THREE.MeshStandardMaterial({ vertexColors: true, map: texture(p.data, THREE.SRGBColorSpace), roughness: p.gloss });
        if (p.slopes && !LEVELS[level].plain) m.normalMap = texture(p.slopes, THREE.NoColorSpace);
      }
      materials.set(surface, m);
      return m;
    }
    const NO_SHADOW = ["glass", "shade", "lamp", "ceiling", "grass", "paving"];
    const shapes = new Map(); // of the things, shared by all floors
    function groupOf({ pile, things, plain = LEVELS[level].plain }) {
      const group = new THREE.Group();
      for (const [surface, solids] of pile.by) {
        if (!solids.order.length) continue;
        const mesh = new THREE.Mesh(geometryOf(solids), materialOf(surface));
        mesh.castShadow = !NO_SHADOW.includes(surface);
        mesh.receiveShadow = !["glass", "shade", "lamp"].includes(surface);
        if (surface === "glass" || surface === "shade") mesh.renderOrder = surface === "glass" ? 2 : 1;
        group.add(mesh);
      }
      const matrix = new THREE.Matrix4();
      const size = new THREE.Vector3();
      for (const [name, some] of Map.groupBy ? Map.groupBy(things, (t) => t.name) : things.reduce((m, t) => m.set(t.name, [...(m.get(t.name) || []), t]), new Map())) {
        const key = `${name}${plain}`;
        if (!shapes.has(key)) shapes.set(key, geometryOf(buildingFurniture.thing(name, plain), false));
        const mesh = new THREE.InstancedMesh(shapes.get(key), materialOf("things"), some.length);
        some.forEach((t, n) => { matrix.makeRotationY(t.turn).scale(size.setScalar(t.size || 1)).setPosition(t.x, t.base, t.y); mesh.setMatrixAt(n, matrix); });
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        group.add(mesh);
      }
      return group;
    }
    const kept = new Map(); // what has been built for this plan
    let plan = null;
    function group(key, make) {
      if (!kept.has(key)) { const g = groupOf(make()); kept.set(key, g); world.add(g); }
      return kept.get(key);
    }
    function forget(which = () => true) {
      for (const [key, g] of kept) {
        if (!which(key)) continue;
        world.remove(g);
        g.traverse((m) => { if (m.isInstancedMesh) m.dispose(); else if (m.isMesh) m.geometry.dispose(); });
        kept.delete(key);
      }
    }

    // ---- where one looks from ---------------------------------------------------------------------
    const look = { yaw: -0.6, pitch: 0.42, zoom: 1, apart: 1 };
    let turned = false; // by somebody: from then on the view is not chosen for them
    let inside = null; // {x, y, floor, yaw, pitch}, when somebody stands in the building
    let middle = null; // what the view turns around, if not the middle of the building
    const now = { yaw: look.yaw, pitch: look.pitch, far: 0, x: 0, y: 0, z: 0, fov: 32 }; // on the screen
    let want = { ...now };
    let shown = null; // the scene that is drawn
    let mode = "";
    let bounds = null;
    const calm = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

    function aim() {
      if (inside) {
        want = { yaw: inside.yaw, pitch: inside.pitch, far: 0, x: inside.x, y: (inside.floor - 1) * plan.storey + EYES, z: inside.y, fov: 68 };
        return;
      }
      const { x0, x1, y0, y1, z0, z1 } = bounds;
      const [cx, cy, cz] = middle || [(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2];
      const [mx, my, mz] = [(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2];
      const [sy, cosy, sp, cp] = [Math.sin(look.yaw), Math.cos(look.yaw), Math.sin(look.pitch), Math.cos(look.pitch)];
      const ty = Math.tan((32 * Math.PI) / 360);
      const tx = ty * camera.aspect;
      let far = 1;
      for (const x of [x0, x1]) for (const y of [y0, y1]) for (const z of [z0, z1]) { // so far away that every corner is in the picture
        const [dx, dy, dz] = [x - mx, y - my, z - mz];
        const right = dx * cosy - dz * sy;
        const near = (dx * sy + dz * cosy) * cp + dy * sp;
        const up = dy * cp - (dx * sy + dz * cosy) * sp;
        far = Math.max(far, near + Math.abs(right) / tx, near + Math.abs(up) / ty);
      }
      want = { yaw: look.yaw, pitch: look.pitch, far: (far * 1.03) / look.zoom, x: cx, y: cy, z: cz, fov: 32 };
    }
    function place() {
      const { yaw, pitch, far, x, y, z } = now;
      camera.fov = now.fov;
      camera.near = far ? Math.max(0.5, far / 60) : 0.08;
      camera.far = far ? far * 4 + 400 : 400;
      if (far) {
        camera.position.set(x + Math.sin(yaw) * Math.cos(pitch) * far, y + Math.sin(pitch) * far, z + Math.cos(yaw) * Math.cos(pitch) * far);
        camera.lookAt(x, y, z);
      } else {
        camera.position.set(x, y, z);
        camera.lookAt(x + Math.sin(yaw) * Math.cos(pitch), y + Math.sin(pitch), z + Math.cos(yaw) * Math.cos(pitch));
      }
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld();
    }

    // ---- the way, the chosen room -------------------------------------------------------------------
    let marks = new THREE.Group();
    const flat = (color, opacity, through) => new THREE.MeshBasicMaterial({ color, transparent: true, opacity, depthTest: !through, depthWrite: false, side: THREE.DoubleSide, toneMapped: false });
    const inks = { way: flat(0xfde047, 1, false), wayBehind: flat(0xfde047, 0.62, true), arrow: flat(0x9a3412, 1, false), room: flat(0xfde047, 0.16, false), edge: flat(0xfde047, 0.95, true), wrong: flat(0xdc2626, 0.42, false) };
    function drawMarks({ lines = [], chosen, isWrong = () => false }) {
      world.remove(marks);
      marks.traverse((m) => m.geometry?.dispose());
      marks = new THREE.Group();
      const add = (solids, ink, order) => { if (!solids.order.length) return; const m = new THREE.Mesh(geometryOf(solids, false), inks[ink]); m.renderOrder = order; marks.add(m); };
      const visible = (f) => mode === "outside" || f === (inside ? inside.floor : shown.floor);
      for (const line of lines.filter((l) => visible(l.floor))) {
        const y = (line.floor - 1) * plan.storey + 0.05;
        const [ribbon, arrows] = [new Solids(), new Solids()];
        line.points.forEach(([x, z], n) => {
          ribbon.post(x, y - 0.01, z, 0.01, 0.24, 0xffffff, { sides: 12 });
          if (!n) return void ribbon.post(x, y - 0.01, z, 0.012, 0.42, 0xffffff, { sides: 18 });
          const [px, pz] = line.points[n - 1];
          const long = Math.hypot(x - px, z - pz);
          if (long < 0.01) return;
          const [ux, uz] = [(x - px) / long, (z - pz) / long];
          const at = (t, s, h = y) => [px + ux * t - uz * s, h, pz + uz * t + ux * s];
          ribbon.face([at(0, -0.24), at(0, 0.24), at(long, 0.24), at(long, -0.24)], [0, 1, 0], 0xffffff, [[0, 0], [1, 0], [1, 1], [0, 1]]);
          for (let t = 1; t < long - 0.5; t += 1.6) arrows.face([at(t - 0.12, -0.12, y + 0.012), at(t - 0.12, 0.12, y + 0.012), at(t + 0.16, 0.001, y + 0.012), at(t + 0.16, -0.001, y + 0.012)], [0, 1, 0], 0xffffff, [[0, 0], [1, 0], [1, 1], [0, 1]]);
        });
        add(ribbon, "wayBehind", 4); add(ribbon, "way", 5); add(arrows, "arrow", 6);
      }
      for (const p of plan.parts) {
        const wrong = isWrong(p);
        if ((p.id !== chosen && !wrong) || !visible(p.floor)) continue;
        const y = (p.floor - 1) * plan.storey + 0.03;
        if (mode !== "outside") add(new Solids().box(p.x, y - 0.01, p.y, p.x + p.w, y, p.y + p.d, 0xffffff, { faces: "Y" }), wrong ? "wrong" : "room", 3);
        if (p.id === chosen && !inside) {
          const s = new Solids();
          const h = mode === "outside" ? plan.storey : 0.02;
          for (const [a, b, c, d] of [[p.x, p.y, p.x + p.w, p.y], [p.x, p.y + p.d, p.x + p.w, p.y + p.d], [p.x, p.y, p.x, p.y + p.d], [p.x + p.w, p.y, p.x + p.w, p.y + p.d]]) for (const e of mode === "outside" ? [0, h] : [0]) s.box(a - 0.05, y + e, b - 0.05, c + 0.05, y + e + 0.04, d + 0.05, 0xffffff);
          if (mode === "outside") for (const x of [p.x, p.x + p.w]) for (const z of [p.y, p.y + p.d]) s.box(x - 0.05, y, z - 0.05, x + 0.05, y + h, z + 0.05, 0xffffff);
          add(s, "edge", 7);
        }
      }
      world.add(marks);
    }

    // ---- the words: written over the picture, so that they are sharp at every size --------------------
    const g = names.getContext("2d");
    const spot = new THREE.Vector3();
    function drawNames(wide, high, ratio) {
      const { chosen, isFree = () => false } = shown;
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      g.clearRect(0, 0, wide, high);
      if (mode === "outside") return;
      const f = inside ? inside.floor : shown.floor;
      const taken = [];
      const all = plan.on(f).filter((p) => p.kind !== "corridor").map((p) => {
        spot.set(p.x + p.w / 2, (f - 1) * plan.storey + (inside ? 2.3 : 1.3), p.y + p.d / 2);
        const metres = spot.distanceTo(camera.position);
        spot.project(camera);
        return { p, x: ((spot.x + 1) / 2) * wide, y: ((1 - spot.y) / 2) * high, z: spot.z, metres };
      }).filter((n) => n.z < 1 && n.x > 0 && n.x < wide && n.y > 0 && n.y < high).sort((a, b) => (b.p.id === chosen) - (a.p.id === chosen) || Boolean(b.p.code) - Boolean(a.p.code) || a.metres - b.metres);
      g.textAlign = "center";
      g.textBaseline = "middle";
      for (const { p, x, y, metres } of all) {
        if (inside && (metres > 14 || !holds(p, inside.x, inside.y)) && !(p.id === chosen)) continue;
        const is = p.id === chosen;
        const text = p.code || p.name;
        const size = Math.round(Math.max(10, Math.min(15, (1.1 * high) / metres)));
        g.font = `${is ? 700 : 600} ${size}px system-ui, sans-serif`;
        const w = g.measureText(text).width + size * 0.9 + (isFree(p) ? size * 0.8 : 0);
        const h = size * 1.55;
        const box = [x - w / 2, y - h / 2, x + w / 2, y + h / 2];
        if (taken.some((t) => box[0] < t[2] + 2 && box[2] > t[0] - 2 && box[1] < t[3] + 2 && box[3] > t[1] - 2)) continue;
        taken.push(box);
        g.beginPath();
        if (g.roundRect) g.roundRect(box[0], box[1], w, h, h / 2); else g.rect(box[0], box[1], w, h);
        g.fillStyle = is ? "#fde047" : "rgba(11, 17, 32, 0.82)";
        g.fill();
        if (isFree(p)) { g.beginPath(); g.arc(box[0] + size * 0.75, y, size * 0.26, 0, Math.PI * 2); g.fillStyle = "#4ade80"; g.fill(); }
        g.fillStyle = is ? "#111827" : "#f8fafc";
        g.fillText(text, x + (isFree(p) ? size * 0.35 : 0), y + 0.5);
      }
    }

    // ---- one picture --------------------------------------------------------------------------------
    const stats = { level, chip, built: 0, drawn: 0, triangles: 0, calls: 0 };
    let dark = true; // the shadows have to be calculated again
    function size() {
      const box = options.size || canvas.getBoundingClientRect();
      const ratio = Math.min(options.ratio || window.devicePixelRatio || 1, LEVELS[level].ratio);
      if (!box.width || !box.height) return null;
      const [w, h] = [Math.round(box.width), Math.round(box.height)];
      if (size.is !== `${w} ${h} ${ratio}`) {
        size.is = `${w} ${h} ${ratio}`;
        renderer.setPixelRatio(ratio);
        renderer.setSize(w, h, false);
        camera.aspect = w / h;
        const sharp = options.ratio || window.devicePixelRatio || 1;
        names.width = Math.round(w * sharp);
        names.height = Math.round(h * sharp);
        size.sharp = sharp;
      }
      return [w, h];
    }
    function paint() {
      const box = size();
      if (!box || !plan) return;
      place();
      renderer.shadowMap.needsUpdate = dark;
      dark = false;
      renderer.info.reset();
      renderer.render(world, camera);
      stats.triangles = renderer.info.render.triangles;
      stats.calls = renderer.info.render.calls;
      drawNames(...box, size.sharp);
    }
    /** How long one picture takes until it is really there, in milliseconds. */
    function measure() {
      const pixel = new Uint8Array(4);
      paint();
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
      const start = performance.now();
      paint();
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
      stats.drawn = performance.now() - start;
      return stats.drawn;
    }
    function lower(to = level + 1) {
      if (level >= LEVELS.length - 1) return false;
      const was = LEVELS[level];
      level = Math.min(to, LEVELS.length - 1);
      stats.level = level;
      if (was.plain !== LEVELS[level].plain) { forget((key) => key !== "never"); build(); }
      light();
      return true;
    }

    let waiting = 0;
    let last = 0;
    let times = [];
    /** Goes on until the view has arrived where it should be. */
    function frame(time) {
      waiting = 0;
      if (disposed) return;
      const step = last ? time - last : 16;
      const k = calm ? 1 : 1 - Math.exp(-Math.min(step, 60) / 70);
      let moving = false;
      for (const key of Object.keys(now)) {
        const gap = want[key] - now[key];
        if (Math.abs(gap) < (key === "yaw" || key === "pitch" ? 0.0015 : 0.01) || k === 1) now[key] = want[key];
        else { now[key] += gap * k; moving = true; }
      }
      paint();
      if (last && step < 1000) times.push(step);
      last = moving ? time : 0;
      if (times.length >= 10) {
        const usual = [...times].sort((a, b) => a - b)[5];
        times = [];
        if (usual > SLOW && !options.fixed && !lower() && usual > TOO_SLOW) tell({ slow: true });
      }
      if (moving) again();
    }
    const again = () => { if (!waiting && !options.still) waiting = requestAnimationFrame(frame); };
    function go(jump = false) {
      aim();
      if (now.far && !want.far) { now.far = 0; now.fov = want.fov; Object.assign(now, want); } // into the building: at once, not through its walls
      else if (jump || !now.far) Object.assign(now, want);
      if (options.still) { Object.assign(now, want); paint(); } else again();
    }

    // ---- what is there -----------------------------------------------------------------------------------
    function light() {
      const { shadow } = LEVELS[level];
      const { x0, x1, y0, y1, z0, z1 } = bounds;
      const r = Math.hypot(x1 - x0, y1 - y0, z1 - z0) / 2 + 2;
      const [cx, cy, cz] = [(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2];
      sun.target.position.set(cx, cy, cz);
      sun.position.set(cx - 0.52 * r * 2, cy + 0.78 * r * 2, cz + 0.62 * r * 2);
      const was = sun.castShadow;
      sun.castShadow = shadow > 0;
      renderer.shadowMap.enabled = shadow > 0;
      if (was !== sun.castShadow) materials.forEach((m) => { m.needsUpdate = true; });
      if (shadow) {
        Object.assign(sun.shadow.camera, { left: -r, right: r, top: r, bottom: -r, near: 1, far: r * 4 });
        sun.shadow.camera.updateProjectionMatrix();
        if (sun.shadow.mapSize.x !== shadow) { sun.shadow.mapSize.set(shadow, shadow); sun.shadow.map?.dispose(); sun.shadow.map = null; }
        sun.shadow.bias = -0.0004;
        sun.shadow.normalBias = inside ? 0.005 : Math.max(0.02, (r * 2.8) / shadow);
      }
      sun.intensity = inside ? 3.4 : 3.1;
      sky.intensity = inside ? 1.25 : 0.95;
      sky.groundColor.set(inside ? 0xe2dacb : 0x9c8f7a);
      sky.color.set(inside ? 0xfff6e8 : 0xdcebff);
      fill.intensity = inside ? 0.7 : 0.45;
      world.fog.near = r * 5;
      world.fog.far = r * 5 + 700;
      world.environmentIntensity = inside ? 0.38 : 0.42;
      renderer.toneMappingExposure = inside ? 1.02 : 0.92;
      dark = true;
    }
    function build() {
      const start = performance.now();
      const { floors, storey } = plan;
      const f = inside ? inside.floor : shown.floor;
      const { plain } = LEVELS[level];
      const visible = new Set(["ground"]);
      group("ground", () => ground(plan));
      for (let n = 1; n <= (mode === "outside" ? floors : f - 1); n += 1) { visible.add(`outside ${n}`); group(`outside ${n}`, () => outsideOf(plan, n)); }
      if (mode !== "outside") {
        const key = `${inside ? "inside" : "open"} ${f}`;
        visible.add(key);
        group(key, () => openFloor(plan, f, Boolean(inside), plain));
        const open = [...kept.keys()].filter((k) => /^(open|inside)/.test(k));
        if (open.length > 4) forget((k) => k === open.find((o) => o !== key)); // the memory of a phone is small
      }
      for (const [key, g2] of kept) g2.visible = visible.has(key);
      const { w, d } = plan.size;
      const high = mode === "outside" ? floors * storey + 1 : (f - 1) * storey + CUT;
      bounds = { x0: -0.5, x1: w + 0.5, y0: mode === "outside" ? 0 : (f - 1) * storey, y1: high, z0: -0.5, z1: d + 0.5 };
      stats.built = performance.now() - start;
    }
    /** Called when the scene has changed. */
    function draw() {
      if (disposed || !size()) return;
      const next = scene();
      const newPlan = !plan || plan.parts !== next.parts || plan.storey !== next.storey || plan.floors !== next.floors;
      if (newPlan) { forget(); plan = planOf(next); if (inside && !plan.on(inside.floor).some((p) => holds(p, inside.x, inside.y))) inside = null; }
      const nextMode = inside ? "inside" : next.outside ? "outside" : "open";
      const changed = newPlan || nextMode !== mode || (mode !== "outside" && next.floor !== shown?.floor) || (inside && inside.floor !== next.floor);
      const first = !shown;
      if (nextMode !== mode || newPlan) middle = null;
      shown = next;
      mode = nextMode;
      if (inside && inside.floor !== next.floor) { inside = null; mode = next.outside ? "outside" : "open"; }
      if (changed) { build(); light(); }
      if (!turned) { // a house is looked at from the side, a floor from above, and a long one lies along a narrow screen
        look.pitch = mode === "outside" ? 0.42 : 0.72;
        look.yaw = camera.aspect < 1.05 && plan.size.w > plan.size.d * 1.3 ? -1.2 : -0.6;
      }
      drawMarks(next);
      where();
      go(first);
      if (first && !options.fixed) { // find out what this device can do, before anybody waits for it
        let took = measure();
        while (took > SLOW * 1.4 && lower(took > 260 ? LEVELS.length - 1 : level + 1)) took = measure();
        if (took > TOO_SLOW) tell({ slow: true });
      }
    }
    function where() {
      const p = inside && plan.on(inside.floor).find((q) => holds(q, inside.x, inside.y));
      tell({ where: p ? `${p.code ? `${p.code}, ` : ""}${p.name}` : "" });
    }

    // ---- moving --------------------------------------------------------------------------------------------
    const turnBy = (yaw, pitch) => {
      if (inside) { inside.yaw += yaw; inside.pitch = Math.max(-1.1, Math.min(1.1, inside.pitch + pitch)); }
      else { turned = true; look.yaw += yaw; look.pitch = Math.max(0.08, Math.min(1.5, look.pitch + pitch)); }
    };
    const nearer = (by) => { look.zoom = Math.max(0.5, Math.min(9, look.zoom * by)); };
    function walkTo(x, y) {
      if (!buildingShapes.mayWalk(plan.walls(inside.floor), plan.on(inside.floor), [inside.x, inside.y], [x, y])) return false;
      [inside.x, inside.y] = [x, y];
      where();
      drawMarks(shown);
      return true;
    }
    const STEPS = { left: [-0.2, 0], right: [0.2, 0], up: [0, 0.12], down: [0, -0.12] };
    function move(name) {
      if (inside) {
        if (STEPS[name]) turnBy(-STEPS[name][0] * 1.5, STEPS[name][1]);
        else { const k = name === "closer" ? 1 : -1; for (const far of [1, 0.5, 0.25]) if (walkTo(inside.x + Math.sin(inside.yaw) * far * k, inside.y + Math.cos(inside.yaw) * far * k)) break; }
      } else if (STEPS[name]) turnBy(...STEPS[name]);
      else nearer(name === "closer" ? 1.25 : 0.8);
      go();
    }
    /** Into the building: into this room, through its door. Without a part back out again. */
    function stand(part) {
      if (!part) { inside = null; draw(); return; }
      const door = part.doors[0];
      let [x, y, yaw] = [part.x + part.w / 2, part.y + part.d / 2, 0];
      if (door) {
        const along = isAlong(door.side);
        const line = along ? part.y + (door.side === "S" ? part.d : 0) : part.x + (door.side === "E" ? part.w : 0);
        const t = (along ? part.x : part.y) + door.at + door.w / 2;
        const step = -OUT[door.side] * Math.min(0.9, (along ? part.d : part.w) / 2);
        const [mx, my] = [x, y];
        [x, y] = along ? [t, line + step] : [line + step, t];
        yaw = WALKS.includes(part.kind) ? Math.atan2(along ? 0 : step, along ? step : 0) : Math.atan2(mx - x, my - y);
      }
      inside = { x, y, floor: part.floor, yaw, pitch: -0.08 };
      draw();
    }
    /** The ray through a place on the canvas. */
    function rayAt(clientX, clientY) {
      const box = canvas.getBoundingClientRect();
      const from = camera.position.clone();
      const way = new THREE.Vector3(((clientX - box.left) / box.width) * 2 - 1, 1 - ((clientY - box.top) / box.height) * 2, 0.5).unproject(camera).sub(from).normalize();
      return { from, way };
    }
    function partAt({ from, way }) {
      if (mode !== "outside") {
        const f = inside ? inside.floor : shown.floor;
        for (const h of [0.75, 0]) { // the tables first, then the floor
          const t = ((f - 1) * plan.storey + h - from.y) / way.y;
          const p = t > 0 && plan.on(f).find((q) => holds(q, from.x + way.x * t, from.z + way.z * t));
          if (p) return p;
        }
        return null;
      }
      let best = null;
      for (const p of plan.parts) {
        const low = [p.x, (p.floor - 1) * plan.storey, p.y];
        const high = [p.x + p.w, p.floor * plan.storey, p.y + p.d];
        let [near, far] = [0, Infinity];
        [["x", 0], ["y", 1], ["z", 2]].forEach(([axis, n]) => { const [a, b] = [(low[n] - from[axis]) / way[axis], (high[n] - from[axis]) / way[axis]]; near = Math.max(near, Math.min(a, b)); far = Math.min(far, Math.max(a, b)); });
        if (near < far && (!best || near < best.near)) best = { near, p };
      }
      return best?.p || null;
    }
    const fingers = new Map();
    let turning = null;
    const spread = () => { const [a, b] = [...fingers.values()]; return { far: Math.hypot(a.x - b.x, a.y - b.y), x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }; };
    function shift(dx, dy) { // the building moves with the fingers
      const box = canvas.getBoundingClientRect();
      const metres = (2 * now.far * Math.tan((now.fov * Math.PI) / 360)) / box.height;
      const [cx, cy, cz] = middle || [now.x, now.y, now.z];
      const [s, c] = [Math.sin(look.yaw), Math.cos(look.yaw)];
      const deep = (dy * metres) / Math.max(0.35, Math.sin(look.pitch));
      const keep = (v, a, b) => Math.max(a, Math.min(b, v));
      middle = [keep(cx - dx * metres * c - deep * s, bounds.x0, bounds.x1), cy, keep(cz + dx * metres * s - deep * c, bounds.z0, bounds.z1)];
    }
    const on = {
      pointerdown(e) {
        fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        canvas.setPointerCapture(e.pointerId);
        turning = fingers.size === 1 ? { x: e.clientX, y: e.clientY, far: 0, shift: e.button === 2 || e.shiftKey } : { ...spread(), two: true, far2: spread().far };
      },
      pointermove(e) {
        if (!fingers.has(e.pointerId) || !turning) return;
        fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        if (turning.two) {
          if (fingers.size < 2) return;
          const s = spread();
          if (!inside) { nearer(s.far / Math.max(1, turning.far2)); shift(s.x - turning.x, s.y - turning.y); }
          turning = { ...s, two: true, far2: s.far };
        } else {
          const [dx, dy] = [e.clientX - turning.x, e.clientY - turning.y];
          turning = { ...turning, x: e.clientX, y: e.clientY, far: turning.far + Math.abs(dx) + Math.abs(dy) };
          if (turning.shift && !inside) shift(dx, dy);
          else if (inside) turnBy(dx * 0.005, dy * 0.004);
          else turnBy(-dx * 0.008, dy * 0.006);
        }
        go();
        if (!inside) Object.assign(now, want); // under the finger there is no delay
      },
      pointerup(e) {
        fingers.delete(e.pointerId);
        const { far, two } = turning || { far: 9 };
        if (fingers.size) return;
        turning = null;
        if (two || far > 6 || e.button === 2) return;
        const ray = rayAt(e.clientX, e.clientY);
        if (inside) { // walk to where somebody pressed on the floor
          const t = ((inside.floor - 1) * plan.storey - ray.from.y) / ray.way.y;
          if (t > 0 && t < 40) { walkTo(ray.from.x + ray.way.x * t, ray.from.z + ray.way.z * t); go(); }
          return;
        }
        press(partAt(ray));
      },
      pointercancel(e) { fingers.delete(e.pointerId); if (!fingers.size) turning = null; },
      contextmenu(e) { e.preventDefault(); },
      wheel(e) {
        if (!e.ctrlKey && document.activeElement !== canvas) return; // the wheel scrolls the page until the building is chosen
        e.preventDefault();
        if (inside) return;
        nearer(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0012)));
        go();
      },
      keydown(e) {
        const name = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: inside ? "closer" : "up", ArrowDown: inside ? "further" : "down", "+": "closer", "=": "closer", "-": "further" }[e.key];
        if (name) { e.preventDefault(); move(name); }
      },
      webglcontextlost(e) { e.preventDefault(); lostTimer = setTimeout(() => tell({ lost: true }), 4000); },
      webglcontextrestored() { clearTimeout(lostTimer); dark = true; if (plan) paint(); },
    };
    let lostTimer = 0;
    let disposed = false;
    for (const [name, does] of Object.entries(on)) canvas.addEventListener(name, does, name === "wheel" ? { passive: false } : undefined);
    /** Towards the chosen room, for the buttons and after a press. */
    function toPart(p) { if (p && !inside && look.zoom > 1.2) { middle = [p.x + p.w / 2, (p.floor - 1) * plan.storey + 1, p.y + p.d / 2]; go(); } }

    return { draw, look, move, stand, toPart, stats, measure, paint, isInside: () => Boolean(inside),
      dispose() { disposed = true; cancelAnimationFrame(waiting); clearTimeout(lostTimer); for (const [name, does] of Object.entries(on)) canvas.removeEventListener(name, does); forget(); materials.forEach((m) => { m.map?.dispose(); m.normalMap?.dispose(); m.dispose(); }); shapes.forEach((s) => s.dispose()); world.environment?.dispose(); renderer.dispose(); } };
  }

  /** Can this browser do it at all? */
  function possible() {
    try {
      const gl = document.createElement("canvas").getContext("webgl2");
      gl?.getExtension("WEBGL_lose_context")?.loseContext();
      return Boolean(gl);
    } catch { return false; }
  }

  return { solid, possible, LEVELS, planOf, openFloor, outsideOf, ground };
})();
