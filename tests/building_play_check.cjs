// Somebody walks through buildings, uses things, meets the rules of an institution and changes a building with the editor, without a browser and
// without drawing anything. {plans, lists} as JSON on stdin, mistakes and numbers as JSON on stdout. Called by test_building_3d.py.
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const { Node, document } = require("./fake_page.cjs");
const folder = path.join(__dirname, "..", "frontend");
const load = (file, name) => vm.runInThisContext(`${fs.readFileSync(path.join(folder, file), "utf8")};${name}`, { filename: file });
Object.assign(globalThis, { document, window: globalThis });
const timers = [];
globalThis.setInterval = (does) => timers.push(does);
globalThis.clearInterval = (n) => { timers[n - 1] = () => {}; };
let ahead = 0;
const realNow = performance.now.bind(performance);
performance.now = () => realNow() + ahead;
const shapes = load("building_shapes.js", "buildingShapes");
load("building_furniture.js", "buildingFurniture");
load("building_light.js", "buildingLight");
load("building_fine.js", "buildingFine");
const looks = load("building_looks.js", "buildingLooks");
const walking = load("building_walk.js", "buildingWalk");
const livings = load("building_live.js", "buildingLive");
load("building_surfaces.js", "buildingSurfaces");
load("building_sharp.js", "buildingSharp");
const inside = load("building_inside.js", "buildingInside");
const engine = load("building_rules.js", "buildingRules");
const playing = load("building_play.js", "buildingPlay");
load("building_pictures.js", "buildingPictures");
load("building_own.js", "buildingOwn");
const drawing = load("building_3d.js", "building3d");
load("building_parts.js", "buildingParts");
const editing = load("building_editor.js", "buildingEditor");

const { plans, lists } = JSON.parse(fs.readFileSync(0, "utf8"));
const mistakes = [];
const counts = { plans: 0, rooms: 0, steps: 0, lifts: 0, stairs: 0, own: 0 };
const say = (text) => { if (mistakes.length < 30) mistakes.push(text); };
const is = (right, text) => { if (!right) say(text); };

/** A building with somebody in it, as building_3d.js has it, but nothing is drawn. */
function visit({ layout, own = null }) {
  const [on, walls] = [new Map(), new Map()];
  const plan = { parts: layout.parts, storey: layout.storey, floors: layout.floors, on: (f) => on.get(f) || on.set(f, layout.parts.filter((p) => p.floor === f)).get(f), walls: (f) => walls.get(f) || walls.set(f, shapes.wallsOf(plan.on(f), layout.storey - shapes.SLAB)).get(f) };
  const placed = () => (view.content?.items || []).map((item) => ({ item, spot: livings.spotOf({ ...item, wide: item.wide || 1.2 }, plan) }));
  plan.own = (f) => placed().filter((o) => o.spot && !o.spot.outside && o.spot.floor === f);
  const kept = { get(key) { const f = Number(key.split(" ")[1]); if (!this[f]) {
    const parts = plan.on(f);
    const doors = [];
    for (const w of plan.walls(f)) for (const o of w.openings) if (o.kind === "door" && o.style !== "entrance" && (w.a || w.b)) doors.push({ id: `door ${w.along} ${w.at} ${o.from}`, w, o, top: 2.1, slides: o.style === "lift", share: 0 });
    const things = parts.flatMap((p, n) => (p.kind === "corridor" ? buildingFurniture.furnishCorridor(p, plan.walls(f), n) : buildingFurniture.furnish(p, shapes.frameOf(p, shapes.frontOf(p)), plan.storey)).things.map((t) => ({ ...t, room: n })));
    this[f] = { userData: { doors, usable: livings.find({ parts, walls: plan.walls(f), things, moving: doors, lit: true }) } };
  } return this[f]; } };
  let me = null;
  const heard = [];
  let play = null;
  const live = inside({ plan: () => plan, inside: () => me, set: (v) => { me = v; }, kept, again() {}, go() {}, draw() {}, moved() {}, where() {}, setDoor: (d, share) => { d.share = share; }, stays: new Map(), dark: new Set(), relight() {}, shadows() {},
    tell: (m) => { heard.push(m); return play?.tell(m); }, calm: false, still: true, holds: shapes.holds, storey: () => plan.storey, EYES: 1.62, camera: {}, THREE: {}, prepare() {} });
  const screens = new Set();
  const view = { live, plan: () => plan, here: () => me, isInside: () => Boolean(me), content: own, heard, go() {}, stand: (p) => { live.halt(); me = p && live.standIn(p); },
    own: { places: () => placed().filter((o) => o.spot && !o.spot.outside).map(({ item, spot }) => ({ id: item.id, floor: spot.floor, room: spot.part, x: (spot.box[0] + spot.box[3]) / 2, y: (spot.box[2] + spot.box[5]) / 2 })), on: plan.own, isPlaying: (id) => screens.has(id), play: (id, start) => { if (start) screens.add(id); else screens.delete(id); return true; }, lost: () => placed().filter((o) => !o.spot).map((o) => o.item.id) } };
  live.own([], (f) => livings.find({ parts: plan.on(f), walls: [], own: plan.own(f) }));
  view.connect = (p) => { play = p; };
  view.run = (seconds, until = () => false) => { for (let n = 0; n < seconds * 20; n += 1) { live.frame(0.05); counts.steps += 1; if (n % 4 === 3) { ahead += 200; timers.forEach((t) => t()); } if (until()) return true; } return false; };
  return view;
}

