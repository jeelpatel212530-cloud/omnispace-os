"""What the attendance of a group shows: changes that are no chance, unusual classes, disagreements, and only to whom it may be shown."""

import random
import unittest
from datetime import timedelta

from backend import deps
from backend.attendance import pack, percent, still_needed
from backend.attendance_insights import FALSE_ALARMS, _not_by_chance, chance_of_so_few
from backend.core import campus_timezone, utc_now
from tests.campus_case import COLLEGE
from tests.test_attendance import STUDENTS, AttendanceCase

ROLLS = [r for r, _ in STUDENTS]


class TestCounting(unittest.TestCase):
    def test_the_chance_is_fishers(self) -> None:
        self.assertAlmostEqual(chance_of_so_few(1, 5, 8, 8), 0.0069930, places=6)  # 9 of 13 came: C(5,1) * C(8,8) / C(13,9) = 5 / 715
        self.assertAlmostEqual(chance_of_so_few(5, 5, 3, 8), 1.0)

    def test_the_more_were_tested_the_clearer_it_has_to_be(self) -> None:
        self.assertEqual(_not_by_chance([(0.01, "a")], 1), ["a"])
        self.assertEqual(_not_by_chance([(0.01, "a")], 60), [])
        self.assertEqual(_not_by_chance([(0.0005, "a"), (0.4, "b")], 60), ["a"])

    def test_classes_needed_and_classes_to_spare(self) -> None:
        for sums in ([6, 0, 0, 4], [0, 1, 3, 9], [30, 2, 1, 3], [3, 0, 0, 1], [0, 0, 0, 2]):
            r = still_needed(sums, 75)
            there, absent = sums[0] + sums[1], sums[3]
            if r["needed"]:
                self.assertGreaterEqual(percent((there + r["needed"], 0, 0, absent)), 75)
                self.assertLess(percent((there + r["needed"] - 1, 0, 0, absent)), 75)
            else:
                self.assertGreaterEqual(percent((there, 0, 0, absent + r["can_miss"])), 75)
                self.assertLess(percent((there, 0, 0, absent + r["can_miss"] + 1)), 75)
        self.assertEqual(still_needed([0, 0, 5, 0], 75), {"needed": 0, "can_miss": 0})
        self.assertEqual(still_needed([1, 0, 0, 1], 100)["needed"], 198)  # rounded, 99.5% is 100%
        needed = still_needed([0, 0, 0, 2], 100)["needed"]  # more than 200, and still possible
        self.assertEqual((percent((needed, 0, 0, 2)), percent((needed - 1, 0, 0, 2))), (100, 99))


