/*
 * From the plan of a building (rectangles with doors, backend/plan_geometry.py) to what a detailed 3D view needs: walls with their
 * openings, windows, stairs and corners of rooms. Only numbers in and out: nothing here draws, so it is tested without a browser.
 * Metres; x goes to the right and y down, as on the plan. Heights are above the floor.
 *
 * Rooms, doors, stairs, lifts and all sizes come from the plan. Windows are NOT in the plan: windowsOf() makes them up.
 */
const buildingShapes = (() => {
  const WALKS = ["corridor", "lobby"];
  const SLAB = 0.3; // of a storey, the ceiling
  const THICK = { outside: 0.28, inside: 0.14 };
  const DOOR_HIGH = 2.1;
  const NEAR = 0.45; // walls of a plan that was read from a drawing have a gap between the rooms
  const OUT = { N: -1, W: -1, S: 1, E: 1 };
  const isAlong = (side) => side === "N" || side === "S"; // the wall goes along x
  const round = (n) => Math.round(n * 1000) / 1000;

  // ---- windows, made up --------------------------------------------------------------
  const USUAL = { sill: 0.9, head: 2.5, wide: 1.8, apart: 0.7 };
  const LARGE = { sill: 0.3, head: 2.6, wide: 2.2, apart: 0.35 };
  const HIGH = { sill: 2.15, head: 2.95, wide: 1.8, apart: 0.8 };
  const WINDOWS = { library: LARGE, canteen: LARGE, lobby: LARGE, corridor: { ...LARGE, wide: 1.6 }, sports_court: HIGH, auditorium: HIGH, gym: LARGE, washroom: { sill: 1.7, head: 2.4, wide: 0.9, apart: 0.8 },
    stairs: { sill: 0.9, head: 2.7, wide: 1.0, apart: 9 }, hostel_room: { ...USUAL, wide: 1.5 }, guest_room: { ...USUAL, wide: 1.5 }, office: { ...USUAL, wide: 1.5 }, lift: null, storage_room: null, electrical_room: null, server_room: null };
  /** Where the windows of one outer wall are: as many as fit, in the middle of what the doors leave free. */
  function windowsOf(kind, from, to, doors, high) {
    const is = kind in WINDOWS ? WINDOWS[kind] : USUAL;
    if (!is) return [];
    const head = Math.min(is.head, high - 0.25);
    if (head - is.sill < 0.4) return [];
    const found = [];
    let start = from + 0.35;
    for (const [a, b] of [...doors.map((d) => [d.from - 0.3, d.to + 0.3]).sort((p, q) => p[0] - q[0]), [to - 0.35, to]]) {
      const free = a - start;
      const count = Math.max(Math.floor((free + is.apart) / (is.wide + is.apart)), free >= 0.8 ? 1 : 0);
      const wide = Math.min(is.wide, free);
      const first = start + (free - count * wide - (count - 1) * is.apart) / 2;
      for (let n = 0; n < count; n += 1) found.push({ kind: "window", from: round(first + n * (wide + is.apart)), to: round(first + n * (wide + is.apart) + wide), low: is.sill, high: head });
      start = Math.max(start, b);
    }
    return found;
  }

  const [RAIL, POST, BEAM] = [0.95, 0.24, 0.25]; // of a verandah: how high its railing is, how wide a post, and what carries its roof
  /** The open places between the posts of a verandah, beside the way in. */
  function railing(wall, high) {
    const found = [];
    let start = wall.from + POST;
    for (const [a, b] of [...wall.openings.map((d) => [d.from - POST, d.to + POST]).sort((p, q) => p[0] - q[0]), [wall.to - POST, wall.to]]) {
      const count = Math.max(1, Math.round((a - start) / 3.2));
      const wide = (a - start - (count - 1) * POST) / count;
      if (wide > 0.3) for (let n = 0; n < count; n += 1) found.push({ kind: "window", open: true, from: round(start + n * (wide + POST)), to: round(start + n * (wide + POST) + wide), low: RAIL, high: high - BEAM });
      start = Math.max(start, b);
    }
    return found;
  }

  // ---- one floor ------------------------------------------------------------------------
  const edgeOf = (p, side) => (isAlong(side) ? { at: p.y + (side === "S" ? p.d : 0), from: p.x, to: p.x + p.w } : { at: p.x + (side === "E" ? p.w : 0), from: p.y, to: p.y + p.d });
  const holds = (p, x, y) => x > p.x && x < p.x + p.w && y > p.y && y < p.y + p.d;

  /** Which points are outside of the building: not a shaft or a gap that has rooms all around it. */
  function openAir(parts) {
    const CELL = 0.5;
    const [left, top] = [Math.min(...parts.map((p) => p.x)) - 2, Math.min(...parts.map((p) => p.y)) - 2];
    const wide = Math.ceil((Math.max(...parts.map((p) => p.x + p.w)) + 2 - left) / CELL);
    const deep = Math.ceil((Math.max(...parts.map((p) => p.y + p.d)) + 2 - top) / CELL);
    const cells = new Uint8Array(wide * deep); // 1: a room, 2: outside
    for (const p of parts) {
      for (let r = Math.floor((p.y - top) / CELL); r < Math.ceil((p.y + p.d - top) / CELL); r += 1) cells.fill(1, r * wide + Math.floor((p.x - left) / CELL), r * wide + Math.ceil((p.x + p.w - left) / CELL));
    }
    const todo = [0];
    cells[0] = 2;
    while (todo.length) {
      const n = todo.pop();
      const c = n % wide;
      for (const [next, there] of [[n - 1, c > 0], [n + 1, c < wide - 1], [n - wide, n >= wide], [n + wide, n < wide * (deep - 1)]]) if (there && !cells[next]) { cells[next] = 2; todo.push(next); }
    }
    return (x, y) => {
      const [c, r] = [Math.floor((x - left) / CELL), Math.floor((y - top) / CELL)];
      return c < 0 || r < 0 || c >= wide || r >= deep || cells[r * wide + c] === 2;
    };
  }

  const BOARD = ["classroom", "exam_hall", "computer_lab", "wet_lab", "lecture_hall", "auditorium", "seminar_room", "boardroom"]; // no window behind it
  /** The side of a room where its board or stage is: beside the door, so that one comes in at the front. */
  function frontOf(p) {
    const door = p.doors.find((d) => !d.out) || p.doors[0];
    if (!door) return p.w >= p.d ? "W" : "N";
    const [along, across] = isAlong(door.side) ? [p.w, p.d] : [p.d, p.w];
    if (along < 5.5 && across > along) return { N: "S", S: "N", W: "E", E: "W" }[door.side];
    const first = door.at + door.w / 2 < along / 2;
    return isAlong(door.side) ? (first ? "W" : "E") : first ? "N" : "S";
  }

  /**
   * The walls of one floor: {along: it goes along x, at, from, to, side: where the outside is or "", a, b: the rooms on its two sides, openings}.
   * a is the room above it or on its left. Between two corridors there is no wall, nor where the plan says that a side is `open`.
   * Around a verandah or a balcony (`air`) a railing stands between posts, and nothing is in the openings above it.
   */
  function wallsOf(parts, high) {
    if (!parts.length) return [];
    const walls = [];
    const outside = openAir(parts);
    parts.forEach((p, i) => {
      for (const side of "NSWE") {
        const { at, from, to } = edgeOf(p, side);
        const along = isAlong(side);
        const cuts = new Set([from, to]);
        for (const q of parts) {
          const [near, far, a, b] = along ? [q.y, q.y + q.d, q.x, q.x + q.w] : [q.x, q.x + q.w, q.y, q.y + q.d];
          if (q === p || at < near - NEAR || at > far + NEAR) continue;
          for (const cut of [a, b]) if (cut > from + 0.05 && cut < to - 0.05) cuts.add(cut);
        }
        const steps = [...cuts].sort((a, b) => a - b).filter((cut, n, all) => !n || cut - all[n - 1] > 0.02);
        let last = null;
        for (let n = 0; n + 1 < steps.length; n += 1) {
          const [a, b] = [steps[n], steps[n + 1]];
          const point = (away) => (along ? [(a + b) / 2, at + OUT[side] * away] : [at + OUT[side] * away, (a + b) / 2]);
          const j = [0.06, 0.2, NEAR - 0.05].map((away) => parts.findIndex((q, k) => k !== i && holds(q, ...point(away)))).find((k) => k >= 0) ?? -1;
          const q = parts[j];
          if (q && (j < i || (WALKS.includes(p.kind) && WALKS.includes(q.kind)))) { last = null; continue; }
          let line = at;
          if (q) {
            const theirs = edgeOf(q, { N: "S", S: "N", W: "E", E: "W" }[side]).at;
            if (Math.abs(theirs - at) < NEAR) line = (at + theirs) / 2;
          }
          if (last && last.other === q && Math.abs(last.at - line) < 0.01) { last.to = b; continue; }
          const first = OUT[side] < 0; // the other room, or the outside, is above it or on its left
          last = { along, at: round(line), from: a, to: b, side: q ? "" : side, a: first ? q || null : p, b: first ? p : q || null, other: q, openings: [] };
          walls.push(last);
        }
      }
    });
    for (const p of parts) for (const door of p.doors) if (door.open) {
      const { at, from } = edgeOf(p, door.side);
      const [a, b] = [from + door.at, from + door.at + door.w];
      for (const wall of walls.filter((w) => w.along === isAlong(door.side) && Math.abs(w.at - at) <= NEAR && !w.side)) {
        const left = [[wall.from, Math.min(wall.to, a)], [Math.max(wall.from, b), wall.to]].filter(([start, end]) => end - start > 0.1);
        walls.splice(walls.indexOf(wall), 1, ...left.map(([start, end]) => ({ ...wall, from: start, to: end, openings: [] })));
      }
    }
    for (const p of parts) {
      for (const door of p.doors) {
        if (door.open && !door.out) continue;
        const { at, from } = edgeOf(p, door.side);
        const [a, b] = [from + door.at, from + door.at + door.w];
        for (const wall of walls) {
          if (wall.along !== isAlong(door.side) || Math.abs(wall.at - at) > NEAR) continue;
          const [start, end] = [Math.max(a, wall.from + 0.04), Math.min(b, wall.to - 0.04)];
          if (end - start < Math.min(0.5, door.w / 2) || wall.openings.some((o) => o.from < end && o.to > start)) continue;
          const style = door.out ? "entrance" : p.kind === "lift" ? "lift" : p.kind === "stairs" ? "stairs" : "room";
          wall.openings.push({ kind: "door", style, from: round(start), to: round(end), low: 0, high: door.out ? 2.4 : DOOR_HIGH, room: p.id, into: wall.b === p ? 1 : -1, ...(p.air && door.out ? { open: true, high: high - BEAM } : {}) });
        }
      }
    }
    for (const wall of walls) {
      const { side } = wall;
      if (side) {
        const p = wall.a || wall.b;
        const middle = (wall.from + wall.to) / 2;
        const air = (from, away) => (wall.along ? outside(from, wall.at + OUT[side] * away) : outside(wall.at + OUT[side] * away, from));
        wall.air = [0.3, 0.9, 1.5].every((away) => air(middle, away));
        const step = OUT[side] * 0.15;
        const free = (t, away) => !parts.some((q) => (wall.along ? holds(q, t, wall.at + away) : holds(q, wall.at + away, t)));
        wall.corner = [free(wall.from - 0.15, step) && free(wall.from - 0.15, -step), free(wall.to + 0.15, step) && free(wall.to + 0.15, -step)]; // it goes around the corner there
        if (p.air) wall.openings.push(...railing(wall, high));
        else if (wall.air && !(BOARD.includes(p.kind) && frontOf(p) === side)) wall.openings.push(...windowsOf(p.kind, wall.from, wall.to, wall.openings, high));
      }
      wall.openings.sort((a, b) => a.from - b.from);
      delete wall.other;
    }
    return walls;
  }

  // ---- a room as seen from its front ---------------------------------------------------------
  /** u goes along the front wall, v away from it: {wide, deep, at(u, v): [x, y], turn(to): the angle for something that looks "front", "back", "left" or "right"}. */
  function frameOf(p, side) {
    const [x, y, U, V] = { N: [p.x, p.y, [1, 0], [0, 1]], S: [p.x, p.y + p.d, [1, 0], [0, -1]], W: [p.x, p.y, [0, 1], [1, 0]], E: [p.x + p.w, p.y, [0, 1], [-1, 0]] }[side];
    const ways = { front: [-V[0], -V[1]], back: V, left: [-U[0], -U[1]], right: U };
    return { wide: isAlong(side) ? p.w : p.d, deep: isAlong(side) ? p.d : p.w, at: (u, v) => [x + U[0] * u + V[0] * v, y + U[1] * u + V[1] * v], turn: (to) => Math.atan2(-ways[to][0], -ways[to][1]) };
  }

  /**
   * The steps between this floor and the next one, as boxes in the frame of the door side: {u0, u1, v0, v1, top}. Two flights with a landing,
   * or a straight one in a narrow shaft. How the flights lie is made up; the plan only knows the shaft.
   */
  function stepsOf(p, storey) {
    const side = p.doors[0]?.side || (p.d >= p.w ? "S" : "W");
    const frame = frameOf(p, side);
    const { wide, deep } = frame;
    const landing = Math.min(1.3, deep * 0.24);
    const steps = [];
    if (wide < 1.9 || deep < 3) {
      const count = Math.round(storey / 0.18);
      for (let n = 0; n < count; n += 1) steps.push({ u0: 0.1, u1: wide - 0.1, v0: landing + ((deep - landing) * n) / count, v1: landing + ((deep - landing) * (n + 1)) / count, top: ((n + 1) * storey) / count });
      return { frame, landing, steps, up: "back" };
    }
    const half = Math.max(4, Math.round(storey / 0.34));
    const run = deep - 2 * landing;
    const rise = storey / 2 / half;
    for (let n = 0; n < half - 1; n += 1) steps.push({ u0: 0.1, u1: wide / 2 - 0.06, v0: landing + (run * n) / (half - 1), v1: landing + (run * (n + 1)) / (half - 1), top: (n + 1) * rise });
    steps.push({ u0: 0.1, u1: wide - 0.1, v0: deep - landing, v1: deep - 0.05, top: storey / 2, landing: true });
    for (let n = 0; n < half - 1; n += 1) steps.push({ u0: wide / 2 + 0.06, u1: wide - 0.1, v0: deep - landing - (run * (n + 1)) / (half - 1), v1: deep - landing - (run * n) / (half - 1), top: storey / 2 + (n + 1) * rise });
    return { frame, landing, steps: steps.map((s) => Object.fromEntries(Object.entries(s).map(([k, v]) => [k, typeof v === "number" ? round(v) : v]))) };
  }

  /** May somebody walk from here to there? Through doors and along corridors, not through walls. */
  function mayWalk(walls, parts, [x1, y1], [x2, y2]) {
    if (!parts.some((p) => holds(p, x2, y2))) return false;
    return !walls.some((w) => {
      const [a1, a2, b1, b2] = w.along ? [y1, y2, x1, x2] : [x1, x2, y1, y2];
      const reach = a2 > a1 ? 0.25 : -0.25; // nobody stands with the nose in the wall
      if ((a1 - w.at) * (a2 + reach - w.at) > 0 || a1 === a2) return false;
      const t = b1 + ((b2 - b1) * Math.min(1, Math.max(0, (w.at - a1) / (a2 - a1))));
      return t > w.from - 0.1 && t < w.to + 0.1 && !w.openings.some((o) => o.kind === "door" && o.style !== "lift" && t > o.from + 0.1 && t < o.to - 0.1);
    });
  }

  return { WALKS, SLAB, THICK, OUT, isAlong, windowsOf, wallsOf, frontOf, frameOf, stepsOf, mayWalk, holds };
})();
