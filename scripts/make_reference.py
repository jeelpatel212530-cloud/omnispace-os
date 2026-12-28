#!/usr/bin/env python3
"""
Writes docs/api.md and docs/database.md from the code itself, so that they say what is really there.

    JWT_SECRET=... CONNECTOR_API_KEY=... ./.venv/bin/python scripts/make_reference.py
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def cell(text: str) -> str:
    return re.sub(r"\s+", " ", text).replace("|", "\\|").strip()


def api() -> str:
    from backend.main import app

    found = app.openapi()
    parts: Dict[str, List[str]] = defaultdict(list)
    for path, methods in sorted(found["paths"].items()):
        for method, about in methods.items():
            words = path.strip("/").split("/")
            part = (about.get("tags") or [next((w for w in words if w not in ("api", "v1")), "pages")])[0]
            said = (about.get("description") or "").split("\n\n")[0] or about.get("summary", "")
            parts[part or "pages"].append(f"| `{method.upper()}` | `{path}` | {cell(said)[:220]} |")
    lines = [
        "# Addresses of the server (API)", "",
        "Made by `scripts/make_reference.py` from the running app. The full description, with every field, is at `/openapi.json` of a server.", "",
        f"{sum(map(len, parts.values()))} operations in {len(parts)} parts.", "",
        "- **Signing in:** the browser gets a cookie after the sign-in. A program sends `Authorization: Bearer <token>`. Sensors send `X-Connector-Key`.",
        "- **Institution:** `{target_tenant_id}` is the id of the institution. Somebody else's gives `403`.",
        "- **Answers:** JSON. A refusal has a `detail` in plain words. `400` wrong input, `401` not signed in, `403` not allowed, `404` not there, `409` something changed meanwhile, `422` a field is wrong, `429` too many requests.",
        "- **Saving:** a request that ends with 400 or more has changed nothing.", "",
    ]
    for part in sorted(parts, key=str.lower):
        lines += [f"## {part[:1].upper()}{part[1:]}", "", "| | Address | What it does |", "|---|---|---|", *parts[part], ""]
    return "\n".join(lines)


def database() -> str:
    from backend.layout import LOGS

    source = (ROOT / "backend" / "layout.py").read_text().split("COLLECTIONS: Dict[str, Any] = {")[1].split("\n}\n")[0]
    rows = []
    for line in source.splitlines():
        hit = re.match(r'\s+"(\w+)": \w+\(.*?\),(?:\s*#\s*(.*))?$', line)
        if hit:
            rows.append(f"| `{hit[1]}` | {cell(hit[2] or '')} |")
    schema = (ROOT / "db" / "schema.sql").read_text()
    tables = []
    for hit in re.finditer(r"((?:^--[^\n]*\n)*)CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", schema, re.S | re.M):
        columns = [line.strip().split()[0] for line in hit[3].splitlines() if line.strip() and not re.match(r"\s*(PRIMARY|UNIQUE|FOREIGN|CHECK|CONSTRAINT|--)", line)]
        tables.append(f"| `{hit[2]}` | {cell(hit[1].replace('--', ''))} | {', '.join(columns)} |")
    return "\n".join([
        "# Database", "", "Made by `scripts/make_reference.py` from `db/schema.sql` and `backend/layout.py`.", "",
        "PostgreSQL in production, a SQLite file for trying things out. The app creates the tables at its start. In PostgreSQL row-level security lets a request see only the rows of its institution, "
        "so the app needs a role that is no superuser (README, *Storage, Encryption and Backups*).", "",
        "```mermaid", "flowchart LR", "  I[Institution] --> R[omnispace_records<br>one row for each thing]", "  I --> L[omnispace_logs<br>what happened]", "  I --> H[omnispace_occupancy_hours<br>sensor counts by the hour]",
        "  R -- over for a while --> A[omnispace_archive]", "  I --> V[omnispace_versions<br>a counter for each institution]", "```", "",
        "## Tables", "", "| Table | What for | Columns |", "|---|---|---|", *tables, "",
        "## Collections in `omnispace_records`", "", f"{len(rows)} collections. A new one needs no migration.", "", "| Collection | Where to read more |", "|---|---|", *rows, "",
        "## Logs in `omnispace_logs`", "", "| Log | Entries kept for each institution |", "|---|---|", *(f"| `{name}` | {log.keep:,} |" for name, log in LOGS.items()), "",
    ])


if __name__ == "__main__":
    for name, text in (("api", api()), ("database", database())):
        (ROOT / "docs" / f"{name}.md").write_text(text)
        print(f"docs/{name}.md: {len(text.splitlines())} lines")
