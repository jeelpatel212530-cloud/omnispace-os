"""A weekly timetable in a spreadsheet file: look at it first, then add it between two dates."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import backend.main as main_mod
from backend.core import campus_timezone, parse_iso
from tests.campus_case import COLLEGE, CampusCase

HEAD = "course_code,room_code,day,start_time,end_time,expected_headcount"
IST = campus_timezone()
SAMPLE = Path(__file__).resolve().parent.parent / "pilot_kit" / "sample_block_timetable.csv"


class CsvCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        today = datetime.now(IST).date()
        self.monday = today + timedelta(days=14 - today.weekday())
        self.dates = {"first_day": self.monday.isoformat(), "last_day": (self.monday + timedelta(days=13)).isoformat()}

    def send(self, *lines: str, who: dict | None = None, head: str = HEAD, **extra):
        return self.post("/api/v1/etl/sanitize-csv", who or self.manager, csv_text="\n".join((head, *lines)), **{**self.dates, **extra})

    def result(self, *lines: str, **extra) -> dict:
        res = self.send(*lines, **extra)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def add(self, *lines: str, **extra) -> dict:
        return self.result(*lines, apply=True, **extra)

    def rows(self) -> list:
        found = [ev for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE and ev["status"] == "ACTIVE"]
        return sorted(found, key=lambda ev: ev["start_time"])

    def problems(self, *lines: str, **extra) -> list:
        return [(p["line"], p["detail"]) for p in self.result(*lines, **extra)["anomalies_flagged"] if p["left_out"]]


class TestOneFileForEachSection(CsvCase):
    HEAD = "course_code,room_code,day,start_time,end_time,group"

    def seen(self) -> set:
        return {(ev["title"], ev["space_id"], ev["cohort_id"]) for ev in self.rows()}

    def section(self, *lines: str) -> dict:
        return self.add(*lines, head=self.HEAD)

    def test_the_file_of_one_section_leaves_the_others_alone(self) -> None:
        self.section("Maths,A101,Mon,09:00,10:00,CSE 4A", "Physics,S101,Mon,11:00,12:00,CSE 4A")
        done = self.section("Maths,A102,Tue,09:00,10:00,CSE 4B", "Physics,S101,Mon,11:00,12:00,CSE 4B")
        self.assertEqual((done["classes_to_add"], done["classes_to_cancel"], done["classes_to_change"]), (2, 0, 2))  # two weeks
        self.assertEqual(self.seen(), {("Maths", "A101", "CSE 4A"), ("Physics", "S101", "CSE 4A, CSE 4B"), ("Maths", "A102", "CSE 4B")})
        again = self.section("Maths,A102,Tue,09:00,10:00,CSE 4B", "Physics,S101,Mon,11:00,12:00,CSE 4B")
        self.assertEqual((again["classes_to_add"], again["classes_to_cancel"], again["classes_to_change"]), (0, 0, 0))

    def test_a_newer_file_of_a_section_replaces_the_older_one(self) -> None:
        self.section("Maths,A101,Mon,09:00,10:00,CSE 4A", "Physics,S101,Mon,11:00,12:00,CSE 4A")
        self.section("Maths,A102,Tue,09:00,10:00,CSE 4B", "Physics,S101,Mon,11:00,12:00,CSE 4B")
        done = self.section("Maths,A103,Wed,09:00,10:00,cse-4a", "Physics,A103,Thu,11:00,12:00,CSE-4A")
        self.assertEqual((done["classes_to_add"], done["classes_to_cancel"]), (4, 2))
        self.assertEqual(self.seen(), {("Maths", "A103", "cse-4a"), ("Physics", "A103", "CSE-4A"), ("Physics", "S101", "CSE 4B"), ("Maths", "A102", "CSE 4B")})

    def test_a_file_without_sections_says_all_about_its_courses_and_keeps_known_groups(self) -> None:
        self.section("Maths,A101,Mon,09:00,10:00,CSE 4A", "Maths,A102,Tue,09:00,10:00,CSE 4B")
        self.add("Maths,A101,Mon,09:00,10:00", head="course_code,room_code,day,start_time,end_time")
        self.assertEqual(self.seen(), {("Maths", "A101", "CSE 4A")})


class TestAdding(CsvCase):
    def test_look_first_then_add(self) -> None:
        line = "CS-1,A101,Monday,09:00,10:30,50"
        seen = self.result(line)
        self.assertEqual((seen["applied"], seen["classes_to_add"], self.rows()), (False, 2, []))
        done = self.add(line)
        self.assertEqual((done["applied"], done["classes_to_add"], len(self.rows())), (True, 2, 2))
        first = self.rows()[0]
        self.assertEqual(parse_iso(first["start_time"]), datetime.combine(self.monday, datetime.min.time(), tzinfo=IST) + timedelta(hours=9))
        self.assertEqual(parse_iso(first["end_time"]) - parse_iso(first["start_time"]), timedelta(minutes=90))
        self.assertEqual((first["title"], first["space_id"], first["attendee_count"]), ("CS-1", "A101", 50))
        self.assertEqual(first["created_by"], "facility_manager.north-college@example.com")

    def test_a_room_written_in_another_way_is_found_and_said(self) -> None:
        done = self.add("CS-1,A-101,Monday,09:00,10:00,", "CS-2,a 101,Tuesday,09:00,10:00,", "CS-3,A 999,Tuesday,09:00,10:00,")
        self.assertEqual({(ev["title"], ev["space_id"]) for ev in self.rows()}, {("CS-1", "A101"), ("CS-2", "A101")})
        self.assertEqual([a["detail"] for a in done["anomalies_flagged"]], ["'A-101' was taken for room A101.", "'a 101' was taken for room A101.", "There is no room with the code 'A 999'."])
        self.add_room("A-101", "sci", 60)  # now there are two, so only the exact one counts
        self.assertEqual(len(self.problems("CS-4,A 101,Monday,09:00,10:00,")), 1)
        self.assertEqual(self.problems("CS-4,A-101,Monday,09:00,10:00,", "CS-4,A101,Monday,09:00,10:00,"), [])

    def test_two_in_the_afternoon_written_as_two(self) -> None:
        done = self.add("CS-1,A101,Monday,9:00,10:00,", "CS-2,A102,Monday,2:00,3:30,")
        self.assertIn("read as afternoon", done["notes"][0])
        self.assertEqual({ev["title"]: parse_iso(ev["start_time"]).astimezone(IST).strftime("%H:%M") for ev in self.rows()}, {"CS-1": "09:00", "CS-2": "14:00"})

    def test_the_usual_ways_to_write_days_and_times(self) -> None:
        self.add("CS-1,a101,Mon/Wed/Fri,9:00,10:30,", "CS-2,A102,tue,02:00 PM,3:30 pm,20", "CS-3,A103,SATURDAY,14:00:00,15:00:00,20")
        self.assertEqual(len(self.rows()), 2 * (3 + 1 + 1))
        two = next(ev for ev in self.rows() if ev["title"] == "CS-2")
        self.assertEqual(parse_iso(two["start_time"]).astimezone(IST).strftime("%a %H:%M"), "Tue 14:00")

    def test_twice_gives_no_duplicates_and_a_corrected_line_replaces_the_wrong_one(self) -> None:
        self.add("CS-1,A101,Monday,09:00,10:30,50", "CS-2,A102,Monday,09:00,10:30,50")
        again = self.add("CS-1,A101,Monday,09:00,10:30,50")
        self.assertEqual((again["classes_to_add"], again["already_there"], again["classes_to_cancel"]), (0, 2, 0))
        corrected = self.result("CS-1,A101,Tuesday,09:00,10:30,50")
        self.assertEqual((corrected["classes_to_add"], corrected["classes_to_cancel"], len(self.rows())), (2, 2, 4))
        self.add("CS-1,A101,Tuesday,09:00,10:30,50")
        self.assertEqual(sorted({(ev["title"], parse_iso(ev["start_time"]).astimezone(IST).strftime("%a")) for ev in self.rows()}),
                         [("CS-1", "Tue"), ("CS-2", "Mon")])

    def test_the_sample_file_works(self) -> None:
        manager = self.login("FACILITY_MANAGER", "horizon-univ")
        res = self.call("POST", "/api/v1/etl/sanitize-csv", manager,
                        {"tenant_id": "horizon-univ", "csv_text": SAMPLE.read_text(), "apply": True, **self.dates}).json()
        self.assertEqual((res["classes_to_add"], [p for p in res["anomalies_flagged"] if p["left_out"]]), (16, []))
        exam = next(ev for ev in self.store.schedules.values() if ev["course_or_dept_code"] == "EXAM-CS300")
        self.assertEqual((exam["space_id"], exam["priority_weight"]), ("sp-wh101", 100))


class TestProblems(CsvCase):
    def test_each_wrong_line_is_named_and_the_others_are_added(self) -> None:
        lines = ("CS-1,A101,Monday,09:00,10:30,50", "CS-2,OLD-9,Monday,09:00,10:30,50", "CS-3,A101,Someday,09:00,10:30,50",
                 "CS-4,A101,Monday,nine,10:30,50", "CS-5,A101,Monday,10:30,09:00,50", "CS-6,A101,Monday,11:00,12:00,forty five",
                 ",A101,Monday,13:00,14:00,50", "CS-1,A101,Monday,09:00,10:30,50")
        found = self.problems(*lines)
        for (line, detail), (expected, word) in zip(found, ((3, "OLD-9"), (4, "Someday"), (5, "nine"), (6, "end"), (7, "forty five"),
                                                            (8, "course_code"), (9, "line 2")), strict=True):
            self.assertEqual(line, expected)
            self.assertIn(word, detail)
        self.add(*lines)
        self.assertEqual([ev["title"] for ev in self.rows()], ["CS-1", "CS-1"])

    def test_missing_columns_are_named(self) -> None:
        line, detail = self.problems("CS-1,A101", head="course_code,room_code")[0]
        self.assertEqual(line, 1)
        self.assertIn("day, start_time, end_time", detail)

    def test_overlaps_are_shown_before_adding(self) -> None:
        self.add("CS-1,A101,Monday,09:00,10:30,50")
        overlaps = self.result("CS-2,A101,Monday,10:00,11:00,50")["overlaps"]
        self.assertEqual([(o["room_code"], o["classes"], o["times"]) for o in overlaps], [("A101", ["CS-1", "CS-2"], 2)])
        inside = self.result("CS-3,A102,Monday,10:00,11:00,50", "CS-4,A102,Monday,10:30,11:30,50")["overlaps"]
        self.assertEqual(len(inside), 1)

    def test_too_many_people_for_the_room_is_a_warning(self) -> None:
        res = self.result("CS-1,A101,Monday,09:00,10:30,500")
        self.assertEqual([(p["type"], p["left_out"]) for p in res["anomalies_flagged"]], [("CAPACITY_OVERFLOW", False)])
        self.assertEqual(res["classes_to_add"], 2)

    def test_dates(self) -> None:
        line = "CS-1,A101,Monday,09:00,10:30,50"
        self.refused(self.send(line, apply=True, first_day=None), 400, "first", "last day")
        self.refused(self.send(line, last_day="2020-01-01"), 400, "last day")
        self.refused(self.send(line, first_day="soon"), 400, "soon")
        self.refused(self.send(line, last_day=(self.monday + timedelta(days=500)).isoformat()), 400, "year")
        self.assertEqual(self.result(line, first_day=None, last_day=None)["classes_to_add"], 0)

    def test_days_already_past_are_not_added(self) -> None:
        start = (self.monday - timedelta(days=28)).isoformat()
        self.add("CS-1,A101,Monday,09:00,10:30,50", first_day=start)
        self.assertTrue(all(parse_iso(ev["end_time"]) > self.at(0) for ev in self.rows()))

    def test_personal_columns_are_left_out(self) -> None:
        res = self.add("CS-1,A101,Monday,09:00,10:30,50,Dr. Rao", head=HEAD + ",faculty_name")
        self.assertEqual(res["dropped_pii_columns"], ["faculty_name"])
        self.assertNotIn("Rao", str(res) + str(self.rows()))

    def test_only_managers_and_admins(self) -> None:
        for who in (self.teacher, self.student):
            self.assertEqual(self.send("CS-1,A101,Monday,09:00,10:30,50", who=who, apply=True).status_code, 403)
        self.assertIs(main_mod.store, self.store)
