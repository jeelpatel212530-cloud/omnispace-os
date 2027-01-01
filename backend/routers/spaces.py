"""Spaces, Campus Hierarchy, Scheduling, BMS, Governance, Vault, Storage, Spatial AI & Vertical Blueprints APIRouter (Step 5)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import Field

from backend import archive, extra_rights, institution_parts
from backend.amenities import PLACE_DETAILS, is_place, kinds_shown, shown
from backend.core import PermissionDeniedError, campus_timezone, campus_timezone_name, class_title, event_shown, parse_campus_time, repair_shown, utc_now
from backend.deps import (
    OPS_ROLES,
    ORG_ADMIN_ROLES,
    PLATFORM_ROLES,
    STAFF_ROLES,
    _authorize,
    _current_session,
    _handle_err,
    _require_role,
    _resolve_actor,
    _session_email,
    asset_wo_engine,
    attendance,
    bms_engine,
    branches,
    building_plans,
    cloud_backups,
    copilot_agent,
    day_plan,
    days_off,
    festive,
    etl_engine,
    governance_engine,
    grid_engine,
    hierarchy_engine,
    org_workspace_engine,
    people,
    persistence,
    phase6_engine,
    rbac,
    require_mutation_auth,
    scheduler_engine,
    spatial_ai_engine,
    storage_engine,
    store,
    subject_colours,
    teachers,
    tenant_vault,
    triage_engine,
    vertical_engine,
    voice_engine,
    wifi_snmp_collector,
    may_see_event,
)
from backend.engines import STATUTORY_EMERGENCY_DISCLAIMER, VALID_OPERATIONAL_MODES, AdapterRegistry
from backend.routers.auth import _institution_admin
from backend.routers.body import Body, FileText, LongText

router = APIRouter(dependencies=[Depends(require_mutation_auth)])


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class ZoneCascadeReq(Body):
    tenant_id: str
    role: str
    status: str


class OrgSettingsReq(Body):
    tenant_id: str
    deployment_tier: Optional[str] = None
    wifi_polling_enabled: Optional[bool] = None
    ai_copilot_mode: Optional[Literal["LOCAL_BUILT_IN", "LOCAL_LLM", "GEMINI_FREE_API", "OPENAI_API", "ANTHROPIC_API", "COPILOT_DISABLED"]] = None
    ai_stand_in: Optional[Literal["NOBODY", "LOCAL_LLM", "GEMINI_FREE_API", "OPENAI_API", "ANTHROPIC_API"]] = None  # answers when the chosen one does not
    ai_calls_per_day: Optional[int] = Field(None, ge=0, le=100_000)  # to services outside


class GridSpaceReq(Body):
    tenant_id: str
    role: str
    code: str
    name: str
    type: str = "classroom"
    capacity: int = 60
    x: int = 30
    y: int = 30
    w: int = 160
    h: int = 120
    has_projector: bool = True
    exam_grade: bool = False


class ETLReq(Body):
    tenant_id: str
    csv_text: FileText
    first_day: Optional[str] = None  # YYYY-MM-DD
    last_day: Optional[str] = None
    apply: bool = False  # false: only show what would happen


class ScheduleBookReq(Body):
    tenant_id: str
    role: str
    course_code: str
    min_capacity: int
    priority_weight: int = 50
    buffer_mins: int = 10
    require_projector: bool = False
    require_exam_grade: bool = False
    preferred_space_id: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    title: Optional[str] = None
    although_in_use: bool = False  # also when somebody is in the room now without a booking


class AskForRoomReq(Body):
    tenant_id: str
    role: str = ""
    space_id: str
    start_time: Optional[str] = None
    end_time: Optional[str] = None


class BuildingModeReq(Body):
    tenant_id: str
    operational_mode: str


class WorkOrderReq(Body):
    tenant_id: str
    role: str
    space_id: str
    description: str
    asset_id: Optional[str] = None
    priority: str = "MEDIUM"


class FaultReportReq(Body):
    tenant_id: str
    space_id: str
    description: str
    urgent: bool = False


class BMSUnlockReq(Body):
    tenant_id: str
    role: str
    pilot_ref: str  # who checked the rooms, and when


class BMSLockReq(Body):
    tenant_id: str
    role: str = ""


class BMSDeviceReq(Body):
    tenant_id: str
    device_id: str = ""  # empty: the room has none


class MigrationReq(Body):
    tenant_id: str
    role: str
    target_tier: str = "BYOC"


class PilotSpotCheckReq(Body):
    tenant_id: str
    role: str
    space_id: str
    manual_spot_check_empty: bool
    wasted_hours_recovered: float = 1.5


class PlatformAdminCreateReq(Body):
    role: str = "MASTER_OWNER"
    display_name: str
    admin_type: str = "PLATFORM_ADMIN"
    org_id: str = "horizon-univ"
    deployment_scope: str = "Platform Infrastructure"
    email: str = ""
    phone: str = ""
    share_email_with_owner: bool = False
    share_contact_with_owner: bool = False


class PlatformAdminStatusReq(Body):
    role: str = "MASTER_OWNER"
    status: str


class PlatformAdminPrivacyReq(Body):
    role: str = "PLATFORM_ADMIN"
    share_email_with_owner: Optional[bool] = None
    share_contact_with_owner: Optional[bool] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    residential_address: Optional[str] = None


class ServiceProviderTeamReq(Body):
    role: str = "MASTER_OWNER"
    display_name: str
    title: str = "Authorised Service Provider Specialist"


class OrgWorkspaceUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    workspace_name: Optional[str] = None
    internal_notes: Optional[str] = None


class OrgMemberCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    display_name: str
    email: str
    member_role: str = "INSTRUCTOR"
    department: str = "General"
    custom_permissions: Optional[List[str]] = None


class OrgMemberUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    member_role: Optional[str] = None
    permissions: Optional[List[str]] = None
    department: Optional[str] = None
    in_charge: Optional[str] = None  # the address of somebody; "" for the admins


class BadgeLogoUpdateReq(Body):
    role: str = "MASTER_OWNER"
    logo_url: FileText
    emblem_name: Optional[str] = None


class MasterAdminCreateReq(Body):
    role: str = "MASTER_OWNER"
    display_name: str
    email: str = ""
    title: str = "Chosen Master Admin — Service Provider Team"


class MasterAdminStatusReq(Body):
    role: str = "MASTER_OWNER"
    status: str


class CustomRoleCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    description: str = ""
    scope_label: str = "Assigned Scope Only"
    parent_role_id: Optional[str] = None
    permissions: Dict[str, Any] = {}


class CustomRoleUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: Optional[str] = None
    description: Optional[str] = None
    scope_label: Optional[str] = None
    parent_role_id: Optional[str] = None
    permissions: Optional[Dict[str, Any]] = None
    status: Optional[str] = None
    in_charge: Optional[str] = None  # the address of somebody; "" for the admins
    seen: Optional[str] = None  # updated_at of the role when the form was opened


class CustomRoleDuplicateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    new_name: Optional[str] = None


class CustomRoleStatusReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    status: str


class MemberCustomRolesAssignReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    custom_role_ids: List[str] = []
    individual_permissions: Optional[Dict[str, Any]] = None


class RolePeopleReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    member_ids: List[str] = Field(default_factory=list, max_length=5000)


class InChargeReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    member_ids: List[str] = Field(min_length=1, max_length=5000)
    in_charge: str  # the address of somebody; "" for the admins


class MultiRolePolicyReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    allow_multiple_custom_roles: bool = True


class OrgSecurityRestrictionsReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    restricted_permissions: List[str] = []


class OrgProvisionReq(Body):
    name: str
    deployment_tier: str = "BYOC"
    preferred_cloud: str = "AWS"
    tenant_id: Optional[str] = None
    campus_name: Optional[str] = None
    admin_email: Optional[str] = None


class CMEKConfigReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    kms_provider: str = "AWS_KMS"
    kms_key_uri: str


class StorageConnectionCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    provider: str = "AWS"
    storage_scope: str = "ORG_CLOUD"
    bucket_or_container: str = ""
    region: str = ""
    endpoint_url: str = ""
    storage_account: str = ""
    project_id: str = ""
    auth_mode: str = ""
    credentials: Optional[Dict[str, Any]] = None
    dedicated_db_dsn: str = ""
    set_primary: bool = False


class PersonalVaultItemReq(Body):
    tenant_id: str
    role: str = "STANDARD_USER"
    owner_id: str
    requester_id: str
    title: str
    content: LongText
    category: str = "NOTE"
    storage_connection_id: Optional[str] = None


class WorkflowSchemaUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    stages: Optional[List[str]] = None
    priorities: Optional[List[str]] = None
    item_types: Optional[List[str]] = None
    custom_fields: Optional[List[Dict[str, Any]]] = None


class ReadingMaterialCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    title: str
    summary: str = ""
    category: str = "READING"
    discipline: str = "General"
    resource_url: str = ""
    storage_target: str = "ORG_CLOUD"
    tags: List[str] = []
    uploaded_by: str = "Org Admin"


class OrgTaskCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    title: str
    description: str = ""
    item_type: str = "TASK"
    stage: Optional[str] = None
    priority: str = "MEDIUM"
    assignee: str = "Unassigned"
    due_date: str = ""
    linked_material_ids: List[str] = []
    custom_values: Dict[str, Any] = {}
    checklist: List[Dict[str, Any]] = []
    created_by: str = "Org Admin"


class OrgTaskUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    stage: Optional[str] = None
    priority: Optional[str] = None
    assignee: Optional[str] = None
    custom_values: Optional[Dict[str, Any]] = None
    submission: Optional[Dict[str, Any]] = None


class OrgProfileUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    display_name: Optional[str] = None
    tagline: Optional[str] = None
    about_summary: Optional[str] = None
    website_url: Optional[str] = None
    whatsapp_links: Optional[List[Dict[str, str]]] = None
    social_links: Optional[Dict[str, Any]] = None


class DisciplineCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    code: str
    head_title: str = "Head of Discipline"
    color: str = "#38BDF8"
    building_ids: List[str] = []


class CoECreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    discipline_id: Optional[str] = None
    building_id: Optional[str] = None
    focus_areas: List[str] = []
    capacity: int = 40


class CampusAreaCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    area_type: str = "garden"
    capacity: int = 100
    operating_hours: str = "06:00 - 21:00"
    outdoor: Optional[bool] = None
    discipline_id: Optional[str] = None
    coe_id: Optional[str] = None
    coords_3d: Optional[Dict[str, float]] = None


class BuildingCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    floors_count: int = 2
    discipline_id: Optional[str] = None
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    entrance_landmark: Optional[str] = None
    accessibility_notes: Optional[str] = None
    department: Optional[str] = None  # whose building it is
    kind: Optional[str] = Field(None, max_length=40)  # what it is, of the list in backend/amenities.py; a building when it is left out
    kind_name: Optional[str] = Field(None, max_length=60)  # the own word for "other"
    holds: Optional[int] = None  # people, seats, beds or parking places
    opens: Optional[str] = Field(None, max_length=5)  # "08:30"
    closes: Optional[str] = Field(None, max_length=5)  # at or before `opens`: on the next day
    open_days: Optional[List[int]] = Field(None, max_length=7)  # 0 is Monday; null is every day
    units: int = 0  # courts, fields, halls or rooms to add at once
    from_area: Optional[str] = Field(None, max_length=80)  # an outdoor area from before that becomes this place


class BuildingEditReq(Body):
    """Only what is sent changes; null makes a detail unknown."""

    tenant_id: str
    name: Optional[str] = None
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    entrance_landmark: Optional[str] = None
    accessibility_notes: Optional[str] = None
    department: Optional[str] = None  # whose building it is
    kind: Optional[str] = Field(None, max_length=40)  # what it is, of the list in backend/amenities.py; a building when it is left out
    kind_name: Optional[str] = Field(None, max_length=60)  # the own word for "other"
    holds: Optional[int] = None  # people, seats, beds or parking places
    opens: Optional[str] = Field(None, max_length=5)  # "08:30"
    closes: Optional[str] = Field(None, max_length=5)  # at or before `opens`: on the next day
    open_days: Optional[List[int]] = Field(None, max_length=7)  # 0 is Monday; null is every day
    labels: Optional[List[str]] = Field(None, max_length=40)  # its own tags, backend/own_tags.py


class UnitEditReq(Body):
    """Only what is sent changes."""

    tenant_id: str
    code: Optional[str] = None
    name: Optional[str] = None
    capacity: Optional[int] = None
    space_type: Optional[str] = None
    building_id: Optional[str] = None
    floor_number: Optional[int] = None
    equipment: Optional[List[str]] = Field(default=None, max_length=20)  # keys of core.EQUIPMENT
    step_free: Optional[bool] = None
    exam_grade: Optional[bool] = None
    department: Optional[str] = Field(default=None, max_length=80)
    labels: Optional[List[str]] = Field(default=None, max_length=40)  # its own tags, not its equipment


class ArchitecturalUnitCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    building_id: str
    floor_number: int = 1
    code: str
    name: str
    unit_category: str = "ROOM"
    space_type: str = "classroom"
    wing: str = "NORTH"
    capacity: int = 40
    width_m: Optional[float] = None
    depth_m: Optional[float] = None
    bms_exclusion_zone: bool = False
    notes: str = ""


class SpatialPromptReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    prompt: LongText
    auto_publish: bool = False


class BlueprintExtractReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    filename: str = "campus-blueprint.png"
    blueprint_notes: LongText = ""
    blueprint_base64: FileText = ""
    auto_publish: bool = False
    picture_outside: bool = False  # this one picture may go to the AI service that the admin chose


class SpatialPublishReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    layout: Dict[str, Any]
    source_type: str = "BLUEPRINT_2D"
    source_prompt: LongText = ""
    blueprint_fingerprint: str = ""
    repeat_mode: str = "upsert"


class Tier3SpatialConfigReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    training_opt_in: Optional[bool] = None
    local_llm_url: Optional[str] = None
    local_llm_model: Optional[str] = None


class VerticalProfileUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    vertical_id: Optional[str] = None
    terminology_overrides: Optional[Dict[str, str]] = None
    visible_tabs_override: Optional[List[str]] = None
    hidden_tabs_override: Optional[List[str]] = None
    kpi_cards_override: Optional[List[Dict[str, Any]]] = None
    safeguard_overrides: Optional[Dict[str, Any]] = None
    auto_seed_custom_roles: bool = True


# ------------------------------------------------------------------
# Unified State Snapshot & Phase 1-6 Space / Ops Endpoints
# ------------------------------------------------------------------
def _classes_for(tenant_id: str, viewer_role: str, start: datetime, end: datetime, request: Optional[Request]) -> List[Dict[str, Any]]:
    """
    Part of the timetable. Students do not see the email address of whoever made a booking, except their own. Visitors from another
    branch of the organisation see the classes, but no name of a person.
    """
    me, visiting = _session_email(request), bool(request and (_current_session(request) or {}).get("visiting"))
    classes = store.classes_between(tenant_id, start, end)
    subject_colours.show(tenant_id, classes)
    if not visiting:
        teachers.show(tenant_id, classes, viewer_role, me)
    for ev in classes:
        if visiting:
            ev["teachers"] = []
        ev["title"] = class_title(ev)
        if viewer_role not in STAFF_ROLES and ev["title"] == "Booked":
            ev["course_or_dept_code"] = "Booked"
        ev["created_by"] = ev.get("created_by") if viewer_role in STAFF_ROLES or me and ev.get("created_by") == me else None
    return classes


@router.get("/api/v1/state")
def get_state(tenant_id: str = Query("horizon-univ"), classes: bool = Query(True), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    """All that the pages need. `classes=false` leaves out the timetable of two weeks: in a large college that is most of it, and our pages ask for the days they show."""
    try:
        _, viewer_role = _authorize(request, tenant_id)
        org = store._assert_tenant(tenant_id)
        signed_in = request is not None and _current_session(request) is not None
        sees_all_orgs = not signed_in or viewer_role in PLATFORM_ROLES
        sees_ops_data = viewer_role in OPS_ROLES
        here = utc_now().astimezone(campus_timezone(org))
        return {
            "persistence": persistence.status(),
            "ai_copilot": copilot_agent.status(org),
            "organizations": ([{**o, "your_access": governance_engine.access_status(o["tenant_id"], viewer_role)} if signed_in else o for o in store.organizations.values()] if sees_all_orgs else [org]),
            "active_org": org,
            "timezone": campus_timezone_name(org),
            "parts_off": institution_parts.off(org),
            "closed_tabs": institution_parts.closed_tabs(org),
            "branch": branches.for_the_page(tenant_id, _current_session(request) if signed_in else None, viewer_role),
            "adapters": AdapterRegistry.describe_tier(
                org["deployment_tier"], org["ai_copilot_mode"], org["wifi_polling_enabled"]
            ),
            "buildings": [
                {**known, **({"place": shown(known, here)} if is_place(known) else {})}
                for known in map(store.enrich_building, store.list_by_tenant(store.buildings, tenant_id))
            ],
            "building_transit_matrix": [t for t in store.building_transit_matrix if t["tenant_id"] == tenant_id],
            "floors": store.list_by_tenant(store.floors, tenant_id),
            "zones": store.list_by_tenant(store.zones, tenant_id),
            "spaces": store.get_enriched_spaces(tenant_id),
            # From yesterday to two weeks from now. Any other days: /api/v1/scheduler/classes
            "schedules": _classes_for(tenant_id, viewer_role, utc_now() - timedelta(days=1), utc_now() + timedelta(days=14), request) if classes else [],
            "assets": store.list_by_tenant(store.assets, tenant_id),
            "work_orders": [repair_shown(w) for w in store.list_by_tenant(store.work_orders, tenant_id)],
            "predictive_alerts": asset_wo_engine.alerts(tenant_id),
            "override_events": [o for o in store.override_events if o["tenant_id"] == tenant_id][:12],
            "overflow_pool": [p for p in store.overflow_pool if p["tenant_id"] == tenant_id],
            "guest_tokens": store.list_by_tenant(store.guest_tokens, tenant_id) if sees_ops_data else [],
            "events": [event_shown(e) for e in store.event_feed if e["tenant_id"] == tenant_id and may_see_event(viewer_role, e["event_type"])][:20],
            "attendance": attendance.is_on(tenant_id),
            "my_rights": extra_rights.current_rights(),  # what differs from the basic role, for the screens
            "room_wishes": store.wishes_for(tenant_id, _session_email(request)),
            "class_notices": store.class_notices(tenant_id, _session_email(request)),
            "voice_config": voice_engine.get_config(tenant_id, mask_secrets=True),
            "voice_audit": [v for v in store.voice_audit_log if v["tenant_id"] == tenant_id][:12] if sees_ops_data else [],
        }
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/organization/settings")
def update_org_settings(req: OrgSettingsReq, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, req.tenant_id, ORG_ADMIN_ROLES)
        org = store._assert_tenant(req.tenant_id)
        after = {**org, "deployment_tier": req.deployment_tier or org["deployment_tier"]}
        for choice in (req.ai_copilot_mode, req.ai_stand_in):
            copilot_agent.models.check_choice(after, choice or "")
        if req.deployment_tier:
            org["deployment_tier"] = req.deployment_tier.upper()
        if req.wifi_polling_enabled is not None:
            org["wifi_polling_enabled"] = req.wifi_polling_enabled
        if req.ai_copilot_mode:
            org["ai_copilot_mode"] = req.ai_copilot_mode
        if req.ai_stand_in:
            org["ai_stand_in"] = req.ai_stand_in
        if req.ai_calls_per_day is not None:
            org["ai_calls_per_day"] = req.ai_calls_per_day
        store.emit_event(req.tenant_id, "ORG_SETTINGS_UPDATED", {
            "tier": org["deployment_tier"],
            "wifi": org["wifi_polling_enabled"],
            "ai_mode": org["ai_copilot_mode"],
        })
        return {
            "organization": org,
            "adapters": AdapterRegistry.describe_tier(
                org["deployment_tier"], org["ai_copilot_mode"], org["wifi_polling_enabled"]
            ),
        }
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/organization/{target_tenant_id}/language-models")
def language_models_used(target_tenant_id: str, request: Request, days: int = Query(30, ge=1, le=365)) -> Dict[str, Any]:
    """How often each language model was asked, how long it took and what it cost. Never what was asked."""
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return copilot_agent.models.used(target_tenant_id, days)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/hierarchy/zones/{zone_id}/status")
def cascade_zone(zone_id: str, req: ZoneCascadeReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return hierarchy_engine.set_zone_status(tenant_id, role, zone_id, req.status)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/hierarchy/buildings/{building_id}/status")
def close_or_open_building(building_id: str, req: ZoneCascadeReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return hierarchy_engine.set_building_status(tenant_id, role, building_id, req.status)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/grid-builder/spaces")
def publish_grid_space(req: GridSpaceReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return grid_engine.add_grid_space(
            tenant_id, role, req.code, req.name, req.type,
            req.capacity, req.x, req.y, req.w, req.h, req.has_projector, req.exam_grade,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/etl/sanitize-csv")
def run_sanitized_etl(req: ETLReq, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, req.tenant_id, OPS_ROLES)
        return etl_engine.sanitize_csv(
            req.tenant_id, req.csv_text, req.first_day, req.last_day, req.apply, created_by=_session_email(request),
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/scheduler/book")
def book_schedule(req: ScheduleBookReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return scheduler_engine.book_with_preemption(
            tenant_id, role, req.course_code, req.min_capacity,
            req.priority_weight, req.buffer_mins, req.require_projector,
            req.require_exam_grade, req.preferred_space_id,
            start_time=req.start_time, end_time=req.end_time, title=req.title, created_by=_session_email(request),
            although_in_use=req.although_in_use,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/scheduler/ask-for-room")
def ask_for_room(req: AskForRoomReq, request: Request) -> Dict[str, Any]:
    """Tell the colleague who is using this room without a booking that somebody else would like it. They are not told who."""
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return scheduler_engine.ask_for_room(tenant_id, role, req.space_id, req.start_time, req.end_time, _session_email(request))
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/scheduler/free-rooms")
def find_free_rooms(
    request: Request,
    tenant_id: str = Query(...),
    start_time: Optional[str] = Query(None),
    end_time: Optional[str] = Query(None),
    min_capacity: int = Query(1),
    building_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    try:
        _authorize(request, tenant_id)
        return {"rooms": scheduler_engine.free_rooms(tenant_id, start_time, end_time, min_capacity, building_id)}
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/scheduler/classes")
def get_classes(
    request: Request, tenant_id: str = Query(...), start_time: str = Query(...), end_time: str = Query(...),
    space_id: Optional[str] = Query(None), mine: bool = Query(False),
) -> Dict[str, Any]:
    """The timetable between two times, for one room or all, or only what the caller booked. At most 100 days at once."""
    try:
        _, role = _authorize(request, tenant_id)
        org = store._assert_tenant(tenant_id)
        start, end = parse_campus_time(start_time, org), parse_campus_time(end_time, org)
        if not timedelta(0) < end - start <= timedelta(days=100):
            raise ValueError("Choose an end after the start, and at most 100 days.")
        me = _session_email(request)
        return {"classes": [
            ev for ev in _classes_for(tenant_id, role, start, end, request)
            if space_id in (None, ev["space_id"]) and (not mine or ev.get("created_by") == me)
        ]}
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/scheduler/events/{event_id}")
def cancel_booking(event_id: str, request: Request, tenant_id: str = Query(...)) -> Dict[str, Any]:
    try:
        _, role = _authorize(request, tenant_id)
        return scheduler_engine.cancel(tenant_id, role, event_id, _session_email(request))
    except Exception as exc:
        _handle_err(exc)


class DayOffReq(Body):
    tenant_id: str = "horizon-univ"
    role: str = ""
    first_day: str
    last_day: str = ""
    name: str


@router.post("/api/v1/scheduler/days-off")
def add_days_off(req: DayOffReq, request: Request) -> Dict[str, Any]:
    """A holiday or a vacation: the weekly timetable makes a pause."""
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return days_off.add(tenant_id, role, req.first_day, req.last_day, req.name)
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/scheduler/days-off/{day_id}")
def remove_days_off(day_id: str, request: Request, tenant_id: str = Query(...)) -> Dict[str, Any]:
    try:
        _, role = _authorize(request, tenant_id)
        done = days_off.remove(tenant_id, role, day_id)
        festive.forget_entry(tenant_id, day_id)  # an animation that followed it
        return done
    except Exception as exc:
        _handle_err(exc)


class ShiftReq(Body):
    name: str = Field(max_length=80)
    start: str = Field(max_length=20)
    end: str = Field(max_length=20)


class BreakReq(ShiftReq):
    shift: str = Field("", max_length=80)


class DayPlanReq(Body):
    tenant_id: str
    role: str = ""
    shifts: List[ShiftReq] = Field(default_factory=list, max_length=50)
    breaks: List[BreakReq] = Field(default_factory=list, max_length=100)


@router.put("/api/v1/scheduler/day-plan")
def save_day_plan(req: DayPlanReq, request: Request) -> Dict[str, Any]:
    """The shifts and the breaks of a day. Everybody reads them in the organization record; `run_into` are classes during a break."""
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return day_plan.save(tenant_id, role, [s.model_dump() for s in req.shifts], [b.model_dump() for b in req.breaks])
    except Exception as exc:
        _handle_err(exc)


class ColourReq(Body):
    tenant_id: str
    role: str = ""
    course: str = Field(max_length=200)
    colour: int


@router.get("/api/v1/scheduler/subjects")
def get_subjects(request: Request, tenant_id: str = Query(...), course: str = Query("", max_length=200)) -> Dict[str, Any]:
    """The classes of students that have a timetable, and for one subject its colour and the ones that are taken."""
    try:
        _authorize(request, tenant_id)
        store._assert_tenant(tenant_id)
        return subject_colours.overview(tenant_id, course)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/scheduler/subjects/colour")
def choose_subject_colour(req: ColourReq, request: Request) -> Dict[str, Any]:
    """Another colour for a subject. Refused if a subject of the same classes has it."""
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return subject_colours.choose(tenant_id, role, req.course, req.colour)
    except Exception as exc:
        _handle_err(exc)


class ShortNamesReq(Body):
    tenant_id: str
    role: str = ""
    key: str = Field(max_length=120)
    short: Dict[str, str] = Field(max_length=500)


@router.get("/api/v1/scheduler/teachers")
def same_names(request: Request, tenant_id: str = Query(...)) -> Dict[str, Any]:
    """Names in the timetable that may belong to two teachers, for the admin and whoever looks after the timetable."""
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        return teachers.overview(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/scheduler/teachers")
def give_short_names(req: ShortNamesReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return teachers.save(tenant_id, role, req.key, req.short)
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/buildings/{building_id}/mode")
def set_building_mode(building_id: str, req: BuildingModeReq, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, req.tenant_id, OPS_ROLES)
        if req.operational_mode not in VALID_OPERATIONAL_MODES:
            raise ValueError(
                f"Invalid operational_mode '{req.operational_mode}'. "
                f"Must be one of: {', '.join(VALID_OPERATIONAL_MODES)}."
            )
        bldg = store.get_by_tenant(store.buildings, req.tenant_id, building_id)
        bldg["operational_mode"] = req.operational_mode
        store.emit_event(req.tenant_id, "BUILDING_MODE_CHANGED", {"building": bldg["name"], "mode": req.operational_mode})
        return bldg
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/buildings/empty-rooms")
def set_empty_rooms(req: BuildingModeReq, request: Request) -> Dict[str, Any]:
    """What happens to booked rooms that stay empty: in all buildings, and in those that are added later."""
    try:
        _authorize(request, req.tenant_id, OPS_ROLES)
        if req.operational_mode not in VALID_OPERATIONAL_MODES:
            raise ValueError(f"Choose one of: {', '.join(VALID_OPERATIONAL_MODES)}.")
        store._assert_tenant(req.tenant_id)["empty_rooms"] = req.operational_mode
        buildings = [b for b in store.buildings.values() if b["tenant_id"] == req.tenant_id]
        for building in buildings:
            building["operational_mode"] = req.operational_mode
        store.emit_event(req.tenant_id, "BUILDING_MODE_CHANGED", {"building": "All buildings", "mode": req.operational_mode})
        return {"operational_mode": req.operational_mode, "buildings": len(buildings)}
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/buildings/{building_id}/wayfinding")
def get_building_wayfinding(
    building_id: str, tenant_id: str = Query("horizon-univ"), request: Request = None  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize(request, tenant_id)
        return store.get_building_wayfinding(tenant_id, building_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/buildings/{building_id}/model")
def get_building_model(building_id: str, tenant_id: str = Query("horizon-univ"), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    """The published plan of a building, flat and in 3D, for everybody of the institution."""
    try:
        _authorize(request, tenant_id)
        return building_plans.ways.model(tenant_id, building_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/way")
def get_way(
    to: str = Query(max_length=80), start: str = Query("", max_length=80), step_free: bool = Query(False),
    tenant_id: str = Query("horizon-univ"), request: Request = None,  # type: ignore[assignment]
) -> Dict[str, Any]:
    """From an entrance or a room to a room: steps in words and lines on the plan. Nothing about it is written down."""
    try:
        _authorize(request, tenant_id)
        return building_plans.ways.way(tenant_id, to, start, step_free)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/spaces/{space_id}/navigation")
def get_space_navigation(
    space_id: str, tenant_id: str = Query("horizon-univ"), request: Request = None  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize(request, tenant_id)
        return store.get_space_navigation(tenant_id, space_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/assets/runtime-tick")
def trigger_runtime_tick(
    tenant_id: str = Query("horizon-univ"), hours: float = Query(25.0), request: Request = None  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        return asset_wo_engine.run_runtime_tick(tenant_id, hours)
    except Exception as exc:
        _handle_err(exc)


class AssetReq(Body):
    tenant_id: str
    role: str
    space_id: str
    name: str
    category: str = "AV_PROJECTOR"
    service_every_hours: float
    used_hours: float = 0.0


@router.post("/api/v1/assets")
def add_asset(req: AssetReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return asset_wo_engine.add_asset(tenant_id, role, req.space_id, req.name, req.category, req.service_every_hours, req.used_hours)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/assets/{asset_id}/serviced")
def asset_serviced(asset_id: str, request: Request, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, tenant_id, role)
        return asset_wo_engine.asset_serviced(tenant_id, role, asset_id)
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/assets/{asset_id}")
def delete_asset(asset_id: str, request: Request, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, tenant_id, role)
        return asset_wo_engine.delete_asset(tenant_id, role, asset_id)
    except Exception as exc:
        _handle_err(exc)


class WalkTimesReq(Body):
    tenant_id: str
    role: str
    minutes: Dict[str, Optional[int]]


@router.put("/api/v1/buildings/{building_id}/walking-times")
def set_walk_times(building_id: str, req: WalkTimesReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return {"walking_times": scheduler_engine.set_walk_times(tenant_id, role, building_id, req.minutes)}
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/work-orders")
def create_wo(req: WorkOrderReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return asset_wo_engine.create_work_order(
            tenant_id, role, req.space_id, req.description, req.asset_id, priority=req.priority,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/work-orders/report")
def report_fault(req: FaultReportReq, request: Request) -> Dict[str, Any]:
    """Any member can report a fault. The room stays as it is until staff act on it."""
    try:
        _, role = _authorize(request, req.tenant_id)
        wo = asset_wo_engine.create_work_order(
            req.tenant_id, role, req.space_id, req.description, source="MEMBER_REPORT",
            priority="HIGH" if req.urgent else "MEDIUM", closes_room=False,
        )
        return {k: wo[k] for k in ("ticket_id", "status", "sla_due_at")}
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/work-orders/{ticket_id}/resolve")
def resolve_wo(ticket_id: str, request: Request, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, tenant_id, role)
        return asset_wo_engine.resolve_work_order(tenant_id, role, ticket_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/bms/evaluate")
def eval_bms(tenant_id: str = Query("horizon-univ"), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        return bms_engine.evaluate_savings(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/bms/unlock")
def unlock_bms(req: BMSUnlockReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return bms_engine.unlock_automation(tenant_id, role, req.pilot_ref)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/bms/lock")
def lock_bms(req: BMSLockReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return bms_engine.lock_automation(tenant_id, role)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/bms/spaces/{space_id}/device")
def set_bms_device(space_id: str, req: BMSDeviceReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _authorize(request, req.tenant_id)
        return bms_engine.set_device(tenant_id, role, space_id, req.device_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/bms/spaces/{space_id}/throttle")
def throttle_bms(space_id: str, request: Request, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, tenant_id, role)
        return bms_engine.throttle_space(tenant_id, role, space_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/triage/disclaimer")
def triage_disclaimer() -> Dict[str, str]:
    return {"statutory_disclaimer": STATUTORY_EMERGENCY_DISCLAIMER}


@router.get("/api/v1/triage/overlay")
def triage_overlay(
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    acknowledged: bool = Query(False),
) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, tenant_id, role)
        return triage_engine.get_overlay(tenant_id, role, acknowledged)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/migration/snapshot")
def migration_snapshot(req: MigrationReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        rbac.check(role, "manage_pilot")
        document, move_key = tenant_vault.export_move_file(role, tenant_id)
        return {
            "snapshot_id": document["backup_id"],
            "target_tier": req.target_tier,
            "file": document,
            "move_key": move_key,
            "summary": {
                "rooms": len(store.list_by_tenant(store.spaces, tenant_id)),
                "classes": len(store.list_by_tenant(store.schedules, tenant_id)),
                "equipment": len(store.list_by_tenant(store.assets, tenant_id)),
                "accounts": document["account_count"],
                "records": document["record_count"],
                "log_entries": document["log_entry_count"],
            },
            "steps": [
                "Save the file, and keep the key somewhere else. The key is shown only now.",
                "Install OmniSpace on the new server (see README, On-premise) with a DATA_ENCRYPTION_SECRET of its own.",
                "There, run: MOVE_KEY='the key' python scripts/restore.py the-file.json",
                "Sign in on the new server and compare the numbers above. Then ask us to delete the copy here.",
            ],
        }
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/pilot/audit-report")
def pilot_audit_report(tenant_id: str = Query("horizon-univ"), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        return phase6_engine.generate_pilot_audit_report(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/pilot/spot-check")
def log_pilot_spot_check(req: PilotSpotCheckReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return wifi_snmp_collector.record_pilot_spot_check(
            tenant_id, role, req.space_id, req.manual_spot_check_empty, req.wasted_hours_recovered,
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Governance & Custom Roles
# ------------------------------------------------------------------
@router.get("/api/v1/governance/personal-control")
def get_personal_admin_control(request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.get_personal_admin_control(resolved_role)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/governance/master-admins")
def add_master_admin(req: MasterAdminCreateReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        governance_engine.assert_master_owner(resolved_role)
        people.check_free(req.email)
        appointed = governance_engine.add_master_admin(resolved_role, req.display_name, req.email, req.title)
        return {**appointed, "next_step": "Access starts when they sign in with this Google address."}
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/master-admins/{master_admin_id}/status")
def update_master_admin_status(master_admin_id: str, req: MasterAdminStatusReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        changed = governance_engine.update_master_admin_status(resolved_role, master_admin_id, req.status)
        if changed["status"] != "ACTIVE":
            people.master_admin_ended(changed.get("email", ""))
        return changed
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/governance/master-admins/{master_admin_id}")
def remove_master_admin(master_admin_id: str, request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        removed = governance_engine.remove_master_admin(resolved_role, master_admin_id)
        people.master_admin_ended(removed["email"])
        return removed
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/master-owner/dashboard")
def get_master_owner_dashboard(request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.get_master_owner_dashboard(resolved_role)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/governance/platform-admins")
def add_platform_admin(req: PlatformAdminCreateReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, req.org_id, req.role)
        return governance_engine.add_platform_admin(
            resolved_role, req.display_name, req.admin_type, req.org_id,
            req.deployment_scope, req.email, req.phone,
            req.share_email_with_owner, req.share_contact_with_owner,
        )
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/platform-admins/{admin_id}/status")
def update_platform_admin_status(admin_id: str, req: PlatformAdminStatusReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.update_platform_admin_status(resolved_role, admin_id, req.status)
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/governance/platform-admins/{admin_id}")
def remove_platform_admin(admin_id: str, request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.remove_platform_admin(resolved_role, admin_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/platform-admins/{admin_id}/self-privacy")
def get_admin_self_privacy(admin_id: str, request: Request, role: str = Query("PLATFORM_ADMIN")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.get_admin_self_profile(resolved_role, admin_id, _session_email(request))
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/platform-admins/{admin_id}/privacy")
def update_admin_privacy(admin_id: str, req: PlatformAdminPrivacyReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.update_admin_privacy_settings(
            resolved_role, admin_id,
            share_email_with_owner=req.share_email_with_owner,
            share_contact_with_owner=req.share_contact_with_owner,
            email=req.email,
            phone=req.phone,
            residential_address=req.residential_address,
            actor_email=_session_email(request),
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/governance/master-owner/guard")
def test_master_owner_immutability(request: Request, role: str = Query("PLATFORM_ADMIN"), action: str = Query("demote")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        governance_engine.attempt_modify_master_owner(resolved_role, action)
        return {"allowed": False}
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/governance/service-provider-team")
def add_service_provider_team(req: ServiceProviderTeamReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.add_service_provider_team_member(resolved_role, req.display_name, req.title)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/org/{target_tenant_id}/workspace")
def get_org_workspace(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        workspace = governance_engine.get_org_workspace(resolved_role, resolved_tenant, target_tenant_id)
        if extra_rights.is_raised():  # only what is needed to invite and remove people
            shown = ("member_id", "display_name", "email", "role", "department", "status", "in_charge")
            workspace = {"tenant_id": target_tenant_id, "members": [{k: m.get(k) for k in shown} for m in workspace["members"]], "private_activity": []}
        workspace["members"] = people.with_joined(target_tenant_id, workspace["members"])
        return workspace
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/org/{target_tenant_id}/workspace")
def update_org_workspace(target_tenant_id: str, req: OrgWorkspaceUpdateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_workspace_settings(
            resolved_role, resolved_tenant, target_tenant_id, req.workspace_name, req.internal_notes
        )
    except Exception as exc:
        _handle_err(exc)


def _only_members_and_teachers(*roles: Optional[str], custom: Any = None, is_me: bool = False) -> None:
    """Whoever helps the admin with the people of the institution cannot make anybody more than a teacher, nor change themselves."""
    if is_me:
        raise PermissionDeniedError("You cannot change or remove yourself. Ask the admin of your institution.")
    if custom or any(role and role.strip().upper() not in ("STANDARD_USER", "INSTRUCTOR") for role in roles):
        raise PermissionDeniedError("You can invite, change and remove students, members and teachers. Everybody else is for the admin of your institution.")


@router.post("/api/v1/governance/org/{target_tenant_id}/members")
def add_org_member(target_tenant_id: str, req: OrgMemberCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if extra_rights.is_raised():
            _only_members_and_teachers(req.member_role, custom=req.custom_permissions)
        people.check_free(req.email, target_tenant_id)
        return governance_engine.add_org_member(
            resolved_role, resolved_tenant, target_tenant_id,
            req.display_name, req.email, req.member_role, req.department, req.custom_permissions,
        )
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/org/{target_tenant_id}/members/{member_id}")
def update_org_member(target_tenant_id: str, member_id: str, req: OrgMemberUpdateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        before = dict(governance_engine.member_by_id(target_tenant_id, member_id)) if resolved_tenant == target_tenant_id else {}
        if extra_rights.is_raised():
            _only_members_and_teachers(before.get("role"), req.member_role, custom=req.permissions, is_me=before.get("email") == _session_email(request))
        if before.get("role") == "CENTRAL_ADMIN" and req.member_role not in (None, "CENTRAL_ADMIN"):
            people.check_an_admin_remains(target_tenant_id, before["email"])
        member = governance_engine.update_org_member(
            resolved_role, resolved_tenant, target_tenant_id, member_id,
            role=req.member_role, permissions=req.permissions, department=req.department, in_charge=req.in_charge,
        )
        people.role_changed(target_tenant_id, member["email"], member["role"])
        return member
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/governance/org/{target_tenant_id}/members/{member_id}")
def remove_org_member(
    target_tenant_id: str,
    member_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_tenant == target_tenant_id:
            before = governance_engine.member_by_id(target_tenant_id, member_id)
            if extra_rights.is_raised():
                _only_members_and_teachers(before["role"], is_me=before["email"] == _session_email(request))
            if before["role"] == "CENTRAL_ADMIN":
                people.check_an_admin_remains(target_tenant_id, before["email"])
        result = governance_engine.remove_org_member(resolved_role, resolved_tenant, target_tenant_id, member_id)
        people.removed(target_tenant_id, result["email"])
        return result
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/badges")
def list_role_badges() -> Dict[str, Any]:
    return governance_engine.get_role_badges()


@router.patch("/api/v1/governance/badges/{target_role}")
def update_role_badge(target_role: str, req: BadgeLogoUpdateReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.update_role_badge_logo(resolved_role, target_role, req.logo_url, req.emblem_name)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/governance/badges/{target_role}/reset")
def reset_role_badge(target_role: str, request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.reset_role_badge_logo(resolved_role, target_role)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/org/{target_tenant_id}/custom-roles")
def get_org_custom_roles(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.get_org_custom_roles_dashboard(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/governance/org/{target_tenant_id}/custom-roles")
def create_org_custom_role(target_tenant_id: str, req: CustomRoleCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.create_org_custom_role(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.description, req.scope_label, req.permissions,
            parent_role_id=req.parent_role_id,
        )
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}")
def update_org_custom_role(
    target_tenant_id: str, role_id: str, req: CustomRoleUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_custom_role(
            resolved_role, resolved_tenant, target_tenant_id, role_id,
            name=req.name, description=req.description, scope_label=req.scope_label,
            permissions=req.permissions, status=req.status, parent_role_id=req.parent_role_id, in_charge=req.in_charge, seen=req.seen,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/duplicate")
def duplicate_org_custom_role(
    target_tenant_id: str, role_id: str, req: CustomRoleDuplicateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.duplicate_org_custom_role(
            resolved_role, resolved_tenant, target_tenant_id, role_id, req.new_name
        )
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/status")
def set_org_custom_role_status(
    target_tenant_id: str, role_id: str, req: CustomRoleStatusReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.set_org_custom_role_status(
            resolved_role, resolved_tenant, target_tenant_id, role_id, req.status
        )
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}")
def delete_org_custom_role(
    target_tenant_id: str,
    role_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.delete_org_custom_role(resolved_role, resolved_tenant, target_tenant_id, role_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/preview")
def preview_org_custom_role(
    target_tenant_id: str,
    role_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.preview_org_custom_role(resolved_role, resolved_tenant, target_tenant_id, role_id)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/governance/org/{target_tenant_id}/members/{member_id}/custom-roles")
def assign_member_custom_roles(
    target_tenant_id: str, member_id: str, req: MemberCustomRolesAssignReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.assign_member_custom_roles(
            resolved_role, resolved_tenant, target_tenant_id, member_id,
            req.custom_role_ids, req.individual_permissions,
        )
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/people")
def set_custom_role_people(target_tenant_id: str, role_id: str, req: RolePeopleReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.set_role_people(resolved_role, resolved_tenant, target_tenant_id, role_id, req.member_ids)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/governance/org/{target_tenant_id}/in-charge")
def put_several_in_charge(target_tenant_id: str, req: InChargeReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.put_several_in_charge(resolved_role, resolved_tenant, target_tenant_id, req.member_ids, req.in_charge)
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/org/{target_tenant_id}/custom-roles-policy")
def update_org_multi_role_policy(
    target_tenant_id: str, req: MultiRolePolicyReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_multi_role_policy(
            resolved_role, resolved_tenant, target_tenant_id, req.allow_multiple_custom_roles
        )
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/governance/org/{target_tenant_id}/security-restrictions")
def update_org_security_restrictions(
    target_tenant_id: str, req: OrgSecurityRestrictionsReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_security_restrictions(
            resolved_role, resolved_tenant, target_tenant_id, req.restricted_permissions
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/org/{target_tenant_id}/members/{member_id}/permission-evaluation")
def get_member_permission_evaluation(
    target_tenant_id: str,
    member_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.get_member_permission_evaluation(
            resolved_role, resolved_tenant, target_tenant_id, member_id
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/governance/org/{target_tenant_id}/permission-audit")
def get_org_permission_audit(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.get_org_permission_audit(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Multi-Org Provisioning, CMEK Vault, Storage & Org Workspace
# ------------------------------------------------------------------
@router.post("/api/v1/orgs/provision")
def provision_new_org(req: OrgProvisionReq, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, req.tenant_id or "horizon-univ", PLATFORM_ROLES | {"CENTRAL_ADMIN"} if _session_email(request) is None else PLATFORM_ROLES)
        if req.admin_email:
            people.check_free(req.admin_email)
        result = storage_engine.provision_organization(
            name=req.name,
            deployment_tier=req.deployment_tier,
            preferred_cloud=req.preferred_cloud,
            tenant_id=req.tenant_id,
            campus_name=req.campus_name,
            admin_email=req.admin_email,
        )
        if req.admin_email:
            governance_engine.invite_first_admin(result["organization"]["tenant_id"], req.admin_email)
        return result
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/vault/{target_tenant_id}/status")
def get_tenant_vault_status(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_tenant == target_tenant_id and resolved_role not in PLATFORM_ROLES:
            _require_role(resolved_role, OPS_ROLES)
        return tenant_vault.get_vault_status(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/vault/{target_tenant_id}/cmek")
def configure_tenant_cmek(target_tenant_id: str, req: CMEKConfigReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return tenant_vault.configure_cmek(
            resolved_role, resolved_tenant, target_tenant_id,
            req.kms_provider, req.kms_key_uri,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/vault/{target_tenant_id}/rotate-key")
def rotate_tenant_cmek_key(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return tenant_vault.rotate_tenant_key(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Old records: out of the daily data, still searchable (backend/archive.py)
# ------------------------------------------------------------------
@router.get("/api/v1/records/{target_tenant_id}/older")
def find_older_records(
    target_tenant_id: str, request: Request, kind: str = Query("schedules"), search: str = Query("", max_length=100),
    before: str = Query("", max_length=200), limit: int = Query(50, ge=1, le=200),
) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, OPS_ROLES)
        store._assert_tenant(target_tenant_id)
        return archive.find(persistence, target_tenant_id, kind, search, before, limit)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/records/{target_tenant_id}/older.csv")
def download_older_records(target_tenant_id: str, request: Request, kind: str = Query("schedules")) -> Response:
    try:
        _authorize(request, target_tenant_id, OPS_ROLES)
        text = archive.spreadsheet(persistence, store._assert_tenant(target_tenant_id), kind)
        name = f"{target_tenant_id}-{kind.replace('_', '-')}.csv"
        # The mark at the start tells Excel that names in Hindi or Gujarati are UTF-8.
        return Response("\ufeff" + text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})
    except Exception as exc:
        _handle_err(exc)


class KeepDaysReq(Body):
    tenant_id: str
    keep_days: Dict[str, int]


@router.get("/api/v1/records/{target_tenant_id}/keep")
def get_keep_days(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, OPS_ROLES)
        return {
            "keep_days": archive.keep_days(store._assert_tenant(target_tenant_id)),
            "titles": {name: kind.title for name, kind in archive.OPEN_KINDS.items()},
        }
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/records/{target_tenant_id}/keep")
def change_keep_days(target_tenant_id: str, req: KeepDaysReq, request: Request) -> Dict[str, Any]:
    try:
        _, role = _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        kept = archive.set_keep_days(store._assert_tenant(target_tenant_id), req.keep_days)
        store.emit_event(target_tenant_id, "KEEP_DAYS_CHANGED", {"keep_days": kept, "by": role})
        return {"keep_days": kept}
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/vault/{target_tenant_id}/backup")
def export_tenant_encrypted_backup(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return tenant_vault.export_encrypted_backup(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/storage/{target_tenant_id}/connections")
def list_org_storage_connections(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_tenant == target_tenant_id and resolved_role not in PLATFORM_ROLES:
            _require_role(resolved_role, OPS_ROLES)
        return storage_engine.list_storage_connections(
            resolved_role, resolved_tenant, target_tenant_id
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/storage/{target_tenant_id}/connections")
def add_org_storage_connection(
    target_tenant_id: str, req: StorageConnectionCreateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return storage_engine.add_storage_connection(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.provider, req.storage_scope, req.bucket_or_container,
            req.region, req.endpoint_url, req.storage_account, req.project_id,
            req.auth_mode, req.credentials, req.dedicated_db_dsn, req.set_primary,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/storage/{target_tenant_id}/connections/{connection_id}/test")
def test_org_storage_connection(
    target_tenant_id: str,
    connection_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    verify_mode: str = Query("live"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return storage_engine.test_storage_connection(
            resolved_role, resolved_tenant, target_tenant_id, connection_id, verify_mode=verify_mode,
        )
    except Exception as exc:
        _handle_err(exc)


class CloudBackupReq(Body):
    tenant_id: str
    role: str = ""
    on: bool


@router.post("/api/v1/storage/{target_tenant_id}/connections/{connection_id}/backups")
def switch_cloud_backups(target_tenant_id: str, connection_id: str, req: CloudBackupReq, request: Request) -> Dict[str, Any]:
    """An encrypted copy every day in the institution's own cloud. The key that opens it is shown once, to its own admin."""
    try:
        _institution_admin(request, target_tenant_id, req.role or "CENTRAL_ADMIN")
        return cloud_backups.switch(target_tenant_id, connection_id, req.on)
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/storage/{target_tenant_id}/connections/{connection_id}")
def delete_org_storage_connection(
    target_tenant_id: str,
    connection_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return storage_engine.delete_storage_connection(resolved_role, resolved_tenant, target_tenant_id, connection_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/storage/{target_tenant_id}/personal-vault")
def list_personal_vault(
    target_tenant_id: str,
    request: Request,
    owner_id: str = Query(...),
    requester_id: str = Query(...),
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("STANDARD_USER"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        # The signed-in account decides whose vault this is, never the web address.
        owner_id = requester_id = _session_email(request) or owner_id
        return storage_engine.list_personal_vault_items(
            resolved_role, resolved_tenant, target_tenant_id, owner_id, requester_id
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/storage/{target_tenant_id}/personal-vault")
def add_personal_vault(
    target_tenant_id: str, req: PersonalVaultItemReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        owner_id = _session_email(request) or req.owner_id
        requester_id = _session_email(request) or req.requester_id
        return storage_engine.add_personal_vault_item(
            resolved_role, resolved_tenant, target_tenant_id,
            owner_id, requester_id, req.title, req.content, req.category, req.storage_connection_id,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/org-workspace/{target_tenant_id}")
def get_org_workspace_content(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return org_workspace_engine.get_workspace_bundle(
            resolved_role, resolved_tenant, target_tenant_id
        )
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/org-workspace/{target_tenant_id}/workflow-schema")
def update_org_workflow_schema(
    target_tenant_id: str, req: WorkflowSchemaUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return org_workspace_engine.update_workflow_schema(
            resolved_role, resolved_tenant, target_tenant_id,
            req.stages, req.priorities, req.item_types, req.custom_fields,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/org-workspace/{target_tenant_id}/materials")
def add_org_reading_material(
    target_tenant_id: str, req: ReadingMaterialCreateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return org_workspace_engine.add_reading_material(
            resolved_role, resolved_tenant, target_tenant_id,
            req.title, req.summary, req.category, req.discipline, req.resource_url,
            req.storage_target, req.tags, req.uploaded_by,
        )
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/org-workspace/{target_tenant_id}/materials/{material_id}")
def delete_org_reading_material(
    target_tenant_id: str,
    material_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return org_workspace_engine.delete_reading_material(resolved_role, resolved_tenant, target_tenant_id, material_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/org-workspace/{target_tenant_id}/tasks")
def create_org_task(target_tenant_id: str, req: OrgTaskCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return org_workspace_engine.create_task(
            resolved_role, resolved_tenant, target_tenant_id,
            req.title, req.description, req.item_type, req.stage, req.priority,
            req.assignee, req.due_date, req.linked_material_ids, req.custom_values,
            req.checklist, req.created_by,
        )
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/org-workspace/{target_tenant_id}/tasks/{task_id}")
def update_org_task(
    target_tenant_id: str, task_id: str, req: OrgTaskUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return org_workspace_engine.update_task(
            resolved_role, resolved_tenant, target_tenant_id, task_id,
            req.stage, req.priority, req.assignee, req.custom_values, req.submission,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/org-profile/{target_tenant_id}")
def get_tenant_org_profile(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return org_workspace_engine.get_org_profile(
            resolved_role, resolved_tenant, target_tenant_id
        )
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/org-profile/{target_tenant_id}")
def update_tenant_org_profile(
    target_tenant_id: str, req: OrgProfileUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return org_workspace_engine.update_org_profile(
            resolved_role, resolved_tenant, target_tenant_id,
            req.display_name, req.tagline, req.about_summary, req.website_url,
            req.whatsapp_links, req.social_links,
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Campus, Spatial AI 3D Twin & Multi-Vertical Blueprints
# ------------------------------------------------------------------
@router.get("/api/v1/campus/{target_tenant_id}/overview")
def get_campus_overview(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return spatial_ai_engine.get_campus_overview(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/campus/{target_tenant_id}/disciplines")
def create_campus_discipline(
    target_tenant_id: str, req: DisciplineCreateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.add_discipline(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.code, req.head_title, req.color, req.building_ids,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/campus/{target_tenant_id}/coes")
def create_campus_coe(target_tenant_id: str, req: CoECreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.add_coe(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.discipline_id, req.building_id, req.focus_areas, req.capacity,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/campus/{target_tenant_id}/areas")
def create_campus_area(target_tenant_id: str, req: CampusAreaCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.add_campus_area(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.area_type, req.capacity, req.operating_hours,
            req.outdoor, req.discipline_id, req.coe_id, req.coords_3d,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/campus/{target_tenant_id}/buildings")
def create_campus_building(target_tenant_id: str, req: BuildingCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.add_building(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.floors_count, req.discipline_id, address=req.address, latitude=req.latitude,
            longitude=req.longitude, entrance_landmark=req.entrance_landmark, accessibility_notes=req.accessibility_notes, department=req.department,
            units=req.units, from_area=req.from_area, **{k: getattr(req, k) for k in PLACE_DETAILS},
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/campus/{target_tenant_id}/place-kinds")
def list_place_kinds(target_tenant_id: str, request: Request) -> List[Dict[str, Any]]:
    """What a campus can have besides buildings: a playground, parking, a cafe ... For the form that adds one."""
    try:
        _authorize(request, target_tenant_id)
        return kinds_shown()
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/campus/{target_tenant_id}/buildings/{building_id}")
def edit_campus_building(target_tenant_id: str, building_id: str, req: BuildingEditReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _authorize(request, target_tenant_id)
        return spatial_ai_engine.edit_building(
            role, tenant_id, target_tenant_id, building_id, req.model_dump(exclude_unset=True, exclude={"tenant_id"}),
        )
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/campus/{target_tenant_id}/buildings/{building_id}")
def delete_campus_building(target_tenant_id: str, building_id: str, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _authorize(request, target_tenant_id)
        return spatial_ai_engine.delete_building(role, tenant_id, target_tenant_id, building_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/spatial/{target_tenant_id}/scene-3d")
def get_spatial_3d_scene(target_tenant_id: str, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, target_tenant_id)
        return spatial_ai_engine.get_3d_scene(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/spatial/{target_tenant_id}/units")
def create_spatial_architectural_unit(
    target_tenant_id: str, req: ArchitecturalUnitCreateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.add_architectural_unit(
            resolved_role, resolved_tenant, target_tenant_id,
            req.building_id, req.floor_number, req.code, req.name,
            req.unit_category, req.space_type, req.wing, req.capacity,
            req.width_m, req.depth_m, req.bms_exclusion_zone, req.notes,
        )
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/spatial/{target_tenant_id}/units/{space_id}")
def edit_spatial_unit(target_tenant_id: str, space_id: str, req: UnitEditReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _authorize(request, target_tenant_id)
        return spatial_ai_engine.edit_unit(
            role, tenant_id, target_tenant_id, space_id, req.model_dump(exclude_unset=True, exclude={"tenant_id"}),
        )
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/spatial/{target_tenant_id}/units/{space_id}")
def delete_spatial_unit(target_tenant_id: str, space_id: str, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _authorize(request, target_tenant_id)
        return spatial_ai_engine.delete_unit(role, tenant_id, target_tenant_id, space_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/spatial/{target_tenant_id}/generate-from-prompt")
def generate_spatial_from_prompt(target_tenant_id: str, req: SpatialPromptReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.generate_campus_from_prompt(
            resolved_role, resolved_tenant, target_tenant_id, req.prompt, req.auto_publish
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/spatial/{target_tenant_id}/extract-blueprint")
def extract_spatial_blueprint(target_tenant_id: str, req: BlueprintExtractReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.extract_from_blueprint(
            resolved_role, resolved_tenant, target_tenant_id,
            req.filename, req.blueprint_notes, req.blueprint_base64, req.auto_publish, req.picture_outside,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/spatial/{target_tenant_id}/publish")
def publish_spatial_layout(target_tenant_id: str, req: SpatialPublishReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.publish_spatial_layout(
            resolved_role, resolved_tenant, target_tenant_id,
            req.layout, req.source_type, req.source_prompt, req.blueprint_fingerprint,
            repeat_mode=req.repeat_mode,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/spatial/{target_tenant_id}/tier3-config")
def get_tier3_spatial_config(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return spatial_ai_engine.get_tier3_config(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/spatial/{target_tenant_id}/tier3-config")
def configure_tier3_spatial(target_tenant_id: str, req: Tier3SpatialConfigReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.configure_tier3_training(
            resolved_role, resolved_tenant, target_tenant_id,
            req.training_opt_in, req.local_llm_url, req.local_llm_model,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/spatial/{target_tenant_id}/training-dataset.jsonl")
def download_spatial_training_dataset(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> PlainTextResponse:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        jsonl = spatial_ai_engine.export_training_dataset_jsonl(resolved_role, resolved_tenant, target_tenant_id)
        return PlainTextResponse(
            content=jsonl,
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="omnispace-spatial-7b-{target_tenant_id}.jsonl"'},
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/vertical-blueprints")
def list_vertical_blueprints() -> Dict[str, Any]:
    return {"verticals": vertical_engine.list_blueprints()}


@router.get("/api/v1/org/{target_tenant_id}/vertical-profile")
def get_org_vertical_profile(target_tenant_id: str, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, target_tenant_id)
        return vertical_engine.get_vertical_profile(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/org/{target_tenant_id}/vertical-profile")
def update_org_vertical_profile(
    target_tenant_id: str, req: VerticalProfileUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id and resolved_role != "MASTER_OWNER":
            raise PermissionDeniedError("Cross-tenant vertical profile modification is forbidden.")
        custom_overrides: Dict[str, Any] = {}
        if req.terminology_overrides:
            custom_overrides["terminology"] = req.terminology_overrides
        if req.visible_tabs_override:
            custom_overrides["visible_tabs"] = req.visible_tabs_override
        if req.hidden_tabs_override:
            custom_overrides["hidden_tabs"] = req.hidden_tabs_override
        if req.kpi_cards_override:
            custom_overrides["kpi_cards"] = req.kpi_cards_override
        if req.safeguard_overrides:
            custom_overrides["safeguard_rules"] = req.safeguard_overrides
        return vertical_engine.update_vertical_profile(
            actor_role=resolved_role,
            actor_tenant_id=resolved_tenant,
            target_tenant_id=target_tenant_id,
            vertical_id=req.vertical_id or vertical_engine.get_vertical_profile(target_tenant_id)["vertical_id"],
            custom_overrides=custom_overrides or None,
            auto_seed_roles=req.auto_seed_custom_roles,
        )
    except Exception as exc:
        _handle_err(exc)
