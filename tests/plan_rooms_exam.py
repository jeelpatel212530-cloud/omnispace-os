"""
How many rooms of invented drawings the reader finds at the right place, for each kind of building and each kind of file on its own. No language model is needed.

    python -m tests.plan_rooms_exam 7000 7        seeds 7000 to 7006, all kinds
    python -m tests.plan_rooms_exam 7000 7 old photo,poor

Only totals are printed, so that a set of drawings stays one nobody has worked with. With SHOW=1 the drawings with many missing rooms are named.
"""

import os
import random
import sys
import time
from multiprocessing import Pool
from typing import Any, Dict, List, Tuple

from backend import plan_files
from backend.pictures import jpeg
from tests import drawings
from training.plan_examples import _layout, _made_worse

HOUSES = {"thin": "thin walls", "double": "double walls", "solid": "thick walls", "desks": "rows of desks", "windows": "windows", "colours": "coloured rooms", "crooked": "rooms of all sizes, no corridor", "old": "old building, as a surveyor draws it"}
FILES = {"clean": "clean", "scan": "scan", "photo": "photo", "poor": "poor photo"}
Job = Tuple[str, str, int]


def drawn(job: Job) -> Tuple[Any, List[Dict[str, Any]]]:
    """(the picture, the rooms on it)"""
    house, file, seed = job
    luck = random.Random(f"rooms {house} {file} {seed}")
    layout, floor = (drawings.crooked(seed), 1) if house == "crooked" else (_layout(luck, seed % 2 == 0), luck.choice((1, 2)))
    if house == "old":
        picture = drawings.surveyed(layout, floor, seed=seed)
    else:
        walls = house if house in ("thin", "double", "solid") else luck.choice(("thin", "double", "solid"))
        scale = luck.choice((22, 24, 28, 32))
        picture = drawings.draw(layout, floor, walls=walls, scale=scale, sizes=luck.random() < 0.35, desks=house == "desks", furniture=house == "desks" or luck.random() < 0.6,
                                hatched=luck.random() < 0.15, windows=house == "windows", seed=seed, within=house == "crooked")
        if house == "colours":
            picture = drawings.coloured(picture, layout, floor, scale, seed=seed)
        if luck.random() < 0.2:
            picture = drawings.on_a_sheet(picture)
    return _made_worse(picture, FILES[file], luck), drawings.truth(layout, floor)


def one(job: Job) -> Tuple[Job, int, int, int, float]:
    """(job, rooms there, found at the right place, found where there is none, seconds)"""
    import cv2
    cv2.setNumThreads(1)
    plan_files.SECONDS = 600.0
    (picture, there), begun = drawn(job), time.time()
    try:
        [sheet] = plan_files.read_plan("plan.jpg", jpeg(picture))
    except ValueError:  # refused, or taken for two plans: nothing is right then
        return job, len(there), 0, 0, time.time() - begun
    half = sheet["wall"] / 2  # the walls of old buildings are thick: a room of the plan goes to the middle of its walls
    largest = [max(boxes, key=lambda b: b[2] * b[3]) for boxes in sheet["rooms"]]
    found = drawings.compared(there, [{"x": x - half, "y": y - half, "w": w + 2 * half, "d": d + 2 * half} for x, y, w, d in largest], 0.5)
    return job, found["there"], found["right"], found["found"] - found["right"], time.time() - begun


def main() -> None:
    first, count = int(sys.argv[1]), int(sys.argv[2])
    houses = sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else list(HOUSES)
    files = sys.argv[4].split(",") if len(sys.argv) > 4 else list(FILES)
    jobs = [(house, file, seed) for seed in range(first, first + count) for house in houses for file in files]
    got: Dict[Tuple[str, str], List[Tuple[int, int, int, float]]] = {}
    with Pool(min(4, os.cpu_count() or 1)) as pool:
        for job, there, right, more, seconds in pool.imap_unordered(one, jobs):
            got.setdefault(job[:2], []).append((there, right, more, seconds))
            if os.getenv("SHOW") and right < 0.8 * there:
                print("  look at", *job, f"{right} of {there}")
    for house in houses:
        for file in files:
            there, right, more, _ = (sum(n) for n in zip(*got[house, file], strict=True))
            print(f"{HOUSES[house]:38} {FILES[file]:11} {right:4} of {there:4}  {100 * right / there:5.1f} %   none there: {more:3}   slowest {max(n[3] for n in got[house, file]):.0f} s")


if __name__ == "__main__":
    main()
