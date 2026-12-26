"""Energy shows only what was recorded and switches only what it may; the emergency overview says what is known and since when."""

from __future__ import annotations

import json
import unittest

from tests.campus_case import COLLEGE, CampusCase

DEVICE = "bacnet://10.0.0.5/analogOutput:12"


class EnergyCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.add_room("LAB-1", "sci", 20, "wet_lab")

    def set_device(self, room: str, device: str, who: dict | None = None):
        return self.call("PUT", f"/api/v1/bms/spaces/{room}/device", who or self.manager, {"tenant_id": COLLEGE, "device_id": device})

    def unlock(self) -> None:
        self.assertEqual(self.post("/api/v1/bms/unlock", self.manager, pilot_ref="Checked by R. Shah, 12 January").status_code, 200)

    def throttle(self, room: str, who: dict | None = None):
        return self.call("POST", f"/api/v1/bms/spaces/{room}/throttle", who or self.manager, tenant_id=COLLEGE)

    def evaluate(self) -> dict:
        return self.call("GET", "/api/v1/bms/evaluate", self.manager, tenant_id=COLLEGE).json()

    def measure(self, room: str, devices: int = 0) -> None:
        res = self.call("POST", "/api/v1/telemetry/webhook", self.manager, {"space_id": room, "anon_device_count": devices}, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)


class TestSwitching(EnergyCase):
    def test_a_room_without_a_device_is_not_switched_and_says_so(self) -> None:
        self.refused(self.throttle("A101"), 409, "no connected device", "nothing was switched")
        self.unlock()
        self.measure("A101")
        self.refused(self.throttle("A101"), 409, "nothing was switched")
        self.assertNotIn("BMS_THROTTLE_EXECUTED", [e["event_type"] for e in self.store.event_feed])
        self.assertIn("No room has a connected device", self.evaluate()["summary"])

    def test_staff_can_enter_the_device_of_a_room(self) -> None:
        res = self.set_device("A101", f" {DEVICE} ")
        self.assertEqual((res.status_code, res.json()["device_id"]), (200, DEVICE), res.text)
        self.refused(self.set_device("A102", DEVICE), 409, "A101")
        self.refused(self.set_device("A102", "two words"), 400, "device id")
        for who in (self.teacher, self.student):
            self.assertEqual(self.set_device("A102", "x", who).status_code, 403)
        self.assertEqual(self.set_device("sp-lh204", "x").status_code, 404)
        self.assertIsNone(self.set_device("A101", "").json()["device_id"])

    def test_with_a_device_the_order_is_given_and_nothing_more_is_claimed(self) -> None:
        self.set_device("A101", DEVICE)
        self.refused(self.throttle("A101"), 412, "automatic control is off")
        self.unlock()
        self.refused(self.throttle("A101"), 409, "nothing has been measured")
        self.measure("A101", 12)
        self.refused(self.throttle("A101"), 409, "in use")
        self.measure("A101", 0)
        res = self.throttle("A101")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("cannot see whether the device did it", res.json()["message"])
        self.assertIn(DEVICE, [e["payload"].get("relay") for e in self.store.event_feed if e["event_type"] == "BMS_THROTTLE_EXECUTED"])

    def test_an_old_reading_and_a_lab_are_never_switched(self) -> None:
        self.set_device("A101", DEVICE)
        self.set_device("LAB-1", f"{DEVICE}3")
        self.unlock()
        self.measure("A101", 0)
        self.store.space_live_state["A101"]["last_telemetry_at"] = self.at(-16).isoformat()
        self.refused(self.throttle("A101"), 409, "16 minutes")
        self.measure("LAB-1", 0)
        self.refused(self.throttle("LAB-1"), 423, "wet lab", "never")
        statuses = {r["room_code"]: r["status"] for r in self.evaluate()["rooms"]}
        self.assertEqual(statuses, {"A101": "TELEMETRY_STALE_HOLD", "LAB-1": "HARD_EXCLUDED_SAFEGUARD"})

    def test_automatic_control_needs_a_name_and_can_be_taken_back(self) -> None:
        self.assertEqual(self.post("/api/v1/bms/unlock", self.manager).status_code, 422)
        self.refused(self.post("/api/v1/bms/unlock", self.manager, pilot_ref="  "), 400, "who checked")
        self.unlock()
        self.assertEqual(self.post("/api/v1/bms/lock", self.teacher).status_code, 403)
        self.assertEqual(self.post("/api/v1/bms/lock", self.manager).json()["bms_mode"], "RECOMMEND_ONLY")
        self.set_device("A101", DEVICE)
        self.measure("A101", 0)
        self.refused(self.throttle("A101"), 412, "off")

    def test_no_message_shows_a_code(self) -> None:
        self.set_device("A101", DEVICE)
        for room in ("A101", "A102", "LAB-1"):
            self.assertNotRegex(self.throttle(room).json()["detail"], r"\b4\d\d\b|[A-Z]+_[A-Z]+|relay|telemetry")


