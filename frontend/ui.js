/*
 * Small helpers that every screen uses: escaping, times on the campus clock, messages, questions, and one way to run
 * a button or a form so that it always answers.
 */
const $ = (id) => document.getElementById(id);

/** Text from data, made safe to put into HTML. */
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

/** A web address from data. Anything that is not http(s), mailto or a page of ours becomes "#". */
function safeUrl(value) {
  return /^(https?:\/\/|mailto:|geo:|\/(?!\/))/i.test(String(value ?? "").trim()) ? String(value).trim() : "#";
}

/** The items of a list by key, as a Map, in the order they first appear. */
const groupBy = (list, key) => list.reduce((map, item) => map.set(key(item), [...(map.get(key(item)) || []), item]), new Map());

/** The institution's own tags of a building, a place or a room, as small labels. */
const tagList = (tags) => (tags?.length ? `<ul class="tags" aria-label="Tags">${tags.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : "");
const tagField = (tags) => `<label class="full">Tags <input name="labels" maxlength="400" value="${esc((tags || []).join(", "))}" placeholder="For example: science, open late" /><small>Your own words, with commas between them. People find it by them, and they are shown on the campus and in 3D.</small></label>`;
const tagsOf = (text) => String(text || "").split(/[,;\n]/).map((t) => t.trim()).filter(Boolean);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const roomSize = (s) => (s.capacity_in === "people" ? plural(s.capacity, "person", "people") : plural(s.capacity, s.capacity_in === "beds" ? "bed" : "seat")); // what is counted in this room

// ---- times, always on the campus clock -----------------------------
function campusZone() {
  return state.data?.timezone || "Asia/Kolkata";
}

/** The campus date and time of a moment, as { date: "2026-12-25", time: "14:30" }. */
function campusParts(moment = new Date()) {
  const text = new Intl.DateTimeFormat("sv-SE", { timeZone: campusZone(), dateStyle: "short", timeStyle: "short" }).format(new Date(moment));
  const [date, time] = text.split(" ");
  return { date, time };
}

function addDays(date, days) {
  const d = new Date(`${date}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** "2026-12-25" as "today", "tomorrow" or "Fri 25 Dec". */
function dayName(date, long = false) {
  const today = campusParts().date;
  if (!long && date === today) return "today";
  if (!long && date === addDays(today, 1)) return "tomorrow";
  if (!long && date === addDays(today, -1)) return "yesterday";
  const year = date.slice(0, 4) === today.slice(0, 4) ? {} : { year: "numeric" };
  return new Date(`${date}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", ...year, timeZone: "UTC" });
}

const clock = (moment) => campusParts(moment).time;

/** A moment as "today, 14:30". */
function when(moment) {
  if (!moment) return "";
  const { date, time } = campusParts(moment);
  return `${dayName(date)}, ${time}`;
}

/** A moment as "14:30" today, or "tomorrow, 14:30". */
function until(moment) {
  const { date, time } = campusParts(moment);
  return date === campusParts().date ? time : `${dayName(date)}, ${time}`;
}

/** The style of a subject's colour. A booking made by hand has none. */
const colourOf = (n) => (Number.isInteger(n) ? `sc sc${n}` : "");

const span = (start, end) => `${clock(start)}–${clock(end)}`;

function minutesInWords(minutes) {
  if (minutes < 60) return plural(minutes, "minute");
  if (minutes % 1440 === 0) return plural(minutes / 1440, "day");
  return minutes % 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : plural(minutes / 60, "hour");
}

// ---- codes and records in words --------------------------------------
/** "AV_TECH_TEAM" as "Av tech team", "PII" kept out. */
function words(code) {
  const text = String(code ?? "").replace(/[_-]+/g, " ").trim().toLowerCase();
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

const HIDDEN_FACTS = /^(tenant_id|zero_pii.*|event_id|immutable|spec|raw|rect|.*_hash|.*_svg.*|normalized_.*)$/;
const looksLikeMoment = (v) => typeof v === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(v);
const looksLikeCode = (v) => typeof v === "string" && /^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$/.test(v);

function factText(value) {
  if (value === null || value === undefined || value === "") return "–";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (looksLikeMoment(value)) return when(value);
  return looksLikeCode(value) ? words(value) : String(value);
}

/** Any answer of the server as readable text or a small table, for tools whose answers differ. */
function facts(data) {
  if (Array.isArray(data)) {
    if (!data.length) return '<p class="muted">None.</p>';
    if (data.some((row) => row === null || typeof row !== "object")) return `<p>${data.map((v) => esc(factText(v))).join(", ")}</p>`;
    const columns = [...new Set(data.flatMap((row) => Object.keys(row)))]
      .filter((k) => !HIDDEN_FACTS.test(k) && data.some((row) => row[k] !== null && typeof row[k] !== "object")).slice(0, 7);
    return `<div class="table-wrap"><table class="table"><thead><tr>${columns.map((c) => `<th>${esc(words(c))}</th>`).join("")}</tr></thead>
      <tbody>${data.slice(0, 100).map((row) => `<tr>${columns.map((c) => `<td>${esc(factText(row[c]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  if (data === null || typeof data !== "object") return `<p>${esc(factText(data))}</p>`;
  const entries = Object.entries(data).filter(([k]) => !HIDDEN_FACTS.test(k));
  const simple = entries.filter(([, v]) => v === null || typeof v !== "object");
  const nested = entries.filter(([, v]) => v !== null && typeof v === "object");
  return (simple.length ? `<dl class="facts">${simple.map(([k, v]) => `<dt>${esc(words(k))}</dt><dd>${esc(factText(v))}</dd>`).join("")}</dl>` : "")
    + nested.map(([k, v]) => `<h4>${esc(words(k))}</h4>${facts(v)}`).join("");
}

/** Show an answer in its box: a sentence, ready HTML ({ html }), or any data as a table. */
function showBox(id, data, isError = false) {
  const el = $(id);
  if (!el) return;
  el.classList.toggle("is-error", isError);
  el.classList.remove("hidden");
  el.setAttribute("role", isError ? "alert" : "status");
  if (typeof data === "string") el.textContent = data;
  else el.innerHTML = data?.html ?? facts(data);
}

// ---- drawing without losing the place of the keyboard ---------------
const sameAs = (el) => {
  const data = JSON.stringify(el.dataset);
  return (other) => other.tagName === el.tagName && other.id === el.id && other.name === el.name && JSON.stringify(other.dataset) === data;
};

const drawn = new Set(); // every box with data in it

/** The parts of a box that can be opened, by what stands on them. Without the numbers, as they may have changed. */
function foldedParts(el) {
  const parts = new Map();
  el.querySelectorAll("details").forEach((d) => {
    const name = (d.querySelector("summary")?.textContent || "").replace(/\d+/g, "#").trim();
    parts.set(name, [...(parts.get(name) || []), d]);
  });
  return parts;
}
/** Put new content into a box. The button or field that had the focus gets it back. */
function fill(target, html) {
  const el = typeof target === "string" ? $(target) : target;
  if (!el || el.drawnHtml === html) return;
  drawn.add(el);
  const active = el.contains(document.activeElement) ? document.activeElement : null;
  const before = foldedParts(el);
  el.innerHTML = html;
  el.drawnHtml = html;
  foldedParts(el).forEach((parts, name) => { // what somebody has opened stays open, unless it is not clear any more which one it was
    const old = before.get(name);
    if (old?.length === parts.length) parts.forEach((d, n) => { if (old[n].open) d.open = true; });
  });
  // Styles in the text of a page are refused (see build_csp_header), so nobody can hide or move anything with a name they typed in.
  el.querySelectorAll("[data-style]").forEach((n) => { n.style.cssText = n.dataset.style; });
  if (active) [...el.querySelectorAll(active.tagName)].find(sameAs(active))?.focus({ preventScroll: true });
}

/** Another institution, or none: nothing of the old one stays in the page. Each section also listens, to forget what it knew. */
document.addEventListener("institution-changed", () => {
  drawn.forEach((el) => {
    if (!el.isConnected || !el.closest(".panel, #accessNotice, #roomWishes, #firstStep")) return;
    el.innerHTML = "";
    el.drawnHtml = "";
  });
  document.querySelectorAll("main .result").forEach((el) => { el.innerHTML = ""; el.classList.add("hidden"); });
  document.querySelectorAll("dialog.window").forEach((el) => el.close());
});

/** Options of a list, keeping what was chosen. `items` is [[value, text], ...]. */
function fillSelect(target, items) {
  const el = typeof target === "string" ? $(target) : target;
  if (!el) return;
  const chosen = el.value;
  fill(el, items.map(([value, text]) => `<option value="${esc(value)}">${esc(text)}</option>`).join(""));
  if (items.some(([value]) => String(value) === chosen)) el.value = chosen;
}

// ---- messages and questions -----------------------------------------
function toast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.classList.toggle("is-error", isError);
  el.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.add("hidden"), isError ? 8000 : 5000);
}
window.toast = toast;

/** A message under a form. It stays until the next one, so nobody misses it. */
function say(form, message, isError = false) {
  let el = form.querySelector(".form-msg");
  if (!el) {
    el = document.createElement("p");
    form.append(el);
  }
  el.className = `form-msg full ${isError ? "is-error" : ""}`;
  el.setAttribute("role", isError ? "alert" : "status");
  el.textContent = message;
}

/** Open a window with the given content. Escape closes it, and the focus goes back to where it was. */
/**
 * One line for what was counted, a dashed one with a band for the forecast (`isAhead`, `low`, `high`). The place where the pointer
 * is gets a line and is said in words below. A table with the same numbers belongs beside it.
 */
function lineChart(id, noteId, all, { least = 0, most = Infinity, unit = "", limit = null, limitText = "", say }) {
  const chart = $(id);
  chart.classList.toggle("hidden", all.length < 2);
  if (all.length < 2) return;
  const [W, H, left, right, above, below] = [760, 240, 48, 16, 14, 28];
  const every = [...all.flatMap((p) => [p.value, p.low ?? p.value, p.high ?? p.value]), ...(limit === null ? [] : [limit])];
  const [smallest, biggest] = [Math.min(...every), Math.max(...every)];
  const rough = Math.max(biggest - smallest, Math.abs(biggest) * 0.1, 4) / 4;
  const ten = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(1, [1, 2, 5, 10].find((n) => n * ten >= rough) * ten);
  const low = Math.max(least, Math.floor(smallest / step) * step);
  const high = Math.min(most, Math.max(low + step, Math.ceil(biggest / step) * step));
  const x = (n) => left + (n * (W - left - right)) / (all.length - 1);
  const y = (v) => above + ((high - v) * (H - above - below)) / (high - low);
  const path = (points) => points.map(([a, b], n) => `${n ? "L" : "M"}${a.toFixed(1)} ${b.toFixed(1)}`).join("");
  const start = all.filter((p) => !p.isAhead).length - 1;
  const at = (key) => all.map((p, n) => [x(n), y(p[key] ?? p.value)]).slice(Math.max(start, 0));
  let lines = "";
  for (let v = low; v <= high + step / 1000; v += step) lines += `<line class="grid" x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}" /><text x="${left - 8}" y="${y(v) + 4}" text-anchor="end">${v}${unit}</text>`;
  const some = Math.ceil(all.length / 7);
  chart.setAttribute("viewBox", `0 0 ${W} ${H}`);
  chart.innerHTML = `${lines}${all.map((p, n) => (n % some || (n > all.length - 1 - some / 2 && n < all.length - 1) ? "" : `<text x="${x(n)}" y="${H - 8}" text-anchor="${n ? (n > all.length - 2 ? "end" : "middle") : "start"}">${esc(dayName(p.from, true).replace(/^\w+,? /, ""))}</text>`)).join("")}
    ${limit === null ? "" : `<line class="limit" x1="${left}" x2="${W - right}" y1="${y(limit)}" y2="${y(limit)}" /><text x="${left + 4}" y="${y(limit) + 14}">${esc(limitText)}</text>`}
    ${start < all.length - 1 ? `<path class="band" d="${path([...at("high"), ...at("low").reverse()])}Z" /><path class="line ahead" d="${path(at("value"))}" />` : ""}
    <path class="line" d="${path(all.slice(0, start + 1).map((p, n) => [x(n), y(p.value)]))}" /><line class="cross" y1="${above}" y2="${H - below}" /><circle class="spot" r="5" />`;
  const point = (n) => {
    const [cx, cy] = [x(n), y(all[n].value)];
    for (const [selector, values] of [[".cross", { x1: cx, x2: cx }], [".spot", { cx, cy }]]) for (const [key, value] of Object.entries(values)) chart.querySelector(selector).setAttribute(key, value);
    $(noteId).textContent = `From ${dayName(all[n].from, true)}: ${say(all[n])}`;
  };
  chart.onpointermove = (e) => {
    const box = chart.getBoundingClientRect();
    point(Math.max(0, Math.min(all.length - 1, Math.round((((e.clientX - box.left) / box.width) * W - left) / ((W - left - right) / (all.length - 1))))));
  };
  point(Math.max(start, 0));
}

function openDialog(html, label) {
  const opener = document.activeElement === document.body && pressed ? pressed : document.activeElement;
  const dialog = document.createElement("dialog");
  dialog.className = "window";
  dialog.setAttribute("aria-label", label);
  dialog.innerHTML = html;
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog || e.target.closest("[data-close]")) dialog.close();
  });
  dialog.addEventListener("close", () => {
    dialog.remove();
    if (opener?.isConnected) opener.focus({ preventScroll: true });
    else if (opener) [...document.querySelectorAll(opener.tagName)].find(sameAs(opener))?.focus({ preventScroll: true });
  });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

/** Ask before something is closed, deleted or removed. Resolves to true or false. */
function ask(question, detail, yes) {
  return new Promise((resolve) => {
    const dialog = openDialog(`
      <h2>${esc(question)}</h2>${detail ? `<p>${esc(detail)}</p>` : ""}
      <div class="inline-actions"><button type="button" class="btn danger" data-yes>${esc(yes)}</button>
      <button type="button" class="btn" data-close autofocus>Keep it as it is</button></div>`, question);
    let answer = false;
    dialog.querySelector("[data-yes]").addEventListener("click", () => { answer = true; dialog.close(); });
    dialog.addEventListener("close", () => resolve(answer));
  });
}

/** A form in a window. `work` gets the fields; the window closes when it is done, and stays open with the reason when not. */
function askForm(title, fields, button, work) {
  const dialog = openDialog(`
    <form class="form-grid"><h2 class="full">${esc(title)}</h2>${fields}
    <div class="inline-actions full"><button type="submit" class="btn primary">${esc(button)}</button>
    <button type="button" class="btn" data-close>Cancel</button></div></form>`, title);
  const form = dialog.querySelector("form");
  onSubmit(form, async (values) => {
    const done = await work(values, form);
    dialog.close();
    if (done) toast(done);
  });
  return dialog;
}

// ---- one way to run things, so that every action answers ------------
let pressed = null; // the button that is at work and had the focus: a browser takes it away from a button that is switched off
async function busy(button, work) {
  if (button?.disabled) return;
  const focused = button && button === document.activeElement;
  if (focused) pressed = button;
  if (button) {
    button.disabled = true;
    button.setAttribute("aria-busy", "true"); // a line runs along the button until the answer is there
  }
  try {
    return await work();
  } finally {
    if (button) {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
    if (pressed === button) pressed = null;
    if (focused && button.isConnected && document.activeElement === document.body) button.focus({ preventScroll: true });
  }
}

/** Buttons with data-act="name" run actions[name](their data, the button). */
const actions = {};
document.addEventListener("click", (e) => {
  const button = e.target.closest("[data-act]");
  if (!button) return;
  busy(button, async () => {
    try {
      const done = await actions[button.dataset.act](button.dataset, button);
      if (typeof done === "string") toast(done);
    } catch (err) {
      toast(err.message, true);
    }
  });
});

/** What is missing or wrong stands under its field until it is right. The browser's own bubble is gone in a moment, and a phone may not show it. */
let pointedAt = false; // only at the first of several fields
function nothingWrong(field) {
  if (!field.dataset.wrong) return;
  document.getElementById(field.dataset.wrong)?.remove();
  delete field.dataset.wrong;
  field.removeAttribute("aria-invalid");
  field.removeAttribute("aria-describedby");
}
document.addEventListener("invalid", (e) => {
  const field = e.target;
  if (!field.getClientRects().length) return; // it is not on the screen: the browser says what it can
  e.preventDefault();
  if (pointedAt) return;
  pointedAt = true;
  setTimeout(() => { pointedAt = false; });
  nothingWrong(field);
  const label = field.closest("label") || field.labels?.[0];
  const name = [...(label?.childNodes || [])].filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.data.trim()).join(" ").trim();
  const text = !field.validity.valueMissing ? field.validationMessage : field.type === "checkbox" ? "Tick this first." : name ? `Still empty: ${name}` : "Fill this in first.";
  const says = document.createElement("p");
  says.className = "field-wrong full";
  says.id = field.dataset.wrong = `wrong-${++wrongs}`;
  says.setAttribute("role", "alert");
  says.textContent = text;
  (field.closest("label") || field).after(says);
  field.setAttribute("aria-invalid", "true");
  field.setAttribute("aria-describedby", says.id);
  field.focus({ preventScroll: true });
  field.scrollIntoView({ block: "center" });
}, true);
let wrongs = 0;
for (const kind of ["input", "change"]) document.addEventListener(kind, (e) => e.target.dataset?.wrong && nothingWrong(e.target), true);
// What is right can hang on another field, like how many people fit on the chosen room. This comes after the page's own work with the change.
document.addEventListener("change", (e) => [...(e.target.form?.elements || [])].forEach((f) => { if (f.dataset.wrong && f.validity.valid) nothingWrong(f); }));
for (const kind of ["submit", "reset"]) document.addEventListener(kind, (e) => [...e.target.elements].forEach(nothingWrong), true); // what is sent was right, also when a program filled it in

/** `work` gets the fields of the form, and returns a sentence that says what happened. */
function onSubmit(target, work) {
  const form = typeof target === "string" ? $(target) : target;
  form?.addEventListener("input", () => form.querySelector(".form-msg")?.remove()); // the last answer was about something else
  form?.addEventListener("submit", (e) => {
    e.preventDefault();
    busy(form.querySelector("[type=submit]"), async () => {
      try {
        const done = await work(Object.fromEntries(new FormData(form)), form);
        if (typeof done === "string") say(form, done);
      } catch (err) {
        say(form, err.message, true);
      }
    });
  });
}

/** Asks with `get`. Says undefined for an answer that arrives after the answer to a later question: what is on the page is newer. */
function inOrder(get) {
  let [asked, shown] = [0, 0];
  return async () => {
    const turn = ++asked;
    const answer = await get();
    if (turn < shown) return undefined;
    shown = turn;
    return answer;
  };
}

/**
 * What a page says about a form is right only until the form is changed: then `forget` takes it away.
 * An answer may also come later than the change. So: `const still = look();` before asking, and `if (!still()) return;` after it.
 */
function untilChanged(form, forget) {
  let turn = 0;
  $(form).addEventListener("input", (e) => { turn += 1; forget(e); });
  return () => { const mine = turn += 1; return () => mine === turn; };
}

/** Run something when a list or a switch changes. When it is refused, the old choice comes back. */
function onChange(id, work) {
  const el = $(id);
  if (!el) return;
  const read = () => (el.type === "checkbox" ? el.checked : el.value);
  const write = (v) => { if (el.type === "checkbox") el.checked = v; else el.value = v; };
  el.addEventListener("change", async () => {
    const before = el.settled;
    try {
      const done = await work(read(), el);
      el.settled = read();
      if (typeof done === "string") toast(done);
    } catch (err) {
      if (before !== undefined) write(before);
      toast(err.message, true);
    }
  });
}

/** Set a list or switch to what the server says. */
function settle(id, value) {
  const el = $(id);
  if (!el) return;
  if (el.type === "checkbox") el.checked = Boolean(value);
  else el.value = value ?? "";
  el.settled = el.type === "checkbox" ? el.checked : el.value;
}

// ---- files -----------------------------------------------------------
function parseFilenameFromDisposition(header, fallback) {
  return /filename="?([^";]+)"?/i.exec(header || "")?.[1].trim() || fallback;
}

function saveFile(content, filename, type = "application/json") {
  const url = URL.createObjectURL(content instanceof Blob ? content : new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

/** Download a file from the server. Returns what happened, as a sentence. */
async function download(url, fallbackName) {
  const res = await fetch(url, { credentials: "same-origin", headers: whichBranch() });
  if (!res.ok) throw new Error(errorText(res.status, await res.json().catch(() => ({}))));
  const name = parseFilenameFromDisposition(res.headers.get("Content-Disposition"), fallbackName);
  saveFile(await res.blob(), name);
  return `Saved ${name}.`;
}

/** Print only this, black on white. A .sheet-page begins on a new page. */
function printSheet(html) {
  const sheet = document.createElement("div");
  sheet.id = "printSheet";
  sheet.innerHTML = html;
  document.body.append(sheet);
  document.body.classList.add("printing");
  window.addEventListener("afterprint", () => { sheet.remove(); document.body.classList.remove("printing"); }, { once: true });
  window.print();
}

/** Open a page in a new tab. The app itself stays where it is. */
function openTab(url) {
  window.open(url, "_blank", "noopener");
}

function readFile(file, how = "readAsText") {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("This file could not be read."));
    reader[how](file);
  });
}

async function copyText(text, done) {
  try {
    await navigator.clipboard.writeText(text);
    return done;
  } catch (_err) {
    return text; // copying is blocked here, so at least show it
  }
}
