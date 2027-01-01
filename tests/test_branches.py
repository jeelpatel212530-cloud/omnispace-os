"""Branches of one organisation: who gets in where, whose clock counts, and that everything else stays apart (backend/branches.py)."""

from __future__ import annotations

import re
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import backend.main as main_mod
from backend import branches as rules
from backend import deps
from backend.campus_computers import computers
from backend.core import campus_timezone_name, parse_iso, utc_now
from tests.campus_case import COLLEGE, CampusCase
from tests.test_access_control import HOME, OTHER, api_routes, fill

BASE = f"/api/v1/branches/{COLLEGE}"
INDIA = {"name": "Ahmedabad", "country": "IN", "city": "Ahmedabad", "timezone": "Asia/Kolkata"}
LONDON = {"name": "London", "country": "GB", "city": "London", "address": "1 Example Street"}
MARK = "ONLY-FOR-LONDON"


class BranchCase(CampusCase):
    """North College with a second branch in London: one building, one room, an admin and a teacher of its own."""

    def setUp(self) -> None:
        super().setUp()
        self.ok(self.call("PATCH", f"{BASE}/{COLLEGE}", self.admin, INDIA))
        self.london = self.add(**LONDON, admin_email="head@london.example")
        self.head_there = self.login("CENTRAL_ADMIN", self.london, "head@london.example")
        self.teacher_there = self.login("INSTRUCTOR", self.london, "teacher@london.example")
        self.building = self.ok(self.call("POST", f"/api/v1/campus/{self.london}/buildings", self.head_there, {"tenant_id": self.london, "role": "", "name": "Thames House", "floors_count": 1}))["building"]["building_id"]
        self.room_there = self.ok(self.call("POST", f"/api/v1/spatial/{self.london}/units", self.head_there, {
            "tenant_id": self.london, "role": "", "building_id": self.building, "floor_number": 1, "code": "A101", "name": MARK, "capacity": 50}))["space_id"]

    def ok(self, res):
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def add(self, name: str, **details) -> str:
        return self.ok(self.call("POST", BASE, self.admin, {**details, "name": name}))["tenant_id"]

    def cards(self, who: dict, at: str = COLLEGE) -> dict:
        return {c["name"]: c for c in self.ok(self.call("GET", f"/api/v1/branches/{at}", who))["branches"]}

    def state_of(self, who: dict, branch: str, **headers):
        return self.call("GET", "/api/v1/state", {**who, **headers}, tenant_id=branch)


class TestOneCampus(CampusCase):
    def test_an_organisation_with_one_campus_sees_nothing_of_it(self) -> None:
        self.assertEqual(self.state()["branch"], {"several": False, "country": ""})
        only = self.call("GET", BASE, self.student).json()
        self.assertEqual([(c["is_main"], c["my_role"], c["timezone"]) for c in only["branches"]], [(True, "STANDARD_USER", "Asia/Kolkata")])
        self.assertFalse(only["may_add"])
        self.assertTrue(self.call("GET", BASE, self.admin).json()["may_add"])

    def test_the_main_branch_says_first_where_it_is(self) -> None:
        self.assertIn("main branch", self.call("POST", BASE, self.admin, LONDON).json()["detail"])


