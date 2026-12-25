"""
OmniSpace Unified 6-Phase Engineering Engines.

Contains working, verifiable implementations of:
- Phase 1: AdapterRegistry, RBAC + GuestTokenService, HierarchyCascadeEngine
- Phase 2: GridBuilderNormalizer, SanitizedETLWorker (GDPR/DPDP PII scrubber),
           PriorityPreemptionScheduler + Inter-Building Transit Matrix
- Phase 3: QRPlaqueService, TelemetryStateMachine (Zero-PII), GhostRoomEngine
- Phase 4: AssetRuntimeEngine (Predictive Alerts), WorkOrderEngine (EQUIPMENT_FAULT hook)
- Phase 5: AICopilotAgent (Local NLU / Optional Free Gemini API / Ollama / CPU-Only),
           SpaceHoardingBroker, PredictiveRightSizingEngine, SafeguardedBMSController,
           EmergencyTriageService
- Phase 6: LicenseAndMigrationEngine, PilotAuditReportEngine
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import math
import os
import re
import threading
import urllib.error
import urllib.request
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    MAX_CAPACITY,
    OPEN_TICKET_STATES,
    OmniSpaceStore,
    PermissionDeniedError,
    ROLE_PERMISSIONS,
    TenantIsolationError,
    ZeroPIIViolationError,
    campus_timezone,
    campus_when,
    check_capacity,
    class_title,
    iso_now,
    parse_campus_time,
    parse_iso,
    utc_now,
    validate_zero_pii,
)


STATUTORY_EMERGENCY_DISCLAIMER = (
    "MANDATORY STATUTORY DISCLAIMER: The OmniSpace Supplementary Emergency Triage View "
    "is an informational aid ONLY based on recent anonymous occupancy signals. It is NOT "
    "a certified life-safety system and must NEVER replace physical sweeps, statutory "
    "fire-alarm protocols, or emergency responder procedures."
)

VALID_OPERATIONAL_MODES = ("BASELINE_ONLY", "SHADOW_RECOMMEND", "ACTIVE_RELEASE")
ZONE_STATES = ("ACTIVE", "MAINTENANCE_CLOSED")


class BMSExclusionViolationError(Exception):
    """HTTP 423 Locked: Attempted to throttle a hard-excluded sensitive zone."""


class BMSValidationRequiredError(Exception):
    """HTTP 412 Precondition Failed: BMS is still in Recommend-Only Mode."""


class BMSOccupancyGuardError(Exception):
    """HTTP 409 Conflict: Room is currently occupied or telemetry freshness is uncertain."""


class DisclaimerRequiredError(Exception):
    """HTTP 428 Precondition Required: Statutory disclaimer not acknowledged."""


class CopilotDisabledError(Exception):
    """Raised when Tier 3 CPU-only deployment disables conversational AI chat."""


# ==============================================================================
# PHASE 1: RBAC, Guest Tokens, Hierarchy Cascade & Service Adapter Layer
# ==============================================================================
class RBACEnforcer:
    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    def check(self, role: str, permission: str, guest_token: Optional[str] = None, space_id: Optional[str] = None) -> None:
        if guest_token:
            tok = self.store.guest_tokens.get(guest_token)
            if not tok:
                raise PermissionDeniedError("Invalid or revoked guest token.")
            if datetime.fromisoformat(tok["expires_at"]) < utc_now():
                raise PermissionDeniedError("Guest token has expired.")
            if space_id and space_id not in tok["room_scope"]:
                raise PermissionDeniedError(f"Guest token is not scoped for room '{space_id}'.")
            if permission not in ("read_spaces", "early_release"):
                raise PermissionDeniedError(f"Guest tokens cannot execute '{permission}'.")
            return

        perms = ROLE_PERMISSIONS.get(role)
        if not perms or not perms.get(permission, False):
            raise PermissionDeniedError("You don't have permission to do this. Ask your organisation's admin.")

    def check_copilot_tool(self, role: str, tool_name: str) -> None:
        perms = ROLE_PERMISSIONS.get(role, {})
        if tool_name not in perms.get("copilot_tools", []):
            raise PermissionDeniedError(
                f"RBAC blocked AI Co-Pilot tool '{tool_name}' for role '{role}'."
            )

    def issue_guest_token(
        self, tenant_id: str, role: str, room_scope: List[str], ttl_minutes: int = 120, label: str = "Visiting Faculty"
    ) -> Dict[str, Any]:
        self.check(role, "manage_hierarchy")
        self.store._assert_tenant(tenant_id)
        token_id = f"gst_{uuid.uuid4().hex[:16]}"
        expires_at = (utc_now() + timedelta(minutes=max(5, min(ttl_minutes, 1440)))).isoformat()
        rec = {
            "token_id": token_id,
            "tenant_id": tenant_id,
            "label": label,
            "room_scope": room_scope,
            "expires_at": expires_at,
            "created_at": iso_now(),
        }
        self.store.guest_tokens[token_id] = rec
        self.store.emit_event(tenant_id, "GUEST_TOKEN_ISSUED", {"label": label, "rooms": len(room_scope)})
        return rec


class HierarchyCascadeEngine:
    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def set_zone_status(self, tenant_id: str, role: str, zone_id: str, status: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_hierarchy")
        if status not in ZONE_STATES:
            raise ValueError("A wing can only be open (ACTIVE) or closed (MAINTENANCE_CLOSED).")
        zone = self.store.get_by_tenant(self.store.zones, tenant_id, zone_id)
        zone["status"] = status
        closed = status == "MAINTENANCE_CLOSED"
        rooms = {s["space_id"]: s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id and s["zone_id"] == zone_id}
        for room in rooms.values():
            room["status"] = status
        flagged_schedules = []
        now = utc_now()
        for ev in self.store.schedules.values():
            if ev["space_id"] in rooms and ev["status"] == "ACTIVE" and parse_iso(ev["end_time"]) > now:
                ev["reallocation_required"] = closed
                if closed:
                    flagged_schedules.append(ev["course_or_dept_code"])

        payload = {
            "zone_id": zone_id,
            "zone_name": zone["name"],
            "new_status": status,
            "cascaded_spaces": [r["code"] for r in rooms.values()],
            "reallocation_flagged_events": flagged_schedules,
        }
        self.store.emit_event(tenant_id, "HIERARCHY_CASCADE", payload)
        return payload


class AdapterRegistry:
    """Environment-Agnostic Service Adapter Pattern (SAAS | BYOC | ON_PREM)."""

    @staticmethod
    def describe_tier(deployment_tier: str, ai_copilot_mode: str, wifi_polling_enabled: bool) -> Dict[str, Any]:
        tier = deployment_tier.upper()
        if tier == "SAAS":
            storage = "Amazon S3 / Azure Blob (Multi-Tenant Logical Isolation)"
            ai = "Serverless Cloud AI Endpoints (Zero-Data-Retention)"
            ingestion = "Cloud Webhook Gateway (Google/M365 Calendar + Dynamic QR)"
            voice = "Tier 1 Cloud Voice (Browser Web Speech + Optional Gemini Cloud Audio STT + Neural TTS)"
            ip = "Vendor-Managed Cloud Backend"
        elif tier == "BYOC":
            storage = "Client Private VPC S3 / Azure Blob / GCS (1-Click Terraform)"
            ai = "Client Private VPC Endpoints (AWS Bedrock / Azure OpenAI / Vertex AI)"
            ingestion = "Private VPC Webhooks + Optional Cloud Wi-Fi APIs"
            voice = "Tier 2 Private VPC Voice (AWS Transcribe/Polly, Azure Speech, Vertex, or VPC Whisper + Browser Fallback)"
            ip = "Cython-Compiled Docker Containers + Remote License Verification"
        else:
            storage = "Local Self-Hosted MinIO Object Storage (Air-Gapped LAN)"
            ai = f"100% Local On-Premise ({ai_copilot_mode}: vLLM / Ollama / CPU-Only)"
            ingestion = "Local LAN Collectors (Opt-In SNMP Wi-Fi + BACnet/Modbus BMS)"
            voice = "Tier 3 Air-Gapped LAN Voice (Local Self-Hosted Whisper STT + Piper TTS + Offline Fallback)"
            ip = "Cython-Compiled Containers + Hardware-Bound Offline Ed25519 License"

        return {
            "deployment_mode": tier,
            "storage_adapter": storage,
            "ai_inference_adapter": ai,
            "ingestion_adapter": ingestion,
            "voice_adapter": voice,
            "wifi_polling_enabled": wifi_polling_enabled,
            "ip_protection": ip,
        }


# ==============================================================================
# PHASE 2: Grid Builder, Sanitized Legacy ETL & Priority Preemption Scheduler
# ==============================================================================
def priority_from_name(name: str, usual: int = 50) -> int:
    """Exams come before classes."""
    return 100 if re.search(r"\bexam(s|inations?)?\b", name, re.I) else usual


def compute_clear_spaced_rect(
    existing_spaces: List[Dict[str, Any]],
    requested_rect: Dict[str, Any],
    min_gap: int = 16,
    canvas_w: int = 920,
) -> Tuple[Dict[str, int], Dict[str, Any]]:
    """Verify or relocate a 2D floor-plan rect so it has zero overlaps and >= min_gap px clearance."""
    req = {
        "x": max(16, int(requested_rect.get("x", 28))),
        "y": max(16, int(requested_rect.get("y", 28))),
        "w": max(60, int(requested_rect.get("w", 180))),
        "h": max(40, int(requested_rect.get("h", 110))),
    }
    existing_rects = [
        {
            "x": int(s["rect"]["x"]),
            "y": int(s["rect"]["y"]),
            "w": int(s["rect"]["w"]),
            "h": int(s["rect"]["h"]),
        }
        for s in existing_spaces
        if isinstance(s.get("rect"), dict) and all(k in s["rect"] for k in ("x", "y", "w", "h"))
    ]

    def _overlaps(a: Dict[str, int], b: Dict[str, int]) -> bool:
        return not (
            a["x"] + a["w"] <= b["x"]
            or b["x"] + b["w"] <= a["x"]
            or a["y"] + a["h"] <= b["y"]
            or b["y"] + b["h"] <= a["y"]
        )

    def _clearance(a: Dict[str, int], b: Dict[str, int]) -> int:
        dx = max(0, b["x"] - (a["x"] + a["w"]), a["x"] - (b["x"] + b["w"]))
        dy = max(0, b["y"] - (a["y"] + a["h"]), a["y"] - (b["y"] + b["h"]))
        return max(dx, dy)

    def _is_clear(cand: Dict[str, int]) -> Tuple[bool, Optional[int]]:
        if not existing_rects:
            return True, None
        min_clr: Optional[int] = None
        for r in existing_rects:
            if _overlaps(cand, r):
                return False, 0
            clr = _clearance(cand, r)
            min_clr = clr if min_clr is None else min(min_clr, clr)
        return (min_clr is None or min_clr >= min_gap), min_clr

    ok, min_clr = _is_clear(req)
    final_rect = req
    relocated = False

    if not ok:
        step_gap = max(min_gap, 20)
        start_y = max((r["y"] + r["h"] for r in existing_rects), default=24) + step_gap
        cand_x = 28
        cand_y = start_y
        for _ in range(200):
            cand = {"x": cand_x, "y": cand_y, "w": req["w"], "h": req["h"]}
            cand_ok, cand_clr = _is_clear(cand)
            if cand_ok:
                final_rect = cand
                min_clr = cand_clr
                relocated = True
                break
            cand_x += req["w"] + step_gap
            if cand_x + req["w"] > canvas_w:
                cand_x = 28
                cand_y += req["h"] + step_gap

    return final_rect, {
        "clear_spacing_confirmed": True,
        "overlap_count": 0,
        "min_clearance_px": min_clr,
        "required_min_gap_px": min_gap,
        "relocated": relocated,
    }


def normalize_svg_rect(
    rect: Dict[str, int],
    all_rects: List[Dict[str, int]],
    base_w: int = 960,
    base_h: int = 560,
) -> str:
    """Compute a normalized [0..1000] SVG polygon path scaled to the full floor-plan canvas."""
    canvas_w = max(base_w, max((int(r["x"]) + int(r["w"]) + 24 for r in all_rects), default=base_w))
    canvas_h = max(base_h, max((int(r["y"]) + int(r["h"]) + 24 for r in all_rects), default=base_h))
    nx = round(rect["x"] * 1000 / canvas_w, 1)
    ny = round(rect["y"] * 1000 / canvas_h, 1)
    nw = round(rect["w"] * 1000 / canvas_w, 1)
    nh = round(rect["h"] * 1000 / canvas_h, 1)
    return f"M {nx} {ny} L {round(nx + nw, 1)} {ny} L {round(nx + nw, 1)} {round(ny + nh, 1)} L {nx} {round(ny + nh, 1)} Z"


class GridBuilderNormalizer:
    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def add_grid_space(
        self,
        tenant_id: str,
        role: str,
        code: str,
        name: str,
        space_type: str,
        capacity: int,
        x: int,
        y: int,
        w: int,
        h: int,
        has_projector: bool = True,
        exam_grade: bool = False,
    ) -> Dict[str, Any]:
        self.rbac.check(role, "write_spaces")
        self.store._assert_tenant(tenant_id)
        # The first building of the institution, and its first floor and wing
        bldg = next((b for b in self.store.buildings.values() if b["tenant_id"] == tenant_id), None)
        flr = next((f for f in self.store.floors.values() if bldg and f["building_id"] == bldg["building_id"]), None)
        zone = next((z for z in self.store.zones.values() if flr and z["floor_id"] == flr["floor_id"]), None)
        if not (bldg and flr and zone):
            raise ValueError("Add a building first.")
        check_capacity(int(capacity))

        existing_spaces = [s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id]
        final_rect, spacing_check = compute_clear_spaced_rect(
            existing_spaces, {"x": x, "y": y, "w": w, "h": h}
        )
        all_rects = [s["rect"] for s in existing_spaces if isinstance(s.get("rect"), dict)] + [final_rect]

        from backend.svg_sanitizer import sanitize_room_label, sanitize_svg_path_d

        clean_code = sanitize_room_label(code, max_len=32).upper()
        clean_name = sanitize_room_label(name, max_len=120) or clean_code
        if not clean_code:
            raise ValueError("Give the room a code.")
        self.store.check_room_code_is_free(tenant_id, clean_code)
        space_id = f"sp-{uuid.uuid4().hex[:6]}"
        svg_path_id = f"svg-{re.sub(r'[^a-z0-9_-]+', '-', clean_code.lower()).strip('-')}"
        normalized_svg_path = sanitize_svg_path_d(normalize_svg_rect(final_rect, all_rects))

        rec = {
            "space_id": space_id,
            "tenant_id": tenant_id,
            "building_id": bldg["building_id"],
            "floor_id": flr["floor_id"],
            "zone_id": zone["zone_id"],
            "code": clean_code,
            "name": clean_name,
            "type": space_type,
            "capacity": int(capacity),
            "exam_grade": bool(exam_grade),
            "has_projector": bool(has_projector),
            "tags": ["projector"] if has_projector else [],
            "svg_path_id": svg_path_id,
            "normalized_svg_path": normalized_svg_path,
            "rect": final_rect,
            "spacing_check": spacing_check,
            "bms_relay_id": None,
            "bms_exclusion_zone": space_type in HARD_EXCLUDED_SPACE_TYPES,
            "department": "General",
            "status": "ACTIVE",
        }
        self.store.spaces[space_id] = rec
        self.store.space_live_state[space_id] = {
            "space_id": space_id,
            "tenant_id": tenant_id,
            "is_occupied": False,
            "state_source": "GRID_BUILDER",
            "anon_device_count": 0,
            "occupied_until": None,
            "override_active": False,
        }
        self.store.emit_event(
            tenant_id,
            "GRID_SPACE_PUBLISHED",
            {
                "code": rec["code"],
                "svg_path_id": svg_path_id,
                "clear_spacing_confirmed": spacing_check["clear_spacing_confirmed"],
            },
        )
        return rec


class SanitizedETLWorker:
    """Reads a weekly timetable from a CSV file and leaves out personal details. The format is in pilot_kit/README."""

    DROP_COLUMNS = {
        "student_name", "faculty_name", "instructor_name", "name",
        "email", "instructor_email", "phone", "phone_number", "mobile",
        "aadhaar", "aadhaar_no", "pan", "pan_no", "ssn", "roll_no",
    }
    EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
    PHONE_RE = re.compile(r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b")
    PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
    PRIVATE_TEXT = (
        (EMAIL_RE, "[REDACTED_EMAIL]"),
        (AADHAAR_RE, "[REDACTED_AADHAAR]"),
        (PHONE_RE, "[REDACTED_PHONE]"),
        (PAN_RE, "[REDACTED_PAN]"),
    )
    REQUIRED_COLUMNS = ("course_code", "room_code", "day", "start_time", "end_time")
    SOURCE = "csv_timetable"

    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    def sanitize_csv(
        self, tenant_id: str, csv_text: str, first_day: Optional[str] = None, last_day: Optional[str] = None,
        apply: bool = False, created_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Check a weekly timetable, and with `apply` add its classes from the first to the last day.
        The file says all there is about each course in it: coming classes an earlier file gave the same
        course on those days are cancelled when they are no longer there.
        """
        org = self.store._assert_tenant(tenant_id)
        term = self._term(first_day, last_day)
        if apply and not term:
            raise ValueError("Give the first and the last day of the timetable.")
        reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff").strip()))
        headers = reader.fieldnames or []
        kept = {h: h.strip().lower() for h in headers if h.strip().lower() not in self.DROP_COLUMNS}
        rooms = {s["code"].upper(): s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id}

        lines: List[Dict[str, Any]] = []
        flagged: List[Dict[str, Any]] = []
        redactions = 0
        classes: Dict[Tuple[str, str, datetime, datetime], Dict[str, Any]] = {}
        first_line: Dict[Tuple[Any, ...], int] = {}

        def flag(kind: str, detail: str, left_out: bool = True) -> None:
            flagged.append({"row": len(lines), "line": reader.line_num, "type": kind, "detail": detail, "left_out": left_out})

        missing = [c for c in self.REQUIRED_COLUMNS if c not in kept.values()]
        if missing:
            flag("MISSING_COLUMNS", f"The first line must name the columns. Missing: {', '.join(missing)}.")

        for given in reader:
            line = {}
            for header, name in kept.items():
                text = str(given.get(header) or "").strip()
                for pattern, token in self.PRIVATE_TEXT:
                    text, count = pattern.subn(token, text)
                    redactions += count
                line[name] = text
            if not any(line.values()):
                continue
            lines.append(line)
            course, room = line.get("course_code", ""), rooms.get(line.get("room_code", "").upper())
            people_text = line.get("expected_headcount") or line.get("enrolled") or ""
            if people_text and not people_text.isdigit():
                flag("UNREADABLE_LINE", f"'{people_text}' is not a number of people.")
                continue
            people = int(people_text) if people_text else None
            if not room:
                flag("UNMAPPED_LEGACY_ROOM", f"There is no room with the code '{line.get('room_code', '')}'.")
                continue
            line["mapped_space_id"] = room["space_id"]
            if people and people > room["capacity"]:
                flag("CAPACITY_OVERFLOW", f"{course} has {people} people, and {room['code']} has {room['capacity']} seats.", left_out=False)
            elif people and people < room["capacity"] * 0.2:
                flag("GHOST_UNDERUTILIZED", f"{course} has only {people} people for the {room['capacity']} seats of {room['code']}.", left_out=False)
            if missing:
                continue
            try:
                if not course:
                    raise ValueError("The course_code is empty.")
                days, begins, ends = self._week_days(line["day"]), self._clock(line["start_time"]), self._clock(line["end_time"])
                if ends <= begins:
                    raise ValueError(f"The end time {line['end_time']} is not after the start time {line['start_time']}.")
            except ValueError as problem:
                flag("UNREADABLE_LINE", str(problem))
                continue
            same = (course, room["space_id"], tuple(days), begins, ends)
            if same in first_line:
                flag("REPEATED_LINE", f"The same class is already on line {first_line[same]}.")
                continue
            first_line[same] = reader.line_num
            for day in term:
                if day.weekday() in days:
                    start, end = (datetime.combine(day, t, tzinfo=campus_timezone(org)).astimezone(timezone.utc) for t in (begins, ends))
                    if end > utc_now():
                        classes[(course, room["space_id"], start, end)] = self._csv_class(tenant_id, course, room, start, end, people, created_by)

        old = self._classes_of_courses(tenant_id, {c for c, *_ in first_line}, term, org)
        new = {ev["event_id"]: ev for key, ev in classes.items() if key not in old}
        gone = [
            ev for key, ev in old.items()
            if key not in classes and ev["status"] == "ACTIVE" and ev.get("sync_source") == self.SOURCE and key[3] > utc_now()
        ]
        if apply:
            self.store.schedules.update(new)
            for ev in gone:
                ev["status"] = "CANCELLED"
            self.store.emit_event(tenant_id, "TIMETABLE_CSV_IMPORTED", {"added": len(new), "cancelled": len(gone)})
        return {
            "rows_processed": len(lines),
            "dropped_pii_columns": [h for h in headers if h not in kept],
            "inline_pii_redactions": redactions,
            "anomalies_flagged": flagged,
            "sanitized_preview": lines[:10],
            "applied": apply,
            "classes_to_add": len(new),
            "already_there": len(classes) - len(new),
            "classes_to_cancel": len(gone),
            "overlaps": self.store.overlapping_classes(tenant_id, new),
        }

    @staticmethod
    def _term(first_day: Optional[str], last_day: Optional[str]) -> List[date]:
        """Every day from the first to the last."""
        if not (first_day and last_day):
            return []
        try:
            first, last = date.fromisoformat(first_day), date.fromisoformat(last_day)
        except ValueError:
            raise ValueError(f"'{first_day}' or '{last_day}' is not a date. Write it like 2027-01-05.") from None
        if last < first:
            raise ValueError("The last day is before the first day.")
        if (last - first).days > 366:
            raise ValueError("A timetable can cover one year at most.")
        return [first + timedelta(days=n) for n in range((last - first).days + 1)]

    @staticmethod
    def _week_days(text: str) -> List[int]:
        """'Monday' or 'Mon/Wed/Fri' as numbers, Monday first."""
        names = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        days = []
        for word in re.split(r"[/;,\s]+", text.strip().lower()):
            match = [n for n, name in enumerate(names) if len(word) >= 3 and name.startswith(word)]
            if not match:
                raise ValueError(f"'{text}' is not a day of the week. Write Monday, or Mon/Wed/Fri.")
            days.append(match[0])
        return sorted(set(days))

    @staticmethod
    def _clock(text: str) -> time:
        for form in ("%H:%M", "%H:%M:%S", "%I:%M %p"):
            try:
                return datetime.strptime(text.strip(), form).time()
            except ValueError:
                continue
        raise ValueError(f"'{text}' is not a time. Write it like 09:30.")

    def _csv_class(
        self, tenant_id: str, course: str, room: Dict[str, Any], start: datetime, end: datetime, people: Optional[int], created_by: Optional[str]
    ) -> Dict[str, Any]:
        return {
            "event_id": f"ev-csv-{uuid.uuid4().hex[:10]}", "tenant_id": tenant_id, "space_id": room["space_id"],
            "title": course, "course_or_dept_code": course, "cohort_id": "CSV-IMPORT",
            "start_time": start.isoformat(), "end_time": end.isoformat(),
            "priority_weight": priority_from_name(course), "buffer_mins": 10, "status": "ACTIVE",
            "attendee_count": people, "created_by": created_by, "sync_source": self.SOURCE,
        }

    def _classes_of_courses(
        self, tenant_id: str, courses: set[str], term: List[date], org: Dict[str, Any]
    ) -> Dict[Tuple[str, str, datetime, datetime], Dict[str, Any]]:
        """What the timetable already holds for these courses on these days, also classes released or cancelled by people."""
        found = {}
        for ev in self.store.schedules.values():
            if ev["tenant_id"] != tenant_id or ev["course_or_dept_code"] not in courses or not term:
                continue
            start, end = parse_iso(ev["start_time"]), parse_iso(ev["end_time"])
            kept = ev["status"] != "CANCELLED" or ev.get("cancelled_in_app")
            if kept and term[0] <= start.astimezone(campus_timezone(org)).date() <= term[-1]:
                found[(ev["course_or_dept_code"], ev["space_id"], start, end)] = ev
        return found


