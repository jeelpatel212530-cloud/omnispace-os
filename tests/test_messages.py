"""A message is saved with what it is about, sent right after, and tried again until it arrives."""

from __future__ import annotations

import os
import smtplib
import unittest
import urllib.error
from datetime import timedelta
from unittest.mock import patch

import backend.main as main_mod
from backend import deps, stage6_hardening
from backend.core import OmniSpaceStore, PermissionDeniedError, utc_now
from backend.stage6_hardening import TRY_AGAIN_AFTER, _assert_safe_outbound_url
from tests.campus_case import COLLEGE, CampusCase

HOOK = {"enabled": True, "url": "https://chat.example.org/hook"}
MAIL = {"enabled": True, "smtp_host": "mail.example.org", "smtp_port": 587, "from_email": "a@example.org", "to_emails": ["b@example.org"], "use_tls": True}


class MessageCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.db.save_store(self.store)
        self.notifier = main_mod.notification_dispatcher
        self.sent: list = []
        self.answers: list = []  # what the receiver says, one after the other; then always yes
        for name in ("webhook", "email"):
            patcher = patch.object(self.notifier, f"_send_{name}", self._sender(name))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.configure(webhook=HOOK)
        later = patch.object(self.db, "later", RunNow())  # so that a test does not wait for another thread
        later.start()
        self.addCleanup(later.stop)

    def _sender(self, name: str):
        def send(_config: dict, message: dict) -> dict:
            self.sent.append((name, message["title"], message["dispatch_id"]))
            answer = self.answers.pop(0) if self.answers else True
            if answer is True:
                return {"channel": name, "status": "DELIVERED"}
            return {"channel": name, "status": "FAILED", "error": "no", "final": answer == "never"}
        return send

    def configure(self, **channels) -> None:
        with self.db.change(self.store, COLLEGE):
            self.store.notification_configs[COLLEGE] = {
                "enabled": True, "enabled_events": ["GATEPASS_REQUESTED", "SLA_BREACH_ESCALATION", "GHOST_ROOM_RELEASED"],
                "webhook": {}, "email": {}, "whatsapp": {}, **channels}

    def tell(self, title: str = "Hello") -> None:
        with self.db.change(self.store, COLLEGE):
            self.notifier.dispatch(COLLEGE, "GATEPASS_REQUESTED", title, "x")

    def waiting(self) -> list:
        return [m for m in self.store.waiting_messages.values() if m["tenant_id"] == COLLEGE]

    def log(self) -> list:
        return [m for m in self.store.notification_dispatch_log if m["tenant_id"] == COLLEGE]

    def after(self, **time) -> dict:
        """The regular round, as if that much time had passed."""
        with patch.object(stage6_hardening, "utc_now", lambda: utc_now() + timedelta(**time)):
            return self.notifier.send_waiting(self.db)


class RunNow:
    def submit(self, call, *args):
        call(*args)

    def map(self, call, items):
        return [call(item) for item in items]