class TestAdding(BranchCase):
    def test_a_branch_has_its_own_clock_and_the_settings_of_the_organisation(self) -> None:
        org = self.store.organizations[self.london]
        self.assertEqual((org["group"], org["timezone"], org["name"]), (COLLEGE, "Europe/London", "North College, London"))
        self.assertEqual(self.ok(self.state_of(self.head_there, self.london))["timezone"], "Europe/London")
        self.assertEqual(self.state()["timezone"], "Asia/Kolkata")
        cards = self.cards(self.admin)
        self.assertEqual(list(cards), ["Ahmedabad", "London"])
        self.assertEqual((cards["London"]["buildings"], cards["London"]["rooms"], cards["London"]["people"], cards["London"]["country_name"]), (1, 1, 1, "United Kingdom"))
        self.assertEqual(cards["London"]["local_time"], utc_now().astimezone(ZoneInfo("Europe/London")).strftime("%Y-%m-%dT%H:%M"))
        self.assertTrue(cards["London"]["place_is_guessed"])
        self.assertEqual(cards["London"]["on_map"], [51.51, -0.13])

    def test_only_admins_of_the_main_branch_add_change_and_close(self) -> None:
        for who in (self.manager, self.teacher, self.student, self.head_there, self.teacher_there, self.login("CENTRAL_ADMIN", OTHER, "a@other.example")):
            for method, path, body in (("POST", BASE, {**LONDON, "name": "Dubai", "country": "AE"}), ("PATCH", f"{BASE}/{self.london}", {"name": "Mine"}), ("POST", f"{BASE}/{self.london}/closed", {"closed": True}),
                                       ("POST", f"{BASE}/move-building", {"building_id": "arts", "to": self.london}), ("POST", f"/api/v1/branches/{self.london}", {**LONDON, "name": "Dubai", "country": "AE"})):
                self.assertEqual(self.call(method, path, who, body).status_code, 403, f"{method} {path}")
        self.assertEqual(len(self.cards(self.admin)), 2)

    def test_the_admin_of_a_branch_changes_its_own_details(self) -> None:
        self.ok(self.call("PATCH", f"/api/v1/branches/{self.london}/{self.london}", self.head_there, {"address": "2 Example Street", "latitude": 51.5, "longitude": -0.1, "rest_days": [5, 6]}))
        card = self.cards(self.student)["London"]
        self.assertEqual((card["address"], card["on_map"], card["place_is_guessed"], card["rest_days"]), ("2 Example Street", [51.5, -0.1], False, [5, 6]))

    def test_what_is_refused(self) -> None:
        for body, said in (
            ({**LONDON}, "already a branch"), ({"name": "X", "country": "XX"}, "Choose the country"), ({"name": "New York", "country": "US"}, "several time zones"),
            ({"name": "X", "country": "GB", "timezone": "Europe/Nowhere"}, "not a time zone"), ({"name": "", "country": "GB"}, "Give the branch a name"),
            ({"name": "X", "country": "GB", "latitude": 51.0}, "both the latitude"), ({"name": "X", "country": "GB", "rest_days": list(range(7))}, "At least one day"),
            ({"name": "X", "country": "GB", "server": "http://inside"}, "own server like https"), ({"name": "X", "country": "GB", "admin_email": "owner@example.com"}, "already used"),
        ):
            res = self.call("POST", BASE, self.admin, body)
            self.assertIn(res.status_code, (400, 409), res.text)
            self.assertIn(said, res.json()["detail"])
        self.assertEqual(len(self.cards(self.admin)), 2)

    def test_the_plan_counts_all_branches_together(self) -> None:
        owner = self.login("MASTER_OWNER", HOME, "owner@example.com")
        self.ok(self.call("PUT", f"/api/v1/plans/{COLLEGE}", owner, {"name": "Small", "limits": {"branches": 2, "buildings": 3}}))
        self.assertIn("allows 2", self.call("POST", BASE, self.admin, {"name": "Dubai", "country": "AE"}).json()["detail"])
        res = self.call("POST", f"/api/v1/campus/{self.london}/buildings", self.head_there, {"tenant_id": self.london, "role": "", "name": "One too many", "floors_count": 1})
        self.assertEqual(res.status_code, 409, res.text)
        used = {x["key"]: x["used"] for x in self.ok(self.call("GET", f"/api/v1/institution/{self.london}/parts", self.head_there))["limits"]}
        self.assertEqual((used["branches"], used["buildings"], used["rooms"]), (2, 3, 6))

    def test_departments_come_along_if_wanted(self) -> None:
        self.ok(self.call("POST", f"/api/v1/campus/{COLLEGE}/disciplines", self.admin, {"tenant_id": COLLEGE, "role": "", "name": "Physics", "code": "PHY", "building_ids": ["sci"]}))
        with_them, without = self.add("Dubai", country="AE"), self.add("Toronto", country="CA", timezone="America/Toronto", same_departments=False)
        cards = self.cards(self.student)
        self.assertEqual((cards["Dubai"]["departments"], cards["Toronto"]["departments"]), (["Physics"], []))
        mine = [d for d in self.store.disciplines.values() if d["tenant_id"] == with_them]
        self.assertEqual([d["building_ids"] for d in mine], [[]])
        self.assertTrue(without)

    def test_a_branch_shows_the_look_of_the_organisation_until_it_has_its_own(self) -> None:
        self.ok(self.call("PUT", f"/api/v1/institution/{COLLEGE}/look", self.admin, {"colour": "#1d4ed8"}))
        self.assertEqual(self.ok(self.call("GET", f"/api/v1/institution/{self.london}/look", self.head_there))["colour"], "#1d4ed8")
        self.ok(self.call("PUT", f"/api/v1/institution/{self.london}/look", self.head_there, {"colour": "#7c2d12"}))
        self.assertEqual(self.ok(self.call("GET", f"/api/v1/institution/{self.london}/look", self.head_there))["colour"], "#7c2d12")
        self.assertEqual(self.ok(self.call("GET", f"/api/v1/institution/{COLLEGE}/look", self.student))["colour"], "#1d4ed8")


