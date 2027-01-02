"""Parts that are switched off, limits of a plan, an institution's own look, and the numbers for a monitoring system."""

import base64
import os
import re
import unittest
from unittest.mock import patch

from backend import deps, measuring
from backend import institution_parts as parts
from tests.campus_case import COLLEGE, CampusCase

BASE = f"/api/v1/institution/{COLLEGE}"
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 40).decode()


class PartsCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.owner = self.login("MASTER_OWNER", "horizon-univ")

    def switch_off(self, *keys: str) -> None:
        res = self.call("PUT", f"{BASE}/parts", self.admin, {"parts_off": list(keys)})
        self.assertEqual(res.status_code, 200, res.text)

    def plan(self, **plan) -> None:
        res = self.call("PUT", f"/api/v1/plans/{COLLEGE}", self.owner, plan)
        self.assertEqual(res.status_code, 200, res.text)


class TestParts(PartsCase):
    def test_every_part_is_refused_everywhere_and_comes_back(self) -> None:
        addresses = {"exams": f"/api/v1/exams/{COLLEGE}", "allocation": f"/api/v1/room-plans/{COLLEGE}", "building_plans": f"/api/v1/building-plans/{COLLEGE}", "architect": f"/api/v1/architect/{COLLEGE}", "attendance": f"/api/v1/attendance/{COLLEGE}/settings",
                     "foresight": f"/api/v1/foresight/{COLLEGE}", "tasks": f"/api/v1/tasks/{COLLEGE}", "agent": f"/api/v1/agent/{COLLEGE}", "documents": f"/api/v1/knowledge/{COLLEGE}",
                     "assistant": f"/api/v1/voice/{COLLEGE}/config", "visitors": f"/api/v1/gatepasses/{COLLEGE}"}
        self.assertEqual(addresses.keys(), parts.BY_KEY.keys())
        before = {key: self.call("GET", path, self.admin).status_code for key, path in addresses.items()}
        self.assertTrue(set(before.values()) <= {200, 405}, before)
        self.switch_off(*addresses)
        for key, path in addresses.items():
            with self.subTest(key):
                self.refused(self.call("GET", path, self.admin), 403, parts.BY_KEY[key].label, "switched off")
        self.refused(self.post("/api/v1/copilot/chat", self.student, prompt="Which rooms are free?"), 403, "switched off")  # its institution stands in the body
        state = self.state()
        self.assertEqual(set(state["parts_off"]), addresses.keys())
        self.assertIn("tab-exams", state["closed_tabs"])
        self.assertTrue(state["spaces"])  # the rest works
        self.switch_off()
        self.assertEqual({key: self.call("GET", path, self.admin).status_code for key, path in addresses.items()}, before)

    def test_a_part_is_not_reached_another_way(self) -> None:
        self.switch_off("tasks", "agent", "documents")
        said = self.post("/api/v1/copilot/chat", self.admin, prompt="Create a new academic building with five floors.").json()
        self.assertIsNone(said.get("ui_action"))
        self.assertFalse(deps.has_part("agent", COLLEGE))
        self.assertEqual(deps.knowledge.search(COLLEGE, "CENTRAL_ADMIN", "exam rules"), [])
        self.switch_off("building_plans")
        key = {"key": "0123456789", "text": "Create a two-floor building with 4 classrooms on each floor"}
        task = self.call("POST", f"/api/v1/tasks/{COLLEGE}", self.admin, key).json()
        taken = self.call("POST", f"/api/v1/tasks/{COLLEGE}/{task['task_id']}/step", self.admin, {}).json()
        ended = self.call("POST", f"/api/v1/tasks/{COLLEGE}/{task['task_id']}/step", self.admin, {"token": taken["token"]}).json()
        self.assertEqual(ended["status"], "FAILED")
        self.assertIn("switched off", ended["why"])

    def test_attendance_is_off_whatever_its_own_settings_say(self) -> None:
        with patch.object(deps.attendance, "settings", lambda _t: {"students": True, "staff": True}):
            self.assertEqual(deps.attendance.is_on(COLLEGE), {"students": True, "staff": True})
            self.switch_off("attendance")
            self.assertEqual(deps.attendance.is_on(COLLEGE), {"students": False, "staff": False})

    def test_one_institution_does_not_change_another(self) -> None:
        self.switch_off("exams")
        self.assertTrue(all(deps.has_part("exams", t) for t in self.store.organizations if t != COLLEGE))

    def test_who_may(self) -> None:
        for who in (self.manager, self.teacher, self.student):
            self.assertEqual(self.call("PUT", f"{BASE}/parts", who, {"parts_off": []}).status_code, 403)
            self.assertEqual(self.call("PUT", f"{BASE}/look", who, {"colour": ""}).status_code, 403)
        for who in (self.admin, self.student):  # nobody gives themselves a larger plan
            self.assertEqual(self.call("PUT", f"/api/v1/plans/{COLLEGE}", who, {"limits": {}}).status_code, 403)
        self.assertEqual(self.call("PUT", f"/api/v1/plans/{COLLEGE}", self.login("MASTER_ADMIN", "horizon-univ"), {"limits": {}}).status_code, 403)
        self.assertEqual(self.call("GET", f"{BASE}/parts", self.owner).status_code, 403)  # what is used is the institution's own business
        self.assertNotIn("used", str(self.call("GET", f"/api/v1/plans/{COLLEGE}", self.owner).json()))


