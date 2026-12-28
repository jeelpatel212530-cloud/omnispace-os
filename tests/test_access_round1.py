"""What the independent test of access and accounts found on 25 December 2026, one test class per finding."""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as main_mod
from backend.auth import REFRESH_COOKIE_NAME, SESSION_COOKIE_NAME, STATE_COOKIE_NAME, AuthError
from backend.core import OmniSpaceStore, PermissionDeniedError
from tests.test_access_control import HOME, OTHER, AccessControlCase
from backend.governance import GovernanceEngine
from tests.test_people import PEOPLE, PeopleCase
from tests.test_saving import old_text

ACCESS = f"/api/v1/platform-access/{OTHER}"
MASTERS = "/api/v1/governance/master-admins"


def at_once(*calls) -> list:
    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result() for f in [pool.submit(c) for c in calls]]


class RoundOneCase(PeopleCase):
    def setUp(self) -> None:
        super().setUp()
        self.owner = {"Authorization": f"Bearer {self.am.issue_session_token(self.am.upsert_login_user({'email': 'owner@example.com'}))}"}

    def from_new_client(self, method: str, path: str, headers=None, body=None, **params):
        return TestClient(main_mod.app, raise_server_exceptions=False).request(method, path, headers=headers or {}, json=body, params=params)

    def allow(self, who: str = "OWNER", **extra):
        return self.from_new_client("POST", f"{ACCESS}/allow", self.admin, {"who": who, "hours": 2, "can_change": False, **extra})

    def sign_in(self, email: str) -> TestClient:
        """The whole Google sign-in, with only Google itself replaced."""
        client = TestClient(main_mod.app, base_url="https://testserver", raise_server_exceptions=False, follow_redirects=False)
        client.cookies.set(STATE_COOKIE_NAME, "s")
        with patch.object(self.am, "exchange_code_for_profile", return_value={"email": email, "sub": email, "name": email}):
            client.answer = client.get("/api/auth/callback", params={"code": "c", "state": "s"})
        return client


class Test01OnePermissionAtATime(RoundOneCase):
    def test_two_grants_at_once_leave_one_open_and_taking_it_back_closes(self) -> None:
        for _ in range(5):
            self.assertEqual({r.status_code for r in at_once(lambda: self.allow("OWNER"), lambda: self.allow("TEAM"))}, {200})
            open_now = self.call("GET", ACCESS, self.admin).json()["open"]
            self.assertEqual(self.call("DELETE", f"{ACCESS}/{open_now['access_id']}", self.admin).status_code, 200)
            self.assertEqual(self.call("GET", "/api/v1/state", self.owner, tenant_id=OTHER).status_code, 403)

    def test_a_request_is_decided_once(self) -> None:
        for _ in range(5):
            asked = self.call("POST", f"{ACCESS}/ask", self.owner, {"reason": "Help with the timetable"}).json()
            answers = at_once(
                lambda: self.allow(request_id=asked["access_id"]).status_code,  # noqa: B023
                lambda: self.from_new_client("POST", f"{ACCESS}/refuse", self.admin, {"request_id": asked["access_id"]}).status_code,  # noqa: B023
            )
            self.assertEqual(sorted(answers), [200, 400])


