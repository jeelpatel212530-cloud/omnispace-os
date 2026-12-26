"""Regression tests for assistant, analytics, energy, and real-institution UI fixes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

from backend.core import OmniSpaceStore
from backend.engines import (
    AICopilotAgent,
    AssetAndWorkOrderEngine,
    PredictiveRightSizingEngine,
    PriorityPreemptionScheduler,
    RBACEnforcer,
    SafeguardedBMSController,
    SpaceHoardingBroker,
    TelemetryAndGhostRoomEngine,
)
from backend.pre_stage6_upgrades import (
    RealtimeEventBroker,
    SustainabilityTelemetryEngine,
)
from backend.vertical_blueprints import VerticalBlueprintEngine

ROOT = Path(__file__).resolve().parent.parent


def _seed_real_institution(store: OmniSpaceStore, tenant_id: str = "real-college") -> None:
    """Create a fresh non-Horizon institution with its own buildings, floors, zones, and rooms."""
    store.organizations[tenant_id] = {
        "tenant_id": tenant_id,
        "name": "Real Engineering College",
        "deployment_tier": "SAAS",
        "ai_copilot_mode": "ENABLED",
        "wifi_polling_enabled": False,
        "bms_mode": "RECOMMEND_ONLY",
        "bms_automation_unlocked": False,
        "bms_validation_pilot_ref": None,
        "bms_hourly_baseline_kw": 2.4,
    }
    store.buildings["bldg-sci"] = {
        "building_id": "bldg-sci",
        "tenant_id": tenant_id,
        "campus_id": "cmp-real",
        "name": "Science Wing",
        "operational_mode": "STANDARD",
        "status": "ACTIVE",
    }
    store.floors["flr-sci-1"] = {
        "floor_id": "flr-sci-1",
        "tenant_id": tenant_id,
        "building_id": "bldg-sci",
        "name": "Floor 1",
        "level": 1,
        "status": "ACTIVE",
    }
    store.zones["zone-sci"] = {
        "zone_id": "zone-sci",
        "tenant_id": tenant_id,
        "floor_id": "flr-sci-1",
        "name": "Science Academic Zone",
        "status": "ACTIVE",
    }
    store.spaces["sp-sc101"] = {
        "space_id": "sp-sc101",
        "tenant_id": tenant_id,
        "building_id": "bldg-sci",
        "floor_id": "flr-sci-1",
        "zone_id": "zone-sci",
        "floor": "Floor 1",
        "code": "SC-101",
        "name": "Science Hall 101",
        "type": "LECTURE_HALL",
        "space_type": "LECTURE_HALL",
        "capacity": 100,
        "status": "ACTIVE",
        "bms_relay_id": "RLY-SC101",
        "bms_exclusion_zone": False,
    }
    store.spaces["sp-sc102"] = {
        "space_id": "sp-sc102",
        "tenant_id": tenant_id,
        "building_id": "bldg-sci",
        "floor_id": "flr-sci-1",
        "zone_id": "zone-sci",
        "floor": "Floor 1",
        "code": "SC-102",
        "name": "Seminar Room 102",
        "type": "SEMINAR_ROOM",
        "space_type": "SEMINAR_ROOM",
        "capacity": 40,
        "status": "ACTIVE",
        "bms_relay_id": "RLY-SC102",
        "bms_exclusion_zone": False,
    }
    store.spaces["sp-sc103"] = {
        "space_id": "sp-sc103",
        "tenant_id": tenant_id,
        "building_id": "bldg-sci",
        "floor_id": "flr-sci-1",
        "zone_id": "zone-sci",
        "floor": "Floor 1",
        "code": "SC-103",
        "name": "Chemistry Lab 103",
        "type": "WET_LAB",
        "space_type": "WET_LAB",
        "capacity": 35,
        "status": "ACTIVE",
        "bms_relay_id": "RLY-SC103",
        "bms_exclusion_zone": True,
    }
    now_iso = datetime.now(timezone.utc).isoformat()
    for sid in ("sp-sc101", "sp-sc102", "sp-sc103"):
        store.space_live_state[sid] = {
            "space_id": sid,
            "live_state": "AVAILABLE",
            "is_occupied": False,
            "anon_device_count": 0,
            "telemetry_source": "QR_CHECKIN",
            "last_telemetry_at": now_iso,
        }


class TestAssistantAnalyticsEnergyAndRealInstitutions(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.rbac = RBACEnforcer(self.store)
        self.scheduler = PriorityPreemptionScheduler(self.store, self.rbac)
        self.telemetry = TelemetryAndGhostRoomEngine(self.store, self.rbac)
        self.assets = AssetAndWorkOrderEngine(self.store, self.rbac)
        self.hoarding = SpaceHoardingBroker(self.store)
        self.right_sizing = PredictiveRightSizingEngine(self.store)
        self.bms = SafeguardedBMSController(self.store, self.rbac)
        self.copilot = AICopilotAgent(
            self.store,
            self.rbac,
            self.scheduler,
            self.telemetry,
            self.assets,
            self.hoarding,
            self.right_sizing,
            self.bms,
        )
        self.broker = RealtimeEventBroker(self.store)
        self.vertical_engine = VerticalBlueprintEngine(self.store, None, None)
        self.sustainability = SustainabilityTelemetryEngine(self.store, self.vertical_engine, self.broker)

    def test_copilot_dynamic_building_and_release_guards(self) -> None:
        _seed_real_institution(self.store, "real-college")
        self.store.space_live_state["sp-sc101"]["live_state"] = "OCCUPIED"
        self.store.space_live_state["sp-sc101"]["is_occupied"] = True

        # Dynamic building filter should match Science Wing for real-college
        avail = self.copilot.chat("real-college", "CENTRAL_ADMIN", "Find available rooms in Science Wing")
        avail_text = avail.get("answer") or avail.get("response") or avail.get("reply") or str(avail)
        self.assertIn("SC-102", avail_text)
        self.assertNotIn("LH-204", avail_text)

        # Safety guards: questions, negations, non-room releases must NOT release SC-101
        safe_prompts = [
            "Is the projector in SC-101 working?",
            "Do not release SC-101, exam running",
            "Can you release the exam results?",
            "report broken projector",
        ]
        for prompt in safe_prompts:
            self.copilot.chat("real-college", "CENTRAL_ADMIN", prompt)
            self.assertTrue(
                self.store.space_live_state["sp-sc101"]["is_occupied"],
                f"Prompt unexpectedly mutated SC-101: {prompt}",
            )

        # Explicit release command MUST release SC-101
        res = self.copilot.chat("real-college", "CENTRAL_ADMIN", "Release SC-101")
        self.assertFalse(self.store.space_live_state["sp-sc101"]["is_occupied"])
        self.assertEqual(self.store.compute_live_color("real-college", "sp-sc101")[0], "AVAILABLE")
        res_text = res.get("answer") or res.get("response") or res.get("reply") or str(res)
        self.assertIn("SC-101", res_text)

    def test_predictive_right_sizing_no_hardcoded_fake_data(self) -> None:
        _seed_real_institution(self.store, "real-college")
        # Fresh institution with no occupancy logs must return empty recommendations (no ECON-210/SH-202)
        empty_res = PredictiveRightSizingEngine(self.store).generate_recommendations("real-college")
        self.assertEqual(empty_res["recommendations"], [])

        # Add low-utilization logs on 100-seat SC-101 -> should recommend downsizing to 40-seat SC-102
        for days_ago in range(1, 4):
            self.store.occupancy_logs.append(
                {
                    "timestamp": (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(),
                    "tenant_id": "real-college",
                    "space_id": "sp-sc101",
                    "booked": True,
                    "anon_device_count": 15,
                }
            )
        rec_res = PredictiveRightSizingEngine(self.store).generate_recommendations("real-college")
        downsize = [r for r in rec_res["recommendations"] if r.get("recommendation_type") == "ROOM_DOWNSIZE"]
        self.assertTrue(downsize, "Expected data-driven ROOM_DOWNSIZE recommendation")
        self.assertIn("SC-101", downsize[0]["suggested_action"])
        self.assertIn("SC-102", downsize[0]["suggested_action"])

    def test_hoarding_broker_preserves_other_tenants_overflow_pool(self) -> None:
        self.store.overflow_pool = [
            {"tenant_id": "other-org", "department": "Physics", "released_hours": 10}
        ]
        SpaceHoardingBroker(self.store).analyze_and_release("horizon-univ")
        other_entries = [p for p in self.store.overflow_pool if p.get("tenant_id") == "other-org"]
        self.assertEqual(len(other_entries), 1, "Other tenant overflow_pool entries must not be wiped")

    def test_early_release_computes_real_schedule_duration(self) -> None:
        _seed_real_institution(self.store, "real-college")
        now = datetime.now(timezone.utc)
        self.store.schedules["sch-real-1"] = {
            "event_id": "sch-real-1",
            "tenant_id": "real-college",
            "space_id": "sp-sc101",
            "course_or_dept_code": "PHY-101",
            "title": "Physics Lecture",
            "start_time": (now - timedelta(minutes=30)).isoformat(),
            "end_time": (now + timedelta(minutes=60)).isoformat(),
            "status": "ACTIVE",
        }
        self.store.space_live_state["sp-sc101"]["is_occupied"] = True
        tok_res = self.telemetry.generate_qr_token("real-college", "sp-sc101")
        tok = tok_res.get("qr_token") or tok_res.get("token")
        self.telemetry.qr_action("real-college", "CENTRAL_ADMIN", "sp-sc101", "EARLY_RELEASE", tok)
        matching = [
            ovr for ovr in self.store.override_events
            if ovr.get("tenant_id") == "real-college" and ovr.get("space_id") == "sp-sc101"
        ]
        self.assertTrue(matching)
        self.assertEqual(matching[0]["scheduled_mins"], 90)
        self.assertGreaterEqual(matching[0]["actual_mins"], 25)
        self.assertLessEqual(matching[0]["actual_mins"], 35)

    def test_bms_and_sustainability_exclude_maintenance_and_align_math(self) -> None:
        _seed_real_institution(self.store, "real-college")
        # SC-101 is AVAILABLE (100 cap -> 2.4 + (100/50)*1.1 = 4.6 kW)
        # SC-102 has an open work order -> MAINTENANCE_ACTIVE -> excluded from both BMS and Sustainability
        self.assets.create_work_order(
            "real-college", "CENTRAL_ADMIN", "sp-sc102", "HVAC fault"
        )
        # SC-103 is bms_exclusion_zone -> marked HARD_EXCLUDED_SAFEGUARD in BMS and excluded from Sustainability eligible list

        bms_res = self.bms.evaluate_savings("real-college")
        eligible_bms = [r for r in bms_res["rooms"] if r["status"] in ("RECOMMEND_THROTTLE", "ELIGIBLE_AUTO_THROTTLE")]
        self.assertEqual([r["space_id"] for r in eligible_bms], ["sp-sc101"])
        self.assertAlmostEqual(eligible_bms[0]["projected_kwh_per_hr"], 4.6, places=2)
        self.assertNotIn("sp-sc102", [r["space_id"] for r in bms_res["rooms"]])

        sust_res = self.sustainability.get_sustainability_dashboard("real-college")
        self.assertAlmostEqual(sust_res["totals"]["live_throttleable_peak_kw"], 4.6, places=2)
        self.assertAlmostEqual(sust_res["totals"]["projected_daily_kwh_saved"], 11.5, places=2)
        self.assertAlmostEqual(sust_res["totals"]["estimated_monthly_cost_saved_inr"], 2150.5, places=2)
        locked_ids = [z["space_id"] for z in sust_res["hard_locked_critical_zones"]]
        self.assertEqual(locked_ids, ["sp-sc103"])

    def test_frontend_real_institution_and_mobile_hygiene(self) -> None:
        kiosk_js = (ROOT / "frontend" / "kiosk.js").read_text()
        self.assertNotIn('|| "horizon-univ"', kiosk_js)
        self.assertNotIn('|| "sp-lh204"', kiosk_js)

        app_js = (ROOT / "frontend" / "app.js").read_text()
        self.assertNotIn("/api/v1/bms/spaces/sp-wet206/throttle", app_js)
        self.assertNotIn("/api/v1/bms/spaces/sp-sh201/throttle", app_js)
        self.assertIn("First step: add your first building", app_js)

        kiosk_html = (ROOT / "frontend" / "kiosk.html").read_text()
        self.assertIn("104px", kiosk_html)

        styles_css = (ROOT / "frontend" / "styles.css").read_text()
        self.assertNotIn("overflow-x: clip", styles_css, "too wide parts are fixed, not hidden: see tests/e2e/test_daily_jobs.py")


if __name__ == "__main__":
    unittest.main()
