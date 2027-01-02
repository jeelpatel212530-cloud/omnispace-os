"""
Comprehensive unit & API tests for Pre-Stage 6:
- Phase 1: Config-Driven Multi-Vertical Blueprint Engine (5 verticals, role auto-seeding + 8-level conflict engine,
  HIPAA/DPDP PHI redaction, hard BMS locks on ICU/OT/Negative-Pressure/Wet Labs, high-rise statutory overlay).
- Phase 2:
  1. Tenant-isolated SSE real-time push broker (no cross-tenant leakage).
  2. Visitor/Contractor/Delivery QR Gatepass lifecycle, expiry enforcement, QR PNG generation,
     and zero-PII gate/parking capacity alerts.
  3. SLA Escalation Engine & Shift/Roster awareness (breach detection, on-duty supervisor routing, audit log).
  4. Zone-level Energy, Carbon & Sustainability telemetry strictly honoring hard BMS locks.
  5. Offline-first PWA manifest/sw.js & Room Kiosk mode with idempotent offline queue sync.
"""

from __future__ import annotations

import asyncio
import unittest
from datetime import timedelta

from backend.core import OmniSpaceStore, PermissionDeniedError, ZeroPIIViolationError, utc_now
from backend.engines import AssetAndWorkOrderEngine, BMSExclusionViolationError, RBACEnforcer, TelemetryAndGhostRoomEngine
from backend.governance import GovernanceEngine
from backend.pre_stage6_upgrades import (
    KioskActionEngine,
    RealtimeEventBroker,
    SLAEscalationAndShiftEngine,
    SustainabilityTelemetryEngine,
    VisitorGatepassAndParkingEngine,
)
from backend.tenant_vault import TenantVaultEngine
from backend.vertical_blueprints import VERTICAL_BLUEPRINTS, VerticalBlueprintEngine, redact_phi_text


