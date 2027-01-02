#!/usr/bin/env python3
"""
OmniSpace Single-Source Build-Time Cache Versioning (Step 4).

Computes a deterministic build hash from frontend assets and injects the exact
same version hash across frontend/index.html, frontend/kiosk.html, frontend/sw.js,
and frontend/version.json so a kiosk never pairs an outdated frontend script with
a newer backend API.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"

HASHED_ASSETS = [
    "styles.css",
    "roles.js",
    "ui.js",
    "app.js",
    "rooms.js",
    "qr.js",
    "bookings.js",
    "allocation.js",
    "exams.js",
    "agent.js",
    "sources.js",
    "plan_view.js",
    "building_shapes.js",
    "building_furniture.js",
    "building_light.js",
    "building_fine.js",
    "building_looks.js",
    "building_surfaces.js",
    "building_sharp.js",
    "building_pictures.js",
    "building_walk.js",
    "building_live.js",
    "building_inside.js",
    "building_own.js",
    "building_3d.js",
    "building_rules.js",
    "building_play.js",
    "building_parts.js", "building_editor.js",
    "building_play.css",
    "places.js",
    "buildings.js",
    "building_plans.js",
    "campus_map.js",
    "architect.js",
    "architect_shapes.js",
    "architect_3d.js",
    "architect_pictures.js",
    "vendor/architect-three-0.188.0.min.js",
    "way.js",
    "foresight.js",
    "tasks.js",
    "parts.js",
    "festive.js",
    "festive_draw.js",
    "festive_edit.js",
    *sorted(f"festive/{p.name}" for p in (FRONTEND / "festive").iterdir()),
    "year.js",
    "attendance.js",
    "repairs.js",
    "visitors.js",
    "assistant.js",
    "computers.js",
    "branches.js",
    "world.json",
    "institution.js",
    "people.js",
    "platform.js",
    "platform_access.js",
    "advanced.js",
    "workspace_spatial.js",
    "vertical_and_upgrades.js",
    "voice_assistant.js",
    "kiosk.js",
    "kiosk.css",
]


def compute_asset_hash() -> str:
    h = hashlib.sha256()
    for name in HASHED_ASSETS:
        p = FRONTEND / name
        if p.exists():
            h.update(name.encode("utf-8"))
            h.update(b":")
            h.update(p.read_bytes())
            h.update(b"\n")
    return h.hexdigest()[:12]


def sync_version(check_only: bool = False) -> dict:
    version_hash = compute_asset_hash()
    cache_name = f"omnispace-shell-{version_hash}"
    targets = [FRONTEND / "index.html", FRONTEND / "kiosk.html", FRONTEND / "sw.js"]
    drift: list[str] = []

    for path in targets:
        original = path.read_text(encoding="utf-8")
        updated = re.sub(r"(\/static\/[A-Za-z0-9_.\-\/]+\.(?:js|css))\?v=[A-Za-z0-9_\-]+", rf"\1?v={version_hash}", original)
        if path.name == "sw.js":
            updated = re.sub(
                r'const CACHE_NAME = "omnispace-shell-[^"]+";',
                f'const CACHE_NAME = "{cache_name}";',
                updated,
            )
        if updated != original:
            drift.append(path.name)
            if not check_only:
                path.write_text(updated, encoding="utf-8")

    version_json_path = FRONTEND / "version.json"
    version_doc = json.dumps({"version": version_hash, "cache_name": cache_name}, indent=2) + "\n"
    if not version_json_path.exists() or version_json_path.read_text(encoding="utf-8") != version_doc:
        drift.append("version.json")
        if not check_only:
            version_json_path.write_text(version_doc, encoding="utf-8")

    return {
        "version": version_hash,
        "cache_name": cache_name,
        "check_only": check_only,
        "drifted_files": drift,
        "in_sync": len(drift) == 0,
    }


if __name__ == "__main__":
    check_mode = "--check" in sys.argv
    result = sync_version(check_only=check_mode)
    print(json.dumps(result))
    if check_mode and not result["in_sync"]:
        sys.exit(1)
