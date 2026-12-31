#!/usr/bin/env python3
"""
Makes the examples that the model which reads floor plans learns from. No model is needed for it: a program draws a building of its own, writes a
number, a name, a size or seats into each room, and makes a scan or a photo of the drawing, also bad ones. The app itself then finds the walls and
cuts out the rooms, as it does with a plan that somebody sends. So the picture is the one that the model gets in the app, and the program knows every word in it.

    python -m training.plan_examples folder [--sheets 400] [--seed 1] [--exam]

--exam: other names, codes and seeds than those of the training, for the comparison. No real plan is in either.
"""

from __future__ import annotations

import argparse
import base64
import json
import multiprocessing
import random
import re
import string
from functools import partial
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# (kind, what is written in such a room). The second list is for the exam only
NAMES: Tuple[Dict[str, Tuple[str, ...]], Dict[str, Tuple[str, ...]]] = ({
    "classroom": ("Class Room", "Classroom", "Lecture Room", "Tutorial Room", "Class Room 3", "Drawing Hall", "Smart Classroom", "Studio 2"), "wet_lab": ("Physics Lab", "Chemistry Laboratory", "Biology Lab", "Soil Testing Lab", "Material Lab", "Electronics Lab"),
    "computer_lab": ("Computer Lab", "Language Lab", "Computer Centre", "IT Lab", "Computer Lab 2"), "seminar_room": ("Seminar Room", "Conference Room", "Meeting Room"), "library": ("Library", "Reading Room", "Book Stacks"),
    "boardroom": ("Board Room", "Boardroom"), "office": ("Office", "Principal", "Dean's Office", "Staff Room", "Accounts Office", "HOD Cabin", "Exam Cell", "Faculty Room 4", "Reception Office"), "storage_room": ("Store", "Store Room", "Record Room", "Chemical Store"),
    "washroom": ("Toilet", "Gents Toilet", "Ladies Toilet", "W.C.", "Boys Toilet"), "canteen": ("Canteen", "Kitchen", "Pantry", "Dining Hall"), "server_room": ("Server Room", "Network Room"), "electrical_room": ("Electrical Room", "Panel Room", "UPS Room"),
}, {
    "classroom": ("Theory Room", "Class 7B", "Teaching Room", "Lecture Room West"), "wet_lab": ("Zoology Laboratory", "Hydraulics Lab", "Botany Lab", "Robotics Lab"), "computer_lab": ("Software Lab", "Programming Lab"),
    "seminar_room": ("Conference Hall", "Discussion Room"), "library": ("Main Library", "Periodicals", "Digital Library"), "boardroom": ("Trustees Board Room",), "office": ("Registrar", "Director", "Clerks", "Placement Cell", "Warden's Office", "Dr. Iyer"),
    "storage_room": ("Sports Store", "Cleaner's Closet", "Archive"), "washroom": ("Staff Toilet", "Girls Toilet", "Washroom"), "canteen": ("Tea Room", "Mess Hall", "Snack Bar"), "server_room": ("Data Centre",), "electrical_room": ("Transformer Room", "Generator"),
})
WAYS = {"stairs": ("Stairs", "Staircase", "UP", "Stair 1", "DN"), "lift": ("Lift", "LIFT", "Lift 2", "Elevator")}
FONTS = (("LiberationSans-Regular", "LiberationSans-Bold", "LiberationMono-Regular", "LiberationSerif-Regular"), ("DejaVuSans", "LiberationSans-Italic", "Carlito-Regular"))
READABLE = 9.0  # pixels; smaller letters of a bad photo can only be guessed, and guessing must not be learned


def _codes(luck: random.Random, exam: bool) -> Any:
    start, n = luck.randrange(1, 9), luck.randrange(1, 30)
    letter = luck.choice(string.ascii_uppercase if not exam else "GKNTW")
    pattern = luck.choice(("{s}{n:02d}", "{l}{s}{n:02d}", "{l}-{s}{n:02d}", "{l}{l2}-{n:02d}", "{s}{n:02d}{e}") if not exam else ("{l}.{s}{n:02d}", "{l}{l2}{s}{n:02d}", "{s}-{n:02d}", "{l}{s}{n:02d}"))
    second = luck.choice("BCHLRS")

    def code(k: int) -> str:
        return pattern.format(s=start, n=n + k, l=letter, l2=second, e=luck.choice(("", "", "A", "B")))
    return code


def _font(luck: random.Random, exam: bool) -> str:
    there = [str(f) for name in FONTS[exam] for f in sorted(Path("/usr/share/fonts").rglob(f"{name}.ttf"))[:1]]
    return luck.choice(["sans", *there])


