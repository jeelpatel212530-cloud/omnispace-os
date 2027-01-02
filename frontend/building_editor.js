/*
 * Changing a building in 3D while one stands in it: press a wall, the floor or a thing, and choose. For whoever may do that at an institution.
 * Everything is tried out in a draft that only this person sees, until it is saved for everybody. Nothing here is a program: what can be chosen
 * comes from the lists of backend/interiors.py, which checks everything once more. Used by way.js and by the file to try the view with.
 */
const buildingEditor = (() => {
  const SIDES = { N: "Back wall on the plan", E: "Right wall on the plan", S: "Front wall on the plan", W: "Left wall on the plan" };
  const HANGS = ["logo", "picture", "screen", "text"];
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const clean = (o) => { for (const [k, v] of Object.entries(o)) if (v === "" || v === undefined || v === null) delete o[k]; return o; };
  const round = (n) => Math.round(n * 100) / 100;

  /**
   * `play`: from buildingPlay.make(). `solid`: the view. `hooks`: {get(): what is saved, lists(): the catalogue, try(draft), save(draft), files(): {files, used, most}, upload(File), remove(id), url(id),
   * wish(text, draft, room) -> {content, said}, earlier() and earlier(version), room(part): opens the page of a room, building: {name, tags, save(name, tags)}, done()}. What returns a promise may fail with a sentence.
   */
  function make(play, solid, hooks) {
    const { node, button } = play;
    const lists = hooks.lists;
    let draft = shortened(hooks.get());
    let saved = JSON.stringify(draft);
    const undo = [];
    let files = { files: [], used: 0, most: 0 };
    let page = { is: "start" };
    let moving = null; // what is put to another place with the next press: the id of something of theirs, or a part of the building
    let trying = false;
    let busy = false;

    /** Only what can be saved: the server adds names, sizes and the logo to what everybody sees. */
    function shortened(all) { const c = copy(all || {}); return { settings: { doors: "near", speed: "normal", welcome: "", names: {}, tags: {}, ...c.settings }, rooms: c.rooms || {}, outside: c.outside || {}, items: c.items || [], rules: c.rules || [], looks: c.looks || [] }; }
    /** What is drawn: the draft with what belongs to the institution. */
    const whole = () => ({ ...hooks.get(), ...copy(draft), files: Object.fromEntries(files.files.map((f) => [f.file_id, f])) });
    const changed = () => JSON.stringify(draft) !== saved;
    const partOf = (id) => solid.plan().parts.find((p) => p.id === id);
    const nameOf = (p) => (!p ? "a room that is not there any more" : p.code && !p.name.includes(p.code) ? `${p.code}, ${p.name}` : p.name);
    const here = () => solid.live.roomNow();
    const fileOf = (id) => files.files.find((f) => f.file_id === id);
    const nameOfItem = (i) => i.name || i.title || (i.kind === "thing" ? lists.things[i.thing] : lists.kinds[i.kind]);
    const freeId = (front, all) => { let n = 1; while (all.some((o) => o.id === `${front}${n}`)) n += 1; return `${front}${n}`; };

    /** Changes the draft, shows it at once, and remembers the state before. `again`: also draws the panel anew. */
    function change(how, again = true) {
      const before = JSON.stringify(draft);
      how(draft);
      if (JSON.stringify(draft) === before) return;
      if (undo.at(-1) !== before) undo.push(before);
      if (undo.length > 60) undo.shift();
      say(""); // "Saved" was about the state before
      hooks.try(whole());
      if (again) draw(); else head();
    }

    /** Shows a change while somebody still moves a slider. Nothing is remembered of it. */
    function preview(how) { const d = copy(draft); how(d); hooks.try({ ...whole(), ...d }); }

    // ---- the panel ---------------------------------------------------------------------------------------
    const says = node("p", { className: "play-small edit-says", data: { role: "status", "aria-live": "polite" } });
    const undoButton = button("Undo", () => { const was = undo.pop(); if (was) { draft = JSON.parse(was); say(""); hooks.try(whole()); if (page.id && !draft.items.some((i) => i.id === page.id) && page.is === "item") page = { is: "start" }; draw(); } });
    const saveButton = button("Save for everybody", save, "primary");
    const tryButton = button("Try it", () => trial(true));
    const body = node("div", { className: "edit-body" });
    const panel = node("section", { className: "play-edit", data: { "aria-label": "Change this building" } },
      node("header", {}, node("h3", { tabIndex: -1 }, "Change this building"), node("button", { type: "button", className: "play-close", act: () => leave(), data: { "aria-label": "Close" } }, "×")),
      node("div", { className: "play-row edit-head" }, saveButton, undoButton, tryButton), says, body);
    const back = node("button", { type: "button", className: "play-tool edit-back", hidden: true, act: () => trial(false) }, "Back to changing");
    panel.addEventListener("click", (e) => { // before the button itself does something. With the keyboard nothing lies under a finger
      const on = e.target.closest("label, button, input, select, textarea, summary");
      last = e.detail && on ? { x: e.clientX, y: e.clientY, at: performance.now(), on: called(on) } : null;
    }, true);
    play.box.parentElement.append(panel, back);

    const field = (label, input, small = "") => node("label", { className: "edit-field" }, node("span", {}, label), input, small ? node("small", {}, small) : null);
    /** An input that changes the draft when it is left. */
    function put(kind, value, set, more = {}) {
      const input = node(kind === "area" ? "textarea" : "input", { ...(kind === "area" ? { rows: 3 } : { type: kind }), value: value ?? "", ...more });
      input.addEventListener(kind === "color" || kind === "area" || kind === "text" ? "change" : "change", () => change(() => set(input.type === "number" ? (input.value === "" ? null : Number(input.value)) : input.value), kind === "color"));
      return input;
    }
    function select(value, options, set, more = {}) {
      const s = node("select", more);
      const add = (to, [v, label]) => { const o = node("option", { value: v }, label); if (v === (value ?? "")) o.selected = true; to.append(o); };
      for (const one of options) if (Array.isArray(one[1])) { const g = node("optgroup", { label: one[0] }); one[1].forEach((o) => add(g, o)); if (one[1].length) s.append(g); } else add(s, one);
      s.value = value ?? "";
      s.addEventListener("change", () => change(() => set(s.value)));
      return s;
    }
    const tick = (label, on, set) => { const i = node("input", { type: "checkbox", checked: Boolean(on) }); i.addEventListener("change", () => change(() => set(i.checked))); return node("label", { className: "edit-tick" }, i, label); };
    const go = (is, more = {}) => button(more.label, () => { page = { is, ...more }; draw(); });
    const backTo = (is = "start", label = "‹ Back") => button(label, () => { page = { is }; moving = null; draw(); }, "edit-link");
    const parts_ = buildingParts.make({ node, button, field, solid, lists, draft: () => draft, change, preview, draw: () => draw(), nameOf, back: backTo, go: (is, more = {}) => { page = { is, ...more }; draw(); },
      move: (p) => { moving = p; say("Press the place where it should go."); } });
    function say(text, wrong = false) { says.textContent = text; says.classList.toggle("is-wrong", wrong); }
    async function work(what) {
      if (busy) return;
      busy = true;
      panel.classList.add("is-busy");
      try { await what(); } catch (err) { say(err.message, true); }
      busy = false;
      panel.classList.remove("is-busy");
    }
    function head() {
      saveButton.disabled = !changed();
      undoButton.disabled = !undo.length;
    }
    const TWICE = 600; // milliseconds in which two presses belong together
    const called = (e) => e.getAttribute("aria-label") || e.textContent;
    let last = null; // the press before: {x, y, at, on}
    function draw() {
      panel.classList.remove("is-asking");
      head();
      if (!["part", "parts"].includes(page.is)) parts_.drop();
      const parts = { part: () => parts_.page(page), parts: parts_.listPage, start: startPage, item: itemPage, add: addPage, room: roomPage, building: buildingPage, rules: rulesPage, rule: rulePage, files: filesPage, earlier: earlierPage }[page.is]();
      // after a change on the same page people go on where they were, with the same control under the finger or the keyboard
      const same = `${page.is} ${page.id || ""} ${parts_.now?.id || ""}`;
      const stays = same === draw.last;
      const controls = () => [...body.querySelectorAll("input, select, textarea, button, summary")];
      const [top, was] = [body.scrollTop, stays ? controls().indexOf(document.activeElement) : -1];
      draw.last = same;
      body.replaceChildren(...parts.flat().filter(Boolean));
      body.scrollTop = stays ? top : 0;
      if (was >= 0) controls()[was]?.focus({ preventScroll: true });
      shelter();
    }
    /** Whoever presses twice must not move the slider that the first press has put under the finger. What is still the same button (+, Undo) goes on answering. */
    function shelter() {
      if (!last || performance.now() - last.at > TWICE) return;
      const under = document.elementFromPoint(last.x, last.y)?.closest("label, button, input, select, textarea, summary");
      if (!under || !body.contains(under) || called(under) === last.on) return;
      under.classList.add("is-new");
      setTimeout(() => under.classList.remove("is-new"), TWICE);
    }

    function startPage() {
      const room = here();
      const mine = draft.items.filter((i) => (room ? i.part === room.id : i.spot === "entrance"));
      const lost = draft.items.filter((i) => i.part && !partOf(i.part));
      return [
        node("p", {}, moving ? "Press the place where it should go." : solid.isInside() ? "Press anything you see: a wall, a window, a lamp, a chair. Or choose here." : "Press anything you see: a wall, a window, the roof, a tree, the sky. Step inside to change a room."),
        node("div", { className: "play-list" }, go("parts", { label: room ? "Every part of this room" : "Every part you see from outside" })),
        hooks.wish ? wishBox() : null,
        // names and tags of the building and of rooms count everywhere, so they are saved apart, with the right to change those
        page.elsewhere?.length ? node("div", { className: "play-list" }, ...page.elsewhere.map((e) => button(`Save ${e.tags ? `the tags ${e.tags.join(", ")}` : `the name “${e.name}”`} for ${e.said}`, () => work(async () => { say(await hooks.elsewhere(e)); page.elsewhere = page.elsewhere.filter((o) => o !== e); draw(); }), "primary"))) : null,
        room ? node("div", { className: "play-list" }, go("add", { label: `Add something in ${nameOf(room)}` }), go("room", { label: "Colours, name and tags of this room", part: room.id })) : null,
        mine.length ? node("h4", {}, room ? "Yours in this room" : "Yours outside") : null,
        node("div", { className: "play-list" }, ...mine.map((i) => go("item", { label: nameOfItem(i), id: i.id }))),
        lost.length ? node("h4", {}, "Their room is gone") : null,
        lost.length ? node("div", { className: "play-list" }, ...lost.map((i) => go("item", { label: nameOfItem(i), id: i.id }))) : null,
        node("h4", {}, "The whole building"),
        node("div", { className: "play-list" }, go("rules", { label: `What happens when somebody comes or uses something (${draft.rules.length})` }), go("building", { label: "Welcome, doors, outside, name and tags" }), go("files", { label: "Pictures, videos and sounds" }), hooks.earlier ? go("earlier", { label: "Earlier states" }) : null),
      ];
    }
    /** In one's own words: the assistant proposes, a program checks it, and it is only a draft until somebody saves it. */
    function wishBox() {
      const text = node("textarea", { rows: 2, placeholder: "For example: put our logo over the entrance and play the welcome video in the hall", data: { "aria-label": "Say what you would like" } });
      return node("div", { className: "edit-wish" }, text, button("Do it for me", () => wish(text.value)));
    }
    const wish = (words) => work(async () => {
        if (!words.trim()) return say("Write what you would like first.", true);
        say("Working it out…");
        const got = await hooks.wish(words.trim(), draft, here()?.id || "");
        change((d) => Object.assign(d, shortened(got.content)), false);
        page = { is: "start", elsewhere: got.elsewhere || [] };
        draw();
        say(`${got.said} It is only a draft: look at it, then save it or press Undo.`);
        return undefined;
      });

    // ---- adding ----------------------------------------------------------------------------------------------
    /** What fits at a place: on a wall what hangs, on the floor what stands. */
    function addPage() {
      const { at } = page;
      const spot = at || {};
      const make = (kind, more = {}) => button(more.label || lists.kinds[kind], () => add(kind, spot, more), "");
      const room = partOf(spot.part) || here();
      if (!room) return [backTo(), node("p", {}, "Step into a room first.")];
      const hangs = [make("picture"), make("screen", { label: "Screen with a video, pictures or text" }), make("text"), make("logo")];
      const stands = [make("stand"), ...Object.entries(lists.things).map(([thing, label]) => make("thing", { thing, label }))];
      return [backTo(parts_.now ? "part" : "start"), node("h4", {}, at?.side ? `On this wall of ${nameOf(room)}` : at ? `Here in ${nameOf(room)}` : `In ${nameOf(room)}`), !at || at.side ? node("div", { className: "play-list" }, ...hangs) : null, !at || !at.side ? node("h4", {}, "Standing on the floor") : null, !at || !at.side ? node("div", { className: "play-list edit-two" }, ...stands) : null];
    }
    function add(kind, spot, { thing } = {}) {
      const room = partOf(spot.part) || here();
      const i = solid.here();
      const id = freeId("i", draft.items);
      const pictures = files.files.filter((f) => f.kind === "picture");
      const item = { id, kind, part: room.id };
      if (HANGS.includes(kind)) Object.assign(item, clean({ side: spot.side, at: spot.at, high: spot.high ? Math.max(0.8, Math.min(2.2, spot.high)) : 1.7 }), { wide: { logo: 1.4, picture: 1.2, screen: 1.8, text: 1.2 }[kind] });
      else {
        const [x, y] = spot.x !== undefined ? [spot.x, spot.y] : i ? [i.x - room.x + Math.sin(i.yaw) * 1.4, i.y - room.y + Math.cos(i.yaw) * 1.4] : [room.w / 2, room.d / 2];
        Object.assign(item, { x: round(Math.max(0.3, Math.min(room.w - 0.3, x))), y: round(Math.max(0.3, Math.min(room.d - 0.3, y))), turn: i ? (Math.round((((i.yaw + Math.PI) * 180) / Math.PI) / 90) * 90 + 360) % 360 : 0 });
      }
      if (kind === "text") Object.assign(item, { title: "New notice", text: "Write your text here." });
      if (kind === "stand") Object.assign(item, { title: "Welcome", text: "Write your text here." });
      if (kind === "thing") item.thing = thing;
      if (kind === "screen") Object.assign(item, { shows: "text", title: hooks.get()?.name || "Welcome", text: "Choose what this screen shows." });
      if (kind === "picture") { if (!pictures.length) { page = { is: "files", then: () => add(kind, spot) }; draw(); say("Send a picture first. Then it hangs here."); return; } item.file = pictures[0].file_id; }
      change((d) => d.items.push(item), false);
      page = { is: "item", id };
      draw();
      if (solid.own.lost().includes(id)) say("There is no free place for it on this wall. Choose another wall, or make it smaller.", true);
    }

    // ---- one thing ----------------------------------------------------------------------------------------------
    const roomOptions = () => Array.from({ length: solid.plan().floors }, (_, n) => [`Floor ${n + 1}`, solid.plan().on(n + 1).map((p) => [p.id, nameOf(p)])]);
    const fileField = (label, kind, value, set, none = "") => field(label, select(value, [...(none || !value ? [["", none || "Choose one"]] : []), ...files.files.filter((f) => f.kind === kind).map((f) => [f.file_id, f.name])], set));
    function itemPage() {
      const item = draft.items.find((i) => i.id === page.id);
      if (!item) { page = { is: "start" }; return startPage(); }
      const set = (key) => (v) => { const i = draft.items.find((o) => o.id === item.id); if (v === "" || v === null || v === undefined) delete i[key]; else i[key] = v; };
      const hangs = HANGS.includes(item.kind);
      const nudge = (label, how) => button(label, () => change((d) => { const i = d.items.find((o) => o.id === item.id); how(i); }), "edit-small");
      const flat = () => solid.own.on(partOf(item.part)?.floor || 1).find((o) => o.item.id === item.id)?.spot;
      const along = (by) => (i) => { const s = flat(); const p = partOf(i.part); if (!s || !p) return; i.side = s.side; i.at = round((s.from + s.to) / 2 - (s.along ? p.x : p.y) + by); };
      // left and right as one sees them from the room: along the wall it is the other way round on two of the four sides
      const left = ["N", "E"].includes(flat()?.side) ? -0.25 : 0.25;
      const parts = [backTo(), node("h4", {}, lists.kinds[item.kind])];
      parts.push(field("Name", put("text", item.name, set("name"), { maxLength: 60, placeholder: "What people read on the button" })));
      if (item.kind === "screen") parts.push(field("It shows", select(item.shows, Object.entries(lists.shows), (v) => { set("shows")(v); const i = draft.items.find((o) => o.id === item.id); if (v === "text" && !i.title && !i.text) i.title = "Welcome"; if (v === "video" && !i.file && !i.url) { const f = files.files.find((o) => o.kind === "video"); if (f) i.file = f.file_id; } if (v === "pictures" && !i.files?.length) { const f = files.files.find((o) => o.kind === "picture"); if (f) i.files = [f.file_id]; } })));
      if (item.kind === "picture") parts.push(fileField("Picture", "picture", item.file, set("file")));
      if (item.kind === "stand") parts.push(fileField("Poster", "picture", item.file, set("file"), "None, only text"));
      if (item.shows === "video") {
        parts.push(fileField("Video", "video", item.file, (v) => { set("file")(v); if (v) set("url")(""); }, "One at a web address of ours"));
        if (!item.file) parts.push(field("Web address of the video", put("url", item.url, set("url"), { placeholder: "https://" }), "On a computer of your institution, so nothing has to be stored here. It starts when somebody presses play, because their device then connects to that address."));
        parts.push(fileField("Picture before it plays", "picture", item.poster, set("poster"), "None"));
        if (item.file) parts.push(tick("Plays without sound when somebody comes in", item.auto !== false, (v) => { draft.items.find((o) => o.id === item.id).auto = v; }));
      }
      if (item.shows === "pictures") {
        parts.push(node("fieldset", { className: "edit-files" }, node("legend", {}, "Pictures"), ...files.files.filter((f) => f.kind === "picture").map((f) => tick(f.name, item.files?.includes(f.file_id), (on) => { const i = draft.items.find((o) => o.id === item.id); i.files = on ? [...(i.files || []), f.file_id] : (i.files || []).filter((x) => x !== f.file_id); }))));
        parts.push(field("Seconds for each", put("number", item.seconds || 8, set("seconds"), { min: 3, max: 120 })));
      }
      if (["picture", "screen"].includes(item.kind) || item.kind === "stand") if (item.kind === "picture" || item.kind === "stand" || item.shows === "video") parts.push(go("files", { label: "Send a new file", then: () => { page = { is: "item", id: item.id }; } }));
      const writes = item.kind === "text" || item.shows === "text" || (item.kind === "stand" && !item.file);
      if (writes) parts.push(field("Title", put("text", item.title, set("title"), { maxLength: 80 })));
      if (writes || ["picture", "thing"].includes(item.kind)) parts.push(field(writes ? "Text" : "What people read when they look at it", put("area", item.text, set("text"), { maxLength: 600 })));
      if (writes || item.shows === "room" || item.shows === "logo" || (item.kind === "logo" && item.plate === "colour")) parts.push(field("Colour", put("color", item.color || hooks.get()?.look?.colour || "#1c3a57", set("color"))));
      if (item.kind === "logo") parts.push(field("Ground", select(item.plate || "white", [["white", "White plate"], ["colour", "Coloured plate"], ["none", "None, only the logo"]], set("plate"))), hooks.get()?.look?.logo ? null : node("p", { className: "play-small" }, "Your institution has no logo yet. It is set under Records and settings."));
      if (item.kind === "picture") parts.push(field("Frame", select(item.frame || "wood", [["wood", "Wood"], ["black", "Black"], ["white", "White"], ["none", "None"]], set("frame"))));
      if (item.kind === "thing") {
        const paint = (i, key, sub, v) => { const all = { ...i[key] }; if (v) all[sub] = v; else delete all[sub]; if (Object.keys(all).length) i[key] = all; else delete i[key]; };
        const mine = (d) => d.items.find((o) => o.id === item.id);
        parts.push(node("div", { className: "play-row" }, nudge("Larger", (i) => { i.size = round(Math.min(5, (i.size || 1) * 1.1)); }), nudge("Smaller", (i) => { i.size = round(Math.max(0.2, (i.size || 1) / 1.1)); }), item.size && item.size !== 1 ? nudge("Usual size", (i) => { delete i.size; }) : null),
          node("details", { className: "edit-exact" }, node("summary", {}, "Colours and materials"), ...parts_.own(item, (key, sub, v) => change((d) => paint(mine(d), key, sub, v), false), (key, sub, v) => preview((d) => paint(mine(d), key, sub, v))).filter(Boolean)));
      }
      parts.push(node("h4", {}, "Its place"));
      if (item.spot !== "entrance") {
        parts.push(node("div", { className: "play-row" }, ...(hangs ? [nudge("← Left", along(left)), nudge("Right →", along(-left)), nudge("↑ Higher", (i) => { i.high = round(Math.min(3, (i.high || 1.7) + 0.1)); }), nudge("↓ Lower", (i) => { i.high = round(Math.max(0.4, (i.high || 1.7) - 0.1)); })]
          : [nudge("Turn", (i) => { i.turn = ((i.turn || 0) + 90) % 360; }), ...[["← ", -1, 0], ["→ ", 1, 0], ["↑ ", 0, -1], ["↓ ", 0, 1]].map(([label, x, y]) => nudge(`${label}on the plan`, (i) => { const p = partOf(i.part); i.x = round(Math.max(0.3, Math.min(p.w - 0.3, i.x + x * 0.25))); i.y = round(Math.max(0.3, Math.min(p.d - 0.3, i.y + y * 0.25))); }))]),
        ...(hangs ? [nudge("Larger", (i) => { i.wide = round(Math.min(8, i.wide * 1.15)); }), nudge("Smaller", (i) => { i.wide = round(Math.max(0.2, i.wide / 1.15)); })] : [])));
        parts.push(button(moving === item.id ? "Press the new place in the picture…" : "Put it somewhere else", () => { moving = moving === item.id ? null : item.id; draw(); }));
        parts.push(field("Room", select(item.part, roomOptions(), (v) => { const i = draft.items.find((o) => o.id === item.id); i.part = v; delete i.side; delete i.at; if (!hangs) { const p = partOf(v); Object.assign(i, { x: round(p.w / 2), y: round(p.d / 2) }); } })));
        if (hangs) parts.push(field("Wall", select(item.side || "", [["", "Wherever it fits best"], ...Object.entries(SIDES)], (v) => { set("side")(v); set("at")(""); })));
      } else parts.push(node("div", { className: "play-row" }, nudge("Larger", (i) => { i.wide = round(Math.min(8, i.wide * 1.15)); }), nudge("Smaller", (i) => { i.wide = round(Math.max(0.2, i.wide / 1.15)); })));
      parts.push(field("Tags", put("text", (item.tags || []).join(", "), (v) => set("tags")(v ? v.split(",").map((t) => t.trim()).filter(Boolean) : ""), { maxLength: 300 })));
      const about = draft.rules.filter((r) => r.when.what === `item:${item.id}` || r.then.some((a) => a.item === item.id));
      parts.push(node("h4", {}, "When somebody uses it"), about.length ? node("div", { className: "play-list" }, ...about.map((r) => go("rule", { label: r.name || words(r), id: r.id }))) : node("p", { className: "play-small" }, "It shows itself larger, or plays its video. You can let something else happen."),
        button("Let something happen", () => newRule({ does: "touch", what: `item:${item.id}` })));
      parts.push(node("div", { className: "play-row" }, button("Take it away", () => { change((d) => { d.items = d.items.filter((i) => i.id !== item.id); d.rules = d.rules.map((r) => ({ ...r, then: r.then.filter((a) => a.item !== item.id) })).filter((r) => r.then.length && r.when.what !== `item:${item.id}`); }, false); page = { is: "start" }; draw(); }, "edit-danger")));
      return parts;
    }

    // ---- a room, and the building ----------------------------------------------------------------------------
    function roomPage() {
      const p = partOf(page.part);
      if (!p) return [backTo()];
      const look = draft.rooms[p.id] || {};
      const set = (key) => (v) => { const r = draft.rooms[p.id] ||= {}; if (!v) delete r[key]; else r[key] = v; if (!Object.keys(r).length) delete draft.rooms[p.id]; };
      const colour = (label, key, start) => node("div", { className: "edit-colour" }, field(label, put("color", look[key] || start, set(key))), look[key] ? button("As before", () => change(() => set(key)("")), "edit-small") : null);
      return [backTo(), node("h4", {}, nameOf(p)), colour("Walls", "wall", "#f3eee4"), colour("Lower part of the walls", "lower", "#d8c9ae"), field("Floor", select(look.floor || "", [["", "As before"], ...Object.entries(lists.surfaces)], set("floor"))),
        tick("Without the furniture that OmniSpace has made up", look.empty, set("empty")),
        node("h4", {}, "Name and tags"),
        ...(p.space_id ? [node("p", { className: "play-small" }, `${nameOf(p)} is a room that can be booked. Its name, seats and tags count everywhere in OmniSpace.`), hooks.room ? button("Change this room", () => hooks.room(p)) : null]
          : [field("Name", put("text", draft.settings.names[p.id], (v) => { if (v) draft.settings.names[p.id] = v; else delete draft.settings.names[p.id]; }, { maxLength: 60, placeholder: p.name })),
            field("Tags", put("text", (draft.settings.tags[p.id] || []).join(", "), (v) => { const t = v.split(",").map((x) => x.trim()).filter(Boolean); if (t.length) draft.settings.tags[p.id] = t; else delete draft.settings.tags[p.id]; }, { maxLength: 300, placeholder: "quiet, wifi" }))]),
        node("h4", {}, "When somebody comes in"), button("Let something happen", () => newRule({ does: "enter", what: `room:${p.id}` }))];
    }
    function buildingPage() {
      const s = draft.settings;
      const set = (key) => (v) => { if (v) s_()[key] = v; else delete s_()[key]; };
      const s_ = () => draft.settings;
      const front = draft.items.find((i) => i.spot === "entrance");
      const b = hooks.building?.();
      const [name, tags] = b ? [node("input", { type: "text", value: b.name, maxLength: 120 }), node("input", { type: "text", value: (b.tags || []).join(", "), maxLength: 400, placeholder: "science, step-free, open late" })] : [];
      return [backTo(),
        ...(b ? [node("h4", {}, "Name and tags of the building"), field("Name", name), field("Tags", tags, "Your own words, with commas between them. They are shown at the entrance and on the campus, and people find the building by them."), button("Save name and tags", () => work(async () => { say(await b.save(name.value, tags.value.split(",").map((t) => t.trim()).filter(Boolean))); }))] : []),
        node("h4", {}, "Outside"),
        front ? go("item", { label: "Logo over the entrance", id: front.id }) : button("Put the logo over the entrance", () => { const id = freeId("i", draft.items); change((d) => d.items.push({ id, kind: "logo", spot: "entrance", wide: 3 }), false); page = { is: "item", id }; draw(); }),
        node("div", { className: "edit-colour" }, field("Colour of the outside", put("color", draft.outside.wall || "#ece6da", (v) => { draft.outside.wall = v; })), draft.outside.wall ? button("As before", () => change((d) => { delete d.outside.wall; }), "edit-small") : null),
        field("Bricks", select(draft.outside.bricks || "", [["", "At the stairs and lifts"], ["all", "Everywhere"], ["none", "Nowhere"]], (v) => { if (v) draft.outside.bricks = v; else delete draft.outside.bricks; })),
        node("h4", {}, "Inside"),
        field("Welcome", put("area", s.welcome, (v) => { s_().welcome = v; }, { maxLength: 400, placeholder: "What people read when they step in" })),
        field("People begin", select(s.start || "", [["", "At the entrance"], ...roomOptions()], set("start"))),
        field("Doors", select(s.doors, [["near", "Open by themselves"], ["touch", "Open when somebody opens them"], ["open", "Always stand open"]], set("doors"))),
        field("People walk", select(s.speed, [["slow", "Slowly"], ["normal", "At normal speed"], ["fast", "Fast"]], set("speed")))];
    }

    // ---- rules -----------------------------------------------------------------------------------------------------------
    const nameOfFile = (id) => fileOf(id)?.name || "a file that is gone";
    function named(what) {
      const [kind, name] = [what.split(":")[0], what.slice(what.indexOf(":") + 1)];
      if (kind === "room") return nameOf(partOf(name));
      if (kind === "item") { const i = draft.items.find((o) => o.id === name); return i ? `“${nameOfItem(i)}”` : "a thing that is gone"; }
      if (kind === "kind") return `any ${name.replace(/_/g, " ")}`;
      if (kind === "tag") return `any room with the tag “${name}”`;
      if (kind === "floor") return `floor ${name}`;
      if (kind === "file") return `“${nameOfFile(name)}”`;
      if (kind === "page") return `“${lists.pages[name]}”`;
      if (kind === "thing") return (lists.used[name] || name).toLowerCase();
      return "the building";
    }
    const words = (r) => buildingRules.inWords(r, named);
    function newRule(when) {
      const id = freeId("r", draft.rules);
      change((d) => d.rules.push({ id, when, then: [{ do: "text", title: "", text: "Write your text here." }] }), false);
      page = { is: "rule", id };
      draw();
    }
    function rulesPage() {
      return [backTo(), node("p", { className: "play-small" }, "Everybody gets the same rules. What somebody may do does not change by them: booking or a report asks for the same rights as everywhere."),
        node("div", { className: "play-list" }, ...draft.rules.map((r) => go("rule", { label: `${r.off ? "Off: " : ""}${r.name ? `${r.name}. ` : ""}${words(r)}`, id: r.id }))), draft.rules.length ? null : node("p", {}, "There are none yet."),
        button("Add a rule", () => newRule({ does: "enter", what: here() ? `room:${here().id}` : "building" }), "primary")];
    }
    function rulePage() {
      const rule = draft.rules.find((r) => r.id === page.id);
      if (!rule) { page = { is: "rules" }; return rulesPage(); }
      const now = () => draft.rules.find((r) => r.id === rule.id);
      const { does } = rule.when;
      const kinds = [...new Set(solid.plan().parts.map((p) => p.kind))].map((k) => [`kind:${k}`, `Any ${k.replace(/_/g, " ")}`]);
      const tags = [...new Set(solid.plan().parts.flatMap((p) => p.tags || []))].map((t) => [`tag:${t}`, `Any room with “${t}”`]);
      const items = draft.items.filter((i) => i.spot !== "entrance").map((i) => [`item:${i.id}`, `${nameOfItem(i)}, in ${nameOf(partOf(i.part))}`]);
      const targets = does === "start" ? [] : does === "near" ? items : does === "touch" ? [["Yours", items], ["In every room", Object.entries(lists.used).map(([k, l]) => [`thing:${k}`, l])]]
        : [["building", "Any room"], ["Kind of room", kinds], ...(tags.length ? [["Tag", tags]] : []), ["Floor", Array.from({ length: solid.plan().floors }, (_, n) => [`floor:${n + 1}`, `Floor ${n + 1}`])], ...roomOptions().map(([l, all]) => [l, all.map(([v, t]) => [`room:${v}`, t])])];
      const first = (v) => ({ start: "building", enter: "building", leave: "building", near: items[0]?.[0], touch: items[0]?.[0] || "thing:counter" })[v];
      const parts = [backTo("rules"), field("Name", put("text", rule.name, (v) => { if (v) now().name = v; else delete now().name; }, { maxLength: 60, placeholder: "Only for you" })),
        field("When", select(does, Object.entries(lists.events).filter(([k]) => k !== "near" || items.length), (v) => { now().when = { does: v, what: first(v) }; })),
        targets.length ? field({ near: "Which one", touch: "Which one", enter: "Where", leave: "Where" }[does], select(rule.when.what, targets, (v) => { now().when.what = v; })) : null,
        does === "near" ? field("How near, in metres", put("number", rule.when.within || 2.5, (v) => { now().when.within = Math.max(1, Math.min(8, v || 2.5)); }, { min: 1, max: 8, step: 0.5 })) : null,
        node("h4", {}, "Then"), ...rule.then.map((a, n) => actionBox(rule, a, n, now)),
        rule.then.length < 6 ? button("And then something else", () => change(() => now().then.push({ do: "text", text: "Write your text here." }))) : null,
        tick("Only once for each visit", rule.once, (v) => { if (v) now().once = true; else delete now().once; }), tick("Switched off for now", rule.off, (v) => { if (v) now().off = true; else delete now().off; }),
        node("div", { className: "play-row" }, button("Delete this rule", () => { change((d) => { d.rules = d.rules.filter((r) => r.id !== rule.id); }, false); page = { is: "rules" }; draw(); }, "edit-danger"))];
      return parts;
    }
    function actionBox(rule, a, n, now) {
      const set = (key) => (v) => { const o = now().then[n]; if (v === "" || v === null) delete o[key]; else o[key] = v; };
      const screens = draft.items.filter((i) => i.shows === "video").map((i) => [i.id, nameOfItem(i)]);
      const firstOf = (kind) => files.files.find((f) => f.kind === kind)?.file_id || "";
      const fresh = (v) => clean({ text: { do: v, text: "Write your text here." }, picture: { do: v, file: firstOf("picture") }, video: { do: v, file: firstOf("video") }, sound: { do: v, file: firstOf("sound") }, play: { do: v, item: screens[0]?.[0] }, stop: { do: v, item: screens[0]?.[0] }, light: { do: v, on: true }, door: { do: v, on: true }, room: { do: v }, page: { do: v, page: "timetable" }, link: { do: v, url: "https://", text: "" }, way: { do: v, part: solid.plan().parts.find((p) => p.code)?.id }, walk: { do: v, part: solid.plan().parts.find((p) => p.code)?.id } }[v]);
      const can = Object.entries(lists.actions).filter(([k]) => (!["play", "stop"].includes(k) || screens.length));
      const that = ["enter", "leave", "touch", "near"].includes(rule.when.does) ? [["", "This room"]] : [];
      const more = {
        text: () => [field("Title", put("text", a.title, set("title"), { maxLength: 80 })), field("Text", put("area", a.text, set("text"), { maxLength: 600 }))],
        picture: () => [fileField("Picture", "picture", a.file, set("file")), field("Words under it", put("text", a.text, set("text"), { maxLength: 200 }))],
        video: () => [fileField("Video", "video", a.file, (v) => { set("file")(v); if (v) set("url")(""); }, "One at a web address of ours"), a.file ? null : field("Web address", put("url", a.url, set("url"), { placeholder: "https://" }))],
        sound: () => [fileField("Sound", "sound", a.file, set("file")), node("p", { className: "play-small" }, "People hear it only when they have switched sounds on. Everybody else gets a button.")],
        play: () => [field("Screen", select(a.item, screens, set("item")))], stop: () => [field("Screen", select(a.item, screens, set("item")))],
        light: () => [field("Lights", select(a.on === false ? "off" : "on", [["on", "On"], ["off", "Off"]], (v) => { now().then[n].on = v === "on"; })), field("Where", select(a.part || "", [...that, ...roomOptions()], set("part")))],
        door: () => [field("Door", select(a.on === false ? "off" : "on", [["on", "Open"], ["off", "Closed"]], (v) => { now().then[n].on = v === "on"; })), field("Where", select(a.part || "", [...that, ...roomOptions()], set("part")))],
        room: () => [field("Room", select(a.part || "", [...that, ...roomOptions()], set("part")))],
        page: () => [field("Page", select(a.page, Object.entries(lists.pages), set("page")))],
        way: () => [field("To", select(a.part, roomOptions(), set("part")))], walk: () => [field("To", select(a.part, roomOptions(), set("part")))],
        link: () => [field("Address", put("url", a.url, set("url"), { placeholder: "https://" })), field("Words on the button", put("text", a.text, set("text"), { maxLength: 200 })), node("p", { className: "play-small" }, "People see the address and open it themselves, in a new window.")],
      }[a.do];
      return node("fieldset", { className: "edit-action" }, node("legend", {}, `${n + 1}.`), select(a.do, can, (v) => { now().then[n] = fresh(v); }, { ariaLabel: "What happens" }), ...more().filter(Boolean), rule.then.length > 1 ? button("Leave this out", () => change(() => now().then.splice(n, 1)), "edit-small") : null);
    }

    // ---- files ---------------------------------------------------------------------------------------------------------------
    const loadFiles = async () => { files = await hooks.files(); };
    function filesPage() {
      const { then } = page;
      const pick = node("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif,video/mp4,video/quicktime,audio/mpeg,audio/wav,audio/x-wav", data: { "aria-label": "Choose a file" } });
      pick.addEventListener("change", () => work(async () => {
        const file = pick.files[0];
        if (!file) return;
        say(`Sending ${file.name}…`);
        const made = await hooks.upload(file);
        await loadFiles();
        say(`${made.name} is here.`);
        if (then) then(); else page = { is: "files" };
        draw();
      }));
      const size = (b) => (b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1000)} KB`);
      return [backTo(), field("Send a new one", pick, "Pictures, MP4 videos, and MP3 or WAV sounds. Everyone in your institution can see them in 3D. Use only what you may use."),
        files.most ? node("p", { className: "play-small" }, `${size(files.used)} of ${size(files.most)} are used. A video can have ${size(files.video_most || files.most)}. Longer ones can stay at a web address of your institution.`) : null,
        node("ul", { className: "edit-all" }, ...files.files.map((f) => {
          const url = hooks.url(f.file_id);
          const face = f.kind === "picture" ? node("img", { src: url, alt: "", loading: "lazy" }) : node("span", { className: "edit-kind" }, f.kind === "video" ? "▶" : "♪");
          return node("li", {}, face, node("span", {}, f.name, node("small", {}, ` ${f.kind}, ${size(f.bytes)}`)), button("Delete", () => work(async () => { if (page.sure !== f.file_id) { page.sure = f.file_id; say(`Delete ${f.name} for good? Press Delete once more.`); return; } await hooks.remove(f.file_id); await loadFiles(); say(`${f.name} is deleted.`); draw(); }), "edit-small"));
        })), files.files.length ? null : node("p", {}, "Nothing here yet.")];
    }
    function earlierPage() {
      const list = node("div", { className: "play-list" });
      hooks.earlier().then((all) => list.replaceChildren(...(all.length ? all.map((e) => button(`${e.saved_at ? new Date(e.saved_at).toLocaleString() : "Before anything was added"}: ${e.things} things, ${e.rules} rules`, () => work(async () => { const got = await hooks.earlier(e.version); change((d) => Object.assign(d, shortened(got))); say("This is how it was. Save it to have it back for everybody, or press Undo."); }))) : [node("p", {}, "There are none yet.")])), (err) => say(err.message, true));
      return [backTo(), list];
    }

    // ---- pressing in the picture ----------------------------------------------------------------------------------------------
    /** A press while somebody changes things. Always ours. */
    function pressed(ray) {
      const plan = solid.plan();
      const i = solid.here();
      const got = solid.pick(ray);
      if (!i) { // from outside
        if (got) { parts_.choose(got.piece); page = { is: "part" }; draw(); }
        return true;
      }
      const found = solid.live.hitOf(ray);
      const room = partOf(got?.piece.part) || here();
      if (!room) return true;
      if (moving?.what) { // a part of the building itself
        const p = moving;
        const at_ = got && plan.on(i.floor).find((q) => buildingShapes.holds(q, got.x, got.y));
        if (!at_ || at_.id !== p.part) { say(`It stays in ${nameOf(partOf(p.part))}. Press a place there.`, true); return true; }
        const spot = solid.spotOf(p.id);
        moving = null;
        if (spot) change((d) => { const look = buildingLooks.make(d.looks).of(p.what, partOf(p.part), p.id, p.side); for (const [key, by] of [["dx", got.x - spot.x], ["dy", got.y - spot.y]]) d.looks = buildingLooks.plain(d.looks, { what: p.what, where: `one:${p.id}`, key, value: round(Math.max(-30, Math.min(30, (look[key] || 0) + by))) }, plan.parts); });
        say("There it is.");
        return true;
      }
      const at = buildingLive.placeOn(room, plan.walls(i.floor), ray, (i.floor - 1) * plan.storey, plan.storey - buildingShapes.SLAB);
      if (moving) {
        const item = draft.items.find((o) => o.id === moving);
        const hangs = HANGS.includes(item?.kind);
        if (!at || !item) return true;
        if (hangs !== Boolean(at.side)) { say(hangs ? "It hangs on a wall. Press a wall." : "It stands on the floor. Press the floor.", true); return true; }
        moving = null;
        change((d) => Object.assign(d.items.find((o) => o.id === item.id), at));
        say("There it is.");
        return true;
      }
      if (found?.thing.own && (!got || found.at < got.at + 0.3)) { page = { is: "item", id: found.thing.item.id }; draw(); return true; }
      if (got) { parts_.choose(got.piece); page = { is: "part", at: ["wall", "floor"].includes(got.piece.what) ? at : null }; draw(); return true; }
      if (at) { page = { is: "add", at }; draw(); }
      return true;
    }
    /** To see how it is for others: the rules work, and nothing is changed by pressing. */
    function trial(on) {
      trying = on;
      if (on) parts_.drop();
      panel.hidden = on;
      back.hidden = !on;
      play.own(whole());
      play.edits(on ? null : pressed, on ? null : moved);
      if (!on) draw();
    }
    async function save() {
      await work(async () => {
        const next = await hooks.save(draft);
        draft = shortened(next);
        saved = JSON.stringify(draft);
        undo.length = 0;
        hooks.try(whole());
        draw();
        say("Saved. Everyone in your institution sees it now.");
      });
    }
    function leave(sure = false) {
      if (changed() && !sure) {
        say("");
        panel.classList.add("is-asking");
        body.replaceChildren(node("p", {}, "You have changes that nobody else can see yet."), node("div", { className: "play-row" }, button("Save for everybody", async () => { await save(); if (!changed()) leave(true); }, "primary"), button("Throw them away", () => leave(true), "edit-danger"), button("Go on changing", () => draw())));
        return;
      }
      play.edits(null);
      parts_.drop();
      panel.remove();
      back.remove();
      hooks.done?.(changed());
    }
    /** Another room, or outside: the page shows what is there. */
    function moved() { if (["start", "parts"].includes(page.is) && !panel.hidden && !panel.contains(document.activeElement?.closest?.("textarea, input") || null)) draw(); }
    play.edits(pressed, moved);
    draw();
    panel.querySelector("h3").focus({ preventScroll: true });
    loadFiles().then(() => { hooks.try(whole()); if (["start", "files"].includes(page.is)) draw(); }, (err) => say(err.message, true));
    return { leave, pressed, panel, wish, get draft() { return draft; }, get isTrying() { return trying; }, parts: parts_ };
  }

  return { make };
})();
