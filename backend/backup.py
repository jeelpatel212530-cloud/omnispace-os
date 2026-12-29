"""
Backups: one encrypted file with everything, or with one institution, kept outside the database.

The file is JSON: a readable header (what it holds, when, a checksum) and the encrypted content.
The key comes from BACKUP_KEY in the environment and is never written anywhere. The file an
institution's admin downloads has the same format. scripts/backup.py and scripts/restore.py use this
module, and so does the daily job.

Text that institutions keep encrypted stays encrypted inside the backup, so DATA_ENCRYPTION_SECRET is
needed as well to read it after a restore.

A move file is the same for one institution that goes to another server, for example its own. It opens
with a key made for that one file, so the institution needs none of this server's secrets.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.core import OmniSpaceStore, iso_now
from backend.database import Session, transaction
from backend.governance import GovernanceEngine
from backend.layout import Changes
from backend.occupancy import HOURS_COLUMNS
from backend.persistence import PersistenceManager
from backend.tenant_vault import TenantVaultEngine, derive_key, server_secret

FORMAT = "omnispace-backup-1"

# Tables besides the records and logs. Those with a tenant_id go into an institution's own backup too.
TABLES = {
    "omnispace_users": ("email", "sub", "name", "picture", "tenant_id", "role", "provider", "last_login_at", "show_role_publicly", "account_id"),
    "omnispace_occupancy_hours": ("tenant_id", *HOURS_COLUMNS),
    "omnispace_archive": ("tenant_id", "collection", "record_id", "body", "over_since"),
    "omnispace_files": ("tenant_id", "file_id", "data"),
    "omnispace_kiosk_tokens": (
        "token_id", "tenant_id", "space_id", "zone_id", "token_hash", "label", "revoked", "revoked_reason", "created_at", "expires_at",
    ),
    "omnispace_idempotency_keys": ("tenant_id", "idempotency_key", "route", "response_json", "created_at"),
    "omnispace_revoked_tokens": ("jti", "exp", "reason", "revoked_at"),
    "omnispace_role_switch_state": ("email", "enabled", "updated_at"),
}
CLOSED = ("omnispace_occupancy_hours", "omnispace_archive", "omnispace_files")  # the database shows these only while their institution is named
TIMES = {"created_at", "expires_at", "revoked_at", "updated_at"}
JSON = {"response_json", "body"}
YES_NO = {"show_role_publicly", "revoked", "enabled"}


class BackupError(ValueError):
    """Something about the backup needs a person's attention. The message says what."""


def backup_key() -> str:
    key = os.getenv("BACKUP_KEY", "").strip()
    if len(key) < 32:
        raise BackupError(
            "Backups are not set up on this server yet. Whoever runs it must set BACKUP_KEY to a random text of at "
            "least 32 characters, and keep a copy of it somewhere else."
        )
    return key


# ------------------------------------------------------------------
# Reading the database
# ------------------------------------------------------------------
def _plain(db: Session, column: str, value: Any) -> Any:
    if column in JSON:
        return db.loads(value)
    if column in YES_NO:
        return bool(value)
    if column in TIMES and value is not None:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    return value


def read_all(db: Session, institution: Optional[str] = None) -> Dict[str, Any]:
    """Everything, or everything of one institution, in a fixed order."""
    known = sorted(row[0] for row in db.execute("SELECT tenant_id FROM omnispace_versions").fetchall())
    content: Dict[str, Any] = {"records": [], "logs": [], "tables": {}}
    for tenant in [institution] if institution else known:
        db.name_institution(tenant)
        content["records"] += [
            [tenant, name, record_id, db.loads(body)]
            for name, record_id, body in db.execute(
                "SELECT collection, record_id, body FROM omnispace_records WHERE tenant_id = ? AND body IS NOT NULL ORDER BY id", (tenant,)
            ).fetchall()
        ]
        content["logs"] += [
            [tenant, name, db.loads(body)]
            for name, body in db.execute("SELECT collection, body FROM omnispace_logs WHERE tenant_id = ? ORDER BY id", (tenant,)).fetchall()
        ]
    for table, columns in TABLES.items():
        if institution and "tenant_id" not in columns:
            continue
        rows = []
        for owner in [institution] if institution else known if table in CLOSED else [""]:
            db.name_institution(owner)
            where, params = ("WHERE tenant_id = ?", (owner,)) if owner else ("", ())
            rows += db.execute(f"SELECT {', '.join(columns)} FROM {table} {where}", params).fetchall()  # noqa: S608  # nosec B608 - names from TABLES
        content["tables"][table] = sorted(
            ([_plain(db, column, value) for column, value in zip(columns, row, strict=True)] for row in rows),
            key=lambda row: json.dumps(row, sort_keys=True),
        )
    db.name_institution("")
    return content


