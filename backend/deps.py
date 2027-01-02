"""
OmniSpace Shared Runtime Dependencies & Service Composition (Step 5).

Centralizes typed settings, persistence pool, auth manager, Ed25519 license verifier,
GPU circuit-breaker adapter, distributed scheduler, domain engines, and FastAPI
auth/error dependencies for all bounded APIRouter modules.
"""

from __future__ import annotations

import gc
import hashlib
import hmac
import logging
import os
import re
import traceback
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from fastapi import HTTPException, Request

from backend import archive, backup, branches as branches_, extra_rights, institution_parts
from backend.attendance import Attendance
from backend.attendance_codes import Codes
from backend.attendance_trends import Trends
from backend.audit_trail import AuditTrail
from backend.attendance_assistant import AttendanceAssistant
from backend.assistant import AICopilotAgent
from backend.assistant_elsewhere import Elsewhere
from backend.auth import (
    COUNTS,
    SESSION_COOKIE_NAME,
    AuthError,
    AuthManager,
    load_local_dotenv,
)
from backend.campus_computers import computers
from backend.cloud_backup import CloudBackups
from backend.config import OmniSpaceSettings, load_settings
from backend.day_plan import DayPlan
from backend.days_off import DaysOff
from backend.festive import Festive
from backend.connectors import CalendarICSConnector, QRPlaqueRenderer, WiFiSNMPCollector
from backend.core import (
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    RoomInUseError,
    TenantIsolationError,
    ZeroPIIViolationError,
    note_outsider,
    parse_iso,
    utc_now,
)
from backend.engines import (
    AssetAndWorkOrderEngine,
    BMSExclusionViolationError,
    BMSOccupancyGuardError,
    BMSValidationRequiredError,
    CopilotDisabledError,
    DisclaimerRequiredError,
    EmergencyTriageService,
    GridBuilderNormalizer,
    HierarchyCascadeEngine,
    Phase6DeploymentAndAuditEngine,
    PredictiveRightSizingEngine,
    PriorityPreemptionScheduler,
    RBACEnforcer,
    SafeguardedBMSController,
    SanitizedETLWorker,
    SpaceHoardingBroker,
    TelemetryAndGhostRoomEngine,
)
from backend.architect import Architect
from backend.architect_store import ArchitectStore
from backend.building_plans import BuildingPlans
from backend.campus_maps import CampusMaps
from backend.exam_seats import ExamSeats
from backend.foresight import Foresight
from backend.subject_colours import SubjectColours
from backend.supervisor import Supervisor, recognised
from backend.exams import ExamPlanner
from backend.allocation import RoomPlanner
from backend.governance import GovernanceEngine
from backend.gpu_adapter import SpatialGPUAdapter
from backend.interiors import Interiors
from backend.knowledge import Knowledge
from backend.layout import current_work
from backend.licensing import Ed25519LicenseVerifier
from backend.live_release import booked_by
from backend.local_llm import LocalModel
from backend.logging_utils import get_json_logger, log_event
from backend.operations_agent import OperationsAgent, run_all
from backend.org_workspace import OrgWorkspaceEngine
from backend.local_accounts import LocalAccounts
from backend.own_files import OwnFiles
from backend.people import People
from backend.persistence import DatabaseUnavailableError, PersistenceManager
from backend.platform_access import PLATFORM_ROLES, InstitutionClosedError, PlatformAccess
from backend.pre_stage6_upgrades import (
    KioskActionEngine,
    RealtimeEventBroker,
    SLAEscalationAndShiftEngine,
    SustainabilityTelemetryEngine,
    VisitorGatepassAndParkingEngine,
)
from backend.scheduler import BackgroundJobScheduler
from backend.sources import DataSources
from backend.spatial_ai import SpatialAIEngine
from backend.stage6_hardening import (
    DatabaseBackupVerifier,
    NotificationDispatcher,
    SlidingWindowRateLimiter,
    build_cors_origins,
)
from backend.storage_connectors import StorageAndOrgProvisioningEngine
from backend.teachers import Teachers
from backend.tenant_vault import TenantVaultEngine
from backend.vertical_blueprints import VerticalBlueprintEngine
from backend.voice_assistant import VoiceRecognitionEngine
from backend.way_inside import Ways
from backend.year import Year

load_local_dotenv()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
settings: OmniSpaceSettings = load_settings()
http_logger = get_json_logger("omnispace.http")

# Fail-closed startup security check (enforced outside dev/test runtime)
startup_security_report = settings.validate_startup_security()

# Initialize unified store & pooled persistence
store = OmniSpaceStore()
persistence = PersistenceManager(
    database_url=settings.database_url,
    sqlite_path=settings.sqlite_path or None,
    pool_min_size=settings.db_pool_min_size,
    pool_max_size=settings.db_pool_max_size,
    pool_timeout=settings.db_pool_timeout_seconds,
)
# Building the engines below fills in what an institution is missing. finish() saves it, further down.
_starting = persistence.start(store)
_this_start = current_work.set(_starting)

