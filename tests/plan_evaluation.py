"""
How well plans are read, with real drawings and a real language model. Not a part of the usual tests: it needs the internet and many minutes.

    LOCAL_LLM_URL=http://127.0.0.1:11434/v1 LOCAL_VISION_MODEL=qwen3-vl:4b-instruct python -m tests.plan_evaluation

The real drawings are free pictures of Wikimedia Commons, read from there and not kept. What is in them was written down by hand from the picture: the boxes are in
pixels of a view of it, good to about a wall. Without LOCAL_VISION_MODEL only the walls are tried.
"""

from __future__ import annotations

import io
import os
import sys
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Tuple

from backend.building_plans import LARGEST_NICHE, BuildingPlans
from backend.local_llm import LocalModel, LocalModelError
from backend.plan_files import read_plan
from backend.plan_geometry import KINDS
from backend.plan_reading import ask_names, ask_rooms, json_in, understood, words_in
from tests import drawings

Room = Tuple[str, str, int, int, int, int]  # name, kind, left, top, right, low

REAL: List[Tuple[str, str, List[List[Room]]]] = [
    ("measured drawing of a dormitory, clean", "First Floor Plan - Storer College, Cook Hall, 252 McDowell Street, Harpers Ferry, Jefferson County, WV HABS WVA,19-HARF,32-E- (sheet 4 of 9).png?width=3000", [[
        ("104 Studio", "classroom", 647, 107, 839, 312), ("106 Office", "office", 377, 331, 548, 422), ("105 Office", "office", 377, 443, 482, 546), ("103 Office", "office", 818, 332, 899, 428),
        ("101 Office", "office", 971, 331, 1071, 440), ("102 Office", "office", 882, 475, 1018, 547), ("Conference room", "seminar_room", 628, 428, 835, 558), ("Bathroom", "washroom", 640, 335, 775, 412),
        ("Bathroom", "washroom", 487, 480, 550, 546), ("Bathroom", "washroom", 1022, 444, 1072, 547), ("Stairs", "stairs", 590, 365, 625, 465), ("Stairs", "stairs", 905, 331, 966, 425)]]),
    ("photo of an old copy of a school, grey and creased", "Floor plan of the first floor of the Deseronto High School, showing two classrooms and the library. (3292304221).jpg", [[
        ("", "classroom", 515, 108, 730, 410), ("", "classroom", 742, 108, 968, 410), ("Library", "library", 652, 490, 812, 648), ("Hats & coats", "storage_room", 592, 475, 642, 567),
        ("Hats & coats", "storage_room", 820, 475, 878, 570), ("", "corridor", 518, 415, 592, 575), ("", "corridor", 878, 420, 955, 580), ("", "corridor", 652, 418, 812, 487),
        ("", "stairs", 478, 420, 516, 560), ("", "stairs", 958, 420, 996, 565)]]),
    ("photo of a sketch by hand with open rooms", "Plan of the Black Community School, Townsville, Australia.jpg", [[
        ("Classroom 1", "classroom", 292, 257, 548, 632), ("Audio Visual Room", "", 548, 257, 660, 385), ("Staff Room", "office", 662, 257, 775, 385), ("Classroom 2", "classroom", 775, 257, 1045, 632),
        ("Office", "office", 548, 495, 660, 632), ("Display Room", "", 660, 480, 775, 632), ("Verandah", "corridor", 257, 219, 1088, 257)]]),
    ("coloured SVG of a house, two floors on one sheet", "Schmidt-Lademann house floor plan.svg", [
        [("Kitchen", "canteen", 352, 390, 461, 480), ("Laundry", "", 462, 390, 549, 478), ("WC", "washroom", 551, 390, 582, 445), ("Bed R.", "hostel_room", 585, 390, 702, 480),
         ("Living R.", "", 138, 522, 346, 662), ("Dining", "canteen", 353, 530, 461, 662), ("Entry", "lobby", 468, 480, 583, 660)],
        [("Sleepout", "", 352, 18, 460, 160), ("Bath R.", "washroom", 462, 18, 549, 107), ("WC", "washroom", 551, 18, 582, 75), ("Bed R.", "hostel_room", 585, 18, 748, 107),
         ("Bed R.", "hostel_room", 585, 125, 702, 292), ("Study", "study_room", 440, 110, 583, 295)]]),
    ("the same house as a picture", "Schmidt-Lademann house floor plan.svg?width=2000", []),
    ("large sheet of a college library, some wings at an angle", "Lagos State College Of Science Tech Nigeria Designed by Michael Olutusen Onafowokan Ground Floor Plan Main Library Drwg 16 017.jpg", []),
    ("page of a book with two floors of flats, photographed with a ruler", "The Kings College. Plan of first floor; Plan of upper floors (NYPL b12647274-465569).jpg?width=3000", []),
    ("map of a school with slanting walls, a faint copy", "L'Amoreaux CI Building Map.jpg", []),
    ("no plan at all: a school from outside", "School architecture; a handy manual for the use of architects and school authorities (1910) (14781767575).jpg", []),
]
KNOWN = "A two-floor academic block with 6 classrooms and 2 laboratories and a library and an office on each floor, stairs and a lift"


