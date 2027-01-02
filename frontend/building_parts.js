/*
 * One part of the building in the editor: a window, a lamp, a chair, the lawn. Which of them a change counts for, and everything that can be changed about it.
 * What that is, and by how much, is the table in backend/interior_looks.py; here are only the controls for it. Every part is also in a list, so that nobody
 * needs to aim at a picture. Used by building_editor.js.
 */
const buildingParts = (() => {
  const { split, meets, change, same, reset, number, hexOf } = buildingLooks;
  const css = (n) => `#${hexOf(n)}`;
  const round = (n, step) => Math.round(Math.round(n / step) * step * 1000) / 1000;
  const CHOSEN = 7; // so many colours are shown at once

  /** `ed`: {node, button, field, solid, lists, draft(), change(how), preview(how), draw(), say(text, wrong), nameOf(part), move(piece), back(is), go(is, more)} of the editor. */
  function make(ed) {
    const { node, button, field, solid, lists } = ed;
    const table = lists.looks;
    let now = null; // {id, what, part, side, scope, colours: all of them are shown}

    const plan = () => solid.plan();
    const roomOf = (id) => (id === "out" ? buildingLooks.OUT : plan().parts.find((p) => p.id === id));
    /** What can be changed about this kind of part. */
    function kindOf(what) {
      if (what.startsWith("box:")) return table.box;
      if (!what.startsWith("thing:")) return table.parts[what];
      const { label, kinds } = table.things[what.slice(6)] || { label: "Thing" };
      const { set } = table.thing;
      return { ...table.thing, label, set: { ...(kinds ? { as: { is: "choice", label: "Another kind", usual: "As before", options: Object.fromEntries(kinds.map((k) => [k, table.things[k]?.label || table.also[k]])) } } : {}), ...set } };
    }
    const list = () => ed.draft().looks || [];
    const looks = () => buildingLooks.make(list());
    /** How a part looks. On its page: what counts for all that a change would count for, so that one of them with a colour of its own does not speak for the others. */
    const lookOf = (p) => (now && p.id === now.id && !now.scope.startsWith("one:") ? looks().at(p.what, now.scope, plan().parts) : looks().of(p.what, roomOf(p.part), p.id, p.side));
    const chosen = () => list().find((l) => l.what === now.what && l.where === now.scope)?.set || {}; // for exactly these, and not for more
    const covers = (scope, p) => p.what === now?.what && meets(scope, roomOf(p.part), p.id, p.side);
    let shown = ""; // what shines, or did
    /** Lets everything shine for a moment that a change counts for. */
    function shine(anyway = false) {
      const next = now ? `${now.id} ${now.scope}` : "";
      if (next === shown && !anyway) return;
      shown = next;
      solid.mark(now ? (p) => Boolean(now) && covers(now.scope, p) : null);
    }
    const alike = (what, part) => solid.pieces().filter((p) => p.what === what && (!part || p.part === part)).sort((a, b) => a.id.localeCompare(b.id, "en", { numeric: true }));

    /** What a change can count for, the most exact first: [[where, words]]. */
    function scopes(p) {
      const part = roomOf(p.part);
      const mine = alike(p.what, p.part).length;
      if (["lawn", "apron", "hills", "sky"].includes(p.what)) return [["building", ""]];
      const outside = p.part === "out";
      const all = [[`one:${p.id}`, "Only this one"]];
      if (!outside && mine > 1) all.push([`room:${p.part}`, `All ${mine} in ${ed.nameOf(part)}`]);
      if (p.side) all.push([`side:${p.side}`, "All on this side of the building"]);
      if (!outside) all.push([`floor:${part.floor}`, `All on floor ${part.floor}`], [`kind:${part.kind}`, `All in rooms of this kind: ${part.kind.replace(/_/g, " ")}`]);
      all.push(["building", outside ? `All ${mine} around the building` : "All in the whole building"]);
      return all;
    }
    /** Changes one value for everything that is chosen. */
    const set = (key, value, sub) => ed.change((d) => { d.looks = change(d.looks, { what: now.what, where: now.scope, key, sub, value }); });
    const preview = (key, value, sub) => ed.preview((d) => { d.looks = change(d.looks, { what: now.what, where: now.scope, key, sub, value }); });

    const back = () => ed.change((d) => { d.looks = buildingLooks.plain(d.looks, { what: now.what, where: now.scope, key: "gone", value: false }, plan().parts); });

    // ---- what it is like now, if nobody has changed it --------------------------------------------------------------
    function usual(p, key, spec) {
      const part = roomOf(p.part);
      if (p.what === "window" && part) {
        const walls = plan().usual(part.floor).map((w) => ({ ...w }));
        buildingLooks.openings(walls, buildingLooks.make(), plan().storey);
        const o = walls.flatMap((w) => w.openings).find((q) => q.piece.id === p.id);
        if (o) return { wide: round(o.to - o.from, 0.05), high: round(o.high - o.low, 0.05), low: round(o.low, 0.05), panes: Math.max(1, Math.round((o.to - o.from) / 0.95)) }[key] ?? spec.start;
      }
      if (p.what === "wall" && part) { const [above, below, edge] = building3d.paintOf(part); if (key === "color") return css(above); if (key === "lower") return css(below); if (key === "edge") return edge; }
      if (key === "color" && !lookOf(p).color && !p.what.startsWith("thing:") && !buildingLooks.MAIN[p.what]) { const first = [...(p.colors || [])].find((c) => c !== 0xffffff); if (first !== undefined) return css(first); }
      if (key === "color") { // the colour by which people call it
        const main = p.what.startsWith("thing:") ? buildingLooks.mainOf(lookOf(p).as || p.thing).colors : buildingLooks.MAIN[p.what] || {};
        const first = Object.entries(main).find(([, k]) => k === 1);
        if (first) return `#${first[0]}`;
      }
      return spec.start;
    }

    // ---- the controls ---------------------------------------------------------------------------------------------------
    const asBefore = (does) => button("As before", does, "edit-small");
    function slider(p, key, spec) {
      const mine = lookOf(p)[key];
      const start = Number(usual(p, key, spec));
      const value = mine ?? start;
      const [low, high] = [spec.low, key === "dx" || key === "dy" ? Math.min(spec.high, 12) : spec.high];
      const said = node("output", {}, "");
      const range = node("input", { type: "range", min: key === "dx" || key === "dy" ? -high : low, max: high, step: spec.step, value, data: { "aria-label": spec.label } });
      range.value = value;
      const tell = (v) => { said.textContent = `${v}${spec.unit ? ` ${spec.unit}` : ""}`; range.setAttribute("aria-valuetext", said.textContent); }; // somebody may have said 2.43 m: the slider stands beside it, and says it
      tell(value);
      let timer = 0;
      range.addEventListener("input", () => { tell(Number(range.value)); clearTimeout(timer); timer = setTimeout(() => preview(key, Number(range.value)), 90); });
      range.addEventListener("change", () => { clearTimeout(timer); set(key, Number(range.value)); });
      const by = (k) => button(k > 0 ? "+" : "−", () => set(key, round(Math.max(spec.low, Math.min(spec.high, value + k * spec.step)), spec.step)), "edit-small edit-step");
      const [less, more] = [by(-1), by(1)];
      less.setAttribute("aria-label", `${spec.label}: less`); more.setAttribute("aria-label", `${spec.label}: more`);
      return node("div", { className: "edit-slider" }, node("div", {}, node("span", {}, spec.label), said), node("div", { className: "edit-range" }, less, range, more), chosen()[key] === undefined ? null : asBefore(() => set(key)));
    }
    function colour(label, value, changed, pick, before, live) {
      const input = node("input", { type: "color", value, data: { "aria-label": label } });
      input.value = value;
      let timer = 0;
      input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => live(input.value), 120); });
      input.addEventListener("change", () => { clearTimeout(timer); pick(input.value); });
      return node("div", { className: "edit-colour" }, field(label, input), changed ? asBefore(before) : null);
    }
    const select = (label, value, options, pick, none = "As before") => {
      const s = node("select", {});
      for (const [v, text] of [["", none], ...options]) { const o = node("option", { value: v }, text); if (v === (value || "")) o.selected = true; s.append(o); }
      s.value = value || "";
      s.addEventListener("change", () => pick(s.value));
      return field(label, s);
    };
    function control(p, key, spec) {
      const look = lookOf(p);
      if (spec.is === "number") return [slider(p, key, spec)];
      if (spec.is === "colour") return [colour(spec.label, look[key] || usual(p, key, spec), chosen()[key], (v) => set(key, v), () => set(key), (v) => preview(key, v))];
      if (spec.is === "choice") return [select(spec.label, look[key], Object.entries(spec.options || table.stuff), (v) => set(key, v), spec.usual)];
      if (spec.is === "flag") return [select(spec.label, look[key] === undefined ? "" : look[key] ? "yes" : "no", [["yes", "Yes"], ["no", "No"]], (v) => set(key, v ? v === "yes" : undefined))];
      const thing = p.what.startsWith("thing:") ? look.as || p.thing : "";
      const made = solid.paletteOf(thing ? { ...p, thing } : p);
      return paint(spec, made, buildingLooks.filled(p.what, thing, look), p.what, (sub, v) => set(spec.is, v, sub), (sub, v) => preview(spec.is, v, sub), now.colours, () => { now.colours = true; ed.draw(); });
    }
    /** The colours or the materials something is made of, each with a choice. */
    function paint(spec, made, look, what, pick, live, whole, more) {
      if (spec.is === "colors") {
        const count = new Map();
        const name = (c) => { const front = table.names[what]?.[c.hex] || table.made_of[c.skin] || "Colour"; count.set(front, (count.get(front) || 0) + 1); return [front, count.get(front)]; };
        const all = made.colors.map((c) => [c, name(c)]);
        const some = whole ? all : all.slice(0, CHOSEN);
        if (!all.length) return [];
        return [node("h4", {}, spec.label), node("div", { className: "edit-swatches" }, ...some.map(([c, [front, n]]) => { const own = look.colors?.[c.hex]; return colour(count.get(front) > 1 ? `${front} ${n}` : front, own || `#${c.hex}`, (now ? chosen() : look).colors?.[c.hex], (v) => pick(c.hex, v), () => pick(c.hex, undefined), (v) => live(c.hex, v)); })),
          all.length > some.length ? button(`All ${all.length} colours`, more, "edit-small") : null];
      }
      if (spec.is === "skins") {
        const some = made.skins.filter((s) => table.made_of[s]);
        return some.length ? [node("h4", {}, spec.label), ...some.map((s) => select(table.made_of[s], look.skins?.[s], Object.entries(table.stuff), (v) => pick(s, v || undefined)))] : [];
      }
      return [];
    }
    /** Left and right as one sees it now, not as it is on the plan. */
    function steps(p, spec) {
      const look = lookOf(p);
      const yaw = solid.here()?.yaw ?? Math.PI + (solid.look?.yaw || 0);
      const [fx, fy] = Math.abs(Math.sin(yaw)) > Math.abs(Math.cos(yaw)) ? [Math.sign(Math.sin(yaw)), 0] : [0, Math.sign(Math.cos(yaw))]; // away from the eye
      const keep = (key, v) => round(Math.max(spec[key].low, Math.min(spec[key].high, v)), 0.05);
      const by = (label, x, y) => button(label, () => ed.change((d) => { for (const [key, k] of [["dx", x], ["dy", y]]) if (k) { const v = keep(key, (look[key] || 0) + k * 0.25); d.looks = buildingLooks.plain(d.looks, { what: now.what, where: now.scope, key, value: v }, plan().parts); } }), "edit-small");
      return node("div", { className: "play-row" }, by("← Left", fy, -fx), by("Right →", -fy, fx), by("↑ Further", fx, fy), by("↓ Closer", -fx, -fy));
    }

    // ---- one part ----------------------------------------------------------------------------------------------------------
    /** Chooses a part. `scope`: what a change counts for at first. */
    function choose(p, scope = "") {
      const all = scopes(p);
      now = { ...p, scope: all.find(([s]) => s === scope)?.[0] || all[0][0], colours: false };
    }
    function drop() { now = null; shine(); }
    function page({ at = null } = {}) {
      if (!now) return listPage();
      const fresh = solid.pieces().find((p) => p.id === now.id); // its colours are those of now
      const p = { ...now, ...(fresh || {}) };
      const part = roomOf(p.part);
      if (!part) { now = null; return listPage(); }
      const kind = kindOf(p.what);
      const look = lookOf(p);
      const all = scopes(p);
      const mine = alike(p.what, p.part);
      const place = mine.findIndex((q) => q.id === p.id);
      const other = (k) => () => { const q = mine[(place + k + mine.length) % mine.length]; const { scope } = now; choose(q, scope.startsWith("one:") ? "" : scope); towards(q); ed.draw(); };
      const parts = [ed.back("parts", "‹ All parts"), node("h4", { className: "edit-title" }, kind.label, node("small", {}, p.part === "out" ? "Around the building" : ed.nameOf(part)))];
      if (at) parts.push(button(at.side ? "Hang something on this wall" : "Put something here", () => ed.go("add", { at }), "primary"));
      if (mine.length > 1 && now.scope.startsWith("one:")) parts.push(node("div", { className: "play-row" }, button("‹ The one before", other(-1), "edit-small"), node("span", { className: "play-small" }, `${place + 1} of ${mine.length}`), button("The next one ›", other(1), "edit-small")));
      if (all.length > 1) {
        const s = node("select", { className: "edit-scope" });
        for (const [v, text] of all) { const o = node("option", { value: v }, text); if (v === now.scope) o.selected = true; s.append(o); }
        s.value = now.scope;
        s.addEventListener("change", () => { now.scope = s.value; ed.draw(); });
        parts.push(field("Change this for", s), button("Show me which", () => shine(true), "edit-small"));
        const these = { what: p.what, where: now.scope };
        if (buildingLooks.some(list(), these, plan().parts).length) parts.push(node("p", { className: "play-small" }, "Some of these have settings of their own. They keep them."), button("Make them all the same", () => ed.change((d) => { d.looks = same(d.looks, these, plan().parts); }), "edit-small"));
      }
      if (look.gone) parts.push(node("p", {}, "It was taken away."), button(now.scope.startsWith("one:") ? "Bring it back" : "Bring them back", back, "primary"));
      else {
        const { dx, dy, gone, ...rest } = kind.set;
        const free = dx && dy;
        const late = free ? { dx, dy } : dx ? { dx } : {};
        for (const [key, spec] of Object.entries(rest)) {
          if (["wide", "high", "deep"].includes(key) && kind.set.deep) continue; // below, with the exact numbers
          if (["colors", "skins"].includes(key) && kind.set.color) continue;
          if (key === "turn") { parts.push(node("h4", {}, "Its place"), steps(p, kind.set), solid.isInside() && ed.move ? button("Put it somewhere else", () => ed.move(p), "") : null); }
          parts.push(...control(p, key, spec));
        }
        if (free && !kind.set.turn) parts.push(node("h4", {}, "Its place"), steps(p, kind.set));
        if (!free && dx) parts.push(...control(p, "dx", dx));
        const exact = [...(kind.set.deep ? ["wide", "high", "deep"].filter((k) => kind.set[k]).map((k) => [k, kind.set[k]]) : []), ...(free ? Object.entries(late) : [])];
        const folded = (name, title, some) => { const box = node("details", { className: "edit-exact", open: Boolean(now.open?.[name]) }, node("summary", {}, title), ...some.flatMap(([key, spec]) => control(p, key, spec)).filter(Boolean)); box.addEventListener("toggle", () => { if (now) now.open = { ...now.open, [name]: box.open }; }); parts.push(box); };
        if (kind.set.color && kind.set.colors) folded("colours", "Each colour and material of it", ["colors", "skins"].filter((k) => kind.set[k]).map((k) => [k, kind.set[k]]));
        if (exact.length) folded("exact", "Exact sizes and place", exact);
        if (gone) parts.push(node("div", { className: "play-row" }, button(now.scope.startsWith("one:") ? gone.label : "Take all of them away", () => set("gone", true), "edit-danger")));
      }
      if (kind.plan) parts.push(node("p", { className: "play-small" }, `${kind.plan} Finding the way and booking rely on that, so it is changed in the plan of the building.`));
      const before = JSON.stringify(list());
      if (JSON.stringify(reset(list(), { what: p.what, where: now.scope }, plan().parts)) !== before) parts.push(button(now.scope.startsWith("one:") ? "Reset everything about it" : "Reset all of these", () => ed.change((d) => { d.looks = reset(d.looks, { what: now.what, where: now.scope }, plan().parts); })));
      shine();
      return parts;
    }
    /** Somebody who has chosen it from the list looks at it. */
    function towards(p) {
      const i = solid.here();
      const spot = i && solid.spotOf(p.id);
      if (!spot) return;
      const far = Math.hypot(spot.x - i.x, spot.y - i.y);
      if (far < 0.2) return;
      i.yaw = Math.atan2(spot.x - i.x, spot.y - i.y);
      i.pitch = Math.max(-1, Math.min(0.9, Math.atan2(spot.high - (i.high || 0) - 1.6, far)));
      solid.go();
    }

    // ---- everything that is here ---------------------------------------------------------------------------------------------
    /** All parts of the room somebody is in, or of what one sees from outside: for whoever cannot or does not want to aim. */
    function listPage() {
      now = null;
      shine();
      const room = solid.live?.roomNow?.();
      const all = solid.pieces().filter((p) => (room ? p.part === room.id && kindOf(p.what)?.group !== "Outside" : kindOf(p.what)));
      const by = new Map();
      for (const p of all) { if (!by.has(p.what)) by.set(p.what, []); by.get(p.what).push(p); }
      const looksNow = looks();
      const groups = new Map([["Room", []], ["Things", []], ["Outside", []]]);
      for (const [what, some] of by) {
        const kind = kindOf(what);
        const gone = some.filter((p) => looksNow.of(what, roomOf(p.part), p.id, p.side).gone).length;
        const own = some.some((p) => looksNow.of(what, roomOf(p.part), p.id, p.side) !== buildingLooks.NONE);
        const first = [...some].sort((a, b) => a.id.localeCompare(b.id, "en", { numeric: true }))[0];
        const b = button(`${kind.label}${some.length > 1 ? ` (${some.length})` : ""}`, () => { choose(first, some.length > 1 && room ? `room:${room.id}` : ""); towards(first); ed.go("part"); });
        if (own) b.append(node("span", {}, gone === some.length ? "taken away" : gone ? `${gone} taken away` : "changed"));
        groups.get(kind.group)?.push([kind.label, b]);
      }
      const words = { Room: room ? "The room" : "Walls, windows, doors", Things: "What stands and hangs here", Outside: "Outside" };
      return [ed.back("start"), node("h4", { className: "edit-title" }, "Every part", node("small", {}, room ? ed.nameOf(room) : "What you see from outside")),
        node("p", { className: "play-small" }, room ? "Press a part in the picture, or choose it here. For the outside, step out of the building." : "Press a part in the picture, or choose it here. For a room, step inside."),
        ...[...groups].filter(([, some]) => some.length).flatMap(([name, some]) => [node("h4", {}, words[name]), node("div", { className: "play-list edit-two" }, ...some.sort((a, b) => a[0].localeCompare(b[0])).map(([, b]) => b))]),
        list().length ? node("p", { className: "play-small" }, `${list().length} of at most ${table.most} changes in this building.`) : null,
        list().length ? button("All parts of the building as they were at first", () => ed.change((d) => { d.looks = []; }), "edit-danger") : null];
    }
    /** The same for a piece of furniture of theirs: what it is made of. `pick(key, sub, value)`. */
    function own(item, pick, live) {
      const made = solid.paletteOf({ thing: item.thing });
      return [["colors", table.thing.set.colors], ["skins", table.thing.set.skins]].flatMap(([key, spec]) => paint(spec, made, item, "", (sub, v) => pick(key, sub, v), (sub, v) => live(key, sub, v), true));
    }
    return { page, listPage, choose, drop, own, get now() { return now; }, shine, kindOf };
  }
  return { make };
})();
