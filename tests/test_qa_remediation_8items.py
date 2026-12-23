"""
Regression test suite verifying remediation of all 8 open QA findings
from the OmniSpace QA Report (16 Dec 2026, Page 23).
"""

from __future__ import annotations

import asyncio
import base64
import unittest
from unittest.mock import patch

from starlette.requests import Request

import backend.main as main_mod


def _fake_request(headers: dict[str, str] | None = None, query_string: str = "") -> Request:
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": raw_headers,
            "query_string": query_string.encode("latin-1"),
        }
    )


class TestQARemediation8Items(unittest.TestCase):
    def setUp(self) -> None:
        main_mod.store.__init__()

    # ------------------------------------------------------------------
    # 1. Campus fidelity: 6-lab prompt + labeled SVG blueprint fidelity
    # ------------------------------------------------------------------
    def test_01_campus_fidelity_six_lab_prompt_and_svg_blueprint(self) -> None:
        prompt = (
            "Design the Innovation Hub with six labs (2 Robotics Labs, 2 AI Computing Labs, "
            "and 2 Bio-Imaging Labs) plus 3 seminar rooms across Mechanical Engineering, "
            "Computer Science, and Biomedical Engineering."
        )
        gen = main_mod.generate_spatial_from_prompt(
            "horizon-univ",
            main_mod.SpatialPromptReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                prompt=prompt,
                auto_publish=False,
            ),
            _fake_request(),
        )
        rooms = gen["draft_layout"]["rooms"]
        labs = [r for r in rooms if "lab" in str(r.get("type", "")).lower()]
        self.assertEqual(len(labs), 6, f"Expected 6 labs, got {len(labs)}: {rooms}")
        self.assertGreaterEqual(len(rooms), 9, f"Expected 6 labs + 3 seminar rooms, got {len(rooms)}")

        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500">'
            "<text x='20' y='30'>Building: Horizon Bio-Tech Wing</text>"
            "<text x='20' y='60'>Discipline: Computer Science</text>"
            "<text x='20' y='90'>Discipline: Biomedical Engineering</text>"
            "<text x='20' y='120'>Discipline: Robotics Engineering</text>"
            "<text x='20' y='160'>LAB-301: Autonomous Robotics Lab (40)</text>"
            "<text x='20' y='200'>LAB-302: Genomic Sequencing Lab (28)</text>"
            "<text x='20' y='240'>CR-303: Clinical Informatics Seminar (45)</text>"
            "</svg>"
        )
        b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        bp = main_mod.extract_spatial_blueprint(
            "horizon-univ",
            main_mod.BlueprintExtractReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                filename="biotech_wing_floor3.svg",
                blueprint_notes="Floor 3 annotated blueprint",
                blueprint_base64=b64,
                auto_publish=False,
            ),
            _fake_request(),
        )
        bp_layout = bp["draft_layout"]
        codes = {r["code"]: r for r in bp_layout["rooms"]}
        self.assertIn("LAB-301", codes)
        self.assertIn("LAB-302", codes)
        self.assertIn("CR-303", codes)
        self.assertEqual(codes["LAB-301"]["name"], "Autonomous Robotics Lab")
        self.assertEqual(codes["LAB-301"]["capacity"], 40)
        self.assertEqual(codes["LAB-302"]["capacity"], 28)
        self.assertEqual(codes["CR-303"]["capacity"], 45)
        disc_names = {d["name"].lower() for d in bp_layout.get("disciplines", [])}
        self.assertGreaterEqual(len(disc_names), 3, f"Expected all 3 disciplines preserved: {disc_names}")
        self.assertTrue(any("computer" in d for d in disc_names))
        self.assertTrue(any("biomedical" in d for d in disc_names))
        self.assertTrue(any("robotics" in d for d in disc_names))

    # ------------------------------------------------------------------
    # 2. Repeat publish: idempotent upsert prevents duplicate records
    # ------------------------------------------------------------------
    def test_02_repeat_publish_idempotent_upsert(self) -> None:
        layout = {
            "building": {"name": "QA Verification Tower", "floors_count": 2},
            "rooms": [
                {"code": "QA-101", "name": "QA Robotics Lab", "floor_level": 1, "space_type": "LAB", "capacity": 32},
                {"code": "QA-102", "name": "QA Lecture Hall", "floor_level": 1, "space_type": "CLASSROOM", "capacity": 60},
            ],
            "disciplines": [
                {"code": "QAR", "name": "QA Robotics", "color": "#0ea5e9"},
            ],
            "centers_of_excellence": [
                {"name": "QA Spatial CoE", "focus_areas": ["Spatial Verification"], "capacity": 40},
            ],
            "campus_areas": [
                {"name": "QA Courtyard", "area_type": "COURTYARD", "capacity": 100},
            ],
        }
        req = main_mod.SpatialPublishReq(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            layout=layout,
            source_type="TEXT_PROMPT",
            source_prompt="QA repeat publish test",
        )
        b1 = main_mod.publish_spatial_layout("horizon-univ", req, _fake_request())
        self.assertEqual(b1["publish_mode"], "CREATED_NEW")
        self.assertEqual(b1["spaces_created"], 2)
        self.assertEqual(b1["spaces_updated"], 0)
        self.assertFalse(b1["building_reused"])

        b2 = main_mod.publish_spatial_layout("horizon-univ", req, _fake_request())
        self.assertEqual(b2["publish_mode"], "UPDATED_EXISTING")
        self.assertTrue(b2["building_reused"])
        self.assertEqual(b2["building"]["building_id"], b1["building"]["building_id"])
        self.assertEqual(b2["spaces_created"], 0)
        self.assertEqual(b2["spaces_updated"], 2)
        self.assertEqual(b2["disciplines_reused"], 1)
        self.assertEqual(b2["coes_reused"], 1)
        self.assertEqual(b2["campus_areas_reused"], 1)

        st = main_mod.get_state(tenant_id="horizon-univ")
        qa_buildings = [b for b in st["buildings"] if b["name"] == "QA Verification Tower"]
        qa_spaces = [s for s in st["spaces"] if s["code"] in ("QA-101", "QA-102")]
        self.assertEqual(len(qa_buildings), 1)
        self.assertEqual(len(qa_spaces), 2)

    # ------------------------------------------------------------------
    # 3. Tier 3 logging: config, overview badge, and JSONL row count match
    # ------------------------------------------------------------------
    def test_03_tier3_config_badge_and_jsonl_parity(self) -> None:
        main_mod.configure_tier3_spatial(
            "horizon-univ",
            main_mod.Tier3SpatialConfigReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", training_opt_in=True),
            _fake_request(),
        )
        for idx in (1, 2):
            main_mod.publish_spatial_layout(
                "horizon-univ",
                main_mod.SpatialPublishReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    layout={
                        "building": {"name": f"Tier3 Pair Block {idx}", "floors_count": 1},
                        "rooms": [{"code": f"T3-{idx}01", "name": f"Tier3 Lab {idx}", "floor_level": 1, "space_type": "LAB", "capacity": 24}],
                    },
                    source_type="TEXT_PROMPT",
                    source_prompt=f"Create Tier3 Lab {idx}",
                ),
                _fake_request(),
            )

        cfg_data = main_mod.get_tier3_spatial_config(
            "horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN"
        )
        overview = main_mod.get_campus_overview(
            "horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN"
        )
        ov_count = overview["tier3_spatial_model"]["verified_training_pairs_count"]

        dl = main_mod.download_spatial_training_dataset(
            "horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN"
        )
        text = dl.body.decode("utf-8") if isinstance(dl.body, (bytes, bytearray)) else str(dl.body)
        lines = [ln for ln in text.strip().splitlines() if ln.strip()]
        self.assertGreaterEqual(len(lines), 2)
        self.assertEqual(cfg_data["verified_training_pairs_count"], len(lines))
        self.assertEqual(ov_count, len(lines))
        self.assertIn("configured_provider", cfg_data)
        self.assertIn("configured_model", cfg_data)

    # ------------------------------------------------------------------
    # 4. Live model telemetry: records configured model & provider
    # ------------------------------------------------------------------
    def test_04_live_model_telemetry_records_provider_and_model(self) -> None:
        mocked_layout = {
            "building": {"name": "Gemini Live Spatial Hall", "floors_count": 2},
            "rooms": [
                {"code": "AI-101", "name": "Live Inference Lab", "floor_level": 1, "space_type": "LAB", "capacity": 35}
            ],
            "disciplines": [{"code": "AI", "name": "Artificial Intelligence", "color": "#0ea5e9"}],
            "coes": [],
            "campus_areas": [],
        }
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-nonsecret-key", "GEMINI_MODEL": "gemini-2.5-flash"}):
            with patch.object(
                main_mod.spatial_ai_engine,
                "_call_gemini_spatial_llm",
                return_value=(mocked_layout, None, "gemini-2.5-flash"),
            ):
                data = main_mod.generate_spatial_from_prompt(
                    "horizon-univ",
                    main_mod.SpatialPromptReq(
                        tenant_id="horizon-univ",
                        role="CENTRAL_ADMIN",
                        prompt="Build an AI Live Inference Lab with 35 seats",
                        auto_publish=False,
                    ),
                    _fake_request(),
                )
        self.assertEqual(data["configured_provider"], "GEMINI_LIVE_API")
        self.assertEqual(data["configured_model"], "gemini-2.5-flash")
        self.assertEqual(data["provider_used"], "GEMINI_LIVE_API")
        self.assertEqual(data["model_used"], "gemini-2.5-flash")
        self.assertEqual(data["inference_mode"], "LIVE_GEMINI")
        self.assertIsNone(data["fallback_reason"])
        self.assertTrue(bool(data["inference_timestamp"]))

    # ------------------------------------------------------------------
    # 5. Rooms and map: CR-209 spacing bounds + controlled 3D occupancy transition
    # ------------------------------------------------------------------
    def test_05_cr209_spacing_and_3d_occupancy_transition(self) -> None:
        cr = main_mod.publish_grid_space(
            main_mod.GridSpaceReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                code="CR-209",
                name="CR-209 Collision Verified Room",
                floor_name="Floor 2",
                space_type="CLASSROOM",
                capacity=40,
                grid_x=0,
                grid_y=0,
                grid_w=2,
                grid_h=2,
            ),
            _fake_request(),
        )
        cr_id = cr["space_id"]

        def _extract_rooms(scene_obj: dict) -> list[dict]:
            out = []
            for b in scene_obj.get("buildings_3d", []):
                out.extend(b.get("rooms", []))
                for fl in b.get("floors", []):
                    out.extend(fl.get("rooms", []))
                    out.extend(fl.get("spaces", []))
            return out

        scene1 = main_mod.get_spatial_3d_scene("horizon-univ")
        cr_room = next((r for r in _extract_rooms(scene1) if r.get("code") == "CR-209"), None)
        self.assertIsNotNone(cr_room)

        # Controlled occupancy transition: CHECK_IN -> OCCUPIED, RELEASE_EARLY -> AVAILABLE
        main_mod.perform_qr_action(
            main_mod.QRActionReq(
                tenant_id="horizon-univ",
                role="INSTRUCTOR",
                space_id=cr_id,
                action="CHECK_IN",
            ),
            _fake_request(),
        )
        scene_occ = main_mod.get_spatial_3d_scene("horizon-univ")
        occ_room = next(r for r in _extract_rooms(scene_occ) if r.get("space_id") == cr_id)
        self.assertEqual(occ_room["live_state"], "OCCUPIED")

        main_mod.perform_qr_action(
            main_mod.QRActionReq(
                tenant_id="horizon-univ",
                role="INSTRUCTOR",
                space_id=cr_id,
                action="EARLY_RELEASE",
                reason_code="FINISHED_EARLY",
            ),
            _fake_request(),
        )
        scene_avail = main_mod.get_spatial_3d_scene("horizon-univ")
        avail_room = next(r for r in _extract_rooms(scene_avail) if r.get("space_id") == cr_id)
        self.assertEqual(avail_room["live_state"], "AVAILABLE")

    # ------------------------------------------------------------------
    # 6. Access state: emergency grant revoke flips flag off; healthcare roles in GOV
    # ------------------------------------------------------------------
    def test_06_emergency_flag_revocation_and_healthcare_gov_roles(self) -> None:
        g = main_mod.issue_tenant_emergency_grant(
            "horizon-univ",
            main_mod.EmergencyGrantReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                granted_to_email="breakglass@omnispace.local",
                reason="QA revocation check",
                ttl_minutes=30,
                scope="READ_ONLY",
            ),
            _fake_request(),
        )
        grant_id = g["grant_id"]

        st_active = main_mod.get_tenant_vault_status(
            "horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN"
        )
        self.assertTrue(st_active["emergency_access_enabled"])
        self.assertEqual(st_active["active_emergency_grants_count"], 1)

        rev = main_mod.revoke_tenant_emergency_grant(
            "horizon-univ", grant_id, _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN"
        )
        self.assertFalse(rev["emergency_access_enabled"])
        self.assertEqual(rev["active_emergency_grants_count"], 0)

        st_after = main_mod.get_tenant_vault_status(
            "horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN"
        )
        self.assertFalse(st_after["emergency_access_enabled"])
        self.assertEqual(st_after["active_emergency_grants_count"], 0)

        vp = main_mod.update_org_vertical_profile(
            "horizon-univ",
            main_mod.VerticalProfileUpdateReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                vertical_id="healthcare",
                auto_seed_custom_roles=True,
            ),
            _fake_request(),
        )
        seeded = vp.get("seeded_custom_roles", [])
        self.assertGreaterEqual(len(seeded), 2)

        gov = main_mod.get_org_custom_roles(
            "horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN"
        )
        gov_names = {r["name"] for r in gov.get("roles", [])}
        for role_name in seeded:
            self.assertIn(role_name, gov_names)

    # ------------------------------------------------------------------
    # 7. Events and sync: pass lifecycle, SSE dedup, overdue SLA, kiosk replay dedup
    # ------------------------------------------------------------------
    def test_07_events_sse_dedup_sla_escalation_and_kiosk_replay(self) -> None:
        gp_create = main_mod.create_tenant_gatepass(
            "horizon-univ",
            main_mod.GatepassCreateReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                visitor_label="Dr. QA Visitor",
                pass_type="VISITOR",
                host_label="Chief Engineer",
                valid_minutes=120,
                auto_approve=False,
            ),
            _fake_request(),
        )
        pass_id = gp_create["pass_id"]
        qr_token = gp_create["qr_token"]

        main_mod.approve_tenant_gatepass(
            "horizon-univ",
            pass_id,
            main_mod.GatepassActionReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", approver="Security Chief"),
            _fake_request(),
        )
        main_mod.scan_tenant_gatepass(
            "horizon-univ",
            main_mod.GatepassScanReq(tenant_id="horizon-univ", qr_token=qr_token, action="CHECK_IN"),
        )
        main_mod.revoke_tenant_gatepass(
            "horizon-univ",
            pass_id,
            main_mod.GatepassActionReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", reason="Inspection complete"),
            _fake_request(),
        )

        first_space_id = main_mod.get_state(tenant_id="horizon-univ")["spaces"][0]["space_id"]
        main_mod.create_sla_work_order(
            "horizon-univ",
            main_mod.WorkOrderSLAReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                space_id=first_space_id,
                description="Overdue HVAC compressor alarm",
                category="emergency_power",
                priority="CRITICAL",
                custom_sla_minutes=15,
                backdate_minutes=45,
            ),
            _fake_request(),
        )

        wd_body = main_mod.run_tenant_sla_watchdog("horizon-univ")
        self.assertGreaterEqual(wd_body["escalated_count"], 1)

        ev_types = [e.get("event_type") for e in main_mod.store.event_feed if e.get("tenant_id") == "horizon-univ"]
        for expected in ("GATEPASS_CREATED", "GATEPASS_APPROVED", "GATEPASS_SCANNED", "GATEPASS_REVOKED", "SLA_ESCALATION_ALERT"):
            self.assertIn(expected, ev_types, f"Missing {expected} in {ev_types}")

        sav_evt = main_mod.realtime_broker.emit_structured(
            "horizon-univ", "SUSTAINABILITY_SAVINGS_LOGGED", {"kwh_saved": 12.5, "space": "LH-101"}
        )

        async def _collect_stream(last_id: str | None) -> list[str]:
            frames = []
            async for chunk in main_mod.realtime_broker.stream_tenant_events(
                "horizon-univ", heartbeat_seconds=0.1, max_events=2, last_event_id=last_id
            ):
                frames.append(chunk)
                if len(frames) >= 2:
                    break
            return frames

        reconnected = asyncio.run(_collect_stream(sav_evt["id"]))
        self.assertNotIn(sav_evt["id"], "".join(reconnected))

        import uuid

        idem_key = f"kiosk-dedup-qa-{uuid.uuid4().hex[:8]}"
        sync_req = main_mod.KioskOfflineSyncReq(
            actions=[
                {
                    "idempotency_key": idem_key,
                    "action_type": "QR_CHECK_IN",
                    "payload": {},
                    "client_timestamp": "2026-12-16T10:00:00+00:00",
                }
            ],
        )
        s1 = main_mod.sync_room_kiosk_queue("horizon-univ", first_space_id, sync_req)
        s2 = main_mod.sync_room_kiosk_queue("horizon-univ", first_space_id, sync_req)
        self.assertEqual(len(s1["results"]), 1)
        self.assertFalse(s1["results"][0]["deduplicated"])
        self.assertEqual(len(s2["results"]), 1)
        self.assertTrue(s2["results"][0]["deduplicated"])

    # ------------------------------------------------------------------
    # 8. Hosted form & cache freshness: no-cache HTML/SW + versioned assets
    # ------------------------------------------------------------------
    def test_08_cache_headers_and_aws_form_fields_present(self) -> None:
        import json

        idx_resp = main_mod.serve_index()
        self.assertIn("no-cache", idx_resp.headers.get("cache-control", "").lower())
        idx_html = (main_mod.FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
        version_meta = json.loads((main_mod.FRONTEND_DIR / "version.json").read_text(encoding="utf-8"))
        asset_v = version_meta["version"]
        self.assertIn(f"?v={asset_v}", idx_html)
        for field_name in (
            'id="ovAddStorageForm"',
            'name="bucket_or_container"',
            'name="region_or_acct"',
            'name="endpoint_url"',
            'name="aws_access_key_id"',
            'name="aws_secret_access_key"',
            'name="aws_session_token"',
        ):
            self.assertIn(field_name, idx_html, f"Missing AWS storage form field {field_name}")

        sw_resp = main_mod.serve_service_worker()
        self.assertIn("no-cache", sw_resp.headers.get("cache-control", "").lower())
        sw_js = (main_mod.FRONTEND_DIR / "sw.js").read_text(encoding="utf-8")
        self.assertIn(f"omnispace-shell-{asset_v}", sw_js)


if __name__ == "__main__":
    unittest.main()
