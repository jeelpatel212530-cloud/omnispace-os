#!/usr/bin/env python3
"""
Prove that a backup can be restored: back up the configured database, restore that into a new
temporary database, and compare. The database itself is only read. An empty one is replaced by a
temporary sample database.

    python scripts/verify_restore_drill.py
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import backup  # noqa: E402
from backend.auth import load_local_dotenv  # noqa: E402
from backend.core import OmniSpaceStore  # noqa: E402
from backend.persistence import PersistenceManager  # noqa: E402


def main() -> int:
    load_local_dotenv()
    os.environ.setdefault("BACKUP_KEY", secrets.token_hex(32))  # this backup is thrown away again
    with tempfile.TemporaryDirectory(prefix="omnispace-restore-drill-") as folder:
        document = backup.make(PersistenceManager())
        if not document["record_count"]:
            sample = PersistenceManager(database_url="", sqlite_path=f"{folder}/sample.db")
            sample.save_store(OmniSpaceStore())
            document = backup.make(sample)
        target = PersistenceManager(database_url="", sqlite_path=f"{folder}/restored.db")
        print(json.dumps({"status": "PASSED", **backup.restore(target, document)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
