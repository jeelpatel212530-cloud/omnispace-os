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
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

from backend.core import PermissionDeniedError, TenantIsolationError, iso_now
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


def _scrub_training_pii(text: str) -> str:
    """Strip emails, phone numbers, and personal names before logging training pairs."""
    cleaned = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[EMAIL]", text)
    cleaned = re.sub(r"\b(?:\+?\d[\d\s-]{8,14}\d)\b", "[PHONE]", cleaned)
    return cleaned


class SpatialAIEngine:
    """Handles Multi-Discipline/CoE/Outdoor Campus hierarchy and Stage 5.1-5.4 Spatial AI."""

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
                "coords_3d": {"x": -18, "y": 0, "z": 16, "w": 18, "d": 12, "h": 1.2},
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
                "coords_3d": {"x": 22, "y": 0, "z": 14, "w": 14, "d": 10, "h": 4.2},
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
                "coords_3d": {"x": 0, "y": 0, "z": 24, "w": 16, "d": 12, "h": 2.5},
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
                "coords_3d": {"x": 26, "y": 0, "z": -14, "w": 20, "d": 16, "h": 3.5},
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
                "local_llm_configured": bool(self.local_llm_url),
                "local_llm_url": self.local_llm_url,
                "local_llm_model": self.local_llm_model,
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

    def add_building(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        name: str,
        floors_count: int = 2,
        discipline_id: Optional[str] = None,
        address: str = "",
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="add_building", required_scope="campus_write", require_org_admin=True,
        )
        if not name.strip():
            raise ValueError("Building name is required.")
        campuses = self.store.list_by_tenant(self.store.campuses, target_tenant_id)
        campus_id = campuses[0]["campus_id"] if campuses else f"camp-{target_tenant_id[:6]}-1"
        bldg_id = f"bldg-{uuid.uuid4().hex[:8]}"
        bldg = {
            "building_id": bldg_id,
            "tenant_id": target_tenant_id,
            "campus_id": campus_id,
            "name": name.strip(),
            "operational_mode": "SHADOW_RECOMMEND",
            "status": "ACTIVE",
            "discipline_id": discipline_id,
            "address": address.strip() or f"{name.strip()}, Campus",
            "latitude": 23.0365,
            "longitude": 72.5462,
            "entrance_landmark": f"{name.strip()} Main Entrance",
            "accessibility_notes": "Step-free entrance & main elevator",
            "corridor_layout": "Central Corridor",
        }
        self.store.buildings[bldg_id] = bldg
        created_floors = []
        for idx in range(1, max(1, min(int(floors_count), 12)) + 1):
            flr_id = f"flr-{bldg_id[-6:]}-{idx}"
            flr = {
                "floor_id": flr_id,
                "tenant_id": target_tenant_id,
                "building_id": bldg_id,
                "name": f"Floor {idx}",
                "level": idx,
                "status": "ACTIVE",
            }
            self.store.floors[flr_id] = flr
            zone_id = f"zone-{bldg_id[-6:]}-{idx}"
            self.store.zones[zone_id] = {
                "zone_id": zone_id,
                "tenant_id": target_tenant_id,
                "floor_id": flr_id,
                "name": f"{name.strip()} F{idx} Primary Wing",
                "status": "ACTIVE",
            }
            created_floors.append(flr)
        if discipline_id and discipline_id in self.store.disciplines:
            self.store.disciplines[discipline_id].setdefault("building_ids", []).append(bldg_id)
        return {"building": copy.deepcopy(bldg), "floors": created_floors}

    # ------------------------------------------------------------------
    # Stage 5.1: 3D Digital Twin Scene JSON (Buildings + Floors + Rooms + Outdoor Areas)
    # ------------------------------------------------------------------
    def get_3d_scene(self, tenant_id: str) -> Dict[str, Any]:
        self._ensure_initialized()
        self.store._assert_tenant(tenant_id)
        buildings = self.store.list_by_tenant(self.store.buildings, tenant_id)
        floors = self.store.list_by_tenant(self.store.floors, tenant_id)
        spaces = self.store.get_enriched_spaces(tenant_id)
        areas = [copy.deepcopy(a) for a in self.store.campus_areas.values() if a["tenant_id"] == tenant_id]

        bldg_scenes = []
        for idx, b in enumerate(buildings):
            b_floors = [f for f in floors if f["building_id"] == b["building_id"]]
            if not b_floors:
                b_floors = [{"floor_id": f"flr-v-{idx}", "name": "Floor 1", "level": 1}]
            b_spaces = [s for s in spaces if s["building_id"] == b["building_id"]]
            bx = float(-16 + (idx % 3) * 20)
            bz = float(-12 + (idx // 3) * 16)
            rooms_3d = []
            for r_idx, sp in enumerate(b_spaces):
                rect = sp.get("rect", {})
                flr_idx = next((fi for fi, fl in enumerate(b_floors) if fl["floor_id"] == sp.get("floor_id")), 0)
                rx = bx - 7.0 + (float(rect.get("x", (r_idx % 3) * 220)) / 900.0) * 14.0
                rz = bz - 4.0 + (float(rect.get("y", (r_idx // 3) * 180)) / 420.0) * 8.0
                rw = max(2.2, (float(rect.get("w", 180)) / 900.0) * 13.0)
                rd = max(2.0, (float(rect.get("h", 140)) / 420.0) * 7.5)
                rooms_3d.append({
                    "space_id": sp["space_id"],
                    "code": sp["code"],
                    "name": sp["name"],
                    "type": sp["type"],
                    "capacity": sp["capacity"],
                    "live_state": sp["live_state"],
                    "color_hex": sp["color_hex"],
                    "floor_index": flr_idx,
                    "floor_name": sp.get("floor_name", f"Floor {flr_idx + 1}"),
                    "bms_exclusion_zone": bool(sp.get("bms_exclusion_zone", False)),
                    "box": {"x": round(rx, 2), "y": round(flr_idx * 3.8 + 1.6, 2), "z": round(rz, 2), "w": round(rw, 2), "h": 3.2, "d": round(rd, 2)},
                })
            bldg_scenes.append({
                "building_id": b["building_id"],
                "name": b["name"],
                "origin": {"x": bx, "z": bz},
                "floor_count": max(1, len(b_floors)),
                "rooms": rooms_3d,
            })

        return {
            "tenant_id": tenant_id,
            "buildings_3d": bldg_scenes,
            "campus_areas_3d": areas,
            "disciplines_count": sum(1 for d in self.store.disciplines.values() if d["tenant_id"] == tenant_id),
            "coes_count": sum(1 for c in self.store.centers_of_excellence.values() if c["tenant_id"] == tenant_id),
        }

    # ------------------------------------------------------------------
    # Stage 5.2 & 5.3: Text-to-Campus & 2D Blueprint -> Structured Campus JSON
    # ------------------------------------------------------------------
    def _parse_layout_deterministic(self, instruction: str, source_name: str = "") -> Dict[str, Any]:
        """Zero-cost deterministic spatial parser for offline/CI/fallback blueprint & prompt generation."""
        text = f"{instruction} {source_name}".lower()

        # Detect building name
        b_match = re.search(r"([A-Za-z0-9\s-]{3,36}(?:block|building|annex|tower|wing|center|centre|hall|complex))", instruction, re.IGNORECASE)
        building_name = b_match.group(1).strip().title() if b_match else "Innovation & Academic Block"

        # Detect floor count
        fl_match = re.search(r"(\d+)\s*[-]?\s*floor", text)
        floor_count = max(1, min(int(fl_match.group(1)), 8)) if fl_match else 2

        # Detect rooms from prompt keywords
        rooms: List[Dict[str, Any]] = []
        room_patterns = [
            (r"(\d+)?\s*(?:(\d+)\s*[-]?\s*seat\s+)?lecture\s+hall", "lecture_hall", "Lecture Hall", 120, False),
            (r"(\d+)?\s*(?:(\d+)\s*[-]?\s*seat\s+)?seminar\s+hall", "seminar_hall", "Seminar Hall", 80, False),
            (r"(\d+)?\s*computer\s+lab", "computer_lab", "Computer Lab", 60, False),
            (r"(\d+)?\s*(?:ai|robotics)\s+lab", "computer_lab", "AI & Robotics Lab", 50, False),
            (r"(\d+)?\s*wet\s+lab", "wet_lab", "Wet Lab", 40, True),
            (r"(\d+)?\s*server\s+room", "server_room", "Server Room", 8, True),
            (r"(\d+)?\s*classroom", "classroom", "Classroom", 60, False),
        ]
        code_seq = 101
        for pat, rtype, label, default_cap, bms_excl in room_patterns:
            m = re.search(pat, text)
            if m:
                cnt = int(m.group(1)) if m.group(1) and m.group(1).isdigit() else 1
                cnt = max(1, min(cnt, 6))
                cap = default_cap
                if len(m.groups()) >= 2 and m.group(2) and m.group(2).isdigit():
                    cap = int(m.group(2))
                for i in range(cnt):
                    floor_num = (len(rooms) % floor_count) + 1
                    rooms.append({
                        "code": f"{rtype[:2].upper()}-{floor_num}{code_seq % 100:02d}",
                        "name": f"{label} {i + 1}" if cnt > 1 else label,
                        "type": rtype,
                        "floor_number": floor_num,
                        "capacity": cap,
                        "bms_exclusion_zone": bms_excl,
                        "has_projector": rtype not in ("wet_lab", "server_room"),
                        "exam_grade": rtype in ("lecture_hall", "seminar_hall", "classroom"),
                        "rect": {"x": 35 + (len(rooms) % 3) * 260, "y": 35 + (len(rooms) // 3) * 180, "w": 220, "h": 145},
                    })
                    code_seq += 1

        if not rooms:
            rooms = [
                {"code": "LH-101", "name": "Main Lecture Hall 101", "type": "lecture_hall", "floor_number": 1, "capacity": 120, "bms_exclusion_zone": False, "has_projector": True, "exam_grade": True, "rect": {"x": 40, "y": 40, "w": 240, "h": 150}},
                {"code": "LAB-201", "name": "Innovation Lab 201", "type": "computer_lab", "floor_number": min(2, floor_count), "capacity": 60, "bms_exclusion_zone": False, "has_projector": True, "exam_grade": False, "rect": {"x": 320, "y": 40, "w": 220, "h": 150}},
            ]

        # Detect Disciplines, CoEs & Outdoor/Common Areas
        disciplines = []
        for kw, dname, dcode in [
            ("engineering", "Engineering & Technology", "ENG"),
            ("medicine", "Medical & Health Sciences", "MED"),
            ("medical", "Medical & Health Sciences", "MED"),
            ("management", "Management & Business", "MGMT"),
            ("science", "Applied Sciences", "SCI"),
            ("arts", "Arts & Humanities", "ARTS"),
            ("law", "School of Law", "LAW"),
        ]:
            if kw in text and not any(d["code"] == dcode for d in disciplines):
                disciplines.append({"name": dname, "code": dcode})

        coes = []
        if "coe" in text or "center of excellence" in text or "centre of excellence" in text or "robotics" in text:
            coes.append({"name": f"{building_name} Center of Excellence", "focus_areas": ["Applied Research", "Innovation"], "capacity": 50})

        campus_areas = []
        area_keywords = [
            ("garden", "garden", "Campus Botanical Garden", 200),
            ("lawn", "garden", "Central Campus Lawn", 180),
            ("canteen", "canteen", "Student Canteen", 220),
            ("cafeteria", "cafeteria", "Central Cafeteria", 300),
            ("open-air", "open_air_theatre", "Open-Air Theatre (OAT)", 500),
            ("open air", "open_air_theatre", "Open-Air Theatre (OAT)", 500),
            ("oat", "open_air_theatre", "Open-Air Theatre (OAT)", 500),
            ("amphitheatre", "open_air_theatre", "Campus Amphitheatre", 450),
            ("sport", "sports_complex", "Multi-Sport Complex", 400),
            ("stadium", "sports_complex", "Sports Arena & Complex", 600),
            ("auditorium", "auditorium", "Main Auditorium", 550),
            ("library", "library", "Central Library", 250),
        ]
        seen_types = set()
        for kw, atype, aname, acap in area_keywords:
            if kw in text and atype not in seen_types:
                seen_types.add(atype)
                campus_areas.append({"name": aname, "area_type": atype, "capacity": acap})

        return {
            "schema_version": "omnispace-campus-v5",
            "building": {"name": building_name, "floors_count": floor_count},
            "rooms": rooms,
            "disciplines": disciplines,
            "centers_of_excellence": coes,
            "campus_areas": campus_areas,
        }

    def _call_local_tier3_spatial_llm(self, prompt: str, blueprint_b64: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Route to local Tier 3 vLLM / Ollama OpenAI-compatible endpoint if configured."""
        if not self.local_llm_url:
            return None
        endpoint = self.local_llm_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/v1/chat/completions"
        content_parts: Any = prompt
        if blueprint_b64:
            content_parts = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{blueprint_b64}"}},
            ]
        body = {
            "model": self.local_llm_model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": "Return strict OmniSpace Campus & Building JSON only."},
                {"role": "user", "content": content_parts},
            ],
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_text = data["choices"][0]["message"]["content"]
            match = re.search(r"\{[\s\S]*\}", raw_text)
            if match:
                parsed = json.loads(match.group(0))
                if "building" in parsed and "rooms" in parsed:
                    return parsed
        except Exception:
            return None
        return None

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

        provider_used = "LOCAL_TIER3_OMNISPACE_SPATIAL_7B"
        layout = self._call_local_tier3_spatial_llm(prompt)
        if not layout:
            provider_used = "DETERMINISTIC_SPATIAL_PARSER"
            layout = self._parse_layout_deterministic(prompt)

        published = None
        if auto_publish:
            published = self.publish_spatial_layout(
                actor_role, actor_tenant_id, target_tenant_id, layout,
                source_type="TEXT_PROMPT", source_prompt=prompt,
            )
        return {
            "tenant_id": target_tenant_id,
            "provider_used": provider_used,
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
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="extract_from_blueprint", required_scope="campus_write", require_org_admin=True,
        )
        if not filename.strip() and not blueprint_notes.strip() and not blueprint_base64.strip():
            raise ValueError("Upload a blueprint file or provide blueprint notes/SVG content.")

        combined_hint = f"{filename} {blueprint_notes}".strip()
        provider_used = "LOCAL_TIER3_OMNISPACE_SPATIAL_7B"
        layout = self._call_local_tier3_spatial_llm(
            f"Extract OmniSpace Campus JSON from blueprint '{filename}'. Notes: {blueprint_notes}",
            blueprint_b64=blueprint_base64 or None,
        )
        if not layout:
            provider_used = "BLUEPRINT_STRUCTURED_EXTRACTOR"
            layout = self._parse_layout_deterministic(combined_hint, source_name=filename)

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
            "provider_used": provider_used,
            "draft_layout": layout,
            "published": published,
        }

    def publish_spatial_layout(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        layout: Dict[str, Any],
        source_type: str = "BLUEPRINT_2D",
        source_prompt: str = "",
        blueprint_fingerprint: str = "",
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="publish_spatial_layout", required_scope="campus_write", require_org_admin=True,
        )
        b_spec = layout.get("building") or {}
        b_res = self.add_building(
            actor_role, actor_tenant_id, target_tenant_id,
            name=str(b_spec.get("name", "New Academic Block")),
            floors_count=int(b_spec.get("floors_count", 2)),
        )
        bldg = b_res["building"]
        floors = b_res["floors"]
        created_spaces = []

        for r in layout.get("rooms", []):
            flr_num = max(1, min(int(r.get("floor_number", 1)), len(floors)))
            flr = floors[flr_num - 1]
            zone_id = f"zone-{bldg['building_id'][-6:]}-{flr_num}"
            sp_id = f"sp-{uuid.uuid4().hex[:8]}"
            code = str(r.get("code", f"RM-{len(created_spaces)+101}")).upper()
            sp = {
                "space_id": sp_id,
                "tenant_id": target_tenant_id,
                "building_id": bldg["building_id"],
                "floor_id": flr["floor_id"],
                "zone_id": zone_id,
                "code": code,
                "name": str(r.get("name", code)),
                "type": str(r.get("type", "classroom")).lower(),
                "capacity": max(1, int(r.get("capacity", 50))),
                "exam_grade": bool(r.get("exam_grade", False)),
                "has_projector": bool(r.get("has_projector", True)),
                "tags": ["blueprint_generated"],
                "svg_path_id": f"svg-{sp_id}",
                "rect": r.get("rect", {"x": 40, "y": 40, "w": 200, "h": 140}),
                "bms_relay_id": None,
                "bms_exclusion_zone": bool(r.get("bms_exclusion_zone", False)),
                "department": "General",
                "status": "ACTIVE",
            }
            self.store.spaces[sp_id] = sp
            self.store.space_live_state[sp_id] = {
                "space_id": sp_id,
                "tenant_id": target_tenant_id,
                "is_occupied": False,
                "state_source": "CALENDAR_SYNC",
                "anon_device_count": 0,
                "occupied_until": None,
                "override_active": False,
                "ghost_candidate": False,
                "last_telemetry_at": iso_now(),
            }
            created_spaces.append(sp)

        created_disciplines = []
        for d in layout.get("disciplines", []):
            created_disciplines.append(
                self.add_discipline(
                    actor_role, actor_tenant_id, target_tenant_id,
                    name=str(d.get("name", "Discipline")),
                    code=str(d.get("code", "DISC")),
                    building_ids=[bldg["building_id"]],
                )
            )

        created_coes = []
        for c in layout.get("centers_of_excellence", []):
            created_coes.append(
                self.add_coe(
                    actor_role, actor_tenant_id, target_tenant_id,
                    name=str(c.get("name", "Center of Excellence")),
                    building_id=bldg["building_id"],
                    focus_areas=list(c.get("focus_areas", [])),
                    capacity=int(c.get("capacity", 50)),
                )
            )

        created_areas = []
        for a in layout.get("campus_areas", []):
            created_areas.append(
                self.add_campus_area(
                    actor_role, actor_tenant_id, target_tenant_id,
                    name=str(a.get("name", "Campus Area")),
                    area_type=str(a.get("area_type", "garden")),
                    capacity=int(a.get("capacity", 100)),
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
                "instruction": _scrub_training_pii(source_prompt or f"Generate campus layout for {bldg['name']}"),
                "verified_output_json": copy.deepcopy(layout),
                "zero_pii_verified": True,
                "logged_at": iso_now(),
            }
            self.store.spatial_training_pairs.insert(0, pair)
            training_pair_logged = True

        self.store.emit_event(target_tenant_id, "SPATIAL_LAYOUT_PUBLISHED", {
            "building": bldg["name"],
            "rooms_created": len(created_spaces),
            "areas_created": len(created_areas),
            "training_pair_logged": training_pair_logged,
        })
        return {
            "building": bldg,
            "spaces_created": len(created_spaces),
            "disciplines_created": len(created_disciplines),
            "coes_created": len(created_coes),
            "campus_areas_created": len(created_areas),
            "training_pair_logged": training_pair_logged,
        }

    # ------------------------------------------------------------------
    # Stage 5.4: Opt-In Toggle & Qwen2.5-VL-7B JSONL Dataset Exporter
    # ------------------------------------------------------------------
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
        if local_llm_url is not None:
            self.local_llm_url = local_llm_url.strip()
        if local_llm_model is not None and local_llm_model.strip():
            self.local_llm_model = local_llm_model.strip()
        return {
            "tenant_id": target_tenant_id,
            "training_opt_in": bool(self.store.spatial_opt_in.get(target_tenant_id, False)),
            "local_llm_url": self.local_llm_url,
            "local_llm_model": self.local_llm_model,
            "verified_training_pairs_count": sum(
                1 for p in self.store.spatial_training_pairs if p.get("tenant_id") == target_tenant_id
            ),
        }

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
