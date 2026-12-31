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
  const { NONE, OUT: AROUND } = buildingLooks;
  const T = () => window.THREE;
  const CUT = 2.2; // walls of an open floor end here, so that one sees into the rooms
  const EYES = 1.6;
  const PLANTS = /tree|shrub|flowers|tuft/; // their light is in their leaves
  const PANE = 0.15; // the glass is so far behind the outside of its wall
  const FLOOR_SURFACES = new Set(Object.values(FLOORS).filter((s) => s !== "concrete"));
  const SIDES = 0.55; // how much light comes from below inside, as a share of that from above
  const BRIGHT = 0.95;
  const HUNG = ["office", "computer_lab", "wet_lab", "library", "boardroom", "seminar_room", "lecture_hall", "server_room", "study_room", "lobby", "corridor", "canteen"]; // where the ceiling has tiles
  /** From good to fast. `fine`: so many metres around somebody who stands inside the furniture is finely made. A device goes down by itself when it is too slow, never up again. */
  const LEVELS = [{ ratio: 2, shadow: 2048, plain: false, fine: 9 }, { ratio: 1.25, shadow: 1024, plain: false, fine: 5 }, { ratio: 1, shadow: 0, plain: true }, { ratio: 0.66, shadow: 0, plain: true }];
  const SLOW = 45; // milliseconds for one picture while it is turned
  const TOO_SLOW = 220; // even at the lowest level: the simple view is better then

  /** What an institution can choose for the time of day: the colours of the sky above and at its edge, how strong and how low the sun is. */
  const SKIES = {
    day: { top: [0.30, 0.52, 0.80], rim: [0.80, 0.88, 0.95], glow: [0.35, 0.28, 0.16], sun: 0xfff1d8, strong: 1, low: 1, dim: 1, cover: 0.5, tint: null },
    morning: { top: [0.40, 0.56, 0.80], rim: [0.98, 0.86, 0.76], glow: [0.55, 0.36, 0.18], sun: 0xffd9a8, strong: 0.85, low: 0.55, dim: 0.86, cover: 0.42, tint: [1, 0.88, 0.72] },
    evening: { top: [0.18, 0.24, 0.46], rim: [0.97, 0.62, 0.40], glow: [0.75, 0.36, 0.12], sun: 0xffb27a, strong: 0.62, low: 0.32, dim: 0.55, cover: 0.45, tint: [1, 0.66, 0.42] },
    cloudy: { top: [0.62, 0.66, 0.71], rim: [0.80, 0.83, 0.86], glow: [0, 0, 0], sun: 0xeef2f6, strong: 0.18, low: 1, dim: 0.8, cover: 0.95, tint: [0.92, 0.97, 1.04] },
    night: { top: [0.012, 0.02, 0.055], rim: [0.06, 0.08, 0.16], glow: [0.1, 0.12, 0.18], sun: 0x9db4e8, strong: 0.1, low: 1, dim: 0.13, cover: 0.25, stars: true, tint: [0.5, 0.65, 1] },
  };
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
    wall_tiles: () => tiles(0xffffff, 0xf4f7f7, 32, 0xb9c4c6, 2.4, 0.2, 67),
    ceiling_tiles: () => { const dots = speck(69); return { metres: 1.2, gloss: 0.95, paint: (x, y) => { const [a, b] = [x % 128, y % 128]; if (a < 3 || b < 3) return [206, 206, 204]; if (a < 5 || b < 5) return [176, 175, 172]; return dots(x, y) > 0.94 ? [222, 219, 212] : [247, 245, 240]; } }; },
    // for furniture: only lighter and darker, the colour comes from the thing
    grain: () => { const [wave, fine, dots] = [noise(131, 6), noise(132, 64), speck(133)]; return { metres: 1, gloss: 0.42, paint: (x, y) => { const v = 232 + 22 * Math.sin((y + wave(x / 3, y) * 60) * 0.42) * 0.6 + (fine(x / 6, y) - 0.5) * 44 + dots(x >> 3, y) * 8 - 6; const k = Math.min(255, v); return [k, k * 0.985, k * 0.96]; } }; },
    weave: () => { const dots = speck(141); return { metres: 0.12, gloss: 0.96, paint: (x, y) => { const k = 214 + (((x >> 3) + (y >> 3)) % 2 ? 22 : 0) + dots(x >> 1, y >> 1) * 19; return [k, k, k]; }, high: (x, y) => (((x >> 3) + (y >> 3)) % 2 ? 0.7 : 0.2) + (x % 8 < 1 || y % 8 < 1 ? -0.2 : 0) }; },
    concrete: () => { const [soft, more, dots] = [noise(71, 6), noise(72, 24), speck(73)]; return { metres: 3, gloss: 0.9, paint: (x, y) => mix([190, 187, 180], [150, 148, 143], soft(x, y) * 0.5 + more(x, y) * 0.25 + dots(x, y) * 0.15) }; },
    render: () => { const [soft, dots] = [noise(81, 5), speck(82)]; return { metres: 3, gloss: 0.95, paint: (x, y) => mix([255, 255, 255], [224, 222, 216], soft(x, y) * 0.45 + dots(x, y) * 0.3), high: (x, y) => dots(x, y) * 0.5 }; },
    brick: () => { const tone = Array.from({ length: 512 }, random(91)); const dots = speck(92); return { metres: 1, gloss: 0.92, paint: (x, y) => {
      const row = Math.floor(y / 21.34);
      const sx = (x + (row % 2) * 32) % SIZE;
      if (y % 21.34 < 2.4 || sx % 64 < 2.4) return mix([196, 188, 176], [170, 162, 150], dots(x, y));
      return mix(mix([172, 88, 62], [140, 64, 46], tone[row * 17 + Math.floor(sx / 64)]), [200, 120, 90], dots(x, y) * 0.25);
    }, high: (x, y) => { const row = Math.floor(y / 21.34); return y % 21.34 < 2.4 || ((x + (row % 2) * 32) % SIZE) % 64 < 2.4 ? 0 : 1; } }; },
    panels: () => { const [tone, grain, fine] = [Array.from({ length: 16 }, random(181)), noise(182, 32), noise(183, 6)]; return { metres: 1.6, gloss: 0.45, paint: (x, y) => { // boards that stand upright
      const c = mix(hex(0xc89a68), hex(0x9a6c42), tone[Math.floor(x / 32) % 16] * 0.6 + grain((x * 7) % SIZE, y / 4) * 0.28 + fine(y, x) * 0.12);
      return x % 32 < 1.5 ? mix(c, [40, 26, 16], 0.6) : c;
    }, high: (x) => (x % 32 < 2 ? 0 : 1) }; },
    stripes: () => { const dots = speck(191); return { metres: 0.8, gloss: 0.92, paint: (x, y) => mix(x % 64 < 32 ? [250, 247, 240] : [214, 206, 190], [255, 255, 255], dots(x, y) * 0.12) }; },
    marble: () => { const [a, b, c, d] = [noise(201, 3), noise(202, 8), noise(203, 24), noise(204, 2)]; return { metres: 2.4, gloss: 0.12, paint: (x, y) => { if (x % 128 < 1 || y % 128 < 1) return [202, 200, 196]; const n = a(x, y) * 0.62 + b(y, x) * 0.28 + c(x, y) * 0.1; const vein = (1 - Math.abs(2 * n - 1)) ** 34 * (0.25 + 0.75 * d(x, y)); const fine = (1 - Math.abs(2 * (b(x, y) * 0.8 + c(y, x) * 0.2) - 1)) ** 40; return mix(mix([244, 242, 238], [216, 214, 212], a(y, x) * 0.6), [138, 138, 144], Math.min(0.75, vein * 0.8 + fine * 0.16)); } }; },
    stone: () => { const tone = Array.from({ length: 256 }, random(211)); const [soft, dots] = [noise(212, 40), speck(213)]; return { metres: 2, gloss: 0.94, paint: (x, y) => { const row = Math.floor(y / 32); const sx = (x + [0, 38, 14, 52, 25, 46, 8, 33][row]) % SIZE; if (y % 32 < 2 || sx % 85 < 2) return [142, 134, 122]; return mix(mix([206, 190, 162], [168, 152, 128], tone[row * 8 + Math.floor(sx / 85)]), [128, 116, 98], soft(x, y) * 0.3 + dots(x, y) * 0.12); }, high: (x, y) => { const row = Math.floor(y / 32); const sx = (x + [0, 38, 14, 52, 25, 46, 8, 33][row]) % SIZE; return y % 32 < 2 || sx % 85 < 2 ? 0 : 1; } }; },
    sand: () => { const [soft, wave, a, b] = [noise(221, 5), noise(222, 12), speck(223), speck(224)]; return { metres: 1.6, gloss: 1, paint: (x, y) => { const g = a(x, y); const c = mix([226, 202, 156], [198, 168, 118], soft(x, y) * 0.5 + Math.sin((y + wave(x, y) * 34) * 0.196) * 0.12 + 0.12); return g > 0.93 ? mix(c, [120, 92, 60], 0.45) : g < 0.06 ? mix(c, [255, 246, 224], 0.6) : mix(c, [180, 148, 104], b(x, y) * 0.22); }, high: (x, y) => a(x, y) * 0.35 + Math.sin((y + wave(x, y) * 34) * 0.196) * 0.4 }; }, // every grain has its own colour
    gravel: () => { const next = random(231); const stones = Array.from({ length: 460 }, () => [next() * SIZE, next() * SIZE, 4 + next() * 7, next()]); const made = new Float32Array(SIZE * SIZE); const lift = new Float32Array(SIZE * SIZE);
      for (const [cx, cy, r, t] of stones) for (let y = Math.floor(cy - r); y <= cy + r; y += 1) for (let x = Math.floor(cx - r); x <= cx + r; x += 1) { const d = Math.hypot(x - cx, (y - cy) * 1.25) / r; if (d > 1) continue; const n = ((y + SIZE) % SIZE) * SIZE + ((x + SIZE) % SIZE); made[n] = 0.15 + t * 0.85; lift[n] = Math.sqrt(1 - d * d); }
      return { metres: 1.1, gloss: 0.95, paint: (x, y) => { const n = y * SIZE + x; return made[n] ? mix([150, 142, 130], [212, 204, 190], made[n] * 0.75 + lift[n] * 0.25) : [92, 86, 78]; }, high: (x, y) => lift[y * SIZE + x] * 1.6 }; },
    soil: () => { const [soft, dots] = [noise(171, 30), speck(172)]; return { metres: 1.4, gloss: 1, paint: (x, y) => mix([98, 72, 50], [58, 42, 30], soft(x, y) * 0.6 + dots(x, y) * 0.5) }; },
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
  const [FRAME, CAP] = [0x39424d, 0x59636f];
  const FACADE = [0xf1e8d8, 0xe9dcc6];
  const PANES = [0x5f7f95, 0x54748a, 0x6d8da2, 0x5a7a90, 0x8a9aa0]; // not every window reflects the same
  // What an institution can choose as a material (backend/interior_looks.py), and which surface that is here
  const SKINS = { paint: "paint", plaster: "render", tiles: "wall_tiles", panels: "panels", planks: "wood", brick: "brick", concrete: "concrete", stone: "stone", marble: "marble", stripes: "stripes", mirror: "mirror", metal: "steel", boards: "ceiling_tiles",
    grass: "grass", paving: "paving", soil: "soil", sand: "sand", gravel: "gravel", wood: "wood_of_things", cloth: "cloth", gloss: "gloss", matt: "things", glass: "glass", chrome: "mirror" };
  const COLOURED = new Set(["paint", "steel", "mirror", "gloss", "things", "glass"]); // these have no colour of their own
  /** A chosen surface with its pattern as large as it was wished. */
  const skinOf = (look, usual, key = "surface") => { const s = look[key] ? SKINS[look[key]] || look[key] : usual; return `${s}${look.scale && look.scale !== 1 && !COLOURED.has(s) ? `@${look.scale}` : ""}${FLOOR_SURFACES.has(s) ? "#" : ""}`; };
  const floorSkin = (look, usual) => { const s = FLOOR_SURFACES.has(look.surface) ? skinOf({ scale: look.scale }, look.surface).replace("#", "") : skinOf(look, usual).replace("#", ""); return FLOOR_SURFACES.has(s) || s === usual ? s : `${s}#floor`; }; // only floors get the soft shadows of what stands on them
  const isFloor = (surface) => FLOOR_SURFACES.has(surface) || surface.endsWith("#floor");
  const bare = (surface) => surface.replace(/[@#].*$/, "");
  const colourOf = (look, usual, key = "color") => (look[key] ? buildingLooks.number(look[key]) : usual);
  class Pile {
    constructor(looks = null) { this.by = new Map(); this.lit = []; this.looks = looks; this.pieces = new Map(); this.now = null; }
    /**
     * Draws one part of the building that has an address and that an institution can change: draw(look) with what it has chosen, or not at all if it was taken away.
     * Remembers which points belong to it, so that a press on them finds it. May be called several times for the same part.
     */
    piece(part, what, n, draw, side = "") { return this.piece_({ what, part, side, id: `${part.id}.${what}${n === "" ? "" : `.${n}`}` }, draw); }
    piece_({ what, part, side = "", id }, draw) {
      const look = this.looks ? this.looks.of(what, part, id, side) : NONE;
      let p = this.pieces.get(id);
      if (!p) { p = { id, what, part: part.id, side, colors: new Set(), skins: new Set(), spans: [] }; this.pieces.set(id, p); }
      p.gone = Boolean(look.gone);
      if (look.gone) return look;
      const [was, before] = [this.now, new Map()];
      for (const [surface, solids] of this.by) before.set(surface, solids.points.length);
      this.now = { p, skins: look.skins };
      buildingFurniture.painted(look.colors, () => draw(look), p.colors);
      this.now = was;
      for (const [surface, solids] of this.by) {
        const [from, to] = [before.get(surface) || 0, solids.points.length];
        if (to <= from) continue;
        const last = p.spans.findLast((s) => s[0] === surface);
        if (last && last[2] === from) last[2] = to; else p.spans.push([surface, from, to]);
      }
      return look;
    }
    /** Remembers which points were made by `draw` with the light of a room in their colour, so that its lamps can be switched off later. */
    lightedBy(room, surface, color, draw) { const solids = this.on(surface); const from = solids.points.length; draw(solids); this.lit.push({ room, surface, color, from, to: solids.points.length }); }
    on(wanted) {
      let surface = wanted;
      if (this.now) { this.now.p.skins.add(wanted); const chosen = this.now.skins?.[wanted]; if (chosen) surface = SKINS[chosen] || wanted; }
      if (!this.by.has(surface)) this.by.set(surface, new Solids());
      return this.by.get(surface);
    }
  }
  /** A box that lies along a wall: t along it, c across it. */
  const across = (solids, along, t0, t1, c0, c1, y0, y1, color, more) => (along ? solids.box(t0, y0, c0, t1, y1, c1, color, more) : solids.box(c0, y0, t0, c1, y1, t1, color, more));

  /**
   * One wall with its openings, from `base` up to `high`. `closed`: seen from outside only, so the inside is left out and the glass is dark.
   */
  /** How the walls of a room are painted: above, below, and how high the lower colour goes. */
  const WALLS = { washroom: [0xeef3f3, 0xbfd3d6, 2.1], corridor: [0xf5efe3, 0xc9b79c, 1.05], lobby: [0xf5efe3, 0xf5efe3, 0], stairs: [0xf3eee4, 0xb9b0a2, 1.2], classroom: [0xf6f0e2, 0xd9c7a4, 0.95], exam_hall: [0xf6f0e2, 0xd9c7a4, 0.95], computer_lab: [0xeff2f4, 0xc3ccd6, 0.95],
    wet_lab: [0xf1f4f3, 0xc5d6d2, 0.95], library: [0xf4ecdc, 0xf4ecdc, 0], study_room: [0xf3ecdf, 0xf3ecdf, 0], canteen: [0xfaf1df, 0xe0a876, 1.1], hostel_room: [0xf3eddf, 0xf3eddf, 0], guest_room: [0xf2e8dc, 0xf2e8dc, 0], office: [0xf1eee7, 0xf1eee7, 0], boardroom: [0xece6db, 0xece6db, 0],
    lecture_hall: [0xeee6d8, 0x9a7654, 1.25], auditorium: [0xe6d6c2, 0x7d5236, 1.6], seminar_room: [0xf3eee4, 0xf3eee4, 0], gym: [0xe9ecee, 0x4d5b6a, 1.2], sports_court: [0xeeeae0, 0x8ea6b8, 2.0], storage_room: [0xe4e2dc, 0xe4e2dc, 0], electrical_room: [0xe4e2dc, 0xe4e2dc, 0], server_room: [0xe6ebef, 0xe6ebef, 0], lift: [0xd5dade, 0xd5dade, 0] };
  const finishes = new WeakMap(); // part -> {wall, lower, floor} that the institution chose
  /** [above, below, how high the lower part goes, surface above, surface below] of one wall. `look`: what was chosen for just this wall. */
  const paintOf = (room, look = NONE) => {
    let [upper, lower, edge] = WALLS[room?.kind] || [PAINT, PAINT, 0];
    const own = room && finishes.get(room);
    if (own) [upper, lower, edge] = [own.wall ?? upper, own.lower ?? own.wall ?? lower, own.lower === undefined ? edge : edge || 1.05];
    const natural = (key) => look[key] && !COLOURED.has(SKINS[look[key]]); // bricks have the colour of bricks until somebody chooses another one
    const [a, b] = [skinOf(look, "paint"), skinOf(look, look.surface && !look.lower ? skinOf(look, "paint") : room?.kind === "washroom" ? "wall_tiles" : "paint", "lower_surface")];
    const above = colourOf(look, natural("surface") ? 0xffffff : upper);
    const below = colourOf(look, natural("lower_surface") ? 0xffffff : look.color || look.surface ? above : lower, "lower");
    return [above, below, look.edge ?? (look.lower || look.lower_surface ? edge || 1.05 : edge), a, b];
  };
  const sideOf = (along, k) => (along ? (k > 0 ? "N" : "S") : k > 0 ? "W" : "E"); // of a room, for a wall that looks to k
  /** The inside of a wall, seen from `room`: c is where it stands, k the side it looks to. Light changes along it. */
  function inner(pile, along, t0, t1, c, k, y0, y1, base, room, lit) {
    const at = lit(room);
    const normal = along ? [0, 0, k] : [k, 0, 0];
    const draw = (look) => { const [upper, lower, edge, above, below] = paintOf(room, look); for (const [a, b, color, surface] of [[y0, Math.min(y1, edge), lower, below], [Math.max(y0, edge), y1, upper, above]]) {
      if (b - a < 0.005) continue;
      const [nu, nv] = [Math.max(1, Math.ceil((t1 - t0) / 0.4)), Math.max(1, Math.ceil((b - a) / 0.3))];
      pile.lightedBy(room, surface, color, (solids) => solids.sheet(along ? [t0, base + a, c] : [c, base + a, t0], along ? [t1 - t0, 0, 0] : [0, 0, t1 - t0], [0, b - a, 0], nu, nv, normal, color, (p) => [along ? p[0] : p[2], p[1]],
        (p) => at(p[0], p[1] - base, p[2], along ? 0 : k, 0, along ? k : 0)));
    } };
    if (room) pile.piece(room, "wall", sideOf(along, k), draw, sideOf(along, k)); else draw(NONE);
  }
  /** The same for slow devices: without light of its own. */
  function innerPlain(pile, along, t0, t1, c, k, y0, y1, base, room, shade) {
    const draw = (look) => {
      const [upper, lower, edge, above, below] = paintOf(room, look);
      for (const [a, b, color, surface] of [[y0, Math.min(y1, edge), lower, below], [Math.max(y0, edge), y1, upper, above]]) if (b - a > 0.005) across(pile.on(surface), along, t0, t1, Math.min(c, c - k * 0.01), Math.max(c, c - k * 0.01), base + a, base + b, color, { faces: along ? (k > 0 ? "Z" : "z") : k > 0 ? "X" : "x", foot: shade(a), top: shade(b) });
    };
    if (room) pile.piece(room, "wall", sideOf(along, k), draw, sideOf(along, k)); else draw(NONE);
  }
  function wall(pile, w, base, high, { closed = false, full = high, brick = false, tint = PAINT, lit = null, moving = null } = {}) {
    const { along, side } = w;
    const out = side ? OUT[side] : 0;
    const [c0, c1] = side ? [Math.min(w.at, w.at + out * THICK.outside), Math.max(w.at, w.at + out * THICK.outside)] : [w.at - THICK.inside / 2, w.at + THICK.inside / 2];
    const more = side ? w.corner.map((is) => (is ? THICK.outside : 0)) : lit ? [THICK.inside / 2 - 0.01, THICK.inside / 2 - 0.01] : [THICK.inside / 2, THICK.inside / 2];
    const [from, to] = [w.from - more[0], w.to + more[1]];
    const [low, up] = along ? ["z", "Z"] : ["x", "X"]; // the two long faces
    const both = along ? "xX" : "zZ";
    const wider = lit ? 0 : 0.003; // so that no light comes through the joint
    const outer = out < 0 ? low : up;
    const inwards = out < 0 ? up : low;
    const skin = brick ? "brick" : "render";
    const front = (draw) => pile.piece(w.a || w.b, "facade", side, (look) => { const s = skinOf(look, skin); draw(s, colourOf(look, look.surface ? 0xffffff : brick ? 0xffffff : tint)); }, side); // the outside of this room's wall
    const shade = (y) => 0.84 + 0.16 * Math.min(1, y / 2); // a wall is a little darker towards the floor
    const solid = (t0, t1, y0, y1) => {
      if (t1 - t0 < 0.005 || y1 - y0 < 0.005) return;
      const ends = lit ? `${side && w.corner[0] && t0 === from ? (along ? "x" : "z") : ""}${side && w.corner[1] && t1 === to ? (along ? "X" : "Z") : ""}` : both; // with light, the edges of windows are made below
      const light = { foot: shade(y0), top: shade(y1) };
      if (side) {
        front((s, color) => across(pile.on(s), along, t0, t1, c0, c1, base + y0, base + y1, color, { faces: outer + ends }));
        if (!closed && lit && high === full) across(pile.on("block"), along, t0 === from ? t0 - 0.13 : t0, t1 === to ? t1 + 0.13 : t1, c0 + 0.06, c1 - 0.06, base + y0, y1 === high ? base + y1 + 0.1 : base + y1, 0); // nobody sees it, but it keeps the sun out of the corners
        if (!closed && lit) inner(pile, along, t0, t1, out < 0 ? c1 : c0, -out, y0, y1, base, w.a || w.b, lit);
        else if (!closed) innerPlain(pile, along, t0, t1, out < 0 ? c1 : c0, -out, y0, y1, base, w.a || w.b, shade);
      } else if (lit) {
        inner(pile, along, t0, t1, c0, -1, y0, y1, base, w.a, lit);
        inner(pile, along, t0, t1, c1, 1, y0, y1, base, w.b, lit);
        for (const [end, k] of [[from, -1], [to, 1]]) {
          if ((k < 0 ? t0 : t1) !== end) continue;
          const t = end + k * 0.12;
          inner(pile, !along, c0 + 0.002, c1 - 0.002, end, k, y0, y1, base, [0, 0.2, -0.2].map((e) => (along ? lit.room(t, w.at + e) : lit.room(w.at + e, t))).find(Boolean) || w.a, lit);
        }
      } else {
        innerPlain(pile, along, t0, t1, c0, -1, y0, y1, base, w.a, shade);
        innerPlain(pile, along, t0, t1, c1, 1, y0, y1, base, w.b, shade);
        if (ends) across(pile.on("paint"), along, t0, t1, c0, c1, base + y0, base + y1, PAINT, { faces: ends, ...light });
      }
      if (y1 >= high - 0.01 && !closed) across(pile.on("cap"), along, t0, t1, c0, c1, base + y1 - 0.01, base + y1 + 0.002, CAP, { faces: "Y" });
      else { const faces = `${y1 < high - 0.01 ? "Y" : ""}${y0 > 0.01 ? "y" : ""}`; if (side) front((s, color) => across(pile.on(s), along, t0, t1, c0, c1, base + y0, base + y1, color, { faces })); else across(pile.on("paint"), along, t0, t1, c0, c1, base + y0, base + y1, PAINT, { faces }); }
    };
    let t = from;
    for (const o of w.openings) {
      solid(t, o.from, 0, high);
      if (o.low > 0) solid(o.from - wider, o.to + wider, 0, Math.min(o.low, high));
      if (o.high < high) solid(o.from - wider, o.to + wider, o.high, high);
      t = o.to;
      pile.piece_(o.piece || { what: o.kind, part: w.a || w.b, id: `${(w.a || w.b).id}.${o.kind}.x` }, (look) => (o.kind === "window" ? glazing : doorway)(pile, w, o, base, high, c0, c1, out, closed, full, moving, look));
    }
    solid(t, to, 0, high);
    if (side && lit) for (const o of w.openings) { // the edges of a window: as the wall outside of the glass, painted inside of it
      const glass = out < 0 ? c0 + PANE : c1 - PANE;
      const top = Math.min(o.high, high);
      const [a, b] = along ? ["x", "X"] : ["z", "Z"];
      const reveal = (e0, e1, on, color) => {
        across(pile.on(on), along, o.from - 0.02, o.from, e0, e1, base + o.low, base + top, color, { faces: b });
        across(pile.on(on), along, o.to, o.to + 0.02, e0, e1, base + o.low, base + top, color, { faces: a });
        if (o.high < high) across(pile.on(on), along, o.from, o.to, e0, e1, base + o.high, base + o.high + 0.02, color, { faces: "y" });
      };
      front((s, color) => reveal(out < 0 ? c0 : glass, out < 0 ? glass : c1, s, color));
      reveal(out < 0 ? glass : c0, out < 0 ? c1 : glass, "paint", 0xe9e3d6);
    }
    if (!closed) { // a skirting board on every side that is inside, broken at the doors
      let s = w.from;
      for (const o of [...w.openings.filter((d) => d.kind === "door"), { from: w.to, to: w.to }]) {
        for (const [c, k] of side ? [[out < 0 ? c1 : c0, -out]] : [[c0, -1], [c1, 1]]) {
          const room = k > 0 ? w.b : w.a;
          const [t0, t1] = [s, o.from];
          if (t1 - t0 > 0.05 && room) pile.piece(room, "skirting", sideOf(along, k), (look) => across(pile.on(skinOf(look, "paint")), along, t0, t1, Math.min(c, c + k * 0.015), Math.max(c, c + k * 0.015), base, base + (look.high ?? 0.1), colourOf(look, look.surface && !COLOURED.has(SKINS[look.surface]) ? 0xffffff : 0x8b7a66)), sideOf(along, k));
        }
        s = o.to;
      }
    }
  }
  function glazing(pile, w, o, base, high, c0, c1, out, closed, full, moving, look = NONE) {
    const { along } = w;
    const top = Math.min(o.high, high);
    if (top - o.low < 0.1) return;
    const middle = out < 0 ? c0 + PANE : c1 - PANE;
    const bar = (t0, t1, y0, y1, half = 0.03) => across(pile.on("metal"), along, t0, t1, middle - half, middle + half, base + y0, base + y1, FRAME);
    bar(o.from, o.from + 0.05, o.low, top); bar(o.to - 0.05, o.to, o.low, top); bar(o.from, o.to, o.low, o.low + 0.05);
    if (top === o.high) bar(o.from, o.to, top - 0.05, top);
    const parts = look.panes || Math.max(1, Math.round((o.to - o.from) / 0.95));
    for (let n = 1; n < parts; n += 1) { const t = o.from + ((o.to - o.from) * n) / parts; bar(t - 0.02, t + 0.02, o.low, top); }
    if (top > 2.05 && o.high - o.low > 1.4) bar(o.from, o.to, 2.0, 2.04);
    const pane = closed ? pile.on("dark_glass") : pile.on("glass");
    across(pane, along, o.from, o.to, middle - 0.008, middle + 0.008, base + o.low, base + top, closed ? PANES[Math.floor(Math.abs(o.from * 7.3 + w.at * 3.1 + base)) % PANES.length] : 0xbfe0ec, { faces: along ? "zZ" : "xX" });
    const beyond = (depth) => (out < 0 ? [c0 - depth, c0 + 0.02] : [c1 - 0.02, c1 + depth]);
    across(pile.on("concrete"), along, o.from - 0.05, o.to + 0.05, ...beyond(0.07), base + o.low - 0.06, base + o.low, 0xe9e5dc); // the sill
    if (look.shade ?? (o.low > 0.5 && o.high < 2.8)) if (high > o.high + 0.12) across(pile.on("concrete"), along, o.from - 0.15, o.to + 0.15, ...beyond(0.45), base + o.high + 0.05, base + o.high + 0.13, 0xf0ece4); // and a shade against the sun
    if (!closed) across(pile.on("paint"), along, o.from, o.to, Math.min(w.at - out * 0.004, middle), Math.max(w.at - out * 0.004, middle), base + o.low - 0.02, base + o.low + 0.01, 0xe8e2d6, { faces: `Y${along ? "zZ" : "xX"}` });
  }
  const DOORS = { wood: 0xc08a58, stairs: 0x93a3b0 }; // the colours of the leaves in building_live.js
  const doorId = (w, o) => `door ${w.along ? "x" : "y"} ${w.at} ${o.from}`;
  function doorway(pile, w, o, base, high, c0, c1, out, closed, full, moving, look = NONE) {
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
    if (o.style === "lift" && moving) { moving.push({ id: doorId(w, o), w, o, look, base, top, at: middle, leaves: [[t0, 1], [t1, -1]], long: (t1 - t0) / 2, slides: true }); return; }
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
    if (moving) { moving.push({ id: doorId(w, o), w, o, look, base, top, at: o.into > 0 ? c1 : c0, leaves: t1 - t0 > 1.3 ? [[t0, 1], [t1, -1]] : [[t0, 1]], long, slides: false }); return; }
    const leaf = pile.on("paint");
    for (const [hinge, k] of t1 - t0 > 1.3 ? [[t0, 1], [t1, -1]] : [[t0, 1]]) {
      const edge = o.into > 0 ? c1 : c0;
      const [p, q] = [Math.min(edge, edge + o.into * long), Math.max(edge, edge + o.into * long)];
      const [s, e] = [Math.min(hinge, hinge + k * 0.045), Math.max(hinge, hinge + k * 0.045)];
      across(leaf, along, s, e, p, q, base + 0.01, base + top - 0.07, DOORS[o.style] || DOORS.wood);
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
      const inner = pile.on("paint"); // the shaft goes on downwards, a little inside of the walls there
      const [x0i, x1i, y0i, y1i] = [p.x + 0.015, p.x + p.w - 0.015, p.y + 0.015, p.y + p.d - 0.015];
      inner.face([[x0i, base - storey, y0i], [x1i, base - storey, y0i], [x1i, base - 0.005, y0i], [x0i, base - 0.005, y0i]], [0, 0, 1], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      inner.face([[x1i, base - storey, y1i], [x0i, base - storey, y1i], [x0i, base - 0.005, y1i], [x1i, base - 0.005, y1i]], [0, 0, -1], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      inner.face([[x0i, base - storey, y1i], [x0i, base - storey, y0i], [x0i, base - 0.005, y0i], [x0i, base - 0.005, y1i]], [1, 0, 0], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      inner.face([[x1i, base - storey, y0i], [x1i, base - storey, y1i], [x1i, base - 0.005, y1i], [x1i, base - 0.005, y0i]], [-1, 0, 0], PAINT, [[0, 0], [1, 0], [1, 1], [0, 1]], [0.4, 0.4, 0.8, 0.8]);
      pile.on("concrete").face([[p.x, base - storey, p.y + p.d], [p.x + p.w, base - storey, p.y + p.d], [p.x + p.w, base - storey, p.y], [p.x, base - storey, p.y]], [0, 1, 0], 0x8d8a84, [[0, 0], [1, 0], [1, 1], [0, 1]]);
    }
  }

  /** Things outside, as the institution wants them. Each one's `part` is what it belongs to. */
  function wanted(pile, things, looks) {
    const by = new Map();
    for (const t of things) { const p = t.part || AROUND; if (!by.has(p)) by.set(p, []); by.get(p).push(t); }
    const all = [];
    for (const [part, some] of by) {
      const gone = [];
      const now = buildingLooks.dress(part, buildingLooks.tag(part, some), looks || buildingLooks.make(), gone);
      noteGone(pile, gone);
      for (const t of now) { t.base += t.high || 0; pile.pieces.set(t.piece.id, { ...t.piece, spans: [], colors: new Set(), skins: new Set() }); all.push(t); }
    }
    return all;
  }
  /** The outside of one floor: outer walls, windows, the edge of the ceiling, and the roof where nothing stands on it. */
  /** What an institution has taken away is not drawn, but it is known, so that it can come back. */
  const noteGone = (pile, gone) => { for (const g of gone) pile.pieces.set(g.id, { colors: new Set(), skins: new Set(), spans: [], ...g }); };
  const bricked = (plan, p) => (plan.bricks === "all" ? true : plan.bricks === "none" ? false : ["stairs", "lift", "washroom"].includes(p.kind));
  function outsideOf(plan, f, plain = true) {
    const pile = new Pile(plan.looks);
    const { storey, floors } = plan;
    const base = (f - 1) * storey;
    const parts = plan.on(f);
    const over = f < floors ? plan.on(f + 1) : [];
    const covered = (x, y) => over.some((p) => holds(p, x, y));
    for (const w of plan.walls(f)) {
      if (!w.side) continue;
      const p = w.a || w.b;
      const out = OUT[w.side];
      const brick = bricked(plan, p);
      wall(pile, w, base, storey, { closed: true, brick, tint: plan.facade ?? FACADE[brick ? 1 : 0] });
      const edge = w.at + out * THICK.outside;
      const [t0, t1] = [w.from - (w.corner[0] ? THICK.outside + 0.04 : 0), w.to + (w.corner[1] ? THICK.outside + 0.04 : 0)];
      const strip = (depth, y0, y1, color) => pile.piece(p, "band", w.side, (look) => across(pile.on(skinOf(look, "concrete")), w.along, t0, t1, Math.min(edge - out * 0.05, edge + out * depth), Math.max(edge - out * 0.05, edge + out * depth), y0, y1, colourOf(look, look.surface ? 0xffffff : color)), w.side);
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
          const wallLook = pile.looks ? pile.looks.of("facade", p, `${p.id}.facade.${w.side}`, w.side) : NONE; // as the wall below it, until somebody chooses something else
          pile.piece(p, "parapet", w.side, (own) => {
            const look = own.surface || own.color ? own : { ...wallLook, ...own };
            const top = base + storey + (own.high ?? 0.75);
            across(pile.on(skinOf(look, brick ? "brick" : "render")), w.along, a, b, c, d, base + storey, top, colourOf(look, look.surface || brick ? 0xffffff : plan.facade ?? FACADE[0]));
            across(pile.on("concrete"), w.along, a, b, c - 0.04, d + 0.04, top, top + 0.07, 0xe9e5dc);
          }, w.side);
          start = -1;
        }
      }
    }
    for (const p of parts) {
      if (f > 1) pile.on("concrete").box(p.x, base, p.y, p.x + p.w, base + 0.1, p.y + p.d, 0xd6d1c6, { faces: "y" }); // from below, where a floor stands over nothing
      if (p.kind !== "stairs" || f === floors) pile.piece(p, "roof", "", (look) => pile.on(skinOf(look, "roof")).box(p.x, base + storey - 0.1, p.y, p.x + p.w, base + storey - 0.03, p.y + p.d, colourOf(look, look.surface ? 0xffffff : 0xd6d1c6), { faces: "Y" }));
      if (f === floors && floors > 1 && p.kind === "stairs") { // the stairs come out on the roof under a small house
        pile.piece(p, "roofhouse", "", (look) => {
          pile.on(skinOf(look, "brick")).box(p.x, base + storey, p.y, p.x + p.w, base + storey + 2.5, p.y + p.d, colourOf(look, 0xffffff), { faces: "xXzZ" });
          pile.on("concrete").box(p.x - 0.25, base + storey + 2.5, p.y - 0.25, p.x + p.w + 0.25, base + storey + 2.68, p.y + p.d + 0.25, 0xe9e5dc);
        });
      }
    }
    const things = [];
    const signs = [];
    if (!plain && f === 1 && plan.title) for (const w of plan.walls(1)) for (const o of w.openings) if (o.style === "entrance" && w.side) { // the name of the building on the roof over each entrance
      const out = OUT[w.side];
      const at = w.at + out * (THICK.outside + 1.8);
      const middle = (o.from + o.to) / 2;
      const long = Math.min(3, Math.max(1.6, plan.title.length * 0.16));
      const one = { along: w.along, at, look: out, from: middle - long / 2, to: middle + long / 2, low: 2.86, high: 2.86 + long / 5 };
      const look = pile.piece_({ what: "nameplate", part: w.a || w.b, id: `${(w.a || w.b).id}.nameplate.0` }, () => across(pile.on("metal"), w.along, one.from - 0.03, one.to + 0.03, Math.min(at, at - out * 0.06), Math.max(at, at - out * 0.06), one.low - 0.04, one.high + 0.03, FRAME));
      if (!look.gone) signs.push((solids, { place, wide, high }) => hung(solids, one, place(0), wide, high, 0, 0.004, () => [1, 1, 1]));
    }
    if (!plain) {
      // what stands on every roof and hangs on the walls behind which it is cool
      for (const w of plan.walls(f)) {
        if (!w.side) continue;
        const [p, out] = [w.a || w.b, OUT[w.side]];
        const edge = w.at + out * THICK.outside;
        const turn = w.along ? (out < 0 ? 0 : Math.PI) : out < 0 ? Math.PI / 2 : -Math.PI / 2;
        const put = (name, t, h) => things.push({ name, x: w.along ? t : edge, y: w.along ? edge : t, turn, base: base + h, part: p });
        if (["office", "computer_lab", "server_room", "boardroom", "guest_room"].includes(p.kind)) w.openings.filter((o) => o.kind === "window" && o.low > 0.6).forEach((o, n) => { if (n % 2 === 0) put("outdoor_unit", (o.from + o.to) / 2, o.low - 0.78); });
        for (const [is, t, k] of [[w.corner[0], w.from, 1], [w.corner[1], w.to, -1]]) if (is && w.along) { // a pipe for the rain, at corners
          const [x, y] = [t + k * 0.12, edge + out * 0.07];
          pile.piece(p, "pipe", `${w.side}${k > 0 ? 0 : 1}`, () => pile.on("things").post(x, base - (f === 1 ? 0.14 : 0), y, storey + (f === 1 ? 0.14 : 0), 0.05, 0xc9c2b4, { sides: 10 }).box(x - 0.07, base + 1.8, Math.min(y, edge), x + 0.07, base + 1.84, Math.max(y, edge), 0x8b8f94));
        }
      }
      const open = parts.filter((p) => !over.some((q) => q.x < p.x + p.w && q.x + q.w > p.x && q.y < p.y + p.d && q.y + q.d > p.y));
      const [top, roof] = [base + storey - 0.03, open.filter((p) => !["stairs", "lift"].includes(p.kind))];
      open.filter((p) => p.kind === "washroom").forEach((p) => { for (const k of [0.3, 0.7]) things.push({ name: "water_tank", x: p.x + p.w / 2, y: p.y + p.d * k, turn: k, base: top, part: p }); });
      roof.forEach((p, n) => {
        if (p.kind === "corridor") { for (let t = 3; t < Math.max(p.w, p.d) - 2; t += 8) things.push({ name: "roof_vent", x: p.x + (p.w > p.d ? t : p.w / 2), y: p.y + (p.w > p.d ? p.d / 2 : t), turn: 0, base: top, part: p }); return; }
        if (p.w < 5 || p.d < 5 || p.kind === "washroom" || n % 3 === 2) return;
        for (let x = p.x + 1.6; x + 1.1 < p.x + p.w - 0.6; x += 2.1) for (let y = p.y + 1.8; y + 1 < p.y + p.d - 0.6; y += 2.4) things.push({ name: "solar_panel", x: x + 0.3, y, turn: Math.PI, base: top, part: p });
      });
    }
    noteGone(pile, plan.gone(f));
    return { pile, things: wanted(pile, things, plan.looks), grade: plain ? undefined : "fine", texts: signs.length ? [[plan.title, plan.tags, "entrance"]] : [], signs };
  }

  /** A picture on a wall: `cell` is its place on the sheet of `wide` by `high` points, as much of it as has the right form. */
  function hung(solids, { along, at, look, from, to, low, high: top }, [cx, cy, cw, ch], wide, high, base, away, lit) {
    const form = (to - from) / (top - low);
    const [w, h] = cw / ch > form ? [ch * form, ch] : [cw, cw / form];
    const [u0, u1, v0, v1] = [(cx + 1) / wide, (cx + w - 1) / wide, (cy + (ch - h) / 2 + 1) / high, (cy + (ch + h) / 2 - 1) / high];
    const c = at + look * away;
    const swap = along ? look < 0 : look > 0; // so that it can be read
    const k = lit(along ? (from + to) / 2 : c, (low + top) / 2, along ? c : (from + to) / 2, along ? 0 : look, 0, along ? look : 0);
    const n = solids.points.length / 3;
    const [a, b] = swap ? [to, from] : [from, to];
    const p = (t, y) => (along ? [t, base + y, c] : [c, base + y, t]);
    solids.face([p(a, low), p(b, low), p(b, top), p(a, top)], along ? [0, 0, look] : [look, 0, 0], 0xffffff, [[u0, v1], [u1, v1], [u1, v0], [u0, v0]]);
    for (let i = n; i < n + 4; i += 1) for (let j = 0; j < 3; j += 1) solids.colors[i * 3 + j] = k[j];
  }
  /** One half of a curtain, in folds. */
  function curtain(solids, { along, at, look, from, to, low, high, color }, base, lit) {
    const count = Math.round((to - from) / 0.02);
    solids.plate((u, v) => { const t = from + (to - from) * u; const c = at + look * (0.07 + 0.028 * Math.sin(u * count * 0.9) * (0.45 + 0.55 * (1 - v))); return along ? [t, base + low + (high - low) * v, c] : [c, base + low + (high - low) * v, t]; }, count, 4, 0.004, color, { metres: 0.4 });
    const n = solids.points.length - (count + 1) * 5 * 2 * 3;
    for (let i = n; i < solids.points.length; i += 3) { const k = lit(solids.points[i], solids.points[i + 1] - base, solids.points[i + 2], solids.normals[i], 0, solids.normals[i + 2]); for (let j = 0; j < 3; j += 1) solids.colors[i + j] *= Math.min(1.3, k[j]); }
  }

  /** One lamp under the ceiling. It is as bright as it is wished; what it does to the room is in building_light.js. */
  function lampOn(pile, p, { x, y, half, thin, size = 1, as = "", color }, base, high, off) {
    const glow = color === undefined ? 0xfffbef : color;
    const shines = (draw) => pile.lightedBy(p, "lamp", glow, draw);
    const shown = off ? 0x8f8d87 : glow;
    const top = base + high;
    if (as === "round") {
      const r = 0.24 * size;
      pile.on("paint").post(x, top - 0.07, y, 0.07, r + 0.02, 0xd9dcdf, { sides: 24 });
      shines((s) => s.post(x, top - 0.085, y, 0.012, r, shown, { sides: 24 }));
    } else if (as === "tube") {
      const long = Math.max(0.6, half * 1.25);
      pile.on("paint").box(x - long, top - 0.045, y - 0.035, x + long, top, y + 0.035, 0xe9ebec);
      shines((s) => s.post(x - long * 0.96, top - 0.075, y, long * 1.92, 0.019 * size, shown, { axis: "x", sides: 10 }));
    } else if (as === "pendant") {
      const [r, drop] = [0.2 * size, Math.min(0.95, high - 2.15)];
      pile.on("metal").post(x, top - drop, y, drop, 0.006, FRAME, { sides: 6 }).post(x, top - 0.03, y, 0.03, 0.05, FRAME, { sides: 14 });
      pile.on("gloss").post(x, top - drop - 0.2 * size, y, 0.2 * size, r, 0x2b3038, { end: 0.045, sides: 24 });
      shines((s) => s.post(x, top - drop - 0.2 * size - 0.004, y, 0.012, r * 0.9, shown, { sides: 24 }));
    } else if (as === "spots") {
      for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
        const [u, v] = [x + a * Math.max(0.3, half * 0.8), y + b * Math.max(0.2, thin * 2.2)];
        pile.on("metal").post(u, top - 0.02, v, 0.02, 0.055 * size, 0xc9cdd1, { sides: 16 });
        shines((s) => s.post(u, top - 0.026, v, 0.008, 0.042 * size, shown, { sides: 16 }));
      }
    } else {
      shines((s) => s.box(x - half, top - 0.05, y - thin * 0.8, x + half, top - 0.04, y + thin * 0.8, shown, { faces: "y" }));
      pile.on("paint").box(x - half - 0.03, top - 0.055, y - thin * 0.8 - 0.03, x + half + 0.03, top, y + thin * 0.8 + 0.03, 0xd9dcdf, { faces: "xXzZ" });
      for (const [a, b, c, d] of [[-half - 0.03, -thin * 0.8 - 0.03, half + 0.03, -thin * 0.8], [-half - 0.03, thin * 0.8, half + 0.03, thin * 0.8 + 0.03], [-half - 0.03, -thin, -half, thin], [half, -thin, half + 0.03, thin]]) pile.on("paint").box(x + a, top - 0.055, y + b, x + c, top - 0.05, y + d, 0xc9cdd1, { faces: "y" });
    }
  }
  /** One floor to look into, or with `inside` to stand in: then the walls go up to the ceiling. */
  function openFloor(plan, f, inside, plain, { live = false, dark = new Set() } = {}) {
    const pile = new Pile(plan.looks);
    const lights = new Map();
    /** How bright it is in a room. Hemisphere light gives less to what looks sideways or down, so that is taken out again here. */
    const lightOf = (room) => {
      if (!lights.has(room)) {
        const at = room ? buildingLight.lightIn(room, plan.walls(f), storey - SLAB, !dark.has(room.id)) : () => [1, 1, 1];
        lights.set(room, inside ? (x, h, y, nx, nh, ny) => { const k = BRIGHT / (0.5 + 0.5 * SIDES + nh * (0.5 - 0.5 * SIDES)); return at(x, h, y, nx, nh, ny).map((v) => v * k); }
          : (x, h) => { const v = 0.8 + 0.2 * Math.min(1, h / 1.4); return [v, v, v]; });
      }
      return lights.get(room);
    };
    lightOf.room = (x, y) => parts.find((p) => holds(p, x, y));
    const lit = plain ? null : lightOf;
    const { storey, floors } = plan;
    const base = (f - 1) * storey;
    const full = storey - SLAB;
    const high = inside ? full : Math.min(CUT, full);
    const parts = plan.on(f);
    const walls = plan.walls(f);
    const own = live && inside ? plan.own?.(f) || [] : []; // what the institution has put here
    const things = [];
    const boxes = [];
    const [texts, signs] = [[], []]; // beside the doors
    const moving = live && inside ? [] : null; // doors that open and close
    const hanging = []; // {name or text, along, at, from, to, low, high, room}
    for (const w of walls) {
      const p = w.side ? w.a || w.b : null;
      const brick = Boolean(p) && bricked(plan, p);
      wall(pile, w, base, high, { full, brick, tint: plan.facade ?? FACADE[brick ? 1 : 0], lit, moving });
      if (w.side) { const out = OUT[w.side]; const edge = w.at + out * THICK.outside; across(pile.on("concrete"), w.along, w.from - (w.corner[0] ? THICK.outside : 0), w.to + (w.corner[1] ? THICK.outside : 0), Math.min(w.at, edge + out * 0.03), Math.max(w.at, edge + out * 0.03), base - SLAB, base, 0xd9d2c4); }
      // the corner between wall and floor is a little darker, as it is in a real room
      if (plain) for (const k of w.side ? [-OUT[w.side]] : [-1, 1]) {
        const c = w.at + (w.side ? 0 : (k * THICK.inside) / 2);
        const e = c + k * 0.55;
        const s = pile.on("shade");
        const y = base + 0.006;
        const corners = w.along ? [[w.from, y, c], [w.to, y, c], [w.to, y, e], [w.from, y, e]] : [[c, y, w.from], [c, y, w.to], [e, y, w.to], [e, y, w.from]];
        s.face(corners, [0, 1, 0], 0xffffff, [[0, 0], [1, 0], [1, 1], [0, 1]], [1, 1, 0, 0]);
      }
    }
    parts.forEach((p, n) => {
      const below = p.kind === "stairs" && f > 1;
      const usual = finishes.get(p)?.floor || FLOORS[p.kind] || "terrazzo";
      const flat = (on, h, k, color) => pile.lightedBy(p, on, color, (solids) => solids.sheet([p.x, h, p.y], [p.w, 0, 0], [0, 0, p.d], Math.ceil(p.w / 0.45), Math.ceil(p.d / 0.45), [0, k, 0], color, (q) => [q[0], q[2]], (q) => lightOf(p)(q[0], h - base, q[2], 0, k, 0)));
      if (!below) pile.piece(p, "floor", "", (look) => {
        const [surface, color] = [floorSkin(look, usual), colourOf(look, usual === "paint" && !look.surface ? 0xcfc8bb : 0xffffff)];
        if (lit && inside) flat(surface, base, 1, color); else pile.on(surface).box(p.x, base - 0.05, p.y, p.x + p.w, base, p.y + p.d, color, { faces: "Y" });
      });
      if (p.kind === "stairs") pile.piece(p, "stairs", "", () => stairs(pile, p, base, storey, { up: f < floors, below, high }));
      if (p.kind === "stairs" && inside && lit) { // the shaft goes on upwards, or ends below the roof
        const top = base + (f < floors ? storey + 2.6 : high);
        const [dim, uvOf] = [([, h]) => { const k = 1.15 - 0.1 * Math.max(0, h - base - high); return [k, k * 0.98, k * 0.94]; }, (q) => [q[0] + q[2], q[1]]];
        if (top > base + high) for (const [corner, along, normal] of [[[p.x, base + high, p.y], [p.w, 0, 0], [0, 0, 1]], [[p.x, base + high, p.y + p.d], [p.w, 0, 0], [0, 0, -1]], [[p.x, base + high, p.y], [0, 0, p.d], [1, 0, 0]], [[p.x + p.w, base + high, p.y], [0, 0, p.d], [-1, 0, 0]]]) pile.on("paint").sheet(corner, along, [0, top - base - high, 0], 1, 6, normal, 0xf3eee4, uvOf, dim);
        pile.on("paint").sheet([p.x, top, p.y], [p.w, 0, 0], [0, 0, p.d], 1, 1, [0, -1, 0], 0xf4f1ea, uvOf, () => [1.35, 1.32, 1.26]);
        pile.on("block").box(p.x - 0.2, base + high, p.y - 0.2, p.x + p.w + 0.2, top + 0.1, p.y + p.d + 0.2, 0);
      }
      if (inside && p.kind !== "stairs") {
        pile.piece(p, "ceiling", "", (look) => {
          if (lit) flat(skinOf(look, HUNG.includes(p.kind) ? "ceiling_tiles" : "paint"), base + high, -1, colourOf(look, look.surface && !COLOURED.has(SKINS[look.surface]) ? 0xffffff : 0xf4f1ea));
          else pile.on(look.surface ? skinOf(look, "ceiling") : "ceiling").box(p.x, base + high, p.y, p.x + p.w, base + high + 0.05, p.y + p.d, colourOf(look, look.surface ? 0xffffff : 0xe4e1da), { faces: "y" });
        });
        pile.on("concrete").box(p.x - 0.27, base + high + 0.02, p.y - 0.27, p.x + p.w + 0.27, base + storey, p.y + p.d + 0.27, 0xd9d2c4); // no sun through the joints
        for (const lamp of buildingLight.lampsOf(p)) pile.piece(p, "lamp", lamp.n, () => lampOn(pile, p, lamp, base, high, dark.has(p.id)));
      }
      if (p.kind === "lift") pile.on("metal").box(p.x + 0.1, base + 0.01, p.y + 0.1, p.x + p.w - 0.1, base + 0.03, p.y + p.d - 0.1, 0x8d969f, { faces: "Y" });
      const what = p.kind === "corridor" ? buildingFurniture.furnishCorridor(p, walls, n) : buildingFurniture.furnish(p, buildingShapes.frameOf(p, buildingShapes.frontOf(p)), storey);
      const [gone, counts, standing] = [[], new Map(), what.things];
      buildingLooks.tag(p, what.things, counts);
      const placed = buildingLooks.boxes(p, what.boxes, plan.looks, gone); // addresses are given before anything makes room for something else
      if (inside && live) buildingLive.makeRoom(p, what, own, finishes.get(p)?.empty);
      what.things = buildingLooks.dress(p, what.things, plan.looks, gone);
      const rest = what.boxes.length ? placed : [];
      for (const [[x0, y0, z0, x1, y1, z1, color], piece] of rest) if (y1 <= high + 0.02 || inside || y0 < high) pile.piece_({ ...piece, part: p }, (look) => pile.on(look.surface ? skinOf(look, "things") : "things").box(x0, base + y0, z0, x1, base + (y1 <= high + 0.02 || inside ? y1 : high), z1, look.surface && !look.color && !COLOURED.has(SKINS[look.surface]) ? 0xffffff : color));
      boxes.push(...rest.map(([b]) => b));
      if (moving) for (const w of what.writing) w.look = plan.looks.of("board", p, `${p.id}.board.0`);
      if (lit && inside) {
        const light = lightOf(p);
        const frame = buildingShapes.frameOf(p, buildingShapes.frontOf(p));
        // posters and what hangs have their addresses from the walls as they were made at first, curtains go with the windows as they are now
        const more = buildingFine.decorate(p, plan.usual(f), high, n, standing);
        if (plan.looks.has("window")) more.curtains = buildingFine.decorate(p, walls, high, n, []).curtains;
        const covered = (one) => one.away === undefined && walls.some((w) => w.along === one.along && Math.abs(w.at - one.at) < 0.3 && w.openings.some((o) => o.look && o.from < one.to + 0.03 && o.to > one.from - 0.03 && o.low < one.high && o.high > one.low)); // a larger window is there now
        more.pictures = more.pictures.map((one, k) => { const kind = one.text ? "sign" : "poster"; const piece = { what: kind, part: p, id: `${p.id}.${kind}.${k}` }; return { ...one, piece, wish: plan.looks.of(kind, p, piece.id) }; });
        for (const one of more.pictures) if (one.wish.gone) gone.push({ ...one.piece, part: p.id, gone: true });
        more.pictures = more.pictures.filter((one) => !one.wish.gone && !covered(one)).map((one) => {
          const { size = 1, dx = 0, up = 0 } = one.wish;
          if (one.wish === NONE) return one;
          const [t, h, a, b] = [(one.from + one.to) / 2 + dx, (one.low + one.high) / 2 + up, ((one.to - one.from) / 2) * size, ((one.high - one.low) / 2) * size];
          return { ...one, name: one.wish.as || one.name, from: t - a, to: t + a, low: Math.max(0.05, h - b), high: Math.min(high - 0.03, h + b) };
        });
        for (const w of what.writing) { // on the board
          const look = plan.looks.of("board", p, `${p.id}.board.0`);
          if (look.gone || look.as === "none") continue;
          const [[ax, ay], [bx, ey]] = [frame.at(w.u0, 0.117), frame.at(w.u1, 0.117)];
          const along = Math.abs(bx - ax) > Math.abs(ey - ay);
          const [inX, inY] = frame.at((w.u0 + w.u1) / 2, 1);
          const [k, by] = [(look.size || 1) * (look.wide || 1), along ? look.dx || 0 : look.dy || 0];
          const [t, half] = [(along ? ax + bx : ay + ey) / 2 + by, (Math.abs(along ? bx - ax : ey - ay) / 2) * k];
          const tall = (w.high - w.low) * (look.size || 1) * (look.high || 1);
          more.pictures.push({ name: look.as || w.name, along, at: along ? ay : ax, look: Math.sign(along ? inY - ay : inX - ax), from: t - half, to: t + half, low: w.low + (look.up || 0), high: w.low + (look.up || 0) + tall, away: 0.001, piece: { what: "board", part: p, id: `${p.id}.board.0` } });
        }
        for (const one of more.pictures) {
          if (own.length && buildingLive.hides(own, p, one)) continue;
          if (moving && one.name && one.away === undefined) hanging.push({ ...one, room: p });
          pile.piece_(one.piece, (look) => {
            if (one.text) { texts.push(one.text); signs.push([one, light]); }
            else hung(pile.on("pictures"), one, buildingPictures.CELLS[one.name], buildingPictures.WIDE, buildingPictures.HIGH, base, one.away || 0.012, light);
            if (!one.away) { const [c0, c1] = [one.at, one.at + one.look * 0.011]; across(pile.on(skinOf(look, "paint")), one.along, one.from - 0.008, one.to + 0.008, Math.min(c0, c1), Math.max(c0, c1), base + one.low - 0.008, base + one.high + 0.008, one.text ? 0x9aa3ad : 0x4b3a2a, {}); }
          });
        }
        more.curtains.forEach((one, k) => pile.piece(p, "curtain", k >> 1, (look) => {
          const middle = (more.curtains[k & ~1].from + more.curtains[k | 1].to) / 2; // each half reaches as far towards it as they are shut
          const edge = k % 2 ? one.from + (middle - one.from) * (look.shut || 0) : one.to + (middle - one.to) * (look.shut || 0);
          curtain(pile.on("cloth"), { ...one, color: colourOf(look, one.color), ...(k % 2 ? { from: edge } : { to: edge }) }, base, light);
        }));
        const hangs = buildingLooks.tag(p, more.things, counts);
        what.things.push(...buildingLooks.dress(p, finishes.get(p)?.empty ? hangs.filter((t) => ["switches", "exit_sign", "extinguisher"].includes(t.name)) : hangs, plan.looks, gone));
      }
      if (inside) for (const n of plan.lampsGone(p.id)) gone.push({ id: `${p.id}.lamp.${n}`, what: "lamp", part: p.id, gone: true });
      noteGone(pile, gone);
      for (const t of what.things) if (t.piece) pile.pieces.set(t.piece.id, { ...t.piece, spans: [], colors: new Set(), skins: new Set() });
      if (moving) for (const w of what.writing) if (!w.look?.gone) { const [[ax, ay], [bx, by]] = [buildingShapes.frameOf(p, buildingShapes.frontOf(p)).at(w.u0, 0.12), buildingShapes.frameOf(p, buildingShapes.frontOf(p)).at(w.u1, 0.12)]; const along = Math.abs(bx - ax) > Math.abs(by - ay); hanging.push({ name: w.name, board: true, dark: ["boardroom"].includes(p.kind), room: p, along, at: along ? ay : ax, look: along ? Math.sign(p.y + p.d / 2 - ay) : Math.sign(p.x + p.w / 2 - ax), from: Math.min(along ? ax : ay, along ? bx : by), to: Math.max(along ? ax : ay, along ? bx : by), low: w.low, high: w.high }); }
      things.push(...what.things.map((t) => ({ ...t, base: base + (t.high || 0), room: n, light: lit && inside ? lightOf(p)(t.x, 0.7, t.y, 0, 1, 0).map((v) => 0.25 + 0.75 * v) : null })));
    });
    if (moving) for (const p of parts) if (p.kind === "lift") pile.piece(p, "cabin", "", () => buildingLive.cabin(p, base, high, (on) => pile.on(plain && ["mirror", "steel"].includes(on) ? "metal" : on)));
    noteGone(pile, plan.gone(f));
    return { pile, things, plain, texts, moving, usable: moving && buildingLive.find({ parts, walls, things, hanging, moving, lit: Boolean(lit) }), signs: signs.map(([one, light], n) => (solids, { place, wide, high: tall }) => hung(solids, one, place(n), wide, tall, base, 0.012, light)),
      contact: plain ? null : buildingLight.contactOf(parts, walls, things.filter((t) => t.base === base), boxes, (name) => (buildingFurniture.THINGS[name] ? buildingFurniture.thing(name, false) : buildingFine.thing(name))) };
  }

  /** Lawn, paths to the entrances, beds and trees, so that the building stands somewhere. Made up, too. */
  function ground(plan, plain = true) {
    const pile = new Pile(plan.looks);
    const { w, d } = plan.size;
    const far = 900;
    const seeds = random(7);
    const next = () => seeds();
    const LAWN = -0.14;
    const lawn = (draw) => pile.piece(AROUND, "lawn", "", (look) => draw(skinOf(look, "grass"), colourOf(look, 0xffffff)));
    if (plain) lawn((s, color) => pile.on(s).box(-far, -0.4, -far, w + far, LAWN, d + far, color, { faces: "Y" }));
    else { // the lawn is not the same everywhere: dry and fresh patches, darker towards the building
      const [soft, more] = [noise(151, 9), noise(152, 23)];
      const near = 45;
      const shade = ([x, , y]) => { const [a, b] = [((x * 3) % SIZE + SIZE) % SIZE, ((y * 3) % SIZE + SIZE) % SIZE]; const k = 0.76 + soft(a, b) * 0.42 + (more(a, b) - 0.5) * 0.16; const dry = Math.max(0, soft(b, a) - 0.55) * 0.9; return [k * (1 + dry * 0.55), k * (1 + dry * 0.12), k * (1 - dry * 0.2)]; };
      lawn((s, color) => { pile.on(s).sheet([-near, LAWN, -near], [w + 2 * near, 0, 0], [0, 0, d + 2 * near], Math.ceil((w + 2 * near) / 2.5), Math.ceil((d + 2 * near) / 2.5), [0, 1, 0], color, (p) => [p[0], p[2]], shade);
        for (const [x0, y0, x1, y1] of [[-far, -far, w + far, -near], [-far, d + near, w + far, d + far], [-far, -near, -near, d + near], [w + near, -near, w + far, d + near]]) pile.on(s).box(x0, -0.4, y0, x1, LAWN, y1, color === 0xffffff ? 0xf4f1ee : color, { faces: "Y" }); });
      // trees and hills far away, a band around everything
      const [cx, cy] = [w / 2, d / 2];
      for (const [radius, low, high, color, seed, step] of [[430, 16, 44, 0x8fa9ad, 161, 2], [250, 6, 13, 0x5f7d55, 163, 1.5]]) {
        const line = noise(seed, 32);
        const fine = noise(seed + 1, 64);
        pile.piece(AROUND, "hills", "", (look) => {
        const ring = pile.on("distant");
        const count = Math.round(360 / step);
        const top = (n) => { const a = ((n % count) / count) * SIZE; return LAWN + low + (high - low) * (line(a, 0) * 0.75 + fine(a, 9) * 0.25); };
        for (let n = 0; n < count; n += 1) {
          const [a, b] = [n, n + 1].map((k) => (k / count) * Math.PI * 2);
          const at = (q, y) => [cx + Math.cos(q) * radius, y, cy + Math.sin(q) * radius];
          const [m, o] = [n, n + 1].map((k) => 0.86 + fine(((k % count) / count) * SIZE, 40) * 0.26);
          ring.face([at(a, LAWN - 1), at(b, LAWN - 1), at(b, top(n + 1)), at(a, top(n))], [-Math.cos(a), 0, -Math.sin(a)], colourOf(look, color), [[0, 0], [1, 0], [1, 1], [0, 1]], [0.72 * m, 0.72 * o, o, m]);
        }
        });
      }
    }
    pile.piece(AROUND, "apron", "", (look) => pile.on(skinOf(look, "paving")).box(-2.2, -0.16, -2.2, w + 2.2, -0.12, d + 2.2, colourOf(look, 0xffffff), { faces: "Y" }));
    const paths = [];
    const things = [];
    const thing = (name, x, y, turn = 0, size = 1, base = LAWN) => things.push({ name, x, y, turn, size, base });
    for (const one of plan.walls(1)) {
      for (const o of one.openings) {
        if (o.style !== "entrance" || !one.side) continue;
        const out = OUT[one.side];
        const [c0, c1] = [one.at + out * THICK.outside, one.at + out * (plain ? 14 : 30)];
        const box = one.along ? [o.from - 0.8, Math.min(c0, c1), o.to + 0.8, Math.max(c0, c1)] : [Math.min(c0, c1), o.from - 0.8, Math.max(c0, c1), o.to + 0.8];
        paths.push(box);
        const n = paths.length - 1;
        pile.piece(AROUND, "path", n, (look) => pile.on(skinOf(look, "paving")).box(box[0], -0.16, box[1], box[2], -0.1, box[3], colourOf(look, 0xf3eee4), { faces: "Y" }));
        across(pile.on("concrete"), one.along, o.from - 0.6, o.to + 0.6, Math.min(c0, c0 + out * 1.4), Math.max(c0, c0 + out * 1.4), -0.15, -0.01, 0xd9d2c4);
        if (plain) continue;
        const at = (t, away) => (one.along ? [t, c0 + out * away] : [c0 + out * away, t]);
        const turn = one.along ? (out < 0 ? 0 : Math.PI) : out < 0 ? Math.PI / 2 : -Math.PI / 2;
        for (const t of [o.from - 0.95, o.to + 0.8]) across(pile.on("concrete"), one.along, t, t + 0.15, Math.min(c0 + out * 2.6, c1), Math.max(c0 + out * 2.6, c1), -0.2, -0.05, 0xc4bdb0); // kerbs
        across(pile.on("things"), one.along, o.from + 0.1, o.to - 0.1, Math.min(c0 + out * 0.25, c0 + out * 1.1), Math.max(c0 + out * 0.25, c0 + out * 1.1), -0.012, 0.006, 0x3d3a36); // a mat
        for (const t of [o.from - 1.35, o.to + 1.35]) thing("planter", ...at(t, 0.75), turn, 1, -0.12);
        for (const [n, t] of [o.from - 1.7, o.to + 1.7].entries()) { thing("park_bench", ...at(t, 5.2), turn + (n ? -Math.PI / 2 : Math.PI / 2), 1, LAWN); thing("lamp", ...at(t, 9), turn, 1, LAWN); thing("lamp", ...at(t, 22), turn, 1, LAWN); }
        thing("cycle_stand", ...at(o.to + 4.5, 3.6), turn);
      }
    }
    const free = (x, y, room = 2) => !paths.some((b) => x > b[0] - room && x < b[2] + room && y > b[1] - room && y < b[3] + room);
    if (!plain) {
      // beds with shrubs along the walls, where no door is
      let beds = 0;
      for (const one of plan.walls(1)) {
        if (!one.side || !one.air || one.to - one.from < 3) continue;
        const out = OUT[one.side];
        const c = one.at + out * (THICK.outside + 0.02);
        const doors = one.openings.filter((o) => o.kind === "door").map((o) => [o.from - 2.1, o.to + 2.1]);
        let start = one.from + 0.5;
        for (const [a, b] of [...doors, [one.to - 0.5, one.to]]) {
          if (a - start > 1.4) {
            const [c0, c1] = [Math.min(c, c + out * 0.95), Math.max(c, c + out * 0.95)];
            const from = start;
            pile.piece(AROUND, "bed", beds++, (look) => { across(pile.on(skinOf(look, "soil")), one.along, from, a, c0, c1, -0.2, -0.05, colourOf(look, 0xffffff), { faces: "Y" });
            for (const [t0, t1, e0, e1] of [[start - 0.08, a + 0.08, out > 0 ? c1 : c0 - 0.08, out > 0 ? c1 + 0.08 : c0], [start - 0.08, start, c0, c1], [a, a + 0.08, c0, c1]]) across(pile.on("concrete"), one.along, t0, t1, e0, e1, -0.2, -0.02, 0xc4bdb0); });
            for (let t = start + 0.4; t < a - 0.3; t += 0.55 + next() * 0.35) { const away = out * (0.3 + next() * 0.4); thing(["shrub", "shrub", "flowers", "grass_tuft"][Math.floor(next() * 4)], one.along ? t : c + away, one.along ? c + away : t, next() * 6, 0.7 + next() * 0.45, -0.06); }
          }
          start = Math.max(start, b);
        }
      }
      for (let n = 0; n < 420; n += 1) { // longer grass here and there
        const [x, y] = [-16 + next() * (w + 32), -16 + next() * (d + 32)];
        if ((x < -3 || x > w + 3 || y < -3 || y > d + 3) && free(x, y, 0.3)) thing("grass_tuft", x, y, next() * 6, 0.45 + next() * 0.5);
      }
    }
    const around = [];
    for (let x = -4; x < w + 6; x += 7.5) around.push([x, -7.5], [x, d + 7.5]);
    for (let y = -2; y < d + 4; y += 7.5) around.push([-8, y], [w + 8, y]);
    if (!plain) for (let n = 0; n < 34; n += 1) { const a = next() * Math.PI * 2; const far2 = 20 + next() * 34; around.push([w / 2 + Math.cos(a) * (w / 2 + far2), d / 2 + Math.sin(a) * (d / 2 + far2)]); }
    around.forEach(([x, y], n) => {
      const [px, py] = [x + next() * 3 - 1.5, y + next() * 3 - 1.5];
      if (!free(px, py)) return;
      const kind = plain ? (n % 4 === 3 ? "bush" : "tree") : ["tree", "tree_2", "tree", "shrub", "tree_3"][n % 5];
      things.push({ name: kind, x: px, y: py, turn: next() * 6, size: kind === "shrub" ? 1.1 + next() * 0.6 : 0.75 + next() * 0.55, base: LAWN, light: plain ? null : [0.88 + next() * 0.26, 0.92 + next() * 0.14, 0.8 + next() * 0.2] });
    });
    if (plain) for (const [x0, y0, x1, y1] of paths) things.push({ name: "lamp", x: x1 - x0 < y1 - y0 ? x0 - 0.5 : (x0 + x1) / 2, y: x1 - x0 < y1 - y0 ? (y0 + y1) / 2 : y0 - 0.5, turn: 0, base: LAWN });
    return { pile, things: wanted(pile, things, plan.looks), grade: plain ? undefined : "fine" };
  }

  /** The plan of one building with what is calculated from it, kept as long as the plan is the same. */
  /** What stands over a room: its number, and its name if it is one of its own ("107 Kestrel Library") and not only what every classroom is called. */
  function labelsOf(parts) {
    const bare = (p) => (p.name || "").replace(/[\d\s]+$/, "").toLowerCase();
    const often = new Map();
    for (const p of parts) often.set(bare(p), (often.get(bare(p)) || 0) + 1);
    return new Map(parts.map((p) => [p.id, !p.code ? p.name : p.name && often.get(bare(p)) < 2 && bare(p) !== p.kind.replace(/_/g, " ") && !p.name.includes(p.code) ? `${p.code} ${p.name.slice(0, 30)}` : p.code]));
  }
  function planOf({ parts, storey, floors, size, title = "", tags = [], own = null }) {
    for (const p of parts) finishes.delete(p);
    const color = (hex) => (hex ? parseInt(hex.slice(1), 16) : undefined);
    for (const [id, { wall, lower, floor, empty }] of Object.entries(own?.rooms || {})) { const p = parts.find((q) => q.id === id); if (p) finishes.set(p, { wall: color(wall), lower: color(lower), floor: Object.values(FLOORS).includes(floor) ? floor : undefined, empty }); }
    const [on, usual, walls, lost, lampsGone, said] = [new Map(), new Map(), new Map(), new Map(), new Map(), { by: null, labels: null }];
    const plan = { parts, storey, floors, size, title, tags: tags.slice(0, 3).join(" · "), rooms: JSON.stringify([own?.rooms || {}, own?.outside || {}]), facade: own?.outside?.wall ? color(own.outside.wall) : null, bricks: own?.outside?.bricks || "", looks: buildingLooks.make(own?.looks), emptied: new Set(Object.entries(own?.rooms || {}).filter(([, r]) => r.empty).map(([id]) => id)),
      labels: () => { const by = parts.map((p) => p.name).join("\n"); if (said.by !== by) Object.assign(said, { by, labels: labelsOf(parts) }); return said.labels; },
      on: (f) => { if (!on.has(f)) on.set(f, parts.filter((p) => p.floor === f)); return on.get(f); },
      /** As the plan and OmniSpace make them. */
      usual: (f) => { if (!usual.has(f)) usual.set(f, buildingShapes.wallsOf(plan.on(f), storey - SLAB)); return usual.get(f); },
      /** The same with the windows that the institution wants. */
      walls: (f) => { if (!walls.has(f)) { const own_ = plan.usual(f).map((w) => ({ ...w, openings: w.openings })); lost.set(f, buildingLooks.openings(own_, plan.looks, storey - SLAB)); walls.set(f, own_); } return walls.get(f); },
      /** What was taken away on a floor and is not drawn anywhere: windows. */
      gone: (f) => { plan.walls(f); return lost.get(f); },
      lampsGone: (id) => lampsGone.get(id) || [],
      /** Other looks for the same plan. */
      wear(list) { plan.looks = buildingLooks.make(list); walls.clear(); lost.clear(); lights(); } };
    function lights() {
      lampsGone.clear();
      for (const p of parts) {
        const off = buildingLight.dressLamps(p, plan.looks.has("lamp") ? (l, n) => { const look = plan.looks.of("lamp", p, `${p.id}.lamp.${n}`); return look.color ? { ...look, color: buildingLooks.number(look.color) } : look; } : null);
        if (off.length) lampsGone.set(p.id, off);
      }
    }
    lights();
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
    let air = SKIES.day;
    const three = (c) => new THREE.Vector3(...c);
    const dome = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.ShaderMaterial({ side: THREE.DoubleSide, depthWrite: false, fog: false, toneMapped: false,
      vertexShader: "varying vec3 way; void main() { way = position; vec4 p = projectionMatrix * vec4(mat3(modelViewMatrix) * position, 1.0); gl_Position = p.xyww; }",
      uniforms: { below: { value: new THREE.Color(0.8, 0.88, 0.95) }, clouds: { value: LEVELS[level].plain ? 0 : 1 }, top: { value: three(air.top) }, rim: { value: three(air.rim) }, glow: { value: three(air.glow) }, at: { value: three([-0.52, 0.78, 0.62]).normalize() }, cover: { value: 0.5 }, stars: { value: 0 }, dim: { value: 1 } },
      fragmentShader: `varying vec3 way; uniform vec3 below; uniform vec3 top; uniform vec3 rim; uniform vec3 glow; uniform vec3 at; uniform float clouds; uniform float cover; uniform float stars; uniform float dim;
        float chance(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
        float soft(vec2 p) { vec2 i = floor(p); vec2 f = fract(p); f = f * f * (3.0 - 2.0 * f); return mix(mix(chance(i), chance(i + vec2(1.0, 0.0)), f.x), mix(chance(i + vec2(0.0, 1.0)), chance(i + vec2(1.0, 1.0)), f.x), f.y); }
        void main() {
          vec3 to = normalize(way);
          float h = to.y;
          vec3 c = mix(rim, top, pow(clamp(h, 0.0, 1.0), 0.6));
          if (stars > 0.5 && h > 0.02) { vec3 q = to * 170.0; vec3 i = floor(q); float s = chance(i.xy + i.z * 7.3); c += vec3(0.9, 0.95, 1.0) * step(0.9965, s) * smoothstep(0.5, 0.1, length(fract(q) - 0.5)) * smoothstep(0.02, 0.3, h); }
          if (clouds > 0.5 && h > 0.01) {
            vec2 p = to.xz / (h + 0.12) * 1.6;
            float n = soft(p) * 0.5 + soft(p * 2.1 + 3.1) * 0.27 + soft(p * 4.3 + 7.7) * 0.14 + soft(p * 8.9) * 0.09;
            float low = 0.86 - cover * 0.72;
            float much = smoothstep(low, low + 0.24, n) * smoothstep(0.01, 0.2, h) * smoothstep(0.0, 0.04, cover);
            c = mix(c, mix(vec3(0.99, 0.99, 1.0), vec3(0.82, 0.86, 0.91), smoothstep(0.62, 0.9, n)) * dim, much * 0.85);
            c += glow * pow(max(0.0, dot(to, at)), 24.0);
          }
          if (h < 0.0) c = mix(rim, below, clamp(-h * 5.0, 0.0, 1.0));
          gl_FragColor = vec4(c, 1.0);
        }` }));
    dome.geometry = geometryOf(new Solids().ball(0, 0, 0, 1, 1, 1, 0xffffff, { rows: 16, sides: 24 }), false);
    dome.frustumCulled = false;
    dome.renderOrder = -1;
    world.add(dome);
    /** What windows and floors reflect of it. */
    function reflected() {
      const around = new THREE.Scene();
      const copy = dome.clone();
      copy.material = dome.material.clone();
      copy.material.uniforms.below.value.setRGB(0.5, 0.52, 0.45).multiplyScalar(air.dim); // the lawn, in what windows reflect
      around.add(copy);
      const maker = new THREE.PMREMGenerator(renderer);
      const { texture } = maker.fromScene(around, 0, 0.1, 10);
      copy.material.dispose();
      maker.dispose();
      return texture;
    }
    /** The time of day and the weather that the institution wants. Says whether it is another one. */
    function takeSky(wish = NONE) {
      const next = SKIES[wish.as] || SKIES.day;
      const cover = wish.clouds ?? next.cover;
      const u = dome.material.uniforms;
      if (next === air && u.cover.value === cover) return false;
      air = next;
      u.top.value.set(...air.top); u.rim.value.set(...air.rim); u.glow.value.set(...air.glow); u.below.value.setRGB(...air.rim);
      u.at.value.set(-0.52, 0.78 * air.low, 0.62).normalize();
      u.cover.value = cover; u.stars.value = air.stars ? 1 : 0; u.dim.value = air.dim;
      world.fog.color.setRGB(...air.rim, THREE.SRGBColorSpace);
      sun.color.set(air.sun);
      buildingLight.daylight({ strong: air.tint ? air.strong * 0.95 : 1, tint: air.tint ? air.tint.map((v) => v * 1.05) : null });
      const was = openAir;
      openAir = reflected();
      materials.forEach((m) => { if (m.envMap === was) m.envMap = openAir; });
      if (world.environment === was) world.environment = openAir;
      was.dispose();
      return true;
    }

    /** What a lamp-lit room looks like to things that shine: bright strips above, windows on one side. */
    function roomAround() {
      const room = new THREE.Scene();
      const add = (solids) => { const m = new THREE.Mesh(geometryOf(solids, false), new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, toneMapped: false })); room.add(m); return m; };
      const bright = (mesh, k) => { const c = mesh.geometry.attributes.color; for (let n = 0; n < c.array.length; n += 1) c.array[n] *= k; };
      add(new Solids().box(-6, -1.2, -5, 6, 2, 5, 0xb9b2a4, { faces: "xXzZ" }).box(-6, -1.2, -5, 6, -1.19, 5, 0x7a6a56, { faces: "Y" }).box(-6, 1.99, -5, 6, 2, 5, 0xd8d5cd, { faces: "y" }));
      const lamps = new Solids();
      for (const x of [-4, 0, 4]) for (const z of [-3, 0, 3]) lamps.box(x - 0.8, 1.9, z - 0.2, x + 0.8, 1.95, z + 0.2, 0xfff4e0);
      bright(add(lamps), 14);
      const windows = new Solids();
      for (const x of [-4, -1.4, 1.2, 3.8]) windows.box(x - 0.9, -0.2, 4.9, x + 0.9, 1.5, 4.95, 0xdcecff);
      bright(add(windows), 5);
      const maker = new THREE.PMREMGenerator(renderer);
      const { texture } = maker.fromScene(room, 0.02, 0.1, 20);
      room.traverse((m) => { m.geometry?.dispose(); m.material?.dispose(); });
      maker.dispose();
      return texture;
    }
    let openAir = reflected();
    world.environment = openAir;
    let indoors = null;

    function geometryOf(solids, withUv = true, colors = null) {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(solids.points), 3));
      g.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(solids.normals), 3));
      g.setAttribute("color", new THREE.BufferAttribute(colors || new Float32Array(solids.colors), 3));
      if (withUv) g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(solids.uv), 2));
      g.setIndex(new THREE.BufferAttribute(solids.points.length / 3 > 65535 ? new Uint32Array(solids.order) : new Uint16Array(solids.order), 1));
      return g;
    }
    const materials = new Map();
    function materialOf(surface) {
      if (materials.has(surface)) return materials.get(surface);
      const plainOnes = {
        paint: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9 }), things: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.62 }),
        steel: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.32, metalness: 0.85 }), gloss: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.28 }),
        screen: () => new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false }), leaves: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.55, side: THREE.DoubleSide }),
        mirror: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.04, metalness: 1, envMapIntensity: 2.2 }),
        block: () => new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false }),
        cap: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 1 }), metal: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.42, metalness: 0.55 }),
        glass: () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.06, metalness: 0.1, transparent: true, opacity: 0.28, depthWrite: false }),
