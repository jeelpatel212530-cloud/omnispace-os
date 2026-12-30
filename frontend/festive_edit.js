/*
 * Choosing animations: the admin for the institution, the platform owner for the sign-in page. A ready drawing or one put together here from
 * drawings, colours, pictures and words. Everything here is a choice from a list; backend/festive.py checks each of them again.
 */
"use strict";

window.festiveEdit = (() => {
  const OURS = () => `/api/v1/animations/${here()}`;
  const SITE = "/api/v1/site-animations";
  const KINDS = { festival: "Festivals", season: "Seasons", event: "Your own events" };
  /** Navratri follows the moon: in some years a norta lasts two days, or two fall on one day. */
  const NORTAS = { "": "One for each day", ...Object.fromEntries([1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => [`long-${n}`, `Norta ${n} lasts two days`])), ...Object.fromEntries([1, 2, 3, 4, 5, 6, 7, 8].map((n) => [`short-${n}`, `Nortas ${n} and ${n + 1} are on one day`])) };
  const known = {}; // base address -> the last answer
  const days = (r) => `${dayName(r.first_day, true)}${r.last_day === r.first_day ? "" : ` to ${dayName(r.last_day, true)}`}`;
  const put = (method, url, body) => api(url, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
  const options = (list, chosen) => Object.entries(list).map(([key, label]) => `<option value="${esc(key)}" ${key === chosen ? "selected" : ""}>${esc(label)}</option>`).join("");
  const baseOf = (which) => (which === "site" ? SITE : OURS());

  /** What it is called: the name of the drawing, or of the own one. */
  const nameOf = (run, draws, own) => (run.own ? own.find((o) => o.own_id === run.own)?.name || "Your own" : draws.scenes[run.scene]?.label || run.scene);
  /** The thing that festive_draw.js draws for a run. */
  const looks = (run, own, colours = run.colours) => (run.own ? { own: own.find((o) => o.own_id === run.own), colours } : { scene: run.scene, colours });

  /** Still pictures in all canvases with data-look, one after the other so that a slow phone stays quick. The one under the pointer moves. */
  function paint(root, draws, lookOf) {
    const all = [...root.querySelectorAll("canvas[data-look]")];
    const next = () => {
      const canvas = all.shift();
      if (!canvas?.isConnected) return;
      const what = lookOf(canvas.dataset.look);
      if (what && canvas.clientWidth) draws.still(canvas, what, canvas.clientWidth, canvas.clientHeight);
      setTimeout(next, 0);
    };
    next();
    let moving = null;
    const stop = () => { if (!moving) return; const { run, canvas } = moving; moving = null; run.stop(); const what = lookOf(canvas.dataset.look); if (what) draws.still(canvas, what, canvas.clientWidth, canvas.clientHeight); };
    const begin = (e) => {
      const canvas = e.target.closest("button")?.querySelector("canvas[data-look]");
      if (!canvas || moving?.canvas === canvas || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      stop();
      moving = { canvas, run: draws.run(canvas, lookOf(canvas.dataset.look)) };
    };
    for (const kind of ["pointerover", "focusin"]) root.addEventListener(kind, begin);
    root.addEventListener("pointerleave", stop);
    return stop;
  }

  /** All drawings to choose from. Resolves to { scene } or { own }, { scene: "" } for none, or undefined if somebody closes the window. */
  async function choose({ own = [], chosen = {}, none = false, first = "" } = {}) {
    const draws = await window.festive.drawings();
    await Promise.all(own.map(draws.loadPictures));
    const card = (key, label, on) => `<button type="button" data-pick="${esc(key)}" aria-pressed="${on}"><canvas data-look="${esc(key)}" aria-hidden="true"></canvas><span>${esc(label)}</span></button>`;
    const scenes = Object.entries(draws.scenes);
    const groups = Object.entries(KINDS).map(([kind, title]) => `<h3>${title}</h3><div class="scene-choice">${scenes.filter(([, s]) => s.kind === kind).map(([key, s]) => card(key, s.label, chosen.scene === key)).join("")}</div>`);
    if (first === "event") groups.unshift(groups.pop());
    return new Promise((resolve) => {
      const dialog = openDialog(`<h2>Choose an animation</h2>${none ? '<p><button type="button" class="btn" data-pick="">No animation</button></p>' : ""}
        ${own.length ? `<h3>Made by you</h3><div class="scene-choice">${own.map((o) => card(o.own_id, o.name, chosen.own === o.own_id)).join("")}</div>` : ""}${groups.join("")}
        <div class="inline-actions"><button type="button" class="btn" data-close>Close</button></div>`, "Choose an animation");
      dialog.classList.add("is-wide");
      let picked;
      const stop = paint(dialog, draws, (key) => (draws.scenes[key] ? { scene: key } : { own: own.find((o) => o.own_id === key) }));
      dialog.addEventListener("click", (e) => {
        const b = e.target.closest("[data-pick]");
        if (!b) return;
        picked = draws.scenes[b.dataset.pick] || !b.dataset.pick ? { scene: b.dataset.pick, own: "" } : { scene: "", own: b.dataset.pick };
        dialog.close();
      });
      dialog.addEventListener("close", () => { stop(); resolve(picked); });
    });
  }

  /** A moving picture of what is being chosen, in a form. Returns what draws it anew. */
  function preview(canvas, draws) {
    let run = null;
    const observer = new MutationObserver(() => { if (!canvas.isConnected) { run?.stop(); observer.disconnect(); } });
    observer.observe(document.body, { childList: true });
    return async (what) => { await draws.loadPictures(what.own); run?.stop(); run = canvas.isConnected ? draws.run(canvas, { ...what, still: window.matchMedia("(prefers-reduced-motion: reduce)").matches }) : null; };
  }
  const colourInputs = (name, colours) => `<span class="colour-row">${colours.map((k, n) => `<input type="color" name="${name}${n}" value="${esc(k)}" aria-label="Colour ${n + 1}" />`).join("")}</span>`;
  const colourValues = (form, name) => [...form.querySelectorAll(`input[type=color][name^="${name}"]`)].map((i) => i.value);

  // ---- one animation on the list ------------------------------------------------------------------------------------------------------
  async function edit(which, run) {
    const base = baseOf(which);
    const [draws, all] = [await window.festive.drawings(), known[which] || await load(which)];
    const change = Boolean(run.run_id);
    const defaults = run.own ? all.own.find((o) => o.own_id === run.own)?.colours || [] : draws.scenes[run.scene].colours;
    const entry = all.entries.find((e) => e.day_id === run.entry);
    const title = nameOf(run, draws, all.own);
    const today = all.today;
    const dialog = askForm(change ? "Change this animation" : "Show this animation", `<div class="full"><canvas class="scene-look" aria-hidden="true"></canvas><p class="muted">${esc(title)}</p></div>
      <label class="full">Words on it <input name="words" maxlength="80" value="${esc(run.words || "")}" placeholder="${esc(entry ? `${entry.name}, if you leave it empty` : "For example: Happy Diwali. It can stay empty")}" /></label>
      ${all.entries.length ? `<label class="full">When <select name="entry"><option value="">On days that I choose here</option>${all.entries.map((e) => `<option value="${esc(e.day_id)}" ${e.day_id === run.entry ? "selected" : ""}>It follows the calendar: ${esc(e.name)}, ${esc(days(e))}</option>`).join("")}</select></label>` : ""}
      <label data-free>First day <input name="first_day" type="date" value="${esc(run.first_day || today)}" /></label><label data-free>Last day <input name="last_day" type="date" value="${esc(run.last_day || run.first_day || today)}" /></label>
      <label class="check full" data-free><input type="checkbox" name="yearly" ${run.yearly ? "checked" : ""} /> Every year on the same days. Not for festivals that follow the moon</label>
      <label data-follows>Begin so many days earlier <input name="before" type="number" min="0" max="30" value="${Number(run.before ?? 3)}" /></label><label data-follows>End so many days later <input name="after" type="number" min="0" max="30" value="${Number(run.after ?? 0)}" /></label>
      <fieldset class="full"><legend>Where</legend><label class="check"><input type="checkbox" name="strip" ${run.strip ?? true ? "checked" : ""} /> A strip above the page</label>
        <label class="check"><input type="checkbox" name="behind" ${run.behind ? "checked" : ""} /> Also dim, behind the page</label>${which === "site" ? "" : `<label class="check"><input type="checkbox" name="doors" ${run.doors ? "checked" : ""} /> On the tablets at the doors</label>`}</fieldset>
      <div class="full inline-actions" data-over><label class="check"><input type="checkbox" name="opening" ${run.opening ?? true ? "checked" : ""} /> Also over the whole page for a few seconds, once a day on each device, when somebody opens OmniSpace</label><button type="button" class="btn small" data-see>See it</button></div>
      ${run.scene === "dance" ? `<label class="full">The nine nortas <select name="nights">${options(NORTAS, run.nights || "")}</select></label>` : ""}
      <label class="check full"><input type="checkbox" name="other" ${run.colours?.length ? "checked" : ""} /> Other colours</label><div class="full" data-colours>${colourInputs("colour", run.colours?.length ? run.colours : defaults.length ? defaults : ["#ff9f1c", "#ffd23f", "#ee4266"])}</div>
      <p class="muted full">It is never there in exams and attendance. Everybody can hide it, let it stand still or switch it off for themselves.</p>`, change ? "Save" : "Show it", async (f, form) => {
      const body = { scene: run.scene || "", own: run.own || "", entry: f.entry || "", before: Number(f.before || 0), after: Number(f.after || 0), first_day: f.first_day, last_day: f.last_day || f.first_day, yearly: Boolean(f.yearly), words: f.words,
        colours: f.other ? colourValues(form, "colour") : [], strip: Boolean(f.strip), behind: Boolean(f.behind), doors: Boolean(f.doors), opening: Boolean(f.opening), nights: f.nights || "", on: run.on ?? true };
      await put(change ? "PUT" : "POST", `${base}/runs${change ? `/${encodeURIComponent(run.run_id)}` : ""}`, body);
      await again(which);
      return "Saved.";
    });
    dialog.classList.add("is-wide");
    const form = dialog.querySelector("form");
    const show = preview(form.querySelector("canvas"), draws);
    const arrange = () => {
      const follows = Boolean(form.elements.entry?.value);
      form.querySelectorAll("[data-free]").forEach((x) => x.classList.toggle("hidden", follows));
      form.querySelectorAll("[data-follows]").forEach((x) => x.classList.toggle("hidden", !follows));
      form.querySelector("[data-colours]").classList.toggle("hidden", !form.elements.other.checked);
      form.querySelector("[data-over]").classList.toggle("hidden", !form.elements.strip.checked); // it goes with the strip
    };
    const colour = () => show(looks(run, all.own, form.elements.other.checked ? colourValues(form, "colour") : []));
    form.querySelector("[data-see]").addEventListener("click", async () => {
      const mine = run.own && all.own.find((o) => o.own_id === run.own);
      await draws.loadPictures(mine);
      await window.festive.preview({ scene: run.scene, own: run.own, words: form.elements.words.value || entry?.name || "", colours: form.elements.other.checked ? colourValues(form, "colour") : [], nights: form.elements.nights?.value || "", nights_from: today }, mine);
    });
    form.addEventListener("change", (e) => { arrange(); if (e.target.type === "color" || e.target.name === "other") colour(); });
    arrange();
    colour();
  }

  // ---- one put together here --------------------------------------------------------------------------------------------------------------
  /** A picture made small enough here, so that only a small one is ever sent. */
  async function small(file) {
    const image = await createImageBitmap(file).catch(() => { throw new Error(`${file.name} is not a picture that this browser can read. Use PNG, JPEG or WebP.`); });
    for (let side = 256; side >= 64; side = Math.round(side * 0.75)) {
      const q = Math.min(1, side / Math.max(image.width, image.height));
      const canvas = Object.assign(document.createElement("canvas"), { width: Math.max(1, Math.round(image.width * q)), height: Math.max(1, Math.round(image.height * q)) });
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      const data = canvas.toDataURL("image/webp", 0.86); // a browser that cannot do this gives a PNG
      if (data.length < 52000) return data;
    }
    throw new Error(`${file.name} is too large.`);
  }

  async function editOwn(which, old) {
    const base = baseOf(which);
    const draws = await window.festive.drawings();
    const o = old || { name: "", sky: ["#14203c", "#3a2a5c"], colours: ["#ffb627", "#ff5d8f", "#4ad9d9"], shapes: ["star"], pictures: [], edge: "lights", move: "fall", amount: "some", size: "middle" };
    const pictures = o.pictures.map((p, n) => ({ data: p.data, kept: n }));
    const dialog = askForm(old ? `Change ${old.name}` : "Make your own animation", `<div class="full"><canvas class="scene-look" aria-hidden="true"></canvas></div>
      <label class="full">Name, only for you <input name="name" maxlength="60" required value="${esc(o.name)}" placeholder="For example: Our kite festival" /></label>
      <fieldset class="full"><legend>Drawings that fly, up to six</legend><div class="thing-choice">${Object.entries(draws.shapes).map(([key, label]) => `<label><canvas data-thing="${esc(key)}" width="68" height="68" aria-hidden="true"></canvas><input type="checkbox" data-shape="${esc(key)}" ${o.shapes.includes(key) ? "checked" : ""} /> ${esc(label)}</label>`).join("")}</div></fieldset>
      <fieldset class="full"><legend>Your own pictures, up to four</legend><div class="thing-choice" data-pictures></div><label>Add pictures: PNG, JPEG or WebP. They are made small here <input type="file" accept="image/png,image/jpeg,image/webp" multiple data-files /></label></fieldset>
      <label>How they move <select name="move">${options(draws.moves, o.move)}</select></label><label>At the edge <select name="edge">${options(draws.edges, o.edge)}</select></label>
      <label>How many <select name="amount">${options({ few: "Few", some: "Some", many: "Many" }, o.amount)}</select></label><label>How large <select name="size">${options({ small: "Small", middle: "Middle", large: "Large" }, o.size)}</select></label>
      <div>Colours of the drawings ${colourInputs("colour", o.colours.length ? o.colours : ["#ffb627", "#ff5d8f", "#4ad9d9"])}</div><div>Sky, above and below ${colourInputs("sky", o.sky.length > 1 ? o.sky : [o.sky[0], o.sky[0]])}</div>
      <p class="muted full">Use only pictures that you may use. A light sky is made darker, so that the words on it can be read.</p>`, "Save", async (f, form) => {
      const made = await put(old ? "PUT" : "POST", `${base}/own${old ? `/${encodeURIComponent(old.own_id)}` : ""}`, { ...values(form), name: f.name, pictures: pictures.map((p) => p.kept ?? p.data) });
      await again(which);
      if (!old) setTimeout(() => edit(which, { own: made.own_id, scene: "" }).catch((err) => toast(err.message, true)), 0);
      return old ? "Saved." : "Saved. Now choose when it is shown.";
    });
    dialog.classList.add("is-wide");
    const form = dialog.querySelector("form");
    const values = (from) => ({ sky: colourValues(from, "sky"), colours: colourValues(from, "colour"), shapes: [...from.querySelectorAll("[data-shape]:checked")].map((x) => x.dataset.shape).slice(0, 6), edge: from.elements.edge.value, move: from.elements.move.value, amount: from.elements.amount.value, size: from.elements.size.value });
    const show = preview(form.querySelector("canvas"), draws);
    const draw = () => show({ own: { ...values(form), name: "", pictures: pictures.map((p) => ({ data: p.data })) } });
    const drawPictures = () => fill(form.querySelector("[data-pictures]"), pictures.map((p, n) => `<label><img src="${esc(p.data)}" alt="Your picture ${n + 1}" /><button type="button" class="btn small" data-away="${n}">Take out</button></label>`).join(""));
    form.querySelectorAll("canvas[data-thing]").forEach((canvas) => draws.thing(canvas, canvas.dataset.thing));
    form.addEventListener("click", (e) => { const n = e.target.dataset?.away; if (n !== undefined) { pictures.splice(Number(n), 1); drawPictures(); draw(); } });
    form.querySelector("[data-files]").addEventListener("change", async (e) => {
      try {
        for (const file of [...e.target.files].slice(0, 4 - pictures.length)) pictures.push({ data: await small(file) });
      } catch (err) { say(form, err.message, true); }
      e.target.value = "";
      drawPictures();
      draw();
    });
    form.addEventListener("change", (e) => { if (e.target.name !== "name" && !e.target.dataset.files) draw(); });
    drawPictures();
    draw();
  }

  // ---- the list --------------------------------------------------------------------------------------------------------------------------
  async function load(which) { known[which] = await api(`${baseOf(which)}/all`); return known[which]; }
  async function again(which) {
    await drawList(which);
    if (which === "ours") { window.festive.load(state.tenantId, true); if (state.section === "tab-year") sections["tab-year"](); }
  }
  async function drawList(which) {
    const box = $(which === "site" ? "siteAnimations" : "ourAnimations");
    const all = await load(which);
    if (!box.offsetParent && state.section !== "tab-org-vault" && state.section !== "tab-governance") return;
    const labels = all.runs.length || all.own.length || all.ideas.length ? await window.festive.drawings() : null;
    const w = `data-which="${which}"`;
    const badge = (r) => (!r.on ? '<span class="badge">Off</span>' : r.now ? '<span class="badge AVAILABLE">Shown now</span>' : r.over ? '<span class="badge">Over</span>' : "");
    const planned = new Set(all.runs.filter((r) => !r.over).map((r) => r.scene));
    const ideas = all.ideas.filter((i) => !i.season && !planned.has(i.scene)).slice(0, 5);
    fill(box, `<h3>${which === "site" ? "Animations on the sign-in page" : "Animations for festivals and events"}</h3>
      <p class="muted">${which === "site" ? "What everybody sees before signing in. Each institution chooses for itself what is inside." : "Nothing is shown until you choose it. Days of the year calendar can bring one along."}</p>
      <ul class="rows">${all.runs.map((r) => `<li><div><strong>${esc(r.words || r.name || nameOf(r, labels, all.own))}</strong> ${badge(r)}<div class="muted">${esc(days(r))}${r.yearly ? ", every year" : ""}${r.entry ? `, follows ${esc(r.name)}` : ""}. ${esc(nameOf(r, labels, all.own))}</div></div>
        <span class="inline-actions"><button type="button" class="btn small" data-act="animationSwitch" ${w} data-id="${esc(r.run_id)}" data-on="${r.on ? "" : "1"}">${r.on ? "Switch off" : "Switch on"}</button><button type="button" class="btn small" data-act="animationChange" ${w} data-id="${esc(r.run_id)}">Change</button><button type="button" class="btn small" data-act="animationRemove" ${w} data-id="${esc(r.run_id)}" aria-label="Take ${esc(r.words || r.name || "this animation")} off the list">Take off</button></span></li>`).join("") || '<li class="muted">None yet.</li>'}</ul>
      <div class="inline-actions"><button type="button" class="btn primary" data-act="animationAdd" ${w}>Add an animation</button><button type="button" class="btn" data-act="animationOwn" ${w}>Make your own</button></div>
      ${all.own.length ? `<h4>Made by you</h4><ul class="rows">${all.own.map((o) => `<li><strong>${esc(o.name)}</strong><span class="inline-actions"><button type="button" class="btn small" data-act="animationOwn" ${w} data-id="${esc(o.own_id)}">Change</button><button type="button" class="btn small" data-act="animationUse" ${w} data-id="${esc(o.own_id)}">Show it</button><button type="button" class="btn small" data-act="animationOwnRemove" ${w} data-id="${esc(o.own_id)}" data-name="${esc(o.name)}">Delete</button></span></li>`).join("")}</ul>` : ""}
      ${ideas.length ? `<details><summary>Next festivals, with checked dates</summary><ul class="rows">${ideas.map((i) => `<li><div><strong>${esc(i.name)}</strong>, ${esc(days(i))}<div class="muted small">${esc(i.source)}, read on ${esc(dayName(all.read_on, true))}. ${esc(i.note)}</div></div><button type="button" class="btn small" data-act="animationIdea" ${w} data-key="${esc(i.key)}" data-first="${esc(i.first_day)}">Use it</button></li>`).join("")}</ul></details>` : ""}`);
  }
  const which = (d) => d.which || "ours";
  const runOf = (d) => known[which(d)].runs.find((r) => r.run_id === d.id);
  actions.animationAdd = async (d) => { const got = await choose({ own: (known[which(d)] || await load(which(d))).own }); if (got) await edit(which(d), got); };
  actions.animationChange = (d) => edit(which(d), runOf(d));
  actions.animationUse = (d) => edit(which(d), { own: d.id, scene: "" });
  actions.animationIdea = (d) => { const i = known[which(d)].ideas.find((x) => x.key === d.key && x.first_day === d.first); return edit(which(d), { scene: i.scene, first_day: i.from, last_day: i.until, yearly: i.yearly }); };
  actions.animationOwn = (d) => editOwn(which(d), d.id && known[which(d)].own.find((o) => o.own_id === d.id));
  actions.animationSwitch = async (d) => { await put("PATCH", `${baseOf(which(d))}/runs/${encodeURIComponent(d.id)}`, { on: Boolean(d.on) }); await again(which(d)); return d.on ? "It is on again." : "It is off. What you chose is kept."; };
  actions.animationRemove = async (d) => { await put("DELETE", `${baseOf(which(d))}/runs/${encodeURIComponent(d.id)}`); await again(which(d)); return "It is off the list."; };
  actions.animationOwnRemove = async (d) => {
    if (!await ask(`Delete ${d.name}?`, "Its pictures are deleted too, and it is not shown any more.", "Delete it")) return undefined;
    await put("DELETE", `${baseOf(which(d))}/own/${encodeURIComponent(d.id)}`);
    await again(which(d));
    return "Deleted.";
  };
  document.addEventListener("institution-changed", () => { delete known.ours; });

  // ---- everybody, for themselves ------------------------------------------------------------------------------------------------------------
  const mine = $("animationsSelect");
  mine.value = window.festive.mode();
  mine.addEventListener("change", () => { window.festive.choose(mine.value); toast(mine.value === "off" ? "Switched off for you on this device." : mine.value === "still" ? "The drawings stand still for you on this device." : "The drawings move."); });

  return {
    choose, load, again,
    ours: () => (may("editProfile") ? drawList("ours") : undefined),
    site: () => (may("platformOwner") ? drawList("site") : undefined),
  };
})();
