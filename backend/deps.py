"""
OmniSpace Shared Runtime Dependencies & Service Composition (Step 5).

Centralizes typed settings, persistence pool, auth manager, Ed25519 license verifier,
GPU circuit-breaker adapter, distributed scheduler, domain engines, and FastAPI
auth/error dependencies for all bounded APIRouter modules.
"""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException, Request

from backend.auth import (
    AuthError,
    AuthManager,
    SESSION_COOKIE_NAME,
    load_local_dotenv,
)

from backend.config import OmniSpaceSettings, load_settings
from backend.connectors import CalendarICSConnector, QRPlaqueRenderer, WiFiSNMPCollector
from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    ZeroPIIViolationError,
)
from backend.engines import (
    AICopilotAgent,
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
from backend.governance import GovernanceEngine
from backend.gpu_adapter import SpatialGPUAdapter
from backend.licensing import Ed25519LicenseVerifier
from backend.logging_utils import get_json_logger
from backend.org_workspace import OrgWorkspaceEngine
from backend.persistence import PersistenceManager
from backend.pre_stage6_upgrades import (
    KioskActionEngine,
    RealtimeEventBroker,
    SLAEscalationAndShiftEngine,
    SustainabilityTelemetryEngine,
    VisitorGatepassAndParkingEngine,
)
from backend.scheduler import BackgroundJobScheduler
from backend.spatial_ai import SpatialAIEngine
from backend.stage6_hardening import (
    DatabaseBackupVerifier,
    NotificationDispatcher,
    SlidingWindowRateLimiter,
    build_cors_origins,
)
from backend.storage_connectors import StorageAndOrgProvisioningEngine
from backend.tenant_vault import TenantVaultEngine
from backend.vertical_blueprints import VerticalBlueprintEngine
from backend.voice_assistant import VoiceRecognitionEngine

load_local_dotenv()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
settings: OmniSpaceSettings = load_settings()
http_logger = get_json_logger("omnispace.http")

# Fail-closed startup security check (enforced outside dev/test runtime)
startup_security_report = settings.validate_startup_security()

# Initialize unified store & pooled persistence
store = OmniSpaceStore()
if settings.jwt_secret:
    store.secret_key = hmac.new(settings.jwt_secret.encode(), b"omnispace-signing-v1", hashlib.sha256).hexdigest()
persistence = PersistenceManager(
    database_url=settings.database_url,
    sqlite_path=settings.sqlite_path or None,
    redis_url=settings.redis_url,
    pool_min_size=settings.db_pool_min_size,
    pool_max_size=settings.db_pool_max_size,
    pool_timeout=settings.db_pool_timeout_seconds,
)
if not persistence.load_store(store):
    persistence.save_store(store)

auth_manager = AuthManager(persistence, require_auth_default=settings.require_auth)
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

rbac = RBACEnforcer(store)
hierarchy_engine = HierarchyCascadeEngine(store, rbac)
grid_engine = GridBuilderNormalizer(store, rbac)
etl_engine = SanitizedETLWorker(store)
scheduler_engine = PriorityPreemptionScheduler(store, rbac)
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
tenant_vault = TenantVaultEngine(store)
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
db_backup_verifier = DatabaseBackupVerifier(store, persistence)
notification_dispatcher = NotificationDispatcher(store, realtime_broker)
voice_engine = VoiceRecognitionEngine(
    store, rbac, copilot_agent, scheduler_engine, telemetry_engine, asset_wo_engine, bms_engine
)

CORS_ALLOWED_ORIGINS = build_cors_origins()


def _run_sla_job() -> Dict[str, Any]:
    escalated_total = 0
    for tid in list(store.organizations.keys()):
        res = sla_engine.run_sla_watchdog(tid)
        escalated_total += len(res.get("escalations") or res.get("escalated") or [])
    return {"tenants_checked": len(store.organizations), "escalated": escalated_total}


def _run_ghost_job() -> Dict[str, Any]:
    findings_total = 0
    for tid in list(store.organizations.keys()):
        res = telemetry_engine.run_ghost_room_evaluation(tid)
        findings_total += len(res.get("evaluated_ghosts") or [])
    return {"tenants_checked": len(store.organizations), "findings": findings_total}


def _run_daily_backup_job() -> Dict[str, Any]:
    snap = db_backup_verifier.create_snapshot(role="CENTRAL_ADMIN", label="scheduled_daily")
    restore = db_backup_verifier.verify_restore(role="CENTRAL_ADMIN", snapshot_id=snap["snapshot_id"])
    return {"snapshot_id": snap["snapshot_id"], "restore_verified": restore.get("verified", False)}


background_scheduler = BackgroundJobScheduler(
    persistence,
    sla_runner=_run_sla_job,
    ghost_runner=_run_ghost_job,
    backup_runner=_run_daily_backup_job,
    sla_interval_seconds=settings.scheduler_sla_interval_seconds,
    ghost_interval_seconds=settings.scheduler_ghost_interval_seconds,
    backup_interval_seconds=settings.scheduler_backup_interval_seconds,
    enabled=settings.enable_embedded_scheduler,
)


def _handle_err(exc: Exception) -> None:
    if isinstance(exc, AuthError):
        raise HTTPException(status_code=401, detail=str(exc))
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
    if isinstance(exc, BMSOccupancyGuardError):
        raise HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, DisclaimerRequiredError):
        raise HTTPException(status_code=428, detail=str(exc))
    if isinstance(exc, CopilotDisabledError):
        raise HTTPException(status_code=503, detail=str(exc))
    raise HTTPException(status_code=400, detail=str(exc))


