#!/usr/bin/env python3
"""
Write one encrypted backup file with everything in the database, or with one institution.

    BACKUP_KEY=... DATABASE_URL=... python scripts/backup.py --to /path/to/folder [--institution horizon-univ]

BACKUP_KEY is a random text of at least 32 characters. Without it the file cannot be opened, so keep a
copy somewhere else than the backups. DATABASE_URL is the database the app uses.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import backup  # noqa: E402
from backend.auth import load_local_dotenv  # noqa: E402
from backend.persistence import PersistenceManager  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Write an encrypted backup file.")
    parser.add_argument("--to", type=Path, required=True, help="folder for the file, not on the database's own disk")
    parser.add_argument("--institution", help="only this institution, for example horizon-univ")
    args = parser.parse_args()
    load_local_dotenv()
    try:
        document = backup.make(PersistenceManager(), args.institution)
    except backup.BackupError as exc:
        print(exc, file=sys.stderr)
        return 1
    if not document["record_count"]:
        print("Nothing was backed up: there is no such data in this database.", file=sys.stderr)
        return 1
    path = backup.write_file(document, args.to)
    print(
        f"{path}: {len(document['institutions'])} institutions, {document['record_count']} records, "
        f"{document['log_entry_count']} log entries, {document['account_count']} accounts."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
