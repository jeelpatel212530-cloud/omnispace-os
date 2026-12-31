"""With more institutions than fit in memory, those that nobody uses are loaded when somebody asks for them (backend/persistence.py). Nobody may notice."""

from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend import core, deps
from backend import persistence as saving
from backend.core import OmniSpaceStore, iso_now, utc_now
from backend.layout import ON_DEMAND, Classes, parts_that_differ
from tests.campus_case import COLLEGE
from tests.test_access_control import HOME, OTHER, api_routes, fill
from tests.test_branches import MARK, BranchCase

CHANGES_EVERY_TIME = re.compile(r"\d{8}T\d{6}Z?|\d{4}-\d\d-\d\d(T[\d:.]+(\+00:00|Z)?)?|\d+\.\d+|[0-9a-f]{8,}|\b\d\d:\d\d\b")


class AnyDatetime(type):
    def __instancecheck__(cls, value: object) -> bool:
        return isinstance(value, datetime)


def clock_stands_still():
    """The app's clock (core.utc_now) stops: a page that counts down the seconds then says the same however long the test takes."""
    moment = datetime.now(timezone.utc)

    class Stopped(datetime, metaclass=AnyDatetime):
        @classmethod
        def now(cls, tz=None) -> datetime:
            return moment.astimezone(tz)

    return patch.object(core, "datetime", Stopped)


