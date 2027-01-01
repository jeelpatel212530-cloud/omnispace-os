#!/usr/bin/env python3
"""
Makes one file with the detailed 3D view and three invented buildings in it, one of them with the logo, pictures, a video and the rules of an
invented university. It opens with a double click, without a server and without the
internet: to try the view on a phone or computer before anybody needs an account.

    python scripts/make_3d_tryout.py try_the_3d_view.html
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.interiors import catalogue  # noqa: E402
from backend.plan_geometry import generate, outline  # noqa: E402 - from this folder
from backend.plan_words import complete, read_words  # noqa: E402
from backend.way_inside import NoWay, route  # noqa: E402

HERE = ROOT / "scripts" / "tryout_3d"
SCRIPTS = ["vendor/three-*.min.js", "building_shapes.js", "building_furniture.js", "building_light.js", "building_fine.js", "building_looks.js", "building_surfaces.js", "building_pictures.js", "building_sharp.js", "building_walk.js", "building_live.js",
           "building_inside.js", "building_own.js", "building_3d.js", "building_rules.js", "building_play.js", "building_parts.js", "building_editor.js"]  # as class="for-3d" in index.html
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


def own(layout: Dict[str, Any]) -> Dict[str, Any]:
    """What the invented university has put into this building. "@library" stands for the id of the library in the plan."""
    parts = layout["parts"]
    ids = {f"@{p['kind']}": p["id"] for p in reversed(parts)}
    ids.update({f"@{p['kind']}{p['floor']}": p["id"] for p in reversed(parts)})
    text = (HERE / "blue_kestrel.json").read_text(encoding="utf-8")
    for name in sorted(ids, key=len, reverse=True):
        text = text.replace(f'"{name}"', json.dumps(ids[name]))
        text = text.replace(f':{name}"', f':{ids[name]}"')  # "room:@library"
    return dict(json.loads(text))


def page() -> str:
    def safe(text: str) -> str:
        return text.replace("</", "<\\/")

    scripts = [next((ROOT / "frontend").glob(name)) for name in SCRIPTS] + [HERE / "art.js"]
    buildings = {key: building(*what) for key, what in BUILDINGS.items()}
    buildings["campus"]["own"] = own(buildings["campus"])
    fill = {
        "STYLE": (ROOT / "frontend" / "building_play.css").read_text(encoding="utf-8"),
        "SCRIPTS": "".join(f"<script>{safe(path.read_text(encoding='utf-8'))}</script>" for path in scripts),
        "DATA": safe(json.dumps(buildings, separators=(",", ":"))),
        "LISTS": safe(json.dumps(catalogue())),
        "FILES": json.dumps({"welcome": base64.b64encode((HERE / "welcome.mp4").read_bytes()).decode()}),
    }
    text = (HERE / "page.html").read_text(encoding="utf-8")
    for name, value in fill.items():
        text = text.replace(f"/*{name}*/", value, 1)
    return text


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    text = page()
    Path(sys.argv[1]).write_text(text, encoding="utf-8")
    print(f"{sys.argv[1]}: {len(text) // 1024} kB")
