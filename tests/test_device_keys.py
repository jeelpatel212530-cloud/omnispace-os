"""A key for a device does one thing, for one institution."""

from unittest.mock import patch

from backend import deps
from tests.campus_case import COLLEGE, CampusCase

KEYS = f"/api/v1/connectors/{COLLEGE}/keys"
SERVERS = "server-wide-key-for-tests-only"


class KeyCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        with deps.persistence.change(self.store, COLLEGE):  # so that the institution is known to every request
            self.store.organizations[COLLEGE] = {**self.store.organizations[COLLEGE]}
        self.addCleanup(self.forget, "omnispace_kiosk_tokens")
        self.forget("omnispace_kiosk_tokens")

    def forget(self, table: str) -> None:
        deps.persistence._run(f"DELETE FROM {table} WHERE tenant_id = ?", (COLLEGE,))  # noqa: S608

    def key(self, **body) -> str:
        res = self.call("POST", KEYS, self.admin, {"label": "Gate", **body})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["key"]

    def send(self, key: str) -> dict:
        """What the server says to each kind of thing a device may send. Anything but 401 and 403 means the key was good for it."""
        sent = {
            "counts": ("/api/v1/telemetry/webhook", {"space_id": "A101", "anon_device_count": 7}),
            "wifi": ("/api/v1/connectors/wifi-snmp/ingest", {"readings": [{"ap_id": "AP1", "client_count": 3}]}),
            "parking": (f"/api/v1/gatepasses/{COLLEGE}/telemetry", {"parking_bay_id": "LOT", "occupied_bays": 1, "total_bays": 5}),
            "attendance": (f"/api/v1/connectors/{COLLEGE}/attendance", {"events": [{"person": "21CS001", "at": self.at(-5).isoformat()}]}),
            "lists": (f"/api/v1/connectors/{COLLEGE}/source-lines", {"source_id": "src-x", "lines": []}),
        }
        self.answers = {name: self.call("POST", path, {"X-Connector-Key": key}, body, tenant_id=COLLEGE) for name, (path, body) in sent.items()}
        return {name for name, res in self.answers.items() if res.status_code not in (401, 403) or "switched off" in res.text}


class TestOnePurpose(KeyCase):
    def test_a_key_is_good_for_its_purpose_only(self) -> None:
        for purpose, good in (("counts", {"counts", "wifi", "parking"}), ("attendance", {"attendance"}), ("lists", {"lists"})):
            self.assertEqual(self.send(self.key(purpose=purpose)), good, purpose)
        self.assertIn("another purpose", self.answers["attendance"].json()["detail"])
        self.assertEqual({k["purpose"] for k in self.call("GET", KEYS, self.admin).json()["keys"]}, {"counts", "attendance", "lists"})

    def test_without_a_purpose_it_only_counts(self) -> None:
        self.assertEqual(self.send(self.key()), {"counts", "wifi", "parking"})
        self.assertEqual(self.call("POST", KEYS, self.admin, {"label": "x", "purpose": "everything"}).status_code, 422)

    def test_a_key_from_before_only_counts(self) -> None:
        made = deps.auth_manager.issue_kiosk_device_token(COLLEGE, "", label="Old")
        self.assertRegex(made["token_id"], r"^snk_[0-9a-f]{16}$")
        self.assertEqual(self.send(made["kiosk_token"]), {"counts", "wifi", "parking"})

    def test_the_purpose_cannot_be_written_into_the_key(self) -> None:
        self.assertEqual(self.send(self.key().replace("snk_counts_", "snk_attendance_")), set())


class TestTheKeyOfTheServer(KeyCase):
    def setUp(self) -> None:
        super().setUp()
        for change in (patch.dict("os.environ", {"CONNECTOR_API_KEY": SERVERS}), patch.object(deps.auth_manager, "shared_server", True)):
            change.start()
            self.addCleanup(change.stop)

    def test_it_never_sends_attendance_or_lists(self) -> None:
        self.forget("omnispace_users")  # nobody of this institution has ever signed in
        self.assertEqual(self.send(SERVERS), {"counts", "wifi", "parking"})

    def test_on_a_shared_server_it_ends_when_the_institution_has_people(self) -> None:
        self.assertEqual(self.send(SERVERS), set())
        with patch.object(deps.auth_manager, "shared_server", False):  # the server belongs to that institution
            self.assertEqual(self.send(SERVERS), {"counts", "wifi", "parking"})

    def test_it_does_not_come_back_when_the_institution_ends_its_own_key(self) -> None:
        deps.auth_manager.shared_server = False
        self.assertEqual(self.send(SERVERS), {"counts", "wifi", "parking"})
        self.key()
        self.assertEqual(self.send(SERVERS), set())
        made = self.call("GET", KEYS, self.admin).json()["keys"][0]
        self.assertEqual(self.call("DELETE", f"{KEYS}/{made['key_id']}", self.admin).status_code, 200)
        self.assertEqual(self.send(SERVERS), set())