dark_glass: () => (LEVELS[level].plain ? new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.12, metalness: 0.9, envMap: openAir, envMapIntensity: 1.15 }) : roomsBehindGlass()),
        distant: () => new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide }),
        foliage: () => { const m = printed(buildingPictures.foliage(canvasOf()), 256, 256); m.alphaTest = 0.4; m.side = THREE.DoubleSide; m.roughness = 0.9; m.envMapIntensity = 0.6; m.onBeforeCompile = (shader) => { shader.fragmentShader = shader.fragmentShader.replace("#include <normal_fragment_begin>", "#include <normal_fragment_begin>\nnormal = normalize(vNormal);"); }; return m; },
        ceiling: () => new THREE.MeshBasicMaterial({ vertexColors: true }), lamp: () => new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false }),
        shade: () => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1,
          vertexShader: "attribute vec3 color; varying float dark; void main() { dark = color.r; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }", fragmentShader: "varying float dark; void main() { gl_FragColor = vec4(0.05, 0.04, 0.03, dark * dark * 0.42); }" }),
      };
      let m;
      const plainName = bare(surface);
      const size = Number(/@([\d.]+)/.exec(surface)?.[1] || 1);
      if (surface !== plainName && plainOnes[plainName]) m = plainOnes[plainName]();
      else if (surface === "pictures") m = printed(buildingPictures.sheet(canvasOf()), buildingPictures.WIDE, buildingPictures.HIGH);
      else if (plainOnes[surface]) m = plainOnes[surface]();
      else {
        const p = picture({ roof: "concrete", cloth: "weave", wood_of_things: "grain" }[plainName] || plainName);
        const texture = (data, space) => { const t = new THREE.DataTexture(data, SIZE, SIZE); t.wrapS = THREE.RepeatWrapping; t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true; t.colorSpace = space; t.anisotropy = Math.min(noChip ? 1 : 4, renderer.capabilities.getMaxAnisotropy()); t.repeat.set(1 / (p.metres * size), 1 / (p.metres * size)); t.needsUpdate = true; return t; };
        m = new THREE.MeshStandardMaterial({ vertexColors: true, map: texture(p.data, THREE.SRGBColorSpace), roughness: p.gloss });
        if (p.slopes && !LEVELS[level].plain) m.normalMap = texture(p.slopes, THREE.NoColorSpace);
      }
      materials.set(surface, m);
      return m;
    }
    const canvasOf = options.canvas || (() => document.createElement("canvas"));
    /** A drawn sheet as a material. */
    function printed(data, wide, high) {
      const map = new THREE.DataTexture(new Uint8Array(data.buffer), wide, high);
      map.magFilter = THREE.LinearFilter; map.minFilter = THREE.LinearMipmapLinearFilter; map.generateMipmaps = true; map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy()); map.needsUpdate = true;
      return new THREE.MeshStandardMaterial({ vertexColors: true, map, roughness: 0.55 });
    }
    /**
     * Windows seen from outside: behind the glass one sees a room that is not there. For every point the way of the eye goes on until it meets a
     * wall, the floor or the ceiling of a box behind the window. Over it lies what the glass reflects.
     */
    const tall = { value: 3.6 }; // of a storey
    function roomsBehindGlass() {
      const m = new THREE.MeshStandardMaterial({ color: 0x0b1013, roughness: 0.05, metalness: 0, envMap: openAir, envMapIntensity: 1.5 });
      m.onBeforeCompile = (shader) => {
        shader.uniforms.storey = tall;
        shader.vertexShader = shader.vertexShader.replace("#include <common>", "#include <common>\nattribute vec3 color;\nvarying vec3 vAt; varying vec3 vOut; varying float vWhich;")
          .replace("#include <begin_vertex>", "#include <begin_vertex>\nvAt = position; vOut = normal; vWhich = floor(color.r * 300.0 + 0.5);");
        shader.fragmentShader = shader.fragmentShader.replace("#include <common>", `#include <common>
          varying vec3 vAt; varying vec3 vOut; varying float vWhich; uniform float storey;
          float chance(float n) { return fract(sin(n * 91.7) * 4375.5); }
          vec3 roomBehind(vec3 way) {
            vec3 vWall = floor(vOut + 0.5); // between the corners the numbers are not exact, and chance() is very exact
            float vPane = floor(vWhich + 0.5) * 0.37;
            bool alongX = abs(vWall.z) > 0.5;
            float a = alongX ? vAt.x : vAt.z;
            float da = alongX ? way.x : way.z;
            float into = max(0.02, -dot(way, vWall));
            float level = floor(vAt.y / storey);
            float h = vAt.y - level * storey;
            float cell = floor(a / 4.2);
            float which = chance(cell + level * 17.0 + vPane * 5.0 + dot(vWall, vec3(3.0, 5.0, 7.0)));
            float deep = 3.4 + which * 2.5;
            float tb = deep / into;
            float ts = ((da > 0.0 ? (cell + 1.0) * 4.2 : cell * 4.2) - a) / (abs(da) < 0.001 ? 0.001 : da);
            float th = ((way.y > 0.0 ? storey - 0.35 : 0.0) - h) / (abs(way.y) < 0.001 ? 0.001 : way.y);
            float t = min(tb, min(ts, th));
            float z = t * into / deep;
            vec3 wall = mix(vec3(0.42, 0.38, 0.31), vec3(0.34, 0.38, 0.40), chance(which * 9.0));
            float on = step(0.45, chance(which * 31.0)); // in some rooms the lamps are on
            vec3 c = wall * (t == tb ? 0.62 : 0.85);
            if (t == th) {
              float x = a + da * t;
              if (way.y > 0.0) { c = vec3(0.5, 0.49, 0.46); float l = step(abs(fract(z * 2.0) - 0.5), 0.08) * step(abs(fract(x / 2.1) - 0.5), 0.3); c = mix(c, vec3(2.6, 2.4, 2.0), l * on); }
              else c = vec3(0.26, 0.20, 0.14);
            } else {
              float y = h + way.y * t;
              float x = t == tb ? a + da * t : z * deep;
              if (y < 0.85 + 0.25 * chance(floor(x / 0.9) + which)) c = mix(vec3(0.20, 0.13, 0.08), vec3(0.10, 0.14, 0.20), chance(floor(x / 0.9) * 3.0 + which)); // something stands there
              if (t == tb && abs(y - 1.6) < 0.35 && abs(fract(x / 2.6) - 0.5) < 0.2) c = mix(vec3(0.16, 0.30, 0.25), vec3(0.5, 0.42, 0.3), step(0.5, chance(which * 5.0)));
            }
            c *= mix(0.85, 0.22, clamp(z, 0.0, 1.0)) * (on > 0.5 ? 1.5 : 0.8);
            float blind = 2.62 - chance(vPane * 13.0 + cell) * 1.3; // and in some the blind is half down
            if (h > blind && chance(vPane * 3.0 + cell * 2.0) > 0.42) c = vec3(0.50, 0.46, 0.38) * (0.8 + 0.2 * step(0.35, fract(h * 9.0)));
            return c;
          }`).replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
          { vec3 way = normalize(vAt - cameraPosition); float edge = pow(1.0 - clamp(-dot(way, vOut), 0.0, 1.0), 4.0); totalEmissiveRadiance += roomBehind(way) * 0.62 * (1.0 - 0.85 * edge); }`);
      };
      return m;
    }
    /** The same material with the soft shadows of one floor in it. */
    function shadedBy(material, { wide, deep, metres, x, y, data }) {
      const m = material.clone();
      const map = new THREE.DataTexture(data, wide, deep, THREE.RedFormat);
      map.magFilter = THREE.LinearFilter;
      map.minFilter = THREE.LinearFilter;
      map.repeat.set(1 / (wide * metres), 1 / (deep * metres));
      map.offset.set(-x / (wide * metres), -y / (deep * metres));
      map.needsUpdate = true;
      m.aoMap = map; // uses the same places as the picture of the surface: metres on the floor
      m.aoMapIntensity = 0.92;
      return m;
    }
    const OPEN_AIR = ["distant", "grass", "paving", "soil"];
    const NO_SHADOW = ["glass", "shade", "lamp", "ceiling", "ceiling_tiles", "grass", "paving", "distant", "soil"];
    const shapes = new Map(); // of the things, shared by all floors
    /** A body whose parts have materials of their own. */
    function dressed(solids, colors = null, skins = null) {
      const geometry = geometryOf(solids, true, colors);
      const parts = solids.sorted;
      geometry.setIndex(parts.flatMap(([, order]) => order));
      let start = 0;
      return { geometry, material: parts.map(([skin, order], n) => { geometry.addGroup(start, order.length, n); start += order.length; const own_ = skins?.[skin] && SKINS[skins[skin]]; return materialOf(own_ || (skin === "wood" ? "wood_of_things" : skin)); }) };
    }
    /** One kind of thing as a body to draw, with the materials that its parts have. With other colours and materials it is a body of its own. */
    function bodyOf(name, wanted, look = null) {
      const grade = buildingFurniture.THINGS[name] ? wanted : "fine"; // what hangs on the walls is there only once
      const [paint, skins] = [look?.colors || null, look?.skins || null];
      const key = `${name} ${grade}${paint || skins ? ` ${JSON.stringify([paint, skins])}` : ""}`;
      if (!shapes.has(key)) {
        const colours = paint && grade !== "fine" ? buildingLooks.simpler(name, grade, paint) : paint;
        const solids = grade === "fine" ? buildingFine.thing(name, colours) : buildingFurniture.thing(name, grade, colours);
        const dark_ = grade === true || PLANTS.test(name) ? null : buildingLight.darkened(solids);
        const single = !skins ? "things" : SKINS[Object.values(skins)[0]] || "things"; // the coarse body has one material
        shapes.set(key, { ...(grade === "fine" ? dressed(solids, dark_, skins) : { geometry: geometryOf(solids, true, dark_), material: materialOf(COLOURED.has(single) ? single : "things") }), key });
      }
      return shapes.get(key);
    }
    const tint = new THREE.Color();
    function putThings(group, things, grade) {
      const matrix = new THREE.Matrix4();
      const size = new THREE.Vector3();
      const by = new Map();
      for (const t of things) { const key = t.colors || t.skins ? `${t.name} ${JSON.stringify([t.colors, t.skins])}` : t.name; if (!by.has(key)) by.set(key, []); by.get(key).push(t); }
      for (const some of by.values()) {
        const { geometry, material, key } = bodyOf(some[0].name, grade, some[0]);
        const mesh = new THREE.InstancedMesh(geometry, material, some.length);
        some.forEach((t, n) => {
          size.setScalar(t.size || 1);
          if (t.stretch) { size.x *= t.stretch[0]; size.y *= t.stretch[1]; size.z *= t.stretch[2]; }
          matrix.makeRotationY(t.turn).scale(size).setPosition(t.x, t.base, t.y);
          mesh.setMatrixAt(n, matrix);
          if (t.light) mesh.setColorAt(n, tint.setRGB(...t.light));
        });
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        mesh.userData = { some, key };
        group.add(mesh);
      }
    }
    const styleOf = (d) => (d.slides ? "slider" : d.look?.as || (d.o.style === "stairs" ? "stairs" : "room"));
    /** The doors of a floor: the same leaves are drawn in one go, each with its own place. */
    function putDoors(group, moving) {
      const by = new Map();
      const doors = [];
      for (const d of moving) {
        const look = d.look || NONE;
        const style = styleOf(d);
        const key = `door ${style} ${d.long.toFixed(3)} ${(d.top - 0.07).toFixed(3)}${look.colors || look.skins ? ` ${JSON.stringify([look.colors, look.skins])}` : ""}`;
        if (!shapes.has(key)) shapes.set(key, dressed(buildingFurniture.painted(look.colors, () => (d.slides ? buildingLive.slider(d.long, d.top) : buildingLive.leaf(d.long, d.top - 0.07, style))), null, look.skins));
        const door = { ...d, share: -1, leaves: d.leaves.map(([hinge, k]) => ({ hinge, k, key, door: d })) };
        door.leaves.forEach((leaf) => { by.set(key, [...(by.get(key) || []), leaf]); });
        doors.push(door);
      }
      for (const [key, leaves] of by) {
        const { geometry, material } = shapes.get(key);
        const mesh = new THREE.InstancedMesh(geometry, material, leaves.length);
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        mesh.frustumCulled = false; // they move
        leaves.forEach((leaf, n) => { leaf.mesh = mesh; leaf.n = n; });
        mesh.userData = { key, some: leaves.map(({ door }) => ({ piece: door.o.piece })) };
        group.add(mesh);
      }
      doors.forEach((d) => setDoor(d, stays.get(d.id) || 0));
      return doors;
    }
    const spin = new THREE.Matrix4();
    function setDoor(d, share) {
      if (d.share === share) return;
      d.share = share;
      const into = d.slides ? 0 : -d.o.into * 0.022;
      for (const { hinge, k, mesh, n } of d.leaves) {
        const t = d.slides ? hinge - k * d.long * share * 0.97 : hinge;
        spin.makeRotationY(d.slides ? buildingLive.turnOf(d, k, 0) : buildingLive.turnOf(d, k, share)).setPosition(d.w.along ? t : d.at + into, d.base, d.w.along ? d.at + into : t);
        mesh.setMatrixAt(n, spin);
        mesh.instanceMatrix.needsUpdate = true;
      }
    }
    function groupOf({ pile, things, contact = null, grade = LEVELS[level].plain, texts = [], signs = [], moving = null, usable = null }) {
      const group = new THREE.Group();
      if (moving) group.userData.doors = putDoors(group, moving);
      group.userData.usable = usable;
      group.userData.lit = pile.lit;
      group.userData.pieces = pile.pieces;
      group.userData.by = new Map();
      const floors = [];
      for (const [surface, solids] of pile.by) {
        if (!solids.order.length) continue;
        let material = materialOf(surface);
        if (contact && isFloor(surface)) { material = shadedBy(material, contact); floors.push(material); }
        const mesh = new THREE.Mesh(geometryOf(solids), material);
        mesh.castShadow = !NO_SHADOW.includes(surface.replace("#floor", "")); // a chosen surface can also be a wall or a roof
        mesh.receiveShadow = !["glass", "shade", "lamp"].includes(surface);
        mesh.userData.surface = surface;
        if (surface === "glass" || surface === "shade") mesh.renderOrder = surface === "glass" ? 2 : 1;
        group.add(mesh);
        group.userData.by.set(surface, mesh);
      }
      if (texts.length) {
        const sheet = buildingPictures.signs(canvasOf(), texts);
        const solids = new Solids();
        signs.forEach((put) => put(solids, sheet));
        const material = printed(sheet.data, sheet.wide, sheet.high);
        floors.push(material);
        group.add(new THREE.Mesh(geometryOf(solids), material));
      }
      group.userData.floors = floors; // materials of this floor only
      if (inside && contact) group.userData.things = things; else putThings(group, things, grade);
      return group;
    }
    // Inside, the things that are close are the fine ones; the others are too small on the screen for that.
    let close = null; // {group, x, y, floor}
    function nearThings(anyway = false) {
      if (!anyway && close && inside && Math.hypot(close.x - inside.x, close.y - inside.y) < 1.5) return false;
      if (close) { world.remove(close.group); close.group.children.forEach((m) => m.dispose()); close = null; }
      const all = inside && kept.get(`inside ${inside.floor}`)?.userData.things;
      if (!all) return false;
      close = { group: new THREE.Group(), x: inside.x, y: inside.y };
      const room = plan.on(inside.floor).findIndex((p) => holds(p, inside.x, inside.y));
      const seen = all.filter((t) => t.room === room || Math.hypot(t.x - inside.x, t.y - inside.y) < 14); // through an open door one does not see further
      const isNear = (t) => Math.hypot(t.x - inside.x, t.y - inside.y) < LEVELS[level].fine;
      putThings(close.group, seen.filter(isNear), "fine");
      putThings(close.group, seen.filter((t) => !isNear(t)), false);
      world.add(close.group);
      if (marked) mark();
      return true;
    }
    /** How bright a wall is at this place of a room, for what hangs there. Without light of its own (levels three and four) it is as bright as everything. */
    function brightAt(f, partId, x, h, y, nx, ny) {
      const room = plan.on(f).find((p) => p.id === partId);
      if (!room || LEVELS[level].plain) return [1, 1, 1];
      return buildingLight.lightIn(room, plan.walls(f), plan.storey - SLAB, !dark.has(partId))(x, h, y, nx, 0, ny).map((v) => (v * BRIGHT) / (0.5 + 0.5 * SIDES));
    }
    const own = options.live ? buildingOwn.make({ THREE, canvasOf: () => canvasOf(), geometryOf: (...all) => geometryOf(...all), dressed: (solids) => dressed(solids), bodyOf: (name, look) => bodyOf(name, LEVELS[level].plain ? false : "fine", look), plan: () => plan, bright: brightAt, again: () => again() }, options.hooks) : null;
    if (own) world.add(own.root);
    /** Another set of things from the institution. A floor whose made-up things have to give way is built again. */
    function takeOwn(next, always) {
      const places = (f) => JSON.stringify(own.on(f).map(({ spot }) => [spot.part, spot.box, spot.look]));
      const was = plan.own ? Array.from({ length: plan.floors }, (_, n) => places(n + 1)) : [];
      plan.own = (f) => own.on(f);
      own.set(next, always);
      live?.own(own.standing(), ownThings());
      if (!always) for (let f = 1; f <= plan.floors; f += 1) if (was[f - 1] !== undefined && was[f - 1] !== places(f)) forget((key) => key === `inside ${f}`);
    }
    const ownThings = () => (f) => buildingLive.find({ parts: plan.on(f), walls: [], own: own.on(f) });
    /** The lamps of a room are switched: only the colours of what has its light change. */
    function relight(roomId) {
      const g = inside && kept.get(`inside ${inside.floor}`);
      if (!g?.userData.lit) return;
      const room = plan.on(inside.floor).find((p) => p.id === roomId);
      const at = buildingLight.lightIn(room, plan.walls(inside.floor), plan.storey - SLAB, !dark.has(roomId));
      const base = (inside.floor - 1) * plan.storey;
      const bright = (x, h, y, nx, nh, ny) => { const k = BRIGHT / (0.5 + 0.5 * SIDES + nh * (0.5 - 0.5 * SIDES)); return at(x, h, y, nx, nh, ny).map((v) => v * k); };
      for (const { room: r, surface, color, from, to } of g.userData.lit) {
        if (r?.id !== roomId) continue;
        const { position, normal, color: colors } = g.userData.by.get(surface).geometry.attributes;
        const c = buildingFurniture.rgb(surface === "lamp" && dark.has(roomId) ? 0x8f8d87 : color);
        for (let n = from; n < to; n += 3) {
          const l = surface === "lamp" ? [1, 1, 1] : bright(position.array[n], position.array[n + 1] - base, position.array[n + 2], normal.array[n], normal.array[n + 1], normal.array[n + 2]);
          for (let j = 0; j < 3; j += 1) colors.array[n + j] = c[j] * l[j];
        }
        colors.needsUpdate = true;
      }
      const index = plan.on(inside.floor).indexOf(room);
      for (const t of g.userData.things || []) if (t.room === index && t.light) t.light = bright(t.x, 0.7, t.y, 0, 1, 0).map((v) => 0.25 + 0.75 * v);
      nearThings(true);
      own?.show({ floor: inside.floor, inside: true, outside: false });
      shadowsOld = true;
      again();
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
        g.userData.floors?.forEach((m) => { (m.aoMap || m.map).dispose(); m.dispose(); });
        g.traverse((m) => { if (m.isInstancedMesh) m.dispose(); else if (m.isMesh) m.geometry.dispose(); });
        kept.delete(key);
      }
    }

    // ---- where one looks from ---------------------------------------------------------------------
    const look = { yaw: -0.6, pitch: 0.42, zoom: 1, apart: 1 };
    let live = null; // walking, doors, the lift: building_inside.js
    let turned = false; // by somebody: from then on the view is not chosen for them
    let inside = null; // {x, y, floor, yaw, pitch}, when somebody stands in the building
    const dark = new Set(); // rooms whose lamps are switched off
    const stays = new Map(); // how far a door was open when its floor was left
    let middle = null; // what the view turns around, if not the middle of the building
    const now = { yaw: look.yaw, pitch: look.pitch, far: 0, x: 0, y: 0, z: 0, fov: 32 }; // on the screen
    let want = { ...now };
    let shown = null; // the scene that is drawn
    let mode = "";
    let bounds = null;
    const calm = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

    function aim() {
      if (inside) {
        want = { yaw: inside.yaw, pitch: inside.pitch, far: 0, x: inside.x, y: (inside.floor - 1) * plan.storey + (inside.eyes || EYES) + (inside.high || 0), z: inside.y, fov: 68 };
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
    const inks = { way: flat(0xfde047, 1, false), wayBehind: flat(0xfde047, 0.62, true), arrow: flat(0x9a3412, 1, false), room: flat(0xfde047, 0.16, false), edge: flat(0xfde047, 0.95, true), wrong: flat(0xdc2626, 0.42, false), pick: Object.assign(flat(0xfacc15, 0.4, false), { polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }) };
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
      const labels = plan.labels();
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
        const text = labels.get(p.id);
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
    let sunFrom = null; // where somebody stood when the shadows were calculated
    let shadowsOld = true; // the shadows have to be calculated again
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
      renderer.shadowMap.needsUpdate = shadowsOld;
      shadowsOld = false;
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
      if (was.plain !== LEVELS[level].plain) { // the fine materials cost a slow device too much as well
        forget();
        nearThings(true);
        materials.forEach((m) => { m.map?.dispose(); m.normalMap?.dispose(); m.dispose(); });
        materials.clear();
        shapes.forEach((b) => b.geometry.dispose());
        shapes.clear();
        own?.set(shown.own || null, true);
        build();
      } else nearThings(true);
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
      const step = last ? Math.max(0, time - last) : 16; // two pictures can have the same time
      let goesOn = false; // in small steps, so that a slow device walks as fast as others and nobody jumps through a wall
      let left = Math.min(step, 500);
      if (live) do { goesOn = live.frame(Math.min(left, 100) / 1000); left -= 100; } while (left > 0);
      const shows = own ? own.frame(Math.min(step, 100) / 1000, inside && { floor: inside.floor, x: inside.x, y: inside.y, room: live?.roomNow()?.id }) : false;
      const k = calm ? 1 : 1 - Math.exp(-Math.min(step, 60) / 70);
      let moving = false;
      for (const key of Object.keys(now)) {
        const gap = want[key] - now[key];
        if (Math.abs(gap) < (key === "yaw" || key === "pitch" ? 0.0015 : 0.01) || k === 1) now[key] = want[key];
        else { now[key] += gap * k; moving = true; }
      }
      paint();
      if (last && step < 8000 && !paced) times.push(step); // longer than that: the page was in the background
      paced = Boolean(shows) && !moving && !goesOn; // then it is not the device that takes its time
      last = moving || goesOn || shows ? time : 0;
      const crawls = times.length >= 4 && times.slice(-4).every((t) => t > 300); // nobody waits for ten such pictures
      if (times.length >= 10 || crawls) {
        const usual = crawls ? 300 : [...times].sort((a, b) => a - b)[5];
        times = [];
        if (usual > SLOW && !options.fixed && !lower() && usual > TOO_SLOW) tell({ slow: true });
      }
      if (moving || goesOn) again();
      else if (shows && !waiting) pause = setTimeout(again, shows === "slow" ? 250 : 50); // a video needs no more than twenty pictures a second
    }
    let pause = 0;
    let paced = false;
    // ---- one part of the building -----------------------------------------------------------------------------------
    const UNSEEN = new Set(["block", "shade"]);
    const SAME = new Set(PANES);
    /** Everything that is drawn now and has pieces: [mesh, the pieces of its group]. */
    const drawn = () => [...[...kept.values()].filter((g2) => g2.visible).flatMap((g2) => g2.children.map((m) => [m, g2])), ...(close?.group.children || []).map((m) => [m, null])].filter(([m]) => m.visible && (m.userData.some || (m.userData.surface && !UNSEEN.has(m.userData.surface))));
    /** Which points of a surface belong to which piece, in their order. */
    function spansOf(m, g2) {
      if (!m.userData.spans) m.userData.spans = [...g2.userData.pieces.values()].flatMap((p) => p.spans.filter(([on]) => on === m.userData.surface).map(([, from, to]) => ({ from: from / 3, to: to / 3, p }))).sort((a, b) => a.from - b.from);
      return m.userData.spans;
    }
    const spread_ = new THREE.Matrix4();
    /** What a ray meets first of all that can be changed: {piece, at: metres, x, y, high}, or null. Outside, where nothing is, it is the sky. */
    function pick({ from, way }, most = 400) {
      let best = null;
      const [a, b] = [new THREE.Vector3(), new THREE.Vector3()];
      for (const [m, g2] of drawn()) {
        const { position } = m.geometry.attributes;
        const order = m.geometry.index.array;
        if (!m.isInstancedMesh) {
          const hit = buildingLooks.hitOf(position.array, order, [from.x, from.y, from.z], [way.x, way.y, way.z], m.material.side !== THREE.DoubleSide, best?.at ?? most);
          if (hit) best = { at: hit.at, piece: spansOf(m, g2).findLast((s) => s.from <= hit.vertex && hit.vertex < s.to)?.p || null };
          continue;
        }
        if (!m.geometry.boundingSphere) m.geometry.computeBoundingSphere();
        const { center, radius } = m.geometry.boundingSphere;
        m.userData.some.forEach((one, n) => {
          m.getMatrixAt(n, spread_);
          spread_.invert();
          a.copy(from).applyMatrix4(spread_);
          b.copy(from).add(way).applyMatrix4(spread_).sub(a); // not of length one, so that `at` is in metres of the world
          const [cx, cy, cz] = [center.x - a.x, center.y - a.y, center.z - a.z];
          const long = b.x * b.x + b.y * b.y + b.z * b.z;
          const t = (cx * b.x + cy * b.y + cz * b.z) / long;
          if ((cx - b.x * t) ** 2 + (cy - b.y * t) ** 2 + (cz - b.z * t) ** 2 > radius * radius) return;
          const hit = buildingLooks.hitOf(position.array, order, [a.x, a.y, a.z], [b.x, b.y, b.z], false, best?.at ?? most);
          if (hit && one.piece) best = { at: hit.at, piece: one.piece };
        });
      }
      if (best) return best.piece && { ...best, x: from.x + way.x * best.at, y: from.z + way.z * best.at, high: from.y + way.y * best.at };
      return way.y > 0 ? { at: most, piece: { id: "out.sky.0", what: "sky", part: "out", side: "" } } : null;
    }
    /** All parts that are there now, also those that were taken away: they can come back. */
    const pieces = () => { const all = new Map(); for (const g2 of kept.values()) if (g2.visible) for (const [id, p] of g2.userData.pieces) all.set(id, p); all.set("out.sky.0", { id: "out.sky.0", what: "sky", part: "out", side: "" }); return [...all.values()]; };
    /** The colours and materials of one part as it was made at first, the largest first: {colors: [{hex, skin}], skins}. */
    function paletteOf(p) {
      if (p.thing) return buildingLooks.paletteOf(p.thing);
      const found = { colors: [], skins: [] };
      if (["door", "liftdoor"].includes(p.what)) {
        const d = [...kept.values()].flatMap((g2) => g2.userData.doors || []).find((o) => o.o.piece?.id === p.id);
        const style = d ? styleOf(d) : p.what === "liftdoor" ? "slider" : "room";
        const { colors, skins } = buildingLooks.paletteOf(`leaf ${style}`, () => (style === "slider" ? buildingLive.slider(0.6, 2.1) : buildingLive.leaf(0.9, 2.1, style)));
        found.colors.push(...colors); found.skins.push(...skins);
      }
      for (const h of p.colors || []) if (!SAME.has(h) && !found.colors.some((c) => c.hex === buildingLooks.hexOf(h))) found.colors.push({ hex: buildingLooks.hexOf(h), skin: "" });
      for (const s of p.skins || []) if (["wood", "steel", "metal", "gloss", "cloth", "things", "concrete", "mirror"].includes(s) && !found.skins.includes(s)) found.skins.push(s);
      return found;
    }
    /** Where a part is: {x, y, high: of its middle above its floor}, or null if it is not drawn now. */
    function spotOf(id) {
      const f = inside ? inside.floor : shown?.floor || 1;
      for (const [m, g2] of drawn()) {
        if (m.isInstancedMesh) { const one = m.userData.some.find((o) => o.piece?.id === id && o.x !== undefined); if (one) return { x: one.x, y: one.y, high: one.base - (f - 1) * plan.storey + (one.base - (f - 1) * plan.storey > 1.5 ? 0 : 0.5) }; continue; }
        const span = spansOf(m, g2).find((s) => s.p.id === id);
        if (!span) continue;
        const p = m.geometry.attributes.position.array;
        const [low, high] = [[Infinity, Infinity, Infinity], [-Infinity, -Infinity, -Infinity]];
        for (let n = span.from * 3; n < span.to * 3; n += 1) { low[n % 3] = Math.min(low[n % 3], p[n]); high[n % 3] = Math.max(high[n % 3], p[n]); }
        return { x: (low[0] + high[0]) / 2, y: (low[2] + high[2]) / 2, high: (low[1] + high[1]) / 2 - (f - 1) * plan.storey };
      }
      return null;
    }
    // what is chosen shines through its place, all of it that a change would count for
    let marked = null; // says of a piece whether it is chosen
    let shine = null;
    const MOST_SHINING = 260000; // triangles, for a phone
    let shines = 0; // a timer: after a moment one wants to see its real colour
    function mark(is = marked) {
      if (shine) { world.remove(shine); shine.geometry.dispose(); shine = null; }
      if (is !== marked && !options.still) { clearTimeout(shines); if (is) shines = setTimeout(() => mark(null), 1700); }
      marked = is;
      if (!marked) return again();
      const points = [];
      const v = new THREE.Vector3();
      for (const [m, g2] of drawn()) {
        const p = m.geometry.attributes.position.array;
        const order = m.geometry.index.array;
        if (m.isInstancedMesh) {
          m.userData.some.forEach((one, n) => {
            if (!one.piece || !marked(one.piece) || points.length / 9 + order.length / 3 > MOST_SHINING) return;
            m.getMatrixAt(n, spread_);
            for (const o of order) { v.set(p[o * 3], p[o * 3 + 1], p[o * 3 + 2]).applyMatrix4(spread_); points.push(v.x, v.y, v.z); }
          });
          continue;
        }
        const spans = spansOf(m, g2).filter((s) => marked(s.p));
        if (!spans.length) continue;
        for (let n = 0; n < order.length && points.length / 9 < MOST_SHINING; n += 3) if (spans.some((s) => s.from <= order[n] && order[n] < s.to)) for (const o of [order[n], order[n + 1], order[n + 2]]) points.push(p[o * 3], p[o * 3 + 1], p[o * 3 + 2]);
      }
      if (points.length) {
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(points), 3));
        shine = new THREE.Mesh(geometry, inks.pick);
        shine.renderOrder = 8;
        shine.frustumCulled = false;
        world.add(shine);
      }
      return again();
    }
    const again = () => { clearTimeout(pause); if (!waiting && !options.still) waiting = requestAnimationFrame(frame); };
    function go(jump = false) {
      aim();
      if (now.far && !want.far) { now.far = 0; now.fov = want.fov; Object.assign(now, want); } // into the building: at once, not through its walls
      else if (jump || !now.far) Object.assign(now, want);
      if (options.still) { Object.assign(now, want); if (!options.quiet) paint(); } else again();
    }

    // ---- what is there -----------------------------------------------------------------------------------
    function light() {
      const { shadow } = LEVELS[level];
      const { x0, x1, y0, y1, z0, z1 } = bounds;
      const whole = Math.hypot(x1 - x0, y1 - y0, z1 - z0) / 2 + 2;
      const room = inside && plan.on(inside.floor).find((p) => holds(p, inside.x, inside.y));
      const r = room ? Math.min(whole, Math.max(12, Math.hypot(Math.max(inside.x - room.x, room.x + room.w - inside.x), Math.max(inside.y - room.y, room.y + room.d - inside.y)) + 4)) : whole; // inside only this room: sharper edges of the sun on the floor
      const [cx, cy, cz] = r < whole ? [inside.x, (y0 + y1) / 2, inside.y] : [(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2];
      sunFrom = inside ? [inside.x, inside.y] : null;
      sun.target.position.set(cx, cy, cz);
      const up = Math.max(r * 2, 30);
      const lower = (inside ? 0.55 : 0.78) * air.low; // a lower sun reaches further into the rooms
      sun.position.set(cx - 0.52 * up, cy + lower * up, cz + 0.62 * up);
      const was = sun.castShadow;
      sun.castShadow = shadow > 0;
      renderer.shadowMap.enabled = shadow > 0;
      if (was !== sun.castShadow) materials.forEach((m) => { m.needsUpdate = true; });
      if (shadow) {
        Object.assign(sun.shadow.camera, { left: -r, right: r, top: r, bottom: -r, near: 1, far: up * 2.2 });
        sun.shadow.camera.updateProjectionMatrix();
        if (sun.shadow.mapSize.x !== shadow) { sun.shadow.mapSize.set(shadow, shadow); sun.shadow.map?.dispose(); sun.shadow.map = null; }
        sun.shadow.bias = -0.0004;
        sun.shadow.normalBias = inside ? 0.005 : Math.max(0.02, (r * 2.8) / shadow);
      }
      const lamps = Boolean(inside) && !LEVELS[level].plain; // then the light of the room is already in the colours of its walls and things
      sun.intensity = (inside ? 3.4 : 3.1) * air.strong;
      sky.intensity = lamps ? 2.5 : inside ? 1.25 * Math.max(0.75, air.dim) : 0.95 * air.dim;
      sky.color.set(lamps ? 0xffffff : inside ? 0xfff6e8 : 0xdcebff);
      if (lamps) sky.groundColor.setRGB(SIDES, SIDES, SIDES); else sky.groundColor.set(inside ? 0xe2dacb : 0x9c8f7a);
      fill.intensity = (lamps ? 0.25 : inside ? 0.7 : 0.45) * air.dim;
      world.fog.near = whole * 5;
      world.fog.far = whole * 5 + 700;
      if (lamps && !indoors) indoors = roomAround();
      world.environment = lamps ? indoors : openAir;
      world.environmentIntensity = lamps ? 0.35 : inside ? 0.38 : 0.42; // the sky that is reflected is as dark as it is
      for (const name of OPEN_AIR) materials.get(name)?.color.setScalar(lamps ? air.dim ** 1.8 : name === "distant" ? air.dim : 1); // through a window one sees the evening too
      const lawn = kept.get("ground");
      if (lawn) for (const m of lawn.children) if (m.isInstancedMesh) m.visible = !(lamps && air.dim < 0.3);
      renderer.toneMappingExposure = inside ? 1.02 : 0.92;
      shadowsOld = true;
    }
    function build() {
      const start = performance.now();
      const { floors, storey } = plan;
      tall.value = storey;
      dome.material.uniforms.clouds.value = LEVELS[level].plain ? 0 : 1;
      const f = inside ? inside.floor : shown.floor;
      const { plain } = LEVELS[level];
      const visible = new Set(["ground"]);
      group("ground", () => ground(plan, plain));
      for (let n = 1; n <= (mode === "outside" ? floors : f - 1); n += 1) { visible.add(`outside ${n}`); group(`outside ${n}`, () => outsideOf(plan, n, plain)); }
      if (mode !== "outside") {
        const key = `${inside ? "inside" : "open"} ${f}`;
        visible.add(key);
        group(key, () => openFloor(plan, f, Boolean(inside), plain, { live: options.live, dark }));
        const open = [...kept.keys()].filter((k) => /^(open|inside)/.test(k));
        if (open.length > 4) forget((k) => k === open.find((o) => o !== key)); // the memory of a phone is small
      }
      for (const [key, g2] of kept) g2.visible = visible.has(key);
      own?.show({ floor: f, inside: mode === "inside", outside: mode === "outside" });
      nearThings(true);
      if (marked && !close) mark();
      const { w, d } = plan.size;
      const high = mode === "outside" ? floors * storey + 1 : (f - 1) * storey + CUT;
      bounds = { x0: -0.5, x1: w + 0.5, y0: mode === "outside" ? 0 : (f - 1) * storey, y1: high, z0: -0.5, z1: d + 0.5 };
      stats.built = performance.now() - start;
    }
    /** Single parts look different now: only the floors that they are on are built again. */
    function wearAgain({ floors, ground: around, sky: above }, looks) {
      plan.wear(looks);
      if (above) takeSky(plan.looks.of("sky", AROUND, "out.sky.0"));
      forget((key) => { const [kind, f] = key.split(" "); return kind === "ground" ? around : (above && kind === "inside") || !floors || floors.has(Number(f)); });
      live?.relook(floors);
      const used = new Set(); // bodies in colours that nobody has any more
      for (const g of kept.values()) g.traverse((m) => m.userData.key && used.add(m.userData.key));
      for (const [key, body] of shapes) if (key.includes("[") && !used.has(key) && !own?.uses(key)) { body.geometry.dispose(); shapes.delete(key); }
    }
    /** Called when the scene has changed. */
    function draw() {
      if (disposed || !size()) return;
      const next = scene();
      const finish = JSON.stringify([next.own?.rooms || {}, next.own?.outside || {}]);
      const looksOld = plan ? buildingLooks.apart(shown?.own?.looks, next.own?.looks, next.parts) : null;
      const newPlan = !plan || plan.rooms !== finish || plan.parts !== next.parts || plan.storey !== next.storey || plan.title !== (next.title || "") || plan.tags !== (next.tags || []).slice(0, 3).join(" · ") || plan.floors !== next.floors;
      if (newPlan) { forget(); live?.forget(); plan = planOf(next); if (inside && !plan.on(inside.floor).some((p) => holds(p, inside.x, inside.y))) inside = null; }
      else if (looksOld) wearAgain(looksOld, next.own?.looks);
      if (newPlan) takeSky(plan.looks.of("sky", AROUND, "out.sky.0"));
      if (own && (newPlan || next.own !== shown?.own)) { takeOwn(next.own || null, newPlan); }
      const nextMode = inside ? "inside" : next.outside ? "outside" : "open";
      const changed = newPlan || looksOld || nextMode !== mode || (mode !== "outside" && next.floor !== shown?.floor) || (inside && (inside.floor !== next.floor || !kept.get(`inside ${inside.floor}`)?.visible));
      const first = !shown;
      if (nextMode !== mode || newPlan) middle = null;
      const chosenFloor = next.floor !== (shown || next).floor; // by the page, not by walking there
      shown = next;
      mode = nextMode;
      if (inside && inside.floor !== next.floor && (chosenFloor || !live)) { inside = null; mode = next.outside ? "outside" : "open"; }
      if (changed) { build(); light(); } else if (nearThings()) light(); // into another room of the same floor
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
    /** After somebody has moved: what is near is finer, and the light goes with them. */
    function moved() {
      if (nearThings() || (sunFrom && Math.hypot(inside.x - sunFrom[0], inside.y - sunFrom[1]) > 5)) light();
    }
    function walkTo(x, y) {
      if (!buildingShapes.mayWalk(plan.walls(inside.floor), plan.on(inside.floor), [inside.x, inside.y], [x, y])) return false;
      [inside.x, inside.y] = [x, y];
      if (nearThings() || (sunFrom && Math.hypot(x - sunFrom[0], y - sunFrom[1]) > 5)) light(); // the shadows go with them
      where();
      drawMarks(shown);
      return true;
    }
    const STEPS = { left: [-0.2, 0], right: [0.2, 0], up: [0, 0.12], down: [0, -0.12] };
    function move(name) {
      if (inside && live && !STEPS[name]) return void live.stride(name === "closer" ? 1 : -1);
      if (inside) {
        if (STEPS[name]) turnBy(-STEPS[name][0] * 1.5, STEPS[name][1]);
        else { const k = name === "closer" ? 1 : -1; for (const far of [1, 0.5, 0.25]) if (walkTo(inside.x + Math.sin(inside.yaw) * far * k, inside.y + Math.cos(inside.yaw) * far * k)) break; }
      } else if (STEPS[name]) turnBy(...STEPS[name]);
      else nearer(name === "closer" ? 1.25 : 0.8);
      go();
    }
    /** Into the building: into this room, through its door. Without a part back out again. */
    function stand(part) {
      live?.halt();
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
        if (inside && live) return void live.pressed(ray);
        if (inside) { // walk to where somebody pressed on the floor
          const t = ((inside.floor - 1) * plan.storey - ray.from.y) / ray.way.y;
          if (t > 0 && t < 40) { walkTo(ray.from.x + ray.way.x * t, ray.from.z + ray.way.z * t); go(); }
          return;
        }
        if (tell({ press: ray }) !== true) press(partAt(ray));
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
      keyup(e) { live?.key(e, false); },
      blur() { live?.key(null, false); },
      keydown(e) {
        if (inside && live?.key(e, true)) return void e.preventDefault();
        const name = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: inside ? "closer" : "up", ArrowDown: inside ? "further" : "down", "+": "closer", "=": "closer", "-": "further" }[e.key];
        if (name) { e.preventDefault(); move(name); }
      },
      webglcontextlost(e) { e.preventDefault(); lostTimer = setTimeout(() => tell({ lost: true }), 4000); },
      webglcontextrestored() { clearTimeout(lostTimer); shadowsOld = true; if (plan) paint(); },
    };
    let lostTimer = 0;
    let disposed = false;
    for (const [name, does] of Object.entries(on)) canvas.addEventListener(name, does, name === "wheel" ? { passive: false } : undefined);
    /** Towards the chosen room, for the buttons and after a press. */
    function toPart(p) { if (p && !inside && look.zoom > 1.2) { middle = [p.x + p.w / 2, (p.floor - 1) * plan.storey + 1, p.y + p.d / 2]; go(); } }

    if (options.live) live = buildingInside({ THREE, plan: () => plan, inside: () => inside, set: (v) => { inside = v; }, kept, group, again, go, draw, moved, where, setDoor, stays, dark, tell, calm, now: () => now, camera, storey: () => plan.storey, EYES,
      relight, shadows: () => { shadowsOld = true; }, still: options.still, holds, prepare: (f) => { if (!kept.has(`inside ${f}`)) { group(`inside ${f}`, () => openFloor(plan, f, true, LEVELS[level].plain, { live: true, dark })).visible = false; } } });
    return { pick, pieces, paletteOf, spotOf, mark, draw, look, move, stand, live, own, rayAt, partAt, plan: () => plan, go: () => go(), here: () => inside, toPart, stats, measure, paint, isInside: () => Boolean(inside),
      dispose() { disposed = true; cancelAnimationFrame(waiting); clearTimeout(pause); clearTimeout(shines); own?.dispose(); clearTimeout(lostTimer); for (const [name, does] of Object.entries(on)) canvas.removeEventListener(name, does); forget(); materials.forEach((m) => { m.map?.dispose(); m.normalMap?.dispose(); m.dispose(); }); shapes.forEach((s) => s.geometry.dispose()); openAir.dispose(); indoors?.dispose(); renderer.dispose(); } };
  }

  /** Can this browser do it at all? */
  function possible() {
    try {
      const gl = document.createElement("canvas").getContext("webgl2");
      gl?.getExtension("WEBGL_lose_context")?.loseContext();
      return Boolean(gl);
    } catch { return false; }
  }

  return { solid, possible, LEVELS, SKINS, SKIES, SURFACES, planOf, paintOf, openFloor, outsideOf, ground };
})();
