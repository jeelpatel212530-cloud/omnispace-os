"""A colour for every subject: never twice in one class, chosen by teachers, the same in the timetable and the exams."""

from __future__ import annotations

from backend.deps import subject_colours
from backend.subject_colours import COLOURS, MANY
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import HEAD, CsvCase

S = "/api/v1/scheduler/subjects"
GROUPS = HEAD + ",group"


class TestColours(CsvCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.store.subject_colours.clear)

    def shown(self, who: dict | None = None) -> dict:
        res = self.call("GET", "/api/v1/scheduler/classes", who or self.student, tenant_id=COLLEGE,
                        start_time=f"{self.dates['first_day']}T00:00", end_time=f"{self.dates['last_day']}T23:59")
        self.assertEqual(res.status_code, 200, res.text)
        return {c["course_or_dept_code"]: c["colour"] for c in res.json()["classes"]}

    def about(self, course: str) -> dict:
        res = self.call("GET", S, self.student, tenant_id=COLLEGE, course=course)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def choose(self, course: str, colour: int, status: int = 200, who: dict | None = None) -> dict:
        res = self.call("PUT", f"{S}/colour", who or self.teacher, {"tenant_id": COLLEGE, "role": "", "course": course, "colour": colour})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def lines(self, courses: list[str], group: str) -> list[str]:
        days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
        return [f"{c},A10{1 + n % 3},{days[n % 5]},{8 + n // 5:02d}:00,{8 + n // 5:02d}:50,20,{group}" for n, c in enumerate(courses)]

    def test_every_subject_of_a_class_has_its_own(self) -> None:
        many = [f"SUB{n}" for n in range(MANY)]
        self.add(*self.lines(many, "4A"), head=GROUPS)
        colours = self.shown()
        self.assertEqual(sorted(colours.values()), list(range(MANY)))
        self.assertEqual(self.about("")["groups"], ["4A"])

    def test_subjects_without_a_class_count_as_one(self) -> None:
        self.add(*(line.rsplit(",", 1)[0] for line in self.lines(list("ABCDEFGH"), "")))
        self.assertEqual(len(set(self.shown().values())), 8)

    def test_more_subjects_than_colours_still_work(self) -> None:
        self.add(*self.lines([f"SUB{n}" for n in range(MANY + 3)], "4A"), head=GROUPS)
        self.assertEqual(len(set(self.shown().values())), MANY)

    def test_one_subject_keeps_its_colour_in_every_class_and_when_others_come(self) -> None:
        self.add(*self.lines(["MATH", "PHYS"], "4A"), head=GROUPS)
        before = self.shown()
        self.add("MATH,A103,Friday,15:00,16:00,20,4B", "ART,A103,Friday,16:00,17:00,20,4B", *self.lines(["MATH", "PHYS"], "4A"), "AAA,A101,Friday,13:00,14:00,20,4A", head=GROUPS)
        after = self.shown()
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertEqual(len({after[k] for k in ("MATH", "PHYS", "AAA")}), 3)
        self.assertNotEqual(after["ART"], after["MATH"])

    def test_a_teacher_chooses_but_not_what_another_subject_has(self) -> None:
        self.add(*self.lines(["MATH", "PHYS"], "4A"), "ART,A103,Friday,15:00,16:00,20,4B", head=GROUPS)
        colours = self.shown()
        self.assertEqual(self.about("PHYS")["subject"]["taken"], {str(colours["MATH"]): "MATH in 4A"})
        self.assertIn("belongs to MATH in 4A", self.choose("PHYS", colours["MATH"], 400)["detail"])
        free = next(n for n in range(MANY) if n not in colours.values())
        self.assertTrue(self.choose("phys", free)["subject"]["chosen"])
        self.assertEqual(self.shown()["PHYS"], free)
        self.choose("ART", free)  # another class: nobody sees the two beside each other
        self.assertEqual(self.shown()["ART"], free)

    def test_what_was_chosen_first_stays_when_two_subjects_come_together(self) -> None:
        self.add("MATH,A101,Monday,09:00,10:00,20,4A", "ART,A102,Monday,09:00,10:00,20,4B", head=GROUPS)
        self.choose("MATH", 5)
        self.choose("ART", 5)
        self.add("ART,A102,Monday,09:00,10:00,20,4B", "ART,A103,Friday,09:00,10:00,20,4A", head=GROUPS)
        now = self.shown()
        self.assertEqual(now["MATH"], 5)
        self.assertNotEqual(now["ART"], 5)
        self.assertFalse(self.about("ART")["subject"]["chosen"])

    def test_who_may(self) -> None:
        self.add(*self.lines(["MATH"], "4A"), head=GROUPS)
        self.choose("MATH", 3, 403, self.student)
        self.choose("MATH", 3, who=self.manager)
        self.choose("MATH", 4, who=self.admin)
        self.choose("MATH", MANY, 400)
        self.choose("MATH", -1, 400)
        self.choose("Nothing", 1, 400)

    def test_what_somebody_typed_is_no_subject(self) -> None:
        start = 24 * 60 * (self.monday - self.at(0).date()).days
        self.add_class("A101", start, start + 60, "Counselling Farida", created_by="instructor.north-college@example.com")
        self.assertEqual(self.shown(self.admin), {"Counselling Farida": None})
        self.assertNotIn("Farida", str(self.store.subject_colours))
        self.assertNotIn("subject", self.about("Counselling Farida"))

    def test_the_same_colour_in_the_exams(self) -> None:
        self.add(*self.lines(["MATH", "PHYS"], "4A"), head=GROUPS)
        colours = self.shown()
        plans = [{"result": {"sittings": [{"code": "math", "groups": ["4A"]}]}}, {"result": None}]
        kept = plans[0]["result"]["sittings"][0]
        subject_colours.show_exams(COLLEGE, plans)
        self.assertEqual(plans[0]["result"]["sittings"][0]["colour"], colours["MATH"])
        self.assertNotIn("colour", kept)  # the plan in the store stays as it is


def test_all_colours_can_be_told_apart() -> None:
    import math

    assert min(math.dist(a, b) for n, a in enumerate(COLOURS) for b in COLOURS[:n]) > 0.04
