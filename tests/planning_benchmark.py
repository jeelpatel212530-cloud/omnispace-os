"""
How well and how fast rooms and exams are planned, measured and compared with what a careful person with a list would do.

    python -m tests.planning_benchmark report.md

Not part of the test suite: it takes about two minutes. Made-up classes, always the same ones. Every plan is checked with the rules of the tests.
"""

from __future__ import annotations

import random
import sys
import time
import unittest
from collections import defaultdict
from typing import Dict, List

from backend import deps
from tests.campus_case import COLLEGE
from tests.test_allocation import AllocationCase, cls
from tests.test_exams import ExamCase, exam

LINES: List[str] = []
LINES_EXAMS: List[str] = []
HOURS = [(f"{h:02d}:00", f"{h + 1:02d}:00") for h in range(8, 17)]


def by_hand(classes: List[dict], rooms: Dict[str, int], order: str) -> tuple:
    """One class after the other gets a room that is still free. What a person with a list does, without ever going back."""
    used, seats, hours, out = defaultdict(set), 0, 0, 0
    for c in sorted(classes, key=lambda c: -c["students"]) if order == "largest first" else classes:
        times = {(d, c["start"]) for d in c["days"]}
        fits = [r for r, size in rooms.items() if size >= c["students"] and not used[r] & times]
        if not fits:
            out += 1
            continue
        room = fits[0] if order == "first room that fits" else min(fits, key=lambda r: rooms[r])
        used[room] |= times
        seats, hours = seats + (rooms[room] - c["students"]) * len(times), hours + len(times)
    return out, seats / max(hours, 1)


class Rooms(AllocationCase):
    def runTest(self) -> None:
        for count, how_many in ((22, 220), (22, 400), (45, 600)):
            dice = random.Random(count)
            with deps.persistence.change(self.store, COLLEGE):
                for n in range(count):
                    self.add_room(f"R{n}", "sci" if n % 2 else "arts", dice.choice((30, 40, 60, 60, 80, 120)))
            rooms = {s["space_id"]: s["capacity"] for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE}
            classes = [cls(f"C{n}", dice.choice((20, 28, 35, 45, 55, 58, 75, 110)), sorted(dice.sample(range(5), dice.choice((1, 2, 3)))), *dice.choice(HOURS), groups=[f"G{n % 40}"])
                       for n in range(how_many)]
            plan = self.plan(*classes)
            begun = time.perf_counter()
            plan = self.do(plan, "solve")
            took = time.perf_counter() - begun
            self.check(plan)
            result, days = plan["result"], {c["class_id"]: len(c["days"]) for c in plan["classes"]}
            students = {c["class_id"]: c["students"] for c in plan["classes"]}
            seats = sum((rooms[c["space_id"]] - students[c["class_id"]]) * days[c["class_id"]] for c in result["classes"])
            hours = sum(days[c["class_id"]] for c in result["classes"])
            for name, (out, empty) in {"First room that fits": by_hand(classes, rooms, "first room that fits"), "Smallest room that fits": by_hand(classes, rooms, "smallest"),
                                       "Largest class first": by_hand(classes, rooms, "largest first"), "**OmniSpace**": (len(result["without_room"]), seats / max(hours, 1))}.items():
                LINES.append(f"| {how_many} in {len(rooms)} rooms | {name} | {out} | {empty:.1f} | {f'{took:.1f} s' if 'Omni' in name else 'at once'} | {'0' if 'Omni' in name else ''} |")
            print(count, "rooms done", "proven" if result["proven"] else "stopped at the time limit", flush=True)
            LINES.append(f"| | *OmniSpace says:* | {'proven: no more classes fit' if result['proven'] else 'perhaps more would fit with more time'} | | | |")
            self.ask("DELETE", f"/plans/{plan['plan_id']}")


class Exams(ExamCase):
    def runTest(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            for n in range(35):
                self.add_room(f"R{n}", "sci" if n % 2 else "arts", (40, 60, 80, 120)[n % 4])
        for how_many, groups, days in ((40, 10, 12), (150, 30, 19)):
            dice = random.Random(how_many)
            exams = [exam(f"E{n}", [f"G{n % groups}"], dice.randint(20, 60), dice.choice((120, 180))) for n in range(how_many)]
            begun = time.perf_counter()
            plan = self.solved(*exams, days=days)
            took = time.perf_counter() - begun
            self.check(plan)
            result = plan["result"]
            LINES_EXAMS.append(f"| {how_many} exams, {groups} groups, {days} days | {took:.1f} s | {len(result['sittings'])} of {how_many} | 0 |")
            print(how_many, "exams done", flush=True)


if __name__ == "__main__":
    suite = unittest.TestSuite([Rooms(), Exams()])
    good = unittest.TextTestRunner(verbosity=0).run(suite).wasSuccessful()
    text = "\n".join(["| Classes | Way | Without a room | Empty seats in an hour of class, on average | Time | Rules broken |", "|---|---|---|---|---|---|", *LINES, "",
                      "| Exams | Time | Planned | Rules broken |", "|---|---|---|---|", *LINES_EXAMS, ""])
    with open(sys.argv[1], "w", encoding="utf-8") as out:
        out.write(text)
    sys.exit(0 if good else 1)