auth_manager = AuthManager(persistence, require_auth_default=settings.require_auth)
auth_manager.shared_server = settings.deploy_mode == "saas"
license_verifier = Ed25519LicenseVerifier(
    public_key_path=settings.license_public_key_path,
    public_key_hex=settings.license_public_key_hex,
    clock_skew_seconds=settings.license_clock_skew_seconds,
    grace_hours=settings.license_grace_hours,
)
if settings.license_token:
    license_verifier.verify(settings.license_token)

gpu_adapter = SpatialGPUAdapter(
    endpoint_url=settings.local_spatial_llm_url,
    model_name=settings.local_spatial_model_name,
    timeout_seconds=settings.gpu_request_timeout_seconds,
    max_concurrency=settings.gpu_max_concurrency,
    failure_threshold=settings.gpu_circuit_failure_threshold,
    recovery_seconds=settings.gpu_circuit_recovery_seconds,
)

platform_access = PlatformAccess(store, persistence)

rbac = RBACEnforcer(store)
hierarchy_engine = HierarchyCascadeEngine(store, rbac)
grid_engine = GridBuilderNormalizer(store, rbac)
etl_engine = SanitizedETLWorker(store)
scheduler_engine = PriorityPreemptionScheduler(store, rbac)
days_off = DaysOff(store)
day_plan = DayPlan(store)
subject_colours = SubjectColours(store)
festive = Festive(store)
year = Year(store, days_off, festive)
telemetry_engine = TelemetryAndGhostRoomEngine(store, rbac)
asset_wo_engine = AssetAndWorkOrderEngine(store, rbac)
hoarding_engine = SpaceHoardingBroker(store)
right_sizing_engine = PredictiveRightSizingEngine(store)
bms_engine = SafeguardedBMSController(store, rbac)
triage_engine = EmergencyTriageService(store, rbac)
copilot_agent = AICopilotAgent(
    store, rbac, scheduler_engine, telemetry_engine, asset_wo_engine,
    hoarding_engine, right_sizing_engine, bms_engine,
)
phase6_engine = Phase6DeploymentAndAuditEngine(store, rbac)
calendar_connector = CalendarICSConnector(store, rbac)
qr_plaque_renderer = QRPlaqueRenderer(store, rbac)
wifi_snmp_collector = WiFiSNMPCollector(store, rbac)
governance_engine = GovernanceEngine(store)
governance_engine.access_status = lambda tenant_id, role: platform_access.status_for(tenant_id, role)["status"]
branches = branches_.Branches(store, lambda tenant_id: (store.peek("governance_state").get("org_members") or {}).get(tenant_id, []))
branches.computers_there = computers.connected
computers.helpers = branches.whose_computers
audit_trail = AuditTrail(persistence)
people = People(governance_engine, auth_manager, persistence)
local_accounts = LocalAccounts(auth_manager, persistence, governance_engine)
auth_manager.invite_only = settings.require_auth
tenant_vault = TenantVaultEngine(
    store, make_backup=partial(backup.make, persistence), make_move_file=partial(backup.make_move_file, persistence))
storage_engine = StorageAndOrgProvisioningEngine(store, tenant_vault, persistence=persistence)
org_workspace_engine = OrgWorkspaceEngine(store, tenant_vault)
spatial_ai_engine = SpatialAIEngine(store, tenant_vault)
spatial_ai_engine.gpu_adapter = gpu_adapter
vertical_engine = VerticalBlueprintEngine(store, tenant_vault, governance_engine)
realtime_broker = RealtimeEventBroker(store)
gatepass_engine = VisitorGatepassAndParkingEngine(store, realtime_broker)
sla_engine = SLAEscalationAndShiftEngine(store, realtime_broker)
sustainability_engine = SustainabilityTelemetryEngine(store, vertical_engine, realtime_broker)
kiosk_engine = KioskActionEngine(
    store, telemetry_engine, asset_wo_engine, vertical_engine, sla_engine, realtime_broker
)
rate_limiter = SlidingWindowRateLimiter()
db_backup_verifier = DatabaseBackupVerifier(persistence, settings.backup_dir)
notification_dispatcher = NotificationDispatcher(store, realtime_broker, tenant_vault)
voice_engine = VoiceRecognitionEngine(store, rbac, copilot_agent, tenant_vault)
tenant_vault.seal_old_settings()

_starting.finish()
current_work.reset(_this_start)
persistence.seal_old_records()
# The data just loaded stays for as long as the process runs. Without this, Python's garbage collector
# walks through all of it again and again, which at campus size costs a third of the time of a change.
gc.collect()
gc.freeze()

CORS_ALLOWED_ORIGINS = build_cors_origins()


def _institutions() -> List[str]:
    """Every institution, including one another worker has just added."""
    persistence.refresh(store)
    return list(store.organizations)


def _open_institutions() -> List[str]:
    """Without the branches that are closed: nobody works there who could act on a repair, a tip or a plan."""
    return [tid for tid in _institutions() if not branches_.is_closed(store.organizations[tid])]


def _in_use() -> List[str]:
    """
    With so many institutions that not all fit into memory: those that somebody works with. In the others nobody walks into a room that could
    be freed, and _visit_the_others() looks at them once a day. Late repairs and readings from other systems wait for nobody.
    """
    return [tid for tid in _open_institutions() if tid not in persistence.resting(store)]