class TestWhoGetsIn(BranchCase):
    def test_an_admin_of_the_main_branch_is_admin_everywhere(self) -> None:
        there = self.ok(self.state_of(self.admin, self.london))
        self.assertEqual([s["name"] for s in there["spaces"]], [MARK])
        self.assertEqual((there["branch"]["name"], there["branch"]["away"], there["branch"]["visiting"], there["branch"]["my_role"]), ("London", True, False, "CENTRAL_ADMIN"))
        self.ok(self.call("POST", f"/api/v1/governance/org/{self.london}/members", self.admin, {"tenant_id": self.london, "role": "", "display_name": "New", "email": "new@london.example", "member_role": "INSTRUCTOR"}))
        line = next(e for e in self.ok(self.call("GET", f"/api/v1/audit/{self.london}", self.head_there))["lines"] if "/members" in e["did"])
        self.assertEqual(line["who"], self.email(self.admin))

    def test_the_admin_of_a_branch_is_a_visitor_elsewhere(self) -> None:
        there = self.ok(self.state_of(self.head_there, COLLEGE))
        self.assertTrue(there["branch"]["visiting"])
        self.assertEqual(there["guest_tokens"], [])
        for method, path, body in (("GET", f"/api/v1/governance/org/{COLLEGE}/workspace", None), ("GET", f"/api/v1/audit/{COLLEGE}", None), ("GET", f"/api/v1/attendance/{COLLEGE}/settings", None),
                                   ("POST", "/api/v1/scheduler/book", {"tenant_id": COLLEGE, "role": "", "course_code": "X", "min_capacity": 1}),
                                   ("POST", f"/api/v1/campus/{COLLEGE}/buildings", {"tenant_id": COLLEGE, "role": "", "name": "Mine"}), ("DELETE", f"/api/v1/campus/{COLLEGE}/buildings/arts", None)):
            self.assertEqual(self.call(method, path, self.head_there, body).status_code, 403, path)

    def test_visitors_only_open_what_is_on_the_list(self) -> None:
        """Every route of the app: whatever is not on the list of backend/branches.py is refused, for a student and for the admin of a branch."""
        for who in (self.student, self.head_there):
            goal = self.london if who is self.student else COLLEGE
            for method, path in api_routes():
                real = fill(path, goal)
                if path.startswith(("/api/auth/", "/api/v1/auth/", "/kiosk/")) or path in deps.PUBLIC_PATHS or "/jobs/" in path or method == "GET" and (rules.VISITORS_READ.match(real)):
                    continue
                if method == "POST" and path == rules.VISITORS_ASK:
                    continue
                res = self.call(method, real, {**who, "X-Branch": goal}, {} if method != "GET" else None, tenant_id=goal)
                self.assertEqual(res.status_code, 403, f"{method} {path}: {res.status_code} {res.text[:200]}")
                self.assertNotIn(MARK, res.text)

    def test_a_branch_can_keep_visitors_out(self) -> None:
        self.assertEqual(self.state_of(self.student, self.london).status_code, 200)
        self.ok(self.call("PATCH", f"/api/v1/branches/{self.london}/{self.london}", self.head_there, {"visitors": False}))
        res = self.state_of(self.student, self.london)
        self.assertEqual((res.status_code, res.headers.get("x-access-reason")), (403, "branch-closed"))
        self.assertEqual(self.call("GET", f"/api/v1/stream/{self.london}", self.student, max_events=1).status_code, 403)
        self.assertFalse(self.cards(self.student)["London"]["may_open"])
        self.assertEqual(self.state_of(self.admin, self.london).status_code, 200)

    def test_one_person_in_two_branches_has_the_role_of_each(self) -> None:
        teacher = self.email(self.teacher)
        added = self.ok(self.call("POST", f"/api/v1/governance/org/{self.london}/members", self.head_there, {"tenant_id": self.london, "role": "", "display_name": "Asha", "email": teacher, "member_role": "FACILITY_MANAGER"}))
        self.assertEqual(self.cards(self.teacher)["London"]["my_role"], "FACILITY_MANAGER")
        book = {"tenant_id": self.london, "role": "", "course_code": "Guest lecture", "min_capacity": 1, "start_time": self.at(600).isoformat(), "end_time": self.at(660).isoformat()}
        made = self.ok(self.call("POST", "/api/v1/scheduler/book", self.teacher, book))  # the branch stands only in what is sent
        self.assertEqual({ev["tenant_id"] for ev in self.store.schedules.values() if ev["course_or_dept_code"] == "Guest lecture"}, {self.london}, made)
        self.assertEqual(self.ok(self.state_of(self.teacher, COLLEGE))["branch"]["my_role"], "INSTRUCTOR")
        listed = {m["email"]: m["joined"] for m in self.ok(self.call("GET", f"/api/v1/governance/org/{self.london}/workspace", self.head_there, tenant_id=self.london))["members"]}
        self.assertTrue(listed[teacher])
        self.ok(self.call("DELETE", f"/api/v1/governance/org/{self.london}/members/{added['member_id']}", self.head_there, tenant_id=self.london))
        self.assertEqual(self.cards(self.teacher)["London"]["my_role"], "VISITOR")
        self.assertEqual(self.state_of(self.teacher, COLLEGE).status_code, 200)  # still at home there

    def test_a_role_in_another_branch_is_no_way_around_the_admin(self) -> None:
        """Somebody who is admin on the list of the main branch, but belongs to London, is no admin of the whole organisation."""
        self.ok(self.call("POST", f"/api/v1/governance/org/{COLLEGE}/members", self.admin, {"tenant_id": COLLEGE, "role": "", "display_name": "Head", "email": "teacher@london.example", "member_role": "CENTRAL_ADMIN"}))
        dubai = self.add("Dubai", country="AE", visitors=False)
        self.assertEqual(self.state_of(self.teacher_there, dubai).status_code, 403)
        self.assertEqual(self.call("POST", BASE, self.teacher_there, {**LONDON, "name": "Mine"}).status_code, 403)
        self.assertEqual(self.ok(self.state_of(self.teacher_there, COLLEGE))["branch"]["my_role"], "CENTRAL_ADMIN")

    def test_a_code_to_sign_in_is_not_made_by_the_wrong_branch(self) -> None:
        """With a code one can act as that person everywhere. London puts the main admin on its list, and asks for a code."""
        chief = self.email(self.admin)
        member = self.ok(self.call("POST", f"/api/v1/governance/org/{self.london}/members", self.head_there, {"tenant_id": self.london, "role": "", "display_name": "Chief", "email": chief, "member_role": "STANDARD_USER"}))
        with patch.object(deps.local_accounts, "on", True):
            res = self.call("POST", f"/api/v1/auth/{self.london}/codes/{member['member_id']}", self.head_there, {"role": ""})
            self.assertEqual(res.status_code, 403, res.text)
            self.assertNotIn(chief, self.store.local_passwords)
            # and the other way round: somebody of London who is also on the list of the main branch
            self.ok(self.call("POST", f"/api/v1/governance/org/{COLLEGE}/members", self.admin, {"tenant_id": COLLEGE, "role": "", "display_name": "T", "email": "teacher@london.example", "member_role": "CENTRAL_ADMIN"}))
            own = self.ok(self.call("POST", f"/api/v1/governance/org/{self.london}/members", self.head_there, {"tenant_id": self.london, "role": "", "display_name": "T", "email": "teacher@london.example", "member_role": "INSTRUCTOR"}))["member_id"]
            self.assertEqual(self.call("POST", f"/api/v1/auth/{self.london}/codes/{own}", self.head_there, {"role": ""}).status_code, 403)
            self.assertEqual(self.call("POST", f"/api/v1/auth/{self.london}/codes/{own}", self.admin, {"role": ""}).status_code, 200)

    def test_other_organisations_stay_outside(self) -> None:
        stranger, chief = self.login("STANDARD_USER", OTHER, "s@other.example"), self.login("CENTRAL_ADMIN", OTHER, "c@other.example")
        for who in (stranger, chief):
            for goal in (COLLEGE, self.london):
                self.assertEqual(self.state_of(who, goal).status_code, 403)
                self.assertEqual(self.call("GET", f"/api/v1/branches/{goal}", who).status_code, 403)
                for method, path in api_routes():
                    if path in deps.PUBLIC_PATHS or path.startswith("/kiosk/") or path.endswith(("/logout", "/refresh", "/revoke")) or "/stream" in path:
                        continue
                    res = self.call(method, fill(path, goal), {**who, "X-Branch": goal}, {"tenant_id": goal} if method != "GET" else None, tenant_id=goal)
                    self.assertNotIn(MARK, res.text, path)
        self.assertEqual(self.state_of(self.admin, OTHER, **{"X-Branch": OTHER}).status_code, 403)

    def test_the_header_of_the_page_decides_when_the_address_does_not(self) -> None:
        at_home = self.ok(self.call("GET", "/api/auth/users", self.admin))["users"]
        there = self.ok(self.call("GET", "/api/auth/users", {**self.admin, "X-Branch": self.london}))["users"]
        self.assertEqual({u["tenant_id"] for u in at_home}, {COLLEGE})
        self.assertEqual({u["tenant_id"] for u in there}, {self.london})
        self.assertEqual(self.ok(self.call("GET", "/api/auth/me", {**self.admin, "X-Branch": self.london}))["user"]["tenant_id"], COLLEGE)

    def test_the_platform_team_needs_the_permission_of_each_branch(self) -> None:
        owner = self.login("MASTER_OWNER", HOME, "owner@example.com")
        self.assertEqual(self.call("GET", BASE, owner).status_code, 403)
        self.ok(self.call("POST", f"/api/v1/platform-access/{COLLEGE}/allow", self.admin, {"who": "OWNER", "hours": 1, "can_change": True}))
        self.assertEqual(len(self.ok(self.call("GET", BASE, owner))["branches"]), 2)
        self.assertEqual(self.state_of(owner, COLLEGE).status_code, 200)
        self.assertEqual(self.state_of(owner, self.london).status_code, 403)
        self.assertEqual(self.call("POST", BASE, owner, {**LONDON, "name": "Mine"}).status_code, 403)

    def test_a_closed_branch(self) -> None:
        res = self.ok(self.call("POST", f"{BASE}/{self.london}/closed", self.admin, {"closed": True}))
        self.assertTrue(res["closed"])
        for who in (self.head_there, self.teacher_there, self.student):
            self.assertEqual(self.state_of(who, self.london).status_code, 403)
        self.assertNotIn("London", self.cards(self.student))
        self.assertTrue(self.cards(self.admin)["London"]["closed"])
        self.assertEqual(self.state_of(self.admin, self.london).status_code, 200)
        self.ok(self.call("POST", f"{BASE}/{self.london}/closed", self.admin, {"closed": False}))
        self.assertEqual(self.state_of(self.head_there, self.london).status_code, 200)
        self.assertEqual(self.call("POST", f"{BASE}/{COLLEGE}/closed", self.admin, {"closed": True}).status_code, 409)


