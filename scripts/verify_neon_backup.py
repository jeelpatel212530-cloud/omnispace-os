#!/usr/bin/env python3
"""
OmniSpace Stage 6: Automated Neon PostgreSQL / SQLite Snapshot & Restore Verifier.

Usage:
    python3 scripts/verify_neon_backup.py [--label nightly] [--keep 10]

Exits with code 0 when snapshot creation, SHA-256 checksum verification, and
isolated dry-run restore all pass; exits non-zero on any integrity failure.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.auth import load_local_dotenv
from backend.core import OmniSpaceStore
from backend.persistence import PersistenceManager
from backend.stage6_hardening import DatabaseBackupVerifier


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify OmniSpace DB snapshot & restore integrity.")
    parser.add_argument("--label", default="automated_check", help="Snapshot label")
    parser.add_argument("--keep", type=int, default=15, help="Max snapshot files to retain")
    args = parser.parse_args()

    load_local_dotenv()
    store = OmniSpaceStore()
    persistence = PersistenceManager()
    persistence.load_store(store)

    verifier = DatabaseBackupVerifier(store, persistence)
    snap = verifier.create_snapshot(role="CENTRAL_ADMIN", label=args.label)
    result = verifier.verify_restore(role="CENTRAL_ADMIN", snapshot_id=snap["snapshot_id"])

    # Prune oldest backup files beyond --keep
    backup_files = sorted(
        verifier.backup_dir.glob("dbsnap-*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for stale in backup_files[args.keep:]:
        try:
            stale.unlink()
        except OSError:
            pass

    print(json.dumps({"snapshot": snap, "restore_verification": result}, indent=2))
    return 0 if result.get("verified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