def _run_sla_job() -> Dict[str, Any]:
    escalated_total, now = 0, utc_now()
    late_there = {
        w["tenant_id"] for w in store.peek("work_orders").values()
        if w.get("status") in ("OPEN", "IN_PROGRESS") and not w.get("acknowledged_at") and (not w.get("sla_due_at") or parse_iso(w["sla_due_at"]) < now)}
    for tid in filter(late_there.__contains__, _open_institutions()):
        with persistence.change(store, tid):
            late = sla_engine.run_sla_watchdog(tid)["escalations"]
            notify_late_repairs(tid, late)
        escalated_total += len(late)
    return {"tenants_checked": len(store.organizations), "escalated": escalated_total}


def notify_late_repairs(tenant_id: str, late: list) -> None:
    """Tell the organisation about repairs that are past their time, once for each person they are passed on to."""
    if not late:
        return
    notification_dispatcher.dispatch(
        tenant_id,
        "SLA_BREACH_ESCALATION",
        "A repair is late" if len(late) == 1 else f"{len(late)} repairs are late",
        "; ".join(
            f"{store.spaces.get(e['space_id'], {}).get('code', 'A room')}, {round(e['breached_by_mins'])} minutes late, passed on to {e['escalated_to']}"
            for e in late[:5]
        ) + (f"; and {len(late) - 5} more" if len(late) > 5 else ""),
        data={"escalated_count": len(late), "tickets": late[:5]},
        severity="CRITICAL",
    )


def free_empty_rooms(tenant_id: str) -> List[Dict[str, Any]]:
    """Ask the teachers of classes that nobody has checked in to, free what can be freed, and tell the office."""
    with persistence.change(store, tenant_id):
        found = telemetry_engine.run_ghost_room_evaluation(tenant_id)["evaluated_ghosts"]
        notify_ghost_rooms(tenant_id, found)
    return found


def notify_ghost_rooms(tenant_id: str, ghosts: list) -> None:
    """Tell the organisation about rooms that look empty, once per class, whichever worker finds them."""
    told = {
        event_id for sent in (*store.notification_dispatch_log, *store.waiting_messages.values()) if sent["tenant_id"] == tenant_id
        for event_id in sent["data"].get("event_ids", [])
    }
    fresh = [g for g in ghosts if g.get("event_id") not in told]
    if not fresh:
        return
    freed = [g for g in fresh if g["action_taken"].startswith("AUTO")]
    rest = [g for g in fresh if g not in freed]

    why = {"KEPT_EXAM": ", an exam or an important booking", "KEPT_PROTECTED": ", a protected room"}

    def rooms(some: list) -> str:
        return ", ".join(f"{g['room']} ({g['event']}{why.get(g['action_taken'].partition(':')[0], '')})" for g in some[:5]) + (f" and {len(some) - 5} more" if len(some) > 5 else "")

    def many(some: list) -> str:
        return "1 booked room" if len(some) == 1 else f"{len(some)} booked rooms"

    notification_dispatcher.dispatch(
        tenant_id,
        "GHOST_ROOM_RELEASED",
        ". ".join(filter(None, (freed and f"{many(freed)} {'was' if len(freed) == 1 else 'were'} freed", rest and f"{many(rest)} {'looks' if len(rest) == 1 else 'look'} empty"))),
        ". ".join(filter(None, (freed and f"Freed, because nobody came: {rooms(freed)}", rest and f"Nobody has checked in, please look: {rooms(rest)}"))),
        data={"count": len(fresh), "rooms": [g["room"] for g in fresh[:5]], "event_ids": [g.get("event_id") for g in fresh]},
        severity="WARNING",
    )


def _run_ghost_job() -> Dict[str, Any]:
    findings_total = 0
    for tid in _in_use():
        ghosts = free_empty_rooms(tid)
        findings_total += len(ghosts)
    return {"tenants_checked": len(store.organizations), "findings": findings_total}


def has_part(key: str, tenant_id: str) -> bool:
    return institution_parts.is_on(store, tenant_id, key)


def _run_daily_backup_job() -> Dict[str, Any]:
    removed = {"moved_to_archive": archive.move_old(persistence, store), **persistence.tidy(store)}
    for tid in filter(partial(has_part, "foresight"), _open_institutions()):
        with persistence.looking(store, tid):
            new = foresight.every_week(tid)
        if new:
            with persistence.change(store, tid):
                store.foresight[tid] = new
    _visit_the_others()
    if settings.backup_dir is None:
        return {**removed, "backup": "Not made here: BACKUP_DIR is not set. See README, Backups."}
    return {**removed, "backup": db_backup_verifier.daily()}


data_sources = DataSources(
    store, tenant_vault, etl_engine, spatial_ai_engine,
    tell=lambda tenant_id, title, message: notification_dispatcher.dispatch(tenant_id, "DATA_SOURCE_NEEDS_YOU", title, message, severity="WARNING"),
)


