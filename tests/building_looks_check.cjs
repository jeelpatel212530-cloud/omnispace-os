// Every single part of a building in the detailed 3D view can be changed (building_looks.js, building_3d.js): whether each has an address of its own, whether every
// value that the server allows can be drawn, and whether only those floors are built again on which something changes. {plans, lists, seed} as JSON on stdin,
// mistakes, numbers and examples for the server as JSON on stdout. Called by test_interior_looks.py. Nothing is shown: only the points are calculated.
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const folder = path.join(__dirname, "..", "frontend");
const load = (file, name) => vm.runInThisContext(`${fs.readFileSync(path.join(folder, file), "utf8")};${name}`, { filename: file });
globalThis.window = globalThis;
load("building_shapes.js", "buildingShapes");
const furniture = load("building_furniture.js", "buildingFurniture");
const light = load("building_light.js", "buildingLight");
const fine = load("building_fine.js", "buildingFine");
const looks = load("building_looks.js", "buildingLooks");
load("building_surfaces.js", "buildingSurfaces");
load("building_sharp.js", "buildingSharp");
const pictures = load("building_pictures.js", "buildingPictures");
load("building_walk.js", "buildingWalk");
const live = load("building_live.js", "buildingLive");
const drawing = load("building_3d.js", "building3d");

const { plans, lists, seed } = JSON.parse(fs.readFileSync(0, "utf8"));
const table = lists.looks;
const mistakes = [];
const counts = { pieces: 0, kinds: {}, changes: 0 };
const examples = [];
const inRooms = new Map(); // kind of room -> what is in it
const say = (text) => { if (mistakes.length < 30) mistakes.push(text); };
let s = seed;
const chance = () => { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; };
const one = (list) => list[Math.floor(chance() * list.length)];
const kindOf = (what) => (what.startsWith("box:") ? table.box : what.startsWith("thing:") ? table.things[what.slice(6)] && { ...table.thing, set: { ...table.thing.set, ...(table.things[what.slice(6)].kinds ? { as: { is: "choice", options: Object.fromEntries(table.things[what.slice(6)].kinds.map((k) => [k, k])) } } : {}) } } : table.parts[what]);
const colour = () => `#${Math.floor(chance() * 0xffffff).toString(16).padStart(6, "0")}`;

