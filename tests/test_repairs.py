"""Faults: anyone can report one, every one has a due time, and a repair closes the room only when staff say so."""

from __future__ import annotations

from datetime import timedelta

import backend.main as main_mod
from backend.core import parse_iso, utc_now
from tests.campus_case import COLLEGE, CampusCase


class RepairCase(CampusCase):
    def report(self, who: dict | None = None, room: str = "A101", description: str = "Broken chair", **extra):
        return self.post("/api/v1/work-orders/report", who or self.student, space_id=room, description=description, **extra)

    def ticket(self, res) -> dict:
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        return self.store.work_orders[(body.get("work_order") or body)["ticket_id"]]

    def staff_ticket(self, **body):
        return self.post("/api/v1/work-orders", self.manager, **{"space_id": "A101", "description": "Leak", **body})

    def sla_ticket(self, **body):
        return self.post(f"/api/v1/sla/{COLLEGE}/work-orders", self.manager, **{"space_id": "A101", "description": "Leak", **body})

    def resolve(self, ticket: dict, who: dict | None = None):
        return self.call("POST", f"/api/v1/work-orders/{ticket['ticket_id']}/resolve", who or self.manager, tenant_id=COLLEGE)

    def minutes(self, ticket: dict) -> int:
        return round((parse_iso(ticket["sla_due_at"]) - parse_iso(ticket["created_at"])).total_seconds() / 60)


class TestReporting(RepairCase):
    def test_a_student_can_report_and_the_room_stays_as_it_is(self) -> None:
        self.add_class("A101", -5, 60)
        self.qr(self.teacher, "A101", "CHECK_IN")
        res = self.report()
        self.assertEqual(set(res.json()), {"ticket_id", "status", "sla_due_at"})
        self.assertEqual((self.ticket(res)["status"], self.ticket(res)["priority"]), ("OPEN", "MEDIUM"))
        room = self.room("A101")
        self.assertEqual((room["live_state"], room["now"] is None, room["open_work_orders"]), ("OCCUPIED", False, 1))

    def test_urgent_is_due_sooner(self) -> None:
        self.assertEqual((self.minutes(self.ticket(self.report())), self.minutes(self.ticket(self.report(urgent=True)))), (240, 45))

    def test_the_institutions_own_rules_count(self) -> None:
        res = self.call("PUT", f"/api/v1/sla/{COLLEGE}/policy", self.manager, {"tenant_id": COLLEGE, "timers_minutes": {"medium": 90}})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.minutes(self.ticket(self.report())), 90)

    def test_refusals(self) -> None:
        self.refused(self.report(description="  "), 400, "what is wrong")
        self.assertEqual(self.report(room="sp-lh204").status_code, 404)
        self.assertEqual(self.report(who=self.login("CENTRAL_ADMIN", "apex-coaching")).status_code, 403)

    def test_a_fault_from_the_door_tablet_does_not_close_the_room(self) -> None:
        main_mod.kiosk_engine.execute_kiosk_action(COLLEGE, "A101", "REPORT_FAULT", "k1", {"description": "Lamp", "priority": "HIGH"})
        ticket = next(w for w in self.store.work_orders.values() if w["tenant_id"] == COLLEGE)
        self.assertEqual((self.minutes(ticket), self.room("A101")["live_state"]), (45, "AVAILABLE"))


