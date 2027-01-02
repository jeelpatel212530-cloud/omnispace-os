/*
 * Playing in the detailed 3D view: the button for what somebody stands before, the stick for a thumb, the lift, what is here, and the cards with
 * texts, pictures, videos and what OmniSpace itself can do there. It lies over the picture that building_3d.js draws. What this person may do comes
 * from the page (`hooks`), which asks the same functions and rights as everywhere else; here nothing is decided about that.
 */
const buildingPlay = (() => {
  const SOUND = "omnispace_3d_sound"; // "1": this person wants to hear sounds
  const kept = (key) => { try { return localStorage.getItem(key) || ""; } catch { return ""; } };
  const keep = (key, value) => { try { localStorage.setItem(key, value); } catch { /* a private window may refuse it */ } };
  const node = (tag, more = {}, ...inside) => {
    const { act, data, ...rest } = more;
    const e = Object.assign(document.createElement(tag), rest);
    for (const [k, v] of Object.entries(data || {})) e.setAttribute(k, v);
    if (act) e.addEventListener("click", act);
    e.append(...inside.filter((i) => i !== null && i !== undefined && i !== ""));
    return e;
  };
  const button = (text, act, look = "") => node("button", { type: "button", className: `play-button ${look}`, act }, text);
  const hostOf = (address) => { try { return new URL(address).hostname; } catch { return ""; } };
  const floorName = (hooks, f) => hooks.floorName?.(f) || `Floor ${f}`;

  /**
   * `stage`: the element with the picture. `view`: from building3d.solid(). `hooks`, all of them may be missing: {url(file, then), room(part) -> {title, lines, buttons: [{label, run}]},
   * pages: [{id, label, run(part)}], way(part), step(), floorName(f), stepFree(), edit: {label, run}, outside()}.
   */
  function make(stage, view, hooks = {}) {
    const { live } = view;
    let own = null; // what the institution has set: {items, rules, settings, files, name, look}
    let rules = buildingRules.make();
    let aim = null;
    let room = null;
    let card = null; // {of: what it shows, back: where the focus was}
    let sounds = kept(SOUND) === "1";
    let playing = null; // a sound
    let last = 0;
    let timer = 0;
    let wasInside = false;
    let sitting = null;
    let follows = null; // is told when somebody comes into another room or steps outside meanwhile
    let editing = null; // gets every press while somebody changes the building, building_editor.js
    let rode = false; // they have just come with the lift
    const urlOf = (one, then) => (one.file ? hooks.url?.(one.file, then) || "" : one.url || "");

    // ---- what lies over the picture -------------------------------------------------------------
    const where = node("button", { type: "button", className: "play-where", act: () => room && roomCard(room, true) });
    const sound = node("button", { type: "button", className: "play-tool", act: () => { sounds = !sounds; keep(SOUND, sounds ? "1" : "0"); if (!sounds) hush(); show(); } });
    const list = node("button", { type: "button", className: "play-tool", act: () => (card?.of === "list" ? close() : listCard()) }, "What is here");
    const go = node("button", { type: "button", className: "play-tool", act: () => (card?.of === "go" ? close() : goCard()) }, "Go to");
    const change = () => (typeof hooks.edit === "function" ? hooks.edit() : hooks.edit); // for whom may change it
    const edit = node("button", { type: "button", className: "play-tool", act: () => change()?.run() });
    const act = node("button", { type: "button", className: "play-act", hidden: true, act: () => aim && use(aim) });
    const knob = node("span", { className: "play-knob" });
    const stick = node("div", { className: "play-stick", data: { "aria-hidden": "true" } }, knob);
    const box = node("section", { className: "play-card", hidden: true, data: { "aria-label": "In the building" } });
    const says = node("p", { className: "play-says", data: { role: "status", "aria-live": "polite" } });
    const over = node("div", { className: "play" }, node("div", { className: "play-top" }, where, node("div", { className: "play-tools" }, list, go, sound, edit)), box, says, stick, act);
    stage.append(over);

    function show() {
      const inside = view.isInside();
      over.hidden = !inside && !change();
      over.classList.toggle("is-outside", !inside);
      edit.hidden = !change() || Boolean(editing);
      edit.textContent = change()?.label || "";
      if (!inside) { unsay(); return; }
      const here = view.here();
      where.textContent = `${floorName(hooks, here.floor)}${room ? ` · ${room.code && !room.name.includes(room.code) ? `${room.code}, ` : ""}${room.name}` : ""}`;
      where.disabled = !room;
      const now = room && hooks.room?.(room)?.short;
      if (now) where.append(node("span", { className: "play-now" }, now));
      sound.textContent = sounds ? "Sounds on" : "Sounds off";
      sound.setAttribute("aria-pressed", String(sounds));
      sound.hidden = !own?.rules?.some((r) => r.then.some((a) => a.do === "sound"));
      if (card?.of.startsWith("room ") && card.info !== JSON.stringify(hooks.room?.(card.part)?.lines)) roomCard(card.part, false, card.title, card.before); // somebody has just booked or freed it
      const words = aim && wordsFor(aim);
      act.hidden = !words;
      if (words) act.replaceChildren(words, node("kbd", {}, "E"));
    }
    /** For people who cannot see the picture, and as a short word for everybody. */
    let quiet = 0;
    function say(text, long = 3200) {
      says.textContent = text;
      says.classList.add("is-seen");
      clearTimeout(quiet);
      quiet = setTimeout(() => { says.classList.remove("is-seen"); quiet = setTimeout(unsay, 3600); }, long); // what nobody sees any more, nobody should come across with a screen reader either
    }
    function unsay() { clearTimeout(quiet); says.textContent = ""; says.classList.remove("is-seen"); }

    // ---- a card ------------------------------------------------------------------------------------
    /** Shows a card. `asked`: somebody has pressed something for it, so the focus goes there. */
    function open(of, title, parts, asked = true) {
      const back = card?.back || (asked && over.contains(document.activeElement) ? document.activeElement : stage.querySelector("canvas:not(.hidden):not(.names)"));
      hush();
      card = { of, back };
      const shut = node("button", { type: "button", className: "play-close", act: () => close(), data: { "aria-label": "Close" } }, "×");
      const head = node("h3", { tabIndex: -1 }, title);
      box.replaceChildren(node("header", {}, head, shut), ...parts);
      box.hidden = false;
      box.scrollTop = 0;
      if (asked) head.focus({ preventScroll: true }); else say(title, 1);
    }
    function close() {
      if (!card) return false;
      const { back } = card;
      const had = box.contains(document.activeElement);
      box.querySelectorAll("video, audio").forEach((m) => m.pause());
      box.hidden = true;
      box.replaceChildren();
      card = null;
      if (had) back?.focus({ preventScroll: true });
      return true;
    }
    const lines = (all) => (all || []).filter(Boolean).map((l) => node("p", {}, l));
    const row = (...all) => node("div", { className: "play-row" }, ...all);
    /** One picture, video or text as a part of a card. */
    function piece(a, asked) {
      if (a.do === "text") return [a.title ? node("h4", {}, a.title) : null, ...String(a.text || "").split("\n").filter((l) => l.trim()).map((l) => node("p", {}, l))].filter(Boolean);
      if (a.do === "picture") {
        const img = node("img", { alt: a.text || a.name || "Picture from the institution", decoding: "async" });
        const set = () => { const u = urlOf(a, set); if (u) img.src = u; };
        if (a.url) { img.referrerPolicy = "no-referrer"; }
        set();
        img.addEventListener("error", () => img.replaceWith(node("p", { className: "play-small" }, "This picture cannot be shown just now.")));
        return [node("figure", {}, img, a.text ? node("figcaption", {}, a.text) : null)];
      }
      if (a.do === "video") {
        const video = node("video", { controls: true, playsInline: true, preload: a.url ? "none" : "metadata", loop: false });
        video.setAttribute("playsinline", "");
        video.setAttribute("aria-label", a.name || a.text || "Video from the institution");
        const set = () => { const u = urlOf(a, set); if (u && video.src !== u) { video.src = u; if (asked && a.start && !a.url) { video.muted = !sounds; video.play()?.catch(() => {}); } } };
        const first = a.poster && hooks.url?.(a.poster, () => { video.poster = hooks.url(a.poster) || ""; });
        if (first) video.poster = first;
        set();
        video.addEventListener("error", () => video.replaceWith(node("p", { className: "play-small" }, "This video cannot be played on this device just now.")));
        return [video, a.url ? node("p", { className: "play-small" }, `The video comes from ${hostOf(a.url)}. When you press play, your device connects there.`) : null, a.text ? node("p", {}, a.text) : null].filter(Boolean);
      }
      return [];
    }

    // ---- rooms, and what OmniSpace can do there ------------------------------------------------------
    const nameOf = (p) => (p.code && !p.name.includes(p.code) ? `${p.code}, ${p.name}` : p.name);
    function roomParts(p) {
      const info = hooks.room?.(p);
      if (!info) return [];
      return [...lines(info.lines), info.buttons?.length ? row(...info.buttons.map(doer)) : null].filter(Boolean);
    }
    /** A button of the page: one of its own actions (ui.js), or a function. */
    const doer = (b) => (b.act ? node("button", { type: "button", className: `play-button ${b.look || ""}`, act: () => hooks.leaves?.(b.act), data: { "data-act": b.act, "data-id": b.id } }, b.label) : button(b.label, () => b.run(), b.look));
    function roomCard(p, asked, title = "", before = []) {
      const parts = [...before, ...roomParts(p)];
      open(`room ${p.id}`, title || nameOf(p), parts.length ? parts : [node("p", {}, "Nothing more is known about this place.")], asked);
      Object.assign(card, { part: p, title, before, info: JSON.stringify(hooks.room?.(p)?.lines) });
    }
    const partOf = (id) => view.plan().parts.find((p) => p.id === id);
    const stepFree = () => Boolean(hooks.stepFree?.());
    function walk(p) {
      close();
      if (live.goTo(p, { stepFree: stepFree(), done: () => say(`You are at ${nameOf(p)}`) })) { say(`On the way to ${nameOf(p)}. ${typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches ? "Move the round stick" : "Press any key"} to stop.`); return true; }
      say(stepFree() ? "There is no way there without steps." : "There is no way there from here.");
      return false;
    }
    function goCard() {
      const all = view.plan().parts.filter((p) => !["stairs", "corridor"].includes(p.kind));
      const field = node("input", { type: "search", placeholder: "Room or place", autocomplete: "off", data: { "aria-label": "Look for a room" } });
      const found = node("div", { className: "play-list" });
      const draw = () => {
        const text = field.value.trim().toLowerCase();
        const hits = all.filter((p) => !text || `${p.code} ${p.name} ${p.kind.replace(/_/g, " ")}`.toLowerCase().includes(text));
        found.replaceChildren(...[...hits.slice(0, 40).map((p) => button(`${nameOf(p)} · ${floorName(hooks, p.floor)}`, () => walk(p))), hits.length ? null : node("p", {}, "Nothing here has this name."), hits.length > 40 ? node("p", { className: "play-small" }, `And ${hits.length - 40} more. Write part of the name.`) : null].filter(Boolean));
      };
      field.addEventListener("input", draw);
      field.addEventListener("keydown", (e) => { if (e.key === "Enter") found.querySelector("button")?.click(); });
      draw();
      open("go", "Go to", [field, found]);
      field.focus({ preventScroll: true });
    }
    /** The same for everybody who does not aim with a picture: a list of what can be used in this room. */
    function listCard() {
      const all = live.around().map((t) => [t, wordsFor(t)]).filter(([, w]) => w);
      open("list", room ? `In ${nameOf(room)}` : "What is here", [node("div", { className: "play-list" }, ...all.map(([t, w]) => button(`${nameOfThing(t)}: ${w}`, () => { const done = () => use(t); if (t.far > 1.6 && !["panel", "stairs"].includes(t.kind)) { const [x, y] = live.near(t); if (live.walkTo(x, y, () => turnTo(t, done))) { close(); return; } } done(); }))), all.length ? null : node("p", {}, "There is nothing to use here.")].filter(Boolean));
    }
    function turnTo(t, then) { const i = view.here(); i.yaw = Math.atan2(t.x - i.x, t.y - i.y); view.go(); then?.(); }

    // ---- things ---------------------------------------------------------------------------------------
    const nameOfThing = (t) => (t.kind === "own" ? t.item.name || t.label : t.label);
    const itemOf = (id) => own?.items.find((i) => i.id === id);
    /** The words on the button for a thing, or "" if it does nothing. */
    function wordsFor(t) {
      if (sitting) return "Stand up";
      if (live.isRiding()) return "";
      switch (t.kind) {
        case "door": return live.isOpen(t.door) ? "Close the door" : "Open the door";
        case "lift": return "Call the lift";
        case "panel": return "Choose a floor";
        case "stairs": return "Take the stairs";
        case "exit": return "Go outside";
        case "light": return live.isLit(t.part) ? "Switch the lights off" : "Switch the lights on";
        case "seat": return "Sit down";
        case "board": return "What is on here?";
        case "clock": return "What time is it?";
        case "own": {
          if (rules.waits({ item: t.item.id })) return t.item.kind === "screen" || t.item.kind === "stand" || t.item.kind === "thing" ? `Use ${short(t)}` : `Look at ${short(t)}`;
          if (t.item.kind === "screen" && t.item.shows === "video") return view.own.isPlaying(t.item.id) ? "Stop the video" : "Play the video";
          return t.item.kind === "thing" && !t.item.text ? "" : `Look at ${short(t)}`;
        }
        default: return rules.waits({ thing: t.thing || t.kind }) || hooks.room?.(partOf(t.part)) ? `Look at the ${t.label.toLowerCase()}` : "";
      }
    }
    const short = (t) => (t.item.name ? `“${t.item.name}”` : `the ${t.label.toLowerCase()}`);
    function use(t) {
      if (!t) return;
      if (sitting) { live.sit(null); sitting = null; aimed(); return; }
      const p = partOf(t.part);
      const actions = t.kind === "own" ? rules.touch({ item: t.item.id, room: p, floor: p?.floor }) : rules.touch({ thing: t.thing && !["door", "lift", "light"].includes(t.kind) ? t.thing : t.kind, room: p, floor: p?.floor });
      const answered = perform(actions, nameOfThing(t));
      builtIn(t, p, answered);
      aimed();
    }
    function builtIn(t, p, answered) {
      switch (t.kind) {
        case "door": { const to = live.door(t.door); say(to ? "The door opens" : "The door closes"); return; }
        case "lift": { const lift = partOf(t.part); if (live.call(lift)) say("The lift is here. Step in."); else say("The lift is coming"); return; }
        case "panel": return void liftCard();
        case "stairs": return void stairsCard(p);
        case "exit": live.halt(); close(); return void (hooks.outside ? hooks.outside() : view.stand(null));
        case "light": say(live.light(t.part) ? "The lights are on" : "The lights are off"); return;
        case "seat": if (answered) return; live.sit(t); sitting = t; return;
        case "clock": if (!answered) say(`It is ${hooks.time?.() || new Date().toTimeString().slice(0, 5)}`); return;
        case "own": if (!answered) ownThing(t); return;
        default: if (!answered && p) roomCard(p, true, t.kind === "board" ? "" : `${t.label}, ${nameOf(p)}`);
      }
    }
    /** What a thing of the institution does when no rule says anything else. */
    function ownThing(t) {
      const { item } = t;
      if (item.kind === "screen" && item.shows === "video") {
        const on = !view.own.isPlaying(item.id);
        if (item.url && on && item.agreed !== true) { open(`own ${item.id}`, item.name || "Video", piece({ do: "video", url: item.url, text: item.text })); return; }
        if (!view.own.play(item.id, on)) open(`own ${item.id}`, item.name || "Video", piece({ do: "video", ...item, start: true }, true));
        else say(on ? "The video plays" : "The video has stopped");
        return;
      }
      if (item.kind === "screen" && item.shows === "room") return void roomCard(partOf(t.part), true);
      const parts = [];
      const files = item.files?.length ? item.files : item.file ? [item.file] : [];
      for (const file of files) parts.push(...piece({ do: "picture", file, text: files.length === 1 ? item.text : "", name: item.name }));
      if (item.url) parts.push(...piece({ do: "picture", url: item.url, text: item.text, name: item.name }));
      if (!parts.length) {
        if (item.kind === "logo" || item.shows === "logo") { const u = own.look?.logo; if (u) parts.push(node("figure", { className: "play-logo" }, node("img", { src: u, alt: own.name || "Logo" }))); parts.push(node("p", {}, own.settings?.welcome || own.name || "")); }
        else parts.push(...piece({ do: "text", title: item.title && item.title !== item.name ? item.title : "", text: item.text }));
      }
      open(`own ${item.id}`, item.name || item.title || own.name || t.label, parts);
    }
    function liftCard() {
      const lift = live.roomNow();
      if (!lift || lift.kind !== "lift") return;
      const plan = view.plan();
      const here = view.here().floor;
      const what = (f) => { const rooms = plan.on(f).filter((p) => !["corridor", "stairs", "lift", "washroom"].includes(p.kind)); const names = [...new Set(rooms.filter((p) => !["office", "classroom", "hostel_room", "store_room", "storage_room"].includes(p.kind)).map((p) => p.name))]; return (names.length ? names : rooms.map((p) => p.name)).slice(0, 3).join(", "); };
      open("lift", "Which floor?", [node("div", { className: "play-list" }, ...Array.from({ length: plan.floors }, (_, n) => plan.floors - n).map((f) => { const b = button("", () => { close(); if (f === here) say("You are on this floor"); else live.ride(f); }, f === here ? "is-here" : ""); b.append(node("strong", {}, floorName(hooks, f)), node("span", {}, f === here ? "You are here" : what(f))); return b; }))]);
    }
    function stairsCard(p) {
      const plan = view.plan();
      const here = view.here().floor;
      const same = (f) => plan.on(f).find((q) => q.kind === "stairs" && (p.shaft ? q.shaft === p.shaft : Math.abs(q.x - p.x) + Math.abs(q.y - p.y) < 0.6));
      const ways = [[here + 1, "Up"], [here - 1, "Down"]].filter(([f]) => f >= 1 && f <= plan.floors && same(f));
      const take = ([f]) => { close(); live.goTo(same(f), { keep: true, done: () => { say(`You are on ${floorName(hooks, f)}`); } }); };
      if (ways.length === 1) return void take(ways[0]);
      open("stairs", "Stairs", [row(...ways.map((w) => button(`${w[1]} to ${floorName(hooks, w[0])}`, () => take(w), "primary")))]);
    }

    // ---- what the institution's rules want -----------------------------------------------------------------
    /** Does the actions, all that is to be read or seen on one card. Says whether there was anything. */
    function perform(actions, title = "") {
      if (!actions.length) return false;
      const parts = [];
      let head = "";
      let asked = false;
      for (const a of actions) {
        const here = a.about?.room;
        const p = a.part ? partOf(a.part) : here;
        asked ||= a.pressed;
        if (["text", "picture", "video"].includes(a.do)) { if (a.do === "text" && a.title && !head) { head = a.title; parts.push(...piece({ ...a, title: "" })); } else parts.push(...piece({ ...a, start: true }, a.pressed)); }
        else if (a.do === "play" || a.do === "stop") { if (!view.own.play(a.item, a.do === "play") && a.do === "play" && itemOf(a.item)) parts.push(...piece({ do: "video", ...itemOf(a.item), do_: 0 })); }
        else if (a.do === "sound") { if (sounds) hear(a); else parts.push(row(button("Play the sound", () => hear(a)))); }
        else if (a.do === "light" && p) live.light(p.id, a.on !== false);
        else if (a.do === "door" && p) { for (const d of live.usable().filter((t) => t.kind === "door" && t.part === p.id)) live.door(d.door, a.on !== false); }
        else if (a.do === "room" && p) { if (!head) head = nameOf(p); else parts.push(node("h4", {}, nameOf(p))); parts.push(...roomParts(p)); }
        else if (a.do === "page") { const page = hooks.pages?.().find((q) => q.id === a.page); if (page) { if (a.pressed && actions.length === 1) { page.run(p); return true; } parts.push(row(button(page.label, () => page.run(p), "primary"))); } }
        else if ((a.do === "way" || a.do === "walk") && p) {
          const doIt = () => { if (a.do === "way" && hooks.way?.(p)) { close(); say(`The yellow line shows the way to ${nameOf(p)}`); } else walk(p); };
          if (a.pressed && actions.length === 1) { doIt(); return true; }
          parts.push(row(button(a.do === "way" ? `Show the way to ${nameOf(p)}` : `Walk to ${nameOf(p)}`, doIt)));
        } else if (a.do === "link" && /^https:\/\//.test(a.url || "")) parts.push(node("p", {}, node("a", { href: a.url, target: "_blank", rel: "noopener noreferrer", className: "play-button" }, a.text || "Open the page"), node("span", { className: "play-small" }, ` ${hostOf(a.url)}, in a new window`)));
      }
      if (parts.length) open("rule", head || title || own?.name || "In this building", parts, asked);
      return true;
    }
    function hear(a) {
      hush();
      const start = () => { const u = urlOf(a, start); if (!u) return; playing = new Audio(u); playing.play().catch(() => {}); };
      start();
    }
    function hush() { playing?.pause(); playing = null; }

    // ---- the stick ------------------------------------------------------------------------------------------
    let thumb = null;
    const lead = (e) => {
      const r = stick.getBoundingClientRect();
      const far = r.width / 2;
      let [x, y] = [(e.clientX - r.left - far) / far, (e.clientY - r.top - far) / far];
      const long = Math.hypot(x, y);
      if (long > 1) { x /= long; y /= long; }
      knob.style.transform = `translate(${x * far * 0.55}px, ${y * far * 0.55}px)`;
      const soft = (v) => (Math.abs(v) < 0.14 ? 0 : v);
      live.drive({ ahead: -soft(y), side: soft(x) * 0.8, turn: Math.abs(x) > 0.75 && Math.abs(y) < 0.45 ? -x * 0.35 : 0, fast: long > 0.97 && y < -0.7 });
    };
    stick.addEventListener("pointerdown", (e) => { e.preventDefault(); thumb = e.pointerId; stick.setPointerCapture(thumb); stick.classList.add("is-held"); if (sitting) { live.sit(null); sitting = null; } lead(e); });
    stick.addEventListener("pointermove", (e) => { if (e.pointerId === thumb) lead(e); });
    const let_go = (e) => { if (e.pointerId !== thumb) return; thumb = null; stick.classList.remove("is-held"); knob.style.transform = ""; live.drive({}); };
    stick.addEventListener("pointerup", let_go);
    stick.addEventListener("pointercancel", let_go);
    over.addEventListener("keydown", (e) => { if (e.key === "Escape" && close()) e.stopPropagation(); });

    // ---- what the view tells --------------------------------------------------------------------------------
    function aimed() { aim = live.aimed(); show(); }
    /** From building_3d.js. Says whether it was for us. */
    function tell(m) {
      if (m.press) return editing ? editing(m.press) : undefined;
      if (editing && (m.use || m.pick)) { if (m.use?.kind === "own" || !m.use) return undefined; }
      if (m.aim !== undefined) { aim = m.aim; show(); }
      if (m.room !== undefined) { room = m.room ? partOf(m.room.id) || m.room : null; if ((card?.of === "lift" && room?.kind !== "lift") || card?.of === "list") close(); if (room?.kind === "lift" && !rode && !live.isRiding() && !live.isFollowing()) liftCard(); if (room?.kind !== "lift") rode = false; show(); follows?.(); }
      if (m.use) use(m.use);
      if (m.lift) { rode = true; close(); say(m.lift.now === m.lift.to ? `${floorName(hooks, m.lift.to)}` : `The lift goes to ${floorName(hooks, m.lift.to)}: ${floorName(hooks, m.lift.now)}`, 6000); }
      if (m.lift === null && view.isInside()) say(`${floorName(hooks, view.here().floor)}. The doors open.`);
      if (sitting && !live.isSitting()) { sitting = null; aimed(); }
      return undefined;
    }
    function tick() {
      const now = performance.now();
      const dt = Math.min(1, (now - last) / 1000);
      last = now;
      const i = view.here();
      if (Boolean(i) !== wasInside) { setTimeout(() => follows?.()); wasInside = Boolean(i); if (!i) { close(); hush(); room = null; sitting = null; } show(); if (i && own?.settings?.welcome && !tick.met) { tick.met = true; open("welcome", own.name || "Welcome", [own.look?.logo ? node("figure", { className: "play-logo" }, node("img", { src: own.look.logo, alt: "" })) : null, ...lines(own.settings.welcome.split("\n"))].filter(Boolean), false); } }
      if (document.hidden) return;
      if (editing) return;
      const actions = rules.tick(i && { floor: i.floor, x: i.x, y: i.y, room: live.roomNow() || null }, dt);
      if (actions.length) perform(actions);
      if (i && now - (tick.shown || 0) > 5000) { tick.shown = now; show(); }
    }
    timer = setInterval(tick, 200);

    return { tell, close, show, say, open, use, node, button, row, box,
      /** While somebody changes the building, presses go to `does` and the rules rest. */
      edits(does, moved = null) { editing = does; follows = moved; over.classList.toggle("is-editing", Boolean(does)); if (does) close(); else rules.forget(); show(); },
      isOpen: () => Boolean(card),
      /** What the institution has set, after it was loaded or changed. */
      own(next) {
        own = next;
        live.set({ doors: next?.settings?.doors || "near", speed: next?.settings?.speed || "normal" });
        const spots = () => view.own.places();
        rules = buildingRules.make({ rules: next?.rules || [], spots });
        show();
      },
      dispose() { clearInterval(timer); clearTimeout(quiet); hush(); over.remove(); } };
  }

  return { make };
})();