/** All that is drawn of a building, for each of its groups: its points, colours and things as one number, and its pieces. */
function drawn(plan) {
  const groups = new Map();
  const put = (key, made) => {
    let sum = 0;
    const add = (v) => { if (!Number.isFinite(v)) say(`${key}: not a number`); sum = Math.imul(sum ^ Math.round(v * 1000), 16777619); };
    for (const [surface, solids] of made.pile.by) { for (const c of surface) add(c.charCodeAt(0)); solids.points.forEach(add); solids.colors.forEach(add); }
    for (const t of made.things) { for (const c of `${t.name}${JSON.stringify([t.colors, t.skins])}`) add(c.charCodeAt(0)); [t.x, t.y, t.base, t.turn, t.size || 1, ...(t.stretch || [])].forEach(add); }
    for (const d of made.moving || []) for (const c of JSON.stringify(d.look || {})) add(c.charCodeAt(0));
    for (const surface of made.pile.by.keys()) { const bare = surface.replace(/[@#].*$/, ""); if (!drawing.SURFACES[bare] && !KNOWN.has(bare)) say(`${key}: nobody knows the surface ${surface}`); }
    groups.set(key, { sum, pieces: made.pile.pieces, made });
  };
  for (let f = 1; f <= plan.floors; f += 1) {
    put(`inside ${f}`, drawing.openFloor(plan, f, true, false, { live: true, dark: new Set() }));
    put(`open ${f}`, drawing.openFloor(plan, f, false, true, { live: true, dark: new Set() }));
    put(`outside ${f}`, drawing.outsideOf(plan, f, false));
  }
  put("ground", drawing.ground(plan, false));
  return groups;
}
const KNOWN = new Set(["paint", "things", "steel", "gloss", "screen", "leaves", "mirror", "block", "cap", "metal", "glass", "dark_glass", "distant", "foliage", "ceiling", "lamp", "shade", "pictures", "roof", "cloth", "wood_of_things"]);

for (const { name, layout } of plans) {
  const given = (list) => ({ parts: layout.parts, storey: layout.storey, floors: layout.floors, size: layout.size, title: name, own: { looks: list, rooms: {}, outside: {} } });
  const usual = drawing.planOf(given([]));
  const first = drawn(usual);
  const all = new Map(); // address -> piece
  for (const [key, { pieces }] of first) for (const p of pieces.values()) {
    const [id] = p.id.split(".");
    if (id !== p.part || (id !== "out" && !layout.parts.some((q) => q.id === id))) say(`${name}, ${key}: ${p.id} belongs to nothing`);
    if (!kindOf(p.what)) { say(`${name}, ${key}: nobody can change ${p.what}`); continue; }
    if (all.has(p.id) && all.get(p.id).what !== p.what) say(`${name}: ${p.id} is two things`);
    all.set(p.id, p);
    const room = layout.parts.find((q) => q.id === p.part);
    if (room && key.startsWith("inside")) { if (!inRooms.has(room.kind)) inRooms.set(room.kind, new Set()); inRooms.get(room.kind).add(p.what); }
    counts.kinds[p.what] = (counts.kinds[p.what] || 0) + 1;
  }
  counts.pieces += all.size;
  // everything that is drawn belongs to a part that can be changed, apart from what only holds it together
  for (const f of [1, usual.floors]) {
    const { made } = first.get(`inside ${f}`);
    for (const surface of ["pictures", "cloth", "mirror", "glass", "lamp"]) {
      const solids = made.pile.by.get(surface);
      if (!solids) continue;
      const mine = [...made.pile.pieces.values()].flatMap((p) => p.spans.filter(([on]) => on === surface)).reduce((sum, [, a, b]) => sum + b - a, 0);
      if (mine !== solids.points.length) say(`${name}, floor ${f}: ${surface} that nobody can change`);
    }
    if (made.things.some((t) => !t.piece)) say(`${name}, floor ${f}: ${made.things.find((t) => !t.piece).name} without an address`);
  }

  for (const [key, { pieces }] of first) if (!key.startsWith("open")) for (const p of pieces.values()) if (!p.gone && !p.thing && !p.spans.length && !["door", "liftdoor", "sky"].includes(p.what)) say(`${name}, ${key}: ${p.id} is not drawn`);

  const ids = [...all.values()];
  const kinds = [...new Set(ids.map((p) => p.what))]; // every kind has its turn, over all plans
  const first_ = Math.floor(chance() * kinds.length);
  const many = lists.each || 12;
  for (let n = 0; n < many; n += 1) { // some change, somewhere, with a value that the server allows
    const p = n < 4 ? one(ids) : ids.find((q) => q.what === kinds[(n + first_) % kinds.length]);
    const part = layout.parts.find((q) => q.id === p.part);
    const kind = kindOf(p.what);
    const [key, spec] = one(Object.entries(kind.set));
    const at = [`one:${p.id}`, "building", ...(part ? [`room:${part.id}`, `floor:${part.floor}`, `kind:${part.kind}`] : []), ...(p.side ? [`side:${p.side}`] : [])];
    const where = one(at);
    const palette = p.thing ? looks.paletteOf(p.thing) : { colors: [...(p.colors || [])].map((c) => ({ hex: looks.hexOf(c) })), skins: [...(p.skins || [])].filter((k) => table.made_of[k]) };
    const value = spec.is === "number" ? Math.round((spec.low + chance() * (spec.high - spec.low)) / spec.step) * spec.step : spec.is === "colour" ? colour() : spec.is === "choice" ? one(Object.keys(spec.options)) : spec.is === "gone" ? true : spec.is === "flag" ? chance() < 0.5
      : spec.is === "colors" ? Object.fromEntries(palette.colors.slice(0, 5).map((c) => [c.hex, colour()])) : Object.fromEntries(palette.skins.slice(0, 3).map((k) => [k, one(Object.keys(table.stuff))]));
    if (typeof value === "object" && !Object.keys(value).length) continue;
    const list = [{ what: p.what, where, set: { [key]: value } }];
    examples.push(list[0]);
    counts.changes += 1;
    const plan = drawing.planOf(given(list));
    let second;
    try { second = drawn(plan); } catch (err) { say(`${name}: ${JSON.stringify(list[0])}: ${err.message}`); continue; }
    const apart = looks.apart([], list, layout.parts);
    let differs = false;
    for (const [group, { sum, pieces, made }] of second) {
      if (sum !== first.get(group).sum) {
        differs = true;
        const [kind_, f] = group.split(" ");
        if (kind_ === "ground" ? !apart.ground : apart.floors && !apart.floors.has(Number(f))) say(`${name}: ${JSON.stringify(list[0])} changes ${group}, which is not built again`);
      }
      if (key === "gone") { const q = pieces.get(p.id); if (first.get(group).pieces.has(p.id) && !q?.gone) say(`${name}, ${group}: ${p.id} is not taken away, or nobody knows it any more`); }
      for (const t of made.things) if (t.colors || t.skins) { fine.thing(t.name, t.colors); if (furniture.THINGS[t.name]) furniture.thing(t.name, false, looks.simpler(t.name, false, t.colors || {})); }
      for (const d of made.moving || []) if (d.look) furniture.painted(d.look.colors, () => live.leaf(0.9, 2.1, d.look.as || "room"));
    }
    if (!differs && p.what !== "sky" && !["dx", "dy", "up", "turn", "scale", "panes", "high", "low", "bright", "shade", "wide", "edge", "lower", "size", "deep", "lower_surface", "surface"].includes(key) && !(spec.is === "colors" || spec.is === "skins" || key === "as")) say(`${name}: nothing is different with ${JSON.stringify(list[0])}`);
    // walls and doors stay where the plan has them, whatever somebody does with the windows
    for (let f = 1; f <= plan.floors; f += 1) plan.walls(f).forEach((w, k) => {
      const was = usual.walls(f)[k];
      if (w.at !== was.at || w.from !== was.from || w.to !== was.to) say(`${name}: a wall has moved`);
      const doors = (x) => JSON.stringify(x.openings.filter((o) => o.kind === "door").map((o) => [o.from, o.to, o.high, o.piece.id]));
      if (doors(w) !== doors(was)) say(`${name}: a door has moved with ${JSON.stringify(list[0])}`);
      let end = w.from;
      for (const o of w.openings) { if (o.from < end - 0.001 || o.to > w.to + 0.001 || o.low < 0 || o.high > plan.storey) say(`${name}: an opening that does not fit its wall with ${JSON.stringify(list[0])}`); end = o.to; }
    });
    // the same plan with other looks is the same as a new one
    if (n === 5) { usual.wear(list); const again = drawn(usual); for (const [group, { sum }] of again) if (sum !== second.get(group).sum) say(`${name}, ${group}: put on later it looks different`); usual.wear([]); const back = drawn(usual); for (const [group, { sum }] of back) if (sum !== first.get(group).sum) say(`${name}, ${group}: taken off again it is not as before`); }
  }
}

// what the server offers is there, and the other way round
for (const [what, kind] of Object.entries(table.parts)) for (const [key, spec] of Object.entries(kind.set)) for (const option of Object.keys(spec.options || {})) {
  const known = ["surface", "lower_surface"].includes(key) ? (what === "floor" && drawing.SURFACES[option]) || drawing.SKINS[option] : what === "sky" ? drawing.SKIES[option] : what === "poster" || (what === "board" && option !== "none") ? pictures.CELLS[option] : true;
  if (!known) say(`${what}: ${key} ${option} is nowhere drawn`);
}
for (const option of Object.keys(table.stuff)) if (!drawing.SKINS[option]) say(`the material ${option} is nowhere drawn`);
const things = new Set([...Object.keys(furniture.THINGS), ...Object.keys(fine.FINE)]);
for (const name of [...Object.keys(table.things), ...Object.keys(table.also)]) if (!things.has(name)) say(`there is no ${name}`);
for (const name of things) if (!table.things[looks.family(name)]) say(`${name} is not on the list of the server`);
for (const name of things) if (looks.paletteOf(name).colors.length < 1) say(`${name} has no colours`);

// wider wishes and narrower ones
const parts = plans[0].layout.parts;
const [room, other] = parts.filter((p) => p.floor === 1 && !["stairs", "lift"].includes(p.kind));
const put = (list, where, value, key = "color", sub = undefined) => looks.change(list, { what: "wall", where, key, sub, value }, parts);
const read = (l, p, side) => looks.make(l).of("wall", p, `${p.id}.wall.${side}`, side).color;
const forAll = (l, where) => looks.make(l).at("wall", where, parts).color;
let list = put([], `one:${room.id}.wall.N`, "#111111");
list = put(list, `room:${room.id}`, "#222222");
if (read(list, room, "N") !== "#111111" || read(list, room, "S") !== "#222222" || read(list, other, "N") !== undefined) say("a wish for the whole room takes away the one for a wall of it");
list = put(list, `floor:${room.floor}`, "#333333");
list = put(list, "building", "#444444");
if (read(list, room, "N") !== "#111111" || read(list, room, "S") !== "#222222" || read(list, other, "N") !== "#333333") say("part, room, floor, building: the more exact wish does not count more");
if (forAll(list, "building") !== "#444444" || forAll(list, `floor:${room.floor}`) !== "#333333" || forAll(list, `room:${room.id}`) !== "#222222" || forAll(list, `one:${room.id}.wall.N`) !== "#111111") say("what counts for many is not what the page shows for many");
if (forAll(put([], `one:${room.id}.wall.N`, "#111111"), "building") !== undefined) say("one wall speaks for the building");
if (read(put(list, `room:${room.id}`, undefined), room, "S") !== "#333333" || read(put(list, `room:${room.id}`, undefined), room, "N") !== "#111111") say("as before takes away more than it says");
const alike = looks.same(list, { what: "wall", where: "building" }, parts); // on purpose: all the same
if (alike.length !== 1 || read(alike, room, "N") !== "#444444" || read(alike, other, "N") !== "#444444") say("make them all the same leaves one that is not");
if (looks.same(list, { what: "wall", where: `room:${room.id}` }, parts).length !== 3) say("make them all the same in a room changes more than the room");
if (looks.reset(list, { what: "wall", where: "building" }, parts).length) say("everything as at first leaves something behind");
const taken = put([], "building", true, "gone");
const here = looks.plain(taken, { what: "wall", where: `room:${room.id}`, key: "gone", value: false }, parts);
if (looks.make(here).of("wall", room, `${room.id}.wall.N`, "N").gone || !looks.make(here).of("wall", other, `${other.id}.wall.N`, "N").gone) say("one of many that were taken away cannot be brought back");
if (looks.plain(taken, { what: "wall", where: "building", key: "gone", value: false }, parts).length) say("bringing all back leaves something behind");
const before = JSON.stringify(list);
put(list, `room:${room.id}`, "#666666");
if (JSON.stringify(list) !== before) say("a change also changes the draft before it");

// a ray meets the triangle that is nearest and looks at the eye
const box = new furniture.Solids().box(0, 0, 0, 1, 1, 1, 0xffffff);
const hit = (from, way, front) => looks.hitOf(box.points, box.order, from, way, front);
const near = hit([0.5, 0.5, -2], [0, 0, 1], true);
if (!near || Math.abs(near.at - 2) > 1e-6) say(`a press meets the wrong side: ${JSON.stringify(near)}`);
if (hit([0.5, 0.5, 0.5], [0, 0, 1], true)) say("a press meets a wall from behind");
if (hit([2, 2, -2], [0, 0, 1])) say("a press beside it meets it");

const palettes = Object.fromEntries(Object.keys(table.things).map((n) => [n, looks.paletteOf(n).colors.map((c) => c.hex)]));
process.stdout.write(JSON.stringify({ mistakes, counts, examples, palettes, rooms: Object.fromEntries([...inRooms].map(([kind, all]) => [kind, [...all].sort()])) }));
