"""Unit tests for Stage 4 Pilot Hardware & Calendar Connectors."""

from __future__ import annotations

import os
import struct
import unittest
from unittest.mock import patch

from backend.connectors import (
    CalendarICSConnector,
    QRPlaqueRenderer,
    WiFiSNMPCollector,
    encode_qr_matrix,
    render_qr_png_bytes,
)
from backend.core import OmniSpaceStore, PermissionDeniedError, ZeroPIIViolationError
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
        sample_ics = (
            "BEGIN:VCALENDAR\r\n"
            "VERSION:2.0\r\n"
            "BEGIN:VEVENT\r\n"
            "UID:ics-evt-001\r\n"
            "DTSTART:20261214T090000Z\r\n"
            "DTEND:20261214T110000Z\r\n"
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


if __name__ == "__main__":
    unittest.main()
