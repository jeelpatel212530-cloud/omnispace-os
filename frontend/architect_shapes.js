/*
 * From the flat lines of an architect's drawings to shapes in space. Only numbers in and out, so that it can be tested without a browser
 * (tests/architect_check.cjs). frontend/architect_3d.js draws what comes out.
 *
 * Where a drawing says how high, how thick or how steep something is, that counts. Where it does not, a usual value is taken and the shape remembers
 * that it was assumed: {value, from} with from = "drawing" (written beside it, or drawn in 3D), "joined" (written beside the pipe it joins), "you" or "assumed".
 *
 * x goes to the right, z down the sheet, y up. Everything in metres. Floor 0 lies at y = 0.
 */
const architectShapes = (() => {
  const SLAB = 0.2;
  const DOOR = 2.1;
  const SILL = 0.9;
  const HEAD = 2.1;
  const THICKEST = 0.65; // of a wall
  const SMALL = 0.7; // a closed shape that is smaller is a symbol and no pipe
  const DRAIN_SLOPE = 100; // one metre down on so many, if nobody says it
  const PROBABLY = { power: ["Socket", 0.3], lighting: ["Lamp", null], data: ["Data socket", 0.3], alarm: ["Detector", null], air: ["Air outlet", null], drainage: ["Floor drain", 0], fire: ["Sprinkler", null], heating: ["Radiator", 0.3], fixtures: ["Basin, toilet or the like", 0.5] };
  const TALL = { Lamp: 0.06, Detector: 0.06, Sprinkler: 0.06, "Air outlet": 0.06, Fan: 0.1, Socket: 0.1, "Data socket": 0.1, Switch: 0.12, Valve: 0.12, Camera: 0.14, "Distribution board": 0.8, "Water heater": 0.7, "Air conditioner": 0.3, Radiator: 0.5, "Floor drain": 0.02 };
  const STANDS = { Toilet: [0, 0.42], Urinal: [0.4, 1.0], "Wash basin": [0.68, 0.85], Sink: [0.72, 0.9], Shower: [0, 0.08], Bath: [0, 0.55], "Washing machine": [0, 0.85], Tank: [0, 1.2], Pump: [0, 0.5] };
  const near = (a, b, d) => Math.abs(a - b) <= d;
  const far = (ax, ay, bx, by) => Math.hypot(bx - ax, by - ay);

  const tidy = (v) => Math.round(v * 1000) / 1000;

  // ---- a part: triangles, and which of them belong to which thing -----------------------------------------------------------------------------------
  function newPart(more) {
    return { ...more, points: [], normals: [], owners: [] };
  }
  const owned = (part, info, draw) => {
    const from = part.points.length / 9;
    draw();
    const to = part.points.length / 9;
    if (to > from) part.owners.push({ from, to, info });
  };
  function triangle(part, a, b, c, normals) {
    part.points.push(...a, ...b, ...c);
    if (normals) { part.normals.push(...normals[0], ...normals[1], ...normals[2]); return; }
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    const v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    const long = Math.hypot(...n) || 1;
    for (let k = 0; k < 3; k += 1) part.normals.push(n[0] / long, n[1] / long, n[2] / long);
  }
  const quad = (part, a, b, c, d) => { triangle(part, a, b, c); triangle(part, a, c, d); };
  const upright = (part, ax, ay, bx, by, low, high) => quad(part, [ax, low, ay], [bx, low, by], [bx, high, by], [ax, high, ay]);

  /** Cuts a shape without holes into triangles (ears). [x, y, x, y ...] in, numbers of corners out. */
  function triangles(flat) {
    const n = flat.length / 2;
    const left = [...Array(n).keys()];
    let area = 0;
    for (let i = 0, j = n - 1; i < n; j = i, i += 1) area += flat[2 * j] * flat[2 * i + 1] - flat[2 * i] * flat[2 * j + 1];
    if (area < 0) left.reverse();
    const cross = (a, b, c) => (flat[2 * b] - flat[2 * a]) * (flat[2 * c + 1] - flat[2 * a + 1]) - (flat[2 * b + 1] - flat[2 * a + 1]) * (flat[2 * c] - flat[2 * a]);
    const out = [];
    let rounds = n * n;
    for (let i = 0; left.length > 3 && rounds > 0; rounds -= 1) {
      const a = left[(i + left.length - 1) % left.length];
      const b = left[i % left.length];
      const c = left[(i + 1) % left.length];
      const turn = cross(a, b, c);
      if (turn >= -1e-12 && (turn < 1e-12 || !left.some((p) => p !== a && p !== b && p !== c && cross(a, b, p) > 1e-12 && cross(b, c, p) > 1e-12 && cross(c, a, p) > 1e-12))) {
        if (turn > 1e-12) out.push(a, b, c);
        left.splice(i % left.length, 1);
        i = 0;
      } else i = (i + 1) % left.length;
    }
    if (left.length === 3) out.push(...left);
    return out;
  }
  const isClosed = (line) => line.length >= 8 && near(line[0], line[line.length - 2], 0.002) && near(line[1], line[line.length - 1], 0.002);
  const opened = (line) => (isClosed(line) ? line.slice(0, -2) : line);
  function measured(line) {
    let area = 0;
    let round = 0;
    for (let i = 0; i < line.length - 2; i += 2) {
      area += line[i] * line[i + 3] - line[i + 2] * line[i + 1];
      round += far(line[i], line[i + 1], line[i + 2], line[i + 3]);
    }
    return { area: Math.abs(area) / 2, round };
  }
  function boxOf(line) {
    const box = [Infinity, Infinity, -Infinity, -Infinity];
    for (let i = 0; i < line.length; i += 2) {
      box[0] = Math.min(box[0], line[i]); box[2] = Math.max(box[2], line[i]);
      box[1] = Math.min(box[1], line[i + 1]); box[3] = Math.max(box[3], line[i + 1]);
    }
    return box;
  }
  /** A closed line with a top and a bottom. */
  function prism(part, line, low, high) {
    const flat = opened(line);
    for (let i = 0; i < flat.length; i += 2) {
      const j = (i + 2) % flat.length;
      upright(part, flat[i], flat[i + 1], flat[j], flat[j + 1], low, high);
    }
    const ears = triangles(flat);
    for (let i = 0; i < ears.length; i += 3) {
      const [a, b, c] = [ears[i], ears[i + 1], ears[i + 2]].map((k) => [flat[2 * k], flat[2 * k + 1]]);
      triangle(part, [a[0], high, a[1]], [c[0], high, c[1]], [b[0], high, b[1]]);
      triangle(part, [a[0], low, a[1]], [b[0], low, b[1]], [c[0], low, c[1]]);
    }
  }
  /** A straight piece with a width, from a to b. */
  function beam(part, ax, ay, bx, by, thick, low, high) {
    const long = far(ax, ay, bx, by) || 1;
    const nx = (-(by - ay) / long) * (thick / 2);
    const ny = ((bx - ax) / long) * (thick / 2);
    prism(part, [ax + nx, ay + ny, bx + nx, by + ny, bx - nx, by - ny, ax - nx, ay - ny, ax + nx, ay + ny], low, high);
  }
  const block = (part, x, y, wide, deep, low, high) => prism(part, [x - wide / 2, y - deep / 2, x + wide / 2, y - deep / 2, x + wide / 2, y + deep / 2, x - wide / 2, y + deep / 2, x - wide / 2, y - deep / 2], low, high);

  // ---- pipes ------------------------------------------------------------------------------------------------------------------------------------------
  /** Two directions across `d`, one of them level if it can be. */
  function across(d) {
    const level = Math.hypot(d[0], d[2]) > 1e-6 ? [-d[2], 0, d[0]] : [1, 0, 0];
    const long = Math.hypot(...level);
    const a = level.map((v) => v / long);
    return [a, [d[1] * a[2] - d[2] * a[1], d[2] * a[0] - d[0] * a[2], d[0] * a[1] - d[1] * a[0]]];
  }
  function tube(part, a, b, radius, sides) {
    const d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    const long = Math.hypot(...d);
    if (long < 1e-5) return;
    const [u, v] = across(d.map((w) => w / long));
    const ring = (k) => { const t = (k / sides) * 2 * Math.PI; return u.map((w, i) => w * Math.cos(t) + v[i] * Math.sin(t)); };
    const at = (p, n) => p.map((w, i) => w + n[i] * radius);
    for (let k = 0; k < sides; k += 1) {
      const n = ring(k);
      const m = ring(k + 1);
      triangle(part, at(a, n), at(b, n), at(b, m), [n, n, m]);
      triangle(part, at(a, n), at(b, m), at(a, m), [n, m, m]);
    }
  }
  function ball(part, p, radius, sides) {
    const rows = Math.max(3, sides >> 1);
    const on = (i, k) => { const up = Math.PI * (i / rows - 0.5); const t = (k / sides) * 2 * Math.PI; return [Math.cos(up) * Math.cos(t), Math.sin(up), Math.cos(up) * Math.sin(t)]; };
    const at = (n) => p.map((w, i) => w + n[i] * radius);
    for (let i = 0; i < rows; i += 1) {
      for (let k = 0; k < sides; k += 1) {
        const [a, b, c, d] = [on(i, k), on(i, k + 1), on(i + 1, k + 1), on(i + 1, k)];
        if (i) triangle(part, at(a), at(c), at(b), [a, c, b]);
        if (i < rows - 1) triangle(part, at(a), at(d), at(c), [a, d, c]);
      }
    }
  }
  /** A run of corners [[x, y, z] ...]. Round, or as a duct with four sides. */
  function pipe(part, run, size, how) {
    const radius = Math.max(size / 2000, how === "wire" ? 0.012 : 0.018);
    const sides = how === "wire" ? 6 : 10;
    for (let i = 0; i + 1 < run.length; i += 1) {
      const [a, b] = [run[i], run[i + 1]];
      if (how === "duct") {
        const d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        const long = Math.hypot(...d);
        if (long < 1e-5) continue;
        const [u, v] = across(d.map((w) => w / long));
        const at = (p, s, t) => p.map((w, k) => w + u[k] * s * radius + v[k] * t * radius * 0.6);
        const corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
        corners.forEach(([s, t], k) => { const [q, r] = corners[(k + 1) % 4]; quad(part, at(a, s, t), at(a, q, r), at(b, q, r), at(b, s, t)); });
        quad(part, ...corners.map(([s, t]) => at(a, s, t)));
        quad(part, ...corners.map(([s, t]) => at(b, s, t)));
      } else {
        tube(part, a, b, radius, sides);
        if (i === 0) ball(part, a, radius, sides);
        ball(part, b, radius, sides);
      }
    }
  }

  // ---- floors -----------------------------------------------------------------------------------------------------------------------------------------
  function floorsOf(project, usual) {
    const there = [...new Set(project.sheets.map((s) => s.level))].sort((a, b) => a - b);
    const lowest = Math.min(0, ...there);
    const highest = Math.max(0, ...there);
    const high = (level) => project.floors[level]?.storey || usual;
    const at = new Map([[0, 0]]);
    for (let k = 1; k <= highest + 1; k += 1) at.set(k, at.get(k - 1) + high(k - 1));
    for (let k = -1; k >= lowest; k -= 1) at.set(k, at.get(k + 1) - high(k));
    return there.map((level) => ({ level, at: at.get(level), high: high(level), from: project.floors[level]?.storey ? "you" : "assumed", name: project.floors[level]?.name || nameOfFloor(level) }));
  }
  const nameOfFloor = (level) => (level === 0 ? "Ground floor" : level > 0 ? `Floor ${level}` : `Basement ${-level}`);

  /** How high a wall stands between two floors. Nobody has said that, also when somebody has said how high the floor is. */
  const clear = (floor) => ({ value: floor.high - SLAB, from: floor.from === "you" ? "floor" : "assumed", storey: floor.high, said: floor.from === "you", less: SLAB });

  // ---- walls ------------------------------------------------------------------------------------------------------------------------------------------
  /** Straight pieces of lines, with their direction and how far from 0 they run. */
  function piecesOf(lines) {
    const out = [];
    for (const line of lines) {
      for (let i = 0; i + 3 < line.length; i += 2) {
        let [ax, ay, bx, by] = [line[i], line[i + 1], line[i + 2], line[i + 3]];
        const long = far(ax, ay, bx, by);
        if (long < 0.02) continue;
        if (bx < ax - 1e-9 || (Math.abs(bx - ax) <= 1e-9 && by < ay)) [ax, ay, bx, by] = [bx, by, ax, ay];
        const ux = (bx - ax) / long;
        const uy = (by - ay) / long;
        out.push({ ax, ay, bx, by, long, ux, uy, angle: Math.atan2(uy, ux), off: ay * ux - ax * uy, from: ax * ux + ay * uy, to: bx * ux + by * uy });
      }
    }
    return out;
  }
  /** Two lines side by side are the two faces of a wall: [{ax, ay, bx, by, thick}] along their middle. */
  function barsOf(pieces) {
    const turned = new Map();
    const key = (angle) => Math.round(angle / 0.02);
    const around = Math.round(Math.PI / 0.02);
    for (const p of pieces) { const k = key(p.angle); if (!turned.has(k)) turned.set(k, []); turned.get(k).push(p); }
    const bars = [];
    for (const [k, list] of turned) {
      const other = [...list, ...(turned.get(k + 1) || (k + 1 > around / 2 ? turned.get(k + 1 - around) : null) || [])].sort((a, b) => a.off - b.off);
      const mine = new Set(list);
      for (let i = 0; i < other.length; i += 1) {
        for (let j = i + 1; j < other.length && other[j].off - other[i].off <= THICKEST + 0.1; j += 1) {
          const [p, q] = [other[i], other[j]];
          if (!mine.has(p) && !mine.has(q)) continue;
          const mid = (p.from + p.to) / 2;
          const mx = p.ux * mid - p.uy * p.off;
          const my = p.uy * mid + p.ux * p.off;
          const thick = Math.abs((my - q.ay) * q.ux - (mx - q.ax) * q.uy); // at the middle, because they may not be quite parallel
          const from = Math.max(p.from, q.from);
          const to = Math.min(p.to, q.to);
          if (thick < 0.04 || thick > THICKEST || to - from < Math.min(0.1, thick / 2) || Math.sin(Math.abs(p.angle - q.angle)) > 0.03) continue;
          const off = (p.off + q.off) / 2;
          bars.push({ ax: p.ux * from - p.uy * off, ay: p.uy * from + p.ux * off, bx: p.ux * to - p.uy * off, by: p.uy * to + p.ux * off, thick, ux: p.ux, uy: p.uy, off, from, to });
        }
      }
    }
    return bars;
  }
  /** Places where a wall stops and goes on in the same line. */
  function gapsOf(bars) {
    const out = [];
    const sorted = [...bars].sort((a, b) => a.from - b.from);
    for (const a of sorted) {
      let best = null;
      for (const b of sorted) {
        if (b.from < a.to + 0.3 || b.from > a.to + 8 || Math.abs(a.ux * b.uy - a.uy * b.ux) > 0.03 || Math.abs((b.ay - a.ay) * a.ux - (b.ax - a.ax) * a.uy) > a.thick / 2 || b.thick > 2.5 * a.thick || a.thick > 2.5 * b.thick) continue;
        if (!best || b.from < best.from) best = b;
      }
      if (!best || sorted.some((c) => c !== a && c !== best && Math.abs(a.ux * c.uy - a.uy * c.ux) < 0.03 && Math.abs((c.ay - a.ay) * a.ux - (c.ax - a.ax) * a.uy) < a.thick / 2 && c.from < a.to + 0.05 && c.to > a.to + 0.05)) continue;
      out.push({ ax: a.bx, ay: a.by, bx: best.ax, by: best.ay, thick: Math.min(a.thick, best.thick), ux: a.ux, uy: a.uy, used: false });
    }
    return out;
  }
  /** Lines that touch or lie in each other belong together: a window, a door, a symbol. */
  function together(lines, slack = 0.06) {
    const boxes = lines.map(boxOf);
    const group = lines.map((_, i) => i);
    const root = (i) => { while (group[i] !== i) { group[i] = group[group[i]]; i = group[i]; } return i; };
    const order = boxes.map((_, i) => i).sort((a, b) => boxes[a][0] - boxes[b][0]);
    for (let i = 0; i < order.length; i += 1) {
      const a = boxes[order[i]];
      for (let j = i + 1; j < order.length && boxes[order[j]][0] <= a[2] + slack; j += 1) {
        const b = boxes[order[j]];
        if (b[1] <= a[3] + slack && b[3] >= a[1] - slack) group[root(order[j])] = root(order[i]);
      }
    }
    const out = new Map();
    lines.forEach((line, i) => { const r = root(i); if (!out.has(r)) out.set(r, []); out.get(r).push(line); });
    return [...out.values()];
  }
  const middleOf = (box) => [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2];
  /** How far a point lies along and beside a gap. */
  function inGap(gap, x, y) {
    const t = (x - gap.ax) * gap.ux + (y - gap.ay) * gap.uy;
    return { t, side: Math.abs((y - gap.ay) * gap.ux - (x - gap.ax) * gap.uy), long: far(gap.ax, gap.ay, gap.bx, gap.by) };
  }

  /** Where a building has a floor: everything that cannot be reached from outside without going through a line. Rectangles [x0, y0, x1, y1], and the edges around them. */
  function plate(lines, box, holes = []) {
    const [x0, y0, x1, y1] = box;
    const nx = Math.min(1500, Math.max(2, Math.round((x1 - x0) / 0.2)));
    const ny = Math.min(1500, Math.max(2, Math.round((y1 - y0) / 0.2)));
    const [sx, sy] = [(x1 - x0) / nx, (y1 - y0) / ny];
    const wide = nx + 2;
    const cells = new Uint8Array(wide * (ny + 2)); // 1: a line, 2: outside
    for (const line of lines) {
      for (let i = 0; i + 3 < line.length; i += 2) {
        const steps = Math.max(1, Math.ceil(far(line[i], line[i + 1], line[i + 2], line[i + 3]) / (Math.min(sx, sy) * 0.5)));
        for (let s = 0; s <= steps; s += 1) {
          const cx = Math.min(nx - 1, Math.floor((line[i] + ((line[i + 2] - line[i]) * s) / steps - x0) / sx));
          const cy = Math.min(ny - 1, Math.floor((line[i + 1] + ((line[i + 3] - line[i + 1]) * s) / steps - y0) / sy));
          if (cx >= -1 && cy >= -1) cells[(cy + 1) * wide + cx + 1] = 1;
        }
      }
    }
    const queue = [0];
    cells[0] = 2;
    while (queue.length) {
      const at = queue.pop();
      const cx = at % wide;
      const cy = (at - cx) / wide;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const [qx, qy] = [cx + dx, cy + dy];
        if (qx < 0 || qy < 0 || qx >= wide || qy >= ny + 2) continue;
        const to = qy * wide + qx;
        if (!cells[to]) { cells[to] = 2; queue.push(to); }
      }
    }
    let inside = 0;
    const is = new Uint8Array(cells.length);
    for (let cy = 1; cy <= ny; cy += 1) for (let cx = 1; cx <= nx; cx += 1) if (cells[cy * wide + cx] !== 2) { is[cy * wide + cx] = 1; inside += 1; }
    const whole = inside < 0.35 * nx * ny; // there was a way in, so nobody knows where the floor ends
    if (whole) for (let cy = 1; cy <= ny; cy += 1) is.fill(1, cy * wide + 1, cy * wide + 1 + nx);
    for (const h of holes) for (let cy = 1; cy <= ny; cy += 1) for (let cx = 1; cx <= nx; cx += 1) { const [px, py] = [x0 + (cx - 0.5) * sx, y0 + (cy - 0.5) * sy]; if (px > h[0] && px < h[2] && py > h[1] && py < h[3]) is[cy * wide + cx] = 0; }
    const taken = new Uint8Array(is.length);
    const rects = [];
    const X = (c) => x0 + (c - 1) * sx;
    const Y = (c) => y0 + (c - 1) * sy;
    const free = (at) => is[at] && !taken[at];
    for (let cy = 1; cy <= ny; cy += 1) {
      for (let cx = 1; cx <= nx; cx += 1) {
        if (!free(cy * wide + cx)) continue;
        let ex = cx;
        while (ex < nx && free(cy * wide + ex + 1)) ex += 1;
        let ey = cy;
        for (let ok = true; ok && ey < ny;) { for (let k = cx; k <= ex; k += 1) if (!free((ey + 1) * wide + k)) { ok = false; break; } if (ok) ey += 1; }
        for (let k = cy; k <= ey; k += 1) taken.fill(1, k * wide + cx, k * wide + ex + 1);
        rects.push([X(cx), Y(cy), X(ex + 1), Y(ey + 1)]);
      }
    }
    const edges = [];
    for (let cy = 1; cy <= ny + 1; cy += 1) for (let cx = 1, start = 0; cx <= nx + 1; cx += 1) { const on = cx <= nx && is[cy * wide + cx] !== is[(cy - 1) * wide + cx]; if (on && !start) start = cx; if (!on && start) { edges.push([X(start), Y(cy), X(cx), Y(cy)]); start = 0; } }
    for (let cx = 1; cx <= nx + 1; cx += 1) for (let cy = 1, start = 0; cy <= ny + 1; cy += 1) { const on = cy <= ny && is[cy * wide + cx] !== is[cy * wide + cx - 1]; if (on && !start) start = cy; if (!on && start) { edges.push([X(cx), Y(start), X(cx), Y(cy)]); start = 0; } }
    return { rects, edges, whole };
  }

  // ---- stairs -----------------------------------------------------------------------------------------------------------------------------------------
  /** Lines of the same length side by side, in their order: the edges of the steps. */
  function flightsOf(lines) {
    const pieces = piecesOf(lines).filter((p) => p.long > 0.5 && p.long < 6).sort((a, b) => a.angle - b.angle || a.off - b.off);
    const out = [];
    let now = [];
    const end = () => { if (now.length >= 4) out.push(now); now = []; };
    for (const p of pieces) {
      const last = now[now.length - 1];
      if (last) {
        const step = p.off - last.off;
        if (step < 0.02 && near(p.angle, last.angle, 0.02) && near(p.from, last.from, 0.1)) continue; // drawn twice
        if (!near(p.angle, last.angle, 0.02) || step < 0.15 || step > 0.5 || !near(p.long, last.long, 0.15) || !near(p.from, last.from, 0.25) || (now.length > 1 && !near(step, now[1].off - now[0].off, 0.05))) end();
      }
      now.push(p);
    }
    end();
    return out;
  }

  // ---- lines that are joined ---------------------------------------------------------------------------------------------------------------------------
  /** Where an end of one line touches another: [{i, t, j, s}] with line j at its place s on line i at its place t. */
  function jointsOf(lines) {
    const out = [];
    const boxes = lines.map(boxOf);
    const long = lines.map(lengthOf);
    lines.forEach((line, j) => {
      for (const at of [0, line.length - 2]) {
        const [x, y] = [line[at], line[at + 1]];
        for (let i = 0; i < lines.length; i += 1) {
          const b = boxes[i];
          if (i === j || x < b[0] - 0.08 || x > b[2] + 0.08 || y < b[1] - 0.08 || y > b[3] + 0.08) continue;
          const on = onLine(lines[i], x, y);
          if (on.d < 0.08) out.push({ i, t: on.t, j, s: at ? long[j] : 0 });
        }
      }
    });
    return out;
  }
  /** For each line the number of its net. */
  function netsOf(lines, joints) {
    const group = lines.map((_, i) => i);
    const root = (i) => { while (group[i] !== i) { group[i] = group[group[i]]; i = group[i]; } return i; };
    for (const { i, j } of joints) group[root(j)] = root(i);
    return lines.map((_, i) => root(i));
  }
  /** The nearest place on a line: how far away (d), how far along (t). */
  function onLine(line, x, y) {
    let best = { d: Infinity, t: 0, x: line[0], y: line[1] };
    let before = 0;
    for (let i = 0; i + 3 < line.length; i += 2) {
      const [ax, ay, bx, by] = [line[i], line[i + 1], line[i + 2], line[i + 3]];
      const long = far(ax, ay, bx, by);
      const s = long ? Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / (long * long))) : 0;
      const [px, py] = [ax + (bx - ax) * s, ay + (by - ay) * s];
      const d = far(x, y, px, py);
      if (d < best.d) best = { d, t: before + s * long, x: px, y: py };
      before += long;
    }
    return best;
  }
  const lengthOf = (line) => { let sum = 0; for (let i = 0; i + 3 < line.length; i += 2) sum += far(line[i], line[i + 1], line[i + 2], line[i + 3]); return sum; };
  /** The way of the water: at(line, place) is how far it still is along the pipes to where it leaves. `joints` as above, `outlets` are points. */
  function waysOut(lines, outlets, joints = jointsOf(lines)) {
    const long = lines.map(lengthOf);
    const ways = lines.map(() => [Infinity, Infinity]); // from the start of each line, and from its end
    const at = (i, t) => Math.min(ways[i][0] + t, ways[i][1] + long[i] - t);
    const better = (i, t, way) => {
      if (!Number.isFinite(way)) return false;
      const was = [...ways[i]];
      ways[i][0] = Math.min(was[0], way + t);
      ways[i][1] = Math.min(was[1], way + long[i] - t);
      return ways[i][0] < was[0] - 0.001 || ways[i][1] < was[1] - 0.001;
    };
    let drawn = false;
    lines.forEach((line, i) => outlets.forEach((o) => { const on = onLine(line, o.x, o.y); if (on.d < 0.45) { better(i, on.t, 0); drawn = true; } }));
    if (!drawn && lines.length) { // nobody has drawn where it goes: to the end of the longest pipe
      const i = long.indexOf(Math.max(...long));
      better(i, long[i], 0);
    }
    for (let round = 0, going = true; going && round < 200; round += 1) {
      going = false;
      for (const { i, t, j, s } of joints) {
        if (better(j, s, at(i, t))) going = true;
        if (better(i, t, at(j, s))) going = true;
      }
    }
    return { at: (i, t) => { const way = at(i, t); return Number.isFinite(way) ? way : 0; }, drawn };
  }

  // ---- everything ---------------------------------------------------------------------------------------------------------------------------------------
  /**
   * `project` as the server shows it, `lines` the lines of each sheet by its id, `systems` what there is to know about each kind.
   * Gives {floors, parts, names, totals}: a part for each layer, with its triangles and whose they are.
   */
  function raise(project, lines, systems, storey = 3.2) {
    const floors = floorsOf(project, storey);
    const parts = [];
    const names = [];
    for (const floor of floors) {
      const sheets = project.sheets.filter((s) => s.level === floor.level && lines[s.sheet_id]);
      const drawn = sheets.flatMap((sheet) => lines[sheet.sheet_id].layers.map((raw, n) => ({ sheet, n, about: sheet.layers[n], raw, system: systems[sheet.layers[n].kind], ways: waysUp(sheet, lines[sheet.sheet_id].words) })))
        .filter((one) => one.system && one.about.shown !== false && (!one.about.again || one.about.shown === true)).map(placed).map(withFixtures);
      const top = floor.at + floor.high - SLAB;
      const make = (one, how = one.system.how, more = {}) => {
        const part = newPart({ sheet: one.sheet.sheet_id, layer: one.n, kind: one.about.kind, group: one.system.group, level: floor.level, how, color: one.system.color, title: one.about.name || one.system.title, length: 0, ...more });
        parts.push(part);
        return part;
      };
      building(floor, top, drawn, make);
      const things = drawn.flatMap((one) => one.things.map((t) => ({ ...t, group: one.system.group, one })));
      for (const one of drawn) {
        if (["pipe", "wire", "duct"].includes(one.system.how)) pipes(floor, top, one, things, make);
        else if (one.system.how === "flat") flat(floor, one, make);
      }
      for (const sheet of sheets) names.push(...namesOn(floor, sheet, lines[sheet.sheet_id]));
    }
    const totals = {};
    for (const p of parts) if (p.length) totals[p.kind] = (totals[p.kind] || 0) + p.length;
    return { floors, parts: parts.filter((p) => p.points.length), names, totals };
  }
  /** Words such as UP and DN beside stairs. */
  const waysUp = (sheet, words) => words.filter(([text]) => /^(up|dn|down|auf|ab|haut|bas|sube|baja)$/i.test(text.trim())).map(([text, x, y]) => ({ up: /^(up|auf|haut|sube)$/i.test(text.trim()), x: x * sheet.scale + sheet.dx, y: y * sheet.scale + sheet.dy }));
  /** In a PDF or an SVG nobody says what a symbol is: there a basin is a box and a circle. What touches is one thing, and the pipes that end at it go down to it. */
  function withFixtures(one) {
    if (one.about.kind !== "fixtures") return one;
    const [lines, things] = [[], [...one.things]];
    for (const unit of together(one.lines, 0.1)) { // the points of a PDF can lie some centimetres beside their place
      const box = boxOf(unit.flat());
      const wide = Math.max(box[2] - box[0], box[3] - box[1]);
      const [x, y] = middleOf(box);
      if (wide < 0.15 || wide > 2.5 || !unit.some(isClosed)) lines.push(...unit);
      else things.push({ name: "", title: PROBABLY.fixtures[0], height: PROBABLY.fixtures[1], x, y, lines: unit });
    }
    return { ...one, lines, things };
  }
  /** One layer with its lines and things where they are in the building. */
  function placed(one) {
    const { scale: s, dx, dy } = one.sheet;
    const move = (line) => { const out = new Array(line.length); for (let i = 0; i < line.length; i += 2) { out[i] = line[i] * s + dx; out[i + 1] = line[i + 1] * s + dy; } return out; };
    return { ...one, lines: one.raw.lines.map(move), things: one.raw.things.map((t) => ({ ...t, x: t.x * s + dx, y: t.y * s + dy, lines: (t.lines || []).map(move) })) };
  }

  function building(floor, top, drawn, make) {
    const of = (how) => drawn.filter((one) => one.system.how === how);
    const walls = of("wall");
    const bars = [];
    const all = [];
    for (const one of walls) {
      const part = make(one);
      const info = { what: "Wall", high: clear(floor) };
      const mine = barsOf(piecesOf(one.lines));
      bars.push(...mine);
      all.push(...one.lines, ...one.things.flatMap((t) => t.lines));
      for (const line of [...one.lines, ...one.things.flatMap((t) => t.lines)]) {
        owned(part, { ...info, long: lengthOf(line) }, () => {
          const { area, round } = isClosed(line) ? measured(line) : { area: Infinity, round: 1 };
          if (area / (round / 2) < THICKEST) prism(part, line, floor.at, top);
          else for (let i = 0; i + 3 < line.length; i += 2) upright(part, line[i], line[i + 1], line[i + 2], line[i + 3], floor.at, top);
        });
      }
      for (const b of mine) owned(part, { ...info, long: b.to - b.from, thick: b.thick }, () => { // the top between two faces, a hair lower than where the shape is closed anyway
        const [nx, ny] = [(-b.uy * b.thick) / 2, (b.ux * b.thick) / 2];
        quad(part, [b.ax + nx, top - 0.001, b.ay + ny], [b.bx + nx, top - 0.001, b.by + ny], [b.bx - nx, top - 0.001, b.by - ny], [b.ax - nx, top - 0.001, b.ay - ny]);
      });
    }
    const gaps = gapsOf(bars);
    const over = walls.length ? make(walls[0], "wall", { title: "Above and below windows and doors", fills: true }) : null;
    for (const one of of("glass")) {
      const glass = make(one);
      for (const unit of together([...one.lines, ...one.things.flatMap((t) => t.lines)])) {
        const box = boxOf(unit.flat());
        const [x, y] = middleOf(box);
        const pieces = piecesOf(unit).sort((a, b) => b.long - a.long);
        if (!pieces.length) continue;
        const { ux, uy } = pieces[0];
        let [low, high, left, right] = [Infinity, -Infinity, Infinity, -Infinity];
        for (const line of unit) for (let i = 0; i < line.length; i += 2) { const t = line[i] * ux + line[i + 1] * uy; const s = line[i + 1] * ux - line[i] * uy; low = Math.min(low, t); high = Math.max(high, t); left = Math.min(left, s); right = Math.max(right, s); }
        if (high - low < 0.25) continue;
        const info = { what: "Window", long: high - low, sill: { value: SILL, from: "assumed" }, head: { value: HEAD, from: "assumed" } };
        const off = (left + right) / 2;
        const place = (t) => [ux * t - uy * off, uy * t + ux * off];
        owned(glass, info, () => beam(glass, ...place(low), ...place(high), 0.03, floor.at + SILL, Math.min(top, floor.at + HEAD)));
        const gap = gaps.find((g) => { const at = inGap(g, x, y); return at.side < g.thick && at.t > 0 && at.t < at.long; });
        if (gap) gap.used = true;
        const thick = gap ? gap.thick : Math.min(THICKEST, Math.max(0.08, right - left));
        if (over) owned(over, { what: "Wall at a window", sill: { value: SILL, from: "assumed" }, head: { value: HEAD, from: "assumed" } }, () => { beam(over, ...place(low), ...place(high), thick, floor.at, floor.at + SILL); if (top > floor.at + HEAD) beam(over, ...place(low), ...place(high), thick, floor.at + HEAD, top); });
      }
    }
    for (const one of of("door")) {
      const part = make(one);
      for (const unit of together([...one.lines, ...one.things.flatMap((t) => t.lines)])) {
        const info = { what: "Door", high: { value: DOOR, from: "assumed" } };
        const box = boxOf(unit.flat());
        owned(part, info, () => {
          for (const line of unit) {
            if (line.length === 4 && lengthOf(line) > 0.4) beam(part, ...line, 0.04, floor.at, floor.at + DOOR);
            else if (isClosed(line) && measured(line).area / (measured(line).round / 2) < 0.12) prism(part, line, floor.at, floor.at + DOOR);
            else ribbon(part, line, floor.at + 0.012, 0.02);
          }
        });
        const wide = Math.max(box[2] - box[0], box[3] - box[1]);
        let best = null;
        for (const g of gaps) { // the door swings out of its wall, so its middle lies beside the gap
          const at = inGap(g, ...middleOf(box));
          if (!g.used && at.t > -0.1 && at.t < at.long + 0.1 && at.side < wide && at.long < 2.2 * wide && (!best || at.side < best.side)) best = { g, side: at.side };
        }
        if (best && over) { best.g.used = true; owned(over, { what: "Wall above a door", high: { value: DOOR, from: "assumed" } }, () => beam(over, best.g.ax, best.g.ay, best.g.bx, best.g.by, best.g.thick, floor.at + DOOR, top)); }
      }
    }
    const holes = [];
    for (const one of of("stairs")) {
      const part = make(one);
      const shapes = [...one.lines, ...one.things.flatMap((t) => t.lines)];
      const flights = flightsOf(shapes);
      for (const flight of flights) climb(floor, part, flight, one.ways, holes);
      owned(part, { what: "Stairs" }, () => shapes.forEach((line) => ribbon(part, line, floor.at + 0.014, 0.025)));
    }
    for (const one of of("column")) {
      const part = make(one);
      for (const line of [...one.lines, ...one.things.flatMap((t) => t.lines)]) owned(part, { what: "Column", high: clear(floor) }, () => (isClosed(line) ? prism(part, line, floor.at, top) : ribbon(part, line, floor.at + 0.012, 0.03)));
    }
    for (const one of of("furniture")) {
      const part = make(one);
      for (const line of [...one.lines, ...one.things.flatMap((t) => t.lines)]) owned(part, { what: "Furniture", high: { value: 0.75, from: "assumed" } }, () => (isClosed(line) && measured(line).area > 0.02 ? prism(part, line, floor.at, floor.at + 0.75) : ribbon(part, line, floor.at + 0.012, 0.02)));
    }
    if (!all.length) return;
    const around = ["glass", "door", "column"].flatMap(of).flatMap((one) => [...one.lines, ...one.things.flatMap((t) => t.lines)]);
    const box = boxOf(all.flat());
    if (!(box[2] - box[0] > 1 && box[3] - box[1] > 1)) return;
    const part = make(walls[0], "floor", { title: "Floor", color: "#cfd6dc" });
    const ground = plate([...all, ...around], box, holes);
    owned(part, { what: "Floor", thick: SLAB, assumed: true }, () => {
      for (const [x0, y0, x1, y1] of ground.rects) { quad(part, [x0, floor.at, y0], [x0, floor.at, y1], [x1, floor.at, y1], [x1, floor.at, y0]); quad(part, [x0, floor.at - SLAB, y0], [x1, floor.at - SLAB, y0], [x1, floor.at - SLAB, y1], [x0, floor.at - SLAB, y1]); }
      for (const e of ground.edges) upright(part, ...e, floor.at - SLAB, floor.at);
    });
  }
  function climb(floor, part, flight, words, holes) {
    const ends = [flight[0], flight[flight.length - 1]].map((p) => [(p.ax + p.bx) / 2, (p.ay + p.by) / 2]);
    let said = null;
    for (const w of words) for (const k of [0, 1]) { const d = far(w.x, w.y, ...ends[k]); if (d < 2.5 && (!said || d < said.d)) said = { d, k, up: w.up }; }
    if (said && !said.up) { // it comes from the floor below: a hole, and the steps are seen there
      holes.push(boxOf(flight.flatMap((p) => [p.ax, p.ay, p.bx, p.by])));
      return;
    }
    const steps = said?.k === 1 ? [...flight].reverse() : flight;
    const rise = floor.high / steps.length;
    owned(part, { what: "Stairs", steps: steps.length, from: said ? "drawing" : "assumed", high: { value: floor.high, from: floor.from } }, () => steps.forEach((p, i) => {
      const q = steps[i + 1] || { ax: 2 * p.ax - steps[i - 1].ax, ay: 2 * p.ay - steps[i - 1].ay, bx: 2 * p.bx - steps[i - 1].bx, by: 2 * p.by - steps[i - 1].by };
      const y = floor.at + rise * (i + 1);
      prism(part, [p.ax, p.ay, p.bx, p.by, q.bx, q.by, q.ax, q.ay, p.ax, p.ay], y - rise, y);
    }));
  }
  function ribbon(part, line, y, wide) {
    for (let i = 0; i + 3 < line.length; i += 2) {
      const [ax, ay, bx, by] = [line[i], line[i + 1], line[i + 2], line[i + 3]];
      const long = far(ax, ay, bx, by);
      if (long < 1e-4) continue;
      const [nx, ny] = [(-(by - ay) / long) * (wide / 2), ((bx - ax) / long) * (wide / 2)];
      quad(part, [ax + nx, y, ay + ny], [bx + nx, y, by + ny], [bx - nx, y, by - ny], [ax - nx, y, ay - ny]);
    }
  }
  function flat(floor, one, make) {
    const part = make(one);
    for (const line of one.lines) owned(part, { what: one.system.title }, () => ribbon(part, line, floor.at + 0.02, 0.04));
    for (const t of one.things) {
      const [low, high] = STANDS[t.title] || [0, 0.4];
      owned(part, { what: t.title || "Symbol", code: t.name, high: { value: high, from: "assumed" } }, () => t.lines.forEach((line) => (isClosed(line) ? prism(part, line, floor.at + low, floor.at + high) : ribbon(part, line, floor.at + high, 0.02))));
    }
  }

  function pipes(floor, top, one, things, make) {
    const { how } = one.system;
    const part = make(one);
    const layer = one.about;
    const numbers = one.lines.map((_, i) => i).filter((i) => lengthOf(one.lines[i]) > 0.001);
    const small = (i) => { const b = boxOf(one.lines[i]); return Math.max(b[2] - b[0], b[3] - b[1]) < SMALL; };
    const symbols = together(numbers.filter((i) => small(i) && isClosed(one.lines[i])).map((i) => one.lines[i]), 0.02).map((lines) => ({ lines, box: boxOf(lines.flat()) }));
    const runs = numbers.filter((i) => {
      if (small(i) && isClosed(one.lines[i])) return false;
      if (!small(i)) return true;
      const b = boxOf(one.lines[i]); // a cross in a circle belongs to the symbol
      const of = symbols.find((s) => b[0] >= s.box[0] - 0.02 && b[1] >= s.box[1] - 0.02 && b[2] <= s.box[2] + 0.02 && b[3] <= s.box[3] + 0.02);
      if (of) of.lines.push(one.lines[i]);
      return !of;
    });
    const lines = runs.map((i) => one.lines[i]);
    const said = runs.map((i) => one.raw.said[i] || {});
    const joints = jointsOf(lines);
    const net = netsOf(lines, joints);
    const inNet = new Map();
    said.forEach((s, i) => { const all = inNet.get(net[i]) || {}; for (const key of ["size", "height", "slope", "cable"]) if (s[key] !== undefined && all[key] === undefined) all[key] = s[key]; inNet.set(net[i], all); });
    const value = (i, key, usual) => {
      if (said[i][key] !== undefined) return { value: said[i][key], from: "drawing" };
      if (layer[key] !== undefined && layer[key] !== null) return { value: layer[key], from: "you" };
      if (inNet.get(net[i])[key] !== undefined) return { value: inNet.get(net[i])[key], from: "joined" };
      return { value: usual, from: "assumed" };
    };
    const usualHeight = one.system.under ? one.system.height : floor.high - SLAB + one.system.height;
    const mine = one.things.map((t) => ({ ...t, known: Boolean(t.title) }));
    for (const s of symbols) { // in a PDF nobody says what a symbol is
      const [title, height] = PROBABLY[layer.kind] || ["Symbol", undefined];
      const [x, y] = middleOf(s.box);
      if (height !== undefined) mine.push({ name: "", title, height, x, y, lines: s.lines, known: false });
      else owned(part, { what: "Symbol in the drawing" }, () => s.lines.forEach((line) => ribbon(part, line, floor.at + 0.02, 0.03)));
    }
    const drains = layer.kind === "drainage" || layer.kind === "rain";
    const outlets = drains ? things.filter((t) => t.outlet && t.group === "water") : [];
    const nets = [...new Set(net)].map((n) => {
      const which = lines.map((_, i) => i).filter((i) => net[i] === n);
      const nth = new Map(which.map((i, k) => [i, k]));
      const mine = which.map((i) => lines[i]);
      const ending = outlets.filter((o) => mine.some((line) => onLine(line, o.x, o.y).d < 0.45));
      const ways = drains ? waysOut(mine, ending.some((o) => !o.upright) ? ending.filter((o) => !o.upright) : ending, // into the manhole if there is one, otherwise down the stack
        joints.filter((one) => nth.has(one.i) && nth.has(one.j)).map((one) => ({ ...one, i: nth.get(one.i), j: nth.get(one.j) }))) : null;
      const longest = ways ? Math.max(0, ...which.flatMap((i, k) => [ways.at(k, 0), ways.at(k, lengthOf(lines[i]))])) : 0;
      return { which, ways, longest };
    });
    const levelAt = new Map(); // the height of every run at a place on it
    for (const { which, ways, longest } of nets) {
      which.forEach((i, k) => {
        const size = value(i, "size", one.system.size);
        const height = value(i, "height", usualHeight);
        const slope = drains ? value(i, "slope", DRAIN_SLOPE) : null;
        const true3d = one.raw.heights?.[runs[i]];
        const at = (t) => floor.at + (drains && !true3d ? height.value - (longest - ways.at(k, t)) / slope.value : height.value);
        const line = lines[i];
        const corners = [];
        let t = 0;
        for (let p = 0; p < line.length; p += 2) {
          if (p) t += far(line[p - 2], line[p - 1], line[p], line[p + 1]);
          corners.push([line[p], true3d ? floor.at + true3d[p / 2] : at(t), line[p + 1]]);
        }
        levelAt.set(i, { at: (s) => (true3d ? corners[0][1] : at(s)) });
        part.length += t;
        owned(part, { what: one.system.title, long: t, size, high: true3d ? { value: true3d[0], from: "drawing" } : height, ...(drains && !true3d ? { slope, outlet: ways.drawn } : {}), ...(inNet.get(net[i]).cable ? { cable: inNet.get(net[i]).cable } : {}), ...(said[i].text ? { said: said[i].text } : {}) },
          () => pipe(part, corners, size.value, how));
      });
    }
    const down = (t, x, y, goal, what) => { // from the pipe that ends here to the thing itself
      let best = null;
      lines.forEach((line, i) => { const on = onLine(line, x, y); if (on.d < 0.4 && (!best || on.d < best.on.d)) best = { on, i }; });
      if (!best) return false;
      const y0 = levelAt.get(best.i).at(best.on.t);
      const size = value(best.i, "size", one.system.size);
      if (size.from === "drawing") size.from = "joined"; // the words stand beside the other pipe
      if (Math.abs(y0 - goal) < 0.02) return true;
      part.length += Math.abs(y0 - goal);
      owned(part, { what: `${one.system.title}, ${goal < y0 ? "down" : "up"} to: ${what}`, long: Math.abs(y0 - goal), size, high: { value: tidy(goal - floor.at), from: "assumed" } }, () => pipe(part, [[best.on.x, y0, best.on.y], [best.on.x, goal, best.on.y]], size.value, how));
      return true;
    };
    const ceiling = top - 0.03;
    for (const t of mine) {
      const box = boxOf(t.lines.length ? t.lines.flat() : [t.x - 0.1, t.y - 0.1, t.x + 0.1, t.y + 0.1]);
      const [wide, deep] = [Math.min(1.5, Math.max(0.06, box[2] - box[0])), Math.min(1.5, Math.max(0.06, box[3] - box[1]))];
      const [x, y] = t.lines.length ? middleOf(box) : [t.x, t.y];
      const what = t.title || t.name || "Symbol";
      const info = { what: t.known ? what : `Symbol, probably: ${what}`, code: t.name };
      if (t.upright) {
        const written = said.reduce((v, s) => Math.max(v, s.size || 0), 0);
        const size = written || layer.size || one.system.size;
        const low = drains ? Math.min(floor.at - 0.2, ...lines.map((line, i) => { const on = onLine(line, t.x, t.y); return on.d < 0.4 ? levelAt.get(i).at(on.t) : Infinity; })) : floor.at - SLAB;
        part.length += floor.at + floor.high - low;
        owned(part, { ...info, long: floor.at + floor.high - low, size: { value: size, from: written ? "joined" : layer.size ? "you" : "assumed" } }, () => pipe(part, [[t.x, low, t.y], [t.x, floor.at + floor.high - SLAB, t.y]], size, how));
        continue;
      }
      if (t.outlet) { // a manhole goes down to the lowest pipe that ends in it
        const low = Math.min(floor.at + t.height, ...lines.map((line, i) => { const on = onLine(line, t.x, t.y); return on.d < 0.45 ? levelAt.get(i).at(on.t) - 0.15 : Infinity; }));
        owned(part, { ...info, high: { value: tidy(low - floor.at), from: "assumed" } }, () => block(part, x, y, wide, deep, low, floor.at + 0.02));
        continue;
      }
      const goal = t.height === null || t.height === undefined ? ceiling : floor.at + t.height;
      const tall = TALL[what] || 0.12;
      if (STANDS[what]) owned(part, info, () => block(part, x, y, wide, deep, floor.at + STANDS[what][0], floor.at + STANDS[what][1]));
      else owned(part, { ...info, high: { value: tidy(goal - floor.at), from: "assumed" } }, () => block(part, x, y, wide, deep, goal - tall / 2, goal + tall / 2));
      down(t, t.x, t.y, goal, what.toLowerCase());
    }
    if (one.system.group === "water") for (const t of things) if (t.one !== one && !t.upright && !t.outlet && t.title && t.height !== null && t.one.system.group === "water" && t.one.system.how === "flat") {
      lines.forEach((line, i) => { // the pipes that end at a basin or a toilet, and not in another pipe
        for (const at of [0, line.length - 2]) {
          if (joints.some((one) => one.j === i && (one.s > 0) === (at > 0))) continue;
          const box = boxOf(t.lines.length ? t.lines.flat() : [t.x, t.y, t.x, t.y]);
          if (line[at] > box[0] - 0.15 && line[at] < box[2] + 0.15 && line[at + 1] > box[1] - 0.15 && line[at + 1] < box[3] + 0.15 && levelAt.has(i)) { down(t, line[at], line[at + 1], floor.at + (drains ? Math.min(t.height, 0.45) : t.height), t.title.toLowerCase()); return; }
        }
      });
    }
  }

  function namesOn(floor, sheet, raw) {
    if (sheet.layers.some((one) => one.again) || !sheet.walls) return [];
    const used = new Set(raw.layers.flatMap((one) => Object.values(one.said || {}).map((s) => s.text)));
    const [x0, y0, x1, y1] = sheet.walls;
    const found = raw.words.filter(([text, x, y, high]) => x > x0 && x < x1 && y > y0 && y < y1 && high * sheet.scale > 0.14 && text.length < 40 && /[a-z\u00c0-\uffff]/i.test(text) && !used.has(text) && !/^(up|dn|down)$/i.test(text)).map(([text, x, y, high]) => ({ text, x, y, high }));
    const out = [];
    for (const w of found.sort((a, b) => a.y - b.y)) { // a number above or below a name is one label
      const mate = out.find((o) => near(o.x, w.x, 1.2) && Math.abs(w.y - o.last) < 2.2 * w.high);
      if (mate) { mate.lines.push(w.text); mate.last = w.y; } else out.push({ x: w.x, y: w.y, last: w.y, lines: [w.text] });
    }
    return out.map((o) => ({ level: floor.level, text: o.lines.slice(0, 3), x: o.x * sheet.scale + sheet.dx, z: ((o.y + o.last) / 2) * sheet.scale + sheet.dy, y: floor.at + 0.05 }));
  }

  return { raise, triangles, barsOf, piecesOf, gapsOf, plate, flightsOf, waysOut, floorsOf, nameOfFloor, newPart, prism, pipe, isClosed, SLAB };
})();
