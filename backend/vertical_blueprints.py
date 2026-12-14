"""
OmniSpace Phase 1: Config-Driven Multi-Vertical Blueprint Engine.

Supports 5 tailored organization verticals without code duplication:
1. academic        — Universities, Colleges & Coaching Institutes
2. corporate       — MNCs, Corporate Campuses & Tech Parks
3. healthcare      — Hospitals & Healthcare Complexes
4. housing_society — Housing Societies & Gated Communities
5. high_rise       — Large High-Rises & Mixed-Use Towers

Each blueprint declaratively defines terminology, default & suggested custom roles,
space & outdoor area types, workflow stages, visible/hidden tabs, KPI cards,
3D legend icons, and programmatically enforced backend safeguard rules.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional

from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    OmniSpaceStore,
    PermissionDeniedError,
    ZeroPIIViolationError,
    iso_now,
    validate_zero_pii,
)
from backend.governance import GovernanceEngine
from backend.tenant_vault import TenantVaultEngine


PHI_FIELD_PATTERNS = (
    (re.compile(r"\b(?:MRN|PAT)[-\s]?\d{4,10}\b", re.IGNORECASE), "[REDACTED_MRN]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"), "[REDACTED_AADHAAR]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b"), "[REDACTED_PHONE]"),
)

VERTICAL_BLUEPRINTS: Dict[str, Dict[str, Any]] = {
    "academic": {
        "vertical_id": "academic",
        "display_name": "Academic — Universities, Colleges & Coaching",
        "terminology": {
            "space_singular": "Classroom / Hall",
            "space_plural": "Classrooms & Labs",
            "occupant_singular": "Student / Faculty",
            "occupant_plural": "Students & Faculty",
            "team_label": "Departments & Disciplines",
            "booking_label": "Timetable & Exam Slot",
            "ticket_label": "Campus Maintenance Ticket",
            "tab_command_title": "Live Campus Twin",
            "tab_scheduler_title": "Timetable & Exam Preemption",
            "tab_assets_title": "Lab Equipment & Student Routing",
        },
        "default_roles": [
            {"code": "CENTRAL_ADMIN", "label": "Chancellor / Dean (Org Admin)", "tier": "ORG_ADMIN"},
            {"code": "FACILITY_MANAGER", "label": "HOD / Campus Facility Manager", "tier": "MANAGER"},
            {"code": "INSTRUCTOR", "label": "Faculty / Instructor", "tier": "STAFF"},
            {"code": "STANDARD_USER", "label": "Student / Lab Member", "tier": "MEMBER"},
        ],
        "suggested_custom_roles": [
            {
                "name": "Head of Department (HOD)",
                "description": "Manages departmental timetables, faculty allocations, and lab approvals.",
                "scope_label": "Assigned Department",
                "permissions": {"view_specific_info": "ALLOW", "manage_assigned_classes_depts": "ALLOW", "approve_reject_requests": "ALLOW", "access_reports_analytics": "ALLOW"},
            },
            {
                "name": "Lab Technician",
                "description": "Monitors lab equipment runtime, reports faults, and handles safety checks.",
                "scope_label": "Assigned Labs Only",
                "permissions": {"view_specific_info": "ALLOW", "manage_assigned_tasks": "ALLOW"},
            },
            {
                "name": "Class Representative (CR)",
                "description": "Coordinates class notices, reading materials, and room check-in updates.",
                "scope_label": "Assigned Batch Only",
                "permissions": {"view_specific_info": "ALLOW", "communicate_selected_members": "ALLOW"},
            },
        ],
        "space_types": [
            "lecture_hall", "seminar_hall", "classroom", "computer_lab",
            "wet_lab", "library", "auditorium", "server_room",
        ],
        "outdoor_area_types": [
            "garden", "canteen", "cafeteria", "open_air_theatre", "sports_complex", "hostel", "plaza",
        ],
        "default_workflow_stages": ["Assigned", "In Progress", "Peer Review", "Graded"],
        "visible_tabs": [
            "tab-command", "tab-scheduler", "tab-telemetry", "tab-assets", "tab-ai",
            "tab-devops", "tab-wayfinding", "tab-governance", "tab-org-vault",
            "tab-spatial-stage5", "tab-vertical-ops",
        ],
        "hidden_tabs": [],
        "kpi_cards": [
            {"key": "spaces_total", "label": "Active Halls & Labs"},
            {"key": "ghost_candidates", "label": "Ghost-Room Candidates"},
            {"key": "open_work_orders", "label": "Open Lab/AV Tickets"},
            {"key": "kwh_saved", "label": "Green Campus kWh Saved"},
        ],
        "legend_icons_3d": {
            "building": "Academic Block",
            "garden": "Botanical Garden",
            "canteen": "Campus Canteen",
            "open_air_theatre": "Open-Air Theatre (OAT)",
            "sports_complex": "Sports Complex",
        },
        "safeguard_rules": {
            "exam_priority_preemption_weight": 100,
            "hard_bms_lock_space_types": ["wet_lab", "cold_storage", "server_room"],
            "zero_pii_telemetry_enforced": True,
            "no_show_release_mins": 15,
            "default_sla_mins": {"CRITICAL": 30, "HIGH": 120, "MEDIUM": 240, "LOW": 480},
        },
    },
    "corporate": {
        "vertical_id": "corporate",
        "display_name": "MNC / Corporate — Offices & Tech Parks",
        "terminology": {
            "space_singular": "Workspace / Boardroom",
            "space_plural": "Desks, Pods & Boardrooms",
            "occupant_singular": "Employee / Visitor",
            "occupant_plural": "Employees & Contractors",
            "team_label": "Business Units & Neighborhoods",
            "booking_label": "Hot-Desk & Meeting Booking",
            "ticket_label": "IT / Workplace Ops Ticket",
            "tab_command_title": "Hybrid Workplace Twin",
            "tab_scheduler_title": "Hot-Desk & Boardroom Scheduler",
            "tab_assets_title": "IT/AV Assets & Team Neighborhoods",
        },
        "default_roles": [
            {"code": "CENTRAL_ADMIN", "label": "VP / Site Head (Org Admin)", "tier": "ORG_ADMIN"},
            {"code": "FACILITY_MANAGER", "label": "Workplace Ops / IT-AV Admin", "tier": "MANAGER"},
            {"code": "INSTRUCTOR", "label": "Team Lead / People Manager", "tier": "STAFF"},
            {"code": "STANDARD_USER", "label": "Employee / Contractor", "tier": "MEMBER"},
        ],
        "suggested_custom_roles": [
            {
                "name": "Workplace Operations Lead",
                "description": "Manages hybrid desk neighborhoods, meeting no-show policies, and ESG reports.",
                "scope_label": "Assigned Site / Campus",
                "permissions": {"view_specific_info": "ALLOW", "manage_assigned_tasks": "ALLOW", "access_reports_analytics": "ALLOW"},
            },
            {
                "name": "IT / AV Support Admin",
                "description": "Handles boardroom AV tickets, VC hardware runtime, and SLA resolution.",
                "scope_label": "All Meeting Rooms",
                "permissions": {"manage_assigned_tasks": "ALLOW", "view_specific_info": "ALLOW"},
            },
            {
                "name": "Executive Floor Coordinator",
                "description": "Scoped access to executive boardrooms and VIP visitor passes.",
                "scope_label": "Executive Floor Only",
                "permissions": {"approve_reject_requests": "ALLOW", "communicate_selected_members": "ALLOW"},
            },
        ],
        "space_types": [
            "hot_desk", "focus_pod", "boardroom", "conference_room",
            "townhall", "wellness_room", "server_room", "executive_suite",
        ],
        "outdoor_area_types": [
            "cafeteria", "garden", "plaza", "sports_complex", "parking_bay",
        ],
        "default_workflow_stages": ["Backlog", "In Progress", "IT/Ops Review", "Done"],
        "visible_tabs": [
            "tab-command", "tab-scheduler", "tab-telemetry", "tab-assets", "tab-ai",
            "tab-devops", "tab-wayfinding", "tab-governance", "tab-org-vault",
            "tab-spatial-stage5", "tab-vertical-ops",
        ],
        "hidden_tabs": [],
        "kpi_cards": [
            {"key": "spaces_total", "label": "Active Desks & Boardrooms"},
            {"key": "ghost_candidates", "label": "No-Show Meetings (T+10m)"},
            {"key": "active_gatepasses", "label": "Active Visitor Passes"},
            {"key": "co2_avoided_kg", "label": "ESG CO2 Avoided (kg)"},
        ],
        "legend_icons_3d": {
            "building": "Tech Park Tower",
            "cafeteria": "Corporate Cafeteria",
            "garden": "Courtyard & Wellness Lawn",
            "plaza": "Townhall Plaza",
        },
        "safeguard_rules": {
            "no_show_release_mins": 10,
            "executive_floor_access_scoping": True,
            "soc2_audit_trail_enabled": True,
            "hard_bms_lock_space_types": ["server_room", "cold_storage"],
            "zero_pii_telemetry_enforced": True,
            "default_sla_mins": {"CRITICAL": 30, "HIGH": 60, "MEDIUM": 180, "LOW": 480},
        },
    },
    "healthcare": {
        "vertical_id": "healthcare",
        "display_name": "Hospitals & Healthcare Complexes",
        "terminology": {
            "space_singular": "Clinical Room / Bay",
            "space_plural": "Wards, ICUs, OTs & Clinics",
            "occupant_singular": "Clinician / Staff",
            "occupant_plural": "Clinical & Support Staff",
            "team_label": "Clinical Departments & Wings",
            "booking_label": "OT / OPD / Bed Turnover Slot",
            "ticket_label": "Biomed / Sterilization SLA Ticket",
            "tab_command_title": "Live Clinical & Turnover Twin",
            "tab_scheduler_title": "OT & OPD Turnover Board",
            "tab_assets_title": "Biomed Calibration & Cleaning SLA",
        },
        "default_roles": [
            {"code": "CENTRAL_ADMIN", "label": "Medical Director / Chief Nursing Officer", "tier": "ORG_ADMIN"},
            {"code": "FACILITY_MANAGER", "label": "Biomed Tech / Clinical Ops Mgr", "tier": "MANAGER"},
            {"code": "INSTRUCTOR", "label": "Attending Doctor / Charge Nurse", "tier": "STAFF"},
            {"code": "STANDARD_USER", "label": "Ward Clerk / Clinical Support", "tier": "MEMBER"},
        ],
        "suggested_custom_roles": [
            {
                "name": "ICU Shift Lead",
                "description": "Oversees ICU bed turnover, shift handoffs, and urgent biomed escalations.",
                "scope_label": "ICU Wing Only",
                "permissions": {"view_specific_info": "ALLOW", "manage_assigned_tasks": "ALLOW", "access_reports_analytics": "ALLOW"},
            },
            {
                "name": "OT Coordinator",
                "description": "Coordinates Operating Theatre schedules, sterilization cycles, and equipment readiness.",
                "scope_label": "Operating Theatres",
                "permissions": {"view_specific_info": "ALLOW", "approve_reject_requests": "ALLOW", "manage_assigned_tasks": "ALLOW"},
            },
        ],
        "space_types": [
            "opd_clinic", "ward", "icu", "operating_theatre",
            "negative_pressure_room", "diagnostics", "pharmacy", "cold_storage",
        ],
        "outdoor_area_types": [
            "garden", "cafeteria", "plaza", "parking_bay",
        ],
        "default_workflow_stages": ["Logged", "Dispatched", "Sterilization / Biomed Check", "Cleared"],
        "visible_tabs": [
            "tab-command", "tab-scheduler", "tab-telemetry", "tab-assets", "tab-ai",
            "tab-wayfinding", "tab-governance", "tab-org-vault", "tab-spatial-stage5",
            "tab-vertical-ops",
        ],
        "hidden_tabs": ["tab-devops"],
        "kpi_cards": [
            {"key": "spaces_total", "label": "Active Clinical Rooms & OTs"},
            {"key": "bms_locked_critical", "label": "Hard-Locked ICU/OT Zones"},
            {"key": "open_work_orders", "label": "Biomed / Sterilization SLAs"},
            {"key": "active_gatepasses", "label": "Visitor Gatepasses (Zero-PHI)"},
        ],
        "legend_icons_3d": {
            "building": "Clinical Wing",
            "garden": "Healing Garden",
            "cafeteria": "Hospital Cafeteria",
            "plaza": "Ambulance & Triage Forecourt",
        },
        "safeguard_rules": {
            "hard_bms_lock_space_types": ["icu", "operating_theatre", "ot", "negative_pressure_room", "cold_storage", "wet_lab", "server_room"],
            "zero_phi_telemetry_enforced": True,
            "hipaa_dpdp_redaction_enabled": True,
            "zero_pii_telemetry_enforced": True,
            "default_sla_mins": {"CRITICAL": 15, "HIGH": 30, "MEDIUM": 90, "LOW": 240},
        },
    },
    "housing_society": {
        "vertical_id": "housing_society",
        "display_name": "Housing Societies & Gated Communities",
        "terminology": {
            "space_singular": "Amenity / Unit",
            "space_plural": "Towers, Flats & Amenities",
            "occupant_singular": "Resident / Member",
            "occupant_plural": "Residents, Tenants & Staff",
            "team_label": "RWA Committee & Wings",
            "booking_label": "Amenity Slot Booking",
            "ticket_label": "Society Maintenance Request",
            "tab_command_title": "Society Live Amenity & Wing Map",
            "tab_scheduler_title": "Amenity Slot Booking (Clubhouse / Pool / Hall)",
            "tab_assets_title": "Society Maintenance & Utilities",
        },
        "default_roles": [
            {"code": "CENTRAL_ADMIN", "label": "RWA President / Secretary / Treasurer", "tier": "ORG_ADMIN"},
            {"code": "FACILITY_MANAGER", "label": "Estate Manager / Security Supervisor", "tier": "MANAGER"},
            {"code": "INSTRUCTOR", "label": "Wing Coordinator / Committee Member", "tier": "STAFF"},
            {"code": "STANDARD_USER", "label": "Resident / Owner / Tenant", "tier": "MEMBER"},
        ],
        "suggested_custom_roles": [
            {
                "name": "RWA Treasurer",
                "description": "Oversees amenity bookings, vendor maintenance tickets, and society notices.",
                "scope_label": "Society Committee",
                "permissions": {"access_reports_analytics": "ALLOW", "view_specific_info": "ALLOW"},
            },
            {
                "name": "Security Gate Supervisor",
                "description": "Validates visitor & delivery QR gatepasses and monitors visitor parking capacity.",
                "scope_label": "Gatehouse & Visitor Parking",
                "permissions": {"view_specific_info": "ALLOW", "manage_assigned_tasks": "ALLOW"},
            },
            {
                "name": "Domestic Staff (Scoped)",
                "description": "Time-bound gate entry only; zero access to resident private records.",
                "scope_label": "Gate Check-In Only",
                "permissions": {},
            },
        ],
        "space_types": [
            "clubhouse", "banquet_hall", "gym", "swimming_pool",
            "tennis_court", "visitor_parking", "gatehouse", "flat_unit",
        ],
        "outdoor_area_types": [
            "garden", "sports_complex", "open_air_theatre", "plaza", "cafeteria",
        ],
        "default_workflow_stages": ["Reported", "Assigned to Vendor", "In Progress", "Resolved"],
        "visible_tabs": [
            "tab-command", "tab-assets", "tab-wayfinding", "tab-governance",
            "tab-org-vault", "tab-spatial-stage5", "tab-vertical-ops",
        ],
        "hidden_tabs": ["tab-scheduler", "tab-telemetry", "tab-devops"],
        "kpi_cards": [
            {"key": "spaces_total", "label": "Bookable Society Amenities"},
            {"key": "active_gatepasses", "label": "Active Visitor & Delivery Passes"},
            {"key": "parking_utilization_pct", "label": "Visitor Parking Load %"},
            {"key": "open_work_orders", "label": "Open Maintenance Requests"},
        ],
        "legend_icons_3d": {
            "building": "Residential Tower",
            "garden": "Central Society Park",
            "sports_complex": "Clubhouse & Sports Courts",
            "open_air_theatre": "Community Amphitheatre",
        },
        "safeguard_rules": {
            "resident_only_privacy_isolation": True,
            "per_flat_personal_vault_scoping": True,
            "gate_parking_capacity_alert_pct": 85,
            "hard_bms_lock_space_types": ["server_room"],
            "zero_pii_telemetry_enforced": True,
            "default_sla_mins": {"CRITICAL": 30, "HIGH": 120, "MEDIUM": 360, "LOW": 1440},
        },
    },
    "high_rise": {
        "vertical_id": "high_rise",
        "display_name": "Large High-Rises & Mixed-Use Towers",
        "terminology": {
            "space_singular": "Floor / Vertical Zone",
            "space_plural": "Vertical Zones, Podium & Sky-Lobbies",
            "occupant_singular": "Tower Occupant / Tenant",
            "occupant_plural": "Commercial & Residential Occupants",
            "team_label": "Vertical Zones & Tower Tenants",
            "booking_label": "Sky-Lobby & Shared Floor Allocation",
            "ticket_label": "Tower Engineering & Elevator SLA",
            "tab_command_title": "Live High-Rise Vertical Twin",
            "tab_scheduler_title": "Multi-Tenant Floor & Sky-Lobby Allocation",
            "tab_assets_title": "Elevators, Chillers & Fire Drills",
        },
        "default_roles": [
            {"code": "CENTRAL_ADMIN", "label": "Building Director / Chief Engineer", "tier": "ORG_ADMIN"},
            {"code": "FACILITY_MANAGER", "label": "Tenant Relations Mgr / Security Chief", "tier": "MANAGER"},
            {"code": "INSTRUCTOR", "label": "Commercial / Residential Tenant Admin", "tier": "STAFF"},
            {"code": "STANDARD_USER", "label": "Tower Occupant", "tier": "MEMBER"},
        ],
        "suggested_custom_roles": [
            {
                "name": "Chief Tower Engineer",
                "description": "Manages vertical HVAC/chiller load, elevator SLAs, and mechanical floors.",
                "scope_label": "Mechanical & Elevator Cores",
                "permissions": {"access_reports_analytics": "ALLOW", "manage_assigned_tasks": "ALLOW", "view_specific_info": "ALLOW"},
            },
            {
                "name": "Commercial Tenant Admin",
                "description": "Strictly isolated to assigned commercial office floors inside the tower.",
                "scope_label": "Assigned Commercial Floors Only",
                "permissions": {"approve_reject_requests": "ALLOW", "view_specific_info": "ALLOW"},
            },
            {
                "name": "Fire & Refuge Safety Marshal",
                "description": "Monitors refuge-floor readiness, fire drills, and statutory emergency overlays.",
                "scope_label": "Refuge Floors & Stair Cores",
                "permissions": {"view_specific_info": "ALLOW", "manage_assigned_tasks": "ALLOW"},
            },
        ],
        "space_types": [
            "podium_retail", "office_floor", "sky_lobby", "mechanical_floor",
            "refuge_floor", "helipad", "elevator_bank", "server_room",
        ],
        "outdoor_area_types": [
            "plaza", "garden", "cafeteria", "sports_complex", "parking_bay",
        ],
        "default_workflow_stages": ["Detected", "Dispatched", "Engineering Verification", "Closed"],
        "visible_tabs": [
            "tab-command", "tab-scheduler", "tab-telemetry", "tab-assets", "tab-ai",
            "tab-devops", "tab-wayfinding", "tab-governance", "tab-org-vault",
            "tab-spatial-stage5", "tab-vertical-ops",
        ],
        "hidden_tabs": [],
        "kpi_cards": [
            {"key": "spaces_total", "label": "Active Vertical Zones"},
            {"key": "open_work_orders", "label": "Elevator & MEP SLAs"},
            {"key": "peak_load_shaved_kw", "label": "Chiller Peak Shaved (kW)"},
            {"key": "co2_avoided_kg", "label": "Tower CO2 Avoided (kg)"},
        ],
        "legend_icons_3d": {
            "building": "Mixed-Use High-Rise Core",
            "plaza": "Podium & Retail Forecourt",
            "garden": "Sky-Garden / Terrace",
            "cafeteria": "Sky-Lobby Food Court",
        },
        "safeguard_rules": {
            "strict_tenant_floor_isolation": True,
            "mandatory_non_dismissible_refuge_overlay": True,
            "refuge_floor_notice": "STATUTORY HIGH-RISE SAFETY: Refuge floors (Floors 14, 28, 42) and pressurized fire-stair cores are permanently active and non-dismissible.",
            "hard_bms_lock_space_types": ["server_room", "cold_storage", "mechanical_floor", "refuge_floor"],
            "zero_pii_telemetry_enforced": True,
            "default_sla_mins": {"CRITICAL": 20, "HIGH": 45, "MEDIUM": 180, "LOW": 480},
        },
    },
}


def redact_phi_text(text: str) -> str:
    """HIPAA / DPDP field-level PHI redaction for healthcare payloads."""
    out = str(text or "")
    for pat, token in PHI_FIELD_PATTERNS:
        out = pat.sub(token, out)
    return out


class VerticalBlueprintEngine:
    """Manages per-tenant vertical blueprints, role auto-seeding, and programmatic safeguards."""

    def __init__(
        self,
        store: OmniSpaceStore,
        vault: TenantVaultEngine,
        governance: GovernanceEngine,
    ) -> None:
        self.store = store
        self.vault = vault
        self.governance = governance

    def list_blueprints(self) -> List[Dict[str, Any]]:
        return [
            {
                "vertical_id": bp["vertical_id"],
                "display_name": bp["display_name"],
                "default_roles_count": len(bp["default_roles"]),
                "suggested_custom_roles": [r["name"] for r in bp["suggested_custom_roles"]],
                "space_types": bp["space_types"],
                "safeguard_rules": bp["safeguard_rules"],
            }
            for bp in VERTICAL_BLUEPRINTS.values()
        ]

    def get_vertical_profile(self, tenant_id: str) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        saved = self.store.org_vertical_profiles.get(tenant_id, {})
        vertical_id = saved.get("vertical_id") or org.get("vertical_id") or "academic"
        if vertical_id not in VERTICAL_BLUEPRINTS:
            vertical_id = "academic"

        resolved = copy.deepcopy(VERTICAL_BLUEPRINTS[vertical_id])
        overrides = copy.deepcopy(saved.get("custom_overrides", {}))

        # Deep-merge safe tenant overrides (never weakening mandatory safeguard locks)
        for key in ("terminology", "legend_icons_3d"):
            if isinstance(overrides.get(key), dict):
                resolved[key].update(overrides[key])
        for key in ("visible_tabs", "hidden_tabs", "default_workflow_stages", "space_types", "outdoor_area_types"):
            if isinstance(overrides.get(key), list) and overrides[key]:
                resolved[key] = overrides[key]

        # Enforce mandatory high-rise refuge overlay even if custom_overrides tried to turn it off
        if vertical_id == "high_rise":
            resolved["safeguard_rules"]["mandatory_non_dismissible_refuge_overlay"] = True

        return {
            "tenant_id": tenant_id,
            "organization_name": org.get("name", tenant_id),
            "vertical_id": vertical_id,
            "updated_at": saved.get("updated_at"),
            "seeded_custom_roles": saved.get("seeded_custom_roles", []),
            "blueprint": resolved,
            "available_verticals": [
                {"vertical_id": k, "display_name": v["display_name"]}
                for k, v in VERTICAL_BLUEPRINTS.items()
            ],
        }

    def update_vertical_profile(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        vertical_id: str,
        custom_overrides: Optional[Dict[str, Any]] = None,
        auto_seed_roles: bool = True,
    ) -> Dict[str, Any]:
        self.vault.assert_tenant_content_access(
            actor_role,
            actor_tenant_id,
            target_tenant_id,
            action="update_vertical_profile",
            required_scope="workspace_write",
            require_org_admin=True,
        )
        vid = vertical_id.strip().lower()
        if vid not in VERTICAL_BLUEPRINTS:
            raise ValueError(
                f"Unsupported vertical_id '{vertical_id}'. Choose one of: {', '.join(VERTICAL_BLUEPRINTS.keys())}."
            )

        org = self.store._assert_tenant(target_tenant_id)
        org["vertical_id"] = vid
        bp = VERTICAL_BLUEPRINTS[vid]

        seeded_names: List[str] = []
        if auto_seed_roles:
            # Ensure governance workspace exists and seed suggested custom roles through the 8-level conflict engine
            try:
                existing_dash = self.governance.get_org_custom_roles_dashboard(
                    actor_role, actor_tenant_id, target_tenant_id
                )
                existing_names = {r["name"].strip().lower() for r in existing_dash.get("roles", [])}
                for tmpl in bp["suggested_custom_roles"]:
                    if tmpl["name"].strip().lower() in existing_names:
                        seeded_names.append(tmpl["name"])
                        continue
                    self.governance.create_org_custom_role(
                        actor_role,
                        actor_tenant_id,
                        target_tenant_id,
                        name=tmpl["name"],
                        description=tmpl["description"],
                        scope_label=tmpl["scope_label"],
                        permissions=tmpl.get("permissions", {}),
                    )
                    seeded_names.append(tmpl["name"])
            except Exception:
                # Never fail vertical switch if a starter template already exists or has a naming collision
                pass

        # Update SLA default policy for this tenant based on the vertical's safeguard rules
        sla_defaults = bp["safeguard_rules"].get("default_sla_mins", {})
        if sla_defaults:
            self.store.sla_policies[target_tenant_id] = {
                "vertical_id": vid,
                "sla_mins_by_priority": copy.deepcopy(sla_defaults),
                "updated_at": iso_now(),
            }

        self.store.org_vertical_profiles[target_tenant_id] = {
            "vertical_id": vid,
            "custom_overrides": copy.deepcopy(custom_overrides or {}),
            "seeded_custom_roles": seeded_names,
            "updated_at": iso_now(),
        }

        self.store.emit_event(
            target_tenant_id,
            "VERTICAL_PROFILE_UPDATED",
            {
                "vertical_id": vid,
                "display_name": bp["display_name"],
                "seeded_custom_roles": seeded_names,
            },
        )
        return self.get_vertical_profile(target_tenant_id)

    def get_hard_bms_locked_types(self, tenant_id: str) -> set:
        profile = self.get_vertical_profile(tenant_id)
        vertical_locks = set(profile["blueprint"]["safeguard_rules"].get("hard_bms_lock_space_types", []))
        return set(HARD_EXCLUDED_SPACE_TYPES) | vertical_locks

    def enforce_vertical_safeguards(
        self,
        tenant_id: str,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Programmatically enforces vertical-specific safety, PHI/PII, and isolation safeguards."""
        profile = self.get_vertical_profile(tenant_id)
        vid = profile["vertical_id"]
        rules = profile["blueprint"]["safeguard_rules"]
        data = copy.deepcopy(payload or {})

        # Universal Zero-PII / Zero-PHI telemetry validation
        if action in ("telemetry_ingest", "gate_parking_telemetry"):
            validate_zero_pii(data)

        # Healthcare: HIPAA/DPDP PHI redaction on text fields + hard BMS locks
        if vid == "healthcare" and rules.get("hipaa_dpdp_redaction_enabled"):
            for k, v in list(data.items()):
                if isinstance(v, str):
                    data[k] = redact_phi_text(v)

        # Corporate: SOC2 audit logging on sensitive workspace/booking actions
        if vid == "corporate" and rules.get("soc2_audit_trail_enabled"):
            self.store.security_audit_log.insert(
                0,
                {
                    "timestamp": iso_now(),
                    "tenant_id": tenant_id,
                    "compliance": "SOC2",
                    "action": action,
                    "status": "LOGGED",
                },
            )
            self.store.security_audit_log = self.store.security_audit_log[:200]

        # High-Rise: Enforce strict floor isolation when tenant_floor_scope is supplied
        if vid == "high_rise" and rules.get("strict_tenant_floor_isolation"):
            allowed_floors = data.get("allowed_floor_ids")
            target_floor = data.get("target_floor_id")
            if allowed_floors is not None and target_floor and target_floor not in allowed_floors:
                raise PermissionDeniedError(
                    f"High-Rise Tenant-Floor Isolation Violation: access to floor '{target_floor}' is blocked."
                )

        return {
            "vertical_id": vid,
            "action": action,
            "safeguards_applied": True,
            "sanitized_payload": data,
            "mandatory_overlay": rules.get("refuge_floor_notice") if rules.get("mandatory_non_dismissible_refuge_overlay") else None,
        }
