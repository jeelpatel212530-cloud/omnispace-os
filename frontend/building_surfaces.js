/*
 * What the surfaces of the detailed 3D view look like close up: wood, stone, bricks, cloth, grass. Everything is calculated on the device that
 * shows it, so there is nothing to load. A surface is there at once in a small picture; a good device then makes itself a finer one, a little
 * at a time while nobody moves. Used by building_3d.js.
 */
const buildingSurfaces = (() => {
  const SIZE = 256; // the measure in which all surfaces are described, and the points of the small picture
  function random(seed) { let s = seed; return () => { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; }; }
  /** Soft noise that repeats at the edges, 0 to 1. With other numbers of `cells` across and down it becomes streaks. */
  function noise(seed, cells, down = cells) {
    const next = random(seed);
    const grid = Float32Array.from({ length: cells * down }, next);
    const ease = (t) => t * t * (3 - 2 * t);
    return (x, y) => {
      const [gx, gy] = [(x / SIZE) * cells, (y / SIZE) * down];
      const [ix, iy] = [Math.floor(gx), Math.floor(gy)];
      const [fx, fy] = [ease(gx - ix), ease(gy - iy)];
      const a = ((ix % cells) + cells) % cells;
      const b = (a + 1) % cells;
      const [p, q] = [(((iy % down) + down) % down) * cells, ((((iy + 1) % down) + down) % down) * cells];
      return (grid[p + a] * (1 - fx) + grid[p + b] * fx) * (1 - fy) + (grid[q + a] * (1 - fx) + grid[q + b] * fx) * fy;
    };
  }
  const mix = (a, b, t) => a.map((v, n) => v + (b[n] - v) * t);
  const hex = (h) => [(h >> 16) & 255, (h >> 8) & 255, h & 255];
  /** A number between 0 and 1 for every point. Between the points it is a grain of its own form and not a square, so that a larger picture has finer grains. */
  const speck = (seed) => {
    const next = random(seed);
    const all = Float32Array.from({ length: SIZE * SIZE }, next);
    const [jx, jy] = [Float32Array.from({ length: SIZE * SIZE }, next), Float32Array.from({ length: SIZE * SIZE }, next)];
    return (x, y) => {
      const [ix, iy] = [Math.floor(x), Math.floor(y)];
      if (ix === x && iy === y) return all[(iy & 255) * SIZE + (ix & 255)];
      let [best, value] = [9, 0];
      for (let b = iy - 1; b <= iy + 1; b += 1) for (let a = ix - 1; a <= ix + 1; a += 1) {
        const n = (b & 255) * SIZE + (a & 255);
        const [dx, dy] = [a + jx[n] - x, b + jy[n] - y];
        const d = dx * dx + dy * dy;
        if (d < best) { best = d; value = all[n]; }
      }
      return value;
    };
  };
  /** Pieces of stone that lie close together, `across` in one picture: [which one, how far from its edge]. */
  const chips = (seed, across) => {
    const next = random(seed);
    const all = Float32Array.from({ length: across * across * 3 }, next);
    const wide = SIZE / across;
    const found = [0, 0];
    return (x, y) => {
      const [gx, gy] = [x / wide, y / wide];
      const [ix, iy] = [Math.floor(gx), Math.floor(gy)];
      let [one, two, value] = [9, 9, 0];
      for (let b = iy - 1; b <= iy + 1; b += 1) for (let a = ix - 1; a <= ix + 1; a += 1) {
        const n = (((b + across) % across) * across + ((a + across) % across)) * 3;
        const d = Math.hypot(a + all[n] - gx, b + all[n + 1] - gy);
        if (d < one) { two = one; one = d; value = all[n + 2]; } else if (d < two) two = d;
      }
      found[0] = value; found[1] = two - one;
      return found;
    };
  };
  let line = 1; // how wide a joint is: in a finer picture as thin as it really is
  const planks = (light, dark, wide, seed, gloss) => { // boards along x
    const [tone, grain, fine, thin] = [random(seed), noise(seed + 1, 8, 224), noise(seed + 2, 8), noise(seed + 3, 12, 512)];
    const tones = Array.from({ length: 64 }, tone);
    return { metres: 2.4, gloss, paint: (x, y) => {
      const row = Math.floor(y / wide);
      const shift = (x + Math.floor(tones[row % 64] * SIZE)) % SIZE;
      const joint = y % wide < line || shift % (SIZE / 2) < line;
      const c = mix(hex(light), hex(dark), tones[(row * 7 + (shift > SIZE / 2 ? 13 : 0)) % 64] * 0.55 + grain(x, y) * 0.3 + fine(x, y) * 0.15 + (thin(x, y) - 0.5) * (1 - line) * 0.5);
      return joint ? mix(c, [40, 28, 18], 0.45) : c;
    }, high: (x, y) => (y % wide < line ? 0 : 1) };
  };
  const tiles = (one, two, size, joint, metres, gloss, seed = 3) => { const soft = noise(seed, 8); const dots = speck(seed + 5); return { metres, gloss, paint: (x, y) => {
    if (x % size < line || y % size < line) return hex(joint);
    const c = hex((Math.floor(x / size) + Math.floor(y / size)) % 2 ? one : two);
    return mix(c, [120, 112, 100], soft(x, y) * 0.08 + dots(x, y) * 0.05);
  }, high: (x, y) => (x % size < line || y % size < line ? 0 : 1) }; };
  const cloth = (base, other, seed) => { const [dots, soft] = [speck(seed), noise(seed, 10)]; return { metres: 1.2, gloss: 0.98, paint: (x, y) => mix(hex(base), hex(other), dots(x, y) * 0.5 + soft(x, y) * 0.35) }; };
  const SURFACES = {
    terrazzo: () => { const [dots, soft, big, small] = [speck(11), noise(12, 20), chips(13, 22), chips(14, 58)]; const stones = [[124, 108, 92], [172, 154, 130], [98, 101, 104], [232, 226, 214], [150, 120, 98], [196, 182, 160]]; return { metres: 1.2, gloss: 0.34, paint: (x, y) => {
      if (x % 128 < line || y % 128 < line) return [176, 168, 154];
      const ground = mix([217, 211, 199], [203, 196, 183], soft(x, y) * 0.5 + dots(x, y) * 0.4);
      const [v, edge] = big(x, y);
      if (v < 0.42 && edge > 0.16 + v * 0.5) return mix(ground, stones[Math.floor(v * 1000) % 6], 0.55);
      const [w, rim] = small(x, y);
      return w < 0.4 && rim > 0.2 + w * 0.5 ? mix(ground, stones[Math.floor(w * 1000) % 6], 0.42) : ground;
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
    grain: () => { const [wave, fine, streak, dots] = [noise(131, 2, 5), noise(132, 6, 90), noise(134, 9, 420), noise(133, 40, 256)]; return { metres: 1, gloss: 0.42, paint: (x, y) => { const v = 233 + 8 * Math.sin((y + wave(x, y) * 34) * ((17 * 2 * Math.PI) / SIZE)) + (fine(x, y) - 0.5) * 30 + (streak(x, y) - 0.5) * 26 + dots(x, y) * 6 - 4; const k = Math.min(255, v); return [k, k * 0.985, k * 0.96]; } }; },
    weave: () => { const dots = speck(141); return { metres: 0.12, gloss: 0.96, paint: (x, y) => { const k = 214 + (((x >> 3) + (y >> 3)) % 2 ? 22 : 0) + dots(x >> 1, y >> 1) * 19; return [k, k, k]; }, high: (x, y) => (((x >> 3) + (y >> 3)) % 2 ? 0.7 : 0.2) + (x % 8 < 1 || y % 8 < 1 ? -0.2 : 0) }; },
    concrete: () => { const [soft, more, dots] = [noise(71, 6), noise(72, 24), speck(73)]; return { metres: 3, gloss: 0.9, paint: (x, y) => mix([190, 187, 180], [150, 148, 143], soft(x, y) * 0.5 + more(x, y) * 0.25 + dots(x, y) * 0.15) }; },
    render: () => { const [soft, dots] = [noise(81, 5), speck(82)]; return { metres: 3, gloss: 0.95, paint: (x, y) => mix([255, 255, 255], [224, 222, 216], soft(x, y) * 0.45 + dots(x, y) * 0.3), high: (x, y) => dots(x, y) * 0.5 }; },
    brick: () => { const tone = Array.from({ length: 512 }, random(91)); const dots = speck(92); return { metres: 1, gloss: 0.92, paint: (x, y) => {
      const row = Math.floor(y / 21.34);
      const sx = (x + (row % 2) * 32) % SIZE;
      if (y % 21.34 < 2.4 || sx % 64 < 2.4) return mix([196, 188, 176], [170, 162, 150], dots(x, y));
      return mix(mix([172, 88, 62], [140, 64, 46], tone[row * 17 + Math.floor(sx / 64)]), [200, 120, 90], dots(x, y) * 0.25);
    }, high: (x, y) => { const row = Math.floor(y / 21.34); return y % 21.34 < 2.4 || ((x + (row % 2) * 32) % SIZE) % 64 < 2.4 ? 0 : 1; } }; },
    panels: () => { const [tone, grain, fine] = [Array.from({ length: 16 }, random(181)), noise(182, 224, 8), noise(183, 6)]; return { metres: 1.6, gloss: 0.45, paint: (x, y) => { // boards that stand upright
      const c = mix(hex(0xc89a68), hex(0x9a6c42), tone[Math.floor(x / 32) % 16] * 0.6 + grain(x, y) * 0.28 + fine(y, x) * 0.12);
      return x % 32 < 1.5 ? mix(c, [40, 26, 16], 0.6) : c;
    }, high: (x) => (x % 32 < 2 ? 0 : 1) }; },
    stripes: () => { const dots = speck(191); return { metres: 0.8, gloss: 0.92, paint: (x, y) => mix(x % 64 < 32 ? [250, 247, 240] : [214, 206, 190], [255, 255, 255], dots(x, y) * 0.12) }; },
    marble: () => { const [a, b, c, d] = [noise(201, 3), noise(202, 8), noise(203, 24), noise(204, 2)]; return { metres: 2.4, gloss: 0.12, paint: (x, y) => { if (x % 128 < line || y % 128 < line) return [202, 200, 196]; const n = a(x, y) * 0.62 + b(y, x) * 0.28 + c(x, y) * 0.1; const vein = (1 - Math.abs(2 * n - 1)) ** 34 * (0.25 + 0.75 * d(x, y)); const fine = (1 - Math.abs(2 * (b(x, y) * 0.8 + c(y, x) * 0.2) - 1)) ** 40; return mix(mix([244, 242, 238], [216, 214, 212], a(y, x) * 0.6), [138, 138, 144], Math.min(0.75, vein * 0.8 + fine * 0.16)); } }; },
    stone: () => { const tone = Array.from({ length: 256 }, random(211)); const [soft, dots] = [noise(212, 40), speck(213)]; return { metres: 2, gloss: 0.94, paint: (x, y) => { const row = Math.floor(y / 32); const sx = (x + [0, 38, 14, 52, 25, 46, 8, 33][row]) % SIZE; if (y % 32 < 2 || sx % 85 < 2) return [142, 134, 122]; return mix(mix([206, 190, 162], [168, 152, 128], tone[row * 8 + Math.floor(sx / 85)]), [128, 116, 98], soft(x, y) * 0.3 + dots(x, y) * 0.12); }, high: (x, y) => { const row = Math.floor(y / 32); const sx = (x + [0, 38, 14, 52, 25, 46, 8, 33][row]) % SIZE; return y % 32 < 2 || sx % 85 < 2 ? 0 : 1; } }; },
    sand: () => { const [soft, wave, a, b] = [noise(221, 5), noise(222, 12), speck(223), speck(224)]; return { metres: 1.6, gloss: 1, paint: (x, y) => { const g = a(x, y); const c = mix([226, 202, 156], [198, 168, 118], soft(x, y) * 0.5 + Math.sin((y + wave(x, y) * 34) * 0.196) * 0.12 + 0.12); return g > 0.93 ? mix(c, [120, 92, 60], 0.45) : g < 0.06 ? mix(c, [255, 246, 224], 0.6) : mix(c, [180, 148, 104], b(x, y) * 0.22); }, high: (x, y) => a(x, y) * 0.35 + Math.sin((y + wave(x, y) * 34) * 0.196) * 0.4 }; }, // every grain has its own colour
    gravel: () => { const [stones, dots] = [chips(231, 38), speck(232)]; return { metres: 1.1, gloss: 0.95,
      paint: (x, y) => { const [v, edge] = stones(x, y); return edge < 0.07 ? [92, 86, 78] : mix(mix([150, 142, 130], [212, 204, 190], v), [120, 112, 102], 0.35 * dots(x, y) + Math.max(0, 0.4 - edge)); },
      high: (x, y) => { const [v, edge] = stones(x, y); return edge < 0.07 ? 0 : (0.7 + v) * Math.sqrt(Math.min(1, edge * 1.7)); } }; },
    soil: () => { const [soft, dots] = [noise(171, 30), speck(172)]; return { metres: 1.4, gloss: 1, paint: (x, y) => mix([98, 72, 50], [58, 42, 30], soft(x, y) * 0.6 + dots(x, y) * 0.5) }; },
    grass: () => { const [soft, more, dots] = [noise(101, 5), noise(102, 40), speck(103)]; return { metres: 9, gloss: 1, paint: (x, y) => mix(mix([107, 129, 74], [103, 126, 72], soft(x, y)), [146, 156, 102], more(x, y) * 0.12 + dots(y, x) * 0.2 + (line < 1 ? (dots(x * 7, y * 2.5) - 0.5) * 0.7 : 0)) }; },
    paving: () => { const tone = Array.from({ length: 512 }, random(111)); const dots = speck(112); return { metres: 1.6, gloss: 0.92, paint: (x, y) => { const row = Math.floor(y / 32); const sx = (x + (row % 2) * 32) % SIZE; return y % 32 < 1.5 || sx % 64 < 1.5 ? [128, 122, 114] : mix(mix([186, 178, 166], [164, 155, 143], tone[row * 9 + Math.floor(sx / 64)]), [140, 132, 122], dots(x, y) * 0.25); } }; },
  };
  const pictures = new Map(); // made once for the page, shared by all views
  const made = (name) => { if (!SURFACES[name].is) SURFACES[name].is = SURFACES[name](); return SURFACES[name].is; };
  /** Draws one picture, `k` times as large as the small one. Goes on after each row. */
  function* rows(name, k) {
    const { metres, gloss, paint, high } = made(name);
    const size = SIZE * k;
    const at = k === 1 ? (n) => n : (n) => (n + 0.5) / k;
    const data = new Uint8Array(size * size * 4);
    const heights = high ? new Float32Array(size * size) : null;
    for (let y = 0; y < size; y += 1) {
      line = k === 1 ? 1 : 0.45;
      const v = at(y);
      for (let x = 0; x < size; x += 1) {
        const [u, n] = [at(x), y * size + x];
        const c = paint(u, v);
        data[n * 4] = c[0]; data[n * 4 + 1] = c[1]; data[n * 4 + 2] = c[2]; data[n * 4 + 3] = 255;
        if (high) heights[n] = high(u, v);
      }
      yield null;
    }
    let slopes = null;
    if (high) {
      slopes = new Uint8Array(size * size * 4);
      for (let y = 0; y < size; y += 1) {
        const [above, below] = [((y + size - k) % size) * size, ((y + k) % size) * size];
        for (let x = 0; x < size; x += 1) {
          const [dx, dy] = [heights[y * size + ((x + size - k) % size)] - heights[y * size + ((x + k) % size)], heights[above + x] - heights[below + x]];
          const long = Math.hypot(dx * 0.6, dy * 0.6, 1);
          const n = (y * size + x) * 4;
          slopes[n] = ((dx * 0.6) / long) * 127 + 128; slopes[n + 1] = ((dy * 0.6) / long) * 127 + 128; slopes[n + 2] = 127 / long + 128; slopes[n + 3] = 255;
        }
        if (y % 8 === 7) yield null;
      }
    }
    return { metres, gloss, size, data, slopes };
  }
  /** The picture of a surface: {metres: so wide is it, gloss, size: points, data, slopes}. */
  function picture(name, k = 1) {
    const key = `${name} ${k}`;
    if (!pictures.has(key)) { const all = rows(name, k); let step = all.next(); while (!step.done) step = all.next(); pictures.set(key, step.value); }
    return pictures.get(key);
  }
  /** How much finer a surface has to be so that nobody sees its points: 1, 2 or 4, and never more than `most`. */
  const need = (name, most) => { let k = 1; while (k < most && made(name).metres / (SIZE * k) > 0.0016) k *= 2; return k; };

  const jobs = []; // {name, k, all, done, waits}
  let timer = 0;
  function work() {
    timer = 0;
    const job = jobs[0];
    if (!job) return;
    if (job.waits()) { timer = setTimeout(work, 250); return; }
    const key = `${job.name} ${job.k}`;
    if (!pictures.has(key)) {
      job.all ||= rows(job.name, job.k);
      const until = performance.now() + 7;
      let step = job.all.next();
      while (!step.done && performance.now() < until) step = job.all.next();
      if (!step.done) { timer = setTimeout(work, 4); return; }
      pictures.set(key, step.value);
    }
    jobs.shift();
    job.done(pictures.get(key));
    if (jobs.length) timer = setTimeout(work, 16);
  }
  /** Makes the finer picture in the background, and gives it to `done`. `waits()`: whether something else is more important now. Returns what calls it off. */
  function finer(name, most, done, waits = () => false) {
    const k = need(name, most);
    if (k === 1) return () => {};
    const job = { name, k, done, waits };
    jobs.push(job);
    timer ||= setTimeout(work, 300);
    return () => { const n = jobs.indexOf(job); if (n >= 0) jobs.splice(n, 1); };
  }
  /** Whether finer pictures are still being made. */
  const working = () => jobs.length > 0;
  return { SURFACES, SIZE, random, noise, picture, need, finer, working };
})();
