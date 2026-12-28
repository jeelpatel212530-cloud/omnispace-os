"""Exams and single students: more time, a step-free room, nobody in two exams at once, who sits where, and who may see it."""

import json
import unittest
from collections import defaultdict
from datetime import timedelta

from backend import deps
from backend.core import parse_iso
from backend.exam_seats import who_is
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import IST
from tests.test_exams import ExamCase, exam

ATT = f"/api/v1/attendance/{COLLEGE}"


class SeatsCase(ExamCase):
    def setUp(self) -> None:
        super().setUp()
        for kept in (self.store.attendance_settings, self.store.student_groups, self.store.exam_needs):
            self.addCleanup(kept.clear)
        with deps.persistence.change(self.store, COLLEGE):
            deps.attendance.change_settings(COLLEGE, {"students": True})
        teacher = self.email(self.teacher)
        deps.governance_engine.record_member(COLLEGE, teacher, "Teacher", "INSTRUCTOR")

    def group(self, name: str, *students: tuple) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            made = deps.attendance.save_group(COLLEGE, "CENTRAL_ADMIN", name, [])
            deps.attendance._keep_students(self.store.student_groups[made["group_id"]], [{"roll": r, "name": n, "email": e} for r, n, e in students])

    def many(self, name: str, count: int, start: int = 1) -> list:
        some = [(f"{name}-{n:03d}", f"Student {name} {n}", "") for n in range(start, start + count)]
        self.group(name, *some)
        return some

    def att(self, method: str, path: str, who: dict | None = None, body: dict | None = None, status: int = 200) -> dict:
        res = self.call(method, ATT + path, who or self.admin, body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def when(self, plan: dict) -> dict:
        return {s["code"]: parse_iso(s["start_time"]).astimezone(IST) for s in plan["result"]["sittings"]}


class TestOwnRooms(SeatsCase):
    def test_who_needs_more_time_writes_at_the_same_time_in_a_step_free_room_of_their_own(self) -> None:
        self.many("4A", 28)
        with deps.persistence.change(self.store, COLLEGE):
            self.store.spaces["A102"]["step_free"] = True
        self.att("PUT", "/exam-needs", body={"roll": "4a-003", "extra": 60, "step_free": True})
        self.att("PUT", "/exam-needs", body={"roll": "4A-004", "extra": 30})
        plan = self.solved(exam("A", "4A", 0), exam("B", "4B", 25))
        sitting = next(s for s in self.check(plan) if s["code"] == "A")
        own = [r for r in sitting["rooms"] if r.get("own")]
        self.assertEqual([(r["code"], r["students"], r["extra"]) for r in own], [("A102", 2, 60)])
        self.assertEqual(parse_iso(own[0]["end_time"]) - parse_iso(sitting["end_time"]), timedelta(minutes=60))
        self.assertNotIn("4A-003", json.dumps(plan))  # the plan holds numbers, not people
        self.publish(plan)
        ends = {ev["space_id"]: parse_iso(ev["end_time"]) for ev in self.rows() if ev["course_or_dept_code"] == "A"}
        self.assertEqual(ends["A102"] - timedelta(minutes=60), ends[next(r["code"] for r in sitting["rooms"] if not r.get("own"))])

    def test_without_a_list_a_number_is_enough(self) -> None:
        sitting = self.check(self.solved(exam("A", "4A", 40, special=3, extra=20)))[0]
        self.assertEqual([(r["students"], r["extra"]) for r in sitting["rooms"] if r.get("own")], [(3, 20)])
        self.assertIn("step-free", self.solve(self.plan(exam("A", "4A", 40, special=3, step_free=True)), 400)["detail"])
        self.assertIn("only 270 until the next", self.solve(self.plan(exam("A", "4A", 40, minutes=200, special=3, extra=100)), 400)["detail"])

    def test_everybody_in_an_own_room(self) -> None:
        sitting = self.check(self.solved(exam("A", "4A", 4, special=4, extra=20)))[0]
        self.assertEqual([(r["students"], bool(r.get("own"))) for r in sitting["rooms"]], [(4, True)])


    def test_everybody_in_an_own_room_has_a_seat_there(self) -> None:
        self.many("4A", 4)
        plan = self.solved(exam("A", "4A", 4, special=4, extra=30))
        shown = self.att("GET", f"/exam-seats/{plan['plan_id']}")["exams"][0]
        self.assertEqual([(room["own"], len(room["seats"])) for room in shown["rooms"]], [(True, 4)])
        self.assertFalse(shown["without"])
        some = self.solved(exam("A", "4A", 4, special=2, extra=30))
        self.assertTrue(any("A has 0 of 2" in n for n in some["result"]["notes"]))
        self.assertIn("A has 0 of 2", self.publish(some, 409)["detail"])
        self.att("PUT", "/exam-needs", body={"roll": "4A-001", "extra": 30})
        self.assertIn("1 student of A writes in a room of their own now, not 2", self.publish(some, 409)["detail"])
        some = self.solve(some)
        self.assertIn("A has 1 of 2", self.publish(some, 409)["detail"])
        self.att("PUT", "/exam-needs", body={"roll": "4A-002", "extra": 30})
        some = self.solve(some)
        self.assertFalse(any("Names are missing" in n for n in some["result"]["notes"]))
        self.publish(some)
        shown = self.att("GET", f"/exam-seats/{some['plan_id']}")["exams"][0]
        self.assertEqual((sum(len(r["seats"]) for r in shown["rooms"]), shown["without"]), (4, []))

    def test_one_student_is_written_as_one(self) -> None:
        self.assertIn("1 student of A needs a step-free room", self.solve(self.plan(exam("A", "4A", 40, special=1, step_free=True)), 400)["detail"])

    def test_a_group_without_a_list_needs_only_the_number(self) -> None:
        self.publish(self.solved(exam("A", "4A", 40, special=3, extra=20)))

    def test_more_time_reaches_into_an_exam_of_another_plan(self) -> None:
        self.many("4A", 10)
        self.att("PUT", "/exam-needs", body={"roll": "4A-001", "extra": 60})
        late = self.solved(exam("LATE", "4A", 0, minutes=60), days=1, per_day=2, sessions=["11:30"])
        early = self.solved(exam("EARLY", "4A", 0, minutes=120), days=1, per_day=2, sessions=["09:00"])
        self.publish(late)
        self.assertIn("a group of EARLY writes LATE at that time", self.publish(early, 409)["detail"])
        self.solve(early, 400)
        self.solve(self.plan(exam("EARLY", "4A", 0, minutes=60), days=1, per_day=2, sessions=["09:00"]))

    def test_a_list_that_has_grown_needs_a_new_plan(self) -> None:
        self.many("4A", 4)
        plan = self.solved(exam("A", "4A", 0))
        with deps.persistence.change(self.store, COLLEGE):
            group = next(g for g in self.store.student_groups.values() if g["name"] == "4A")
            deps.attendance._keep_students(group, [{"roll": f"4A-{n:03d}", "name": f"Student {n}", "email": ""} for n in range(1, 6)])
        self.assertIn("A has 5 students now, not 4", self.publish(plan, 409)["detail"])
        plan = self.solve(plan)
        self.publish(plan)
        shown = self.att("GET", f"/exam-seats/{plan['plan_id']}")["exams"][0]
        self.assertEqual([len(room["seats"]) for room in shown["rooms"]], [ev["attendee_count"] for ev in self.rows()])


class TestSingleStudents(SeatsCase):
    def test_nobody_is_in_two_exams_at_once(self) -> None:
        self.group("4A", ("U100", "Asha", ""), ("U101", "Ravi", ""))
        self.group("Robotics", ("U100", "Asha", ""), ("U205", "Meera", ""))
        plan = self.solved(exam("A", "4A"), exam("R", "Robotics"), days=1)
        times = self.when(plan)
        self.assertNotEqual(times["A"], times["R"])
        self.assertTrue(any("1 student is in several groups" in n for n in plan["result"]["notes"]), plan["result"]["notes"])
        apart = self.when(self.solved(exam("A", "4A"), exam("R", "Robotics"), days=3))
        self.assertNotEqual(apart["A"].date(), apart["R"].date())
        self.solve(self.plan(exam("A", "4A"), exam("R", "Robotics"), days=1, sessions=["10:00"]), 400)

    def test_the_same_number_in_two_sections_is_two_people(self) -> None:
        self.group("4A", ("1", "Asha", ""), ("2", "Ravi", ""))
        self.group("4B", ("1", "Kiran", ""), ("2", "", ""))
        self.solved(exam("A", "4A"), exam("B", "4B"), days=1, sessions=["10:00"])
        self.assertIn("Say which group", self.att("PUT", "/exam-needs", body={"roll": "1", "extra": 30}, status=400)["detail"])
        listed = self.att("PUT", "/exam-needs", body={"roll": "1", "group": "4b", "extra": 30})["students"]
        self.assertEqual([(s["name"], s["group"], s["extra"]) for s in listed], [("Kiran", "4B", 30)])
        self.assertEqual(self.att("PUT", "/exam-needs", body={"roll": listed[0]["id"], "remove": True})["students"], [])
        self.assertNotEqual(who_is({"roll": "1", "name": "", "email": ""}, "4a"), who_is({"roll": "1", "name": "", "email": ""}, "4b"))

    def test_an_exam_of_another_plan_counts_and_so_does_who_joined_later(self) -> None:
        self.group("4A", ("U100", "Asha", ""))
        self.group("Robotics", ("U205", "Meera", ""))
        first = self.solved(exam("A", "4A"), days=1, sessions=["10:00"])
        second = self.solved(exam("R", "Robotics"), days=1, sessions=["10:00"])
        self.publish(first)
        with deps.persistence.change(self.store, COLLEGE):
            robotics = next(g for g in self.store.student_groups.values() if g["name"] == "Robotics")
            deps.attendance._keep_students(robotics, [{"roll": "U100", "name": "Asha", "email": ""}])
        self.assertIn("a group of R writes A at that time", self.publish(second, 409)["detail"])
        self.solve(second, 400)


class TestWhoSitsWhere(SeatsCase):
    def test_everybody_has_one_seat_and_neighbours_come_from_other_groups(self) -> None:
        everybody = {r for r, _, _ in self.many("4A", 40) + self.many("4B", 40)}
        self.att("PUT", "/exam-needs", body={"roll": "4A-001", "extra": 30})
        plan = self.solved(exam("A", ["4A", "4B"], 0), per_row=5)
        shown = self.att("GET", f"/exam-seats/{plan['plan_id']}")["exams"][0]
        seats = [(room["code"], s["seat"], s["roll"]) for room in shown["rooms"] for s in room["seats"]]
        self.assertEqual({r for _, _, r in seats}, everybody)
        self.assertEqual(len(seats), 80)
        self.assertEqual(len({s[:2] for s in seats}), 80)
        self.assertEqual([[s["roll"] for s in room["seats"]] for room in shown["rooms"] if room["own"]], [["4A-001"]])
        for room in shown["rooms"]:
            self.assertLessEqual(len(room["seats"]), room["students"])
        first = next(r for r in shown["rooms"] if not r["own"])["seats"]
        self.assertEqual({s["roll"][:2] for s in first[:2]}, {"4A", "4B"})
        self.assertEqual((first[0]["seat"], first[5]["seat"]), ("Row 1, seat 1", "Row 2, seat 1"))

    def test_seats_stay_when_somebody_joins_and_a_name_can_be_forgotten(self) -> None:
        self.group("4A", ("1", "Zoya", ""), ("5", "Ravi", ""))
        plan = self.solved(exam("A", "4A", 10))
        self.publish(plan)
        path = f"/exam-seats/{plan['plan_id']}"
        before = self.att("GET", path)["exams"][0]["rooms"][0]["seats"]
        group = next(iter(self.store.student_groups))
        self.att("POST", f"/groups/{group}/student", body={"roll": "2", "name": "Kiran"})
        self.assertEqual(self.att("GET", path)["exams"][0]["rooms"][0]["seats"], before)
        self.att("POST", f"/groups/{group}/student", body={"roll": "1", "forget": True})
        self.assertEqual([(s["seat"], s["roll"]) for s in self.att("GET", path)["exams"][0]["rooms"][0]["seats"]], [("Row 1, seat 2", "5")])
        self.assertNotIn("Ravi", json.dumps(self.store.exam_plans[plan["plan_id"]], default=str))

    def test_a_student_sees_their_own_seat_and_nothing_else(self) -> None:
        me = self.email(self.student)
        self.group("4A", ("1", "Zoya", ""), ("2", "Me", me))
        self.group("4B", ("1", "Kiran", ""))
        plan = self.solved(exam("A", "4A", 10), exam("B", "4B", 10))
        self.assertEqual(self.att("GET", "/my-exams", self.student)["exams"], [])
        self.publish(plan)
        mine = self.att("GET", "/my-exams", self.student)["exams"]
        room = next(s for s in plan["result"]["sittings"] if s["code"] == "A")["rooms"][0]["code"]
        self.assertEqual([(e["code"], e["room"], e["seat"]) for e in mine], [("A", room, "Row 1, seat 2")])
        self.att("GET", f"/exam-seats/{plan['plan_id']}", self.student, status=403)
        self.assertNotIn("seats\": {", json.dumps(self.ask("GET", who=self.student)))

    def test_who_looks_after_a_room_sees_that_room_and_the_facility_manager_none(self) -> None:
        self.many("4A", 20)
        self.many("4B", 20)
        teacher = self.email(self.teacher)
        plan = self.solved(exam("A", "4A", 0), exam("B", "4B", 0), days=1, sessions=["10:00"], invigilators=[teacher])
        self.publish(plan)
        mine = [s["code"] for s in plan["result"]["sittings"] if any(teacher in r["invigilators"] for r in s["rooms"])]
        self.assertEqual(len(mine), 1)
        seen = self.att("GET", f"/exam-seats/{plan['plan_id']}", self.teacher)["exams"]
        self.assertEqual([e["code"] for e in seen], mine)
        self.att("GET", f"/exam-seats/{plan['plan_id']}", self.manager, status=403)
        self.att("GET", "/exam-needs", self.manager, status=403)

    def test_everything_goes_with_the_attendance(self) -> None:
        self.many("4A", 10)
        self.att("PUT", "/exam-needs", body={"roll": "4A-001", "extra": 30})
        self.publish(self.solved(exam("A", "4A", 0)))
        with deps.persistence.change(self.store, COLLEGE):
            deps.attendance.delete_everything(COLLEGE)
        self.assertEqual(dict(self.store.exam_needs), {})
        self.assertEqual([p["seats"] for p in self.store.exam_plans.values()], [None])

    def test_a_new_key_opens_seats_and_needs(self) -> None:
        self.many("4A", 10)
        self.att("PUT", "/exam-needs", body={"roll": "4A-001", "extra": 30})
        plan = self.solved(exam("A", "4A", 0))
        self.publish(plan)
        with deps.persistence.change(self.store, COLLEGE):
            places = {place for _, place, _ in deps.tenant_vault._encrypted_records(COLLEGE)}
        self.assertLessEqual({"seats", "students"}, places)


class TestTrying(SeatsCase):
    def test_a_clearly_different_plan_to_compare(self) -> None:
        exams = [exam(f"X{n}", f"G{n % 3}") for n in range(9)]
        plan = self.solved(*exams)
        other = self.solve(self.ask("POST", f"/plans/{plan['plan_id']}/copy", body={"another": True}))
        self.assertEqual(other["name"], "Mid-semester exams (2)")
        self.check(other)
        first, second = self.when(plan), self.when(other)
        self.assertGreaterEqual(sum(first[c] != second[c] for c in first), 5)
        self.assertEqual(set(plan["result"]["figures"]), set(other["result"]["figures"]))
        same = self.solve(self.ask("POST", f"/plans/{plan['plan_id']}/copy", body={"another": False}))
        self.assertEqual(len(same["exams"]), 9)
        fixed = self.solved(exam("A", "4A", day=str(self.monday)), days=1, sessions=["10:00"])
        only = self.ask("POST", f"/plans/{fixed['plan_id']}/copy", body={"another": True})
        self.assertIn("clearly different", self.solve(only, 400)["detail"])

    def test_figures_say_what_is_in_the_plan(self) -> None:
        plan = self.solved(exam("A", "4A", 100), exam("B", "4A", 20), days=2, sessions=["10:00"])
        figures = plan["result"]["figures"]
        rooms = [r for s in plan["result"]["sittings"] for r in s["rooms"]]
        self.assertEqual((figures["exams"], figures["days"], figures["rooms"], figures["days_in_a_row"], figures["two_on_a_day"]), (2, 2, len(rooms), 1, 0))

    def test_rooms_of_one_exam_are_in_one_building_if_that_takes_no_more_rooms(self) -> None:
        plan = self.solved(exam("A", "4A", 60))  # A101 and A102 or S101 with 30 places each, or S102 alone
        self.assertEqual([r["code"] for r in self.check(plan)[0]["rooms"]], ["S102"])
        with deps.persistence.change(self.store, COLLEGE):
            self.store.spaces["S102"]["status"] = "MAINTENANCE"
        self.assertEqual({r["code"][0] for r in self.check(self.solved(exam("A", "4A", 60)))[0]["rooms"]}, {"A"})


class TestPeopleWhoLookAfter(SeatsCase):
    def test_nobody_on_a_day_off(self) -> None:
        teacher = self.email(self.teacher)
        plan = self.solved(exam("A", "4A", day=str(self.monday)), exam("B", "4B", day=str(self.monday + timedelta(days=1))), invigilators=[teacher], away=[{"email": teacher, "day": str(self.monday)}])
        found = defaultdict(list)
        for s in plan["result"]["sittings"]:
            found[s["code"]] += [w for r in s["rooms"] for w in r["invigilators"]]
        self.assertEqual(dict(found), {"A": [], "B": [teacher]})
        self.assertEqual(plan["result"]["figures"]["invigilators_missing"], 1)
        self.plan(exam("A", "4A"), away=[{"email": "nobody@x.org", "day": str(self.monday)}], status=400)


class TestApproval(SeatsCase):
    def test_the_manager_asks_and_the_admin_publishes(self) -> None:
        plan = self.solved(exam("A", "4A"))
        revision = {"revision": plan["result"]["revision"]}
        self.publish(plan, 403, self.manager)
        self.assertEqual(self.ask("POST", f"/plans/{plan['plan_id']}/ask-approval", body=revision)["status"], "WAITING")
        self.solve(plan, 409)
        self.assertEqual(self.ask("POST", f"/plans/{plan['plan_id']}/send-back", self.admin, {"remark": "Not on Monday"})["remark"], "Not on Monday")
        self.ask("POST", f"/plans/{plan['plan_id']}/ask-approval", body=revision)
        self.assertEqual(self.publish(plan)["status"], "PUBLISHED")
        self.ask("POST", f"/plans/{plan['plan_id']}/withdraw", status=403)


if __name__ == "__main__":
    unittest.main()
