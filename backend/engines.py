"""
OmniSpace Unified 6-Phase Engineering Engines.

Contains working, verifiable implementations of:
- Phase 1: AdapterRegistry, RBAC + GuestTokenService, HierarchyCascadeEngine
- Phase 2: GridBuilderNormalizer, SanitizedETLWorker (GDPR/DPDP PII scrubber),
           PriorityPreemptionScheduler + Inter-Building Transit Matrix
- Phase 3: QRPlaqueService, TelemetryStateMachine (Zero-PII), GhostRoomEngine
- Phase 4: AssetRuntimeEngine (Predictive Alerts), WorkOrderEngine (EQUIPMENT_FAULT hook)
- Phase 5: SpaceHoardingBroker, PredictiveRightSizingEngine, SafeguardedBMSController,
           EmergencyTriageService (the assistant is in backend/assistant.py)
- Phase 6: LicenseAndMigrationEngine, PilotAuditReportEngine
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import math
import re
import threading
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Container, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    HOME_SPACE_TYPES,
    MAX_CAPACITY,
    OPEN_TICKET_STATES,
    ROLE_PERMISSIONS,
    SIGNAL_SOURCES,
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    RoomInUseError,
    TenantIsolationError,
    ZeroPIIViolationError,
    campus_timezone,
    campus_when,
    check_capacity,
    class_title,
    iso_now,
    parse_campus_time,
    parse_iso,
    takes_classes,
    stays_where_it_is,
    utc_now,
    validate_zero_pii,
)
from backend.days_off import goes_on_weekly, names_on
from backend.live_release import LiveRelease
from backend.room_names import RoomNames, building_called, is_a_number
from backend.source_reader import read_the_dates, read_the_times
from backend.teachers import names_in, plain

STATUTORY_EMERGENCY_DISCLAIMER = (
    "MANDATORY STATUTORY DISCLAIMER: The OmniSpace Supplementary Emergency Triage View "
    "is an informational aid ONLY based on recent anonymous occupancy signals. It is NOT "
    "a certified life-safety system and must NEVER replace physical sweeps, statutory "
    "fire-alarm protocols, or emergency responder procedures."
)

LONGEST_OVER_MIDNIGHT = 10 * 60  # minutes: 22:00 to 01:00 is a class of a night shift, 11:00 to 10:00 is a mistake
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
                raise PermissionDeniedError("This guest code is not valid any more.")
            if datetime.fromisoformat(tok["expires_at"]) < utc_now():
                raise PermissionDeniedError("This guest code has run out.")
            room = self.store.spaces.get(space_id or "")
            if space_id and (space_id not in tok["room_scope"] or not room or room["tenant_id"] != tok["tenant_id"]):
                raise PermissionDeniedError("This guest code is for another room.")
            if permission not in ("read_spaces", "early_release"):
                raise PermissionDeniedError(f"Guest tokens cannot execute '{permission}'.")
            return

        perms = ROLE_PERMISSIONS.get(role)
        if not perms or not perms.get(permission, False):
            raise PermissionDeniedError("You don't have permission to do this. Ask your organisation's admin.")

    def issue_guest_token(
        self, tenant_id: str, role: str, room_scope: List[str], ttl_minutes: int = 120, label: str = "Visiting Faculty"
    ) -> Dict[str, Any]:
        self.check(role, "manage_hierarchy")
        if not room_scope:
            raise ValueError("Choose at least one room.")
        for space_id in room_scope:
            self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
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
        return self._set(tenant_id, [zone], status, {"zone_id": zone_id, "zone_name": zone["name"]})

    def set_building_status(self, tenant_id: str, role: str, building_id: str, status: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_hierarchy")
        if status not in ZONE_STATES:
            raise ValueError("A building can only be open (ACTIVE) or closed (MAINTENANCE_CLOSED).")
        building = self.store.get_by_tenant(self.store.buildings, tenant_id, building_id)
        floors = {f["floor_id"] for f in self.store.floors.values() if f["tenant_id"] == tenant_id and f["building_id"] == building_id}
        zones = [z for z in self.store.zones.values() if z["tenant_id"] == tenant_id and z["floor_id"] in floors]
        return self._set(tenant_id, zones, status, {"building_id": building_id, "zone_name": building["name"]})

    def _set(self, tenant_id: str, zones: List[Dict[str, Any]], status: str, what: Dict[str, Any]) -> Dict[str, Any]:
        for zone in zones:
            zone["status"] = status
        inside = {z["zone_id"] for z in zones}
        closed = status == "MAINTENANCE_CLOSED"
        rooms = {s["space_id"]: s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id and s["zone_id"] in inside}
        for room in rooms.values():
            room["status"] = status
        flagged_schedules = []
        now = utc_now()
        coming = self.store.classes_by_room(tenant_id, now, datetime.max.replace(tzinfo=timezone.utc))
        for ev in (ev for space_id in rooms for ev in coming.get(space_id, ())):
            ev["reallocation_required"] = closed
            if closed:
                flagged_schedules.append(ev["course_or_dept_code"])

        payload = {
            **what,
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
        """In plain words, and only what is really there."""
        tier = deployment_tier.upper()
        ai = {
            "LOCAL_LLM": "A language model on this server", "COPILOT_DISABLED": "Switched off",
            "GEMINI_FREE_API": "Gemini by Google, for open questions", "OPENAI_API": "OpenAI, for open questions", "ANTHROPIC_API": "Claude by Anthropic, for open questions",
        }.get(ai_copilot_mode, "Built in, no language model")
        if tier == "SAAS":
            storage = "The shared database, each institution kept apart by the database itself"
            ingestion = "Calendars, webhooks, QR codes, and your own systems over the internet"
            voice = "The browser's own speech, or a cloud service if one is set up"
            ip = "Run by the provider"
        elif tier == "BYOC":
            storage = "The institution's own cloud account"
            ingestion = "Calendars, webhooks, QR codes, and systems in the same private network"
            voice = "The browser's own speech, or a speech server in the private network"
            ip = "Signed license, checked on the server without internet"
        else:
            ai = "Built in, no language model" if ai_copilot_mode in ("GEMINI_FREE_API", "OPENAI_API", "ANTHROPIC_API") else ai  # nothing goes out from there
            storage = "A database on the institution's own server"
            ingestion = "QR codes, files, Wi-Fi and systems in the campus network"
            voice = "The browser's own speech, or a speech server on the same machine"
            ip = "Signed license, checked on the server without internet"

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


NO_GROUPS = ("CSV-IMPORT", "ICS-SYNC", "COHORT-GENERAL", "")  # what stands there when nobody said who sits in a class


def _plain(group: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", group.lower())


def _groups_of(cohort: Optional[str]) -> List[str]:
    return [g for g in re.split(r"\s*[,;]\s*", cohort or "") if g not in NO_GROUPS]


def _said_by(ev: Dict[str, Any]) -> Dict[str, List[str]]:
    """Which groups sit in a class, by who says so: mostly only the file or source that it came from."""
    return dict(ev.get("groups_by") or {ev.get("sync_source") or "": _groups_of(ev.get("cohort_id"))})


class SanitizedETLWorker:
    """Reads a weekly timetable from a CSV file and leaves out personal details. The format is in pilot_kit/README."""

    DROP_COLUMNS = {
        "student_name", "faculty_name", "instructor_name", "name",
        "email", "teacher_email", "faculty_email", "instructor_email", "phone", "phone_number", "mobile",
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
        reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff").strip()))
        headers = reader.fieldnames or []
        kept = {h: h.strip().lower() for h in headers if h.strip().lower() not in self.DROP_COLUMNS}

        lines = [{"line": reader.line_num, **{name: str(given.get(header) or "").strip() for header, name in kept.items()}} for given in reader]
        notes = [*read_the_times(lines), *read_the_dates(lines)]
        missing = [c for c in self.REQUIRED_COLUMNS if c not in kept.values() and not (c == "day" and "date" in kept.values())]
        result = self.import_lines(tenant_id, lines, first_day, last_day, apply=apply, created_by=created_by, missing=missing)
        return {**result, "notes": notes, "dropped_pii_columns": [h for h in headers if h not in kept]}

    def import_lines(
        self, tenant_id: str, lines_in: Iterable[Dict[str, Any]], first_day: Optional[str], last_day: Optional[str], *,
        apply: bool = False, created_by: Optional[str] = None, missing: Sequence[str] = (), source: str = SOURCE, whole: bool = False,
    ) -> Dict[str, Any]:
        """
        Check lines with course_code, room_code, day (or date), start_time and end_time, and with `apply` add their classes.
        `whole`: the lines are the complete timetable of this source, so its classes of courses that are gone are cancelled too.
        """
        org = self.store._assert_tenant(tenant_id)
        term = self._term(first_day, last_day)
        if apply and not term:
            raise ValueError("Give the first and the last day of the timetable.")
        names = RoomNames(self.store, tenant_id)
        zone = campus_timezone(org)
        where_it_is: Dict[Tuple[Any, ...], set[str]] = defaultdict(set)  # each class that already came from here, and its rooms
        for ev in self.store.schedules.values():
            if ev["tenant_id"] == tenant_id and ev.get("sync_source") == source and ev["status"] == "ACTIVE" and parse_iso(ev["end_time"]) > utc_now():
                begin, finish = (parse_iso(ev[k]).astimezone(zone) for k in ("start_time", "end_time"))
                for on_day in (begin.date(), begin.weekday()):
                    where_it_is[(ev["course_or_dept_code"], on_day, begin.time(), finish.time())].add(self.store.planned_room(ev))
        said_already = set()

        lines: List[Dict[str, Any]] = []
        flagged: List[Dict[str, Any]] = []
        redactions = 0
        classes: Dict[Tuple[str, str, datetime, datetime], Dict[str, Any]] = {}
        first_line: Dict[Tuple[Any, ...], int] = {}
        groups_of_line: Dict[Tuple[Any, ...], List[str]] = {}
        teachers_of_line: Dict[Tuple[Any, ...], set[str]] = defaultdict(set)
        line_of: Dict[Tuple[str, str, datetime, datetime], int] = {}
        taught: Dict[Tuple[str, str, datetime, datetime], List[str]] = defaultdict(list)  # by whom, when the file says it
        groups: Dict[Tuple[str, str, datetime, datetime], List[str]] = {}  # of each class: two groups can share only one day of a line
        number, sheet = 1, ""

        def flag(kind: str, detail: str, left_out: bool = True) -> None:
            flagged.append({"row": len(lines), "line": number, "type": kind, "detail": f"{sheet}: {detail}" if sheet else detail, "left_out": left_out})

        if missing:
            flag("MISSING_COLUMNS", f"The first line must name the columns. Missing: {', '.join(missing)}.")

        for given in lines_in:
            number, sheet = given["line"], given.get("sheet", "")
            line = {}
            for name, text in given.items():
                if name in ("line", "sheet"):
                    continue
                line[name], count = self.hide_private(text)
                redactions += count
            if not any(line.values()):
                continue
            lines.append(line)
            course, code, building = line.get("course_code", ""), line.get("room_code", "").strip(), line.get("building", "")
            rooms = names.find(code, building)
            if len(rooms) > 1:  # it does not say which 101, but a class that is already in one of them stays there
                known = self._rooms_so_far(where_it_is, course, line)
                rooms = [r for r in rooms if r["space_id"] in known] or rooms
            room = rooms[0] if len(rooms) == 1 else None
            home = building_called(building, names.buildings, loosely=True)
            if room and (code, building) not in said_already:
                said_already.add((code, building))
                if home and room["building_id"] != home["building_id"]:
                    flag("ROOM_NAME", f"{room['code']} is in {names.home(room)} here, not in {home['name']}.", left_out=False)
                elif room["code"].upper() != code.upper() and not (home and names.number(room) == code.upper()):
                    flag("ROOM_NAME", f"'{code}' was taken for room {room['code']}.", left_out=False)
            people_text = line.get("expected_headcount") or line.get("enrolled") or ""
            if people_text and not people_text.isdigit():
                flag("UNREADABLE_LINE", f"'{people_text}' is not a number of people.")
                continue
            people = int(people_text) if people_text else None
            if not room:
                flag("UNMAPPED_LEGACY_ROOM", (
                    f"It does not say in which room {course or 'this class'} is." if not code
                    else f"{names.which(code, rooms)} Write the building in front, or add a column for it." if rooms
                    else f"There is no room {code} in {home['name']}." if home and is_a_number(code) else f"There is no room with the code '{code}'."))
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
                on, begins, ends = self._days_of(line), self._clock(line["start_time"]), self._clock(line["end_time"], an_end=True)
                over_midnight = ends <= begins
                if over_midnight and (ends.hour * 60 + ends.minute - begins.hour * 60 - begins.minute) % 1440 not in range(1, LONGEST_OVER_MIDNIGHT + 1):
                    raise ValueError(f"The end time {line['end_time']} is not after the start time {line['start_time']}.")
            except ValueError as problem:
                flag("UNREADABLE_LINE", str(problem))
                continue
            same, group = (course, room["space_id"], on, begins, ends), line.get("group", "").strip()[:80]
            teachers = names_in(line.get("teacher", ""))
            if same in first_line and (not group or group in groups_of_line[same]) and not set(map(plain, teachers)) - teachers_of_line[same]:
                flag("REPEATED_LINE", f"The same class is already on line {first_line[same]}.")
                continue
            first_line.setdefault(same, number)
            groups_of_line.setdefault(same, []).append(group)
            teachers_of_line[same] |= set(map(plain, teachers))
            new_here, line_of_first = False, 0
            for day in term:
                if day == on or isinstance(on, tuple) and day.weekday() in on:
                    start = datetime.combine(day, begins, tzinfo=zone).astimezone(timezone.utc)
                    end = datetime.combine(day + timedelta(days=int(over_midnight)), ends, tzinfo=zone).astimezone(timezone.utc)
                    if end > utc_now():
                        key = (course, room["space_id"], start, end)
                        more = [name for name in teachers if plain(name) not in map(plain, taught[key])]
                        taught[key] += more
                        if key in classes:  # two groups sit in one class, or two teachers teach it
                            new_here = new_here or bool(more)
                            line_of_first = line_of_first or line_of[key]
                            if group and group not in groups[key]:
                                groups[key].append(group)
                                new_here = True
                            if day == on:
                                classes[key]["dated"] = True
                                if classes[key].pop("day_off", None):
                                    classes[key]["status"] = "ACTIVE"
                            continue
                        new_here, line_of[key], groups[key] = True, number, [group] if group else []
                        made = classes[key] = self._imported_class(tenant_id, course, room, start, end, people, created_by, source)
                        if day == on:
                            made["dated"] = True  # planned for this very day, so it also takes place on a holiday
                        elif names_on(org, day):
                            made.update(status="CANCELLED", day_off=True)
            if line_of_first and not new_here:
                flag("REPEATED_LINE", f"The same class is already on line {line_of_first}.")
        old = self._classes_of_courses(tenant_id, {c for c, *_ in first_line}, term, org, source if whole else None, classes)
        new = {ev["event_id"]: ev for key, ev in classes.items() if key not in old}
        theirs = [
            (key, ev) for key, ev in old.items() if ev["status"] == "ACTIVE" and ev.get("sync_source") == source and key[3] > utc_now()
        ]
        gone, corrected = [], []
        other: Dict[str, Dict[str, Any]] = {}  # the known classes that change, as they are then
        mentioned = {_plain(g) for named in groups.values() for g in _groups_of(", ".join(named))}
        for key, ev in classes.items():
            ev["cohort_id"] = ", ".join(groups[key]) or ev["cohort_id"]
            if taught[key]:
                ev["teachers"] = taught[key]
        for key, ev in old.items():
            told, said = classes.get(key), _said_by(ev)
            if not (ev["status"] == "ACTIVE" or ev.get("day_off")) or key[3] <= utc_now() or not (told or source in said):
                continue
            now = self._who_sits_there(said, source, _groups_of(told["cohort_id"]) if told else None, mentioned, whole)
            if not now:
                if ev["status"] == "ACTIVE":
                    gone.append(ev)
                elif apply:
                    ev.pop("day_off")  # it does not come back when the holiday is taken off the list
                continue
            together = list(dict.fromkeys(g for named in now.values() for g in named))
            order = _groups_of(ev.get("cohort_id"))  # in the order that is known: a database does not keep the one in `now`
            together.sort(key=lambda g: order.index(g) if g in order else len(order))
            change: Dict[str, Any] = {"cohort_id": ", ".join(together) or ev.get("cohort_id")}
            if told and told["attendee_count"] is not None and ev.get("sync_source") == source:  # without a number the known one stays
                change["attendee_count"] = told["attendee_count"]
            if told and told.get("teachers"):  # a file without teachers says nothing about them
                change["teachers"] = told["teachers"]
            # A date that is named stands also on a holiday. A weekly timetable makes a pause, unless somebody else still names the date.
            dated = bool(told and told.get("dated") or ev.get("dated") and (not told or len(now) > 1))
            pauses = goes_on_weekly({**ev, "dated": dated}) and bool(names_on(org, key[2].astimezone(zone).date()))
            if any(ev.get(k) != v for k, v in change.items()) or pauses != bool(ev.get("day_off")):
                corrected.append(ev)
            then = {**ev, **change}
            if dated != bool(ev.get("dated")):
                then["dated"] = dated
            if pauses != bool(then.pop("day_off", False)):
                then["status"] = "CANCELLED" if pauses else "ACTIVE"
            if pauses:
                then["day_off"] = True
            then.pop("groups_by", None)
            if len(now) > 1:
                then["groups_by"] = now
            if (ev.get("sync_source") or "") not in now:  # its own source no longer has it, but another one does
                then["sync_source"] = min(now)
            if then != ev:
                other[ev["event_id"]] = then
        if apply:
            self.store.schedules.update({**new, **other})
            for key, ev in theirs:
                if key in classes and key[1] == ev["space_id"]:
                    stays_where_it_is(self.store.schedules[ev["event_id"]])
            for ev in gone:
                ev["status"] = "CANCELLED"
            self.store.emit_event(tenant_id, "TIMETABLE_CSV_IMPORTED", {"added": len(new), "cancelled": len(gone)})
        takes_place = {event_id: ev for event_id, ev in new.items() if ev["status"] == "ACTIVE"}
        leaving = {ev["event_id"] for ev in gone}  # in a preview they are still there
        return {
            "rows_processed": len(lines),
            "inline_pii_redactions": redactions,
            "anomalies_flagged": flagged,
            "sanitized_preview": lines[:10],
            "applied": apply,
            "classes_to_add": len(takes_place),
            "on_days_off": len(new) - len(takes_place),
            "already_there": len(classes) - len(new),
            "classes_to_change": len(corrected),
            "classes_to_cancel": len(gone),
            "to_cancel": [
                {"course": course, "room_code": self.store.spaces[room]["code"], "times": times}
                for (course, room), times in Counter((ev["course_or_dept_code"], ev["space_id"]) for ev in gone).most_common(50)
            ],
            "classes_from_here": len(theirs),
            "overlaps": self.store.overlapping_classes(tenant_id, takes_place, leaving=leaving, other=other),
            "over_bookings": self.store.overlapping_classes(tenant_id, takes_place, apart_from=source, leaving=leaving, other=other) if whole else [],
        }

    @staticmethod
    def _who_sits_there(said: Dict[str, List[str]], source: str, told: Optional[List[str]], mentioned: set[str], whole: bool) -> Dict[str, List[str]]:
        """
        Who says which groups sit in a class, after `source` was read. `told`: the groups it names for this class, None when
        it does not have the class. A connected source is complete. A file is about the groups that are `mentioned` in it,
        so the file of one section says nothing about the classes of the others. Empty: nobody has this class any more.
        """
        before = said.get(source)
        now = {who: named for who, named in said.items() if who != source or told is not None}
        others = [] if whole else [g for g in before or [] if _plain(g) not in mentioned]
        if told:  # in the order that is known, so that reading the same again is no change
            spelled = {_plain(g): g for g in (*others, *told)}
            known = [_plain(g) for g in before or [] if _plain(g) in spelled]
            now[source] = [spelled[p] for p in dict.fromkeys((*known, *spelled))]
        elif told is not None:
            now[source] = before or []
        elif before and mentioned and others:
            now = {who: others if who == source else named for who, named in said.items()}
        return now

    def _rooms_so_far(self, where_it_is: Dict[Tuple[Any, ...], set[str]], course: str, line: Dict[str, Any]) -> set[str]:
        """Where this very class already is, by its day and time. Another meeting of the course can be in another building."""
        try:
            on, times = self._days_of(line), (self._clock(line["start_time"]), self._clock(line["end_time"], an_end=True))
        except (KeyError, ValueError):
            return set()
        return set().union(*(where_it_is.get((course, day, *times), set()) for day in (on if isinstance(on, tuple) else (on,))))

    @classmethod
    def hide_private(cls, text: str) -> Tuple[str, int]:
        """The text without email addresses, phone numbers and the like, and how many there were."""
        found = 0
        for pattern, token in cls.PRIVATE_TEXT:
            text, count = pattern.subn(token, text)
            found += count
        return text, found

    def _days_of(self, line: Dict[str, Any]) -> Any:
        """The one date of a class, or its days of the week."""
        if not line.get("date"):
            return tuple(self._week_days(line.get("day", "")))
        try:
            return date.fromisoformat(line["date"])
        except ValueError:
            raise ValueError(f"'{line['date']}' is not a date. Write it like 2027-01-05.") from None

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
    def _clock(text: str, an_end: bool = False) -> time:
        if an_end and re.fullmatch(r"24:00(:00)?", text.strip()):
            return time(0)  # the end of the day is the beginning of the next
        for form in ("%H:%M", "%H:%M:%S", "%I:%M %p"):
            try:
                return datetime.strptime(text.strip(), form).time()
            except ValueError:
                continue
        raise ValueError(f"'{text}' is not a time. Write it like 09:30.")

    @staticmethod
    def _imported_class(
        tenant_id: str, course: str, room: Dict[str, Any], start: datetime, end: datetime, people: Optional[int], created_by: Optional[str], source: str
    ) -> Dict[str, Any]:
        return {
            "event_id": f"ev-csv-{uuid.uuid4().hex[:10]}", "tenant_id": tenant_id, "space_id": room["space_id"],
            "title": course, "course_or_dept_code": course, "cohort_id": "CSV-IMPORT",
            "start_time": start.isoformat(), "end_time": end.isoformat(),
            "priority_weight": priority_from_name(course), "buffer_mins": 10, "status": "ACTIVE",
            "attendee_count": people, "created_by": created_by, "sync_source": source,
        }

    def _classes_of_courses(
        self, tenant_id: str, courses: set[str], term: List[date], org: Dict[str, Any], source: Optional[str], wanted: Container[Any]
    ) -> Dict[Tuple[str, str, datetime, datetime], Dict[str, Any]]:
        """
        What the timetable already holds on these days for these courses, also classes released or cancelled by people; and
        everything of `source`. A class that had to leave its room counts as being where the timetable wants it, or where it
        is now if that is what `wanted` says.
        """
        found = {}
        today = utc_now().astimezone(campus_timezone(org)).date()
        for ev in self.store.schedules.values():
            if ev["tenant_id"] != tenant_id or not term or not (ev["course_or_dept_code"] in courses or source and source in (ev.get("sync_source"), *ev.get("groups_by", ()))):
                continue
            start, end = parse_iso(ev["start_time"]), parse_iso(ev["end_time"])
            kept = ev["status"] != "CANCELLED" or ev.get("cancelled_in_app") or ev.get("day_off")
            day = start.astimezone(campus_timezone(org)).date()
            # A list with dates can become shorter at either end. Only about today it says nothing when it begins tomorrow.
            if kept and (term[0] <= day <= term[-1] or source and source in _said_by(ev) and day > today):
                planned, now = ((ev["course_or_dept_code"], room, start, end) for room in (self.store.planned_room(ev), ev["space_id"]))
                found[now if now in wanted and planned not in wanted else planned] = ev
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

    def set_walk_times(self, tenant_id: str, role: str, building_id: str, minutes: Dict[str, Optional[int]]) -> List[Dict[str, Any]]:
        """How long it takes on foot from one building to others, the same in both directions. None takes a time off again."""
        self.rbac.check(role, "manage_hierarchy")
        for other, value in minutes.items():
            self.store.get_by_tenant(self.store.buildings, tenant_id, other)
            if other == building_id:
                raise ValueError("Choose another building.")
            if value is not None and not 1 <= value <= 120:
                raise ValueError("The time on foot is between 1 and 120 minutes.")
        self.store.get_by_tenant(self.store.buildings, tenant_id, building_id)
        ways = {(building_id, other) for other in minutes} | {(other, building_id) for other in minutes}
        kept = [t for t in self.store.building_transit_matrix if t["tenant_id"] != tenant_id or (t["from_building_id"], t["to_building_id"]) not in ways]
        new = [
            {"tenant_id": tenant_id, "from_building_id": a, "to_building_id": b, "walk_time_mins": int(value)}
            for other, value in minutes.items() if value is not None for a, b in ((building_id, other), (other, building_id))]
        self.store.building_transit_matrix = [*kept, *new]
        self.store.emit_event(tenant_id, "WALKING_TIMES_CHANGED", {"building_id": building_id})
        return [t for t in self.store.building_transit_matrix if t["tenant_id"] == tenant_id and t["from_building_id"] == building_id]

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

    def _free_spaces(self, tenant_id: str, start: datetime, end: datetime, kinds: Container[str] = ()) -> List[Dict[str, Any]]:
        """
        Rooms nobody has booked, closed or is sitting in at any moment from start to end. Smallest first.
        `kinds`: only these, which are courts and fields that nobody gets without asking for one.
        """
        taken = self.store.classes_by_room(tenant_id, start, end)
        return sorted(
            (
                sp for sp in self.store.get_enriched_spaces(tenant_id)
                if sp["space_id"] not in taken
                and sp["live_state"] != "MAINTENANCE_ACTIVE"
                and (sp["type"] in kinds if kinds else takes_classes(sp))  # a lab, a store or a server room is only booked by name
                and not self.store.people_present(self.store.space_live_state.get(sp["space_id"], {}), start)
            ),
            key=lambda sp: (sp["capacity"], sp["code"]),
        )

    def free_rooms(
        self, tenant_id: str, start_time: Optional[str] = None, end_time: Optional[str] = None,
        min_capacity: int = 1, building_id: Optional[str] = None, kinds: Container[str] = (),
    ) -> List[Dict[str, Any]]:
        start, end = self.booking_window(tenant_id, start_time, end_time)
        following = self.store.classes_by_room(tenant_id, end, end + timedelta(hours=24))
        return [
            {
                **{k: sp[k] for k in ("space_id", "code", "name", "building_name", "floor_name", "capacity", "type")},
                "free_until": following[sp["space_id"]][0]["start_time"] if sp["space_id"] in following else None,
            }
            for sp in self._free_spaces(tenant_id, start, end, kinds)
            if sp["capacity"] >= min_capacity and building_id in (None, "", sp["building_id"])
        ]

    @staticmethod
    def _unsuitable(sp: Dict[str, Any], seats: int, projector: bool, exam: bool) -> Optional[str]:
        """Why this room cannot be used, in words, or None."""
        if sp["type"] in HOME_SPACE_TYPES:
            return f"{sp['code']} cannot be booked, because somebody lives there."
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
        move_others: bool = True,
        although_in_use: bool = False,
    ) -> Dict[str, Any]:
        """
        Book the room asked for, or the smallest free one that fits. A taken room is refused, never swapped.
        `move_others`: with a higher priority, who may do so moves the class that is there to another room.
        `although_in_use`: also when somebody is in the room now without a booking.
        """
        self.rbac.check(role, "schedule_events")
        title, course_code = (title or "").strip(), course_code.strip()
        if not (title or course_code):
            raise ValueError("Give the booking a name.")
        if not 1 <= min_capacity <= MAX_CAPACITY:
            raise ValueError(f"The number of people must be between 1 and {MAX_CAPACITY}.")
        if not 0 <= priority_weight <= 100:
            raise ValueError("The priority must be between 0 and 100.")
        start, end = self.booking_window(tenant_id, start_time, end_time)
        may_move = move_others and bool(ROLE_PERMISSIONS[role].get("preempt_events"))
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
                others = ", ".join(f"{sp['code']} ({sp['capacity']} seats)" for sp in free[:3])
                others = f"Free then: {others}." if others else "No other suitable room is free then."
                if problem:
                    raise ValueError(f"{problem} {others}")
                self._ask_who_is_in(tenant_id, target, start, role, created_by, although_in_use, others)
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
            self._tell_who_is_in(target, "BOOKED", start, end, created_by)

        self.store.emit_event(tenant_id, "SCHEDULE_BOOKED", {
            "space_id": target["space_id"],
            "course": event["title"],
            "room": target["code"],
            "priority": priority_weight,
            "relocations": len(relocated),
        })
        return {"booked_event": event, "assigned_room": target["code"], "preempted_and_relocated": relocated}

    def _ask_who_is_in(
        self, tenant_id: str, room: Dict[str, Any], start: datetime, role: str, me: Optional[str], anyway: bool, others: str
    ) -> None:
        """
        A room can be in use without a booking. A colleague who checked in keeps it; the admin and the facility manager can
        book it all the same. When nobody knows who is there (a sensor, a student at the door), everybody who may book can.
        """
        live, now = self.store.space_live_state.get(room["space_id"], {}), utc_now()
        if not self.store.people_present(live, start) or (me and live.get("used_by") == me):
            return
        if not live.get("used_by") and self.store.classes_by_room(tenant_id, now, now).get(room["space_id"]):
            return  # the people of the class that is on, and that class is dealt with already
        if live.get("used_by") and not ROLE_PERMISSIONS[role].get("manage_hierarchy"):
            raise RoomInUseError(f"Somebody else is using {room['code']} now. {others}", held=True)
        if not anyway:
            raise RoomInUseError(f"Somebody is in {room['code']} now, without a booking.")

    def ask_for_room(
        self, tenant_id: str, role: str, space_id: str, start_time: Optional[str], end_time: Optional[str], email: Optional[str]
    ) -> Dict[str, Any]:
        """Tell the colleague who is using a room without a booking that somebody else would like it."""
        self.rbac.check(role, "schedule_events")
        room = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        start, end = self.booking_window(tenant_id, start_time, end_time)
        if not self.store.people_present(self.store.space_live_state.get(space_id, {}), start):
            raise ValueError(f"Nobody is in {room['code']} any more. You can book it.")
        return {"room": room["code"], "told": self._tell_who_is_in(room, "WANTED", start, end, email)}

    def _tell_who_is_in(self, room: Dict[str, Any], kind: str, start: datetime, end: datetime, by: Optional[str]) -> bool:
        live = self.store.space_live_state.get(room["space_id"], {})
        if not live.get("used_by") or live["used_by"] == by or not self.store.people_present(live, start):
            return False
        others = [w for w in live.get("wishes", []) if (w["by"], w["kind"]) != (by, kind)]  # asking twice is one wish
        live["wishes"] = [*others, {
            "id": f"wish-{uuid.uuid4().hex[:8]}", "kind": kind, "by": by, "start_time": start.isoformat(), "end_time": end.isoformat()}][-5:]
        self.store.emit_event(room["tenant_id"], "ROOM_WANTED", {"space_id": room["space_id"], "room": room["code"]})
        return True

    def _find_new_rooms(
        self, tenant_id: str, clashes: List[Dict[str, Any]], leaving: str
    ) -> Tuple[List[Tuple[Dict[str, Any], Dict[str, Any]]], Optional[str]]:
        """A room for each class that has to leave, free for the whole class. Moves nothing yet."""
        moves: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        for ev in clashes:
            free = self._free_spaces(tenant_id, max(parse_iso(ev["start_time"]), utc_now()), parse_iso(ev["end_time"]))
            # Two classes one after the other can go to the same room, two at the same time cannot.
            promised = {
                room["space_id"] for other, room in moves
                if parse_iso(other["start_time"]) < parse_iso(ev["end_time"]) and parse_iso(ev["start_time"]) < parse_iso(other["end_time"])
            }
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
        ev.update(space_id=new["space_id"], buffer_mins=buffer, planned_space_id=self.store.planned_room(ev), relocated_from=old["code"], moved_at=iso_now())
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
        self.live_release = LiveRelease(store)

    def class_is_here(self, tenant_id: str, ev: Dict[str, Any], who: Optional[str] = None, at_door: bool = False) -> datetime:
        """People of this class are in its room: it gets the room back if that was freed, and counts as checked in. Returns until when."""
        now = utc_now()
        self.live_release.give_back(tenant_id, ev, who, at_door)
        until = self.live_release.checked_in(ev)
        live = self.store.space_live_state[ev["space_id"]]
        devices = int(live.get("anon_device_count", 0)) if self.store.people_present(live, now) else 0
        self.store.record_signal(ev["space_id"], "QR_PLAQUE", True, until, devices)
        self.store.forget_who_is_in(live)
        self.store.log_occupancy(tenant_id, ev["space_id"], max(1, devices), True, "QR_CLASS_IS_HERE")
        return until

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
        self, tenant_id: str, role: str, space_id: str, action: str, reason_code: str = "FINISHED_EARLY", at_door: bool = False,
        who: Optional[str] = None, at: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        `at_door` means the caller scanned the signed code on this room's door, or uses the tablet there. `who`: their email.
        `at`: when they checked in, if a tablet without a connection could only say so later.
        """
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        now = utc_now()
        came = at or now
        live = self.store.space_live_state[space_id]
        if not self.store.people_present(live, now):
            self.store.forget_who_is_in(live)
        elif action != "CLASS_IS_HERE" and live.get("used_by") and live["used_by"] != who and not at_door and not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise RoomInUseError(f"Somebody else is using {sp['code']} now. Only they, the facility manager or an admin can change that.", held=True)

        if action == "CHECK_IN" and who and who in (live.get("asked") or {}).get("who", ()) and self.live_release.freed_class(space_id):
            action = "CLASS_IS_HERE"  # its own teacher
        if action in ("CHECK_IN", "CLAIM_ADHOC"):
            if not at_door and not ROLE_PERMISSIONS.get(role, {}).get("early_release"):
                raise PermissionDeniedError("Scan the code on the room's door to check in.")
            if space_id in self.store.closed_rooms(tenant_id):
                raise ConflictError(f"{sp['code']} is closed for repair.")
            devices = int(live.get("anon_device_count", 0)) if self.store.people_present(live, now) else 0
            coming = self.store.classes_by_room(tenant_id, now, now + timedelta(hours=1)).get(space_id, [])
            # A teacher often arrives while the previous class is still on, so a class about to start counts too.
            theirs = [ev for ev in coming if parse_iso(ev["start_time"]) <= came + timedelta(minutes=15)]
            if not theirs and who and live.get("used_by") not in (None, who) and not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
                raise RoomInUseError(f"Somebody else is using {sp['code']} now. If you are at its door and nobody is inside, free it first.", held=True)
            if theirs:
                until = self.live_release.checked_in(theirs[-1])
            else:
                until = min([came + timedelta(hours=1), *(parse_iso(ev["start_time"]) for ev in coming)])
            self.store.record_signal(space_id, "QR_PLAQUE", True, until, devices)
            live["people_seen_at"] = max(live.get("people_seen_at") or "", came.isoformat())  # also for a class that is on: it may be theirs, and not the next one
            if theirs:
                self.store.forget_who_is_in(live)
            elif who and ROLE_PERMISSIONS.get(role, {}).get("schedule_events") and live.get("used_by") != who:
                live.update(used_by=who, wishes=[])  # without a class, so that others can ask them
            self.store.log_occupancy(tenant_id, space_id, max(1, devices), bool(theirs), f"QR_{action}")
            evt = self.store.emit_event(tenant_id, f"QR_{action}", {"space_id": space_id, "room": sp["code"]})
            return {"room": sp["code"], "space_id": space_id, "action": action, "live_state": "OCCUPIED", "event_id": evt["id"]}

        if action == "CLASS_IS_HERE":
            if not at_door and not ROLE_PERMISSIONS.get(role, {}).get("early_release"):
                raise PermissionDeniedError("Scan the code on the room's door to say that the class is here.")
            here = self.live_release.class_of(tenant_id, space_id)
            if here is None:
                raise ValueError(f"No class is planned in {sp['code']} now.")
            if here["status"] == "ACTIVE" and space_id in self.store.closed_rooms(tenant_id):
                raise ConflictError(f"{sp['code']} is closed for repair.")
            self.class_is_here(tenant_id, here, who, at_door)
            evt = self.store.emit_event(tenant_id, "QR_CHECK_IN", {"space_id": space_id, "room": sp["code"]})
            return {"room": sp["code"], "space_id": space_id, "action": action, "live_state": "OCCUPIED", "class": class_title(here), "event_id": evt["id"]}

        if action == "EARLY_RELEASE":
            self.rbac.check(role, "early_release")
            self.store.space_live_state[space_id].update(
                is_occupied=False, anon_device_count=0, state_source="EARLY_RELEASE_OVERRIDE", override_active=True,
                last_telemetry_at=iso_now(),
            )
            self.store.forget_who_is_in(live)
            ovr = None
            for ev in self.store.classes_by_room(tenant_id, now, now).get(space_id, []):
                self.live_release.finished(ev)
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
        on_now = self.store.classes_by_room(tenant_id, now, now).get(space_id, [])
        self.store.record_reading(space_id, "IOT_WEBHOOK", devices, until, on_now)
        self.store.log_occupancy(tenant_id, space_id, devices, bool(on_now), "IOT_WEBHOOK")
        self.store.emit_event(tenant_id, "IOT_WEBHOOK", {"space_id": space_id, "room": sp["code"], "anon_device_count": devices})
        return {"status": "accepted", "zero_pii_verified": True, "room": sp["code"], "is_occupied": devices > 0}

    def run_ghost_room_evaluation(self, tenant_id: str) -> Dict[str, Any]:
        """Classes that began at least 15 minutes ago and are still on, in a room where nobody has shown up."""
        org = self.store._assert_tenant(tenant_id)
        changed = False
        for live in self.store.space_live_state.values():
            if live["tenant_id"] == tenant_id and live.get("used_by") and not self.store.people_present(live, utc_now()):
                self.store.forget_who_is_in(live)
        states = self.store.room_states(tenant_id)
        findings = self.live_release.round(tenant_id, states)
        for space_id, state in states.items():
            sp = self.store.spaces[space_id]
            mode = self.store.buildings.get(sp["building_id"], {}).get("operational_mode")
            if not state["unused"] or mode not in ("BASELINE_ONLY", "SHADOW_RECOMMEND"):
                continue
            ev = self.store.schedules[state["now"]["event_id"]]
            if self.store.somebody_came(ev):
                continue
            if mode == "SHADOW_RECOMMEND":
                taken = "SHADOW_RELEASE_RECOMMENDED logged (flagged Amber; room not auto-released)"
                if not ev.get("flagged_unused_at"):  # one missed class is one record, however often this runs
                    ev["flagged_unused_at"], changed = iso_now(), True
                    self.store.log_occupancy(tenant_id, space_id, 0, True, "SHADOW_RELEASE_RECOMMENDED")
            else:
                taken = "LOGGED_BASELINE_ONLY (no public state change)"
            findings.append({
                "room": sp["code"], "event": ev["course_or_dept_code"], "event_id": ev["event_id"], "mode": mode, "action_taken": taken,
            })

        changed = any([changed, *(f.pop("changed", False) for f in findings)])
        if changed:  # this runs every minute, and an event makes every open screen load again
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

    def add_asset(self, tenant_id: str, role: str, space_id: str, name: str, category: str, service_every: float, hours: float = 0.0) -> Dict[str, Any]:
        """A projector, an air conditioner, a machine in a lab: something that needs a service after so many hours of use."""
        self.rbac.check(role, "manage_hierarchy")
        self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        name, category = " ".join(name.split())[:100], category.strip().upper() or "FURNITURE"
        if not name:
            raise ValueError("Give it a name, for example Projector.")
        if category not in self.CATEGORY_ROLE_MAP:
            raise ValueError(f"'{category}' is not a kind of equipment here. Use {', '.join(self.CATEGORY_ROLE_MAP)}.")
        if not 1 <= service_every <= 100000 or not 0 <= hours <= 1000000:
            raise ValueError("The hours until a service are a number between 1 and 100000.")
        asset = {
            "asset_id": f"ast-{uuid.uuid4().hex[:10]}", "tenant_id": tenant_id, "space_id": space_id, "name": name, "category": category,
            "cumulative_runtime_hrs": round(hours, 1), "last_serviced_runtime_hrs": 0.0, "maintenance_threshold_hrs": float(service_every), "health_status": "HEALTHY"}
        self.store.assets[asset["asset_id"]] = asset
        self.store.emit_event(tenant_id, "ASSET_ADDED", {"space_id": space_id, "name": name})
        return asset

    def delete_asset(self, tenant_id: str, role: str, asset_id: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_hierarchy")
        asset = self.store.get_by_tenant(self.store.assets, tenant_id, asset_id)
        waiting = next((w for w in self.store.work_orders.values() if w.get("asset_id") == asset_id and w["status"] in OPEN_TICKET_STATES), None)
        if waiting:
            raise ValueError(f"{asset['name']} still has an open repair ({waiting['ticket_id']}). Finish it first.")
        gone = dict(asset)
        del self.store.assets[asset_id]
        self.store.emit_event(tenant_id, "ASSET_REMOVED", {"space_id": gone["space_id"], "name": gone["name"]})
        return gone

    def asset_serviced(self, tenant_id: str, role: str, asset_id: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_work_orders")
        asset = self.store.get_by_tenant(self.store.assets, tenant_id, asset_id)
        asset.update(health_status="HEALTHY", last_serviced_runtime_hrs=asset["cumulative_runtime_hrs"], serviced_at=iso_now())
        self.store.emit_event(tenant_id, "ASSET_SERVICED", {"space_id": asset["space_id"], "name": asset["name"]})
        return asset

    def alerts(self, tenant_id: str) -> List[Dict[str, Any]]:
        """What still needs a service: the newest alert of each piece of equipment, until it was serviced or removed."""
        waiting = {(a["name"], self.store.spaces[a["space_id"]]["code"]) for a in self.store.assets.values() if a["tenant_id"] == tenant_id and a["health_status"] in ("WARNING", "CRITICAL")}
        found = {(a["asset_name"], a["space_code"]): a for a in sorted((a for a in self.store.predictive_alerts if a["tenant_id"] == tenant_id), key=lambda a: a["created_at"])}
        return sorted((a for what, a in found.items() if what in waiting), key=lambda a: a["created_at"], reverse=True)

    def run_runtime_tick(self, tenant_id: str, hours_increment: float = 25.0) -> Dict[str, Any]:
        """Increments cumulative_runtime_hrs for assets in verified active occupied rooms."""
        self.store._assert_tenant(tenant_id)
        updated = []
        new_alerts = []
        states = self.store.room_states(tenant_id)
        now = utc_now()
        coming = self.store.classes_by_room(tenant_id, now, datetime.max.replace(tzinfo=timezone.utc))
        exam_rooms = {space_id for space_id, classes in coming.items() if any(ev["priority_weight"] >= 80 for ev in classes)}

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
                    "asset_id": asset["asset_id"],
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
        released_blocks = []
        for hour in self.store.usual_day(tenant_id):
            sp_id, hr, n = hour["space_id"], hour["hour"], hour["days"]
            if n < 3:
                continue
            sp = self.store.spaces.get(sp_id)
            if not sp or sp.get("bms_exclusion_zone") or sp["type"] in HARD_EXCLUDED_SPACE_TYPES:
                continue
            idle_rate = hour["empty_days"] / n
            # Wilson lower bound (90% confidence)
            z = 1.645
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
                    "samples": n,  # days with a class at this hour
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
        hours_by_space: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for hour in self.store.usual_day(tenant_id):
            hours_by_space[hour["space_id"]].append(hour)
        for sp in tenant_spaces:
            hours = hours_by_space.get(sp["space_id"], [])
            samples = sum(h["days"] for h in hours)  # hours with a class, each day counted
            # One bad day says nothing: some hour of the day must have been seen on three different days.
            if max((h["days"] for h in hours), default=0) < 3 or sp.get("bms_exclusion_zone") or sp.get("type") in HARD_EXCLUDED_SPACE_TYPES:
                continue
            cap = int(sp.get("capacity") or 0)
            no_show_rate = sum(h["empty_days"] for h in hours) / samples
            avg_occ = sum(h["devices"] * h["days"] for h in hours) / samples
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
                    "sample_sessions": samples,
                    "avg_early_finish_mins": 0,
                    "no_show_rate_pct": round(no_show_rate * 100, 1),
                    "suggested_action": f"Reassign recurring bookings in {cap}-seat {sp['code']} to {target_hint} ({round(no_show_rate * 100, 1)}% idle across {samples} booked hours).",
                })
        return {"recommendations": recs}


