/*
 * What one can use in the detailed 3D view: doors, the lift, light switches, boards, furniture, and what an institution has put there itself
 * (backend/interiors.py). Which things there are in a room, where they are, and what moves. Only numbers and bodies: nothing here draws
 * and nothing here decides what happens, that is in building_play.js and building_rules.js.
 */
const buildingLive = (() => {
  const { THICK, OUT, isAlong, holds, frameOf } = buildingShapes;
  const { Solids } = buildingFurniture;

  /** Furniture that does something, by its name: what it is, and what people read. `sits`: how high one sits on it, and how far from its middle. */
  const USES = {
    counter: ["counter", "Counter"], shelf: ["shelf", "Book shelf"], shelf_2: ["shelf", "Book shelf"], shelf_3: ["shelf", "Book shelf"], reception: ["reception", "Reception"], treadmill: ["sport", "Treadmill"], weights: ["sport", "Weights"], basket: ["sport", "Basket"],
    computer_desk: ["computer", "Computer"], lab_bench: ["bench", "Laboratory bench"], server_rack: ["machine", "Server"], electric_box: ["machine", "Electric box"], toilet: ["washroom", "Toilet"], basin: ["washroom", "Wash basin"], extinguisher: ["safety", "Fire extinguisher"],
    air_conditioner: ["machine", "Air conditioning"], switches: ["light", "Lights"], clock: ["clock", "Clock"], lectern: ["lectern", "Lectern"], teacher_desk: ["lectern", "Desk"], bin: ["bin", "Bin"],
    sofa: ["seat", "Sofa"], bench: ["seat", "Bench"], bed: ["seat", "Bed"], double_bed: ["seat", "Bed"], office_chair: ["seat", "Chair"], green_chair: ["seat", "Chair"], desk_for_two: ["seat", "Desk"], exam_desk: ["seat", "Desk"], lecture_seat: ["seat", "Seat"], cinema_seat: ["seat", "Seat"],
    office_desk: ["seat", "Desk"], study_desk: ["seat", "Desk"], canteen_table: ["seat", "Table"], reading_table: ["seat", "Table"], round_table: ["seat", "Table"],
  };
  const HANGS = { notices: ["notices", "Notice board"], food: ["food", "Menu"] }; // of what is on the walls
  /** How large a thing is, to press on it: half as wide, how high, half as deep. Everything else is about a metre. */
  const SIZES = { switches: [0.12, 0.12, 0.12], clock: [0.22, 0.4, 0.15], extinguisher: [0.2, 0.7, 0.2], air_conditioner: [0.5, 0.35, 0.3], shelf: [0.5, 2, 0.28], shelf_2: [0.5, 2, 0.28], shelf_3: [0.5, 2, 0.28], counter: [0.6, 1.3, 0.35], reception: [1.15, 1.4, 1], server_rack: [0.35, 2, 0.5], basket: [0.6, 3.2, 0.6], bed: [0.47, 0.8, 1], double_bed: [0.8, 0.8, 1], sofa: [1.05, 0.8, 0.4], lab_bench: [1.2, 1, 0.75] };

  const box = (x, y, low, dx, high, dy) => [x - dx, low, y - dy, x + dx, high, y + dy];
  const middleOf = (b) => ({ x: (b[0] + b[3]) / 2, h: (b[1] + b[4]) / 2, y: (b[2] + b[5]) / 2 });
  /** What hangs flat on a wall, as a box to press on. */
  const flat = ({ along, at, look, from, to, low, high }) => (along ? [from, low, Math.min(at, at + look * 0.12), to, high, Math.max(at, at + look * 0.12)] : [Math.min(at, at + look * 0.12), low, from, Math.max(at, at + look * 0.12), high, to]);

  /**
   * Everything that can be used on this floor: [{id, kind, label, rooms: ids of the parts from where one reaches it, x, y, h: its middle, box, ...}]. `things`, `hanging` and `writing` are
   * what openFloor() has put there, with the part they are in; `moving` are its doors; `own` what the institution has added on this floor, with its place from spotOf().
   */
  function find({ parts, walls, things = [], hanging = [], moving = [], own = [], lit = true }) {
    const found = [];
    const add = (id, kind, label, rooms, b, more = {}) => found.push({ id, kind, label, rooms, box: b, ...middleOf(b), ...more });
    const nameOf = (p) => (p ? p.code || p.name : "");
    for (const d of moving) {
      const { w, o } = d;
      const both = [w.a, w.b].filter(Boolean);
      const mine = both.find((p) => p.id === o.room) || both[0];
      const b = w.along ? [o.from, 0, w.at - 0.2, o.to, d.top, w.at + 0.2] : [w.at - 0.2, 0, o.from, w.at + 0.2, d.top, o.to];
      if (d.slides) add(d.id, "lift", "Lift", both.filter((p) => p !== mine).map((p) => p.id), b, { door: d.id, part: mine.id });
      else add(d.id, "door", o.style === "stairs" ? "Door to the stairs" : `Door of ${nameOf(mine)}`, both.map((p) => p.id), b, { door: d.id, part: mine.id });
    }
    for (const w of walls) for (const o of w.openings) if (o.style === "entrance") { const p = w.a || w.b; add(`exit ${w.along} ${w.at} ${o.from}`, "exit", "Way out", [p.id], w.along ? [o.from, 0, w.at - 0.3, o.to, o.high, w.at + 0.3] : [w.at - 0.3, 0, o.from, w.at + 0.3, o.high, o.to], { part: p.id }); }
    for (const p of parts) {
      if (p.kind === "lift") { const [x, y] = [p.x + p.w / 2, p.y + p.d / 2]; add(`panel ${p.id}`, "panel", "Choose a floor", [p.id], box(x, y, 0.9, p.w / 2, 1.5, p.d / 2), { part: p.id }); }
      if (p.kind === "stairs" && p.doors[0]) { const [x, y] = [p.x + p.w / 2, p.y + p.d / 2]; add(`stairs ${p.id}`, "stairs", "Stairs", [p.id], box(x, y, 0, p.w / 2, 1.5, p.d / 2), { part: p.id }); }
    }
    things.forEach((t, n) => {
      const is = USES[t.name];
      const p = parts[t.room];
      if (!is || !p || (is[0] === "light" && !lit)) return;
      const [dx, high, dy] = SIZES[t.name] || [0.5, 1, 0.45];
      const turned = Math.abs(Math.sin(t.turn)) > 0.7;
      const low = t.high || 0;
      add(`${t.name} ${p.id} ${n}`, is[0], is[1], [p.id], box(t.x, t.y, low - (low ? 0.1 : 0), turned ? dy : dx, low + high, turned ? dx : dy), { part: p.id, thing: t.name, turn: t.turn });
    });
    for (const one of hanging) {
      const is = one.board ? ["board", one.name === "slide" || one.dark ? "Screen" : "Board"] : HANGS[one.name];
      if (is) add(`${is[0]} ${one.room.id} ${one.from}`, is[0], is[1], [one.room.id], flat(one), { part: one.room.id });
    }
    for (const { item, spot } of own) add(`own ${item.id}`, "own", item.name || OWN[item.kind] || "", spot.part ? [spot.part] : [], spot.box, { part: spot.part, item, own: item.kind });
    return found;
  }

  // ---- what an institution has put there ------------------------------------------------------------
  const OWN = { logo: "Logo", picture: "Picture", screen: "Screen", text: "Notice", stand: "Stand", thing: "Object" };
  /** The walls of a room as one sees them from inside, in the order north, east, south, west: {w, side, at, look, from, to}. */
  function wallsOf(part, walls) {
    return walls.filter((w) => w.a === part || w.b === part || w.a?.id === part.id || w.b?.id === part.id).map((w) => {
      const look = (w.b && w.b.id === part.id) ? 1 : -1; // towards larger numbers when the room is below or on the right of its wall
      return { w, side: w.along ? (look > 0 ? "N" : "S") : look > 0 ? "W" : "E", at: w.side ? w.at : w.at + (look * THICK.inside) / 2, look, from: w.from, to: w.to };
    });
  }
  const overlaps = (a, b, c, d) => a < d && b > c;
  /**
   * Where on a wall something of this size fits best: near the place that was asked for, not over a door, and not over a window if there is another place.
   * {wall, t} or null. `t` is the middle, along the wall.
   */
  function fitOn(part, walls, { side = "", at = null, wide, low, high }) {
    const mine = wallsOf(part, walls).filter((m) => !side || m.side === side);
    let best = null;
    for (const m of mine) {
      const [a, b] = [m.from + wide / 2 + 0.12, m.to - wide / 2 - 0.12];
      if (b < a) continue;
      const want = at === null ? (a + b) / 2 : Math.max(a, Math.min(b, (m.w.along ? part.x : part.y) + at));
      for (let n = 0; n <= Math.ceil((b - a) / 0.2) * 2; n += 1) {
        const t = want + (n % 2 ? 1 : -1) * Math.ceil(n / 2) * 0.2;
        if (t < a - 0.001 || t > b + 0.001) continue;
        const over = m.w.openings.filter((o) => overlaps(t - wide / 2, t + wide / 2, o.from, o.to) && overlaps(low, high, o.low, o.high));
        if (over.some((o) => o.kind === "door")) continue;
        const cost = Math.abs(t - want) + (over.length ? 6 : 0) + (side || !m.w.side ? 0 : 0.5);
        if (!best || cost < best.cost) best = { cost, wall: m, t };
      }
    }
    return best;
  }
  /**
   * The place of an item in the building: {part, floor, along, at, look, from, to, low, high, box} for what hangs, {part, floor, x, y, turn, box} for what stands,
   * or null if its room is gone. `high` of an item is where its middle hangs; `tall` its height, which the picture in it may decide.
   */
  function spotOf(item, plan, tall = null) {
    if (item.spot === "entrance") {
      const all = plan.walls(1).filter((q) => q.side).flatMap((q) => q.openings.filter((o) => o.style === "entrance").map((o) => [q, o])); // the entrance hall first, not the end of a corridor
      const [w, o] = all.find(([q]) => (q.a || q.b)?.kind === "lobby") || all[0] || [];
      if (!w) return null;
      const out = OUT[w.side];
      const wide = item.wide || 1.6;
      const at = w.at + out * (THICK.outside + 1.8);
      const middle = (o.from + o.to) / 2;
      const low = 3.62;
      const spot = { part: "", floor: 1, outside: true, along: w.along, at, look: out, from: middle - wide / 2, to: middle + wide / 2, low, high: low + (tall || wide * 0.6) };
      return { ...spot, box: flat(spot) };
    }
    const part = plan.parts.find((p) => p.id === item.part);
    if (!part) return null;
    if (item.kind === "thing" || item.kind === "stand") {
      const keep = (v, a, b) => Math.max(a, Math.min(b, v));
      const [x, y] = [part.x + keep(item.x ?? part.w / 2, 0.3, part.w - 0.3), part.y + keep(item.y ?? part.d / 2, 0.3, part.d - 0.3)];
      const [dx, high, dy] = item.kind === "stand" ? [0.45, 2, 0.25] : SIZES[item.thing] || [0.5, 1, 0.5];
      const turn = ((item.turn || 0) * Math.PI) / 180;
      const turned = Math.abs(Math.sin(turn)) > 0.7;
      const k = item.size || 1;
      return { part: part.id, floor: part.floor, x, y, turn, box: box(x, y, 0, (turned ? dy : dx) * k, high * k, (turned ? dx : dy) * k) };
    }
    const room = plan.storey - buildingShapes.SLAB;
    const wide = item.wide || 1.2;
    const h = Math.min(tall || wide * 0.6, room - 0.3);
    const middle = Math.max(h / 2 + 0.1, Math.min(room - h / 2 - 0.08, item.high || 1.7));
    const [low, high] = [middle - h / 2, middle + h / 2];
    const found = fitOn(part, plan.walls(part.floor), { side: item.side || "", at: item.at ?? null, wide, low, high }) || fitOn(part, plan.walls(part.floor), { wide: Math.min(wide, 0.8), low, high });
    if (!found) return null;
    const { wall, t } = found;
    const spot = { part: part.id, floor: part.floor, side: wall.side, along: wall.w.along, at: wall.at, look: wall.look, from: t - wide / 2, to: t + wide / 2, low, high };
    return { ...spot, box: flat(spot) };
  }
  /** Whether something that hangs would be behind or in front of what the institution has hung there. */
  const hides = (own, part, one) => own.some(({ spot }) => spot.part === part.id && spot.look && spot.along === one.along && Math.abs(spot.at - one.at) < 0.4 && overlaps(spot.from - 0.05, spot.to + 0.05, one.from, one.to) && overlaps(spot.low - 0.05, spot.high + 0.05, one.low, one.high));
  /** Made-up furniture gives way to what the institution has put there, and a room it wants to furnish itself is empty. Changes `what` of furnish(). */
  function makeRoom(part, what, own, empty) {
    const mine = own.filter(({ spot }) => spot.part === part.id && !spot.look).map(({ spot }) => spot.box);
    if (empty) { what.things = []; what.boxes = []; what.writing = []; }
    else if (mine.length) what.things = what.things.filter((t) => !mine.some((b) => overlaps(b[0], b[3], t.x - 0.3, t.x + 0.3) && overlaps(b[2], b[5], t.y - 0.3, t.y + 0.3)));
    return what;
  }
  /**
   * What a ray from somewhere in a room meets of the room itself: {part, side, at, high} on a wall, {part, x, y} on the floor, both counted from the corner of the room
   * as in an item, or null. `base`: how high the floor lies.
   */
  function placeOn(part, walls, { from, way }, base, high) {
    let best = null;
    const round = (n) => Math.round(n * 100) / 100;
    for (const m of wallsOf(part, walls)) {
      const [c, k, a, b] = m.w.along ? [from.z, way.z, from.x, way.x] : [from.x, way.x, from.z, way.z];
      const t = (m.at - c) / k;
      if (!(t > 0) || k * m.look > 0 || (best && best.t < t)) continue;
      const [along, up] = [a + b * t, from.y + way.y * t - base];
      if (along < m.from - 0.05 || along > m.to + 0.05 || up < 0 || up > high) continue;
      best = { t, spot: { part: part.id, side: m.side, at: round(along - (m.w.along ? part.x : part.y)), high: round(up) } };
    }
    const t = (base - from.y) / way.y;
    if (t > 0 && (!best || t < best.t)) { const [x, y] = [from.x + way.x * t, from.z + way.z * t]; if (holds(part, x, y)) best = { t, spot: { part: part.id, x: round(x - part.x), y: round(y - part.y) } }; }
    return best && best.spot;
  }

  // ---- bodies of what moves ----------------------------------------------------------------------------------
  /** A leaf of a door: its hinge is at 0, it goes along x for `long` metres. */
  function leaf(long, high, style) {
    const s = new Solids();
    const [a, b, z] = [0.004, long - 0.004, 0.021];
    if (style === "plain") s.as("wood").box(a, 0.01, -z, b, high, z, 0xc08a58);
    else if (style === "glass") {
      const e = 0.055;
      s.as("steel").box(a, 0.01, -z, a + e, high, z, 0x59636f).box(b - e, 0.01, -z, b, high, z, 0x59636f).box(a + e, high - e, -z, b - e, high, z, 0x59636f).box(a + e, 0.01, -z, b - e, 0.12, z, 0x59636f);
      s.as("glass").box(a + e, 0.12, -0.005, b - e, high - e, 0.005, 0xbfe0ec, { faces: "zZ" });
    } else if (style === "stairs") {
      s.as("things").box(a, 0.01, -z, b, 1.05, z, 0x93a3b0).box(a, 1.75, -z, b, high, z, 0x93a3b0).box(a, 1.05, -z, long * 0.3, 1.75, z, 0x93a3b0).box(long * 0.7, 1.05, -z, b, 1.75, z, 0x93a3b0);
      s.as("glass").box(long * 0.3, 1.05, -0.004, long * 0.7, 1.75, 0.004, 0xbfe0ec, { faces: "zZ" });
    } else {
      s.as("wood").box(a, 0.01, -z, b, high, z, 0xc08a58);
      for (const [y0, y1] of [[0.32, 0.92], [1.12, high - 0.18]]) for (const k of [-1, 1]) { const [f, g] = [k * z, k * (z + 0.006)]; const t = 0.022; for (const [p, q, r, u] of [[0.13, y0, long - 0.13, y0 + t], [0.13, y1 - t, long - 0.13, y1], [0.13, y0, 0.13 + t, y1], [long - 0.13 - t, y0, long - 0.13, y1]]) s.box(p, q, Math.min(f, g), r, u, Math.max(f, g), 0x9c6c42); }
      s.as("steel").box(a, 0.012, -z - 0.002, b, 0.2, z + 0.002, 0xb4babf, { faces: "zZ" });
    }
    for (const k of [-1, 1]) s.as("steel").post(long - 0.075, 1.0, k * (z + 0.006), 0.012, 0.027, 0xc7ccd1, { axis: "z", sides: 14 }).tube([[long - 0.075, 1.006, k * z], [long - 0.075, 1.006, k * (z + 0.055)], [long - 0.19, 1.006, k * (z + 0.055)]], 0.0085, 0xc7ccd1, { sides: 7, round: 0.02 });
    return s;
  }
  /** Half of the door of a lift: 0 is where it meets the frame when it is shut. */
  function slider(long, high) { const s = new Solids(); s.as("steel").box(0, 0.01, -0.018, long - 0.002, high, 0.018, 0xc3cad0); s.as("things").box(long - 0.008, 0.01, -0.019, long - 0.002, high, 0.019, 0x59636f); return s; }
  /** The inside of a lift: panels, a mirror at the back, rails and the buttons beside the door. `put(surface)` gives the solids for a surface. */
  function cabin(part, base, high, put) {
    const front = part.doors[0]?.side || "S";
    const frame = frameOf(part, front);
    const { wide, deep } = frame;
    const at = (on, u0, v0, u1, v1, low, top, color, more) => { const [[x0, y0], [x1, y1]] = [frame.at(u0, v0), frame.at(u1, v1)]; put(on).box(Math.min(x0, x1), base + low, Math.min(y0, y1), Math.max(x0, x1), base + top, Math.max(y0, y1), color, more); };
    const top = Math.min(high - 0.1, 2.45);
    const STEEL = 0x98a2aa;
    at("things", 0.02, 0.03, wide - 0.02, deep - 0.02, 0.0, 0.02, 0x4b5259);
    for (const [u0, u1] of [[0.02, 0.05], [wide - 0.05, wide - 0.02]]) for (let n = 0; n < 3; n += 1) at("steel", u0, 0.08 + (n * (deep - 0.14)) / 3, u1, 0.06 + ((n + 1) * (deep - 0.14)) / 3, 0.12, top, STEEL);
    at("steel", 0.05, deep - 0.05, wide - 0.05, deep - 0.02, 0.12, 0.95, STEEL);
    at("mirror", 0.12, deep - 0.055, wide - 0.12, deep - 0.05, 1.0, 2.0, 0xe9eef2);
    at("steel", 0.05, deep - 0.05, wide - 0.05, deep - 0.02, 2.05, top, STEEL);
    at("steel", 0.14, deep - 0.12, wide - 0.14, deep - 0.09, 0.9, 0.94, 0xd5dbe0);
    for (const u of [0.09, wide - 0.12]) at("steel", u, 0.3, u + 0.03, deep - 0.12, 0.9, 0.94, 0xd5dbe0);
    at("paint", 0.02, 0.02, wide - 0.02, deep - 0.02, top, top + 0.04, 0xe8eaec);
    at("lamp", wide * 0.22, deep * 0.25, wide * 0.78, deep * 0.75, top - 0.012, top - 0.004, 0xfffbef, { faces: "y" });
    // the buttons are on the wall on the right of somebody who looks at the door
    at("things", 0.05, 0.22, 0.066, 0.42, 0.85, 1.5, 0x2a3038);
    for (let n = 0; n < 4; n += 1) for (const v of [0.27, 0.34]) at("lamp", 0.066, v, 0.072, v + 0.035, 0.95 + n * 0.1, 0.985 + n * 0.1, 0xffe9b0);
    at("lamp", 0.066, 0.27, 0.07, 0.375, 1.38, 1.45, 0x8fd0ff);
  }
  /** Somebody can come out of a room only through its door: whether a ray from inside `room` may reach a thing. */
  const reaches = (thing, roomId) => thing.rooms.includes(roomId);
  const angle = (from, to) => Math.atan2(Math.sin(to - from), Math.cos(to - from));
  /** How the leaf of a door lies: `share` 0 shut, 1 open. The angle around its hinge. */
  function turnOf(d, k, share) {
    const shut = d.w.along ? (k > 0 ? 0 : Math.PI) : -k * (Math.PI / 2);
    const open = d.w.along ? -d.o.into * (Math.PI / 2) : d.o.into > 0 ? 0 : Math.PI;
    return shut + angle(shut, open) * share * 0.98;
  }

  return { USES, OWN, SIZES, hides, makeRoom, find, fitOn, spotOf, wallsOf, placeOn, leaf, slider, cabin, reaches, turnOf, holds, isAlong };
})();
