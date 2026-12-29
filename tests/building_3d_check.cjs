// Looks for mistakes in what the detailed 3D view makes of plans. Plans as JSON on stdin, mistakes and numbers as JSON on stdout.
// Called by test_building_3d.py. Without a browser: building_shapes.js and building_furniture.js only calculate.
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const folder = path.join(__dirname, "..", "frontend");
const load = (file, name) => vm.runInThisContext(`${fs.readFileSync(path.join(folder, file), "utf8")};${name}`, { filename: file });
const shapes = load("building_shapes.js", "buildingShapes");
const furniture = load("building_furniture.js", "buildingFurniture");
const mistakes = [];
const counts = { plans: 0, walls: 0, windows: 0, doors: 0, seats: 0, wanted: 0, ways: 0, things: {} };
const say = (text) => { if (mistakes.length < 40) mistakes.push(text); };
const { WALKS, isAlong, holds } = shapes;
const numbers = (list) => list.every(Number.isFinite);

for (const { name, layout, ways = [] } of JSON.parse(fs.readFileSync(0, "utf8"))) {
  counts.plans += 1;
  const high = layout.storey - shapes.SLAB;
  const floors = new Map();
  for (let f = 1; f <= layout.floors; f += 1) {
    const parts = layout.parts.filter((p) => p.floor === f);
    const walls = shapes.wallsOf(parts, high);
    floors.set(f, { parts, walls });
    counts.walls += walls.length;
    const at = `${name}, floor ${f}`;
    for (const w of walls) {
      if (!numbers([w.at, w.from, w.to]) || w.to - w.from < 0.04) say(`${at}: a wall that is none: ${JSON.stringify([w.at, w.from, w.to])}`);
      if (w.a && w.b && WALKS.includes(w.a.kind) && WALKS.includes(w.b.kind)) say(`${at}: a wall between two corridors`);
      if (Boolean(w.side) === Boolean(w.a && w.b)) say(`${at}: a wall that is outside and inside at once`);
      let last = w.from;
      for (const o of w.openings) {
        if (o.from < last - 0.001 || o.to > w.to + 0.001 || o.to <= o.from || o.high <= o.low || o.high > high) say(`${at}: an opening that does not fit its wall: ${JSON.stringify(o)}`);
        last = o.to;
        if (o.kind === "window") {
          counts.windows += 1;
          if (!w.side) say(`${at}: a window between two rooms`);
          const [x, y] = w.along ? [(o.from + o.to) / 2, w.at + shapes.OUT[w.side]] : [w.at + shapes.OUT[w.side], (o.from + o.to) / 2];
          if (parts.some((p) => holds(p, x, y))) say(`${at}: a window that looks into a room`);
        }
      }
    }
    for (const p of parts) {
      for (const d of p.doors) { // every door of the plan is a hole in a wall, at its place
        const line = isAlong(d.side) ? p.y + (d.side === "S" ? p.d : 0) : p.x + (d.side === "E" ? p.w : 0);
        const middle = (isAlong(d.side) ? p.x : p.y) + d.at + d.w / 2;
        counts.doors += 1;
        if (!walls.some((w) => w.along === isAlong(d.side) && Math.abs(w.at - line) < 0.5 && w.openings.some((o) => o.kind === "door" && o.from < middle && o.to > middle))) say(`${at}: the door of ${p.code || p.name} is missing`);
      }
      if (p.kind === "stairs") {
        const { steps } = shapes.stepsOf(p, layout.storey);
        const top = Math.max(...steps.map((s) => s.top));
        if (Math.abs(top - layout.storey) > 0.25) say(`${at}: the stairs end at ${top} m`);
        const heights = [...steps].map((s) => s.top).sort((a, b) => a - b);
        if (heights.some((h, n) => h - (heights[n - 1] || 0) > 0.24)) say(`${at}: a step is too high`);
      }
      const frame = shapes.frameOf(p, shapes.frontOf(p));
      const { things, boxes, seats } = p.kind === "corridor" ? furniture.furnishCorridor(p, walls) : furniture.furnish(p, frame, layout.storey);
      for (const t of things) {
        counts.things[t.name] = (counts.things[t.name] || 0) + 1;
        if (!furniture.THINGS[t.name]) say(`${at}: nobody has made a ${t.name}`);
        if (!numbers([t.x, t.y, t.turn]) || !holds(p, t.x, t.y)) say(`${at}: a ${t.name} stands outside of ${p.code || p.name}`);
        for (const d of p.doors) {
          const [dx, dy] = isAlong(d.side) ? [p.x + d.at + d.w / 2, p.y + (d.side === "S" ? p.d : 0)] : [p.x + (d.side === "E" ? p.w : 0), p.y + d.at + d.w / 2];
          if (Math.hypot(t.x - dx, t.y - dy) < 0.75) say(`${at}: a ${t.name} stands in the door of ${p.code || p.name}`);
        }
      }
      for (const b of boxes) if (!numbers(b.slice(0, 6)) || b[0] < p.x - 0.01 || b[3] > p.x + p.w + 0.01 || b[2] < p.y - 0.01 || b[5] > p.y + p.d + 0.01) say(`${at}: something in ${p.code || p.name} goes through the wall: ${JSON.stringify(b)}`);
      if (["classroom", "exam_hall", "computer_lab", "lecture_hall", "auditorium"].includes(p.kind)) {
        counts.seats += seats;
        counts.wanted += p.seats;
        if (seats > p.seats + 1) say(`${at}: ${p.code} has ${p.seats} seats and shows ${seats}`);
      }
    }
  }
  for (const { floor, points } of ways) { // where the way of the app goes, one can also walk in the picture
    const { parts, walls } = floors.get(floor);
    counts.ways += 1;
    for (let n = 2; n + 1 < points.length; n += 1) {
      const [a, b] = [points[n - 1], points[n]];
      if (!shapes.mayWalk(walls, parts, a, b)) say(`${name}, floor ${floor}: a wall stands across the way from ${a} to ${b}`);
    }
  }
}
for (const name of Object.keys(furniture.THINGS)) {
  for (const plain of [false, true]) {
    const s = furniture.thing(name, plain);
    if (!s.order.length || !numbers(s.points) || !numbers(s.normals) || !numbers(s.colors) || Math.max(...s.order) >= s.points.length / 3) say(`the ${name} is not a proper body`);
    for (let n = 0; n < s.order.length; n += 3) { // every face is seen from outside
      const [p, q, r] = [0, 1, 2].map((k) => s.points.slice(s.order[n + k] * 3, s.order[n + k] * 3 + 3));
      const [u, v] = [q.map((e, k) => e - p[k]), r.map((e, k) => e - p[k])];
      const out = [0, 1, 2].reduce((sum, k) => sum + (u[(k + 1) % 3] * v[(k + 2) % 3] - u[(k + 2) % 3] * v[(k + 1) % 3]) * s.normals[s.order[n] * 3 + k], 0);
      if (out < -1e-9) { say(`a face of the ${name} looks inwards`); break; }
    }
    if (s.triangles > (plain ? 500 : 1000)) say(`the ${name} has ${s.triangles} triangles`);
  }
}
console.log(JSON.stringify({ mistakes, counts }));