attendance = Attendance(store, tenant_vault, persistence, members=governance_engine.members)
attendance_trends = Trends(attendance)
attendance_codes = Codes(attendance)
copilot_agent.attendance = AttendanceAssistant(store, tenant_vault, attendance, attendance_trends)
attendance.class_is_here = telemetry_engine.class_is_here
copilot_agent.free_empty_rooms = free_empty_rooms
copilot_agent.elsewhere = Elsewhere(store, branches, copilot_agent, persistence.get_user, governance_engine.rights_of)


def _teachers_of(tenant_id: str) -> Callable[[Dict[str, Any]], List[str]]:
    """Who teaches a class: whoever is named for the course of its group, or whoever booked it."""
    named = attendance.teachers(tenant_id)
    return lambda ev: named(ev) or booked_by(ev)


teachers = Teachers(store, governance_engine.members, attendance.teachers, booked_by)
data_sources.same_names = teachers.overview
knowledge = Knowledge(store, tenant_vault, LocalModel.from_env())
copilot_agent.knowledge, copilot_agent.local_model = knowledge, knowledge.model
ai_models = spatial_ai_engine.models = copilot_agent.models
foresight = Foresight(store, persistence)
building_plans = BuildingPlans(store, spatial_ai_engine, ai_models)
campus_maps = CampusMaps(store, spatial_ai_engine)
architect = Architect(store, spatial_ai_engine, ArchitectStore(persistence, tenant_vault))
own_files = OwnFiles(store, persistence)
interiors = Interiors(store, own_files, Ways(store), ai_models)
branches.inside_goes_along = interiors.go_along
exam_planner = ExamPlanner(store, governance_engine.members)
exam_planner.teachers_of = _teachers_of
exam_seats = ExamSeats(store, attendance, exam_planner)
exam_planner.rolls, exam_planner.needs, exam_planner.seats = exam_seats.rolls, exam_seats.needs, exam_seats.sealed
attendance.forget_exams, attendance.forget_all_exams = exam_seats.forget, exam_seats.forget_all
room_planner = RoomPlanner(store, scheduler_engine.get_walk_time)
room_planner.teachers_of, room_planner.rolls, room_planner.members = attendance.teachers, exam_seats.rolls, governance_engine.members  # not whoever booked it: that may be the admin
telemetry_engine.live_release.teachers_of = _teachers_of
telemetry_engine.live_release.ask_by_mail = lambda tenant_id, to, title, message: notification_dispatcher.dispatch(
    tenant_id, "CLASS_NOT_CHECKED_IN", title, message, only_to=to) and None


operations_agent = OperationsAgent(store, scheduler_engine, asset_wo_engine)
operations_agent.teachers_of = _teachers_of
operations_agent.tell = lambda tenant_id, event, title, message, only_to=(): notification_dispatcher.dispatch(tenant_id, event, title, message, only_to=only_to) and None
copilot_agent.operations = operations_agent
copilot_agent.year = year
copilot_agent.recognise_task = recognised
copilot_agent.changes_inside = interiors.for_the_assistant
supervisor = Supervisor(store, design=building_plans, exams=exam_planner, rooms=room_planner, scheduler=scheduler_engine, trends=attendance_trends, ahead=foresight, knowledge=knowledge, models=ai_models)


def _run_agent_job(institutions: Sequence[str] = ()) -> Dict[str, Any]:
    return run_all(operations_agent, persistence, [tid for tid in institutions or _in_use() if has_part("agent", tid)])


def _run_attendance_job(institutions: Sequence[str] = ()) -> Dict[str, Any]:
    """
    A class that was cancelled after attendance was taken leaves the sums. And where an institution wants it, the list of the machine
    counts when nobody took attendance.
    """
    done = 0
    for tid in institutions or _in_use():
        with persistence.looking(store, tid):
            old = attendance_codes.too_old(tid)
            something = store.attendance_settings.get(tid, {}).get("by_itself") or attendance.has_cancelled(tid) or old
        if something:
            with persistence.change(store, tid):
                for request_id in old:
                    store.attendance_requests.pop(request_id, None)
                attendance.leave_out_cancelled(tid)
                done += attendance.finish_classes(tid)
    return {"classes": done}


def _visit_the_others() -> None:
    """Once a day, one after the other: the branches that were not in memory all day."""
    for tid in [t for t in _open_institutions() if t in persistence.resting(store)]:
        _run_agent_job([tid])
        _run_attendance_job([tid])


cloud_backups = CloudBackups(
    store, tenant_vault, make_file=partial(backup.make_move_file, persistence),
    tell=lambda tenant_id, title, message: notification_dispatcher.dispatch(tenant_id, "CLOUD_BACKUP_FAILED", title, message, severity="CRITICAL"),
)


def _run_sources_job() -> Dict[str, Any]:
    return data_sources.run_due(persistence)


def _run_cloud_backups_job() -> Dict[str, Any]:
    return cloud_backups.run_due(persistence)