def _layout(luck: random.Random, exam: bool) -> Dict[str, Any]:
    from tests import drawings
    wishes = [f"{luck.randint(3, 7)} classrooms"]
    wishes += luck.sample([f"{luck.randint(1, 3)} laboratories", "a library", f"{luck.randint(1, 4)} offices", "a seminar room", "a canteen", "a computer lab"], luck.randint(2, 4))
    layout = drawings.plan(f"A two-floor academic block with {', '.join(wishes[:-1])} and {wishes[-1]} on each floor, stairs and a lift")
    code, names = _codes(luck, exam), NAMES[exam]
    for k, part in enumerate(p for p in layout["parts"] if p["kind"] in names or p.get("code")):
        kind = luck.choice(sorted(names)) if luck.random() < 0.5 else part["kind"]
        if kind not in names:
            continue
        part.update(kind=kind, name=luck.choice(names[kind]), code=code(k) if luck.random() < 0.8 else "")
        if luck.random() < 0.15:
            part["name"] += f"\n{luck.randrange(8, 180)} seats"
        elif luck.random() < 0.1:
            part["name"] = part["name"].upper()
    for part in layout["parts"]:
        if part["kind"] in WAYS:
            part["name"] = luck.choice(WAYS[part["kind"]])
    return layout


def _written(part: Dict[str, Any], sizes: bool) -> str:
    """What drawings.draw writes into a room."""
    from backend.plan_geometry import KINDS, SHAFTS
    if part["kind"] not in KINDS and part["kind"] not in SHAFTS:
        return ""
    text = f"{part['code']}\n{part['name']}" if part.get("code") else part["name"]
    return text + (f"\n{part['w']:.1f} x {part['d']:.1f} m" if sizes else "")


def _made_worse(picture: Any, how: str, luck: random.Random) -> Any:
    from tests import drawings
    seed = luck.randrange(10_000)
    if how == "scan":
        return drawings.scanned(picture, luck.uniform(-2.5, 2.5), seed)
    if how in ("photo", "poor photo"):
        return drawings.photographed(picture, seed, poor=how == "poor photo")
    return picture


HOW = (("clean", "scan", "photo", "poor photo", "poor photo", "poor photo"), ("clean", "scan", "photo", "photo", "poor photo", "poor photo"))  # to learn from: more of what is hard


def one(job: Tuple[int, bool], together: int = 0) -> List[Dict[str, Any]]:
    """The sheets with cut out rooms of one drawing, and what is written in each room."""
    seed, exam = job
    from backend import plan_files
    from backend.pictures import jpeg
    from backend.plan_reading import ON_ONE_SHEET, _cut_out, understood
    together = together or ON_ONE_SHEET
    from backend.prompts import READ_ROOMS
    from tests import drawings
    luck = random.Random(f"{'exam' if exam else 'training'} {seed}")
    how = HOW[exam][seed % 6]
    layout, floor = _layout(luck, exam), luck.choice((1, 2))
    sizes = luck.random() < 0.35
    style: Dict[str, Any] = {"walls": luck.choice(("solid", "double", "thin")), "scale": luck.choice((22, 24, 28, 32)), "sizes": sizes, "desks": luck.random() < 0.3, "furniture": luck.random() < 0.7, "windows": luck.random() < 0.4, "seed": seed, "font": _font(luck, exam)}
    picture = _made_worse(drawings.draw(layout, floor, **style), how, luck)
    plan_files.SECONDS = 1200.0  # the app stops after 75. Beside a training, or while a program is built, that is too short, and in Kaggle 5 of 42 drawings were missing from an exam
    try:
        [sheet] = plan_files.read_plan("plan.jpg", jpeg(picture))
    except ValueError:
        return []
    there = drawings.truth(layout, floor)
    rooms = [max(boxes, key=lambda b: b[2] * b[3]) for boxes in sheet["rooms"]]
    found = drawings.compared(there, [{"x": x, "y": y, "w": w, "d": d} for x, y, w, d in rooms], 0.6)
    right = {b: there[a] for a, b in found["pairs"]}
    smaller = 0.62 if how == "poor photo" else 1.0

    def readable(p: Dict[str, Any]) -> bool:
        text = _written(p, sizes)
        return not text or drawings.size_of_words(text, p["w"] * style["scale"], style["scale"]) * smaller >= READABLE

    numbers = [n for n in range(len(rooms)) if n in right and (exam or readable(right[n]))]
    luck.shuffle(numbers)
    made = []
    for start in range(0, len(numbers), together):
        some = numbers[start:start + together]
        answer = {}
        for k, n in enumerate(some, 1):
            text = _written(right[n], sizes)
            answer[str(k)] = {"text": text, "kind": (understood(text).kind or right[n]["kind"]) if text else ""}  # as the app understands these words
        made.append({"how": how, "picture": _cut_out(sheet, some), **({"again": _cut_out(sheet, some[::-1])} if exam else {}), "system": READ_ROOMS.text, "ask": f"There are {len(some)} rooms, No. 1 to No. {len(some)}.", "answer": answer})
    return made