class Test02MasterAdmins(RoundOneCase):
    def appoint(self, email: str):
        return self.call("POST", MASTERS, self.owner, {"display_name": "Second person", "email": email})

    def test_an_appointed_person_can_sign_in_and_loses_everything_when_suspended_or_removed(self) -> None:
        appointed = self.appoint("master@example.com").json()
        session = self.sign_in("master@example.com")
        status = "/api/v1/persistence/status"
        self.assertEqual(session.get(status).status_code, 200)

        one = f"{MASTERS}/{appointed['master_admin_id']}"
        self.call("PATCH", f"{one}/status", self.owner, {"status": "SUSPENDED"})
        self.assertEqual(session.get(status).status_code, 401)
        self.assertIn("auth_error", self.sign_in("master@example.com").answer.headers["location"])

        self.call("PATCH", f"{one}/status", self.owner, {"status": "ACTIVE"})
        again = self.sign_in("master@example.com")
        self.assertEqual((again.get(status).status_code, session.get(status).status_code), (200, 401))
        self.assertEqual(self.call("DELETE", one, self.owner).status_code, 200)
        self.assertEqual(again.get(status).status_code, 401)
        self.assertIn("auth_error", self.sign_in("master@example.com").answer.headers["location"])

    def test_a_member_of_an_institution_is_not_made_master_admin(self) -> None:
        self.invite_and_join("meera@example.com", "INSTRUCTOR")
        self.assertEqual(self.appoint("meera@example.com").status_code, 400)
        self.assertEqual(self.appoint("not an address").status_code, 400)
        self.assertEqual(self.db.get_user("meera@example.com")["role"], "INSTRUCTOR")


class Test03RemovedMeansRemoved(RoundOneCase):
    def test_a_role_change_or_a_sign_in_on_its_way_does_not_bring_anyone_back(self) -> None:
        for n in range(4):
            email = f"person{n}@example.com"
            session = self.invite_and_join(email, "INSTRUCTOR")
            member = f"{PEOPLE}/{self.member_id}"
            at_once(
                lambda: self.from_new_client("DELETE", member, self.admin, tenant_id=OTHER),  # noqa: B023
                lambda: self.from_new_client("PATCH", f"/api/auth/users/{email}", self.admin, {"role": "STANDARD_USER"}),  # noqa: B023
                lambda: self.sign_in(email),  # noqa: B023
            )
            self.assertIsNone(self.db.get_user(email))
            self.assertEqual(self.me(session)["authenticated"], False)
            self.assertNotIn(email, self.roster())

    def test_a_sign_in_waits_for_the_removal_it_meets(self) -> None:
        """The dangerous order, forced: the account is read, then removed, then written again."""
        self.invite_and_join("nisha@example.com", "INSTRUCTOR")
        member, read = f"{PEOPLE}/{self.member_id}", self.db.get_user
        pool = ThreadPoolExecutor(1)
        removals = []

        def read_then_be_overtaken(email: str):
            found = read(email)
            if email == "nisha@example.com" and not removals:
                removals.append(pool.submit(self.from_new_client, "DELETE", member, self.admin, tenant_id=OTHER))
                try:
                    removals[0].result(timeout=1)  # it can only finish here if the sign-in does not hold the turn
                except TimeoutError:
                    pass
            return found

        with patch.object(self.db, "get_user", read_then_be_overtaken):
            self.sign_in("nisha@example.com")
            self.assertEqual(removals[0].result().status_code, 200)
        self.assertIsNone(self.db.get_user("nisha@example.com"))


class Test04AnAdminAlwaysRemains(RoundOneCase):
    def test_two_admins_stepping_down_together(self) -> None:
        for n in range(4):
            second = self.invite_and_join(f"second{n}@example.com", "CENTRAL_ADMIN")
            answers = at_once(
                lambda: self.from_new_client("PATCH", "/api/auth/users/apex.admin@example.com", self.admin, {"role": "STANDARD_USER"}).status_code,
                lambda: self.from_new_client("PATCH", f"/api/auth/users/second{n}@example.com", second, {"role": "STANDARD_USER"}).status_code,  # noqa: B023
            )
            self.assertEqual(sorted(answers)[0], 200)
            self.assertNotEqual(sorted(answers)[1], 200)
            admins = [u["email"] for u in self.db.list_users(OTHER) if u["role"] == "CENTRAL_ADMIN"]
            self.assertEqual(len(admins), 1)
            self.db.update_user_role("apex.admin@example.com", "CENTRAL_ADMIN")
            self.db.delete_user(f"second{n}@example.com")


