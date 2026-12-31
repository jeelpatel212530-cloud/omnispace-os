/*
 * Shows what is on today: a strip above the page with a drawing and words, and, if the admin wants it, dim drawings behind the page.
 * It takes a place of its own, so it never covers a button, a warning or a text. It is not there in exams and attendance, and while an emergency
 * notice is on the screen. Everybody can let it stand still, hide it for the day or switch it off; whoever has asked their device for
 * less motion sees a still picture. The drawings (festive_draw.js and festive/) are loaded only on a day when there is something to draw.
 *
 * Once a day, when somebody opens OmniSpace, the drawing covers the whole page for a few seconds (see surprise). It comes only if it is there at once and
 * nobody has begun to do something, and a touch, a key or Skip ends it. On the sign-in page the drawing also fills the space behind the form.
 * The page and the tablet at a door both use this file, so it needs nothing from the others.
 */
"use strict";

window.festive = (() => {
  const el = (id) => document.getElementById(id);
  const QUIET = ["tab-exams", "tab-attendance"];
  const less = window.matchMedia("(prefers-reduced-motion: reduce)");
  const keep = { get(key) { try { return localStorage.getItem(`omnispace_animations${key}`) || ""; } catch { return ""; } }, set(key, value) { try { localStorage.setItem(`omnispace_animations${key}`, value); } catch { /* then it holds until the page is closed */ } } };
  let [answer, asked, from, section, address, atDoor] = [null, "", null, "", "", false];
  let [strip, behind, shown, drawing] = [null, null, "", null];
  let [mode, paused, hidden] = [keep.get(""), false, keep.get("_hidden")];
  let [opening, latest, begun] = [null, null, false]; // the drawing over the whole page; what it can be shown for again; somebody has begun to do something
  const own = new Map();
  const touched = new Set(); // runs whose surprise somebody has seen since the page was opened
  const SOON = 12000; // milliseconds after the page began to load. Later nobody expects it any more
  for (const kind of ["pointerdown", "keydown", "wheel", "touchstart"]) window.addEventListener(kind, () => { begun = true; }, { capture: true, passive: true, once: true });

  const today = () => new Intl.DateTimeFormat("sv-SE", { timeZone: answer?.zone, dateStyle: "short" }).format(new Date());
  const long = (day) => new Date(`${day}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

  /** The drawings, loaded once. */
  function drawings() {
    drawing ||= new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = el("festiveScript").dataset.src;
      script.onload = () => resolve(window.festiveDraw);
      script.onerror = () => { drawing = null; reject(new Error("The drawings could not be loaded. Check your connection.")); };
      document.body.append(script);
    });
    return drawing;
  }

  /** "Fri 12 Feb, 17:30, Main auditorium. In 3 days." */
  function about(event, now) {
    const { first_day: first, last_day: last, start, end, place } = event;
    const days = Math.round((new Date(first) - new Date(now)) / 864e5);
    const when = `${long(first)}${last !== first ? ` to ${long(last)}` : ""}${start ? `, ${start}${end ? ` to ${end}` : ""}` : ""}`;
    return `${when}${place ? `, ${place}` : ""}.${days > 1 ? ` In ${days} days.` : days === 1 ? " Tomorrow." : now <= last ? " Today." : ""}`;
  }

  /** What an own animation is made of. It comes once and stays in the memory of the browser. */
  async function made(run) {
    const key = `${run.own} ${run.own_version || ""}`;
    if (!own.has(key)) own.set(key, answer.own?.[run.own] || await fetch(`${address}/own/${encodeURIComponent(run.own)}?v=${encodeURIComponent(run.own_version)}`, { credentials: "same-origin" }).then((r) => (r.ok ? r.json() : Promise.reject(new Error("gone")))));
    return own.get(key);
  }

  const stop = () => { strip?.stop(); behind?.stop(); strip = behind = null; };
  const still = () => mode === "still" || less.matches;
  /** What a run looks like today, for festive_draw.js: also the goddess of the norta, or the lights of the evening. `more` is what an opening says under the words. */
  function look(draws, run, made_, now) {
    const { night, line = "", more } = draws.evening(run, now);
    const what = { scene: run.scene, own: made_, colours: run.colours, words: run.words || made_?.name || "", night, line, after: touched.has(run.run_id), touched: () => { if (run.run_id) touched.add(run.run_id); } };
    return { ...what, more: more ?? (run.event && (run.event.start || run.event.place || run.event.first_day > now) ? about(run.event, now) : "") };
  }

  async function draw() {
    const box = el("festive");
    const signedOut = document.body.classList.contains("signed-out");
    const now = answer ? today() : "";
    const on = (answer?.runs || []).filter((r) => r.first_day <= now && now <= r.last_day);
    const quiet = mode === "off" || QUIET.includes(section) || document.body.classList.contains("not-set-up") || document.querySelector(".law-notice:not(.hidden), #institutionClosed:not(.hidden)");
    const top = quiet ? null : hidden === now ? null : on.find((r) => atDoor || r.strip);
    const back = quiet || still() ? null : on.find((r) => r.behind);
    const key = JSON.stringify([top?.run_id, back?.run_id, still(), signedOut, now, answer?.stamp]);
    if (key === shown) return;
    shown = key;
    stop();
    latest = null;
    again();
    const whole = Boolean(top && signedOut && !atDoor); // the sign-in page has room for the whole drawing
    box.classList.toggle("hidden", !top);
    box.classList.toggle("is-whole", whole);
    el("festiveBehind")?.classList.toggle("hidden", !back && !whole);
    keep.set("_seen", top && !signedOut ? now : "");
    if (!top) opening?.close(); // for example an emergency notice
    if (!top && !back) return;
    try {
      const [draws, a, b] = await Promise.all([drawings(), top?.own ? made(top) : null, back?.own ? made(back) : null]);
      await Promise.all([draws.loadPictures(a), draws.loadPictures(b)]);
      if (key !== shown) return; // something else is to be seen by now
      if (top) {
        const what = look(draws, top, a, now);
        el("festiveWords").textContent = top.words;
        const events = on.filter((r) => r.event && (r === top || r.event.start || r.event.place)).slice(0, 3);
        el("festiveMore").replaceChildren(...[what.line, ...events.map((r) => `${r === top ? "" : `${r.words}: `}${r === top && !r.event.start && !r.event.place ? "" : about(r.event, now)}`)].filter(Boolean).map((text) => Object.assign(document.createElement("span"), { textContent: text })));
        paused = false;
        const over = atDoor || top.opening === false ? false : surprise(draws, what, `${now} ${top.scene || top.own}`);
        strip = draws.run(el(whole ? "festiveBehind" : "festiveCanvas"), { ...what, page: whole, still: still() }, { rest: button, slow: button, lost: () => box.classList.add("hidden") });
        button();
        if (!still() && !atDoor && top.opening !== false) { latest = what; again(); }
        await over;
        if (key !== shown) return;
      }
      if (back && !whole) behind = draws.run(el("festiveBehind"), { scene: back.scene, own: b, colours: back.colours, behind: true, quiet: !signedOut }, { slow: () => el("festiveBehind").classList.add("hidden") });
    } catch {
      box.classList.add("hidden"); // a decoration is never worth an error message
    }
  }

  /** A window that lies over the page. The panel of a room beside the map is a dialog too, but lies over nothing. */
  const openWindow = () => [...document.querySelectorAll("dialog[open]")].find((d) => { try { return d.matches(":modal"); } catch { return true; } });
  /**
   * The drawing over the whole page. `day`: once for each of these on this device, and only while the page is just being opened; without it somebody has
   * asked for it. Somebody who has begun to work, has a window open or asked for less motion is never held up by it.
   */
  async function surprise(draws, what, day = "") {
    const free = () => !opening && !still() && !document.hidden && (!day || (!openWindow() && !document.querySelector(".is-large") && !begun && performance.now() < SOON));
    if (!free() || (day && keep.get("_opened") === day)) return;
    const layer = Object.assign(document.createElement("div"), { id: "festiveOpening", className: "festive-opening" });
    const canvas = document.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    const skip = Object.assign(document.createElement("button"), { type: "button", className: "btn", textContent: "Skip" });
    layer.append(canvas, skip);
    const mine = opening = { layer };
    const over = () => {
      if (opening !== mine) return;
      opening = null;
      layer.remove();
      window.removeEventListener("keydown", key, true);
      if (mine.touched) { shown = ""; draw(); } // the strip shows what the touch has brought
    };
    // The layer is there a moment before its drawing can move, on a slow device up to a second: whoever wants it away then is not made to ask twice
    const go = () => { if (mine.run) mine.run.away(0, 0, true); else over(); };
    const key = (e) => { if (["Shift", "Control", "Alt", "Meta"].includes(e.key)) return; e.preventDefault(); e.stopPropagation(); go(); };
    mine.close = () => { if (mine.run) mine.run.stop(); else over(); };
    try {
      await draws.ready(what.own ? "" : what.scene);
      if (opening !== mine || (day && (begun || performance.now() > SOON || openWindow()))) { opening = opening === mine ? null : opening; return; }
      layer.addEventListener("pointerdown", (e) => { if (e.target === skip) return; if (mine.run) mine.run.away(e.clientX, e.clientY); else over(); });
      layer.addEventListener("wheel", go, { passive: true });
      skip.addEventListener("click", go);
      window.addEventListener("keydown", key, true);
      (openWindow() || document.body).append(layer); // a window lies over everything else, so it goes into the window
      if (day) keep.set("_opened", day);
      const run = await draws.open(canvas, { ...what, after: false, touched: () => { mine.touched = true; what.touched(); } }, over);
      if (opening === mine) mine.run = run; else run.stop(); // it was sent away before it was ready
    } catch { over(); }
  }
  /** "See today's opening again", in the menu under Animations. */
  function again() { el("festiveAgain")?.classList.toggle("hidden", !latest); }
  el("festiveAgain")?.addEventListener("click", async () => { if (latest) surprise(await drawings(), latest); });
  // A touch belongs to the drawing where it is: in the strip, or behind the form on the sign-in page
  el("festive")?.addEventListener("pointerdown", (e) => { if (e.target.closest("button")) return; const box = el("festive"); const r = box.getBoundingClientRect(); if (box.classList.contains("is-whole")) strip?.poke(e.clientX, e.clientY); else strip?.poke(e.clientX - r.left, e.clientY - r.top); button(); });
  document.addEventListener("pointerdown", (e) => { if ((e.target === document.body || e.target === document.documentElement) && el("festive")?.classList.contains("is-whole")) strip?.poke(e.clientX, e.clientY); });

  /** The button says what it will do, and is not there where nothing moves. */
  function button() {
    const b = el("festiveMove");
    const moving = Boolean(strip?.isMoving());
    b.classList.toggle("hidden", still());
    b.setAttribute("aria-label", moving ? "Let the drawing stand still" : "Let the drawing move");
    b.title = b.getAttribute("aria-label");
    b.classList.toggle("is-still", !moving);
  }

  el("festiveMove")?.addEventListener("click", () => {
    paused = Boolean(strip?.isMoving());
    for (const part of [strip, behind]) { if (paused) part?.halt(); else part?.go(); }
    button();
  });
  el("festiveHide")?.addEventListener("click", () => {
    hidden = today();
    keep.set("_hidden", hidden);
    draw();
    window.toast?.(document.body.classList.contains("signed-out") ? "Hidden for today." : "Hidden for today. To switch animations off for good, use “Animations” in the menu.");
  });
  less.addEventListener?.("change", draw);

  function show(found) {
    answer = found ? { ...found, stamp: JSON.stringify(found.runs) } : null;
    from = Date.now();
    draw();
  }
  async function ask() {
    const mine = address;
    try {
      const res = await fetch(mine, { credentials: "same-origin", cache: "no-store" });
      if (mine === address && res.ok) show(await res.json());
    } catch { /* later again */ }
  }
  // Days change while a page stays open, on a tablet at a door for weeks
  setInterval(() => { if (document.hidden) return; if (address && Date.now() - from > 6 * 36e5) ask(); else if (answer) draw(); }, 60000);

  // Its place is kept free from the start on a day when it was there before, so that nothing jumps while somebody is about to press something
  if (mode !== "off" && keep.get("_seen") === new Date().toLocaleDateString("sv-SE")) el("festive")?.classList.remove("hidden");

  return {
    drawings, show, about, look,
    /** The opening as it would be with these choices, for whoever decides. */
    preview: async (run, made_) => surprise(await drawings(), look(await drawings(), run, made_, today())),
    /** The animations of an institution. `again`: also if they are there already. */
    load(tenant, again = false) {
      if (!again && asked === tenant) return;
      asked = tenant;
      address = tenant ? `/api/v1/animations/${encodeURIComponent(tenant)}` : "";
      if (address) ask(); else show(null);
    },
    door(tenant, space) { if (address) return; atDoor = true; address = `/api/v1/kiosk/${encodeURIComponent(tenant)}/${encodeURIComponent(space)}/animations`; ask(); },
    /** Another section is on the screen: it moves again for a while, or is not there. */
    place(id) { const other = id !== section; section = id; draw(); if (other && !paused) { strip?.go(); behind?.go(); button(); } },
    mode: () => mode,
    choose(how) { mode = how; keep.set("", how); hidden = ""; keep.set("_hidden", ""); draw(); },
    state: () => ({ shown, opening: Boolean(opening?.run), strip: strip?.stats, behind: behind?.stats, moving: Boolean(strip?.isMoving()) }),
  };
})();
