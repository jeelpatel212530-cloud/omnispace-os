"""Attendance: the code in class, corrections that students ask for, comparing, over time, and forecasts that say how sure they are."""

import random
import unittest
from datetime import timedelta, timezone
from unittest.mock import patch

from backend import deps
from backend.attendance import pack
from backend.core import iso_now, utc_now
from backend.forecast import chance_of_reaching, forecast
from tests.campus_case import COLLEGE
from tests.test_attendance import STUDENTS, AttendanceCase


class TestForecast(unittest.TestCase):
    def test_too_little_past_is_no_forecast(self) -> None:
        shown = forecast([80, 82, 81], 4)
        self.assertEqual((shown["enough"], shown["points"]), (False, []))
        self.assertIn("at least 8", shown["why"])

    def test_the_simplest_guess_stays_unless_something_is_better(self) -> None:
        dice = random.Random(3)  # noqa: S311
        walk = [70.0]
        for _ in range(40):
            walk.append(walk[-1] + dice.choice([-1, 1]))
        self.assertEqual(forecast(walk, 1)["method"], "last")
        noise = [75 + dice.uniform(-8, 8) for _ in range(40)]
        better = forecast(noise, 2)
        self.assertIn(better["method"], ("mean", "smoothed"))
        self.assertLess(better["off"], better["simplest_off"])

    def test_a_week_repeats(self) -> None:
        shown = forecast([90, 88, 85, 80, 60] * 8, 5, 5, 0, 100)
        self.assertEqual([p["value"] for p in shown["points"]], [90, 88, 85, 80, 60])

    def test_the_range_holds_what_it_promises(self) -> None:
        dice, inside, tried = random.Random(11), 0, 0  # noqa: S311
        for _ in range(400):
            row = [min(100.0, max(0.0, 78 + dice.gauss(0, 5))) for _ in range(24)]
            p = forecast(row[:-1], 1, 0, 0, 100)["points"][0]
            inside, tried = inside + (p["low"] <= row[-1] <= p["high"]), tried + 1
        self.assertGreater(inside / tried, 0.74)
        self.assertLess(inside / tried, 0.92)

    def test_it_stays_within_what_is_possible(self) -> None:
        for p in forecast([60, 65, 70, 75, 80, 85, 90, 95, 99], 6, 0, 0, 100)["points"]:
            self.assertTrue(0 <= p["low"] <= p["value"] <= p["high"] <= 100, p)

    def test_the_chance_of_one_student(self) -> None:
        self.assertEqual(chance_of_reaching(0, 20, 2, 75)["chance"], 0)
        self.assertGreater(chance_of_reaching(19, 20, 20, 75)["chance"], 95)
        middle = chance_of_reaching(15, 20, 20, 75)
        self.assertTrue(30 < middle["chance"] < 80 and middle["low"] < 75 < middle["high"], middle)
        self.assertLess(chance_of_reaching(15, 20, 20, 75, (1, 6))["chance"], middle["chance"])
        dice, inside = random.Random(5), 0  # noqa: S311
        for _ in range(600):  # students with a chance of their own to come
            p = dice.random()
            there, more = (sum(dice.random() < p for _ in range(20)) for _ in range(2))
            shown = chance_of_reaching(there, 20, 20, 75)
            inside += shown["low"] <= round(100 * (there + more) / 40) <= shown["high"]
        self.assertGreater(inside / 600, 0.76)


