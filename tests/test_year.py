"""The year calendar: days on and off, weekly days off, extra working days and events, and that every part agrees with it."""

import json
import random
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from backend import deps, festive_days
from backend.core import parse_iso
from backend.days_off import WEEKLY, names_on
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import IST
from tests.test_days_off import DaysOffCase

YEAR = f"/api/v1/year/{COLLEGE}"
NODE = shutil.which("node")


class YearCase(DaysOffCase):
    LINES = ("Maths,A101,Mon/Wed,09:00,10:00", "Physics,S101,Wed,11:00,12:00")

    def ask(self, method: str, rest: str = "", body: dict | None = None, who: dict | None = None, status: int = 200, **query) -> dict:
        res = self.call(method, YEAR + rest, who or self.manager, body, **query)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def add_entry(self, kind: str, first, last=None, name: str = "Something", status: int = 200, who: dict | None = None, **more) -> dict:
        return self.ask("POST", "/entries", {"kind": kind, "name": name, "first_day": str(first), "last_day": str(last or first), **more}, who, status)

    def year(self, who: dict | None = None, of: int = 0) -> dict:
        return self.ask("GET", who=who, year=of)


class TestClasses(YearCase):
    def test_a_holiday_here_and_there_is_one_and_the_same(self) -> None:
        self.list_of(*self.LINES)
        done = self.add_entry("holiday", self.wednesday, name="Founders' day")
        self.assertEqual(done["classes"], 2)
        self.assertNotIn(("Maths", 2), self.held())
        self.assertEqual([d["name"] for d in self.state()["active_org"]["days_off"]], ["Founders' day"])  # the list of the timetable
        older = self.off(self.monday, name="From the timetable")["day_off"]["day_id"]
        names = [e["name"] for e in self.year(self.student, self.monday.year)["entries"]] + [e["name"] for e in self.year(self.student, self.wednesday.year)["entries"]]
        self.assertTrue({"Founders' day", "From the timetable"} <= set(names))
        self.assertEqual(self.ask("DELETE", f"/entries/{older}")["classes"], 1)

    def test_other_days_for_a_holiday(self) -> None:
        self.list_of(*self.LINES)
        day = self.add_entry("holiday", self.wednesday, name="Holi")["entry"]["day_id"]
        done = self.ask("PUT", f"/entries/{day}", {"name": "Holi", "first_day": str(self.monday)})
        self.assertEqual((done["paused"], done["back"], done["entry"]["day_id"]), (1, 2, day))
        self.assertEqual(self.held(), [("Maths", 2), ("Physics", 2), ("Maths", 7), ("Maths", 9), ("Physics", 9)])

    def test_the_days_of_the_week_without_classes(self) -> None:
        self.list_of(*self.LINES)
        everything = self.held()
        self.assertNotIn("rest_days", self.store.organizations[COLLEGE])  # nobody has chosen one, so nothing stops by itself
        done = self.ask("PUT", body={"year_begins": 6, "rest_days": [2, 6]})
        self.assertEqual((done["paused"], self.held()), (4, [("Maths", 0), ("Maths", 7)]))
        self.assertEqual(self.ask("PUT", body={"year_begins": 6, "rest_days": [6]})["back"], 4)
        self.assertEqual(self.held(), everything)

    def test_the_second_and_the_fourth_wednesday(self) -> None:
        self.list_of(*self.LINES)
        week = (self.wednesday.day + 6) // 7
        done = self.ask("PUT", body={"rest_days": [6], "rest_some": {"2": [week]}})
        self.assertEqual(done["paused"], 2)  # not the Wednesday after it
        self.assertEqual([d for _, d in self.held() if d in (2, 9)], [9, 9])

    def test_an_extra_working_day_beats_both(self) -> None:
        self.list_of(*self.LINES)
        self.add_entry("vacation", self.monday, self.monday + timedelta(days=6), "Winter break")
        self.assertEqual(self.held(), [("Maths", 7), ("Maths", 9), ("Physics", 9)])
        done = self.add_entry("working", self.wednesday, name="Works in place of Saturday")
        self.assertEqual(done["classes"], 2)
        self.assertIn(("Maths", 2), self.held())
        self.ask("PUT", body={"rest_days": [2]})
        self.assertIn(("Maths", 2), self.held())
        self.assertNotIn(("Maths", 9), self.held())
        self.ask("DELETE", f"/entries/{done['entry']['day_id']}")
        self.assertNotIn(("Maths", 2), self.held())

    def test_a_timetable_that_comes_later_knows_all_of_it(self) -> None:
        self.ask("PUT", body={"rest_days": [2]})
        self.add_entry("working", self.wednesday, name="Extra day")
        self.list_of(*self.LINES)
        self.assertEqual(self.held(), [("Maths", 0), ("Maths", 2), ("Physics", 2), ("Maths", 7)])

    def test_an_event_changes_nothing_about_classes(self) -> None:
        self.list_of(*self.LINES)
        before = self.held()
        self.add_entry("event", self.wednesday, name="Annual function", start="17:30", end="21:00", place="Main auditorium")
        self.assertEqual((self.held(), names_on(self.store.organizations[COLLEGE], self.wednesday)), (before, []))

    def test_exams_agree(self) -> None:
        planner, org = deps.exam_planner, self.store.organizations[COLLEGE]
        sunday = self.monday + timedelta(days=6)
        plan = {"first_day": str(self.monday), "last_day": str(sunday), "settings": {"sessions": ["09:00"], "sundays": False, "room_fill": 100, "only_exam_rooms": False}}
        days = lambda: {(parse_iso(str(s.start)) if isinstance(s.start, str) else s.start).astimezone(IST).date() for s in planner._slots(COLLEGE, plan, {60})}  # noqa: E731
        self.assertEqual(days(), {self.monday + timedelta(days=n) for n in range(6)})
        org["rest_days"] = [5, 6]
        self.assertNotIn(self.monday + timedelta(days=5), days())
        org["work_days"] = [{"day_id": "x", "first_day": str(sunday), "last_day": str(sunday), "name": "Extra"}]
        self.assertIn(sunday, days())
        plan["settings"]["sundays"] = True  # exams also on the weekly day off
        self.assertEqual(len(days()), 7)


