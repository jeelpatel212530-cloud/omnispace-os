"""
An encrypted copy of an institution's data in its own cloud, every day.

It works with Amazon S3 and everything that speaks its language (also Google Cloud, with an HMAC key), and with Azure
through a link to one container. The copy is the same kind of file as for moving to an own server: it opens with a key
that is shown once to the institution's admin, so whoever runs OmniSpace cannot lock the institution out of its data.
"""

from __future__ import annotations

import json
import secrets
import time
from datetime import timedelta
from typing import Any, Callable, Dict, Tuple

from backend.aws_probe import (
    HttpTransport,
    _default_http_transport,
    extract_aws_credentials,
    s3_address,
    sign_aws_v4_request,
)
from backend.core import OmniSpaceStore, TenantIsolationError, iso_now, parse_iso, utc_now
from backend.tenant_vault import TenantVaultEngine

EVERY = timedelta(days=1)
TRY_AGAIN = timedelta(hours=1)
SECONDS = 120.0
LOOK_AGAIN = (0.5, 2.0)  # seconds to wait before looking a second and a third time
GOOGLE = "https://storage.googleapis.com"


class CloudBackups:
    def __init__(
        self, store: OmniSpaceStore, vault: TenantVaultEngine, make_file: Callable[..., Tuple[Dict[str, Any], str]], tell: Callable[[str, str, str], Any],
        transport: HttpTransport = _default_http_transport,
    ) -> None:
        self.store, self.vault, self.make_file, self.tell, self.transport = store, vault, make_file, tell, transport

    def switch(self, tenant_id: str, connection_id: str, on: bool) -> Dict[str, Any]:
        """Switched on, the first copy is sent at once: only what worked once is trusted to work every day."""
        connection = self._connection(tenant_id, connection_id)
        if not on:
            if connection.get("backups"):
                connection["backups"] = {**connection["backups"], "on": False, "next_at": None, "problem": ""}
            return {"on": False}
        document, key = self.make_file(tenant_id)
        name = self._send(tenant_id, connection, document)
        connection["backup_key"] = self.vault.encrypt_tenant_json(tenant_id, {"key": key}, "backup_key")
        connection["backups"] = {"on": True, "last_at": iso_now(), "last_name": name, "size": len(json.dumps(document)), "next_at": (utc_now() + EVERY).isoformat(), "problem": "", "failures": 0}
        self.store.emit_event(tenant_id, "CLOUD_BACKUP_SWITCHED_ON", {"name": connection["name"]})
        return {"on": True, "key": key, "name": name, "records": document["record_count"]}

    def run_due(self, persistence: Any) -> Dict[str, int]:
        persistence.refresh(self.store)
        due = [
            (tenant_id, c["connection_id"]) for tenant_id, connections in self.store.storage_connections.items() for c in connections
            if (c.get("backups") or {}).get("on") and parse_iso(c["backups"]["next_at"]) <= utc_now()
        ]
        failed = 0
        for tenant_id, connection_id in due:
            problem, name, size = "", "", 0
            try:
                connection = self._connection(tenant_id, connection_id)
                key = self.vault.decrypt_tenant_json(tenant_id, connection["backup_key"])["key"]
                document, _ = self.make_file(tenant_id, key)
                name, size = self._send(tenant_id, connection, document), len(json.dumps(document))
            except ValueError as exc:
                problem = str(exc)
            except Exception as exc:  # the other institutions still get their backup
                problem = f"The backup could not be made ({type(exc).__name__})."
            with persistence.change(self.store, tenant_id):
                try:
                    connection = self._connection(tenant_id, connection_id)
                except TenantIsolationError:  # removed in the meantime
                    continue
                state = connection["backups"]
                if not problem:
                    connection["backups"] = {**state, "last_at": iso_now(), "last_name": name, "size": size, "next_at": (utc_now() + EVERY).isoformat(), "problem": "", "failures": 0}
                    continue
                failed += 1
                connection["backups"] = {**state, "problem": problem, "failures": state["failures"] + 1, "next_at": (utc_now() + TRY_AGAIN).isoformat()}
                if state["failures"] == 1:  # the second time in a row
                    self.store.emit_event(tenant_id, "CLOUD_BACKUP_FAILED", {"name": connection["name"], "problem": problem})
                    self.tell(tenant_id, f"The backup to {connection['name']} does not work", problem)
        return {"due": len(due), "failed": failed}

    def _connection(self, tenant_id: str, connection_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        found = next((c for c in self.store.storage_connections.get(tenant_id, []) if c["connection_id"] == connection_id), None)
        if found is None:
            raise TenantIsolationError("This connection could not be found. It may have been removed.")
        return found

    def _send(self, tenant_id: str, connection: Dict[str, Any], document: Dict[str, Any]) -> str:
        body = json.dumps(document).encode()
        name = f"omnispace/{tenant_id}/{utc_now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}.json"
        bundle = self.vault.decrypt_tenant_json(tenant_id, connection["encrypted_credentials"]) if connection.get("encrypted_credentials") else {}
        saved = bundle.get("credentials") or {}
        put, look = self._azure(saved, name) if connection["provider"] == "AZURE" else self._s3(connection, saved, name, body)
        try:
            answer = self.transport("PUT", *put, body, SECONDS)
        except (OSError, ValueError) as exc:
            raise ValueError(f"{connection['name']} does not answer. Please check its address.") from exc
        if answer.status not in (200, 201):
            raise ValueError({
                403: f"{connection['name']} does not let OmniSpace write there. The key needs the permission to add files (PutObject).",
                401: f"{connection['name']} does not accept the key.", 404: f"There is no bucket or container '{connection['bucket_or_container']}'.",
                301: "The bucket is in another region. Remove the connection and enter the right region.",
            }.get(answer.status, f"{connection['name']} refused the backup ({answer.status})."))
        self._must_be_there(connection["name"], look, len(body))
        return name

    def _must_be_there(self, name: str, look: Tuple[str, Dict[str, str]], size: int) -> None:
        """Accepted is not the same as there. A key that may write but not look (403) is a good key: more cannot be known."""
        status = 0
        for wait in (0.0, *LOOK_AGAIN):
            time.sleep(wait)
            try:
                seen = self.transport("HEAD", *look, b"", 20.0)
            except (OSError, ValueError):
                status = 0
                continue
            status = seen.status
            if status == 200 and seen.headers.get("content-length", str(size)) != str(size):
                raise ValueError(f"The backup did not arrive completely at {name}.")
            if status in (200, 403):
                return
        raise ValueError(
            f"{name} accepted the backup, but it is not there. Please check the bucket or container and its rules." if status == 404
            else f"{name} accepted the backup, but it cannot be checked whether it is there. Please try again.")

    @staticmethod
    def _azure(saved: Dict[str, Any], name: str) -> Tuple[Tuple[str, Dict[str, str]], Tuple[str, Dict[str, str]]]:
        link = saved.get("container_link") or ""
        if not link:
            raise ValueError("For Azure enter the link (SAS URL) of the container as its address. It needs the permissions to create and write.")
        place, _, permit = link.partition("?")
        url = f"{place.rstrip('/')}/{name}?{permit}"
        common = {"x-ms-version": "2021-08-06"}
        return (url, {**common, "x-ms-blob-type": "BlockBlob", "content-type": "application/json"}), (url, common)

    @staticmethod
    def _s3(connection: Dict[str, Any], saved: Dict[str, Any], name: str, body: bytes) -> Tuple[Tuple[str, Dict[str, str]], Tuple[str, Dict[str, str]]]:
        key_id, secret, session = extract_aws_credentials(saved)
        if not key_id or not secret:
            raise ValueError("This connection has no access key. Remove it, and connect the storage again with a key that may add files.")
        google = connection["provider"] == "GCP"
        endpoint = connection["endpoint_url"] or (GOOGLE if google else "")
        url, region = s3_address(connection["bucket_or_container"], connection["region"] or ("auto" if google else ""), endpoint, name)

        def signed(method: str, content: bytes) -> Dict[str, str]:
            return sign_aws_v4_request(
                method=method, url=url, region=region, service="s3", access_key_id=key_id, secret_access_key=secret, session_token=session,
                headers={"content-type": "application/json"} if content else {}, body=content)

        return (url, signed("PUT", body)), (url, signed("HEAD", b""))
