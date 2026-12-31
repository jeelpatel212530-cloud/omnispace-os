"""A small college of its own for tests: two buildings, five rooms, no sensors, an empty timetable."""

from __future__ import annotations

from datetime import datetime, timedelta

import backend.main as main_mod
from backend.core import campus_timezone, utc_now
from tests.test_access_control import AccessControlCase

COLLEGE = "north-college"


class CampusCase(AccessControlCase):
    def setUp(self) -> None:
        super().setUp()
        self.store = main_mod.store
        self.store.organizations[COLLEGE] = {
            "tenant_id": COLLEGE, "name": "North College", "deployment_tier": "SAAS", "wifi_polling_enabled": True,
            "ai_copilot_mode": "LOCAL_BUILT_IN", "bms_mode": "RECOMMEND_ONLY",
        }
        self.add_building("arts", "Arts Block")
        self.add_building("sci", "Science Block")
        for code, building, seats in (("A101", "arts", 60), ("A102", "arts", 60), ("A103", "arts", 30), ("S101", "sci", 60), ("S102", "sci", 120)):
            self.add_room(code, building, seats)
        self.admin, self.manager, self.teacher, self.student = (
            self.login(role, COLLEGE) for role in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"))

    def add_building(self, key: str, name: str) -> None:
        self.store.buildings[key] = {
            "building_id": key, "tenant_id": COLLEGE, "name": name, "operational_mode": "SHADOW_RECOMMEND", "status": "ACTIVE"}
        self.store.floors[f"{key}-1"] = {
            "floor_id": f"{key}-1", "tenant_id": COLLEGE, "building_id": key, "name": "Floor 1", "level": 1, "status": "ACTIVE"}
        self.store.zones[f"{key}-wing"] = {
            "zone_id": f"{key}-wing", "tenant_id": COLLEGE, "floor_id": f"{key}-1", "name": f"{name} wing", "status": "ACTIVE"}

    def add_room(self, code: str, building: str, seats: int, kind: str = "classroom") -> None:
        self.store.spaces[code] = {
            "space_id": code, "tenant_id": COLLEGE, "building_id": building, "floor_id": f"{building}-1",
            "zone_id": f"{building}-wing", "code": code, "name": f"Room {code}", "type": kind, "capacity": seats,
            "has_projector": True, "exam_grade": True, "tags": [], "status": "ACTIVE",
            "bms_relay_id": None, "bms_exclusion_zone": False,
        }
        self.store.space_live_state[code] = {
            "space_id": code, "tenant_id": COLLEGE, "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0,
            "occupied_until": None, "override_active": False, "last_telemetry_at": None,
        }

    def at(self, minutes: float) -> datetime:
        return utc_now() + timedelta(minutes=minutes)

    def days_from_now(self, days: int) -> int:
        """That many days in minutes, and a little less at night, so that a class of an hour is on that day and does not go over midnight there."""
        return 60 * 24 * days - (120 if (utc_now() + timedelta(minutes=1)).astimezone(campus_timezone()).hour >= 22 else 0)

    def add_class(self, room: str, start: float, end: float, name: str = "Physics", **extra) -> str:
        """A class in `room` that starts and ends that many minutes from now."""
        event_id = f"ev-{len(self.store.schedules)}"
        made = {
            "event_id": event_id, "tenant_id": COLLEGE, "space_id": room, "course_or_dept_code": name, "cohort_id": "x",
            "start_time": self.at(start).isoformat(), "end_time": self.at(end).isoformat(), "priority_weight": 50,
            "buffer_mins": 10, "status": "ACTIVE", "attendee_count": 25, **extra,
        }
        try:
            self.store.schedules[event_id] = made
        except TypeError:  # a request has saved the timetable by now, so it is only changed the way a request does it
            with main_mod.persistence.change(self.store, COLLEGE):
                self.store.schedules[event_id] = made
        return event_id

    def state(self, who: dict | None = None) -> dict:
        res = self.call("GET", "/api/v1/state", who or self.student, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def room(self, code: str, who: dict | None = None) -> dict:
        return next(s for s in self.state(who)["spaces"] if s["code"] == code)

    def email(self, who: dict) -> str:
        return self.call("GET", "/api/auth/me", who).json()["user"]["email"]

    def post(self, path: str, who: dict, **body):
        return self.call("POST", path, who, {"tenant_id": COLLEGE, "role": "", **body})

    def qr(self, who: dict, room: str, action: str, reason: str = "FINISHED_EARLY"):
        return self.post("/api/v1/telemetry/qr-action", who, space_id=room, action=action, reason_code=reason)

    def refused(self, res, status: int, *words: str) -> None:
        """The request was refused, in a sentence that names what matters."""
        self.assertEqual(res.status_code, status, res.text)
        for word in words:
            self.assertIn(word.lower(), str(res.json()["detail"]).lower())