/** Whether somebody stands closer than 15 cm to the middle of a wall, which is 12 cm thick. At a door the frame may be near. */
const inWall = (walls, x, y) => walls.some((w) => {
  const [l, c] = w.along ? [x, y - w.at] : [y, x - w.at];
  return Math.abs(c) < 0.15 && l > w.from && l < w.to && !w.openings.some((o) => o.kind === "door" && l > o.from && l < o.to);
});

for (const given of plans) { // to every room, on foot or with the lift, and never through a wall
  counts.plans += 1;
  const view = visit(given);
  const { live } = view;
  const plan = view.plan();
  const rooms = plan.parts.filter((p) => !["stairs", "corridor", "lobby"].includes(p.kind) && p.doors.length);
  const start = plan.on(1).find((p) => p.kind === "corridor");
  view.stand(start);
  is(live.walkOn(1).what(view.here().x, view.here().y) === walking.FREE, `${given.name}: one stands in something at the start`);
  for (const room of [...rooms.filter((_, n) => given.name === "campus" || n % 3 === 0), rooms[0], rooms.at(-1)]) {
    counts.rooms += 1;
    const floor = view.here().floor;
    let there = false;
    let last = { ...view.here() };
    if (!live.goTo(room, { done: () => { there = true; } })) { say(`${given.name}: no way to ${room.code || room.name}`); continue; }
    const came = view.run(240, () => {
      const i = view.here();
      if (i.floor === last.floor && Math.hypot(i.x - last.x, i.y - last.y) > 0.35) say(`${given.name}: a jump of ${Math.hypot(i.x - last.x, i.y - last.y).toFixed(1)} m on the way to ${room.name}`);
      if (inWall(plan.walls(i.floor), i.x, i.y)) say(`${given.name}: in a wall on the way to ${room.name}, at ${i.x.toFixed(2)}, ${i.y.toFixed(2)}`);
      last = { ...i };
      return there;
    });
    is(came && live.roomNow()?.id === room.id, `${given.name}: did not arrive at ${room.code || room.name} from floor ${floor}, but is in ${live.roomNow()?.name}`);
    if (floor !== room.floor) counts[view.heard.some((m) => m.lift) ? "lifts" : "stairs"] += 1;
    view.heard.length = 0;
  }
}

{ // shut doors, the stairs with the keys, and a press on a wall
  const view = visit(plans[0]);
  const { live } = view;
  const plan = view.plan();
  const room = plan.on(1).find((p) => p.kind === "classroom");
  view.stand(room);
  live.set({ doors: "touch" });
  view.run(1);
  const door = plan.on(1) && live.usable().find((t) => t.kind === "door" && t.part === room.id);
  Object.assign(view.here(), { x: door.x, y: door.y + (door.y > room.y + room.d / 2 ? -1 : 1), yaw: door.y > room.y + room.d / 2 ? 0 : Math.PI });
  live.key({ code: "KeyW" }, true);
  view.run(3);
  is(live.roomNow()?.id === room.id, "one can walk through a shut door");
  live.door(door.door, true);
  view.run(3);
  is(live.roomNow()?.id !== room.id, "one cannot walk through an open door");
  live.key({ code: "KeyW" }, false);
  live.key(null, false);
  const [cx, cy] = [room.x + room.w / 2, room.y + room.d / 2];
  const ray = (x, h, y) => { const l = Math.hypot(x - cx, h - 1.6, y - cy); return { from: { x: cx, y: 1.6, z: cy }, way: { x: (x - cx) / l, y: (h - 1.6) / l, z: (y - cy) / l } }; };
  for (const [side, x, y] of [["N", cx + 1, room.y], ["S", cx + 1, room.y + room.d], ["W", room.x, cy + 1], ["E", room.x + room.w, cy + 1]]) {
    const at = livings.placeOn(room, plan.walls(1), ray(x, 1.9, y), 0, plan.storey - shapes.SLAB);
    is(at?.side === side && Math.abs(at.high - 1.9) < 0.1 && Math.abs(at.at - ("NS".includes(side) ? room.w : room.d) / 2 - 1) < 0.1, `a press on the wall ${side} is read as ${JSON.stringify(at)}`);
  }
  const floor = livings.placeOn(room, plan.walls(1), ray(cx + 1, 0, cy - 1), 0, 3.3);
  is(floor && !floor.side && Math.abs(floor.x - room.w / 2 - 1) < 0.02, `a press on the floor is read as ${JSON.stringify(floor)}`);
}