class TestCodeInClass(AttendanceCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.store.attendance_requests.clear)

    def test_a_student_checks_in_and_the_teacher_has_the_last_word(self) -> None:
        self.ready()
        event = self.lesson()
        self.ok("GET", f"/classes/{event}/code", self.teacher, status=400)
        self.ok("PUT", f"/classes/{event}/code", self.teacher, {"on": True})
        shown = self.ok("GET", f"/classes/{event}/code", self.teacher)
        self.assertEqual((shown["came"], shown["of"]), (0, 4))
        self.assertTrue(0 < shown["seconds"] <= 20 and shown["path"].startswith("M"))
        done = self.ok("POST", "/mine/scan", self.student, {"code": shown["link"]})
        self.assertEqual(done["course"], "DBMS")
        self.ok("POST", "/mine/scan", self.student, {"code": shown["link"]})  # twice does no harm
        self.assertEqual(self.ok("GET", f"/classes/{event}/code", self.teacher)["came"], 1)
        self.assertEqual(self.marks(event), {"1": "P", "2": None, "3": None, "4": None})
        self.assertTrue(self.ok("GET", f"/classes/{event}", self.teacher)["by_code"])
        self.take(event, _1="A", _2="P", _3="P", _4="P")
        self.ok("POST", "/mine/scan", self.student, {"code": shown["link"]})
        self.assertEqual(self.marks(event)["1"], "A")

    def test_the_code_ends_with_the_class_in_every_time_zone(self) -> None:
        self.ready()
        for hours in (-5, 5.5):
            zone = timezone(timedelta(hours=hours))
            event = self.lesson()
            self.store.schedules[event]["end_time"] = (utc_now() + timedelta(minutes=30)).astimezone(zone).isoformat()
            self.ok("PUT", f"/classes/{event}/code", self.teacher, {"on": True})
            self.ok("POST", "/mine/scan", self.student, {"code": self.ok("GET", f"/classes/{event}/code", self.teacher)["link"]})
            later = utc_now() + timedelta(minutes=60)
            key = self.store.attendance_settings[COLLEGE]["codes"][event]["key"]
            with patch("backend.attendance_codes.utc_now", return_value=later):
                code = deps.attendance_codes._code(key, int(later.timestamp()) // 20)
                self.assertIn("not shown", self.ok("POST", "/mine/scan", self.student, {"code": f"x?attend={event}.{code}"}, 400)["detail"])

    def test_an_old_a_wrong_and_a_stopped_code(self) -> None:
        self.ready()
        event = self.lesson()
        self.ok("PUT", f"/classes/{event}/code", self.teacher, {"on": True})
        link = self.ok("GET", f"/classes/{event}/code", self.teacher)["link"]
        with patch("backend.attendance_codes.utc_now", return_value=utc_now() + timedelta(seconds=61)):
            self.assertIn("changed", self.ok("POST", "/mine/scan", self.student, {"code": link}, 400)["detail"])
        self.assertIn("changed", self.ok("POST", "/mine/scan", self.student, {"code": f"x?attend={event}.ümlaut"}, 400)["detail"])
        self.assertIn("not on the list", self.ok("POST", "/mine/scan", self.manager, {"code": link}, 403)["detail"])
        self.ok("PUT", f"/classes/{event}/code", self.teacher, {"on": False})
        self.assertIn("not shown", self.ok("POST", "/mine/scan", self.student, {"code": link}, 400)["detail"])
        self.ok("PUT", f"/classes/{event}/code", self.student, {"on": True}, 403)
        self.ok("PUT", f"/classes/{self.lesson(-90, -40)}/code", self.teacher, {"on": True}, 400)
        self.assertNotIn("codes", self.ok("GET", "/settings"))


class TestCorrections(AttendanceCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.store.attendance_requests.clear)
        self.group = self.ready()
        self.event = self.lesson()
        self.take(self.event, _1="A", _2="P", _3="P", _4="P")

    def last(self) -> dict:
        return self.ok("GET", "/mine", self.student)["classes"][0]

    def test_asked_and_accepted(self) -> None:
        mine = self.last()
        self.assertEqual((mine["mark"], mine["can_ask"], mine["asked"]), ("A", True, None))
        self.ok("POST", "/mine/ask", self.student, {"record_id": mine["record_id"], "wants": "P"})
        self.assertEqual(self.last()["asked"], "WAITING")
        self.ok("POST", "/mine/ask", self.student, {"record_id": mine["record_id"], "wants": "P"}, 400)
        self.assertEqual(self.ok("GET", "/alerts", self.teacher)["waiting"], 1)
        self.assertEqual(self.ok("GET", "/alerts", self.student)["waiting"], 0)
        (one,) = self.ok("GET", "/requests", self.teacher)["requests"]
        self.assertEqual((one["name"], one["was"], one["wants"]), ("Asha Rao", "A", "P"))
        self.assertEqual(self.marks(self.event)["1"], "A")  # nothing changes before somebody decides
        self.ok("POST", f"/requests/{one['request_id']}", self.student, {"accept": True}, 403)
        self.ok("POST", f"/requests/{one['request_id']}", self.teacher, {"accept": True})
        self.assertEqual((self.last()["mark"], self.last()["asked"]), ("P", "ACCEPTED"))
        self.assertEqual(self.ok("GET", "/mine", self.student)["courses"][0]["percent"], 100)
        self.ok("POST", f"/requests/{one['request_id']}", self.teacher, {"accept": False}, 400)

    def test_a_newer_mark_is_not_overwritten_unseen(self) -> None:
        ask = {"record_id": self.last()["record_id"], "wants": "P"}
        self.ok("POST", "/mine/ask", self.student, ask)
        (one,) = self.ok("GET", "/requests", self.teacher)["requests"]
        self.take(self.event, _1="E", _2="P", _3="P", _4="P")
        self.assertIn("corrected since", self.ok("POST", f"/requests/{one['request_id']}", self.teacher, {"accept": True, "seen": one["was"]}, 409)["detail"])
        self.assertEqual(self.last()["mark"], "E")
        (one,) = self.ok("GET", "/requests", self.teacher)["requests"]
        self.assertEqual(one["was"], "E")
        self.ok("POST", f"/requests/{one['request_id']}", self.teacher, {"accept": True, "seen": "E"})
        self.assertEqual(self.last()["mark"], "P")

    def test_what_the_teacher_has_corrected_already_waits_for_nobody(self) -> None:
        self.ok("POST", "/mine/ask", self.student, {"record_id": self.last()["record_id"], "wants": "P"})
        self.take(self.event, _1="P", _2="P", _3="P", _4="P")
        self.assertEqual((self.ok("GET", "/requests", self.teacher)["requests"], self.ok("GET", "/alerts", self.teacher)["waiting"], self.last()["asked"]), ([], 0, "ACCEPTED"))

    def test_declined_and_not_for_ever(self) -> None:
        for _ in range(2):
            self.ok("POST", "/mine/ask", self.student, {"record_id": self.last()["record_id"], "wants": "L"})
            self.ok("POST", f"/requests/{self.ok('GET', '/requests')['requests'][0]['request_id']}", body={"accept": False})
        self.assertEqual((self.last()["mark"], self.last()["asked"]), ("A", "DECLINED"))
        self.assertIn("talk to them", self.ok("POST", "/mine/ask", self.student, {"record_id": self.last()["record_id"], "wants": "L"}, 400)["detail"])

    def test_only_about_oneself_and_gone_with_the_student(self) -> None:
        self.ok("POST", "/mine/ask", self.teacher, {"record_id": self.last()["record_id"], "wants": "P"}, 400)
        self.ok("POST", "/mine/ask", self.student, {"record_id": "x:y", "wants": "P"}, 400)
        self.ok("POST", "/mine/ask", self.student, {"record_id": self.last()["record_id"], "wants": "P"})
        self.assertNotIn("Asha", str(self.store.attendance_requests))
        self.ok("POST", f"/groups/{self.group}/student", body={"roll": "21CS001", "remove": True, "forget": True})
        self.assertEqual(len(self.store.attendance_requests), 0)

    def test_another_teacher_does_not_see_it(self) -> None:
        self.ok("PUT", f"/groups/{self.group}", body={"name": "CSE 4A", "courses": [{"course": "DBMS", "teacher": "someone@example.com"}]})
        self.ok("POST", "/mine/ask", self.student, {"record_id": self.last()["record_id"], "wants": "P"})
        self.assertEqual(self.ok("GET", "/requests", self.teacher)["requests"], [])
        self.ok("POST", f"/requests/{next(iter(self.store.attendance_requests))}", self.teacher, {"accept": True}, 403)

    def test_old_questions_go(self) -> None:
        self.ok("POST", "/mine/ask", self.student, {"record_id": self.last()["record_id"], "wants": "P"})
        self.assertEqual(deps.attendance_codes.too_old(COLLEGE), [])
        with patch("backend.attendance_codes.utc_now", return_value=utc_now() + timedelta(days=31)):
            self.assertEqual(len(deps.attendance_codes.too_old(COLLEGE)), 1)


class TestSideBySide(AttendanceCase):
    def setUp(self) -> None:
        super().setUp()
        self.one = self.ready()
        self.ok("PUT", f"/groups/{self.one}", body={"name": "CSE 4A", "department": "Computing"})
        self.two = self.ok("POST", "/groups", body={"name": "ME 2B", "department": "Mechanics", "courses": [{"course": "Statics", "teacher": self.teacher_email}]})["group_id"]
        self.assertEqual(self.ok("PUT", f"/groups/{self.two}", body={"name": "ME 2B", "department": "computing"})["department"], "Computing")
        self.ok("PUT", f"/groups/{self.two}", body={"name": "ME 2B", "department": "Mechanics"})

    def test_a_department_is_not_needed(self) -> None:
        self.ok("POST", "/groups", body={"name": "EE 1A"})  # an old group has none at all
        self.assertEqual(self.ok("PUT", f"/groups/{self.one}", body={"name": "CSE 4A", "department": ""})["department"], "")

    def held(self, group: str, course: str, days_ago: int, there: int, of: int = 40) -> None:
        start, key = utc_now() - timedelta(days=days_ago), f"old-{len(self.store.attendance_records)}:{group}"
        self.store.attendance_records[key] = {
            "record_id": key, "tenant_id": COLLEGE, "event_id": key, "group_id": group, "course": course, "space_id": "A101", "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=1)).isoformat(), "state": "TAKEN", "marks": pack({f"r{n}": "P" if n < there else "A" for n in range(of)}), "came": "", "changes": [], "taken_at": iso_now()}

    def test_a_clear_difference_and_one_that_can_be_chance(self) -> None:
        for n in range(20):
            self.held(self.one, "DBMS", 2 + n, 36 - n % 3)
            self.held(self.two, "Statics", 2 + n, 24 + n % 3)
        shown = self.ok("GET", "/compare", by="department")
        self.assertEqual([(r["name"], r["clear"]) for r in shown["rows"]], [("Mechanics", "LOWER"), ("Computing", "HIGHER")])
        self.assertTrue(all(r["low"] <= r["percent"] <= r["high"] for r in shown["rows"]))
        self.assertEqual(len(self.ok("GET", "/compare", by="weekday")["rows"]), 7)
        self.assertEqual({r["clear"] for r in self.ok("GET", "/compare", by="weekday")["rows"]}, {""})
        self.assertIn("Mechanics,20,", self.call("GET", "/api/v1/attendance/north-college/compare.csv", self.admin, by="department").text)

    def test_who_sees_what(self) -> None:
        self.held(self.one, "DBMS", 3, 30)
        self.held(self.two, "Statics", 3, 20)
        self.ok("PUT", f"/groups/{self.one}", body={"name": "CSE 4A", "courses": [{"course": "DBMS", "teacher": "someone@example.com"}]})
        self.assertEqual([r["name"] for r in self.ok("GET", "/compare", self.teacher, by="group")["rows"]], ["ME 2B"])
        self.ok("GET", "/compare", self.teacher, by="teacher", status=403)
        self.ok("GET", "/over-time", self.teacher, group_id=self.one, status=403)
        for who in (self.student, self.manager):
            self.ok("GET", "/compare", who, status=403)
            self.ok("GET", "/over-time", who, status=403)

    def test_over_time_with_a_forecast_until_the_end_of_the_term(self) -> None:
        for week in range(1, 13):
            for n in range(3):
                self.held(self.one, "DBMS", 7 * week + n % 2, 30 + week % 2)
        shown = self.ok("GET", "/over-time", step="week")
        self.assertGreaterEqual(len(shown["points"]), 11)
        self.assertEqual(len(shown["forecast"]["points"]), 4)
        self.assertGreater(shown["forecast"]["points"][0]["from"], shown["points"][-1]["from"])
        self.ok("PUT", "/settings", body={"term_first": "2020-01-01", "term_last": "2020-06-01"})
        self.assertEqual(self.ok("GET", "/over-time", step="week", first=(utc_now() - timedelta(days=100)).date().isoformat())["forecast"]["points"], [])
        self.assertIn("begin before", self.ok("PUT", "/settings", body={"term_first": "2021-01-01"}, status=400)["detail"])

    def test_a_semester_is_half_a_year(self) -> None:
        for week in range(1, 13):
            self.held(self.one, "DBMS", 7 * week, 30)
        shown = self.ok("GET", "/over-time", step="semester")
        self.assertTrue(shown["points"])
        self.assertTrue(all(p["from"][5:] in ("01-01", "07-01") for p in shown["points"]), shown["points"])
        self.assertEqual(sum(p["classes"] for p in shown["points"]), shown["classes"])
        self.assertEqual(shown["forecast"]["points"], [])  # two halves of a year say nothing about the next one
        self.assertIn("semester", self.ok("GET", "/over-time", step="year", status=400)["detail"])

    def test_the_forecast_begins_after_the_weeks_that_have_been(self) -> None:
        for week in range(1, 13):
            for n in range(1 if week <= 2 else 3):  # the last two weeks have too few classes to count on
                self.held(self.one, "DBMS", 7 * week + n % 2, 30 + week % 2)
        shown = self.ok("GET", "/over-time", step="week")
        ahead = [p["from"] for p in shown["forecast"]["points"]]
        self.assertEqual(len(ahead), 4)
        self.assertFalse(set(ahead) & {p["from"] for p in shown["points"]})
        self.assertGreater(ahead[0], (utc_now() - timedelta(days=8)).date().isoformat())

    def test_the_assistant_says_the_same(self) -> None:
        for n in range(8):
            self.held(self.one, "DBMS", 2 + n, 36)
            self.held(self.two, "Statics", 2 + n, 24)
        self.take(self.lesson(), _1="A", _2="P", _3="P", _4="P")

        def say(text: str, who: dict) -> str:
            res = self.call("POST", "/api/v1/copilot/chat", who, {"tenant_id": COLLEGE, "role": "CENTRAL_ADMIN", "prompt": text})
            self.assertEqual(res.status_code, 200, res.text)
            return str(res.json())

        self.assertIn("Asha Rao", say("Show students whose attendance is below 75%.", self.admin))
        self.assertIn("Mechanics 60.0%", say("Compare department-wise attendance.", self.admin))
        self.assertIn("on average", say("How does attendance develop each week?", self.admin))
        self.assertNotIn("Asha", say("Show students whose attendance is below 75%.", self.student))


class TestOutlook(AttendanceCase):
    def test_what_is_still_possible(self) -> None:
        group = self.ready()
        roll = STUDENTS[0][0]
        for n in range(6):
            key = f"old-{n}:{group}"
            start = utc_now() - timedelta(days=2 + n)
            self.store.attendance_records[key] = {"record_id": key, "tenant_id": COLLEGE, "event_id": f"old-{n}", "group_id": group, "course": "DBMS", "space_id": "A101", "start_time": start.isoformat(),
                                                  "end_time": start.isoformat(), "state": "TAKEN", "marks": pack({roll: "A" if n else "P"}), "came": "", "changes": []}
        self.store.attendance_totals[f"{group}:dbms"] = {"total_id": f"{group}:dbms", "tenant_id": COLLEGE, "group_id": group, "course": "DBMS", "classes": 6, "sums": f"{roll}=1,0,0,5"}
        for day in range(1, 4):
            self.lesson(1440 * day, 1440 * day + 50)
        course = self.ok("GET", "/mine", self.student)["courses"][0]
        self.assertEqual((course["outlook"]["left"], course["outlook"]["can_reach"], course["outlook"]["chance"]), (3, False, 0))
        self.assertEqual([c["course"] for c in self.ok("GET", "/alerts", self.student)["low"]], ["DBMS"])
        low = self.ok("GET", f"/groups/{group}/insights")["students"][0]["low"][0]
        self.assertEqual(low["outlook"]["left"], 3)


if __name__ == "__main__":
    unittest.main()
