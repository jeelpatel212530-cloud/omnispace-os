/*
 * What an institution has changed about single parts of its building in the detailed 3D view: one window, every lamp of a floor, all doors of the
 * building. What can be changed, and by how much, is in backend/interior_looks.py, which checks every value. Here is which of these changes count
 * for a part, and what they do to furniture and windows. Rooms, walls, doors and stairs keep the size and the place that the plan gives them:
 * finding the way and booking rely on that. Only numbers in and out: nothing here draws, so it is tested without a browser.
 */
const buildingLooks = (() => {
  const { painted, rgb } = buildingFurniture;
  const NONE = Object.freeze({});
  const RANK = { building: 0, side: 1, floor: 2, kind: 3, room: 4, one: 5 }; // what is said about less counts more
  const OUT = Object.freeze({ id: "out", kind: "outside", floor: 0 }); // the "room" of everything around the building
  const family = (name) => name.replace(/^(shelf|tree)_\d$/, "$1"); // shelves with other books are shelves
  const number = (hex) => parseInt(String(hex).slice(1), 16);
  const hexOf = (n) => n.toString(16).padStart(6, "0");
  const split = (where) => { const n = where.indexOf(":"); return n < 0 ? [where, ""] : [where.slice(0, n), where.slice(n + 1)]; };

  /** Does a change with this `where` count for the part? `part`: its room, `one`: its own address, `side`: N, E, S or W for what is on an outer wall. */
  function meets(where, part, one, side = "") {
    const [kind, name] = split(where);
    if (kind === "building") return true;
    if (kind === "one") return one === name;
    if (kind === "side") return Boolean(side) && side === name;
    if (!part) return false;
    return kind === "room" ? part.id === name : kind === "floor" ? String(part.floor) === name : kind === "kind" && part.kind === name;
  }
  // One colour or one material for a whole thing goes to that part of it by which people call it: the seat of a chair, the wood of a table, the leaves of a tree
  const MAIN = { window: { "39424d": 1 }, door: { c08a58: 1, "93a3b0": 1, "9c6c42": 0.82 }, entrance: { "39424d": 1 }, liftdoor: { c3cad0: 1 }, stairs: { eae6de: 1 }, cabin: { "98a2aa": 1 }, pipe: { c9c2b4: 1 }, nameplate: { "39424d": 1 } };
  const MAIN_STUFF = { window: ["metal"], door: ["wood"], entrance: ["metal"], liftdoor: ["steel"], stairs: ["concrete"], cabin: ["steel"], pipe: ["things"] };
  const CALLED = { shelf: "wood", shelf_2: "wood", shelf_3: "wood", round_table: "wood", exam_desk: "wood", store_shelf: "steel", cycle_stand: "gloss", flowers: "gloss" }; // where the largest surface is not what it is called by
  const mains = new Map();
  /** {colors: {hex: how bright it is beside the main one}, skins: [material]} of a thing. */
  function mainOf(name) {
    if (!mains.has(name)) {
      const { colors } = paletteOf(name);
      const areas = new Map();
      for (const c of colors) areas.set(c.skin, (areas.get(c.skin) || 0) + c.share);
      const skin = CALLED[name] || [...areas].sort((a, b) => b[1] - a[1])[0]?.[0];
      const mine = colors.filter((c) => c.skin === skin);
      const bright = (hex) => [16, 8, 0].reduce((sum, k) => sum + ((parseInt(hex, 16) >> k) & 255), 1);
      mains.set(name, { skins: [skin], colors: Object.fromEntries(mine.filter((c) => c.share > mine[0].share * 0.15).map((c) => [c.hex, Math.max(0.7, Math.min(1.2, bright(c.hex) / bright(mine[0].hex)))])) });
    }
    return mains.get(name);
  }
  const shaded = (hex, k) => `#${[16, 8, 0].map((n) => Math.max(0, Math.min(255, Math.round(((number(hex) >> n) & 255) * k))).toString(16).padStart(2, "0")).join("")}`;
  /** A look in which the one colour and the one material for the whole thing stand at each of its parts. What was chosen for a single part counts more. */
  function filled(what, name, look) {
    if (!look.color && !look.surface) return look;
    const { colors, skins } = name ? mainOf(name) : { colors: MAIN[what], skins: MAIN_STUFF[what] || [] };
    return { ...look, ...(look.color ? { colors: { ...Object.fromEntries(Object.entries(colors).map(([hex, k]) => [hex, shaded(look.color, k)])), ...look.colors } } : {}), ...(look.surface ? { skins: { ...Object.fromEntries(skins.map((s) => [s, look.surface])), ...look.skins } } : {}) };
  }
  /** All changes of a building: of(what, part, one, side) gives them for one part as one object, the most exact one last. */
  function make(list = []) {
    const added = (look, set) => ({ ...look, ...set, ...(look.colors && set.colors ? { colors: { ...look.colors, ...set.colors } } : {}), ...(look.skins && set.skins ? { skins: { ...look.skins, ...set.skins } } : {}) });
    const by = new Map();
    for (const l of list || []) { if (!by.has(l.what)) by.set(l.what, []); by.get(l.what).push(l); }
    for (const some of by.values()) some.sort((a, b) => RANK[split(a.where)[0]] - RANK[split(b.where)[0]]);
    const known = new Map();
    function of(what, part, one = "", side = "") {
      const some = by.get(what);
      if (!some) return NONE;
      const key = `${what} ${part?.id} ${one} ${side}`;
      if (!known.has(key)) {
        let look = NONE;
        for (const { where, set } of some) if (meets(where, part, one, side)) look = added(look, set);
        known.set(key, MAIN[what] ? filled(what, "", look) : look);
      }
      return known.get(key);
    }
    /** What counts for everything at `where`, a whole floor for example. What only some of them have is not in it. */
    const at = (what, where, parts) => { const look = (by.get(what) || []).filter((l) => within(l.where, where, parts)).reduce((got, l) => added(got, l.set), NONE); return MAIN[what] ? filled(what, "", look) : look; };
    return { of, at, list: list || [], has: (what) => by.has(what) };
  }
  /** Which floors and whether the outside have to be drawn again between two sets of changes: {floors: Set or null for all, ground}. null: nothing. */
  function apart(before = [], after = [], parts = []) {
    const [a, b] = [before, after].map((l) => new Map((l || []).map((e) => [JSON.stringify(e), e])));
    const changed = [...[...a].filter(([k]) => !b.has(k)), ...[...b].filter(([k]) => !a.has(k))].map(([, e]) => e);
    if (!changed.length) return null;
    const found = { floors: new Set(), ground: false, sky: false };
    const floorOf = (id) => parts.find((p) => p.id === id)?.floor;
    for (const { what, where } of changed) {
      const [kind, name] = split(where);
      if (what === "sky") { found.sky = true; continue; }
      if (kind === "floor") found.floors?.add(Number(name));
      else if (kind === "room" || (kind === "one" && !name.startsWith("out."))) found.floors?.add(floorOf(kind === "room" ? name : name.split(".")[0]));
      else if (kind === "one" || GROUND.has(what)) found.ground = true;
      else { found.floors = null; found.ground = true; }
    }
    return found;
  }
  const GROUND = new Set(["lawn", "path", "bed", "apron", "hills"]);

  // ---- furniture -------------------------------------------------------------------------------------------
  /** Gives everything in a room its address. `counts` goes on over several lists of the same room. */
  function tag(part, things, counts = new Map()) {
    for (const t of things) {
      const what = `thing:${family(t.name)}`;
      const n = counts.get(what) || 0;
      counts.set(what, n + 1);
      t.piece = { id: `${part.id}.${what}.${n}`, what, part: part.id, thing: t.name };
    }
    return things;
  }
  /** The things as the institution wants them. What it has taken away goes to `gone`, so that it can be brought back. */
  function dress(part, things, looks, gone = []) {
    return things.flatMap((t) => {
      const wish = t.piece ? looks.of(t.piece.what, part, t.piece.id) : NONE;
      if (wish === NONE) return [t];
      if (wish.gone) { gone.push({ ...t.piece, gone: true }); return []; }
      const look = filled(t.piece.what, wish.as || t.name, wish);
      const { size = 1, wide = 1, high = 1, deep = 1 } = look;
      return [{ ...t, name: look.as || t.name, x: t.x + (look.dx || 0), y: t.y + (look.dy || 0), high: Math.max(0, (t.high || 0) + (look.up || 0)), turn: t.turn + ((look.turn || 0) * Math.PI) / 180, size: (t.size || 1) * size,
        ...(wide !== 1 || high !== 1 || deep !== 1 ? { stretch: [wide, high, deep] } : {}), ...(look.colors || look.skins ? { colors: look.colors, skins: look.skins } : {}), piece: { ...t.piece, thing: look.as || t.name } }];
    });
  }
  /** What has the size of its room, like a long table or a stage: [x0, low, y0, x1, high, y1, colour, what it belongs to]. Gives [box, piece] for each that is still there. */
  function boxes(part, all, looks, gone = []) {
    return all.flatMap((b, n) => {
      const what = b[7] || `box:${hexOf(b[6])}`;
      const piece = { id: b[7] ? `${part.id}.${b[7]}.0` : `${part.id}.box.${n}`, what, part: part.id };
      const look = looks.of(what, part, piece.id);
      if (look === NONE) return [[b, piece]];
      if (look.gone) { gone.push({ ...piece, gone: true, colors: new Set([b[6]]) }); return []; }
      const { size = 1, wide = 1, high = 1, deep = 1, dx = 0, dy = 0, up = 0 } = look;
      const middle = (low, top, k, by) => { const [m, h] = [(low + top) / 2 + by, ((top - low) / 2) * k]; return [m - h, m + h]; };
      const [[x0, x1], [y0, y1]] = [middle(b[0], b[3], size * wide, dx), middle(b[2], b[5], size * deep, dy)];
      return [[[x0, b[1] + up, y0, x1, b[1] + up + (b[4] - b[1]) * size * high, y1, look.color ? number(look.color) : b[6], b[7]], piece]];
    });
  }

  // ---- windows: they are made up, so their size and place can be changed ------------------------------------------
  /** Gives every opening its address, and the windows their own size. Changes the walls it gets and returns the windows that were taken away. */
  function openings(walls, looks, high) {
    const counts = new Map();
    const next = (key) => { const n = counts.get(key) || 0; counts.set(key, n + 1); return n; };
    const gone = [];
    for (const w of walls) {
      const room = w.a || w.b;
      let changed = false;
      w.openings = w.openings.flatMap((o) => {
        if (o.kind === "door") {
          const part = [w.a, w.b].find((p) => p?.id === o.room) || room;
          const what = o.style === "entrance" ? "entrance" : o.style === "lift" ? "liftdoor" : "door";
          return [{ ...o, piece: { what, part, id: `${part.id}.${what}.${next(`${part.id} ${what}`)}` } }];
        }
        const n = `${w.side}${next(`${room.id} ${w.side}`)}`;
        const piece = { what: "window", part: room, side: w.side, id: `${room.id}.window.${n}` };
        const look = looks.of("window", room, piece.id, w.side);
        if (look === NONE) return [{ ...o, piece }];
        if (look.gone) { gone.push({ id: piece.id, what: "window", part: room.id, side: w.side, gone: true }); return []; }
        changed = true;
        const middle = (o.from + o.to) / 2 + (look.dx || 0);
        const { size = 1 } = look;
        const half = ((look.wide ?? o.to - o.from) * size) / 2;
        const tall = (look.high ?? o.high - o.low) * size;
        const low = Math.max(0, Math.min((look.low ?? o.low) - (size === 1 ? 0 : (tall - tall / size) / 2), high - 0.4)); // it grows from its middle
        return [{ ...o, from: Math.max(w.from + 0.12, middle - half), to: Math.min(w.to - 0.12, middle + half), low, high: Math.min(high - 0.06, low + tall), look, piece }];
      }).sort((a, b) => a.from - b.from);
      if (!changed) continue;
      const doors = w.openings.filter((o) => o.kind === "door"); // these stay where the plan has them, and no two windows go into each other
      let end = w.from;
      w.openings = w.openings.filter((o) => {
        if (o.kind === "door") { end = o.to; return true; }
        o.from = Math.max(o.from, end + 0.06);
        for (const d of doors) if (d.from >= o.from && d.from < o.to + 0.06) o.to = d.from - 0.06; else if (d.from < o.from && d.to > o.from - 0.06) o.from = d.to + 0.06;
        if (o.to - o.from < 0.2 || o.high - o.low < 0.15) return false;
        end = o.to;
        return true;
      });
    }
    return gone;
  }

  // ---- the colours of a thing --------------------------------------------------------------------------------------
  const palettes = new Map();
  /** Which colours and materials a thing is made of, the largest first: {colors: [{hex, skin, share}], skins: [skin]}. `body`: makes something that is no thing by name, like the leaf of a door. */
  function paletteOf(name, body = null) {
    if (palettes.has(name)) return palettes.get(name);
    const used = new Set();
    let solids = new buildingFurniture.Solids();
    const make = body || buildingFine.FINE[name] || ((s) => buildingFurniture.THINGS[name]?.(s, false));
    painted(null, () => { const given = make(solids); if (body) solids = given; }, used);
    const known = [...used].map((h) => { const c = rgb(h); const l = Math.max(...c, 1e-6); return { h, c: c.map((v) => v / l), l }; });
    const areas = new Map();
    let whole = 0;
    const { points: p, colors: q } = solids;
    for (const [skin, order] of solids.sorted) for (let n = 0; n < order.length; n += 3) {
      const [a, b, c] = [order[n] * 3, order[n + 1] * 3, order[n + 2] * 3];
      const [u, v] = [[0, 1, 2].map((k) => p[b + k] - p[a + k]), [0, 1, 2].map((k) => p[c + k] - p[a + k])];
      const area = Math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]);
      const l = Math.max(q[a], q[a + 1], q[a + 2], 1e-6);
      let best = null; // the same colour, only darker or lighter
      for (const o of known) { const off = Math.abs(q[a] / l - o.c[0]) + Math.abs(q[a + 1] / l - o.c[1]) + Math.abs(q[a + 2] / l - o.c[2]) + Math.abs(l - o.l) * 0.6; if (!best || off < best.off) best = { off, h: o.h }; }
      if (!best) continue;
      const key = `${best.h} ${skin}`;
      areas.set(key, (areas.get(key) || 0) + area);
      whole += area;
    }
    const by = new Map(); // a colour that is there in two materials is one colour to choose, with the larger one's name
    for (const [key, area] of [...areas].sort((a, b) => b[1] - a[1])) { const [h, skin] = key.split(" "); if (by.has(h)) by.get(h).share += area / whole; else by.set(h, { hex: hexOf(Number(h)), skin, share: area / whole }); }
    const colors = [...by.values()].sort((a, b) => b.share - a.share);
    const found = { colors, skins: [...new Set(colors.map((c) => c.skin))].filter((s) => !["screen", "foliage"].includes(s)) };
    palettes.set(name, found);
    return found;
  }
  /** The same change of colours for the simpler body that is there from further away: its colours are a little different ones. */
  function simpler(name, plain, colors) {
    const used = new Set();
    painted(null, () => buildingFurniture.THINGS[name]?.(new buildingFurniture.Solids(), plain), used);
    const fine = paletteOf(name).colors.map((c) => c.hex);
    const parts = (n) => [16, 8, 0].map((k) => (n >> k) & 255);
    const near = (n) => fine.reduce((best, hex) => { const [a, b] = [parts(n), parts(parseInt(hex, 16))]; const off = Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]); return !best || off < best.off ? { off, hex } : best; }, null)?.hex;
    return Object.fromEntries([...used].map((n) => [hexOf(n), colors[near(n)]]).filter(([, to]) => to));
  }

  // ---- what a press meets ---------------------------------------------------------------------------------------------
  /**
   * The first triangle that a ray meets: {at: how far in lengths of `way`, vertex} or null. `points` three numbers for each corner, `order` three corners for each triangle.
   * `front`: only those that look towards the eye, as they are drawn. `most`: nothing further away than that.
   */
  function hitOf(points, order, from, way, front = false, most = Infinity) {
    let best = null;
    const [ox, oy, oz] = from;
    const [dx, dy, dz] = way;
    for (let n = 0; n < order.length; n += 3) {
      const [a, b, c] = [order[n] * 3, order[n + 1] * 3, order[n + 2] * 3];
      const [ax, ay, az] = [points[a], points[a + 1], points[a + 2]];
      const [ux, uy, uz] = [points[b] - ax, points[b + 1] - ay, points[b + 2] - az];
      const [vx, vy, vz] = [points[c] - ax, points[c + 1] - ay, points[c + 2] - az];
      const [px, py, pz] = [dy * vz - dz * vy, dz * vx - dx * vz, dx * vy - dy * vx];
      const det = ux * px + uy * py + uz * pz;
      if (front ? det < 1e-12 : Math.abs(det) < 1e-12) continue;
      const [tx, ty, tz] = [ox - ax, oy - ay, oz - az];
      const u = (tx * px + ty * py + tz * pz) / det;
      if (u < 0 || u > 1) continue;
      const [qx, qy, qz] = [ty * uz - tz * uy, tz * ux - tx * uz, tx * uy - ty * ux];
      const v = (dx * qx + dy * qy + dz * qz) / det;
      if (v < 0 || u + v > 1) continue;
      const t = (vx * qx + vy * qy + vz * qz) / det;
      if (t > 1e-6 && t < most && (!best || t < best.at)) best = { at: t, vertex: order[n] };
    }
    return best;
  }

  // ---- changing a draft -------------------------------------------------------------------------------------------
  /** Whether everything that `inner` is about is also part of `outer`, for a part list of the building. */
  function within(outer, inner, parts) {
    if (outer === inner || outer === "building") return true;
    const [kind, name] = split(inner);
    if (kind !== "room" && kind !== "one") return false;
    const id = kind === "room" ? name : name.split(".")[0];
    const part = parts.find((p) => p.id === id) || (id === "out" ? OUT : null);
    const side = /\.(?:window|facade|parapet|band)\.([NESW])/.exec(name)?.[1] || "";
    return Boolean(part) && meets(outer, part, kind === "one" ? name : "", side);
  }
  /**
   * Another draft in which `what` at `where` has this value. What was chosen for less, for one door or one room, stays and counts more: nobody loses a single
   * setting without a word. same() is for those who want them all alike. `value` undefined: as before. For colours and materials `sub` is which one.
   */
  function change(list, { what, where, key, sub, value }) {
    const next = (list || []).map((l) => ({ ...l, set: { ...l.set, ...(l.set.colors ? { colors: { ...l.set.colors } } : {}), ...(l.set.skins ? { skins: { ...l.set.skins } } : {}) } }));
    let mine = next.find((l) => l.what === what && l.where === where);
    if (value !== undefined && value !== null && value !== "") {
      if (!mine) { mine = { what, where, set: {} }; next.push(mine); }
      if (sub === undefined) mine.set[key] = value; else mine.set[key] = { ...mine.set[key], [sub]: value };
    } else if (mine && sub === undefined) delete mine.set[key];
    else if (mine?.set[key]) { delete mine.set[key][sub]; if (!Object.keys(mine.set[key]).length) delete mine.set[key]; }
    return next.filter((l) => Object.keys(l.set).length);
  }
  /** Like change(), for a value that is as if nobody had said anything: not moved, not taken away. It is only kept where something wider says otherwise. */
  function plain(list, which, parts) {
    const next = change(list, { ...which, value: undefined });
    return (make(next).at(which.what, which.where, parts)[which.key] || 0) === (which.value || 0) ? next : change(next, which);
  }
  /** What was chosen only for some of these parts. */
  const some = (list, { what, where }, parts) => (list || []).filter((l) => l.what === what && l.where !== where && within(where, l.where, parts));
  /** These parts all alike: without what was chosen only for some of them. */
  const same = (list, which, parts) => { const own = some(list, which, parts); return (list || []).filter((l) => !own.includes(l)); };
  /** Everything about these parts as it was made at first. */
  const reset = (list, { what, where }, parts) => (list || []).filter((l) => !(l.what === what && within(where, l.where, parts)));

  return { NONE, OUT, make, meets, apart, tag, dress, boxes, openings, paletteOf, simpler, mainOf, filled, MAIN, hitOf, within, change, plain, some, same, reset, family, number, hexOf, split };
})();
