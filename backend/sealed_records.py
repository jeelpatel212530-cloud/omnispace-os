"""
Records about people that are saved encrypted: attendance, days of the staff and visitor passes.

The app itself sees them as before. They are encrypted on their way into the database (backend/persistence.py) with the key of
their institution (backend/tenant_vault.py), and opened when they are read. So somebody who only has the database, or a copy of
it, sees that there is a record and when it was written, but not what it says. Which record it is (collection, id) is sealed in,
so one record cannot be put in the place of another.
"""

from __future__ import annotations

import base64
import json
import secrets
from typing import Any, Dict, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.tenant_vault import ProtectedDataLockedError, TenantVaultEngine, server_secret

SEALED = frozenset({"gatepasses", "attendance_records", "attendance_totals", "attendance_requests", "staff_days"})
BEGINS = '{"sealed":%'  # how the saved text of such a record begins, for LIKE

_keys: Dict[Tuple[str, ...], bytes] = {}  # working out a key takes longer than opening a record


class ChangedOutsideError(ValueError):
    """The record is not the one the app wrote there."""


def is_sealed(body: Any) -> bool:
    return isinstance(body, dict) and body.keys() == {"sealed"}


def can_seal(vault: Dict[str, Any]) -> bool:
    """Not with a key from before December 2026. It is replaced at the next start, and what was saved until then is encrypted after that."""
    return "keys" in vault


def key_of(vault: Dict[str, Any], version: str) -> bytes:
    if not can_seal(vault) or version not in vault["keys"]:
        raise ProtectedDataLockedError("This institution's protected data cannot be opened, because its key is missing.")
    name = (vault["tenant_id"], version, vault["keys"][version]["ciphertext"], server_secret())
    if name not in _keys:
        if len(_keys) > 1000:
            _keys.clear()
        _keys[name] = TenantVaultEngine._unwrap(vault, server_secret(), version)
    return _keys[name]


def _about(vault: Dict[str, Any], collection: str, record_id: str, version: str) -> bytes:
    return json.dumps(["record", vault["tenant_id"], collection, record_id, version]).encode()


def seal(vault: Dict[str, Any], collection: str, record_id: str, record: Dict[str, Any]) -> Dict[str, str]:
    version, nonce = str(vault["key_version"]), secrets.token_bytes(12)
    text = AESGCM(key_of(vault, version)).encrypt(nonce, json.dumps(record).encode(), _about(vault, collection, record_id, version))
    return {"sealed": f"{version}.{base64.b64encode(nonce + text).decode()}"}


def unseal(vault: Dict[str, Any], collection: str, record_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """The record. One that was saved before December 2026, and is not encrypted yet, is given back as it is."""
    if not is_sealed(body):
        return body
    version, _, text = body["sealed"].partition(".")
    key = key_of(vault, version)
    try:
        raw = base64.b64decode(text)
        return json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], _about(vault, collection, record_id, version)))
    except (InvalidTag, ValueError):
        raise ChangedOutsideError("A saved record was changed outside the app, so it cannot be opened.") from None


def with_vaults(data: Dict[str, Any]) -> Dict[str, Any]:
    """The same data, with a key for every institution that has something to encrypt."""
    need = {record["tenant_id"] for name in SEALED for record in data.get(name, {}).values()}
    new = {tenant: TenantVaultEngine.new_vault(tenant) for tenant in need if tenant not in data["tenant_vaults"]}
    return {**data, "tenant_vaults": {**data["tenant_vaults"], **new}} if new else data