class TestDueTimes(RepairCase):
    def test_every_way_of_making_a_ticket_gives_a_due_time(self) -> None:
        released = self.qr(self.teacher, "A101", "EARLY_RELEASE", "EQUIPMENT_FAULT").json()["auto_work_order"]
        scanned = self.post("/api/v1/connectors/qr-scan", self.teacher, qr_payload="A102", action="EARLY_RELEASE",
                            reason_code="EQUIPMENT_FAULT").json()["auto_work_order"]
        assistant = main_mod.asset_wo_engine.create_work_order(COLLEGE, "FACILITY_MANAGER", "A103", "Lamp", source="AI_COPILOT")
        for ticket in (released, scanned, assistant, self.ticket(self.staff_ticket())):
            self.assertEqual(self.minutes(ticket), 240)

    def test_priority_counts(self) -> None:
        for body, minutes in (({"priority": "critical"}, 15), ({"priority": "HIGH"}, 45), ({"priority": "LOW"}, 720), ({}, 240),
                              ({"category": "icu_biomed_fault"}, 15), ({"category": "classroom_ac_fault", "priority": "HIGH"}, 45),
                              ({"custom_sla_minutes": 7}, 7)):
            self.assertEqual(self.minutes(self.ticket(self.sla_ticket(**body))), minutes, body)
        self.assertEqual(self.minutes(self.ticket(self.staff_ticket(priority="HIGH"))), 45)

    def test_nonsense_is_refused_and_opens_no_ticket(self) -> None:
        self.refused(self.sla_ticket(priority="BANANA"), 400, "BANANA")
        self.refused(self.sla_ticket(custom_sla_minutes=-5), 400, "minutes")
        self.refused(self.staff_ticket(description=" "), 400, "what is wrong")
        for timers in ({"medium": 0}, {" ": 5}):
            res = self.call("PUT", f"/api/v1/sla/{COLLEGE}/policy", self.manager, {"tenant_id": COLLEGE, "timers_minutes": timers})
            self.assertEqual(res.status_code, 400)
        self.assertEqual([w for w in self.store.work_orders.values() if w["tenant_id"] == COLLEGE], [])

    def test_a_ticket_from_the_older_version_without_a_due_time_reaches_the_watchdog(self) -> None:
        ticket = self.ticket(self.report())
        for key in ("sla_due_at", "sla_minutes", "sla_status", "escalation_level", "priority", "closes_room"):
            del ticket[key]
        ticket["created_at"] = (utc_now() - timedelta(hours=5)).isoformat()
        res = main_mod.sla_engine.run_sla_watchdog(COLLEGE)
        self.assertEqual([e["ticket_id"] for e in res["escalations"]], [ticket["ticket_id"]])


class TestResolving(RepairCase):
    def test_the_room_returns_to_its_true_state(self) -> None:
        self.add_class("A101", -5, 60)
        ticket = self.ticket(self.staff_ticket())
        self.assertEqual(self.room("A101")["live_state"], "MAINTENANCE_ACTIVE")
        self.assertEqual(self.resolve(ticket).json()["reverted_space_state"], "BOOKED")
        self.refused(self.resolve(ticket), 400, "already")

    def test_a_room_with_another_open_repair_stays_closed(self) -> None:
        first, second = self.ticket(self.staff_ticket()), self.ticket(self.staff_ticket())
        self.assertEqual(self.resolve(first).json()["reverted_space_state"], "MAINTENANCE_ACTIVE")
        self.assertEqual(self.resolve(second).json()["reverted_space_state"], "AVAILABLE")

    def test_equipment_of_another_institution_is_out_of_reach(self) -> None:
        self.assertEqual(self.staff_ticket(asset_id="ast-proj-204").status_code, 404)
        self.assertNotEqual(self.store.assets["ast-proj-204"]["health_status"], "FAULTY")

    def test_the_signed_in_person_acknowledges(self) -> None:
        ticket = self.ticket(self.report())
        path = f"/api/v1/sla/{COLLEGE}/work-orders/{ticket['ticket_id']}/acknowledge"
        self.assertEqual(self.call("POST", path, self.student, tenant_id=COLLEGE).status_code, 403)
        res = self.call("POST", path, self.manager, tenant_id=COLLEGE, actor_name="Somebody Else")
        self.assertEqual(res.json()["acknowledged_by"], "facility_manager.north-college@example.com")
        self.resolve(ticket)
        self.refused(self.call("POST", path, self.manager, tenant_id=COLLEGE), 400, "done")
