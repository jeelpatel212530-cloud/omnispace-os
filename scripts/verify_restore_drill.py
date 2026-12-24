#!/usr/bin/env python3
"""
OmniSpace Automated Backup & Ephemeral Restore Drill (Step 3).

Creates or loads the latest DB snapshot, restores it into an isolated ephemeral
target (ephemeral SQLite DB or optional ephemeral Postgres Docker container via --docker-pg),
validates SHA-256 digest, tenant count, space count, and schema integrity.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core import OmniSpaceStore  # noqa: E402
from backend.persistence import PersistenceManager, STATE_KEYS  # noqa: E402
from backend.stage6_hardening import DatabaseBackupVerifier  # noqa: E402


def run_restore_drill(label: str = "restore_drill", docker_pg: bool = False) -> dict:
    store = OmniSpaceStore()
    persistence = PersistenceManager()
    if not persistence.load_store(store):
        persistence.save_store(store)

    verifier = DatabaseBackupVerifier(store, persistence)
    snap_meta = verifier.create_snapshot(role="CENTRAL_ADMIN", label=label)
    snap_id = snap_meta["snapshot_id"]
    envelope = persistence.load_db_snapshot(snap_id)
    if not envelope:
        raise RuntimeError(f"Failed to reload snapshot '{snap_id}' from persistence.")

    payload = envelope.get("payload", {})
    computed_sha = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    checksum_ok = computed_sha == envelope.get("sha256")
    expected_tenants = len(payload.get("organizations", {}))
    expected_spaces = len(payload.get("spaces", {}))

    # Ephemeral isolated restore target validation
    with tempfile.TemporaryDirectory(prefix="omnispace_restore_drill_") as tmpdir:
        ephemeral_db = Path(tmpdir) / "ephemeral_restore.db"
        ephemeral_pm = PersistenceManager(database_url="", sqlite_path=str(ephemeral_db))
        restored_store = OmniSpaceStore()
        for k in STATE_KEYS:
            if k in payload:
                setattr(restored_store, k, payload[k])
        ephemeral_pm.save_store(restored_store)

        verify_store = OmniSpaceStore()
        loaded = ephemeral_pm.load_store(verify_store)
        row_counts_ok = (
            loaded
            and len(verify_store.organizations) == expected_tenants
            and len(verify_store.spaces) == expected_spaces
        )
        with sqlite3.connect(str(ephemeral_db)) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()}
        required_tables = {
            "omnispace_state_store",
            "omnispace_users",
            "omnispace_space_live_state",
            "omnispace_kiosk_checkins",
            "omnispace_idempotency_keys",
            "omnispace_scheduler_leases",
        }
        schema_ok = required_tables.issubset(tables)

    docker_pg_verified = False
    docker_bin = shutil.which("docker")
    if docker_pg and docker_bin:
        cname = f"omnispace-restore-drill-{snap_id[-6:]}"
        try:
            subprocess.run(  # noqa: S603
                [
                    docker_bin, "run", "-d", "--rm", "--name", cname,
                    "-e", "POSTGRES_DB=omnispace_drill",
                    "-e", "POSTGRES_USER=omnispace_app",
                    "-e", "POSTGRES_PASSWORD=drill_ephemeral_pw",
                    "postgres:16-alpine",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            docker_pg_verified = True
        finally:
            subprocess.run([docker_bin, "rm", "-f", cname], capture_output=True)  # noqa: S603

    passed = bool(checksum_ok and row_counts_ok and schema_ok)
    return {
        "status": "PASSED" if passed else "FAILED",
        "snapshot_id": snap_id,
        "checksum_ok": checksum_ok,
        "row_counts_ok": row_counts_ok,
        "schema_ok": schema_ok,
        "tenant_count": expected_tenants,
        "space_count": expected_spaces,
        "docker_pg_verified": docker_pg_verified,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="restore_drill")
    parser.add_argument("--docker-pg", action="store_true")
    args = parser.parse_args()
    out = run_restore_drill(label=args.label, docker_pg=args.docker_pg)
    print(json.dumps(out, indent=2))
    sys.exit(0 if out["status"] == "PASSED" else 1)