PLAN_REWARD = {"words": 1.0, "kind": 0.5, "invented": -2.0, "wrong digit": -1.5, "wrong words": -1.0, "missing": -1.0, "wrong kind": -0.5}


def points(wanted: Dict[str, Dict[str, str]], said: Dict[str, Any]) -> Tuple[float, List[str]]:
    """
    The reward of one reading, for each room: every letter right or not, a wrong digit costs more than a wrong letter, and words or rooms that are not there
    cost the most. To say nothing brings nothing. Shared evenly, so that a large sheet counts no more than a small one.
    """
    def plain(text: Any) -> str:
        return "".join(c for c in str(text or "").lower() if c.isalnum())

    found = ["invented" for k in said if k not in wanted]
    for k, room in wanted.items():
        one = said.get(k) if isinstance(said.get(k), dict) else {}
        right, read = plain(room["text"]), plain(one.get("text"))  # type: ignore[union-attr]
        if not right:
            found += ["invented"] if read else []
            continue
        digits, theirs = re.findall(r"\d+", right), re.findall(r"\d+", read)
        found.append("words" if read == right else "missing" if not read else "invented" if not {*_words(room["text"])} & {*_words(str(one.get("text")))} else "wrong digit" if digits != theirs else "wrong words")  # type: ignore[union-attr]
        found.append("kind" if one.get("kind") == room["kind"] else "wrong kind")  # type: ignore[union-attr]
    return round(sum(PLAN_REWARD[f] for f in found) / max(1, len(wanted)), 3), found


def _words(text: str) -> List[str]:
    return [w for w in re.split(r"\W+", text.lower()) if len(w) > 1]


_LOOKS_LIKE = {"0": "8", "8": "0", "1": "7", "7": "1", "3": "8", "5": "6", "6": "5", "2": "7", "4": "1", "9": "0"}


def worse(answer: Dict[str, Dict[str, str]], luck: random.Random) -> Dict[str, Dict[str, str]]:
    """The same reading with the mistakes that the untrained model made in its first exam: digits that look alike, one label for several rooms, words for an empty room, a label left out."""
    out = json.loads(json.dumps(answer))
    named, empty = [k for k, r in out.items() if r["text"]], [k for k, r in out.items() if not r["text"]]
    ways = ["digit"] * 3 + ["left out", "same label", "made up"] + (["empty"] * 3 if empty else [])
    for way in luck.sample(ways, 2):
        k = luck.choice(named) if named else ""
        if way == "digit" and k and re.search(r"\d", out[k]["text"]):
            at = luck.choice([m.start() for m in re.finditer(r"\d", out[k]["text"])])
            out[k]["text"] = out[k]["text"][:at] + _LOOKS_LIKE[out[k]["text"][at]] + out[k]["text"][at + 1:]
        elif way == "left out" and k:
            out[k] = {"text": "", "kind": ""}
        elif way == "same label" and len(named) > 1:
            one, other = luck.sample(named, 2)
            out[one] = dict(out[other])
        elif way == "made up" and k:
            out[k] = {"text": f"{luck.randrange(100, 999)}\n{luck.choice(('Lecture Room', 'Office', 'Computer Lab'))}", "kind": luck.choice(("lecture_hall", "office", "computer_lab"))}
        elif way == "empty" and empty:
            out[luck.choice(empty)] = {"text": luck.choice(("Corridor", "Office", "Store")), "kind": luck.choice(("corridor", "office", "storage_room"))}
    return out


def apart(at_once: Optional[int] = None) -> Any:
    """A process of its own for each drawing: OpenCV 5 mixes up the letters of several fonts that were used in one process."""
    return multiprocessing.get_context("spawn").Pool(at_once, maxtasksperchild=1)


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument("--sheets", type=int, default=400, help="drawings")
    args.add_argument("--seed", type=int, default=1)
    args.add_argument("--exam", action="store_true")
    args.add_argument("--together", type=int, default=0, help="rooms on one sheet, usually as many as in the app. Fewer for the training with rewards, which has to read each sheet several times")
    a = args.parse_args()
    a.folder.mkdir(parents=True, exist_ok=True)
    n = 0
    with apart() as pool, (a.folder / "sheets.jsonl").open("w", encoding="utf-8") as out:
        for made in pool.imap(partial(one, together=a.together), [(a.seed * 100_000 + k, a.exam) for k in range(a.sheets)], chunksize=1):
            for sheet in made:
                n += 1
                (a.folder / f"{n:05d}.jpg").write_bytes(base64.b64decode(sheet.pop("picture")))
                out.write(json.dumps({"picture": f"{n:05d}.jpg", **sheet}, ensure_ascii=False) + "\n")
    print(f"{n} sheets of cut out rooms from {a.sheets} drawings")


if __name__ == "__main__":
    main()