def _current_session(request: Request) -> Optional[Dict[str, Any]]:
    return auth_manager.get_session_from_headers_and_cookies(
        request.headers.get("authorization"),
        request.cookies.get(SESSION_COOKIE_NAME),
    )


def _resolve_actor(request: Request, tenant_id: str, role: str) -> Tuple[str, str]:
    return auth_manager.resolve_actor(_current_session(request), tenant_id, role)


AUTH_EXEMPT_MUTATION_PATHS = {
    "/api/auth/logout",
    "/api/auth/refresh",
    "/api/auth/revoke",
    "/api/v1/auth/logout",
    "/api/v1/auth/refresh",
    "/api/v1/auth/revoke",
}


def require_mutation_auth(request: Request) -> None:
    """
    Step 1: Default-deny mutation dependency attached at the router/application layer.
    When REQUIRE_AUTH=true, every mutating HTTP request (POST/PUT/PATCH/DELETE) must
    present a valid JWT session, a valid scoped X-Kiosk-Token, or a valid X-Connector-Key.
    """
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if not auth_manager.require_auth:
        return
    path = request.url.path
    if path in AUTH_EXEMPT_MUTATION_PATHS:
        return

    # 1. Valid JWT user session
    if _current_session(request) is not None:
        return

    # 2. Valid scoped Kiosk Device Token on kiosk routes
    kiosk_token = request.headers.get("x-kiosk-token")
    if kiosk_token and path.startswith("/api/v1/kiosk/"):
        parts = path.strip("/").split("/")
        # /api/v1/kiosk/{tenant_id}/{space_id}/...
        exp_tid = parts[3] if len(parts) > 3 else None
        exp_sid = parts[4] if len(parts) > 4 else None
        if auth_manager.verify_kiosk_device_token(
            kiosk_token, expected_tenant_id=exp_tid, expected_space_id=exp_sid
        ):
            return

    # 3. Valid X-Connector-Key on telemetry/connector ingestion routes
    conn_key = request.headers.get("x-connector-key")
    if conn_key and (
        path.startswith("/api/v1/connectors/") or path.startswith("/api/v1/telemetry/webhook")
    ):
        if auth_manager.verify_connector_key(conn_key):
            return

    raise HTTPException(
        status_code=401,
        detail="Authentication required for mutating endpoints (default-deny policy).",
    )
