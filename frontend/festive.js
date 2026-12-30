/*
 * Shows what is on today: a strip above the page with a drawing and words, and, if the admin wants it, dim drawings behind the page.
 * It takes a place of its own, so it never covers a button, a warning or a text. It is not there in exams and attendance, and while an emergency
 * notice is on the screen. Everybody can let it stand still, hide it for the day or switch it off; whoever has asked their device for
 * less motion sees a still picture. The drawings (festive_draw.js) are loaded only on a day when there is something to draw.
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
  const own = new Map();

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
    box.classList.toggle("hidden", !top);
    el("festiveBehind")?.classList.toggle("hidden", !back);
    keep.set("_seen", top && !signedOut ? now : "");
    if (!top && !back) return;
    try {
      const [draws, a, b] = await Promise.all([drawings(), top?.own ? made(top) : null, back?.own ? made(back) : null]);
      await Promise.all([draws.loadPictures(a), draws.loadPictures(b)]);
      if (key !== shown) return; // something else is to be seen by now
      if (top) {
        el("festiveWords").textContent = top.words;
        const events = on.filter((r) => r.event && (r === top || r.event.start || r.event.place)).slice(0, 3);
        el("festiveMore").replaceChildren(...events.map((r) => Object.assign(document.createElement("span"), { textContent: `${r === top ? "" : `${r.words}: `}${r === top && !r.event.start && !r.event.place ? "" : about(r.event, now)}` })).filter((s) => s.textContent));
        paused = false;
        strip = draws.run(el("festiveCanvas"), { scene: top.scene, own: a, colours: top.colours, still: still() }, { rest: button, slow: button });
        button();
      }
      if (back) behind = draws.run(el("festiveBehind"), { scene: back.scene, own: b, colours: back.colours, behind: true, quiet: !signedOut }, { slow: () => el("festiveBehind").classList.add("hidden") });
    } catch {
      box.classList.add("hidden"); // a decoration is never worth an error message
    }
  }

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
    drawings, show, about,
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
    state: () => ({ shown, strip: strip?.stats, behind: behind?.stats, moving: Boolean(strip?.isMoving()) }),
  };
})();
