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

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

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

/** Put new content into a box. The button or field that had the focus gets it back. */
function fill(target, html) {
  const el = typeof target === "string" ? $(target) : target;
  if (!el || el.drawnHtml === html) return;
  drawn.add(el);
  const active = el.contains(document.activeElement) ? document.activeElement : null;
  el.innerHTML = html;
  el.drawnHtml = html;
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
function openDialog(html, label) {
  const opener = document.activeElement;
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
async function busy(button, work) {
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    return await work();
  } finally {
    if (button) button.disabled = false;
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
  const res = await fetch(url, { credentials: "same-origin" });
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