background_scheduler = BackgroundJobScheduler(
    persistence,
    sla_runner=_run_sla_job,
    ghost_runner=_run_ghost_job,
    backup_runner=_run_daily_backup_job,
    more_jobs={"read_sources": (300, _run_sources_job), "own_cloud_backups": (900, _run_cloud_backups_job), "attendance": (300, _run_attendance_job), "operations_agent": (600, _run_agent_job)},
    message_runner=lambda: notification_dispatcher.send_waiting(persistence),
    sla_interval_seconds=settings.scheduler_sla_interval_seconds,
    ghost_interval_seconds=settings.scheduler_ghost_interval_seconds,
    backup_interval_seconds=settings.scheduler_backup_interval_seconds,
    enabled=settings.enable_embedded_scheduler,
)


def _handle_err(exc: Exception) -> None:
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, DatabaseUnavailableError):
        raise HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, AuthError):
        raise HTTPException(status_code=401, detail=str(exc))
    if isinstance(exc, InstitutionClosedError):
        raise HTTPException(status_code=403, detail=str(exc), headers={"X-Access-Reason": "institution-closed"})
    if isinstance(exc, PermissionDeniedError):
        raise HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, TenantIsolationError):
        raise HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ZeroPIIViolationError):
        raise HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, BMSExclusionViolationError):
        raise HTTPException(status_code=423, detail=str(exc))
    if isinstance(exc, BMSValidationRequiredError):
        raise HTTPException(status_code=412, detail=str(exc))
    if isinstance(exc, (BMSOccupancyGuardError, ConflictError)):
        raise HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, DisclaimerRequiredError):
        raise HTTPException(status_code=428, detail=str(exc))
    if isinstance(exc, CopilotDisabledError):
        raise HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, RoomInUseError):
        raise HTTPException(status_code=409, detail=str(exc), headers={"X-Access-Reason": "room-held" if exc.held else "room-in-use"})
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc))
    log_event(http_logger, "request_failed", level=logging.ERROR, error=repr(exc), where="".join(traceback.format_tb(exc.__traceback__)[-3:]))
    raise HTTPException(status_code=500, detail="Something went wrong on our side, and nothing was changed. Please try again.")


def _current_session(request: Request) -> Optional[Dict[str, Any]]:
    session = auth_manager.get_session_from_headers_and_cookies(
        request.headers.get("authorization"),
        request.cookies.get(SESSION_COOKIE_NAME),
    )
    scope = getattr(request, "scope", None)
    if session and isinstance(scope, dict):
        session = _in_branch(request, session)
        scope.setdefault("signed_in_as", dict(session))  # with the role and institution of right now, for the list of who changed what
    return session


ACCOUNT_PATHS = ("/api/auth/me", "/api/v1/auth/me", "/api/auth/logout", "/api/v1/auth/logout")  # about the person, wherever they are


def branch_asked_for(home: str, named: Iterable[Optional[str]], header: Optional[str]) -> str:
    """Which branch of their organisation a request is about: the one in its address, or the one the page says it shows. `home` if it says neither."""
    for tenant_id in (*named, header):
        if tenant_id and branches_.related(store.organizations, home, tenant_id):
            return tenant_id
    return home


def _in_branch(request: Request, session: Dict[str, Any]) -> Dict[str, Any]:
    """
    Somebody who is looking at another branch of their organisation gets the institution and the role that they have there, for this one
    request. Whoever has nothing to do there stays who they are at home, and require_access() refuses the request.
    """
    home, path = str(session.get("tenant_id") or ""), request.url.path
    session["home_tenant_id"], session["home_role"] = home, session.get("role")
    if session.get("role") in PLATFORM_ROLES or path.startswith(ACCOUNT_PATHS):
        return session
    named = (request.path_params.get("target_tenant_id"), request.path_params.get("tenant_id"), request.query_params.get("tenant_id"), request.scope.get("branch_in_body"))
    asked = branch_asked_for(home, named, request.headers.get(BRANCH_HEADER))
    if asked == home:
        return session
    there = branches.standing(home, str(session["role"]), str(session.get("email") or ""), asked)
    return {**session, "no_branch": asked} if there is None else {**session, "tenant_id": asked, "role": there.role, "visiting": there.visiting}


def _resolve_actor(request: Request, tenant_id: str, role: str) -> Tuple[str, str]:
    scope = getattr(request, "scope", None) or {}
    if scope.get("method") == "GET" and b"tenant_id=" not in scope.get("query_string", b""):
        tenant_id = scope.get("path_params", {}).get("target_tenant_id", tenant_id)  # named in the address, so not the default
    session = _current_session(request)
    actor_tenant, actor_role = auth_manager.resolve_actor(session, tenant_id, role)
    return actor_tenant, _with_extra_rights(request, session, actor_tenant, platform_gate(request, session, actor_tenant, actor_role))


def _with_extra_rights(request: Optional[Request], session: Optional[Dict[str, Any]], tenant_id: str, role: str) -> str:
    acting = _role_with_extra_rights(request, session, tenant_id, role)
    note_outsider(None if session is None or acting in STAFF_ROLES else str(session.get("email") or "").strip().lower())
    return acting


