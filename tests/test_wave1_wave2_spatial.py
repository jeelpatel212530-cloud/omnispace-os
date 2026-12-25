import base64
import json
import tempfile
import unittest
from pathlib import Path

from backend.core import OmniSpaceStore, PermissionDeniedError, iso_now
from backend.org_workspace import OrgWorkspaceEngine
from backend.persistence import PersistenceManager
from backend.spatial_ai import SpatialAIEngine
from backend.storage_connectors import StorageAndOrgProvisioningEngine
from backend.tenant_vault import TenantVaultEngine, redact_sensitive_payload
from scripts.train_omnispace_spatial_7b import validate_dataset_jsonl


class TestWave1Wave2Spatial(unittest.TestCase):
    def setUp(self):
        self.store = OmniSpaceStore()
        self.vault = TenantVaultEngine(self.store)
        self.storage = StorageAndOrgProvisioningEngine(self.store, self.vault)
        self.workspace = OrgWorkspaceEngine(self.store, self.vault)
        self.spatial = SpatialAIEngine(self.store, self.vault)

    def test_zero_visibility_blocks_master_owner_and_master_admin_by_default(self):
        for role in ("MASTER_OWNER", "MASTER_ADMIN"):
            with self.assertRaises(PermissionDeniedError):
                self.workspace.get_workspace_bundle(role, "horizon-univ", "horizon-univ")

            with self.assertRaises(PermissionDeniedError):
                self.workspace.get_org_profile(role, "horizon-univ", "horizon-univ")

            with self.assertRaises(PermissionDeniedError):
                self.storage.list_storage_connections(role, "horizon-univ", "horizon-univ")

            with self.assertRaises(PermissionDeniedError):
                self.spatial.get_campus_overview(role, "horizon-univ", "horizon-univ")

    def test_break_glass_grant_and_instant_revocation(self):
        grant = self.vault.issue_emergency_grant(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            grantee_role="MASTER_OWNER",
            reason="Incident debugging approved by Org Admin",
            scopes=["workspace_read", "org_profile_read", "storage_read"],
            ttl_minutes=30,
        )
        self.assertEqual(grant["status"], "ACTIVE")

        ws = self.workspace.get_workspace_bundle(
            "MASTER_OWNER", "horizon-univ", "horizon-univ", emergency_grant_id=grant["grant_id"]
        )
        self.assertEqual(ws["tenant_id"], "horizon-univ")

        revoked = self.vault.revoke_emergency_grant(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            grant_id=grant["grant_id"],
        )
        self.assertEqual(revoked["status"], "REVOKED")

        with self.assertRaises(PermissionDeniedError):
            self.workspace.get_workspace_bundle(
                "MASTER_OWNER", "horizon-univ", "horizon-univ", emergency_grant_id=grant["grant_id"]
            )

    def test_cmek_envelope_encryption_rotation_and_backup(self):
        cfg = self.vault.configure_cmek(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            kms_provider="AWS_KMS",
            kms_key_uri="alias/horizon-org-cmek",
        )
        self.assertEqual(cfg["kms_provider"], "AWS_KMS")
        v1 = cfg["key_version"]

        payload = {"title": "Confidential Syllabus", "note": "Keep encrypted"}
        envelope_v1 = self.vault.encrypt_tenant_json("horizon-univ", payload, context_label="test:v1")
        self.assertIn("ciphertext", envelope_v1["envelope"])
        self.assertNotIn("Confidential Syllabus", json.dumps(envelope_v1))

        rot = self.vault.rotate_tenant_key("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        self.assertEqual(rot["key_version"], v1 + 1)

        decrypted = self.vault.decrypt_tenant_json("horizon-univ", envelope_v1)
        self.assertEqual(decrypted["title"], "Confidential Syllabus")

        backup = self.vault.export_encrypted_backup("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        self.assertEqual(backup["tenant_id"], "horizon-univ")
        self.assertFalse(backup["contains_plaintext_kek"])
        self.assertFalse(backup["contains_plaintext_tenant_data"])
        self.assertIn("encrypted_payload", backup)
        self.assertIn("ciphertext_sha256", backup)

        redacted = redact_sensitive_payload({"token": "demo-val", "safe_field": "ok"})
        self.assertEqual(redacted["token"], "[REDACTED]")
        self.assertEqual(redacted["safe_field"], "ok")

    def test_concurrent_org_provisioning_and_isolated_sqlite_partition(self):
        created = self.storage.provision_organization(
            name="Solaris Institute of Technology",
            deployment_tier="BYOC",
            preferred_cloud="GCP",
            campus_name="Solaris Innovation Campus",
        )
        tid = created["organization"]["tenant_id"]
        self.assertIn(tid, self.store.organizations)
        self.assertEqual(self.store.organizations[tid]["preferred_cloud"], "GCP")

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "omnispace.db"
            pm = PersistenceManager(sqlite_path=str(db_path))
            pm.save_store(self.store)
            tenant_db = Path(tmpdir) / "tenants" / f"{tid}.db"
            self.assertTrue(tenant_db.exists(), f"Expected isolated DB at {tenant_db}")

    def test_cloud_connectors_and_personal_vault_isolation(self):
        providers = [
            ("AWS", "ORG_CLOUD", "horizon-s3-vault", "ap-south-1", "", "", ""),
            ("AZURE", "ORG_CLOUD", "horizon-blob-container", "centralindia", "", "horizonacct", ""),
            ("GCP", "ORG_CLOUD", "horizon-gcs-bucket", "asia-south1", "", "", "horizon-gcp-proj"),
            ("ON_PREMISE", "ON_PREMISE", "campus-nas-share", "local-dc", "https://minio.campus.local:9000", "", ""),
        ]
        for prov, scope, bucket, region, endpoint, acct, proj in providers:
            conn = self.storage.add_storage_connection(
                actor_role="CENTRAL_ADMIN",
                actor_tenant_id="horizon-univ",
                target_tenant_id="horizon-univ",
                name=f"{prov} Primary",
                provider=prov,
                storage_scope=scope,
                bucket_or_container=bucket,
                region=region,
                endpoint_url=endpoint,
                storage_account=acct,
                project_id=proj,
            )
            self.assertEqual(conn["provider"], prov)
            self.assertEqual(conn["status"], "UNVERIFIED")
            test_res = self.storage.test_storage_connection(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", conn["connection_id"]
            )
            self.assertEqual(test_res["status"], "UNVERIFIED")
            self.assertFalse(test_res["provider_connectivity_verified"])
            self.assertTrue(test_res["cmek_decryption_verified"])
            self.assertTrue(test_res["ssrf_guard_passed"])

        item = self.storage.add_personal_vault_item(
            actor_role="STANDARD_USER",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            owner_id="alice@horizon.edu",
            requester_id="alice@horizon.edu",
            title="Thesis Notes",
            content="Private research draft",
            category="NOTE",
        )
        self.assertEqual(item["title"], "Thesis Notes")

        own_list = self.storage.list_personal_vault_items(
            "STANDARD_USER", "horizon-univ", "horizon-univ", "alice@horizon.edu", "alice@horizon.edu"
        )
        self.assertEqual(len(own_list["items"]), 1)
        self.assertEqual(own_list["items"][0]["content"], "Private research draft")

        with self.assertRaises(PermissionDeniedError):
            self.storage.list_personal_vault_items(
                "STANDARD_USER", "horizon-univ", "horizon-univ", "alice@horizon.edu", "bob@horizon.edu"
            )

    def test_materials_custom_tasks_and_private_org_profile(self):
        mat = self.workspace.add_reading_material(
            actor_role="INSTRUCTOR",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            title="Distributed Systems Lecture Notes",
            summary="Consensus, Raft, and Paxos overview",
            category="READING",
            discipline="Computer Science",
            resource_url="",
            storage_target="ORG_CLOUD",
        )
        self.assertEqual(mat["title"], "Distributed Systems Lecture Notes")

        schema = self.workspace.update_workflow_schema(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            stages=["Draft", "Assigned", "Peer Review", "Graded"],
            priorities=["Low", "Medium", "High", "Urgent"],
            item_types=["assignment", "lab", "capstone"],
            custom_fields=[{"key": "rubric", "label": "Rubric", "type": "text"}],
        )
        self.assertEqual(schema["stages"], ["Draft", "Assigned", "Peer Review", "Graded"])

        task = self.workspace.create_task(
            actor_role="INSTRUCTOR",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            title="Capstone Architecture Review",
            item_type="capstone",
            stage="Assigned",
            priority="High",
            assignee="CS-2026 Team A",
            custom_values={"rubric": "v2-rubric"},
        )
        self.assertEqual(task["stage"], "Assigned")

        updated_task = self.workspace.update_task(
            actor_role="INSTRUCTOR",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            task_id=task["task_id"],
            stage="Peer Review",
            submission={"submitted_by": "Team A", "note": "Uploaded architecture deck"},
        )
        self.assertEqual(updated_task["stage"], "Peer Review")

        prof = self.workspace.update_org_profile(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            display_name="Horizon University",
            tagline="Multi-Disciplinary Excellence",
            about_summary="Autonomous technical university with 4 CoEs and green campus.",
            whatsapp_links=[],
            social_links={},
        )
        self.assertEqual(prof["display_name"], "Horizon University")

        with self.assertRaises(PermissionDeniedError):
            self.workspace.get_org_profile("CENTRAL_ADMIN", "apex-coaching", "horizon-univ")

    def test_stage5_campus_hierarchy_3d_prompt_blueprint_and_tier3_7b_dataset(self):
        d = self.spatial.add_discipline("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "Biotechnology", "BIO")
        self.assertEqual(d["code"], "BIO")

        coe = self.spatial.add_coe(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "CoE for Quantum Computing", focus_areas=["Qubits", "Cryo"]
        )
        self.assertIn("Quantum", coe["name"])

        bldg = self.spatial.add_building("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", "West Innovation Tower", 4)
        self.assertEqual(bldg["building"]["name"], "West Innovation Tower")

        for area_name, area_type in [
            ("Lotus Botanical Garden", "garden"),
            ("North Canteen", "canteen"),
            ("Central Cafeteria", "cafeteria"),
            ("Amphitheatre OAT", "open_air_theatre"),
            ("Olympic Sports Complex", "sports_complex"),
        ]:
            area = self.spatial.add_campus_area(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", area_name, area_type, capacity=300
            )
            self.assertEqual(area["area_type"], area_type)

        scene = self.spatial.get_3d_scene("horizon-univ")
        self.assertGreaterEqual(len(scene["buildings_3d"]), 2)
        self.assertGreaterEqual(len(scene["campus_areas_3d"]), 5)

        t3 = self.spatial.configure_tier3_training(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            training_opt_in=True,
            local_llm_url="",
            local_llm_model="omnispace-spatial-7b",
        )
        self.assertTrue(t3["training_opt_in"])

        prompt_text = (
            "Build a 3-floor Robotics CoE building with 4 labs, a Botanical Garden, "
            "Main Canteen, Open-Air Theatre, and Indoor Sports Complex. Contact admin@horizon.edu."
        )
        draft = self.spatial.generate_campus_from_prompt(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", prompt_text, auto_publish=True
        )
        self.assertIn("draft_layout", draft)
        self.assertTrue(draft["published"])
        self.assertGreaterEqual(len(draft["draft_layout"]["campus_areas"]), 3)

        fake_svg = b"<svg><text>Block C 2 Floors Cafeteria Garden Open Air Theatre Sports Complex AI CoE</text></svg>"
        bp = self.spatial.extract_from_blueprint(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            filename="campus_masterplan.svg",
            blueprint_notes="Include AI CoE, Student Cafeteria, Botanical Garden, Open-Air Theatre, Sports Complex",
            blueprint_base64=base64.b64encode(fake_svg).decode("ascii"),
            auto_publish=True,
        )
        self.assertTrue(bp["published"])
        self.assertGreaterEqual(len(bp["draft_layout"]["campus_areas"]), 3)

        jsonl_text = self.spatial.export_training_dataset_jsonl("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        lines = [ln for ln in jsonl_text.strip().splitlines() if ln.strip()]
        self.assertGreaterEqual(len(lines), 2)
        self.assertNotIn("admin@horizon.edu", jsonl_text)

        with tempfile.TemporaryDirectory() as tmpdir:
            ds_path = Path(tmpdir) / "spatial_7b_dataset.jsonl"
            ds_path.write_text(jsonl_text, encoding="utf-8")
            report = validate_dataset_jsonl(ds_path)
            self.assertEqual(report["valid_examples"], len(lines))
            self.assertEqual(report["invalid_examples"], 0)

    def test_3d_scene_geometry_non_overlapping_and_structural_risers(self):
        scene = self.spatial.get_3d_scene("horizon-univ")
        buildings = scene["buildings_3d"]
        areas = scene["campus_areas_3d"]
        self.assertGreaterEqual(len(buildings), 1)
        self.assertGreaterEqual(len(areas), 4)

        def boxes_overlap(a, b, eps=0.05):
            return (
                abs(a["x"] - b["x"]) < (a["w"] + b["w"]) / 2.0 - eps
                and abs(a["z"] - b["z"]) < (a["d"] + b["d"]) / 2.0 - eps
            )

        bldg_footprints = []
        for b in buildings:
            self.assertIn("structural_risers", b)
            self.assertGreaterEqual(len(b["structural_risers"]), 3)
            for riser in b["structural_risers"]:
                self.assertTrue(str(riser.get("code") or "").strip(), f"Missing riser code in {riser}")
                self.assertTrue(str(riser.get("label") or "").strip(), f"Missing riser label in {riser}")
            fp = {
                "x": b["origin"]["x"],
                "z": b["origin"]["z"],
                "w": b["footprint"]["w"],
                "d": b["footprint"]["d"],
            }
            bldg_footprints.append(fp)

            for fl in b["floors_architecture"]:
                cb = fl["corridor_box"]
                for vc in fl.get("vertical_core", []):
                    self.assertFalse(
                        boxes_overlap(cb, vc["box"]),
                        f"Corridor overlaps vertical core {vc['code']} on {fl['floor_name']}",
                    )
                for wc in fl.get("washrooms", []):
                    self.assertFalse(
                        boxes_overlap(cb, wc["box"]),
                        f"Corridor overlaps washroom {wc['code']} on {fl['floor_name']}",
                    )

        for i, area in enumerate(areas):
            ac = area["coords_3d"]
            for fp in bldg_footprints:
                self.assertFalse(
                    boxes_overlap(ac, fp),
                    f"Outdoor area {area['name']} overlaps building footprint",
                )
            for j in range(i + 1, len(areas)):
                self.assertFalse(
                    boxes_overlap(ac, areas[j]["coords_3d"]),
                    f"Outdoor areas {area['name']} and {areas[j]['name']} overlap",
                )

    def test_grid_builder_cr209_clear_spacing_and_normalized_svg_bounds(self):
        import re
        from backend.engines import GridBuilderNormalizer, RBACEnforcer

        rbac = RBACEnforcer(self.store)
        grid = GridBuilderNormalizer(self.store, rbac)

        # 1. Colliding coordinates must be auto-relocated with verified clear spacing
        cr_colliding = grid.add_grid_space(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            code="CR-209",
            name="Classroom 209",
            space_type="classroom",
            capacity=45,
            x=30,
            y=30,
            w=160,
            h=120,
        )
        self.assertEqual(cr_colliding["svg_path_id"], "svg-cr-209")
        sc1 = cr_colliding["spacing_check"]
        self.assertTrue(sc1["clear_spacing_confirmed"])
        self.assertEqual(sc1["overlap_count"], 0)
        self.assertGreaterEqual(sc1["min_clearance_px"], 16)
        self.assertTrue(sc1["relocated"])

        # 2. Custom non-overlapping slot coordinates should stay clear and normalized within [0, 1000]
        cr_custom = grid.add_grid_space(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            code="CR-210",
            name="Classroom 210",
            space_type="classroom",
            capacity=45,
            x=28,
            y=404,
            w=195,
            h=110,
        )
        sc2 = cr_custom["spacing_check"]
        self.assertTrue(sc2["clear_spacing_confirmed"])
        self.assertEqual(sc2["overlap_count"], 0)
        self.assertGreaterEqual(sc2["min_clearance_px"], 16)

        for rec in (cr_colliding, cr_custom):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", rec["normalized_svg_path"])]
            self.assertGreaterEqual(len(nums), 8)
            for val in nums:
                self.assertGreaterEqual(val, 0.0)
                self.assertLessEqual(val, 1000.0)

            r = rec["rect"]
            for other_id, other in self.store.spaces.items():
                if other["tenant_id"] != "horizon-univ" or other_id == rec["space_id"]:
                    continue
                o = other["rect"]
                overlaps = not (
                    r["x"] + r["w"] <= o["x"]
                    or o["x"] + o["w"] <= r["x"]
                    or r["y"] + r["h"] <= o["y"]
                    or o["y"] + o["h"] <= r["y"]
                )
                self.assertFalse(overlaps, f"{rec['code']} overlaps existing space {other['code']}")

    def test_stage5_tier3_badge_and_config_sync(self):
        cfg_before = self.spatial.configure_tier3_training(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            training_opt_in=True,
            local_llm_url="",
            local_llm_model="omnispace-spatial-7b",
        )
        self.assertEqual(cfg_before["verified_training_pairs_count"], 0)

        self.spatial.generate_campus_from_prompt(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ",
            "Build a 2-floor Innovation Block with 2 classrooms and a garden",
            auto_publish=True,
        )
        self.spatial.extract_from_blueprint(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            filename="wing_b.svg",
            blueprint_notes="2-floor Annex Block with 2 labs and cafeteria",
            blueprint_base64=base64.b64encode(b"<svg></svg>").decode("ascii"),
            auto_publish=True,
        )

        overview = self.spatial.get_campus_overview("CENTRAL_ADMIN", "horizon-univ", "horizon-univ")
        t3_overview = overview["tier3_spatial_model"]
        t3_cfg = self.spatial.configure_tier3_training(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
        )
        self.assertEqual(t3_overview["tenant_id"], "horizon-univ")
        self.assertEqual(t3_overview["verified_training_pairs_count"], 2)
        self.assertEqual(t3_overview["verified_training_pairs_count"], t3_cfg["verified_training_pairs_count"])

        js_src = (Path(__file__).resolve().parents[1] / "frontend" / "workspace_spatial.js").read_text(encoding="utf-8")
        self.assertIn('outEl.dataset.mode !== "export"', js_src)
        self.assertIn('showBox("s5Tier3Output", {', js_src)
        self.assertIn("verified_training_pairs_count: pairsCount", js_src)

    def test_prompt_six_labs_and_explicit_theatre_capacity_450(self):
        prompts = [
            "Build a 3-floor Quantum Research Block with 6 labs and a 450-seat open-air theatre",
            "Build a 2-floor Innovation Wing with six labs and an open-air theatre (450 seats)",
        ]
        for prompt_text in prompts:
            res = self.spatial.generate_campus_from_prompt(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", prompt_text, auto_publish=False
            )
            layout = res["draft_layout"]
            self.assertEqual(len(layout["rooms"]), 6, f"Expected 6 labs for prompt: {prompt_text}")
            oat = next((a for a in layout["campus_areas"] if a["area_type"] == "open_air_theatre"), None)
            self.assertIsNotNone(oat, f"Expected open_air_theatre for prompt: {prompt_text}")
            self.assertEqual(oat["capacity"], 450, f"Expected capacity 450, got {oat['capacity']}")

    def test_json_blueprint_extraction_preserves_exact_rooms_capacities_and_disciplines(self):
        bp_payload = {
            "building": {"name": "Helios Photonics Center", "floors_count": 3},
            "rooms": [
                {"code": "PH-101", "name": "Laser Optics Bay", "type": "wet_lab", "floor_number": 1, "capacity": 28},
                {"code": "PH-204", "name": "Cryo Sensor Studio", "type": "computer_lab", "floor_number": 2, "capacity": 42},
                {"code": "PH-301", "name": "Keynote Seminar Suite", "type": "seminar_hall", "floor_number": 3, "capacity": 135},
            ],
            "disciplines": [
                {"name": "Quantum Photonics", "code": "QPH"},
                {"name": "Cryogenic Systems", "code": "CRYO"},
            ],
            "campus_areas": [
                {"name": "Solar Courtyard Amphitheatre", "area_type": "open_air_theatre", "capacity": 450},
            ],
        }
        raw_json = json.dumps(bp_payload)
        b64_json = base64.b64encode(raw_json.encode("utf-8")).decode("ascii")

        for mode_label, notes, b64 in (
            ("base64_file", "", b64_json),
            ("raw_notes", raw_json, ""),
        ):
            res = self.spatial.extract_from_blueprint(
                actor_role="CENTRAL_ADMIN",
                actor_tenant_id="horizon-univ",
                target_tenant_id="horizon-univ",
                filename="helios_blueprint.json",
                blueprint_notes=notes,
                blueprint_base64=b64,
                auto_publish=False,
            )
            self.assertEqual(res["provider_used"], "BLUEPRINT_JSON_DIRECT_PARSER", mode_label)
            layout = res["draft_layout"]
            self.assertEqual(layout["building"]["name"], "Helios Photonics Center")
            self.assertEqual(layout["building"]["floors_count"], 3)
            self.assertEqual([r["code"] for r in layout["rooms"]], ["PH-101", "PH-204", "PH-301"])
            self.assertEqual([r["name"] for r in layout["rooms"]], ["Laser Optics Bay", "Cryo Sensor Studio", "Keynote Seminar Suite"])
            self.assertEqual([r["capacity"] for r in layout["rooms"]], [28, 42, 135])
            self.assertEqual([r["floor_number"] for r in layout["rooms"]], [1, 2, 3])
            self.assertEqual(
                [(d["name"], d["code"]) for d in layout["disciplines"]],
                [("Quantum Photonics", "QPH"), ("Cryogenic Systems", "CRYO")],
            )
            self.assertEqual(layout["campus_areas"][0]["capacity"], 450)

    def test_3d_scene_preserves_real_floor_numbers_for_floor2_only_building(self):
        scene = self.spatial.get_3d_scene("horizon-univ")
        self.assertEqual(scene["available_floors"], [1, 2])
        east = next(b for b in scene["buildings_3d"] if b["building_id"] == "bldg-east")
        west = next(b for b in scene["buildings_3d"] if b["building_id"] == "bldg-west")
        self.assertEqual(east["floor_numbers"], [2])
        self.assertEqual(west["floor_numbers"], [1])

        east_fl = east["floors_architecture"][0]
        self.assertEqual(east_fl["floor_number"], 2)
        self.assertEqual(east_fl["floor_name"], "Floor 2")
        self.assertEqual(east_fl["washrooms"][0]["code"], "WC-M2")
        self.assertEqual(east_fl["vertical_core"][0]["code"], "ELV-2")
        self.assertTrue(all(r["floor_number"] == 2 for r in east_fl["rooms"]))

        ws_js = (Path(__file__).resolve().parents[1] / "frontend" / "workspace_spatial.js").read_text(encoding="utf-8")
        self.assertIn("scene.available_floors", ws_js)
        self.assertIn("s5AvailableFloors", ws_js)

    def test_sse_live_occupancy_event_name_alignment_across_backend_and_frontend(self):
        from backend.engines import RBACEnforcer, TelemetryAndGhostRoomEngine

        rbac = RBACEnforcer(self.store)
        telemetry = TelemetryAndGhostRoomEngine(self.store, rbac)
        telemetry.qr_action("horizon-univ", "CENTRAL_ADMIN", "sp-lh204", "CHECK_IN")
        telemetry.qr_action("horizon-univ", "CENTRAL_ADMIN", "sp-lh204", "EARLY_RELEASE", "FINISHED_EARLY")

        emitted_types = [e["event_type"] for e in self.store.event_feed if e.get("tenant_id") == "horizon-univ"]
        self.assertIn("QR_CHECK_IN", emitted_types)
        self.assertIn("EARLY_RELEASE", emitted_types)

        root = Path(__file__).resolve().parents[1]
        app_js = (root / "frontend" / "app.js").read_text(encoding="utf-8")
        vert_js = (root / "frontend" / "vertical_and_upgrades.js").read_text(encoding="utf-8")
        kiosk_js = (root / "frontend" / "kiosk.js").read_text(encoding="utf-8")

        self.assertIn("window.refreshOmniSpaceState = refreshState;", app_js)
        for ev_name in ("QR_CHECK_IN", "EARLY_RELEASE", "IOT_WEBHOOK", "GHOST_EVALUATION"):
            self.assertIn(f'"{ev_name}"', vert_js)
            self.assertIn(f'"{ev_name}"', kiosk_js)

    def test_prompt_faithful_campus_building_area_and_coe_names(self):
        prompt_one = (
            "Build a 3-floor Quantum Research Block with 6 labs, a Lotus Botanical Garden, "
            "North Canteen, and a 450-seat Sunset Open-Air Theatre, plus a CoE for Quantum Photonics"
        )
        res1 = self.spatial.generate_campus_from_prompt(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", prompt_one, auto_publish=False
        )
        layout1 = res1["draft_layout"]
        self.assertEqual(layout1["building"]["name"], "Quantum Research Block")
        self.assertEqual(len(layout1["rooms"]), 6)

        area_map = {a["area_type"]: a for a in layout1["campus_areas"]}
        self.assertEqual(area_map["garden"]["name"], "Lotus Botanical Garden")
        self.assertEqual(area_map["canteen"]["name"], "North Canteen")
        self.assertEqual(area_map["open_air_theatre"]["name"], "Sunset Open-Air Theatre")
        self.assertEqual(area_map["open_air_theatre"]["capacity"], 450)
        self.assertEqual(len(layout1["centers_of_excellence"]), 1)
        self.assertEqual(layout1["centers_of_excellence"][0]["name"], "CoE for Quantum Photonics")

        prompt_two = (
            "Design a 2-floor campus building named Orion Science Tower with 3 seminar halls "
            "and an Olympic Sports Complex"
        )
        res2 = self.spatial.generate_campus_from_prompt(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", prompt_two, auto_publish=False
        )
        layout2 = res2["draft_layout"]
        self.assertEqual(layout2["building"]["name"], "Orion Science Tower")
        sports = next((a for a in layout2["campus_areas"] if a["area_type"] == "sports_complex"), None)
        self.assertIsNotNone(sports)
        self.assertEqual(sports["name"], "Olympic Sports Complex")

        prompt_three = (
            "Build Block C with 2 floors, 3 seminar halls and Sunset Open-Air Theatre, "
            "plus Horizon Food Court"
        )
        res3 = self.spatial.generate_campus_from_prompt(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", prompt_three, auto_publish=False
        )
        layout3 = res3["draft_layout"]
        self.assertEqual(layout3["building"]["name"], "Block C")
        area_map3 = {a["area_type"]: a for a in layout3["campus_areas"]}
        self.assertEqual(area_map3["open_air_theatre"]["name"], "Sunset Open-Air Theatre")
        self.assertEqual(area_map3["cafeteria"]["name"], "Horizon Food Court")

        prompt_four = (
            "Create a Center of Excellence for AI in Solaris Campus with 2 labs, "
            "a Botanical Garden and an Open-Air Theatre"
        )
        res4 = self.spatial.generate_campus_from_prompt(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", prompt_four, auto_publish=False
        )
        layout4 = res4["draft_layout"]
        self.assertEqual(layout4["building"]["name"], "Solaris Campus")
        self.assertEqual(len(layout4["centers_of_excellence"]), 1)
        self.assertEqual(layout4["centers_of_excellence"][0]["name"], "Center of Excellence for AI")
        area_map4 = {a["area_type"]: a for a in layout4["campus_areas"]}
        self.assertEqual(area_map4["garden"]["name"], "Botanical Garden")
        self.assertEqual(area_map4["open_air_theatre"]["name"], "Open-Air Theatre")

    def test_2d_rect_change_alone_repositions_3d_room_without_overlap(self):
        bp_base = {
            "building": {"name": "Meridian Design Wing", "floors_count": 1},
            "rooms": [
                {
                    "code": "MD-101",
                    "name": "Studio Alpha",
                    "type": "classroom",
                    "floor_number": 1,
                    "capacity": 40,
                    "rect": {"x": 40, "y": 30, "w": 180, "h": 110},
                },
                {
                    "code": "MD-102",
                    "name": "Studio Beta",
                    "type": "classroom",
                    "floor_number": 1,
                    "capacity": 40,
                    "rect": {"x": 580, "y": 250, "w": 180, "h": 110},
                },
            ],
        }
        self.spatial.extract_from_blueprint(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ",
            filename="meridian_v1.json", blueprint_notes=json.dumps(bp_base), auto_publish=True,
        )
        scene1 = self.spatial.get_3d_scene("horizon-univ")
        b1 = next(b for b in scene1["buildings_3d"] if b["name"] == "Meridian Design Wing")
        fl1 = b1["floors_architecture"][0]
        r1 = next(r for r in fl1["rooms"] if r["code"] == "MD-101")
        self.assertEqual(r1["wing"], "NORTH")

        # 1. Move 2D rect.x to the right only -> 3D box.x must shift right
        bp_shift_x = json.loads(json.dumps(bp_base))
        bp_shift_x["rooms"][0]["rect"] = {"x": 540, "y": 30, "w": 180, "h": 110}
        self.spatial.extract_from_blueprint(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ",
            filename="meridian_v2.json", blueprint_notes=json.dumps(bp_shift_x), auto_publish=True,
        )
        scene2 = self.spatial.get_3d_scene("horizon-univ")
        b2 = next(b for b in scene2["buildings_3d"] if b["name"] == "Meridian Design Wing")
        fl2 = b2["floors_architecture"][0]
        r2 = next(r for r in fl2["rooms"] if r["code"] == "MD-101")
        self.assertEqual(r2["wing"], "NORTH")
        self.assertGreater(r2["box"]["x"], r1["box"]["x"] + 2.0)

        # 2. Move 2D rect.y into the south half -> 3D wing flips to SOUTH and box.z increases
        bp_shift_y = json.loads(json.dumps(bp_base))
        bp_shift_y["rooms"][0]["rect"] = {"x": 80, "y": 260, "w": 180, "h": 110}
        self.spatial.extract_from_blueprint(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ",
            filename="meridian_v3.json", blueprint_notes=json.dumps(bp_shift_y), auto_publish=True,
        )
        scene3 = self.spatial.get_3d_scene("horizon-univ")
        b3 = next(b for b in scene3["buildings_3d"] if b["name"] == "Meridian Design Wing")
        fl3 = b3["floors_architecture"][0]
        r3 = next(r for r in fl3["rooms"] if r["code"] == "MD-101")
        self.assertEqual(r3["wing"], "SOUTH")
        self.assertGreater(r3["box"]["z"], r1["box"]["z"] + 3.0)

        def boxes_overlap(a, b, eps=0.05):
            return (
                abs(a["x"] - b["x"]) < (a["w"] + b["w"]) / 2.0 - eps
                and abs(a["z"] - b["z"]) < (a["d"] + b["d"]) / 2.0 - eps
            )

        for room in fl3["rooms"]:
            self.assertFalse(boxes_overlap(room["box"], fl3["corridor_box"]))
            for vc in fl3["vertical_core"]:
                self.assertFalse(boxes_overlap(room["box"], vc["box"]))
            for wc in fl3["washrooms"]:
                self.assertFalse(boxes_overlap(room["box"], wc["box"]))

    def test_blueprint_placement_preserved_through_publish_upsert_and_3d_scene(self):
        bp_v1 = {
            "building": {
                "name": "Helios Photonics Center",
                "floors_count": 2,
                "origin": {"x": 24.5, "z": -18.0},
                "address": "North Research Quad",
            },
            "rooms": [
                {
                    "code": "PH-101",
                    "name": "Laser Optics Bay",
                    "type": "wet_lab",
                    "floor_number": 1,
                    "capacity": 28,
                    "rect": {"x": 28, "y": 32, "w": 180, "h": 115},
                    "wing_preference": "south",
                    "custom_dimensions": {"w": 12.0, "d": 8.5, "h": 4.2},
                    "blueprint_box_3d": {"x": 20.5, "y": 2.1, "z": -22.0, "w": 12.0, "h": 4.2, "d": 8.5},
                    "unit_category": "UTILITY",
                },
                {
                    "code": "PH-102",
                    "name": "Cryo Sensor Studio",
                    "type": "computer_lab",
                    "floor_number": 1,
                    "capacity": 42,
                    "rect": {"x": 230, "y": 32, "w": 180, "h": 115},
                },
                {
                    "code": "PH-201",
                    "name": "Quantum Seminar Suite",
                    "type": "seminar_hall",
                    "floor_number": 2,
                    "capacity": 120,
                    "rect": {"x": 28, "y": 32, "w": 180, "h": 115},
                },
            ],
            "campus_areas": [
                {
                    "name": "Solar Courtyard Amphitheatre",
                    "area_type": "open_air_theatre",
                    "capacity": 450,
                    "coords_3d": {"x": 45.0, "z": 12.0, "w": 22.0, "d": 16.0},
                }
            ],
        }
        res1 = self.spatial.extract_from_blueprint(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            filename="helios_v1.json",
            blueprint_notes=json.dumps(bp_v1),
            auto_publish=True,
        )
        self.assertTrue(res1["published"])

        ph101 = next(s for s in self.store.spaces.values() if s["tenant_id"] == "horizon-univ" and s["code"] == "PH-101")
        ph102 = next(s for s in self.store.spaces.values() if s["tenant_id"] == "horizon-univ" and s["code"] == "PH-102")
        ph201 = next(s for s in self.store.spaces.values() if s["tenant_id"] == "horizon-univ" and s["code"] == "PH-201")
        self.assertEqual(ph101["rect"], {"x": 28, "y": 32, "w": 180, "h": 115})
        self.assertFalse(ph101["spacing_check"]["relocated"])
        self.assertTrue(ph101["spacing_check"]["blueprint_placement_preserved"])
        self.assertEqual(ph101["wing_preference"], "SOUTH")
        self.assertEqual(ph101["custom_dimensions"], {"w": 12.0, "d": 8.5, "h": 4.2})
        self.assertEqual(ph101["unit_category"], "UTILITY")
        self.assertEqual(ph102["rect"], {"x": 230, "y": 32, "w": 180, "h": 115})
        self.assertEqual(ph201["rect"], {"x": 28, "y": 32, "w": 180, "h": 115})
        self.assertFalse(ph201["spacing_check"]["relocated"])

        scene = self.spatial.get_3d_scene("horizon-univ")
        helios_3d = next(b for b in scene["buildings_3d"] if b["name"] == "Helios Photonics Center")
        self.assertEqual(helios_3d["origin"], {"x": 24.5, "z": -18.0})
        fl1 = next(f for f in helios_3d["floors_architecture"] if f["floor_number"] == 1)
        ph101_3d = next(r for r in fl1["rooms"] if r["code"] == "PH-101")
        self.assertEqual(ph101_3d["box"], {"x": 20.5, "y": 2.1, "z": -22.0, "w": 12.0, "h": 4.2, "d": 8.5})
        solar_area = next(a for a in scene["campus_areas_3d"] if a["name"] == "Solar Courtyard Amphitheatre")
        self.assertEqual(solar_area["coords_3d"]["x"], 45.0)
        self.assertEqual(solar_area["coords_3d"]["z"], 12.0)

        # Upsert re-publish updates rect and area coords_3d faithfully without relocating
        bp_v2 = json.loads(json.dumps(bp_v1))
        bp_v2["rooms"][0]["rect"] = {"x": 40, "y": 44, "w": 180, "h": 115}
        bp_v2["campus_areas"][0]["coords_3d"] = {"x": 48.0, "z": 15.0, "w": 22.0, "d": 16.0}
        res2 = self.spatial.extract_from_blueprint(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            filename="helios_v2.json",
            blueprint_notes=json.dumps(bp_v2),
            auto_publish=True,
        )
        self.assertTrue(res2["published"])
        ph101_up = next(s for s in self.store.spaces.values() if s["tenant_id"] == "horizon-univ" and s["code"] == "PH-101")
        self.assertEqual(ph101_up["rect"], {"x": 40, "y": 44, "w": 180, "h": 115})
        self.assertFalse(ph101_up["spacing_check"]["relocated"])
        scene2 = self.spatial.get_3d_scene("horizon-univ")
        solar_area2 = next(a for a in scene2["campus_areas_3d"] if a["name"] == "Solar Courtyard Amphitheatre")
        self.assertEqual(solar_area2["coords_3d"]["x"], 48.0)
        self.assertEqual(solar_area2["coords_3d"]["z"], 15.0)

    def test_chrome_cross_tab_live_occupancy_sync_and_sse_headers(self):
        from backend.engines import AssetAndWorkOrderEngine, RBACEnforcer, TelemetryAndGhostRoomEngine

        rbac = RBACEnforcer(self.store)
        telemetry = TelemetryAndGhostRoomEngine(self.store, rbac)
        assets_wo = AssetAndWorkOrderEngine(self.store, rbac)

        telemetry.qr_action("horizon-univ", "CENTRAL_ADMIN", "sp-lh204", "CHECK_IN")
        telemetry.qr_action("horizon-univ", "CENTRAL_ADMIN", "sp-lh204", "EARLY_RELEASE", "FINISHED_EARLY")
        telemetry.ingest_iot_webhook("horizon-univ", {"space_id": "sp-sh201", "anon_device_count": 12})
        wo = assets_wo.create_work_order("horizon-univ", "CENTRAL_ADMIN", "sp-sh201", "Projector check")
        assets_wo.resolve_work_order("horizon-univ", "CENTRAL_ADMIN", wo["ticket_id"])

        recent = self.store.event_feed[:5]
        by_type = {e["event_type"]: e for e in recent}
        self.assertEqual(by_type["QR_CHECK_IN"]["space_id"], "sp-lh204")
        self.assertEqual(by_type["EARLY_RELEASE"]["space_id"], "sp-lh204")
        self.assertEqual(by_type["IOT_WEBHOOK"]["space_id"], "sp-sh201")
        self.assertEqual(by_type["WORK_ORDER_CREATED"]["space_id"], "sp-sh201")
        self.assertEqual(by_type["WORK_ORDER_RESOLVED"]["space_id"], "sp-sh201")

        root = Path(__file__).resolve().parents[1]
        main_py = (
            (root / "backend" / "main.py").read_text(encoding="utf-8")
            + "\n"
            + (root / "backend" / "routers" / "kiosks.py").read_text(encoding="utf-8")
        )
        app_js = (root / "frontend" / "app.js").read_text(encoding="utf-8")
        vert_js = (root / "frontend" / "vertical_and_upgrades.js").read_text(encoding="utf-8")
        kiosk_js = (root / "frontend" / "kiosk.js").read_text(encoding="utf-8")

        self.assertGreaterEqual(main_py.count('"Cache-Control": "no-cache, no-transform"'), 2)
        self.assertIn("window.notifyOmniSpaceCrossTab", app_js)
        for src in (vert_js, kiosk_js):
            self.assertIn("BroadcastChannel", src)
            self.assertIn("omnispace_live_sync_v1", src)
            self.assertIn("omnispace_live_sync_pulse", src)
            self.assertIn("visibilitychange", src)
            self.assertIn('"storage"', src)
        for guard in ("isRelevantToThisRoom", "rememberSyncKey", "scheduleStatusFetch", "syncInFlight", "fetchSeq", "no-store"):
            self.assertIn(guard, kiosk_js)
        self.assertNotIn("Date.now() - lastSelfSyncAt < 650", kiosk_js)
        self.assertIn("refreshStateSeq", app_js)
        self.assertIn('cache: "no-store"', app_js)
        self.assertIn('"QR_EARLY_RELEASE"', kiosk_js)
        self.assertIn('"QR_EARLY_RELEASE"', vert_js)

    def test_coe_compound_and_long_names_not_truncated(self):
        cases = [
            (
                "Build a 3-floor Quantum Research Block with 6 labs and an AI & Robotics CoE",
                "AI & Robotics CoE",
            ),
            (
                "Build a 3-floor Quantum Research Block with 6 labs and Quantum Computing and Photonics CoE",
                "Quantum Computing and Photonics CoE",
            ),
            (
                "Create a Center of Excellence for Artificial Intelligence & Autonomous Robotics in Solaris Campus with 4 labs",
                "Center of Excellence for Artificial Intelligence & Autonomous Robotics",
            ),
            (
                "Design a 2-floor Innovation Tower with 4 labs and a Center of Excellence for AI in Healthcare",
                "Center of Excellence for AI in Healthcare",
            ),
            (
                "Build a 3-floor Annex Block with 4 labs, Advanced Bio-Imaging & Nanotech Center of Excellence, and Lotus Botanical Garden",
                "Advanced Bio-Imaging & Nanotech Center of Excellence",
            ),
            (
                "Build a 2-floor Block B with 3 labs and CoE for Quantum Photonics and Robotics and North Canteen",
                "CoE for Quantum Photonics and Robotics",
            ),
        ]
        for prompt_text, expected_coe in cases:
            res = self.spatial.generate_campus_from_prompt(
                "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", prompt_text, auto_publish=False
            )
            coes = res["draft_layout"]["centers_of_excellence"]
            self.assertGreaterEqual(len(coes), 1, f"Missing CoE for prompt: {prompt_text}")
            self.assertEqual(coes[0]["name"], expected_coe, f"Prompt: {prompt_text}")

    def test_rapid_release_sync_returns_distinct_event_ids(self):
        from backend.engines import AssetAndWorkOrderEngine, RBACEnforcer, TelemetryAndGhostRoomEngine
        from backend.governance import GovernanceEngine
        from backend.pre_stage6_upgrades import KioskActionEngine, RealtimeEventBroker, SLAEscalationAndShiftEngine
        from backend.vertical_blueprints import VerticalBlueprintEngine

        rbac = RBACEnforcer(self.store)
        telemetry = TelemetryAndGhostRoomEngine(self.store, rbac)
        assets_wo = AssetAndWorkOrderEngine(self.store, rbac)
        broker = RealtimeEventBroker(self.store)
        governance = GovernanceEngine(self.store)
        vertical = VerticalBlueprintEngine(self.store, self.vault, governance)
        sla = SLAEscalationAndShiftEngine(self.store, broker)
        kiosk = KioskActionEngine(self.store, telemetry, assets_wo, vertical, sla, broker)

        r1 = telemetry.qr_action("horizon-univ", "CENTRAL_ADMIN", "sp-lh204", "CHECK_IN")
        r2 = telemetry.qr_action("horizon-univ", "CENTRAL_ADMIN", "sp-lh204", "EARLY_RELEASE", "FINISHED_EARLY")
        self.assertTrue(r1.get("event_id"))
        self.assertTrue(r2.get("event_id"))
        self.assertNotEqual(r1["event_id"], r2["event_id"])

        tapped = iso_now()
        sync_out = kiosk.sync_offline_queue(
            "horizon-univ",
            "sp-lh204",
            [
                {"action_type": "QR_CHECK_IN", "idempotency_key": "rapid-1", "client_timestamp": tapped},
                {"action_type": "EARLY_RELEASE", "idempotency_key": "rapid-2", "payload": {"reason_code": "FINISHED_EARLY"}, "client_timestamp": tapped},
            ],
        )
        self.assertEqual(sync_out["processed_count"], 2)
        self.assertEqual(len(sync_out["emitted_event_ids"]), 2)
        self.assertEqual(len(set(sync_out["emitted_event_ids"])), 2)
        status = kiosk.get_kiosk_status("horizon-univ", "sp-lh204")
        self.assertEqual(status["space"]["live_state"], "AVAILABLE")


if __name__ == "__main__":
    unittest.main()
