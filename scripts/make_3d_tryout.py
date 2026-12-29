#!/usr/bin/env python3
"""
Makes one file with the detailed 3D view and three invented buildings in it. It opens with a double click, without a server and without the
internet: to try the view on a phone or computer before anybody needs an account.

    python scripts/make_3d_tryout.py try_the_3d_view.html
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.plan_geometry import generate, outline  # noqa: E402 - from this folder
from backend.plan_words import complete, read_words  # noqa: E402
from backend.way_inside import NoWay, route  # noqa: E402

BUILDINGS = {
    "campus": ("Science Block", "A three-floor academic building with 4 classrooms for 50 on each floor, 2 computer labs, 2 chemistry labs, a library for 80, a lecture hall for 120, 3 offices, a meeting room, a canteen for 80, a seminar room, two staircases, a lift and three entrances"),
    "hostel": ("River Hostel", "A four-floor building with 12 hostel rooms on each floor, 2 guest rooms, a study room, a gym, a canteen for 60, two staircases, a lift"),
    "hall": ("Hall Block", "A one-floor building with an auditorium for 300, a sports hall, a store room, a server room, an electrical room, an exam hall for 150, 2 offices"),
}


def building(title: str, words: str) -> Dict[str, Any]:
    layout = generate(complete(read_words(words)[0])[0])
    wide, deep = outline(layout)
    ways = {}
    for part in layout["parts"]:
        if part["code"]:
            try:
                ways[part["id"]] = route(layout, "in:1", part["id"])["lines"]
            except NoWay:
                pass
    return {"title": title, "storey": layout["storey"], "floors": layout["floors"], "size": {"w": wide, "d": deep}, "parts": layout["parts"], "ways": ways}


def page() -> str:
    scripts = "".join("<script>" + next((ROOT / "frontend").glob(name)).read_text(encoding="utf-8").replace("</script", "<\\/script") + "</script>" for name in SCRIPTS)
    data = json.dumps({key: building(*what) for key, what in BUILDINGS.items()}, separators=(",", ":")).replace("</", "<\\/")
    return PAGE.replace("/*SCRIPTS*/", scripts, 1).replace("/*DATA*/", data, 1)


SCRIPTS = ["vendor/three-*.min.js", "building_shapes.js", "building_furniture.js", "building_light.js", "building_fine.js", "building_pictures.js", "building_3d.js"]  # as class="for-3d" in index.html
PAGE = r'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>OmniSpace, detailed 3D view, to try</title>
<style>:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;height:100dvh;display:flex;flex-direction:column;background:#0b1120;color:#e5e7eb;font:15px system-ui,sans-serif}
.bar{display:flex;flex-wrap:wrap;gap:6px;padding:8px}button,select{min-height:40px;padding:6px 12px;background:#17213a;color:#e5e7eb;border:1px solid #35507f;border-radius:9px;font:inherit}button[aria-pressed=true]{background:#2563eb}
.stage{position:relative;flex:1;min-height:0}canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none}.names{pointer-events:none}p{margin:0;padding:6px 10px;color:#a8b3c7;font-size:13px}</style></head><body>
<div class="bar"><select id="which" aria-label="Building"></select><span id="floors"></span><button id="inside">Stand inside</button><button data-m="left" aria-label="Turn left">⟲</button><button data-m="right" aria-label="Turn right">⟳</button><button data-m="closer" aria-label="Closer">+</button><button data-m="further" aria-label="Further away">−</button><select id="level" aria-label="Detail"><option value="">Detail: by itself</option><option value="0">Best</option><option value="1">Good</option><option value="2">Fast</option><option value="3">Fastest</option></select></div>
<div class="stage" id="stage"></div>
<p id="says"></p><p id="speed">Turn the building to see how fast this device draws it.</p>
/*SCRIPTS*/
<script>
const all = /*DATA*/; const $ = (id) => document.getElementById(id);
let key = "campus", floor = 1, outside = true, chosen = "", view = null;
for (const [k, b] of Object.entries(all)) $("which").add(new Option(`${b.title}, ${b.floors} floor${b.floors > 1 ? "s" : ""}`, k));
const b = () => all[key];
const scene = () => ({ parts: b().parts, storey: b().storey, floors: b().floors, size: b().size, title: b().title, floor, outside, chosen, lines: outside ? [] : b().ways[chosen] || [] });
function say(where) { const p = b().parts.find((q) => q.id === chosen); $("says").textContent = where ? `You are in ${where}. Drag to look around, press on the floor to walk there.` : `${p ? `${p.code || p.name}, ${p.name}. ` : "Press a room. "}Rooms, doors and stairs are from the plan. Windows, furniture and surroundings are made up. The buildings are invented.`; }
function start() {
  view?.dispose(); $("stage").innerHTML = '<canvas id="a" tabindex="0"></canvas><canvas id="n" class="names"></canvas>';
  const level = $("level").value;
  view = building3d.solid($("a"), $("n"), scene, (hit) => { if (hit) { outside = false; floor = hit.floor; } chosen = hit?.id || ""; draw(); view.toPart(hit); }, ({ where, slow }) => { if (where !== undefined) say(where); if (slow) $("speed").textContent = "This device is slow with it. In OmniSpace the simple view would come now."; }, level ? { level: Number(level), fixed: true } : {});
  draw();
}
function draw() {
  $("floors").innerHTML = `<button data-f="0" aria-pressed="${outside}">From outside</button> ` + Array.from({ length: b().floors }, (_, n) => `<button data-f="${n + 1}" aria-pressed="${!outside && floor === n + 1}">Floor ${n + 1}</button>`).join(" ");
  view.draw(); $("inside").textContent = view.isInside() ? "Step back out" : "Stand inside";
}
$("floors").onclick = (e) => { const f = e.target.dataset.f; if (f === undefined) return; if (view.isInside()) view.stand(null); outside = f === "0"; if (!outside) floor = Number(f); draw(); };
$("inside").onclick = () => { if (view.isInside()) view.stand(null); else { outside = false; const here = b().parts.filter((p) => p.floor === floor); view.stand(here.find((p) => p.id === chosen && !["stairs", "lift"].includes(p.kind)) || here.find((p) => p.kind === "corridor")); } draw(); };
document.querySelectorAll("[data-m]").forEach((x) => { x.onclick = () => view.move(x.dataset.m); });
$("which").onchange = () => { key = $("which").value; floor = 1; outside = true; chosen = ""; start(); };
$("level").onchange = start;
addEventListener("resize", () => view.draw());
let last = 0, times = [], calls = 0;
(function tick(t) { requestAnimationFrame(tick); const s = view?.stats; if (!s) return; const n = JSON.stringify(view.look); if (n !== tick.was) { if (last) times.push(t - last); last = t; tick.was = n; } else last = 0; if (times.length > 20) { times.sort((x, y) => x - y); const ms = times[10]; $("speed").textContent = `${Math.round(1000 / ms)} pictures a second while it turns, ${s.triangles.toLocaleString("en")} triangles, detail ${["best", "good", "fast", "fastest"][s.level]}, made ready in ${Math.round(s.built)} ms. ${s.chip}`; times = []; } })(0);
if (building3d.possible()) start(); else $("says").textContent = "This browser cannot draw it. OmniSpace would show its simple view here.";
</script></body></html>'''

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    text = page()
    Path(sys.argv[1]).write_text(text, encoding="utf-8")
    print(f"{sys.argv[1]}: {len(text) // 1024} kB")
