"""
Timetables made up at random, read one after the other: files of one section or of all, a connected system, corrections, holidays,
classes cancelled by the office. What must be in the calendar afterwards is worked out here a second time, in the simplest way.
RANDOM_DAYS=500 plays more of them; RANDOM_FIRST=17 RANDOM_DAYS=1 plays number 17 again.
"""

from __future__ import annotations

import os
import random
from collections import Counter
from datetime import date, timedelta

from backend import deps
from backend.core import OmniSpaceStore, campus_timezone, parse_iso
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import CsvCase

ROUNDS, FIRST = int(os.getenv("RANDOM_DAYS", "25")), int(os.getenv("RANDOM_FIRST", "0"))
COURSES, ROOMS, SECTIONS = ("Maths", "Physics", "DBMS", "Ethics"), ("A101", "A102", "S101"), ("CSE 4A", "CSE 4B", "CSE 4C")
HOURS = (("09:00", "10:00"), ("10:00", "11:00"), ("09:30", "10:30"), ("14:00", "16:00"))
WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
FILE, SYSTEM = "csv_timetable", "src-erp"
IST = campus_timezone()


def plain(group: str) -> str:
    return "".join(c for c in group.lower() if c.isalnum())


class TestRandomTimetables(CsvCase):
    def begin(self, number: int) -> None:
        self.dice, self.did = random.Random(number), []
        self.dates_too = number % 2 == 1  # with one list alone: which of two lists named the date is not remembered
        with deps.persistence.change(self.store, COLLEGE):
            for key in [k for k, v in self.store.schedules.items() if v["tenant_id"] == COLLEGE]:
                self.store.schedules.pop(key)
            self.store.organizations[COLLEGE]["days_off"] = []
        self.known: dict = {FILE: {}, SYSTEM: {}}  # source -> class -> its sections. A class: course, room, day, from, to
        self.dated: set = set()
        self.ended: set = set()  # cancelled by the office
        self.lines: list = []
        self.sections: dict = {}

    # ---- the simple calculation ---------------------------------------------------
    def classes_in(self, lines: list, term: tuple) -> dict:
        found: dict = {}
        self.with_a_date: set = set()
        for course, room, days, (begins, ends), section in lines:
            for n in range((term[1] - term[0]).days + 1):
                day = term[0] + timedelta(days=n)
                if day.isoformat() == days or (*WEEK, "Sun")[day.weekday()] in days.split("/"):
                    found.setdefault((course, room, day, begins, ends), []).append(section)
                    if day.isoformat() == days:
                        self.with_a_date.add((course, room, day, begins, ends))
        return found

    def expect(self, source: str, lines: list, term: tuple) -> None:
        told, known = self.classes_in(lines, term), self.known[source]
        courses, named = {line[0] for line in lines}, {plain(s) for sections in told.values() for s in sections if s}
        for key in list(known):
            if source == SYSTEM or key[0] in courses and term[0] <= key[2] <= term[1]:
                rest = {s for s in known[key] if s not in named} if source == FILE and named else set()  # a list without sections says all about its courses
                if key not in told and not rest:
                    known.pop(key)
                elif key not in told:
                    known[key] = rest
        self.dated = self.dated - set(told) | self.with_a_date
        for key, sections in told.items():
            new = {plain(s) for s in sections if s}
            before = known.get(key, set())
            known[key] = (before if not new else {s for s in before if s not in named} | new if source == FILE else new) or before

    def should(self) -> dict:
        off = [(date.fromisoformat(e["first_day"]), date.fromisoformat(e["last_day"])) for e in self.store.organizations[COLLEGE]["days_off"]]
        classes: dict = {}
        for known in self.known.values():
            for key, sections in known.items():
                classes.setdefault(key, set()).update(sections)
        return {k: v for k, v in classes.items() if k not in self.ended and (k in self.dated or not any(a <= k[2] <= b for a, b in off))}

    def held(self, paused: bool = False) -> dict:
        found: dict = {}
        for ev in self.rows() if not paused else [e for e in self.store.schedules.values() if e["tenant_id"] == COLLEGE and (e["status"] == "ACTIVE" or e.get("day_off"))]:
            begin, end = (parse_iso(ev[k]).astimezone(IST) for k in ("start_time", "end_time"))
            key = (ev["course_or_dept_code"], ev["space_id"], begin.date(), f"{begin:%H:%M}", f"{end:%H:%M}")
            assert key not in found, f"{key} is there twice"
            found[key] = {plain(g) for g in ev["cohort_id"].split(",") if g != "CSV-IMPORT"}
        return found

    # ---- what can happen ----------------------------------------------------------
    def some_lines(self) -> list:
        dice = self.dice
        if self.lines and dice.random() < 0.6:  # mostly it is the last one with corrections
            lines = [line for line in self.lines if dice.random() < 0.85]
        else:
            lines = []
        sections = dice.choice((SECTIONS[:1], SECTIONS[1:2], SECTIONS[:2], SECTIONS, ("",)))
        lines = [(*line[:4], line[4] if bool(line[4]) == bool(sections[0]) else dice.choice(sections)) for line in lines]
        for _ in range(dice.randrange(1, 5)):
            days = "/".join(sorted(dice.sample(WEEK, dice.choice((1, 1, 2, 3))), key=WEEK.index))
            if self.dates_too and dice.random() < 0.4:
                days = (self.monday + timedelta(days=dice.randrange(14))).isoformat()
            line = (dice.choice(COURSES), dice.choice(ROOMS), days, dice.choice(HOURS))
            lines += [(*line, section) for section in dice.sample(sections, dice.randrange(1, len(sections) + 1))]
        dice.shuffle(lines)
        self.lines = lines
        return lines

    def read(self, source: str, lines: list, term: tuple, apply: bool) -> dict:
        columns = ("course_code", "room_code", "day", "start_time", "end_time", "group")
        given = [{"line": n, **dict(zip(columns, (*line[:3], *line[3], line[4]), strict=True))} for n, line in enumerate(lines, 2)]
        given = [{**line, "date": line["day"], "day": ""} if line["day"][0] == "2" else line for line in given]
        with deps.persistence.change(self.store, COLLEGE):
            return deps.etl_engine.import_lines(
                COLLEGE, given, *(d.isoformat() for d in term), apply=apply, created_by="office@example.com", source=source, whole=source == SYSTEM)

    def step(self) -> None:
        dice, before = self.dice, self.held()
        what = dice.choices(("read", "holiday", "cancel"), (8, 2, 1))[0]
        if what == "read":
            source, lines = FILE if self.dates_too else dice.choice((FILE, FILE, SYSTEM)), self.some_lines()
            term = (self.monday + timedelta(days=dice.choice((0, 0, 0, 3))), self.monday + timedelta(days=dice.choice((13, 13, 13, 9))))
            self.did.append(f"{source} {term[0]} to {term[1]}: {lines}")
            shown = self.read(source, lines, term, False)
            assert self.held() == before, "looking at it changed something"
            done = self.read(source, lines, term, True)
            self.expect(source, lines, term)
            counts = ("classes_to_add", "classes_to_cancel", "classes_to_change", "already_there", "on_days_off", "overlaps", "over_bookings", "to_cancel")
            for name in counts:
                assert shown[name] == done[name], f"{name}: shown {shown[name]}, done {done[name]}"
            now = self.held()
            off = [e for e in self.store.organizations[COLLEGE]["days_off"]]
            if not off:
                assert (done["classes_to_add"], done["classes_to_cancel"]) == (len(set(now) - set(before)), len(set(before) - set(now))), "the counts are wrong"
            again = self.read(source, lines, term, True)
            assert [again[c] for c in counts[:3]] == [0, 0, 0], f"the same again is a change: {[again[c] for c in counts[:3]]}"
            pairs = Counter()
            for one in now:
                for other in now:
                    if one < other and one[1:3] == other[1:3] and one[3] < other[4] and other[3] < one[4] and (one not in before or other not in before):
                        pairs[one[1]] += 1
            told: Counter = Counter()
            for o in done["overlaps"]:
                told[o["room_code"]] += o["times"]
            assert told == pairs, f"clashes: told {dict(told)}, there are {dict(pairs)}"
        elif what == "holiday":
            off = self.store.organizations[COLLEGE]["days_off"]
            with deps.persistence.change(self.store, COLLEGE):
                if off and dice.random() < 0.6:
                    self.did.append(f"no holiday any more: {off[0]}")
                    deps.days_off.remove(COLLEGE, "CENTRAL_ADMIN", off[0]["day_id"])
                else:
                    first = self.monday + timedelta(days=dice.randrange(14))
                    last = first + timedelta(days=dice.choice((0, 0, 1, 4)))
                    self.did.append(f"holiday {first} to {last}")
                    deps.days_off.add(COLLEGE, "CENTRAL_ADMIN", first.isoformat(), last.isoformat(), "Holi")
        elif self.rows():
            ev = dice.choice(self.rows())
            begin, end = (parse_iso(ev[k]).astimezone(IST) for k in ("start_time", "end_time"))
            key = (ev["course_or_dept_code"], ev["space_id"], begin.date(), f"{begin:%H:%M}", f"{end:%H:%M}")
            self.did.append(f"the office cancels {key}")
            with deps.persistence.change(self.store, COLLEGE):
                deps.scheduler_engine.cancel(COLLEGE, "CENTRAL_ADMIN", ev["event_id"], "office@example.com")
            self.ended.add(key)
        held, should = self.held(), self.should()
        assert set(held) == set(should), f"missing: {sorted(set(should) - set(held))[:4]}, too much: {sorted(set(held) - set(should))[:4]}"
        wrong = [(k, held[k], should[k]) for k in held if held[k] != (should[k] or self.sections.get(k, set()))]  # known ones are not forgotten
        self.sections = self.held(paused=True)
        for key, sections in self.sections.items():  # if only one list has it now, it stands for the sections that are known
            only = [known for known in self.known.values() if key in known]
            if len(only) == 1 and not only[0][key]:
                only[0][key] = sections
        assert not wrong, f"sections: {wrong[:3]}"

    def test_a_system_that_begins_later_does_not_hold_on_to_what_it_said_before(self) -> None:
        self.begin(0)
        term, later = (self.monday, self.monday + timedelta(days=13)), (self.monday + timedelta(days=3), self.monday + timedelta(days=13))
        maths, physics = ("Maths", "A101", "Mon", HOURS[0], ""), ("Physics", "A102", "Tue", HOURS[0], "")
        self.read(FILE, [maths, physics], term, True)
        self.read(SYSTEM, [maths, physics], term, True)
        self.read(SYSTEM, [physics], later, True)
        self.read(FILE, [("Maths", "S101", "Mon", HOURS[0], ""), physics], term, True)
        self.assertEqual({key[1] for key in self.held() if key[0] == "Maths"}, {"S101"})

    def test_a_clash_with_a_class_that_only_the_other_list_keeps_is_shown_before(self) -> None:
        self.begin(0)
        term, maths = (self.monday, self.monday + timedelta(days=6)), ("Maths", "A101", "Mon", HOURS[0], "")
        self.read(SYSTEM, [maths], term, True)
        self.read(FILE, [maths], term, True)
        change = [("Physics", "A101", "Mon", HOURS[0], "")]
        shown, done = (self.read(SYSTEM, change, term, apply)["over_bookings"] for apply in (False, True))
        self.assertEqual((shown, len(done)), (done, 1))

    def test_the_order_in_which_a_database_gives_the_lists_is_no_change(self) -> None:
        self.begin(0)
        term, maths = (self.monday, self.monday + timedelta(days=6)), ("Maths", "A101", "Mon", HOURS[0])
        for source, section in ((SYSTEM, "CSE 4B"), (FILE, "CSE 4A")):
            self.read(source, [(*maths, section)], term, True)
        (ev,) = self.rows()
        turned = dict(reversed(ev["groups_by"].items()))
        for groups_by in ({}, turned):  # PostgreSQL keeps the names inside a record in an order of its own
            with deps.persistence.change(self.store, COLLEGE):
                self.store.schedules[ev["event_id"]]["groups_by"] = groups_by
        self.assertEqual([self.read(s, [(*maths, g)], term, True)["classes_to_change"] for s, g in ((SYSTEM, "CSE 4B"), (FILE, "CSE 4A"))], [0, 0])

    def test_the_calendar_is_what_the_timetables_say(self) -> None:
        for number in range(FIRST, FIRST + ROUNDS):
            self.begin(number)
            try:
                for _ in range(8):
                    self.step()
            except AssertionError as problem:
                print("\n".join(self.did))
                raise AssertionError(f"number {number}: {problem}") from problem
        again = OmniSpaceStore()
        assert deps.persistence.load_store(again)
        self.assertEqual({k: v for k, v in again.schedules.items() if v["tenant_id"] == COLLEGE}, {k: v for k, v in self.store.schedules.items() if v["tenant_id"] == COLLEGE})