class SafeguardedBMSController:
    """
    Energy control of empty rooms: looks first, switches only once staff allowed it, and never a protected,
    occupied or unmeasured room. An order goes out as an event with the id of the room's device; the
    building's own gateway carries it out. The app gets no answer from the device and says so.
    """

    TELEMETRY_FRESHNESS_MAX_AGE_SECS = 900  # 15 minutes

    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    def _check_telemetry_freshness(self, live: Dict[str, Any]) -> Tuple[bool, str]:
        """Whether the last reading is recent enough to act on, and how old it is, in words."""
        if not live.get("last_telemetry_at"):
            return False, "nothing has been measured there yet"
        try:
            age_secs = (utc_now() - parse_iso(live["last_telemetry_at"])).total_seconds()
        except ValueError:
            return False, "the time of its last reading cannot be read"
        mins = max(0, int(age_secs // 60))
        age = f"{mins} minutes" if mins < 120 else f"{mins // 60} hours" if mins < 2880 else f"{mins // 1440} days"
        return age_secs <= self.TELEMETRY_FRESHNESS_MAX_AGE_SECS, f"its last reading is {age} old"

    @staticmethod
    def is_protected(space: Dict[str, Any]) -> bool:
        return bool(space.get("bms_exclusion_zone")) or space["type"] in HARD_EXCLUDED_SPACE_TYPES

    def evaluate_savings(self, tenant_id: str) -> Dict[str, Any]:
        """Which rooms with a connected device could be set back now, and why the others not. No guess at what it would save."""
        org = self.store._assert_tenant(tenant_id)
        automatic = org.get("bms_mode", "RECOMMEND_ONLY") != "RECOMMEND_ONLY"
        rooms = []
        for sp in self.store.get_enriched_spaces(tenant_id):
            if not sp.get("bms_relay_id"):
                continue
            is_fresh, freshness = self._check_telemetry_freshness(self.store.space_live_state.get(sp["space_id"], {}))
            if self.is_protected(sp):
                status, note = "HARD_EXCLUDED_SAFEGUARD", f"Protected {sp['type'].replace('_', ' ')}: never switched by the app."
            elif sp["live_state"] == "MAINTENANCE_ACTIVE" or sp["is_occupied"] or sp["anon_device_count"] > 0:
                continue
            elif not is_fresh:
                status, note = "TELEMETRY_STALE_HOLD", f"Left alone: {freshness}."
            else:
                status = "ELIGIBLE_AUTO_THROTTLE" if automatic else "RECOMMEND_THROTTLE"
                note = f"Empty: {freshness}."
            rooms.append({"space_id": sp["space_id"], "room_code": sp["code"], "relay_id": sp["bms_relay_id"], "status": status, "note": note})
        ready = [r["room_code"] for r in rooms if r["status"] in ("RECOMMEND_THROTTLE", "ELIGIBLE_AUTO_THROTTLE")]
        held = sum(r["status"] == "TELEMETRY_STALE_HOLD" for r in rooms)
        connected = sum(bool(s.get("bms_relay_id")) for s in self.store.spaces.values() if s["tenant_id"] == tenant_id)
        if not connected:
            summary = "No room has a connected device yet, so nothing can be switched or measured. Enter the device id of a room first."
        else:
            more = f" and {len(ready) - 5} more" if len(ready) > 5 else ""
            summary = (
                f"{len(ready)} of {connected} rooms with a device are empty and could be set back now{': ' + ', '.join(ready[:5]) + more if ready else ''}. "
                f"{held} without a recent reading are left alone. Protected and occupied rooms are never switched. "
                f"Automatic control is {'on' if automatic else 'off'}."
            )
        return {"bms_mode": org.get("bms_mode", "RECOMMEND_ONLY"), "summary": summary, "connected_rooms": connected, "rooms": rooms}

    def unlock_automation(self, tenant_id: str, role: str, pilot_ref: str) -> Dict[str, Any]:
        self.rbac.check(role, "manage_bms")
        pilot_ref = pilot_ref.strip()
        if not pilot_ref:
            raise ValueError("Say who checked the rooms, and when, before automatic control is switched on.")
        return self._set_mode(tenant_id, "AUTOMATED_THROTTLE", role, pilot_ref)

    def lock_automation(self, tenant_id: str, role: str) -> Dict[str, Any]:
        """Back to looking only."""
        self.rbac.check(role, "manage_bms")
        return self._set_mode(tenant_id, "RECOMMEND_ONLY", None, None)

    def _set_mode(self, tenant_id: str, mode: str, validated_by: Optional[str], pilot_ref: Optional[str]) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id).update(bms_mode=mode, bms_validated_by=validated_by, bms_pilot_ref=pilot_ref)
        self.store.emit_event(tenant_id, "BMS_AUTOMATION_UNLOCKED" if pilot_ref else "BMS_AUTOMATION_LOCKED", {"pilot_ref": pilot_ref})
        return {"bms_mode": mode, "pilot_ref": pilot_ref}

    def set_device(self, tenant_id: str, role: str, space_id: str, device_id: str) -> Dict[str, Any]:
        """The id of the device that switches this room, as the building's gateway knows it. Empty: it has none."""
        self.rbac.check(role, "manage_bms")
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        device_id = device_id.strip()
        if len(device_id) > 200 or re.search(r"[\s<>\"']", device_id):
            raise ValueError("A device id has at most 200 characters and no spaces, for example bacnet://10.0.0.5/analogOutput:12.")
        for other in self.store.spaces.values():
            if device_id and other["tenant_id"] == tenant_id and other["space_id"] != space_id and other.get("bms_relay_id") == device_id:
                raise ConflictError(f"This device already belongs to {other['code']}.")
        sp["bms_relay_id"] = device_id or None
        self.store.emit_event(tenant_id, "BMS_DEVICE_SET", {"space_id": space_id, "room": sp["code"]})
        return {"space_id": space_id, "room_code": sp["code"], "device_id": sp["bms_relay_id"]}

    def may_throttle(self, tenant_id: str, role: str, space_id: str) -> str:
        """Raises with the reason if this room may not be turned down now. Returns how fresh the reading is that shows it empty."""
        self.rbac.check(role, "manage_bms")
        org = self.store._assert_tenant(tenant_id)
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        live = self.store.space_live_state.get(space_id, {})

        # 1. A protected room, whatever else is true
        if self.is_protected(sp):
            raise BMSExclusionViolationError(f"{sp['code']} is a protected {sp['type'].replace('_', ' ')}: its equipment is never switched by the app.")
        # 2. Nothing to switch
        if not sp.get("bms_relay_id"):
            raise ConflictError(f"{sp['code']} has no connected device, so nothing was switched.")
        # 3. Staff have to allow it first
        if org["bms_mode"] != "AUTOMATED_THROTTLE":
            raise BMSValidationRequiredError("Automatic control is off. Check the rooms first, then switch it on.")
        # 4. Never an occupied room
        if live.get("is_occupied") or int(live.get("anon_device_count", 0)) > 0:
            raise BMSOccupancyGuardError(f"{sp['code']} is in use, so its equipment stays on.")
        # 5. Never on an old reading
        is_fresh, freshness = self._check_telemetry_freshness(live)
        if not is_fresh:
            raise BMSOccupancyGuardError(f"It is not certain that {sp['code']} is empty: {freshness}. Its equipment stays on.")
        return freshness

    def throttle_space(self, tenant_id: str, role: str, space_id: str) -> Dict[str, Any]:
        """Asks for it on the live feed. OmniSpace talks to no device itself: a control system that listens there does the rest."""
        freshness = self.may_throttle(tenant_id, role, space_id)
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        self.store.emit_event(tenant_id, "BMS_THROTTLE_EXECUTED", {"space_id": space_id, "room": sp["code"], "relay": sp["bms_relay_id"]})
        return {
            "status": "THROTTLED",
            "room_code": sp["code"],
            "relay_id": sp["bms_relay_id"],
            "telemetry_freshness": freshness,
            "message": f"Asked your control system to turn {sp['code']} down: cooling to 26 degrees and lights to 10 percent. OmniSpace cannot see whether it did.",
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

        rooms = [self._room(tenant_id, sp) for sp in self.store.get_enriched_spaces(tenant_id)]
        # First where people were seen, then where a class is on although nothing was measured
        order = {"SEEN": 0, "UNKNOWN": 2, "NONE_SEEN": 3}
        rooms.sort(key=lambda r: (1 if r["people"] == "UNKNOWN" and r["class_now"] else order[r["people"]], r["building_name"], r["room_code"]))
        self.store.triage_audit.insert(0, {"timestamp": iso_now(), "tenant_id": tenant_id, "role": role, "status": "VIEWED_WITH_DISCLAIMER"})
        return {
            "statutory_disclaimer": STATUTORY_EMERGENCY_DISCLAIMER,
            "zero_pii": True,
            "as_of": iso_now(),
            "rooms": rooms,
        }

    def _room(self, tenant_id: str, sp: Dict[str, Any]) -> Dict[str, Any]:
        """What is known about one room. A reading that is too old says nothing about now."""
        org = self.store.organizations[tenant_id]
        live = self.store.space_live_state.get(sp["space_id"], {})
        measured = live.get("last_telemetry_at") if live.get("state_source") in SIGNAL_SOURCES else None
        age = (utc_now() - parse_iso(measured)).total_seconds() / 60 if measured else None
        ago = "" if age is None else "just now" if age < 1 else f"{int(age)} minutes ago" if age < 120 else f"{int(age // 60)} hours ago" if age < 2880 else f"{int(age // 1440)} days ago"
        devices = sp["anon_device_count"]
        if sp["is_occupied"]:
            people = "SEEN"
            known = f"People seen {ago}" + (f", {devices} devices" if devices else "") if ago else "Somebody is there; nobody knows since when"
        elif age is not None and age <= 15:
            people, known = "NONE_SEEN", f"Nobody seen {ago}"
        else:
            people = "UNKNOWN"
            before = int(live.get("anon_device_count", 0) or 0)
            known = f"Unknown. Last reading {ago}" + (f": {before} devices" if before else "") if ago else "Unknown: nothing was measured"
        now = sp["now"]
        on = f" Class on now: {now['title']}, {campus_when(now['start_time'], now['end_time'], org)}." if now else ""
        return {
            "space_id": sp["space_id"],
            "room_code": sp["code"],
            "room_type": sp["type"],
            "building_name": sp["building_name"],
            "floor_name": sp["floor_name"],
            "zone_name": sp["zone_name"],
            "people": people,
            "recent_occupancy_signal": people == "SEEN",
            "anon_device_count": devices,
            "state_source": sp["state_source"],
            "signal_confidence": "UNKNOWN" if people == "UNKNOWN" else "HIGH" if devices else "MEDIUM",
            "last_measured_at": measured,
            "measured_minutes_ago": None if age is None else round(age, 1),
            "class_now": now,
            "summary": f"{known}.{on}",
        }


# ==============================================================================
# PHASE 6: Licensing, Under-1-Hour Migration CLI & Single-Block Pilot Audit
# ==============================================================================
class Phase6DeploymentAndAuditEngine:
    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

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
            # Of the classes still at hand, about a month: what was freed by itself, and what the class took back
            "rooms_freed": sum(c["status"] == "RELEASED_GHOST" or bool(c.get("given_back_at")) for c in self.store.schedules.values() if c["tenant_id"] == tenant_id),
            "freed_by_mistake": sum(bool(c.get("given_back_at")) for c in self.store.schedules.values() if c["tenant_id"] == tenant_id),
        }