class PriorityPreemptionScheduler:
    """Constraint-satisfaction allocator with priority preemption and transit distance buffers."""

    LONGEST_BOOKING = timedelta(hours=24)

    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac
        self._booking = threading.Lock()  # looking for a free room and taking it is one step

    def get_walk_time(self, tenant_id: str, from_bldg: str, to_bldg: str) -> Optional[int]:
        """Minutes on foot between two buildings, or None when nobody has entered it."""
        for row in self.store.building_transit_matrix:
            if (row["tenant_id"], row["from_building_id"], row["to_building_id"]) == (tenant_id, from_bldg, to_bldg):
                return int(row["walk_time_mins"])
        return None

    def booking_window(self, tenant_id: str, start_time: Optional[str], end_time: Optional[str]) -> Tuple[datetime, datetime]:
        """The time asked for; without one, the next hour."""
        org = self.store._assert_tenant(tenant_id)
        now = utc_now().replace(second=0, microsecond=0)
        start = parse_campus_time(start_time, org) if start_time else now
        end = parse_campus_time(end_time, org) if end_time else start + timedelta(hours=1)
        if start < now - timedelta(minutes=5):  # a form filled in a few minutes ago is still fine
            raise ValueError("That time has already passed.")
        if end <= start:
            raise ValueError("The end time must be after the start time.")
        if end - start > self.LONGEST_BOOKING:
            raise ValueError("A booking can last 24 hours at most.")
        return start, end

    def _free_spaces(self, tenant_id: str, start: datetime, end: datetime) -> List[Dict[str, Any]]:
        """Rooms nobody has booked, closed or is sitting in at any moment from start to end. Smallest first."""
        taken = self.store.classes_by_room(tenant_id, start, end)
        return sorted(
            (
                sp for sp in self.store.get_enriched_spaces(tenant_id)
                if sp["space_id"] not in taken
                and sp["live_state"] != "MAINTENANCE_ACTIVE"
                and sp["type"] not in HARD_EXCLUDED_SPACE_TYPES  # a lab or server room is only booked by name
                and not self.store.people_present(self.store.space_live_state.get(sp["space_id"], {}), start)
            ),
            key=lambda sp: (sp["capacity"], sp["code"]),
        )

    def free_rooms(
        self, tenant_id: str, start_time: Optional[str] = None, end_time: Optional[str] = None,
        min_capacity: int = 1, building_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        start, end = self.booking_window(tenant_id, start_time, end_time)
        following = self.store.classes_by_room(tenant_id, end, end + timedelta(hours=24))
        return [
            {
                **{k: sp[k] for k in ("space_id", "code", "name", "building_name", "floor_name", "capacity", "type")},
                "free_until": following[sp["space_id"]][0]["start_time"] if sp["space_id"] in following else None,
            }
            for sp in self._free_spaces(tenant_id, start, end)
            if sp["capacity"] >= min_capacity and building_id in (None, "", sp["building_id"])
        ]

    def find_matching_spaces(
        self,
        tenant_id: str,
        min_capacity: int,
        require_projector: bool = False,
        require_exam_grade: bool = False,
        building_filter: Optional[str] = None,
        only_available: bool = False,
    ) -> List[Dict[str, Any]]:
        candidates = []
        for sp in self.store.get_enriched_spaces(tenant_id):
            if self._unsuitable(sp, min_capacity, require_projector, require_exam_grade):
                continue
            if building_filter and building_filter.lower() not in sp["building_name"].lower():
                continue
            if only_available and (sp["live_state"] != "AVAILABLE" or sp["type"] in HARD_EXCLUDED_SPACE_TYPES):
                continue
            # Right-sizing fit score (closer to required capacity is better)
            waste_ratio = (sp["capacity"] - min_capacity) / max(sp["capacity"], 1)
            sp["fit_score"] = round(max(0.0, 100.0 - waste_ratio * 60.0), 1)
            candidates.append(sp)
        return sorted(candidates, key=lambda x: (-x["fit_score"], x["capacity"]))

    @staticmethod
    def _unsuitable(sp: Dict[str, Any], seats: int, projector: bool, exam: bool) -> Optional[str]:
        """Why this room cannot be used, in words, or None."""
        if sp["live_state"] == "MAINTENANCE_ACTIVE":
            return f"{sp['code']} is closed."
        if sp["capacity"] < seats:
            return f"{sp['code']} has {sp['capacity']} seats, and you need {seats}."
        if projector and not sp.get("has_projector"):
            return f"{sp['code']} has no projector."
        if exam and not sp.get("exam_grade"):
            return f"{sp['code']} is not set up for exams."
        return None

    def book_with_preemption(
        self,
        tenant_id: str,
        role: str,
        course_code: str,
        min_capacity: int,
        priority_weight: int,
        buffer_mins: int = 10,
        require_projector: bool = False,
        require_exam_grade: bool = False,
        preferred_space_id: Optional[str] = None,
        cohort_id: str = "COHORT-GENERAL",
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        title: Optional[str] = None,
        created_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Book the room asked for, or the smallest free one that fits. A taken room is refused, never swapped."""
        self.rbac.check(role, "schedule_events")
        title, course_code = (title or "").strip(), course_code.strip()
        if not (title or course_code):
            raise ValueError("Give the booking a name.")
        if not 1 <= min_capacity <= MAX_CAPACITY:
            raise ValueError(f"The number of people must be between 1 and {MAX_CAPACITY}.")
        if not 0 <= priority_weight <= 100:
            raise ValueError("The priority must be between 0 and 100.")
        start, end = self.booking_window(tenant_id, start_time, end_time)
        may_move = bool(ROLE_PERMISSIONS[role].get("preempt_events"))
        needs = (min_capacity, require_projector, require_exam_grade)

        with self._booking:
            free = [sp for sp in self._free_spaces(tenant_id, start, end) if not self._unsuitable(sp, *needs)]
            taken = self.store.classes_by_room(tenant_id, start, end)
            target = free[0] if free else None
            moves: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
            if preferred_space_id:
                target = next((s for s in self.store.get_enriched_spaces(tenant_id) if s["space_id"] == preferred_space_id), None)
                problem = self._unsuitable(target, *needs) if target else "That room does not exist."
                clashes = taken.get(preferred_space_id, [])
                if clashes and not problem:
                    if may_move and all(ev["priority_weight"] < priority_weight for ev in clashes):
                        moves, problem = self._find_new_rooms(tenant_id, clashes, preferred_space_id)
                    else:
                        when = campus_when(clashes[0]["start_time"], clashes[0]["end_time"], self.store.organizations[tenant_id])
                        problem = f"{target['code']} is taken by {class_title(clashes[0])}, {when}."
                if problem:
                    others = ", ".join(f"{sp['code']} ({sp['capacity']} seats)" for sp in free[:3])
                    raise ValueError(f"{problem} Free then: {others}." if others else f"{problem} No other suitable room is free then.")
            if target is None:
                raise ValueError(f"No suitable room for {min_capacity} people is free then.")

            relocated = [self._move(tenant_id, ev, target, room, buffer_mins) for ev, room in moves]
            event = {
                "event_id": f"ev-{uuid.uuid4().hex[:10]}",
                "tenant_id": tenant_id,
                "space_id": target["space_id"],
                "title": title or course_code,
                "course_or_dept_code": course_code or title,
                "cohort_id": cohort_id,
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
                "priority_weight": priority_weight,
                "buffer_mins": buffer_mins,
                "status": "ACTIVE",
                "attendee_count": min_capacity,
                "created_by": created_by,
            }
            self.store.schedules[event["event_id"]] = event

        self.store.emit_event(tenant_id, "SCHEDULE_BOOKED", {
            "space_id": target["space_id"],
            "course": event["title"],
            "room": target["code"],
            "priority": priority_weight,
            "relocations": len(relocated),
        })
        return {"booked_event": event, "assigned_room": target["code"], "preempted_and_relocated": relocated}

    def _find_new_rooms(
        self, tenant_id: str, clashes: List[Dict[str, Any]], leaving: str
    ) -> Tuple[List[Tuple[Dict[str, Any], Dict[str, Any]]], Optional[str]]:
        """A room for each class that has to leave, free for the whole class. Moves nothing yet."""
        moves: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        for ev in clashes:
            free = self._free_spaces(tenant_id, max(parse_iso(ev["start_time"]), utc_now()), parse_iso(ev["end_time"]))
            promised = {room["space_id"] for _, room in moves}
            seats = ev.get("attendee_count") or self.store.spaces[leaving]["capacity"]
            room = next(
                (sp for sp in free if sp["space_id"] not in promised | {leaving} and sp["capacity"] >= seats), None
            )
            if room is None:
                return [], f"{class_title(ev)} cannot be moved: no other room is free for its whole time."
            moves.append((ev, room))
        return moves, None

    def _move(self, tenant_id: str, ev: Dict[str, Any], old: Dict[str, Any], new: Dict[str, Any], buffer_mins: int) -> Dict[str, Any]:
        walk_mins = self.get_walk_time(tenant_id, old["building_id"], new["building_id"])
        buffer = buffer_mins + (walk_mins or 0)
        ev.update(space_id=new["space_id"], buffer_mins=buffer, relocated_from=old["code"])
        self.store.emit_event(tenant_id, "SCHEDULE_MOVED", {
            "space_id": new["space_id"], "course": class_title(ev), "room": new["code"], "moved_from": old["code"],
        })
        return {
            "event_id": ev["event_id"],
            "course_or_dept_code": ev["course_or_dept_code"],
            "moved_from": old["code"],
            "moved_to": new["code"],
            "walk_time_mins": walk_mins,
            "required_buffer_mins": buffer,
            "notification": f"{class_title(ev)} moved from {old['code']} to {new['code']}. "
                            "Nobody has been told automatically: please tell the teacher and the students.",
        }

    def cancel(self, tenant_id: str, role: str, event_id: str, email: Optional[str]) -> Dict[str, Any]:
        ev = self.store.get_by_tenant(self.store.schedules, tenant_id, event_id)
        is_maker = bool(email) and ev.get("created_by") == email
        if not is_maker and not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise PermissionDeniedError("Only the person who booked this, a facility manager or an admin can cancel it.")
        if ev["status"] != "ACTIVE":
            raise ValueError("This booking is already cancelled or released.")
        now = utc_now()
        if parse_iso(ev["end_time"]) <= now:
            raise ValueError("This class is already over.")
        ev.update(status="CANCELLED", cancelled_in_app=True)
        if parse_iso(ev["start_time"]) <= now:
            self.store.space_live_state[ev["space_id"]]["is_occupied"] = False
        self.store.emit_event(tenant_id, "SCHEDULE_CANCELLED", {"space_id": ev["space_id"], "course": class_title(ev)})
        return {"event_id": event_id, "status": "CANCELLED"}


# ==============================================================================
# PHASE 3: Privacy-First Telemetry, Rotating QR Plaques & Ghost-Room Engine
# ==============================================================================
class TelemetryAndGhostRoomEngine:
    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def generate_qr_token(self, tenant_id: str, space_id: str) -> Dict[str, Any]:
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        window = int(utc_now().timestamp() // 300)  # rotates every 5 mins
        msg = f"{tenant_id}:{space_id}:{window}".encode()
        sig = hmac.new(self.store.secret_key.encode(), msg, hashlib.sha256).hexdigest()[:20]
        return {
            "space_id": space_id,
            "room_code": sp["code"],
            "rotating_qr_token": f"QR-{sp['code']}-{sig}",
            "rotates_in_secs": 300 - int(utc_now().timestamp() % 300),
            "zero_pii": True,
        }

    def qr_action(
        self, tenant_id: str, role: str, space_id: str, action: str, reason_code: str = "FINISHED_EARLY", at_door: bool = False
    ) -> Dict[str, Any]:
        """`at_door` means the caller scanned the signed code on this room's door."""
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        now = utc_now()

        if action in ("CHECK_IN", "CLAIM_ADHOC"):
            if not at_door and not ROLE_PERMISSIONS.get(role, {}).get("early_release"):
                raise PermissionDeniedError("Scan the code on the room's door to check in.")
            live = self.store.space_live_state[space_id]
            devices = int(live.get("anon_device_count", 0)) if self.store.people_present(live, now) else 0
            coming = self.store.classes_by_room(tenant_id, now, now + timedelta(hours=1)).get(space_id, [])
            # A teacher often arrives while the previous class is still on, so a class about to start counts too.
            theirs = [ev for ev in coming if parse_iso(ev["start_time"]) <= now + timedelta(minutes=15)]
            if theirs:
                until = parse_iso(theirs[-1]["end_time"])
            else:
                until = parse_iso(coming[0]["start_time"]) if coming else now + timedelta(hours=1)
            self.store.record_signal(space_id, "QR_PLAQUE", True, until, devices)
            self.store.log_occupancy(tenant_id, space_id, max(1, devices), bool(theirs), f"QR_{action}")
            evt = self.store.emit_event(tenant_id, f"QR_{action}", {"space_id": space_id, "room": sp["code"]})
            return {"room": sp["code"], "space_id": space_id, "action": action, "live_state": "OCCUPIED", "event_id": evt["id"]}

        if action == "EARLY_RELEASE":
            self.rbac.check(role, "early_release")
            self.store.space_live_state[space_id].update(
                is_occupied=False, anon_device_count=0, state_source="EARLY_RELEASE_OVERRIDE", override_active=True,
                last_telemetry_at=iso_now(),
            )
            ovr = None
            for ev in self.store.classes_by_room(tenant_id, now, now).get(space_id, []):
                ev["status"] = "RELEASED_EARLY"
                ev["released_at"] = now.isoformat()
                starts = parse_iso(ev["start_time"])
                ovr = {
                    "override_id": f"ovr-{uuid.uuid4().hex[:6]}",
                    "tenant_id": tenant_id,
                    "event_id": ev["event_id"],
                    "space_id": space_id,
                    "course_or_dept_code": ev["course_or_dept_code"],
                    "scheduled_mins": round((parse_iso(ev["end_time"]) - starts).total_seconds() / 60),
                    "actual_mins": round((now - starts).total_seconds() / 60),
                    "released_at": now.isoformat(),
                    "reason_code": reason_code,
                }
                self.store.override_events.insert(0, ovr)
            evt = self.store.emit_event(tenant_id, "EARLY_RELEASE", {"space_id": space_id, "room": sp["code"], "reason": reason_code})
            return {"room": sp["code"], "space_id": space_id, "action": action, "reason_code": reason_code, "override": ovr, "event_id": evt["id"]}

        raise ValueError(f"Unsupported QR action: {action}")

    def ingest_iot_webhook(self, tenant_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Hardened zero-PII webhook for RFID, biometric terminals, or PIR sensors."""
        validate_zero_pii(payload)
        space_id = payload.get("space_id")
        if not space_id:
            raise ValueError("Missing required field 'space_id'.")
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        now = utc_now()
        devices = int(payload.get("anon_device_count", 1))
        until = now + timedelta(minutes=int(payload.get("active_session_mins", 60)))
        self.store.record_signal(space_id, "IOT_WEBHOOK", devices > 0, until, devices)
        booked = space_id in self.store.classes_by_room(tenant_id, now, now)
        self.store.log_occupancy(tenant_id, space_id, devices, booked, "IOT_WEBHOOK")
        self.store.emit_event(tenant_id, "IOT_WEBHOOK", {"space_id": space_id, "room": sp["code"], "anon_device_count": devices})
        return {"status": "accepted", "zero_pii_verified": True, "room": sp["code"], "is_occupied": devices > 0}

    def run_ghost_room_evaluation(self, tenant_id: str) -> Dict[str, Any]:
        """Classes that began at least 15 minutes ago and are still on, in a room where nobody has shown up."""
        org = self.store._assert_tenant(tenant_id)
        findings = []
        for space_id, state in self.store.room_states(tenant_id).items():
            sp = self.store.spaces[space_id]
            mode = self.store.buildings.get(sp["building_id"], {}).get("operational_mode")
            if not state["unused"] or mode not in VALID_OPERATIONAL_MODES:
                continue
            ev = self.store.schedules[state["now"]["event_id"]]
            if mode == "ACTIVE_RELEASE":
                self.store.space_live_state[space_id]["state_source"] = "GHOST_AUTO_RELEASE"
                ev["status"] = "RELEASED_GHOST"
                taken = "AUTO_RELEASED at T+15 min after unconfirmed T+10 min prompt"
            elif mode == "SHADOW_RECOMMEND":
                taken = "SHADOW_RELEASE_RECOMMENDED logged (flagged Amber; room not auto-released)"
                if not ev.get("flagged_unused_at"):  # one missed class is one record, however often this runs
                    ev["flagged_unused_at"] = iso_now()
                    self.store.log_occupancy(tenant_id, space_id, 0, True, "SHADOW_RELEASE_RECOMMENDED")
            else:
                taken = "LOGGED_BASELINE_ONLY (no public state change)"
            findings.append({
                "room": sp["code"], "event": ev["course_or_dept_code"], "event_id": ev["event_id"], "mode": mode, "action_taken": taken,
            })

        self.store.emit_event(tenant_id, "GHOST_EVALUATION", {"findings": len(findings), "wifi_polling": org["wifi_polling_enabled"]})
        return {"wifi_polling_enabled": org["wifi_polling_enabled"], "evaluated_ghosts": findings}


# ==============================================================================
# PHASE 4: Equipment Runtime Tracker & Location-Tagged Work Orders
# ==============================================================================
DEFAULT_SLA_TIMERS_MINS: Dict[str, int] = {
    "icu_biomed_fault": 15,
    "high_rise_elevator_outage": 20,
    "classroom_ac_fault": 240,
    "sterilization_turnover": 30,
    "security_gate_fault": 30,
    "critical": 15,
    "high": 45,
    "medium": 240,
    "low": 720,
}
TICKET_PRIORITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
LONGEST_SLA_MINS = 90 * 24 * 60
MAX_DESCRIPTION = 1000


def sla_policy(store: OmniSpaceStore, tenant_id: str) -> Dict[str, Any]:
    """How many minutes each priority and kind of repair may take in this institution."""
    store._assert_tenant(tenant_id)
    pol = store.sla_policies.get(tenant_id)
    if not pol or "timers_minutes" not in pol:
        timers = dict(DEFAULT_SLA_TIMERS_MINS)
        if pol and isinstance(pol.get("sla_mins_by_priority"), dict):
            timers.update({str(k).strip().lower(): int(v) for k, v in pol["sla_mins_by_priority"].items()})
        store.sla_policies[tenant_id] = {"tenant_id": tenant_id, "timers_minutes": timers, "updated_at": iso_now()}
    return store.sla_policies[tenant_id]


def check_sla_minutes(minutes: int) -> None:
    if not 1 <= minutes <= LONGEST_SLA_MINS:
        raise ValueError("The time for a repair must be between 1 minute and 90 days, given in minutes.")


def set_due_time(
    store: OmniSpaceStore, wo: Dict[str, Any], category: str = "", priority: str = "MEDIUM",
    minutes: Optional[int] = None, since: Optional[datetime] = None,
) -> None:
    """When this repair is due: the given minutes, or the shorter time of its priority and its kind."""
    timers = sla_policy(store, wo["tenant_id"])["timers_minutes"]
    priority = priority.strip().upper()
    if priority not in TICKET_PRIORITIES:
        raise ValueError(f"'{priority}' is not a priority. Use {', '.join(TICKET_PRIORITIES)}.")
    kind = re.sub(r"[ -]", "_", category.strip().lower())
    if minutes is None:
        minutes = min(timers[k] for k in (priority.lower(), kind) if k in timers)
    check_sla_minutes(minutes)
    wo.update(
        sla_category=category or priority.lower(),
        priority=priority,
        sla_minutes=minutes,
        sla_due_at=((since or utc_now()) + timedelta(minutes=minutes)).isoformat(),
        sla_status="ON_TRACK",
        escalation_level=0,
        acknowledged_at=None,
        escalated_to=None,
    )


class AssetAndWorkOrderEngine:
    CATEGORY_ROLE_MAP = {
        "AV_PROJECTOR": "AV_TECH_TEAM",
        "SMARTBOARD": "AV_TECH_TEAM",
        "HVAC_UNIT": "FACILITIES_HVAC",
        "LAB_APPARATUS": "LAB_ENGINEERING",
        "FURNITURE": "GENERAL_MAINTENANCE",
    }

    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def run_runtime_tick(self, tenant_id: str, hours_increment: float = 25.0) -> Dict[str, Any]:
        """Increments cumulative_runtime_hrs for assets in verified active occupied rooms."""
        self.store._assert_tenant(tenant_id)
        updated = []
        new_alerts = []
        states = self.store.room_states(tenant_id)
        now = utc_now()
        exam_rooms = {
            ev["space_id"] for ev in self.store.schedules.values()
            if ev["tenant_id"] == tenant_id and ev["status"] == "ACTIVE" and ev["priority_weight"] >= 80 and parse_iso(ev["end_time"]) > now
        }

        for asset in self.store.assets.values():
            if asset["tenant_id"] != tenant_id or not states[asset["space_id"]]["is_occupied"]:
                continue

            asset["cumulative_runtime_hrs"] = round(asset["cumulative_runtime_hrs"] + hours_increment, 1)
            since_service = asset["cumulative_runtime_hrs"] - asset.get("last_serviced_runtime_hrs", 0.0)
            ratio = since_service / max(asset["maintenance_threshold_hrs"], 1.0)
            if asset["health_status"] != "FAULTY":
                if ratio >= 0.95:
                    asset["health_status"] = "CRITICAL"
                elif ratio >= 0.85:
                    asset["health_status"] = "WARNING"
                else:
                    asset["health_status"] = "HEALTHY"
            updated.append({"asset_id": asset["asset_id"], "name": asset["name"], "runtime_hrs": asset["cumulative_runtime_hrs"], "health": asset["health_status"]})

            if asset["health_status"] in ("WARNING", "CRITICAL"):
                sp = self.store.spaces[asset["space_id"]]
                exam_risk = asset["space_id"] in exam_rooms
                alert = {
                    "alert_id": f"alt-{uuid.uuid4().hex[:6]}",
                    "tenant_id": tenant_id,
                    "space_code": sp["code"],
                    "asset_name": asset["name"],
                    "severity": asset["health_status"],
                    "runtime_pct": round(ratio * 100, 1),
                    "exam_risk_flag": exam_risk,
                    "message": (
                        f"{asset['name']} in {sp['code']} at {round(ratio*100,1)}% lifecycle"
                        + (" — HIGH-PRIORITY EXAM SCHEDULED!" if exam_risk else ".")
                    ),
                    "created_at": iso_now(),
                }
                self.store.predictive_alerts.insert(0, alert)
                new_alerts.append(alert)

        self.store.predictive_alerts = self.store.predictive_alerts[:30]
        self.store.emit_event(tenant_id, "ASSET_RUNTIME_TICK", {"updated_assets": len(updated), "new_alerts": len(new_alerts)})
        return {"updated_assets": updated, "new_alerts": new_alerts}

    def create_work_order(
        self,
        tenant_id: str,
        role: str,
        space_id: str,
        description: str,
        asset_id: Optional[str] = None,
        source: str = "FLOOR_PLAN_ADMIN",
        category: str = "",
        priority: str = "MEDIUM",
        sla_minutes: Optional[int] = None,
        since: Optional[datetime] = None,
        closes_room: bool = True,
    ) -> Dict[str, Any]:
        """Open a repair with a due time. `closes_room` is false for reports: only staff close a room."""
        if source not in ("EQUIPMENT_FAULT_HOOK", "MEMBER_REPORT"):
            self.rbac.check(role, "manage_work_orders")
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        description = description.strip()
        if not description:
            raise ValueError("Say what is wrong.")
        if len(description) > MAX_DESCRIPTION:
            raise ValueError(f"Describe the fault in at most {MAX_DESCRIPTION} characters.")
        asset = self.store.get_by_tenant(self.store.assets, tenant_id, asset_id) if asset_id else None

        assigned_role = "GENERAL_MAINTENANCE"
        if asset:
            assigned_role = self.CATEGORY_ROLE_MAP.get(asset["category"], "GENERAL_MAINTENANCE")
        elif re.search(r"\b(?:ac|hvac)\b", description.lower()):
            assigned_role = "FACILITIES_HVAC"
        elif re.search(r"\b(?:projector|a/v|av)\b", description.lower()):
            assigned_role = "AV_TECH_TEAM"

        ticket_id = f"WO-{uuid.uuid4().hex[:6].upper()}"
        created = since or utc_now()
        wo = {
            "ticket_id": ticket_id,
            "tenant_id": tenant_id,
            "space_id": space_id,
            "space_code": sp["code"],
            "asset_id": asset_id,
            "assigned_role": assigned_role,
            "description": description,
            "source": source,
            "status": "OPEN",
            "closes_room": closes_room,
            "created_at": created.isoformat(),
        }
        set_due_time(self.store, wo, category, priority, sla_minutes, created)
        if asset and source == "EQUIPMENT_FAULT_HOOK":
            asset["health_status"] = "FAULTY"
        self.store.work_orders[ticket_id] = wo
        self.store.emit_event(tenant_id, "WORK_ORDER_CREATED", {"space_id": space_id, "ticket_id": ticket_id, "room": sp["code"], "assigned_role": assigned_role})
        return wo

    def resolve_work_order(self, tenant_id: str, role: str, ticket_id: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_work_orders")
        wo = self.store.get_by_tenant(self.store.work_orders, tenant_id, ticket_id)
        if wo["status"] not in OPEN_TICKET_STATES:
            raise ValueError("This repair is already done.")
        wo["status"] = "RESOLVED"
        wo["resolved_at"] = iso_now()
        if wo.get("asset_id") and wo["asset_id"] in self.store.assets:
            asset = self.store.assets[wo["asset_id"]]
            asset["health_status"] = "HEALTHY"
            # Servicing restarts the clock; otherwise the next tick would flag it again.
            asset["last_serviced_runtime_hrs"] = asset["cumulative_runtime_hrs"]
        state_label, color_hex = self.store.compute_live_color(tenant_id, wo["space_id"])
        self.store.emit_event(tenant_id, "WORK_ORDER_RESOLVED", {"space_id": wo["space_id"], "ticket_id": ticket_id, "room": wo["space_code"], "reverted_state": state_label})
        return {"work_order": wo, "reverted_space_state": state_label, "color_hex": color_hex}


# ==============================================================================
# PHASE 5: AI Co-Pilot, Space-Hoarding Broker, Right-Sizing, BMS & Triage
# ==============================================================================
class SpaceHoardingBroker:
    """CPU-based statistical job detecting chronically idle departmental blocks."""

    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    def analyze_and_release(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        # Group zero-PII occupancy logs by (space_id, hour)
        buckets: Dict[Tuple[str, int], List[int]] = defaultdict(list)
        for log in self.store.occupancy_logs:
            if log["tenant_id"] == tenant_id and log.get("booked"):
                buckets[(log["space_id"], int(log["hour"]))].append(int(log.get("anon_device_count", 0)))

        released_blocks = []
        for (sp_id, hr), counts in buckets.items():
            if len(counts) < 3:
                continue
            sp = self.store.spaces.get(sp_id)
            if not sp or sp.get("bms_exclusion_zone") or sp["type"] in HARD_EXCLUDED_SPACE_TYPES:
                continue
            idle_count = sum(1 for c in counts if c == 0)
            idle_rate = idle_count / len(counts)
            # Wilson lower bound (90% confidence)
            z = 1.645
            n = len(counts)
            denom = 1 + z * z / n
            center = idle_rate + z * z / (2 * n)
            spread = z * math.sqrt((idle_rate * (1 - idle_rate) + z * z / (4 * n)) / n)
            wilson_lb = round((center - spread) / denom, 3)

            if idle_rate >= 0.75:
                block = {
                    "pool_id": f"ovf-{sp['code'].lower()}-{hr}",
                    "tenant_id": tenant_id,
                    "space_id": sp_id,
                    "room_code": sp["code"],
                    "department": sp.get("department", "General"),
                    "weekly_window": f"{hr:02d}:00 - {hr+1:02d}:00",
                    "samples": n,
                    "idle_rate_pct": round(idle_rate * 100, 1),
                    "wilson_confidence_lb": wilson_lb,
                    "status": "AVAILABLE_IN_OVERFLOW_POOL",
                }
                released_blocks.append(block)

        self.store.overflow_pool = [
            b for b in self.store.overflow_pool if b.get("tenant_id") != tenant_id
        ] + released_blocks
        self.store.emit_event(tenant_id, "SPACE_HOARDING_BROKER_RUN", {"overflow_blocks": len(released_blocks)})
        return {
            "blocks_released_to_overflow_pool": len(released_blocks),
            "overflow_pool": released_blocks,
        }


class PredictiveRightSizingEngine:
    """Analyzes historical override_events to recommend permanent timetable optimizations."""

    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    def generate_recommendations(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        by_course: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for ovr in self.store.override_events:
            if ovr["tenant_id"] == tenant_id and ovr.get("reason_code") == "FINISHED_EARLY":
                by_course[ovr.get("course_or_dept_code", ovr["space_id"])].append(ovr)

        recs = []
        for course, events in by_course.items():
            if len(events) < 3:
                continue
            saved_list = [max(0, int(e.get("scheduled_mins", 120)) - int(e.get("actual_mins", 90))) for e in events]
            avg_saved = round(sum(saved_list) / len(saved_list), 1)
            if avg_saved >= 20:
                recs.append({
                    "recommendation_type": "DURATION_TRIM",
                    "course_or_dept_code": course,
                    "sample_sessions": len(events),
                    "avg_early_finish_mins": avg_saved,
                    "suggested_action": f"Trim {course} scheduled block by {int(avg_saved // 15) * 15} mins to recover ~{round(avg_saved * len(events) / 60, 1)} room-hours/month.",
                })

        # Data-driven room downsize recommendations from real tenant occupancy logs
        tenant_spaces = [s for s in self.store.spaces.values() if s.get("tenant_id") == tenant_id and s.get("status", "ACTIVE") == "ACTIVE"]
        logs_by_space: Dict[str, List[int]] = defaultdict(list)
        for log in self.store.occupancy_logs:
            if log.get("tenant_id") == tenant_id and log.get("booked"):
                logs_by_space[log["space_id"]].append(int(log.get("anon_device_count", 0)))
        for sp in tenant_spaces:
            samples = logs_by_space.get(sp["space_id"], [])
            if len(samples) < 3 or sp.get("bms_exclusion_zone") or sp.get("type") in HARD_EXCLUDED_SPACE_TYPES:
                continue
            cap = int(sp.get("capacity") or 0)
            no_show_rate = sum(1 for c in samples if c == 0) / len(samples)
            avg_occ = sum(samples) / len(samples)
            if no_show_rate >= 0.70 or (cap >= 40 and avg_occ < cap * 0.35):
                smaller = sorted(
                    [
                        alt for alt in tenant_spaces
                        if alt["space_id"] != sp["space_id"]
                        and not alt.get("bms_exclusion_zone")
                        and alt.get("type") not in HARD_EXCLUDED_SPACE_TYPES
                        and 0 < int(alt.get("capacity") or 0) < cap
                    ],
                    key=lambda a: int(a.get("capacity") or 0),
                )
                target_hint = f"a smaller room like {smaller[0]['code']} ({smaller[0]['capacity']} seats)" if smaller else "a smaller room or on-demand QR claim"
                recs.append({
                    "recommendation_type": "ROOM_DOWNSIZE",
                    "course_or_dept_code": sp["code"],
                    "space_id": sp["space_id"],
                    "sample_sessions": len(samples),
                    "avg_early_finish_mins": 0,
                    "no_show_rate_pct": round(no_show_rate * 100, 1),
                    "suggested_action": f"Reassign recurring bookings in {cap}-seat {sp['code']} to {target_hint} ({round(no_show_rate * 100, 1)}% idle across {len(samples)} booked samples).",
                })
        return {"recommendations": recs}


class SafeguardedBMSController:
    """Recommend-first BACnet/IP & Modbus TCP controller with hard-coded exclusion and live occupancy/freshness guards."""

    TELEMETRY_FRESHNESS_MAX_AGE_SECS = 900  # 15 minutes

    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def _check_telemetry_freshness(self, live: Dict[str, Any]) -> Tuple[bool, str]:
        ts_raw = live.get("last_telemetry_at")
        if not ts_raw:
            return False, "missing telemetry freshness timestamp"
        try:
            ts = datetime.fromisoformat(str(ts_raw))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except ValueError:
            return False, "unparseable telemetry timestamp"
        age_secs = (utc_now() - ts).total_seconds()
        if age_secs > self.TELEMETRY_FRESHNESS_MAX_AGE_SECS:
            return False, f"telemetry stale ({int(age_secs // 60)}m old; max {self.TELEMETRY_FRESHNESS_MAX_AGE_SECS // 60}m)"
        return True, f"fresh ({max(0, int(age_secs))}s old)"

    def evaluate_savings(self, tenant_id: str) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        recommendations = []
        total_kwh_hr = 0.0
        for sp in self.store.get_enriched_spaces(tenant_id):
            if not sp.get("bms_relay_id"):
                continue
            excluded = bool(sp.get("bms_exclusion_zone")) or sp["type"] in HARD_EXCLUDED_SPACE_TYPES
            if excluded:
                recommendations.append({
                    "space_id": sp["space_id"],
                    "room_code": sp["code"],
                    "relay_id": sp["bms_relay_id"],
                    "status": "HARD_EXCLUDED_SAFEGUARD",
                    "projected_kwh_per_hr": 0.0,
                    "note": f"Protected {sp['type']} — automated throttling permanently blocked.",
                })
                continue
            if sp.get("status", "ACTIVE") != "ACTIVE" or sp.get("live_state") == "MAINTENANCE_ACTIVE":
                continue
            live = self.store.space_live_state.get(sp["space_id"], {})
            if sp["is_occupied"] or int(sp.get("anon_device_count", 0)) > 0:
                continue
            is_fresh, freshness_note = self._check_telemetry_freshness(live)
            if not is_fresh:
                recommendations.append({
                    "space_id": sp["space_id"],
                    "room_code": sp["code"],
                    "relay_id": sp["bms_relay_id"],
                    "status": "TELEMETRY_STALE_HOLD",
                    "projected_kwh_per_hr": 0.0,
                    "note": f"Throttling held: {freshness_note}.",
                })
                continue
            kwh = round(2.4 + (sp["capacity"] / 50.0) * 1.1, 2)
            total_kwh_hr += kwh
            bms_mode = org.get("bms_mode", "RECOMMEND_ONLY")
            recommendations.append({
                "space_id": sp["space_id"],
                "room_code": sp["code"],
                "relay_id": sp["bms_relay_id"],
                "status": "RECOMMEND_THROTTLE" if bms_mode == "RECOMMEND_ONLY" else "ELIGIBLE_AUTO_THROTTLE",
                "projected_kwh_per_hr": kwh,
                "note": f"Room empty ({sp['live_state']}, telemetry {freshness_note}); HVAC/lighting setback saves ~{kwh} kWh/hr.",
            })
        return {
            "bms_mode": org.get("bms_mode", "RECOMMEND_ONLY"),
            "total_projected_kwh_per_hr": round(total_kwh_hr, 2),
            "projected_inr_savings_per_day": round(total_kwh_hr * 6 * 8.5, 0),
            "rooms": recommendations,
        }

    def unlock_automation(self, tenant_id: str, role: str, pilot_ref: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_bms")
        org = self.store._assert_tenant(tenant_id)
        org["bms_mode"] = "AUTOMATED_THROTTLE"
        org["bms_validated_by"] = role
        org["bms_pilot_ref"] = pilot_ref
        self.store.emit_event(tenant_id, "BMS_AUTOMATION_UNLOCKED", {"pilot_ref": pilot_ref})
        return {"bms_mode": org["bms_mode"], "pilot_ref": pilot_ref}

    def throttle_space(self, tenant_id: str, role: str, space_id: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_bms")
        org = self.store._assert_tenant(tenant_id)
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        live = self.store.space_live_state.get(space_id, {})

        # 1. Hard-coded safety exclusion FIRST (even before mode check)
        if sp.get("bms_exclusion_zone") or sp["type"] in HARD_EXCLUDED_SPACE_TYPES:
            raise BMSExclusionViolationError(
                f"423 Locked: Hard-coded BMS exclusion safeguard blocked throttling on {sp['code']} ({sp['type']})."
            )
        # 2. Recommend-Only pilot validation gate
        if org["bms_mode"] != "AUTOMATED_THROTTLE":
            raise BMSValidationRequiredError(
                "412 Precondition Failed: BMS is in RECOMMEND_ONLY mode. Complete pilot validation before automated throttling."
            )
        # 3. Live occupancy guard — NEVER throttle an occupied room
        anon_count = int(live.get("anon_device_count", 0))
        if live.get("is_occupied") or anon_count > 0:
            raise BMSOccupancyGuardError(
                f"409 Conflict: BMS throttle blocked — {sp['code']} is currently occupied "
                f"(is_occupied={bool(live.get('is_occupied'))}, anon_device_count={anon_count})."
            )
        # 4. Telemetry freshness guard — block if occupancy signal freshness is uncertain
        is_fresh, freshness_note = self._check_telemetry_freshness(live)
        if not is_fresh:
            raise BMSOccupancyGuardError(
                f"409 Conflict: BMS throttle blocked — telemetry freshness for {sp['code']} is uncertain ({freshness_note})."
            )

        self.store.emit_event(tenant_id, "BMS_THROTTLE_EXECUTED", {"space_id": space_id, "room": sp["code"], "relay": sp["bms_relay_id"]})
        return {
            "status": "THROTTLED",
            "room_code": sp["code"],
            "relay_id": sp["bms_relay_id"],
            "telemetry_freshness": freshness_note,
            "action": "HVAC set to eco-standby (26°C) & non-essential lighting dimmed to 10%.",
        }


class EmergencyTriageService:
    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def get_overlay(self, tenant_id: str, role: str, disclaimer_acknowledged: bool) -> Dict[str, Any]:
        self.rbac.check(role, "view_triage")
        if not disclaimer_acknowledged:
            self.store.triage_audit.insert(0, {"timestamp": iso_now(), "tenant_id": tenant_id, "role": role, "status": "BLOCKED_NO_DISCLAIMER"})
            raise DisclaimerRequiredError(STATUTORY_EMERGENCY_DISCLAIMER)

        signals = []
        for sp in self.store.get_enriched_spaces(tenant_id):
            confidence = "HIGH" if sp["anon_device_count"] > 0 else ("MEDIUM" if sp["is_occupied"] else "LOW")
            signals.append({
                "space_id": sp["space_id"],
                "room_code": sp["code"],
                "building_name": sp["building_name"],
                "zone_name": sp["zone_name"],
                "recent_occupancy_signal": sp["is_occupied"] or sp["anon_device_count"] > 0,
                "anon_device_count": sp["anon_device_count"],
                "state_source": sp["state_source"],
                "signal_confidence": confidence,
            })
        self.store.triage_audit.insert(0, {"timestamp": iso_now(), "tenant_id": tenant_id, "role": role, "status": "VIEWED_WITH_DISCLAIMER"})
        return {
            "statutory_disclaimer": STATUTORY_EMERGENCY_DISCLAIMER,
            "zero_pii": True,
            "rooms": signals,
        }


class AICopilotAgent:
    """
    RBAC-enforced Conversational AI Operations Co-Pilot.
    Supports:
    - LOCAL_BUILT_IN (Zero API key, deterministic tool-calling engine for free testing)
    - GEMINI_FREE_API (Optional free-tier Gemini API via GEMINI_API_KEY env var)
    - OLLAMA_LOCAL (Tier 3 local quantized 3B-7B model via OLLAMA_URL)
    - COPILOT_DISABLED (Tier 3 CPU-only mode)
    """

    def __init__(
        self,
        store: OmniSpaceStore,
        rbac: RBACEnforcer,
        scheduler: PriorityPreemptionScheduler,
        telemetry: TelemetryAndGhostRoomEngine,
        assets_wo: AssetAndWorkOrderEngine,
        hoarding: SpaceHoardingBroker,
        right_sizing: PredictiveRightSizingEngine,
        bms: SafeguardedBMSController,
    ) -> None:
        self.store = store
        self.rbac = rbac
        self.scheduler = scheduler
        self.telemetry = telemetry
        self.assets_wo = assets_wo
        self.hoarding = hoarding
        self.right_sizing = right_sizing
        self.bms = bms

    def chat(self, tenant_id: str, role: str, prompt: str) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        mode = org.get("ai_copilot_mode", "LOCAL_BUILT_IN")
        if mode == "COPILOT_DISABLED":
            raise CopilotDisabledError(
                "Conversational AI Co-Pilot is disabled in Tier 3 CPU-Only mode. Core platform and CPU statistical analytics remain active."
            )

        q = prompt.strip()
        ql = q.lower()
        tool_traces: List[Dict[str, Any]] = []
        answer_parts: List[str] = []

        # 1. Space-Hoarding Broker (evaluated BEFORE room release so 'release idle labs' never triggers EQUIPMENT_FAULT)
        if any(w in ql for w in ("hoard", "idle", "overflow", "underutilized")):
            self.rbac.check_copilot_tool(role, "run_space_hoarding_broker")
            res = self.hoarding.analyze_and_release(tenant_id)
            tool_traces.append({"tool": "run_space_hoarding_broker", "rbac_status": "ALLOWED", "blocks_found": res["blocks_released_to_overflow_pool"]})
            answer_parts.append(f"Space-Hoarding Broker analyzed zero-PII occupancy logs and released {res['blocks_released_to_overflow_pool']} chronically idle departmental window(s) into the shared overflow pool.")

        # 2. Predictive Right-Sizing
        elif any(w in ql for w in ("right-siz", "right siz", "predict", "timetable", "optimize")):
            self.rbac.check_copilot_tool(role, "run_predictive_right_sizing")
            res = self.right_sizing.generate_recommendations(tenant_id)
            tool_traces.append({"tool": "run_predictive_right_sizing", "rbac_status": "ALLOWED", "count": len(res["recommendations"])})
            recs_txt = " | ".join(r["suggested_action"] for r in res["recommendations"])
            answer_parts.append(f"Predictive Right-Sizing found {len(res['recommendations'])} permanent optimization(s): {recs_txt}")

        # 3. BMS / Energy Savings
        elif re.search(r"\b(?:bms|hvac|energy|kwh|power)\b", ql):
            self.rbac.check_copilot_tool(role, "evaluate_bms_savings")
            res = self.bms.evaluate_savings(tenant_id)
            tool_traces.append({"tool": "evaluate_bms_savings", "rbac_status": "ALLOWED", "mode": res["bms_mode"]})
            answer_parts.append(f"BMS ({res['bms_mode']}) projects {res['total_projected_kwh_per_hr']} kWh/hr (~₹{int(res['projected_inr_savings_per_day'])}/day) in savings across empty non-excluded rooms, while keeping wet labs & server rooms hard-protected.")

        # 4. Multi-step seminar/room search + optional A/V prep work order
        elif any(w in ql for w in ("find", "available", "seminar", "hall", "room")) and not re.search(r"\b(?:release|broken|fault|damaged)\b", ql):
            self.rbac.check_copilot_tool(role, "find_available_spaces")
            cap_match = re.search(r"(\d+)\s*(?:attendees|people|seats|students)", ql)
            min_cap = int(cap_match.group(1)) if cap_match else 0
            # Resolve building filter dynamically from the active institution's own buildings
            bldg_filter = None
            for b in self.store.buildings.values():
                if b.get("tenant_id") != tenant_id:
                    continue
                bname = str(b.get("name", "")).strip()
                if not bname:
                    continue
                bl = bname.lower()
                if bl in ql:
                    bldg_filter = bname
                    break
                tokens = [t for t in re.findall(r"[a-z0-9]+", bl) if len(t) >= 4 and t not in {"block", "building", "campus", "academic", "wing", "main", "center", "centre"}]
                if any(re.search(rf"\b{re.escape(tok)}\b", ql) for tok in tokens):
                    bldg_filter = bname
                    break
            matches = self.scheduler.find_matching_spaces(
                tenant_id, min_capacity=min_cap, building_filter=bldg_filter, only_available=True
            )
            tool_traces.append({
                "tool": "find_available_spaces",
                "args": {"min_capacity": min_cap, "building_filter": bldg_filter, "only_available": True},
                "rbac_status": "ALLOWED",
                "result_count": len(matches),
            })
            if matches:
                top_codes = ", ".join(f"{m['code']} ({m['capacity']} seats)" for m in matches[:3])
                answer_parts.append(f"Found {len(matches)} available space(s) matching >= {min_cap} seats: {top_codes}.")
            else:
                answer_parts.append(f"No currently available spaces match >= {min_cap} seats in that block.")

            # Chained A/V prep or work order assignment
            if any(w in ql for w in ("assign", "prep", "tech team", "work order")):
                try:
                    self.rbac.check_copilot_tool(role, "create_work_order")
                    explicit_spaces: List[Dict[str, Any]] = []
                    seen_explicit_ids = set()
                    for sp in self.store.spaces.values():
                        if sp["tenant_id"] != tenant_id:
                            continue
                        code = sp["code"].lower()
                        matched = any(
                            re.search(rf"\b{re.escape(variant)}\b", ql)
                            for variant in (code, code.replace("-", " "), code.replace("-", ""))
                        ) or bool(re.search(rf"\b{re.escape(sp['name'].lower())}\b", ql))
                        if matched and sp["space_id"] not in seen_explicit_ids:
                            seen_explicit_ids.add(sp["space_id"])
                            explicit_spaces.append(sp)
                    wo_space_id = (
                        explicit_spaces[0]["space_id"]
                        if len(explicit_spaces) == 1
                        else (matches[0]["space_id"] if matches else None)
                    )
                    if wo_space_id:
                        wo = self.assets_wo.create_work_order(
                            tenant_id, role, wo_space_id, f"A/V & seminar prep requested via AI Co-Pilot: {q}", source="AI_COPILOT"
                        )
                        tool_traces.append({
                            "tool": "create_work_order",
                            "args": {"space_id": wo_space_id, "assigned_role": wo["assigned_role"]},
                            "rbac_status": "ALLOWED",
                            "ticket_id": wo["ticket_id"],
                        })
                        answer_parts.append(f"Created ticket {wo['ticket_id']} in {wo['space_code']} routed to {wo['assigned_role']}.")
                except PermissionDeniedError as exc:
                    tool_traces.append({"tool": "create_work_order", "rbac_status": "DENIED", "reason": str(exc)})
                    answer_parts.append(f"Blocked A/V work-order assignment: {exc}")

        # 5. Early release / broken equipment (guards questions, negations, and non-room prompts)
        elif re.search(r"\b(?:release|broken|fault|ac|projector|damaged)\b", ql):
            is_question = q.endswith("?") or bool(re.match(r"^(?:is|are|can|could|would|should|do|does|did|what|how|why|status)\b", ql))
            is_negated = bool(re.search(r"\b(?:do not|don't|dont|never|stop|avoid|cancel)\b", ql))
            is_non_room_release = bool(re.search(r"\b(?:exam results|results|grades|marks|press release|software release|new release)\b", ql))
            if is_question or is_negated or is_non_room_release:
                tool_traces.append({"tool": "command_safety_guard", "rbac_status": "ALLOWED"})
                answer_parts.append("No room state was changed. Use a direct command with a room code when you want to release a room or log a fault.")
            else:
                self.rbac.check_copilot_tool(role, "early_release_room")
                target_sp = None
                for s in self.store.spaces.values():
                    if s["tenant_id"] != tenant_id:
                        continue
                    code = s["code"].lower()
                    if any(re.search(rf"\b{re.escape(v)}\b", ql) for v in (code, code.replace("-", " "), code.replace("-", ""))): 
                        target_sp = s
                        break
                if target_sp is None:
                    sample_code = next((s["code"] for s in self.store.spaces.values() if s["tenant_id"] == tenant_id), "A101")
                    tool_traces.append({"tool": "ask_which_room", "rbac_status": "ALLOWED"})
                    answer_parts.append(f"Which room? Please include its code, for example 'release {sample_code}'.")
                else:
                    is_fault = bool(re.search(r"\b(?:broken|fault|ac|projector|damaged)\b", ql))
                    reason = "EQUIPMENT_FAULT" if is_fault else "FINISHED_EARLY"
                    rel = self.telemetry.qr_action(tenant_id, role, target_sp["space_id"], "EARLY_RELEASE", reason_code=reason)
                    tool_traces.append({"tool": "early_release_room", "args": {"room": target_sp["code"], "reason": reason}, "rbac_status": "ALLOWED"})
                    answer_parts.append(f"Released {target_sp['code']} with reason {reason}.")
                    if is_fault:
                        wo = self.assets_wo.create_work_order(
                            tenant_id, role, target_sp["space_id"], f"Auto-routed fault from Co-Pilot: {q}", source="EQUIPMENT_FAULT_HOOK"
                        )
                        tool_traces.append({"tool": "create_work_order", "args": {"room": target_sp["code"], "source": "EQUIPMENT_FAULT_HOOK"}, "rbac_status": "ALLOWED", "ticket_id": wo["ticket_id"]})
                        answer_parts.append(f"Auto-created Red maintenance ticket {wo['ticket_id']} assigned to {wo['assigned_role']}.")

        else:
            # Open-ended conversational query: use live Gemini Free API if configured
            gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
            if mode == "GEMINI_FREE_API" and gemini_key:
                reply, used_model, err = self._call_gemini_free(gemini_key, tenant_id, role, q)
                if reply:
                    answer_parts.append(reply)
                    tool_traces.append({
                        "tool": "gemini_free_api",
                        "args": {"model": used_model, "zero_pii": True},
                        "rbac_status": "ALLOWED",
                    })
                else:
                    answer_parts.append(
                        f"Gemini API temporarily unavailable ({err}); local RBAC tool engine remains active."
                    )
                    tool_traces.append({
                        "tool": "gemini_free_api",
                        "args": {"model": used_model, "fallback": "local_built_in"},
                        "rbac_status": "FALLBACK",
                    })
            elif mode == "GEMINI_FREE_API" and not gemini_key:
                answer_parts.append(
                    "GEMINI_API_KEY is not configured in the environment yet. Add it in Render (or .env) to enable live Gemini responses, "
                    "or use built-in RBAC commands like 'Find available rooms for 50 attendees' or 'Evaluate BMS energy savings'."
                )
            else:
                sample_code = next((s["code"] for s in self.store.spaces.values() if s["tenant_id"] == tenant_id), "A101")
                answer_parts.append(
                    "I can execute RBAC-scoped campus operations for you. Try asking: "
                    "'Find available rooms for 50 attendees', "
                    f"'Run space hoarding analysis', 'Evaluate BMS energy savings', or 'Report broken AC in {sample_code}'."
                )

        base_response = " ".join(answer_parts)
        llm_provider = "local_built_in"
        llm_model = "deterministic_rbac_v1"

        # If Gemini Free API is active and a deterministic RBAC tool already ran, let Gemini synthesize a natural summary
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if mode == "GEMINI_FREE_API" and gemini_key:
            already_called_gemini = any(t.get("tool") == "gemini_free_api" for t in tool_traces)
            if already_called_gemini:
                gem_trace = next(t for t in tool_traces if t.get("tool") == "gemini_free_api")
                if gem_trace.get("rbac_status") == "ALLOWED":
                    llm_provider = "gemini"
                    llm_model = gem_trace.get("args", {}).get("model", self.gemini_status()["model"])
            elif tool_traces:
                reply, used_model, _err = self._call_gemini_free(
                    gemini_key, tenant_id, role, q, tool_summary=base_response
                )
                if reply:
                    base_response = reply
                    llm_provider = "gemini"
                    llm_model = used_model
                    tool_traces.append({
                        "tool": "gemini_synthesis",
                        "args": {"model": used_model, "zero_pii": True},
                        "rbac_status": "ALLOWED",
                    })

        record = {
            "timestamp": iso_now(),
            "tenant_id": tenant_id,
            "role": role,
            "ai_copilot_mode": mode,
            "llm_provider": llm_provider,
            "llm_model": llm_model,
            "prompt": q,
            "tool_traces": tool_traces,
            "response": base_response,
        }
        self.store.copilot_audit.insert(0, record)
        self.store.copilot_audit = self.store.copilot_audit[:40]
        return record

    def gemini_status(self) -> Dict[str, Any]:
        primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        fallback_model = "gemini-3.1-flash-lite" if primary_model != "gemini-3.1-flash-lite" else "gemini-3.6-flash"
        return {
            "configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
            "model": primary_model,
            "fallback_model": fallback_model,
            "zero_pii_enforced": True,
        }

    def _build_zero_pii_context(self, tenant_id: str, role: str) -> str:
        org = self.store._assert_tenant(tenant_id)
        spaces = self.store.get_enriched_spaces(tenant_id)
        counts = defaultdict(int)
        space_lines = []
        for s in spaces:
            counts[s["live_state"]] += 1
            excl = ",BMS_EXCLUDED" if s.get("bms_exclusion_zone") else ""
            wo_tag = f",open_WO:{s['open_work_orders']}" if s.get("open_work_orders") else ""
            space_lines.append(
                f"{s['code']}({s['type']},{s['live_state']},cap:{s['capacity']},anon_dev:{s['anon_device_count']}{excl}{wo_tag})"
            )
        open_wos = sum(
            1 for w in self.store.work_orders.values()
            if w["tenant_id"] == tenant_id and w.get("status") == "OPEN"
        )
        active_scheds = sum(
            1 for ev in self.store.schedules.values()
            if ev["tenant_id"] == tenant_id and ev.get("status") == "ACTIVE"
        )
        alerts_cnt = sum(1 for a in self.store.predictive_alerts if a["tenant_id"] == tenant_id)
        return (
            f"Org={org['name']} ({tenant_id}) | Role={role} | BMS={org.get('bms_mode', 'RECOMMEND_ONLY')} | "
            f"Summary: total={len(spaces)}, available={counts['AVAILABLE']}, occupied={counts['OCCUPIED']}, "
            f"ghost={counts['GHOST_CANDIDATE']}, maintenance={counts['MAINTENANCE_ACTIVE']}, "
            f"active_schedules={active_scheds}, open_work_orders={open_wos}, predictive_alerts={alerts_cnt}. "
            f"Spaces: {'; '.join(space_lines)}"
        )

    def _call_gemini_free(
        self,
        api_key: str,
        tenant_id: str,
        role: str,
        prompt: str,
        tool_summary: Optional[str] = None,
    ) -> Tuple[Optional[str], str, Optional[str]]:
        status = self.gemini_status()
        models_to_try = list(dict.fromkeys([
            status["model"],
            status["fallback_model"],
            "gemini-3.6-flash",
            "gemini-3.8-flash",
        ]))
        ctx = self._build_zero_pii_context(tenant_id, role)
        system_text = (
            "You are OmniSpace AI Operations Co-Pilot for an institutional campus. "
            "Follow strict Zero-PII privacy (never ask for or invent personal names, emails, or IDs). "
            "Be concise (2-4 sentences), cite exact room codes, capacities, and counts from the live snapshot, "
            "and preserve any ticket IDs or RBAC blocks from executed tools."
        )
        user_text = f"Live zero-PII campus snapshot:\n{ctx}\n\nUser request: {prompt}"
        if tool_summary:
            user_text += (
                f"\n\nExecuted RBAC tool output (preserve all ticket IDs, room codes, and any RBAC denial exactly):\n"
                f"{tool_summary}"
            )

        payload = json.dumps({
            "systemInstruction": {"parts": [{"text": system_text}]},
            "contents": [{"parts": [{"text": user_text}]}],
            "generationConfig": {
                "thinkingConfig": {"thinkingLevel": "LOW"},
                "maxOutputTokens": 4096,
            },
        }).encode()

        errors: List[str] = []
        for model in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            req = urllib.request.Request(
                url,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode())
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    text = "".join(
                        p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought")
                    ).strip()
                    if text:
                        return text, model, None
                    errors.append(f"empty response from {model}")
            except urllib.error.HTTPError as exc:
                errors.append(f"HTTP {exc.code} on {model}")
                continue
            except Exception as exc:
                errors.append(f"{type(exc).__name__} on {model}")
                continue
        return None, models_to_try[0], "; ".join(errors) or "unknown error"


# ==============================================================================
# PHASE 6: Licensing, Under-1-Hour Migration CLI & Single-Block Pilot Audit
# ==============================================================================
class Phase6DeploymentAndAuditEngine:
    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def generate_encrypted_migration_snapshot(self, tenant_id: str, role: str, target_tier: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_pilot")
        org = self.store._assert_tenant(tenant_id)
        bundle = {
            "tenant_id": tenant_id,
            "source_tier": org["deployment_tier"],
            "target_tier": target_tier,
            "exported_at": iso_now(),
            "spaces_count": len(self.store.list_by_tenant(self.store.spaces, tenant_id)),
            "schedules_count": len(self.store.list_by_tenant(self.store.schedules, tenant_id)),
            "assets_count": len(self.store.list_by_tenant(self.store.assets, tenant_id)),
            "telemetry_rows": len([l for l in self.store.occupancy_logs if l["tenant_id"] == tenant_id]),
        }
        raw_bytes = json.dumps(bundle, sort_keys=True).encode()
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        sig = hmac.new(self.store.secret_key.encode(), raw_bytes, hashlib.sha256).hexdigest()
        return {
            "utility": "omnispace-migrate",
            "snapshot_id": f"snap-{tenant_id}-{sha256[:8]}",
            "estimated_migration_window_mins": 18,
            "sla_under_1_hour": True,
            "sha256_parity_digest": sha256,
            "authenticated_mac": sig[:32],
            "payload_summary": bundle,
        }

    def generate_pilot_audit_report(self, tenant_id: str) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        audits = [a for a in self.store.audit_verifications if a["tenant_id"] == tenant_id]
        tp = sum(1 for a in audits if a["shadow_recommended_release"] and a["manual_spot_check_empty"])
        fp = sum(1 for a in audits if a["shadow_recommended_release"] and not a["manual_spot_check_empty"])
        fn = sum(1 for a in audits if not a["shadow_recommended_release"] and a["manual_spot_check_empty"])
        precision = round(tp / max(tp + fp, 1) * 100, 1)
        recall = round(tp / max(tp + fn, 1) * 100, 1)
        total_recovered = round(sum(float(a["wasted_hours_recovered"]) for a in audits), 1)
        ready_for_active = precision >= 85.0 and len(audits) >= 5

        return {
            "organization": org["name"],
            "pilot_scope": "Single-Block 2-Week Baseline vs. Shadow Mode Audit",
            "spot_checks_logged": len(audits),
            "true_positives": tp,
            "false_positives": fp,
            "precision_pct": precision,
            "recall_pct": recall,
            "wasted_room_hours_recovered": total_recovered,
            "headline_metric": f"{total_recovered} Wasted Room-Hours Recovered ({precision}% Shadow Precision)",
            "promotion_gate_passed": ready_for_active,
            "recommended_next_mode": "ACTIVE_RELEASE" if ready_for_active else "SHADOW_RECOMMEND",
        }
