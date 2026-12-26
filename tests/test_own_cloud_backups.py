"""An encrypted backup goes to the institution's own cloud every day, opened by a key that only the institution holds."""

import json
import os
from unittest.mock import patch
from urllib.parse import urlparse

from backend import backup, deps
from backend.aws_probe import HttpResponse
from tests.campus_case import COLLEGE, CampusCase

STORAGE = f"/api/v1/storage/{COLLEGE}/connections"
S3 = {"name": "Our bucket", "provider": "AWS", "bucket_or_container": "north-college", "region": "ap-south-1", "credentials": {"access_key_id": "AKIAEXAMPLE", "secret_access_key": "s3cret-part"}}


class CloudCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.store.storage_connections.pop, COLLEGE, None)
        self.sent: list = []
        self.status = 200
        change = patch.object(deps.cloud_backups, "transport", self.cloud)
        change.start()
        self.addCleanup(change.stop)
        deps.persistence.save_store(self.store)  # the backup is made from what is saved

    def cloud(self, method: str, url: str, headers: dict, body: bytes, timeout: float) -> HttpResponse:
        self.sent.append((method, url, headers, body))
        put = next((s for s in reversed(self.sent) if s[0] == "PUT"), None)
        return HttpResponse(self.status, {"content-length": str(len(put[3])) if put else "0"}, b"")

    def connect(self, **change) -> str:
        res = self.post(STORAGE, self.admin, **{**S3, **change})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["connection_id"]

    def switch(self, connection_id: str, on: bool = True, who: dict | None = None, status: int = 200) -> dict:
        res = self.post(f"{STORAGE}/{connection_id}/backups", who or self.admin, on=on)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def listed(self, connection_id: str) -> dict:
        return next(c for c in self.call("GET", STORAGE, self.admin, tenant_id=COLLEGE).json()["connections"] if c["connection_id"] == connection_id)


class TestOwnCloud(CloudCase):
    def test_the_first_one_goes_at_once_and_the_key_opens_it(self) -> None:
        connection_id = self.connect()
        done = self.switch(connection_id)
        method, url, headers, body = self.sent[0]
        self.assertEqual((method, urlparse(url).netloc), ("PUT", "north-college.s3.ap-south-1.amazonaws.com"))
        self.assertRegex(urlparse(url).path, rf"^/omnispace/{COLLEGE}/\d{{8}}-\d{{6}}-\w+\.json$")
        self.assertIn("Credential=AKIAEXAMPLE", headers["authorization"])
        document = json.loads(body)
        self.assertNotIn(b"A101", body)
        with patch.dict(os.environ, {"MOVE_KEY": done["key"]}):
            content = backup.open_backup(document)
        self.assertIn("A101", json.dumps(content))
        with patch.dict(os.environ, {"MOVE_KEY": "AAAA-BBBB"}), self.assertRaises(backup.BackupError):
            backup.open_backup(document)
        saved = json.dumps(self.store.storage_connections[COLLEGE])
        for secret in (done["key"], "s3cret-part"):
            self.assertNotIn(secret, saved)
            self.assertNotIn(secret, json.dumps(self.listed(connection_id)))
        self.assertEqual((self.listed(connection_id)["backups"]["on"], self.listed(connection_id)["backups"]["problem"]), (True, ""))

    def test_every_day_with_the_same_key_until_it_is_switched_off(self) -> None:
        connection_id = self.connect()
        key = self.switch(connection_id)["key"]
        self.sent.clear()
        deps._run_cloud_backups_job()
        self.assertEqual(self.sent, [])
        self.store.storage_connections[COLLEGE][-1]["backups"]["next_at"] = self.at(-1).isoformat()
        deps._run_cloud_backups_job()
        with patch.dict(os.environ, {"MOVE_KEY": key}):
            backup.open_backup(json.loads(self.sent[0][3]))
        self.switch(connection_id, on=False)
        self.store.storage_connections[COLLEGE][-1]["backups"]["next_at"] = self.at(-1).isoformat()
        self.sent.clear()
        deps._run_cloud_backups_job()
        self.assertEqual(self.sent, [])

    def test_a_backup_that_does_not_arrive_is_noticed_and_tried_again(self) -> None:
        connection_id = self.connect()
        self.switch(connection_id)
        self.status = 403
        for _ in range(2):
            self.store.storage_connections[COLLEGE][-1]["backups"]["next_at"] = self.at(-1).isoformat()
            deps._run_cloud_backups_job()
        shown = self.listed(connection_id)["backups"]
        self.assertIn("does not let OmniSpace write", shown["problem"])
        self.assertLess(shown["next_at"], self.at(120).isoformat())
        self.assertIn("CLOUD_BACKUP_FAILED", [e["event_type"] for e in self.store.event_feed if e["tenant_id"] == COLLEGE])

    def test_when_the_first_one_fails_nothing_is_switched_on(self) -> None:
        connection_id = self.connect()
        self.status = 404
        self.assertIn("no bucket", self.switch(connection_id, status=400)["detail"])
        self.assertNotIn("backups", self.listed(connection_id))

    def test_other_clouds(self) -> None:
        google = self.connect(name="Google", provider="GCP", region="", project_id="p-1", bucket_or_container="north-gcs")
        self.switch(google)
        self.assertTrue(self.sent[0][1].startswith("https://storage.googleapis.com/north-gcs/omnispace/"))
        self.sent.clear()
        link = "https://north.blob.core.windows.net/backups?sv=2024&sp=cw&sig=very-secret"
        azure = self.connect(name="Azure", provider="AZURE", region="", storage_account="north", bucket_or_container="backups", endpoint_url=link, credentials=None)
        self.assertNotIn("very-secret", json.dumps(self.store.storage_connections[COLLEGE]))
        self.switch(azure)
        method, url, headers, _ = self.sent[0]
        self.assertTrue(url.startswith("https://north.blob.core.windows.net/backups/omnispace/") and url.endswith("?sv=2024&sp=cw&sig=very-secret"), url)
        self.assertEqual(headers["x-ms-blob-type"], "BlockBlob")

    def test_without_a_key_or_by_somebody_else(self) -> None:
        self.assertIn("access key", self.switch(self.connect(credentials=None), status=400)["detail"])
        connection_id = self.connect()
        for who in (self.manager, self.teacher, self.login("MASTER_OWNER", "omnispace-platform", "owner@example.com"), self.login("CENTRAL_ADMIN", "apex-coaching")):
            self.assertIn(self.post(f"{STORAGE}/{connection_id}/backups", who, on=True).status_code, (403, 404))
