#!/usr/bin/env python3
"""
Run this after changing DATA_ENCRYPTION_SECRET (or JWT_SECRET, if DATA_ENCRYPTION_SECRET is not set).

    OLD_SECRET=... DATA_ENCRYPTION_SECRET=... DATABASE_URL=... python scripts/reencrypt.py

It wraps every institution's keys with the new secret. Setting DATA_ENCRYPTION_SECRET for the first time
counts as a change too: OLD_SECRET is then the JWT_SECRET. Running it twice does no harm.

For an institution that once set a passphrase (possible until December 2026):

    OLD_PASSPHRASE=... DATABASE_URL=... python scripts/reencrypt.py --institution horizon-univ
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.auth import load_local_dotenv  # noqa: E402
from backend.core import OmniSpaceStore  # noqa: E402
from backend.persistence import PersistenceManager  # noqa: E402
from backend.tenant_vault import ProtectedDataLockedError, TenantVaultEngine  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Wrap every institution's keys with the server's new secret.")
    parser.add_argument("--institution", help="with OLD_PASSPHRASE: the institution that set it")
    args = parser.parse_args()
    load_local_dotenv()
    old_secret, passphrase = os.getenv("OLD_SECRET", "").strip(), os.getenv("OLD_PASSPHRASE", "")
    if not (passphrase and args.institution) and not old_secret:
        parser.error("Set OLD_SECRET, or OLD_PASSPHRASE together with --institution.")

    persistence, store = PersistenceManager(), OmniSpaceStore()
    if not persistence.load_store(store):
        print("This database is empty.", file=sys.stderr)
        return 1
    failed = 0
    for tenant in [args.institution] if passphrase else sorted(store.tenant_vaults):
        try:
            with persistence.change(store, tenant):
                vault = TenantVaultEngine(store)
                if passphrase:
                    vault.move_old_vault(tenant, passphrase)
                    changed = True
                else:
                    changed = vault.change_secret(tenant, old_secret)
            print(f"{tenant}: {'done' if changed else 'already uses the present secret'}")
        except ProtectedDataLockedError:
            failed += 1
            print(f"{tenant}: cannot be opened with that {'passphrase' if passphrase else 'secret'}. Nothing was changed.", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
