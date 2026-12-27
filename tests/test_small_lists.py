"""Shifts, equipment and walking times: what an institution enters itself, it can also take away again."""

from __future__ import annotations

from tests.campus_case import COLLEGE, CampusCase

ROSTER = f"/api/v1/sla/{COLLEGE}/roster"


class TestShifts(CampusCase):
    def test_a_shift_is_removed(self) -> None:
        made = self.post(ROSTER, self.manager, person_name="Ravi", role_title="Electrician", start_hour=8, end_hour=16).json()
        path = f"{ROSTER}/{made['shift_id']}"
        self.assertEqual(self.call("DELETE", path, self.teacher).status_code, 403)
        self.assertEqual(self.call("DELETE", path, self.manager).json()["person_name"], "Ravi")
        self.assertNotIn("Ravi", self.call("GET", ROSTER, self.manager).text)
        self.refused(self.call("DELETE", path, self.manager), 404, "not on the list")

    def test_all_can_go(self) -> None:
        for shift in self.call("GET", ROSTER, self.admin).json()["all_shifts"]:
            self.assertEqual(self.call("DELETE", f"{ROSTER}/{shift['shift_id']}", self.admin).status_code, 200)
        left = self.call("GET", ROSTER, self.admin).json()
        self.assertEqual((left["all_shifts"], left["primary_supervisor"]), ([], None))  # the first ones do not come back


class TestEquipment(CampusCase):
    def add(self, who: dict | None = None, **change):
        return self.post("/api/v1/assets", who or self.manager, **{"space_id": "A101", "name": "Epson projector", "category": "AV_PROJECTOR", "service_every_hours": 100, **change})

    def test_add_use_service_and_remove(self) -> None:
        self.assertEqual(self.add(self.teacher).status_code, 403)
        asset = self.add(used_hours=90).json()
        self.qr(self.teacher, "A101", "CLAIM_ADHOC")
        self.call("POST", "/api/v1/assets/runtime-tick", self.manager, tenant_id=COLLEGE, hours=8)
        self.assertEqual((self.state()["assets"][0]["health_status"], len(self.state()["predictive_alerts"])), ("CRITICAL", 1))
        self.assertEqual(self.call("POST", f"/api/v1/assets/{asset['asset_id']}/serviced", self.manager, tenant_id=COLLEGE).status_code, 200)
        self.assertEqual((self.state()["assets"][0]["health_status"], self.state()["predictive_alerts"]), ("HEALTHY", []))
        repair = self.post("/api/v1/work-orders", self.manager, space_id="A101", description="Lamp", asset_id=asset["asset_id"]).json()
        path = f"/api/v1/assets/{asset['asset_id']}"
        self.refused(self.call("DELETE", path, self.manager, tenant_id=COLLEGE), 400, "open repair")
        self.call("POST", f"/api/v1/work-orders/{repair['ticket_id']}/resolve", self.manager, tenant_id=COLLEGE)
        self.assertEqual(self.call("DELETE", path, self.manager, tenant_id=COLLEGE).status_code, 200)
        self.assertEqual(self.state()["assets"], [])

    def test_what_is_refused(self) -> None:
        self.refused(self.add(name="  "), 400, "name")
        self.refused(self.add(category="ROCKET"), 400, "ROCKET")
        self.refused(self.add(service_every_hours=0), 400, "hours")
        self.assertIn(self.add(space_id="nowhere").status_code, (403, 404))


class TestWalkingTimes(CampusCase):
    def set(self, who: dict | None = None, start: str = "arts", **minutes):
        return self.call("PUT", f"/api/v1/buildings/{start}/walking-times", who or self.manager, {"tenant_id": COLLEGE, "role": "FACILITY_MANAGER", "minutes": minutes})

    def known(self, building: str) -> list:
        found = self.call("GET", f"/api/v1/buildings/{building}/wayfinding", self.student, tenant_id=COLLEGE).json()["inter_building_transit"]
        return [(t["to_building_id"], t["walk_time_mins"]) for t in found]

    def test_both_ways_changed_and_taken_off(self) -> None:
        self.assertEqual(self.set(self.teacher, sci=4).status_code, 403)
        self.assertEqual(self.set(sci=4).status_code, 200, self.set(sci=4).text)
        self.assertEqual((self.known("arts"), self.known("sci")), ([("sci", 4)], [("arts", 4)]))
        self.set(start="sci", arts=6)
        self.assertEqual((self.known("arts"), self.known("sci")), ([("sci", 6)], [("arts", 6)]))
        self.set(sci=None)
        self.assertEqual((self.known("arts"), self.known("sci")), ([], []))

    def test_what_is_refused(self) -> None:
        self.refused(self.set(sci=0), 400, "between 1 and 120")
        self.refused(self.set(arts=3), 400, "another building")
        self.assertIn(self.set(**{"bldg-east": 3}).status_code, (403, 404))  # of another institution