class InsightsCase(AttendanceCase):
    def past(self, group: str, days_ago: float, marks: dict, course: str = "DBMS", came: str = "", by: str = "x@example.com", hour: int = 0) -> None:
        """A class that was held and whose attendance was taken."""
        start = utc_now() - timedelta(days=days_ago, hours=1 + hour)
        record_id = f"ev-{days_ago}-{hour}-{course}:{group}"
        record = {
            "record_id": record_id, "tenant_id": COLLEGE, "event_id": record_id.partition(":")[0], "group_id": group, "course": course, "space_id": "x", "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=1)).isoformat(), "state": "TAKEN", "taken_by": by, "taken_at": start.isoformat(), "marks": pack(marks), "came": came, "changes": []}
        with deps.persistence.change(self.store, COLLEGE):
            self.store.attendance_records[record_id] = record
            deps.attendance._add_up(record, {}, marks)

    def look(self, group: str, who: dict | None = None, status: int = 200) -> dict:
        return self.ok("GET", f"/groups/{group}/insights", who, status=status)

    def kinds(self, shown: dict) -> dict:
        return {s["roll"]: [f["kind"] for f in s["findings"]] for s in shown["students"] if s["findings"]}


class TestInsights(InsightsCase):
    def test_who_begins_to_stay_away_is_seen_and_the_others_not(self) -> None:
        group = self.ready()
        for day in range(60):
            away = day < 14 and day % 7 != 3
            self.past(group, day, {ROLLS[0]: "P", ROLLS[1]: "A" if away else "P", ROLLS[2]: "A" if day % 10 == 0 else "P", ROLLS[3]: "E" if day < 14 else "P"})
        shown = self.look(group)
        self.assertEqual(self.kinds(shown), {ROLLS[1]: ["DROP"]})
        self.assertIn("in the last 14 days", next(s for s in shown["students"] if s["roll"] == ROLLS[1])["findings"][0]["text"])

    def test_missing_in_a_row_needs_two_days(self) -> None:
        group = self.ready()
        early = utc_now().astimezone(campus_timezone()).hour < 6  # then the hours go forward, or they would lie on two days
        for hour in range(4):
            self.past(group, 1, dict.fromkeys(ROLLS, "P") | {ROLLS[1]: "A", ROLLS[2]: "A"}, hour=-1 - hour if early else hour)
        self.assertEqual(self.kinds(self.look(group)), {})
        self.past(group, 3, dict.fromkeys(ROLLS, "P") | {ROLLS[1]: "A"})
        self.assertEqual(self.kinds(self.look(group)), {ROLLS[1]: ["AWAY"]})
        self.assertIn("Missed the last 5 classes", self.look(group)["students"][0]["findings"][0]["text"])

    def test_always_the_same_weekday(self) -> None:
        group = self.ready()
        for day in range(1, 90):
            self.past(group, day, dict.fromkeys(ROLLS, "P") | {ROLLS[3]: "A" if day % 7 == 2 else "P"})
        self.assertEqual(self.kinds(self.look(group)), {ROLLS[3]: ["WEEKDAY"]})

    def test_an_empty_class_is_about_the_class_and_not_about_the_students(self) -> None:
        group = self.ready()
        for day in range(1, 40):
            self.past(group, day, dict.fromkeys(ROLLS, "A" if day in (1, 2, 3, 4) else "P"))
        shown = self.look(group)
        self.assertEqual(self.kinds(shown), {})
        self.assertEqual([(c["there"], c["of"], c["usual"]) for c in shown["empty_classes"]], [(0, 4, 100)] * 4)

    def test_machine_and_teacher_disagree(self) -> None:
        group = self.ready()
        everybody = " ".join(f"{r}=0" for r in ROLLS)
        self.past(group, 1, dict.fromkeys(ROLLS, "P") | {ROLLS[1]: "A"}, came=everybody)
        self.past(group, 2, dict.fromkeys(ROLLS, "P"), came=" ".join(f"{r}=0" for r in ROLLS[:3]))
        self.past(group, 3, dict.fromkeys(ROLLS, "P"), came=f"{ROLLS[0]}=0")  # the machine was off most of the time
        self.past(group, 4, dict.fromkeys(ROLLS, "P") | {ROLLS[1]: "A"}, came=everybody, by="MACHINE")
        found = self.look(group)["please_check"]
        self.assertEqual([(c["absent_but_seen"], c["present_but_not_seen"]) for c in found], [(["Kabir Das"], []), ([], ["Ravi Shah"])])

    def test_chance_alone_says_nearly_nothing(self) -> None:
        group = self.ready()
        chance = random.Random(4)  # noqa: S311 - the same every time
        text = "Roll No,Name\n" + "\n".join(f"R{n:03},Student {n}" for n in range(60))
        self.bring(text, "CSE 4A")
        for day in range(80):
            self.past(group, day, {f"R{n:03}": "P" if chance.random() < 0.85 else "A" for n in range(60)})
        self.assertLessEqual(len(self.kinds(self.look(group))), 60 * FALSE_ALARMS)

    def test_a_student_sees_how_many_classes_they_need(self) -> None:
        group = self.ready()
        for day in range(1, 5):
            self.past(group, day, {ROLLS[0]: "P" if day > 2 else "A"})
        [course] = self.ok("GET", "/mine", self.student)["courses"]
        self.assertEqual((course["percent"], course["needed"]), (50, 4))
        self.assertEqual(self.look(group)["students"][0]["low"][0]["needed"], 4)


class TestWhoSeesIt(InsightsCase):
    def test_the_same_people_as_the_report(self) -> None:
        group = self.ready(({"course": "DBMS", "teacher": "somebody@example.com"}, {"course": "Networks", "teacher": self.teacher_email}))
        for day in range(1, 6):
            self.past(group, day, dict.fromkeys(ROLLS, "A"), "DBMS")
            self.past(group, day, dict.fromkeys(ROLLS, "P"), "Networks", hour=2)
        self.assertEqual(self.look(group)["classes"], 10)
        own = self.look(group, self.teacher)
        self.assertEqual((own["classes"], own["students"]), (5, []))  # nothing about the course of somebody else
        for who in (self.student, self.manager):
            self.look(group, who, 403)