class Test05And06Sessions(RoundOneCase):
    def setUp(self) -> None:
        super().setUp()
        self.invite_and_join("meera@example.com", "INSTRUCTOR")

    def test_a_renewal_can_be_used_once_even_at_the_same_moment(self) -> None:
        for _ in range(5):
            token = self.am.issue_refresh_token(self.db.get_user("meera@example.com"))
            path = "/api/auth/refresh"
            answers = at_once(*[lambda: self.from_new_client("POST", path, None, {"refresh_token": token}).status_code] * 2)  # noqa: B023
            self.assertEqual(sorted(answers), [200, 401])

    def test_both_addresses_renew_and_sign_out(self) -> None:
        for base in ("/api/auth", "/api/v1/auth"):
            with self.subTest(base=base):
                client = self.sign_in("meera@example.com")
                self.assertEqual(client.post(f"{base}/refresh").status_code, 200)
                access, refresh = (next(c.value for c in client.cookies.jar if c.name == n) for n in (SESSION_COOKIE_NAME, REFRESH_COOKIE_NAME))
                self.assertEqual(client.post(f"{base}/logout").status_code, 200)
                self.assertFalse([c for c in client.cookies.jar if c.name in (SESSION_COOKIE_NAME, REFRESH_COOKIE_NAME)])
                self.assertFalse(self.me({"Authorization": f"Bearer {access}"})["authenticated"])
                self.assertEqual(self.call("POST", "/api/auth/refresh", body={"refresh_token": refresh}).status_code, 401)


class Test07ANewInvitationStartsAfresh(RoundOneCase):
    def test_sessions_from_before_the_removal_stay_ended(self) -> None:
        before = self.invite_and_join("nisha@example.com", "INSTRUCTOR")
        renewal = self.am.issue_refresh_token(self.db.get_user("nisha@example.com"))
        self.call("DELETE", f"{PEOPLE}/{self.member_id}", self.admin, tenant_id=OTHER)
        now = self.invite_and_join("nisha@example.com", "INSTRUCTOR")
        self.assertEqual((self.me(before)["authenticated"], self.me(now)["authenticated"]), (False, True))
        self.assertEqual(self.call("POST", "/api/auth/refresh", body={"refresh_token": renewal}).status_code, 401)

    def test_signing_in_again_does_not_end_the_session_on_the_other_device(self) -> None:
        laptop = self.invite_and_join("nisha@example.com", "INSTRUCTOR")
        self.sign_in("nisha@example.com")
        self.assertTrue(self.me(laptop)["authenticated"])