def _checksum(content: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------
# Making and opening the file
# ------------------------------------------------------------------
def make(persistence: PersistenceManager, institution: Optional[str] = None) -> Dict[str, Any]:
    key = backup_key()
    with persistence.steady_view() as db:
        content = read_all(db, institution)
    return _sealed(content, institution, key, "BACKUP_KEY")


def make_move_file(persistence: PersistenceManager, institution: str, key: str = "") -> Tuple[Dict[str, Any], str]:
    """The file, and the key that opens it. A new key is shown once and kept nowhere."""
    key = key or "-".join(base64.b32encode(secrets.token_bytes(20)).decode()[n:n + 4] for n in range(0, 32, 4))
    with persistence.steady_view() as db:
        content = read_all(db, institution)
    _change_vaults(content, lambda vault: TenantVaultEngine.rewrapped(vault, server_secret(), key))
    return _sealed(content, institution, key, "MOVE_KEY"), key


def _change_vaults(content: Dict[str, Any], change: Callable[[Dict[str, Any]], Dict[str, Any]]) -> None:
    for row in content["records"]:
        if row[1] == "tenant_vaults":
            row[3] = change(row[3])


def _sealed(content: Dict[str, Any], institution: Optional[str], key: str, opens_with: str) -> Dict[str, Any]:
    header = {
        "format": FORMAT,
        "opens_with": opens_with,
        "backup_id": f"bkp-{secrets.token_hex(5)}",
        "created_at": iso_now(),
        "institution": institution,  # None: everything
        "institutions": sorted({row[0] for row in content["records"] if row[1] == "organizations"}),
        "record_count": len(content["records"]),
        "log_entry_count": len(content["logs"]),
        "account_count": len(content["tables"]["omnispace_users"]),
        "sha256": _checksum(content),
    }
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    data = gzip.compress(json.dumps(content).encode())
    sealed = AESGCM(derive_key(key, salt, "backup")).encrypt(nonce, data, json.dumps(header, sort_keys=True).encode())
    return {**header, "salt": salt.hex(), "nonce": nonce.hex(), "data": base64.b64encode(sealed).decode()}


def open_backup(document: Dict[str, Any]) -> Dict[str, Any]:
    """The content of a backup, after checking that nothing in it was changed."""
    if document.get("format") != FORMAT:
        raise BackupError("This is not an OmniSpace backup file.")
    header = {name: value for name, value in document.items() if name not in ("salt", "nonce", "data")}
    moving = document["opens_with"] == "MOVE_KEY"
    key = os.getenv("MOVE_KEY", "").strip() if moving else backup_key()
    if not key:
        raise BackupError("This file moves an institution to another server. Set MOVE_KEY to the key that was shown when it was made.")
    try:
        data = AESGCM(derive_key(key, bytes.fromhex(document["salt"]), "backup")).decrypt(
            bytes.fromhex(document["nonce"]), base64.b64decode(document["data"]), json.dumps(header, sort_keys=True).encode()
        )
    except InvalidTag:
        raise BackupError(f"This backup cannot be opened. {document['opens_with']} is not the one it was made with, or the file was changed.") from None
    content = json.loads(gzip.decompress(data))
    if moving:
        _change_vaults(content, lambda vault: TenantVaultEngine.rewrapped(vault, key, server_secret()))
    return content


def write_file(document: Dict[str, Any], folder: Path) -> Path:
    """Save it under a name that says what and when. Written under another name first, so a half-written file never counts."""
    folder.mkdir(parents=True, exist_ok=True)
    moment = datetime.fromisoformat(document["created_at"]).strftime("%Y%m%d-%H%M%S")
    path = folder / f"omnispace-{document['institution'] or 'everything'}-{moment}-{document['backup_id'][4:]}.json"
    unfinished = path.with_suffix(".unfinished")
    unfinished.touch(mode=0o600)
    unfinished.write_text(json.dumps(document), encoding="utf-8")
    unfinished.replace(path)
    return path


# ------------------------------------------------------------------
# Restoring
# ------------------------------------------------------------------
def restore(
    persistence: PersistenceManager, document: Dict[str, Any], institution: Optional[str] = None, replace: bool = False
) -> Dict[str, Any]:
    """
    Put a backup, or one institution out of it, into this database: all of it, or nothing if anything
    is wrong. What is in the database afterwards is read back and compared with the backup.
    Workers that are running reload what was replaced at their next request.
    """
    content = open_backup(document)
    institution = institution or document["institution"]
    if institution:
        if institution not in document["institutions"]:
            raise BackupError(f"'{institution}' is not in this backup. It holds: {', '.join(document['institutions'])}.")
        content = _only(content, institution)
    with persistence.steady_view() as db:
        in_use = {row[0] for row in db.execute("SELECT tenant_id FROM omnispace_versions").fetchall()}
    if institution and not in_use:
        fresh = OmniSpaceStore()
        GovernanceEngine(fresh)  # a new database first needs what belongs to the platform itself
        persistence.save_store(fresh)
    elif (institution in in_use if institution else in_use) and not replace:
        raise BackupError(f"This database already holds {'this institution' if institution else 'data'}. Add --replace to overwrite it.")

    with transaction(persistence.database, change=True) as db:
        db.lock("start")
        changes = Changes()
        for tenant, name, record_id, body in content["records"]:
            changes.rows.setdefault(tenant, []).append((name, record_id, body))
        for tenant, name, entry in content["logs"]:
            changes.entries.setdefault(tenant, []).append((name, entry))
        if not institution:
            for tenant in in_use:  # what is not in the backup must be gone afterwards
                changes.rows.setdefault(tenant, [])
        for tenant in changes.institutions():
            db.lock(tenant)
            persistence.delete_rows(db, tenant)
        organizations = {record_id: body for _, name, record_id, body in content["records"] if name == "organizations"}
        persistence.write(db, changes, organizations, new_epoch=True, as_it_is=True)
        for table, rows in content["tables"].items():
            if table in CLOSED:
                for tenant in changes.institutions():
                    db.name_institution(tenant)
                    _restore_table(db, table, [row for row in rows if row[0] == tenant], tenant)
                db.name_institution("")
            else:
                _restore_table(db, table, rows, institution)
        if _checksum(read_all(db, institution)) != _checksum(content):
            raise BackupError("The restored data is not identical to the backup, so nothing was changed.")
    return {
        "institutions": [institution] if institution else document["institutions"],
        "records": len(content["records"]),
        "log_entries": len(content["logs"]),
        "accounts": len(content["tables"]["omnispace_users"]),
        "identical": True,
    }


def _only(content: Dict[str, Any], institution: str) -> Dict[str, Any]:
    def theirs(table: str, rows: List[List[Any]]) -> List[List[Any]]:
        column = TABLES[table].index("tenant_id")
        return [row for row in rows if row[column] == institution]

    return {
        "records": [row for row in content["records"] if row[0] == institution],
        "logs": [row for row in content["logs"] if row[0] == institution],
        "tables": {name: theirs(name, rows) for name, rows in content["tables"].items() if "tenant_id" in TABLES[name]},
    }


def _restore_table(db: Session, table: str, rows: List[List[Any]], institution: Optional[str]) -> None:
    columns = TABLES[table]
    where, params = ("WHERE tenant_id = ?", (institution,)) if institution else ("", ())
    db.execute(f"DELETE FROM {table} {where}", params)  # noqa: S608  # nosec B608 - names from TABLES
    if table == "omnispace_users" and institution:
        elsewhere = {row[0] for row in db.execute("SELECT email FROM omnispace_users").fetchall()} & {row[0] for row in rows}
        if elsewhere:
            raise BackupError(f"These people now belong to another institution, so nothing was changed: {', '.join(sorted(elsewhere))}.")
    db.many(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",  # noqa: S608  # nosec B608 - names from TABLES
        [[json.dumps(v) if column in JSON else v for column, v in zip(columns, row, strict=True)] for row in rows],
    )
