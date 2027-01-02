"""
OmniSpace Unified Multi-Tenant Core Store & Domain Models (Phases 1-6).

Enforces:
- Mandatory tenant_id scoping (mirrors PostgreSQL Row-Level Security).
- Strict zero-PII segregation for occupancy telemetry (GDPR & India DPDP Act).
- Cascading spatial hierarchy: Campus -> Building -> Floor -> Zone -> Space.
- RBAC permissions_json & auto-expiring room-scoped guest_tokens.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import uuid
from contextvars import ContextVar
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Container, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from backend.amenities import PLACE_DETAILS, shown
from backend.layout import PARTS, class_ids, current_work, empty_data
from backend.occupancy import LOOK_BACK_DAYS, USUAL_DAY_COLUMNS, per_hour, usual_day
from backend.room_names import in_front

STATE_COLOURS = {
    "AVAILABLE": "#10B981",
    "BOOKED": "#8B5CF6",  # a class is on, nobody has checked in
    "OCCUPIED": "#3B82F6",
    "GHOST_CANDIDATE": "#F59E0B",  # a class is on, but nobody came
    "MAINTENANCE_ACTIVE": "#EF4444",
}
UNUSED_AFTER = timedelta(minutes=15)
READING_COUNTS_AFTER = timedelta(minutes=5)  # what a sensor sees two minutes after the bell says nothing about this class yet
SENSORS = ("WIFI_SNMP", "IOT_WEBHOOK")
SIGNAL_SOURCES = ("QR_PLAQUE", *SENSORS)
OPEN_TICKET_STATES = ("OPEN", "IN_PROGRESS")
MAX_CAPACITY = 5000
BUILDING_DETAILS = ("address", "latitude", "longitude", "entrance_landmark", "accessibility_notes", "corridor_layout", "department", *PLACE_DETAILS)

PII_FORBIDDEN_KEYS = {
    "name", "full_name", "student_name", "employee_name", "faculty_name",
    "patient_name", "patient_id", "mrn", "diagnosis", "medical_record",
    "visitor_name", "visitor_phone", "visitor_email", "dob", "date_of_birth",
    "national_id", "license_plate",
    "email", "email_address", "phone", "phone_number", "mobile",
    "mac", "mac_address", "aadhaar", "aadhaar_no", "ssn", "pan", "pan_no",
    "user_id", "student_id", "employee_id", "roll_no", "ip_address",
}

# Rooms for something else than a class.
# Booked for sport and events, by who asks for it, never for a class by itself.
LEISURE_SPACE_TYPES = {"sports_court", "playing_field", "swimming_pool", "gym", "open_air_stage", "event_lawn"}
HOME_SPACE_TYPES = {"hostel_room"}  # somebody lives there: not booked, and air and power are never switched off
OTHER_SPACE_TYPES = {"office", "faculty_office", "library", "canteen", "cafeteria", "washroom", "guest_room"} | LEISURE_SPACE_TYPES | HOME_SPACE_TYPES

HARD_EXCLUDED_SPACE_TYPES = {
    "wet_lab", "cold_storage", "server_room",
    "icu", "operating_theatre", "ot", "negative_pressure_room",
}

STORAGE_SPACE_TYPES = {
    "storage_room", "dry_storage", "cold_storage", "archive_vault",
    "equipment_store", "pharmacy_store", "janitor_closet", "pantry_store",
}

UTILITY_SPACE_TYPES = {
    "electrical_room", "hvac_ahu", "ups_battery", "fire_pump_room",
    "water_utility", "generator_room", "telecom_idf", "waste_shaft",
    "mechanical_floor", "server_room",
}

# What a room can have, and a class can ask for. The key is in the room's "tags"; for the projector it is "has_projector".
EQUIPMENT = {
    "projector": "Projector", "smartboard": "Smartboard", "av_mic": "Microphone", "workstations": "Computers", "exam_desks": "Exam desks",
    "lab_apparatus": "Lab equipment", "fume_hood": "Fume hood", "video_call": "Video calls", "air_conditioning": "Air conditioning",
}


def equipment_of(space: Dict[str, Any]) -> set[str]:
    return {t for t in space.get("tags") or () if t in EQUIPMENT and t != "projector"} | ({"projector"} if space.get("has_projector") else set())


def for_teaching(space: Dict[str, Any]) -> bool:
    """Do its seats count when an institution asks how many students it can teach? Labs do; a canteen, a court or a hostel does not."""
    return space["type"] not in STORAGE_SPACE_TYPES | UTILITY_SPACE_TYPES | OTHER_SPACE_TYPES | {"icu", "operating_theatre", "ot", "negative_pressure_room"} and space.get("unit_category", "ROOM") not in ("STORAGE", "UTILITY")


def capacity_in(space: Dict[str, Any]) -> str:
    """What is counted in a room: beds in a hostel, people on a court, otherwise seats."""
    return "beds" if space["type"] in HOME_SPACE_TYPES | {"guest_room"} else "people" if space["type"] in LEISURE_SPACE_TYPES - {"open_air_stage"} else "seats"


def takes_classes(space: Dict[str, Any]) -> bool:
    """Is this a room that can be given to a class without anybody asking for it by name? Not a lab, a store or a technical room."""
    return space["type"] not in HARD_EXCLUDED_SPACE_TYPES | STORAGE_SPACE_TYPES | UTILITY_SPACE_TYPES | OTHER_SPACE_TYPES and space.get("unit_category", "ROOM") not in ("STORAGE", "UTILITY")

ROLE_PERMISSIONS: Dict[str, Dict[str, Any]] = {
    "CENTRAL_ADMIN": {
        "read_spaces": True,
        "write_spaces": True,
        "manage_hierarchy": True,
        "schedule_events": True,
        "preempt_events": True,
        "early_release": True,
        "manage_work_orders": True,
        "run_analytics": True,
        "manage_bms": True,
        "view_triage": True,
        "manage_pilot": True,
    },
    "FACILITY_MANAGER": {
        "read_spaces": True,
        "write_spaces": True,
        "manage_hierarchy": True,
        "schedule_events": True,
        "preempt_events": False,
        "early_release": True,
        "manage_work_orders": True,
        "run_analytics": True,
        "manage_bms": True,
        "view_triage": True,
        "manage_pilot": False,
    },
    "INSTRUCTOR": {
        "read_spaces": True,
        "write_spaces": False,
        "manage_hierarchy": False,
        "schedule_events": True,
        "preempt_events": False,
        "early_release": True,
        "manage_work_orders": False,
        "run_analytics": False,
        "manage_bms": False,
        "view_triage": False,
        "manage_pilot": False,
    },
    "STANDARD_USER": {
        "read_spaces": True,
        "write_spaces": False,
        "manage_hierarchy": False,
        "schedule_events": False,
        "preempt_events": False,
        "early_release": False,
        "manage_work_orders": False,
        "run_analytics": False,
        "manage_bms": False,
        "view_triage": False,
        "manage_pilot": False,
    },
}


# Platform-level and infrastructure admins can do everything an organisation admin can.
for _admin_role in ("MASTER_OWNER", "MASTER_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN"):
    ROLE_PERMISSIONS[_admin_role] = ROLE_PERMISSIONS["CENTRAL_ADMIN"]


# Demo mappings for the two sample organisations
DEFAULT_AP_MAPPINGS: Dict[str, Dict[str, str]] = {
    "horizon-univ": {
        "AP-EAST-LH204": "sp-lh204",
        "AP-EAST-SH201": "sp-sh201",
        "AP-EAST-SH202": "sp-sh202",
        "AP-EAST-SH203": "sp-sh203",
        "AP-EAST-LAB205": "sp-lab205",
        "AP-WEST-WH101": "sp-wh101",
    },
    "apex-coaching": {
        "AP-APEX-101": "sp-ap101",
        "AP-APEX-102": "sp-ap102",
    },
}


class PermissionDeniedError(Exception):
    """Raised when RBAC or guest token scope blocks an operation."""


class ConflictError(Exception):
    """The change clashes with something that is already there."""


class RoomInUseError(ValueError):
    """Somebody is in the room now, without a booking. `held`: a colleague is, so it is theirs; otherwise it can be booked all the same."""

    def __init__(self, text: str, held: bool = False) -> None:
        super().__init__(text)
        self.held = held


class ZeroPIIViolationError(Exception):
    """Raised when PII fields are detected in a zero-PII telemetry payload."""


class TenantIsolationError(Exception):
    """Raised when a cross-tenant access is attempted."""


DEFAULT_TIMEZONE = "Asia/Kolkata"


def campus_timezone_name(org: Optional[Dict[str, Any]] = None) -> str:
    """The organisation's own time zone, or CAMPUS_TIMEZONE (India by default)."""
    name = str((org or {}).get("timezone") or os.getenv("CAMPUS_TIMEZONE", "").strip() or DEFAULT_TIMEZONE)
    try:
        ZoneInfo(name)
        return name
    except Exception:
        return DEFAULT_TIMEZONE


def campus_timezone(org: Optional[Dict[str, Any]] = None) -> tzinfo:
    try:
        return ZoneInfo(campus_timezone_name(org))
    except Exception:  # no time zone data on this machine
        return timezone(timedelta(hours=5, minutes=30), "IST")