class Test08SensorKeys(RoundOneCase):
    def reading(self, key: str, tenant_id: str, space_id: str) -> int:
        body = {"space_id": space_id, "anon_device_count": 7}
        return self.call("POST", "/api/v1/telemetry/webhook", {"X-Connector-Key": key}, body, tenant_id=tenant_id).status_code

    def test_an_institutions_key_writes_only_there_and_can_be_ended(self) -> None:
        made = self.call("POST", f"/api/v1/connectors/{OTHER}/keys", self.admin, {"label": "Block A collector"})
        self.assertEqual(made.status_code, 200, made.text)
        key = made.json()["key"]
        self.assertEqual(self.reading(key, OTHER, "sp-ap101"), 200)
        self.assertEqual(self.reading(key, HOME, "sp-lh204"), 401)
        self.assertEqual(self.reading(key + "x", OTHER, "sp-ap101"), 401)
        listed = self.call("GET", f"/api/v1/connectors/{OTHER}/keys", self.admin).json()["keys"]
        self.assertEqual([k["label"] for k in listed], ["Block A collector"])
        self.assertNotIn(key, json.dumps(listed))
        self.assertEqual(self.call("DELETE", f"/api/v1/connectors/{OTHER}/keys/{listed[0]['key_id']}", self.admin).status_code, 200)
        self.assertEqual(self.reading(key, OTHER, "sp-ap101"), 401)

    def test_the_servers_own_key_stops_working_where_an_institution_has_its_own(self) -> None:
        with patch.dict("os.environ", {"CONNECTOR_API_KEY": "server-wide-key-for-tests"}), patch.object(self.am, "shared_server", False):
            self.assertEqual(self.reading("server-wide-key-for-tests", OTHER, "sp-ap101"), 200)
            self.call("POST", f"/api/v1/connectors/{OTHER}/keys", self.admin, {"label": "Ours"})
            self.assertEqual(self.reading("server-wide-key-for-tests", OTHER, "sp-ap101"), 401)

    def test_a_sensor_key_opens_nothing_else_and_only_the_admin_makes_one(self) -> None:
        key = self.call("POST", f"/api/v1/connectors/{OTHER}/keys", self.admin, {"label": "x"}).json()["key"]
        for header in ("X-Connector-Key", "X-Kiosk-Token"):
            for path in ("/api/v1/state", f"/api/v1/stream/{OTHER}", f"/api/v1/kiosk/{OTHER}/sp-ap101/status"):
                self.assertEqual(self.call("GET", path, {header: key}, tenant_id=OTHER, max_events=1).status_code, 401, (header, path))
        self.allow("OWNER", can_change=True)
        for who in (self.owner, self.login("INSTRUCTOR", OTHER), self.login("CENTRAL_ADMIN", HOME)):
            self.assertEqual(self.call("POST", f"/api/v1/connectors/{OTHER}/keys", who, {"label": "x"}).status_code, 403)


class Test09LiveScreensStop(RoundOneCase):
    async def _frames(self, headers: dict, change) -> str:
        """Open the feed, read the first two frames, let `change` happen, then read what still comes."""
        from starlette.requests import Request

        scope = {
            "type": "http", "method": "GET", "path": f"/api/v1/stream/{OTHER}", "query_string": b"", "server": ("testserver", 80), "scheme": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()], "path_params": {"target_tenant_id": OTHER}, "app": main_mod.app,
        }
        response = await main_mod.sse_stream_tenant(OTHER, Request(scope), heartbeat_seconds=0.2, max_events=None)
        feed = response.body_iterator
        for _ in range(self.read_first):
            await anext(feed)
        await asyncio.to_thread(change)
        rest = []
        for _ in range(6):
            try:
                rest.append(await asyncio.wait_for(anext(feed), 2))
            except StopAsyncIteration:
                break
        return "".join(rest)

    def later(self, end_access) -> None:
        end_access()
        for n in range(3):
            with self.db.change(main_mod.store, OTHER):
                main_mod.store.emit_event(OTHER, "AFTERWARDS", {"space_id": "sp-ap101", "n": n})

    def check(self, start) -> None:
        """`start` gives someone access, and returns their headers and how to end it."""
        for self.read_first in (1, 4):  # during the recent events, and when only live ones are left
            with self.db.change(main_mod.store, OTHER):
                for _ in range(4):
                    main_mod.store.emit_event(OTHER, "BEFORE", {"space_id": "sp-ap101"})
            headers, end_access = start()
            with self.subTest(read_first=self.read_first):
                self.assertNotIn("AFTERWARDS", asyncio.run(self._frames(headers, lambda: self.later(end_access))))  # noqa: B023

    def test_the_owner_when_permission_is_taken_back(self) -> None:
        def start():
            access_id = self.allow().json()["access_id"]
            return self.owner, lambda: self.call("DELETE", f"{ACCESS}/{access_id}", self.admin)
        self.check(start)

    def test_a_removed_manager(self) -> None:
        def start():
            manager = self.invite_and_join("manager@example.com", "FACILITY_MANAGER")
            path = f"{PEOPLE}/{self.member_id}"
            return manager, lambda: self.call("DELETE", path, self.admin, tenant_id=OTHER)
        self.check(start)

    def test_a_tablet_whose_key_was_ended(self) -> None:
        def start():
            body = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "space_id": "sp-ap101"}
            tablet = self.call("POST", "/api/v1/auth/kiosk-tokens", self.admin, body).json()
            return {"X-Kiosk-Token": tablet["kiosk_token"]}, lambda: self.db.revoke_kiosk_token(tablet["token_id"])
        self.check(start)

    def test_someone_who_still_may_keeps_hearing(self) -> None:
        self.read_first = 1
        self.assertIn("AFTERWARDS", asyncio.run(self._frames(self.admin, lambda: self.later(lambda: None))))