class TestClock(BranchCase):
    def test_nine_in_london_is_nine_in_london_all_year(self) -> None:
        """The clocks change on 28 March 2027: the hour on the wall stays, the moment does not."""
        for day, utc in (("2027-01-12", 9), ("2027-06-15", 8)):
            made = {"tenant_id": self.london, "role": "", "course_code": day, "min_capacity": 1, "start_time": f"{day}T09:00", "end_time": f"{day}T10:00"}
            self.ok(self.call("POST", "/api/v1/scheduler/book", self.head_there, made))
            self.assertEqual(next(parse_iso(ev["start_time"]).hour for ev in self.store.schedules.values() if ev["course_or_dept_code"] == day), utc)

    def test_another_time_zone_for_a_branch_with_classes(self) -> None:
        begin = datetime.now(ZoneInfo("Europe/London")).replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=3)
        self.ok(self.call("POST", "/api/v1/scheduler/book", self.head_there, {
            "tenant_id": self.london, "role": "", "course_code": "Moves", "min_capacity": 1, "start_time": begin.strftime("%Y-%m-%dT%H:%M"), "end_time": begin.strftime("%Y-%m-%dT10:00")}))
        path = f"{BASE}/{self.london}"
        self.assertIn("Say whether", self.call("PATCH", path, self.admin, {"timezone": "America/New_York"}).json()["detail"])
        self.assertEqual(campus_timezone_name(self.store.organizations[self.london]), "Europe/London")
        self.assertEqual(self.ok(self.call("PATCH", path, self.admin, {"timezone": "America/New_York", "keep_clock": True}))["classes_moved"], 1)
        moved = next(ev for ev in self.store.schedules.values() if ev["course_or_dept_code"] == "Moves")
        self.assertEqual(parse_iso(moved["start_time"]).astimezone(ZoneInfo("America/New_York")).strftime("%H:%M"), "09:00")
        self.assertEqual(self.ok(self.call("PATCH", path, self.admin, {"timezone": "Europe/London", "keep_clock": False}))["classes_moved"], 0)
        self.assertEqual(parse_iso(moved["start_time"]), parse_iso(next(ev["start_time"] for ev in self.store.schedules.values() if ev["course_or_dept_code"] == "Moves")))


