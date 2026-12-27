"""An address that somebody typed in never leads this server to its own neighbours: not by a redirect, not by a name that changes."""

import io
import ipaddress
import os
import socket
import threading
import unittest
import urllib.error
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import backend.main as main_mod
from backend import outbound
from backend.aws_probe import _default_http_transport
from backend.connectors import CalendarICSConnector
from backend.core import PermissionDeniedError
from tests.campus_case import COLLEGE, CampusCase

REAL = socket.create_connection
INTERNAL = "http://10.0.0.8/secret"
MESSAGE = {"title": "t", "message": "m", "severity": "INFO", "event_type": "E", "tenant_id": "t", "timestamp": "now", "data": {}, "dispatch_id": "d"}


class Site(BaseHTTPRequestHandler):
    """A public site: /to sends the caller on to INTERNAL, /hop to /calendar, which answers."""

    def do_GET(self) -> None:
        self.server.seen.append((self.command, self.path, dict(self.headers)))  # type: ignore[attr-defined]
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        to = {"/to": INTERNAL, "/hop": "/calendar"}.get(self.path)
        self.send_response(302 if to else 200)
        if to:
            self.send_header("Location", to)
        self.end_headers()
        if not to:
            self.wfile.write(b"BEGIN:VCALENDAR")

    do_POST = do_HEAD = do_GET

    def log_message(self, *_: object) -> None:
        pass


class TestWrappedAddresses(unittest.TestCase):
    def test_a_network_without_ipv4_wraps_public_and_internal_addresses(self) -> None:
        with patch.dict(os.environ, {"DEPLOY_MODE": "saas"}):
            for address, no in (
                ("64:ff9b::305:d32b", False), ("64:ff9b::7f00:1", True), ("64:ff9b::a00:8", True), ("64:ff9b::a9fe:a9fe", True),
                ("::ffff:10.0.0.8", True), ("2002:7f00:1::", True), ("2002:a00:8::", True), ("2606:4700::1", False), ("fd00::1", True),
            ):
                self.assertEqual(outbound.refused(ipaddress.ip_address(address)), no, address)


class OutboundCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.site = HTTPServer(("127.0.0.1", 0), Site)
        self.site.seen = self.seen = []  # type: ignore[attr-defined]
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)
        self.url = f"http://127.0.0.1:{self.site.server_port}"
        for change in (patch.dict(os.environ, {"DEPLOY_MODE": "saas", "no_proxy": "*"}),):
            change.start()
            self.addCleanup(change.stop)

    @contextmanager
    def the_site_is_public(self):
        """Treats this computer as the open internet, and notes where connections go."""
        real, went = outbound.refused, []

        def refused(ip, service=False):
            went.append(str(ip))
            return False if str(ip) == "127.0.0.1" else real(ip, service)

        with patch.object(outbound, "refused", refused), patch.object(outbound, "THIS_COMPUTER", frozenset()):
            yield went


