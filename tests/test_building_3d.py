"""
The detailed 3D view of a building: what it makes of a plan, without a browser (frontend/building_shapes.js, building_furniture.js), and that it is
loaded only when somebody opens it. How it looks and how fast it is: tests/e2e/test_detailed_3d.py.
"""

from __future__ import annotations

import json
import random
import re
import runpy
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import pytest

from backend.interiors import catalogue, checked
from backend.plan_geometry import KINDS, change, generate, problems
from backend.plan_words import complete, read_words
from backend.way_inside import NoWay, route

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "frontend"
NODE = shutil.which("node")

WORDS = {
    "academic": "A three-floor academic building with 4 classrooms for 50 on each floor, 2 computer labs, 2 chemistry labs, a library for 80, a lecture hall for 120, 3 offices, a meeting room, a canteen for 80, a seminar room, two staircases, a lift and three entrances",
    "hostel": "A four-floor building with 12 hostel rooms on each floor, 2 guest rooms, a study room, a gym, a canteen for 60, two staircases, a lift",
    "halls": "A one-floor building with an auditorium for 300, a sports hall, a store room, a server room, an electrical room, an exam hall for 150, 2 offices",
}


def _plan(text: str) -> Dict[str, Any]:
    return generate(complete(read_words(text)[0])[0])


def _with_ways(name: str, layout: Dict[str, Any]) -> Dict[str, Any]:
    ways: List[Dict[str, Any]] = []
    for room in [p for p in layout["parts"] if p["kind"] in KINDS][::4]:
        try:
            ways += route(layout, "", room["id"])["lines"]
        except NoWay:
            pass
    return {"name": name, "layout": layout, "ways": ways}