class TestHeavyWork(BranchCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(computers.clear)

    def test_a_branch_uses_its_own_computers_then_those_of_the_main_branch(self) -> None:
        self.assertFalse(computers.there(self.london, "solve"))
        computers.take(COLLEGE, "k1", "In Ahmedabad", {"solve": "ortools", "chat": "qwen3:4b-instruct"}, [])
        self.assertEqual((computers.who_helps(self.london, "solve"), computers.offered(self.london, "chat")), (COLLEGE, "qwen3:4b-instruct"))
        computers.take(self.london, "k2", "In London", {"chat": "qwen3:14b"}, [])
        self.assertEqual((computers.who_helps(self.london, "chat"), computers.offered(self.london, "chat"), computers.who_helps(self.london, "solve")), (self.london, "qwen3:14b", COLLEGE))
        self.assertEqual(computers.offered(COLLEGE, "chat"), "qwen3:4b-instruct")  # never the other way round
        self.assertIsNone(computers.who_helps(OTHER, "solve"))
        self.ok(self.call("PATCH", f"{BASE}/{COLLEGE}", self.admin, {"lends_computers": False}))
        self.assertIsNone(computers.who_helps(self.london, "solve"))

    def test_a_job_of_a_branch_is_done_by_the_computer_of_the_main_branch(self) -> None:
        import threading

        computers.take(COLLEGE, "k1", "In Ahmedabad", {"solve": "ortools"}, [])
        got = {}
        worker = threading.Thread(target=lambda: got.update(computers.do(self.london, "solve", {"n": 1}, 5)))
        worker.start()
        job = None
        while job is None:
            job = computers.take(COLLEGE, "k1", "In Ahmedabad", {"solve": "ortools"}, ["solve"])
        self.assertTrue(computers.finish(COLLEGE, "k1", job["job_id"], {"answer": 2}, ""))
        worker.join()
        self.assertEqual(got, {"answer": 2})

    def test_a_branch_on_its_own_server(self) -> None:
        self.add("Dubai", country="AE", server="https://omnispace.dubai.example/")
        card = self.cards(self.admin)["Dubai"]
        self.assertEqual((card["server"], card["may_open"]), ("https://omnispace.dubai.example", False))
        self.assertEqual(self.call("PATCH", f"{BASE}/{self.london}", self.admin, {"server": "https://x.example"}).status_code, 409)  # it has rooms here


class TestMovingABuilding(BranchCase):
    def move(self, building: str = "arts", to: str = ""):
        return self.call("POST", f"{BASE}/move-building", self.admin, {"building_id": building, "to": to or self.london})

    def test_a_building_goes_with_everything_in_it(self) -> None:
        self.store.spaces["A101"]["code"] = "B1"
        res = self.ok(self.move())
        self.assertEqual((res["rooms"], res["to"]), (3, "London"))
        there, here = self.ok(self.state_of(self.head_there, self.london)), self.state()
        self.assertEqual({s["code"] for s in there["spaces"]}, {"A101", "B1", "A102", "A103"})
        self.assertEqual(({b["name"] for b in here["buildings"]}, {s["code"] for s in here["spaces"]}), ({"Science Block"}, {"S101", "S102"}))
        self.assertEqual({f["building_id"] for f in there["floors"]}, {"arts", self.building})
        main_mod.persistence._copy_of(self.store).loaded = False  # and it is saved like that
        main_mod.persistence.refresh(self.store)
        self.assertEqual({self.store.spaces[r]["tenant_id"] for r in ("A101", "A102", "A103")}, {self.london})

    def test_not_while_something_is_going_on(self) -> None:
        self.assertIn("A101", self.move().json()["detail"])  # both branches have such a room
        self.store.spaces["A101"]["code"] = "B1"
        self.add_class("A102", 60, 120)
        self.assertIn("1 coming class", self.move().json()["detail"])
        self.assertEqual(self.move(to=OTHER).status_code, 404)
        self.assertEqual(self.store.buildings["arts"]["tenant_id"], COLLEGE)


class TestCallsOfAPlan(BranchCase):
    def test_calls_of_a_language_model_count_for_all_branches_together(self) -> None:
        for tenant in (COLLEGE, self.london):
            self.store.organizations[tenant].update(ai_calls_per_day=100, plan={"limits": {"ai_calls_per_day": 5}})
        entry = {"service": "openai", "model": "m", "task": "CHAT", "seconds": 1, "tokens_in": 1, "tokens_out": 1, "cost_usd": 0, "worked": True, "problem": "", "prompt": "p"}
        for tenant, how_many in ((COLLEGE, 3), (self.london, 1), (OTHER, 9)):
            self.store.ai_usage_log += [{**entry, "tenant_id": tenant, "timestamp": utc_now().isoformat()} for _ in range(how_many)]
        self.assertEqual([deps.ai_models.calls_left(self.store.organizations[t]) for t in (COLLEGE, self.london)], [1, 1])
        self.store.organizations[self.london]["ai_calls_per_day"] = 1  # what a branch wants for itself counts there alone
        self.assertEqual([deps.ai_models.calls_left(self.store.organizations[t]) for t in (COLLEGE, self.london)], [1, 0])


class TestItsOwnDays(BranchCase):
    def test_ten_oclock_stays_ten_oclock_when_the_clocks_change(self) -> None:
        """A weekly class in London across the last Sunday in March."""
        spring = next(d for d in (datetime(utc_now().year + 1, 3, 31) - timedelta(days=n) for n in range(7)) if d.weekday() == 6).date()
        body = {"tenant_id": self.london, "role": "", "csv_text": "course_code,room_code,day,start_time,end_time\nCH101,A101,Fri/Mon,10:00,11:00", "apply": True,
                "first_day": str(spring - timedelta(days=2)), "last_day": str(spring + timedelta(days=1))}
        self.ok(self.call("POST", "/api/v1/etl/sanitize-csv", self.head_there, body))
        starts = sorted(parse_iso(ev["start_time"]) for ev in self.store.schedules.values() if ev["tenant_id"] == self.london)
        self.assertEqual([s.astimezone(ZoneInfo("Europe/London")).hour for s in starts], [10, 10])
        self.assertEqual([s.astimezone(ZoneInfo("UTC")).hour for s in starts], [10, 9])

    def test_exams_leave_out_the_weekly_days_off_of_the_branch(self) -> None:
        self.ok(self.call("PATCH", f"{BASE}/{self.london}", self.admin, {"rest_days": [4, 5]}))
        monday = (utc_now() + timedelta(days=14 - utc_now().weekday())).date()
        week = [monday + timedelta(days=n) for n in range(7)]
        exam = {"code": "CH101", "title": "Chemistry", "groups": ["CH-1"], "students": 10, "minutes": 60}

        def days(**settings) -> set:
            made = {"name": "Exams", "first_day": str(week[0]), "last_day": str(week[-1]), "settings": {"sessions": ["10:00"], **settings}, "exams": [exam]}
            plan = self.ok(self.call("POST", f"/api/v1/exams/{self.london}/plans", self.head_there, made))
            return {slot.day.weekday() for slot in deps.exam_planner._slots(self.london, plan, {60})}

        self.assertEqual(days(), {0, 1, 2, 3, 6})
        self.assertEqual(days(sundays=True), set(range(7)))

    def test_days_off_chosen_here_are_those_of_the_year_calendar(self) -> None:
        body = {"tenant_id": self.london, "role": "", "csv_text": "course_code,room_code,day,start_time,end_time\nCH101,A101,Thu/Fri,10:00,11:00", "apply": True,
                "first_day": str(utc_now().date()), "last_day": str(utc_now().date() + timedelta(days=20))}
        self.ok(self.call("POST", "/api/v1/etl/sanitize-csv", self.head_there, body))

        def paused() -> set:
            return {parse_iso(ev["start_time"]).weekday() for ev in self.store.schedules.values() if ev["tenant_id"] == self.london and ev.get("day_off")}

        self.assertEqual(paused(), set())
        self.ok(self.call("PATCH", f"{BASE}/{self.london}", self.admin, {"rest_days": [4, 5]}))
        self.assertEqual(paused(), {4})
        self.assertEqual(self.ok(self.call("GET", f"/api/v1/year/{self.london}", self.head_there))["rest_days"], [4, 5])
        self.ok(self.call("PATCH", f"{BASE}/{self.london}", self.admin, {"rest_days": [6], "city": "London"}))
        self.assertEqual(paused(), set())
        del self.store.organizations[self.london]["rest_days"]  # nobody has chosen any there: the form sends the usual Sunday with everything else
        self.ok(self.call("PATCH", f"{BASE}/{self.london}", self.admin, {"rest_days": [6], "city": "London"}))
        self.assertNotIn("rest_days", self.store.organizations[self.london])

    def test_a_visitor_sees_the_calendar_and_the_animations_of_a_branch(self) -> None:
        for path in (f"/api/v1/year/{self.london}", f"/api/v1/animations/{self.london}"):
            self.ok(self.call("GET", path, self.student, tenant_id=self.london))
            self.assertEqual(self.call("GET", path, self.login("STANDARD_USER", OTHER, "s@other.example")).status_code, 403)
        self.assertEqual(self.call("GET", f"/api/v1/animations/{self.london}/all", self.student).status_code, 403)
        self.assertEqual(self.call("POST", f"/api/v1/year/{self.london}/entries", self.manager, {"name": "Mine", "first_day": "2027-02-12"}).status_code, 403)

    def test_nothing_runs_by_itself_in_a_closed_branch(self) -> None:
        self.assertIn(self.london, deps._open_institutions())
        self.ok(self.call("POST", f"{BASE}/{self.london}/closed", self.admin, {"closed": True}))
        self.assertNotIn(self.london, deps._open_institutions())
        self.assertIn(self.london, deps._institutions())


class TestAssistant(BranchCase):
    def ask(self, who: dict, prompt: str, at: str = COLLEGE) -> dict:
        return self.ok(self.call("POST", "/api/v1/copilot/chat", who, {"tenant_id": at, "role": "", "prompt": prompt}))

    def test_a_question_about_another_branch_is_answered_there(self) -> None:
        said = self.ask(self.student, "Which rooms are free in London?")["response"]
        self.assertTrue(said.startswith("London ("), said)
        self.assertIn("A101", said)
        self.assertNotIn("S102", said)
        self.assertIn("S102", self.ask(self.student, "Which rooms are free now?")["response"])
        self.assertIn("A101", self.ask(self.admin, "Where is A101 at the London campus?")["response"])
        both = self.ask(self.teacher_there, "Is A101 free in Ahmedabad and in London?")["response"]
        self.assertIn("Ahmedabad (", both)

    def test_and_tomorrow_stays_in_the_same_branch(self) -> None:
        self.ask(self.student, "Which rooms are free in London?")
        said = self.ask(self.student, "And tomorrow at 10?")["response"]
        self.assertTrue(said.startswith("London ("), said)

    def test_and_in_another_branch_asks_the_same_again(self) -> None:
        self.ask(self.student, "What time is it in Ahmedabad and London?")
        self.assertRegex(self.ask(self.student, "And in London?")["response"], r"^It is \d\d:\d\d on \w+ in London\.$")
        self.ask(self.student, "Which rooms are free in London at 10 tomorrow?")
        again = self.ask(self.student, "And in the London branch?")["response"]
        self.assertIn("A101", again)

    def test_the_branches_themselves(self) -> None:
        said = self.ask(self.student, "Which branches do we have?")["response"]
        self.assertIn("2 branches in 2 countries", said)
        self.assertIn("1 Example Street", self.ask(self.student, "Where is the London branch?")["response"])
        london = utc_now().astimezone(ZoneInfo("Europe/London")).strftime("%A")
        self.assertRegex(self.ask(self.student, "What time is it in London?")["response"], rf"It is \d\d:\d\d on {london} in London")

    def test_nothing_is_changed_from_afar(self) -> None:
        before = len(self.store.schedules)
        said = self.ask(self.admin, "Book A101 in London tomorrow from 10 to 11 for Chemistry")
        self.assertIn("Open London first", said["response"])
        self.assertEqual(said["ui_action"]["tenant_id"], self.london)
        self.assertEqual(len(self.store.schedules), before)
        for prompt in ("Book A101 tomorrow from 10 to 11 for Chemistry", "The projector in A101 is broken"):
            self.ask(self.student, prompt, at=self.london)  # a visitor
        self.assertEqual((len(self.store.schedules), [w for w in self.store.work_orders.values() if w["tenant_id"] == self.london]), (before, []))

    def test_a_branch_without_visitors_says_nothing(self) -> None:
        self.ok(self.call("PATCH", f"{BASE}/{self.london}", self.admin, {"visitors": False}))
        said = self.ask(self.student, "Which rooms are free in London?")["response"]
        self.assertEqual(said, "London: you have no access to this branch.")
        self.assertIn("A101", self.ask(self.admin, "Which rooms are free in London?")["response"])

    def test_a_building_with_the_name_of_a_city(self) -> None:
        self.store.buildings["arts"]["name"] = "London Hall"
        said = self.ask(self.student, "Which rooms are free in London Hall?")["response"]
        self.assertNotIn("there)", said)

    def test_a_visitor_sees_the_classes_but_not_who_teaches(self) -> None:
        self.add_class("A101", -5, 50, "Waves", teachers=["Dr. Zoya Sentinel"], sync_source="csv_timetable")
        where = {"tenant_id": COLLEGE, "start_time": self.at(-60).isoformat(), "end_time": self.at(120).isoformat()}
        own = self.ok(self.call("GET", "/api/v1/scheduler/classes", self.student, **where))["classes"]
        self.assertEqual([c["teachers"] for c in own if c["course_or_dept_code"] == "Waves"], [[{"name": "Dr. Zoya Sentinel"}]])
        seen = self.ok(self.call("GET", "/api/v1/scheduler/classes", {**self.head_there, "X-Branch": COLLEGE}, **where))["classes"]
        self.assertEqual([c["teachers"] for c in seen if c["course_or_dept_code"] == "Waves"], [[]])
        for method, path in api_routes():
            if method == "GET" and "/stream" not in path and "/auth/" not in path:
                res = self.call("GET", fill(path, COLLEGE), {**self.head_there, "X-Branch": COLLEGE}, **where)
                self.assertNotIn("Sentinel", res.text, path)
        for prompt in ("What is on in A101?", "Who teaches Waves in A101?"):
            self.assertNotIn("Sentinel", self.ask(self.head_there, prompt, at=COLLEGE)["response"])

    def test_a_visitor_does_not_read_what_staff_typed(self) -> None:
        made = {"tenant_id": self.london, "role": "", "course_code": "Counselling Farida", "min_capacity": 1, "start_time": self.at(-5).isoformat(), "end_time": self.at(50).isoformat()}
        self.ok(self.call("POST", "/api/v1/scheduler/book", self.head_there, made))
        for prompt in ("What is on in A101 in London?", "Who is in A101 in London?"):
            self.assertNotIn("Farida", self.ask(self.student, prompt)["response"])
            self.assertNotIn("Farida", self.ask(self.manager, prompt)["response"])  # manager in Ahmedabad, visitor in London
        self.assertNotIn("Farida", self.state_of(self.manager, self.london).text)
        self.assertIn("Farida", self.ask(self.admin, "What is on in A101 in London?")["response"])


class TestNames(unittest.TestCase):
    def test_the_list_of_countries_is_whole(self) -> None:
        self.assertGreater(len(rules.world()), 240)
        for code, country in rules.world().items():
            self.assertRegex(code, r"^[A-Z]{2}$")
            for zone in country["zones"]:
                ZoneInfo(zone)

    def test_the_name_of_a_branch_leaves_the_sentence(self) -> None:
        for said, left in (("Which rooms are free in London?", "Which rooms are free ?"), ("Is A101 at the London campus free now?", "Is A101 free now?"), ("London", "London")):
            self.assertEqual(re.sub(r"\s+", " ", rules.without_name(said, ["London"])), left)


if __name__ == "__main__":
    unittest.main()
