"""Visitor passes, parking, staff shifts and the tablet at the door."""

from __future__ import annotations

from datetime import timedelta

import backend.main as main_mod
from backend.core import parse_iso
from tests.campus_case import COLLEGE, CampusCase

PASSES = f"/api/v1/gatepasses/{COLLEGE}"
MANAGER, TEACHER = "facility_manager.north-college@example.com", "instructor.north-college@example.com"


class PassCase(CampusCase):
    def make(self, who: dict | None = None, **extra):
        return self.post(PASSES, who or self.manager, **{"visitor_label": "Guest", "auto_approve": True, **extra})

    def made(self, *args, **extra) -> dict:
        res = self.make(*args, **extra)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def act(self, item: dict, action: str, who: dict | None = None, **extra):
        return self.post(f"{PASSES}/{item['pass_id']}/{action}", who or self.manager, **extra)

    def scan(self, item: dict, action: str = "CHECK_IN"):
        return self.post(f"{PASSES}/scan", self.manager, qr_token=item["qr_token"], action=action)

    def counts(self, **body):
        return self.call("POST", f"{PASSES}/telemetry", self.manager, body)


class TestPasses(PassCase):
    def test_the_signed_in_person_is_the_approver(self) -> None:
        self.assertEqual(self.made()["approved_by"], MANAGER)
        asked = self.made(self.teacher, auto_approve=True)
        self.assertEqual((asked["status"], asked["approved_by"]), ("requested", None))
        self.assertEqual(self.act(asked, "approve", self.teacher).status_code, 403)  # somebody else has to
        self.assertEqual(self.act(asked, "approve", self.manager, approver="The Principal").json()["approved_by"], MANAGER)

    def test_a_teacher_sees_the_passes_they_made(self) -> None:
        mine = self.made(self.teacher)["pass_id"]
        self.made()
        seen = self.call("GET", PASSES, self.teacher)
        self.assertEqual((seen.status_code, [p["pass_id"] for p in seen.json()["gatepasses"]]), (200, [mine]))
        self.assertEqual(len(self.call("GET", PASSES, self.manager).json()["gatepasses"]), 2)
        self.assertEqual(self.call("GET", PASSES, self.student).status_code, 403)

    def test_a_used_pass_stays_as_it_was(self) -> None:
        used = self.made()
        self.scan(used)
        self.scan(used, "CHECK_OUT")
        self.refused(self.act(used, "revoke"), 400, "checked out")
        self.assertEqual(self.store.gatepasses[used["pass_id"]]["status"], "checked_out")
        inside = self.made()
        self.scan(inside)
        self.assertEqual(self.act(inside, "revoke").json()["status"], "revoked")
        self.assertEqual(self.store.gate_parking_telemetry[COLLEGE]["gates"]["MAIN_GATE"]["active_visitor_count"], 0)
        self.refused(self.act(inside, "revoke"), 400, "revoked")

    def test_times(self) -> None:
        self.refused(self.make(valid_minutes=1), 400, "5 minutes")
        self.refused(self.make(valid_minutes=60 * 24 * 30), 400, "7 days")
        local = (self.at(60) + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%dT%H:%M")
        until = parse_iso(self.made(valid_until_iso=local)["valid_until"])
        self.assertLess(abs(until - self.at(60)), timedelta(minutes=2))


class TestGatesAndParking(PassCase):
    def test_unknown_gates_and_lots_are_refused(self) -> None:
        self.refused(self.make(gate_id="MOON_GATE"), 400, "MOON_GATE")
        self.refused(self.make(parking_bay_id="LOT_X"), 400, "LOT_X")
        self.refused(self.counts(gate_id="MOON_GATE", active_visitor_count=3), 400, "MOON_GATE")
        self.refused(self.counts(parking_bay_id="LOT_X", occupied_bays=3), 400, "LOT_X")
        self.assertEqual(sorted(self.call("GET", PASSES, self.manager).json()["telemetry"]["gates"]), ["MAIN_GATE", "SERVICE_GATE"])

    def test_a_manager_adds_a_gate_or_lot_by_saying_how_big_it_is(self) -> None:
        self.assertEqual(self.counts(gate_id="NORTH_GATE", gate_capacity=40).status_code, 200)
        self.assertEqual(self.counts(parking_bay_id="LOT_B", total_bays=2).status_code, 200)
        self.assertEqual(self.made(gate_id="north_gate", parking_bay_id="lot_b")["parking_bay_id"], "LOT_B")

    def test_a_full_lot_is_refused(self) -> None:
        self.counts(parking_bay_id="LOT_B", total_bays=1)
        first, second = self.made(parking_bay_id="LOT_B"), self.made(parking_bay_id="LOT_B")
        self.assertEqual(self.scan(first).status_code, 200)
        self.refused(self.scan(second), 400, "LOT_B", "full")
        self.assertEqual(self.store.gatepasses[second["pass_id"]]["status"], "approved")
        self.refused(self.make(parking_bay_id="LOT_B"), 400, "full")
        self.scan(first, "CHECK_OUT")
        self.assertEqual(self.scan(second).status_code, 200)


class TestShifts(CampusCase):
    def add(self, **extra):
        return self.post(f"/api/v1/sla/{COLLEGE}/roster", self.manager, **{"person_name": "Ravi", "role_title": "Electrician", **extra})

    def test_hours_and_names_are_checked(self) -> None:
        self.assertEqual(self.add(start_hour=22, end_hour=6).json()["end_hour"], 6)
        self.assertEqual(self.add(start_hour=0, end_hour=24).json()["end_hour"], 24)
        self.refused(self.add(start_hour=25), 400, "hour")
        self.refused(self.add(end_hour=-1), 400, "hour")
        self.refused(self.add(person_name=" "), 400, "name")


class TestTablet(CampusCase):
    def status(self) -> dict:
        return main_mod.kiosk_engine.get_kiosk_status(COLLEGE, "A101")

    def test_it_says_when_to_look_again(self) -> None:
        self.assertIsNone(self.status()["changes_at"])
        later = self.add_class("A101", 60, 120)
        self.assertEqual(self.status()["changes_at"], self.store.schedules[later]["start_time"])
        self.add_class("A101", -5, 50, title="Physics lecture")
        now = self.status()
        self.assertEqual(now["current_booking"]["title"], "Physics lecture")
        self.assertEqual(now["next_booking"]["event_id"], later)
        self.assertLess(abs(parse_iso(now["changes_at"]) - self.at(10)), timedelta(seconds=5))  # the moment it would count as unused
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.assertLess(abs(parse_iso(self.status()["changes_at"]) - self.at(50)), timedelta(seconds=5))

    def test_a_class_next_week_is_not_announced_as_next(self) -> None:
        self.add_class("A101", 60 * 24 * 7, 60 * 24 * 7 + 60)
        self.assertIsNone(self.status()["next_booking"])
