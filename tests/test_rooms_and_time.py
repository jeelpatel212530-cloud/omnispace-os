"""What a room shows follows the timetable, the clock and the people in it."""

from __future__ import annotations

import time
from unittest.mock import patch

import backend.main as main_mod
from tests.campus_case import COLLEGE, CampusCase


class RoomCase(CampusCase):
    def live(self, room: str) -> str:
        return self.room(room)["live_state"]

    def check_unused(self) -> list:
        res = self.call("POST", "/api/v1/telemetry/evaluate-ghosts", self.manager, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["evaluated_ghosts"]


class TestRoomStates(RoomCase):
    def test_a_running_class_makes_the_room_booked_without_anyone_pressing_anything(self) -> None:
        now, later = self.add_class("A101", -5, 55, "Physics"), self.add_class("A101", 60, 120, "Chemistry")
        room = self.room("A101")
        self.assertEqual((room["live_state"], room["color_hex"], room["is_occupied"]), ("BOOKED", "#8B5CF6", False))
        self.assertEqual((room["now"]["event_id"], room["now"]["title"], room["next"]["event_id"]), (now, "Physics", later))
        self.assertEqual(set(room["now"]), {"event_id", "title", "start_time", "end_time"})
        self.assertIsNone(room["free_until"])

    def test_a_free_room_says_until_when(self) -> None:
        self.add_class("A101", 30, 90)
        self.add_class("A102", 60 * 30, 60 * 31)
        soon, tomorrow = self.room("A101"), self.room("A102")
        self.assertEqual((soon["live_state"], soon["now"], soon["free_until"]), ("AVAILABLE", None, soon["next"]["start_time"]))
        self.assertEqual((tomorrow["live_state"], tomorrow["next"], tomorrow["free_until"]), ("AVAILABLE", None, None))

    def test_a_room_frees_itself_when_the_class_ends(self) -> None:
        self.add_class("A101", -60, 30)
        self.add_class("A102", -60, 30)
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.assertEqual((self.live("A101"), self.live("A102")), ("OCCUPIED", "GHOST_CANDIDATE"))
        with patch("backend.core.utc_now", return_value=self.at(31)):
            states = self.store.room_states(COLLEGE)
        self.assertEqual((states["A101"]["live_state"], states["A102"]["live_state"]), ("AVAILABLE", "AVAILABLE"))

    def test_a_check_in_lasts_for_the_class_and_not_into_the_next_one(self) -> None:
        first = self.add_class("A101", -5, 100)
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.assertEqual(self.store.space_live_state["A101"]["occupied_until"], self.store.schedules[first]["end_time"])
        following = self.add_class("A102", 30, 90)
        self.qr(self.teacher, "A102", "CLAIM_ADHOC")
        self.assertEqual(self.store.space_live_state["A102"]["occupied_until"], self.store.schedules[following]["start_time"])
        early = self.add_class("A103", 10, 70)
        self.qr(self.teacher, "A103", "CHECK_IN")
        self.assertEqual(self.store.space_live_state["A103"]["occupied_until"], self.store.schedules[early]["end_time"])

    def test_a_sensor_reading_runs_out(self) -> None:
        main_mod.telemetry_engine.ingest_iot_webhook(COLLEGE, {"space_id": "A101", "anon_device_count": 25, "active_session_mins": 30})
        self.assertEqual((self.live("A101"), self.room("A101")["anon_device_count"]), ("OCCUPIED", 25))
        self.store.space_live_state["A101"]["occupied_until"] = self.at(-1).isoformat()
        self.assertEqual((self.live("A101"), self.room("A101")["anon_device_count"]), ("AVAILABLE", 0))

    def test_rooms_saved_by_the_older_version_as_occupied_because_booked_are_not_stuck(self) -> None:
        self.store.space_live_state["A101"].update(is_occupied=True, state_source="NATIVE_SCHEDULER")
        self.assertEqual(self.live("A101"), "AVAILABLE")

    def test_an_early_release_ends_the_class(self) -> None:
        event = self.add_class("A101", -40, 50)
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.assertEqual(self.qr(self.teacher, "A101", "EARLY_RELEASE").status_code, 200)
        self.assertEqual((self.live("A101"), self.store.schedules[event]["status"]), ("AVAILABLE", "RELEASED_EARLY"))
        self.assertEqual(self.check_unused(), [])
        self.assertEqual(self.live("A101"), "AVAILABLE")

    def test_releasing_a_room_without_a_class_records_no_invented_class_length(self) -> None:
        self.qr(self.teacher, "A101", "CLAIM_ADHOC")
        self.assertEqual(self.qr(self.teacher, "A101", "EARLY_RELEASE").status_code, 200)
        self.assertEqual(self.live("A101"), "AVAILABLE")
        self.assertEqual([o for o in self.store.override_events if o["tenant_id"] == COLLEGE], [])


class TestUnusedRooms(RoomCase):
    def setUp(self) -> None:
        super().setUp()
        self.store.space_live_state["A102"]["signal_seen"] = True  # somebody once checked in to the Arts Block

    def test_only_a_class_that_is_on_and_past_fifteen_minutes_is_unused(self) -> None:
        self.add_class("A101", -14, 60)
        self.add_class("A102", -16, 60)
        self.assertEqual((self.live("A101"), self.live("A102")), ("BOOKED", "GHOST_CANDIDATE"))
        self.assertEqual([g["room"] for g in self.check_unused()], ["A102"])

    def test_the_flag_goes_when_the_class_ends_or_somebody_comes(self) -> None:
        event = self.add_class("A101", -60, 30)
        self.check_unused()
        self.assertEqual(self.live("A101"), "GHOST_CANDIDATE")
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.assertEqual(self.live("A101"), "OCCUPIED")
        self.qr(self.teacher, "A101", "EARLY_RELEASE")
        self.store.schedules[event].update(status="ACTIVE", end_time=self.at(-1).isoformat())
        self.assertEqual(self.live("A101"), "AVAILABLE")

    def test_a_room_under_repair_is_not_unused(self) -> None:
        self.add_class("A101", -30, 30)
        self.post("/api/v1/work-orders", self.manager, space_id="A101", description="Wet floor")
        self.assertEqual(self.live("A101"), "MAINTENANCE_ACTIVE")
        self.assertEqual(self.check_unused(), [])

    def test_without_sensors_or_check_ins_nothing_is_called_unused(self) -> None:
        self.add_class("S101", -30, 30)
        self.assertEqual((self.live("S101"), self.check_unused()), ("BOOKED", []))
        self.qr(self.teacher, "S102", "CHECK_IN")
        self.assertEqual(self.live("S101"), "GHOST_CANDIDATE")

    def test_a_sensor_in_the_building_counts_as_evidence(self) -> None:
        self.add_class("S101", -30, 30)
        main_mod.telemetry_engine.ingest_iot_webhook(COLLEGE, {"space_id": "S102", "anon_device_count": 0})
        self.assertEqual(self.live("S101"), "GHOST_CANDIDATE")

    def test_a_missed_class_is_logged_once(self) -> None:
        def logged() -> int:
            with main_mod.persistence.transaction_of(COLLEGE) as db:
                return db.execute("SELECT COUNT(*) FROM omnispace_logs WHERE tenant_id = ? AND collection = 'occupancy_logs'", (COLLEGE,)).fetchone()[0]

        self.add_class("A101", -30, 30)
        before = logged()
        for _ in range(3):
            self.assertEqual(len(self.check_unused()), 1)
        self.assertEqual(logged() - before, 1)

    def test_a_building_that_only_measures_shows_no_flags(self) -> None:
        self.store.buildings["arts"]["operational_mode"] = "BASELINE_ONLY"
        self.add_class("A101", -30, 30)
        self.assertEqual((self.live("A101"), len(self.check_unused())), ("BOOKED", 1))


class TestClosingAWing(CampusCase):
    def close(self, status: str, who: dict | None = None):
        return self.post("/api/v1/hierarchy/zones/arts-wing/status", who or self.manager, status=status)

    def test_closed_rooms_show_closed_and_open_again(self) -> None:
        coming, over = self.add_class("A101", 30, 90), self.add_class("A101", -90, -30)
        res = self.close("MAINTENANCE_CLOSED")
        self.assertEqual(res.json()["cascaded_spaces"], ["A101", "A102", "A103"])
        self.assertEqual(self.room("A101")["live_state"], "MAINTENANCE_ACTIVE")
        self.assertEqual(self.room("S101")["live_state"], "AVAILABLE")
        self.assertTrue(self.store.schedules[coming]["reallocation_required"])
        self.assertNotIn("reallocation_required", self.store.schedules[over])
        self.close("ACTIVE")
        self.assertEqual(self.room("A101")["live_state"], "AVAILABLE")
        self.assertFalse(self.store.schedules[coming]["reallocation_required"])

    def test_a_whole_building_at_once(self) -> None:
        coming, elsewhere = self.add_class("A101", 30, 90), self.add_class("S101", 30, 90)
        way = "/api/v1/hierarchy/buildings/arts/status"
        self.refused(self.post(way, self.student, status="MAINTENANCE_CLOSED"), 403)
        self.refused(self.post(way, self.manager, status="BANANA"), 400, "open", "closed")
        self.refused(self.post("/api/v1/hierarchy/buildings/nowhere/status", self.manager, status="ACTIVE"), 404)
        res = self.post(way, self.manager, status="MAINTENANCE_CLOSED").json()
        self.assertEqual((res["zone_name"], res["cascaded_spaces"]), (self.store.buildings["arts"]["name"], ["A101", "A102", "A103"]))
        self.assertEqual([self.room(r)["live_state"] for r in ("A101", "S101")], ["MAINTENANCE_ACTIVE", "AVAILABLE"])
        self.assertTrue(self.store.schedules[coming]["reallocation_required"])
        self.assertNotIn("reallocation_required", self.store.schedules[elsewhere])
        self.assertEqual(len(res["reallocation_flagged_events"]), 1)
        self.post(way, self.manager, status="ACTIVE")
        self.assertEqual(self.room("A101")["live_state"], "AVAILABLE")

    def test_only_real_states_are_accepted(self) -> None:
        self.refused(self.close("BANANA"), 400, "open", "closed")
        self.assertEqual(self.store.spaces["A101"]["status"], "ACTIVE")

    def test_a_room_left_in_an_unknown_state_by_the_older_version_shows_closed(self) -> None:
        self.store.spaces["A101"]["status"] = "BANANA"
        self.assertEqual(self.room("A101")["live_state"], "MAINTENANCE_ACTIVE")


class TestSpeed(CampusCase):
    def test_a_large_campus_is_listed_quickly(self) -> None:
        for n in range(1500):
            self.add_room(f"R{n}", "sci", 60)
        for n in range(20000):
            start = (n // 1500) * 120 - 60
            self.add_class(f"R{n % 1500}", start, start + 90)
        started = time.perf_counter()
        rooms = self.store.get_enriched_spaces(COLLEGE)
        self.assertLess(time.perf_counter() - started, 0.8)
        self.assertEqual(sum(r["live_state"] == "BOOKED" for r in rooms), 1500)


class TestStudentsCheckIn(CampusCase):
    def scan(self, who: dict, payload: str, action: str = "CHECK_IN"):
        return self.post("/api/v1/connectors/qr-scan", who, qr_payload=payload, action=action)

    def test_a_student_needs_the_code_from_the_door(self) -> None:
        for action in ("CHECK_IN", "CLAIM_ADHOC"):
            self.refused(self.qr(self.student, "A101", action), 403, "Scan the code on the room's door to check in.")
        self.assertEqual(self.room("A101")["live_state"], "AVAILABLE")
        for unsigned in ("A101", "http://x/?qr_room=A101&plaque=guess"):
            self.assertEqual(self.scan(self.student, unsigned).status_code, 403, unsigned)
        door_link, _ = main_mod.qr_plaque_renderer.build_checkin_url(COLLEGE, "A101", "http://x")
        self.assertEqual(self.scan(self.student, door_link, "EARLY_RELEASE").status_code, 403)
        self.assertEqual(self.scan(self.student, door_link).status_code, 200)
        self.assertEqual(self.room("A101")["live_state"], "OCCUPIED")

    def test_a_student_is_never_given_the_code_over_the_network(self) -> None:
        self.assertEqual(self.call("GET", "/api/v1/telemetry/qr/A101", self.student, tenant_id=COLLEGE).status_code, 403)
        tablet = f"/api/v1/kiosk/{COLLEGE}/A101/status"
        self.assertIsNone(self.call("GET", tablet, self.student).json()["qr_token"])
        self.assertTrue(self.call("GET", tablet, self.teacher).json()["qr_token"].startswith("QR-A101-"))

    def test_staff_can_check_in_by_room_code(self) -> None:
        self.assertEqual(self.qr(self.teacher, "A101", "CHECK_IN").status_code, 200)
        self.assertEqual(self.scan(self.teacher, "A102").status_code, 200)