class RestCase(BranchCase):
    """Nothing fits: every institution leaves memory as soon as the request that needed it is over."""

    def setUp(self) -> None:
        super().setUp()
        self.store.schedules["ev-long"] = {
            "event_id": "ev-long", "tenant_id": COLLEGE, "space_id": "A102", "title": "Physics", "course_or_dept_code": "PH101", "cohort_id": "PH-1", "start_time": self.at(60).isoformat(),
            "end_time": self.at(120).isoformat(), "priority_weight": 50, "buffer_mins": 10, "status": "ACTIVE", "attendee_count": 20}
        self.db.save_store(self.store)
        for name, value in (("LOADED_DATA_MB", 0), ("IN_USE_SECONDS", 0)):
            p = patch.object(saving, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.restart()

    def restart(self) -> None:
        copy = self.db._copy_of(self.store)
        copy.loaded = False
        copy.used.clear()
        self.db.refresh(self.store)

    def resting(self) -> set:
        return set(self.db.resting(self.store))

    def loaded(self) -> set:
        return {r["tenant_id"] for r in self.store.shared_data["spaces"].values()}


class TestResting(RestCase):
    def test_after_a_start_nobody_is_loaded_and_everybody_is_counted(self) -> None:
        self.assertEqual(self.loaded(), set())
        self.assertLessEqual({COLLEGE, self.london, HOME, OTHER}, self.resting())
        self.assertEqual((self.store.count("spaces", COLLEGE), self.store.count("spaces", self.london), self.store.count("schedules", COLLEGE)), (5, 1, 1))
        cards = self.cards(self.student)
        self.assertEqual((cards["Ahmedabad"]["rooms"], cards["London"]["rooms"]), (5, 1))
        self.assertIn(self.london, self.resting())

    def test_opening_a_branch_loads_it_and_another_one_leaves(self) -> None:
        self.assertIn(MARK, self.state_of(self.head_there, self.london).text)
        self.assertEqual(self.loaded(), {self.london})
        state = self.ok(self.state_of(self.student, COLLEGE))
        self.assertEqual(len(state["spaces"]), 5)
        self.assertEqual(self.loaded(), {COLLEGE})
        self.assertIsInstance(self.store.shared_data["schedules"], Classes)
        self.assertEqual({tenant for tenant, _ in self.store.shared_data["schedules"].by_day}, {COLLEGE})

    def test_a_change_in_a_branch_that_was_not_loaded_is_saved_and_nothing_else_is(self) -> None:
        body = {"tenant_id": self.london, "role": "", "course_code": "CH101", "min_capacity": 1, "start_time": self.at(300).isoformat(), "end_time": self.at(360).isoformat()}
        self.ok(self.call("POST", "/api/v1/scheduler/book", self.teacher_there, body))
        self.ok(self.call("PATCH", f"/api/v1/branches/{COLLEGE}/{self.london}", self.admin, {"city": "Leeds"}))
        for name in ON_DEMAND:
            self.assertTrue(isinstance(self.store.shared_data[name], dict), name)
        with patch.object(saving, "LOADED_DATA_MB", 1000):
            whole = OmniSpaceStore()
            self.db.load_store(whole)
        self.assertEqual({t: sum(1 for s in whole.spaces.values() if s["tenant_id"] == t) for t in (COLLEGE, self.london)}, {COLLEGE: 5, self.london: 1})
        self.assertEqual(sorted(ev["course_or_dept_code"] for ev in whole.schedules.values() if ev["tenant_id"] in (COLLEGE, self.london)), ["CH101", "PH101"])
        self.assertEqual(whole.organizations[self.london]["branch"]["city"], "Leeds")

    def test_another_worker_sees_the_change_whether_it_has_the_branch_or_not(self) -> None:
        other = OmniSpaceStore()
        self.db.load_store(other)
        self.assertEqual(other.count("spaces", self.london), 1)
        room = {"tenant_id": self.london, "role": "", "building_id": self.building, "floor_number": 1, "code": "A102", "name": "New", "capacity": 5}
        self.ok(self.call("POST", f"/api/v1/spatial/{self.london}/units", self.head_there, room))
        self.db.refresh(other)
        self.assertEqual(other.count("spaces", self.london), 2)
        other._assert_tenant(self.london)
        self.assertEqual({s["code"] for s in other.spaces.values()}, {"A101", "A102"})
        self.assertEqual(other.count("spaces", self.london), 2)

    def test_one_job_that_needs_two_branches_has_both(self) -> None:
        with self.db.change(self.store, COLLEGE):
            self.store._assert_tenant(self.london)
            self.store._assert_tenant(COLLEGE)
            self.store.wake(HOME)
            self.assertLessEqual({COLLEGE, self.london, HOME}, {s["tenant_id"] for s in self.store.spaces.values()})
            self.store.spaces[self.room_there]["capacity"] = 51
            self.store.spaces["A101"]["capacity"] = 61
        self.assertEqual(sum(self.db._copy_of(self.store).pinned.values()), 0)
        self.assertEqual((self.ok(self.state_of(self.head_there, self.london))["spaces"][0]["capacity"]), 51)
        self.assertEqual(next(s for s in self.ok(self.state_of(self.student, COLLEGE))["spaces"] if s["code"] == "A101")["capacity"], 61)

    def test_records_already_open_when_a_second_branch_is_loaded(self) -> None:
        with self.db.change(self.store, COLLEGE):
            self.store.spaces["A101"]["capacity"] = 77
            del self.store.spaces["A103"]
            self.store._assert_tenant(self.london)
            self.assertEqual(self.store.spaces[self.room_there]["capacity"], 50)
            self.assertNotIn("A103", self.store.spaces)
            self.assertEqual(self.store.count("spaces", COLLEGE), 4)
        self.store._assert_tenant(COLLEGE)
        self.assertEqual((self.store.spaces["A101"]["capacity"], "A103" in self.store.spaces), (77, False))

    def test_moving_a_building_between_two_that_are_not_loaded(self) -> None:
        self.ok(self.call("POST", f"/api/v1/branches/{COLLEGE}/move-building", self.admin, {"building_id": "sci", "to": self.london}))
        self.assertEqual((self.store.count("spaces", COLLEGE), self.store.count("spaces", self.london)), (3, 3))

    def test_the_limits_of_a_plan_count_what_is_not_loaded(self) -> None:
        with self.db.change(self.store, COLLEGE):
            self.store.organizations[COLLEGE]["plan"] = {"limits": {"rooms": 6}}
            self.store.organizations[self.london]["plan"] = {"limits": {"rooms": 6}}
        self.db.refresh(self.store)
        room = {"tenant_id": self.london, "role": "", "building_id": self.building, "floor_number": 1, "code": "A102", "name": "New", "capacity": 5}
        res = self.call("POST", f"/api/v1/spatial/{self.london}/units", self.head_there, room)
        self.assertEqual(res.status_code, 409, res.text)
        self.assertIn("your plan allows 6", res.json()["detail"])

    def test_late_repairs_are_passed_on_also_where_nobody_is(self) -> None:
        with self.db.change(self.store, self.london):
            self.store.work_orders["WO-1"] = {
                "ticket_id": "WO-1", "tenant_id": self.london, "space_id": self.room_there, "space_code": "A101", "assigned_role": "AV_TECH_TEAM", "description": "Broken", "status": "OPEN",
                "created_at": iso_now(), "sla_due_at": (utc_now() - timedelta(minutes=5)).isoformat(), "sla_minutes": 1, "priority": "HIGH", "escalation_level": 0}
        self.restart()
        self.assertEqual(deps._run_sla_job()["escalated"], 1)
        self.assertEqual(self.store.work_orders["WO-1"]["escalation_level"], 1)

    def test_the_daily_round_visits_everybody(self) -> None:
        with patch.object(deps, "_run_agent_job") as agent, patch.object(deps, "_run_attendance_job") as attendance:
            deps._visit_the_others()
        self.assertLessEqual({COLLEGE, self.london}, {call.args[0][0] for call in agent.call_args_list} & {call.args[0][0] for call in attendance.call_args_list})
        self.assertEqual(deps._run_ghost_job()["findings"], 0)
        self.assertEqual(deps._run_attendance_job([self.london])["classes"], 0)
        deps._run_agent_job([self.london])

    def test_many_at_the_same_moment(self) -> None:
        wrong = []

        def look(who: dict, branch: str, rooms: int) -> None:
            for _ in range(8):
                res = self.state_of(who, branch)
                if res.status_code != 200 or len(res.json()["spaces"]) != rooms:
                    wrong.append((branch, res.status_code, res.text[:200]))

        everybody = [threading.Thread(target=look, args=a) for a in ((self.student, COLLEGE, 5), (self.head_there, self.london, 1)) * 3]
        for one in everybody:
            one.start()
        for one in everybody:
            one.join()
        self.assertEqual(wrong, [])
        self.assertEqual(sum(self.db._copy_of(self.store).pinned.values()), 0)

    def test_up_to_the_limit_everything_stays_in_memory(self) -> None:
        with patch.object(saving, "LOADED_DATA_MB", 150):
            self.restart()
            self.assertEqual(self.resting(), set())
            whole = OmniSpaceStore()
            self.db.load_store(whole)
            self.assertEqual(parts_that_differ(self.store.shared_data, whole.shared_data), [])


class TestSameAnswers(RestCase):
    def test_every_page_says_the_same_as_with_everything_in_memory(self) -> None:
        paths = [path for method, path in api_routes() if method == "GET" and "/stream" not in path and "/backup" not in path and "metrics" not in path]

        def said(who: dict, path: str, tenant: str, rests: bool) -> tuple:
            with patch.object(saving, "LOADED_DATA_MB", 0 if rests else 1000):
                self.restart()
                self.assertEqual(tenant in self.resting(), rests, path)
                res = self.call("GET", path, who, tenant_id=tenant)
            return res.status_code, CHANGES_EVERY_TIME.sub("?", res.text)

        compared, left_out = 0, set()
        for tenant, building, space in ((COLLEGE, "arts", "A101"), (self.london, self.building, self.room_there)):
            for path in paths:
                filled = fill(path.replace("{building_id}", building).replace("{space_id}", space), tenant)
                with clock_stands_still():
                    whole = said(self.admin, filled, tenant, rests=False)
                    if whole != said(self.admin, filled, tenant, rests=False):
                        left_out.add(path)  # another answer each time
                        continue
                    compared += 1
                    with self.subTest(path=path, tenant=tenant):
                        self.assertEqual(said(self.admin, filled, tenant, rests=True), whole)
        self.assertGreater(compared, 150)
        self.assertNotIn("/api/v1/telemetry/qr/{space_id}", left_out)
