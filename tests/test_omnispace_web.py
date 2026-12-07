"""
End-to-end automated verification for all 6 phases of the OmniSpace Unified Web App.
Runs with Python 3.9+ standard library only (zero external dependencies required).
"""

import unittest

from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    ZeroPIIViolationError,
)
from backend.engines import (
    AICopilotAgent,
    AdapterRegistry,
    AssetAndWorkOrderEngine,
    BMSExclusionViolationError,
    BMSOccupancyGuardError,
    BMSValidationRequiredError,
    CopilotDisabledError,
    DisclaimerRequiredError,
    EmergencyTriageService,
    GridBuilderNormalizer,
    HierarchyCascadeEngine,
    Phase6DeploymentAndAuditEngine,
    PredictiveRightSizingEngine,
    PriorityPreemptionScheduler,
    RBACEnforcer,
    SafeguardedBMSController,
    SanitizedETLWorker,
    SpaceHoardingBroker,
    TelemetryAndGhostRoomEngine,
)


class TestOmniSpaceAllSixPhases(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.rbac = RBACEnforcer(self.store)
        self.hierarchy = HierarchyCascadeEngine(self.store, self.rbac)
        self.grid = GridBuilderNormalizer(self.store, self.rbac)
        self.etl = SanitizedETLWorker(self.store)
        self.scheduler = PriorityPreemptionScheduler(self.store, self.rbac)
        self.telemetry = TelemetryAndGhostRoomEngine(self.store, self.rbac)
        self.assets_wo = AssetAndWorkOrderEngine(self.store, self.rbac)
        self.hoarding = SpaceHoardingBroker(self.store)
        self.right_sizing = PredictiveRightSizingEngine(self.store)
        self.bms = SafeguardedBMSController(self.store, self.rbac)
        self.triage = EmergencyTriageService(self.store, self.rbac)
        self.copilot = AICopilotAgent(
            self.store, self.rbac, self.scheduler, self.telemetry,
            self.assets_wo, self.hoarding, self.right_sizing, self.bms,
        )
        self.phase6 = Phase6DeploymentAndAuditEngine(self.store, self.rbac)

    def test_phase1_rls_isolation_rbac_and_hierarchy_cascade(self) -> None:
        # Cross-tenant isolation
        with self.assertRaises(TenantIsolationError):
            self.store.get_by_tenant(self.store.spaces, "apex-coaching", "sp-lh204")

        # Standard user blocked from hierarchy closure
        with self.assertRaises(PermissionDeniedError):
            self.hierarchy.set_zone_status("horizon-univ", "STANDARD_USER", "zone-ea", "MAINTENANCE_CLOSED")

        # Admin closes Wing A -> cascades to child rooms & flags schedules
        res = self.hierarchy.set_zone_status("horizon-univ", "CENTRAL_ADMIN", "zone-ea", "MAINTENANCE_CLOSED")
        self.assertIn("LH-204", res["cascaded_spaces"])
        state_label, _ = self.store.compute_live_color("horizon-univ", "sp-lh204")
        self.assertEqual(state_label, "MAINTENANCE_ACTIVE")

        # Guest token room scoping
        tok = self.rbac.issue_guest_token("horizon-univ", "CENTRAL_ADMIN", ["sp-sh201"], ttl_minutes=60)
        self.rbac.check("GUEST", "read_spaces", guest_token=tok["token_id"], space_id="sp-sh201")
        with self.assertRaises(PermissionDeniedError):
            self.rbac.check("GUEST", "read_spaces", guest_token=tok["token_id"], space_id="sp-lh204")

        # Adapter tier switching
        on_prem = AdapterRegistry.describe_tier("ON_PREM", "OLLAMA_LOCAL", False)
        self.assertIn("MinIO", on_prem["storage_adapter"])

    def test_phase2_grid_etl_and_priority_preemption_scheduler(self) -> None:
        # Grid builder publishes normalized SVG space
        sp = self.grid.add_grid_space("horizon-univ", "CENTRAL_ADMIN", "CR-299", "New Room", "classroom", 60, 100, 100, 150, 100)
        self.assertIn("M ", sp["normalized_svg_path"])

        # Sanitized ETL strips PII & flags ghost/overflow/unmapped anomalies
        dirty_csv = (
            "course_code,room_code,time_slot,enrolled,student_name,phone_number,notes\n"
            "CS-1,LH-204,Mon 10:00,170,Aarav,9876543210,Email prof@univ.edu Aadhaar 1234 5678 9012\n"
            "CS-2,OLD-99,Mon 10:00,20,Priya,9123456789,Unmapped\n"
        )
        etl_res = self.etl.sanitize_csv("horizon-univ", dirty_csv)
        self.assertIn("student_name", etl_res["dropped_pii_columns"])
        self.assertGreaterEqual(etl_res["inline_pii_redactions"], 2)
        anomaly_types = {a["type"] for a in etl_res["anomalies_flagged"]}
        self.assertIn("CAPACITY_OVERFLOW", anomaly_types)
        self.assertIn("UNMAPPED_LEGACY_ROOM", anomaly_types)

        # Priority 100 exam preempts Priority 50 lecture in LH-204 and relocates it with transit buffer
        booked = self.scheduler.book_with_preemption(
            "horizon-univ", "CENTRAL_ADMIN", "FINAL-EXAM-999",
            min_capacity=120, priority_weight=100, buffer_mins=15, preferred_space_id="sp-lh204",
        )
        self.assertEqual(booked["assigned_room"], "LH-204")
        self.assertGreaterEqual(len(booked["preempted_and_relocated"]), 1)
        self.assertGreaterEqual(booked["preempted_and_relocated"][0]["required_buffer_mins"], 17)

    def test_phase3_zero_pii_telemetry_qr_and_ghost_room_shadow_mode(self) -> None:
        # Rotating QR token
        qr = self.telemetry.generate_qr_token("horizon-univ", "sp-sh201")
        self.assertTrue(qr["zero_pii"])
        self.assertTrue(qr["rotating_qr_token"].startswith("QR-SH-201-"))

        # Zero-PII IoT webhook blocks personal data
        with self.assertRaises(ZeroPIIViolationError):
            self.telemetry.ingest_iot_webhook("horizon-univ", {"space_id": "sp-sh201", "student_name": "Riya"})

        # Clean IoT webhook succeeds
        ok = self.telemetry.ingest_iot_webhook("horizon-univ", {"space_id": "sp-sh201", "anon_device_count": 28})
        self.assertTrue(ok["zero_pii_verified"])
        self.assertTrue(ok["is_occupied"])

        # Ghost-room evaluation in SHADOW_RECOMMEND logs recommendation without releasing
        ghosts = self.telemetry.run_ghost_room_evaluation("horizon-univ")
        self.assertTrue(any(g["room"] == "SH-202" and "SHADOW_RELEASE_RECOMMENDED" in g["action_taken"] for g in ghosts["evaluated_ghosts"]))

    def test_phase4_asset_runtime_and_equipment_fault_work_order(self) -> None:
        # Runtime tick generates exam-risk predictive alert for LH-204 projector
        tick = self.assets_wo.run_runtime_tick("horizon-univ", hours_increment=40.0)
        self.assertGreaterEqual(len(tick["new_alerts"]), 1)
        self.assertTrue(any(a["exam_risk_flag"] for a in tick["new_alerts"]))

        # EQUIPMENT_FAULT creates Red work order; resolving reverts room color
        wo = self.assets_wo.create_work_order("horizon-univ", "INSTRUCTOR", "sp-sh201", "Broken projector", source="EQUIPMENT_FAULT_HOOK")
        state_red, _ = self.store.compute_live_color("horizon-univ", "sp-sh201")
        self.assertEqual(state_red, "MAINTENANCE_ACTIVE")
        resolved = self.assets_wo.resolve_work_order("horizon-univ", "FACILITY_MANAGER", wo["ticket_id"])
        self.assertEqual(resolved["reverted_space_state"], "AVAILABLE")

    def test_phase5_ai_copilot_rbac_models_bms_safeguards_and_triage(self) -> None:
        # Admin multi-step AI Co-Pilot prompt executes both search and work-order tool
        chat = self.copilot.chat(
            "horizon-univ", "CENTRAL_ADMIN",
            "Find three available seminar halls in the East Block for 80 attendees tomorrow at 2 PM and assign A/V prep to the tech team",
        )
        tools = [t["tool"] for t in chat["tool_traces"]]
        self.assertIn("find_available_spaces", tools)
        self.assertIn("create_work_order", tools)

        # Student role blocked from creating work orders via AI Co-Pilot
        student_chat = self.copilot.chat(
            "horizon-univ", "STANDARD_USER",
            "Find available seminar halls for 80 attendees and assign A/V prep to the tech team",
        )
        wo_trace = next(t for t in student_chat["tool_traces"] if t["tool"] == "create_work_order")
        self.assertEqual(wo_trace["rbac_status"], "DENIED")

        # Tier 3 CPU-only mode disables chat while Space-Hoarding Broker still runs
        self.store.organizations["horizon-univ"]["ai_copilot_mode"] = "COPILOT_DISABLED"
        with self.assertRaises(CopilotDisabledError):
            self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "Find rooms")
        hoard = self.hoarding.analyze_and_release("horizon-univ")
        self.assertGreaterEqual(hoard["blocks_released_to_overflow_pool"], 1)

        # Predictive right-sizing recommends trimming ROB-401 lab
        rs = self.right_sizing.generate_recommendations("horizon-univ")
        self.assertTrue(any(r["recommendation_type"] == "DURATION_TRIM" for r in rs["recommendations"]))

        # BMS hard exclusion blocks Wet Lab (423) & Recommend-Only blocks SH-201 (412) until unlocked
        with self.assertRaises(BMSExclusionViolationError):
            self.bms.throttle_space("horizon-univ", "CENTRAL_ADMIN", "sp-wet206")
        with self.assertRaises(BMSValidationRequiredError):
            self.bms.throttle_space("horizon-univ", "CENTRAL_ADMIN", "sp-sh201")
        self.bms.unlock_automation("horizon-univ", "CENTRAL_ADMIN", "PILOT-REF-2026")
        throttled = self.bms.throttle_space("horizon-univ", "CENTRAL_ADMIN", "sp-sh201")
        self.assertEqual(throttled["status"], "THROTTLED")
        # Wet lab STILL blocked even after automation unlock!
        with self.assertRaises(BMSExclusionViolationError):
            self.bms.throttle_space("horizon-univ", "CENTRAL_ADMIN", "sp-wet206")

        # Regression Fix 1 (High): Occupied room (42 devices) or stale telemetry MUST block BMS throttle (409)
        self.telemetry.ingest_iot_webhook("horizon-univ", {"space_id": "sp-sh201", "anon_device_count": 42, "active_session_mins": 60})
        with self.assertRaises(BMSOccupancyGuardError):
            self.bms.throttle_space("horizon-univ", "CENTRAL_ADMIN", "sp-sh201")
        # Release SH-201 so it is empty, then simulate stale telemetry (>15m old) -> still blocked
        self.telemetry.qr_action("horizon-univ", "CENTRAL_ADMIN", "sp-sh201", "EARLY_RELEASE", reason_code="FINISHED_EARLY")
        self.store.space_live_state["sp-sh201"]["last_telemetry_at"] = "2020-01-01T00:00:00+00:00"
        with self.assertRaises(BMSOccupancyGuardError):
            self.bms.throttle_space("horizon-univ", "CENTRAL_ADMIN", "sp-sh201")
        # Fresh empty telemetry -> succeeds
        self.telemetry.ingest_iot_webhook("horizon-univ", {"space_id": "sp-sh201", "anon_device_count": 0})
        self.assertEqual(self.bms.throttle_space("horizon-univ", "CENTRAL_ADMIN", "sp-sh201")["status"], "THROTTLED")

        # Regression Fix 2 (Medium): Co-Pilot 'Space-Hoarding Broker' shortcut must NOT release LH-204 or create a work order
        self.store.organizations["horizon-univ"]["ai_copilot_mode"] = "LOCAL_BUILT_IN"
        wos_before = len(self.store.work_orders)
        lh_occupied_before = self.store.space_live_state["sp-lh204"]["is_occupied"]
        hoard_chat = self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "Run space hoarding analysis and release idle labs")
        self.assertEqual([t["tool"] for t in hoard_chat["tool_traces"]], ["run_space_hoarding_broker"])
        self.assertEqual(len(self.store.work_orders), wos_before)
        self.assertEqual(self.store.space_live_state["sp-lh204"]["is_occupied"], lh_occupied_before)

        # Legitimate broken AC prompt still routes to EQUIPMENT_FAULT + FACILITIES_HVAC
        fault_chat = self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "Report broken AC in LH-204 and release the room")
        self.assertEqual([t["tool"] for t in fault_chat["tool_traces"]], ["early_release_room", "create_work_order"])

        # Emergency Triage blocked without disclaimer, allowed with disclaimer
        with self.assertRaises(DisclaimerRequiredError):
            self.triage.get_overlay("horizon-univ", "CENTRAL_ADMIN", disclaimer_acknowledged=False)
        overlay = self.triage.get_overlay("horizon-univ", "CENTRAL_ADMIN", disclaimer_acknowledged=True)
        self.assertTrue(overlay["zero_pii"])
        self.assertIn("NOT a certified life-safety system", overlay["statutory_disclaimer"])

    def test_phase6_migration_snapshot_and_pilot_audit_report(self) -> None:
        snap = self.phase6.generate_encrypted_migration_snapshot("horizon-univ", "CENTRAL_ADMIN", "ON_PREM")
        self.assertTrue(snap["sla_under_1_hour"])
        self.assertEqual(len(snap["sha256_parity_digest"]), 64)

        report = self.phase6.generate_pilot_audit_report("horizon-univ")
        self.assertGreater(report["wasted_room_hours_recovered"], 0)
        self.assertTrue(report["promotion_gate_passed"])

    def test_double_safety_persistence_survives_restart(self) -> None:
        import tempfile
        from pathlib import Path
        from backend.persistence import PersistenceManager

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "test_omnispace.db"
            pm1 = PersistenceManager(database_url="", sqlite_path=str(db_file))
            self.assertEqual(pm1.backend, "sqlite")
            self.store.organizations["horizon-univ"]["deployment_tier"] = "ON_PREM"
            pm1.save_store(self.store)

            fresh_store = OmniSpaceStore()
            self.assertEqual(fresh_store.organizations["horizon-univ"]["deployment_tier"], "BYOC")
            pm2 = PersistenceManager(database_url="", sqlite_path=str(db_file))
            self.assertTrue(pm2.load_store(fresh_store))
            self.assertEqual(fresh_store.organizations["horizon-univ"]["deployment_tier"], "ON_PREM")


if __name__ == "__main__":
    unittest.main()