class Test10GuestPasses(RoundOneCase):
    def test_only_for_the_institutions_own_rooms(self) -> None:
        def guest(*rooms: str):
            return self.call("POST", "/api/v1/auth/guest-tokens", self.admin, {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "room_scope": list(rooms)})
        good = guest("sp-ap101")
        self.assertEqual(good.status_code, 200)
        self.assertEqual([guest(*rooms).status_code for rooms in (("sp-lh204",), ("nowhere",), ("sp-ap101", "sp-lh204"), ())], [404, 404, 404, 400])

        main_mod.rbac.check("", "read_spaces", good.json()["token_id"], "sp-ap101")
        main_mod.store.guest_tokens[good.json()["token_id"]]["room_scope"].append("sp-lh204")  # as an older version saved it
        with self.assertRaises(PermissionDeniedError):
            main_mod.rbac.check("", "read_spaces", good.json()["token_id"], "sp-lh204")


class Test11And12NewInstitutions(RoundOneCase):
    def provision(self, name: str, email: str):
        body = {"name": name, "deployment_tier": "SAAS", "preferred_cloud": "AWS", "admin_email": email}
        return self.call("POST", "/api/v1/orgs/provision", self.owner, body)

    def test_the_first_admin_must_be_free_to_join(self) -> None:
        self.invite_and_join("meera@example.com", "INSTRUCTOR")
        self.assertEqual(self.provision("North College", "new.head@example.com").status_code, 200)
        before = set(main_mod.store.organizations)
        for email in ("meera@example.com", "new.head@example.com", "owner@example.com"):
            res = self.provision("South College", email)
            self.assertEqual(res.status_code, 400, email)
            self.assertIn("another", res.json()["detail"])
        self.assertEqual(set(main_mod.store.organizations), before)

    def test_an_invitation_to_someone_who_belongs_elsewhere_is_refused(self) -> None:
        self.provision("North College", "head@example.com")
        body = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "display_name": "Head", "email": "head@example.com", "member_role": "INSTRUCTOR"}
        self.assertEqual(self.call("POST", PEOPLE, self.admin, body).status_code, 400)

    def test_a_refused_institution_leaves_nothing_behind(self) -> None:
        before = set(main_mod.store.organizations)
        self.assertEqual(self.provision("North College", "head-at-example.com").status_code, 400)
        self.call("PATCH", "/api/auth/me/visibility", self.owner, {"show_role_publicly": True})
        saved = OmniSpaceStore()
        self.db.load_store(saved)
        self.assertEqual((set(main_mod.store.organizations), set(saved.organizations)), (before, before))
        self.assertEqual(self.provision("North College", "head@example.com").json()["organization"]["tenant_id"], "north-college")