def fetched(name: str) -> bytes:
    file, _, query = name.partition("?")
    request = urllib.request.Request(f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(file)}?{query}", headers={"User-Agent": "floor-plan-reading-test/1.0 (automated test)"})
    for wait in (5, 20, 60, 0):
        try:
            with urllib.request.urlopen(request, timeout=90) as answer:  # noqa: S310
                return bytes(answer.read())
        except OSError as problem:
            if not wait:
                raise
            print(f"   once more: {problem}")
            time.sleep(wait)
    return b""


def ask_with(model: LocalModel) -> Any:
    def ask(prompt: Any, content: List[Dict[str, Any]]) -> Tuple[Any, str]:
        began = time.monotonic()
        try:
            said = model.chat([{"role": "system", "content": prompt.text}, {"role": "user", "content": content}])
        except LocalModelError as problem:
            print(f"   {prompt.label}: no answer after {time.monotonic() - began:.0f} s: {problem}")
            return None, ""
        print(f"   {prompt.label}: {time.monotonic() - began:.0f} s, tokens {said['used']}: {said['content'][:700]!r}")
        return json_in(said["content"]), model.model
    return ask


def read(name: str, data: bytes, model: LocalModel, names: bool = True) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """The same steps as BuildingPlans.from_drawing() and read_names(), with everything in between on the screen."""
    began = time.monotonic()
    sheets = read_plan(name, data)
    print(f"   {time.monotonic() - began:.1f} s for the walls: " + ", ".join(f"{len(s['rooms'])} rooms ({len(s['texts'])} words)" for s in sheets))
    plans = [s for s in sheets if len(s["rooms"]) > 1]
    seen: Dict[int, Dict[int, Tuple[str, str]]] = {}
    ask = ask_with(model)
    if not plans and model.is_there:
        boxes, said, _, _ = ask_rooms(sheets[0], ask)
        if len(boxes) > 1:
            plans = [{**sheets[0], "rooms": [[list(b)] for b in boxes], "door": 0.0}]
            seen[id(plans[0])] = said
    if not plans:
        return {}, []
    for sheet in plans:
        if id(sheet) not in seen:
            words = {n: (w, "") for n, w in words_in(sheet).items()}
            missing = [n for n in range(len(sheet["rooms"])) if not understood(words.get(n, ("", ""))[0]).kind]
            if names and model.is_there and missing:
                words |= ask_names(sheet, missing[:36], ask)[0]
            seen[id(sheet)] = words
    layout, _, _, notes = BuildingPlans._layout_of(plans, seen, 0.0)
    if names and model.is_there:  # as read_names() does: small, and the model saw nothing there
        for number in range(1, len(plans) + 1):
            here = [p for p in layout["parts"] if p["floor"] == number and p["kind"] in KINDS]
            most = min(LARGEST_NICHE, 0.2 * sorted(p["w"] * p["d"] for p in here)[len(here) // 2]) if here else 0
            layout["parts"] = [p for p in layout["parts"] if p not in here or p["w"] * p["d"] > most or "kind" not in p.get("unsure", ())]
    for note in notes:
        print(f"   note: {note['text']}")
    return layout, plans


def shown(layout: Dict[str, Any]) -> None:
    for floor in range(1, layout["floors"] + 1):
        parts = drawings.truth(layout, floor)
        width, depth = max(p["x"] + p["w"] for p in parts), max(p["y"] + p["d"] for p in parts)
        print(f"   floor {floor}: {len(parts)} parts, {width:.1f} x {depth:.1f} m")
        for p in sorted(parts, key=lambda p: (round(p["y"]), p["x"]))[:70]:
            print(f"      {p['x']:6.1f} {p['y']:6.1f} {p['w']:5.1f} x {p['d']:5.1f}  {p['kind']:<14} {p['code']:<8} {p['name'][:50]}{'  (guessed: ' + ', '.join(p['unsure']) + ')' if p.get('unsure') else ''}")


def score(there: List[Dict[str, Any]], found: List[Dict[str, Any]]) -> Dict[str, int]:
    """Where, and what for those that are at the right place."""
    result = drawings.compared(there, found, 0.5)
    kinds = [(there[a], found[b]) for a, b in result["pairs"]]
    # What was only guessed does not count as read, also when the guess is right.
    named = [(a, b) for a, b in kinds if a["name"]]
    known = [(a, b) for a, b in kinds if a["kind"]]

    def plain(p: Dict[str, Any]) -> str:
        return "".join(c for c in f"{p['code']}{p['name']}".lower() if c.isalnum())

    return {"rooms": len(there), "at the right place": result["right"], "found in all": result["found"], "right kind": sum(a["kind"] == b["kind"] and "kind" not in b.get("unsure", ()) for a, b in known), "wrong kind": sum(a["kind"] != b["kind"] and "kind" not in b.get("unsure", ()) for a, b in known),
            "of": len(known), "right words": sum(plain(a) in plain(b) and not (a["code"] and "code" in b.get("unsure", ())) for a, b in named), "of these": len(named)}


def main() -> None:
    model = LocalModel.that_sees()
    model.seconds = 900
    print(f"Model that sees: {model.model or 'none'}")
    only = sys.argv[1:]
    total: List[Tuple[str, Dict[str, int]]] = []
    for n, (what, file, floors) in enumerate(REAL):
        if only and str(n) not in only:
            continue
        print(f"\n## {n}. {what}\n   {file}", flush=True)
        try:
            data = fetched(file)
            name = "picture.png" if "?width" in file and ".svg" in file else file.partition("?")[0]
            layout, _ = read(name, data, model, names=bool(floors) or n == 4)
        except (ValueError, OSError) as problem:
            print(f"   not read: {problem}")
            layout = {}
        if not layout:
            total += [(what, {"rooms": len(rooms)}) for rooms in floors]
            continue
        shown(layout)
        for floor, rooms in enumerate(floors, 1):
            there = [{"name": name, "kind": kind, "code": "", "x": a, "y": b, "w": c - a, "d": d - b} for name, kind, a, b, c, d in rooms]
            total.append((what if len(floors) == 1 else f"{what}, floor {floor}", score(there, drawings.truth(layout, floor)) if floor <= layout["floors"] else {"rooms": len(there)}))
        sys.stdout.flush()
    if not only or "drawn" in only:
        there = drawings.plan(KNOWN)
        for what, picture in (("drawn, clean", drawings.draw(there)), ("drawn, scanned", drawings.scanned(drawings.draw(there, walls="double"))), ("drawn, photographed", drawings.photographed(drawings.draw(there))),
                              ("drawn, poor photo", drawings.photographed(drawings.draw(there), poor=True))):
            print(f"\n## {what}", flush=True)
            out = io.BytesIO()
            picture.save(out, "JPEG", quality=80)
            layout, _ = read("drawn.jpg", out.getvalue(), model)
            if layout:
                shown(layout)
                total.append((what, score(drawings.truth(there), drawings.truth(layout))))
    print("\n## Together")
    for what, one in total:
        print(f"   {what}: " + ", ".join(f"{k} {v}" for k, v in one.items()))


if __name__ == "__main__":
    os.environ.setdefault("JWT_SECRET", "only-for-this-test-0123456789abcdef")
    main()
