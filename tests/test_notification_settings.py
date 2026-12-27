"""Saving one way to send messages leaves the others alone, and a password goes in but never comes out."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

import backend.main as main_mod
from tests.campus_case import COLLEGE, CampusCase

HOOK = "https://hooks.example.invalid/T1"
MAIL = {"smtp_host": "smtp.example.invalid", "smtp_port": 587, "smtp_user": "alerts", "smtp_password": "mail-secret", "from_email": "alerts@north.example", "to_emails": ["ops@north.example"], "enabled": True}
PHONE = {"api_url": "https://graph.example.invalid/v20/messages", "bearer_token": "phone-secret", "recipient_id": "919800000000", "enabled": True}
SECRETS = ("hook-secret", "mail-secret", "phone-secret")


class TestNotificationSettings(CampusCase):
    def save(self, who: dict | None = None, status: int = 200, **parts):
        res = self.call("PUT", f"/api/v1/notifications/{COLLEGE}/config", who or self.manager, {"tenant_id": COLLEGE, **parts})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def read(self) -> dict:
        return self.call("GET", f"/api/v1/notifications/{COLLEGE}/config", self.manager, tenant_id=COLLEGE).json()

    def saved(self) -> dict:
        for channel, field in (("webhook", "signing_secret"), ("email", "smtp_password"), ("whatsapp", "bearer_token"), ("webhook", "url"), ("whatsapp", "api_url")):
            kept = self.store.notification_configs[COLLEGE][channel][field]
            self.assertTrue(not kept or kept["encrypted"], channel)  # never as it was typed
        return main_mod.notification_dispatcher.saved_config(COLLEGE)

    def all_three(self) -> None:
        self.save(webhook={"url": HOOK, "signing_secret": "hook-secret", "enabled": True})
        self.save(email=MAIL)
        self.save(whatsapp=PHONE)

    def test_each_part_is_saved_by_itself(self) -> None:
        self.all_three()
        cfg = self.read()
        self.assertEqual((cfg["webhook"]["url"], cfg["email"]["smtp_user"], cfg["whatsapp"]["recipient_id"]), ("https://hooks.example.invalid/…", "alerts", "919800000000"))
        self.assertTrue(all(cfg[part]["enabled"] for part in ("webhook", "email", "whatsapp")))
        self.assertEqual((self.saved()["webhook"]["signing_secret"], self.saved()["email"]["smtp_password"], self.saved()["whatsapp"]["bearer_token"]), SECRETS)

    def test_what_is_not_sent_stays(self) -> None:
        self.all_three()
        before = json.dumps(self.saved() | {"updated_at": ""})
        for part in ({"webhook": {}}, {"email": {}}, {"whatsapp": {}}, {"enabled": None}, {"webhook": {"url": None, "enabled": None, "signing_secret": None}},
                     {"email": dict.fromkeys(MAIL)}, {"whatsapp": dict.fromkeys(PHONE)}):
            with self.subTest(part):
                self.save(**part)
                self.assertEqual(json.dumps(self.saved() | {"updated_at": ""}), before)
        self.save(email={"to_emails": ["new@north.example"]})
        self.assertEqual((self.saved()["email"]["smtp_host"], self.saved()["email"]["smtp_password"], self.saved()["email"]["enabled"]), ("smtp.example.invalid", "mail-secret", True))

    def test_saving_what_was_read_changes_nothing(self) -> None:
        self.all_three()
        cfg = self.read()
        self.save(**{k: cfg[k] for k in ("enabled", "enabled_events", "webhook", "email", "whatsapp")})
        self.assertEqual((self.saved()["webhook"]["signing_secret"], self.saved()["email"]["smtp_password"], self.saved()["whatsapp"]["bearer_token"]), SECRETS)

    def test_an_address_that_is_a_key_is_kept_like_one(self) -> None:
        self.all_three()
        for res in (self.read(), self.store.notification_configs):
            self.assertNotIn("hooks.example.invalid/T1", json.dumps(res, ensure_ascii=False))
        self.assertEqual(self.saved()["webhook"]["url"], HOOK)
        self.assertIn("whole address", self.save(webhook={"url": "https://other.example.invalid/…"}, status=400)["detail"])
        self.assertFalse(self.save(webhook={"url": "", "enabled": False})["webhook"]["enabled"])
        self.assertEqual(self.saved()["webhook"]["url"], "")

    def test_without_the_right_key_nothing_goes_out_unsigned(self) -> None:
        self.all_three()
        notifier = main_mod.notification_dispatcher
        with patch.dict("os.environ", {"DATA_ENCRYPTION_SECRET": "another-secret-for-this-test-only-0123456789"}), patch("backend.outbound.urlopen") as sent:
            results = notifier._send({"tenant_id": COLLEGE, "event_type": "TEST_NOTIFICATION", "dispatch_id": "x", "title": "x", "message": "x"})
            self.assertEqual([(r["channel"], r["status"], r["final"]) for r in results], [(c, "FAILED", False) for c in ("webhook", "email", "whatsapp")])
            sent.assert_not_called()
            self.assertEqual(sum("cannot be opened" in m for m in self.read()["missing"]), 3)

    def test_a_speech_key_that_cannot_be_opened_does_not_stop_the_screen(self) -> None:
        with main_mod.persistence.change(self.store, COLLEGE):
            main_mod.voice_engine.update_config(COLLEGE, "CENTRAL_ADMIN", {"api_bearer_token": "speech-secret"})
        self.addCleanup(self.store.voice_configs.clear)
        with patch.dict("os.environ", {"DATA_ENCRYPTION_SECRET": "another-secret-for-this-test-only-0123456789"}):
            self.assertNotIn("speech-secret", json.dumps(self.state(self.student)))
            self.assertEqual(main_mod.voice_engine.get_config(COLLEGE)["api_bearer_token"], "***configured***")

    def test_a_secret_never_comes_back(self) -> None:
        self.all_three()
        for res in (self.save(enabled=True), self.read(), self.state(self.admin)):
            for secret in SECRETS:
                self.assertNotIn(secret, json.dumps(res))

    def test_a_secret_is_dropped_when_its_address_changes_and_that_is_said(self) -> None:
        self.all_three()
        cfg = self.save(email={"smtp_host": "smtp.other.invalid"})
        self.assertEqual((self.saved()["email"]["smtp_password"], cfg["email"]["smtp_password"]), ("", ""))
        self.assertTrue(any("password" in m and "smtp.other.invalid" in m for m in cfg["missing"]), cfg["missing"])
        cfg = self.save(whatsapp={"api_url": "https://other.example.invalid/x"})
        self.assertEqual(self.saved()["whatsapp"]["bearer_token"], "")
        self.assertTrue(any("WhatsApp" in m and "token" in m for m in cfg["missing"]), cfg["missing"])
        self.assertEqual(self.saved()["webhook"]["signing_secret"], "hook-secret")

    def test_what_is_missing_is_said(self) -> None:
        self.assertEqual(self.read()["missing"], [])  # nothing is switched on
        self.refused(self.call("PUT", f"/api/v1/notifications/{COLLEGE}/config", self.manager, {"tenant_id": COLLEGE, "email": {"enabled": True, "smtp_host": "smtp.example.invalid"}}), 400, "who gets")
        self.refused(self.call("PUT", f"/api/v1/notifications/{COLLEGE}/config", self.manager, {"tenant_id": COLLEGE, "email": {"enabled": True, "to_emails": ["a@b.example"]}}), 400, "mail server")
        self.refused(self.call("PUT", f"/api/v1/notifications/{COLLEGE}/config", self.manager, {"tenant_id": COLLEGE, "whatsapp": {"enabled": True}}), 400, "whatsapp")
        self.assertNotIn(COLLEGE, self.store.notification_configs)
        self.save(email={**MAIL, "smtp_password": ""})
        self.assertTrue(any("password" in m for m in self.read()["missing"]))
        self.save(email={"smtp_password": "mail-secret"})
        self.assertEqual(self.read()["missing"], [])

    def test_values_that_cannot_work_are_refused(self) -> None:
        for email, word in (({"smtp_port": 99999}, "port"), ({"smtp_port": "abc"}, "port"), ({"to_emails": ["nobody"]}, "nobody"), ({"from_email": "a b"}, "a b"),
                            ({"smtp_host": "http://smtp.example.invalid"}, "mail server"), ({"smtp_host": "127.0.0.1"}, "not allowed"), ({"smtp_host": "169.254.169.254"}, "not allowed")):
            with self.subTest(email):
                res = self.call("PUT", f"/api/v1/notifications/{COLLEGE}/config", self.manager, {"tenant_id": COLLEGE, "email": email})
                self.assertIn(res.status_code, (400, 403), res.text)
                self.assertIn(word, res.json()["detail"])
        self.assertNotIn(COLLEGE, self.store.notification_configs)

    def test_no_kind_of_message_can_be_chosen(self) -> None:
        self.assertEqual(self.save(enabled_events=[])["enabled_events"], [])

    def test_only_staff_and_in_plain_words(self) -> None:
        for who in (self.teacher, self.student):
            self.assertNotRegex(self.save(who, 403, enabled=False)["detail"], r"[A-Z]+_[A-Z]+|[Rr]ole")

    @patch("backend.stage6_hardening.smtplib.SMTP_SSL")
    @patch("backend.stage6_hardening.smtplib.SMTP")
    def test_mail_signs_in_on_both_usual_ports(self, plain: MagicMock, ssl: MagicMock) -> None:
        for port, used, other in ((587, plain, ssl), (465, ssl, plain)):
            with self.subTest(port):
                plain.reset_mock()
                ssl.reset_mock()
                self.save(email={**MAIL, "smtp_port": port})
                used.return_value.__enter__.return_value.sock.getpeername.return_value = ("8.8.8.8", port)
                res = self.post(f"/api/v1/notifications/{COLLEGE}/test", self.manager)
                self.assertEqual([d["status"] for d in res.json()["deliveries"]], ["DELIVERED"], res.text)
                server = used.return_value.__enter__.return_value
                server.login.assert_called_once_with("alerts", "mail-secret")
                self.assertEqual(server.starttls.called, port == 587)
                other.assert_not_called()


if __name__ == "__main__":
    unittest.main()
