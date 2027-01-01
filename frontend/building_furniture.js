/*
 * What stands in the rooms of the detailed 3D view, made of simple solids by this file alone: no model of anybody else is used.
 * furnish() puts things into a room by its kind, as many places as the plan has seats. NOTHING of it is in the plan: it is made up, and
 * the page says so. Nothing here draws, so it is tested without a browser.
 */
const buildingFurniture = (() => {
  // ---- solids: corners, normals, colours --------------------------------------------------
  const linear = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const known = new Map();
  let swaps = null; // colours that an institution has chosen for the thing that is being made: Map of numbers
  let noted = null; // which colours it has, for whoever wants to choose
  /** 0xrrggbb as the three numbers a graphics card calculates with. */
  function rgb(was) {
    noted?.add(was);
    const hex = swaps?.get(was) ?? was;
    if (!known.has(hex)) known.set(hex, [16, 8, 0].map((n) => linear(((hex >> n) & 255) / 255)));
    return known.get(hex);
  }
  /** Makes something with other colours: {"c49a6c": "#2563eb"}. `note`: a Set that gets the colours it would have by itself. */
  function painted(colors, make, note = null) {
    const before = [swaps, noted];
    swaps = colors ? new Map(Object.entries(colors).map(([from, to]) => [parseInt(from, 16), parseInt(to.slice(1), 16)])) : null;
    noted = note;
    try { return make(); } finally { [swaps, noted] = before; }
  }
  class Solids {
    constructor() { this.points = []; this.normals = []; this.colors = []; this.uv = []; this.order = []; this.skins = []; }

    /** From here on everything is of this material: wood, cloth, steel, gloss, screen, leaves, or "things" for the rest. */
    as(skin) { this.skins.push([this.order.length, skin]); return this; }
    /** The faces sorted by material: [[skin, order]]. */
    get sorted() {
      const by = new Map();
      [[0, "things"], ...this.skins].forEach(([start, skin], n, all) => { const end = n + 1 < all.length ? all[n + 1][0] : this.order.length; if (end > start) by.set(skin, [...(by.get(skin) || []), [start, end]]); });
      return [...by].map(([skin, runs]) => [skin, runs.flatMap(([a, b]) => this.order.slice(a, b))]);
    }

    /** Four corners against the clock, seen from outside. `shades`: how bright each corner is. uv in metres. */
    face(corners, normal, color, uv, shades = [1, 1, 1, 1]) {
      const n = this.points.length / 3;
      const c = rgb(color);
      corners.forEach((corner, k) => { this.points.push(...corner); this.normals.push(...normal); this.colors.push(c[0] * shades[k], c[1] * shades[k], c[2] * shades[k]); this.uv.push(...uv[k]); });
      this.order.push(n, n + 1, n + 2, n, n + 2, n + 3);
    }

    /** `faces`: which of the six are there, "xXyYzZ" (small: towards the smaller number). `foot`, `top`: how bright the lower and the upper edge are. */
    box(x0, y0, z0, x1, y1, z1, color, { faces = "xXyYzZ", foot = 1, top = 1 } = {}) {
      const s = [foot, foot, top, top];
      if (faces.includes("x")) this.face([[x0, y0, z0], [x0, y0, z1], [x0, y1, z1], [x0, y1, z0]], [-1, 0, 0], color, [[z0, y0], [z1, y0], [z1, y1], [z0, y1]], s);
      if (faces.includes("X")) this.face([[x1, y0, z1], [x1, y0, z0], [x1, y1, z0], [x1, y1, z1]], [1, 0, 0], color, [[z1, y0], [z0, y0], [z0, y1], [z1, y1]], s);
      if (faces.includes("z")) this.face([[x1, y0, z0], [x0, y0, z0], [x0, y1, z0], [x1, y1, z0]], [0, 0, -1], color, [[x1, y0], [x0, y0], [x0, y1], [x1, y1]], s);
      if (faces.includes("Z")) this.face([[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], [0, 0, 1], color, [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], s);
      if (faces.includes("Y")) this.face([[x0, y1, z1], [x1, y1, z1], [x1, y1, z0], [x0, y1, z0]], [0, 1, 0], color, [[x0, z1], [x1, z1], [x1, z0], [x0, z0]]);
      if (faces.includes("y")) this.face([[x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1]], [0, -1, 0], color, [[x0, z0], [x1, z0], [x1, z1], [x0, z1]]);
      return this;
    }

    /**
     * A flat piece in many small ones, so that light can change along it: from `corner` along `u` and `v` (two ways with their length), in nu by nv pieces.
     * lit(point) gives red, green and blue as shares of the colour.
     */
    sheet(corner, u, v, nu, nv, normal, color, uvOf, lit) {
      const c = rgb(color);
      const first = this.points.length / 3;
      for (let b = 0; b <= nv; b += 1) for (let a = 0; a <= nu; a += 1) {
        const p = corner.map((k, n) => k + (u[n] * a) / nu + (v[n] * b) / nv);
        const l = lit(p);
        this.points.push(...p); this.normals.push(...normal); this.colors.push(c[0] * l[0], c[1] * l[1], c[2] * l[2]); this.uv.push(...uvOf(p));
      }
      const turn = (u[1] * v[2] - u[2] * v[1]) * normal[0] + (u[2] * v[0] - u[0] * v[2]) * normal[1] + (u[0] * v[1] - u[1] * v[0]) * normal[2] > 0;
      for (let b = 0; b < nv; b += 1) for (let a = 0; a < nu; a += 1) { const k = first + b * (nu + 1) + a; const m = k + nu + 1; this.order.push(...(turn ? [k, k + 1, m + 1, k, m + 1, m] : [k, m + 1, k + 1, k, m, m + 1])); }
      return this;
    }

    /** A bent tube through these points, for the frames of chairs. */
    tube(points, radius, color, { sides = 7, round = 0.05 } = {}) {
      const path = [points[0]]; // every corner becomes a small bow
      for (let n = 1; n + 1 < points.length; n += 1) {
        const [a, b, c] = [points[n - 1], points[n], points[n + 1]];
        if (round < 0.005) { path.push(b); continue; }
        const [la, lc] = [Math.hypot(...a.map((e, k) => e - b[k])), Math.hypot(...c.map((e, k) => e - b[k]))];
        const [p, q] = [b.map((e, k) => e + ((a[k] - e) * Math.min(round, la / 2)) / la), b.map((e, k) => e + ((c[k] - e) * Math.min(round, lc / 2)) / lc)];
        for (const t of [0, 0.33, 0.67, 1]) path.push(p.map((e, k) => e * (1 - t) ** 2 + b[k] * 2 * t * (1 - t) + q[k] * t * t));
      }
      path.push(points[points.length - 1]);
      const c = rgb(color);
      const first = this.points.length / 3;
      const unit = (v) => { const l = Math.hypot(...v) || 1; return v.map((e) => e / l); };
      const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
      let side = null;
      path.forEach((p, n) => {
        const way = unit((path[n + 1] || p).map((e, k) => e - (path[n - 1] || p)[k]));
        side = side ? unit(side.map((e, k) => e - way[k] * (side[0] * way[0] + side[1] * way[1] + side[2] * way[2]))) : unit(cross(way, Math.abs(way[1]) > 0.8 ? [1, 0, 0] : [0, 1, 0]));
        const up = cross(way, side);
        for (let s = 0; s <= sides; s += 1) {
          const [co, si] = [Math.cos((s / sides) * Math.PI * 2), Math.sin((s / sides) * Math.PI * 2)];
          const m = side.map((e, k) => e * co + up[k] * si);
          this.points.push(...p.map((e, k) => e + m[k] * radius)); this.normals.push(...m); this.colors.push(...c); this.uv.push(s / sides, n);
        }
      });
      for (let n = 0; n + 1 < path.length; n += 1) for (let s = 0; s < sides; s += 1) { const k = first + n * (sides + 1) + s; const m = k + sides + 1; this.order.push(k, k + 1, m + 1, k, m + 1, m); }
      return this;
    }

    /** A bent plate, for seats and backs: at(u, v) gives the points of its middle for u and v from 0 to 1. `puff`: thicker in the middle, like a cushion. */
    plate(at, nu, nv, thick, color, { puff = 0, metres = 0.5 } = {}) {
      const c = rgb(color);
      const e = 0.001;
      const normal = (u, v) => {
        const [a, b, d, f] = [at(u - e, v), at(u + e, v), at(u, v - e), at(u, v + e)];
        const [x, y] = [b.map((k, n) => k - a[n]), f.map((k, n) => k - d[n])];
        const n = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]];
        const l = Math.hypot(...n) || 1;
        return n.map((k) => k / l);
      };
      const half = (u, v) => thick / 2 + puff * (1 - (2 * u - 1) ** 4) * (1 - (2 * v - 1) ** 4);
      const layers = [1, -1].map((k) => {
        const first = this.points.length / 3;
        for (let b = 0; b <= nv; b += 1) for (let a = 0; a <= nu; a += 1) {
          const [u, v] = [a / nu, b / nv];
          const [p, n] = [at(u, v), normal(u, v)];
          const lean = [u === 0 ? -1 : u === 1 ? 1 : 0, v === 0 ? -1 : v === 1 ? 1 : 0]; // round towards the edge
          const [q, w] = [at(u + e, v).map((z, i) => z - p[i]), at(u, v + e).map((z, i) => z - p[i])];
          const m = n.map((z, i) => z * k + (lean[0] * q[i] * 0.8) / (Math.hypot(...q) || 1) + (lean[1] * w[i] * 0.8) / (Math.hypot(...w) || 1));
          const l = Math.hypot(...m);
          this.points.push(...p.map((z, i) => z + n[i] * k * half(u, v))); this.normals.push(...m.map((z) => z / l)); this.colors.push(...c); this.uv.push(u * metres, v * metres);
        }
        for (let b = 0; b < nv; b += 1) for (let a = 0; a < nu; a += 1) { const i = first + b * (nu + 1) + a; const j = i + nu + 1; this.order.push(...(k > 0 ? [i, i + 1, j + 1, i, j + 1, j] : [i, j + 1, i + 1, i, j, j + 1])); }
        return first;
      });
      const [t, b] = layers;
      const rim = (i, j) => this.order.push(t + i, b + i, b + j, t + i, b + j, t + j);
      for (let a = 0; a < nu; a += 1) { rim(a, a + 1); rim(nv * (nu + 1) + a + 1, nv * (nu + 1) + a); }
      for (let n = 0; n < nv; n += 1) { rim((n + 1) * (nu + 1), n * (nu + 1)); rim(n * (nu + 1) + nu, (n + 1) * (nu + 1) + nu); }
      return this;
    }

    /** A box with soft edges: cushions, seats, mattresses. */
    soft(x0, y0, z0, x1, y1, z1, color, r = 0.03) {
      const k = Math.min(r, (x1 - x0) / 2, (y1 - y0) / 2, (z1 - z0) / 2);
      const [cx, cy, cz] = [[x0 + k, x1 - k], [y0 + k, y1 - k], [z0 + k, z1 - k]];
      const c = rgb(color);
      const first = this.points.length / 3;
      const at = (sx, sy, sz, axis) => { // one of the 24 corners: on the face of `axis`, with a normal that leans to the others
        const s = [sx, sy, sz];
        const p = [cx[sx], cy[sy], cz[sz]];
        p[axis] += (s[axis] ? 1 : -1) * k;
        const n = [0, 1, 2].map((a) => (s[a] ? 1 : -1) * (a === axis ? 1 : 0.42));
        const long = Math.hypot(...n);
        this.points.push(...p); this.normals.push(...n.map((v) => v / long)); this.colors.push(...c); this.uv.push(p[0], p[2]);
      };
      for (let axis = 0; axis < 3; axis += 1) for (let n = 0; n < 8; n += 1) at(n & 1, (n >> 1) & 1, (n >> 2) & 1, axis);
      const corner = (axis, x, y, z) => first + axis * 8 + x + y * 2 + z * 4;
      const add = (a, b, d) => { // turned so that it is seen from outside
        const [p, q, t] = [a, b, d].map((i) => this.points.slice(i * 3, i * 3 + 3));
        const [u, v] = [q.map((e, i) => e - p[i]), t.map((e, i) => e - p[i])];
        const face = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
        const away = p.map((e, i) => e - [(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2][i]);
        this.order.push(...(face[0] * away[0] + face[1] * away[1] + face[2] * away[2] > 0 ? [a, b, d] : [a, d, b]));
      };
      const four = (a, b, c, d) => { add(a, b, c); add(a, c, d); };
      for (const [axis, b, d] of [[0, 1, 2], [1, 0, 2], [2, 0, 1]]) for (const s of [0, 1]) four(...[[0, 0], [1, 0], [1, 1], [0, 1]].map(([m, n]) => { const v = [0, 0, 0]; v[axis] = s; v[b] = m; v[d] = n; return corner(axis, ...v); })); // six faces
      for (const [a, b, d] of [[0, 1, 2], [0, 2, 1], [1, 2, 0]]) { // twelve edges
        for (const s of [0, 1]) for (const t of [0, 1]) { const [e, f] = [0, 1].map((n) => { const v = [0, 0, 0]; v[a] = s; v[b] = t; v[d] = n; return v; }); four(corner(a, ...e), corner(a, ...f), corner(b, ...f), corner(b, ...e)); }
      }
      for (let n = 0; n < 8; n += 1) add(...[0, 1, 2].map((axis) => corner(axis, n & 1, (n >> 1) & 1, (n >> 2) & 1))); // eight corners
      return this;
    }

    /** A round post along y (or x, or z), closed at both ends. */
    post(x, y, z, long, radius, color, { sides = 10, axis = "y", end = radius } = {}) {
      const turn = { y: (a, h, b) => [x + a, y + h, z + b], x: (a, h, b) => [x + h, y + b, z + a], z: (a, h, b) => [x + b, y + a, z + h] }[axis];
      const way = { y: (a, h, b) => [a, h, b], x: (a, h, b) => [h, b, a], z: (a, h, b) => [b, a, h] }[axis];
      const c = rgb(color);
      const first = this.points.length / 3;
      const put = (p, n) => { this.points.push(...p); this.normals.push(...n); this.colors.push(...c); this.uv.push(p[0], p[2]); };
      for (let n = 0; n <= sides; n += 1) {
        const [s, t] = [Math.sin((n / sides) * Math.PI * 2), Math.cos((n / sides) * Math.PI * 2)];
        put(turn(s * radius, 0, t * radius), way(s, 0, t)); put(turn(s * end, long, t * end), way(s, 0, t));
      }
      for (let n = 0; n < sides; n += 1) { const k = first + n * 2; this.order.push(k, k + 2, k + 3, k, k + 3, k + 1); }
      for (const [h, r, up] of [[0, radius, -1], [long, end, 1]]) {
        if (r < 0.001) continue;
        const k = this.points.length / 3;
        for (let n = 0; n < sides; n += 1) { const angle = (n / sides) * Math.PI * 2; put(turn(Math.sin(angle) * r, h, Math.cos(angle) * r), way(0, up, 0)); }
        for (let n = 1; n + 1 < sides; n += 1) this.order.push(k, ...(up > 0 ? [k + n, k + n + 1] : [k + n + 1, k + n]));
      }
      return this;
    }

    /** A round body, for leaves and balls. `rough`: how uneven it is. */
    ball(x, y, z, rx, ry, rz, color, { rough = 0, rows = 6, sides = 8, seed = 1 } = {}) {
      const c = rgb(color);
      const first = this.points.length / 3;
      for (let r = 0; r <= rows; r += 1) {
        for (let s = 0; s <= sides; s += 1) {
          const [a, b] = [(r / rows) * Math.PI, ((s % sides) / sides) * Math.PI * 2];
          const n = [Math.sin(a) * Math.cos(b), Math.cos(a), Math.sin(a) * Math.sin(b)];
          const wave = 1 + rough * Math.sin(seed * 7 + n[0] * 9 + n[1] * 7) * Math.cos(seed * 3 + n[2] * 8 + n[1] * 5);
          this.points.push(x + n[0] * rx * wave, y + n[1] * ry * wave, z + n[2] * rz * wave);
          this.normals.push(...n);
          const light = 0.62 + 0.38 * (n[1] * 0.5 + 0.5) + (wave - 1) * 1.6; // darker below and in the hollows
          this.colors.push(c[0] * light, c[1] * light, c[2] * light); this.uv.push(0, 0);
        }
      }
      for (let r = 0; r < rows; r += 1) for (let s = 0; s < sides; s += 1) { const k = first + r * (sides + 1) + s; const m = k + sides + 1; this.order.push(k, k + 1, m + 1, k, m + 1, m); }
      return this;
    }
    get triangles() { return this.order.length / 3; }
  }

  // ---- the things ---------------------------------------------------------------------------
  // Each stands on y = 0 around x = z = 0 and looks towards -z (whoever sits on it looks there). `plain`: for slow devices.
  const [OAK, WALNUT, BIRCH, STEEL, DARK, WHITE, PALE] = [0xc49a6c, 0x7a5236, 0xe0c9a0, 0x9aa3ad, 0x2b3038, 0xf2f3f1, 0xcfd5da];
  const LEAF = [0x5b7f3e, 0x6c8c46, 0x4a7038];
  const BOOKS = [0x9b2f2f, 0x2f5a8a, 0xd8a13a, 0x3b7a57, 0x6b4a86, 0xe4ddcf, 0x27364a, 0xb8602f];
  const legs = (s, x, z, high, thick, color) => { for (const a of [-1, 1]) for (const b of [-1, 1]) s.box(a * x - thick / 2, 0, b * z - thick / 2, a * x + thick / 2, high, b * z + thick / 2, color, { faces: "xXzZ" }); };
  const cushion = (s, plain, ...box) => (plain ? s.box(...box.slice(0, 7)) : s.soft(...box));
  const THINGS = {
    chair(s, plain, color = 0x2f6fb5) {
      legs(s, 0.19, 0.19, 0.43, 0.03, DARK);
      cushion(s, plain, -0.22, 0.43, -0.22, 0.22, 0.47, 0.22, color, 0.02);
      for (const x of plain ? [] : [-0.17, 0.17]) s.box(x - 0.012, 0.45, 0.2, x + 0.012, 0.7, 0.225, DARK, { faces: "xXzZ" });
      cushion(s, plain, -0.21, 0.6, 0.2, 0.21, 0.88, 0.24, color, 0.02);
    },
    red_chair: (s, plain) => THINGS.chair(s, plain, 0xc8553d),
    green_chair: (s, plain) => THINGS.chair(s, plain, 0x4a8f6c),
    dark_chair: (s, plain) => THINGS.chair(s, plain, 0x39424e),
    office_chair(s, plain) {
      s.post(0, 0.08, 0, 0.36, 0.03, STEEL, { sides: 6 });
      for (let n = 0; n < 5; n += 1) { const a = (n / 5) * Math.PI * 2; const [x, z] = [Math.sin(a) * 0.24, Math.cos(a) * 0.24]; s.box(Math.min(0, x) - 0.02, 0.05, Math.min(0, z) - 0.02, Math.max(0, x) + 0.02, 0.09, Math.max(0, z) + 0.02, DARK); if (plain) break; }
      cushion(s, plain, -0.24, 0.42, -0.24, 0.24, 0.5, 0.24, 0x2c333d, 0.04);
      cushion(s, plain, -0.22, 0.58, 0.2, 0.22, 1.08, 0.27, 0x2c333d, 0.04);
      for (const x of plain ? [] : [-0.27, 0.27]) s.box(x - 0.02, 0.62, -0.14, x + 0.02, 0.65, 0.16, DARK).box(x - 0.015, 0.46, 0, x + 0.015, 0.62, 0.03, DARK);
    },
    stool: (s) => { s.post(0, 0.62, 0, 0.05, 0.17, WALNUT).post(0, 0, 0, 0.62, 0.03, STEEL, { sides: 6 }).post(0, 0, 0, 0.02, 0.19, DARK); },
    // a desk for two with its chairs, one unit so that a room of fifty stays light
    desk_for_two(s, plain) {
      s.box(-0.6, 0.7, -0.47, 0.6, 0.735, -0.03, OAK);
      if (!plain) s.box(-0.55, 0.42, -0.44, 0.55, 0.68, -0.425, BIRCH);
      for (const x of [-0.56, 0.56]) s.box(x - 0.02, 0, -0.44, x + 0.02, 0.7, -0.4, DARK, { faces: "xXzZ" }).box(x - 0.02, 0, -0.1, x + 0.02, 0.7, -0.06, DARK, { faces: "xXzZ" });
      if (!plain) s.box(-0.42, 0.736, -0.36, -0.2, 0.75, -0.12, 0xeef1f5).box(0.24, 0.736, -0.34, 0.44, 0.755, -0.16, 0x3a6ea5);
      for (const x of [-0.3, 0.3]) moved(s, x, 0.24, (t) => THINGS.chair(t, plain));
    },
    exam_desk(s, plain) {
      s.box(-0.32, 0.7, -0.45, 0.32, 0.735, -0.03, BIRCH);
      for (const x of [-0.28, 0.28]) s.box(x - 0.02, 0, -0.42, x + 0.02, 0.7, -0.38, DARK, { faces: "xXzZ" }).box(x - 0.02, 0, -0.1, x + 0.02, 0.7, -0.06, DARK, { faces: "xXzZ" });
      if (!plain) s.box(-0.12, 0.736, -0.36, 0.1, 0.742, -0.08, WHITE);
      moved(s, 0, 0.26, (t) => THINGS.dark_chair(t, plain));
    },
    computer_desk(s, plain) {
      s.box(-0.47, 0.7, -0.5, 0.47, 0.735, 0.08, PALE);
      for (const x of [-0.45, 0.45]) s.box(x - 0.015, 0, -0.48, x + 0.015, 0.7, 0.04, WHITE);
      s.box(-0.28, 0.86, -0.36, 0.28, 1.2, -0.33, DARK).box(-0.255, 0.885, -0.329, 0.255, 1.18, -0.326, 0x6fb7e8, { faces: "Z" });
      s.box(-0.02, 0.735, -0.37, 0.02, 0.9, -0.35, DARK).box(-0.1, 0.735, -0.42, 0.1, 0.75, -0.3, DARK);
      if (!plain) s.box(-0.21, 0.736, -0.2, 0.17, 0.752, -0.06, 0x3d454f).box(0.22, 0.736, -0.17, 0.28, 0.76, -0.08, DARK).box(0.3, 0.05, -0.42, 0.42, 0.5, -0.05, DARK);
      moved(s, 0, 0.34, (t) => THINGS.office_chair(t, plain));
    },
    lecture_seat(s, plain) {
      s.box(-0.27, 0.72, -0.5, 0.27, 0.75, -0.2, OAK).box(-0.27, 0.3, -0.5, 0.27, 0.72, -0.475, BIRCH).box(-0.27, 0, -0.5, -0.24, 0.72, -0.25, DARK);
      cushion(s, plain, -0.24, 0.42, -0.02, 0.24, 0.48, 0.4, 0x2d5f9a, 0.03);
      cushion(s, plain, -0.24, 0.52, 0.36, 0.24, 0.92, 0.43, 0x2d5f9a, 0.03);
      s.box(-0.03, 0, 0.12, 0.03, 0.42, 0.3, DARK);
    },
    cinema_seat(s, plain) {
      cushion(s, plain, -0.23, 0.32, -0.25, 0.23, 0.46, 0.2, 0x9c2434, 0.05);
      cushion(s, plain, -0.23, 0.42, 0.16, 0.23, 1.0, 0.28, 0x8a1d2c, 0.05);
      for (const x of [-0.26, 0.26]) s.box(x - 0.025, 0, -0.2, x + 0.025, 0.6, 0.24, 0x26201f).box(x - 0.03, 0.6, -0.22, x + 0.03, 0.63, 0.12, WALNUT);
    },
    teacher_desk(s, plain) {
      s.box(-0.75, 0.72, -0.35, 0.75, 0.76, 0.35, WALNUT).box(-0.72, 0.15, 0.28, 0.72, 0.72, 0.31, WALNUT);
      for (const x of [-0.72, 0.72]) s.box(x - 0.02, 0, -0.33, x + 0.02, 0.72, 0.33, WALNUT);
      s.box(-0.5, 0.76, -0.15, -0.16, 0.775, 0.1, 0x59616b).box(-0.5, 0.775, 0.09, -0.16, 0.99, 0.105, 0x59616b);
      moved(s, 0, -0.62, (t) => THINGS.office_chair(t, plain), true);
    },
    office_desk(s, plain) {
      s.box(-0.8, 0.71, -0.4, 0.8, 0.75, 0.4, OAK).box(0.42, 0.05, -0.36, 0.76, 0.7, 0.34, WHITE);
      for (const z of plain ? [] : [0.2, 0.42, 0.62]) s.box(0.5, z, 0.341, 0.68, z + 0.02, 0.352, STEEL);
      s.box(-0.78, 0, -0.38, -0.74, 0.71, 0.38, DARK);
      s.box(-0.3, 0.9, -0.24, 0.3, 1.26, -0.21, DARK).box(-0.275, 0.92, -0.209, 0.275, 1.24, -0.206, 0x84c1ea, { faces: "Z" }).box(-0.03, 0.75, -0.25, 0.03, 0.95, -0.23, DARK).box(-0.12, 0.75, -0.32, 0.12, 0.765, -0.16, DARK);
      if (!plain) s.box(-0.22, 0.751, -0.05, 0.2, 0.768, 0.1, 0x3d454f).box(0.42, 0.751, -0.1, 0.63, 0.8, 0.2, WHITE).post(-0.6, 0.75, -0.18, 0.1, 0.04, 0xb5473a);
      moved(s, 0, 0.62, (t) => THINGS.office_chair(t, plain));
    },
    lab_bench(s, plain) { // for four on stools, with a sink in the middle
      s.box(-1.2, 0.86, -0.6, 1.2, 0.91, 0.6, 0x31363d).box(-1.14, 0.08, -0.45, 1.14, 0.86, 0.45, WHITE);
      for (const x of plain ? [] : [-0.57, 0, 0.57]) for (const z of [-0.455, 0.455]) s.box(x - 0.006, 0.12, z - 0.004, x + 0.006, 0.82, z + 0.004, STEEL);
      s.box(-0.22, 0.911, -0.16, 0.22, 0.916, 0.16, PALE).post(0, 0.91, -0.2, 0.3, 0.015, STEEL, { sides: 6 }).box(-0.012, 1.19, -0.2, 0.012, 1.215, -0.04, STEEL);
      if (!plain) {
        s.post(-0.75, 0.91, 0.2, 0.16, 0.06, 0x8ad0c6, { end: 0.02 }).post(0.7, 0.91, -0.25, 0.2, 0.035, 0xc7e3ea).post(0.82, 0.91, -0.2, 0.12, 0.05, 0xe0a24a, { end: 0.02 });
        s.box(-0.95, 0.91, -0.35, -0.7, 0.95, -0.12, DARK).post(-0.82, 0.95, -0.3, 0.26, 0.02, STEEL, { sides: 6 }).box(-0.87, 1.14, -0.32, -0.77, 1.24, -0.12, WHITE); // a microscope
      }
      for (const x of [-0.6, 0.6]) for (const z of [-0.85, 0.85]) moved(s, x, z, (t) => THINGS.stool(t));
    },
    lab_cupboard(s) {
      s.box(-0.6, 0, -0.3, 0.6, 0.9, 0.3, WHITE).box(-0.6, 0.9, -0.3, 0.6, 0.94, 0.32, 0x31363d).box(-0.6, 0.94, -0.3, 0.6, 2.1, -0.26, PALE).box(-0.6, 1.95, -0.3, 0.6, 2.1, 0.3, WHITE);
      for (const x of [-0.6, 0.57]) s.box(x, 0.94, -0.3, x + 0.03, 1.95, 0.3, WHITE);
      s.box(-0.57, 1.35, 0.27, 0.57, 1.95, 0.285, 0x9fc4d2);
      s.box(-0.01, 0.1, 0.301, 0.01, 0.85, 0.305, STEEL);
    },
    shelf(s, plain) { // with books on both sides, 1 m
      s.box(-0.5, 0, -0.02, 0.5, 2.0, 0.02, WALNUT);
      for (const x of [-0.5, 0.47]) s.box(x, 0, -0.28, x + 0.03, 2.05, 0.28, WALNUT);
      for (let n = 0; n < 6; n += 1) s.box(-0.47, n * 0.39 + 0.06, -0.27, 0.47, n * 0.39 + 0.09, 0.27, WALNUT);
      for (let n = 0; n < 5; n += 1) {
        for (const side of [-1, 1]) {
          let x = -0.46;
          let k = n * 3 + side;
          while (x < 0.36) {
            const wide = plain ? 0.3 : 0.07 + ((k * 37) % 7) * 0.022;
            const high = 0.2 + ((k * 13) % 5) * 0.022;
            s.box(x, n * 0.39 + 0.09, side > 0 ? 0.03 : -0.23, x + wide - 0.006, n * 0.39 + 0.09 + high, side > 0 ? 0.23 : -0.03, BOOKS[(k * 5 + n) % 8 < 0 ? 0 : (k * 5 + n + 8) % 8], { faces: "xXYzZ" });
            x += wide;
            k += 1;
          }
        }
      }
    },
    shelf_2: (s, plain) => THINGS.shelf(s, plain),
    shelf_3: (s, plain) => THINGS.shelf(s, plain),
    round_table(s, plain) {
      s.post(0, 0.7, 0, 0.035, 0.55, BIRCH, { sides: plain ? 10 : 20 }).post(0, 0, 0, 0.7, 0.04, DARK, { sides: 8 }).post(0, 0, 0, 0.03, 0.3, DARK, { sides: 12 });
      [[0, 0.78, false], [0, -0.78, true]].forEach(([x, z, back]) => moved(s, x, z, (t) => THINGS.green_chair(t, plain), back));
      sideways(s, plain, THINGS.green_chair, 0.78);
    },
    reading_table(s, plain) { // for six
      s.box(-1.0, 0.7, -0.5, 1.0, 0.74, 0.5, OAK);
      for (const x of [-0.94, 0.94]) for (const z of [-0.44, 0.44]) s.box(x - 0.03, 0, z - 0.03, x + 0.03, 0.7, z + 0.03, WALNUT, { faces: "xXzZ" });
      if (!plain) s.box(-0.7, 1.05, -0.02, 0.7, 1.09, 0.02, 0x2f5d4b).post(0, 0.74, 0, 0.32, 0.015, STEEL, { sides: 6 }).box(-0.75, 0.741, 0.12, -0.45, 0.76, 0.34, WHITE).box(0.3, 0.741, -0.38, 0.52, 0.78, -0.2, 0x9b2f2f);
      for (const x of [-0.66, 0, 0.66]) { moved(s, x, 0.72, (t) => THINGS.dark_chair(t, plain)); moved(s, x, -0.72, (t) => THINGS.dark_chair(t, plain), true); }
    },
    canteen_table(s, plain) { // for four
      s.box(-0.6, 0.71, -0.4, 0.6, 0.75, 0.4, WHITE).post(0, 0, 0, 0.71, 0.04, STEEL, { sides: 6 }).box(-0.3, 0, -0.25, 0.3, 0.03, 0.25, STEEL);
      if (!plain) s.box(-0.45, 0.751, 0.08, -0.1, 0.765, 0.32, 0xc8553d).post(0.32, 0.75, 0.1, 0.1, 0.035, 0xd7e6ec).post(-0.27, 0.765, 0.2, 0.03, 0.08, WHITE);
      for (const x of [-0.3, 0.3]) { moved(s, x, 0.6, (t) => THINGS.red_chair(t, plain)); moved(s, x, -0.6, (t) => THINGS.red_chair(t, plain), true); }
    },
    counter(s, plain) { // 1.2 m of a counter, served from -z
      s.box(-0.6, 0, -0.3, 0.6, 0.95, 0.3, 0xb8602f).box(-0.61, 0.95, -0.34, 0.61, 1.0, 0.36, 0x3b3f45).box(-0.58, 1.0, 0.1, 0.58, 1.35, 0.115, 0xa9cbd6);
      if (!plain) for (const x of [-0.36, 0, 0.36]) s.box(x - 0.15, 1.0, -0.22, x + 0.15, 1.03, 0.04, STEEL).box(x - 0.13, 1.03, -0.2, x + 0.13, 1.055, 0.02, [0xd9a441, 0x8a9b3c, 0xb5473a][Math.round(x / 0.36) + 1]);
    },
    bed(s, plain) { // 0.9 by 2.0 m, the head towards -z
      s.box(-0.47, 0.15, -1.0, 0.47, 0.32, 1.0, WALNUT).box(-0.47, 0, -1.03, 0.47, 0.85, -0.98, WALNUT);
      for (const x of [-0.42, 0.42]) s.box(x - 0.03, 0, 0.9, x + 0.03, 0.15, 0.96, WALNUT);
      cushion(s, plain, -0.45, 0.3, -0.97, 0.45, 0.5, 0.98, WHITE, 0.05);
      cushion(s, plain, -0.47, 0.36, -0.3, 0.47, 0.54, 1.0, 0x3f7fa8, 0.05);
      cushion(s, plain, -0.3, 0.48, -0.92, 0.3, 0.6, -0.55, WHITE, 0.06);
    },
    double_bed(s, plain) {
      s.box(-0.83, 0.12, -1.0, 0.83, 0.32, 1.02, WALNUT).box(-0.95, 0, -1.05, 0.95, 1.1, -0.99, WALNUT);
      cushion(s, plain, -0.8, 0.3, -0.97, 0.8, 0.54, 1.0, WHITE, 0.06);
      cushion(s, plain, -0.83, 0.4, -0.3, 0.83, 0.59, 1.02, 0x8a5a6e, 0.06);
      for (const x of [-0.42, 0.42]) cushion(s, plain, x - 0.33, 0.52, -0.94, x + 0.33, 0.68, -0.52, WHITE, 0.07);
      for (const x of [-1.1, 1.1]) s.box(x - 0.2, 0, -1.0, x + 0.2, 0.45, -0.62, OAK).post(x, 0.45, -0.8, 0.2, 0.03, STEEL, { sides: 6 }).post(x, 0.62, -0.8, 0.2, 0.13, 0xf3e3bf, { end: 0.09 });
    },
    wardrobe: (s) => { s.box(-0.5, 0, -0.3, 0.5, 2.0, 0.3, OAK).box(-0.005, 0.08, 0.301, 0.005, 1.95, 0.305, WALNUT).box(-0.07, 0.95, 0.301, -0.05, 1.15, 0.325, STEEL).box(0.05, 0.95, 0.301, 0.07, 1.15, 0.325, STEEL); },
    study_desk(s, plain) {
      s.box(-0.5, 0.71, -0.28, 0.5, 0.745, 0.28, OAK).box(-0.5, 0, -0.27, -0.47, 0.71, 0.27, OAK).box(0.18, 0.1, -0.27, 0.5, 0.71, 0.27, BIRCH);
      if (!plain) s.post(-0.35, 0.745, -0.15, 0.3, 0.012, DARK, { sides: 6 }).post(-0.35, 1.0, -0.12, 0.1, 0.08, 0xd8a13a, { end: 0.03 }).box(-0.12, 0.746, -0.12, 0.12, 0.76, 0.08, 0x59616b).box(-0.12, 0.76, -0.135, 0.12, 0.93, -0.12, 0x59616b);
      moved(s, -0.12, 0.46, (t) => THINGS.dark_chair(t, plain));
    },
    sofa(s, plain) {
      s.box(-0.9, 0.05, -0.38, 0.9, 0.24, 0.38, 0x35404f);
      for (const x of [-0.44, 0.44]) { cushion(s, plain, x - 0.42, 0.22, -0.4, x + 0.42, 0.44, 0.22, 0x4c6a86, 0.06); cushion(s, plain, x - 0.42, 0.4, 0.14, x + 0.42, 0.82, 0.36, 0x4c6a86, 0.07); }
      for (const x of [-0.95, 0.95]) cushion(s, plain, x - 0.1, 0.05, -0.4, x + 0.1, 0.6, 0.4, 0x425c75, 0.05);
    },
    low_table: (s) => { s.box(-0.5, 0.36, -0.3, 0.5, 0.4, 0.3, WALNUT); legs(s, 0.44, 0.24, 0.36, 0.04, DARK); },
    plant(s, plain) {
      s.post(0, 0, 0, 0.36, 0.14, 0xe9e4da, { end: 0.19, sides: 12 }).post(0, 0.36, 0, 0.35, 0.02, 0x6a4a30, { sides: 5 });
      const some = plain ? [[0, 0.95, 0, 0.36]] : [[0, 1.05, 0, 0.26], [0.16, 0.85, 0.08, 0.21], [-0.15, 0.83, -0.08, 0.22], [0.02, 0.76, -0.19, 0.18], [-0.03, 0.78, 0.18, 0.19]];
      some.forEach(([x, y, z, r], n) => s.ball(x, y, z, r, r * 1.15, r, LEAF[n % 3], { rough: 0.22, seed: n + 2, rows: plain ? 4 : 6, sides: plain ? 6 : 9 }));
    },
    bench(s) { s.box(-0.75, 0.42, -0.2, 0.75, 0.46, 0.2, OAK); for (const x of [-0.62, 0.62]) s.box(x - 0.03, 0, -0.18, x + 0.03, 0.42, 0.18, DARK); },
    treadmill(s) {
      s.box(-0.38, 0.05, -0.85, 0.38, 0.2, 0.85, DARK).box(-0.27, 0.2, -0.7, 0.27, 0.21, 0.8, 0x111418);
      for (const x of [-0.36, 0.36]) s.box(x - 0.03, 0.2, -0.75, x + 0.03, 1.25, -0.68, STEEL).box(x - 0.025, 1.0, -0.72, x + 0.025, 1.05, -0.1, DARK);
      s.box(-0.36, 1.2, -0.8, 0.36, 1.45, -0.72, DARK).box(-0.2, 1.24, -0.719, 0.2, 1.41, -0.716, 0x5cc4a4, { faces: "Z" });
    },
    weights(s, plain) {
      cushion(s, plain, -0.15, 0.42, -0.6, 0.15, 0.5, 0.6, 0x8a1d2c, 0.03);
      s.box(-0.04, 0, -0.5, 0.04, 0.42, 0.5, DARK).box(-0.25, 0, 0.45, 0.25, 0.05, 0.55, DARK);
      for (const x of [-0.5, 0.5]) s.box(x - 0.03, 0, -0.68, x + 0.03, 1.0, -0.62, STEEL);
      s.post(-0.95, 1.02, -0.65, 1.9, 0.015, STEEL, { axis: "x", sides: 6 });
      for (const x of [-0.88, 0.8]) s.post(x, 1.02, -0.65, 0.08, 0.21, 0x20242a, { axis: "x", sides: 14 });
    },
    store_shelf(s, plain) {
      for (const x of [-0.57, 0.57]) for (const z of [-0.22, 0.22]) s.box(x - 0.02, 0, z - 0.02, x + 0.02, 2.0, z + 0.02, 0x3f6f9e, { faces: "xXzZ" });
      for (const y of [0.15, 0.75, 1.35, 1.95]) s.box(-0.6, y, -0.25, 0.6, y + 0.03, 0.25, STEEL);
      [[-0.4, 0.18, 0.36, 0.3], [0.1, 0.18, 0.5, 0.4], [-0.35, 0.78, 0.45, 0.34], [0.22, 0.78, 0.36, 0.25], [-0.1, 1.38, 0.6, 0.38]].forEach(([x, y, w, h], n) => { if (!plain || n < 3) s.box(x - w / 2, y, -0.2, x + w / 2, y + h, 0.2, [0xc49a6c, 0xb58a5c, 0xd3ac7f][n % 3]); });
    },
    electric_box(s) { s.box(-0.45, 0, -0.22, 0.45, 2.0, 0.22, 0xb9c0c6).box(-0.42, 0.1, 0.221, 0.42, 1.92, 0.228, 0xcdd3d8).box(-0.1, 1.45, 0.229, 0.1, 1.62, 0.233, 0xf0b429, { faces: "Z" }).box(0.32, 0.95, 0.229, 0.36, 1.15, 0.25, DARK).box(-0.32, 1.7, 0.229, -0.26, 1.76, 0.24, 0x4ade80).box(-0.18, 1.7, 0.229, -0.12, 1.76, 0.24, 0xd64545); },
    server_rack(s, plain) {
      s.box(-0.3, 0, -0.45, 0.3, 2.05, 0.45, 0x1c2026);
      for (let n = 0; n < (plain ? 6 : 16); n += 1) { const y = 0.12 + n * (plain ? 0.31 : 0.118); s.box(-0.26, y, 0.451, 0.26, y + 0.08, 0.462, 0x39424e).box(0.12, y + 0.03, 0.463, 0.16, y + 0.05, 0.466, 0x4ade80, { faces: "Z" }).box(0.19, y + 0.03, 0.463, 0.23, y + 0.05, 0.466, n % 4 ? 0x4aa3ff : 0xf0b429, { faces: "Z" }); }
    },
    toilet(s, plain) { // in its cubicle, 0.95 by 1.5 m, the door towards +z
      const panel = 0x7d9a90;
      for (const x of [-0.475, 0.475]) s.box(x - 0.015, 0.15, -0.75, x + 0.015, 2.0, 0.75, panel).box(x - 0.018, 2.0, -0.75, x + 0.018, 2.03, 0.75, PALE);
      s.box(-0.46, 0.15, -0.75, 0.46, 2.0, -0.735, panel).box(-0.46, 0.15, 0.72, -0.34, 2.0, 0.75, panel).box(0.34, 0.15, 0.72, 0.46, 2.0, 0.75, panel).box(-0.34, 0.17, 0.71, 0.34, 1.97, 0.73, 0x92ada3);
      cushion(s, plain, -0.2, 0.05, -0.45, 0.2, 0.42, 0.02, WHITE, 0.08);
      s.box(-0.2, 0.4, -0.72, 0.2, 0.82, -0.5, WHITE);
    },
    basin(s, plain) {
      s.box(-0.4, 0.78, -0.25, 0.4, 0.84, 0.22, 0x4a525b);
      cushion(s, plain, -0.24, 0.76, -0.16, 0.24, 0.89, 0.18, WHITE, 0.05);
      s.post(0, 0.84, -0.2, 0.2, 0.015, STEEL, { sides: 6 }).box(-0.012, 1.02, -0.2, 0.012, 1.04, -0.06, STEEL).box(-0.33, 1.15, -0.25, 0.33, 1.9, -0.235, 0xc3dbe6);
    },
    reception(s, plain) {
      s.box(-1.1, 0, -0.35, 1.1, 1.05, 0.2, WALNUT).box(-1.15, 1.05, -0.4, 1.15, 1.1, 0.25, 0xe6e2d8).box(-0.9, 0.3, 0.2, 0.9, 0.75, 0.215, 0xc49a6c).box(-0.45, 1.1, -0.25, 0.05, 1.42, -0.22, DARK);
      moved(s, 0, -0.75, (t) => THINGS.office_chair(t, plain), true);
    },
    lectern: (s) => { s.box(-0.3, 0, -0.22, 0.3, 1.1, 0.22, WALNUT).box(-0.34, 1.1, -0.27, 0.34, 1.15, 0.27, 0x5c3a24).post(0.12, 1.15, 0.05, 0.25, 0.008, DARK, { sides: 5 }); },
    basket(s) { s.box(-0.1, 0, -0.1, 0.1, 3.0, 0.1, STEEL).box(-0.9, 2.55, 0.35, 0.9, 3.25, 0.4, WHITE).box(-0.05, 2.7, 0.0, 0.05, 2.8, 0.4, STEEL).box(-0.3, 2.72, 0.4, 0.3, 2.74, 0.9, 0xd9622b).box(-0.27, 2.71, 0.43, 0.27, 2.75, 0.87, WHITE); },
    tree(s, plain) {
      s.post(0, 0, 0, 2.2, 0.16, 0x6a4a30, { end: 0.09, sides: 7 });
      const some = plain ? [[0, 3.3, 0, 1.6]] : [[0, 3.7, 0, 1.35], [0.9, 3.0, 0.3, 1.05], [-0.85, 3.1, -0.3, 1.1], [0.1, 2.9, -0.95, 0.95], [-0.15, 2.95, 0.95, 1.0]];
      some.forEach(([x, y, z, r], n) => s.ball(x, y, z, r, r * 0.9, r, LEAF[n % 3], { rough: 0.16, seed: n + 1, rows: plain ? 5 : 7, sides: plain ? 7 : 11 }));
    },
    bush: (s, plain) => { s.ball(0, 0.3, 0, 0.55, 0.45, 0.5, LEAF[1], { rough: 0.2, seed: 5, rows: plain ? 4 : 6, sides: plain ? 6 : 9 }); },
    lamp: (s) => { s.post(0, 0, 0, 3.6, 0.05, 0x4a525b, { sides: 7 }).box(-0.12, 3.6, -0.12, 0.12, 3.66, 0.7, 0x4a525b).box(-0.09, 3.585, 0.25, 0.09, 3.6, 0.66, 0xfff3d0); },
  };
  /** Draws something into the same solids, moved, and turned round if `back`. */
  function moved(s, x, z, draw, back = false) {
    const from = s.points.length;
    draw(s);
    const k = back ? -1 : 1;
    for (let n = from; n < s.points.length; n += 3) { s.points[n] = s.points[n] * k + x; s.points[n + 2] = s.points[n + 2] * k + z; s.normals[n] *= k; s.normals[n + 2] *= k; }
  }
  /** Two more, on the left and on the right, looking to the middle. */
  function sideways(s, plain, draw, far) {
    for (const k of [-1, 1]) {
      const from = s.points.length;
      draw(s, plain);
      for (let n = from; n < s.points.length; n += 3) for (const list of [s.points, s.normals]) { const [x, z] = [list[n], list[n + 2]]; list[n] = z * k; list[n + 2] = -x * k; if (list === s.points) list[n] += far * k; }
    }
  }
  const made = new Map();
  /** The solids of a thing, made once. With other colours it is made for whoever asks. */
  function thing(name, plain = false, colors = null) {
    if (colors) { const s = new Solids(); painted(colors, () => THINGS[name](s, plain)); return s; }
    const key = `${name}${plain ? "-" : ""}`;
    if (!made.has(key)) { const s = new Solids(); THINGS[name](s, plain); made.set(key, s); }
    return made.get(key);
  }

  // ---- what stands where ---------------------------------------------------------------------------
  const FLOORS = { classroom: "terrazzo", lecture_hall: "carpet", seminar_room: "wood", computer_lab: "vinyl", wet_lab: "vinyl", auditorium: "red_carpet", exam_hall: "terrazzo", library: "wood", study_room: "wood", boardroom: "carpet", office: "carpet", canteen: "tiles",
    hostel_room: "wood", guest_room: "wood", sports_court: "court", gym: "rubber", storage_room: "concrete", electrical_room: "concrete", server_room: "vinyl", corridor: "terrazzo", lobby: "tiles", stairs: "concrete", lift: "vinyl", washroom: "small_tiles" };

  /**
   * What stands in this room: {things: [{name, x, y, turn}], boxes: [[x0, low, y0, x1, high, y1, color]] for what has the size of the room, seats: places to sit}.
   * `frame` is buildingShapes.frameOf(part, frontOf(part)).
   */
  function furnish(part, frame, storey = 3.6) {
    const things = [];
    const boxes = [];
    const writing = []; // on the board: {name, u0, u1, low, high} becomes a picture like those of buildingFine.decorate()
    let seats = 0;
    const { wide, deep } = frame;
    const doors = part.doors.map((d) => { // nothing stands in the way of a door
      const along = d.side === "N" || d.side === "S";
      const [a, b] = [(along ? part.x : part.y) + d.at - 0.15, (along ? part.x : part.y) + d.at + d.w + 0.15];
      const line = along ? part.y + (d.side === "S" ? part.d : 0) : part.x + (d.side === "E" ? part.w : 0);
      return along ? [a, line - 1.15, b, line + 1.15] : [line - 1.15, a, line + 1.15, b];
    });
    const free = (x0, y0, x1, y1) => x0 > part.x + 0.05 && x1 < part.x + part.w - 0.05 && y0 > part.y + 0.05 && y1 < part.y + part.d - 0.05 && !doors.some((d) => x0 < d[2] && x1 > d[0] && y0 < d[3] && y1 > d[1]);
    /** `halfU`, `halfV`: how much room it needs to both sides. Not placed if a wall or door is there. */
    function put(name, u, v, to = "front", halfU = 0.3, halfV = 0.3, sits = 0) {
      const [[x0, y0], [x1, y1]] = [frame.at(u - halfU, v - halfV), frame.at(u + halfU, v + halfV)];
      if (!free(Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1))) return false;
      const [x, y] = frame.at(u, v);
      const other = name === "shelf" ? ["shelf", "shelf_2", "shelf_3"][things.length % 3] : name; // not the same books everywhere
      things.push({ name: other, x, y, turn: frame.turn(to) });
      seats += sits;
      return true;
    }
    function box(u0, v0, u1, v1, low, high, color, must = false) {
      const [[x0, y0], [x1, y1]] = [frame.at(u0, v0), frame.at(u1, v1)];
      const [a, b, c, d] = [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
      if (must && !free(a, b, c, d)) return false;
      boxes.push([a, low, b, c, high, d, color]);
      return true;
    }
    /** Rows that look to the front, as many as seats are wanted: units of `across` by `apart` metres for `holds` people, in blocks of `block` with aisles. */
    function rows(name, wanted, { across, apart, holds = 1, first = 2.4, last = 0.3, block = 1, aisle = 0.7 }) {
      const space = wide - 0.7;
      const width = (n) => n * across + (Math.ceil(n / block) - 1) * aisle;
      let most = 1;
      while (width(most + 1) <= space) most += 1;
      const deepest = Math.max(1, Math.floor((deep - first - last) / apart));
      const units = Math.max(1, Math.ceil(wanted / holds));
      const many = Math.min(most, Math.max(1, Math.ceil(units / deepest)));
      const lines = Math.min(deepest, Math.ceil(units / many));
      const pitch = Math.min(apart * 1.35, (deep - first - last) / lines);
      const blocks = Math.ceil(many / block);
      const gap = blocks > 1 ? Math.min(aisle * 2, (space - many * across) / (blocks - 1)) : 0;
      const start = (wide - many * across - (blocks - 1) * gap) / 2;
      let left = units;
      for (let r = 0; r < deepest + 2 && left > 0; r += 1) {
        const v = first + pitch * (r + 0.5);
        if (v + 0.4 > deep) break;
        for (let n = 0; n < many && left > 0; n += 1) if (put(name, start + across * (n + 0.5) + Math.floor(n / block) * gap, v, "front", across / 2 - 0.02, 0.45, holds)) left -= 1;
      }
    }
    const board = (color, frame_color = STEEL, from = 0.95, to = 2.15, share = 0.5) => { const w = Math.min(4.5, wide * share); box(wide / 2 - w / 2 - 0.05, 0.02, wide / 2 + w / 2 + 0.05, 0.1, from - 0.05, to + 0.05, frame_color); box(wide / 2 - w / 2, 0.02, wide / 2 + w / 2, 0.115, from, to, color); for (const b of boxes.slice(-2)) b.push("board"); writing.push({ name: color === WHITE ? (part.kind === "lecture_hall" || part.kind === "auditorium" ? "slide" : "marker") : color === 0x1b2027 ? "slide" : "chalk", u0: wide / 2 - w / 2, u1: wide / 2 + w / 2, low: from, high: to }); };
    const along = (name, v, to, across, from = 0.3, end = wide - 0.3, halfV = 0.32, most = 99) => { let n = 0; for (let u = from + across / 2; u + across / 2 <= end + 0.01 && n < most; u += across) n += put(name, u, v, to, across / 2 - 0.03, halfV) ? 1 : 0; return n; };
    const table = (u0, v0, u1, v1, color = WALNUT) => { box(u0, v0, u1, v1, 0.7, 0.75, color); for (const u of [u0 + 0.25, u1 - 0.35]) for (const v of [v0 + 0.2, v1 - 0.3]) box(u, v, u + 0.1, v + 0.1, 0, 0.7, DARK); };
    const plants = (...places) => places.forEach(([u, v]) => put("plant", u, v, "front", 0.25, 0.25));
    const wanted = Math.max(1, part.seats || 0);

    const rooms = {
      classroom() {
        board(0x2f5d4b);
        put("teacher_desk", Math.min(wide - 1.2, wide * 0.72), 1.35, "back", 0.8, 0.75) || put("teacher_desk", wide * 0.3, 1.35, "back", 0.8, 0.75);
        rows("desk_for_two", wanted, { across: 1.24, apart: 0.95, holds: 2, first: 2.2, aisle: 0.55 });
      },
      exam_hall() { board(WHITE); put("teacher_desk", wide / 2, 1.35, "back", 0.8, 0.75); rows("exam_desk", wanted, { across: 0.7, apart: 1.05, first: 2.2, aisle: 0.5 }); },
      computer_lab() { board(WHITE); put("teacher_desk", wide * 0.7, 1.35, "back", 0.8, 0.75); rows("computer_desk", wanted, { across: 0.98, apart: 1.25, first: 2.1, block: 4, aisle: 0.9 }); },
      wet_lab() {
        board(WHITE);
        const wall = along("lab_cupboard", deep - 0.35, "front", 1.25);
        rows("lab_bench", Math.min(wanted, 60), { across: 2.45, apart: 2.35, holds: 4, first: 1.4, last: wall ? 0.7 : 0.3, aisle: 0.8 });
      },
      lecture_hall() { box(0.4, 0.1, wide - 0.4, 2.1, 0, 0.18, WALNUT); board(WHITE, DARK, 1.0, 2.6, 0.6); put("lectern", wide * 0.22, 1.3, "back", 0.4, 0.4); rows("lecture_seat", wanted, { across: 0.55, apart: 1.0, first: 2.7, block: 10, aisle: 1.1 }); },
      auditorium() {
        const stage = Math.min(4.5, deep * 0.22);
        box(0.3, 0.08, wide - 0.3, stage, 0, 0.6, 0x8a5a3c);
        for (let n = 0; n < 10; n += 1) for (const s of [0, 1]) { const u = s ? wide - 0.5 - n * 0.2 : 0.5 + n * 0.2; box(u - 0.1, 0.12 + (n % 2) * 0.07, u + 0.1, 0.24 + (n % 2) * 0.07, 0.6, Math.min(3.2, storey - 0.4), n % 2 ? 0x7d1826 : 0x9c2434); }
        board(WHITE, DARK, 1.3, Math.min(3.0, storey - 0.5), 0.45);
        rows("cinema_seat", wanted, { across: 0.56, apart: 0.95, first: stage + 1.2, block: 12, aisle: 1.2 });
      },
      seminar_room() {
        board(WHITE);
        const [u0, u1, v0, v1] = [1.3, wide - 1.3, 2.3, deep - 1.2];
        const [cols, lines] = [Math.max(1, Math.floor((u1 - u0) / 0.65)), Math.max(1, Math.floor((v1 - v0) / 0.65))];
        if (u1 - u0 < 1.4 || v1 - v0 < 1) return rows("exam_desk", wanted, { across: 0.75, apart: 1.1, first: 2.0 });
        box(u0, v1 - 0.6, u1, v1, 0.7, 0.74, OAK); box(u0, v0, u0 + 0.6, v1 - 0.6, 0.7, 0.74, OAK); box(u1 - 0.6, v0, u1, v1 - 0.6, 0.7, 0.74, OAK); // a horseshoe that is open to the board
        for (const [u, v] of [[u0, v0], [u1 - 0.06, v0], [u0, v1 - 0.06], [u1 - 0.06, v1 - 0.06], [u0 + 0.54, v0], [u1 - 0.6, v0]]) box(u, v, u + 0.06, v + 0.06, 0, 0.7, DARK);
        const places = [];
        for (let n = 0; n < Math.max(lines, cols); n += 1) { if (n < cols) places.push([u0 + 0.325 + n * 0.65, v1 + 0.3, "front"]); if (n < lines) places.push([u0 - 0.3, v0 + 0.325 + n * 0.65, "right"], [u1 + 0.3, v0 + 0.325 + n * 0.65, "left"]); }
        for (const [u, v, to] of places) if (seats < wanted) put("green_chair", u, v, to, 0.22, 0.22, 1);
        return undefined;
      },
      boardroom() {
        board(0x1b2027, DARK, 1.0, 2.0, 0.35); // a screen
        const [half, v0, v1] = [Math.min(0.75, wide / 2 - 1.1), 1.6, deep - 1.3];
        if (half < 0.35 || v1 - v0 < 1) return rows("exam_desk", wanted, { across: 0.75, apart: 1.1, first: 1.6 });
        const pairs = Math.max(1, Math.min(Math.ceil((wanted - 1) / 2), Math.floor((v1 - v0) / 0.68)));
        const long = Math.min(v1 - v0, Math.max(pairs * 0.72, 1.6));
        const from = v0 + Math.max(0, (v1 - v0 - long) / 2);
        table(wide / 2 - half, from, wide / 2 + half, from + long);
        for (let n = 0; n < pairs; n += 1) for (const s of [-1, 1]) if (seats < wanted) put("office_chair", wide / 2 + s * (half + 0.35), from + (long * (n + 0.5)) / pairs, s < 0 ? "right" : "left", 0.26, 0.26, 1);
        if (seats < wanted) put("office_chair", wide / 2, from + long + 0.4, "front", 0.26, 0.26, 1);
        return plants([0.5, deep - 0.5], [wide - 0.5, deep - 0.5]);
      },
      library() {
        const tables = Math.ceil(wanted / 6);
        const reading = Math.min(wide * 0.55, Math.max(3.2, Math.ceil(tables / Math.max(1, Math.floor((deep - 1) / 2.6))) * 3.0));
        for (let v = 1.0; v + 0.4 < deep; v += 1.55) along("shelf", v, "front", 1.0, reading + 0.8, wide - 0.6);
        let left = tables;
        for (let v = 1.6; v + 1 < deep && left > 0; v += 2.6) for (let u = 1.6; u + 1.1 <= reading && left > 0; u += 3.0) if (put("reading_table", u, v, "front", 1.05, 1.0, 6)) left -= 1;
        plants([reading + 0.3, 0.6], [reading + 0.3, deep - 0.6]);
      },
      study_room() { along("sofa", deep - 0.55, "front", 2.2, 0.4, wide - 0.4, 0.4, 1); let left = Math.ceil(wanted / 4); for (let v = 1.4; v + 1.7 < deep && left > 0; v += 2.3) for (let u = 1.4; u + 1.1 < wide && left > 0; u += 2.4) if (put("round_table", u, v, "front", 1.0, 1.0, 4)) left -= 1; plants([wide - 0.5, 0.5], [0.5, 0.5]); },
      office() {
        let left = wanted;
        for (let v = 1.3; v + 1.1 < deep && left > 0; v += 2.2) for (let u = 1.2; u + 0.9 < wide && left > 0; u += 2.1) if (put("office_desk", u, v, "front", 0.85, 0.75, 1)) left -= 1;
        along("shelf", deep - 0.3, "front", 1.0, 0.3, wide - 0.3, 0.28, 2);
        plants([wide - 0.45, 0.45], [0.45, 0.45]);
      },
      canteen() {
        const counters = along("counter", 1.6, "back", 1.2, 0.5, wide - 1.6, 0.4);
        if (counters) box(0.4, 0.05, wide - 0.4, 0.5, 0, 0.95, PALE);
        let left = Math.ceil(wanted / 4);
        const columns = Math.max(1, Math.floor((wide - 0.6) / 1.7));
        const pitch = (wide - 0.6) / columns;
        const first = counters ? 3.5 : 1.3;
        const lines = Math.max(1, Math.floor((deep - first + 0.9) / 1.95));
        for (let r = 0; r < lines && left > 0; r += 1) for (let n = 0; n < columns && left > 0; n += 1) if (put("canteen_table", 0.3 + pitch * (n + 0.5), first + r * 1.95, "front", 0.64, 0.84, 4)) left -= 1;
      },
      hostel_room() { // the window is at the front, the door behind
        let left = Math.min(wanted, 8);
        for (let v = 1.35; v + 1.6 < deep && left > 0; v += 2.2) for (const u of [0.58, wide - 0.58]) if (left > 0 && put("bed", u, v, "front", 0.5, 1.05, 1)) left -= 1;
        for (const u of wide < 3.4 ? [wide / 2] : [wide / 2 - 0.55, wide / 2 + 0.55]) put("study_desk", u, 0.42, "front", 0.45, 0.35);
        for (const u of [0.62, wide - 0.62, wide / 2]) put("wardrobe", u, deep - 0.4, "front", 0.52, 0.33);
      },
      guest_room() { put("double_bed", 1.15, deep * 0.45, "left", 1.05, 1.32, 2); put("sofa", wide - 1.2, 0.55, "back", 1.05, 0.42); put("low_table", wide - 1.2, 1.45, "front", 0.5, 0.3); for (const u of [wide - 0.62, 0.62]) if (put("wardrobe", u, deep - 0.4, "front", 0.52, 0.33)) break; plants([wide - 0.45, deep / 2]); },
      sports_court() {
        const [a, b, c, d] = [1.0, wide - 1.0, 1.0, deep - 1.0];
        const line = (u0, v0, u1, v1) => box(Math.min(u0, u1) - 0.03, Math.min(v0, v1) - 0.03, Math.max(u0, u1) + 0.03, Math.max(v0, v1) + 0.03, 0.004, 0.012, WHITE);
        line(a, c, b, c); line(a, d, b, d); line(a, c, a, d); line(b, c, b, d);
        const long = wide > deep;
        if (long) line(wide / 2, c, wide / 2, d); else line(a, deep / 2, b, deep / 2);
        const [half, area] = [Math.min(2.4, (long ? deep : wide) * 0.3), Math.min(4.5, (long ? wide : deep) * 0.25)];
        for (const [start, k] of long ? [[a, 1], [b, -1]] : [[c, 1], [d, -1]]) { // the area before each basket
          const draw = (m0, n0, m1, n1) => (long ? line(m0, n0, m1, n1) : line(n0, m0, n1, m1));
          const across = (long ? deep : wide) / 2;
          draw(start, across - half, start + k * area, across - half); draw(start, across + half, start + k * area, across + half); draw(start + k * area, across - half, start + k * area, across + half);
        }
        for (let n = 0; n < 150; n += 1) { const [u, v] = [wide / 2 + Math.cos((n / 75) * Math.PI) * half * 0.75, deep / 2 + Math.sin((n / 75) * Math.PI) * half * 0.75]; line(u, v, u, v); } // a circle of dots that touch
        if (long) { put("basket", 0.45, deep / 2, "left", 0.2, 0.5); put("basket", wide - 0.45, deep / 2, "right", 0.2, 0.5); } else { put("basket", wide / 2, 0.45, "front", 0.5, 0.2); put("basket", wide / 2, deep - 0.45, "back", 0.5, 0.2); }
        along("bench", deep - 0.4, "front", 1.8, 1.2, wide - 1.2, 0.22, 4);
      },
      gym() { along("treadmill", deep - 1.2, "back", 1.05, 0.4, wide - 0.4, 0.9, 6); along("weights", 2.6, "front", 2.2, 0.5, wide - 0.5, 0.75, 4); for (let n = 0; n < 4; n += 1) box(0.6 + n * 1.1, 0.3, 1.3 + n * 1.1, 1.5, 0.002, 0.03, [0x3f7fa8, 0x8a5a86, 0x4a8f6c, 0xb5473a][n], true); plants([wide - 0.5, 0.5]); },
      storage_room() { along("store_shelf", deep - 0.32, "front", 1.25, 0.2, wide - 0.2, 0.26); along("store_shelf", 0.32, "back", 1.25, 0.2, wide - 0.2, 0.26); if (deep > 4.5) along("store_shelf", deep / 2, "front", 1.25, 0.9, wide - 0.9, 0.26); },
      electrical_room() { along("electric_box", deep - 0.3, "front", 0.95, 0.2, wide - 0.2, 0.23); },
      server_room() { for (let v = 1.4; v + 0.6 < deep; v += 2.2) along("server_rack", v, v > 2 ? "back" : "front", 0.62, 0.9, wide - 0.9, 0.46); },
      washroom() {
        const cubicles = along("toilet", deep - 0.8, "back", 0.98, 0.1, wide - 0.1, 0.72);
        along("basin", 0.33, "back", 0.85, 0.3, wide - 0.3, 0.25, 6);
        if (deep > 6 && cubicles) along("toilet", deep - 3.9, "front", 0.98, 0.1, wide - 1.3, 0.72);
      },
      lobby() { put("reception", wide / 2, deep * 0.5, "back", 1.15, 0.9); put("sofa", wide / 2, deep * 0.78, "front", 1.05, 0.45); plants([0.45, deep - 1.6], [wide - 0.45, deep - 1.6], [0.45, 0.6], [wide - 0.45, 0.6]); },
    };
    rooms[part.kind]?.();
    return { things, boxes, seats, writing };
  }

  /** Benches and plants of a corridor: against its walls where no door is near, so that the way stays free. */
  function furnishCorridor(part, walls, seed = 0) {
    const things = [];
    let n = seed;
    for (const w of walls) {
      const room = w.a === part ? 1 : w.b === part ? 0 : -1;
      if (room < 0 || Math.min(part.w, part.d) < 2.2) continue;
      let start = w.from;
      for (const o of [...w.openings.filter((d) => d.kind === "door"), { from: w.to, to: w.to }]) {
        if (o.from - start > 3.2) {
          const middle = (start + o.from) / 2;
          const away = (room ? -1 : 1) * (n % 3 ? 0.28 : 0.42); // from the wall into the corridor
          things.push({ name: n % 3 ? "bench" : "plant", x: w.along ? middle : w.at + away, y: w.along ? w.at + away : middle, turn: w.along ? (room ? 0 : Math.PI) : room ? Math.PI / 2 : -Math.PI / 2 });
          n += 1;
        }
        start = o.to;
      }
    }
    return { things, boxes: [], seats: 0, writing: [] };
  }

  return { Solids, thing, THINGS, moved, FLOORS, furnish, furnishCorridor, rgb, painted };
})();