def _checked(plans: List[Dict[str, Any]]) -> Dict[str, Any]:
    done = subprocess.run([str(NODE), str(ROOT / "tests" / "building_3d_check.cjs")], input=json.dumps(plans), capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    answer: Dict[str, Any] = json.loads(done.stdout)
    assert not answer["mistakes"], "\n".join(answer["mistakes"])
    return answer["counts"]


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_every_kind_of_room_is_furnished_and_nothing_stands_in_a_door() -> None:
    counts = _checked([_with_ways(name, _plan(text)) for name, text in WORDS.items()])
    assert counts["windows"] > 100 and counts["ways"] > 10
    assert counts["seats"] >= counts["wanted"] * 0.95, counts  # the plan says how many seats, and that many are drawn, if they fit
    for thing in ("desk_for_two", "computer_desk", "lab_bench", "shelf", "lecture_seat", "cinema_seat", "exam_desk", "bed", "double_bed", "office_desk", "canteen_table", "counter", "round_table", "treadmill", "basket",
                  "store_shelf", "server_rack", "electric_box", "toilet", "basin", "reception"):
        assert counts["things"].get(thing), f"no {thing} anywhere"


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_a_house_with_open_sides_and_a_verandah() -> None:
    """Read from a drawing: the living room goes around a corner and is open to the kitchen, and one comes in over the verandah. There is no wall and no door where the drawing has none."""
    def part(name: str, kind: str, x: float, y: float, w: float, d: float, *doors: Dict[str, Any], **more: Any) -> Dict[str, Any]:
        return {"id": name, "floor": 1, "kind": kind, "name": name, "code": "" if kind == "corridor" else name, "seats": 0 if kind == "corridor" else 2, "x": x, "y": y, "w": w, "d": d, "doors": list(doors), **more}

    house = {"floors": 1, "storey": 3.6, "as_built": True, "parts": [
        part("Living room", "study_room", 4, 3.6, 8, 3.9, {"side": "N", "at": 0.0, "w": 4.2, "drawn": True, "open": True}, {"side": "S", "at": 2.0, "w": 1.0, "drawn": True}),
        part("Living room, other part", "corridor", 4, 0, 4.2, 3.6, rest="study_room"), part("Kitchen", "canteen", 8.2, 0, 3.8, 3.6, {"side": "W", "at": 0.3, "w": 3.0, "drawn": True, "open": True}),
        part("Bedroom", "hostel_room", 0, 0, 4, 7.5, {"side": "E", "at": 2.0, "w": 0.9, "drawn": True}),
        part("Verandah", "corridor", 3.5, 7.5, 5, 1.6, {"side": "S", "at": 1.6, "w": 1.8, "out": True}, air=True)]}
    ways = [{"floor": 1, "points": [[6.5, 9.5], [6.5, 8.5], [6.5, 4.5], [6.5, 1.5], [10, 1.5]]}]  # from the verandah into the kitchen, through one door only
    counts = _checked([{"name": "house", "layout": house, "ways": ways}])
    assert counts["doors"] == 5 and counts["windows"] > 6


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_plans_by_chance() -> None:
    """Also plans that somebody has moved about by hand, with gaps and rooms at odd places."""
    chance = random.Random(29)
    plans = []
    for n in range(60):
        rooms = [{"kind": chance.choice(list(KINDS)), "count": chance.randint(1, 5), "seats": chance.choice([2, 20, 45, 90, 160]), "on": chance.choice(["each", None, [1]]), "near": ""} for _ in range(chance.randint(1, 5))]
        layout = generate({"floors": chance.randint(1, 4), "capacity": 0, "stairs": chance.randint(1, 3), "lifts": chance.randint(0, 2), "entrances": chance.randint(1, 4), "washrooms": chance.random() < 0.7,
                           "accessible": False, "storey": chance.choice([3.0, 3.6, 4.5]), "rooms": rooms})
        if n % 3 == 0:
            for part in chance.sample(layout["parts"], min(3, len(layout["parts"]))):
                try:
                    moved = change(layout, [{"do": "place", "id": part["id"], "x": part["x"] + chance.choice([-0.5, 0.3, 4]), "y": part["y"] + chance.choice([0, 0.2, 6]), "w": part["w"], "d": part["d"]}])
                except ValueError:
                    continue
                if not any("overlap" in p["text"] for p in problems(moved)):
                    layout = moved
        plans.append(_with_ways(f"plan {n}", layout))
    assert _checked(plans)["plans"] == 60


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_it_stays_sharp_and_smooth() -> None:
    """One slow moment never makes the picture coarse for good, a slow device goes down only as far as it has to, and the surfaces have no seams (tests/building_sharp_check.cjs)."""
    done = subprocess.run([str(NODE), str(ROOT / "tests" / "building_sharp_check.cjs")], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout)["mistakes"] == []


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_somebody_walks_and_uses_things() -> None:
    """Every room can be walked to, never through a wall; doors, the lift, the rules of an institution and the editor work. On plans by chance, without a browser (tests/building_play_check.cjs)."""
    chance = random.Random(7)
    plans = [{"name": key, "layout": building} for key, building in ((key, runpy.run_path(str(ROOT / "scripts" / "make_3d_tryout.py"))["building"](*what)) for key, what in runpy.run_path(str(ROOT / "scripts" / "make_3d_tryout.py"))["BUILDINGS"].items())]
    for n in range(12):
        rooms = [{"kind": chance.choice(list(KINDS)), "count": chance.randint(1, 4), "seats": chance.choice([2, 20, 45, 90]), "on": chance.choice(["each", None, [1]]), "near": ""} for _ in range(chance.randint(1, 5))]
        plans.append({"name": f"plan {n}", "layout": generate({"floors": chance.randint(1, 4), "capacity": 0, "stairs": chance.randint(1, 3), "lifts": chance.randint(0, 2), "entrances": chance.randint(1, 3), "washrooms": True, "accessible": False, "storey": 3.6, "rooms": rooms})})
    maker = runpy.run_path(str(ROOT / "scripts" / "make_3d_tryout.py"))
    plans[0]["own"] = maker["own"](plans[0]["layout"])
    given = json.dumps({"plans": plans, "lists": catalogue()})
    done = subprocess.run([NODE, str(ROOT / "tests" / "building_play_check.cjs")], input=given, capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr[-2000:]
    said = json.loads(done.stdout)
    assert said["mistakes"] == []
    assert said["counts"]["rooms"] > 100 and said["counts"]["lifts"] and said["counts"]["steps"] > 1000, said["counts"]
    saved = said["saved"]  # what the editor made: every thing, every event and every action that it offers. The server takes it as it is
    files = {n: {"file_id": n, "kind": k, "name": n} for n, k in (("river", "picture"), ("welcome", "video"), ("bell", "sound"), ("open-day", "picture"), ("quad", "picture"))}
    files |= {str(f): {"file_id": str(f), "kind": "picture", "name": str(f)} for item in saved["items"] for f in [item.get("file"), item.get("poster"), *item.get("files", [])] if f and f not in files}
    kept = checked(saved, files)
    assert said["counts"]["used"] > 35 and said["counts"]["changed"] > 200, said["counts"]  # every kind of part, every control
    assert checked({"looks": said["looks"]}, {})["looks"] == said["looks"]
    assert [i["id"] for i in kept["items"]] == [i["id"] for i in saved["items"]] and kept["rooms"] == saved["rooms"]
    for before, after in zip(saved["rules"], kept["rules"], strict=True):
        assert after["when"] == before["when"] and [a["do"] for a in after["then"]] == [a["do"] for a in before["then"]]


def test_the_detailed_view_is_loaded_only_when_somebody_opens_it() -> None:
    page = (PAGES / "index.html").read_text(encoding="utf-8")
    later = re.findall(r'<script type="text/plain" class="for-3d" data-src="/static/([^"?]+)', page)
    assert [Path(f).name.split("-")[0] for f in later] == ["three", "building_shapes.js", "building_furniture.js", "building_light.js", "building_fine.js", "building_looks.js", "building_surfaces.js", "building_pictures.js", "building_sharp.js", "building_walk.js", "building_live.js", "building_inside.js", "building_own.js", "building_3d.js", "building_rules.js", "building_play.js", "building_parts.js", "building_editor.js"], "in this order, because each needs the one before"
    for file in later:
        assert (PAGES / file).exists(), file
        assert f'<script src="/static/{file}' not in page
    assert "building_3d" not in re.sub(r"//[^\n]*", "", (PAGES / "sw.js").read_text(encoding="utf-8")), "half a megabyte that most people never need"
    library = PAGES / later[0]
    assert "MIT License" in library.read_text(encoding="utf-8")[:300] and (PAGES / "vendor" / "three.LICENSE.txt").exists()


def test_the_file_to_try_it_has_the_same_scripts_as_the_page() -> None:
    maker = runpy.run_path(str(ROOT / "scripts" / "make_3d_tryout.py"))
    later = re.findall(r'class="for-3d" data-src="/static/([^"?]+)', (PAGES / "index.html").read_text(encoding="utf-8"))
    assert [re.sub(r"three-[\d.]+min", "three-*.min", f) for f in later] == maker["SCRIPTS"]
    text = maker["page"]()
    assert "/*SCRIPTS*/" not in text and "/*DATA*/" not in text and "Science Block" in text
    assert text.count("<script>") == len(later) + 2 == text.count("</script>")  # the pictures of the invented university, and the page itself


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_the_file_to_try_starts(tmp_path: Path) -> None:
    file = tmp_path / "try.html"
    file.write_text(runpy.run_path(str(ROOT / "scripts" / "make_3d_tryout.py"))["page"](), encoding="utf-8")
    done = subprocess.run([str(NODE), str(ROOT / "tests" / "tryout_page_check.cjs"), str(file)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]
    said = json.loads(done.stdout)
    assert said["says"].startswith("This browser cannot draw it") and said["files"]


def test_nothing_comes_from_another_place_and_the_page_says_what_is_made_up() -> None:
    for name in ("building_shapes.js", "building_furniture.js", "building_light.js", "building_fine.js", "building_looks.js", "building_surfaces.js", "building_pictures.js", "building_sharp.js", "building_walk.js", "building_live.js", "building_inside.js", "building_own.js", "building_3d.js", "building_rules.js", "building_play.js", "building_parts.js", "building_editor.js", "plan_view.js"):
        text = (PAGES / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://\w|fetch\(|importScripts|\beval\(|new Function", text), name
    assert "Windows, furniture, lamps, pictures, materials and everything around the building are made up" in (PAGES / "plan_view.js").read_text(encoding="utf-8")


def test_the_library_has_all_that_the_view_uses() -> None:
    used = set(re.findall(r"THREE\.([A-Za-z0-9]+)", "".join((PAGES / name).read_text(encoding="utf-8") for name in ("building_3d.js", "building_own.js", "building_inside.js"))))
    if not NODE:
        pytest.skip("needs Node")
    library = next((PAGES / "vendor").glob("three-*.min.js"))
    script = f"globalThis.self = globalThis; require('vm').runInThisContext(require('fs').readFileSync({json.dumps(str(library))}, 'utf8')); console.log(Object.keys(vm.runInThisContext('THREE')).join())"
    there = set(subprocess.check_output([NODE, "-e", script], text=True, timeout=30).strip().split(","))
    assert used <= there, f"run scripts/make_three.sh: {used - there} is missing"


def test_the_parts_of_the_view_know_what_they_ask_of_each_other() -> None:
    """A name that one file uses and another does not have is only noticed when somebody presses just that; so it is looked for here."""
    names = [Path(f).name for f in re.findall(r'class="for-3d" data-src="/static/([^"?]+)', (PAGES / "index.html").read_text(encoding="utf-8")) if "three" not in f]
    texts = {name: re.sub(r"//[^\n]*|/\*.*?\*/", "", (PAGES / name).read_text(encoding="utf-8"), flags=re.S) for name in names}
    has = {"own": "building_own.js", "live": "building_inside.js", "scene": "building_3d.js", "pace": "building_sharp.js"}
    for what, there in has.items():
        askers = {"own": ("building_3d.js",), "live": ("building_3d.js", "building_play.js", "building_editor.js", "building_parts.js"), "scene": ("building_inside.js",), "pace": ("building_3d.js",)}[what]
        for name in askers:
            for asked in sorted(set(re.findall(rf"(?<![\w.]){what}\??\.(\w+)\??\.?\(", texts[name]))):
                assert re.search(rf"(?:[{{,]\s*(?:async\s+)?|\n\s*){asked}\s*(?:[:,(]|\s\}})", texts[there]), f"{name} asks {what} for {asked}, which {there} does not have"
    if not NODE:
        pytest.skip("needs Node")
    used = sorted({(module, asked) for text in texts.values() for module, asked in re.findall(r"\b(building[A-Z3]\w*)\.(\w+)", text)})
    load = "".join(f"vm.runInThisContext(fs.readFileSync({json.dumps(str(PAGES / name))}, 'utf8'));" for name in names)
    script = f"const fs = require('fs'), vm = require('vm'); globalThis.window = globalThis; {load} console.log(JSON.stringify({json.dumps(used)}.filter(([m, n]) => vm.runInThisContext(m)[n] === undefined)))"
    assert json.loads(subprocess.check_output([NODE, "-e", script], text=True, timeout=30)) == []