class TestTheCalendar(YearCase):
    def test_a_year_that_begins_in_june(self) -> None:
        self.ask("PUT", body={"year_begins": 6, "rest_days": [6], "rest_some": {"5": [2, 4]}})
        shown = self.year(self.student, 2027)
        self.assertEqual((shown["first_day"], shown["last_day"], shown["rest_days"], shown["rest_some"]), ("2027-06-01", "2028-05-31", [6], {"5": [2, 4]}))
        running = self.year()
        self.assertLessEqual(running["first_day"], running["today"])
        self.assertGreaterEqual(running["last_day"], running["today"])

    def test_events(self) -> None:
        day = self.add_entry("event", "2027-02-12", name="Annual  function", start="17:30", place="Main auditorium")["entry"]
        self.assertEqual(day["name"], "Annual function")
        self.ask("PUT", f"/entries/{day['day_id']}", {"name": "Annual function", "first_day": "2027-02-13", "last_day": "2027-02-14", "start": "18:00", "place": "Open-air theatre"})
        [shown] = self.year(self.student, 2027)["entries"]
        self.assertEqual((shown["kind"], shown["first_day"], shown["last_day"], shown["start"], shown["place"], shown["fits"]), ("event", "2027-02-13", "2027-02-14", "18:00", "Open-air theatre", "stage"))
        self.ask("DELETE", f"/entries/{day['day_id']}")
        self.assertEqual(self.year(of=2027)["entries"], [])

    def test_what_is_refused(self) -> None:
        for body, words in (({"start": "25:00"}, "17:30"), ({"end": "18:00"}, "begins"), ({"start": "18:00", "end": "17:00"}, "ends before"), ({"name": "  "}, "name"), ({"first_day": "soon"}, "not a date"),
                            ({"last_day": "2027-02-01"}, "before the first"), ({"last_day": "2027-12-12"}, "days long"), ({"kind": "party"}, "Choose")):
            with self.subTest(body):
                said = self.ask("POST", "/entries", {"kind": "event", "name": "Annual function", "first_day": "2027-02-12", **body}, status=400)["detail"]
                self.assertIn(words, said)
        for body in ({"rest_days": list(range(7))}, {"rest_days": [7]}, {"rest_some": {"5": [6]}}, {"rest_some": {"9": [1]}}, {"rest_some": {"5": []}}, {"year_begins": 13}):
            self.ask("PUT", body=body, status=400)
        self.ask("GET", status=400, year=1800)

    def test_who_may(self) -> None:
        for who in (self.teacher, self.student):
            self.add_entry("event", "2027-02-12", who=who, status=403)
            self.ask("PUT", body={"rest_days": [6]}, who=who, status=403)
            self.ask("POST", "/take", {"items": []}, who, 403)
            self.assertNotIn("ideas", self.year(who))
        day = self.add_entry("event", "2027-02-12")["entry"]["day_id"]
        self.ask("DELETE", f"/entries/{day}", who=self.student, status=403)
        stranger = self.login("CENTRAL_ADMIN", "apex-coaching")
        for method, rest, body in (("GET", "", None), ("PUT", "", {"rest_days": [6]}), ("POST", "/entries", {"name": "x", "first_day": "2027-02-12"}), ("DELETE", f"/entries/{day}", None)):
            self.ask(method, rest, body, stranger, 403)

    def test_festivals_from_the_list(self) -> None:
        ideas = {(i["key"], i["first_day"]) for i in self.year(of=2027)["ideas"]}
        self.assertIn(("diwali", "2027-10-29"), ideas)
        items = [{"key": "diwali", "year": 2027, "kind": "holiday", "animate": True}, {"key": "onam", "year": 2027, "kind": "event", "animate": True}]
        self.assertEqual(self.ask("POST", "/take", {"items": items}, self.admin)["added"], ["Diwali", "Onam"])
        found = {e["name"]: e for e in self.year(of=2027)["entries"]}
        self.assertEqual((found["Diwali"]["kind"], found["Diwali"]["animation"]["scene"], found["Onam"]["kind"], found["Onam"]["animation"]["scene"]), ("holiday", "diwali", "event", "boats"))
        self.assertTrue(next(i for i in self.year(of=2027)["ideas"] if i["key"] == "diwali")["there"])
        # The facility manager looks after the calendar, but not after the look of the institution
        self.ask("POST", "/take", {"items": [{"key": "christmas", "year": 2027, "kind": "event", "animate": True}]})
        self.assertIsNone(next(e for e in self.year(of=2027)["entries"] if e["name"] == "Christmas")["animation"])
        self.ask("POST", "/take", {"items": [{"key": "onam", "year": 2028, "kind": "event"}]}, status=404)  # no checked date

    def test_the_assistant_knows_events_and_weekly_days_off(self) -> None:
        day = self.wednesday
        self.add_entry("event", day, name="Annual function 2027", start="17:30", place="Main auditorium")
        for text in ("when is the annual function?", "Where is the annual function?"):
            answer = self.post("/api/v1/copilot/chat", self.student, prompt=text).json()["response"]
            self.assertIn(f"{day:%a} {day.day} {day:%b} at 17:30, Main auditorium", answer)
        self.ask("PUT", body={"rest_days": [day.weekday()]})
        answer = self.post("/api/v1/copilot/chat", self.student, prompt=f"is {day.day} {day:%B} a holiday?").json()["response"]
        self.assertIn("weekly day off", answer)


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_the_screens_follow_the_same_rule_as_the_server() -> None:
    """dayOff() of frontend/app.js against names_on(), for calendars by chance."""
    chance, cases = random.Random(30), []
    start = date(2027, 1, 1)
    for _ in range(40):
        spans = lambda n: [{"name": f"Day {chance.randint(1, 9)}", "first_day": str(a := start + timedelta(days=chance.randint(0, 80))), "last_day": str(a + timedelta(days=chance.randint(0, 9)))} for _ in range(n)]  # noqa: E731, F821
        org = {"days_off": spans(chance.randint(0, 5)), "work_days": spans(chance.randint(0, 3))}
        if chance.random() < 0.8:
            org.update(rest_days=chance.sample(range(7), chance.randint(0, 3)), rest_some={str(d): chance.sample(range(1, 6), 2) for d in chance.sample(range(7), chance.randint(0, 2))})
        days = [start + timedelta(days=n) for n in range(90)]
        cases.append({"org": org, "days": list(map(str, days)), "names": [", ".join(names_on(org, d)) for d in days]})
    source = (Path(__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
    rule = re.search(r"^function dayOff\(.*?^}", source, re.MULTILINE | re.DOTALL)
    assert rule
    script = f"const state = {{ data: {{ active_org: null }} }}; {rule[0]}; const cases = {json.dumps(cases)}; console.log(JSON.stringify(cases.map((c) => {{ state.data.active_org = c.org; return c.days.map((d) => dayOff(d)); }})));"
    assert json.loads(subprocess.check_output([NODE, "-e", script], text=True, timeout=60)) == [c["names"] for c in cases]
    assert any(WEEKLY in c["names"] for c in cases)


def test_every_date_has_a_source_and_is_a_date() -> None:
    for d in festive_days.DAYS:
        assert bool(d.fixed) != bool(d.dates), d.key
        for year in (2027, 2028, 2031):
            day = festive_days.on(d.key, year)
            if day is None:
                assert not d.fixed
                continue
            assert day["first_day"] <= day["last_day"] and day["source"], d.key
            assert (date.fromisoformat(day["last_day"]) - date.fromisoformat(day["first_day"])).days < 125, d.key
        assert not d.dates or 2027 in d.dates
    south, north = (festive_days.on("winter", 2027, zone) for zone in ("Australia/Sydney", "Europe/London"))
    assert south and north and (south["first_day"], north["first_day"]) == ("2027-06-01", "2027-12-01")