{ // the rules: each event once, once for each visit, and nothing that leads somebody away without a press
  const text = { do: "text", text: "x" };
  const rules = [{ id: "a", when: { does: "enter", what: "kind:library" }, then: [text, { do: "walk", part: "p1" }], once: true }, { id: "b", when: { does: "near", what: "item:i1", within: 2 }, then: [text] }, { id: "c", when: { does: "touch", what: "thing:counter" }, then: [text] },
    { id: "d", when: { does: "leave", what: "tag:Quiet" }, then: [text] }, { id: "e", when: { does: "start", what: "building" }, then: [text] }, { id: "f", when: { does: "enter", what: "building" }, then: [text], off: true }, { id: "g", when: { does: "enter", what: "floor:2" }, then: [text] }];
  const e = engine.make({ rules, spots: () => [{ id: "i1", floor: 1, room: "hall", x: 5, y: 5 }] });
  const [hall, books, up] = [{ id: "hall", kind: "lobby", floor: 1 }, { id: "books", kind: "library", floor: 1, tags: ["quiet"] }, { id: "up", kind: "office", floor: 2 }];
  const at = (room, x = 0, y = 0) => e.tick({ floor: room.floor, x, y, room }, 2).map((a) => a.rule).join("");
  const seen = [at(hall), at(hall), at(hall, 5, 4), at(hall, 5, 4), at(hall, 5, 9), at(hall, 5, 6), at(books), at(hall), at(books), at(up), at(up)].join(",");
  is(seen === "e,,b,,,b,aa,d,,dg,", `the rules answered ${seen}`);
  e.forget();
  is(e.tick({ floor: 1, x: 0, y: 0, room: books }, 2).find((a) => a.do === "walk").alone === false, "a rule leads somebody away without asking");
  is(e.touch({ thing: "counter", room: hall })[0]?.alone === true && !e.touch({ thing: "shelf" }).length, "using a thing");
  is(engine.inWords(rules[0], (w) => w).startsWith("When somebody comes into kind:library: show"), "a rule in words");
}

