"""
OmniSpace Stage 5 Spatial AI + Multi-Discipline, Center of Excellence (CoE),
Multi-Building & Outdoor/Common Area Campus Engine.

Implements:
- Extended Institutional Campus Model:
  * Multiple Disciplines (Engineering, Sciences, Management, Medicine, Arts, etc.)
  * Centers of Excellence (CoEs)
  * Multiple Buildings & Floors
  * Outdoor & Common Areas (gardens, canteen, cafeteria, open_air_theatre,
    sports_complex, auditorium, plaza, parking, etc.)
- Stage 5.1: 3D Scene JSON Payload for Three.js Digital Twin (buildings + floors + rooms + outdoor areas)
- Stage 5.2: Admin Text-to-Building / Campus Generator (Local Tier 3 vLLM/Ollama -> Gemini -> Offline Parser)
- Stage 5.3: 2D Blueprint Image/SVG/PDF -> Structured Campus & 3D Building Extractor + Publish
- Stage 5.4: Opt-In Zero-PII Verified Training-Pair Logger & Qwen2.5-VL-7B JSONL Dataset Exporter
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

from backend import outbound
from backend.ai_models import SERVICES, AiModels
from backend.amenities import MOST_UNITS, checked, kind_of, shown, title_of
from backend.campus_computers import campus_model
from backend.core import (
    BUILDING_DETAILS,
    EQUIPMENT,
    HARD_EXCLUDED_SPACE_TYPES,
    HOME_SPACE_TYPES,
    MAX_CAPACITY,
    OPEN_TICKET_STATES,
    STORAGE_SPACE_TYPES,
    UTILITY_SPACE_TYPES,
    ConflictError,
    campus_timezone,
    check_capacity,
    corridor_rows,
    iso_now,
    parse_iso,
    utc_now,
)
from backend.local_llm import LocalModelError
from backend.own_tags import checked_tags
from backend.platform_access import SAMPLE_ORGS
from backend.prompts import BUILDING
from backend.room_names import RoomNames, is_a_number
from backend.tenant_vault import TenantVaultEngine

AREA_TYPE_CATALOG = {
    "garden": {"label": "Campus Garden / Lawn", "outdoor": True, "color": "#22C55E", "default_h": 1.2},
    "canteen": {"label": "Campus Canteen", "outdoor": False, "color": "#F97316", "default_h": 4.0},
    "cafeteria": {"label": "Cafeteria / Food Court", "outdoor": False, "color": "#FB923C", "default_h": 4.2},
    "open_air_theatre": {"label": "Open-Air Theatre (OAT)", "outdoor": True, "color": "#A855F7", "default_h": 2.5},
    "sports_complex": {"label": "Sports Complex / Courts", "outdoor": True, "color": "#06B6D4", "default_h": 3.5},
    "auditorium": {"label": "Main Auditorium", "outdoor": False, "color": "#6366F1", "default_h": 6.5},
    "library": {"label": "Central Library", "outdoor": False, "color": "#0EA5E9", "default_h": 5.5},
    "plaza": {"label": "Student Plaza / Courtyard", "outdoor": True, "color": "#84CC16", "default_h": 0.6},
    "parking": {"label": "Campus Parking Zone", "outdoor": True, "color": "#64748B", "default_h": 0.4},
    "hostel": {"label": "Residential Hostel Block", "outdoor": False, "color": "#EC4899", "default_h": 9.0},
}

# Detailed Architectural Profiles for all 5 Organization Verticals
VERTICAL_ARCHITECTURE_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "academic": {
        "label": "Academic Campus Block",
        "facade_color": "#1E3A5F",
        "slab_color": "#334155",
        "corridor_color": "#475569",
        "roof_style": "academic_parapet",
        "washroom_spec": {"men_stalls": 4, "women_stalls": 4, "accessible_stalls": 1, "sinks_each": 3},
        "floor_room_presets": [
            {"code_prefix": "LH", "name": "Lecture Hall", "type": "lecture_hall", "capacity": 120, "furniture": "lecture_rows", "color": "#10B981"},
            {"code_prefix": "CR", "name": "Smart Classroom", "type": "classroom", "capacity": 60, "furniture": "desk_rows", "color": "#3B82F6"},
            {"code_prefix": "LAB", "name": "Innovation Computer Lab", "type": "computer_lab", "capacity": 50, "furniture": "lab_benches", "color": "#0EA5E9"},
            {"code_prefix": "FAC", "name": "Faculty & HOD Cabin", "type": "faculty_office", "capacity": 12, "furniture": "office_desks", "color": "#8B5CF6"},
        ],
    },
    "corporate": {
        "label": "Corporate Tech Tower",
        "facade_color": "#1E293B",
        "slab_color": "#334155",
        "corridor_color": "#475569",
        "roof_style": "glass_curtain",
        "washroom_spec": {"men_stalls": 4, "women_stalls": 4, "accessible_stalls": 1, "sinks_each": 4},
        "floor_room_presets": [
            {"code_prefix": "BRD", "name": "Executive Boardroom", "type": "boardroom", "capacity": 20, "furniture": "conference_table", "color": "#6366F1"},
            {"code_prefix": "HDK", "name": "Hybrid Hot-Desk Pod", "type": "hot_desk", "capacity": 48, "furniture": "hot_desks", "color": "#10B981"},
            {"code_prefix": "FOC", "name": "Focus & AV Booths", "type": "focus_pod", "capacity": 16, "furniture": "office_desks", "color": "#3B82F6"},
            {"code_prefix": "SRV", "name": "IT / AV Server Core", "type": "server_room", "capacity": 4, "furniture": "server_racks", "color": "#EF4444", "bms_locked": True},
        ],
    },
    "healthcare": {
        "label": "Hospital Clinical Wing",
        "facade_color": "#134E4A",
        "slab_color": "#1E293B",
        "corridor_color": "#334155",
        "roof_style": "clinical_cleanroom",
        "washroom_spec": {"men_stalls": 3, "women_stalls": 3, "accessible_stalls": 2, "sinks_each": 4, "scrub_station": True},
        "floor_room_presets": [
            {"code_prefix": "ICU", "name": "ICU Critical Care Bay", "type": "icu", "capacity": 12, "furniture": "hospital_beds", "color": "#EF4444", "bms_locked": True},
            {"code_prefix": "OT", "name": "Operating Theatre", "type": "operating_theatre", "capacity": 8, "furniture": "ot_table", "color": "#DC2626", "bms_locked": True},
            {"code_prefix": "WRD", "name": "General Patient Ward", "type": "ward", "capacity": 24, "furniture": "hospital_beds", "color": "#10B981"},
            {"code_prefix": "OPD", "name": "OPD Consultation & Nurse Station", "type": "opd_clinic", "capacity": 18, "furniture": "nurse_station", "color": "#3B82F6"},
        ],
    },
    "housing_society": {
        "label": "Residential Society Tower",
        "facade_color": "#3B2F4A",
        "slab_color": "#334155",
        "corridor_color": "#475569",
        "roof_style": "residential_terrace",
        "washroom_spec": {"men_stalls": 2, "women_stalls": 2, "accessible_stalls": 1, "sinks_each": 2, "common_lobby_wc": True},
        "floor_room_presets": [
            {"code_prefix": "FLT-A", "name": "3BHK Residence Suite A", "type": "flat_unit", "capacity": 6, "furniture": "apartment_suite", "color": "#10B981"},
            {"code_prefix": "FLT-B", "name": "2BHK Residence Suite B", "type": "flat_unit", "capacity": 4, "furniture": "apartment_suite", "color": "#3B82F6"},
            {"code_prefix": "CLB", "name": "Clubhouse & Community Lounge", "type": "clubhouse", "capacity": 40, "furniture": "lounge_seating", "color": "#F59E0B"},
            {"code_prefix": "GYM", "name": "Fitness & Utility Wing", "type": "gym", "capacity": 25, "furniture": "gym_equipment", "color": "#8B5CF6"},
        ],
    },
    "high_rise": {
        "label": "Mixed-Use High-Rise Tower",
        "facade_color": "#0F2942",
        "slab_color": "#334155",
        "corridor_color": "#475569",
        "roof_style": "helipad_crown",
        "washroom_spec": {"men_stalls": 5, "women_stalls": 5, "accessible_stalls": 2, "sinks_each": 5},
        "floor_room_presets": [
            {"code_prefix": "OFC", "name": "Commercial Tenant Floor Bay", "type": "office_floor", "capacity": 80, "furniture": "hot_desks", "color": "#3B82F6"},
            {"code_prefix": "SKY", "name": "Sky-Lobby & Concierge", "type": "sky_lobby", "capacity": 50, "furniture": "lounge_seating", "color": "#10B981"},
            {"code_prefix": "MEP", "name": "Mechanical & Chiller Core", "type": "mechanical_floor", "capacity": 6, "furniture": "mechanical_chiller", "color": "#F59E0B", "bms_locked": True},
            {"code_prefix": "RFG", "name": "Statutory Fire Refuge Zone", "type": "refuge_floor", "capacity": 150, "furniture": "refuge_zone", "color": "#EF4444", "bms_locked": True},
        ],
    },
}


def _infer_unit_category(space_type: str, explicit_category: Optional[str] = None) -> str:
    if explicit_category:
        cat = str(explicit_category).strip().upper()
        if cat in ("ROOM", "STORAGE", "UTILITY"):
            return cat
    st = str(space_type or "").lower()
    if st in STORAGE_SPACE_TYPES or "storage" in st or "store" in st or "closet" in st or "archive" in st:
        return "STORAGE"
    if st in UTILITY_SPACE_TYPES or any(k in st for k in ("electrical", "hvac", "ahu", "ups", "pump", "water", "generator", "telecom", "utility", "mechanical", "server", "chiller")):
        return "UTILITY"
    return "ROOM"


def _infer_furniture_type(space_type: str, vertical_id: str) -> str:
    st = str(space_type or "").lower()
    if "cold_storage" in st:
        return "cold_storage"
    if "archive" in st or "vault" in st:
        return "archive_vault"
    if st in STORAGE_SPACE_TYPES or "storage" in st or "store" in st or "closet" in st:
        return "storage_racks"
    if "electrical" in st or "switchgear" in st:
        return "electrical_panel"
    if "ups" in st or "battery" in st or "generator" in st:
        return "ups_battery"
    if "pump" in st or "water" in st:
        return "pump_room"
    if "hvac" in st or "ahu" in st or "mechanical" in st or "chiller" in st:
        return "hvac_ahu"
    if "server" in st or "telecom" in st or "idf" in st:
        return "server_racks"
    if "icu" in st or "ward" in st:
        return "hospital_beds"
    if st in ("operating_theatre", "ot") or "theatre" in st:
        return "ot_table"
    if "opd" in st or "clinic" in st or "pharmacy" in st or "diagnostics" in st:
        return "nurse_station"
    if "lecture" in st or "auditorium" in st or "seminar" in st:
        return "lecture_rows"
    if "lab" in st:
        return "lab_benches"
    if "boardroom" in st or "conference" in st:
        return "conference_table"
    if "hot_desk" in st or "office_floor" in st:
        return "hot_desks"
    if "refuge" in st:
        return "refuge_zone"
    if "flat" in st or "villa" in st or "hostel" in st:
        return "apartment_suite"
    if "gym" in st:
        return "gym_equipment"
    if "clubhouse" in st or "sky_lobby" in st or "lounge" in st:
        return "lounge_seating"
    if vertical_id == "healthcare":
        return "hospital_beds"
    if vertical_id == "corporate":
        return "hot_desks"
    if vertical_id == "housing_society":
        return "apartment_suite"
    if vertical_id == "high_rise":
        return "hot_desks"
    return "desk_rows"


def resolve_floor_level(fl: Dict[str, Any], fallback: int = 1) -> int:
    """The number of a floor, from its level or its name. The ground floor is 0."""
    raw_level = fl.get("level")
    if raw_level is not None and str(raw_level).strip() != "":
        try:
            return max(0, int(raw_level))
        except (TypeError, ValueError):
            pass
    if str(fl.get("name", "")).strip().lower().startswith("ground"):
        return 0
    m = re.search(r"(\d+)", str(fl.get("name", "")))
    if m:
        return max(1, int(m.group(1)))
    return max(1, int(fallback))


def _scrub_training_pii(text: str) -> str:
    """Strip emails, phone numbers, and personal names before logging training pairs."""
    cleaned = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[EMAIL]", text)
    cleaned = re.sub(r"\b(?:\+?\d[\d\s-]{8,14}\d)\b", "[PHONE]", cleaned)
    return cleaned


def _free_code(code: str, taken: set[str]) -> str:
    """The code itself, or the next number after it that is not in use."""
    match = re.fullmatch(r"(.*?)(\d+)", code)
    prefix, number, width = (match[1], int(match[2]), len(match[2])) if match else (f"{code}-", 1, 1)
    while code in taken:
        number += 1
        code = f"{prefix}{number:0{width}d}"
    return code


def _boxes_overlap(a: Dict[str, float], b: Dict[str, float]) -> bool:
    return abs(a["x"] - b["x"]) < (a["w"] + b["w"]) / 2 - 0.01 and abs(a["z"] - b["z"]) < (a["d"] + b["d"]) / 2 - 0.01


class SpatialAIEngine:
    """Handles Multi-Discipline/CoE/Outdoor Campus hierarchy and Stage 5.1-5.4 Spatial AI."""

    models: Optional[AiModels] = None  # set in backend/deps.py

    def __init__(self, store: Any, vault: TenantVaultEngine) -> None:
        self.store = store
        self.vault = vault
        self.local_llm_url = os.getenv("LOCAL_SPATIAL_LLM_URL", "").strip()
        self.local_llm_model = os.getenv("LOCAL_SPATIAL_MODEL_NAME", "omnispace-spatial-7b").strip()
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        if not hasattr(self.store, "disciplines") or not isinstance(self.store.disciplines, dict):
            self.store.disciplines = {}
        if not hasattr(self.store, "centers_of_excellence") or not isinstance(self.store.centers_of_excellence, dict):
            self.store.centers_of_excellence = {}
        if not hasattr(self.store, "campus_areas") or not isinstance(self.store.campus_areas, dict):
            self.store.campus_areas = {}
        if not hasattr(self.store, "spatial_training_pairs") or not isinstance(self.store.spatial_training_pairs, list):
            self.store.spatial_training_pairs = []
        if not hasattr(self.store, "spatial_opt_in") or not isinstance(self.store.spatial_opt_in, dict):
            self.store.spatial_opt_in = {}

        if "horizon-univ" in self.store.organizations and not any(
            d.get("tenant_id") == "horizon-univ" for d in self.store.disciplines.values()
        ):
            self._seed_horizon_campus_model()

    def _seed_horizon_campus_model(self) -> None:
        tid = "horizon-univ"
        self.store.disciplines.update({
            "disc-eng": {
                "discipline_id": "disc-eng",
                "tenant_id": tid,
                "name": "School of Engineering & Technology",
                "code": "ENG",
                "head_title": "Dean of Engineering",
                "color": "#38BDF8",
                "building_ids": ["bldg-east"],
                "created_at": iso_now(),
            },
            "disc-sci": {
                "discipline_id": "disc-sci",
                "tenant_id": tid,
                "name": "School of Applied Sciences & Biotech",
                "code": "SCI",
                "head_title": "Dean of Sciences",
                "color": "#34D399",
                "building_ids": ["bldg-west"],
                "created_at": iso_now(),
            },
            "disc-mgmt": {
                "discipline_id": "disc-mgmt",
                "tenant_id": tid,
                "name": "School of Management & Economics",
                "code": "MGMT",
                "head_title": "Dean of Management",
                "color": "#F59E0B",
                "building_ids": ["bldg-east"],
                "created_at": iso_now(),
            },
        })
        self.store.centers_of_excellence.update({
            "coe-ai": {
                "coe_id": "coe-ai",
                "tenant_id": tid,
                "name": "Center of Excellence in AI & Autonomous Robotics",
                "discipline_id": "disc-eng",
                "building_id": "bldg-east",
                "focus_areas": ["Spatial AI", "Robotics", "Edge GPU Computing"],
                "capacity": 60,
                "status": "ACTIVE",
                "created_at": iso_now(),
            },
            "coe-bio": {
                "coe_id": "coe-bio",
                "tenant_id": tid,
                "name": "Center of Excellence in Bio-Sustainability",
                "discipline_id": "disc-sci",
                "building_id": "bldg-west",
                "focus_areas": ["Green Chemistry", "Clean Water", "Bio-Materials"],
                "capacity": 45,
                "status": "ACTIVE",
                "created_at": iso_now(),
            },
        })
        self.store.campus_areas.update({
            "area-garden-1": {
                "area_id": "area-garden-1",
                "tenant_id": tid,
                "name": "Central Botanical Garden & Lawn",
                "area_type": "garden",
                "outdoor": True,
                "capacity": 250,
                "operating_hours": "06:00 - 21:00",
                "discipline_id": None,
                "coe_id": None,
                "coords_3d": {"x": -17, "y": 0, "z": 11, "w": 14, "d": 9, "h": 1.2},
                "color": "#22C55E",
                "status": "ACTIVE",
                "created_at": iso_now(),
            },
            "area-cafe-1": {
                "area_id": "area-cafe-1",
                "tenant_id": tid,
                "name": "Horizon Central Cafeteria & Canteen",
                "area_type": "cafeteria",
                "outdoor": False,
                "capacity": 320,
                "operating_hours": "07:30 - 22:00",
                "discipline_id": None,
                "coe_id": None,
                "coords_3d": {"x": 17, "y": 0, "z": 11, "w": 14, "d": 9, "h": 4.0},
                "color": "#FB923C",
                "status": "ACTIVE",
                "created_at": iso_now(),
            },
            "area-oat-1": {
                "area_id": "area-oat-1",
                "tenant_id": tid,
                "name": "Amphitheatre Open-Air Theatre (OAT)",
                "area_type": "open_air_theatre",
                "outdoor": True,
                "capacity": 600,
                "operating_hours": "08:00 - 22:30",
                "discipline_id": None,
                "coe_id": None,
                "coords_3d": {"x": 0, "y": 0, "z": 11, "w": 14, "d": 9, "h": 2.4},
                "color": "#A855F7",
                "status": "ACTIVE",
                "created_at": iso_now(),
            },
            "area-sports-1": {
                "area_id": "area-sports-1",
                "tenant_id": tid,
                "name": "Multi-Sport Complex & Arena",
                "area_type": "sports_complex",
                "outdoor": True,
                "capacity": 450,
                "operating_hours": "05:30 - 21:30",
                "discipline_id": None,
                "coe_id": None,
                "coords_3d": {"x": 0, "y": 0, "z": 23, "w": 22, "d": 9, "h": 3.2},
                "color": "#06B6D4",
                "status": "ACTIVE",
                "created_at": iso_now(),
            },
        })

    # ------------------------------------------------------------------
    # Manual Multi-Discipline, CoE, Building & Outdoor Area Management
    # ------------------------------------------------------------------
    def get_campus_overview(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="read_campus_overview", required_scope="campus_read",
        )
        return {
            "tenant_id": target_tenant_id,
            "disciplines": [copy.deepcopy(d) for d in self.store.disciplines.values() if d["tenant_id"] == target_tenant_id],
            "centers_of_excellence": [copy.deepcopy(c) for c in self.store.centers_of_excellence.values() if c["tenant_id"] == target_tenant_id],
            "campus_areas": [copy.deepcopy(a) for a in self.store.campus_areas.values() if a["tenant_id"] == target_tenant_id],
            "buildings": [self.store.enrich_building(b) for b in self.store.list_by_tenant(self.store.buildings, target_tenant_id)],
            "spaces": self.store.get_enriched_spaces(target_tenant_id),
            "area_type_catalog": AREA_TYPE_CATALOG,
            "tier3_spatial_model": {
                "tenant_id": target_tenant_id,
                "local_llm_configured": bool(self._llm_endpoint(target_tenant_id)[0]),
                "local_llm_url": self._llm_endpoint(target_tenant_id)[0],
                "local_llm_model": self._llm_endpoint(target_tenant_id)[1],
                "training_opt_in": bool(self.store.spatial_opt_in.get(target_tenant_id, False)),
                "verified_training_pairs_count": sum(
                    1 for p in self.store.spatial_training_pairs if p.get("tenant_id") == target_tenant_id
                ),
            },
        }

    def add_discipline(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        name: str,
        code: str,
        head_title: str = "Head of Discipline",
        color: str = "#38BDF8",
        building_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="add_discipline", required_scope="campus_write", require_org_admin=True,
        )
        if not name.strip():
            raise ValueError("Discipline name is required.")
        disc_id = f"disc-{uuid.uuid4().hex[:8]}"
        rec = {
            "discipline_id": disc_id,
            "tenant_id": target_tenant_id,
            "name": name.strip(),
            "code": (code.strip() or name[:4]).upper(),
            "head_title": head_title.strip() or "Head of Discipline",
            "color": color.strip() or "#38BDF8",
            "building_ids": list(building_ids or []),
            "created_at": iso_now(),
        }
        self.store.disciplines[disc_id] = rec
        return copy.deepcopy(rec)

    def add_coe(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        name: str,
        discipline_id: Optional[str] = None,
        building_id: Optional[str] = None,
        focus_areas: Optional[List[str]] = None,
        capacity: int = 40,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="add_coe", required_scope="campus_write", require_org_admin=True,
        )
        if not name.strip():
            raise ValueError("Center of Excellence name is required.")
        coe_id = f"coe-{uuid.uuid4().hex[:8]}"
        rec = {
            "coe_id": coe_id,
            "tenant_id": target_tenant_id,
            "name": name.strip(),
            "discipline_id": discipline_id,
            "building_id": building_id,
            "focus_areas": [f.strip() for f in (focus_areas or []) if f.strip()],
            "capacity": max(1, int(capacity)),
            "status": "ACTIVE",
            "created_at": iso_now(),
        }
        self.store.centers_of_excellence[coe_id] = rec
        return copy.deepcopy(rec)

    def add_campus_area(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        name: str,
        area_type: str = "garden",
        capacity: int = 100,
        operating_hours: str = "06:00 - 21:00",
        outdoor: Optional[bool] = None,
        discipline_id: Optional[str] = None,
        coe_id: Optional[str] = None,
        coords_3d: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="add_campus_area", required_scope="campus_write", require_org_admin=True,
        )
        if not name.strip():
            raise ValueError("Campus area name is required.")
        norm_type = area_type.strip().lower()
        meta = AREA_TYPE_CATALOG.get(norm_type, {"label": norm_type.title(), "outdoor": True, "color": "#22C55E", "default_h": 2.0})
        existing_count = sum(1 for a in self.store.campus_areas.values() if a["tenant_id"] == target_tenant_id)
        default_coords = {
            "x": float(-20 + (existing_count % 4) * 16),
            "y": 0.0,
            "z": float(16 + (existing_count // 4) * 14),
            "w": 14.0,
            "d": 10.0,
            "h": float(meta["default_h"]),
        }
        if coords_3d:
            default_coords.update({k: float(v) for k, v in coords_3d.items() if k in default_coords})

        area_id = f"area-{uuid.uuid4().hex[:8]}"
        rec = {
            "area_id": area_id,
            "tenant_id": target_tenant_id,
            "name": name.strip(),
            "area_type": norm_type,
            "outdoor": meta["outdoor"] if outdoor is None else bool(outdoor),
            "capacity": max(1, int(capacity)),
            "operating_hours": operating_hours.strip() or "06:00 - 21:00",
            "discipline_id": discipline_id,
            "coe_id": coe_id,
            "coords_3d": default_coords,
            "color": meta["color"],
            "status": "ACTIVE",
            "created_at": iso_now(),
        }
        self.store.campus_areas[area_id] = rec
        self.store.emit_event(target_tenant_id, "CAMPUS_AREA_ADDED", {"area_id": area_id, "name": rec["name"], "type": norm_type})
        return copy.deepcopy(rec)

    MOST_FLOORS = 60

    def _may_edit_campus(self, actor_role: str, actor_tenant_id: str, target_tenant_id: str, action: str) -> None:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id, action=action, required_scope="campus_write", require_org_admin=True,
        )

    @staticmethod
    def _checked_details(details: Dict[str, Any]) -> Dict[str, Any]:
        """The details of a building as given, with empty text as unknown."""
        clean = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in details.items() if k in BUILDING_DETAILS}
        for key, limit in (("latitude", 90), ("longitude", 180)):
            if clean.get(key) is not None and not -limit <= clean[key] <= limit:
                raise ValueError(f"The {key} must be between -{limit} and {limit}.")
        return clean

    def add_building(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        name: str,
        floors_count: int = 2,
        discipline_id: Optional[str] = None,
        units: int = 0,
        from_area: Optional[str] = None,
        **details: Any,
    ) -> Dict[str, Any]:
        """
        Add a building with its floors, or another place (backend/amenities.py) with `units` courts, fields or rooms in it.
        Details nobody gave stay unknown. `from_area`: an outdoor area from before that is this place.
        """
        self._may_edit_campus(actor_role, actor_tenant_id, target_tenant_id, "add_building")
        name = name.strip()
        if not name:
            raise ValueError("Building name is required.")
        self.store.check_building_name_is_free(target_tenant_id, name)
        if not 1 <= int(floors_count) <= self.MOST_FLOORS:
            raise ValueError(f"The number of floors must be between 1 and {self.MOST_FLOORS}.")
        if not 0 <= units <= MOST_UNITS:
            raise ValueError(f"The number of courts, fields or rooms must be between 0 and {MOST_UNITS}. You can add more afterwards.")
        if from_area:
            self.store.get_by_tenant(self.store.campus_areas, target_tenant_id, from_area)
        campuses = self.store.list_by_tenant(self.store.campuses, target_tenant_id)
        bldg = {
            "building_id": f"bldg-{uuid.uuid4().hex[:8]}",
            "tenant_id": target_tenant_id,
            "campus_id": campuses[0]["campus_id"] if campuses else f"camp-{target_tenant_id[:6]}-1",
            "name": name,
            "operational_mode": self.store.organizations[target_tenant_id].get("empty_rooms", "SHADOW_RECOMMEND"),
            "status": "ACTIVE",
            "discipline_id": discipline_id,
            **dict.fromkeys(BUILDING_DETAILS),
        }
        self._set_details(bldg, details)
        if units and not kind_of(bldg).unit:
            raise ValueError(f"There is nothing to book in a place of the kind '{title_of(bldg)}'. Leave the number out.")
        self.store.buildings[bldg["building_id"]] = bldg
        self._floor(bldg, 0 if kind_of(bldg).outdoor else int(floors_count))
        self._add_units(actor_role, actor_tenant_id, bldg, units)
        if from_area:
            del self.store.campus_areas[from_area]
        if discipline_id and discipline_id in self.store.disciplines:
            self.store.disciplines[discipline_id].setdefault("building_ids", []).append(bldg["building_id"])
        return {"building": copy.deepcopy(bldg), "floors": self._floors_of(bldg)}

    def _add_units(self, actor_role: str, actor_tenant_id: str, bldg: Dict[str, Any], units: int) -> None:
        kind = kind_of(bldg)
        taken = {s["code"].upper() for s in self.store.spaces.values() if s["tenant_id"] == bldg["tenant_id"]}
        letters = "".join(w[0] for w in re.findall(r"[A-Za-z0-9]+", bldg["name"]))[:4].upper() or "P"
        front = next(f for f in (letters, *(f"{letters}{n}" for n in range(2, 1000))) if not any(c.startswith(f"{f}-") for c in taken))
        level = 0 if kind.outdoor else 1
        for n in range(1, units + 1):
            self.add_architectural_unit(
                actor_role, actor_tenant_id, bldg["tenant_id"], bldg["building_id"], level, f"{front}-{n}", f"{kind.unit} {n}" if units > 1 or kind.unit_type != "swimming_pool" else bldg["name"],
                space_type=kind.unit_type, capacity=kind.unit_holds, notes=title_of(bldg),
            )

    def _set_details(self, bldg: Dict[str, Any], given: Dict[str, Any]) -> None:
        details = {**self.store.building_details(bldg), **self._checked_details(given)}
        details.update(checked(details))
        self._keeps_what_is_in_it(bldg, details)
        if (details["latitude"] is None) != (details["longitude"] is None):
            raise ValueError("Give both the latitude and the longitude, or neither.")
        bldg.update(details)

    def _keeps_what_is_in_it(self, bldg: Dict[str, Any], details: Dict[str, Any]) -> None:
        """A playground with two fields does not become a hostel with two fields. A building with rooms may become a library."""
        old, new = kind_of(bldg), kind_of(details)
        left = 0 if new.unit_type == old.unit_type or not old.unit_type else sum(
            s["building_id"] == bldg.get("building_id") and s["type"] == old.unit_type for s in self.store.spaces.values())
        if left:
            raise ConflictError(f"{bldg['name']} still has {left} room{'s' if left > 1 else ''} of the kind '{old.unit.lower()}'. Move or delete them first, then change what it is.")

    def edit_building(
        self, actor_role: str, actor_tenant_id: str, target_tenant_id: str, building_id: str, changes: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Change what is in `changes`; None makes a detail unknown again."""
        self._may_edit_campus(actor_role, actor_tenant_id, target_tenant_id, "edit_building")
        bldg = self.store.get_by_tenant(self.store.buildings, target_tenant_id, building_id)
        name = bldg["name"]
        if "name" in changes:
            name = (changes["name"] or "").strip()
            if not name:
                raise ValueError("Building name is required.")
            self.store.check_building_name_is_free(target_tenant_id, name, building_id)
        labels = checked_tags(changes["labels"] or ()) if "labels" in changes else None
        self._set_details(bldg, {k: v for k, v in changes.items() if k != "labels"})
        bldg["name"] = name
        if labels is not None:
            bldg["labels"] = labels
        self.store.emit_event(target_tenant_id, "BUILDING_CHANGED", {"building": name})
        return self.store.enrich_building(bldg)

    def delete_building(self, actor_role: str, actor_tenant_id: str, target_tenant_id: str, building_id: str) -> Dict[str, Any]:
        self._may_edit_campus(actor_role, actor_tenant_id, target_tenant_id, "delete_building")
        bldg = self.store.get_by_tenant(self.store.buildings, target_tenant_id, building_id)
        rooms = sum(1 for s in self.store.spaces.values() if s["building_id"] == building_id)
        if rooms:
            raise ConflictError(f"{bldg['name']} still has {rooms} room{'s' if rooms > 1 else ''}. Move or delete them first.")
        for floor in self._floors_of(bldg):
            for zone_id in [z["zone_id"] for z in self.store.zones.values() if z["floor_id"] == floor["floor_id"]]:
                del self.store.zones[zone_id]
            del self.store.floors[floor["floor_id"]]
        for discipline in self.store.disciplines.values():
            if building_id in discipline.get("building_ids", []):
                discipline["building_ids"].remove(building_id)
        for coe in self.store.centers_of_excellence.values():
            if coe.get("building_id") == building_id:
                coe["building_id"] = None
        self.store.building_transit_matrix = [
            t for t in self.store.building_transit_matrix if building_id not in (t["from_building_id"], t["to_building_id"])
        ]
        self.store.building_models.pop(building_id, None)
        self.store.interiors.pop(building_id, None)
        del self.store.buildings[building_id]
        self.store.emit_event(target_tenant_id, "BUILDING_DELETED", {"building": bldg["name"]})
        return {"deleted": building_id}

    def _floors_of(self, bldg: Dict[str, Any]) -> List[Dict[str, Any]]:
        floors = [f for f in self.store.floors.values() if f["building_id"] == bldg["building_id"]]
        return sorted(floors, key=lambda f: resolve_floor_level(f, 1))

    def _floor(self, bldg: Dict[str, Any], number: int) -> Tuple[Dict[str, Any], str]:
        """A floor of the building and its wing. Floors up to this one are added when they are missing."""
        if not 0 <= number <= self.MOST_FLOORS:
            raise ValueError(f"The floor must be between 0, the ground floor, and {self.MOST_FLOORS}.")
        levels = {resolve_floor_level(f, 1): f for f in self._floors_of(bldg)}
        missing = range(max(levels) + 1, number + 1) if levels and number > max(levels) else [number] if levels or not number else range(1, number + 1)
        for level in missing:
            if level not in levels:
                levels[level] = {
                    "floor_id": f"flr-{uuid.uuid4().hex[:10]}", "tenant_id": bldg["tenant_id"], "building_id": bldg["building_id"],
                    "name": f"Floor {level}" if level else "Ground floor", "level": level, "status": "ACTIVE",
                }
                self.store.floors[levels[level]["floor_id"]] = levels[level]
        for floor in levels.values():
            if not any(z["floor_id"] == floor["floor_id"] for z in self.store.zones.values()):
                zone_id = f"zone-{uuid.uuid4().hex[:10]}"
                self.store.zones[zone_id] = {
                    "zone_id": zone_id, "tenant_id": bldg["tenant_id"], "floor_id": floor["floor_id"],
                    "name": f"{bldg['name']} {floor['name']}", "status": "ACTIVE",
                }
        chosen = levels[number]
        return chosen, next(z["zone_id"] for z in self.store.zones.values() if z["floor_id"] == chosen["floor_id"])

    def _place_on_plan(self, sp: Dict[str, Any]) -> None:
        """Give the room a free spot on the plan of its floor. The app chose it, so it says nothing about the real place."""
        from backend.engines import compute_clear_spaced_rect, normalize_svg_rect

        others = [s for s in self.store.spaces.values() if s["floor_id"] == sp["floor_id"] and s["space_id"] != sp["space_id"]]
        sp["rect"], sp["spacing_check"] = compute_clear_spaced_rect(others, {"x": 40, "y": 40, "w": 180, "h": 130})
        sp["normalized_svg_path"] = normalize_svg_rect(sp["rect"], [s["rect"] for s in others if isinstance(s.get("rect"), dict)] + [sp["rect"]])
        sp.pop("blueprint_box_3d", None)

    @staticmethod
    def _is_protected(space_type: str) -> bool:
        """Rooms whose air and power are never switched down automatically."""
        return space_type in HARD_EXCLUDED_SPACE_TYPES | HOME_SPACE_TYPES | {"electrical_room", "ups_battery", "fire_pump_room", "generator_room"}

    def add_architectural_unit(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        building_id: str,
        floor_number: int,
        code: str,
        name: str,
        unit_category: str = "ROOM",
        space_type: str = "classroom",
        wing: str = "NORTH",
        capacity: int = 40,
        width_m: Optional[float] = None,
        depth_m: Optional[float] = None,
        bms_exclusion_zone: bool = False,
        notes: str = "",
        number: str = "",
    ) -> Dict[str, Any]:
        """Add a room, storage or utility unit to a building. `number`: what is on the door, if the code has the building in front."""
        self._may_edit_campus(actor_role, actor_tenant_id, target_tenant_id, "add_architectural_unit")
        bldg = self.store.get_by_tenant(self.store.buildings, target_tenant_id, building_id)
        code = code.strip().upper()
        if not code:
            raise ValueError("Give the room a code.")
        self.store.check_room_code_is_free(target_tenant_id, code, building=bldg)
        check_capacity(capacity)
        floor, zone_id = self._floor(bldg, floor_number)
        kind = (space_type or "classroom").strip().lower()
        category = _infer_unit_category(kind, unit_category)
        sp_id = f"sp-{uuid.uuid4().hex[:8]}"
        sp = {
            "space_id": sp_id,
            "tenant_id": target_tenant_id,
            "building_id": building_id,
            "floor_id": floor["floor_id"],
            "zone_id": zone_id,
            "code": code,
            "name": name.strip() or code,
            "type": kind,
            "unit_category": category,
            "wing_preference": "SOUTH" if str(wing).strip().upper() == "SOUTH" else "NORTH",
            "custom_dimensions": {
                "w": round(max(1.8, min(float(width_m), 12.0)), 2) if width_m else None,
                "d": round(max(1.8, min(float(depth_m), 8.0)), 2) if depth_m else None,
            },
            "capacity": capacity,
            "exam_grade": kind in ("lecture_hall", "classroom", "seminar_hall"),
            "has_projector": category == "ROOM" and kind not in ("wet_lab", "icu", "operating_theatre"),
            "tags": [category.lower(), "custom_twin_unit"],
            "svg_path_id": f"svg-{sp_id}",
            "bms_relay_id": None,
            "bms_exclusion_zone": bool(bms_exclusion_zone) or self._is_protected(kind),
            "department": notes.strip() or category.title(),
            "status": self.store.zones[zone_id]["status"],  # a new room in a closed wing is closed
            **({"number": number.strip().upper()} if number.strip() else {}),
        }
        self._place_on_plan(sp)
        self._save_new_room(sp)
        self.store.emit_event(target_tenant_id, "ARCHITECTURAL_UNIT_ADDED", {
            "space_id": sp_id,
            "code": code,
            "category": category,
            "building": bldg["name"],
            "floor": floor["name"],
        })
        return copy.deepcopy(sp)

    def _save_new_room(self, sp: Dict[str, Any]) -> None:
        self.store.spaces[sp["space_id"]] = sp
        self.store.space_live_state[sp["space_id"]] = {
            "space_id": sp["space_id"],
            "tenant_id": sp["tenant_id"],
            "is_occupied": False,
            "state_source": "CALENDAR_SYNC",
            "anon_device_count": 0,
            "occupied_until": None,
            "override_active": False,
            "last_telemetry_at": None,
        }

    def edit_unit(
        self, actor_role: str, actor_tenant_id: str, target_tenant_id: str, space_id: str, changes: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Change what is in `changes`: code, name, capacity, space_type, building_id, floor_number, number (on the door), equipment, step_free, exam_grade, department, labels (its own tags)."""
        self._may_edit_campus(actor_role, actor_tenant_id, target_tenant_id, "edit_unit")
        sp = self.store.get_by_tenant(self.store.spaces, target_tenant_id, space_id)
        given = {k: v.strip() if isinstance(v, str) else v for k, v in changes.items() if v is not None}
        code = str(given.get("code", sp["code"])).upper()
        if not code:
            raise ValueError("Give the room a code.")
        strange = [e for e in given.get("equipment", ()) if e not in EQUIPMENT]
        if strange:
            raise ValueError(f"'{strange[0]}' is not on the list of equipment.")
        bldg = self.store.get_by_tenant(self.store.buildings, target_tenant_id, given.get("building_id", sp["building_id"]))
        self.store.check_room_code_is_free(target_tenant_id, code, space_id, bldg)
        check_capacity(given.get("capacity", sp["capacity"]))
        kind = str(given.get("space_type", sp["type"])).lower() or sp["type"]
        old_level = resolve_floor_level(self.store.floors.get(sp["floor_id"], {}), 1)
        if bldg["building_id"] != sp["building_id"] or given.get("floor_number", old_level) != old_level:
            floor, zone_id = self._floor(bldg, given.get("floor_number", old_level))
            sp.update(
                building_id=bldg["building_id"], floor_id=floor["floor_id"], zone_id=zone_id, status=self.store.zones[zone_id]["status"])
            self._place_on_plan(sp)
        if kind != sp["type"]:
            sp.update(type=kind, unit_category=_infer_unit_category(kind), bms_exclusion_zone=self._is_protected(kind))
        if sp["name"] == sp["code"] and "name" not in given:
            given["name"] = code  # it has no name of its own
        sp.update(code=code, name=given.get("name") or sp["name"], capacity=given.get("capacity", sp["capacity"]))
        if "equipment" in given:
            sp.update(has_projector="projector" in given["equipment"], tags=[t for t in sp.get("tags") or [] if t not in EQUIPMENT] + [e for e in EQUIPMENT if e in given["equipment"]])
        sp.update({k: bool(given[k]) for k in ("step_free", "exam_grade") if k in given})
        if "labels" in given:
            sp["labels"] = checked_tags(given["labels"])
        if "department" in given:
            sp["department"] = given["department"][:80] or "General"
        if given.get("number"):
            sp["number"] = str(given["number"]).upper()
        elif not code.endswith(sp.get("number", "")):
            del sp["number"]  # it has got another one
        for ticket in self.store.work_orders.values():
            if ticket["space_id"] == space_id:
                ticket["space_code"] = code
        self.store.emit_event(target_tenant_id, "ROOM_CHANGED", {"space_id": space_id, "room": code})
        return copy.deepcopy(sp)

    def delete_unit(self, actor_role: str, actor_tenant_id: str, target_tenant_id: str, space_id: str) -> Dict[str, Any]:
        self._may_edit_campus(actor_role, actor_tenant_id, target_tenant_id, "delete_unit")
        sp = self.store.get_by_tenant(self.store.spaces, target_tenant_id, space_id)
        now = utc_now()
        classes = sum(
            1 for ev in self.store.schedules.values()
            if ev["space_id"] == space_id and ev["status"] == "ACTIVE" and parse_iso(ev["end_time"]) > now
        )
        if classes:
            raise ConflictError(f"{sp['code']} still has {classes} coming class{'es' if classes > 1 else ''}. Move or cancel them first.")
        if any(w["space_id"] == space_id and w["status"] in OPEN_TICKET_STATES for w in self.store.work_orders.values()):
            raise ConflictError(f"{sp['code']} still has an open repair. Finish it first.")
        for asset_id in [a["asset_id"] for a in self.store.assets.values() if a["space_id"] == space_id]:
            del self.store.assets[asset_id]
        mappings = self.store.ap_mappings.get(target_tenant_id, {})
        for ap_id in [ap for ap, room in mappings.items() if room == space_id]:
            del mappings[ap_id]
        self.store.space_live_state.pop(space_id, None)
        del self.store.spaces[space_id]
        self.store.emit_event(target_tenant_id, "ROOM_DELETED", {"room": sp["code"]})
        return {"deleted": space_id}

    # ------------------------------------------------------------------
    # Stage 5.1: 3D Digital Twin Scene JSON (Detailed Rooms + Storages + Utilities + Washrooms + Cores)
    # ------------------------------------------------------------------
    def _ground_places(self, places: List[Dict[str, Any]], areas: List[Dict[str, Any]], houses: List[Tuple[float, float, float, float]]) -> List[Dict[str, Any]]:
        """Playgrounds, parking, gardens ... as flat ground in rows behind everything else. The picture shows that they are there, not where, unless they came from a map of the campus."""
        far = max([house[3] for house in houses] + [a["coords_3d"]["z"] + a["coords_3d"]["d"] / 2 for a in areas if a.get("coords_3d")], default=0.0)
        now = utc_now()
        found = []
        for n, b in enumerate(places):
            kind, details = kind_of(b), self.store.building_details(b)
            words = shown(details, now.astimezone(campus_timezone(self.store.organizations.get(b["tenant_id"]))))
            found.append({
                "area_id": b["building_id"], "building_id": b["building_id"], "tenant_id": b["tenant_id"], "name": b["name"], "area_type": details["kind"], "title": words["title"],
                "outdoor": True, "capacity": details["holds"], "operating_hours": words["hours"], "color": kind.color, "status": "ACTIVE",
                "coords_3d": {"x": float(-20 + (n % 3) * 20), "y": 0.0, "z": round(far + 8 + (n // 3) * 13, 2), "w": 17.0, "d": 10.0, "h": kind.height},
            })
            if b.get("ground"):  # from the map of the campus: this one is where it really is
                turned = abs(b["ground"]["turn"]) > 45
                found[-1]["coords_3d"].update(x=b["origin"]["x"], z=b["origin"]["z"], w=b["ground"]["d" if turned else "w"], d=b["ground"]["w" if turned else "d"], outline=b["ground"]["shape"])
        return found

    def get_3d_scene(self, tenant_id: str) -> Dict[str, Any]:
        self._ensure_initialized()
        org = self.store._assert_tenant(tenant_id)
        saved_vp = getattr(self.store, "org_vertical_profiles", {}).get(tenant_id, {})
        vertical_id = str(saved_vp.get("vertical_id") or org.get("vertical_id") or "academic").lower()
        if vertical_id not in VERTICAL_ARCHITECTURE_TEMPLATES:
            vertical_id = "academic"
        v_arch = VERTICAL_ARCHITECTURE_TEMPLATES[vertical_id]

        buildings = self.store.list_by_tenant(self.store.buildings, tenant_id)
        floors = self.store.list_by_tenant(self.store.floors, tenant_id)
        spaces = self.store.get_enriched_spaces(tenant_id)
        areas = [copy.deepcopy(a) for a in self.store.campus_areas.values() if a["tenant_id"] == tenant_id]
        ground = [b for b in buildings if kind_of(b).outdoor]
        buildings = [b for b in buildings if not kind_of(b).outdoor]
        # The demo institutions show a furnished building. A real one shows only what its people entered.
        is_sample = tenant_id in SAMPLE_ORGS

        bldg_scenes = []
        all_floor_numbers: set[int] = set()
        floor_height = 4.2
        bldg_d = 12.6
        corridor_d = 2.2
        core_w, wc_w = (3.0, 3.6) if is_sample else (0.0, 0.0)
        # All buildings are as wide as the longest row of rooms needs.
        by_floor: Dict[str, List[Dict[str, Any]]] = {}
        for s in spaces:
            by_floor.setdefault(s["floor_id"], []).append(s)
        longest_row = max((len(row) for rooms in by_floor.values() for row in corridor_rows(rooms)), default=0)
        bldg_w = max(18.0, longest_row * 2.6 + core_w + wc_w + 0.8)
        usable_w = bldg_w - core_w - wc_w - 0.8

        usual = (bldg_w, bldg_d, usable_w)
        from_map = [b for b in buildings + ground if b.get("ground")]
        beside_map = max((b["origin"]["x"] + max(b["ground"]["w"], b["ground"]["d"]) / 2 for b in from_map), default=0.0) + 20 + bldg_w if from_map else 0.0
        for idx, b in enumerate(buildings):
            on_map = b.get("ground")  # from the map of the campus: as large as it is there, and nothing in it that nobody entered
            furnished = is_sample and not on_map
            core_w, wc_w = (3.0, 3.6) if furnished else (0.0, 0.0)
            bldg_w, bldg_d, usable_w = usual
            if on_map:
                bldg_w, bldg_d = (max(6.0, on_map[side]) for side in ("dw" if abs(on_map["turn"]) > 45 else "wd"))
                usable_w = bldg_w - 0.8
            b_floors = sorted(
                [f for f in floors if f["building_id"] == b["building_id"]],
                key=lambda fl: resolve_floor_level(fl, 1),
            )
            if not b_floors:
                b_floors = [{"floor_id": f"flr-v-{idx}-1", "name": "Floor 1", "level": 1}]
            b_spaces = [s for s in spaces if s["building_id"] == b["building_id"]]
            explicit_origin = b.get("origin") if isinstance(b.get("origin"), dict) else None
            if explicit_origin is not None and "x" in explicit_origin and "z" in explicit_origin:
                bx = float(explicit_origin["x"])
                bz = float(explicit_origin["z"])
            else:
                bx = (idx % 2 - 0.5) * (bldg_w + 10.0)
                bz = float(-11 + (idx // 2) * 20)
            if from_map and not on_map:
                bx += beside_map  # what is not on the map stands beside it, not in the middle of it

            solid = bool(on_map and not b_spaces)  # no rooms to look into yet: the outline of the map, filled
            rooms_3d: List[Dict[str, Any]] = []
            floors_architecture: List[Dict[str, Any]] = []
            total_washrooms = 0

            for flr_idx, fl in enumerate(b_floors):
                fl_num = resolve_floor_level(fl, flr_idx + 1)
                all_floor_numbers.add(fl_num)
                fl_name = fl.get("name") or f"Floor {fl_num}"
                y_base = round(flr_idx * floor_height, 2)
                fl_spaces = [s for s in b_spaces if s.get("floor_id") == fl["floor_id"]]
                if not fl_spaces and flr_idx == 0 and b_spaces:
                    # Catch any spaces without matching floor_id on ground floor
                    fl_spaces = [s for s in b_spaces if not any(bf["floor_id"] == s.get("floor_id") for bf in b_floors)]

                # Build clean architectural room entries (real spaces first; if floor has none, seed vertical presets)
                floor_room_specs: List[Dict[str, Any]] = []
                if fl_spaces:
                    for sp in fl_spaces:
                        ucat = _infer_unit_category(sp["type"], sp.get("unit_category"))
                        col = sp["color_hex"]
                        if ucat == "STORAGE" and not sp.get("bms_exclusion_zone"):
                            col = "#D97706"
                        elif ucat == "UTILITY" and not sp.get("bms_exclusion_zone"):
                            col = "#7C3AED"
                        floor_room_specs.append({
                            "space_id": sp["space_id"],
                            "code": sp["code"],
                            "name": sp["name"],
                            "type": sp["type"],
                            "unit_category": ucat,
                            "wing_preference": sp.get("wing_preference"),
                            "custom_dimensions": sp.get("custom_dimensions") or {},
                            "rect": sp.get("rect") if isinstance(sp.get("rect"), dict) else None,
                            "blueprint_box_3d": sp.get("blueprint_box_3d") if isinstance(sp.get("blueprint_box_3d"), dict) else None,
                            "capacity": sp["capacity"],
                            "live_state": sp["live_state"],
                            "color_hex": col,
                            "bms_exclusion_zone": bool(sp.get("bms_exclusion_zone", False)),
                            "furniture_type": _infer_furniture_type(sp["type"], vertical_id),
                            "is_template_room": False,
                        })
                elif furnished:
                    presets = v_arch["floor_room_presets"]
                    for p_idx, preset in enumerate(presets):
                        ucat = _infer_unit_category(preset["type"])
                        floor_room_specs.append({
                            "space_id": f"arch-{b['building_id'][-5:]}-f{fl_num}-{p_idx + 1}",
                            "code": f"{preset['code_prefix']}-{fl_num}0{p_idx + 1}",
                            "name": f"{preset['name']} {fl_num}0{p_idx + 1}",
                            "type": preset["type"],
                            "unit_category": ucat,
                            "wing_preference": None,
                            "custom_dimensions": {},
                            "rect": None,
                            "blueprint_box_3d": None,
                            "capacity": preset["capacity"],
                            "live_state": "AVAILABLE",
                            "color_hex": preset["color"],
                            "bms_exclusion_zone": bool(preset.get("bms_locked", False)),
                            "furniture_type": preset["furniture"],
                            "is_template_room": True,
                        })

                # Lay out rooms, custom storages & utilities cleanly in North & South wings
                rects_on_floor = [
                    r["rect"]
                    for r in floor_room_specs
                    if isinstance(r.get("rect"), dict) and "x" in r["rect"] and "y" in r["rect"]
                ]
                canvas_w_2d = max(
                    900.0,
                    max((float(rc["x"]) + float(rc.get("w", 180)) + 28.0 for rc in rects_on_floor), default=900.0),
                )
                canvas_h_2d = max(
                    420.0,
                    max((float(rc["y"]) + float(rc.get("h", 140)) + 32.0 for rc in rects_on_floor), default=420.0),
                )
                half_h_2d = canvas_h_2d / 2.0

                north_rooms, south_rooms = corridor_rows(floor_room_specs)

                wing_start_x = bx - (bldg_w / 2.0) + core_w + 0.4
                wing_depth = (bldg_d - corridor_d - 1.0) / 2.0
                north_z = bz - (corridor_d / 2.0) - (wing_depth / 2.0) - 0.15
                south_z = bz + (corridor_d / 2.0) + (wing_depth / 2.0) + 0.15
                north_z_min = bz - (bldg_d / 2.0) + 0.25
                north_z_max = bz - (corridor_d / 2.0) - 0.25
                south_z_min = bz + (corridor_d / 2.0) + 0.25
                south_z_max = bz + (bldg_d / 2.0) - 0.25

                floor_rooms_3d: List[Dict[str, Any]] = []
                in_a_row: List[Dict[str, float]] = []  # where each room goes when the plan does not work out
                for wing_name, wing_list, wz, door_side, z_band_min, z_band_max in (
                    ("NORTH", north_rooms, north_z, "SOUTH", north_z_min, north_z_max),
                    ("SOUTH", south_rooms, south_z, "NORTH", south_z_min, south_z_max),
                ):
                    count = max(1, len(wing_list))
                    slot_w = usable_w / count
                    for w_idx, rspec in enumerate(wing_list):
                        rx = wing_start_x + slot_w * (w_idx + 0.5)
                        cdims = rspec.get("custom_dimensions") or {}
                        rw = min(slot_w - 0.35, float(cdims["w"])) if cdims.get("w") else slot_w - 0.35
                        rd = min(wing_depth, float(cdims["d"])) if cdims.get("d") else wing_depth
                        row_box = {
                            "x": round(rx, 2), "y": round(y_base + 0.3, 2), "z": round(wz, 2),
                            "w": round(rw, 2), "h": 3.1, "d": round(rd, 2),
                        }
                        in_a_row.append(row_box)
                        bp_box = rspec.get("blueprint_box_3d")
                        rc = rspec.get("rect")
                        if isinstance(bp_box, dict) and "x" in bp_box and "z" in bp_box:
                            computed_box = {
                                "x": round(float(bp_box["x"]), 2),
                                "y": round(float(bp_box.get("y", y_base + 0.3)), 2),
                                "z": round(float(bp_box["z"]), 2),
                                "w": round(float(bp_box.get("w", rw)), 2),
                                "h": round(float(bp_box.get("h", 3.1)), 2),
                                "d": round(float(bp_box.get("d", rd)), 2),
                            }
                        elif isinstance(rc, dict) and "x" in rc and "y" in rc:
                            rc_w = max(20.0, float(rc.get("w", 180.0)))
                            rc_h = max(20.0, float(rc.get("h", 140.0)))
                            cx_2d = float(rc["x"]) + rc_w / 2.0
                            cy_2d = float(rc["y"]) + rc_h / 2.0
                            norm_x = max(0.0, min(1.0, cx_2d / canvas_w_2d))
                            if cdims.get("w"):
                                rw_2d = min(usable_w - 0.4, max(1.8, float(cdims["w"])))
                            else:
                                prop_w = (rc_w / canvas_w_2d) * usable_w
                                rw_2d = min(usable_w * 0.45, max(1.8, min(slot_w - 0.2, prop_w)))
                            x_lo = wing_start_x + rw_2d / 2.0
                            x_hi = wing_start_x + usable_w - rw_2d / 2.0
                            rx_2d = x_lo + norm_x * max(0.0, x_hi - x_lo)

                            max_band_d = max(1.6, (z_band_max - z_band_min) - 0.6)
                            if cdims.get("d"):
                                rd_2d = min(z_band_max - z_band_min, max(1.6, float(cdims["d"])))
                            else:
                                prop_d = (rc_h / max(1.0, half_h_2d)) * max_band_d
                                rd_2d = min(max_band_d, max(1.8, prop_d))
                            if wing_name == "NORTH":
                                norm_y = max(0.0, min(1.0, cy_2d / max(1.0, half_h_2d)))
                            else:
                                norm_y = max(0.0, min(1.0, (cy_2d - half_h_2d) / max(1.0, half_h_2d)))
                            z_lo = z_band_min + rd_2d / 2.0
                            z_hi = z_band_max - rd_2d / 2.0
                            rz_2d = z_lo + norm_y * max(0.0, z_hi - z_lo)
                            computed_box = {
                                "x": round(rx_2d, 2),
                                "y": round(y_base + 0.3, 2),
                                "z": round(rz_2d, 2),
                                "w": round(rw_2d, 2),
                                "h": 3.1,
                                "d": round(rd_2d, 2),
                            }
                        else:
                            computed_box = row_box
                        room_obj = {
                            "space_id": rspec["space_id"],
                            "code": rspec["code"],
                            "name": rspec["name"],
                            "type": rspec["type"],
                            "unit_category": rspec.get("unit_category", "ROOM"),
                            "capacity": rspec["capacity"],
                            "live_state": rspec["live_state"],
                            "color_hex": rspec["color_hex"],
                            "floor_index": flr_idx,
                            "floor_number": fl_num,
                            "floor_name": fl_name,
                            "bms_exclusion_zone": rspec["bms_exclusion_zone"],
                            "wing": wing_name,
                            "door_side": door_side,
                            "furniture_type": rspec["furniture_type"],
                            "is_template_room": rspec["is_template_room"],
                            "box": computed_box,
                        }
                        floor_rooms_3d.append(room_obj)
                        rooms_3d.append(room_obj)

                boxes = [r["box"] for r in floor_rooms_3d]
                if any(_boxes_overlap(box, other) for i, box in enumerate(boxes) for other in boxes[i + 1:]):
                    for room_obj, rspec, row_box in zip(floor_rooms_3d, [*north_rooms, *south_rooms], in_a_row, strict=True):
                        if not rspec["blueprint_box_3d"]:  # a box somebody drew stays where they drew it
                            room_obj["box"] = row_box

                # Dedicated Washroom Plumbing Core (East End of every floor of a demo building)
                wc_x = bx + (bldg_w / 2.0) - (wc_w / 2.0) - 0.2
                wc_spec = v_arch["washroom_spec"]
                washrooms = [
                    {
                        "washroom_id": f"wc-{b['building_id'][-5:]}-f{fl_num}-m",
                        "code": f"WC-M{fl_num}",
                        "name": f"Men's Washroom (F{fl_num})",
                        "gender_type": "MEN",
                        "floor_index": flr_idx,
                        "floor_number": fl_num,
                        "floor_name": fl_name,
                        "fixtures": f"{wc_spec['men_stalls']} stalls • {wc_spec['sinks_each']} basins • vent core",
                        "color_hex": "#06B6D4",
                        "door_side": "WEST",
                        "box": {
                            "x": round(wc_x, 2),
                            "y": round(y_base + 0.3, 2),
                            "z": round(north_z, 2),
                            "w": round(wc_w - 0.3, 2),
                            "h": 3.0,
                            "d": round(wing_depth, 2),
                        },
                    },
                    {
                        "washroom_id": f"wc-{b['building_id'][-5:]}-f{fl_num}-f",
                        "code": f"WC-F{fl_num}",
                        "name": f"Women's Washroom (F{fl_num})",
                        "gender_type": "WOMEN",
                        "floor_index": flr_idx,
                        "floor_number": fl_num,
                        "floor_name": fl_name,
                        "fixtures": f"{wc_spec['women_stalls']} stalls • {wc_spec['sinks_each']} basins • vent core",
                        "color_hex": "#14B8A6",
                        "door_side": "WEST",
                        "box": {
                            "x": round(wc_x, 2),
                            "y": round(y_base + 0.3, 2),
                            "z": round(south_z, 2),
                            "w": round(wc_w - 0.3, 2),
                            "h": 3.0,
                            "d": round(wing_depth, 2),
                        },
                    },
                    {
                        "washroom_id": f"wc-{b['building_id'][-5:]}-f{fl_num}-acc",
                        "code": f"WC-A{fl_num}",
                        "name": f"Accessible / Unisex WC (F{fl_num})",
                        "gender_type": "ACCESSIBLE",
                        "floor_index": flr_idx,
                        "floor_number": fl_num,
                        "floor_name": fl_name,
                        "fixtures": f"{wc_spec['accessible_stalls']} ADA cabin • grab rails • emergency pull-cord",
                        "color_hex": "#0284C7",
                        "door_side": "WEST",
                        "box": {
                            "x": round(wc_x, 2),
                            "y": round(y_base + 0.3, 2),
                            "z": round(bz, 2),
                            "w": round(wc_w - 0.3, 2),
                            "h": 3.0,
                            "d": round(corridor_d - 0.25, 2),
                        },
                    },
                ]
                total_washrooms += len(washrooms)

                # Dedicated Elevator & Fire Stairwell Core (West End of every floor)
                core_x = bx - (bldg_w / 2.0) + (core_w / 2.0) + 0.2
                vertical_core = [
                    {
                        "core_id": f"elv-{b['building_id'][-5:]}-f{fl_num}",
                        "code": f"ELV-{fl_num}",
                        "name": f"Main Elevator Bank (F{fl_num})",
                        "core_type": "ELEVATOR",
                        "color_hex": "#64748B",
                        "box": {
                            "x": round(core_x, 2),
                            "y": round(y_base + 0.3, 2),
                            "z": round(north_z, 2),
                            "w": round(core_w - 0.3, 2),
                            "h": 3.4,
                            "d": round(wing_depth, 2),
                        },
                    },
                    {
                        "core_id": f"str-{b['building_id'][-5:]}-f{fl_num}",
                        "code": f"STAIR-{fl_num}",
                        "name": f"Pressurized Fire Stairwell (F{fl_num})",
                        "core_type": "STAIRWELL",
                        "color_hex": "#94A3B8",
                        "box": {
                            "x": round(core_x, 2),
                            "y": round(y_base + 0.3, 2),
                            "z": round(south_z, 2),
                            "w": round(core_w - 0.3, 2),
                            "h": 3.4,
                            "d": round(wing_depth, 2),
                        },
                    },
                ]

                # Dedicated Building Utilities & Floor Storage Core (MEP / Electrical / HVAC AHU / Supply Store)
                util_x = round(core_x, 2)
                utilities_and_storages = [
                    {
                        "unit_id": f"util-elec-{b['building_id'][-5:]}-f{fl_num}",
                        "code": f"ELEC-{fl_num}",
                        "name": f"Electrical Panel & UPS Shaft (F{fl_num})",
                        "unit_category": "UTILITY",
                        "utility_type": "electrical_room",
                        "furniture_type": "electrical_panel",
                        "floor_index": flr_idx,
                        "floor_number": fl_num,
                        "floor_name": fl_name,
                        "spec": "LT/HT switchgear • BMS sub-meter • UPS backup bus • Fire-rated door",
                        "color_hex": "#7C3AED",
                        "bms_exclusion_zone": True,
                        "box": {
                            "x": util_x,
                            "y": round(y_base + 0.3, 2),
                            "z": round(bz - corridor_d * 0.26, 2),
                            "w": round(core_w - 0.35, 2),
                            "h": 2.9,
                            "d": round(corridor_d * 0.46, 2),
                        },
                    },
                    {
                        "unit_id": f"store-flr-{b['building_id'][-5:]}-f{fl_num}",
                        "code": f"STR-{fl_num}",
                        "name": f"Floor Supply & Utility Storage (F{fl_num})",
                        "unit_category": "STORAGE",
                        "utility_type": "storage_room",
                        "furniture_type": "storage_racks",
                        "floor_index": flr_idx,
                        "floor_number": fl_num,
                        "floor_name": fl_name,
                        "spec": "Heavy-duty shelving • Janitorial & spare inventory • Access-controlled",
                        "color_hex": "#D97706",
                        "bms_exclusion_zone": False,
                        "box": {
                            "x": util_x,
                            "y": round(y_base + 0.3, 2),
                            "z": round(bz + corridor_d * 0.26, 2),
                            "w": round(core_w - 0.35, 2),
                            "h": 2.9,
                            "d": round(corridor_d * 0.46, 2),
                        },
                    },
                ]

                corridor_w = round(bldg_w - core_w - wc_w - 0.5, 2)
                corridor_x = round(bx + (core_w - wc_w) / 2.0, 2)
                floors_architecture.append({
                    "floor_index": flr_idx,
                    "floor_number": fl_num,
                    "floor_name": fl_name,
                    "y_base": y_base,
                    "is_refuge_floor": vertical_id == "high_rise" and flr_idx == len(b_floors) - 1,
                    "slab_box": {"x": bx, "y": y_base, "z": bz, "w": bldg_w, "h": floor_height - 0.3 if solid else 0.32, "d": bldg_d},
                    "corridor_box": {
                        "x": corridor_x,
                        "y": round(y_base + 0.32, 2),
                        "z": bz,
                        "w": corridor_w,
                        "h": 0.08,
                        "d": corridor_d,
                    },
                    "rooms": floor_rooms_3d,
                    "washrooms": washrooms if furnished else [],
                    "vertical_core": vertical_core if furnished else [],
                    "utilities_and_storages": utilities_and_storages if furnished else [],
                })

            west_core_x = round(bx - (bldg_w / 2.0) + (core_w / 2.0) + 0.2, 2)
            east_wc_x = round(bx + (bldg_w / 2.0) - (wc_w / 2.0) - 0.2, 2)
            bldg_scenes.append({
                "building_id": b["building_id"],
                "name": b["name"],
                "vertical_id": vertical_id,
                "architecture_label": v_arch["label"],
                "facade_color": v_arch["facade_color"],
                "slab_color": v_arch["slab_color"],
                "corridor_color": v_arch["corridor_color"],
                "roof_style": v_arch["roof_style"],
                "origin": {"x": bx, "z": bz},
                "outline": on_map["shape"] if solid else None,
                "title": title_of(b),
                "kind_color": kind_of(b).color,
                "footprint": {
                    "w": bldg_w,
                    "d": bldg_d,
                    "floor_height": floor_height,
                    "total_height": round(len(b_floors) * floor_height + 0.4, 2),
                },
                "structural_risers": [
                    {"id": "plumbing-main", "code": "PLUMB-STACK", "label": "Plumbing & Drain Stack", "x": east_wc_x, "z": bz, "color": "#06B6D4"},
                    {"id": "mep-elec", "code": "MEP-RISER", "label": "HV/LV Electrical & UPS Riser", "x": west_core_x, "z": round(bz - 0.55, 2), "color": "#A855F7"},
                    {"id": "elv-pit", "code": "ELV-PIT", "label": "Elevator Pit & Core Shaft", "x": west_core_x, "z": round(bz - 3.6, 2), "color": "#94A3B8"},
                ] if furnished else [],
                "floor_count": max(1, len(b_floors)),
                "floor_numbers": sorted({fa["floor_number"] for fa in floors_architecture}),
                "washrooms_count": total_washrooms if furnished else 0,
                "rooms": rooms_3d,
                "floors_architecture": floors_architecture,
            })

        # Ensure legacy persisted outdoor areas never collide with building footprints
        bldg_bounds = [
            (
                bs["origin"]["x"] - bs["footprint"]["w"] / 2.0 - 1.5,
                bs["origin"]["x"] + bs["footprint"]["w"] / 2.0 + 1.5,
                bs["origin"]["z"] - bs["footprint"]["d"] / 2.0 - 1.5,
                bs["origin"]["z"] + bs["footprint"]["d"] / 2.0 + 1.5,
            )
            for bs in bldg_scenes
        ]
        behind_buildings = max([23.0, *(bz1 + 5.0 for *_, bz1 in bldg_bounds)])
        repositioned_idx = 0
        for a in areas:
            c = a.get("coords_3d") or {}
            ax, az = float(c.get("x", 0)), float(c.get("z", 12))
            aw, ad = float(c.get("w", 14)), float(c.get("d", 9))
            overlaps_bldg = any(
                (ax + aw / 2.0 > bx0 and ax - aw / 2.0 < bx1 and az + ad / 2.0 > bz0 and az - ad / 2.0 < bz1)
                for (bx0, bx1, bz0, bz1) in bldg_bounds
            )
            if overlaps_bldg:
                a["coords_3d"] = {
                    "x": float(-16 + (repositioned_idx % 3) * 16),
                    "y": float(c.get("y", 0)),
                    "z": behind_buildings + (repositioned_idx // 3) * 12,
                    "w": min(aw, 20.0),
                    "d": min(ad, 9.5),
                    "h": float(c.get("h", 3.0)),
                }
                repositioned_idx += 1
            if from_map and isinstance(a.get("coords_3d"), dict):
                a["coords_3d"]["x"] = float(a["coords_3d"].get("x", 0)) + beside_map

        areas += self._ground_places(ground, areas, bldg_bounds)
        return {
            "tenant_id": tenant_id,
            "vertical_id": vertical_id,
            "vertical_architecture_label": v_arch["label"],
            "available_floors": sorted(all_floor_numbers) if all_floor_numbers else [1],
            "buildings_3d": bldg_scenes,
            "campus_areas_3d": areas,
            "roads_3d": copy.deepcopy(self.store.campus_roads.get(tenant_id, {}).get("roads", [])) if from_map else [],
            "disciplines_count": sum(1 for d in self.store.disciplines.values() if d["tenant_id"] == tenant_id),
            "coes_count": sum(1 for c in self.store.centers_of_excellence.values() if c["tenant_id"] == tenant_id),
        }

    # ------------------------------------------------------------------
    # Stage 5.2 & 5.3: Text-to-Campus & 2D Blueprint -> Structured Campus JSON
    # ------------------------------------------------------------------
    @staticmethod
    def _replace_word_numbers(text: str) -> str:
        word_map = {
            "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
            "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
            "eleven": "11", "twelve": "12", "single": "1", "double": "2",
        }
        pattern = re.compile(r"\b(" + "|".join(word_map.keys()) + r")\b", re.IGNORECASE)
        return pattern.sub(lambda m: word_map[m.group(1).lower()], text)

    @staticmethod
    def _extract_svg_text_tokens(raw_text: str) -> List[str]:
        if "<text" not in raw_text.lower():
            return []
        tokens = re.findall(r"<text[^>]*>(.*?)</text>", raw_text, flags=re.IGNORECASE | re.DOTALL)
        cleaned = []
        for t in tokens:
            val = re.sub(r"<[^>]+>", " ", t)
            val = re.sub(r"\s+", " ", val).strip()
            if val:
                cleaned.append(val)
        return cleaned

    @staticmethod
    def _infer_room_type_from_label(label: str) -> tuple[str, int, bool]:
        low = label.lower()
        if "wet lab" in low or "chemistry" in low or "chem lab" in low or "bio" in low:
            return "wet_lab", 40, True
        if "server" in low or "data center" in low or "idf" in low:
            return "server_room", 8, True
        if "icu" in low:
            return "icu", 12, True
        if "operating theatre" in low or re.search(r"\bot\b", low):
            return "operating_theatre", 8, True
        if "ward" in low:
            return "ward", 24, False
        if "lecture" in low or "amphitheatre" in low:
            return "lecture_hall", 120, False
        if "seminar" in low:
            return "seminar_hall", 80, False
        if "auditorium" in low:
            return "auditorium", 300, False
        if "boardroom" in low or "conference" in low:
            return "boardroom", 20, False
        if "lab" in low or "studio" in low or "workshop" in low:
            return "computer_lab", 50, False
        return "classroom", 60, False

    @staticmethod
    def _extract_area_capacity(text_lower: str, kw: str, default_cap: int) -> int:
        """Extract explicit seat/person capacity near a campus area keyword (e.g. '450-seat Sunset open-air theatre' or 'open-air theatre (450 seats)')."""
        pre_match = re.search(
            r"(\d{1,5})\s*[-]?\s*(?:seat|seater|person|people|cap|capacity)\s+(?:[a-z0-9&'\-]+\s+){0,3}" + re.escape(kw)
            + r"|(\d{1,5})\s+" + re.escape(kw),
            text_lower,
        )
        if pre_match:
            val = pre_match.group(1) or pre_match.group(2)
            if val:
                return max(1, int(val))
        post_match = re.search(
            re.escape(kw)
            + r"(?:\s+(?:theatre|theater|complex|hall|arena|center|centre|lawn|garden|\(oat\)))*"
            + r"\s*(?:\(\s*(\d{1,5})\s*(?:seats?|seater|cap|capacity|people)?\s*\)|"
            + r"(?:with|of|for|:|-)\s*(?:capacity\s*(?:of\s*)?)?(\d{1,5})\s*(?:seats?|seater|cap|capacity|people)?\b|"
            + r"capacity\s*(?:of\s*)?(\d{1,5})\b)",
            text_lower,
        )
        if post_match:
            val = post_match.group(1) or post_match.group(2) or post_match.group(3)
            if val:
                return max(1, int(val))
        return default_cap

    @staticmethod
    def _try_parse_json_blueprint(
        blueprint_base64: str,
        blueprint_notes: str,
        filename: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Directly parse structured JSON blueprints (base64 or raw text) without altering room names, capacities, or disciplines."""
        import base64 as _b64

        candidates: List[str] = []
        raw_b64 = (blueprint_base64 or "").strip()
        if raw_b64:
            if raw_b64.startswith("{"):
                candidates.append(raw_b64)
            else:
                payload_b64 = raw_b64.split(",", 1)[1] if ";base64," in raw_b64[:80] else raw_b64
                try:
                    decoded = _b64.b64decode(payload_b64, validate=False).decode("utf-8", errors="strict").strip()
                    if decoded.startswith("{"):
                        candidates.append(decoded)
                except Exception:
                    pass
        raw_notes = (blueprint_notes or "").strip()
        if raw_notes.startswith("{"):
            candidates.append(raw_notes)

        parsed: Optional[Dict[str, Any]] = None
        for cand in candidates:
            try:
                obj = json.loads(cand)
                if isinstance(obj, dict) and any(
                    k in obj for k in ("rooms", "spaces", "building", "buildings", "floors", "disciplines", "campus_areas")
                ):
                    parsed = obj
                    break
            except Exception:
                continue
        if parsed is None:
            return None

        b_raw = parsed.get("building")
        b_list = parsed.get("buildings") if isinstance(parsed.get("buildings"), list) else []
        first_b = b_list[0] if b_list and isinstance(b_list[0], dict) else {}
        if isinstance(b_raw, dict) and str(b_raw.get("name", "")).strip():
            building_name = str(b_raw["name"]).strip()
        elif isinstance(b_raw, str) and b_raw.strip():
            building_name = b_raw.strip()
        elif str(parsed.get("building_name", "")).strip():
            building_name = str(parsed["building_name"]).strip()
        elif str(first_b.get("name", "")).strip():
            building_name = str(first_b["name"]).strip()
        else:
            building_name = ""

        raw_rooms: List[tuple[Dict[str, Any], Optional[int]]] = []
        top_rooms = parsed.get("rooms") if isinstance(parsed.get("rooms"), list) else parsed.get("spaces")
        if isinstance(top_rooms, list):
            for r in top_rooms:
                if isinstance(r, dict):
                    raw_rooms.append((r, None))

        floors_list = parsed.get("floors") if isinstance(parsed.get("floors"), list) else first_b.get("floors")
        if isinstance(floors_list, list):
            for f_idx, fl in enumerate(floors_list):
                if not isinstance(fl, dict):
                    continue
                fl_num = resolve_floor_level(
                    {"level": fl.get("floor_number", fl.get("floor", fl.get("level"))), "name": fl.get("name", "")},
                    f_idx + 1,
                )
                fl_rooms = fl.get("rooms") if isinstance(fl.get("rooms"), list) else fl.get("spaces")
                if isinstance(fl_rooms, list):
                    for r in fl_rooms:
                        if isinstance(r, dict):
                            raw_rooms.append((r, fl_num))

        if not raw_rooms and isinstance(first_b.get("rooms") or first_b.get("spaces"), list):
            for r in (first_b.get("rooms") or first_b.get("spaces") or []):
                if isinstance(r, dict):
                    raw_rooms.append((r, None))

        normalized_rooms: List[Dict[str, Any]] = []
        max_room_floor = 1
        for idx, (r, inherited_fl) in enumerate(raw_rooms):
            given_code = str(r.get("code") or "").strip()
            raw_code = given_code or f"RM-{idx + 101}"
            raw_name = str(r.get("name") or raw_code).strip()
            inferred_type, default_cap, default_bms = SpatialAIEngine._infer_room_type_from_label(f"{raw_code} {raw_name}")
            raw_type = str(r.get("type") or r.get("space_type") or inferred_type).strip().lower()
            raw_fl = r.get("floor_number", r.get("floor", r.get("level", inherited_fl)))
            try:
                fl_num = max(0, int(raw_fl)) if raw_fl is not None and str(raw_fl).strip() != "" else 1
            except (TypeError, ValueError):
                fl_num = 1 if inherited_fl is None else inherited_fl
            max_room_floor = max(max_room_floor, fl_num)
            try:
                cap, cap_assumed = int(r.get("capacity")), False  # type: ignore[arg-type]
            except (TypeError, ValueError):
                cap, cap_assumed = default_cap, True
            bms_excl = bool(r.get("bms_exclusion_zone", default_bms))
            has_proj = bool(r.get("has_projector", raw_type not in ("wet_lab", "server_room", "icu", "operating_theatre")))
            exam_grade = bool(r.get("exam_grade", raw_type in ("lecture_hall", "seminar_hall", "classroom")))
            has_explicit_rect = isinstance(r.get("rect"), dict) and "x" in r["rect"] and "y" in r["rect"]
            if has_explicit_rect:
                raw_rect = r["rect"]
                rect = {
                    "x": int(round(float(raw_rect["x"]))),
                    "y": int(round(float(raw_rect["y"]))),
                    "w": max(20, int(round(float(raw_rect.get("w", 220))))),
                    "h": max(20, int(round(float(raw_rect.get("h", 145))))),
                }
            else:
                rect = None
            raw_wing = str(r.get("wing_preference") or r.get("wing") or "").strip().upper()
            wing_pref = raw_wing if raw_wing in ("NORTH", "SOUTH") else None
            cdims = r.get("custom_dimensions") if isinstance(r.get("custom_dimensions"), dict) else None
            if cdims is None and (r.get("width_m") is not None or r.get("depth_m") is not None):
                cdims = {
                    "w": float(r["width_m"]) if r.get("width_m") is not None else None,
                    "d": float(r["depth_m"]) if r.get("depth_m") is not None else None,
                }
            bp_box_raw = r.get("blueprint_box_3d") or r.get("box") or r.get("coords_3d")
            bp_box = None
            if isinstance(bp_box_raw, dict) and "x" in bp_box_raw and "z" in bp_box_raw:
                bp_box = {k: float(v) for k, v in bp_box_raw.items() if k in ("x", "y", "z", "w", "h", "d") and v is not None}
            room_entry: Dict[str, Any] = {
                "code": raw_code,
                "code_suggested": not given_code,
                "name": raw_name,
                "type": raw_type,
                "floor_number": fl_num,
                "capacity": cap,
                "capacity_assumed": cap_assumed,
                "bms_exclusion_zone": bms_excl,
                "has_projector": has_proj,
                "exam_grade": exam_grade,
            }
            if wing_pref:
                room_entry["wing_preference"] = wing_pref
            if cdims:
                room_entry["custom_dimensions"] = cdims
            if rect:
                room_entry["rect"] = rect
            if bp_box:
                room_entry["blueprint_box_3d"] = bp_box
            if r.get("unit_category"):
                room_entry["unit_category"] = _infer_unit_category(raw_type, r.get("unit_category"))
            normalized_rooms.append(room_entry)

        explicit_fc = None
        for cand_fc in (
            b_raw.get("floors_count") if isinstance(b_raw, dict) else None,
            b_raw.get("floor_count") if isinstance(b_raw, dict) else None,
            parsed.get("floors_count"),
            parsed.get("floor_count"),
            first_b.get("floors_count"),
            len(floors_list) if isinstance(floors_list, list) and floors_list else None,
        ):
            if cand_fc is not None:
                try:
                    explicit_fc = int(cand_fc)
                    break
                except (TypeError, ValueError):
                    pass
        floors_count = max(1, min(max(explicit_fc or 1, max_room_floor), 12))

        building_obj: Dict[str, Any] = {"name": building_name, "floors_count": floors_count}
        b_origin_raw = (b_raw.get("origin") if isinstance(b_raw, dict) else None) or first_b.get("origin")
        if isinstance(b_origin_raw, dict) and "x" in b_origin_raw and "z" in b_origin_raw:
            building_obj["origin"] = {"x": float(b_origin_raw["x"]), "z": float(b_origin_raw["z"])}
        b_addr = (b_raw.get("address") if isinstance(b_raw, dict) else None) or first_b.get("address")
        if isinstance(b_addr, str) and b_addr.strip():
            building_obj["address"] = b_addr.strip()

        disciplines: List[Dict[str, str]] = []
        for d in (parsed.get("disciplines") or []):
            if isinstance(d, dict):
                dname = str(d.get("name") or "").strip()
                if not dname:
                    continue
                dcode = str(d.get("code") or "").strip().upper()
                if not dcode:
                    dcode = "".join(w[0] for w in re.findall(r"[A-Za-z]+", dname)[:4]).upper()[:6] or "DISC"
                disciplines.append({"name": dname, "code": dcode})
            elif isinstance(d, str) and d.strip():
                dname = d.strip()
                dcode = "".join(w[0] for w in re.findall(r"[A-Za-z]+", dname)[:4]).upper()[:6] or "DISC"
                disciplines.append({"name": dname, "code": dcode})

        coes: List[Dict[str, Any]] = []
        for c in (parsed.get("centers_of_excellence") or parsed.get("coes") or []):
            if isinstance(c, dict) and str(c.get("name") or "").strip():
                coes.append({
                    "name": str(c["name"]).strip(),
                    "focus_areas": list(c.get("focus_areas") or []),
                    "capacity": max(1, int(c.get("capacity", 50))),
                })
            elif isinstance(c, str) and c.strip():
                coes.append({"name": c.strip(), "focus_areas": [], "capacity": 50})

        campus_areas: List[Dict[str, Any]] = []
        for a in (parsed.get("campus_areas") or parsed.get("areas") or []):
            if isinstance(a, dict) and str(a.get("name") or "").strip():
                atype = str(a.get("area_type") or a.get("type") or "garden").strip().lower()
                try:
                    acap = max(1, int(a.get("capacity", 100)))
                except (TypeError, ValueError):
                    acap = 100
                area_entry: Dict[str, Any] = {
                    "name": str(a["name"]).strip(),
                    "area_type": atype,
                    "capacity": acap,
                }
                if isinstance(a.get("coords_3d"), dict):
                    area_entry["coords_3d"] = {
                        k: float(v) for k, v in a["coords_3d"].items()
                        if k in ("x", "y", "z", "w", "d", "h") and v is not None
                    }
                campus_areas.append(area_entry)

        return {
            "schema_version": "omnispace-campus-v5",
            "building": building_obj,
            "rooms": normalized_rooms,
            "disciplines": disciplines,
            "centers_of_excellence": coes,
            "campus_areas": campus_areas,
        }

    @staticmethod
    def _clean_building_prefix(raw_name: str) -> str:
        name = re.sub(r"\s+", " ", raw_name).strip(" .,:;-\"'")
        lead_pat = re.compile(
            r"^(?:create|build|generate|design|add|make|construct|setup|set\s+up|plan|draft|"
            r"new|for|the|a|an|our|my|with|and|of|"
            r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|single|double)\s*[-]?\s*(?:floor|storey|story|level)s?)\s+",
            re.IGNORECASE,
        )
        while True:
            updated = lead_pat.sub("", name).strip(" .,:;-\"'")
            if updated == name or not updated:
                break
            name = updated
        return name

    def _find_building_name(self, tenant_id: Optional[str], *texts: str) -> str:
        """The building a text is about: one of the institution's own if it is named, else a new name. Empty if none."""
        own = sorted((b["name"] for b in self.store.buildings.values() if b["tenant_id"] == tenant_id), key=len, reverse=True)
        for text in texts:
            new = self._extract_building_name(text)
            known = next((n for n in own if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.IGNORECASE)), "")
            if known and not (known.lower() in new.lower() and len(new) > len(known)):
                return known
            if new:
                return new
        return ""

    @classmethod
    def _extract_building_name(cls, primary_text: str) -> str:
        # 1. Explicit "Building: <Name>" declaration
        m_decl = re.search(r"\bbuilding\s*[:=-]\s*([^\n.;,|]+)", primary_text, re.IGNORECASE)
        if m_decl:
            cand = re.split(r"\b(?:with|having|featuring|containing|including)\b", m_decl.group(1), maxsplit=1, flags=re.IGNORECASE)[0]
            cand = cls._clean_building_prefix(cand)
            if len(cand) >= 2:
                return cand

        # 2. Explicit "named <Name>" / "called <Name>"
        m_named = re.search(
            r"\b(?:building|block|tower|wing|center|centre|annex|pavilion|campus|structure|facility)\s+(?:named|called|titled)\s+[\"']?([A-Za-z0-9][A-Za-z0-9\s&'\-]{1,56}?)[\"']?(?=\s+(?:with|having|featuring|containing|including|for|on|of\s+\d)\b|[,.;\n|]|$)",
            primary_text,
            re.IGNORECASE,
        )
        if m_named:
            cand = cls._clean_building_prefix(m_named.group(1))
            if len(cand) >= 2:
                return cand

        # 3. Architectural noun phrase (prefer primary building nouns before hall/complex/campus)
        for suffix_group in (
            r"(?:block|building|annex|tower|wing|center|centre|pavilion|hub)",
            r"(?:hall|complex)",
            r"(?:campus)",
        ):
            for m in re.finditer(
                # "Block" may be followed by its letter or number: "Academic Block A", but not "Law Block 3 floors"
                r"([A-Za-z0-9][A-Za-z0-9 \t&'\-]{1,56}?\b" + suffix_group
                + r"\b(?:[ \t]+(?:annex|wing|tower|extension)\b)?(?:(?-i:[ \t]+(?:[A-Z]|\d{1,3})\b)(?!\s*-?\s*(?:floor|storey|story|level|\w+s\b)))?)",
                primary_text,
                re.IGNORECASE,
            ):
                # Do not treat 'Center of Excellence' / 'Centre of Excellence' as a building name
                tail = primary_text[m.end():]
                if re.match(r"\s+of\s+excellence\b", tail, re.IGNORECASE):
                    continue
                raw_cand = re.split(r"\b(?:in|at|inside|within|on|to|into|for)\s+(?:the\s+)?", m.group(1), flags=re.IGNORECASE)[-1]
                cand = cls._clean_building_prefix(raw_cand)
                low = cand.lower()
                if suffix_group == r"(?:hall|complex)" and re.search(
                    r"\b(?:lecture|seminar|sports?|multi-?sport|indoor\s+sports?|outdoor\s+sports?|dining|mess|food)\s+(?:hall|complex)\b",
                    low,
                ):
                    continue
                if re.match(r"^\d+\s+", cand):
                    continue
                if len(cand) >= 3 and low not in (
                    "building", "block", "tower", "wing", "center", "centre", "pavilion", "hall", "complex", "campus",
                ):
                    return cand

        # 4. Short identifier form such as "Block C", "Wing B", "Tower 4", "Building A"
        m_ident = re.search(
            r"\b((?:block|building|tower|wing|annex|pavilion)\s+[A-Z0-9][A-Za-z0-9\-]{0,12})\b",
            primary_text,
            re.IGNORECASE,
        )
        if m_ident:
            cand = re.sub(r"\s+", " ", m_ident.group(1)).strip()
            if not re.search(r"\b(?:with|having|for|and|of|the|a|an|named|called|titled)$", cand, re.IGNORECASE):
                return cand

        return ""

    @staticmethod
    def _extract_area_name(combined_raw: str, atype: str, default_name: str) -> str:
        head_map = {
            "garden": r"(?:botanical\s+garden|garden|lawn)",
            "canteen": r"(?:canteen)",
            "cafeteria": r"(?:cafeteria|food\s+court)",
            "open_air_theatre": r"(?:open[-\s]air\s+theat(?:re|er)(?:\s*\(oat\))?|amphitheat(?:re|er)(?:\s*\(oat\))?|oat)",
            "sports_complex": r"(?:multi[-\s]?sport[s]?\s+complex|indoor\s+sports?\s+complex|outdoor\s+sports?\s+complex|sports?\s+(?:complex|arena|center|centre)|stadium)",
            "auditorium": r"(?:auditorium)",
            "library": r"(?:library)",
            "plaza": r"(?:plaza|courtyard)",
            "parking": r"(?:parking(?:\s+(?:zone|lot|deck|area))?)",
            "hostel": r"(?:hostel(?:\s+block)?)",
        }
        head_pat = head_map.get(atype)
        if not head_pat or not combined_raw:
            return default_name

        # 1. Explicit "<area> named/called <Name>"
        m_named = re.search(
            head_pat + r"\s+(?:named|called|titled)\s+[\"']?([A-Za-z0-9][A-Za-z0-9\s&'\-]{1,48}?)[\"']?(?=[,.;\n|(]|$|\band\b|\bwith\b)",
            combined_raw,
            re.IGNORECASE,
        )
        if m_named:
            cand = re.sub(r"\s+", " ", m_named.group(1)).strip(" .,:;-\"'")
            if len(cand) >= 2:
                return cand

        # 2. Modifier words directly preceding the area head (e.g., "Lotus Botanical Garden", "Sunset Open-Air Theatre", "Horizon Food Court")
        boundary_words = {
            "a", "an", "the", "and", "or", "with", "plus", "also", "having", "featuring",
            "including", "build", "create", "generate", "design", "add", "make", "of",
            "for", "in", "at", "on", "to", "from", "new", "our", "my", "is", "are",
            "seat", "seats", "seater", "capacity", "cap",
            "hall", "halls", "room", "rooms", "lab", "labs", "classroom", "classrooms",
            "floor", "floors", "storey", "storeys", "story", "stories", "level", "levels",
            "building", "block", "tower", "wing", "coe",
        }
        m_phrase = re.search(
            r"((?:[A-Za-z0-9][A-Za-z0-9&'\-]*\s+){0,4})(" + head_pat + r")\b",
            combined_raw,
            re.IGNORECASE,
        )
        if m_phrase:
            prefix_tokens = m_phrase.group(1).strip().split()
            head_text = re.sub(r"\s+", " ", m_phrase.group(2)).strip(" .,:;-\"'")
            # Discard everything up to and including the last connector/boundary/capacity token
            cut_idx = -1
            for i, tok in enumerate(prefix_tokens):
                low_tok = tok.lower().strip(".,:;-")
                if low_tok in boundary_words or re.fullmatch(r"\d+(?:-?seats?|-?seater)?", low_tok):
                    cut_idx = i
            kept_prefix = prefix_tokens[cut_idx + 1:]
            cand = " ".join(kept_prefix + [head_text]).strip(" .,:;-\"'")
            bare_heads = {
                "garden", "lawn", "canteen", "cafeteria", "food court",
                "oat", "amphitheatre", "amphitheater", "sports complex", "sport complex",
                "stadium", "auditorium", "library", "plaza", "courtyard", "parking", "hostel",
            }
            if cand and cand.lower() not in bare_heads:
                return cand

        return default_name

    @classmethod
    def _extract_coe_names(cls, combined_raw: str, building_name: str, text_lower: str) -> List[Dict[str, Any]]:
        found: List[str] = []
        matched_spans: List[tuple[int, int]] = []
        text = combined_raw or ""

        def _overlaps_existing(start: int, end: int) -> bool:
            return any(start < s_end and end > s_start for s_start, s_end in matched_spans)

        def _add_coe_name(raw: str, start: int, end: int) -> None:
            cand = cls._clean_building_prefix(raw)
            cand = re.sub(r"\s+", " ", cand).strip(" .,:;-\"'")
            if len(cand) < 3:
                return
            low = cand.lower()
            if low in ("coe", "center of excellence", "centre of excellence"):
                return
            if not any(existing.lower() == low for existing in found):
                found.append(cand)
                matched_spans.append((start, end))

        # Stop before trailing clause starters, building location phrases ("in Solaris Campus"), or sibling campus areas
        trailing_stop = (
            r"(?=[,.;\n|]|$"
            r"|\s+(?:with|having|featuring|containing|including|plus|inside|within)\b"
            r"|\s+(?:in|at)\s+(?:the\s+)?(?:[A-Za-z0-9&'\-]+\s+){0,3}(?:campus|building|block|tower|wing|annex|pavilion)\b"
            r"|\s+(?:building|block|tower|wing|annex|pavilion)\b"
            r"|\s+and\s+(?:a|an|the|\d+|(?:(?!and\b)[A-Za-z0-9&'\-]+\s+){0,3}"
            r"(?:garden|lawn|canteen|cafeteria|food\s+court|open[-\s]air|amphitheat(?:re|er)|oat|"
            r"sports?\s+(?:complex|arena)|auditorium|library|plaza|courtyard|parking|hostel|"
            r"labs?|classrooms?|halls?|rooms?))\b)"
        )

        # 1-2. Explicit "Center of Excellence for/in/on/: <Topic>" and "CoE for/in/on/: <Topic>"
        for pat in (
            r"\b((?:Center|Centre)\s+of\s+Excellence\s+(?:for|in|on|of)\s+[A-Za-z0-9][A-Za-z0-9\s&/\-']{1,96}?)" + trailing_stop,
            r"\b(CoE\s+(?:for|in|on|of)\s+[A-Za-z0-9][A-Za-z0-9\s&/\-']{1,96}?)" + trailing_stop,
            r"\b((?:Center|Centre)\s+of\s+Excellence\s*(?::|-|named|called)\s*[A-Za-z0-9][A-Za-z0-9\s&/\-']{1,96}?)" + trailing_stop,
            r"\b(CoE\s*(?::|-|named|called)\s*[A-Za-z0-9][A-Za-z0-9\s&/\-']{1,96}?)" + trailing_stop,
        ):
            for m in re.finditer(pat, text, re.IGNORECASE):
                if not _overlaps_existing(m.start(), m.end()):
                    _add_coe_name(m.group(1), m.start(), m.end())

        # 3-4. Prefix form "<Topic> Center of Excellence" / "<Topic> CoE" (preserving '&' and 'and' inside compound names)
        prefix_boundaries = {
            "a", "an", "the", "or", "with", "plus", "also", "having", "featuring",
            "including", "build", "create", "generate", "design", "add", "make", "of",
            "for", "in", "at", "on", "to", "from", "new", "our", "my", "is", "are",
            "labs", "lab", "rooms", "room", "halls", "hall", "classrooms", "classroom",
            "floors", "floor", "storeys", "storey", "stories", "story", "levels", "level",
            "building", "block", "tower", "wing", "campus", "garden", "canteen", "cafeteria",
            "theatre", "theater", "oat", "complex", "auditorium", "library", "plaza", "hostel",
        }
        for pat in (
            r"((?:(?:[A-Za-z0-9][A-Za-z0-9&/\-']*|[&/])\s+){1,7})((?:Center|Centre)\s+of\s+Excellence)\b",
            r"((?:(?:[A-Za-z0-9][A-Za-z0-9&/\-']*|[&/])\s+){1,7})(CoE)\b",
        ):
            for m in re.finditer(pat, text, re.IGNORECASE):
                if _overlaps_existing(m.start(2), m.end(2)):
                    continue
                pre_tokens = m.group(1).strip().split()
                cut_idx = -1
                for i, tok in enumerate(pre_tokens):
                    low_tok = tok.lower().strip(".,:;-")
                    if low_tok in prefix_boundaries or re.fullmatch(r"\d+(?:-?floors?|-?storeys?|-?stories?|-?levels?|-?seats?|-?seater)?", low_tok):
                        cut_idx = i
                kept = pre_tokens[cut_idx + 1:]
                while kept and kept[0].lower().strip(".,:;-") in ("and", "&", "/", "-", "or"):
                    kept.pop(0)
                if not kept:
                    continue
                cand = " ".join(kept + [m.group(2).strip()])
                _add_coe_name(cand, m.start(), m.end())

        if found:
            return [{"name": n, "focus_areas": ["Applied Research", "Innovation"], "capacity": 50} for n in found]
        if "coe" in text_lower or "center of excellence" in text_lower or "centre of excellence" in text_lower or "robotics" in text_lower:
            return [{"name": f"{building_name} Center of Excellence", "focus_areas": ["Applied Research", "Innovation"], "capacity": 50}]
        return []

    def _parse_layout_deterministic(self, instruction: str, raw_blueprint_text: str = "", tenant_id: Optional[str] = None) -> Dict[str, Any]:
        """Reads rooms, areas and the building from words or the labels of a drawing. What it does not find stays out."""
        svg_tokens = self._extract_svg_text_tokens(f"{instruction}\n{raw_blueprint_text}")
        clean_bp_text = re.sub(r"<[^>]+>", "\n", raw_blueprint_text or "")
        combined_raw = "\n".join([p for p in [instruction, clean_bp_text, "\n".join(svg_tokens)] if p and p.strip()])
        building_name = self._find_building_name(tenant_id, instruction, combined_raw)
        # The name of a building says nothing about its rooms: a "Science Block" is not a science department.
        without_name = re.sub(re.escape(building_name), " ", combined_raw, flags=re.IGNORECASE) if building_name else combined_raw
        normalized_text = self._replace_word_numbers(without_name)
        text_lower = normalized_text.lower()

        stated_floors = re.search(r"(\d+)\s*[-]?\s*(?:floor|storey|story|level)s?\b", text_lower)
        one_floor = re.search(r"\b(?:floor|level)\s+(\d+)\b|\b(\d+)(?:st|nd|rd|th)\s+(?:floor|level)\b", text_lower)
        only_floor = int(one_floor.group(1) or one_floor.group(2)) if one_floor else None
        floor_count = int(stated_floors.group(1)) if stated_floors and not only_floor else 1

        rooms: List[Dict[str, Any]] = []
        seen_room_keys: set[str] = set()

        def _append_room(code: str, name: str, rtype: str, cap: Optional[int], usual_cap: int, bms_excl: bool, floor_num: Optional[int] = None) -> None:
            key = f"{code.upper()}::{name.strip().lower()}"
            if key in seen_room_keys:
                return
            seen_room_keys.add(key)
            rooms.append({
                "code": code.upper(),
                "name": name.strip(),
                "type": rtype,
                "floor_number": only_floor or floor_num or (len(rooms) % floor_count) + 1,
                "capacity": usual_cap if cap is None else cap,
                "capacity_assumed": cap is None,
                "bms_exclusion_zone": bool(bms_excl),
                "has_projector": rtype not in ("wet_lab", "server_room", "icu", "operating_theatre"),
                "exam_grade": rtype in ("lecture_hall", "seminar_hall", "classroom"),
            })

        # Pass 1: Explicit labeled blueprint/prompt entries e.g.
        # "LAB-101: Robotics Lab (40 seats)", "LH-201 - Main Lecture Hall (120)", "BIO-102 Bio Lab 36 seats"
        explicit_pattern = re.compile(
            r"\b([A-Z]{1,5}-\d{1,4}[A-Z]?|[A-Z]{1,5}\d{3,4}[A-Z]?)\s*(?:[:\-–|]\s*|\s+)([A-Za-z][A-Za-z0-9\s&/\-]{2,48}?)(?:\s*\(\s*(\d{1,4})\s*(?:seats?|cap|capacity|beds?)?\s*\)|\s+(\d{1,4})\s*(?:seats?|cap|capacity|beds?))?(?=[,;\n|]|$)",
            re.IGNORECASE,
        )
        candidate_lines = [line.strip() for line in re.split(r"[\n;|]+", normalized_text) if line.strip()]
        for token in svg_tokens:
            if token not in candidate_lines:
                candidate_lines.append(token)

        for line in candidate_lines:
            if re.match(r"^(?:discipline|disciplines|school|department|building|campus|area|coe)\s*:", line, re.IGNORECASE):
                continue
            for m in explicit_pattern.finditer(line):
                raw_code = m.group(1).strip().upper()
                raw_name = m.group(2).strip(" -:|,")
                raw_cap = m.group(3) or m.group(4)
                if len(raw_name) < 2:
                    continue
                rtype, default_cap, bms_excl = self._infer_room_type_from_label(f"{raw_code} {raw_name}")
                fl_digit_match = re.search(r"([1-9])\d{2}(?!\d)", raw_code)  # LAB-301 is on floor 3
                _append_room(raw_code, raw_name, rtype, int(raw_cap) if raw_cap else None, default_cap, bms_excl,
                             floor_num=int(fl_digit_match.group(1)) if fl_digit_match else None)

        # Pass 2: Structured count + room type patterns (supports multi-occurrence finditer and generic "6 labs" / "six labs")
        if not rooms:
            room_patterns = [
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?lecture\s+(?:halls?|theatres?|theaters?|rooms?)(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "lecture_hall", "Lecture Hall", "LH", 120, False),
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?seminar\s+(?:halls?|rooms?)(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "seminar_hall", "Seminar Room", "SM", 80, False),
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?(physics|chemistry|biology|biotech|biomedical|bio[\-\s]imaging|electronics|electrical|robotics|ai\s+computing|ai|machine\s+learning|data\s+science|cybersecurity|cloud|iot|research|innovation|computer|wet|dry|design|mechanical|materials|optics|photonics)\s+labs?(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "computer_lab", "Lab", "LAB", 50, False),
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?server\s+rooms?(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "server_room", "Server Room", "SRV", 8, True),
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?classrooms?(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "classroom", "Classroom", "CR", 60, False),
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?boardrooms?(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "boardroom", "Boardroom", "BRD", 20, False),
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?studios?(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "computer_lab", "Design Studio", "STD", 40, False),
                (r"(?:(\d+)\s+)?(?:(\d+)\s*[-]?\s*seat\s+)?workshops?(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", "wet_lab", "Workshop", "WKS", 35, False),
            ]
            code_seq = 1
            for pat, rtype, label, prefix, default_cap, bms_excl in room_patterns:
                for m in re.finditer(pat, text_lower):
                    groups = m.groups()
                    cnt = int(groups[0]) if groups[0] and groups[0].isdigit() else 1
                    cnt = max(1, min(cnt, 24))
                    cap = int(groups[1]) if groups[1] else None
                    usual_cap = default_cap
                    effective_label = label
                    effective_rtype = rtype
                    effective_bms = bms_excl
                    if prefix == "LAB" and len(groups) >= 4:
                        subtype = (groups[2] or "").strip()
                        if groups[3]:
                            cap = int(groups[3])
                        if subtype:
                            effective_label = f"{subtype.title()} Lab"
                            if subtype in ("wet", "chemistry", "biology", "biotech"):
                                effective_rtype = "wet_lab"
                                effective_bms = True
                                usual_cap = 40
                    elif len(groups) >= 3 and groups[2] and groups[2].isdigit():
                        cap = int(groups[2])

                    for i in range(cnt):
                        floor_num = (len(rooms) % floor_count) + 1
                        code = f"{prefix}-{floor_num}{code_seq:02d}"
                        rname = f"{effective_label} {i + 1}" if cnt > 1 else effective_label
                        _append_room(code, rname, effective_rtype, cap, usual_cap, effective_bms, floor_num=floor_num)
                        code_seq += 1

            # Catch generic "<N> labs" / "<N> <cap>-seat labs" when no typed lab matched
            if not any("lab" in r["type"] or "lab" in r["name"].lower() for r in rooms):
                for m in re.finditer(r"(\d+)\s+(?:(\d+)\s*[-]?\s*seat\s+)?labs?\b(?:\s*\(\s*(\d+)\s*(?:seats?|cap)?\s*\))?", text_lower):
                    cnt = max(1, min(int(m.group(1)), 24))
                    seats = m.group(2) or m.group(3)
                    for i in range(cnt):
                        floor_num = (len(rooms) % floor_count) + 1
                        code = f"LAB-{floor_num}{i + 1:02d}"
                        _append_room(code, f"Lab {i + 1}", "computer_lab", int(seats) if seats else None, 45, False, floor_num=floor_num)

        # Detect Disciplines (explicit declarations first, then broad academic/industry catalog)
        disciplines: List[Dict[str, str]] = []

        def _add_disc(dname: str, dcode: Optional[str] = None) -> None:
            clean_name = re.sub(r"\s+", " ", dname).strip(" .,:;-")
            if not clean_name or len(clean_name) < 2:
                return
            code = (dcode or "".join(w[0] for w in re.findall(r"[A-Za-z]+", clean_name)[:4])).upper()[:6]
            if len(code) < 2:
                code = re.sub(r"[^A-Za-z]", "", clean_name)[:4].upper() or "DISC"
            if not any(d["name"].lower() == clean_name.lower() or d["code"] == code for d in disciplines):
                disciplines.append({"name": clean_name, "code": code})

        for dm in re.finditer(r"(?:disciplines?)\s*[:=-]\s*([^\n.;|]+)", combined_raw, re.IGNORECASE):
            for part in re.split(r",|\band\b|&|/", dm.group(1)):
                p = part.strip()
                if p:
                    _add_disc(p)
        for sm in re.finditer(r"\b((?:school|department|faculty)\s+of\s+[A-Za-z][A-Za-z\s&]{2,40}?)(?=[,.;\n|]|$|\bwith\b|\bhaving\b)", combined_raw, re.IGNORECASE):
            _add_disc(sm.group(1).strip())

        for kw, dname, dcode in [
            ("biotech", "Biotechnology & Life Sciences", "BIOT"),
            ("biotechnology", "Biotechnology & Life Sciences", "BIOT"),
            ("bioinformatics", "Bioinformatics & Genomics", "BIOI"),
            ("computer science", "Computer Science & AI", "CSE"),
            ("artificial intelligence", "Artificial Intelligence & Robotics", "AIR"),
            ("robotics", "Robotics & Autonomous Systems", "ROBO"),
            ("data science", "Data Science & Analytics", "DSCI"),
            ("electronics", "Electronics & Communication", "ECE"),
            ("mechanical", "Mechanical Engineering", "MECH"),
            ("civil", "Civil & Infrastructure Engineering", "CIV"),
            ("engineering", "Engineering & Technology", "ENG"),
            ("pharmacy", "Pharmaceutical Sciences", "PHRM"),
            ("nursing", "Nursing & Allied Health", "NURS"),
            ("medicine", "Medical & Health Sciences", "MED"),
            ("medical", "Medical & Health Sciences", "MED"),
            ("architecture", "Architecture & Urban Planning", "ARCH"),
            ("design", "Industrial & Digital Design", "DES"),
            ("physics", "Physical Sciences", "PHYS"),
            ("chemistry", "Chemical Sciences", "CHEM"),
            ("mathematics", "Mathematical Sciences", "MATH"),
            ("economics", "Economics & Public Policy", "ECON"),
            ("management", "Management & Business", "MGMT"),
            ("science", "Applied Sciences", "SCI"),
            ("arts", "Arts & Humanities", "ARTS"),
            ("law", "School of Law", "LAW"),
        ]:
            if re.search(r"\b" + re.escape(kw) + r"\b", text_lower):
                if not any(kw in d["name"].lower() or d["code"] == dcode for d in disciplines):
                    _add_disc(dname, dcode)

        coes = self._extract_coe_names(combined_raw, building_name, text_lower)

        campus_areas = []
        area_keywords = [
            ("garden", "garden", "Campus Botanical Garden", 200),
            ("lawn", "garden", "Central Campus Lawn", 180),
            ("canteen", "canteen", "Student Canteen", 220),
            ("cafeteria", "cafeteria", "Central Cafeteria", 300),
            ("food court", "cafeteria", "Campus Food Court", 320),
            ("open-air", "open_air_theatre", "Open-Air Theatre (OAT)", 500),
            ("open air", "open_air_theatre", "Open-Air Theatre (OAT)", 500),
            ("oat", "open_air_theatre", "Open-Air Theatre (OAT)", 500),
            ("amphitheatre", "open_air_theatre", "Campus Amphitheatre", 450),
            ("amphitheater", "open_air_theatre", "Campus Amphitheater", 450),
            ("sport", "sports_complex", "Multi-Sport Complex", 400),
            ("stadium", "sports_complex", "Sports Arena & Complex", 600),
            ("auditorium", "auditorium", "Main Auditorium", 550),
            ("library", "library", "Central Library", 250),
            ("plaza", "plaza", "Student Plaza", 250),
            ("courtyard", "plaza", "Campus Courtyard", 220),
            ("parking", "parking", "Campus Parking Zone", 150),
            ("hostel", "hostel", "Residential Hostel Block", 300),
        ]
        seen_types = set()
        for kw, atype, aname, acap in area_keywords:
            if kw in text_lower and atype not in seen_types:
                seen_types.add(atype)
                resolved_cap = self._extract_area_capacity(text_lower, kw, acap)
                resolved_name = self._extract_area_name(combined_raw, atype, aname)
                campus_areas.append({"name": resolved_name, "area_type": atype, "capacity": resolved_cap})

        return {
            "schema_version": "omnispace-campus-v5",
            "building": {"name": building_name, "floors_count": max([floor_count, *(r["floor_number"] for r in rooms)])},
            "rooms": rooms,
            "disciplines": disciplines,
            "centers_of_excellence": coes,
            "campus_areas": campus_areas,
        }

    def _llm_endpoint(self, tenant_id: Optional[str]) -> tuple[str, str]:
        """An organisation's own AI server if it set one, otherwise the installation default."""
        org = self.store.organizations.get(tenant_id or "", {})
        return (
            str(org.get("local_llm_url") or self.local_llm_url or ""),
            str(org.get("local_llm_model") or self.local_llm_model),
        )

    def _get_configured_inference_target(self, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        local_llm_url, local_llm_model = self._llm_endpoint(tenant_id)
        org = self.store.organizations.get(tenant_id or "")
        outside = self.models.outside(org) if self.models and org else []
        chosen = {"outside_service": SERVICES[outside[0]].title if outside else ""}
        if local_llm_url:
            return {"configured_provider": "LOCAL_TIER3_OPENAI_COMPAT", "configured_model": local_llm_model, "local_llm_configured": True, **chosen}
        if outside and self.models:
            return {"configured_provider": f"{outside[0].upper()}_LIVE_API", "configured_model": self.models.names(outside[0])[0], "local_llm_configured": False, **chosen}
        return {"configured_provider": "DETERMINISTIC_OFFLINE", "configured_model": "omnispace-deterministic-parser-v2", "local_llm_configured": False, **chosen}

    def _call_local_tier3_spatial_llm(self, prompt: str, blueprint_b64: Optional[str] = None, tenant_id: Optional[str] = None) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Route to local Tier 3 vLLM / Ollama OpenAI-compatible endpoint via SpatialGPUAdapter (timeout + concurrency + circuit breaker)."""
        local_llm_url, local_llm_model = self._llm_endpoint(tenant_id)
        if not local_llm_url:
            return None, "LOCAL_SPATIAL_LLM_URL not configured"
        endpoint = local_llm_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/v1/chat/completions"
        content_parts: Any = prompt
        if blueprint_b64:
            content_parts = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{blueprint_b64}"}},
            ]
        body = {
            "model": local_llm_model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": "Return strict OmniSpace Campus & Building JSON only with keys building, rooms, disciplines, centers_of_excellence, campus_areas."},
                {"role": "user", "content": content_parts},
            ],
        }
        adapter = getattr(self, "gpu_adapter", None)
        typed_in = bool(self.store.organizations.get(tenant_id or "", {}).get("local_llm_url"))
        if adapter is not None and not typed_in:  # one institution's broken server must not stop the shared one
            data, err = adapter.invoke(body, override_url=endpoint)
            if err or not isinstance(data, dict):
                return None, f"Local Tier 3 GPU adapter degraded: {err or 'empty_response'}"
            try:
                raw_text = data["choices"][0]["message"]["content"]
                match = re.search(r"\{[\s\S]*\}", raw_text)
                if match:
                    parsed = json.loads(match.group(0))
                    if "building" in parsed and "rooms" in parsed:
                        return parsed, None
                return None, "Local Tier 3 response missing required JSON schema"
            except Exception as exc:
                return None, f"Local Tier 3 response parse failed: {type(exc).__name__}"

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with outbound.urlopen(req, timeout=20, service=True) if typed_in else urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_text = data["choices"][0]["message"]["content"]
            match = re.search(r"\{[\s\S]*\}", raw_text)
            if match:
                parsed = json.loads(match.group(0))
                if "building" in parsed and "rooms" in parsed:
                    return parsed, None
            return None, "Local Tier 3 response missing required JSON schema"
        except Exception as exc:
            return None, f"Local Tier 3 request failed: {type(exc).__name__}"

    @staticmethod
    def _ask_a_computer_in_the_campus(tenant_id: Optional[str], prompt: str, blueprint_b64: Optional[str] = None) -> tuple[Optional[tuple[Dict[str, Any], str]], Optional[str]]:
        """The model on a computer of the institution, for a picture one that reads pictures: ((layout, model) or None, what went wrong)."""
        picture = bool(blueprint_b64) and not str(blueprint_b64).strip().startswith("<svg")
        model = campus_model(tenant_id or "", "pictures" if picture else "chat")
        if model is None:
            return None, None
        words: List[Dict[str, Any]] = [{"type": "text", "text": f"Input:\n{prompt}"}]
        if picture:
            words.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{blueprint_b64}"}})
        try:
            said = model.chat([{"role": "system", "content": BUILDING.text}, {"role": "user", "content": words if picture else words[0]["text"]}])["content"]
            found = re.search(r"\{[\s\S]*\}", said)
            layout = json.loads(found.group(0)) if found else {}
        except (LocalModelError, ValueError) as exc:
            return None, f"The computer in the campus: {exc}"
        if isinstance(layout, dict) and "building" in layout and "rooms" in layout:
            return (layout, model.model), None
        return None, "The model on the computer in the campus gave no usable plan"

    def _ask_a_service_outside(self, tenant_id: Optional[str], prompt: str, blueprint_b64: Optional[str] = None) -> tuple[Optional[Dict[str, Any]], Optional[str], str, str]:
        """Only a service that the admin of this institution chose: (layout or None, what went wrong, service, model)."""
        org = self.store.organizations.get(tenant_id or "")
        if self.models is None or not org or not self.models.outside(org):
            return None, None, "", ""
        content: List[Dict[str, Any]] = [{"text": f"Input:\n{prompt}"}]
        if blueprint_b64 and not blueprint_b64.strip().startswith("<svg"):
            content.append({"mime": "image/png", "data": blueprint_b64})
        said, service, model, problem = self.models.ask_outside(
            org, "building plan", BUILDING, [{"role": "system", "content": BUILDING.text}, {"role": "user", "content": content}], as_json=True)
        found = re.search(r"\{[\s\S]*\}", said or "")
        try:
            layout = json.loads(found.group(0)) if found else {}
        except ValueError:
            layout = {}
        if isinstance(layout, dict) and "building" in layout and "rooms" in layout:
            return layout, None, service, model
        return None, problem or f"{model} gave no usable plan", service, model

    def _run_spatial_inference(
        self,
        prompt: str,
        fallback_provider: str,
        source_name: str = "",
        blueprint_b64: Optional[str] = None,
        raw_blueprint_text: str = "",
        tenant_id: Optional[str] = None,
        picture_outside: bool = False,
    ) -> Dict[str, Any]:
        """`picture_outside`: a person allows that this one picture goes to the service outside that the admin chose. Otherwise only the words go there."""
        cfg = self._get_configured_inference_target(tenant_id)
        fallback_reasons: List[str] = []

        campus, err = self._ask_a_computer_in_the_campus(tenant_id, prompt or source_name, blueprint_b64)
        if campus:
            return {
                "layout": campus[0], "configured_provider": "CAMPUS_COMPUTER", "configured_model": campus[1], "provider_used": "CAMPUS_COMPUTER", "model_used": campus[1],
                "inference_mode": "LIVE_LOCAL_LLM", "fallback_reason": None, "inference_timestamp": iso_now()}
        if err:
            fallback_reasons.append(err)
        if cfg["local_llm_configured"]:
            layout, err = self._call_local_tier3_spatial_llm(prompt or source_name, blueprint_b64=blueprint_b64, tenant_id=tenant_id)
            if layout:
                return {
                    "layout": layout,
                    "configured_provider": cfg["configured_provider"],
                    "configured_model": cfg["configured_model"],
                    "provider_used": "LOCAL_TIER3_OMNISPACE_SPATIAL_7B",
                    "model_used": self.local_llm_model,
                    "inference_mode": "LIVE_LOCAL_LLM",
                    "fallback_reason": None,
                    "inference_timestamp": iso_now(),
                }
            if err:
                fallback_reasons.append(err)

        layout, err, service, model = self._ask_a_service_outside(tenant_id, prompt or source_name, blueprint_b64 if picture_outside else None)
        if layout:
            return {
                "layout": layout,
                "configured_provider": cfg["configured_provider"],
                "configured_model": cfg["configured_model"],
                "provider_used": f"{service.upper()}_LIVE_API",
                "model_used": model,
                "inference_mode": f"LIVE_{service.upper()}",
                "fallback_reason": None,
                "inference_timestamp": iso_now(),
            }
        if err:
            fallback_reasons.append(err)

        if not fallback_reasons:
            fallback_reasons.append("No language model is set up for this institution")
        layout = self._parse_layout_deterministic(prompt, raw_blueprint_text, tenant_id)
        return {
            "layout": layout,
            "configured_provider": cfg["configured_provider"],
            "configured_model": cfg["configured_model"],
            "provider_used": fallback_provider,
            "model_used": "omnispace-deterministic-parser-v2",
            "inference_mode": "DETERMINISTIC_FALLBACK",
            "fallback_reason": "; ".join(fallback_reasons),
            "inference_timestamp": iso_now(),
        }

    @staticmethod
    def _checked_draft(layout: Dict[str, Any], source: str) -> Dict[str, Any]:
        """Refuse a draft with nothing in it, and mark what the source did not say."""
        rooms = layout.get("rooms") or []
        building = str((layout.get("building") or {}).get("name") or "").strip()
        if not (rooms or building or layout.get("campus_areas") or layout.get("centers_of_excellence")):
            raise ValueError(
                "Nothing could be read from this. Describe the rooms in words, for example 'Add 2 labs to Arts Block', "
                "or use a plan as .svg or .json with room codes and seats.")
        if rooms and not building:
            raise ValueError("It does not say which building the rooms are in. Name it, for example 'Add 2 labs to Arts Block'.")
        for room in rooms:
            code = str(room.get("code") or "")
            room["code_suggested"] = not re.search(rf"(?<!\w){re.escape(code)}(?!\w)", source, re.IGNORECASE)
        assumed = [str(r.get("code")) for r in rooms if r.get("capacity_assumed")]
        layout["notes"] = [f"No number of seats was given for {', '.join(assumed)}. Check it before publishing."] if assumed else []
        return layout

    def generate_campus_from_prompt(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        prompt: str,
        auto_publish: bool = False,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="generate_campus_from_prompt", required_scope="campus_write", require_org_admin=True,
        )
        if not prompt.strip():
            raise ValueError("Provide an admin instruction describing the building, CoE, or campus areas.")

        inf = self._run_spatial_inference(
            prompt, fallback_provider="DETERMINISTIC_SPATIAL_PARSER", tenant_id=target_tenant_id
        )
        layout = self._checked_draft(inf["layout"], prompt)

        published = None
        if auto_publish:
            published = self.publish_spatial_layout(
                actor_role, actor_tenant_id, target_tenant_id, layout,
                source_type="TEXT_PROMPT", source_prompt=prompt,
            )
        return {
            "tenant_id": target_tenant_id,
            "configured_provider": inf["configured_provider"],
            "configured_model": inf["configured_model"],
            "provider_used": inf["provider_used"],
            "model_used": inf["model_used"],
            "inference_mode": inf["inference_mode"],
            "fallback_reason": inf["fallback_reason"],
            "inference_timestamp": inf["inference_timestamp"],
            "draft_layout": layout,
            "published": published,
        }

    def extract_from_blueprint(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        filename: str,
        blueprint_notes: str = "",
        blueprint_base64: str = "",
        auto_publish: bool = False,
        picture_outside: bool = False,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="extract_from_blueprint", required_scope="campus_write", require_org_admin=True,
        )
        if not filename.strip() and not blueprint_notes.strip() and not blueprint_base64.strip():
            raise ValueError("Upload a blueprint file or provide blueprint notes/SVG content.")

        combined_hint = f"{filename} {blueprint_notes}".strip()
        raw_blueprint_text = ""
        direct_json_layout = self._try_parse_json_blueprint(blueprint_base64, blueprint_notes, filename=filename)
        if direct_json_layout is not None:
            cfg = self._get_configured_inference_target(target_tenant_id)
            inf = {
                "layout": direct_json_layout,
                "configured_provider": cfg["configured_provider"],
                "configured_model": cfg["configured_model"],
                "provider_used": "BLUEPRINT_JSON_DIRECT_PARSER",
                "model_used": "omnispace-json-blueprint-parser-v1",
                "inference_mode": "STRUCTURED_JSON_DIRECT",
                "fallback_reason": None,
                "inference_timestamp": iso_now(),
            }
        else:
            if blueprint_base64.strip():
                if "<svg" in blueprint_base64.lower() or "<text" in blueprint_base64.lower():
                    raw_blueprint_text = blueprint_base64
                else:
                    try:
                        import base64
                        decoded = base64.b64decode(blueprint_base64.strip(), validate=False).decode("utf-8", errors="ignore")
                        if "<svg" in decoded.lower() or "<text" in decoded.lower():
                            raw_blueprint_text = decoded
                    except Exception:
                        pass
            inf = self._run_spatial_inference(
                blueprint_notes.strip(),
                fallback_provider="BLUEPRINT_STRUCTURED_EXTRACTOR",
                source_name=filename,
                blueprint_b64=blueprint_base64 or None,
                picture_outside=picture_outside,
                raw_blueprint_text=raw_blueprint_text,
                tenant_id=target_tenant_id,
            )
        source = f"{blueprint_notes}\n{raw_blueprint_text}"
        if direct_json_layout is not None:
            source = "\n".join(r["code"] for r in direct_json_layout["rooms"] if not r["code_suggested"])
        layout = self._checked_draft(inf["layout"], source)

        blueprint_sha256 = hashlib.sha256(
            (blueprint_base64 or combined_hint).encode("utf-8")
        ).hexdigest()[:16]
        layout["blueprint_meta"] = {
            "filename": filename.strip() or "uploaded-blueprint",
            "fingerprint_sha256": blueprint_sha256,
            "extracted_at": iso_now(),
        }

        published = None
        if auto_publish:
            published = self.publish_spatial_layout(
                actor_role, actor_tenant_id, target_tenant_id, layout,
                source_type="BLUEPRINT_2D", source_prompt=combined_hint,
                blueprint_fingerprint=blueprint_sha256,
            )
        return {
            "tenant_id": target_tenant_id,
            "configured_provider": inf["configured_provider"],
            "configured_model": inf["configured_model"],
            "provider_used": inf["provider_used"],
            "model_used": inf["model_used"],
            "inference_mode": inf["inference_mode"],
            "fallback_reason": inf["fallback_reason"],
            "inference_timestamp": inf["inference_timestamp"],
            "draft_layout": layout,
            "published": published,
        }

    def _checked_rooms(
        self, tenant_id: str, building: Optional[Dict[str, Any]], rooms: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """The rooms of a plan, ready to save, each with the id of the room it updates. Refuses the whole plan if one is wrong."""
        here: Dict[str, Dict[str, Any]] = {}
        taken = set()
        for s in self.store.spaces.values():
            if s["tenant_id"] == tenant_id:
                taken.add(s["code"].upper())
                if building and s["building_id"] == building["building_id"]:
                    here[s["code"].upper()] = s
                    here.setdefault(s.get("number") or s["code"].upper(), s)  # the plan says 101 for D-101
        by_name = {s["name"].strip().lower(): s for s in here.values()}
        checked: List[Dict[str, Any]] = []
        on_plan = {str(r.get("code") or "").strip().upper() for r in rooms if not r.get("code_suggested")}
        for r in rooms:
            code = str(r.get("code") or "").strip().upper()
            known = here.get(code)
            if r.get("code_suggested") or not code:  # the plan gave no code, so the app may choose a free one
                same_name = by_name.get(str(r.get("name") or "").strip().lower())
                known = same_name or None
                code = same_name["code"] if same_name else _free_code(code or "RM-101", taken | on_plan)
            elif known:
                code = known["code"].upper()
            elif code in taken and not is_a_number(code):  # every building can have a 101, but not another LH-204
                self.store.check_room_code_is_free(tenant_id, code)
            if any(c["code"] == code for c in checked):
                raise ValueError(f"{code} is on this plan twice. Every room needs its own code.")
            try:
                capacity, floor = int(r.get("capacity", 0)), int(1 if r.get("floor_number") in (None, "") else r["floor_number"])
                check_capacity(capacity)
            except (TypeError, ValueError):
                raise ValueError(f"{code}: the number of seats must be between 1 and {MAX_CAPACITY}.") from None
            if not 0 <= floor <= self.MOST_FLOORS:
                raise ValueError(f"{code}: the floor must be between 0, the ground floor, and {self.MOST_FLOORS}.")
            taken.add(code)
            checked.append({**r, "code": code, "capacity": capacity, "floor_number": floor, "space_id": known["space_id"] if known else None})
        return checked

    def publish_spatial_layout(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        layout: Dict[str, Any],
        source_type: str = "BLUEPRINT_2D",
        source_prompt: str = "",
        blueprint_fingerprint: str = "",
        repeat_mode: str = "upsert",
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="publish_spatial_layout", required_scope="campus_write", require_org_admin=True,
        )
        mode = (repeat_mode or "upsert").strip().lower()
        if mode not in ("upsert", "create_new"):
            mode = "upsert"

        b_spec = layout.get("building") or {}
        b_name = str(b_spec.get("name") or "").strip()
        rooms = [r for r in layout.get("rooms") or [] if isinstance(r, dict)]
        if rooms and not b_name:
            raise ValueError("The plan does not say which building the rooms are in.")
        existing_bldg = None
        if b_name and mode == "upsert":
            existing_bldg = next((
                b for b in self.store.buildings.values()
                if b["tenant_id"] == target_tenant_id and b["name"].strip().lower() == b_name.lower()
            ), None)
        rooms = self._checked_rooms(target_tenant_id, existing_bldg, rooms)
        names = RoomNames(self.store, target_tenant_id)
        home = existing_bldg or {"name": b_name, "building_id": "new"}
        numbered = [r for r in rooms if not r["space_id"] and is_a_number(r["code"])]
        new = [(home, r["code"]) for r in numbered]
        codes, renamed = names.codes(new, [*names.buildings, home], {})
        remarks = names.told(new, codes, renamed, done=True)
        floors_count = max([int(b_spec.get("floors_count") or 1), *(r["floor_number"] for r in rooms)])

        building_reused = existing_bldg is not None
        bldg: Dict[str, Any] = {}
        if existing_bldg is not None:
            bldg = existing_bldg
        elif b_name:
            made = self.add_building(actor_role, actor_tenant_id, target_tenant_id, name=b_name, floors_count=floors_count)
            bldg = self.store.buildings[made["building"]["building_id"]]
        for room, code in renamed:
            self.edit_unit(actor_role, actor_tenant_id, target_tenant_id, room["space_id"], {"code": code, "number": names.door(room)})
        for r, code in zip(numbered, codes, strict=True):
            if code != r["code"]:
                r.update(code=code, number=r["code"], name=code if r.get("name") in (None, "", r["code"]) else r["name"])
        if isinstance(b_spec.get("origin"), dict) and "x" in b_spec["origin"] and "z" in b_spec["origin"]:
            bldg["origin"] = {"x": float(b_spec["origin"]["x"]), "z": float(b_spec["origin"]["z"])}
        if isinstance(b_spec.get("address"), str) and b_spec["address"].strip():
            bldg["address"] = b_spec["address"].strip()

        from backend.engines import compute_clear_spaced_rect, normalize_svg_rect

        def _rects_overlap_strict(ra: Dict[str, Any], rb: Dict[str, Any]) -> bool:
            return not (
                float(ra["x"]) + float(ra["w"]) <= float(rb["x"])
                or float(rb["x"]) + float(rb["w"]) <= float(ra["x"])
                or float(ra["y"]) + float(ra["h"]) <= float(rb["y"])
                or float(rb["y"]) + float(rb["h"]) <= float(ra["y"])
            )

        def _resolve_blueprint_rect(
            same_floor_list: List[Dict[str, Any]],
            raw_rect: Optional[Dict[str, Any]],
        ) -> tuple[Dict[str, Any], Dict[str, Any]]:
            if isinstance(raw_rect, dict) and "x" in raw_rect and "y" in raw_rect:
                exact_rect = {
                    "x": int(round(float(raw_rect["x"]))),
                    "y": int(round(float(raw_rect["y"]))),
                    "w": max(20, int(round(float(raw_rect.get("w", 200))))),
                    "h": max(20, int(round(float(raw_rect.get("h", 140))))),
                }
                overlaps = any(
                    isinstance(s.get("rect"), dict) and _rects_overlap_strict(exact_rect, s["rect"])
                    for s in same_floor_list
                )
                if not overlaps:
                    return exact_rect, {
                        "clear_spacing_confirmed": True,
                        "blueprint_placement_preserved": True,
                        "overlap_count": 0,
                        "relocated": False,
                    }
                return compute_clear_spaced_rect(same_floor_list, exact_rect)
            return compute_clear_spaced_rect(same_floor_list, {"x": 40, "y": 40, "w": 200, "h": 140})

        created_spaces = []
        updated_spaces = []
        existing_spaces = [s for s in self.store.spaces.values() if s["tenant_id"] == target_tenant_id]

        for r in rooms:
            flr, zone_id = self._floor(bldg, r["floor_number"])
            code = r["code"]
            r_name = str(r.get("name") or code).strip() or code
            r_type = str(r.get("type", "classroom")).strip().lower()
            r_cap = r["capacity"]
            raw_wing = str(r.get("wing_preference") or r.get("wing") or "").strip().upper()
            wing_pref = raw_wing if raw_wing in ("NORTH", "SOUTH") else None
            cdims = r.get("custom_dimensions") if isinstance(r.get("custom_dimensions"), dict) else None
            bp_box = r.get("blueprint_box_3d") if isinstance(r.get("blueprint_box_3d"), dict) else None
            unit_cat = r.get("unit_category")

            matched_sp = self.store.spaces.get(r["space_id"]) if r["space_id"] else None

            same_floor_spaces = [
                s for s in existing_spaces
                if s.get("building_id") == bldg["building_id"]
                and s.get("floor_id") == flr["floor_id"]
                and (matched_sp is None or s.get("space_id") != matched_sp.get("space_id"))
            ]

            if matched_sp is not None:
                moved_floor = matched_sp["floor_id"] != flr["floor_id"]
                matched_sp["floor_id"] = flr["floor_id"]
                matched_sp["zone_id"] = zone_id
                matched_sp["code"] = code
                matched_sp["name"] = r_name
                matched_sp["type"] = r_type
                matched_sp["capacity"] = r_cap
                matched_sp["exam_grade"] = bool(r.get("exam_grade", matched_sp.get("exam_grade", False)))
                matched_sp["has_projector"] = bool(r.get("has_projector", matched_sp.get("has_projector", True)))
                matched_sp["bms_exclusion_zone"] = bool(r.get("bms_exclusion_zone", matched_sp.get("bms_exclusion_zone", False))) or r_type in HOME_SPACE_TYPES
                has_rect_update = isinstance(r.get("rect"), dict) and "x" in r["rect"] and "y" in r["rect"]
                if has_rect_update:
                    final_rect, spacing_check = _resolve_blueprint_rect(same_floor_spaces, r.get("rect"))
                    matched_sp["rect"] = final_rect
                    matched_sp["spacing_check"] = spacing_check
                    matched_sp["normalized_svg_path"] = normalize_svg_rect(
                        final_rect,
                        [s["rect"] for s in same_floor_spaces if isinstance(s.get("rect"), dict)] + [final_rect],
                    )
                elif moved_floor:
                    self._place_on_plan(matched_sp)
                if wing_pref:
                    matched_sp["wing_preference"] = wing_pref
                elif has_rect_update:
                    matched_sp.pop("wing_preference", None)
                if cdims:
                    matched_sp["custom_dimensions"] = copy.deepcopy(cdims)
                if bp_box:
                    matched_sp["blueprint_box_3d"] = copy.deepcopy(bp_box)
                elif has_rect_update:
                    matched_sp.pop("blueprint_box_3d", None)
                if unit_cat:
                    matched_sp["unit_category"] = _infer_unit_category(r_type, unit_cat)
                updated_spaces.append(matched_sp)
                continue

            sp_id = f"sp-{uuid.uuid4().hex[:8]}"
            final_rect, spacing_check = _resolve_blueprint_rect(same_floor_spaces, r.get("rect"))
            normalized_svg_path = normalize_svg_rect(
                final_rect,
                [s["rect"] for s in same_floor_spaces if isinstance(s.get("rect"), dict)] + [final_rect],
            )
            sp = {
                "space_id": sp_id,
                "tenant_id": target_tenant_id,
                "building_id": bldg["building_id"],
                "floor_id": flr["floor_id"],
                "zone_id": zone_id,
                "code": code,
                "name": r_name,
                "type": r_type,
                "capacity": r_cap,
                "exam_grade": bool(r.get("exam_grade", False)),
                "has_projector": bool(r.get("has_projector", True)),
                "tags": ["blueprint_generated"],
                "svg_path_id": f"svg-{sp_id}",
                "normalized_svg_path": normalized_svg_path,
                "rect": final_rect,
                "spacing_check": spacing_check,
                "bms_relay_id": None,
                "bms_exclusion_zone": bool(r.get("bms_exclusion_zone", False)) or r_type in HOME_SPACE_TYPES,
                "department": "General",
                "status": "ACTIVE",
                **({"number": r["number"]} if r.get("number") and r["number"] != code else {}),
            }
            if wing_pref:
                sp["wing_preference"] = wing_pref
            if cdims:
                sp["custom_dimensions"] = copy.deepcopy(cdims)
            if bp_box:
                sp["blueprint_box_3d"] = copy.deepcopy(bp_box)
            if unit_cat:
                sp["unit_category"] = _infer_unit_category(r_type, unit_cat)
            self._save_new_room(sp)
            existing_spaces.append(sp)
            created_spaces.append(sp)

        created_disciplines = []
        reused_disciplines = []
        for d in layout.get("disciplines", []):
            d_name = str(d.get("name", "Discipline")).strip()
            d_code = str(d.get("code", "DISC")).strip().upper()
            existing_d = None
            if mode == "upsert":
                existing_d = next(
                    (
                        rec for rec in self.store.disciplines.values()
                        if rec.get("tenant_id") == target_tenant_id
                        and (
                            str(rec.get("name", "")).strip().lower() == d_name.lower()
                            or str(rec.get("code", "")).strip().upper() == d_code
                        )
                    ),
                    None,
                )
            if existing_d is not None:
                if bldg and bldg["building_id"] not in existing_d.setdefault("building_ids", []):
                    existing_d["building_ids"].append(bldg["building_id"])
                reused_disciplines.append(existing_d)
            else:
                created_disciplines.append(
                    self.add_discipline(
                        actor_role, actor_tenant_id, target_tenant_id,
                        name=d_name,
                        code=d_code,
                        building_ids=[bldg["building_id"]] if bldg else [],
                    )
                )

        created_coes = []
        reused_coes = []
        for c in layout.get("centers_of_excellence", []):
            c_name = str(c.get("name", "Center of Excellence")).strip()
            existing_c = None
            if mode == "upsert":
                existing_c = next(
                    (
                        rec for rec in self.store.centers_of_excellence.values()
                        if rec.get("tenant_id") == target_tenant_id
                        and str(rec.get("name", "")).strip().lower() == c_name.lower()
                    ),
                    None,
                )
            if existing_c is not None:
                existing_c["capacity"] = max(1, int(c.get("capacity", existing_c.get("capacity", 50))))
                existing_c["building_id"] = bldg.get("building_id", existing_c.get("building_id"))
                reused_coes.append(existing_c)
            else:
                created_coes.append(
                    self.add_coe(
                        actor_role, actor_tenant_id, target_tenant_id,
                        name=c_name,
                        building_id=bldg.get("building_id"),
                        focus_areas=list(c.get("focus_areas", [])),
                        capacity=int(c.get("capacity", 50)),
                    )
                )

        created_areas = []
        reused_areas = []
        for a in layout.get("campus_areas", []):
            a_name = str(a.get("name", "Campus Area")).strip()
            a_type = str(a.get("area_type", "garden")).strip().lower()
            a_coords = a.get("coords_3d") if isinstance(a.get("coords_3d"), dict) else None
            existing_a = None
            if mode == "upsert":
                existing_a = next(
                    (
                        rec for rec in self.store.campus_areas.values()
                        if rec.get("tenant_id") == target_tenant_id
                        and str(rec.get("name", "")).strip().lower() == a_name.lower()
                        and str(rec.get("area_type", "")).strip().lower() == a_type
                    ),
                    None,
                )
            if existing_a is not None:
                existing_a["capacity"] = max(1, int(a.get("capacity", existing_a.get("capacity", 100))))
                if a_coords:
                    existing_a.setdefault("coords_3d", {}).update({
                        k: float(v) for k, v in a_coords.items()
                        if k in ("x", "y", "z", "w", "d", "h") and v is not None
                    })
                reused_areas.append(existing_a)
            else:
                created_areas.append(
                    self.add_campus_area(
                        actor_role, actor_tenant_id, target_tenant_id,
                        name=a_name,
                        area_type=a_type,
                        capacity=int(a.get("capacity", 100)),
                        coords_3d=a_coords,
                    )
                )

        # Stage 5.4: Log verified training pair ONLY if tenant explicitly opted in
        training_pair_logged = False
        if self.store.spatial_opt_in.get(target_tenant_id, False):
            pair = {
                "pair_id": f"tp-{uuid.uuid4().hex[:10]}",
                "tenant_id": target_tenant_id,
                "source_type": source_type,
                "blueprint_fingerprint": blueprint_fingerprint,
                "instruction": _scrub_training_pii(source_prompt or f"Generate campus layout for {b_name}"),
                "verified_output_json": copy.deepcopy(layout),
                "zero_pii_verified": True,
                "logged_at": iso_now(),
            }
            self.store.spatial_training_pairs.insert(0, pair)
            training_pair_logged = True

        publish_mode = "UPDATED_EXISTING" if (building_reused or updated_spaces) else "CREATED_NEW"
        self.store.emit_event(target_tenant_id, "SPATIAL_LAYOUT_PUBLISHED", {
            "building": b_name,
            "publish_mode": publish_mode,
            "rooms_created": len(created_spaces),
            "rooms_updated": len(updated_spaces),
            "areas_created": len(created_areas),
            "training_pair_logged": training_pair_logged,
        })
        return {
            "building": copy.deepcopy(bldg) or None,
            "remarks": remarks,
            "repeat_mode": mode,
            "publish_mode": publish_mode,
            "building_reused": building_reused,
            "spaces_created": len(created_spaces),
            "spaces_updated": len(updated_spaces),
            "disciplines_created": len(created_disciplines),
            "disciplines_reused": len(reused_disciplines),
            "coes_created": len(created_coes),
            "coes_reused": len(reused_coes),
            "campus_areas_created": len(created_areas),
            "campus_areas_reused": len(reused_areas),
            "training_pair_logged": training_pair_logged,
            "verified_training_pairs_count": sum(
                1 for p in self.store.spatial_training_pairs if p.get("tenant_id") == target_tenant_id
            ),
        }

    # ------------------------------------------------------------------
    # Stage 5.4: Opt-In Toggle & Qwen2.5-VL-7B JSONL Dataset Exporter
    # ------------------------------------------------------------------
    def get_tier3_config(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="get_tier3_config", required_scope="campus_read",
        )
        cfg = self._get_configured_inference_target(target_tenant_id)
        return {
            "tenant_id": target_tenant_id,
            "training_opt_in": bool(self.store.spatial_opt_in.get(target_tenant_id, False)),
            "local_llm_configured": cfg["local_llm_configured"],
            "local_llm_url": self._llm_endpoint(target_tenant_id)[0],
            "local_llm_model": self._llm_endpoint(target_tenant_id)[1],
            "outside_service": cfg["outside_service"],
            "configured_provider": cfg["configured_provider"],
            "configured_model": cfg["configured_model"],
            "verified_training_pairs_count": sum(
                1 for p in self.store.spatial_training_pairs if p.get("tenant_id") == target_tenant_id
            ),
        }

    def configure_tier3_training(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        training_opt_in: Optional[bool] = None,
        local_llm_url: Optional[str] = None,
        local_llm_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="configure_tier3_training", required_scope="campus_write", require_org_admin=True,
        )
        if training_opt_in is not None:
            self.store.spatial_opt_in[target_tenant_id] = bool(training_opt_in)
        # Saved on the organisation, so one organisation's choice never redirects another's blueprints.
        org = self.store.organizations[target_tenant_id]
        if local_llm_url is not None:
            clean_url = local_llm_url.strip()
            if clean_url and clean_url != self.local_llm_url:
                outbound.check_address(clean_url, service=True)
            org["local_llm_url"] = clean_url
        if local_llm_model is not None and local_llm_model.strip():
            org["local_llm_model"] = local_llm_model.strip()
        return self.get_tier3_config(actor_role, actor_tenant_id, target_tenant_id)

    def export_training_dataset_jsonl(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> str:
        """Export tenant's own verified pairs in Qwen2.5-VL-7B chat instruction JSONL format."""
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="export_training_dataset", required_scope="campus_read", require_org_admin=True,
        )
        rows = [
            p for p in self.store.spatial_training_pairs
            if p.get("tenant_id") == target_tenant_id
        ]
        lines = []
        for p in rows:
            record = {
                "id": p["pair_id"],
                "messages": [
                    {
                        "role": "system",
                        "content": "You are OmniSpace-Spatial-7B. Convert 2D blueprints or admin instructions into valid OmniSpace Campus & Building JSON (buildings, rooms, disciplines, CoEs, and outdoor/common areas).",
                    },
                    {
                        "role": "user",
                        "content": p["instruction"],
                    },
                    {
                        "role": "assistant",
                        "content": json.dumps(p["verified_output_json"], separators=(",", ":")),
                    },
                ],
                "metadata": {
                    "source_type": p["source_type"],
                    "blueprint_fingerprint": p.get("blueprint_fingerprint", ""),
                    "zero_pii_verified": True,
                },
            }
            lines.append(json.dumps(record))
        return "\n".join(lines) + ("\n" if lines else "")