def _role_with_extra_rights(request: Optional[Request], session: Optional[Dict[str, Any]], tenant_id: str, role: str) -> str:
    """The role for this one request, with what the institution's admin has allowed or forbidden this person on top (backend/extra_rights.py)."""
    institution_parts.check_path(store, tenant_id, str((getattr(request, "scope", None) or {}).get("path", "")))
    if session is None or role not in extra_rights.BASIC_ROLES:
        return extra_rights.role_at("", role, {})
    scope = getattr(request, "scope", None) or {}
    route = f"{scope.get('method')} {getattr(scope.get('route'), 'path', '')}"
    rights = governance_engine.rights_of(tenant_id, str(session.get("email") or ""), role) if route in extra_rights.AT_ROUTE or route in extra_rights.ASKS_ITSELF else {}
    return extra_rights.role_at(route, role, rights, str(session.get("email") or "").strip().lower())


# ------------------------------------------------------------------
# An institution's data stays closed to the platform's own people until its admin allows them.
# ------------------------------------------------------------------
# Pages about the platform itself. Everything not listed here belongs to an institution.
PLATFORM_PATHS = (
    "/api/v1/plans/",
    "/api/v1/platform-access/",
    "/api/v1/governance/personal-control",
    "/api/v1/governance/master-admins",
    "/api/v1/governance/master-owner/",
    "/api/v1/governance/platform-admins",
    "/api/v1/governance/service-provider-team",
    "/api/v1/governance/badges",
    "/api/v1/orgs/provision",
    "/api/v1/persistence/",
    "/api/v1/ops/",
)

# What the platform team can change once an institution allows changes: rooms, campus models,
# timetable and repairs. Everything else stays with the institution's own admin, above all its
# people, roles and keys, and anything that would keep working (door tablets, guest passes) or
# keep sending data out (notifications, storage, AI servers) after access is taken back.
PLATFORM_MAY_CHANGE = (
    "/api/v1/scheduler/", "/api/v1/year/", "/api/v1/exams/", "/api/v1/room-plans/", "/api/v1/connectors/calendar/ics-import", "/api/v1/etl/", "/api/v1/grid-builder/",
    "/api/v1/hierarchy/", "/api/v1/buildings/", "/api/v1/campus/", "/api/v1/spatial/", "/api/v1/building-plans/", "/api/v1/work-orders",
    "/api/v1/assets/", "/api/v1/analytics/", "/api/v1/copilot/chat", "/api/v1/telemetry/evaluate-ghosts",
)
PLATFORM_MAY_NOT_CHANGE = "/tier3-config"  # the address of the institution's AI server
# Whatever an institution allows: names and attendance of students and staff, and where the pipes, cables and cameras of its buildings run
PLATFORM_NEVER_SEES = {"/api/v1/attendance/": "Attendance is", "/api/v1/scheduler/teachers": "Attendance is", "/api/v1/architect/": "An architect's plans are"}


def platform_gate(
    request: Optional[Request], session: Optional[Dict[str, Any]], tenant_id: str, role: str, record: bool = True
) -> str:
    """
    Return the role to act with. For the platform owner and master admins this needs the
    institution's permission, and then acts with the role of that institution's admin.
    """
    platform_role = str(session["role"]) if session else role
    if platform_role in PLATFORM_ROLES and isinstance(getattr(request, "scope", None), dict):
        request.scope["platform_in"] = tenant_id  # type: ignore[union-attr]
    extra_rights.note_visitor(False)
    if platform_role not in PLATFORM_ROLES:
        return role
    scope = getattr(request, "scope", None) or {}
    path, is_read = str(scope.get("path", "")), scope.get("method", "GET") in ("GET", "HEAD")
    if path.startswith(PLATFORM_PATHS):
        return role
    is_sample = platform_access.is_sample(tenant_id)
    if is_sample and role != platform_role:
        return role  # role switch: trying another role in a demo institution
    if not is_sample:
        for closed, what in PLATFORM_NEVER_SEES.items():
            if path.startswith(closed):
                raise InstitutionClosedError(f"{what} only for the institution itself. The platform team can never see {'it' if what.endswith('is') else 'them'}.")
    permission = platform_access.active(tenant_id, platform_role)
    if permission:
        if not is_read and (not path.startswith(PLATFORM_MAY_CHANGE) or path.endswith(PLATFORM_MAY_NOT_CHANGE)):
            raise InstitutionClosedError("Only this institution's own admin can change this.")
        if not is_read and not permission["can_change"]:
            raise InstitutionClosedError("This institution allowed you to look, not to change anything.")
        if record:
            email = str((session or {}).get("email") or platform_role)
            platform_access.record_use(tenant_id, email, path, changed=not is_read)
        extra_rights.note_visitor(not is_sample)
        return "CENTRAL_ADMIN"
    if is_sample:
        return role
    raise InstitutionClosedError(
        "This institution's data is closed to the platform team. Its admin can allow access under "
        "People and permissions > Access for the platform team."
    )


def switched_off(tenant_id: str, path: str) -> bool:
    part = institution_parts.part_of(path)
    return bool(part) and not institution_parts.is_on(store, tenant_id, str(part))


def may_change(request: Optional[Request], tenant_id: str, path: str) -> bool:
    """Whether the caller could make a change at this address of the app. Only the platform team is kept from some."""
    session = _current_session(request) if request is not None else None
    if not session or session["role"] not in PLATFORM_ROLES or platform_access.is_sample(tenant_id):
        return True
    return path.startswith(PLATFORM_MAY_CHANGE)


