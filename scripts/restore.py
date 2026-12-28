#!/usr/bin/env python3
"""
Put a backup file, or one institution out of it, back into a database.

    BACKUP_KEY=... DATABASE_URL=... python scripts/restore.py backup.json [--institution horizon-univ] [--replace]

It works on an empty database. Where data already exists it stops, unless --replace says to overwrite
it: with --institution only that institution, otherwise everything. The result is read back and compared
with the backup; if anything differs, nothing is changed. Takes the file an admin downloaded as well.

To take over an institution from another server, with the file and the key its admin got there:

    MOVE_KEY=... DATA_ENCRYPTION_SECRET=... DATABASE_URL=... python scripts/restore.py omnispace-move-....json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import backup  # noqa: E402
from backend.auth import load_local_dotenv  # noqa: E402
from backend.core import OmniSpaceStore  # noqa: E402
from backend.persistence import PersistenceManager  # noqa: E402
from backend.tenant_vault import TenantVaultEngine  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore an encrypted backup file.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--institution", help="only this institution, for example horizon-univ")
    parser.add_argument("--replace", action="store_true", help="overwrite what is there now")
    args = parser.parse_args()
    load_local_dotenv()
    persistence = PersistenceManager()
    try:
        done = backup.restore(persistence, json.loads(args.file.read_text(encoding="utf-8")), args.institution, args.replace)
    except (backup.BackupError, json.JSONDecodeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(
        f"Restored and identical to the backup: {', '.join(done['institutions'])}. "
        f"{done['records']} records, {done['log_entries']} log entries, {done['accounts']} accounts."
    )
    persistence.seal_old_records()  # a backup from before December 2026 holds attendance and visitors as readable text
    store = OmniSpaceStore()
    persistence.load_store(store)
    for problem in TenantVaultEngine(store).problems():
        print(f"{problem} The backup was made with another DATA_ENCRYPTION_SECRET: run scripts/reencrypt.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