class TestRecordedHours(EnergyCase):
    def record(self, room: str, hours: float, who: dict | None = None, **power):
        return self.post(f"/api/v1/sustainability/{COLLEGE}/record", who or self.manager, space_id=room, idle_hours=hours, **power)

    def dashboard(self) -> dict:
        res = self.call("GET", f"/api/v1/sustainability/{COLLEGE}/dashboard", self.manager)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_nothing_is_shown_before_anything_was_recorded(self) -> None:
        board = self.dashboard()
        self.assertEqual(board["message"], "Nothing measured yet.")
        self.assertEqual(board["totals"], {"recorded_idle_hours": 0, "logged_kwh_saved": None, "logged_co2_avoided_kg": None})
        for word in ("inr", "projected", "estimated", "throttleable", "peak"):
            self.assertNotIn(word, json.dumps(board).lower())

    def test_hours_alone_give_hours_and_no_invented_energy(self) -> None:
        res = self.record("A101", 2)
        self.assertEqual((res.status_code, res.json()["idle_hours"], res.json()["kwh_saved"]), (200, 2, None), res.text)
        board = self.dashboard()
        self.assertEqual(board["totals"], {"recorded_idle_hours": 2, "logged_kwh_saved": None, "logged_co2_avoided_kg": None})
        self.assertIn("power", board["message"])

    def test_with_the_power_of_the_equipment_the_energy_follows(self) -> None:
        self.record("A101", 2, hvac_kw=3, lighting_kw=0.5)
        self.record("S101", 1)
        board = self.dashboard()
        self.assertEqual(board["totals"]["recorded_idle_hours"], 3)
        self.assertEqual(board["totals"]["logged_kwh_saved"], 7)
        self.assertAlmostEqual(board["totals"]["logged_co2_avoided_kg"], 5.01, places=2)
        self.assertEqual({b["building_name"]: (b["idle_hours"], b["kwh_saved"]) for b in board["by_building"]}, {"Arts Block": (2, 7), "Science Block": (1, 0)})

    def test_impossible_values_are_refused(self) -> None:
        for hours in (0, -1, 25, 1_000_000):
            with self.subTest(hours):
                self.refused(self.record("A101", hours), 400, "24")
        self.assertEqual(self.record("A101", 20).status_code, 200)
        self.refused(self.record("A101", 5), 400, "24", "4")  # 20 of today's 24 hours are already there
        self.refused(self.record("A102", 1, hvac_kw=5000), 400, "kW")
        self.refused(self.record("A102", 1, hvac_kw=-2), 400, "kW")
        self.refused(self.record("A102", 1, hvac_kw=1, grid_emission_factor=90), 400, "kg")

    def test_no_saving_for_a_room_in_use_or_protected(self) -> None:
        self.measure("A101", 9)
        self.refused(self.record("A101", 1), 409, "A101", "in use")
        self.refused(self.record("LAB-1", 1), 423, "wet lab")
        self.assertEqual(self.dashboard()["message"], "Nothing measured yet.")

    def test_only_staff_record(self) -> None:
        for who in (self.teacher, self.student):
            res = self.record("A101", 1, who)
            self.assertEqual(res.status_code, 403)
            self.assertNotIn("INSTRUCTOR", res.text)


class TestEmergencyOverview(EnergyCase):
    def overview(self, who: dict | None = None, acknowledged: bool = True):
        return self.call("GET", "/api/v1/triage/overlay", who or self.manager, tenant_id=COLLEGE, acknowledged=acknowledged)

    def rooms(self) -> dict:
        res = self.overview()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("NOT a certified life-safety system", res.json()["statutory_disclaimer"])
        return {r["room_code"]: r for r in res.json()["rooms"]}

    def test_the_notice_has_to_be_accepted_first(self) -> None:
        self.refused(self.overview(acknowledged=False), 428, "disclaimer")
        for who in (self.teacher, self.student):
            self.assertEqual(self.overview(who).status_code, 403)

    def test_what_is_known_and_since_when(self) -> None:
        self.measure("A101", 25)
        self.add_class("A102", -10, 50, "Chemistry")
        self.add_class("A101", -10, 50, "Physics")
        self.measure("S101", 0)
        rooms = self.rooms()
        self.assertEqual((rooms["A101"]["people"], rooms["A101"]["anon_device_count"], rooms["A101"]["class_now"]["title"]), ("SEEN", 25, "Physics"))
        self.assertLess(rooms["A101"]["measured_minutes_ago"], 1)
        self.assertEqual((rooms["S101"]["people"], rooms["S101"]["class_now"]), ("NONE_SEEN", None))
        # Nothing was ever measured in A102, but a class is on
        self.assertEqual((rooms["A102"]["people"], rooms["A102"]["last_measured_at"], rooms["A102"]["class_now"]["title"]), ("UNKNOWN", None, "Chemistry"))
        self.assertIn("Chemistry", rooms["A102"]["summary"])
        self.assertIn("unknown", rooms["A102"]["summary"].lower())
        self.assertEqual((rooms["S102"]["people"], rooms["S102"]["class_now"]), ("UNKNOWN", None))

    def test_an_old_reading_is_not_news(self) -> None:
        self.measure("A101", 25)
        live = self.store.space_live_state["A101"]
        live.update(last_telemetry_at=self.at(-180).isoformat(), occupied_until=self.at(-120).isoformat())
        room = self.rooms()["A101"]
        self.assertEqual(room["people"], "UNKNOWN")
        self.assertIn("3 hours ago", room["summary"])
        self.assertEqual(room["anon_device_count"], 0)

    def test_a_check_in_counts_as_seen(self) -> None:
        self.assertEqual(self.qr(self.teacher, "A103", "CHECK_IN").status_code, 200)
        room = self.rooms()["A103"]
        self.assertEqual(room["people"], "SEEN")
        self.assertIsNotNone(room["last_measured_at"])

    def test_the_rooms_with_people_come_first(self) -> None:
        self.add_class("S102", -10, 50, "Exam")
        self.measure("S101", 4)
        self.assertEqual([r["room_code"] for r in self.overview().json()["rooms"]][:2], ["S101", "S102"])


if __name__ == "__main__":
    unittest.main()