def parse_iso(value: Any) -> datetime:
    """Read an ISO time, treating one without an offset as UTC."""
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_campus_time(value: Any, org: Optional[Dict[str, Any]] = None) -> datetime:
    """Read a time a person or a file gave: without a zone it means campus time. Returned in UTC."""
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"'{value}' is not a date and time. Write it like 2027-01-05T09:00.") from None
    if dt.tzinfo:
        return dt.astimezone(timezone.utc)
    zone = campus_timezone(org)
    at = dt.replace(tzinfo=zone).astimezone(timezone.utc)
    if at.astimezone(zone).replace(tzinfo=None) != dt:  # the hour that is left out when summer time begins. Another hour than the one asked for is not booked in silence
        later = at
        while (later - timedelta(minutes=1)).astimezone(zone).utcoffset() == at.astimezone(zone).utcoffset():
            later -= timedelta(minutes=1)
        raise ValueError(f"There is no {dt:%H:%M} on {dt.day} {dt:%B}: the clocks go forward then. Choose a time from {later.astimezone(zone):%H:%M}.")
    return at


def campus_when(start: Any, end: Any, org: Optional[Dict[str, Any]] = None) -> str:
    """A time span in words, in campus time: 'Tue 5 Jan, 09:00 to 10:30'."""
    zone = campus_timezone(org)
    first, last = parse_iso(start).astimezone(zone), parse_iso(end).astimezone(zone)
    until = f"{last:%H:%M}" if last.date() == first.date() else f"{last:%a} {last.day} {last:%b}, {last:%H:%M}"
    return f"{first:%a} {first.day} {first:%b}, {first:%H:%M} to {until}"