class TestWhereRequestsGo(OutboundCase):
    def test_a_calendar_is_read_also_after_a_harmless_redirect(self) -> None:
        with self.the_site_is_public():
            self.assertEqual(CalendarICSConnector(main_mod.store, main_mod.rbac).fetch_ics_url(f"{self.url}/hop"), "BEGIN:VCALENDAR")

    def test_a_calendar_address_that_sends_us_inside_is_refused(self) -> None:
        with self.the_site_is_public(), patch("socket.create_connection", side_effect=AssertionError("no connection may be tried")) as connect:
            connect.side_effect = lambda to, *a, **k: self.fail(f"connected to {to}") if to[0] != "127.0.0.1" else REAL(to, *a, **k)
            res = self.post("/api/v1/connectors/calendar/ics-import", self.teacher, ics_url=f"{self.url}/to")
        self.assertEqual((res.status_code, [path for _, path, _ in self.seen]), (403, ["/to"]), res.text)
        self.assertIn("not allowed", res.json()["detail"])

    def test_a_message_is_never_sent_on_to_another_address(self) -> None:
        notifier = main_mod.notification_dispatcher
        with self.the_site_is_public() as went:
            for sent in (notifier._send_webhook({"url": f"{self.url}/to"}, MESSAGE), notifier._send_whatsapp({"api_url": f"{self.url}/to", "bearer_token": "x"}, MESSAGE)):
                self.assertEqual((sent["status"], sent["http_status"], sent["final"]), ("FAILED", 302, True))
        self.assertNotIn("10.0.0.8", went)
        self.assertEqual([(method, path) for method, path, _ in self.seen], [("POST", "/to")] * 2)

    def test_the_address_that_was_really_reached_counts(self) -> None:
        """The name was fine when it was looked up, and leads inside a moment later."""
        with patch.object(outbound, "check_address"), self.assertRaises(PermissionDeniedError):
            outbound.urlopen(f"{self.url}/calendar", timeout=3)
        self.assertEqual(self.seen, [])

    def test_a_voice_server_on_the_shared_server(self) -> None:
        voice = main_mod.voice_engine
        self.store.organizations[COLLEGE]["deployment_tier"] = "ON_PREM"
        self.store.voice_configs[COLLEGE] = {**voice.get_config(COLLEGE), "stt_provider": "WHISPER_LOCAL", "stt_endpoint_url": self.url}
        with patch.dict(os.environ, {"DEPLOY_MODE": "onprem"}), outbound.urlopen(f"{self.url}/calendar", timeout=3, service=True) as answer:
            self.assertEqual(answer.read(), b"BEGIN:VCALENDAR")  # on their own server, their own service
        self.seen.clear()
        self.post(f"/api/v1/voice/{COLLEGE}/transcribe", self.admin, audio_b64="UklGRg==", mime_type="audio/wav")
        self.assertEqual(self.seen, [])

    def test_a_storage_server_whose_name_leads_inside(self) -> None:
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.8", 443))]), self.assertRaises(PermissionDeniedError):
            _default_http_transport("HEAD", "https://files.example.org/bucket", {}, b"", 3)
        with self.the_site_is_public():
            self.assertEqual(_default_http_transport("HEAD", f"{self.url}/to", {}, b"", 3).status, 302)  # not followed

    def test_a_calendar_that_is_missing_is_explained(self) -> None:
        gone = urllib.error.HTTPError("u", 404, "Not Found", None, io.BytesIO())  # type: ignore[arg-type]
        for error in (gone, urllib.error.URLError("timed out"), TimeoutError()):
            with patch("backend.outbound.urlopen", side_effect=error):
                res = self.post("/api/v1/connectors/calendar/ics-import", self.teacher, ics_url="https://1.1.1.1/a.ics")
            self.assertEqual(res.status_code, 400, res.text)
            self.assertIn("calendar", res.json()["detail"])


class TestWhichAddresses(unittest.TestCase):
    def test_the_rule(self) -> None:
        everywhere = ("8.8.8.8", "2606:4700::1111")
        inside = ("10.1.2.3", "192.168.1.5", "172.16.0.9", "100.64.0.1", "fd00::1", "::ffff:10.0.0.1")
        never = ("127.0.0.1", "169.254.169.254", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "::ffff:127.0.0.1", "::ffff:169.254.169.254")  # nosec B104
        for mode, inside_is_refused in (("saas", True), ("", True), ("onprem", False), ("byoc", False)):
            with patch.dict(os.environ, {"DEPLOY_MODE": mode}):
                for addresses, expected in ((everywhere, False), (inside, inside_is_refused), (never, True)):
                    for address in addresses:
                        self.assertEqual(outbound.refused(ipaddress.ip_address(address)), expected, (mode, address))
                own_service = outbound.refused(ipaddress.ip_address("127.0.0.1"), service=True)
                self.assertEqual(own_service, inside_is_refused, mode)
                self.assertTrue(outbound.refused(ipaddress.ip_address("169.254.169.254"), service=True))


class TestMail(CampusCase):
    def test_a_mail_server_name_that_leads_inside_by_now(self) -> None:
        mail = {"smtp_host": "smtp.example.org", "to_emails": ["a@example.org"], "smtp_user": "u", "smtp_password": "p"}
        with patch("smtplib.SMTP") as smtp:
            server = smtp.return_value.__enter__.return_value
            server.sock.getpeername.return_value = ("10.0.0.8", 587)
            sent = main_mod.notification_dispatcher._send_email(mail, MESSAGE)
        self.assertEqual((sent["status"], sent["final"]), ("FAILED", True))
        server.login.assert_not_called()
        server.send_message.assert_not_called()
