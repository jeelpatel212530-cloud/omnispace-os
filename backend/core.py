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
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from backend.layout import PARTS, current_work, empty_data
from backend.occupancy import LOOK_BACK_DAYS, USUAL_DAY_COLUMNS, per_hour, usual_day

PII_FORBIDDEN_KEYS = {
    "name", "full_name", "student_name", "employee_name", "faculty_name",
    "patient_name", "patient_id", "mrn", "diagnosis", "medical_record",
    "visitor_name", "visitor_phone", "visitor_email", "dob", "date_of_birth",
    "national_id", "license_plate",
    "email", "email_address", "phone", "phone_number", "mobile",
    "mac", "mac_address", "aadhaar", "aadhaar_no", "ssn", "pan", "pan_no",
    "user_id", "student_id", "employee_id", "roll_no", "ip_address",
}

HARD_EXCLUDED_SPACE_TYPES = {
    "wet_lab", "cold_storage", "server_room",
    "icu", "operating_theatre", "ot", "negative_pressure_room",
}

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
        "copilot_tools": [
            "find_available_spaces",
            "book_space",
            "create_work_order",
            "early_release_room",
            "run_space_hoarding_broker",
            "run_predictive_right_sizing",
            "evaluate_bms_savings",
        ],
    },
    "FACILITY_MANAGER": {
        "read_spaces": True,
        "write_spaces": True,
        "manage_hierarchy": True,
        "schedule_events": False,
        "preempt_events": False,
        "early_release": True,
        "manage_work_orders": True,
        "run_analytics": True,
        "manage_bms": True,
        "view_triage": True,
        "manage_pilot": False,
        "copilot_tools": [
            "find_available_spaces",
            "create_work_order",
            "early_release_room",
            "evaluate_bms_savings",
        ],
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
        "copilot_tools": [
            "find_available_spaces",
            "early_release_room",
        ],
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
        "copilot_tools": [
            "find_available_spaces",
        ],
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
        self.org_vertical_profiles: Dict[str, Dict[str, Any]] = {}
        self.gatepasses: Dict[str, Dict[str, Any]] = {}
        self.gate_parking_telemetry: Dict[str, Dict[str, Any]] = {}
        self.shift_rosters: Dict[str, List[Dict[str, Any]]] = {}
        self.sla_policies: Dict[str, Dict[str, Any]] = {}
        self.sla_audit_log: List[Dict[str, Any]] = []
        self.sustainability_logs: List[Dict[str, Any]] = []
        self.kiosk_sync_ids: Dict[str, Dict[str, Any]] = {}
        self.notification_configs: Dict[str, Dict[str, Any]] = {}
        self.notification_dispatch_log: List[Dict[str, Any]] = []
        self.voice_configs: Dict[str, Dict[str, Any]] = {}
        self.voice_audit_log: List[Dict[str, Any]] = []
        self._event_listeners: List[Any] = getattr(self, "_event_listeners", [])  # a reset keeps live screens connected
        self._seed_demo_data()

    def _data(self) -> Any:
        work = current_work.get()
        return work.view if work is not None and work.store is self and work.view is not None else self.shared_data

    # ------------------------------------------------------------------
    # Tenant-scoped helpers (RLS mirror)
    # ------------------------------------------------------------------
    def _assert_tenant(self, tenant_id: str) -> Dict[str, Any]:
        org = self.organizations.get(tenant_id)
        if not org:
            raise TenantIsolationError(f"Unknown or unauthorized tenant: {tenant_id}")
        return org

    def list_by_tenant(self, table: Dict[str, Dict[str, Any]], tenant_id: str) -> List[Dict[str, Any]]:
        self._assert_tenant(tenant_id)
        return [copy.deepcopy(v) for v in table.values() if v.get("tenant_id") == tenant_id]

    def get_by_tenant(self, table: Dict[str, Dict[str, Any]], tenant_id: str, item_id: str) -> Dict[str, Any]:
        self._assert_tenant(tenant_id)
        row = table.get(item_id)
        if not row or row.get("tenant_id") != tenant_id:
            raise TenantIsolationError(f"Record '{item_id}' not found in tenant '{tenant_id}'.")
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

    def compute_live_color(self, tenant_id: str, space_id: str) -> Tuple[str, str]:
        """
        4-color priority state machine:
        Red (Maintenance Active) > Amber (Ghost Candidate) > Blue (Occupied) > Green (Available)
        """
        space = self.get_by_tenant(self.spaces, tenant_id, space_id)
        live = self.space_live_state.get(space_id, {})
        active_wo = any(
            wo["tenant_id"] == tenant_id
            and wo["space_id"] == space_id
            and wo["status"] in ("OPEN", "IN_PROGRESS")
            for wo in self.work_orders.values()
        )
        if space.get("status") == "MAINTENANCE_CLOSED" or active_wo:
            return "MAINTENANCE_ACTIVE", "#EF4444"
        if live.get("ghost_candidate"):
            return "GHOST_CANDIDATE", "#F59E0B"
        if live.get("is_occupied"):
            return "OCCUPIED", "#3B82F6"
        return "AVAILABLE", "#10B981"

    def get_enriched_spaces(self, tenant_id: str) -> List[Dict[str, Any]]:
        spaces = self.list_by_tenant(self.spaces, tenant_id)
        result = []
        for s in spaces:
            state_label, color_hex = self.compute_live_color(tenant_id, s["space_id"])
            live = self.space_live_state.get(s["space_id"], {})
            bldg = self.buildings.get(s["building_id"], {})
            flr = self.floors.get(s.get("floor_id", ""), {})
            zone = self.zones.get(s["zone_id"], {})
            room_assets = [
                a for a in self.assets.values()
                if a["tenant_id"] == tenant_id and a["space_id"] == s["space_id"]
            ]
            open_wos = [
                w for w in self.work_orders.values()
                if w["tenant_id"] == tenant_id
                and w["space_id"] == s["space_id"]
                and w["status"] in ("OPEN", "IN_PROGRESS")
            ]
            s["live_state"] = state_label
            s["color_hex"] = color_hex
            s["is_occupied"] = bool(live.get("is_occupied", False))
            s["state_source"] = live.get("state_source", "CALENDAR_SYNC")
            s["anon_device_count"] = int(live.get("anon_device_count", 0))
            s["override_active"] = bool(live.get("override_active", False))
            s["ghost_candidate"] = bool(live.get("ghost_candidate", False))
            s["last_telemetry_at"] = live.get("last_telemetry_at")
            s["building_name"] = bldg.get("name", "")
            s["floor_name"] = flr.get("name", "Floor 1")
            s["operational_mode"] = bldg.get("operational_mode", "SHADOW_RECOMMEND")
            s["zone_name"] = zone.get("name", "")
            s["asset_count"] = len(room_assets)
            s["open_work_orders"] = len(open_wos)
            result.append(s)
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

    def enrich_building(self, bldg: Dict[str, Any]) -> Dict[str, Any]:
        enriched = copy.deepcopy(bldg)
        defaults = self.DEFAULT_BUILDING_WAYFINDING.get(enriched.get("building_id", ""), {
            "address": f"{enriched.get('name', 'Campus Building')}, Ahmedabad, Gujarat",
            "latitude": 23.0365,
            "longitude": 72.5462,
            "entrance_landmark": "Main Building Entrance & Reception Desk",
            "accessibility_notes": "Step-free entrance & main lobby elevator access",
            "corridor_layout": "Central Corridor with Left & Right Wing Rooms",
        })
        for k, v in defaults.items():
            enriched.setdefault(k, v)
        return enriched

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

    def get_space_navigation(self, tenant_id: str, space_id: str) -> Dict[str, Any]:
        sp = next((s for s in self.get_enriched_spaces(tenant_id) if s["space_id"] == space_id), None)
        if not sp:
            raise TenantIsolationError(f"Record '{space_id}' not found in tenant '{tenant_id}'.")
        bldg = self.enrich_building(self.get_by_tenant(self.buildings, tenant_id, sp["building_id"]))
        bldg_spaces = sorted(
            [s for s in self.get_enriched_spaces(tenant_id) if s["building_id"] == sp["building_id"]],
            key=lambda x: x["code"],
        )
        idx = next((i for i, s in enumerate(bldg_spaces) if s["space_id"] == space_id), 0)
        side = "LEFT" if idx % 2 == 0 else "RIGHT"
        door_num = (idx // 2) + 1
        dist_m = door_num * 14
        lat = round(float(bldg["latitude"]) + (0.00003 * door_num), 6)
        lng = round(float(bldg["longitude"]) + (-0.00003 if side == "LEFT" else 0.00003), 6)
        room_title = f"{sp['code']} ({sp['name']}) - {bldg['name']}"
        return {
            "space_id": sp["space_id"],
            "code": sp["code"],
            "name": sp["name"],
            "building_id": bldg["building_id"],
            "building_name": bldg["name"],
            "floor_name": sp.get("floor_name", "Floor 1"),
            "zone_name": sp.get("zone_name", ""),
            "address": bldg["address"],
            "entrance_landmark": bldg["entrance_landmark"],
            "accessibility_notes": bldg["accessibility_notes"],
            "latitude": lat,
            "longitude": lng,
            "corridor_side": side,
            "door_order": door_num,
            "approx_meters_from_lift": dist_m,
            "step_by_step": (
                f"Enter {bldg['name']} via {bldg['entrance_landmark']} -> "
                f"Take Central Stairs/Elevator to {sp.get('floor_name', 'Floor 1')} -> "
                f"Walk ~{dist_m}m down Central Corridor -> "
                f"{sp['code']} ({sp['name']}) is Door #{door_num} on your {side}."
            ),
            "navigation_links": self.build_all_map_links(lat, lng, room_title, bldg["address"]),
        }

    def get_building_wayfinding(self, tenant_id: str, building_id: str) -> Dict[str, Any]:
        bldg = self.enrich_building(self.get_by_tenant(self.buildings, tenant_id, building_id))
        lat = float(bldg["latitude"])
        lng = float(bldg["longitude"])
        nav_links = self.build_all_map_links(lat, lng, bldg["name"], bldg["address"])
        spaces = [s for s in self.get_enriched_spaces(tenant_id) if s["building_id"] == building_id]
        corridor_rooms = []
        for idx, sp in enumerate(spaces):
            side = "LEFT" if idx % 2 == 0 else "RIGHT"
            door_num = (idx // 2) + 1
            corridor_rooms.append({
                "space_id": sp["space_id"],
                "code": sp["code"],
                "name": sp["name"],
                "floor_name": sp.get("floor_name", "Floor 1"),
                "zone_name": sp.get("zone_name", ""),
                "capacity": sp["capacity"],
                "live_state": sp["live_state"],
                "color_hex": sp["color_hex"],
                "corridor_side": side,
                "door_order": door_num,
                "approx_meters_from_lift": door_num * 14,
                "step_by_step": (
                    f"Enter via {bldg['entrance_landmark']} -> "
                    f"Head to {sp.get('floor_name', 'Floor 1')} via Central Stairs/Elevator -> "
                    f"Walk ~{door_num * 14}m down Central Corridor -> "
                    f"{sp['code']} ({sp['name']}) is door #{door_num} on your {side}."
                ),
            })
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
            "navigation_links": nav_links,
            "corridor_rooms": corridor_rooms,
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
            "sp-lh204": {"space_id": "sp-lh204", "tenant_id": "horizon-univ", "is_occupied": True, "state_source": "WIFI_SNMP", "anon_device_count": 112, "occupied_until": (now + timedelta(hours=1)).isoformat(), "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-sh201": {"space_id": "sp-sh201", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "QR_PLAQUE", "anon_device_count": 0, "occupied_until": None, "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-sh202": {"space_id": "sp-sh202", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "WIFI_SNMP", "anon_device_count": 0, "occupied_until": (now + timedelta(minutes=45)).isoformat(), "override_active": False, "ghost_candidate": True, "last_telemetry_at": now_iso},
            "sp-sh203": {"space_id": "sp-sh203", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0, "occupied_until": None, "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-lab205": {"space_id": "sp-lab205", "tenant_id": "horizon-univ", "is_occupied": True, "state_source": "IOT_WEBHOOK", "anon_device_count": 34, "occupied_until": (now + timedelta(hours=2)).isoformat(), "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-wet206": {"space_id": "sp-wet206", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0, "occupied_until": None, "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-srv207": {"space_id": "sp-srv207", "tenant_id": "horizon-univ", "is_occupied": True, "state_source": "IOT_WEBHOOK", "anon_device_count": 2, "occupied_until": None, "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-wh101": {"space_id": "sp-wh101", "tenant_id": "horizon-univ", "is_occupied": False, "state_source": "CALENDAR_SYNC", "anon_device_count": 0, "occupied_until": None, "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-ap101": {"space_id": "sp-ap101", "tenant_id": "apex-coaching", "is_occupied": True, "state_source": "QR_PLAQUE", "anon_device_count": 0, "occupied_until": (now + timedelta(hours=1)).isoformat(), "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
            "sp-ap102": {"space_id": "sp-ap102", "tenant_id": "apex-coaching", "is_occupied": False, "state_source": "QR_PLAQUE", "anon_device_count": 0, "occupied_until": None, "override_active": False, "ghost_candidate": False, "last_telemetry_at": now_iso},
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