class TestVerticalBlueprintsAndPreStage6Upgrades(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.rbac = RBACEnforcer(self.store)
        self.gov = GovernanceEngine(self.store)
        self.vault = TenantVaultEngine(self.store)
        self.telemetry = TelemetryAndGhostRoomEngine(self.store, self.rbac)
        self.asset_wo = AssetAndWorkOrderEngine(self.store, self.rbac)
        self.verticals = VerticalBlueprintEngine(self.store, self.vault, self.gov)
        self.broker = RealtimeEventBroker(self.store)
        self.gatepass = VisitorGatepassAndParkingEngine(self.store, self.broker)
        self.sla = SLAEscalationAndShiftEngine(self.store, self.broker)
        self.esg = SustainabilityTelemetryEngine(self.store, self.verticals, self.broker)
        self.kiosk = KioskActionEngine(
            self.store, self.telemetry, self.asset_wo, self.verticals, self.sla, self.broker
        )

    # ------------------------------------------------------------------
    # PHASE 1: Multi-Vertical Blueprint Engine
    # ------------------------------------------------------------------
    def test_all_five_verticals_registered_and_resolvable(self) -> None:
        expected = {"academic", "corporate", "healthcare", "housing_society", "high_rise"}
        self.assertEqual(set(VERTICAL_BLUEPRINTS.keys()), expected)
        for vid in expected:
            prof = self.verticals.update_vertical_profile(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", vertical_id=vid
            )
            bp = prof["blueprint"]
            self.assertEqual(prof["vertical_id"], vid)
            self.assertTrue(bp["default_roles"])
            self.assertTrue(bp["kpi_cards"])
            self.assertTrue(bp["legend_icons_3d"])
            self.assertTrue(bp["safeguard_rules"])

    def test_vertical_role_auto_seeding_validates_with_8_level_conflict_engine(self) -> None:
        prof = self.verticals.update_vertical_profile(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", vertical_id="healthcare", auto_seed_roles=True
        )
        self.assertIn("ICU Shift Lead", prof["seeded_custom_roles"])
        self.assertIn("OT Coordinator", prof["seeded_custom_roles"])
        dash = self.gov.get_org_custom_roles_dashboard("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        role_names = {r["name"] for r in dash["roles"]}
        self.assertIn("ICU Shift Lead", role_names)
        self.assertIn("OT Coordinator", role_names)

    def test_healthcare_phi_redaction_and_hard_bms_lock(self) -> None:
        self.verticals.update_vertical_profile("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", vertical_id="healthcare")
        raw = "Patient MRN-882199 email doctor@hospital.org phone 9876543210 needs ICU monitor calibration."
        redacted = redact_phi_text(raw)
        self.assertNotIn("882199", redacted)
        self.assertNotIn("doctor@hospital.org", redacted)
        self.assertIn("[REDACTED_MRN]", redacted)
        self.assertIn("[REDACTED_EMAIL]", redacted)

        # Add an ICU space and verify hard BMS lock prevents throttling
        self.store.spaces["sp-icu-1"] = {
            "space_id": "sp-icu-1",
            "tenant_id": "horizon-univ",
            "building_id": "bldg-east",
            "floor_id": "flr-e2",
            "zone_id": "zone-eb",
            "code": "ICU-01",
            "name": "Intensive Care Unit 1",
            "type": "icu",
            "capacity": 12,
            "bms_exclusion_zone": False,
            "status": "ACTIVE",
        }
        with self.assertRaises(BMSExclusionViolationError):
            self.esg.record_zone_savings("horizon-univ", "CENTRAL_ADMIN", "sp-icu-1", idle_hours=2.0)

    def test_high_rise_mandatory_refuge_overlay_and_floor_isolation(self) -> None:
        prof = self.verticals.update_vertical_profile(
            "CENTRAL_ADMIN",
            "horizon-univ",
            "horizon-univ",
            vertical_id="high_rise",
            custom_overrides={"safeguard_rules": {"mandatory_non_dismissible_refuge_overlay": False}},
        )
        rules = prof["blueprint"]["safeguard_rules"]
        self.assertTrue(rules["mandatory_non_dismissible_refuge_overlay"])
        self.assertTrue(rules["strict_tenant_floor_isolation"])
        with self.assertRaises(PermissionDeniedError):
            self.verticals.enforce_vertical_safeguards(
                "horizon-univ",
                "floor_access",
                {"allowed_floor_ids": ["flr-10"], "target_floor_id": "flr-22"},
            )

    # ------------------------------------------------------------------
    # UPGRADE 1: Tenant-Isolated SSE Broker
    # ------------------------------------------------------------------
    def test_sse_broker_tenant_isolation(self) -> None:
        async def _run() -> list[str]:
            frames = []
            gen = self.broker.stream_tenant_events("horizon-univ", heartbeat_seconds=1.0, max_events=2, include_recent=0)
            first = await gen.__anext__()
            frames.append(first)
            self.broker.emit_structured("apex-coaching", "GATEPASS_SCANNED", payload={"pass_id": "gp-other"})
            self.broker.emit_structured("horizon-univ", "GATEPASS_SCANNED", payload={"pass_id": "gp-hz-1"})
            second = await gen.__anext__()
            frames.append(second)
            return frames

        frames = asyncio.run(_run())
        self.assertIn("STREAM_CONNECTED", frames[0])
        self.assertIn("gp-hz-1", frames[1])
        self.assertNotIn("gp-other", frames[1])

    # ------------------------------------------------------------------
    # UPGRADE 2: Visitor Gatepass, QR PNG, Expiry & Zero-PII Capacity Alerts
    # ------------------------------------------------------------------
    def test_gatepass_lifecycle_qr_png_expiry_and_capacity_alert(self) -> None:
        gp = self.gatepass.create_gatepass(
            "horizon-univ",
            "STANDARD_USER",
            visitor_label="Vendor Badge #19",
            pass_type="contractor",
            gate_id="MAIN_GATE",
            parking_bay_id="VISITOR_LOT_A",
            valid_minutes=60,
        )
        self.assertEqual(gp["status"], "requested")

        # Pure-Python PNG QR generation (magic PNG header)
        png = self.gatepass.render_gatepass_qr_png("horizon-univ", gp["pass_id"])
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

        approved = self.gatepass.approve_gatepass("horizon-univ", "CENTRAL_ADMIN", gp["pass_id"])
        self.assertEqual(approved["status"], "approved")

        self.gatepass.update_gate_parking_telemetry(
            "horizon-univ", {"bay_id": "VISITOR_LOT_A", "occupied_slots": 18, "total_slots": 20}
        )
        checked_in = self.gatepass.scan_gatepass("horizon-univ", gp["qr_token"], action="CHECK_IN")
        self.assertTrue(checked_in["accepted"])
        self.assertEqual(checked_in["gatepass"]["status"], "checked_in")
        self.assertTrue(any(a["alert_type"] == "PARKING_CAPACITY_ALERT" for a in checked_in["alerts"]))

        checked_out = self.gatepass.scan_gatepass("horizon-univ", gp["qr_token"], action="CHECK_OUT")
        self.assertEqual(checked_out["gatepass"]["status"], "checked_out")

        # Automatic expiry enforcement on scan
        gp_exp = self.gatepass.create_gatepass(
            "horizon-univ",
            "CENTRAL_ADMIN",
            visitor_label="Late Delivery #7",
            pass_type="delivery",
            valid_until_iso=(utc_now() - timedelta(minutes=5)).isoformat(),
            auto_approve=True,
        )
        exp_scan = self.gatepass.scan_gatepass("horizon-univ", gp_exp["qr_token"], action="CHECK_IN")
        self.assertFalse(exp_scan["accepted"])
        self.assertEqual(exp_scan["gatepass"]["status"], "expired")

        # Zero-PII enforcement on gate/parking telemetry
        with self.assertRaises(ZeroPIIViolationError):
            self.gatepass.update_gate_parking_telemetry(
                "horizon-univ", {"gate_id": "MAIN_GATE", "visitor_name": "Should Reject"}
            )

    # ------------------------------------------------------------------
    # UPGRADE 3: SLA Escalation Engine & Shift/Roster Awareness
    # ------------------------------------------------------------------
    def test_sla_breach_escalates_to_on_duty_supervisor_and_logs_audit(self) -> None:
        wo = self.asset_wo.create_work_order("horizon-univ", "CENTRAL_ADMIN", "sp-lh204", "ICU Monitor Fault")
        past_created = utc_now() - timedelta(minutes=30)
        stamped = self.sla.attach_sla_to_work_order(
            "horizon-univ",
            wo["ticket_id"],
            category="icu_biomed_fault",
            priority="CRITICAL",
            created_at_override=past_created,
        )
        self.assertEqual(stamped["sla_minutes"], 15)

        res = self.sla.run_sla_watchdog("horizon-univ")
        self.assertEqual(res["escalated_count"], 1)
        esc = res["escalations"][0]
        self.assertEqual(esc["ticket_id"], wo["ticket_id"])
        self.assertEqual(esc["escalation_level"], 1)
        self.assertTrue(esc["immutable"])
        self.assertIsNotNone(esc["escalated_to"])

    # ------------------------------------------------------------------
    # UPGRADE 4: Zone-Level Energy, Carbon & Sustainability Telemetry
    # ------------------------------------------------------------------
    def test_sustainability_calculation_and_wet_lab_hard_lock(self) -> None:
        rec = self.esg.record_zone_savings(
            "horizon-univ", "FACILITY_MANAGER", "sp-sh201", idle_hours=2.0, hvac_kw=3.0, lighting_kw=0.5, grid_emission_factor=0.7
        )
        self.assertAlmostEqual(rec["kwh_saved"], 7.0, places=2)
        self.assertAlmostEqual(rec["co2_avoided_kg"], 4.9, places=2)

        with self.assertRaises(BMSExclusionViolationError):
            self.esg.record_zone_savings("horizon-univ", "CENTRAL_ADMIN", "sp-wet206", idle_hours=2.0)

        dash = self.esg.get_sustainability_dashboard("horizon-univ")
        self.assertGreaterEqual(dash["totals"]["logged_kwh_saved"], 7.0)
        locked_ids = {s["space_id"] for s in dash["hard_locked_critical_zones"]}
        self.assertIn("sp-wet206", locked_ids)
        self.assertIn("sp-srv207", locked_ids)

    # ------------------------------------------------------------------
    # UPGRADE 5: Offline-First PWA & Room Kiosk Idempotent Sync
    # ------------------------------------------------------------------
    def test_kiosk_offline_queue_idempotency_and_status(self) -> None:
        status = self.kiosk.get_kiosk_status("horizon-univ", "sp-lh204")
        self.assertEqual(status["space"]["space_id"], "sp-lh204")
        self.assertEqual(status["stream_url"], "/api/v1/stream/horizon-univ")

        actions = [
            {"action_type": "QR_CHECK_IN", "idempotency_key": "idem-001", "client_timestamp": "2026-12-14T10:00:00Z"},
            {"action_type": "QR_CHECK_IN", "idempotency_key": "idem-001", "client_timestamp": "2026-12-14T10:00:01Z"},
            {
                "action_type": "REPORT_FAULT",
                "idempotency_key": "idem-002",
                "payload": {"description": "Projector HDMI flickers"},
                "client_timestamp": "2026-12-14T10:01:00Z",
            },
        ]
        sync1 = self.kiosk.sync_offline_queue("horizon-univ", "sp-lh204", actions)
        self.assertEqual(sync1["processed_count"], 2)
        self.assertEqual(sync1["deduplicated_count"], 1)

        sync2 = self.kiosk.sync_offline_queue("horizon-univ", "sp-lh204", actions)
        self.assertEqual(sync2["processed_count"], 0)
        self.assertEqual(sync2["deduplicated_count"], 3)

    # ------------------------------------------------------------------
    # FASTAPI APP ROUTE REGISTRATION & STATIC PWA FILES SMOKE TEST
    # ------------------------------------------------------------------
    def test_fastapi_routes_and_pwa_assets_registered(self) -> None:
        from backend.main import app, FRONTEND_DIR

        paths = set(app.openapi().get("paths", {}).keys())
        for r in app.routes:
            if getattr(r, "path", ""):
                paths.add(r.path)
            orig = getattr(r, "original_router", None)
            if orig is not None:
                for sub in getattr(orig, "routes", []) or []:
                    if getattr(sub, "path", ""):
                        paths.add(sub.path)
        required_paths = {
            "/api/v1/vertical-blueprints",
            "/api/v1/org/{target_tenant_id}/vertical-profile",
            "/api/v1/stream/{target_tenant_id}",
            "/api/v1/gatepasses/{target_tenant_id}",
            "/api/v1/gatepasses/{target_tenant_id}/scan",
            "/api/v1/gatepasses/{target_tenant_id}/{pass_id}/qr.png",
            "/api/v1/sla/{target_tenant_id}/policy",
            "/api/v1/sla/{target_tenant_id}/roster",
            "/api/v1/sla/{target_tenant_id}/watchdog",
            "/api/v1/sustainability/{target_tenant_id}/dashboard",
            "/api/v1/sustainability/{target_tenant_id}/record",
            "/manifest.json",
            "/sw.js",
            "/kiosk/{target_tenant_id}/{space_id}",
            "/api/v1/kiosk/{target_tenant_id}/{space_id}/status",
            "/api/v1/kiosk/{target_tenant_id}/{space_id}/sync",
        }
        for p in required_paths:
            self.assertIn(p, paths, f"Missing route: {p}")

        self.assertTrue((FRONTEND_DIR / "manifest.json").exists())
        self.assertTrue((FRONTEND_DIR / "sw.js").exists())

    def test_browsers_find_the_icon_where_they_look_for_it(self) -> None:
        from fastapi.testclient import TestClient

        from backend.main import app

        got = TestClient(app).get("/favicon.ico")  # asked for by the browser itself, for a file or a page without an icon of its own
        self.assertEqual((got.status_code, got.headers["content-type"]), (200, "image/svg+xml"))
        self.assertTrue((FRONTEND_DIR / "kiosk.html").exists())
        self.assertTrue((FRONTEND_DIR / "kiosk.js").exists())
        self.assertTrue((FRONTEND_DIR / "vertical_and_upgrades.js").exists())

    def test_3d_scene_detailed_rooms_and_washrooms_for_all_verticals(self) -> None:
        from backend.spatial_ai import SpatialAIEngine

        spatial = SpatialAIEngine(self.store, self.vault)
        for vid in ("academic", "corporate", "healthcare", "housing_society", "high_rise"):
            self.verticals.update_vertical_profile(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", vertical_id=vid, auto_seed_roles=False
            )
            scene = spatial.get_3d_scene("horizon-univ")
            self.assertEqual(scene["vertical_id"], vid)
            self.assertTrue(scene["buildings_3d"], f"No buildings for {vid}")
            for bldg in scene["buildings_3d"]:
                self.assertEqual(bldg["vertical_id"], vid)
                self.assertGreaterEqual(bldg["washrooms_count"], 3)
                self.assertTrue(bldg["floors_architecture"])
                for fl in bldg["floors_architecture"]:
                    self.assertIn("slab_box", fl)
                    self.assertIn("corridor_box", fl)
                    self.assertTrue(fl["rooms"], f"Missing rooms on floor for {vid}")
                    wc_types = {wc["gender_type"] for wc in fl["washrooms"]}
                    self.assertEqual(wc_types, {"MEN", "WOMEN", "ACCESSIBLE"})
                    core_types = {c["core_type"] for c in fl["vertical_core"]}
                    self.assertEqual(core_types, {"ELEVATOR", "STAIRWELL"})
                    for rm in fl["rooms"]:
                        self.assertIn("furniture_type", rm)
                        self.assertIn("door_side", rm)


if __name__ == "__main__":
    unittest.main()
