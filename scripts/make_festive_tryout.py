#!/usr/bin/env python3
"""
Makes one file with all animations, a year calendar of an invented university and a place to put together an animation of one's own. It opens
with a double click, without a server and without the internet: to try them on a phone or computer before anybody needs an account.

    python scripts/make_festive_tryout.py try_the_animations.html
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.festive_days import around  # noqa: E402 - from this folder

YEAR = 2027
OWN_DAYS: List[Dict[str, Any]] = [  # what the invented university has put into its calendar itself
    {"name": "Sports day", "kind": "event", "first": "01-20", "scene": "sports", "start": "08:00", "place": "Main ground", "before": 2},
    {"name": "Annual function", "kind": "event", "first": "02-13", "scene": "stage", "start": "17:30", "place": "Main auditorium", "before": 3},
    {"name": "TechFest", "kind": "event", "first": "03-05", "last": "03-06", "scene": "tech", "start": "10:00", "place": "Innovation block", "before": 2},
    {"name": "Extra working day", "kind": "working", "first": "04-10", "scene": ""},
    {"name": "Summer vacation", "kind": "vacation", "first": "05-24", "last": "06-13", "scene": "summer", "before": 1},
    {"name": "Convocation", "kind": "event", "first": "07-10", "scene": "caps", "start": "11:00", "place": "Open air theatre", "before": 2},
    {"name": "Freshers' welcome", "kind": "event", "first": "08-02", "last": "08-03", "scene": "welcome", "start": "09:30", "place": "Main auditorium", "before": 1},
    {"name": "Cultural night", "kind": "event", "first": "09-24", "scene": "music", "start": "18:00", "place": "Open air theatre", "before": 2},
    {"name": "Founders' day", "kind": "event", "first": "10-20", "scene": "house", "start": "10:00", "place": "Heritage lawn", "before": 1},
    {"name": "Research conference", "kind": "event", "first": "12-03", "last": "12-04", "scene": "talks", "start": "09:00", "place": "Seminar complex", "before": 1},
]


def entries() -> List[Dict[str, Any]]:
    found = []
    for d in around(date(YEAR, 1, 1), date(YEAR, 12, 31), "Asia/Kolkata"):
        if not (d["season"] and d["key"] in ("summer", "winter")):
            found.append({"name": d["name"], "kind": "season" if d["season"] else "holiday" if d["off"] else "event", "first": d["first_day"], "last": d["last_day"], "scene": d["scene"], "before": d["before"], "after": d["after"], "note": d["note"]})
    for o in OWN_DAYS:
        found.append({"after": 0, "before": 0, "note": "", **o, "first": f"{YEAR}-{o['first']}", "last": f"{YEAR}-{o.get('last', o['first'])}"})
    return sorted(found, key=lambda e: (e["first"], e["name"]))


def page() -> str:
    folder, shared = ROOT / "frontend" / "festive", ["engine.js", "kit.js", "more.js", "figures.js", "run.js"]
    files = [folder / name for name in (*shared, *sorted(f.name for f in folder.glob("*.js") if f.name not in shared))] + [ROOT / "frontend" / "festive_draw.js"]
    script = "\n".join(f.read_text(encoding="utf-8") for f in files).replace("</script", "<\\/script")
    data = json.dumps(entries(), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return PAGE.replace("/*DRAWINGS*/", script, 1).replace("/*DAYS*/", data, 1)


PAGE = r'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>OmniSpace through the year</title>
<meta name="claude:search" content="A page to try the festival, season and event animations of the campus app OmniSpace. Tap a day in the year calendar of an invented university and see the strip that everybody there would get, browse 32 drawings, or put together an animation from shapes, colours and pictures. Marigold yellow with a dark app screen; an animation gallery and demo.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Baloo+2:wght@600;700&family=Mukta:wght@400;600&display=swap">
<style>
*{box-sizing:border-box;min-width:0}html{scroll-padding-top:12px;-webkit-text-size-adjust:100%}
body{margin:0;background:#ffc22e;color:#2b0d22;font:17px/1.5 Mukta,system-ui,sans-serif;overflow-x:clip;color-scheme:light}
h1,h2,h3{font-family:"Baloo 2",Mukta,system-ui,sans-serif;font-weight:700;line-height:1.08;margin:0}h1{font-size:clamp(32px,6vw,50px)}h2{font-size:clamp(27px,4vw,38px)}h3{font-size:21px;margin:26px 0 10px}
p{margin:0;max-width:62ch}.band{padding:clamp(22px,4vw,52px) max(16px,calc((100vw - 1160px)/2))}.white{background:#fff}.plum{background:#3a1030;color:#fff}
button,select,input{font:inherit;color:inherit}button,select{min-height:44px;border-radius:10px;border:2px solid #2b0d22;background:#fff;color:#2b0d22;padding:6px 14px;cursor:pointer}
button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #0a6bd6;outline-offset:2px}.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:14px}.row label{display:flex;gap:8px;align-items:center;min-height:44px}
input[type=checkbox]{width:22px;height:22px;accent-color:#a3125f}
.app{position:relative;isolation:isolate;margin:18px 0 12px;border-radius:16px;overflow:hidden;background:#0b1120;color:#e5e7eb;color-scheme:dark;box-shadow:0 10px 0 #d99a00}
.app>canvas{position:absolute;inset:0;width:100%;height:100%;z-index:-1}
.strip{position:relative;isolation:isolate;display:flex;align-items:center;min-height:112px;padding:12px 16px 12px 24px;color:#fff;text-shadow:0 0 3px #000}.strip canvas{position:absolute;inset:0;width:100%;height:100%;z-index:-1}
.strip strong,.strip span{display:block;width:fit-content;max-width:100%;padding:1px 10px;margin-left:-10px;border-radius:8px;background:rgb(6 10 24/.55)}.strip strong{font-size:23px;line-height:1.25}.strip span{margin-top:3px;font-size:15px}.strip :empty{display:none}
.bar{display:flex;gap:10px;padding:10px 16px;background:#111a2e;border-block:1px solid #253556;font-weight:600}.rooms{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;padding:16px}.rooms div{padding:9px 11px;border-radius:10px;background:#0e4a37;border:1px solid #1d8a63;font-size:14px;line-height:1.3}.rooms .in{background:#5b1a2b;border-color:#b0415c}.rooms b{display:block;font-size:16px}
.months{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:18px;margin-top:20px}table{width:100%;border-collapse:separate;border-spacing:3px;font-size:14px;text-align:center}caption{text-align:left;font:700 19px "Baloo 2",Mukta,sans-serif;padding-left:3px}th{font-weight:400;color:#6d4a62}
td{height:32px;padding:0}td button{width:100%;min-height:32px;height:32px;padding:0;border:0;border-radius:7px;background:none}td .rest{background:#f1e6ee;color:#6d4a62}td .off{background:#a3125f;color:#fff}td .work{box-shadow:inset 0 0 0 2px #0b7a4b}td .event{background-image:linear-gradient(#ff9d00,#ff9d00);background-size:60% 4px;background-position:50% calc(100% - 3px);background-repeat:no-repeat}td .on{outline:3px solid #2b0d22;outline-offset:0;font-weight:600}
.key{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:12px;font-size:15px}.key span{display:flex;gap:7px;align-items:center}.key i{width:24px;height:20px;border-radius:5px;display:inline-block}
.today{margin-top:16px;padding:14px 16px;background:#ffeec2;border-radius:12px}.today ul{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:8px}.today li{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;justify-content:space-between}.today select{max-width:100%}
.all{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px}.all button{display:block;padding:0;border:0;overflow:hidden;background:#54204a;color:#fff;text-align:left}.all canvas{display:block;width:100%;height:74px}.all span{display:block;padding:7px 11px 9px;font-size:15px;line-height:1.3}
.all button:hover,.all button[aria-pressed=true]{outline:3px solid #ffc22e}.made{display:grid;gap:16px 28px;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));margin-top:16px}.preview{width:100%;height:112px;border-radius:12px;display:block;margin-top:16px}
.shapes{display:grid;grid-template-columns:repeat(auto-fill,minmax(92px,1fr));gap:6px}.shapes label{display:grid;justify-items:center;text-align:center;font-size:14px;line-height:1.2;padding:6px;border-radius:10px;background:#2b0d22;color:#fff;cursor:pointer}.shapes label:has(:checked){outline:3px solid #a3125f}.shapes canvas{width:40px;height:40px}
.fields label{display:grid;gap:4px;margin-bottom:12px}.fields input[type=text],.fields select{width:100%;min-height:44px;border:2px solid #2b0d22;border-radius:10px;background:#fff;padding:6px 12px}.colours{display:flex;flex-wrap:wrap;gap:8px}.colours input{width:52px;height:44px;padding:3px;border:2px solid #2b0d22;border-radius:10px;background:#fff}
.small{font-size:15px}
@media(max-width:640px){.rooms{grid-template-columns:repeat(2,minmax(0,1fr))}.all{grid-template-columns:repeat(2,minmax(0,1fr))}.all canvas{height:60px}.months{grid-template-columns:minmax(0,1fr)}td,td button{height:40px;min-height:40px}}
</style></head><body>
<main>
<section class="band" id="top">
  <h1>OmniSpace through the year</h1>
  <p id="lead">Tap a day in the calendar below. This is what everybody at the university would see on that day.</p>
  <div class="app"><canvas id="behind" aria-hidden="true"></canvas>
    <div class="strip"><canvas id="strip" aria-hidden="true"></canvas><div role="status"><strong id="words"></strong><span id="more"></span></div></div>
    <div class="bar">Blue Kestrel University</div>
    <div class="rooms" id="rooms"></div>
  </div>
  <div class="row"><button type="button" id="move">Let it stand still</button><label><input type="checkbox" id="also" checked> Also dim, behind the page</label></div>
  <p class="small" id="speed" style="margin-top:10px"></p>
</section>
<section class="band white">
  <h2>One year of the university</h2>
  <p>An entry of the calendar brings its animation along, or none. The university, its events and its rooms are invented; the festival dates of 2027 are checked.</p>
  <div class="key"><span><i style="background:#f1e6ee"></i>Weekly day off</span><span><i style="background:#a3125f"></i>Holiday or vacation, no classes</span><span><i style="box-shadow:inset 0 0 0 2px #0b7a4b"></i>Extra working day</span><span><i style="background:linear-gradient(#ff9d00,#ff9d00) 50% 90%/60% 4px no-repeat"></i>Event or festival</span></div>
  <div class="today"><strong id="day"></strong><ul id="entries"></ul></div>
  <div class="months" id="months"></div>
</section>
<section class="band plum"><h2>All 32 drawings</h2><p>Tap one to see it move at the top.</p><div id="gallery"></div></section>
<section class="band">
  <h2>Make one of your own</h2><p>An administrator does this in OmniSpace without any code. Here nothing leaves this page.</p>
  <canvas class="preview" id="ownLook" aria-hidden="true"></canvas>
  <div class="made"><div><div class="shapes" id="shapes"></div></div>
    <div class="fields"><label>Words on the strip <input type="text" id="ownWords" maxlength="80" value="Kestrel week, 3 to 7 March"></label>
      <label>Your own pictures, up to four <input type="file" id="ownFiles" accept="image/png,image/jpeg,image/webp" multiple></label>
      <label>How they move <select id="ownMove"></select></label><label>At the edge <select id="ownEdge"></select></label>
      <label>How many <select id="ownAmount"><option value="few">Few</option><option value="some" selected>Some</option><option value="many">Many</option></select></label>
      <label>How large <select id="ownSize"><option value="small">Small</option><option value="middle" selected>Middle</option><option value="large">Large</option></select></label>
      <div>Colours of the drawings</div><div class="colours" id="ownColours"></div><div style="margin-top:10px">Sky, above and below</div><div class="colours" id="ownSky"></div>
      <div class="row"><button type="button" id="ownShow">Show it at the top</button></div></div></div>
</section>
</main>
<script>/*DRAWINGS*/</script>
<script>
{
  const days = /*DAYS*/; const D = globalThis.festiveDraw; const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], WEEK = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
  const KIND = { holiday: "no classes", vacation: "no classes", working: "classes take place", event: "classes go on", season: "season" };
  const less = matchMedia("(prefers-reduced-motion: reduce)"); let still = less.matches, today = "2027-02-13", now = null, top = null, back = null;
  const shift = (d, n) => new Date(Date.parse(`${d}T12:00Z`) + n * 864e5).toISOString().slice(0, 10);
  const long = (d) => new Date(`${d}T12:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  const weekly = (d) => { const w = new Date(`${d}T12:00Z`).getUTCDay(), nth = Math.ceil(d.slice(8) / 7); return w === 0 || (w === 6 && (nth === 2 || nth === 4)); };
  const on = (d) => days.filter((e) => e.kind !== "season" && e.first <= d && d <= e.last);
  const shown = (d) => days.filter((e) => e.scene && shift(e.first, -e.before) <= d && d <= shift(e.last, e.after)).sort((a, b) => (a.kind === "season") - (b.kind === "season") || (Boolean(b.start) - Boolean(a.start)) || (Date.parse(a.last) - Date.parse(a.first)) - (Date.parse(b.last) - Date.parse(b.first)));

  $("rooms").innerHTML = [["A101", "Free until 11:00"], ["A102", "In use", 1], ["B204", "Free until 14:30"], ["Library", "62 of 90 seats"]].map(([c, s, u]) => `<div${u ? ' class="in"' : ""}><b>${c}</b>${s}</div>`).join("");
  function play() {
    top?.stop(); back?.stop(); back = null;
    top = D.run($("strip"), { ...now, still }, { rest: say, slow: say });
    $("behind").hidden = !$("also").checked || still;
    if (!$("behind").hidden) back = D.run($("behind"), { ...now, behind: true, quiet: true });
    say();
  }
  function say() { $("move").textContent = top.isMoving() ? "Let it stand still" : "Let it move"; }
  function show(what, words, more) { now = what; $("words").textContent = words; $("more").textContent = more; play(); }
  function pick(d, quiet) {
    today = d; const list = shown(d), first = list[0];
    document.querySelectorAll("#months .on").forEach((b) => b.classList.remove("on")); document.querySelector(`#months [data-d="${d}"]`)?.classList.add("on");
    const off = on(d).find((e) => e.kind === "working") ? "" : on(d).find((e) => ["holiday", "vacation"].includes(e.kind))?.name || (weekly(d) && "weekly day off");
    $("day").textContent = `${long(d)} 2027: ${off ? `no classes, ${off}` : "classes take place"}`;
    const here = days.filter((e) => (e.kind !== "season" && e.first <= d && d <= e.last) || (shift(e.first, -e.before) <= d && d <= shift(e.last, e.after)));
    $("entries").innerHTML = here.map((e) => `<li><span><b>${esc(e.name)}</b>, ${esc(long(e.first))}${e.last !== e.first ? ` to ${esc(long(e.last))}` : ""}${e.start ? `, ${esc(e.start)}, ${esc(e.place)}` : ""} (${KIND[e.kind]})</span><label>Animation <select data-e="${days.indexOf(e)}" aria-label="Animation of ${esc(e.name)}"><option value="">None</option>${Object.entries(D.scenes).map(([k, s]) => `<option value="${k}"${k === e.scene ? " selected" : ""}>${esc(s.label)}</option>`).join("")}</select></label></li>`).join("") || "<li>Nothing in the calendar, so no animation.</li>";
    if (!first) { top?.stop(); back?.stop(); top = back = null; now = { scene: "winter" }; $("words").textContent = "Nothing is shown on this day"; $("more").textContent = ""; $("strip").getContext("2d").clearRect(0, 0, 9999, 9999); $("behind").hidden = true; return; }
    const n = Math.round((Date.parse(first.first) - Date.parse(d)) / 864e5);
    show({ scene: first.scene }, first.kind === "season" ? first.name : first.name, first.kind === "season" ? "" : `${long(first.first)}${first.last !== first.first ? ` to ${long(first.last)}` : ""}${first.start ? `, ${first.start}, ${first.place}` : ""}.${n > 1 ? ` In ${n} days.` : n === 1 ? " Tomorrow." : d <= first.last ? " Today." : ""}`);
    if (!quiet) $("top").scrollIntoView({ behavior: less.matches ? "auto" : "smooth" });
  }
  $("months").innerHTML = MONTHS.map((name, m) => { const lead = (new Date(Date.UTC(2027, m, 1)).getUTCDay() + 6) % 7, count = new Date(Date.UTC(2027, m + 1, 0)).getUTCDate(); const cells = Array(lead).fill("<td></td>");
    for (let n = 1; n <= count; n += 1) { const d = `2027-${String(m + 1).padStart(2, "0")}-${String(n).padStart(2, "0")}`, there = on(d); const c = there.some((e) => e.kind === "working") ? "work" : there.some((e) => ["holiday", "vacation"].includes(e.kind)) ? "off" : weekly(d) ? "rest" : ""; cells.push(`<td><button type="button" data-d="${d}" class="${c}${there.some((e) => e.kind === "event") ? " event" : ""}" title="${esc(there.map((e) => e.name).join(", "))}" aria-label="${esc([long(d), ...there.map((e) => e.name)].join(", "))}">${n}</button></td>`); }
    while (cells.length % 7) cells.push("<td></td>"); const rows = []; for (let i = 0; i < cells.length; i += 7) rows.push(`<tr>${cells.slice(i, i + 7).join("")}</tr>`);
    return `<table><caption>${name}</caption><thead><tr>${WEEK.map((w) => `<th scope="col">${w}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`; }).join("");
  $("months").onclick = (e) => { const d = e.target.dataset.d; if (d) pick(d); };
  $("entries").onchange = (e) => { days[e.target.dataset.e].scene = e.target.value; pick(today); };
  $("move").onclick = () => { if (!top) return; const go = !top.isMoving(); if (go && still) { still = false; play(); return; } for (const p of [top, back]) go ? p?.go() : p?.halt(); say(); };
  $("also").onchange = play;

  $("gallery").innerHTML = [["festival", "Festivals"], ["season", "Seasons"], ["event", "Your own days"]].map(([kind, title]) => `<h3>${title}</h3><div class="all">${Object.entries(D.scenes).filter(([, s]) => s.kind === kind).map(([k, s]) => `<button type="button" data-s="${k}"><canvas data-look="${k}" aria-hidden="true"></canvas><span>${esc(s.label)}</span></button>`).join("")}</div>`).join("");
  const look = new IntersectionObserver((list) => list.forEach(({ isIntersecting, target }) => { if (!isIntersecting) return; look.unobserve(target); const r = target.getBoundingClientRect(); D.still(target, { scene: target.dataset.look }, r.width, r.height); }), { rootMargin: "200px" });
  document.querySelectorAll("[data-look]").forEach((c) => look.observe(c));
  $("gallery").onclick = (e) => { const b = e.target.closest("[data-s]"); if (!b) return; document.querySelectorAll("[data-s]").forEach((x) => x.setAttribute("aria-pressed", x === b)); const s = D.scenes[b.dataset.s].label; show({ scene: b.dataset.s }, s.includes(": ") ? s.split(": ").pop().replace(/^./, (c) => c.toUpperCase()) : s, ""); $("top").scrollIntoView({ behavior: less.matches ? "auto" : "smooth" }); };

  const pictures = []; let mine = null;
  $("shapes").innerHTML = Object.entries(D.shapes).map(([k, label]) => `<label><canvas data-t="${k}" width="80" height="80" aria-hidden="true"></canvas>${esc(label)}<input type="checkbox" value="${k}" id="shape-${k}"${["star", "kite"].includes(k) ? " checked" : ""}></label>`).join("");
  document.querySelectorAll("[data-t]").forEach((c) => D.thing(c, c.dataset.t));
  const fillIn = (id, list) => { $(id).innerHTML = Object.entries(list).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join(""); }; fillIn("ownMove", D.moves); fillIn("ownEdge", D.edges); $("ownEdge").value = "bunting"; $("ownMove").value = "float";
  const inputs = (id, list) => { $(id).innerHTML = list.map((k, n) => `<input type="color" value="${k}" id="${id}${n}" aria-label="Colour ${n + 1}">`).join(""); }; inputs("ownColours", ["#ffb627", "#ff5d8f", "#4ad9d9"]); inputs("ownSky", ["#14203c", "#3a2a5c"]);
  const values = (id) => [...$(id).children].map((i) => i.value);
  const own = () => ({ name: "Own", shapes: [...document.querySelectorAll("#shapes :checked")].map((x) => x.value).slice(0, 6), pictures, colours: values("ownColours"), sky: values("ownSky"), edge: $("ownEdge").value, move: $("ownMove").value, amount: $("ownAmount").value, size: $("ownSize").value });
  async function drawOwn() { const o = own(); await D.loadPictures(o); mine?.stop(); mine = D.run($("ownLook"), { own: o, still: less.matches }); }
  document.querySelector(".made").addEventListener("change", (e) => { if (!["ownFiles", "ownWords"].includes(e.target.id)) drawOwn(); });
  $("ownFiles").onchange = async (e) => { pictures.length = 0; for (const f of [...e.target.files].slice(0, 4)) { try { const i = await createImageBitmap(f), q = Math.min(1, 256 / Math.max(i.width, i.height)); const c = Object.assign(document.createElement("canvas"), { width: Math.max(1, i.width * q), height: Math.max(1, i.height * q) }); c.getContext("2d").drawImage(i, 0, 0, c.width, c.height); pictures.push({ data: c.toDataURL("image/png") }); } catch { /* not a picture */ } } drawOwn(); };
  $("ownShow").onclick = () => { show({ own: own() }, $("ownWords").value, ""); $("top").scrollIntoView({ behavior: less.matches ? "auto" : "smooth" }); };

  setInterval(() => { const s = top?.stats; if (s && s.frames > 10) $("speed").textContent = `This device draws one picture in ${(s.spent / s.frames).toFixed(1)} thousandths of a second; there is time for ${Math.round(1000 / 24)}.${s.level ? " It was slow, so it made the drawing simpler by itself." : ""} After a minute it rests.`; }, 1000);
  pick(today, true); drawOwn();
}
</script>
<script type="module">const h=self.claude?.hot,$=i=>document.getElementById(i),v=e=>/checkbox|radio/.test(e.type)?e.checked:e.value,was={},t={},L=new Promise(r=>addEventListener('DOMContentLoaded',r)).then(()=>document.querySelectorAll('input,textarea,select').forEach(e=>{if(e.id&&!/^[cr]|-o/.test(e.type)&&e.type!=='file')was[e.id]=v(e)}));let n=0;for(const x of['keydown','pointerdown'])addEventListener(x,e=>e.isTrusted&&(n=0),true);addEventListener('input',e=>{t[e.target.id]=1;h?.snapshot(()=>({_:Object.keys(t).filter(i=>i in was&&$(i)).map(i=>[i,was[i],v($(i))]),n:n+1}))},true);h?.ready(async d=>{await L;if((n=d.n|0)<9)d._?.forEach(([i,a,b])=>{const e=$(i),c=e&&v(e);if(e&&was[i]===a&&c!==b)if(b===!!b)e.click();else if(e.value=b,e.value!==b)e.value=c;else for(const x of['input','change'])e.dispatchEvent(new Event(x,{bubbles:true}))})})</script>
</body></html>'''

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    text = page()
    Path(sys.argv[1]).write_text(text, encoding="utf-8")
    print(f"{sys.argv[1]}: {len(text) // 1024} kB")
