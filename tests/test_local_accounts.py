"""Signing in with a password on an institution's own server (review finding D16)."""

from __future__ import annotations

import json
import os
from typing import Any, Dict
from unittest.mock import patch

import backend.main as main_mod
from backend import deps, local_accounts
from backend.auth import AuthError
from backend.local_accounts import TRIES, LocalAccounts, hashed, matches
from tests.test_access_control import OTHER
from tests.test_people import PEOPLE, PeopleCase

GOOD = "three quiet green chairs"


class TestPasswords(PeopleCase):
    def setUp(self) -> None:
        super().setUp()
        self.local = deps.local_accounts
        for name, value in (("on", True), ("first_code", "first-code-of-this-server"), ("_wrong", {})):
            p = patch.object(self.local, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(main_mod.store.local_passwords.clear)
        for change in (patch("backend.local_accounts.A_REFUSAL_TAKES", 0), patch.dict("os.environ", {"TRUSTED_PROXY_HOPS": "1"})):
            change.start()
            self.addCleanup(change.stop)

    def invited(self, email: str, role: str = "INSTRUCTOR") -> str:
        body = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "display_name": "Nisha Shah", "email": email, "member_role": role}
        return self.call("POST", PEOPLE, self.admin, body).json()["member_id"]

    def code(self, member: str, who: Dict[str, str] | None = None) -> Any:
        return self.call("POST", f"/api/v1/auth/{OTHER}/codes/{member}", who or self.admin, {"role": "CENTRAL_ADMIN"})

    def enter(self, email: str, password: str, code: str = "", sender: str = "10.0.0.1", **headers: str) -> Any:
        self.client.cookies.clear()
        return self.call("POST", "/api/v1/auth/password", {"X-Forwarded-For": sender, **headers}, {"email": email, "password": password, "code": code})

    def nisha(self) -> Any:
        """Somebody with a password, who signed in on her own computer."""
        return self.enter("nisha@example.com", GOOD, self.code(self.invited("nisha@example.com")).json()["code"])

    def session(self, res: Any) -> Dict[str, str]:
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.cookies['omnispace_session']}"} if "omnispace_session" in res.cookies else {"Authorization": f"Bearer {next(iter(res.cookies.values()))}"}

    def test_from_the_code_to_every_day(self) -> None:
        made = self.code(self.invited("nisha@example.com")).json()
        self.assertEqual(self.enter("nisha@example.com", GOOD).status_code, 401)  # nothing chosen yet
        self.assertEqual(self.enter("nisha@example.com", GOOD, "0000-0000-0000-0000").status_code, 401)
        me = self.me(self.session(self.enter("Nisha@example.com ", GOOD, made["code"])))["user"]
        self.assertEqual((me["name"], me["role"], me["tenant_id"]), ("Nisha Shah", "INSTRUCTOR", OTHER))
        self.assertEqual(self.enter("nisha@example.com", "another good one 5", made["code"]).status_code, 401)  # a code works once
        self.assertEqual(self.enter("nisha@example.com", GOOD).status_code, 200)
        self.assertEqual(self.enter("nisha@example.com", GOOD + " ").status_code, 401)

    def test_nothing_readable_is_saved(self) -> None:
        made = self.code(self.invited("nisha@example.com")).json()
        self.assertNotIn(made["code"], str(main_mod.store.local_passwords))
        self.enter("nisha@example.com", GOOD, made["code"])
        self.assertNotIn(GOOD, str(main_mod.store.local_passwords))
        self.assertNotIn(GOOD, str(main_mod.store.audit_trail))
        one, two = hashed(GOOD), hashed(GOOD)
        self.assertNotEqual(one, two)
        self.assertTrue(matches(GOOD, one) and not matches(GOOD.upper(), one))

    def test_a_new_password_ends_open_sessions_and_the_old_password(self) -> None:
        member = self.invited("nisha@example.com")
        before = self.session(self.enter("nisha@example.com", GOOD, self.code(member).json()["code"]))
        code = self.code(member).json()["code"]
        self.assertTrue(self.me(before)["authenticated"])  # the code alone changes nothing yet
        self.assertEqual(self.enter("nisha@example.com", "a quite different one", code).status_code, 200)
        self.assertFalse(self.me(before)["authenticated"])
        self.assertEqual(self.enter("nisha@example.com", GOOD).status_code, 401)

    def test_someone_removed_stays_out_and_needs_a_new_code_when_invited_again(self) -> None:
        member = self.invited("nisha@example.com")
        self.enter("nisha@example.com", GOOD, self.code(member).json()["code"])
        self.call("DELETE", f"{PEOPLE}/{member}", self.admin, tenant_id=OTHER)
        self.assertEqual(self.enter("nisha@example.com", GOOD).status_code, 401)
        self.invited("nisha@example.com")
        self.assertEqual(self.enter("nisha@example.com", GOOD).status_code, 401)

    def test_a_code_of_someone_removed_is_worth_nothing(self) -> None:
        member = self.invited("nisha@example.com")
        code = self.code(member).json()["code"]
        self.call("DELETE", f"{PEOPLE}/{member}", self.admin, tenant_id=OTHER)
        self.assertEqual(self.enter("nisha@example.com", GOOD, code).status_code, 401)

    def test_a_code_does_not_follow_somebody_to_another_entry(self) -> None:
        member = self.invited("nisha@example.com")
        code = self.code(member).json()["code"]
        self.call("DELETE", f"{PEOPLE}/{member}", self.admin, tenant_id=OTHER)
        self.invited("nisha@example.com")
        self.assertEqual(self.enter("nisha@example.com", GOOD, code).status_code, 401)

    def test_someone_removed_while_the_password_is_checked_does_not_get_in(self) -> None:
        member = self.invited("nisha@example.com")
        self.enter("nisha@example.com", GOOD, self.code(member).json()["code"])
        accounts = main_mod.local_accounts if hasattr(main_mod, "local_accounts") else deps.local_accounts
        check = accounts._check_saved

        def and_then_removed(*about: object) -> None:
            check(*about)  # type: ignore[arg-type]
            user = accounts.persistence.get_user("nisha@example.com")
            accounts.persistence.upsert_user({**user, "account_id": "somebody-new"})

        with patch.object(accounts, "_check_saved", and_then_removed):
            self.assertEqual(self.enter("nisha@example.com", GOOD).status_code, 401)

    def test_the_first_code_works_for_one_admin_only(self) -> None:
        with patch.object(self.am, "admin_emails", {"boss@example.com", "second@example.com"}):
            self.assertEqual(self.enter("boss@example.com", GOOD, "first-code-of-this-server").status_code, 200)
            self.assertEqual(self.enter("second@example.com", GOOD, "first-code-of-this-server").status_code, 401)

    def test_a_code_made_by_another_worker_is_known_at_once(self) -> None:
        member = self.invited("nisha@example.com")
        code = self.code(member).json()["code"]
        with patch.object(deps.persistence, "refresh", wraps=deps.persistence.refresh) as looked:
            self.assertEqual(self.enter("nisha@example.com", GOOD, code).status_code, 200)
        self.assertGreaterEqual(looked.call_count, 2)  # before the check, and again with the turn

    def test_guessing_is_stopped_and_a_new_code_helps(self) -> None:
        member = self.invited("nisha@example.com")
        self.enter("nisha@example.com", GOOD, self.code(member).json()["code"])
        for _ in range(TRIES):
            self.assertIn("not right", self.enter("nisha@example.com", "wrong wrong wrong").json()["detail"])
        self.assertIn("Too many", self.enter("nisha@example.com", GOOD).json()["detail"])
        self.assertEqual(self.enter("nisha@example.com", GOOD, self.code(member).json()["code"]).status_code, 200)

    def test_a_stranger_cannot_keep_somebody_out(self) -> None:
        self.nisha()
        for _ in range(TRIES + 1):
            stranger = self.enter("nisha@example.com", "wrong wrong wrong", sender="203.0.113.7")
        self.assertIn("Too many", stranger.json()["detail"])
        self.assertIn("Too many", self.enter("nisha@example.com", GOOD, sender="203.0.113.7").json()["detail"])
        self.assertEqual(self.enter("nisha@example.com", GOOD).status_code, 200)

    def test_many_strangers_do_not_keep_out_a_browser_that_was_there_before(self) -> None:
        known = next(f"{name}={value}" for name, value in self.nisha().cookies.items() if "known" in name)
        for n in range(local_accounts.TRIES_OF_ALL):
            self.enter("nisha@example.com", "wrong wrong wrong", sender=f"203.0.113.{n}")
        self.assertIn("Too many", self.enter("nisha@example.com", GOOD, sender="203.0.113.250").json()["detail"])
        self.assertIn("Too many", self.enter("nisha@example.com", GOOD, sender="203.0.113.251", Cookie=known + "x").json()["detail"])
        self.assertEqual(self.enter("nisha@example.com", GOOD, sender="203.0.113.252", Cookie=known).status_code, 200)

    def test_another_worker_and_a_new_start_know_the_wrong_tries(self) -> None:
        self.nisha()
        for _ in range(TRIES):
            self.enter("nisha@example.com", "wrong wrong wrong")
        self.local._wrong.clear()
        self.assertIn("Too many", self.enter("nisha@example.com", GOOD).json()["detail"])

    def test_wrong_tries_are_written_down_and_the_admin_hears_of_a_pause(self) -> None:
        self.nisha()
        for _ in range(TRIES + 3):
            self.enter("nisha@example.com", "wrong wrong wrong", sender="203.0.113.7")
        lines = [r for r in self.call("GET", f"/api/v1/audit/{OTHER}", self.admin).json()["lines"] if r["who"] == "nisha@example.com"]
        self.assertEqual(sum(r["did"] == "SIGN IN REFUSED" for r in lines), TRIES)
        self.assertTrue(all(r["about"]["from"] == "203.0.113.7" for r in lines if r["did"] == "SIGN IN REFUSED"))
        self.assertEqual(sum(e["event_type"] == "SIGN_IN_PAUSED" and e["tenant_id"] == OTHER for e in main_mod.store.event_feed), 1)
        self.assertNotIn("wrong wrong", json.dumps(lines))

    def test_an_unknown_address_gets_the_same_answer(self) -> None:
        self.assertEqual(self.enter("nobody@example.com", GOOD).json(), self.enter("apex.admin@example.com", GOOD).json())

    def test_the_first_admin(self) -> None:
        with patch.object(self.am, "admin_emails", {"boss@example.com"}):
            self.assertEqual(self.enter("teacher@example.com", GOOD, "first-code-of-this-server").status_code, 401)
            self.assertEqual(self.me(self.session(self.enter("boss@example.com", GOOD, "first-code-of-this-server")))["user"]["role"], "CENTRAL_ADMIN")
            self.assertEqual(self.enter("boss@example.com", "one more good one", "first-code-of-this-server").status_code, 401)

    def test_easy_passwords(self) -> None:
        code = self.code(self.invited("nisha@example.com")).json()["code"]
        for easy in ("short", "aaaaaaaaaaaa", "nisha nisha 2026"):
            self.assertEqual(self.enter("nisha@example.com", easy, code).status_code, 400, easy)
        self.assertEqual(self.enter("nisha@example.com", GOOD, code).status_code, 200)

    def test_only_the_institutions_own_admin_makes_codes(self) -> None:
        member = self.invited("nisha@example.com")
        for who in (self.login("STANDARD_USER", OTHER, "s@example.com"), self.login("FACILITY_MANAGER", OTHER), self.login("MASTER_OWNER", "horizon-univ", "owner@example.com"), self.login("CENTRAL_ADMIN", "horizon-univ")):
            self.assertEqual(self.code(member, who).status_code, 403)

    def test_a_shared_server_never_has_passwords(self) -> None:
        with patch.dict(os.environ, {"DEPLOY_MODE": "saas"}):
            self.assertFalse(LocalAccounts(self.am, None, None, {"LOCAL_ACCOUNTS": "true"}).on)
        with patch.dict(os.environ, {"DEPLOY_MODE": "onprem"}):
            self.assertTrue(LocalAccounts(self.am, None, None, {"LOCAL_ACCOUNTS": "true"}).on)
            off = LocalAccounts(self.am, None, None, {})
        with self.assertRaises(AuthError):
            off.sign_in(main_mod.store, "apex.admin@example.com", GOOD)
