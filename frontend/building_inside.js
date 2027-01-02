/*
 * Somebody walks in the detailed 3D view: with the keys, with a finger, or to a place that was pressed. Doors open before them, the lift takes
 * them to another floor, the stairs too. Used by building_3d.js, which draws. What a thing does when it is used is decided in building_play.js.
 */
const buildingInside = (scene) => {
  const { inside, set, plan, kept, again, draw, setDoor, stays, dark, tell, calm, camera, THREE, EYES } = scene;
  const { step, after, nearest, pathOn, wayTo, floorOf, atDoor } = buildingWalk;
  const SPEED = { slow: 1.1, normal: 1.8, fast: 2.8 };
  const REACH = 2.4; // metres to what one uses with a key or the button
  const FAR = 7; // and to what one presses
  const floors = new Map();
  const rules = { doors: "near", speed: "normal" }; // an institution can change them, see set()
  let added = []; // things that the institution has put on the floor: {thing or "stand", x, y, turn, floor}
  let extra = () => []; // what else can be used on a floor, as from buildingLive.find()
  let drive = { ahead: 0, side: 0, turn: 0 };
  const flow = { ahead: 0, side: 0, turn: 0 }; // how fast they go now: nobody starts or stops at once
  let leaps = false; // somebody is somewhere else at once: the view does not go there through the walls
  const held = new Map(); // keys, and since when
  let route = null; // {points, done, keep}
  let riding = null; // {to, shaft, part, since, long}
  const cabins = new Map(); // shaft -> {floor, coming: until when}
  const wants = new Map(); // door -> open or shut, by hand
  let last = { floor: 0, room: "", aim: "" };
  let clock = 0;

  /** Where one can walk on a floor. */
  function walkOn(f) {
    if (f < 1 || f > plan().floors) return null;
    if (!floors.has(f)) {
      const [parts, walls] = [plan().on(f), plan().walls(f)];
      const [things, boxes] = [[], []];
      parts.forEach((p, n) => {
        const what = p.kind === "corridor" ? buildingFurniture.furnishCorridor(p, walls, n) : buildingFurniture.furnish(p, buildingShapes.frameOf(p, buildingShapes.frontOf(p)), plan().storey);
        const { looks = buildingLooks.make() } = plan();
        buildingLooks.tag(p, what.things);
        const placed = buildingLooks.boxes(p, what.boxes, looks);
        buildingLive.makeRoom(p, what, plan().own?.(f) || [], plan().emptied?.has(p.id));
        things.push(...buildingLooks.dress(p, what.things, looks));
        boxes.push(...(what.boxes.length ? placed.map(([b]) => b) : []));
      });
      things.push(...added.filter((t) => t.floor === f).map((t) => ({ name: t.name, x: t.x, y: t.y, turn: t.turn, size: t.size })));
      const printOf = (name) => (name === "stand" ? [-0.35, -0.2, 0, 0.2, 0.35].map((x) => ({ x, y: 0, dark: 1 })) : buildingFurniture.THINGS[name] ? buildingLight.printOf(name, buildingFurniture.thing(name, false)) : buildingFine.FINE[name] ? buildingLight.printOf(name, buildingFine.thing(name)) : []);
      floors.set(f, floorOf({ parts, walls, things, boxes, printOf, storey: plan().storey, up: f < plan().floors, down: f > 1 }));
    }
    return floors.get(f);
  }
  const roomNow = () => { const i = inside(); return i && plan().on(i.floor).find((p) => scene.holds(p, i.x, i.y)); };
  const group = () => inside() && kept.get(`inside ${inside().floor}`);
  const doors = () => group()?.userData.doors || [];
  const middleOf = (d) => (d.w.along ? [(d.o.from + d.o.to) / 2, d.w.at] : [d.w.at, (d.o.from + d.o.to) / 2]);
  const partOf = (d) => [d.w.a, d.w.b].find((p) => p && p.id === d.o.room);

  // ---- doors and the lift -----------------------------------------------------------------------
  function wanted(d, i) {
    const [mx, my] = middleOf(d);
    const [dx, dy] = [mx - i.x, my - i.y];
    const far = Math.hypot(dx, dy);
    if (d.slides) {
      const part = partOf(d);
      if (riding) return 0;
      const cabin = cabins.get(part.shaft || part.id) || { floor: 1, coming: 0 };
      return cabin.floor === i.floor && clock >= cabin.coming && far < 2.3 ? 1 : 0;
    }
    if (rules.doors === "open") return 1;
    if (wants.has(d.id)) return wants.get(d.id) ? 1 : 0;
    if (rules.doors === "touch" && !route) return 0;
    if (far > 2.1) return 0;
    if (d.share > 0.02) return 1; // it stays open until they are through
    const [wx, wy] = route ? [route.points[0].x - i.x, route.points[0].y - i.y] : [Math.sin(i.yaw), Math.cos(i.yaw)];
    const long = Math.hypot(wx, wy) || 1;
    const straight = far < 0.5 || (dx * wx + dy * wy) / (far * long) > 0.55;
    return far < 1.55 && straight ? 1 : 0;
  }
  function moveDoors(dt) {
    const i = inside();
    let moving = false;
    for (const d of doors()) {
      const want = wanted(d, i);
      if (Math.abs(d.share - want) < 0.001) continue;
      const by = calm ? 1 : dt * (d.slides ? 1.2 : 1.8);
      const share = want > d.share ? Math.min(want, d.share + by) : Math.max(want, d.share - by);
      setDoor(d, share);
      stays.set(d.id, share);
      if (share === want || scene.smooth?.()) scene.shadows();
      if (share !== want) moving = true;
    }
    return moving;
  }
  const isShut = (d) => { const door = doors().find((o) => o.w.at === d.at && o.w.along === d.along && Math.abs(o.o.from - d.from) < 0.01); return Boolean(door) && door.share < 0.55; };
  /** The lift comes to this floor. Says whether it is there already. */
  function call(part) {
    const key = part.shaft || part.id;
    const cabin = cabins.get(key) || { floor: 1, coming: 0 };
    if (cabin.floor === inside().floor) return true;
    cabins.set(key, { floor: inside().floor, coming: clock + (calm ? 0.2 : Math.min(3.5, 0.9 + 0.5 * Math.abs(cabin.floor - inside().floor))) });
    again();
    return false;
  }
  /** With the lift one is in to another floor. */
  function ride(to, goesOn = false) {
    const part = roomNow();
    if (!part || part.kind !== "lift" || riding || to === inside().floor || to < 1 || to > plan().floors) return false;
    const there = plan().on(to).find((p) => p.kind === "lift" && (p.shaft ? p.shaft === part.shaft : Math.abs(p.x - part.x) + Math.abs(p.y - part.y) < 0.6));
    if (!there) return false;
    if (!goesOn) route = null;
    riding = { to, part, there, from: inside().floor, since: 0, long: calm ? 0.1 : 0.9 + 0.55 * Math.abs(to - inside().floor) };
    if (!scene.still) setTimeout(() => { if (riding?.to === to) scene.prepare(to); }, 350);
    tell({ lift: { from: riding.from, to, now: riding.from } });
    again();
    return true;
  }
  function rides(dt) {
    if (!riding) return false;
    const shut = doors().filter((d) => d.slides && partOf(d) === riding.part).every((d) => d.share < 0.02);
    if (!shut) return true;
    riding.since += dt;
    const share = Math.min(1, riding.since / riding.long);
    const now = Math.round(riding.from + (riding.to - riding.from) * share);
    if (now !== riding.shows) { riding.shows = now; tell({ lift: { from: riding.from, to: riding.to, now } }); }
    if (share < 1) return true;
    const { to, part, there } = riding;
    const i = inside();
    riding = null;
    cabins.set(part.shaft || part.id, { floor: to, coming: 0 });
    place({ floor: to, x: there.x + ((i.x - part.x) / part.w) * there.w, y: there.y + ((i.y - part.y) / part.d) * there.d, yaw: i.yaw, pitch: i.pitch, inLift: true });
    tell({ lift: null });
    return true;
  }

  // ---- being somewhere ----------------------------------------------------------------------------
  /** Somebody is at another place at once: another floor, another room. */
  function place({ floor, x, y, inLift = false, yaw = inside()?.yaw || 0, pitch = inside()?.pitch ?? -0.05 }) {
    const change = !inside() || inside().floor !== floor;
    set({ floor, x, y, yaw, pitch, high: 0 });
    leaps = true;
    if (!inLift) scene.fade?.();
    if (change) { tell({ floor }); draw(); } else scene.moved();
    says();
  }
  function says() {
    const i = inside();
    const room = roomNow();
    if (room && room.kind === "stairs" && !last.stairs) { // the next floor is made ready while somebody is on the stairs
      last.stairs = true;
      if (!scene.still) for (const [n, f] of [i.floor + 1, i.floor - 1].entries()) if (f >= 1 && f <= plan().floors) setTimeout(() => { if (inside()) scene.prepare(f); }, 250 + n * 900);
    }
    if (room && room.kind !== "stairs") last.stairs = false;
    if (i && (i.floor !== last.floor || (room && room.id !== last.room))) {
      last = { ...last, floor: i.floor, room: room?.id || last.room };
      scene.where();
      tell({ room: room || null, floor: i.floor });
    }
    const aim = aimed();
    if ((aim?.id || "") !== last.aim) { last.aim = aim?.id || ""; tell({ aim: aim || null }); }
  }
  /** Goes from here by these metres, as far as walls, furniture and shut doors allow. */
  function go(dx, dy, free = false) {
    const i = inside();
    const floor = walkOn(i.floor);
    const [x, y] = free ? [i.x + dx, i.y + dy] : step(floor, [i.x, i.y], [dx, dy], isShut);
    if (x === i.x && y === i.y) return false;
    const next = after(walkOn, i.floor, [i.x, i.y], [x, y]);
    if (next.floor !== i.floor) scene.carry?.(next.x - x, next.y - y, next.turn); // the view comes along to the same place of the other floor
    i.x = next.x;
    i.y = next.y;
    if (next.floor !== i.floor) {
      i.floor = next.floor;
      i.yaw += next.turn;
      i.high = walkOn(next.floor).heightAt(next.x, next.y);
      tell({ floor: next.floor });
      draw();
    } else {
      i.high = floor.heightAt(x, y);
      scene.moved();
    }
    i.eyes = 0;
    return true;
  }
  function roam(dt) {
    const i = inside();
    if (!i || riding) return Boolean(riding);
    const speed = SPEED[rules.speed] || SPEED.normal;
    const pushed = Boolean(drive.ahead || drive.side || drive.turn);
    if (route && !pushed) flow.ahead = flow.side = flow.turn = 0;
    const k = calm ? 1 : buildingSharp.closes(dt * 1000, pushed ? 95 : 70);
    for (const key of ["ahead", "side", "turn"]) { flow[key] += ((drive[key] || 0) - flow[key]) * k; if (!drive[key] && Math.abs(flow[key]) < 0.03) flow[key] = 0; }
    let moving = false;
    if (flow.turn) { i.yaw += flow.turn * 1.9 * dt; moving = true; }
    if (Math.hypot(drive.ahead, drive.side) > 0.06) halt();
    const much = Math.min(1, Math.hypot(flow.ahead, flow.side));
    if (much > 0.02) {
      const [s, c] = [Math.sin(i.yaw), Math.cos(i.yaw)];
      const far = (speed * dt * much * (drive.fast ? 1.8 : 1)) / Math.hypot(flow.ahead, flow.side);
      go((s * flow.ahead - c * flow.side) * far, (c * flow.ahead + s * flow.side) * far);
      return true;
    }
    if (!route) return moving;
    return follow(dt, speed * 1.25) || moving;
  }
  /** Along the way that was asked for: through doors as soon as they are open, up the stairs, and into the lift. */
  function follow(dt, speed) {
    const i = inside();
    route.since = (route.since || 0) + dt;
    const end = route.points.length === 1 && !route.points[0].lift ? Math.hypot(route.points[0].x - i.x, route.points[0].y - i.y) : Infinity;
    const gently = calm ? 1 : Math.min(1, 0.3 + route.since * 3.5) * Math.min(1, 0.22 + end * 1.4); // they set off and arrive without a jolt
    let left = calm && !route.keep ? Infinity : speed * dt * gently;
    for (let guard = 0; guard < 400 && route?.points.length; guard += 1) {
      const p = route.points[0];
      if (p.jump) { route.points.shift(); place({ floor: i.floor + p.jump, x: p.x, y: p.y }); return true; }
      const [dx, dy] = [p.x - i.x, p.y - i.y];
      const far = Math.hypot(dx, dy);
      if (far < 0.03) {
        if (p.lift && p.lift !== i.floor) { if (!riding) { const part = roomNow(); if (!part || part.kind !== "lift") { halt(); return false; } ride(p.lift, true); p.lift = 0; } return true; }
        route.points.shift();
        continue;
      }
      const shut = doors().find((d) => { // wait before a door that is not open yet
        const [mx, my] = middleOf(d);
        if (d.share > 0.6 || Math.hypot(mx - i.x, my - i.y) > 1.2) return false;
        const [a1, a2] = d.w.along ? [i.y, p.y] : [i.x, p.x];
        const t = (d.w.at - a1) / ((a2 - a1) || 1e-9);
        const at = d.w.along ? i.x + dx * t : i.y + dy * t;
        return t > 0 && t <= 1 && at > d.o.from && at < d.o.to;
      });
      if (shut) { if (shut.slides) call(partOf(shut)); if (calm) { setDoor(shut, 1); stays.set(shut.id, 1); continue; } face(p, dt); return true; }
      if (left < 1e-6) return true;
      const k = Math.min(left, far, 0.3) / far;
      face(p, dt);
      go(dx * k, dy * k, true);
      left -= far * k;
      if (inside() !== i) return true;
    }
    if (route?.points.length) return true;
    const done = route?.done;
    route = null;
    done?.();
    return false;
  }
  /** Looks towards the next place, slowly, so that nobody gets dizzy. */
  function face(p, dt) {
    const i = inside();
    const far = Math.hypot(p.x - i.x, p.y - i.y);
    const to = far < 0.35 && route?.points[1] && !route.points[1].jump ? route.points[1] : p;
    if (Math.hypot(to.x - i.x, to.y - i.y) < 0.12) return;
    const want = Math.atan2(to.x - i.x, to.y - i.y);
    const gap = Math.atan2(Math.sin(want - i.yaw), Math.cos(want - i.yaw));
    i.yaw += calm ? gap : gap * Math.min(1, dt * 3.2);
    const up = walkOn(i.floor).heightAt(i.x + Math.sin(want) * 0.6, i.y + Math.cos(want) * 0.6) - (i.high || 0);
    const pitch = Math.max(-0.42, Math.min(0.3, -0.05 + up * 0.55));
    i.pitch += (pitch - i.pitch) * Math.min(1, dt * 2.5);
  }
  function halt() { if (route) { route = null; tell({ stopped: true }); } }

  // ---- what one looks at --------------------------------------------------------------------------------
  const usable = () => { const g = group(); if (!g) return []; if (g.userData.all?.from !== extra) { g.userData.all = [...(g.userData.usable || []), ...extra(inside().floor)]; g.userData.all.from = extra; } return g.userData.all; };
  /** Everything in the room where somebody is, the nearest first, of a kind that is there many times only the nearest one. */
  function around() {
    const i = inside();
    const room = roomNow();
    if (!i || !room) return [];
    const seen = new Set();
    return usable().filter((t) => t.rooms.includes(room.id)).map((t) => ({ ...t, far: Math.hypot(t.x - i.x, t.y - i.y) })).sort((a, b) => a.far - b.far).filter((t) => { const key = ["seat", "shelf", "computer", "machine", "bench", "washroom", "sport", "counter", "bin"].includes(t.kind) ? `${t.kind} ${t.label}` : t.id; if (seen.has(key)) return false; seen.add(key); return true; });
  }
  /** What is in front of somebody and near enough to use it. */
  function aimed() {
    const i = inside();
    const room = roomNow();
    if (!i || !room || riding) return null;
    let best = null;
    for (const t of usable()) {
      if (!t.rooms.includes(room.id)) continue;
      if (t.kind === "panel" || t.kind === "stairs") { if (!best || best.cost > 5) best = { t, cost: 5 }; continue; }
      const b = t.box;
      const near = [Math.max(b[0], Math.min(i.x, b[3])), Math.max(b[2], Math.min(i.y, b[5]))];
      const far = Math.hypot(near[0] - i.x, near[1] - i.y);
      if (far > (t.own ? 4.5 : REACH)) continue;
      const off = Math.abs(Math.atan2(Math.sin(Math.atan2(t.x - i.x, t.y - i.y) - i.yaw), Math.cos(Math.atan2(t.x - i.x, t.y - i.y) - i.yaw)));
      if (off > 0.6 && far > 0.3) continue;
      const cost = far + off * 2.2 + (t.kind === "seat" || t.kind === "bin" ? 1.2 : 0) - (t.own ? 1 : 0);
      if (!best || cost < best.cost) best = { t, cost };
    }
    return best && best.t;
  }
  function hit(ray, b, base) {
    let [near, far] = [0, Infinity];
    for (const [axis, low, high] of [["x", b[0], b[3]], ["y", b[1] + base, b[4] + base], ["z", b[2], b[5]]]) {
      const [p, q] = [(low - ray.from[axis]) / ray.way[axis], (high - ray.from[axis]) / ray.way[axis]];
      near = Math.max(near, Math.min(p, q));
      far = Math.min(far, Math.max(p, q));
    }
    return near < far ? near : null;
  }
  /** What a press meets first: a thing, or the place on the floor behind it. */
  function meets(ray) {
    const i = inside();
    const room = roomNow();
    const base = (i.floor - 1) * scene.storey();
    let best = null;
    for (const t of usable()) {
      if (!room || !t.rooms.includes(room.id) || t.kind === "panel" || t.kind === "stairs") continue;
      const at = hit(ray, t.box, base);
      if (at !== null && at < (t.own ? 14 : FAR) && (!best || at < best.at)) best = { at, thing: t };
    }
    return best;
  }
  function pressed(ray) {
    const i = inside();
    if (riding || tell({ press: ray }) === true) return;
    const base = (i.floor - 1) * scene.storey() + (i.high || 0);
    const found = meets(ray);
    const t = (base - ray.from.y) / ray.way.y;
    const floor = t > 0 && t < 40 ? [ray.from.x + ray.way.x * t, ray.from.z + ray.way.z * t] : null;
    if (found && tell({ pick: found.thing, ray }) !== false) { if (!floor || found.at < t || found.thing.own) return void tell({ use: found.thing }); }
    if (roomNow()?.kind === "stairs") return void tell({ use: usable().find((o) => o.kind === "stairs" && o.part === roomNow().id) });
    if (floor && tell({ ground: { floor: i.floor, x: floor[0], y: floor[1] } }) !== true) walkTo(floor[0], floor[1]);
  }

  // ---- what others ask for ----------------------------------------------------------------------------------
  /** On this floor to a place, around the furniture. */
  function walkTo(x, y, done) {
    const i = inside();
    const floor = walkOn(i.floor);
    const to = nearest(floor, x, y, 1.2);
    const path = to && pathOn(floor, [i.x, i.y], to);
    if (!path) return false;
    route = { points: path.slice(1).map(([px, py]) => ({ x: px, y: py })), done };
    again();
    return true;
  }
  /** Where somebody stands in a part of the plan who has just come in. */
  function standIn(part) {
    const floor = walkOn(part.floor);
    const door = part.doors[0];
    const middle = [part.x + part.w / 2, part.y + part.d / 2];
    const walks = buildingWalk.WALKS.includes(part.kind);
    const [x, y] = door && !(door.out && walks) ? atDoor(part, -Math.min(0.95, (buildingShapes.isAlong(door.side) ? part.d : part.w) / 2)) : door ? atDoor(part, -0.95) : middle;
    const at = nearest(floor, x, y) || [x, y];
    const yaw = walks && door ? Math.atan2(at[0] - atDoor(part, 0)[0], at[1] - atDoor(part, 0)[1]) : Math.atan2(middle[0] - at[0], middle[1] - at[1]);
    return { floor: part.floor, x: at[0], y: at[1], yaw };
  }
  /** Walks to a part of the plan on any floor. `keep`: also for people who want little movement, step by step. Says whether there is a way. */
  function goTo(part, { stepFree = false, done, keep = false } = {}) {
    const goal = standIn(part);
    const way = wayTo(walkOn, inside(), goal, { stepFree });
    if (!way) return false;
    route = { points: way, done, keep };
    again();
    return true;
  }
  const near = (t, away = 0.75) => { const i = inside(); const [dx, dy] = [i.x - t.x, i.y - t.y]; const far = Math.hypot(dx, dy) || 1; return [t.x + (dx / far) * away, t.y + (dy / far) * away]; };
  /** One step, for the buttons under the picture and for a short press of a key. */
  function stride(k, side = 0) {
    const i = inside();
    if (!i || riding) return;
    halt();
    const [s, c] = [Math.sin(i.yaw), Math.cos(i.yaw)];
    const floor = walkOn(i.floor);
    let [x, y] = [i.x, i.y];
    for (const long of [1, 0.6, 0.3]) { const to = [i.x + (s * k - c * side) * long, i.y + (c * k + s * side) * long]; [x, y] = step(floor, [i.x, i.y], [to[0] - i.x, to[1] - i.y], () => false); if (Math.hypot(x - i.x, y - i.y) > 0.05) break; }
    if (roomNow()?.kind === "stairs" || calm) { for (let n = 0; n < 10; n += 1) go(((s * k - c * side) * 0.8) / 10, ((c * k + s * side) * 0.8) / 10); scene.go(); again(); return; }
    route = { points: [{ x, y }] };
    again();
  }
  const KEYS = { ArrowUp: ["ahead", 1], KeyW: ["ahead", 1], ArrowDown: ["ahead", -1], KeyS: ["ahead", -1], ArrowLeft: ["turn", 1], ArrowRight: ["turn", -1], KeyA: ["side", -1], KeyD: ["side", 1], KeyQ: ["turn", 1] };
  /** A key goes down or comes up. Says whether it was one of ours. */
  function key(e, down) {
    if (!e) { held.clear(); steer(); return false; }
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    const mine = KEYS[e.code] || KEYS[e.key];
    if (mine) {
      if (down) { if (!held.has(e.code)) held.set(e.code, { mine, at: performance.now() }); }
      else {
        const was = held.get(e.code);
        held.delete(e.code);
        if (was && performance.now() - was.at < 160 && mine[0] !== "turn") stride(mine[0] === "ahead" ? mine[1] : 0, mine[0] === "side" ? mine[1] : 0);
        if (was && performance.now() - was.at < 160 && mine[0] === "turn" && inside()) { inside().yaw += mine[1] * 0.2; scene.go(); }
      }
      steer(e.shiftKey);
      return true;
    }
    if (down && (e.code === "KeyE" || e.key === "Enter" || e.key === " ")) { const t = aimed(); if (t && !e.repeat) tell({ use: t }); return Boolean(t); }
    if (down && inside() && (e.key === "PageUp" || e.key === "PageDown")) { inside().pitch = Math.max(-1.1, Math.min(1.1, inside().pitch + (e.key === "PageUp" ? 0.14 : -0.14))); scene.go(); return true; }
    if (e.key === "Shift") { steer(down); return false; }
    return false;
  }
  function steer(fast = false) {
    const sum = { ahead: 0, side: 0, turn: 0, fast };
    for (const { mine: [what, k] } of held.values()) sum[what] += k;
    drive = sum;
    again();
  }

  // ---- once for each picture ------------------------------------------------------------------------------------
  function frame(dt) {
    if (!inside()) { held.clear(); drive = { ahead: 0, side: 0, turn: 0 }; route = null; riding = null; if (last.room || last.aim) { last = { floor: 0, room: "", aim: "" }; tell({ room: null, floor: 0 }); tell({ aim: null }); } return false; }
    clock += dt;
    const was = `${inside().x} ${inside().y} ${inside().yaw} ${inside().pitch} ${inside().floor}`;
    const walks = roam(dt);
    if (!inside()) return false;
    const doorsMove = moveDoors(dt);
    const lift = rides(dt);
    const waits = [...cabins.values()].some((c) => clock < c.coming);
    const i = inside();
    if (leaps || was !== `${i.x} ${i.y} ${i.yaw} ${i.pitch} ${i.floor}`) scene.go(leaps);
    leaps = false;
    says();
    return walks || doorsMove || lift || waits;
  }

  return { frame, key, stride, pressed, halt, goTo, walkTo, walkOn, around, aimed, usable, roomNow, call, ride, place, standIn, near, says, hitOf: (ray) => meets(ray),
    drive: (to) => { drive = { ahead: 0, side: 0, turn: 0, ...to }; again(); },
    door: (id, open) => { const d = doors().find((o) => o.id === id); if (!d) return false; const to = open ?? d.share < 0.5; wants.set(id, to); again(); return to; },
    isOpen: (id) => (doors().find((o) => o.id === id)?.share || 0) > 0.5,
    light: (roomId, on) => { const to = on ?? dark.has(roomId); if (to === !dark.has(roomId)) return to; if (to) dark.delete(roomId); else dark.add(roomId); scene.relight(roomId); return to; },
    isLit: (roomId) => !dark.has(roomId),
    /** Sits down on a thing, or gets up again without one. */
    sit(t) {
      const i = inside();
      scene.soft?.(900);
      if (!t) { i.eyes = 0; const at = nearest(walkOn(i.floor), i.x, i.y); if (at) [i.x, i.y] = at; scene.moved(); scene.go(); return; }
      halt();
      const from = [i.x, i.y];
      const back = { bed: 0, double_bed: 0, sofa: 0, bench: 0 }[t.thing] ?? 0.32; // the chair stands behind its desk
      i.x = t.x + Math.sin(t.turn) * back;
      i.y = t.y + Math.cos(t.turn) * back;
      const turn = t.turn + Math.PI - i.yaw;
      i.yaw += Math.atan2(Math.sin(turn), Math.cos(turn)); // the shorter way round
      i.pitch = 0;
      i.eyes = 1.18;
      scene.moved();
      const near = Math.hypot(i.x - from[0], i.y - from[1]) < 2.5;
      scene.go(!near);
      if (!near) scene.fade?.();
    },
    isSitting: () => Boolean(inside()?.eyes),
    isRiding: () => Boolean(riding),
    isFollowing: () => Boolean(route),
    set(own) { Object.assign(rules, own); wants.clear(); again(); },
    /** What the institution has put on the floors: things to walk around, and things to use. */
    own(things, find) { added = things; extra = find; floors.clear(); again(); },
    /** Things look different or stand elsewhere on these floors, or on all. Who walks there goes on. */
    relook(which = null) { for (const f of [...floors.keys()]) if (!which || which.has(f)) floors.delete(f); route = null; again(); },
    forget() { floors.clear(); wants.clear(); route = null; riding = null; cabins.clear(); },
  };
};
