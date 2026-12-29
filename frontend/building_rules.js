/*
 * What happens in a building in 3D when somebody comes in, comes near something or uses it, as the institution has set it (backend/interiors.py).
 * There is only a fixed list of events and of actions: a rule is data and never a program. This file decides which actions come now;
 * building_play.js does them. Nothing here draws or asks the server.
 */
const buildingRules = (() => {
  /** When: what the editor offers, and how it reads. */
  const WHEN = { start: "somebody steps into the building", enter: "somebody comes into", leave: "somebody leaves", near: "somebody comes near", touch: "somebody uses" };
  /** Then: what each action needs, and whether it may happen without somebody having pressed something. */
  const THEN = {
    text: { label: "Show a text", alone: true }, picture: { label: "Show a picture", alone: true }, video: { label: "Show a video", alone: true },
    play: { label: "Play a screen on the wall", alone: true }, stop: { label: "Stop a screen on the wall", alone: true }, sound: { label: "Play a sound", alone: true },
    light: { label: "Switch the lights of a room", alone: true }, door: { label: "Open or close the door of a room", alone: true },
    room: { label: "Show a room, with booking and reporting a fault", alone: true }, page: { label: "Open a page of OmniSpace", alone: false },
    way: { label: "Show the way to a room", alone: false }, walk: { label: "Walk to a room", alone: false }, link: { label: "Offer a web address", alone: false },
  };
  const NEAR = 2.5; // metres
  const MOST = 6; // actions of one event, however many rules there are
  const AGAIN = 1.5; // seconds before the same rule may answer once more

  /** Does "room:p12", "kind:library", "floor:2", "tag:quiet", "item:i3", "thing:shelf" or "building" mean this? */
  function means(what, { room = null, item = "", thing = "", floor = 0 }) {
    const [kind, name] = [what.split(":")[0], what.slice(what.indexOf(":") + 1)];
    if (what === "building") return true;
    if (kind === "room") return room?.id === name;
    if (kind === "kind") return room?.kind === name;
    if (kind === "tag") return (room?.tags || []).some((t) => t.toLowerCase() === name.toLowerCase());
    if (kind === "floor") return floor === Number(name);
    if (kind === "item") return Boolean(item) && item === name;
    return kind === "thing" && Boolean(thing) && thing === name;
  }

  /** `rules`: from the institution. `spots()`: where its things are, [{id, floor, x, y, room}], for what happens near them. */
  function make({ rules = [], spots = () => [] } = {}) {
    let was = { room: null, floor: 0 };
    let clock = 0;
    let begun = false;
    const done = new Map(); // rule -> when it answered last
    const near = new Set();
    function answer(does, about, pressed = false) {
      const found = [];
      for (const rule of rules) {
        if (rule.off || rule.when.does !== does || !means(rule.when.what || "building", about)) continue;
        const last = done.get(rule.id);
        if (last !== undefined && (rule.once || clock - last < AGAIN)) continue;
        done.set(rule.id, clock);
        for (const action of rule.then) if (found.length < MOST) found.push({ ...action, rule: rule.id, about, pressed, alone: pressed || THEN[action.do]?.alone || false });
      }
      return found.filter((a) => THEN[a.do]);
    }
    return {
      /** Every moment: `here` is {floor, x, y, room: the part or null}, or null for somebody who is outside. */
      tick(here, dt) {
        clock += dt;
        if (!here) { was = { room: null, floor: 0 }; near.clear(); begun = false; return []; }
        const all = [];
        if (!begun) { begun = true; all.push(...answer("start", here)); }
        if (here.room && here.room.id !== was.room?.id) {
          if (was.room) all.push(...answer("leave", { room: was.room, floor: was.room.floor }));
          all.push(...answer("enter", { room: here.room, floor: here.floor !== was.floor ? here.floor : 0 }));
          was = { room: here.room, floor: here.floor };
        }
        for (const spot of spots()) {
          const far = spot.floor === here.floor && spot.room === here.room?.id ? Math.hypot(spot.x - here.x, spot.y - here.y) : Infinity;
          const reach = Math.max(NEAR, ...rules.filter((r) => r.when.does === "near" && r.when.what === `item:${spot.id}`).map((r) => r.when.within || NEAR));
          if (far < reach && !near.has(spot.id)) { near.add(spot.id); all.push(...answer("near", { item: spot.id, room: here.room, floor: here.floor })); }
          else if (far > reach * 1.4) near.delete(spot.id);
        }
        return all.slice(0, MOST);
      },
      /** Somebody uses a thing: {item} for one of the institution's, {thing} for furniture, {room} where it is. */
      touch: (about) => answer("touch", about, true),
      /** Whether a rule waits for this, so that it can be offered. */
      waits: (about) => rules.some((r) => !r.off && r.when.does === "touch" && means(r.when.what || "building", about) && !(r.once && done.has(r.id))),
      forget() { done.clear(); near.clear(); was = { room: null, floor: 0 }; begun = false; },
    };
  }

  /** A rule as people read it. `named(what)` says the name of a room or thing. */
  function inWords(rule, named) {
    const what = rule.when.what || "building";
    const when = rule.when.does === "start" ? WHEN.start : `${WHEN[rule.when.does]} ${what === "building" ? "any room" : named(what)}`;
    const about = (a) => ({ text: `show "${a.title || a.text || ""}"`, picture: `show the picture ${a.file ? named(`file:${a.file}`) : "from the web"}`, video: `show the video ${a.file ? named(`file:${a.file}`) : "from the web"}`, sound: `play the sound ${named(`file:${a.file}`)}`, play: `play ${named(`item:${a.item}`)}`, stop: `stop ${named(`item:${a.item}`)}`,
      light: `switch the lights ${a.on === false ? "off" : "on"} in ${a.part ? named(`room:${a.part}`) : "that room"}`, door: `${a.on === false ? "close" : "open"} the door of ${a.part ? named(`room:${a.part}`) : "that room"}`, room: `show the room ${a.part ? named(`room:${a.part}`) : "itself"}`, page: `open ${named(`page:${a.page}`)}`,
      way: `show the way to ${named(`room:${a.part}`)}`, walk: `walk to ${named(`room:${a.part}`)}`, link: `offer the address ${a.url}` }[a.do]);
    return `When ${when}: ${rule.then.map(about).join(", then ")}.${rule.once ? " Once for each visit." : ""}`;
  }

  return { WHEN, THEN, NEAR, means, make, inWords };
})();