class TestSending(MessageCase):
    def test_sent_once_and_written_down(self) -> None:
        self.tell()
        self.after(hours=1)
        self.assertEqual([s[:2] for s in self.sent], [("webhook", "Hello")])
        self.assertEqual((self.waiting(), [m["deliveries"][0]["status"] for m in self.log()]), ([], ["DELIVERED"]))

    def test_a_server_that_stops_right_after_saving_loses_nothing(self) -> None:
        with patch.object(self.db.later, "submit", lambda *_: None):  # it stopped before anything was sent
            self.tell("Not lost")
        self.assertEqual(self.sent, [])
        restarted = OmniSpaceStore()
        self.db.load_store(restarted)
        self.assertEqual([m["title"] for m in restarted.waiting_messages.values()], ["Not lost"])
        self.after(seconds=30)
        self.assertEqual([s[1] for s in self.sent], ["Not lost"])

    def test_a_change_that_is_not_saved_sends_nothing(self) -> None:
        with self.assertRaises(ZeroDivisionError), self.db.change(self.store, COLLEGE):
            self.notifier.dispatch(COLLEGE, "GATEPASS_REQUESTED", "Never happened", "x")
            _ = 1 / 0
        self.after(hours=1)
        self.assertEqual((self.sent, self.waiting()), ([], []))

    def test_only_what_did_not_arrive_is_tried_again(self) -> None:
        self.configure(webhook=HOOK, email=MAIL)
        self.answers = [True, False, False]  # webhook yes, e-mail no, and no again
        self.tell()
        self.assertEqual([d["status"] for d in self.waiting()[0]["deliveries"]], ["DELIVERED", "FAILED"])
        self.after(seconds=30)
        self.assertEqual(len(self.sent), 2, "too early")
        self.after(minutes=2)
        self.after(minutes=10)
        self.assertEqual([s[0] for s in self.sent], ["webhook", "email", "email", "email"])
        self.assertEqual(len({s[2] for s in self.sent}), 1, "the receiver can tell it is the same message")
        self.assertEqual([d["status"] for d in self.log()[0]["deliveries"]], ["DELIVERED", "DELIVERED"])

    def test_it_gives_up_and_says_so(self) -> None:
        self.answers = [False] * 50
        self.tell()
        for wait in range(1, 40):
            self.after(minutes=wait * 40)
        self.assertEqual((len(self.sent), self.waiting(), self.log()[0]["deliveries"][0]["status"]), (len(TRY_AGAIN_AFTER) + 1, [], "FAILED"))

    def test_an_address_that_refuses_is_not_asked_again(self) -> None:
        self.answers = ["never"]
        self.tell()
        self.after(hours=1)
        self.assertEqual((len(self.sent), len(self.log())), (1, 1))

    def test_an_old_message_from_a_restored_backup_is_not_sent(self) -> None:
        with patch.object(self.db.later, "submit", lambda *_: None):
            self.tell()
        self.after(days=3)
        self.assertEqual((self.sent, len(self.log())), ([], 1))

    def test_two_workers_send_it_once(self) -> None:
        with patch.object(self.db.later, "submit", lambda *_: None):
            self.tell()
        [message] = self.waiting()
        send = self.notifier._send_webhook

        def meanwhile_on_the_other_worker(config: dict, envelope: dict) -> dict:
            self.notifier.deliver(self.db, COLLEGE, message["dispatch_id"])
            return send(config, envelope)

        with patch.object(self.notifier, "_send_webhook", meanwhile_on_the_other_worker):
            self.after(seconds=1)
        self.assertEqual(len(self.sent), 1)

    def test_the_admin_sees_what_is_waiting(self) -> None:
        self.answers = [False]
        self.tell("Late repair")
        res = self.call("GET", f"/api/v1/notifications/{COLLEGE}/log", self.admin).json()
        self.assertEqual([(m["title"], m["tries"]) for m in res["waiting"]], [("Late repair", 1)])


class TestLateRepairs(MessageCase):
    def late_ticket(self) -> None:
        with self.db.change(self.store, COLLEGE):
            wo = main_mod.asset_wo_engine.create_work_order(COLLEGE, "CENTRAL_ADMIN", "A101", "No light")
            wo["sla_due_at"] = self.at(-90).isoformat()

    def test_the_background_check_tells_people_once(self) -> None:
        self.late_ticket()
        deps._run_sla_job()
        deps._run_sla_job()
        [message] = [m for m in self.log() if m["event_type"] == "SLA_BREACH_ESCALATION"]
        self.assertEqual((message["title"], len(self.sent)), ("A repair is late", 1))
        self.assertRegex(message["message"], r"^A101, 9\d minutes late, passed on to .+")

    def test_empty_rooms_are_reported_once_even_while_the_message_waits(self) -> None:
        self.answers = [False] * 5
        with self.db.change(self.store, COLLEGE):
            self.add_class("A101", -30, 30)
            self.store.space_live_state["A102"]["signal_seen"] = True
        deps._run_ghost_job()
        deps._run_ghost_job()
        self.assertEqual(len(self.sent), 1)


class TestAddresses(unittest.TestCase):
    def test_internal_addresses_only_on_the_institutions_own_server(self) -> None:
        for mode, allowed in (("saas", False), ("onprem", True)):
            with patch.dict(os.environ, {"DEPLOY_MODE": mode}):
                if allowed:
                    _assert_safe_outbound_url("http://10.1.2.3/hook")
                else:
                    self.assertRaises(PermissionDeniedError, _assert_safe_outbound_url, "http://10.1.2.3/hook")
                for never in ("http://127.0.0.1/x", "http://169.254.169.254/latest", "http://localhost/x", "http://0.0.0.0/"):
                    self.assertRaises(PermissionDeniedError, _assert_safe_outbound_url, never)

    def test_which_failures_are_final(self) -> None:
        notifier = main_mod.notification_dispatcher
        message = {"title": "t", "message": "m", "severity": "INFO", "event_type": "E", "tenant_id": "t", "timestamp": "now", "data": {}, "dispatch_id": "d"}
        for code, final in ((500, False), (429, False), (404, True), (401, True)):
            with patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("u", code, "r", None, None)):  # type: ignore[arg-type]
                self.assertEqual(notifier._send_webhook({"url": "https://example.org/x"}, message)["final"], final, code)
        for error, final in ((smtplib.SMTPAuthenticationError(535, b"no"), True), (smtplib.SMTPDataError(451, b"later"), False), (TimeoutError(), False)):
            with patch("smtplib.SMTP", side_effect=error):
                self.assertEqual(notifier._send_email(MAIL, message)["final"], final, error)