class Test13TheAccessLog(RoundOneCase):
    def log(self) -> list:
        return [(e["event"], e["what"], e["times"]) for e in self.call("GET", ACCESS, self.admin).json()["log"] if e["event"] in ("USED", "CHANGED")]

    def test_reading_the_people_of_an_institution_is_recorded(self) -> None:
        self.allow()
        users = self.call("GET", "/api/v1/auth/users", self.owner).json()["users"]
        self.assertIn("apex.admin@example.com", [u["email"] for u in users])
        self.assertEqual(self.log(), [("USED", "Members and roles", 1)])

    def test_every_read_is_counted_and_saved(self) -> None:
        self.allow()
        for _ in range(3):
            self.assertEqual(self.call("GET", "/api/v1/state", self.owner, tenant_id=OTHER).status_code, 200)
        saved = OmniSpaceStore()
        self.db.load_store(saved)
        self.assertEqual([e["times"] for e in saved.platform_access_log if e["event"] == "USED"], [3])

    def test_only_changes_that_happened_count_as_changes(self) -> None:
        self.allow("OWNER", can_change=True)
        path = f"/api/v1/campus/{OTHER}/disciplines"
        for name, expected in (("", 400), ("Physics", 200)):
            res = self.call("POST", path, self.owner, {"tenant_id": OTHER, "name": name, "code": "PHY"})
            self.assertEqual(res.status_code, expected, res.text)
        self.assertEqual(self.log(), [("CHANGED", "Campus models", 1)])


class Test14TheInstitutionInTheAddressCounts(RoundOneCase):
    def test_a_permission_works_without_naming_the_institution_twice(self) -> None:
        self.login("CENTRAL_ADMIN", HOME)  # so the other institution is a real one, and closed
        self.allow()
        paths = (
            f"/api/v1/governance/org/{OTHER}/workspace", f"/api/v1/org-workspace/{OTHER}", f"/api/v1/campus/{OTHER}/overview",
            f"/api/v1/vault/{OTHER}/status", f"/api/v1/notifications/{OTHER}/log", f"/api/v1/spatial/{OTHER}/scene-3d",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path, self.owner).status_code, self.call("GET", path, self.owner, tenant_id=OTHER).status_code)
                self.assertEqual(self.call("GET", path, self.owner).status_code, 200)
                self.assertEqual(self.call("GET", path.replace(OTHER, HOME), self.owner).status_code, 403)


class TestTheHelperItself(AccessControlCase):
    def test_accounts_and_preferences_do_not_leak_between_tests(self) -> None:
        self.assertEqual(self.db.list_users(), [])
        self.assertFalse(self.db.get_role_switch_enabled("owner@example.com"))
        self.assertIs(AuthError, main_mod._auth_mod.AuthError)


class TestNobodyInventedCanSignIn(RoundOneCase):
    """Sample people must never be a way in for whoever owns their address in real life."""

    def test_a_new_installation_has_no_master_admins_and_only_impossible_addresses(self) -> None:
        store = OmniSpaceStore()
        gov = GovernanceEngine(store)._ensure_state()
        self.assertEqual((gov["master_admins"], list(gov["service_provider_team"])), ({}, ["sp-master-owner"]))
        people = [*gov["platform_admins"].values(), *(m for members in gov["org_members"].values() for m in members)]
        self.assertTrue(people)
        self.assertEqual([p["email"] for p in people if not p["email"].endswith(".invalid")], [])

    def test_they_are_taken_out_of_data_saved_by_older_versions(self) -> None:
        old = OmniSpaceStore()
        saved = json.loads(old_text())["governance_state"]
        self.assertIn("rohan.kulkarni@omnispace.io", json.dumps(saved["master_admins"]))
        saved["master_admins"]["madm-real"] = {**saved["master_admins"]["madm-01"], "email": "someone@example.com", "provider_id": "sp-real"}
        saved["service_provider_team"]["sp-real"] = {"provider_id": "sp-real", "display_name": "Real person"}
        old.governance_state = saved
        gov = GovernanceEngine(old)
        self.assertEqual([gov.master_admin_status(e) for e in ("rohan.kulkarni@omnispace.io", "ananya.deshmukh@omnispace.io", "someone@example.com")], [None, None, "ACTIVE"])
        self.assertIsNone(gov.find_invitation("kavita.sharma@horizon.edu"))
        self.assertEqual(sorted(old.governance_state["service_provider_team"]), ["sp-master-owner", "sp-real"])