def corridor_rows(rooms: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The rooms of one floor on each side of its corridor, in order: the upper and the lower half of the plan."""
    rects = {id(r): r["rect"] for r in rooms if isinstance(r.get("rect"), dict) and "x" in r["rect"] and "y" in r["rect"]}
    middle = max([420.0, *(float(rc["y"]) + float(rc.get("h", 140)) + 32.0 for rc in rects.values())]) / 2.0
    upper: List[Dict[str, Any]] = []
    lower: List[Dict[str, Any]] = []
    for room in rooms:
        rect, wing = rects.get(id(room)), room.get("wing_preference")
        if wing in ("NORTH", "SOUTH"):
            row = upper if wing == "NORTH" else lower
        elif rect:
            row = upper if float(rect["y"]) + float(rect.get("h", 140)) / 2.0 < middle else lower
        else:
            row = upper if len(upper) <= len(lower) else lower
        row.append(room)
    for row in (upper, lower):
        if any(id(r) in rects for r in row):
            row.sort(key=lambda r: (float(rects.get(id(r), {}).get("x", 0)), r["code"]))
    return upper, lower


def sensors_that_work(live: Dict[str, Any]) -> List[str]:
    """The kinds of sensors that have seen people in this room and have not missed a class since."""
    works = live.get("sensor_works")
    return list(SENSORS) if works is True else list(works or [])  # it was only yes or no before


# Who is asking, if it is somebody who does not get the free text of staff: a student ("their@address") or a tablet at a door ("").
# None is everybody else, also the server itself. Set for each request in backend/deps.py.
_outsider: ContextVar[Optional[str]] = ContextVar("outsider", default=None)
_FREE_TEXT = frozenset({"course", "course_or_dept_code", "event", "class", "title", "description", "text", "notification"})
REPAIR_FOR_STUDENTS = ("ticket_id", "tenant_id", "space_id", "space_code", "asset_id", "assigned_role", "status", "priority", "closes_room", "created_at", "resolved_at", "sla_due_at", "sla_status")


def note_outsider(email: Optional[str]) -> None:
    _outsider.set(email)


def outsider() -> Optional[str]:
    return _outsider.get()


def class_title(ev: Dict[str, Any]) -> str:
    """What somebody typed when they booked a room can name a person ("Counselling Farida"), so only staff and whoever typed it read it."""
    me = _outsider.get()
    typed = ev.get("created_by") and not (ev.get("sync_source") or ev.get("exam_plan_id") or ev.get("room_plan_id") or str(ev.get("event_id", "")).startswith("ev-csv-"))
    if me is not None and typed and ev["created_by"] != me:
        return "Booked"
    return str(ev.get("title") or ev.get("course_or_dept_code") or "Booked")


def repair_shown(ticket: Dict[str, Any]) -> Dict[str, Any]:
    """Students see that a room has a repair and how far it is, not what somebody wrote about it or who took it on."""
    return ticket if _outsider.get() is None else {**{k: ticket[k] for k in REPAIR_FOR_STUDENTS if k in ticket}, "description": "Reported for repair"}


def event_for_outsiders(evt: Dict[str, Any]) -> Dict[str, Any]:
    """The news without what somebody typed. The page only uses it to know what has changed."""
    payload = evt.get("payload")
    return {**evt, "payload": {k: "a booking" if k in _FREE_TEXT else v for k, v in payload.items()}} if isinstance(payload, dict) else evt


def event_shown(evt: Dict[str, Any]) -> Dict[str, Any]:
    return evt if _outsider.get() is None else event_for_outsiders(evt)


def class_summary(ev: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if ev is None:
        return None
    return {"event_id": ev["event_id"], "title": class_title(ev), "start_time": ev["start_time"], "end_time": ev["end_time"]}


def stays_where_it_is(ev: Dict[str, Any]) -> None:
    """The timetable itself says the class is in this room now, so it no longer counts as moved."""
    for name in ("planned_space_id", "relocated_from"):
        ev.pop(name, None)


def check_capacity(seats: int) -> None:
    if not 1 <= seats <= MAX_CAPACITY:
        raise ValueError(f"The number of seats must be between 1 and {MAX_CAPACITY}.")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


def validate_zero_pii(payload: Dict[str, Any]) -> None:
    """Recursively reject any PII keys from telemetry payloads."""
    for k, v in payload.items():
        if str(k).lower() in PII_FORBIDDEN_KEYS:
            raise ZeroPIIViolationError(
                f"Zero-PII policy violation: forbidden field '{k}' in telemetry payload."
            )
        if isinstance(v, dict):
            validate_zero_pii(v)


class OmniSpaceStore:
    """
    Multi-tenant in-memory operational store mirroring PostgreSQL RLS + TimescaleDB.
    Every query and mutation requires an explicit tenant_id.

    Its collections are listed in backend/layout.py. During a request or a job, `store.spaces` and the
    others are that request's private copies, which backend/persistence.py saves when it is done.
    """

    def __init__(self) -> None:
        self.shared_data: Dict[str, Any] = empty_data()
        self.persistence: Any = None  # set once this store is saved in a database
        jwt_secret = os.getenv("JWT_SECRET", "").strip()
        if jwt_secret:
            self.secret_key = hashlib.sha256(f"omnispace-signing:{jwt_secret}".encode("utf-8")).hexdigest()
        else:
            self.secret_key = secrets.token_hex(32)
        self.organizations: Dict[str, Dict[str, Any]] = {}
        self.campuses: Dict[str, Dict[str, Any]] = {}
        self.buildings: Dict[str, Dict[str, Any]] = {}
        self.floors: Dict[str, Dict[str, Any]] = {}
        self.zones: Dict[str, Dict[str, Any]] = {}
        self.spaces: Dict[str, Dict[str, Any]] = {}
        self.ap_mappings: Dict[str, Dict[str, str]] = copy.deepcopy(DEFAULT_AP_MAPPINGS)
        self.space_live_state: Dict[str, Dict[str, Any]] = {}
        self.occupancy_logs: List[Dict[str, Any]] = []
        self.schedules: Dict[str, Dict[str, Any]] = {}
        self.override_events: List[Dict[str, Any]] = []
        self.building_transit_matrix: List[Dict[str, Any]] = []
        self.assets: Dict[str, Dict[str, Any]] = {}
        self.work_orders: Dict[str, Dict[str, Any]] = {}
        self.predictive_alerts: List[Dict[str, Any]] = []
        self.guest_tokens: Dict[str, Dict[str, Any]] = {}
        self.overflow_pool: List[Dict[str, Any]] = []
        self.audit_verifications: List[Dict[str, Any]] = []
        self.event_feed: List[Dict[str, Any]] = []
        self.copilot_audit: List[Dict[str, Any]] = []
        self.ai_usage_log: List[Dict[str, Any]] = []
        self.triage_audit: List[Dict[str, Any]] = []
        self.governance_state: Dict[str, Any] = {}
        self.tenant_vaults: Dict[str, Dict[str, Any]] = {}
        self.storage_connections: Dict[str, List[Dict[str, Any]]] = {}
        self.personal_vaults: Dict[str, List[Dict[str, Any]]] = {}
        self.org_workspaces_data: Dict[str, Dict[str, Any]] = {}
        self.org_profiles: Dict[str, Dict[str, Any]] = {}
        self.disciplines: Dict[str, Dict[str, Any]] = {}
        self.centers_of_excellence: Dict[str, Dict[str, Any]] = {}
        self.campus_areas: Dict[str, Dict[str, Any]] = {}
        self.spatial_training_pairs: List[Dict[str, Any]] = []
        self.spatial_opt_in: Dict[str, bool] = {}
        self.platform_access: Dict[str, Dict[str, Any]] = {}
        self.platform_access_log: List[Dict[str, Any]] = []
        # Set by code that changes data while answering a read. Changes made by reads are now found and
        # saved without it.
        self.needs_save = False
        self.security_audit_log: List[Dict[str, Any]] = []
        self.audit_trail: List[Dict[str, Any]] = []  # only what this request adds
        self.org_vertical_profiles: Dict[str, Dict[str, Any]] = {}
        self.gatepasses: Dict[str, Dict[str, Any]] = {}
        self.gate_parking_telemetry: Dict[str, Dict[str, Any]] = {}
        self.shift_rosters: Dict[str, List[Dict[str, Any]]] = {}
        self.sla_policies: Dict[str, Dict[str, Any]] = {}
        self.sla_audit_log: List[Dict[str, Any]] = []
        self.sustainability_logs: List[Dict[str, Any]] = []
        self.kiosk_sync_ids: Dict[str, Dict[str, Any]] = {}
        self.notification_configs: Dict[str, Dict[str, Any]] = {}
        self.waiting_messages: Dict[str, Dict[str, Any]] = {}
        self.data_sources: Dict[str, Dict[str, Any]] = {}
        self.exam_plans: Dict[str, Dict[str, Any]] = {}
        self.exam_needs: Dict[str, Dict[str, Any]] = {}
        self.building_plans: Dict[str, Dict[str, Any]] = {}
        self.looks: Dict[str, Dict[str, Any]] = {}  # own logo and colour (backend/institution_parts.py)
        self.year_events: Dict[str, Dict[str, Any]] = {}  # events of the year calendar, by institution (backend/year.py)
        self.campus_roads: Dict[str, Dict[str, Any]] = {}  # from the map of the campus, by institution (backend/campus_maps.py)
        self.subject_colours: Dict[str, Dict[str, Any]] = {}  # the colour of each subject, by institution (backend/subject_colours.py)
        self.teacher_names: Dict[str, Dict[str, Any]] = {}  # short names for teachers with the same name, by institution (backend/teachers.py)
        self.festive: Dict[str, Dict[str, Any]] = {}  # which animations run when, by institution (backend/festive.py)
        self.festive_own: Dict[str, Dict[str, Any]] = {}  # animations that an institution has made itself
        self.tasks: Dict[str, Dict[str, Any]] = {}  # tasks of several steps (backend/supervisor.py)
        self.foresight: Dict[str, Dict[str, Any]] = {}  # by institution: finished weeks added up, and forecasts that were made (backend/foresight.py)
        self.building_models: Dict[str, Dict[str, Any]] = {}  # what was published last, backend/way_inside.py
        self.interiors: Dict[str, Dict[str, Any]] = {}  # what an institution has put into a building in 3D (backend/interiors.py)
        self.own_files: Dict[str, Dict[str, Any]] = {}  # what its pictures, videos and sounds for it are; their content is in a table of its own (backend/own_files.py)
        self.architect_projects: Dict[str, Dict[str, Any]] = {}  # drawings, models and pictures of architects (backend/architect.py); their content is in the table of files
        self.building_plan_versions: Dict[str, Dict[str, Any]] = {}
        self.building_plan_pictures: Dict[str, Dict[str, Any]] = {}
        self.room_plans: Dict[str, Dict[str, Any]] = {}
        self.knowledge_documents: Dict[str, Dict[str, Any]] = {}
        self.local_passwords: Dict[str, Dict[str, Any]] = {}
        self.agent_settings: Dict[str, Dict[str, Any]] = {}
        self.agent_proposals: Dict[str, Dict[str, Any]] = {}
        self.attendance_settings: Dict[str, Dict[str, Any]] = {}
        self.student_groups: Dict[str, Dict[str, Any]] = {}
        self.attendance_records: Dict[str, Dict[str, Any]] = {}
        self.attendance_totals: Dict[str, Dict[str, Any]] = {}
        self.attendance_requests: Dict[str, Dict[str, Any]] = {}
        self.staff_days: Dict[str, Dict[str, Any]] = {}
        self.notification_dispatch_log: List[Dict[str, Any]] = []
        self.voice_configs: Dict[str, Dict[str, Any]] = {}
        self.voice_audit_log: List[Dict[str, Any]] = []
        self._event_listeners: List[Any] = getattr(self, "_event_listeners", [])  # a reset keeps live screens connected
        self._seed_demo_data()

    def _data(self) -> Any:
        work = current_work.get()
        return work.view if work is not None and work.store is self and work.view is not None else self.shared_data

    def peek(self, name: str) -> Any:
        """A collection only to look at. Nothing is copied for this request, so nothing in it may be changed."""
        data = self._data()
        return data.peek(name) if data is not self.shared_data else data[name]

    # ------------------------------------------------------------------
    # Tenant-scoped helpers (RLS mirror)
    # ------------------------------------------------------------------
    def known(self, tenant_id: str) -> Dict[str, Any]:
        """The institution itself, without loading its rooms and classes."""
        org = self.organizations.get(tenant_id)
        if not org:
            raise TenantIsolationError("This institution is not known here.")
        return org

    def _assert_tenant(self, tenant_id: str) -> Dict[str, Any]:
        org = self.known(tenant_id)
        self.wake(tenant_id)
        return org

    def wake(self, tenant_id: str) -> None:
        """See everything of this institution. With very many institutions, those that nobody uses are not kept in memory (backend/persistence.py)."""
        if self.persistence:
            work = current_work.get()
            if work is not None and work.store is self and work.view is not None:
                work.wake(tenant_id)
            else:
                self.persistence.wake(self, tenant_id)

    def count(self, name: str, tenant_id: str) -> int:
        """How many records a collection has for an institution, without loading them. What was deleted does not count."""
        work = current_work.get() if self.persistence else None
        mine = work is not None and work.store is self and work.view is not None
        resting = self.persistence.resting(self).get(tenant_id) if self.persistence else None
        if resting is not None and not (mine and tenant_id not in work.view.resting):
            return resting.get(name, 0)
        return sum(1 for record in dict.values(self.peek(name)) if record["tenant_id"] == tenant_id and record.get("status") not in ("DELETED", "ARCHIVED"))

    def list_by_tenant(self, table: Dict[str, Dict[str, Any]], tenant_id: str) -> List[Dict[str, Any]]:
        self._assert_tenant(tenant_id)
        return [copy.deepcopy(v) for v in table.values() if v.get("tenant_id") == tenant_id]

    def get_by_tenant(self, table: Dict[str, Dict[str, Any]], tenant_id: str, item_id: str) -> Dict[str, Any]:
        self._assert_tenant(tenant_id)
        row = table.get(item_id)
        if not row or row.get("tenant_id") != tenant_id:
            raise TenantIsolationError("This could not be found. It may have been removed.")
        return row

    def usual_day(self, tenant_id: str, look_back_days: int = LOOK_BACK_DAYS) -> List[Dict[str, Any]]:
        """How rooms were used per hour of the day, from saved sensor readings (backend/occupancy.py)."""
        org = self._assert_tenant(tenant_id)
        zone = campus_timezone(org)
        since = (utc_now().astimezone(zone) - timedelta(days=look_back_days)).date().isoformat()
        if self.persistence:
            rows = self.persistence.usual_day(tenant_id, since)
        else:
            rows = usual_day(per_hour((log for log in self.occupancy_logs if log["tenant_id"] == tenant_id), zone))
        return [dict(zip(USUAL_DAY_COLUMNS, row, strict=True)) for row in rows]

    def register_event_listener(self, listener: Any) -> None:
        if listener not in self._event_listeners:
            self._event_listeners.append(listener)

    def emit_event(self, tenant_id: str, event_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        evt = {
            "id": str(uuid.uuid4())[:8],
            "tenant_id": tenant_id,
            "event_type": event_type,
            "space_id": payload.get("space_id") if isinstance(payload, dict) else None,
            "timestamp": iso_now(),
            "payload": payload,
        }
        self.event_feed.insert(0, evt)
        if self._data() is self.shared_data:
            self.tell_listeners(evt)  # otherwise they hear of it on every worker, once it is saved
        return evt

    def tell_listeners(self, evt: Dict[str, Any]) -> None:
        for listener in list(self._event_listeners):
            try:
                listener(evt)
            except Exception:
                pass

    @staticmethod
    def people_present(live: Dict[str, Any], now: datetime) -> bool:
        """Somebody checked in, or a sensor saw people, and that has not run out yet."""
        # Older versions marked a room as occupied because it was booked; that says nothing about people.
        if not live.get("is_occupied") or live.get("state_source") in ("NATIVE_SCHEDULER", "PREEMPTION_REALLOCATION"):
            return False
        until = live.get("occupied_until")
        return until is None or now < parse_iso(until)

    @staticmethod
    def forget_who_is_in(live: Dict[str, Any]) -> None:
        """Who is using a room is only kept while they are in it."""
        live.pop("used_by", None)
        live.pop("wishes", None)

    def wishes_for(self, tenant_id: str, email: Optional[str]) -> List[Dict[str, Any]]:
        """What this person should know about the room they are using without a booking. It never says who wants it."""
        now = utc_now()
        return [
            {"id": w["id"], "kind": w["kind"], "space_id": live["space_id"], "room": self.spaces[live["space_id"]]["code"], "start_time": w["start_time"], "end_time": w["end_time"]}
            for live in self.space_live_state.values()
            if email and live["tenant_id"] == tenant_id and live.get("used_by") == email and self.people_present(live, now)
            for w in live.get("wishes", []) if parse_iso(w["end_time"]) > now
        ]

    def classes_by_room(self, tenant_id: str, start: datetime, end: datetime) -> Dict[str, List[Dict[str, Any]]]:
        """Classes that take up any time between start and end, grouped by room, earliest first."""
        rooms: Dict[str, List[Tuple[datetime, Dict[str, Any]]]] = defaultdict(list)
        for event_id in class_ids(self.schedules, tenant_id, start, end):
            ev = self.schedules[event_id]
            if ev["tenant_id"] == tenant_id and ev["status"] == "ACTIVE":
                begins = parse_iso(ev["start_time"])
                if begins < end and parse_iso(ev["end_time"]) > start:
                    rooms[ev["space_id"]].append((begins, ev))
        return {room: [ev for _, ev in sorted(classes, key=lambda c: c[0])] for room, classes in rooms.items()}

    def planned_room(self, ev: Dict[str, Any]) -> str:
        """The room the timetable gave this class, also while something more important is in it and the class had to leave."""
        if ev.get("relocated_from") and not ev.get("planned_space_id"):  # moved before this was remembered
            return next((s["space_id"] for s in self.spaces.values() if (s["tenant_id"], s["code"]) == (ev["tenant_id"], ev["relocated_from"])), ev["space_id"])
        return str(ev.get("planned_space_id") or ev["space_id"])

    def classes_between(self, tenant_id: str, start: datetime, end: datetime) -> List[Dict[str, Any]]:
        """Copies of all classes that take up any time between start and end, also cancelled ones, earliest first."""
        found = [self.schedules[event_id] for event_id in class_ids(self.schedules, tenant_id, start, end)]
        return sorted(
            (dict(ev) for ev in found if ev["tenant_id"] == tenant_id and parse_iso(ev["start_time"]) < end and parse_iso(ev["end_time"]) > start),
            key=lambda ev: (parse_iso(ev["start_time"]), ev["event_id"]),
        )

    def overlapping_classes(
        self, tenant_id: str, new: Dict[str, Dict[str, Any]], apart_from: str = "", leaving: Container[str] = (), other: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Coming classes in one room at the same time, where at least one is in `new` (by event id, saved or not). `apart_from`:
        without the pairs that both come from this source, which are meant to be like that. `leaving`: classes (by event id) that go.
        `other`: saved classes as they are going to be, while somebody only looks at it.
        """
        other = other or {}
        rooms = {
            room: [ev for ev in classes if ev["event_id"] not in leaving and ev["event_id"] not in other]
            for room, classes in self.classes_by_room(tenant_id, utc_now(), datetime.max.replace(tzinfo=timezone.utc)).items()}
        for ev in (*(ev for event_id, ev in new.items() if event_id not in self.schedules), *(ev for ev in other.values() if ev["status"] == "ACTIVE")):
            rooms.setdefault(ev["space_id"], []).append(ev)
        pairs: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        for space_id, classes in rooms.items():
            classes.sort(key=lambda ev: parse_iso(ev["start_time"]))
            for i, first in enumerate(classes):
                ends = parse_iso(first["end_time"])
                for second in classes[i + 1:]:
                    if parse_iso(second["start_time"]) >= ends:
                        break
                    if apart_from and first.get("sync_source") == second.get("sync_source") == apart_from:
                        continue
                    if first["event_id"] in new or second["event_id"] in new:
                        code, names = self.spaces[space_id]["code"], [class_title(first), class_title(second)]
                        pair = pairs.setdefault((code, *names), {
                            "room_code": code, "classes": names, "first_time": second["start_time"], "times": 0})
                        pair["times"] += 1
        return sorted(pairs.values(), key=lambda p: (p["first_time"], p["room_code"]))

    def closed_rooms(self, tenant_id: str) -> set[str]:
        """Rooms nobody can use: closed by staff, or with an open repair that closes the room."""
        closed = {s["space_id"] for s in self.spaces.values() if s["tenant_id"] == tenant_id and s.get("status", "ACTIVE") != "ACTIVE"}
        return closed | {
            w["space_id"] for w in self.work_orders.values()
            if w["tenant_id"] == tenant_id and w["status"] in OPEN_TICKET_STATES and w.get("closes_room", True)
        }

    def _watched_buildings(self, tenant_id: str) -> set[str]:
        """Buildings where a sensor has reported or somebody has checked in. Elsewhere an empty room proves nothing."""
        return {
            s["building_id"] for s in self.spaces.values()
            if s["tenant_id"] == tenant_id and (
                self.space_live_state.get(s["space_id"], {}).get("signal_seen")
                or self.space_live_state.get(s["space_id"], {}).get("state_source") in SIGNAL_SOURCES
            )
        }

    def record_signal(self, space_id: str, source: str, occupied: bool, until: datetime, devices: int = 0) -> Dict[str, Any]:
        """A check-in or a sensor reading, which holds until the given time."""
        live = self.space_live_state[space_id]
        live.update(
            is_occupied=occupied, anon_device_count=devices, state_source=source, override_active=False,
            occupied_until=until.isoformat(), last_telemetry_at=iso_now(), signal_seen=True,
        )
        return live

    def record_reading(self, space_id: str, source: str, people: int, until: datetime, on_now: Sequence[Dict[str, Any]], measured_at: Optional[datetime] = None) -> bool:
        """
        What a sensor has counted. `on_now`: the classes that are on in this room. False if something newer is known already.
        A sensor is believed when it says "nobody" once it has seen people here, until it misses a class (backend/live_release.py).
        """
        live, at = self.space_live_state[space_id], measured_at or utc_now()
        works, seen_by = sensors_that_work(live), dict(live.get("seen_by") or {})
        for ev in on_now if not people else ():
            counts_from = self.in_room_since(ev) + READING_COUNTS_AFTER
            if ev.get("checked_in_at") and at >= counts_from and not (seen_by.get(source) and parse_iso(seen_by[source]) >= counts_from):
                works = [w for w in works if w != source]
        if people:
            works = [*(w for w in works if w != source), source]
            seen_by[source] = max(seen_by.get(source) or "", at.isoformat())
            live["people_seen_at"] = max(live.get("people_seen_at") or "", at.isoformat())
        live.update(sensor_works=works, seen_by=seen_by)
        if live.get("last_telemetry_at") and at < parse_iso(live["last_telemetry_at"]):
            return False
        self.record_signal(space_id, source, people > 0, until, people)
        live["last_telemetry_at"] = at.isoformat()
        return True

    @staticmethod
    def in_room_since(ev: Dict[str, Any]) -> datetime:
        """When a class can have been in its room at the earliest: its beginning, or when it was moved there after that."""
        begins = parse_iso(ev["start_time"])
        return max(begins, parse_iso(ev["moved_at"])) if ev.get("moved_at") else begins

    def somebody_came(self, ev: Dict[str, Any]) -> bool:
        """This class took place, even if its room is empty now: a break, or they left early."""
        seen_at = self.space_live_state[ev["space_id"]].get("people_seen_at")
        return bool(ev.get("checked_in_at") or seen_at and parse_iso(seen_at) >= self.in_room_since(ev) + READING_COUNTS_AFTER)

    def asked_about(self, live: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The class whose teacher was asked "is your class here?" (backend/live_release.py), unless it was moved to another time since."""
        asked = live.get("asked") or {}
        ev = self.schedules.get(asked.get("event_id", ""))
        return ev if ev and parse_iso(asked["at"]) >= parse_iso(ev["start_time"]) else None

    def log_occupancy(self, tenant_id: str, space_id: str, devices: int, booked: bool, event_type: str) -> None:
        now = utc_now()
        local = now.astimezone(campus_timezone(self.organizations.get(tenant_id)))
        self.occupancy_logs.append({
            "timestamp": now.isoformat(),
            "tenant_id": tenant_id,
            "space_id": space_id,
            "day_of_week": local.strftime("%A"),
            "hour": local.hour,
            "anon_device_count": devices,
            "booked": booked,
            "event_type": event_type,
        })

    def room_states(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        """What every room is doing now, by room id, from one pass over the timetable."""
        now = utc_now()
        classes = self.classes_by_room(tenant_id, now, now + timedelta(hours=24))
        closed = self.closed_rooms(tenant_id)
        watched = self._watched_buildings(tenant_id)
        states = {}
        for room in self.spaces.values():
            if room["tenant_id"] != tenant_id:
                continue
            space_id = room["space_id"]
            coming = classes.get(space_id, [])
            current = next((ev for ev in coming if parse_iso(ev["start_time"]) <= now), None)
            following = next((ev for ev in coming if parse_iso(ev["start_time"]) > now), None)
            present = self.people_present(self.space_live_state.get(space_id, {}), now)
            unused = bool(
                current and not present and space_id not in closed and room["building_id"] in watched
                and parse_iso(current["start_time"]) + UNUSED_AFTER <= now
            )
            only_measuring = self.buildings.get(room["building_id"], {}).get("operational_mode") == "BASELINE_ONLY"
            if space_id in closed:
                label = "MAINTENANCE_ACTIVE"
            elif present:
                label = "OCCUPIED"
            elif unused and not only_measuring:
                label = "GHOST_CANDIDATE"
            else:
                label = "BOOKED" if current else "AVAILABLE"
            states[space_id] = {
                "live_state": label,
                "color_hex": STATE_COLOURS[label],
                "now": class_summary(current),
                "next": class_summary(following),
                "free_until": following["start_time"] if following and label == "AVAILABLE" else None,
                "is_occupied": present,
                "unused": unused,
            }
        return states

    def _freed(self, live: Dict[str, Any], now: datetime) -> Optional[Dict[str, Any]]:
        """The class whose room was freed because nobody came, until it would have ended. `look_first`: no sensor saw that it is empty."""
        ev = self.asked_about(live)
        if not ev or ev["status"] != "RELEASED_GHOST" or parse_iso(ev["end_time"]) <= now:
            return None
        return {"event_id": ev["event_id"], "title": class_title(ev), "end_time": ev["end_time"], "look_first": bool(live["asked"].get("look_first"))}

    def class_notices(self, tenant_id: str, email: Optional[str]) -> List[Dict[str, Any]]:
        """For a teacher: their class that nobody has checked in to, or whose room was freed (backend/live_release.py)."""
        now, found = utc_now(), []
        for space_id, live in self.space_live_state.items():
            asked = live.get("asked") or {}
            if not email or live["tenant_id"] != tenant_id or email not in asked.get("who", ()):
                continue
            ev = self.asked_about(live)
            if ev and ev["space_id"] == space_id and parse_iso(ev["end_time"]) > now and (ev["status"] == "RELEASED_GHOST" or ev["status"] == "ACTIVE" and not self.somebody_came(ev) and not self.people_present(live, now)):
                found.append({
                    "id": f"{ev['event_id']}:{ev['status']}", "kind": "FREED" if ev["status"] == "RELEASED_GHOST" else "ASKED", "space_id": space_id, "room": self.spaces[space_id]["code"],
                    "title": class_title(ev), "start_time": ev["start_time"], "end_time": ev["end_time"], "frees_at": asked.get("frees_at")})
        return found

    def compute_live_color(self, tenant_id: str, space_id: str) -> Tuple[str, str]:
        self.get_by_tenant(self.spaces, tenant_id, space_id)
        state = self.room_states(tenant_id)[space_id]
        return state["live_state"], state["color_hex"]

    def get_enriched_spaces(self, tenant_id: str) -> List[Dict[str, Any]]:
        states = self.room_states(tenant_id)
        assets = Counter(a["space_id"] for a in self.assets.values() if a["tenant_id"] == tenant_id)
        tickets = Counter(
            w["space_id"] for w in self.work_orders.values() if w["tenant_id"] == tenant_id and w["status"] in OPEN_TICKET_STATES
        )
        result, now = self.list_by_tenant(self.spaces, tenant_id), utc_now()
        for s in result:
            space_id = s["space_id"]
            state = states[space_id]
            live = self.space_live_state.get(space_id, {})
            building = self.buildings.get(s["building_id"], {})
            s.update({k: state[k] for k in ("live_state", "color_hex", "now", "next", "free_until", "is_occupied")})
            s["state_source"] = live.get("state_source", "CALENDAR_SYNC")
            s["anon_device_count"] = int(live.get("anon_device_count", 0)) if state["is_occupied"] else 0
            s["override_active"] = bool(live.get("override_active", False))
            s["freed"] = self._freed(live, now) if state["live_state"] != "MAINTENANCE_ACTIVE" else None
            about = self.asked_about(live) if state["now"] and not state["is_occupied"] else None
            s["frees_at"] = live["asked"].get("frees_at") if about and about["event_id"] == state["now"]["event_id"] and not self.somebody_came(about) else None
            s["last_telemetry_at"] = live.get("last_telemetry_at")
            s["building_name"] = building.get("name", "")
            s["floor_name"] = self.floors.get(s.get("floor_id", ""), {}).get("name", "Floor 1")
            s["operational_mode"] = building.get("operational_mode", "SHADOW_RECOMMEND")
            s["zone_name"] = self.zones.get(s["zone_id"], {}).get("name", "")
            s["asset_count"] = assets[space_id]
            s["capacity_in"] = capacity_in(s)
            s["open_work_orders"] = tickets[space_id]
        return sorted(result, key=lambda x: x["code"])

    DEFAULT_BUILDING_WAYFINDING: Dict[str, Dict[str, Any]] = {
        "bldg-east": {
            "address": "East Academic Block, Horizon University Campus, Ahmedabad, Gujarat 380015",
            "latitude": 23.0365,
            "longitude": 72.5462,
            "entrance_landmark": "Main Glass Atrium (East Gate — 2 min walk from Campus Bus Bay)",
            "accessibility_notes": "Step-free ramp at East Gate • Elevators A & B at Central Lobby",
            "corridor_layout": "Central Spine Corridor — Lecture & Seminar Halls on Left, Labs & Core Rooms on Right",
        },
        "bldg-west": {
            "address": "West Science Annex, Horizon University Campus, Ahmedabad, Gujarat 380015",
            "latitude": 23.0381,
            "longitude": 72.5428,
            "entrance_landmark": "West Courtyard Archway (Opposite Library Lawn)",
            "accessibility_notes": "Ground-level accessible entry • Wide corridor to West Overflow Hall",
            "corridor_layout": "Single-Spine Corridor — Halls along North & South sides",
        },
        "bldg-apex": {
            "address": "Apex Tower A, SG Highway, Ahmedabad, Gujarat 380054",
            "latitude": 23.0469,
            "longitude": 72.5076,
            "entrance_landmark": "SG Highway Front Lobby (Next to Reception Desk)",
            "accessibility_notes": "Twin passenger lifts to all coaching floors • Ramp at Main Drop-off",
            "corridor_layout": "Central Reception Corridor — JEE Wing Left, NEET Wing Right",
        },
    }

    def building_details(self, bldg: Dict[str, Any]) -> Dict[str, Any]:
        """What people entered about a building. None means nobody has said."""
        known = {**self.DEFAULT_BUILDING_WAYFINDING.get(bldg["building_id"], {}), **bldg}
        details = {k: None if known.get(k) == "" else known.get(k) for k in BUILDING_DETAILS}
        details["kind"] = details["kind"] or "building"
        if bldg["building_id"] in self.DEFAULT_BUILDING_WAYFINDING:
            return details
        # Older versions filled these in by themselves, the same for every building.
        org_name = self.organizations.get(bldg["tenant_id"], {}).get("name")
        invented = {
            "address": (f"{bldg['name']}, Campus", f"{org_name} Campus"),
            "entrance_landmark": (f"{bldg['name']} Main Entrance", "Main Entrance Lobby"),
            "accessibility_notes": ("Step-free entrance & main elevator",),
            "corridor_layout": ("Central Corridor",),
        }
        details.update({k: None for k, values in invented.items() if details[k] in values})
        if (details["latitude"], details["longitude"]) == (23.0365, 72.5462):
            details["latitude"] = details["longitude"] = None
        return details

    def enrich_building(self, bldg: Dict[str, Any]) -> Dict[str, Any]:
        return {**copy.deepcopy(bldg), **self.building_details(bldg)}

    def check_room_code_is_free(self, tenant_id: str, code: str, space_id: Optional[str] = None, building: Optional[Dict[str, Any]] = None) -> None:
        """`building`: where the new room is, to say how it could be called there."""
        for s in self.spaces.values():
            if s["tenant_id"] == tenant_id and s["code"].upper() == code.upper() and s["space_id"] != space_id:
                where = self.buildings.get(s["building_id"], {}).get("name", "another building")
                front = in_front(b["name"] for b in self.buildings.values() if b["tenant_id"] == tenant_id) if building and building["building_id"] != s["building_id"] else {}
                instead = f" In {building['name']} it can be called {front[building['name']]}-{code}." if building and front else ""
                raise ConflictError(f"There is already a room {s['code']} in {where}. Every room needs its own code.{instead}")

    def check_building_name_is_free(self, tenant_id: str, name: str, building_id: Optional[str] = None) -> None:
        for b in self.buildings.values():
            if b["tenant_id"] == tenant_id and b["name"].strip().lower() == name.strip().lower() and b["building_id"] != building_id:
                raise ConflictError(f"There is already a building called {b['name']}.")

    @staticmethod
    def build_all_map_links(lat: float, lng: float, name: str, address: str = "") -> Dict[str, str]:
        import urllib.parse
        full_label = f"{name}, {address}".strip(", ")
        q_label = urllib.parse.quote(full_label)
        q_name = urllib.parse.quote(name)
        return {
            "google_maps_walking": f"https://www.google.com/maps/dir/?api=1&destination={lat},{lng}&travelmode=walking",
            "google_maps_driving": f"https://www.google.com/maps/dir/?api=1&destination={lat},{lng}&travelmode=driving",
            "google_maps_transit": f"https://www.google.com/maps/dir/?api=1&destination={lat},{lng}&travelmode=transit",
            "apple_maps": f"https://maps.apple.com/?daddr={lat},{lng}&dirflg=w&q={q_name}",
            "apple_maps_driving": f"https://maps.apple.com/?daddr={lat},{lng}&dirflg=d&q={q_name}",
            "waze": f"https://waze.com/ul?ll={lat},{lng}&navigate=yes",
            "openstreetmap": f"https://www.openstreetmap.org/directions?to={lat}%2C{lng}",
            "geo_uri": f"geo:{lat},{lng}?q={lat},{lng}({q_label})",
        }

    def _places(self, tenant_id: str, building_id: str) -> Dict[str, Tuple[Optional[str], Optional[int]]]:
        """
        For each room of a building: the side of the corridor and the number of the door, floor by floor.
        Only for floors where the plan says where every room is; positions the app chose itself say nothing.
        """
        floors: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for s in self.spaces.values():
            if s["tenant_id"] == tenant_id and s["building_id"] == building_id:
                floors[s["floor_id"]].append(s)
        places: Dict[str, Tuple[Optional[str], Optional[int]]] = {}
        for rooms in floors.values():
            drawn = all(r.get("rect") and r.get("spacing_check", {}).get("blueprint_placement_preserved", "spacing_check" not in r) for r in rooms)
            for side, row in zip(("LEFT", "RIGHT"), corridor_rows(rooms), strict=True):
                for number, room in enumerate(row, start=1):
                    places[room["space_id"]] = (side, number) if drawn else (None, None)
        return places

    def _where(self, room: Dict[str, Any], building: Dict[str, Any], place: Tuple[Optional[str], Optional[int]]) -> Dict[str, Any]:
        side, number = place
        floor = self.floors.get(room.get("floor_id", ""), {}).get("name", "Floor 1")
        words = [f"{room['code']} is in {building['name']}, {floor}."]
        if building["entrance_landmark"]:
            words.append(f"Entrance: {building['entrance_landmark']}.")
        if side:
            words.append(f"It is door {number} on the {side.lower()} of the corridor.")
        return {"floor_name": floor, "corridor_side": side, "door_order": number, "step_by_step": " ".join(words)}

    def get_space_navigation(self, tenant_id: str, space_id: str) -> Dict[str, Any]:
        sp = self.get_by_tenant(self.spaces, tenant_id, space_id)
        bldg = self.enrich_building(self.get_by_tenant(self.buildings, tenant_id, sp["building_id"]))
        return {
            "space_id": sp["space_id"],
            "code": sp["code"],
            "name": sp["name"],
            "building_id": bldg["building_id"],
            "building_name": bldg["name"],
            "zone_name": self.zones.get(sp["zone_id"], {}).get("name", ""),
            **{k: bldg[k] for k in ("address", "entrance_landmark", "accessibility_notes", "latitude", "longitude")},
            **self._where(sp, bldg, self._places(tenant_id, sp["building_id"])[space_id]),
            "navigation_links": self._map_links(bldg, f"{sp['code']} ({sp['name']}) - {bldg['name']}"),
        }

    def _map_links(self, bldg: Dict[str, Any], label: str) -> Optional[Dict[str, str]]:
        if bldg["latitude"] is None or bldg["longitude"] is None:
            return None
        return self.build_all_map_links(bldg["latitude"], bldg["longitude"], label, bldg["address"] or "")

    def get_building_wayfinding(self, tenant_id: str, building_id: str) -> Dict[str, Any]:
        bldg = self.enrich_building(self.get_by_tenant(self.buildings, tenant_id, building_id))
        places = self._places(tenant_id, building_id)
        rooms = [
            {
                **{k: sp[k] for k in ("space_id", "code", "name", "zone_name", "capacity", "live_state", "color_hex")},
                **self._where(sp, bldg, places[sp["space_id"]]),
                "level": self.floors.get(sp["floor_id"], {}).get("level", 1),
            }
            for sp in self.get_enriched_spaces(tenant_id) if sp["building_id"] == building_id
        ]
        rooms.sort(key=lambda r: (r["level"], r["corridor_side"] or "", r["door_order"] or 0, r["code"]))
        transit = [
            {
                "to_building_id": t["to_building_id"],
                "to_building_name": self.buildings.get(t["to_building_id"], {}).get("name", t["to_building_id"]),
                "walk_time_mins": t["walk_time_mins"],
            }
            for t in self.building_transit_matrix
            if t["tenant_id"] == tenant_id and t["from_building_id"] == building_id and t["to_building_id"] != building_id
        ]
        return {
            "building": bldg,
            "place": shown(bldg, utc_now().astimezone(campus_timezone(self.organizations.get(tenant_id)))),
            "navigation_links": self._map_links(bldg, bldg["name"]),
            "corridor_rooms": rooms,
            "inter_building_transit": transit,
        }

    # ------------------------------------------------------------------
    # Seed realistic multi-tenant institutional data
    # ------------------------------------------------------------------
    def _seed_demo_data(self) -> None:
        now = utc_now()
        # Two isolated tenants to demonstrate PostgreSQL RLS isolation
        self.organizations = {
            "horizon-univ": {
                "tenant_id": "horizon-univ",
                "name": "Horizon University (East Academic Block)",
                "deployment_tier": "BYOC",
                "license_key_hash": hashlib.sha256(b"OMNISPACE-HORIZON-2026-BYOC").hexdigest(),
                "wifi_polling_enabled": True,
                "ai_copilot_mode": "LOCAL_BUILT_IN",
                "bms_mode": "RECOMMEND_ONLY",
                "bms_validated_by": None,
                "bms_pilot_ref": None,
            },
            "apex-coaching": {
                "tenant_id": "apex-coaching",
                "name": "Apex JEE/NEET Coaching Institute (Ahmedabad)",
                "deployment_tier": "SAAS",
                "license_key_hash": hashlib.sha256(b"OMNISPACE-APEX-2026-SAAS").hexdigest(),
                "wifi_polling_enabled": False,
                "ai_copilot_mode": "LOCAL_BUILT_IN",
                "bms_mode": "RECOMMEND_ONLY",
                "bms_validated_by": None,
                "bms_pilot_ref": None,
            },
        }

        # Campuses
        self.campuses = {
            "camp-hz-1": {"campus_id": "camp-hz-1", "tenant_id": "horizon-univ", "name": "Main University Campus", "status": "ACTIVE"},
            "camp-ap-1": {"campus_id": "camp-ap-1", "tenant_id": "apex-coaching", "name": "SG Highway Center", "status": "ACTIVE"},
        }

        # Buildings (with pilot operational_mode & wayfinding navigation metadata)
        self.buildings = {
            "bldg-east": {
                "building_id": "bldg-east",
                "tenant_id": "horizon-univ",
                "campus_id": "camp-hz-1",
                "name": "East Academic Block",
                "operational_mode": "SHADOW_RECOMMEND",
                "status": "ACTIVE",
                **self.DEFAULT_BUILDING_WAYFINDING["bldg-east"],
            },
            "bldg-west": {
                "building_id": "bldg-west",
                "tenant_id": "horizon-univ",
                "campus_id": "camp-hz-1",
                "name": "West Science Annex",
                "operational_mode": "ACTIVE_RELEASE",
                "status": "ACTIVE",
                **self.DEFAULT_BUILDING_WAYFINDING["bldg-west"],
            },
            "bldg-apex": {
                "building_id": "bldg-apex",
                "tenant_id": "apex-coaching",
                "campus_id": "camp-ap-1",
                "name": "Apex Tower A",
                "operational_mode": "ACTIVE_RELEASE",
                "status": "ACTIVE",
                **self.DEFAULT_BUILDING_WAYFINDING["bldg-apex"],
            },
        }

        # Inter-building transit distance matrix
        self.building_transit_matrix = [
            {"tenant_id": "horizon-univ", "from_building_id": "bldg-east", "to_building_id": "bldg-west", "walk_time_mins": 12},
            {"tenant_id": "horizon-univ", "from_building_id": "bldg-west", "to_building_id": "bldg-east", "walk_time_mins": 12},
            {"tenant_id": "horizon-univ", "from_building_id": "bldg-east", "to_building_id": "bldg-east", "walk_time_mins": 2},
            {"tenant_id": "horizon-univ", "from_building_id": "bldg-west", "to_building_id": "bldg-west", "walk_time_mins": 2},
        ]

        # Floors & Zones
        self.floors = {
            "flr-e2": {"floor_id": "flr-e2", "tenant_id": "horizon-univ", "building_id": "bldg-east", "name": "Floor 2", "level": 2, "status": "ACTIVE"},
            "flr-w1": {"floor_id": "flr-w1", "tenant_id": "horizon-univ", "building_id": "bldg-west", "name": "Floor 1", "level": 1, "status": "ACTIVE"},
            "flr-a1": {"floor_id": "flr-a1", "tenant_id": "apex-coaching", "building_id": "bldg-apex", "name": "Floor 1", "level": 1, "status": "ACTIVE"},
        }
        self.zones = {
            "zone-ea": {"zone_id": "zone-ea", "tenant_id": "horizon-univ", "floor_id": "flr-e2", "name": "East Wing A (Lecture & Seminar)", "status": "ACTIVE"},
            "zone-eb": {"zone_id": "zone-eb", "tenant_id": "horizon-univ", "floor_id": "flr-e2", "name": "East Wing B (Labs & Core Infra)", "status": "ACTIVE"},
            "zone-wa": {"zone_id": "zone-wa", "tenant_id": "horizon-univ", "floor_id": "flr-w1", "name": "West Annex Halls", "status": "ACTIVE"},
            "zone-aa": {"zone_id": "zone-aa", "tenant_id": "apex-coaching", "floor_id": "flr-a1", "name": "Coaching Wing", "status": "ACTIVE"},
        }

        # Spaces with SVG coordinates (viewBox 0 0 900 420)
        hz_spaces = [
            {
                "space_id": "sp-lh204", "tenant_id": "horizon-univ", "building_id": "bldg-east",
                "floor_id": "flr-e2", "zone_id": "zone-ea", "code": "LH-204",
                "name": "Lecture Hall 204", "type": "lecture_hall", "capacity": 150,
                "exam_grade": True, "has_projector": True, "tags": ["projector", "exam_desks", "av_mic"],
                "svg_path_id": "svg-lh204", "rect": {"x": 28, "y": 32, "w": 250, "h": 155},
                "bms_relay_id": "bacnet://10.20.1.14/analogOutput:204", "bms_exclusion_zone": False,
                "department": "Computer Science", "status": "ACTIVE",
            },
            {
                "space_id": "sp-sh201", "tenant_id": "horizon-univ", "building_id": "bldg-east",
                "floor_id": "flr-e2", "zone_id": "zone-ea", "code": "SH-201",
                "name": "Seminar Hall 201", "type": "seminar_hall", "capacity": 90,
                "exam_grade": True, "has_projector": True, "tags": ["projector", "smartboard"],
                "svg_path_id": "svg-sh201", "rect": {"x": 298, "y": 32, "w": 180, "h": 155},
                "bms_relay_id": "bacnet://10.20.1.14/analogOutput:201", "bms_exclusion_zone": False,
                "department": "Management", "status": "ACTIVE",
            },
            {
                "space_id": "sp-sh202", "tenant_id": "horizon-univ", "building_id": "bldg-east",
                "floor_id": "flr-e2", "zone_id": "zone-ea", "code": "SH-202",
                "name": "Seminar Hall 202", "type": "seminar_hall", "capacity": 85,
                "exam_grade": False, "has_projector": True, "tags": ["projector", "av_mic"],
                "svg_path_id": "svg-sh202", "rect": {"x": 498, "y": 32, "w": 180, "h": 155},
                "bms_relay_id": "bacnet://10.20.1.14/analogOutput:202", "bms_exclusion_zone": False,
                "department": "Economics", "status": "ACTIVE",
            },
            {
                "space_id": "sp-sh203", "tenant_id": "horizon-univ", "building_id": "bldg-east",
                "floor_id": "flr-e2", "zone_id": "zone-ea", "code": "SH-203",
                "name": "Seminar Hall 203", "type": "seminar_hall", "capacity": 100,
                "exam_grade": True, "has_projector": True, "tags": ["projector", "exam_desks"],
                "svg_path_id": "svg-sh203", "rect": {"x": 698, "y": 32, "w": 174, "h": 155},
                "bms_relay_id": "bacnet://10.20.1.14/analogOutput:203", "bms_exclusion_zone": False,
                "department": "Physics", "status": "ACTIVE",
            },
            {
                "space_id": "sp-lab205", "tenant_id": "horizon-univ", "building_id": "bldg-east",
                "floor_id": "flr-e2", "zone_id": "zone-eb", "code": "LAB-205",
                "name": "Robotics & AI Lab 205", "type": "computer_lab", "capacity": 60,
                "exam_grade": False, "has_projector": True, "tags": ["projector", "workstations", "lab_apparatus"],
                "svg_path_id": "svg-lab205", "rect": {"x": 28, "y": 230, "w": 250, "h": 155},
                "bms_relay_id": "modbus://10.20.1.25:502/coil:205", "bms_exclusion_zone": False,
                "department": "Robotics", "status": "ACTIVE",
            },
            {
                "space_id": "sp-wet206", "tenant_id": "horizon-univ", "building_id": "bldg-east",
                "floor_id": "flr-e2", "zone_id": "zone-eb", "code": "WET-206",
                "name": "Bio-Chem Wet Lab 206", "type": "wet_lab", "capacity": 40,
                "exam_grade": False, "has_projector": False, "tags": ["fume_hood", "lab_apparatus"],
                "svg_path_id": "svg-wet206", "rect": {"x": 298, "y": 230, "w": 230, "h": 155},
                "bms_relay_id": "bacnet://10.20.1.14/analogOutput:206", "bms_exclusion_zone": True,
                "department": "Biochemistry", "status": "ACTIVE",
            },
            {
                "space_id": "sp-srv207", "tenant_id": "horizon-univ", "building_id": "bldg-east",
                "floor_id": "flr-e2", "zone_id": "zone-eb", "code": "SRV-207",
                "name": "Campus GPU Server Room", "type": "server_room", "capacity": 6,
                "exam_grade": False, "has_projector": False, "tags": ["rack_cooling", "tier3_gpu"],
                "svg_path_id": "svg-srv207", "rect": {"x": 548, "y": 230, "w": 150, "h": 155},
                "bms_relay_id": "modbus://10.20.1.25:502/coil:207", "bms_exclusion_zone": True,
                "department": "IT Infrastructure", "status": "ACTIVE",
            },
            {
                "space_id": "sp-wh101", "tenant_id": "horizon-univ", "building_id": "bldg-west",
                "floor_id": "flr-w1", "zone_id": "zone-wa", "code": "WH-101",
                "name": "West Overflow Hall 101", "type": "lecture_hall", "capacity": 160,
                "exam_grade": True, "has_projector": True, "tags": ["projector", "exam_desks"],
                "svg_path_id": "svg-wh101", "rect": {"x": 718, "y": 230, "w": 154, "h": 155},
                "bms_relay_id": "bacnet://10.20.2.10/analogOutput:101", "bms_exclusion_zone": False,
                "department": "Shared Pool", "status": "ACTIVE",
            },
        ]

        apex_spaces = [
            {
                "space_id": "sp-ap101", "tenant_id": "apex-coaching", "building_id": "bldg-apex",
                "floor_id": "flr-a1", "zone_id": "zone-aa", "code": "AP-101",
                "name": "JEE Batch Hall A", "type": "classroom", "capacity": 80,
                "exam_grade": True, "has_projector": True, "tags": ["projector", "smartboard"],
                "svg_path_id": "svg-ap101", "rect": {"x": 40, "y": 50, "w": 360, "h": 280},
                "bms_relay_id": None, "bms_exclusion_zone": False,
                "department": "JEE Physics", "status": "ACTIVE",
            },
            {
                "space_id": "sp-ap102", "tenant_id": "apex-coaching", "building_id": "bldg-apex",
                "floor_id": "flr-a1", "zone_id": "zone-aa", "code": "AP-102",
                "name": "NEET Batch Hall B", "type": "classroom", "capacity": 75,
                "exam_grade": True, "has_projector": True, "tags": ["projector"],
                "svg_path_id": "svg-ap102", "rect": {"x": 440, "y": 50, "w": 360, "h": 280},
                "bms_relay_id": None, "bms_exclusion_zone": False,
                "department": "NEET Biology", "status": "ACTIVE",
            },
        ]

        for sp in hz_spaces + apex_spaces:
            self.spaces[sp["space_id"]] = sp

        # Live occupancy states (zero PII, with telemetry freshness timestamps)
        now_iso = now.isoformat()
        self.space_live_state = {
            "sp-lh204": {"space_id": "sp-lh204", "tenant_id": "horizon-univ", "is_occupied": True, "state_source": "WIFI_SNMP", "anon_device_count": 112, "occupied_until": (now + timedelta(hours=1)).isoformat(), "override_active": False, "last_telemetry_at": now_iso},
            "sp-sh201": {"space_id": "sp-sh201", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "QR_PLAQUE", "anon_device_count": 0, "occupied_until": None, "override_active": False, "last_telemetry_at": now_iso},
            "sp-sh202": {"space_id": "sp-sh202", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "WIFI_SNMP", "anon_device_count": 0, "occupied_until": (now + timedelta(minutes=45)).isoformat(), "override_active": False, "last_telemetry_at": now_iso},
            "sp-sh203": {"space_id": "sp-sh203", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0, "occupied_until": None, "override_active": False, "last_telemetry_at": now_iso},
            "sp-lab205": {"space_id": "sp-lab205", "tenant_id": "horizon-univ", "is_occupied": True, "state_source": "IOT_WEBHOOK", "anon_device_count": 34, "occupied_until": (now + timedelta(hours=2)).isoformat(), "override_active": False, "last_telemetry_at": now_iso},
            "sp-wet206": {"space_id": "sp-wet206", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0, "occupied_until": None, "override_active": False, "last_telemetry_at": now_iso},
            "sp-srv207": {"space_id": "sp-srv207", "tenant_id": "horizon-univ", "is_occupied": True, "state_source": "IOT_WEBHOOK", "anon_device_count": 2, "occupied_until": None, "override_active": False, "last_telemetry_at": now_iso},
            "sp-wh101": {"space_id": "sp-wh101", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0, "occupied_until": None, "override_active": False, "last_telemetry_at": now_iso},
            "sp-ap101": {"space_id": "sp-ap101", "tenant_id": "apex-coaching", "is_occupied": True, "state_source": "QR_PLAQUE", "anon_device_count": 0, "occupied_until": (now + timedelta(hours=1)).isoformat(), "override_active": False, "last_telemetry_at": now_iso},
            "sp-ap102": {"space_id": "sp-ap102", "tenant_id": "apex-coaching", "is_occupied": False, "state_source": "QR_PLAQUE", "anon_device_count": 0, "occupied_until": None, "override_active": False, "last_telemetry_at": now_iso},
        }

        # Seed Schedules (including active bookings & high-priority exam)
        t0 = now.replace(minute=0, second=0, microsecond=0)
        self.schedules = {
            "ev-cs301": {
                "event_id": "ev-cs301", "tenant_id": "horizon-univ", "space_id": "sp-lh204",
                "course_or_dept_code": "CS-301 Algorithms", "cohort_id": "BTECH-CS-3",
                "start_time": t0.isoformat(), "end_time": (t0 + timedelta(hours=2)).isoformat(),
                "priority_weight": 50, "buffer_mins": 10, "status": "ACTIVE",
                "attendee_count": 120,
            },
            "ev-econ210": {
                "event_id": "ev-econ210", "tenant_id": "horizon-univ", "space_id": "sp-sh202",
                "course_or_dept_code": "ECON-210 Seminar (Ghost Booking)", "cohort_id": "BA-ECON-2",
                "start_time": (now - timedelta(minutes=20)).isoformat(), "end_time": (now + timedelta(minutes=70)).isoformat(),
                "priority_weight": 10, "buffer_mins": 10, "status": "ACTIVE",
                "attendee_count": 65,
            },
            "ev-rob401": {
                "event_id": "ev-rob401", "tenant_id": "horizon-univ", "space_id": "sp-lab205",
                "course_or_dept_code": "ROB-401 Autonomous Lab", "cohort_id": "BTECH-CS-3",
                "start_time": (t0 + timedelta(hours=2, minutes=15)).isoformat(), "end_time": (t0 + timedelta(hours=5, minutes=15)).isoformat(),
                "priority_weight": 50, "buffer_mins": 15, "status": "ACTIVE",
                "attendee_count": 42,
            },
            "ev-exam-final": {
                "event_id": "ev-exam-final", "tenant_id": "horizon-univ", "space_id": "sp-lh204",
                "course_or_dept_code": "FINAL-EXAM-CS400", "cohort_id": "BTECH-CS-4",
                "start_time": (t0 + timedelta(hours=24)).isoformat(), "end_time": (t0 + timedelta(hours=27)).isoformat(),
                "priority_weight": 100, "buffer_mins": 20, "status": "ACTIVE",
                "attendee_count": 145,
            },
            "ev-ap-phy": {
                "event_id": "ev-ap-phy", "tenant_id": "apex-coaching", "space_id": "sp-ap101",
                "course_or_dept_code": "JEE-PHY-Mechanics", "cohort_id": "JEE-2027-A",
                "start_time": t0.isoformat(), "end_time": (t0 + timedelta(hours=2)).isoformat(),
                "priority_weight": 50, "buffer_mins": 10, "status": "ACTIVE",
                "attendee_count": 72,
            },
        }

        # Seed Assets
        self.assets = {
            "ast-proj-204": {"asset_id": "ast-proj-204", "tenant_id": "horizon-univ", "space_id": "sp-lh204", "name": "Epson 4K Laser Projector", "category": "AV_PROJECTOR", "cumulative_runtime_hrs": 1940.0, "maintenance_threshold_hrs": 2000.0, "health_status": "WARNING"},
            "ast-hvac-204": {"asset_id": "ast-hvac-204", "tenant_id": "horizon-univ", "space_id": "sp-lh204", "name": "Daikin Chiller Unit East-2A", "category": "HVAC_UNIT", "cumulative_runtime_hrs": 3120.0, "maintenance_threshold_hrs": 4000.0, "health_status": "HEALTHY"},
            "ast-sb-201": {"asset_id": "ast-sb-201", "tenant_id": "horizon-univ", "space_id": "sp-sh201", "name": "Interactive Smartboard 86\"", "category": "SMARTBOARD", "cumulative_runtime_hrs": 820.0, "maintenance_threshold_hrs": 2500.0, "health_status": "HEALTHY"},
            "ast-lab-205": {"asset_id": "ast-lab-205", "tenant_id": "horizon-univ", "space_id": "sp-lab205", "name": "6-DOF Robotic Arm Rig #3", "category": "LAB_APPARATUS", "cumulative_runtime_hrs": 1485.0, "maintenance_threshold_hrs": 1500.0, "health_status": "CRITICAL"},
            "ast-proj-ap1": {"asset_id": "ast-proj-ap1", "tenant_id": "apex-coaching", "space_id": "sp-ap101", "name": "BenQ Smart Projector", "category": "AV_PROJECTOR", "cumulative_runtime_hrs": 610.0, "maintenance_threshold_hrs": 2000.0, "health_status": "HEALTHY"},
        }

        # Seed Historical Zero-PII Occupancy Logs (for Space-Hoarding Broker & Pilot Audit)
        for day_offset in range(1, 15):
            ts_base = (now - timedelta(days=day_offset)).astimezone(campus_timezone())
            # Chronically idle departmental window in SH-202 & LAB-205 on Tuesdays/Thursdays 14:00-17:00
            for hr in (14, 15, 16):
                self.occupancy_logs.append({
                    "timestamp": ts_base.replace(hour=hr, minute=0).isoformat(),
                    "tenant_id": "horizon-univ",
                    "space_id": "sp-sh202",
                    "day_of_week": ts_base.strftime("%A"),
                    "hour": hr,
                    "anon_device_count": 0,
                    "booked": True,
                    "event_type": "WIFI_POLL",
                })
            # Healthy utilization in LH-204
            self.occupancy_logs.append({
                "timestamp": ts_base.replace(hour=10, minute=0).isoformat(),
                "tenant_id": "horizon-univ",
                "space_id": "sp-lh204",
                "day_of_week": ts_base.strftime("%A"),
                "hour": 10,
                "anon_device_count": 118,
                "booked": True,
                "event_type": "WIFI_POLL",
            })

        # Seed Historical Override Events (for Predictive Right-Sizing)
        for i in range(1, 9):
            self.override_events.append({
                "override_id": f"ovr-hist-{i}",
                "tenant_id": "horizon-univ",
                "event_id": "ev-rob401",
                "space_id": "sp-lab205",
                "course_or_dept_code": "ROB-401 Autonomous Lab",
                "scheduled_mins": 180,
                "actual_mins": 132 + (i % 6),
                "released_at": (now - timedelta(days=i * 2)).isoformat(),
                "reason_code": "FINISHED_EARLY",
            })

        # Seed Two-Week Single-Block Pilot Spot-Check Audit Verifications
        pilot_samples = [
            ("sp-sh202", True, True, 2.0),
            ("sp-sh202", True, True, 2.0),
            ("sp-sh201", True, True, 1.5),
            ("sp-sh203", True, True, 2.0),
            ("sp-lh204", False, False, 0.0),
            ("sp-lab205", True, True, 1.5),
            ("sp-sh202", True, False, 0.0),
            ("sp-sh203", True, True, 2.5),
            ("sp-sh201", True, True, 2.0),
            ("sp-lh204", False, False, 0.0),
        ]
        for idx, (sp_id, shadow_rec, manual_empty, hrs) in enumerate(pilot_samples, start=1):
            self.audit_verifications.append({
                "audit_id": f"aud-{idx:02d}",
                "tenant_id": "horizon-univ",
                "building_id": "bldg-east",
                "space_id": sp_id,
                "checked_at": (now - timedelta(days=idx)).isoformat(),
                "shadow_recommended_release": shadow_rec,
                "manual_spot_check_empty": manual_empty,
                "wasted_hours_recovered": hrs if (shadow_rec and manual_empty) else 0.0,
            })

        self.emit_event("horizon-univ", "SYSTEM_BOOT", {"message": "OmniSpace 6-Phase Unified Digital Twin initialized."})


def _collection(name: str) -> property:
    def read(store: OmniSpaceStore) -> Any:
        return store._data()[name]

    def replace(store: OmniSpaceStore, value: Any) -> None:
        store._data()[name] = value

    return property(read, replace)


for _name in PARTS:
    setattr(OmniSpaceStore, _name, _collection(_name))
