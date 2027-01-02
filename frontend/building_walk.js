/*
 * Walking in the detailed 3D view: where somebody can go on a floor, around the furniture and through the doors, how high a step of the
 * stairs is, and the way from one place to another, also on another floor. Only numbers in and out: nothing here draws, so it is tested
 * without a browser. Metres, as in building_shapes.js.
 */
const buildingWalk = (() => {
  const { WALKS, THICK, holds, isAlong, stepsOf } = buildingShapes;
  const CELL = 0.15;
  const BODY = 0.21; // nobody comes closer to a wall
  const ELBOW = 0.1; // and to a table
  const [FREE, THING, WALL] = [0, 1, 2];
  const MOST = 1.1; // what begins higher than this is over somebody's hands

  // ---- stairs --------------------------------------------------------------------------------
  /** The stairs of a part: its frame with u along the door side and v away from it, and back again from x and y. */
  function climb(p, storey) {
    const { frame, landing, steps } = stepsOf(p, storey);
    const [[ox, oy], [ax, ay], [bx, by]] = [frame.at(0, 0), frame.at(1, 0), frame.at(0, 1)];
    const uv = (x, y) => [(x - ox) * (ax - ox) + (y - oy) * (ay - oy), (x - ox) * (bx - ox) + (y - oy) * (by - oy)];
    const straight = !steps.some((s) => s.landing);
    return { ...frame, landing, straight, uv, storey, shaft: p.shaft || p.id, part: p };
  }
  /**
   * How high over (or, going down, below) the floor somebody stands at this place of the stairs. One flight goes up on the one side to a landing in
   * the middle, the other one comes back over it. The lower half belongs to this floor, the upper half to the next one, which looks down on it.
   */
  function heightOn(c, x, y) {
    const [u, v] = c.uv(x, y);
    if (v <= c.landing) return 0;
    if (c.straight) return Math.min(1, (v - c.landing) / (c.deep - c.landing - 0.25)) * c.storey;
    const share = Math.min(1, (v - c.landing) / (c.deep - 2 * c.landing));
    return ((u < c.wide / 2 ? 1 : -1) * share * c.storey) / 2;
  }

  // ---- one floor ---------------------------------------------------------------------------------
  /**
   * `parts` and `walls` of one floor, `things` as from buildingFurniture.furnish() with their `high` over the floor, `boxes` as there, `printOf(name)` which points
   * of the floor a thing covers. `up`, `down`: whether there is a floor above and below.
   */
  function floorOf({ parts, walls, things = [], boxes = [], printOf = () => [], storey, up, down }) {
    const [x0, y0] = [Math.min(...parts.map((p) => p.x)) - 0.5, Math.min(...parts.map((p) => p.y)) - 0.5];
    const wide = Math.ceil((Math.max(...parts.map((p) => p.x + p.w)) + 0.5 - x0) / CELL);
    const deep = Math.ceil((Math.max(...parts.map((p) => p.y + p.d)) + 0.5 - y0) / CELL);
    const cells = new Uint8Array(wide * deep).fill(WALL);
    const col = (x) => Math.floor((x - x0) / CELL);
    const row = (y) => Math.floor((y - y0) / CELL);
    const middle = (n) => [x0 + ((n % wide) + 0.5) * CELL, y0 + (Math.floor(n / wide) + 0.5) * CELL];
    const each = (ax, ay, bx, by, does) => { for (let r = Math.max(0, row(ay)); r <= Math.min(deep - 1, row(by)); r += 1) for (let c = Math.max(0, col(ax)); c <= Math.min(wide - 1, col(bx)); c += 1) does(r * wide + c, x0 + (c + 0.5) * CELL, y0 + (r + 0.5) * CELL); };
    for (const p of parts) each(p.x, p.y, p.x + p.w, p.y + p.d, (n, x, y) => { if (holds(p, x, y)) cells[n] = FREE; });
    // a plan that was read from a drawing has gaps between its rooms
    const within = (x, y) => parts.some((p) => holds(p, x, y));
    for (let n = 0; n < cells.length; n += 1) if (cells[n] === WALL) { const [x, y] = middle(n); if ([[0.4, 0], [0, 0.4]].some(([a, b]) => within(x - a, y - b) && within(x + a, y + b))) cells[n] = FREE; }
    // walls, with their doors left open
    const doors = [];
    for (const w of walls) {
      const reach = BODY + (w.side ? 0 : THICK.inside / 2);
      const open = w.openings.filter((o) => o.kind === "door" && o.style !== "entrance");
      for (const o of open) doors.push({ along: w.along, at: w.at, from: o.from, to: o.to, style: o.style, room: o.room });
      let t = w.from;
      for (const [a, b] of [...open.map((o) => [o.from + 0.04, o.to - 0.04]), [w.to, w.to]]) {
        const [from, to] = [t, a];
        t = b;
        if (to - from < 0.01) continue;
        const [ax, ay, bx, by] = w.along ? [from - reach, w.at - reach, to + reach, w.at + reach] : [w.at - reach, from - reach, w.at + reach, to + reach];
        each(ax, ay, bx, by, (n, x, y) => { const [l, c] = w.along ? [x, y - w.at] : [y, x - w.at]; if (Math.hypot(Math.max(from - l, 0, l - to), c) < reach) cells[n] = WALL; });
      }
    }
    // stairs: a rail between the flights, and no way where there is no floor above or below
    const climbs = new Map();
    for (const p of parts) if (p.kind === "stairs") {
      const c = climb(p, storey);
      climbs.set(p.id, c);
      each(p.x, p.y, p.x + p.w, p.y + p.d, (n, x, y) => {
        const [u, v] = c.uv(x, y);
        if (v < c.landing - 0.05 || cells[n] === WALL) return;
        if (c.straight) { if (!up) cells[n] = WALL; return; }
        const goesUp = u < c.wide / 2;
        if (v > c.deep - c.landing) { if (!up && !down) cells[n] = WALL; } // the landing in the middle belongs to both floors
        else if (!(goesUp ? up : down)) cells[n] = WALL;
        else if (Math.abs(u - c.wide / 2) < 0.24) cells[n] = WALL;
      });
    }
    // furniture
    const put = (x, y) => each(x - ELBOW, y - ELBOW, x + ELBOW, y + ELBOW, (n) => { if (cells[n] === FREE) cells[n] = THING; });
    for (const t of things) {
      if ((t.high || 0) > MOST) continue;
      const [s, c] = [Math.sin(t.turn), Math.cos(t.turn)];
      for (const q of printOf(t.name)) if (q.dark > 0.03) { const [u, v] = [q.x * (t.size || 1) * (t.stretch?.[0] || 1), q.y * (t.size || 1) * (t.stretch?.[2] || 1)]; put(t.x + u * c + v * s, t.y + v * c - u * s); }
    }
    for (const [ax, low, ay, bx, high, by] of boxes) if (low < MOST && high > 0.25) each(ax - ELBOW, ay - ELBOW, bx + ELBOW, by + ELBOW, (n) => { if (cells[n] === FREE) cells[n] = THING; });
    const cellAt = (x, y) => { const [c, r] = [col(x), row(y)]; return c < 0 || r < 0 || c >= wide || r >= deep ? -1 : r * wide + c; };
    const what = (x, y) => { const n = cellAt(x, y); return n < 0 ? WALL : cells[n]; };
    const partAt = (x, y) => parts.find((p) => holds(p, x, y));
    return { parts, cells, wide, deep, middle, cellAt, what, doors, climbs, partAt, heightAt: (x, y) => { const p = partAt(x, y); return p && climbs.has(p.id) ? heightOn(climbs.get(p.id), x, y) : 0; } };
  }

  // ---- one step -----------------------------------------------------------------------------------
  /**
   * From here by dx and dy, as far as it goes: along a wall if somebody walks against it. Who stands in the furniture (because they were put there) can always
   * get out. `isShut(door)`: a door that is closed.
   */
  function step(floor, [x, y], [dx, dy], isShut = () => false) {
    const count = Math.max(1, Math.ceil(Math.hypot(dx, dy) / (CELL * 0.6)));
    const shut = floor.doors.filter(isShut);
    const may = (ax, ay, bx, by) => {
      const [is, was] = [floor.what(bx, by), floor.what(ax, ay)];
      if (is === WALL ? was !== WALL || !floor.partAt(bx, by) : is === THING && was === FREE) return false;
      return !shut.some((d) => { const [a1, a2, t] = d.along ? [ay, by, bx] : [ax, bx, by]; const side = a1 > d.at ? 1 : -1; return t > d.from - 0.1 && t < d.to + 0.1 && (a2 - d.at) * side < 0.3 && Math.abs(a2 - d.at) <= Math.abs(a1 - d.at) && Math.abs(a1 - d.at) < 1; });
    };
    for (let n = 0; n < count; n += 1) {
      const [sx, sy] = [dx / count, dy / count];
      if (may(x, y, x + sx, y + sy)) [x, y] = [x + sx, y + sy];
      else if (may(x, y, x + sx, y)) x += sx;
      else if (may(x, y, x, y + sy)) y += sy;
      else break;
    }
    return [x, y];
  }
  /** The same stairs on another floor. */
  const sameStairs = (floor, p) => floor.parts.find((o) => o.kind === p.kind && (p.shaft ? o.shaft === p.shaft : Math.abs(o.x - p.x) + Math.abs(o.y - p.y) < 0.6));
  /**
   * Where somebody is after this step on floor `f`: {floor, x, y, turn}. On the landing in the middle of the stairs one goes from one floor to the next. If the
   * door of the stairs is on another side there, the flights lie another way round, and `turn` says by how much.
   */
  function after(floors, f, [ax, ay], [bx, by]) {
    const stay = { floor: f, x: bx, y: by, turn: 0 };
    const p = floors(f).partAt(bx, by);
    const c = p && floors(f).climbs.get(p.id);
    if (!c || c.straight) return stay;
    const [[u1], [u2, v2]] = [c.uv(ax, ay), c.uv(bx, by)];
    const half = c.wide / 2;
    if (v2 < c.deep - c.landing - 0.3 || (u1 < half) === (u2 < half)) return stay;
    const next = f + (u2 < half ? -1 : 1);
    const there = floors(next);
    const q = there && sameStairs(there, p);
    const o = q && there.climbs.get(q.id);
    if (!o || o.straight) return { ...stay, x: ax, y: ay };
    const [x, y] = o.at((u2 / c.wide) * o.wide, o.deep - ((c.deep - v2) / c.landing) * o.landing);
    return { floor: next, x, y, turn: o.turn("front") - c.turn("front") };
  }

  // ---- the way on one floor ----------------------------------------------------------------------------
  /** The nearest place where somebody can stand. */
  function nearest(floor, x, y, most = 3) {
    if (floor.what(x, y) === FREE) return [x, y];
    const room = floor.partAt(x, y);
    let best = null;
    for (let r = CELL; r <= most && !best; r += CELL) for (let a = 0; a < 24; a += 1) {
      const [px, py] = [x + Math.cos((a * Math.PI) / 12) * r, y + Math.sin((a * Math.PI) / 12) * r];
      if (floor.what(px, py) === FREE && (!room || holds(room, px, py))) { best = [px, py]; break; }
    }
    return best;
  }
  const clear = (floor, [ax, ay], [bx, by], worst) => { const count = Math.ceil(Math.hypot(bx - ax, by - ay) / (CELL * 0.45)); for (let n = 1; n < count; n += 1) if (floor.what(ax + ((bx - ax) * n) / count, ay + ((by - ay) * n) / count) > worst) return false; return true; };
  /** Points from one place to another on this floor, around the furniture where there is a way, or null. */
  function pathOn(floor, [ax, ay], [bx, by]) {
    const [a, b] = [floor.cellAt(ax, ay), floor.cellAt(bx, by)];
    if (a < 0 || b < 0 || floor.cells[b] === WALL) return null;
    const { cells, wide } = floor;
    const cost = new Float32Array(cells.length).fill(Infinity);
    const from = new Int32Array(cells.length).fill(-1);
    const [goalC, goalR] = [b % wide, Math.floor(b / wide)];
    const left = (n) => { const [c, r] = [Math.abs((n % wide) - goalC), Math.abs(Math.floor(n / wide) - goalR)]; return Math.max(c, r) + 0.414 * Math.min(c, r); };
    const [heap, rank] = [[], []];
    const push = (n, k) => { let i = heap.length; heap.push(n); rank.push(k); while (i) { const up = (i - 1) >> 1; if (rank[up] <= k) break; [heap[i], rank[i]] = [heap[up], rank[up]]; i = up; } [heap[i], rank[i]] = [n, k]; };
    const pop = () => {
      const top = heap[0];
      const [n, k] = [heap.pop(), rank.pop()];
      if (heap.length) { let i = 0; for (;;) { let c = 2 * i + 1; if (c >= heap.length) break; if (c + 1 < heap.length && rank[c + 1] < rank[c]) c += 1; if (rank[c] >= k) break; [heap[i], rank[i]] = [heap[c], rank[c]]; i = c; } [heap[i], rank[i]] = [n, k]; }
      return top;
    };
    cost[a] = 0;
    push(a, left(a));
    const done = new Uint8Array(cells.length);
    while (heap.length) {
      const n = pop();
      if (n === b) break;
      if (done[n]) continue;
      done[n] = 1;
      for (const [d, long] of [[1, 1], [-1, 1], [wide, 1], [-wide, 1], [wide + 1, 1.414], [wide - 1, 1.414], [1 - wide, 1.414], [-wide - 1, 1.414]]) {
        const m = n + d;
        if (m < 0 || m >= cells.length || done[m] || (cells[m] === WALL && cells[n] !== WALL)) continue;
        if (long > 1 && (cells[n + (d > 0 ? wide : -wide)] === WALL || cells[n + (d === wide + 1 || d === 1 - wide ? 1 : -1)] === WALL) && cells[n] !== WALL) continue; // not across a corner
        const k = cost[n] + long * (cells[m] === FREE ? 1 : cells[m] === THING ? 14 : 30);
        if (k < cost[m]) { cost[m] = k; from[m] = n; push(m, k + left(m)); }
      }
    }
    if (a !== b && from[b] < 0) return null;
    const line = [[bx, by]];
    for (let n = from[b]; n >= 0 && n !== a; n = from[n]) line.push(floor.middle(n));
    line.push([ax, ay]);
    line.reverse();
    const worst = line.some(([x, y]) => floor.what(x, y) === THING) ? THING : FREE;
    const short = [line[0]]; // without the corners that nobody would walk
    for (let n = 0; n < line.length - 1;) { let m = line.length - 1; while (m > n + 1 && !clear(floor, line[n], line[m], worst)) m = n + Math.max(1, Math.floor((m - n) / 2) + ((m - n) > 8 ? 0 : (m - n) % 2 ? 0 : -1)); short.push(line[m]); n = m; }
    return short;
  }
  const lengthOf = (points) => points.slice(1).reduce((sum, [x, y], n) => sum + Math.hypot(x - points[n][0], y - points[n][1]), 0);

  // ---- the way through the building ------------------------------------------------------------------------
  /** Where somebody stands who has just come out of the lift, or is about to go in: in front of its door, and in it. */
  function atDoor(p, away) {
    const door = p.doors[0];
    if (!door) return [p.x + p.w / 2, p.y + p.d / 2];
    const along = isAlong(door.side);
    const line = along ? p.y + (door.side === "S" ? p.d : 0) : p.x + (door.side === "E" ? p.w : 0);
    const t = (along ? p.x : p.y) + door.at + door.w / 2;
    const c = line + (door.side === "S" || door.side === "E" ? 1 : -1) * away;
    return along ? [t, c] : [c, t];
  }
  /** The places one goes over from the landing on this floor (`c`, its stairs) to the one above (`k` 1) or below (-1), where the same stairs are `o`. With `jump`, where there is no walking. */
  function flight(c, o, k) {
    const at = (s, u, v) => { const [x, y] = s.at(u, v); return { x, y }; };
    if (c.straight || o.straight) return [at(c, c.wide / 2, c.landing / 2), ...(k > 0 && c.straight ? [at(c, c.wide / 2, c.deep - 0.35)] : []), { ...at(o, o.wide / 2, o.landing / 2), jump: k }];
    const share = k > 0 ? [0.25, 0.75] : [0.75, 0.25];
    const back = (s) => s.deep - s.landing / 2;
    return [at(c, share[0] * c.wide, c.landing * 0.55), at(c, share[0] * c.wide, back(c)), at(c, (0.5 + k * 0.02) * c.wide, back(c)), at(o, share[1] * o.wide, back(o)), at(o, share[1] * o.wide, o.landing * 0.55)];
  }
  /**
   * From {floor, x, y} to {floor, x, y}: a list of places to walk to, one after the other. On the stairs the floor changes by itself (after); a place with
   * `lift` is the ride to that floor, one with `jump` is reached at once. `floors(f)` gives floorOf() for a floor. null: there is no way.
   */
  function wayTo(floors, start, goal, { stepFree = false } = {}) {
    const points = (path) => path.slice(1).map(([x, y]) => ({ x, y }));
    const here = floors(start.floor);
    if (start.floor === goal.floor) { const path = pathOn(here, [start.x, start.y], [goal.x, goal.y]); return path && points(path); }
    const there = floors(goal.floor);
    let best = null;
    for (const p of here.parts) {
      if (p.kind !== "lift" && (p.kind !== "stairs" || stepFree)) continue;
      const q = sameStairs(there, p);
      if (!q || !p.doors.length || !q.doors.length) continue;
      const k = Math.sign(goal.floor - start.floor);
      const levels = Array.from({ length: Math.abs(goal.floor - start.floor) }, (_, n) => start.floor + n * k);
      const isLift = p.kind === "lift";
      const [into, out] = isLift ? [atDoor(p, -Math.min(0.9, (isAlong(p.doors[0].side) ? p.d : p.w) / 2)), atDoor(q, -Math.min(0.9, (isAlong(q.doors[0].side) ? q.d : q.w) / 2))] : [null, null];
      const ride = isLift ? [{ x: into[0], y: into[1], lift: goal.floor }] : levels.flatMap((f) => {
        const [s, o] = [f, f + k].map((n) => { const e = sameStairs(floors(n), p); return e && floors(n).climbs.get(e.id); });
        return s && o ? flight(s, o, k) : [null];
      });
      if (ride.includes(null)) continue;
      const first = ride[0];
      const last = isLift ? { x: out[0], y: out[1] } : ride[ride.length - 1];
      const to = pathOn(here, [start.x, start.y], [first.x, first.y]);
      const from = to && pathOn(there, [last.x, last.y], [goal.x, goal.y]);
      if (!from) continue;
      const long = lengthOf(to) + lengthOf(from) + (isLift ? 24 + levels.length * 3 : levels.length * 16);
      if (!best || long < best.long) best = { long, way: [...points(to), ...(isLift ? ride : ride.slice(1)), ...points(from)] };
    }
    return best && best.way;
  }

  return { CELL, FREE, THING, WALL, WALKS, climb, heightOn, floorOf, step, after, nearest, pathOn, lengthOf, atDoor, flight, wayTo };
})();
