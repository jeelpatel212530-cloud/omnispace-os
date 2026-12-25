#!/usr/bin/env python3
"""
OmniSpace Stage 6 — Single-Block Pilot Dry Run Kit Generator.

Zero external dependencies (Python stdlib only).
Validates server health, imports an .ics or .csv timetable, downloads the
printable block QR plaques HTML sheet + sample PNG, and generates a room-by-room
PWA Kiosk URL manifest ready for a 2-week real building pilot.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional


def _normalize_base_url(raw: str, scheme: str = "https") -> str:
    cleaned = raw.strip().rstrip("/")
    if "://" not in cleaned:
        if cleaned.startswith("127.0.0.1") or cleaned.startswith("localhost"):
            scheme = "http"
        cleaned = f"{scheme}://{cleaned}"
    return cleaned


def _http_request(
    url: str,
    method: str = "GET",
    json_body: Optional[Dict[str, Any]] = None,
    timeout: int = 25,
) -> bytes:
    data = None
    headers = {"Accept": "*/*"}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def generate_pilot_kit(
    base_url: str,
    tenant_id: str,
    building_id: str,
    out_dir: Path,
    role: str = "CENTRAL_ADMIN",
    ics_path: Optional[Path] = None,
    csv_path: Optional[Path] = None,
    first_day: Optional[str] = None,
    last_day: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    base = _normalize_base_url(base_url)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: Dict[str, Any] = {
        "base_url": base,
        "tenant_id": tenant_id,
        "building_id": building_id,
        "out_dir": str(out_dir),
        "dry_run": dry_run,
        "artifacts": [],
    }

    if dry_run:
        summary["planned_endpoints"] = [
            f"{base}/api/health",
            f"{base}/api/v1/state?tenant_id={urllib.parse.quote(tenant_id)}",
            f"{base}/api/v1/connectors/qr-plaques/sheet.html?tenant_id={urllib.parse.quote(tenant_id)}&building_id={urllib.parse.quote(building_id)}&role={urllib.parse.quote(role)}",
        ]
        if ics_path:
            summary["planned_endpoints"].append(f"{base}/api/v1/connectors/calendar/ics-import")
        if csv_path:
            summary["planned_endpoints"].append(f"{base}/api/v1/etl/sanitize-csv")
        return summary

    # 1. Health check
    health_raw = _http_request(f"{base}/api/health")
    health = json.loads(health_raw.decode("utf-8"))
    summary["health_status"] = health.get("status", "unknown")

    # 2. Fetch state and filter spaces for the target pilot building
    state_url = f"{base}/api/v1/state?tenant_id={urllib.parse.quote(tenant_id)}"
    state = json.loads(_http_request(state_url).decode("utf-8"))
    all_spaces: List[Dict[str, Any]] = state.get("spaces") or []
    pilot_spaces = [s for s in all_spaces if not building_id or s.get("building_id") == building_id]
    if not pilot_spaces:
        pilot_spaces = all_spaces
    summary["pilot_room_count"] = len(pilot_spaces)

    # 3. Optional ICS import
    if ics_path:
        ics_text = ics_path.read_text(encoding="utf-8")
        res = json.loads(
            _http_request(
                f"{base}/api/v1/connectors/calendar/ics-import",
                method="POST",
                json_body={
                    "tenant_id": tenant_id,
                    "role": role,
                    "ics_text": ics_text,
                    "source_label": f"pilot_kit:{ics_path.name}",
                    "default_priority": 50,
                },
            ).decode("utf-8")
        )
        summary["ics_import"] = {
            "file": str(ics_path),
            "imported_count": res["imported"],
            "left_out": res["unmapped_events"],
        }

    # 4. Optional CSV timetable import: weekly classes between two dates
    if csv_path:
        csv_text = csv_path.read_text(encoding="utf-8")
        res = json.loads(
            _http_request(
                f"{base}/api/v1/etl/sanitize-csv",
                method="POST",
                json_body={
                    "tenant_id": tenant_id, "csv_text": csv_text,
                    "first_day": first_day, "last_day": last_day, "apply": True,
                },
            ).decode("utf-8")
        )
        summary["csv_import"] = {
            "file": str(csv_path),
            "lines_read": res["rows_processed"],
            "classes_added": res["classes_to_add"],
            "problems": res["anomalies_flagged"],
        }

    # 5. Download printable QR plaques HTML sheet
    sheet_qs = urllib.parse.urlencode({
        "tenant_id": tenant_id,
        "building_id": building_id,
        "role": role,
    })
    sheet_html = _http_request(f"{base}/api/v1/connectors/qr-plaques/sheet.html?{sheet_qs}")
    sheet_file = out_dir / "qr_plaques_sheet.html"
    sheet_file.write_bytes(sheet_html)
    summary["artifacts"].append(str(sheet_file))

    # 6. Download sample PNG plaque for the first pilot room
    if pilot_spaces:
        first_id = pilot_spaces[0]["space_id"]
        png_qs = urllib.parse.urlencode({"tenant_id": tenant_id, "role": role})
        png_bytes = _http_request(f"{base}/api/v1/connectors/qr-plaque/{first_id}.png?{png_qs}")
        png_file = out_dir / f"sample_plaque_{first_id}.png"
        png_file.write_bytes(png_bytes)
        summary["artifacts"].append(str(png_file))

    # 7. Generate room-by-room PWA Kiosk URL manifest
    lines = [
        f"# OmniSpace Pilot Kiosk & QR Manifest ({tenant_id} / {building_id})",
        "",
        "| Room Code | Room Name | Space ID | Capacity | BMS Excluded | PWA Kiosk Path |",
        "|---|---|---|---|---|---|",
    ]
    for sp in pilot_spaces:
        sp_id = sp["space_id"]
        kiosk_path = f"{base}/kiosk/{tenant_id}/{sp_id}"
        bms_lock = "YES (Locked)" if sp.get("bms_exclusion_zone") else "No"
        lines.append(
            f"| {sp.get('code', '')} | {sp.get('name', '')} | `{sp_id}` | {sp.get('capacity', '')} | {bms_lock} | {kiosk_path} |"
        )
    manifest_file = out_dir / "kiosk_urls.md"
    manifest_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary["artifacts"].append(str(manifest_file))

    # 8. Save machine-readable summary
    summary_file = out_dir / "pilot_kit_summary.json"
    summary_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    summary["artifacts"].append(str(summary_file))
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a printable Single-Block Pilot Dry Run Kit for OmniSpace."
    )
    parser.add_argument(
        "--base-url",
        default="127.0.0.1:8000",
        help="OmniSpace host or URL (e.g. omnispace-os.onrender.com or 127.0.0.1:8000).",
    )
    parser.add_argument("--tenant-id", default="horizon-univ", help="Target tenant ID.")
    parser.add_argument("--building-id", default="bldg-east", help="Target pilot building ID.")
    parser.add_argument("--role", default="CENTRAL_ADMIN", help="Actor role header/query.")
    parser.add_argument("--ics", type=Path, default=None, help="Optional .ics timetable file to import.")
    parser.add_argument("--csv", type=Path, default=None, help="Optional .csv timetable file to import.")
    parser.add_argument("--first-day", default=None, help="First day of the CSV timetable, for example 2027-01-04.")
    parser.add_argument("--last-day", default=None, help="Last day of the CSV timetable, for example 2027-05-14.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("pilot_kit/output"),
        help="Directory to write printable plaques and kiosk URL manifest.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate arguments and print planned endpoints without making network calls.",
    )
    args = parser.parse_args(argv)

    try:
        result = generate_pilot_kit(
            base_url=args.base_url,
            tenant_id=args.tenant_id,
            building_id=args.building_id,
            out_dir=args.out_dir,
            role=args.role,
            ics_path=args.ics,
            csv_path=args.csv,
            first_day=args.first_day,
            last_day=args.last_day,
            dry_run=args.dry_run,
        )
        print(json.dumps(result, indent=2))
        return 0
    except urllib.error.URLError as exc:
        print(f"ERROR: Could not reach OmniSpace server: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
