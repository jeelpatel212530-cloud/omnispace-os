"""
Which step of the reader helps or hurts on the real drawings of tests/plan_evaluation.py: each is read with one step of backend/plan_sight.py switched off. It needs
the internet, no model, and some minutes.

    python -m tests.plan_switches            all steps
    python -m tests.plan_switches _loose _leaves
    python -m tests.plan_switches boxes      where the rooms are, and where they were found
"""

from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stdout
from multiprocessing import Pool
from typing import Any, Dict, List, Tuple

import numpy as np

ROOMS = ("_without_crumbs", "_one_room_in_two", "_both_halves", "_with_open_doors", "_with_stairs", "_without_scraps", "_with_what_is_left", "_with_corridors", "_with_shadows", "_inside_the_building")
LINES = ("_blurred_words", "_loose", "_leaves", "_measures", "_furniture")


def tried(job: Tuple[int, str, bytes]) -> Tuple[int, str, str]:
    from backend import plan_files, plan_sight
    from backend.local_llm import LocalModel
    from tests import drawings
    from tests.plan_evaluation import REAL, read, score
    number, off, data = job
    here: Any = {"picture": plan_files._picture, "pdf": plan_files._pdf, "svg": plan_files._svg, "dxf": plan_files._dxf}
    setattr(plan_files, "read_apart", lambda kind, drawing, *_: here[kind](drawing))  # in this program: another one would not know what is switched off
    before: Any = getattr(plan_sight, off, None)
    if off in ROOMS:
        setattr(plan_sight, off, lambda rooms, *_a, **_k: rooms)
    elif off in LINES:
        setattr(plan_sight, off, lambda lines, *_a, **_k: np.zeros(lines.shape, bool))
    try:
        what, file, floors = REAL[number]
        with redirect_stdout(io.StringIO()):
            layout, _ = read("picture.png" if "?width" in file and ".svg" in file else file.partition("?")[0], data, LocalModel(), names=False)
        said: List[str] = []
        for floor, rooms in enumerate(floors, 1):
            there = [{"name": name, "kind": kind, "code": "", "x": a, "y": b, "w": c - a, "d": d - b} for name, kind, a, b, c, d in rooms]
            found: List[Dict[str, Any]] = drawings.truth(layout, floor) if layout and floor <= layout["floors"] else []
            s = score(there, found) if found else {"at the right place": 0, "found in all": 0}
            pairs = {a for a, _ in drawings.compared(there, found, 0.5)["pairs"]} if found else set()
            lost = "" if off else "; lost: " + ", ".join(f"{r['name'] or r['kind']} at {r['x']} {r['y']} {r['w']}x{r['d']}" for n, r in enumerate(there) if n not in pairs)
            said.append(f"{s['at the right place']} of {len(there)}, {s['found in all']} in all{lost}")
        return number, off, " | ".join(said)
    except (ValueError, OSError) as problem:
        return number, off, f"not read: {problem}"
    finally:
        if off:
            setattr(plan_sight, off, before)


def boxes(number: int, data: bytes) -> None:
    """Where the rooms are and where they were found, in numbers only: to see from afar what goes wrong."""
    from backend import plan_files
    from tests.plan_evaluation import REAL
    what, file, floors = REAL[number]
    sheets = plan_files.read_plan("picture.png" if "?width" in file and ".svg" in file else file.partition("?")[0], data)
    print(f"{what[:44]}: {len(sheets)} plans found", flush=True)
    for rooms in floors:
        print("  there", [(name or kind, a, b, c - a, d - b) for name, kind, a, b, c, d in rooms])
    for sheet in sheets:
        print("  found", {k: round(v, 3) for k, v in sheet.items() if isinstance(v, float)}, sheet.get("size"), [[tuple(round(v) for v in box) for box in room] for room in sheet["rooms"]], flush=True)


def main() -> None:
    from tests.plan_evaluation import REAL, fetched
    if sys.argv[1:] == ["boxes"]:
        for n, (_, file, floors) in enumerate(REAL):
            if floors:
                boxes(n, fetched(file))
        return
    steps = ["", *(sys.argv[1:] or (*ROOMS, *LINES))]
    real = [n for n, (_, _, floors) in enumerate(REAL) if floors]
    files = {n: fetched(REAL[n][1]) for n in real}
    with Pool(min(4, os.cpu_count() or 1)) as pool:
        for number, off, said in pool.imap(tried, [(n, off, files[n]) for n in real for off in steps]):
            print(f"{REAL[number][0][:44]:44} {('without ' + off) if off else 'as it is':30} {said}", flush=True)


if __name__ == "__main__":
    os.environ.setdefault("JWT_SECRET", "only-for-this-test-0123456789abcdef")
    main()
