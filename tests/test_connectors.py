"""Unit tests for Stage 4 Pilot Hardware & Calendar Connectors."""

from __future__ import annotations

import os
import struct
import unittest
from datetime import timedelta
from unittest.mock import patch

from backend.connectors import (
    CalendarICSConnector,
    QRPlaqueRenderer,
    WiFiSNMPCollector,
    encode_qr_matrix,
    render_qr_png_bytes,
)
from backend.core import OmniSpaceStore, PermissionDeniedError, ZeroPIIViolationError, utc_now
from backend.engines import Phase6DeploymentAndAuditEngine, RBACEnforcer


class TestStage4PilotConnectors(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.rbac = RBACEnforcer(self.store)
        self.calendar = CalendarICSConnector(self.store, self.rbac)
        self.qr = QRPlaqueRenderer(self.store)
        self.wifi = WiFiSNMPCollector(self.store, self.rbac)
        self.phase6 = Phase6DeploymentAndAuditEngine(self.store, self.rbac)

    def test_calendar_ics_import_and_export(self) -> None:
        day = (utc_now() - timedelta(days=1)).strftime("%Y%m%d")
        sample_ics = (
            "BEGIN:VCALENDAR\r\n"
            "VERSION:2.0\r\n"
            "BEGIN:VEVENT\r\n"
            "UID:ics-evt-001\r\n"
            f"DTSTART:{day}T090000Z\r\n"
            f"DTEND:{day}T110000Z\r\n"
            "SUMMARY:CS-410 Distributed Systems (prof@horizon.edu)\r\n"
            "LOCATION:East Block - SH-201\r\n"
            "ORGANIZER:prof@horizon.edu\r\n"
            "ATTENDEE:student@horizon.edu\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        res1 = self.calendar.import_ics("horizon-univ", "CENTRAL_ADMIN", sample_ics)
        self.assertEqual(res1["imported"], 1)
        self.assertEqual(res1["pii_properties_dropped"], 2)
        self.assertGreaterEqual(res1["inline_pii_redactions"], 1)

        res2 = self.calendar.import_ics("horizon-univ", "CENTRAL_ADMIN", sample_ics)
        self.assertEqual(res2["imported"], 0)
        self.assertEqual(res2["updated"], 1)

        with self.assertRaises(PermissionDeniedError):
            self.calendar.import_ics("horizon-univ", "STANDARD_USER", sample_ics)

        exported = self.calendar.export_tenant_ics("horizon-univ")
        self.assertIn("BEGIN:VCALENDAR", exported)
        self.assertIn("BEGIN:VEVENT", exported)

    def test_printable_qr_plaques_svg_png_and_sheet(self) -> None:
        base_url = "https://example.edu"
        matrix = encode_qr_matrix(f"{base_url}/?qr_room=sp-lh204")
        n = len(matrix)
        self.assertGreaterEqual(n, 21)
        self.assertEqual(matrix[0][0], 1)

        png = render_qr_png_bytes(f"{base_url}/?qr_room=sp-lh204", scale=4, border=4)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = struct.unpack("!II", png[16:24])
        self.assertEqual(width, height)

        svg = self.qr.render_door_plaque_svg("horizon-univ", "sp-lh204", base_url)
        self.assertIn("<svg", svg)
        self.assertIn("LH-204", svg)

        sheet = self.qr.render_block_plaques_html("horizon-univ", base_url, building_id="bldg-east")
        self.assertIn("LH-204", sheet)
        self.assertNotIn("WH-101", sheet)

    def test_qr_scanner_and_admin_only_printer_rbac(self) -> None:
        base_url = "https://example.edu"
        checkin_url, plaque_token = self.qr.build_checkin_url("horizon-univ", "sp-lh204", base_url)

        # Payload resolution supports URL, plaque token, space_id, and room code
        self.assertEqual(self.qr.resolve_qr_scan_payload("horizon-univ", checkin_url)["space_id"], "sp-lh204")
        self.assertEqual(self.qr.resolve_qr_scan_payload("horizon-univ", plaque_token)["space_id"], "sp-lh204")
        self.assertEqual(self.qr.resolve_qr_scan_payload("horizon-univ", "sp-lh204")["space_id"], "sp-lh204")
        self.assertEqual(self.qr.resolve_qr_scan_payload("horizon-univ", "lh-204")["space_id"], "sp-lh204")

        # A student's scan must carry the signature from the door
        self.assertEqual(self.qr.resolve_qr_scan_payload("horizon-univ", plaque_token, signed_only=True)["space_id"], "sp-lh204")
        with self.assertRaises(PermissionDeniedError):
            self.qr.resolve_qr_scan_payload("horizon-univ", "LH-204", signed_only=True)

        # Dedicated QR Generator & Printer: Admin only; Manager, Faculty, Student blocked
        svg = self.qr.render_door_plaque_svg("horizon-univ", "sp-lh204", base_url, role="CENTRAL_ADMIN")
        self.assertIn("<svg", svg)
        png = self.qr.render_door_plaque_png("horizon-univ", "sp-lh204", base_url, role="CENTRAL_ADMIN")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        sheet = self.qr.render_block_plaques_html("horizon-univ", base_url, role="CENTRAL_ADMIN")
        self.assertIn("LH-204", sheet)

        for blocked in ("FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
            with self.assertRaises(PermissionDeniedError):
                self.qr.render_door_plaque_svg("horizon-univ", "sp-lh204", base_url, role=blocked)
            with self.assertRaises(PermissionDeniedError):
                self.qr.render_door_plaque_png("horizon-univ", "sp-lh204", base_url, role=blocked)
            with self.assertRaises(PermissionDeniedError):
                self.qr.render_block_plaques_html("horizon-univ", base_url, role=blocked)

    def test_wifi_snmp_collector_and_spot_checks(self) -> None:
        res = self.wifi.ingest_ap_readings(
            "horizon-univ",
            {
                "readings": [
                    {"ap_id": "AP-EAST-LH204", "bsnAPIfLoadNumOfClients": 95},
                    {"ap_id": "AP-EAST-SH201", "num_sta": 16},
                    {"ap_id": "AP-EAST-SH202", "client_count": 0},
                    {"ap_id": "AP-UNKNOWN-99", "client_count": 5},
                ]
            },
        )
        self.assertTrue(res["zero_pii_verified"])
        self.assertEqual(res["rooms_updated"], 3)
        self.assertEqual(res["unmapped_aps"], ["AP-UNKNOWN-99"])
        self.assertEqual(self.store.space_live_state["sp-lh204"]["anon_device_count"], 95)

        with self.assertRaises(ZeroPIIViolationError):
            self.wifi.ingest_ap_readings(
                "horizon-univ",
                {"readings": [{"ap_id": "AP-EAST-SH201", "client_count": 4, "client_mac": "sample"}]},
            )

        with patch.dict(os.environ, {"CONNECTOR_API_KEY": "demo-placeholder-key"}, clear=False):
            with self.assertRaises(PermissionDeniedError):
                self.wifi.ingest_ap_readings("horizon-univ", {"readings": [{"ap_id": "AP-EAST-SH201", "client_count": 2}]})
            ok = self.wifi.ingest_ap_readings(
                "horizon-univ",
                {"readings": [{"ap_id": "AP-EAST-SH201", "client_count": 2}]},
                connector_key="demo-placeholder-key",
            )
            self.assertEqual(ok["rooms_updated"], 1)

        self.store.organizations["horizon-univ"]["wifi_polling_enabled"] = False
        with self.assertRaises(PermissionDeniedError):
            self.wifi.ingest_ap_readings("horizon-univ", {"readings": [{"ap_id": "AP-EAST-SH201", "client_count": 1}]})

        script = self.wifi.generate_collector_script("horizon-univ", "https://example.edu")
        self.assertIn("AP-EAST-LH204", script)

        before = len(self.store.audit_verifications)
        entry = self.wifi.record_pilot_spot_check("horizon-univ", "FACILITY_MANAGER", "sp-sh202", True, 2.0)
        self.assertEqual(len(self.store.audit_verifications), before + 1)
        self.assertEqual(entry["wasted_hours_recovered"], 2.0)
        report = self.phase6.generate_pilot_audit_report("horizon-univ")
        self.assertGreater(report["spot_checks_logged"], 10)

    def test_building_wayfinding_navigation_and_corridors(self) -> None:
        wf = self.store.get_building_wayfinding("horizon-univ", "bldg-east")
        nav = wf["navigation_links"]
        self.assertIn("google.com/maps/dir/", nav["google_maps_walking"])
        self.assertIn("google.com/maps/dir/", nav["google_maps_transit"])
        self.assertIn("maps.apple.com/", nav["apple_maps"])
        self.assertIn("maps.apple.com/", nav["apple_maps_driving"])
        self.assertIn("waze.com/ul", nav["waze"])
        self.assertIn("openstreetmap.org/directions", nav["openstreetmap"])
        self.assertTrue(nav["geo_uri"].startswith("geo:"))
        self.assertGreaterEqual(len(wf["corridor_rooms"]), 5)
        sides = {r["corridor_side"] for r in wf["corridor_rooms"]}
        self.assertEqual(sides, {"LEFT", "RIGHT"})
        self.assertTrue(any(t["to_building_id"] == "bldg-west" for t in wf["inter_building_transit"]))

        room_nav = self.store.get_space_navigation("horizon-univ", "sp-lh204")
        self.assertEqual(room_nav["code"], "LH-204")
        self.assertIn("google.com/maps/dir/", room_nav["navigation_links"]["google_maps_walking"])
        self.assertIn("maps.apple.com/", room_nav["navigation_links"]["apple_maps"])
        self.assertTrue(room_nav["navigation_links"]["geo_uri"].startswith("geo:"))


if __name__ == "__main__":
    unittest.main()
