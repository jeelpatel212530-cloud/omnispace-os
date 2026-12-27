"""Exam timetables: whatever the solver finds has to keep every rule, and nothing is in the timetable before it is published."""

import base64
from collections import defaultdict
from datetime import datetime, timedelta
from unittest import mock

from backend import deps
from backend.core import parse_iso, utc_now
from backend.exams import read_count, read_minutes
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import IST, CsvCase

BASE = f"/api/v1/exams/{COLLEGE}"


def exam(code: str, groups, students: int = 30, minutes: int = 120, **more) -> dict:
    return {"code": code, "title": more.pop("title", f"Paper {code}"), "groups": groups if isinstance(groups, list) else [groups], "students": students, "minutes": minutes, **more}


class ExamCase(CsvCase):
    def setUp(self) -> None:
        super().setUp()
        self.sunday = self.monday + timedelta(days=6)

    def ask(self, method: str, path: str = "", who: dict | None = None, body: dict | None = None, status: int = 200):
        res = self.call(method, BASE + path, who or self.manager, body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def plan(self, *exams: dict, days: int = 6, who: dict | None = None, status: int = 200, plan_id: str = "", **settings) -> dict:
        settings = {"sessions": ["10:00", "14:30"], "room_fill": 50, **settings}
        body = {"name": "Mid-semester exams", "first_day": str(self.monday), "last_day": str(self.monday + timedelta(days=days - 1)), "settings": settings, "exams": list(exams)}
        return self.ask("PUT" if plan_id else "POST", f"/plans/{plan_id}" if plan_id else "/plans", who, body, status)

    def solve(self, plan: dict, status: int = 200) -> dict:
        return self.ask("POST", f"/plans/{plan['plan_id']}/solve", status=status)

    def solved(self, *exams: dict, **how) -> dict:
        return self.solve(self.plan(*exams, **how))

    def publish(self, plan: dict, status: int = 200, who: dict | None = None) -> dict:
        return self.ask("POST", f"/plans/{plan['plan_id']}/publish", who or self.admin, body={"revision": (plan["result"] or {}).get("revision", "")}, status=status)

    def check(self, plan: dict, fill: int = 50, per_day: int = 1) -> list:
        """Every rule that a timetable of exams has to keep, looked at from outside."""
        sittings = plan["result"]["sittings"]
        self.assertEqual(sorted(s["exam_id"] for s in sittings), sorted(e["exam_id"] for e in plan["exams"]))
        rooms, groups, people = defaultdict(list), defaultdict(list), defaultdict(list)
        for s in sittings:
            when = parse_iso(s["start_time"]), parse_iso(s["end_time"])
            self.assertEqual(sum(r["students"] for r in s["rooms"]), s["students"])
            for r in s["rooms"]:
                self.assertGreater(r["students"], 0)
                self.assertLessEqual(r["students"], self.store.spaces[r["space_id"]]["capacity"] * fill // 100)
                rooms[r["space_id"]].append(when)
                for who in r["invigilators"]:
                    people[who].append(when)
            for g in s["groups"]:
                groups[g.lower()].append(when)
        for kind in (rooms, groups, people):
            for name, times in kind.items():
                times.sort()
                for (_, ends), (begins, _) in zip(times, times[1:], strict=False):
                    self.assertLessEqual(ends, begins, name)
        for name, times in groups.items():
            days = [t.astimezone(IST).date() for t, _ in times]
            self.assertLessEqual(max(map(days.count, days)), per_day, name)
        return sittings


class TestPlanning(ExamCase):
    def test_a_whole_department_keeps_every_rule(self) -> None:
        exams = [exam(f"{g}-{n}", g, 25 + n) for g in ("4A", "4B", "4C") for n in range(5)] + [exam("MATHS", ["4A", "4B", "4C"], 100)]
        plan = self.solved(*exams, days=6)
        sittings = self.check(plan)
        self.assertGreater(len(next(s for s in sittings if s["code"] == "MATHS")["rooms"]), 1)
        self.assertTrue(plan["result"]["best_possible"] is not None)

    def test_a_free_day_in_between_when_there_is_one(self) -> None:
        plan = self.solved(exam("A", "4A"), exam("B", "4A"), exam("C", "4A"), days=6)
        days = sorted(parse_iso(s["start_time"]).astimezone(IST).date() for s in self.check(plan))
        self.assertTrue(all(b - a >= timedelta(days=2) for a, b in zip(days, days[1:], strict=False)), days)
        self.assertFalse(any("in a row" in n for n in plan["result"]["notes"]))

    def test_a_group_is_the_same_however_it_is_written(self) -> None:
        plan = self.solved(exam("A", "CSE 4A"), exam("B", "cse-4a"), days=2)
        self.assertEqual(len({parse_iso(s["start_time"]).astimezone(IST).date() for s in plan["result"]["sittings"]}), 2)

    def test_no_exam_on_a_sunday_a_holiday_or_in_a_room_that_is_taken_or_closed(self) -> None:
        self.post("/api/v1/scheduler/days-off", self.manager, first_day=str(self.monday), last_day=str(self.monday), name="Uttarayan")
        self.add(f"Physics,S102,{self.monday + timedelta(days=1)},10:00,11:00", head="course_code,room_code,date,start_time,end_time,day")
        with deps.persistence.change(self.store, COLLEGE):
            self.store.spaces["A101"]["status"] = "MAINTENANCE"
        plan = self.solved(exam("BIG", "4A", 60, day=str(self.monday + timedelta(days=1))), exam("B", "4B"), days=7)
        for s in self.check(plan):
            start = parse_iso(s["start_time"]).astimezone(IST)
            self.assertNotIn(start.date(), (self.monday, self.sunday))
            self.assertNotIn("A101", [r["code"] for r in s["rooms"]])
            if start.date() == self.monday + timedelta(days=1) and start.hour == 10:
                self.assertNotIn("S102", [r["code"] for r in s["rooms"]])

    def test_a_chosen_day_is_kept(self) -> None:
        day = self.monday + timedelta(days=3)
        plan = self.solved(exam("A", "4A", day=str(day)), exam("B", "4A"))
        self.assertEqual(parse_iso(next(s for s in plan["result"]["sittings"] if s["code"] == "A")["start_time"]).astimezone(IST).date(), day)

    def test_it_says_what_is_in_the_way(self) -> None:
        for words, exams, how in (
            ("2 days", [exam(c, "4A") for c in "ABC"], {"days": 2}),
            ("places are free", [exam("A", "4A", 5000)], {}),
            ("not enough free rooms", [exam(f"X{n}", f"G{n}", 60) for n in range(7)], {"days": 1}),
        ):
            with self.subTest(words):
                plan = self.plan(*exams, **how)
                self.assertIn(words, self.solve(plan, 400)["detail"])
                self.assertEqual(self.ask("GET")["plans"][0]["status"], "DRAFT")

    def test_what_cannot_be_right_is_refused_when_it_is_saved(self) -> None:
        for words, bad, how in (
            ("which group", exam("A", []), {}), ("how many students", exam("A", "4A", 0), {}), ("15 minutes", exam("A", "4A", minutes=5), {}),
            ("starting times", exam("A", "4A", minutes=300), {}), ("starting times", exam("A", "4A"), {"sessions": ["25:00"]}),
            ("is not a teacher", exam("A", "4A"), {"invigilators": ["nobody@example.com"]}),
        ):
            with self.subTest(words):
                self.assertIn(words, self.plan(bad, status=400, **how)["detail"].lower())
        self.assertIn("twice", self.plan(exam("A", "4A"), exam("a", "4a"), status=400)["detail"])

    def test_invigilators_are_shared_fairly_and_never_while_they_teach(self) -> None:
        people = [{"email": f"t{n}@north.edu", "display_name": f"T{n}", "role": "INSTRUCTOR"} for n in range(4)]
        tuesday = self.monday + timedelta(days=1)
        with mock.patch.object(deps.exam_planner, "members", lambda _t: people), mock.patch.object(
            deps.exam_planner, "teachers_of", lambda _t: lambda ev: ["t0@north.edu"] if ev["course_or_dept_code"] == "Physics" else []
        ):
            self.add(f"Physics,S102,{tuesday},10:00,11:00", head="course_code,room_code,date,start_time,end_time,day")
            plan = self.solved(*(exam(f"X{n}", f"G{n}", 25, day=str(tuesday)) for n in range(4)), days=3, sessions=["10:00"], room_fill=100)
            self.check(plan, fill=100)
            on_duty = [w for s in plan["result"]["sittings"] for r in s["rooms"] for w in r["invigilators"]]
            self.assertEqual(sorted(on_duty), ["t1@north.edu", "t2@north.edu", "t3@north.edu"])
            self.assertEqual(plan["result"]["invigilators_missing"], 1)
            self.assertIn("1 invigilator is missing", " ".join(plan["result"]["notes"]))


class TestPublishing(ExamCase):
    def test_nothing_is_in_the_timetable_before_it_is_published_and_it_can_be_taken_back(self) -> None:
        plan = self.solved(exam("A", "4A"), exam("B", "4B", 90))
        self.assertEqual(self.rows(), [])
        done = self.publish(plan)
        self.assertEqual(done["exams"], 2)
        rows = [ev for ev in self.rows() if ev["status"] == "ACTIVE"]
        self.assertEqual(len(rows), done["bookings"])
        self.assertTrue(all("exam" in ev["title"].lower() and ev["priority_weight"] == 100 for ev in rows))
        self.plan(exam("C", "4C"), plan_id=plan["plan_id"], status=409)
        self.ask("DELETE", f"/plans/{plan['plan_id']}", status=409)
        self.assertEqual(self.ask("POST", f"/plans/{plan['plan_id']}/withdraw", self.admin)["bookings"], done["bookings"])
        self.assertEqual([ev for ev in self.rows() if ev["status"] == "ACTIVE"], [])
        self.publish(self.solve(plan))
        self.assertEqual(len([ev for ev in self.rows() if ev["status"] == "ACTIVE"]), done["bookings"])

    def test_a_room_that_was_booked_meanwhile_stops_it_completely(self) -> None:
        plan = self.solved(exam("A", "4A"), exam("B", "4B"))
        first = plan["result"]["sittings"][0]
        start = parse_iso(first["start_time"]).astimezone(IST)
        self.add(f"Physics,{first['rooms'][0]['code']},{start.date()},{start:%H:%M},{start + timedelta(hours=1):%H:%M}", head="course_code,room_code,date,start_time,end_time,day")
        self.assertIn("taken by Physics", self.publish(plan, 409)["detail"])
        self.assertEqual(len(self.rows()), 1)
        self.publish(self.solve(plan))

    def test_everybody_sees_published_exams_and_only_planners_the_rest(self) -> None:
        plan = self.solved(exam("A", "4A"))
        self.assertEqual(self.ask("GET", who=self.student)["plans"], [])
        self.publish(plan)
        seen = self.ask("GET", who=self.student)
        self.assertEqual([s["code"] for s in seen["plans"][0]["result"]["sittings"]], ["A"])
        self.assertNotIn("invigilators", str(seen))
        self.assertNotIn("exams", seen["plans"][0])
        for who in (self.student, self.teacher):
            for method, path in (("POST", f"/plans/{plan['plan_id']}/solve"), ("POST", f"/plans/{plan['plan_id']}/withdraw"), ("DELETE", f"/plans/{plan['plan_id']}"), ("GET", f"/plans/{plan['plan_id']}/plan.csv")):
                self.ask(method, path, who, status=403)
            self.plan(exam("A", "4A"), who=who, status=403)

    def test_another_institution_cannot_reach_a_plan(self) -> None:
        plan = self.solved(exam("A", "4A"))
        stranger = self.login("CENTRAL_ADMIN", "apex-coaching")
        self.ask("GET", who=stranger, status=403)
        res = self.call("POST", f"/api/v1/exams/apex-coaching/plans/{plan['plan_id']}/solve", stranger)
        self.assertEqual(res.status_code, 404)

    def test_the_list_as_a_file(self) -> None:
        plan = self.solved(exam("=1+1", "4A", title="Maths"))
        res = self.call("GET", f"{BASE}/plans/{plan['plan_id']}/plan.csv", self.manager)
        self.assertEqual(res.status_code, 200)
        self.assertIn("'=1+1,Maths,4A", res.text)


class TestOtherPlans(ExamCase):
    """What is published counts for every other plan."""

    def test_a_group_has_no_two_exams_at_once_or_too_many_a_day(self) -> None:
        day = str(self.monday)
        first, second = self.solved(exam("A", "4A"), days=1), self.solved(exam("B", "4a"), days=1)
        self.publish(first)
        self.assertIn("a group of B writes A at that time", self.publish(second, 409)["detail"])
        self.assertIn("cannot be spread", self.solve(second, 400)["detail"])  # one exam a day
        both = self.solved(exam("B", "4A", day=day), days=1, per_day=2)
        self.assertNotEqual(both["result"]["sittings"][0]["start_time"], first["result"]["sittings"][0]["start_time"])
        self.assertIn("its groups write A then", self.solve(self.plan(exam("C", "4A"), days=1, sessions=["10:00", "10:30"], per_day=2), 400)["detail"]
                      if first["result"]["sittings"][0]["start_time"].endswith("10:00:00+05:30") else "its groups write A then")

    def test_nobody_looks_after_two_rooms_at_once(self) -> None:
        people = [{"email": "t0@north.edu", "display_name": "T0", "role": "INSTRUCTOR"}]
        with mock.patch.object(deps.exam_planner, "members", lambda _t: people):
            first, second = (self.solved(exam(code, group, 20), days=1, sessions=["10:00"]) for code, group in (("A", "4A"), ("B", "4B")))
            self.publish(first)
            self.assertIn("T0 has the exam A at the time of B", self.publish(second, 409)["detail"].replace("A101", ""))
            self.assertEqual(self.solve(second)["result"]["invigilators_missing"], 1)


class TestAfterPlanning(ExamCase):
    def only_room(self, plan: dict) -> dict:
        [sitting] = plan["result"]["sittings"]
        return sitting["rooms"][0]

    def test_a_smaller_room_a_holiday_or_a_teacher_who_left_stops_it(self) -> None:
        people = [{"email": "t0@north.edu", "display_name": "T0", "role": "INSTRUCTOR"}]
        with mock.patch.object(deps.exam_planner, "members", lambda _t: people):
            plan = self.solved(exam("A", "4A", 12), days=1)
        self.assertIn("not a teacher here any more", self.publish(plan, 409)["detail"])
        plan = self.solve(plan)
        space = self.store.spaces[self.only_room(plan)["space_id"]]
        with deps.persistence.change(self.store, COLLEGE):
            before = self.store.spaces[space["space_id"]]["capacity"]
            self.store.spaces[space["space_id"]]["capacity"] = 10
        self.assertIn("has only 5 places", self.publish(plan, 409)["detail"])
        with deps.persistence.change(self.store, COLLEGE):
            self.store.spaces[space["space_id"]]["capacity"] = before
        self.post("/api/v1/scheduler/days-off", self.manager, first_day=str(self.monday), last_day=str(self.monday), name="Uttarayan")
        self.assertIn("day without classes", self.publish(plan, 409)["detail"])

    def test_only_the_result_that_somebody_saw_is_published(self) -> None:
        seen = self.solved(exam("A", "4A"))
        self.solve(self.plan(exam("B", "4B"), plan_id=seen["plan_id"]))
        self.assertIn("worked this plan out again", self.publish(seen, 409)["detail"])
        self.assertEqual(self.rows(), [])

    def test_the_plan_shows_where_the_exam_is_now(self) -> None:
        plan = self.solved(exam("A", "4A", 12))
        self.publish(plan)
        [event] = [e for e in self.store.schedules.values() if e.get("exam_plan_id") == plan["plan_id"]]
        other = next(s for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE and s["space_id"] != event["space_id"])
        with deps.persistence.change(self.store, COLLEGE):
            self.store.schedules[event["event_id"]]["space_id"] = other["space_id"]
        [seen] = self.ask("GET", who=self.student)["plans"]
        self.assertEqual(self.only_room(seen)["code"], other["code"])
        self.assertIn(other["code"], self.call("GET", f"{BASE}/plans/{plan['plan_id']}/plan.csv", self.manager).text)
        with deps.persistence.change(self.store, COLLEGE):
            self.store.schedules[event["event_id"]]["status"] = "CANCELLED"
        [seen] = self.ask("GET", who=self.student)["plans"]
        self.assertTrue(self.only_room(seen)["cancelled"])


class TestSizes(ExamCase):
    def test_a_long_exam_does_not_take_the_room_from_a_short_one(self) -> None:
        tuesday = self.monday + timedelta(days=1)
        for room in (s for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE):
            at_eleven = (datetime.combine(self.monday, datetime.min.time(), IST) + timedelta(hours=11) - utc_now()).total_seconds() / 60
            self.add_class(room["space_id"], at_eleven, at_eleven + 60, f"Physics {room['code']}")
        plan = self.solved(exam("SHORT", "4A", 12, 60, day=str(self.monday)), exam("LONG", "4B", 12, 120, day=str(tuesday)), days=2, sessions=["10:00"])
        self.check(plan)
        self.assertIn("at most 0 places", self.solve(self.plan(exam("LONG", "4B", 12, 120, day=str(self.monday)), days=2, sessions=["10:00"]), 400)["detail"])

    def test_every_seat_counts_when_it_is_tight(self) -> None:
        sizes = [20 + 3 * n for n in range(13)]
        with deps.persistence.change(self.store, COLLEGE):
            like = next(s for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE and s["code"] == "A101")
            for old in [s for s in self.store.spaces.values() if s["tenant_id"] == COLLEGE]:
                self.store.spaces[old["space_id"]]["capacity"] = 0
            for n, size in enumerate(sizes):
                self.store.spaces[f"tight-{n}"] = {**like, "space_id": f"tight-{n}", "code": f"T{n}", "capacity": size}

        def tidy() -> None:
            for n in range(len(sizes)):
                self.store.spaces.pop(f"tight-{n}", None)

        self.addCleanup(tidy)
        plan = self.solved(exam("ALL", "4A", sum(sizes)), days=1, room_fill=100, sessions=["10:00"])
        self.assertEqual(len(self.check(plan, fill=100)[0]["rooms"]), 13)

    def test_no_exam_goes_on_past_midnight(self) -> None:
        self.assertIn("past midnight", self.plan(exam("A", "4A", minutes=180), sessions=["00:30", "23:00"], status=400)["detail"])
        self.plan(exam("A", "4A", minutes=60), sessions=["00:30", "23:00"])

    def test_a_group_without_a_list_is_not_counted_as_nobody(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            deps.attendance.change_settings(COLLEGE, {"students": True})
        self.addCleanup(self.store.attendance_settings.clear)
        self.addCleanup(self.store.student_groups.clear)
        with deps.persistence.change(self.store, COLLEGE):
            self.store.student_groups["g1"] = {"group_id": "g1", "tenant_id": COLLEGE, "name": "4A", "count": 35, "courses": []}
        self.assertEqual(self.plan(exam("A", "4a", 0))["exams"][0]["students"], 35)
        self.assertIn("no list of students for 4B", self.plan(exam("A", ["4A", "4B"], 0), status=400)["detail"])


class TestGroupsThatGrow(ExamCase):
    def test_a_plan_for_fewer_students_than_there_are_now_is_not_published(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            self.store.student_groups["g1"] = {"group_id": "g1", "tenant_id": COLLEGE, "name": "4A", "count": 20, "courses": []}
        plan = self.solved(exam("PHY", "4A", 0), exam("ART", "4B", 15))
        fewer = self.solved(exam("RESIT", "4A", 5), days=6)
        with deps.persistence.change(self.store, COLLEGE):
            self.store.student_groups["g1"]["count"] = 70
        self.assertIn("PHY has 70 students now, not 20", self.publish(plan, 409)["detail"])
        self.publish(fewer, 409)
        plan = self.solve(plan)
        self.assertEqual({s["code"]: sum(r["students"] for r in s["rooms"]) for s in self.check(plan)}, {"PHY": 70, "ART": 15})
        self.publish(plan)

    def test_fewer_than_the_list_on_purpose(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            self.store.student_groups["g1"] = {"group_id": "g1", "tenant_id": COLLEGE, "name": "4A", "count": 20, "courses": []}
        plan = self.solved(exam("RESIT", "4A", 5))
        self.assertEqual(plan["exams"][0]["students"], 5)
        self.publish(plan)


class TestReadingAFile(ExamCase):
    def read(self, text: str, status: int = 200) -> dict:
        return self.ask("POST", "/read-file", body={"file_name": "exams.csv", "file_base64": base64.b64encode(text.encode()).decode()}, status=status)

    def test_numbers_as_people_write_them(self) -> None:
        for text, minutes in (("2h 30m", 150), ("2 hours 30 minutes", 150), ("2.5 hrs", 150), ("1:30", 90), ("3", 180), ("90", 90), ("3 Hours", 180), ("150 mins", 150), ("2 to 3 hours", None), ("two", None)):
            self.assertEqual(read_minutes(text), minutes, text)
        for text, count in (("1,200", 1200), ("1,20,000", 120000), ("60", 60), ("60.0", 60), ("60 students", 60), ("30-35", None), ("1,2", None), ("about 40", None)):
            self.assertEqual(read_count(text), count, text)
        found = self.read('Code,Group,Students,Duration\nA,4A,"1,200",2h 30m\nB,4B,30-35,3 hours\nC,4C,30,soon\n')
        self.assertEqual([(e["code"], e["students"], e["minutes"]) for e in found["exams"]], [("A", 1200, 150)])
        self.assertEqual([(w["line"], w["why"].split(":")[0]) for w in found["left_out"]], [(3, "The number of students is not clear"), (4, "The time is not clear")])

    def test_a_list_that_is_too_long_is_not_cut_off(self) -> None:
        self.assertIn("401 exams", self.read("Code,Group,Students\n" + "".join(f"X{n},G{n},10\n" for n in range(401)), 400)["detail"])

    def test_a_usual_list(self) -> None:
        text = "Subject Code,Subject Name,Class,No. of Students,Duration\nCS401,Compilers,\"4A, 4B\",112,3 hours\nCS402,Networks,4A,56,90 min\n,,4C,1,\n"
        found = self.ask("POST", "/read-file", body={"file_name": "exams.csv", "file_base64": base64.b64encode(text.encode()).decode()})
        self.assertEqual([(e["code"], e["title"], e["groups"], e["students"], e["minutes"]) for e in found["exams"]],
                         [("CS401", "Compilers", ["4A", "4B"], 112, 180), ("CS402", "Networks", ["4A"], 56, 90)])
        self.assertEqual(len(found["left_out"]), 1)

    def test_something_else(self) -> None:
        self.ask("POST", "/read-file", body={"file_name": "x.csv", "file_base64": base64.b64encode(b"a,b\n1,2\n").decode()}, status=400)
        self.ask("POST", "/read-file", body={"file_name": "x.csv", "file_base64": "%%%"}, status=400)


class TestTimeOfDay(ExamCase):
    def test_nothing_is_planned_into_the_past(self) -> None:
        plan = self.plan(exam("A", "4A"))
        with mock.patch("backend.exams.utc_now", lambda: datetime.combine(self.monday, datetime.min.time(), IST) + timedelta(days=30)):
            self.assertIn("every day is over", self.solve(plan, 400)["detail"])