class TestPlan(PartsCase):
    def add_room_by_hand(self, code: str):
        return self.call("POST", "/api/v1/grid-builder/spaces", self.admin, {"tenant_id": COLLEGE, "role": "", "building_id": "arts", "floor_id": "arts-1", "zone_id": "arts-wing", "code": code, "name": code, "space_type": "classroom", "capacity": 20})

    def test_what_is_not_in_the_plan_cannot_be_switched_on(self) -> None:
        self.plan(name="Small", parts=["exams", "assistant"])
        self.switch_off()
        self.refused(self.call("GET", f"/api/v1/foresight/{COLLEGE}", self.admin), 403, "not part of this institution's plan")
        self.assertEqual(self.call("GET", f"/api/v1/exams/{COLLEGE}", self.admin).status_code, 200)
        self.plan(parts=None)
        self.assertEqual(self.call("GET", f"/api/v1/foresight/{COLLEGE}", self.admin).status_code, 200)

    def test_a_limit_stops_what_is_new_and_nothing_else(self) -> None:
        self.plan(limits={"rooms": 6})
        self.assertEqual(self.add_room_by_hand("A201").status_code, 200)
        self.refused(self.add_room_by_hand("A202"), 409, "Rooms", "allows 6", "Nothing was saved")
        self.assertEqual(len(self.state()["spaces"]), 6)
        self.plan(limits={"rooms": 2})  # less than there are
        self.assertEqual(self.call("PATCH", f"{BASE}/parts", self.admin, {}).status_code, 405)
        self.switch_off("exams")  # everything else can still be changed
        self.assertEqual(self.post("/api/v1/scheduler/book", self.teacher, course_code="X", title="X", min_capacity=5, priority_weight=50, preferred_space_id="A101",
                                   start_time=self.at(3000).isoformat(), end_time=self.at(3060).isoformat()).status_code, 200)

    def test_a_whole_building_from_a_plan_counts_too(self) -> None:
        self.plan(limits={"rooms": 8})
        made = self.call("POST", f"/api/v1/building-plans/{COLLEGE}", self.admin, {"text": "Two floors with 4 classrooms for 40 students on each floor, called Maple House"})
        self.assertEqual(made.status_code, 200, made.text)
        plan = made.json().get("plan", made.json())
        res = self.call("POST", f"/api/v1/building-plans/{COLLEGE}/{plan['plan_id']}/publish", self.admin, {"version": plan["version"]})
        self.refused(res, 409, "allows 8")
        self.assertEqual((len(self.state()["spaces"]), len(self.state()["buildings"])), (5, 2))

    def test_people(self) -> None:
        now = len(deps.governance_engine.members(COLLEGE))
        self.plan(limits={"people": now})
        res = self.call("POST", f"/api/v1/governance/org/{COLLEGE}/members", self.admin, {"tenant_id": COLLEGE, "role": "CENTRAL_ADMIN", "display_name": "New", "email": "new@north.edu", "assigned_role": "STANDARD_USER"})
        self.assertEqual(res.status_code, 409, res.text)
        self.assertEqual(len(deps.governance_engine.members(COLLEGE)), now)

    def test_calls_to_ai_services(self) -> None:
        self.plan(limits={"ai_calls_per_day": 7})
        self.assertEqual(deps.ai_models.calls_per_day({**self.store.organizations[COLLEGE], "ai_calls_per_day": 500}), 7)
        self.assertEqual(deps.ai_models.calls_per_day({**self.store.organizations[COLLEGE], "ai_calls_per_day": 3}), 3)

    def test_an_ended_plan_is_said_and_switches_nothing_off(self) -> None:
        self.plan(name="Trial", until="2020-01-31")
        self.assertTrue(self.call("GET", f"{BASE}/parts", self.admin).json()["ended"])
        self.assertEqual(self.add_room_by_hand("A201").status_code, 200)

    def test_nonsense_is_refused(self) -> None:
        for wrong in ({"parts": ["everything"]}, {"limits": {"rooms": -1}}, {"limits": {"cows": 1}}, {"until": "soon"}):
            self.assertIn(self.call("PUT", f"/api/v1/plans/{COLLEGE}", self.owner, wrong).status_code, (400, 409, 422), wrong)