(async () => { // what lies over the picture, with the invented university of the file to try
  const [given] = plans;
  const view = visit(given);
  const { live } = view;
  const stage = new Node("div");
  stage.append(new Node("canvas"));
  const did = [];
  const hooks = { url: (f) => `file:${f}`, room: (p) => (p.code ? { short: "Free", lines: [`room ${p.code}`], buttons: [{ label: "Book this room", act: "bookRoom", id: p.id }] } : null), pages: () => [], way: (p) => { did.push(`way ${p.kind}`); return true; }, outside: () => view.stand(null) };
  const play = playing.make(stage, view, hooks);
  view.connect(play);
  play.own({ ...given.own, look: { logo: "x" } });
  const box = (c) => stage.querySelector(`.${c}`);
  const card = () => (box("play-card").hidden ? "" : box("play-card").textContent);
  const press = (text) => { const b = stage.querySelectorAll("button").find((x) => x.textContent.includes(text) && !x.hidden); if (b) b.click(); else say(`there is no button "${text}" beside "${card().slice(0, 200)}"`); };
  const part = (kind) => given.layout.parts.find((p) => p.kind === kind);
  view.stand(part("lobby"));
  view.run(1);
  is(card().includes("invented"), `no welcome: ${card()}`);
  press("What is here");
  press("Open day");
  view.run(6);
  is(card().includes("Every Saturday") && card().includes("Walk to"), `the stand says ${card()}`);
  press("Show the way");
  is(did.join() === "way library", `the way: ${did}`);
  press("Go to");
  press("Canteen");
  is(view.run(200, () => live.roomNow()?.kind === "canteen" && !live.isFollowing()), "nobody came to the canteen");
  press("What is here");
  press("Counter");
  view.run(8);
  is(card().includes("What would you like?") && card().includes("Book this room"), `the counter says ${card()}`);
  const offer = stage.querySelectorAll("button").find((b) => b.textContent === "Book this room");
  is(offer?.getAttribute("data-act") === "bookRoom", "booking is not the page's own action");
  view.stand(part("library"));
  view.run(1);
  is(card().includes("speak quietly"), `the library says ${card()}`);
  play.close();
  view.stand(part("classroom"));
  view.stand(part("library"));
  view.run(1);
  is(!card(), `once for each visit, but it says ${card()}`);
  play.close();
  view.stand(part("lift"));
  view.run(1);
  press("Floor 3");
  view.run(6);
  is(view.here().floor === 3 && live.roomNow().kind === "lift", "the lift did not come to floor 3");
  const lights = live.usable().find((t) => t.kind === "seat");
  is(Boolean(lights), "nothing to sit on");
  counts.own = view.own.places().length;
  is(!view.own.lost().length, `these have no place: ${view.own.lost()}`);

  // the editor: everything that can be added is accepted by the server as it is (the draft goes back to Python), and undo and throwing away work
  view.stand(part("lobby"));
  let saved = null;
  const now = { ...given.own, name: "Blue Kestrel University", look: { logo: "x", colour: "#17355c" } };
  const files = [{ file_id: "river", name: "River", kind: "picture", bytes: 1 }, { file_id: "welcome", name: "Welcome video", kind: "video", bytes: 1 }, { file_id: "bell", name: "Bell", kind: "sound", bytes: 1 }];
  view.mark = () => {};
  view.spotOf = (id) => ({ x: 1, y: 1, high: 1, id });
  view.paletteOf = (p) => (p.thing ? looks.paletteOf(p.thing) : { colors: [...(p.colors || [])].map((c) => ({ hex: looks.hexOf(c), skin: "" })), skins: [...(p.skins || [])] });
  const known = new Map(); // the view keeps its floors too, until something on them changes
  view.pieces = () => { const p = drawn(); const key = `${view.isInside() ? view.here().floor : "out"} ${JSON.stringify([view.content?.looks, view.content?.rooms, view.content?.outside])}`; if (known.has(key)) return known.get(key); const all = view.isInside() ? [drawing.openFloor(p, view.here().floor, true, false, { live: true, dark: new Set() })] : [drawing.ground(p, false), ...Array.from({ length: p.floors }, (_, n) => drawing.outsideOf(p, n + 1, false))]; known.set(key, [...all.flatMap((g) => [...g.pile.pieces.values()]), { id: "out.sky.0", what: "sky", part: "out", side: "" }]); return known.get(key); };
  const editor = editing.make(play, view, { lists, get: () => now, try: (d) => { view.content = d || now; }, save: async (d) => { saved = d; return { ...now, ...d }; }, files: async () => ({ files, used: 1, most: 2 }), upload: async () => files[0], remove: async () => {}, url: (f) => f, done: () => did.push("done") });
  await new Promise((r) => setImmediate(r));
  const on = (text) => { const b = editor.panel.querySelectorAll("button").find((x) => x.textContent.includes(text)); if (b) b.click(); else say(`the editor has no button "${text}": ${editor.panel.textContent.slice(0, 160)}`); };
  const before = editor.draft.items.length;
  for (const what of ["Picture", "Screen with", "Notice", "Logo", "Stand with", ...Object.values(lists.things)]) { on("Add something in"); on(what); on("Back"); }
  is(editor.draft.items.length === before + 5 + Object.keys(lists.things).length, `the editor added ${editor.draft.items.length - before} things`);
  on("What happens when");
  on("Add a rule");
  for (const [event] of Object.entries(lists.events)) { const s = editor.panel.querySelectorAll("select")[0]; s.value = event; s.dispatch("change"); }
  on("Back");
  on("Back");
  for (const action of Object.keys(lists.actions)) { on("What happens when"); on("Add a rule"); const all = editor.panel.querySelectorAll("select"); const s = all[all.length - 1]; s.value = action; s.dispatch("change"); if (action === "link") { const u = editor.panel.querySelectorAll("input").find((i) => i.type === "url"); u.value = "https://example.edu/"; u.dispatch("change"); } on("Back"); on("Back"); }
  on("Save for everybody");
  await new Promise((r) => setImmediate(r));
  is(saved && !mistakes.length, "nothing was saved");
  on("Undo");
  is(JSON.stringify(editor.draft.items) === JSON.stringify(saved?.items), "undo goes back behind what was saved");
  on("Add something in"); on("Sofa"); on("Undo");
  is(editor.draft.items.length === saved?.items.length, "undo");
  // every part of a room and of the outside, from the list, with every control that it has: what comes out goes to the server as well
  const drawn = () => { const plan = view.plan(); const p = drawing.planOf({ parts: plan.parts, storey: plan.storey, floors: plan.floors, size: given.layout.size, own: editor.draft }); plan.usual = p.usual; return p; };
  const body = () => editor.panel.querySelector(".edit-body");
  const labels = () => body().querySelectorAll("button").map((b) => b.textContent);
  const used = new Set();
  let at_once = 0;
  for (const where of ["classroom", "corridor", "lift", "hostel_room", "lobby", "stairs", ""]) {
    const p = part(where);
    if (where && !p) continue;
    if (p) view.stand(p); else view.stand(null);
    editor.parts.drop();
    if (labels().includes("‹ Back")) on("Back");
    on("Every part");
    const list = labels().filter((l) => l !== "‹ Back" && !l.startsWith("All parts"));
    is(list.length > 5, `only ${list} in ${where || "the outside"}`);
    for (const label of list) {
      if (used.has(label.replace(/ ?\(\d+\).*| ?changed| ?taken away/g, ""))) continue;
      used.add(label.replace(/ ?\(\d+\).*| ?changed| ?taken away/g, ""));
      const b = body().querySelectorAll("button").find((x) => x.textContent === label);
      if (!b) { say(`no ${label} any more`); continue; }
      b.click();
      const count = body().querySelectorAll("input, select").length;
      for (let n = 0; n < count; n += 1) {
        const c = body().querySelectorAll("input, select")[n];
        if (!c || c.className === "edit-scope") continue;
        if (c.type === "color") c.value = "#2563eb"; else if (c.type === "range") c.value = Number((Number(c.min) + Math.round(((Number(c.max) - Number(c.min)) * 0.75) / Number(c.step)) * Number(c.step)).toFixed(3)); // as a browser does it else { const all = c.querySelectorAll("option").map((o) => o.value).filter(Boolean); if (all.length) c.value = all[n % all.length]; }
        const before = JSON.stringify(editor.draft.looks);
        c.dispatch("change");
        if (JSON.stringify(editor.draft.looks) !== before) at_once += 1;
      }
      for (const s of body().querySelectorAll(".edit-slider")) is(s.querySelector("input").getAttribute("aria-valuetext") === s.querySelector("output").textContent, `${label}: what is read out is not what is written`);
      const away = body().querySelectorAll("button").find((x) => /^Take /.test(x.textContent));
      if (away) { away.click(); const back = labels().find((l) => /^Bring (it|them) back$/.test(l)); is(back, `${label} does not come back`); if (back) on(back); }
      if (label.startsWith("Lamp")) on(labels().find((l) => /^Reset /.test(l)));
      on("All parts");
    }
  }
  counts.changed = at_once;
  counts.used = used.size;
  const { looks: many } = editor.draft;
  // pressing: a wall gives its page, and from there something can be hung on it
  view.stand(part("classroom"));
  const wall = view.pieces().find((q) => q.what === "wall" && q.part === part("classroom").id);
  view.pick = () => ({ piece: wall, at: 2, x: 1, y: 1, high: 1 });
  const { x, y, yaw } = view.here();
  editor.pressed({ from: { x, y: 1.6, z: y }, way: { x: Math.sin(yaw), y: 0, z: Math.cos(yaw) } });
  is(body().textContent.includes("Hang something on this wall"), `pressing a wall gives ${body().textContent.slice(0, 80)}`);
  on("Hang something");
  is(labels().some((l) => l === "Notice"), "nothing to hang on a wall");
  editor.panel.querySelector(".play-close").click();
  on("Throw them away");
  is(did.at(-1) === "done", "the editor does not close");
  process.stdout.write(JSON.stringify({ mistakes, counts, saved, looks: many }));
  process.exit(0);
})().catch((err) => { process.stderr.write(String(err.stack)); process.exit(1); });
