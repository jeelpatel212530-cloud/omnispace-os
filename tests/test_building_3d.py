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


def test_the_detailed_view_is_loaded_only_when_somebody_opens_it() -> None:
    page = (PAGES / "index.html").read_text(encoding="utf-8")
    later = re.findall(r'<script type="text/plain" class="for-3d" data-src="/static/([^"?]+)', page)
    assert [Path(f).name.split("-")[0] for f in later] == ["three", "building_shapes.js", "building_furniture.js", "building_light.js", "building_fine.js", "building_pictures.js", "building_3d.js"], "in this order, because each needs the one before"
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
    assert text.count("<script>") == len(later) + 1 == text.count("</script>")


def test_nothing_comes_from_another_place_and_the_page_says_what_is_made_up() -> None:
    for name in ("building_shapes.js", "building_furniture.js", "building_light.js", "building_fine.js", "building_pictures.js", "building_3d.js", "plan_view.js"):
        text = (PAGES / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://|fetch\(|importScripts|\beval\(|new Function", text), name
    assert "Windows, furniture, lamps, pictures, materials and everything around the building are made up" in (PAGES / "plan_view.js").read_text(encoding="utf-8")


def test_the_library_has_all_that_the_view_uses() -> None:
    used = set(re.findall(r"THREE\.([A-Za-z0-9]+)", (PAGES / "building_3d.js").read_text(encoding="utf-8")))
    if not NODE:
        pytest.skip("needs Node")
    library = next((PAGES / "vendor").glob("three-*.min.js"))
    script = f"globalThis.self = globalThis; require('vm').runInThisContext(require('fs').readFileSync({json.dumps(str(library))}, 'utf8')); console.log(Object.keys(vm.runInThisContext('THREE')).join())"
    there = set(subprocess.check_output([NODE, "-e", script], text=True, timeout=30).strip().split(","))
    assert used <= there, f"run scripts/make_three.sh: {used - there} is missing"