class TestLook(PartsCase):
    def test_own_logo_and_colour(self) -> None:
        res = self.call("PUT", f"{BASE}/look", self.admin, {"colour": "#7A1FA2", "logo": PNG})
        self.assertEqual(res.json(), {"colour": "#7a1fa2", "logo": PNG})
        self.call("PUT", f"{BASE}/look", self.admin, {"colour": "#005f3c"})
        self.assertEqual(self.call("GET", f"{BASE}/look", self.student).json(), {"colour": "#005f3c", "logo": PNG})
        stranger = self.login("STANDARD_USER", "horizon-univ")
        self.assertEqual(self.call("GET", f"{BASE}/look", stranger).status_code, 403)

    def test_what_is_not_a_picture_or_cannot_be_read(self) -> None:
        big = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 61_000).decode()
        for logo in ("https://example.com/logo.png", "data:image/svg+xml;base64,PHN2Zz4=", "data:image/png;base64," + base64.b64encode(b"<script>").decode(), "data:image/png;base64,===", big):
            self.assertEqual(self.call("PUT", f"{BASE}/look", self.admin, {"logo": logo}).status_code, 400, logo[:60])
        for colour in ("red", "#fff", "#ffff00", "#1;}x{a"):
            self.assertEqual(self.call("PUT", f"{BASE}/look", self.admin, {"colour": colour}).status_code, 400, colour)


class TestMeasuring(PartsCase):
    LINE = re.compile(r'^[a-z_]+\{([a-z]+="(?:[^"\\]|\\.)*",?)+\} -?[0-9.e+-]+$')

    def test_the_numbers(self) -> None:
        self.call("GET", f"/api/v1/exams/{COLLEGE}", self.admin)
        self.call("GET", f"/api/v1/exams/{COLLEGE}/no-such-plan", self.admin)
        text = self.call("GET", deps.METRICS_PATH, self.owner).text
        for line in text.splitlines():
            self.assertTrue(line.startswith("# ") or self.LINE.match(line), line)
        self.assertIn('route="/api/v1/exams/{target_tenant_id}"', text)
        self.assertIn("omnispace_database_ok", text)
        self.assertNotIn(COLLEGE, text)
        self.assertNotIn("@", text)
        buckets = [int(line.rsplit(" ", 1)[1]) for line in text.splitlines() if line.startswith("omnispace_request_seconds_bucket") and 'route="/api/v1/exams/{target_tenant_id}"' in line and 'status="2xx"' in line]
        self.assertEqual((buckets, len(buckets)), (sorted(buckets), len(measuring.STEPS) + 1))

    def test_who_may_read_them(self) -> None:
        self.assertEqual(self.call("GET", deps.METRICS_PATH, self.admin).status_code, 403)
        key = {"Authorization": "Bearer a-long-key-for-monitoring"}
        self.assertIn(self.call("GET", deps.METRICS_PATH, key).status_code, (401, 403))
        with patch.dict(os.environ, {"METRICS_TOKEN": "a-long-key-for-monitoring"}):
            self.assertEqual(self.call("GET", deps.METRICS_PATH, key).status_code, 200)
            self.assertEqual(self.call("GET", "/api/v1/state", key).status_code, 401)  # good for nothing else
        with patch.dict(os.environ, {"METRICS_TOKEN": "short"}):
            self.assertIn(self.call("GET", deps.METRICS_PATH, {"Authorization": "Bearer short"}).status_code, (401, 403))


if __name__ == "__main__":
    unittest.main()