# ------------------------------------------------------------------
# Access control
#
# require_access() runs on every router: when REQUIRE_AUTH=true, each API route
# (reads included) needs a signed-in user, a kiosk device or a connector key,
# unless its path is listed in PUBLIC_PATHS.
# _authorize() runs inside a handler and checks organisation and role.
# ------------------------------------------------------------------
ORG_ADMIN_ROLES = PLATFORM_ROLES | {"CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN"}
OPS_ROLES = ORG_ADMIN_ROLES | {"FACILITY_MANAGER"}
STAFF_ROLES = OPS_ROLES | {"INSTRUCTOR"}

# What everybody of an institution may read in its news. The rest is for the people who run it.
NEWS_FOR_EVERYONE = frozenset({
    "QR_CHECK_IN", "QR_CLAIM_ADHOC", "EARLY_RELEASE", "SCHEDULE_BOOKED", "SCHEDULE_CANCELLED", "SCHEDULE_MOVED", "CALENDAR_ICS_SYNC",
    "TIMETABLE_CSV_IMPORTED", "HIERARCHY_CASCADE", "BUILDING_CHANGED", "BUILDING_DELETED", "BUILDING_MODE_CHANGED", "ROOM_CHANGED", "ROOM_DELETED",
    "ARCHITECTURAL_UNIT_ADDED", "CAMPUS_AREA_ADDED", "SPATIAL_LAYOUT_PUBLISHED", "WORK_ORDER_CREATED", "WORK_ORDER_ACKNOWLEDGED", "WORK_ORDER_RESOLVED",
    "DAYS_OFF_CHANGED", "DAY_PLAN_CHANGED", "SUBJECT_COLOUR_CHANGED", "EXAMS_PUBLISHED", "EXAMS_WITHDRAWN", "ROOM_PLAN_APPROVED", "ROOM_PLAN_WITHDRAWN", "ROOM_TURNOVER_COMPLETE", "GHOST_ROOM_RELEASED", "CLASSES_NOT_CHECKED_IN", "ROOM_WANTED", "SYSTEM_BOOT",
})


def may_see_event(role: str, event_type: str) -> bool:
    return role in OPS_ROLES or event_type in NEWS_FOR_EVERYONE


KIOSK_COOKIE_PREFIX = "omnispace_kiosk_"

PUBLIC_PATHS = {
    "/health/live", "/api/v1/health/live",
    "/health/ready", "/api/v1/health/ready",
    "/api/health", "/api/v1/health",
    "/manifest.json", "/sw.js",
    "/api/auth/status", "/api/v1/auth/status",
    "/api/auth/login", "/api/v1/auth/login",
    "/api/auth/callback", "/api/v1/auth/callback",
    "/api/auth/me", "/api/v1/auth/me",
    "/api/v1/triage/disclaimer",
    "/api/v1/vertical-blueprints",
    "/api/v1/governance/badges",
}

AUTH_EXEMPT_MUTATION_PATHS = {
    "/api/auth/logout",
    "/api/auth/refresh",
    "/api/auth/revoke",
    "/api/v1/auth/logout",
    "/api/v1/auth/refresh",
    "/api/v1/auth/revoke",
    "/api/v1/auth/password",
}

CONNECTOR_PATHS = ("/api/v1/connectors/wifi-snmp/ingest", "/api/v1/telemetry/webhook")
CONNECTOR_PATH_PATTERN = re.compile(r"^/api/v1/(gatepasses/[^/]+/telemetry|connectors/[^/]+/(source-lines|attendance|jobs/take|jobs/[0-9a-f]+/done))$")


def kiosk_cookie_name(tenant_id: str, space_id: str) -> str:
    """One cookie per room, so a single browser can hold several kiosks."""
    return KIOSK_COOKIE_PREFIX + hashlib.sha256(f"{tenant_id}:{space_id}".encode()).hexdigest()[:16]


