#!/usr/bin/env python3
"""Makes the settings of a new OmniSpace server in deploy/own-cloud/.env, with new random secrets that only this file holds."""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from typing import Dict

FILE = Path(__file__).resolve().parent.parent / "deploy" / "own-cloud" / ".env"
QUESTIONS = (
    ("OMNISPACE_DOMAIN", "Web address, for example omnispace.college.edu"),
    ("DATABASE_URL", "Address of the PostgreSQL database (postgresql://user:password@host/name?sslmode=require)"),
    ("ADMIN_EMAILS", "Google email of the first admin"),
    ("GOOGLE_CLIENT_ID", "Google client ID for signing in (empty: later)"),
    ("GOOGLE_CLIENT_SECRET", "Google client secret (empty: later)"),
)


def settings(answers: Dict[str, str]) -> Dict[str, str]:
    domain = answers["OMNISPACE_DOMAIN"].removeprefix("https://").strip("/")
    return {
        **answers, "OMNISPACE_DOMAIN": domain, "GOOGLE_REDIRECT_URI": f"https://{domain}/api/auth/callback", "OIDC_ISSUER": "https://accounts.google.com",
        **{name: secrets.token_urlsafe(48) for name in ("JWT_SECRET", "CONNECTOR_API_KEY", "DATA_ENCRYPTION_SECRET", "BACKUP_KEY")},
        "WEB_CONCURRENCY": "1",
    }


def main() -> int:
    if FILE.exists():
        print(f"{FILE} is already there. New secrets would lock you out of the data, so nothing was changed.")
        return 1
    answers = {name: input(f"{question}: ").strip() for name, question in QUESTIONS}
    if any("\n" in v or "'" in v for v in answers.values()) or not all(answers[n] for n in ("OMNISPACE_DOMAIN", "DATABASE_URL", "ADMIN_EMAILS")):
        print("The first three answers are needed, and none may hold a quotation mark. Nothing was saved.")
        return 1
    with open(os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.writelines(f"{name}='{value}'\n" for name, value in settings(answers).items())
    print(f"Saved in {FILE}. Copy it to a safe place: without it, nobody can open the data or a backup.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
