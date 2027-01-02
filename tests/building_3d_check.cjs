// Looks for mistakes in what the detailed 3D view makes of plans. Plans as JSON on stdin, mistakes and numbers as JSON on stdout.
// Called by test_building_3d.py. Without a browser: building_shapes.js and building_furniture.js only calculate.
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const folder = path.join(__dirname, "..", "frontend");
const load = (file, name) => vm.runInThisContext(`${fs.readFileSync(path.join(folder, file), "utf8")};${name}`, { filename: file });
const shapes = load("building_shapes.js", "buildingShapes");
const furniture = load("building_furniture.js", "buildingFurniture");
const light = load("building_light.js", "buildingLight");
const fine = load("building_fine.js", "buildingFine");
const looks = load("building_looks.js", "buildingLooks");
const pictures = load("building_pictures.js", "buildingPictures");
const BOTH = ["leaves", "foliage"]; // seen from both sides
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
          if (Boolean((w.a || w.b).air) !== Boolean(o.open)) say(`${at}: glass around a verandah, or none in a window`);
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
        if (d.open && !d.out) { // no wall at all
          if (walls.some((w) => w.along === isAlong(d.side) && Math.abs(w.at - line) < 0.5 && w.from < middle && w.to > middle)) say(`${at}: a wall stands where ${p.code || p.name} is open`);
          continue;
        }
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
      // what hangs in the room: on its walls, not over a door or a window, and with a picture that exists
      const more = fine.decorate(p, walls, high, 3, things);
      for (const t of more.things) {
        counts.hung = (counts.hung || 0) + 1;
        if (!fine.FINE[t.name]) say(`${at}: nobody has made a ${t.name}`);
        if (!numbers([t.x, t.y, t.turn, t.high]) || t.x < p.x - 0.1 || t.x > p.x + p.w + 0.1 || t.y < p.y - 0.1 || t.y > p.y + p.d + 0.1) say(`${at}: a ${t.name} hangs outside of ${p.code || p.name}`);
      }
      for (const one of more.pictures) {
        counts.pictures = (counts.pictures || 0) + 1;
        if (!one.text && !pictures.CELLS[one.name]) say(`${at}: there is no picture ${one.name}`);
        const wall = walls.find((w) => (w.a === p || w.b === p) && w.along === one.along && Math.abs(w.at - one.at) < 0.1 && w.from < one.from && w.to > one.to);
        if (!wall) say(`${at}: a picture in ${p.code || p.name} does not hang on a wall`);
        else if (wall.openings.some((o) => o.from < one.to && o.to > one.from && o.low < one.high && o.high > one.low)) say(`${at}: a picture in ${p.code || p.name} hangs over a door or a window`);
      }
      if (p.kind !== "lift") { // the light: brighter below a lamp than in a corner, and never nothing
        const shine = light.lightIn(p, walls, high);
        const lamp = light.lampsOf(p)[0];
        const [under, corner] = [shine(lamp.x, 0, lamp.y, 0, 1, 0), shine(p.x + 0.02, 0, p.y + 0.02, 0, 1, 0)];
        if (!numbers([...under, ...corner]) || corner[0] < 0.1 || under[0] <= corner[0] || under[0] > 3) say(`${at}: the light in ${p.code || p.name} is not right: ${under} and ${corner}`);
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
  for (const plain of [false, true]) checkBody(name, furniture.thing(name, plain), plain ? 500 : 1000);
}
for (const name of Object.keys(fine.FINE)) {
  const s = fine.thing(name);
  checkBody(`fine ${name}`, s, 8000);
  const dark = light.darkened(s);
  if (!numbers([...dark]) || dark.some((v, n) => v > s.colors[n] + 1e-6)) say(`the light on the fine ${name} is not right`);
  if (s.sorted.reduce((sum, [, order]) => sum + order.length, 0) !== s.order.length) say(`the fine ${name} has faces without a material`);
  const usual = furniture.THINGS[name] && !/tree|lamp/.test(name) && furniture.thing(name, false);
  if (usual) for (const axis of [0, 2]) { // as large as the one that is there from further away
    const reach = (b) => { let most = 0; for (let n = axis; n < b.points.length; n += 3) most = Math.max(most, Math.abs(b.points[n])); return most; };
    if (reach(s) > reach(usual) + 0.12) say(`the fine ${name} is larger than the usual one: ${reach(s)} and ${reach(usual)}`);
  }
}
for (const [name, apart] of [["desk_for_two", 0.95], ["exam_desk", 1.05], ["computer_desk", 1.25], ["lecture_seat", 1.0], ["cinema_seat", 0.95]]) for (const s of [furniture.thing(name, false), fine.thing(name)]) { // rows stand so close
  let [front, back] = [0, 0];
  for (let n = 0; n < s.points.length; n += 3) if (s.points[n + 1] > 0.5) { front = Math.min(front, s.points[n + 2]); back = Math.max(back, s.points[n + 2]); }
  if (back - front > apart) say(`the back of a ${name} goes through the one behind it: ${(back - front).toFixed(2)} m`);
}
function checkBody(name, s, most) {
  if (!s.order.length || !numbers(s.points) || !numbers(s.normals) || !numbers(s.colors) || Math.max(...s.order) >= s.points.length / 3) say(`the ${name} is not a proper body`);
  const skins = s.skins.map(([start, skin], n) => [start, s.skins[n + 1]?.[0] ?? s.order.length, skin]);
  let wrong = 0; // a bent tube may have a few at a sharp bend
  for (let n = 0; n < s.order.length; n += 3) { // every face is seen from outside
    const [p, q, r] = [0, 1, 2].map((k) => s.points.slice(s.order[n + k] * 3, s.order[n + k] * 3 + 3));
    const [u, v] = [q.map((e, k) => e - p[k]), r.map((e, k) => e - p[k])];
    const out = [0, 1, 2].reduce((sum, k) => sum + (u[(k + 1) % 3] * v[(k + 2) % 3] - u[(k + 2) % 3] * v[(k + 1) % 3]) * s.normals[s.order[n] * 3 + k], 0);
    if (out < -1e-9 && !skins.some(([a, b, skin]) => n >= a && n < b && BOTH.includes(skin)) && (wrong += 1) > s.triangles * 0.01) { say(`faces of the ${name} look inwards`); break; }
  }
  if (s.triangles > most) say(`the ${name} has ${s.triangles} triangles`);
}
console.log(JSON.stringify({ mistakes, counts }));