def _kiosk_device(request: Optional[Request], tenant_id: str, space_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Return the verified kiosk device for this organisation (and room, if given), or None."""
    if request is None:
        return None
    candidates = [request.headers.get("x-kiosk-token")]
    candidates += [v for k, v in request.cookies.items() if k.startswith(KIOSK_COOKIE_PREFIX)]
    for raw in candidates:
        device = auth_manager.verify_kiosk_device_token(
            raw, expected_tenant_id=tenant_id, expected_space_id=space_id
        )
        if device:
            return device
    return None


def _connector_key(request: Optional[Request]) -> Optional[str]:
    return request.headers.get("x-connector-key") if request is not None else None


def _authorize(
    request: Optional[Request],
    tenant_id: str,
    allowed_roles: Optional[Iterable[str]] = None,
) -> Tuple[str, str]:
    """
    Check that the caller may act on `tenant_id`, and holds one of `allowed_roles` if given.
    Unlike _resolve_actor, a request for another organisation is refused, never redirected.
    """
    session = _current_session(request) if request is not None else None
    if session is None:
        if auth_manager.require_auth:
            raise AuthError("Authentication required. Please sign in.")
        return tenant_id, "CENTRAL_ADMIN"
    actor_tenant, role = auth_manager.resolve_actor(session, tenant_id, "")
    if actor_tenant != tenant_id:
        raise PermissionDeniedError("You do not have access to this organisation.")
    role = _with_extra_rights(request, session, tenant_id, platform_gate(request, session, tenant_id, role))
    if allowed_roles is not None:
        _require_role(role, allowed_roles)
    return actor_tenant, role


def _require_role(role: str, allowed_roles: Iterable[str]) -> None:
    if role not in allowed_roles:
        raise PermissionDeniedError("You don't have permission to do this. Ask your organisation's admin.")


def _authorize_device(request: Optional[Request], tenant_id: str, allowed_roles: Iterable[str], purpose: str = COUNTS) -> Tuple[str, str]:
    """Allow a device whose X-Connector-Key is good for this institution and purpose, otherwise fall back to a user check."""
    if auth_manager.may_send(_connector_key(request), tenant_id, purpose):
        return tenant_id, "CONNECTOR"
    return _authorize(request, tenant_id, allowed_roles)


def _authorize_kiosk(
    request: Optional[Request], tenant_id: str, space_id: str, allowed_roles: Optional[Iterable[str]] = None
) -> Tuple[str, str]:
    """Allow the kiosk registered to this exact room, otherwise fall back to a user check."""
    if _kiosk_device(request, tenant_id, space_id):
        note_outsider("")
        return tenant_id, "KIOSK_DEVICE"
    return _authorize(request, tenant_id, allowed_roles)


def _session_email(request: Optional[Request]) -> Optional[str]:
    session = _current_session(request) if request is not None else None
    return str(session["email"]).strip().lower() if session and session.get("email") else None


METRICS_PATH = "/api/v1/ops/metrics"
BRANCH_HEADER = "x-branch"  # which branch the page shows, for requests whose address does not say it
BRANCHES_PATH = "/api/v1/branches/"


def _metrics_key(request: Request) -> bool:
    """The monitoring system has a key of its own (METRICS_TOKEN), good for nothing but the numbers."""
    key = os.getenv("METRICS_TOKEN", "").strip()
    return len(key) >= 16 and hmac.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {key}".encode())


def _check_branch(session: Dict[str, Any], path: str, is_read: bool) -> None:
    """Closed branches stay closed, and visitors from another branch only look."""
    if is_read and path.startswith(BRANCHES_PATH) or path.startswith(ACCOUNT_PATHS):
        return  # the list of branches is for everybody of the organisation
    if session.get("no_branch"):
        raise HTTPException(status_code=403, detail="This branch is not open to you. Ask its admin to add you.", headers={"X-Access-Reason": "branch-closed"})
    if session.get("visiting") and not (is_read and branches_.VISITORS_READ.match(path) or path == branches_.VISITORS_ASK):
        raise HTTPException(status_code=403, detail="You are looking around in this branch as a visitor. Only its own people can do that.", headers={"X-Access-Reason": "branch-visitor"})
    if session["role"] not in PLATFORM_ROLES and branches_.is_closed(store.organizations.get(session["tenant_id"], {})) and not (
        session["home_role"] == "CENTRAL_ADMIN" and session["home_tenant_id"] != session["tenant_id"]):
        raise HTTPException(status_code=403, detail="This branch is closed. Ask the admin of your organisation.", headers={"X-Access-Reason": "branch-closed"})


def require_access(request: Request) -> None:
    """Default-deny gate attached to every router, for reads as well as writes."""
    if not auth_manager.require_auth:
        return
    path = request.url.path
    is_read = request.method in ("GET", "HEAD", "OPTIONS")
    if is_read and path == METRICS_PATH and _metrics_key(request):
        return
    if is_read and (path in PUBLIC_PATHS or path.startswith("/kiosk/")):
        return
    if not is_read and path in AUTH_EXEMPT_MUTATION_PATHS:
        return
    session = _current_session(request)
    if session is not None:
        _check_branch(session, path, is_read)
        # A second check on the institution named in the address, so a new route cannot forget it.
        named = (request.path_params.get("target_tenant_id"), request.path_params.get("tenant_id"), request.query_params.get("tenant_id"))
        for tenant_id in filter(None, named):
            try:
                platform_gate(request, session, tenant_id, str(session["role"]), record=False)
                institution_parts.check_path(store, tenant_id, path)
            except (InstitutionClosedError, PermissionDeniedError) as exc:
                _handle_err(exc)
        return

    parts = path.strip("/").split("/")
    if path.startswith("/api/v1/kiosk/") and len(parts) > 4 and _kiosk_device(request, parts[3], parts[4]):
        return
    if is_read and path.startswith("/api/v1/stream/") and len(parts) > 3 and _kiosk_device(request, parts[3]):
        return
    key = _connector_key(request)  # for which institution it is good is checked by _authorize_device
    if key and (auth_manager.verify_connector_key(key) or auth_manager.sensor_key(key)) and (
        path in CONNECTOR_PATHS or CONNECTOR_PATH_PATTERN.match(path)
    ):
        return
    raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")


# Older name, still imported by the routers and tests.
require_mutation_auth = require_access
