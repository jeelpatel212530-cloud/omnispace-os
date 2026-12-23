"""
OmniSpace Unified Full-Stack FastAPI Application (Phases 1-6).

Serves:
- All REST API endpoints across Phases 1-6 under /api/v1/
- Real-time Server-Sent Events (SSE) stream at /api/v1/stream
- Complete interactive 6-Phase Web App UI at /
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.auth import (
    AuthError,
    AuthManager,
    REFRESH_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    STATE_COOKIE_NAME,
    load_local_dotenv,
)
from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    ZeroPIIViolationError,
)
from backend.persistence import PersistenceManager

load_local_dotenv()
from backend.engines import (
    AICopilotAgent,
    AdapterRegistry,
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
    STATUTORY_EMERGENCY_DISCLAIMER,
    SafeguardedBMSController,
    SanitizedETLWorker,
    SpaceHoardingBroker,
    TelemetryAndGhostRoomEngine,
)
from backend.connectors import (
    CalendarICSConnector,
    QRPlaqueRenderer,
    WiFiSNMPCollector,
)
from backend.governance import GovernanceEngine
from backend.tenant_vault import TenantVaultEngine
from backend.storage_connectors import StorageAndOrgProvisioningEngine
from backend.org_workspace import OrgWorkspaceEngine
from backend.spatial_ai import SpatialAIEngine
from backend.vertical_blueprints import VerticalBlueprintEngine
from backend.pre_stage6_upgrades import (
    KioskActionEngine,
    RealtimeEventBroker,
    SLAEscalationAndShiftEngine,
    SustainabilityTelemetryEngine,
    VisitorGatepassAndParkingEngine,
)
from backend.stage6_hardening import (
    DatabaseBackupVerifier,
    NotificationDispatcher,
    SlidingWindowRateLimiter,
    apply_security_headers,
    build_cors_origins,
)
from backend.voice_assistant import VoiceRecognitionEngine

# Initialize unified store with Double-Safety Persistence (Neon PostgreSQL + SQLite fallback)
store = OmniSpaceStore()
persistence = PersistenceManager()
if not persistence.load_store(store):
    persistence.save_store(store)
auth_manager = AuthManager(persistence)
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

app = FastAPI(
    title="OmniSpace Institutional Operating System (6-Phase Unified Web App)",
    version="1.0.0",
)

CORS_ALLOWED_ORIGINS = build_cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Connector-Key", "X-Requested-With"],
)


@app.middleware("http")
async def security_headers_and_rate_limit(request: Request, call_next):
    client_ip = (
        request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    rl = rate_limiter.check(client_ip, request.url.path, request.method)
    if not rl["allowed"]:
        resp = JSONResponse(
            status_code=429,
            content={
                "detail": f"Rate limit exceeded for '{rl['bucket']}' bucket. Retry after {rl['reset_in']}s.",
                "retry_after_seconds": rl["reset_in"],
            },
        )
        resp.headers["Retry-After"] = str(rl["reset_in"])
        resp.headers["X-RateLimit-Limit"] = str(rl["limit"])
        resp.headers["X-RateLimit-Remaining"] = "0"
        apply_security_headers(resp, is_https=is_https)
        return resp

    response = await call_next(request)
    if not rl.get("exempt"):
        response.headers["X-RateLimit-Limit"] = str(rl["limit"])
        response.headers["X-RateLimit-Remaining"] = str(rl["remaining"])
        response.headers["X-RateLimit-Reset"] = str(rl["reset_in"])
    apply_security_headers(response, is_https=is_https)
    return response


@app.middleware("http")
async def auto_persist_mutations(request: Request, call_next):
    response = await call_next(request)
    if request.method in ("POST", "PATCH", "PUT", "DELETE") and 200 <= response.status_code < 300:
        if not request.url.path.endswith("/persistence/reset"):
            persistence.save_store(store)
    return response

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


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


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class ZoneCascadeReq(BaseModel):
    tenant_id: str
    role: str
    status: str  # ACTIVE | MAINTENANCE_CLOSED


class GuestTokenReq(BaseModel):
    tenant_id: str
    role: str
    room_scope: List[str]
    ttl_minutes: int = 120
    label: str = "Visiting Faculty"


class OrgSettingsReq(BaseModel):
    tenant_id: str
    deployment_tier: Optional[str] = None
    wifi_polling_enabled: Optional[bool] = None
    ai_copilot_mode: Optional[str] = None


class GridSpaceReq(BaseModel):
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


class ETLReq(BaseModel):
    tenant_id: str
    csv_text: str


class ScheduleBookReq(BaseModel):
    tenant_id: str
    role: str
    course_code: str
    min_capacity: int
    priority_weight: int = 50
    buffer_mins: int = 10
    require_projector: bool = True
    require_exam_grade: bool = False
    preferred_space_id: Optional[str] = None


class QRActionReq(BaseModel):
    tenant_id: str
    role: str
    space_id: str
    action: str  # CHECK_IN | CLAIM_ADHOC | EARLY_RELEASE
    reason_code: str = "FINISHED_EARLY"


class BuildingModeReq(BaseModel):
    tenant_id: str
    operational_mode: str  # BASELINE_ONLY | SHADOW_RECOMMEND | ACTIVE_RELEASE


class WorkOrderReq(BaseModel):
    tenant_id: str
    role: str
    space_id: str
    description: str
    asset_id: Optional[str] = None


class CopilotChatReq(BaseModel):
    tenant_id: str
    role: str
    prompt: str


class BMSUnlockReq(BaseModel):
    tenant_id: str
    role: str
    pilot_ref: str = "PILOT-EAST-BLOCK-2026"


class MigrationReq(BaseModel):
    tenant_id: str
    role: str
    target_tier: str = "BYOC"


class ICSImportReq(BaseModel):
    tenant_id: str
    role: str
    ics_text: Optional[str] = None
    ics_url: Optional[str] = None
    source_label: str = "google_calendar_ics"
    default_priority: int = 50


class APMappingReq(BaseModel):
    tenant_id: str
    role: str
    ap_id: str
    space_id: str


class PilotSpotCheckReq(BaseModel):
    tenant_id: str
    role: str
    space_id: str
    manual_spot_check_empty: bool
    wasted_hours_recovered: float = 1.5


class QRScanReq(BaseModel):
    tenant_id: str
    role: str
    qr_payload: str
    action: str = "CHECK_IN"  # CHECK_IN | CLAIM_ADHOC | EARLY_RELEASE
    reason_code: str = "FINISHED_EARLY"


# ------------------------------------------------------------------
# Frontend Entry & Health
# ------------------------------------------------------------------
@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(
        str(FRONTEND_DIR / "index.html"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


class UserRoleUpdateReq(BaseModel):
    role: str
    tenant_id: Optional[str] = None


class RoleVisibilityReq(BaseModel):
    show_role_publicly: bool


@app.get("/api/health")
def health(request: Request) -> Dict[str, Any]:
    return {
        "status": "ok",
        "app": "OmniSpace Unified 6-Phase Web App",
        "persistence": persistence.status(),
        "auth": auth_manager.status_summary(str(request.base_url)),
        "ai_copilot": copilot_agent.gemini_status(),
        "voice_assistant": {
            "enabled": True,
            "tiers_supported": ["SAAS", "BYOC", "ON_PREM"],
            "wake_word_default": "hey omnispace",
            "adapters": {
                t: VoiceRecognitionEngine.describe_tier_voice_adapter(t)
                for t in ("SAAS", "BYOC", "ON_PREM")
            },
        },
        "connectors": {
            "calendar_ics": True,
            "qr_plaques_svg_png": True,
            "wifi_snmp_collector": True,
            "connector_key_required": bool(os.getenv("CONNECTOR_API_KEY", "").strip()),
        },
    }


# ------------------------------------------------------------------
# Google OAuth 2.0 (OIDC) & Self-Issued JWT Session Endpoints
# ------------------------------------------------------------------
@app.get("/api/auth/status")
def auth_status(request: Request) -> Dict[str, Any]:
    return auth_manager.status_summary(str(request.base_url))


@app.get("/api/auth/login")
def auth_login(request: Request) -> RedirectResponse:
    if not auth_manager.is_configured():
        return RedirectResponse(url="/?auth_error=Google+OAuth+is+not+configured+yet", status_code=302)
    state = secrets.token_urlsafe(24)
    redirect_uri = auth_manager.resolve_redirect_uri(str(request.base_url))
    login_url = auth_manager.build_login_url(state=state, redirect_uri=redirect_uri)
    resp = RedirectResponse(url=login_url, status_code=302)
    is_https = redirect_uri.startswith("https://")
    resp.set_cookie(
        key=STATE_COOKIE_NAME,
        value=state,
        max_age=600,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    return resp


@app.get("/api/auth/callback")
def auth_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
) -> RedirectResponse:
    if error:
        return RedirectResponse(url=f"/?auth_error={urllib.parse.quote(error)}", status_code=302)
    expected_state = request.cookies.get(STATE_COOKIE_NAME)
    if not code or not state or not expected_state or not secrets.compare_digest(state, expected_state):
        return RedirectResponse(url="/?auth_error=Invalid+OAuth+state+or+missing+code", status_code=302)
    redirect_uri = auth_manager.resolve_redirect_uri(str(request.base_url))
    try:
        profile = auth_manager.exchange_code_for_profile(code=code, redirect_uri=redirect_uri)
        user = auth_manager.upsert_login_user(profile)
        jwt_token = auth_manager.issue_session_token(user)
        refresh_token = auth_manager.issue_refresh_token(user)
        store.emit_event(user["tenant_id"], "USER_SSO_LOGIN", {"role": user["role"], "provider": "google_oidc"})
        resp = RedirectResponse(url="/?auth=success", status_code=302)
        is_https = redirect_uri.startswith("https://")
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=jwt_token,
            max_age=86400 * 7,
            path="/",
            httponly=True,
            samesite="lax",
            secure=is_https,
        )
        resp.set_cookie(
            key=REFRESH_COOKIE_NAME,
            value=refresh_token,
            max_age=86400 * 30,
            path="/api/auth",
            httponly=True,
            samesite="lax",
            secure=is_https,
        )
        resp.delete_cookie(STATE_COOKIE_NAME, path="/")
        return resp
    except Exception as exc:
        return RedirectResponse(url=f"/?auth_error={urllib.parse.quote(str(exc)[:180])}", status_code=302)


class RoleSwitchToggleReq(BaseModel):
    enabled: bool


@app.get("/api/auth/me")
def auth_me(request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    return {
        "authenticated": session is not None,
        "user": session,
        "auth_configured": auth_manager.is_configured(),
        "require_auth": auth_manager.require_auth,
        "role_switch": auth_manager.get_role_switch_policy(session),
    }


@app.patch("/api/auth/me/role-switch")
def auth_toggle_role_switch(req: RoleSwitchToggleReq, request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Sign in required to toggle Master Role-Switch mode.")
    try:
        policy = auth_manager.set_role_switch_enabled(session, req.enabled)
        store.emit_event(
            session.get("tenant_id", "horizon-univ"),
            "MASTER_ROLE_SWITCH_TOGGLED",
            {"verified_role": session.get("role"), "enabled": policy["enabled"]},
        )
        return {"role_switch": policy}
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/auth/me/visibility")
def auth_update_my_visibility(req: RoleVisibilityReq, request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Sign in required to update role visibility.")
    updated = persistence.update_user_visibility(session["email"], req.show_role_publicly)
    if not updated:
        raise HTTPException(status_code=404, detail="User record not found.")
    return {"user": updated}


@app.get("/api/auth/directory")
def auth_org_directory(request: Request, tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        session = _current_session(request)
        # Non-admin signed-in users can only view their own organization's directory;
        # Master Owner / Master Admin with role-switch enabled may inspect any tenant.
        can_cross_tenant = bool(
            session
            and (
                session.get("role") == "CENTRAL_ADMIN"
                or (
                    session.get("role") in ("MASTER_OWNER", "MASTER_ADMIN")
                    and auth_manager.is_role_switch_enabled(session.get("email", ""))
                )
            )
        )
        if session and not can_cross_tenant:
            tenant_id = session.get("tenant_id", tenant_id)
        store._assert_tenant(tenant_id)
        return {
            "tenant_id": tenant_id,
            "members": auth_manager.get_org_directory(tenant_id, viewer_session=session),
        }
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/auth/logout")
def auth_logout(request: Request) -> JSONResponse:
    auth_hdr = request.headers.get("authorization")
    bearer = auth_hdr[7:].strip() if auth_hdr and auth_hdr.lower().startswith("bearer ") else None
    revoked_access = auth_manager.revoke_jwt(bearer or request.cookies.get(SESSION_COOKIE_NAME), reason="logout")
    revoked_refresh = auth_manager.revoke_jwt(request.cookies.get(REFRESH_COOKIE_NAME), reason="logout")
    resp = JSONResponse({
        "status": "logged_out",
        "revoked_access_token": revoked_access,
        "revoked_refresh_token": revoked_refresh,
    })
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    resp.delete_cookie(REFRESH_COOKIE_NAME, path="/api/auth")
    return resp


class RefreshTokenReq(BaseModel):
    refresh_token: Optional[str] = None


@app.post("/api/auth/refresh")
def auth_refresh_session(request: Request, req: Optional[RefreshTokenReq] = None) -> JSONResponse:
    token = (req.refresh_token if req else None) or request.cookies.get(REFRESH_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Missing refresh token.")
    try:
        rotated = auth_manager.refresh_session(token)
        is_https = (
            request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").lower() == "https"
        )
        resp = JSONResponse({
            "status": "refreshed",
            "access_token": rotated["access_token"],
            "refresh_token": rotated["refresh_token"],
            "user": rotated["user"],
        })
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=rotated["access_token"],
            max_age=86400 * 7,
            path="/",
            httponly=True,
            samesite="lax",
            secure=is_https,
        )
        resp.set_cookie(
            key=REFRESH_COOKIE_NAME,
            value=rotated["refresh_token"],
            max_age=86400 * 30,
            path="/api/auth",
            httponly=True,
            samesite="lax",
            secure=is_https,
        )
        return resp
    except Exception as exc:
        _handle_err(exc)


class RevokeTokenReq(BaseModel):
    token: Optional[str] = None
    reason: str = "manual_revoke"


@app.post("/api/auth/revoke")
def auth_revoke_token(request: Request, req: Optional[RevokeTokenReq] = None) -> Dict[str, Any]:
    auth_hdr = request.headers.get("authorization")
    bearer = auth_hdr[7:].strip() if auth_hdr and auth_hdr.lower().startswith("bearer ") else None
    target = (req.token if req else None) or bearer or request.cookies.get(SESSION_COOKIE_NAME)
    revoked = auth_manager.revoke_jwt(target, reason=(req.reason if req else "manual_revoke"))
    return {"revoked": revoked}


@app.get("/api/auth/users")
def auth_list_users(request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    if not session or session.get("role") != "CENTRAL_ADMIN":
        raise HTTPException(status_code=403, detail="CENTRAL_ADMIN session required to view users.")
    return {"users": persistence.list_users()}


@app.patch("/api/auth/users/{email}")
def auth_update_user_role(email: str, req: UserRoleUpdateReq, request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    if not session or session.get("role") != "CENTRAL_ADMIN":
        raise HTTPException(status_code=403, detail="CENTRAL_ADMIN session required to update roles.")
    try:
        if req.tenant_id:
            store._assert_tenant(req.tenant_id)
        updated = auth_manager.update_user_role(email, req.role, req.tenant_id)
        return {"user": updated}
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/persistence/status")
def persistence_status() -> Dict[str, Any]:
    return persistence.status()


@app.post("/api/v1/persistence/reset")
def persistence_reset() -> Dict[str, Any]:
    persistence.reset_store(store)
    return {"status": "reset_complete", "persistence": persistence.status()}


# ------------------------------------------------------------------
# Unified State Snapshot (RLS-scoped by tenant_id)
# ------------------------------------------------------------------
@app.get("/api/v1/state")
def get_state(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        org = store._assert_tenant(tenant_id)
        return {
            "persistence": persistence.status(),
            "ai_copilot": copilot_agent.gemini_status(),
            "organizations": list(store.organizations.values()),
            "active_org": org,
            "adapters": AdapterRegistry.describe_tier(
                org["deployment_tier"], org["ai_copilot_mode"], org["wifi_polling_enabled"]
            ),
            "buildings": [store.enrich_building(b) for b in store.list_by_tenant(store.buildings, tenant_id)],
            "building_transit_matrix": [t for t in store.building_transit_matrix if t["tenant_id"] == tenant_id],
            "floors": store.list_by_tenant(store.floors, tenant_id),
            "zones": store.list_by_tenant(store.zones, tenant_id),
            "spaces": store.get_enriched_spaces(tenant_id),
            "schedules": store.list_by_tenant(store.schedules, tenant_id),
            "assets": store.list_by_tenant(store.assets, tenant_id),
            "work_orders": store.list_by_tenant(store.work_orders, tenant_id),
            "predictive_alerts": [a for a in store.predictive_alerts if a["tenant_id"] == tenant_id],
            "override_events": [o for o in store.override_events if o["tenant_id"] == tenant_id][:12],
            "overflow_pool": [p for p in store.overflow_pool if p["tenant_id"] == tenant_id],
            "guest_tokens": store.list_by_tenant(store.guest_tokens, tenant_id),
            "events": [e for e in store.event_feed if e["tenant_id"] == tenant_id][:20],
            "copilot_audit": [c for c in store.copilot_audit if c["tenant_id"] == tenant_id][:12],
            "voice_config": voice_engine.get_config(tenant_id, mask_secrets=True),
            "voice_audit": [v for v in store.voice_audit_log if v["tenant_id"] == tenant_id][:12],
        }
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 1 Endpoints: Org/Adapters, Hierarchy Cascade, Guest Tokens
# ------------------------------------------------------------------
@app.patch("/api/v1/organization/settings")
def update_org_settings(req: OrgSettingsReq) -> Dict[str, Any]:
    try:
        org = store._assert_tenant(req.tenant_id)
        if req.deployment_tier:
            org["deployment_tier"] = req.deployment_tier.upper()
        if req.wifi_polling_enabled is not None:
            org["wifi_polling_enabled"] = req.wifi_polling_enabled
        if req.ai_copilot_mode:
            org["ai_copilot_mode"] = req.ai_copilot_mode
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


@app.post("/api/v1/hierarchy/zones/{zone_id}/status")
def cascade_zone(zone_id: str, req: ZoneCascadeReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return hierarchy_engine.set_zone_status(tenant_id, role, zone_id, req.status)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/auth/guest-tokens")
def create_guest_token(req: GuestTokenReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return rbac.issue_guest_token(tenant_id, role, req.room_scope, req.ttl_minutes, req.label)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 2 Endpoints: Grid Builder, Sanitized Legacy ETL, Scheduler
# ------------------------------------------------------------------
@app.post("/api/v1/grid-builder/spaces")
def publish_grid_space(req: GridSpaceReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return grid_engine.add_grid_space(
            tenant_id, role, req.code, req.name, req.type,
            req.capacity, req.x, req.y, req.w, req.h, req.has_projector, req.exam_grade,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/etl/sanitize-csv")
def run_sanitized_etl(req: ETLReq) -> Dict[str, Any]:
    try:
        return etl_engine.sanitize_csv(req.tenant_id, req.csv_text)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/scheduler/book")
def book_schedule(req: ScheduleBookReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return scheduler_engine.book_with_preemption(
            tenant_id, role, req.course_code, req.min_capacity,
            req.priority_weight, req.buffer_mins, req.require_projector,
            req.require_exam_grade, req.preferred_space_id,
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 3 Endpoints: QR Plaques, Zero-PII IoT Webhooks, Ghost Engine
# ------------------------------------------------------------------
@app.get("/api/v1/telemetry/qr/{space_id}")
def get_qr_plaque(space_id: str, tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return telemetry_engine.generate_qr_token(tenant_id, space_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/telemetry/qr-action")
def perform_qr_action(req: QRActionReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        res = telemetry_engine.qr_action(tenant_id, role, req.space_id, req.action, req.reason_code)
        # Automatic Phase 4 EQUIPMENT_FAULT hook
        if req.action == "EARLY_RELEASE" and req.reason_code == "EQUIPMENT_FAULT":
            wo = asset_wo_engine.create_work_order(
                tenant_id, role, req.space_id,
                f"Auto-triggered by Instructor Early Release (EQUIPMENT_FAULT)",
                source="EQUIPMENT_FAULT_HOOK",
            )
            res["auto_work_order"] = wo
        return res
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/telemetry/webhook")
def ingest_webhook(payload: Dict[str, Any], tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return telemetry_engine.ingest_iot_webhook(tenant_id, payload)
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/buildings/{building_id}/mode")
def set_building_mode(building_id: str, req: BuildingModeReq) -> Dict[str, Any]:
    try:
        bldg = store.get_by_tenant(store.buildings, req.tenant_id, building_id)
        bldg["operational_mode"] = req.operational_mode
        store.emit_event(req.tenant_id, "BUILDING_MODE_CHANGED", {"building": bldg["name"], "mode": req.operational_mode})
        return bldg
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/buildings/{building_id}/wayfinding")
def get_building_wayfinding(building_id: str, tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return store.get_building_wayfinding(tenant_id, building_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/spaces/{space_id}/navigation")
def get_space_navigation(space_id: str, tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return store.get_space_navigation(tenant_id, space_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/telemetry/evaluate-ghosts")
def evaluate_ghosts(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        res = telemetry_engine.run_ghost_room_evaluation(tenant_id)
        actions = res.get("actions") or res.get("evaluated") or []
        if actions:
            notification_dispatcher.dispatch(
                tenant_id,
                "GHOST_ROOM_RELEASED",
                f"Ghost-Room Evaluation ({len(actions)} space(s))",
                f"Ghost-room engine processed {len(actions)} candidate room(s) for tenant {tenant_id}.",
                data={"count": len(actions), "actions": actions[:5]},
                severity="WARNING",
            )
        return res
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 4 Endpoints: Asset Runtime Tick, Work Orders, Routing View
# ------------------------------------------------------------------
@app.post("/api/v1/assets/runtime-tick")
def trigger_runtime_tick(tenant_id: str = Query("horizon-univ"), hours: float = Query(25.0)) -> Dict[str, Any]:
    try:
        return asset_wo_engine.run_runtime_tick(tenant_id, hours)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/work-orders")
def create_wo(req: WorkOrderReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return asset_wo_engine.create_work_order(tenant_id, role, req.space_id, req.description, req.asset_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/work-orders/{ticket_id}/resolve")
def resolve_wo(ticket_id: str, request: Request, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, tenant_id, role)
        return asset_wo_engine.resolve_work_order(tenant_id, role, ticket_id)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 5 Endpoints: AI Co-Pilot, Analytics Models, BMS, Triage
# ------------------------------------------------------------------
@app.post("/api/v1/copilot/chat")
def copilot_chat(req: CopilotChatReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return copilot_agent.chat(tenant_id, role, req.prompt)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/analytics/space-hoarding")
def run_hoarding(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return hoarding_engine.analyze_and_release(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/analytics/right-sizing")
def get_right_sizing(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return right_sizing_engine.generate_recommendations(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/bms/evaluate")
def eval_bms(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return bms_engine.evaluate_savings(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/bms/unlock")
def unlock_bms(req: BMSUnlockReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return bms_engine.unlock_automation(tenant_id, role, req.pilot_ref)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/bms/spaces/{space_id}/throttle")
def throttle_bms(space_id: str, request: Request, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, tenant_id, role)
        return bms_engine.throttle_space(tenant_id, role, space_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/triage/disclaimer")
def triage_disclaimer() -> Dict[str, str]:
    return {"statutory_disclaimer": STATUTORY_EMERGENCY_DISCLAIMER}


@app.get("/api/v1/triage/overlay")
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


# ------------------------------------------------------------------
# Phase 6 Endpoints: Cross-Tier Migration & Pilot Audit Report
# ------------------------------------------------------------------
@app.post("/api/v1/migration/snapshot")
def migration_snapshot(req: MigrationReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return phase6_engine.generate_encrypted_migration_snapshot(tenant_id, role, req.target_tier)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/pilot/audit-report")
def pilot_audit_report(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return phase6_engine.generate_pilot_audit_report(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/pilot/spot-check")
def log_pilot_spot_check(req: PilotSpotCheckReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return wifi_snmp_collector.record_pilot_spot_check(
            tenant_id, role, req.space_id, req.manual_spot_check_empty, req.wasted_hours_recovered,
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Stage 4 Endpoints: Google Calendar/ICS Sync, Printable QR Plaques, SNMP/Wi-Fi
# ------------------------------------------------------------------
@app.post("/api/v1/connectors/calendar/ics-import")
def import_calendar_ics(req: ICSImportReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        raw_ics = (req.ics_text or "").strip()
        if not raw_ics and req.ics_url:
            raw_ics = calendar_connector.fetch_ics_url(req.ics_url)
        if not raw_ics:
            raise ValueError("Provide either 'ics_text' or 'ics_url'.")
        return calendar_connector.import_ics(
            tenant_id, role, raw_ics, source_label=req.source_label, default_priority=req.default_priority,
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/connectors/calendar/export.ics")
def export_calendar_ics(tenant_id: str = Query("horizon-univ")) -> Response:
    try:
        ics_data = calendar_connector.export_tenant_ics(tenant_id)
        return Response(
            content=ics_data,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="omnispace-{tenant_id}.ics"'},
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/connectors/qr-scan")
def scan_qr_code(req: QRScanReq, request: Request) -> Dict[str, Any]:
    """Dedicated Home Page QR Scanner endpoint (Admin, Faculty, Managers only)."""
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        qr_plaque_renderer.assert_can_scan(role)
        sp = qr_plaque_renderer.resolve_qr_scan_payload(tenant_id, req.qr_payload)
        res = telemetry_engine.qr_action(tenant_id, role, sp["space_id"], req.action, req.reason_code)
        if req.action == "EARLY_RELEASE" and req.reason_code == "EQUIPMENT_FAULT":
            wo = asset_wo_engine.create_work_order(
                tenant_id, role, sp["space_id"],
                "Auto-triggered by Dedicated QR Scanner (EQUIPMENT_FAULT)",
                source="EQUIPMENT_FAULT_HOOK",
            )
            res["auto_work_order"] = wo
        res["space_id"] = sp["space_id"]
        res["scanned_payload"] = req.qr_payload.strip()
        res["scanned_by_role"] = role
        return res
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/connectors/qr-plaque/{space_id}.svg")
def get_qr_plaque_svg(
    space_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Response:
    try:
        tenant_id, resolved_role = _resolve_actor(request, tenant_id, role)
        svg = qr_plaque_renderer.render_door_plaque_svg(tenant_id, space_id, str(request.base_url), role=resolved_role)
        return Response(content=svg, media_type="image/svg+xml; charset=utf-8")
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/connectors/qr-plaque/{space_id}.png")
def get_qr_plaque_png(
    space_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Response:
    try:
        tenant_id, resolved_role = _resolve_actor(request, tenant_id, role)
        png = qr_plaque_renderer.render_door_plaque_png(tenant_id, space_id, str(request.base_url), role=resolved_role)
        return Response(
            content=png,
            media_type="image/png",
            headers={"Content-Disposition": f'inline; filename="omnispace-{space_id}-qr.png"'},
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/connectors/qr-plaques/sheet.html")
def get_qr_plaques_sheet(
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    building_id: Optional[str] = Query(None),
    role: str = Query("CENTRAL_ADMIN"),
) -> HTMLResponse:
    try:
        tenant_id, resolved_role = _resolve_actor(request, tenant_id, role)
        doc = qr_plaque_renderer.render_block_plaques_html(
            tenant_id, str(request.base_url), building_id, role=resolved_role
        )
        return HTMLResponse(content=doc)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/connectors/wifi-snmp/mappings")
def list_wifi_snmp_mappings(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return {"tenant_id": tenant_id, "mappings": wifi_snmp_collector.list_ap_mappings(tenant_id)}
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/connectors/wifi-snmp/mappings")
def upsert_wifi_snmp_mapping(req: APMappingReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return wifi_snmp_collector.upsert_ap_mapping(tenant_id, role, req.ap_id, req.space_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/connectors/wifi-snmp/ingest")
def ingest_wifi_snmp(payload: Dict[str, Any], request: Request, tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return wifi_snmp_collector.ingest_ap_readings(
            tenant_id, payload, connector_key=request.headers.get("x-connector-key"),
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/connectors/wifi-snmp/collector-script")
def download_snmp_collector_script(request: Request, tenant_id: str = Query("horizon-univ")) -> PlainTextResponse:
    try:
        script = wifi_snmp_collector.generate_collector_script(tenant_id, str(request.base_url))
        return PlainTextResponse(
            content=script,
            media_type="text/x-python; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="omnispace_snmp_collector_{tenant_id}.py"'},
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Master Owner, Platform Governance & Organisation Isolation Endpoints
# ------------------------------------------------------------------
class PlatformAdminCreateReq(BaseModel):
    role: str = "MASTER_OWNER"
    display_name: str
    admin_type: str = "PLATFORM_ADMIN"  # PLATFORM_ADMIN | ON_PREM_ADMIN
    org_id: str = "horizon-univ"
    deployment_scope: str = "Platform Infrastructure"
    email: str = ""
    phone: str = ""
    share_email_with_owner: bool = False
    share_contact_with_owner: bool = False


class PlatformAdminStatusReq(BaseModel):
    role: str = "MASTER_OWNER"
    status: str  # ACTIVE | SUSPENDED


class PlatformAdminPrivacyReq(BaseModel):
    role: str = "PLATFORM_ADMIN"
    share_email_with_owner: Optional[bool] = None
    share_contact_with_owner: Optional[bool] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    residential_address: Optional[str] = None


class ServiceProviderTeamReq(BaseModel):
    role: str = "MASTER_OWNER"
    display_name: str
    title: str = "Authorised Service Provider Specialist"


class OrgWorkspaceUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    workspace_name: Optional[str] = None
    internal_notes: Optional[str] = None


class OrgMemberCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    display_name: str
    email: str
    member_role: str = "INSTRUCTOR"  # CENTRAL_ADMIN | FACILITY_MANAGER | INSTRUCTOR | STANDARD_USER
    department: str = "General"
    custom_permissions: Optional[List[str]] = None


class OrgMemberUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    member_role: Optional[str] = None
    permissions: Optional[List[str]] = None
    department: Optional[str] = None


class AppointServiceProviderReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    provider_id: str
    granted_permissions: List[str]
    appointed_by: str = "Organisation Admin"


class BadgeLogoUpdateReq(BaseModel):
    role: str = "MASTER_OWNER"
    logo_url: str
    emblem_name: Optional[str] = None


class MasterAdminCreateReq(BaseModel):
    role: str = "MASTER_OWNER"
    display_name: str
    email: str = ""
    title: str = "Chosen Master Admin — Service Provider Team"


class MasterAdminStatusReq(BaseModel):
    role: str = "MASTER_OWNER"
    status: str  # ACTIVE | SUSPENDED


@app.get("/api/v1/governance/personal-control")
def get_personal_admin_control(request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.get_personal_admin_control(resolved_role)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/master-admins")
def add_master_admin(req: MasterAdminCreateReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.add_master_admin(resolved_role, req.display_name, req.email, req.title)
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/governance/master-admins/{master_admin_id}/status")
def update_master_admin_status(master_admin_id: str, req: MasterAdminStatusReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.update_master_admin_status(resolved_role, master_admin_id, req.status)
    except Exception as exc:
        _handle_err(exc)


@app.delete("/api/v1/governance/master-admins/{master_admin_id}")
def remove_master_admin(master_admin_id: str, request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.remove_master_admin(resolved_role, master_admin_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/governance/master-owner/dashboard")
def get_master_owner_dashboard(request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.get_master_owner_dashboard(resolved_role)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/platform-admins")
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


@app.patch("/api/v1/governance/platform-admins/{admin_id}/status")
def update_platform_admin_status(admin_id: str, req: PlatformAdminStatusReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.update_platform_admin_status(resolved_role, admin_id, req.status)
    except Exception as exc:
        _handle_err(exc)


@app.delete("/api/v1/governance/platform-admins/{admin_id}")
def remove_platform_admin(admin_id: str, request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.remove_platform_admin(resolved_role, admin_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/governance/platform-admins/{admin_id}/self-privacy")
def get_admin_self_privacy(admin_id: str, request: Request, role: str = Query("PLATFORM_ADMIN")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.get_admin_self_profile(resolved_role, admin_id)
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/governance/platform-admins/{admin_id}/privacy")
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
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/master-owner/guard")
def test_master_owner_immutability(request: Request, role: str = Query("PLATFORM_ADMIN"), action: str = Query("demote")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        governance_engine.attempt_modify_master_owner(resolved_role, action)
        return {"allowed": False}
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/service-provider-team")
def add_service_provider_team(req: ServiceProviderTeamReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.add_service_provider_team_member(resolved_role, req.display_name, req.title)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/governance/org/{target_tenant_id}/workspace")
def get_org_workspace(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    provider_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.get_org_workspace(resolved_role, resolved_tenant, target_tenant_id, provider_id)
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/governance/org/{target_tenant_id}/workspace")
def update_org_workspace(target_tenant_id: str, req: OrgWorkspaceUpdateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_workspace_settings(
            resolved_role, resolved_tenant, target_tenant_id, req.workspace_name, req.internal_notes
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/org/{target_tenant_id}/members")
def add_org_member(target_tenant_id: str, req: OrgMemberCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.add_org_member(
            resolved_role, resolved_tenant, target_tenant_id,
            req.display_name, req.email, req.member_role, req.department, req.custom_permissions,
        )
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/governance/org/{target_tenant_id}/members/{member_id}")
def update_org_member(target_tenant_id: str, member_id: str, req: OrgMemberUpdateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_member(
            resolved_role, resolved_tenant, target_tenant_id, member_id,
            role=req.member_role, permissions=req.permissions, department=req.department,
        )
    except Exception as exc:
        _handle_err(exc)


@app.delete("/api/v1/governance/org/{target_tenant_id}/members/{member_id}")
def remove_org_member(
    target_tenant_id: str,
    member_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.remove_org_member(resolved_role, resolved_tenant, target_tenant_id, member_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/org/{target_tenant_id}/service-provider")
def appoint_service_provider(target_tenant_id: str, req: AppointServiceProviderReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.appoint_service_provider(
            resolved_role, resolved_tenant, target_tenant_id,
            req.provider_id, req.granted_permissions, req.appointed_by,
        )
    except Exception as exc:
        _handle_err(exc)


@app.delete("/api/v1/governance/org/{target_tenant_id}/service-provider")
def revoke_service_provider(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return governance_engine.revoke_service_provider(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/governance/badges")
def list_role_badges() -> Dict[str, Any]:
    return governance_engine.get_role_badges()


@app.patch("/api/v1/governance/badges/{target_role}")
def update_role_badge(target_role: str, req: BadgeLogoUpdateReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return governance_engine.update_role_badge_logo(resolved_role, target_role, req.logo_url, req.emblem_name)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/badges/{target_role}/reset")
def reset_role_badge(target_role: str, request: Request, role: str = Query("MASTER_OWNER")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return governance_engine.reset_role_badge_logo(resolved_role, target_role)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Section 6 & 7: Custom Roles, Inheritance, Explicit Deny & Conflict Resolution
# ------------------------------------------------------------------
class CustomRoleCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    description: str = ""
    scope_label: str = "Assigned Scope Only"
    parent_role_id: Optional[str] = None
    permissions: Dict[str, Any] = {}


class CustomRoleUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: Optional[str] = None
    description: Optional[str] = None
    scope_label: Optional[str] = None
    parent_role_id: Optional[str] = None
    permissions: Optional[Dict[str, Any]] = None
    status: Optional[str] = None


class CustomRoleDuplicateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    new_name: Optional[str] = None


class CustomRoleStatusReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    status: str  # ACTIVE | INACTIVE


class MemberCustomRolesAssignReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    custom_role_ids: List[str] = []
    individual_permissions: Optional[Dict[str, Any]] = None


class MultiRolePolicyReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    allow_multiple_custom_roles: bool = True


class OrgSecurityRestrictionsReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    restricted_permissions: List[str] = []


class EnforcePermissionReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    member_id: str
    permission_key: str


@app.get("/api/v1/governance/org/{target_tenant_id}/custom-roles")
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


@app.post("/api/v1/governance/org/{target_tenant_id}/custom-roles")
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


@app.patch("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}")
def update_org_custom_role(
    target_tenant_id: str,
    role_id: str,
    req: CustomRoleUpdateReq,
    request: Request,
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_custom_role(
            resolved_role, resolved_tenant, target_tenant_id, role_id,
            name=req.name, description=req.description, scope_label=req.scope_label,
            permissions=req.permissions, status=req.status, parent_role_id=req.parent_role_id,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/duplicate")
def duplicate_org_custom_role(
    target_tenant_id: str,
    role_id: str,
    req: CustomRoleDuplicateReq,
    request: Request,
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.duplicate_org_custom_role(
            resolved_role, resolved_tenant, target_tenant_id, role_id, req.new_name
        )
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/status")
def set_org_custom_role_status(
    target_tenant_id: str,
    role_id: str,
    req: CustomRoleStatusReq,
    request: Request,
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.set_org_custom_role_status(
            resolved_role, resolved_tenant, target_tenant_id, role_id, req.status
        )
    except Exception as exc:
        _handle_err(exc)


@app.delete("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}")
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


@app.get("/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/preview")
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


@app.put("/api/v1/governance/org/{target_tenant_id}/members/{member_id}/custom-roles")
def assign_member_custom_roles(
    target_tenant_id: str,
    member_id: str,
    req: MemberCustomRolesAssignReq,
    request: Request,
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.assign_member_custom_roles(
            resolved_role, resolved_tenant, target_tenant_id, member_id,
            req.custom_role_ids, req.individual_permissions,
        )
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/governance/org/{target_tenant_id}/custom-roles-policy")
def update_org_multi_role_policy(
    target_tenant_id: str,
    req: MultiRolePolicyReq,
    request: Request,
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_multi_role_policy(
            resolved_role, resolved_tenant, target_tenant_id, req.allow_multiple_custom_roles
        )
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/governance/org/{target_tenant_id}/security-restrictions")
def update_org_security_restrictions(
    target_tenant_id: str,
    req: OrgSecurityRestrictionsReq,
    request: Request,
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.update_org_security_restrictions(
            resolved_role, resolved_tenant, target_tenant_id, req.restricted_permissions
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/governance/org/{target_tenant_id}/members/{member_id}/permission-evaluation")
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


@app.post("/api/v1/governance/org/{target_tenant_id}/enforce-permission")
def enforce_member_permission(
    target_tenant_id: str,
    req: EnforcePermissionReq,
    request: Request,
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return governance_engine.enforce_member_permission(
            resolved_role, resolved_tenant, target_tenant_id, req.member_id, req.permission_key
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/governance/org/{target_tenant_id}/permission-audit")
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
# Wave 1: Multi-Org Provisioning, CMEK Vault, Cloud/On-Prem/Personal Storage,
# Zero-Visibility Firewall, Audited Break-Glass & Org Workspace Endpoints
# ------------------------------------------------------------------
class OrgProvisionReq(BaseModel):
    name: str
    deployment_tier: str = "BYOC"
    preferred_cloud: str = "AWS"
    tenant_id: Optional[str] = None
    campus_name: Optional[str] = None
    admin_email: Optional[str] = None


class CMEKConfigReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    kms_provider: str = "AWS_KMS"
    kms_key_uri: str
    passphrase: Optional[str] = None
    emergency_access_enabled: Optional[bool] = None


class EmergencyGrantReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    grantee_role: str = "MASTER_ADMIN"
    grantee_id: str = ""
    reason: str
    scopes: List[str] = ["workspace_read"]
    ttl_minutes: int = 30
    approved_by: str = "Organisation Admin"


class StorageConnectionCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    provider: str = "AWS"  # AWS | AZURE | GCP | S3_COMPATIBLE | ON_PREMISE
    storage_scope: str = "ORG_CLOUD"  # ORG_CLOUD | ON_PREMISE | PERSONAL_VAULT
    bucket_or_container: str = ""
    region: str = ""
    endpoint_url: str = ""
    storage_account: str = ""
    project_id: str = ""
    auth_mode: str = ""
    credentials: Optional[Dict[str, Any]] = None
    dedicated_db_dsn: str = ""
    set_primary: bool = False


class PersonalVaultItemReq(BaseModel):
    tenant_id: str
    role: str = "STANDARD_USER"
    owner_id: str
    requester_id: str
    title: str
    content: str
    category: str = "NOTE"
    storage_connection_id: Optional[str] = None


class WorkflowSchemaUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    stages: Optional[List[str]] = None
    priorities: Optional[List[str]] = None
    item_types: Optional[List[str]] = None
    custom_fields: Optional[List[Dict[str, Any]]] = None


class ReadingMaterialCreateReq(BaseModel):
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


class OrgTaskCreateReq(BaseModel):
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


class OrgTaskUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    stage: Optional[str] = None
    priority: Optional[str] = None
    assignee: Optional[str] = None
    custom_values: Optional[Dict[str, Any]] = None
    submission: Optional[Dict[str, Any]] = None


class OrgProfileUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    display_name: Optional[str] = None
    tagline: Optional[str] = None
    about_summary: Optional[str] = None
    website_url: Optional[str] = None
    whatsapp_links: Optional[List[Dict[str, str]]] = None
    social_links: Optional[Dict[str, Any]] = None


@app.post("/api/v1/orgs/provision")
def provision_new_org(req: OrgProvisionReq) -> Dict[str, Any]:
    try:
        return storage_engine.provision_organization(
            name=req.name,
            deployment_tier=req.deployment_tier,
            preferred_cloud=req.preferred_cloud,
            tenant_id=req.tenant_id,
            campus_name=req.campus_name,
            admin_email=req.admin_email,
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/vault/{target_tenant_id}/status")
def get_tenant_vault_status(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return tenant_vault.get_vault_status(resolved_role, resolved_tenant, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.put("/api/v1/vault/{target_tenant_id}/cmek")
def configure_tenant_cmek(target_tenant_id: str, req: CMEKConfigReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return tenant_vault.configure_cmek(
            resolved_role, resolved_tenant, target_tenant_id,
            req.kms_provider, req.kms_key_uri, req.passphrase, req.emergency_access_enabled,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/vault/{target_tenant_id}/rotate-key")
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


@app.post("/api/v1/vault/{target_tenant_id}/emergency-grants")
def issue_tenant_emergency_grant(target_tenant_id: str, req: EmergencyGrantReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return tenant_vault.issue_emergency_grant(
            resolved_role, resolved_tenant, target_tenant_id,
            req.grantee_role, req.reason, req.scopes, req.ttl_minutes, req.approved_by, req.grantee_id,
        )
    except Exception as exc:
        _handle_err(exc)


@app.delete("/api/v1/vault/{target_tenant_id}/emergency-grants/{grant_id}")
def revoke_tenant_emergency_grant(
    target_tenant_id: str,
    grant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return tenant_vault.revoke_emergency_grant(resolved_role, resolved_tenant, target_tenant_id, grant_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/vault/{target_tenant_id}/backup")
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


@app.get("/api/v1/storage/{target_tenant_id}/connections")
def list_org_storage_connections(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    emergency_grant_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return storage_engine.list_storage_connections(
            resolved_role, resolved_tenant, target_tenant_id, emergency_grant_id=emergency_grant_id
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/storage/{target_tenant_id}/connections")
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


@app.post("/api/v1/storage/{target_tenant_id}/connections/{connection_id}/test")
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
            resolved_role,
            resolved_tenant,
            target_tenant_id,
            connection_id,
            verify_mode=verify_mode,
        )
    except Exception as exc:
        _handle_err(exc)


@app.delete("/api/v1/storage/{target_tenant_id}/connections/{connection_id}")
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


@app.get("/api/v1/storage/{target_tenant_id}/personal-vault")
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
        return storage_engine.list_personal_vault_items(
            resolved_role, resolved_tenant, target_tenant_id, owner_id, requester_id
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/storage/{target_tenant_id}/personal-vault")
def add_personal_vault(
    target_tenant_id: str, req: PersonalVaultItemReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return storage_engine.add_personal_vault_item(
            resolved_role, resolved_tenant, target_tenant_id,
            req.owner_id, req.requester_id, req.title, req.content, req.category, req.storage_connection_id,
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/org-workspace/{target_tenant_id}")
def get_org_workspace_content(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    emergency_grant_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return org_workspace_engine.get_workspace_bundle(
            resolved_role, resolved_tenant, target_tenant_id, emergency_grant_id=emergency_grant_id
        )
    except Exception as exc:
        _handle_err(exc)


@app.put("/api/v1/org-workspace/{target_tenant_id}/workflow-schema")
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


@app.post("/api/v1/org-workspace/{target_tenant_id}/materials")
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


@app.delete("/api/v1/org-workspace/{target_tenant_id}/materials/{material_id}")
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


@app.post("/api/v1/org-workspace/{target_tenant_id}/tasks")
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


@app.patch("/api/v1/org-workspace/{target_tenant_id}/tasks/{task_id}")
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


@app.get("/api/v1/org-profile/{target_tenant_id}")
def get_tenant_org_profile(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    emergency_grant_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        return org_workspace_engine.get_org_profile(
            resolved_role, resolved_tenant, target_tenant_id, emergency_grant_id=emergency_grant_id
        )
    except Exception as exc:
        _handle_err(exc)


@app.put("/api/v1/org-profile/{target_tenant_id}")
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
# Wave 2 + Stage 5.1-5.4: Multi-Discipline, CoE, Outdoor Areas,
# 3D Scene, Text-to-Campus, 2D Blueprint Extractor & Tier 3 Spatial-7B
# ------------------------------------------------------------------
class DisciplineCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    code: str
    head_title: str = "Head of Discipline"
    color: str = "#38BDF8"
    building_ids: List[str] = []


class CoECreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    discipline_id: Optional[str] = None
    building_id: Optional[str] = None
    focus_areas: List[str] = []
    capacity: int = 40


class CampusAreaCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    area_type: str = "garden"  # garden | canteen | cafeteria | open_air_theatre | sports_complex | auditorium | library
    capacity: int = 100
    operating_hours: str = "06:00 - 21:00"
    outdoor: Optional[bool] = None
    discipline_id: Optional[str] = None
    coe_id: Optional[str] = None
    coords_3d: Optional[Dict[str, float]] = None


class BuildingCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    name: str
    floors_count: int = 2
    discipline_id: Optional[str] = None
    address: str = ""


class SpatialPromptReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    prompt: str
    auto_publish: bool = False


class BlueprintExtractReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    filename: str = "campus-blueprint.png"
    blueprint_notes: str = ""
    blueprint_base64: str = ""
    auto_publish: bool = False


class SpatialPublishReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    layout: Dict[str, Any]
    source_type: str = "BLUEPRINT_2D"
    source_prompt: str = ""
    blueprint_fingerprint: str = ""
    repeat_mode: str = "upsert"


class Tier3SpatialConfigReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    training_opt_in: Optional[bool] = None
    local_llm_url: Optional[str] = None
    local_llm_model: Optional[str] = None


@app.get("/api/v1/campus/{target_tenant_id}/overview")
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


@app.post("/api/v1/campus/{target_tenant_id}/disciplines")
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


@app.post("/api/v1/campus/{target_tenant_id}/coes")
def create_campus_coe(target_tenant_id: str, req: CoECreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.add_coe(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.discipline_id, req.building_id, req.focus_areas, req.capacity,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/campus/{target_tenant_id}/areas")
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


@app.post("/api/v1/campus/{target_tenant_id}/buildings")
def create_campus_building(target_tenant_id: str, req: BuildingCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.add_building(
            resolved_role, resolved_tenant, target_tenant_id,
            req.name, req.floors_count, req.discipline_id, req.address,
        )
    except Exception as exc:
        _handle_err(exc)


class ArchitecturalUnitCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    building_id: str
    floor_number: int = 1
    code: str
    name: str
    unit_category: str = "ROOM"  # ROOM | STORAGE | UTILITY
    space_type: str = "classroom"
    wing: str = "NORTH"  # NORTH | SOUTH
    capacity: int = 40
    width_m: Optional[float] = None
    depth_m: Optional[float] = None
    bms_exclusion_zone: bool = False
    notes: str = ""


@app.get("/api/v1/spatial/{target_tenant_id}/scene-3d")
def get_spatial_3d_scene(target_tenant_id: str) -> Dict[str, Any]:
    try:
        return spatial_ai_engine.get_3d_scene(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/spatial/{target_tenant_id}/units")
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


@app.post("/api/v1/spatial/{target_tenant_id}/generate-from-prompt")
def generate_spatial_from_prompt(target_tenant_id: str, req: SpatialPromptReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.generate_campus_from_prompt(
            resolved_role, resolved_tenant, target_tenant_id, req.prompt, req.auto_publish
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/spatial/{target_tenant_id}/extract-blueprint")
def extract_spatial_blueprint(target_tenant_id: str, req: BlueprintExtractReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.extract_from_blueprint(
            resolved_role, resolved_tenant, target_tenant_id,
            req.filename, req.blueprint_notes, req.blueprint_base64, req.auto_publish,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/spatial/{target_tenant_id}/publish")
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


@app.get("/api/v1/spatial/{target_tenant_id}/tier3-config")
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


@app.put("/api/v1/spatial/{target_tenant_id}/tier3-config")
def configure_tier3_spatial(target_tenant_id: str, req: Tier3SpatialConfigReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        return spatial_ai_engine.configure_tier3_training(
            resolved_role, resolved_tenant, target_tenant_id,
            req.training_opt_in, req.local_llm_url, req.local_llm_model,
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/spatial/{target_tenant_id}/training-dataset.jsonl")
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


# ------------------------------------------------------------------
# Pre-Stage 6 Phase 1: Config-Driven Multi-Vertical Blueprint Engine
# ------------------------------------------------------------------
class VerticalProfileUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    vertical_id: Optional[str] = None
    terminology_overrides: Optional[Dict[str, str]] = None
    visible_tabs_override: Optional[List[str]] = None
    hidden_tabs_override: Optional[List[str]] = None
    kpi_cards_override: Optional[List[Dict[str, Any]]] = None
    safeguard_overrides: Optional[Dict[str, Any]] = None
    auto_seed_custom_roles: bool = True


@app.get("/api/v1/vertical-blueprints")
def list_vertical_blueprints() -> Dict[str, Any]:
    return {"verticals": vertical_engine.list_blueprints()}


@app.get("/api/v1/org/{target_tenant_id}/vertical-profile")
def get_org_vertical_profile(target_tenant_id: str) -> Dict[str, Any]:
    try:
        return vertical_engine.get_vertical_profile(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.patch("/api/v1/org/{target_tenant_id}/vertical-profile")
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


# ------------------------------------------------------------------
# Pre-Stage 6 Upgrade 1: Tenant-Isolated Real-Time SSE Push Broker
# ------------------------------------------------------------------
@app.get("/api/v1/stream/{target_tenant_id}")
async def sse_stream_tenant(
    target_tenant_id: str,
    request: Request,
    heartbeat_seconds: float = Query(15.0, ge=1.0, le=60.0),
    max_events: Optional[int] = Query(None, ge=1, le=500),
) -> StreamingResponse:
    try:
        session = _current_session(request)
        if session and session.get("role") not in ("CENTRAL_ADMIN", "MASTER_OWNER", "MASTER_ADMIN"):
            if session.get("tenant_id") != target_tenant_id:
                raise PermissionDeniedError("Cross-tenant SSE stream subscription denied.")
        store._assert_tenant(target_tenant_id)
        last_event_id = request.headers.get("last-event-id") or request.query_params.get("last_event_id")
        return StreamingResponse(
            realtime_broker.stream_tenant_events(
                target_tenant_id,
                heartbeat_seconds=heartbeat_seconds,
                max_events=max_events,
                last_event_id=last_event_id,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/stream")
async def sse_stream(
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    max_events: Optional[int] = Query(None, ge=1, le=500),
) -> StreamingResponse:
    try:
        store._assert_tenant(tenant_id)
        last_event_id = request.headers.get("last-event-id") or request.query_params.get("last_event_id")
        return StreamingResponse(
            realtime_broker.stream_tenant_events(tenant_id, max_events=max_events, last_event_id=last_event_id),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Pre-Stage 6 Upgrade 2: Visitor, Gatepass & Parking Management
# ------------------------------------------------------------------
class GatepassCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    visitor_label: str
    pass_type: str = "visitor"
    host_label: str = "Campus Host"
    destination_space_id: Optional[str] = None
    gate_id: str = "MAIN_GATE"
    parking_bay_id: Optional[str] = None
    valid_minutes: int = 120
    valid_until_iso: Optional[str] = None
    auto_approve: bool = False


class GatepassActionReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    approver: str = "Host Admin"
    reason: str = "Revoked"


class GatepassScanReq(BaseModel):
    tenant_id: str
    qr_token: str
    action: str = "CHECK_IN"  # CHECK_IN | CHECK_OUT


@app.get("/api/v1/gatepasses/{target_tenant_id}")
def list_tenant_gatepasses(target_tenant_id: str) -> Dict[str, Any]:
    try:
        return gatepass_engine.list_gatepasses(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/gatepasses/{target_tenant_id}")
def create_tenant_gatepass(
    target_tenant_id: str, req: GatepassCreateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass creation denied.")
        gp = gatepass_engine.create_gatepass(
            target_tenant_id, resolved_role, req.visitor_label, req.pass_type,
            req.host_label, req.destination_space_id, req.gate_id,
            req.parking_bay_id, req.valid_minutes, req.valid_until_iso, req.auto_approve,
        )
        notification_dispatcher.dispatch(
            target_tenant_id,
            "GATEPASS_REQUESTED",
            f"Gatepass Requested: {gp.get('visitor_label', gp.get('pass_id'))}",
            f"Host approval requested for {gp.get('pass_type', 'visitor')} pass at {gp.get('gate_id', 'MAIN_GATE')}.",
            data={"pass_id": gp.get("pass_id"), "status": gp.get("status"), "gate_id": gp.get("gate_id")},
            severity="INFO",
        )
        return gp
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/approve")
def approve_tenant_gatepass(
    target_tenant_id: str, pass_id: str, req: GatepassActionReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass approval denied.")
        gp = gatepass_engine.approve_gatepass(target_tenant_id, resolved_role, pass_id, req.approver)
        notification_dispatcher.dispatch(
            target_tenant_id,
            "GATEPASS_APPROVED",
            f"Gatepass Approved: {gp.get('pass_id')}",
            f"Host approved {gp.get('pass_type', 'visitor')} gatepass for {gp.get('gate_id', 'MAIN_GATE')}.",
            data={"pass_id": gp.get("pass_id"), "status": gp.get("status"), "gate_id": gp.get("gate_id")},
            severity="INFO",
        )
        return gp
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/revoke")
def revoke_tenant_gatepass(
    target_tenant_id: str, pass_id: str, req: GatepassActionReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass revocation denied.")
        return gatepass_engine.revoke_gatepass(target_tenant_id, resolved_role, pass_id, req.reason)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/gatepasses/{target_tenant_id}/scan")
def scan_tenant_gatepass(target_tenant_id: str, req: GatepassScanReq) -> Dict[str, Any]:
    try:
        if req.tenant_id != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass scan denied.")
        return gatepass_engine.scan_gatepass(target_tenant_id, req.qr_token, req.action)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/qr.png")
def get_gatepass_qr_png(target_tenant_id: str, pass_id: str) -> Response:
    try:
        png = gatepass_engine.render_gatepass_qr_png(target_tenant_id, pass_id)
        return Response(content=png, media_type="image/png")
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/gatepasses/{target_tenant_id}/telemetry")
def update_gate_parking_telemetry(target_tenant_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return gatepass_engine.update_gate_parking_telemetry(target_tenant_id, payload)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Pre-Stage 6 Upgrade 3: SLA Escalation Engine & Shift/Roster
# ------------------------------------------------------------------
class SLAPolicyUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    timers_minutes: Dict[str, int]


class ShiftCreateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    person_name: str
    role_title: str
    department: str = "Operations"
    start_hour: int = 8
    end_hour: int = 16
    is_supervisor: bool = False
    escalation_tier: int = 1


class WorkOrderSLAReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    space_id: str
    description: str
    category: str = "classroom_ac_fault"
    priority: str = "MEDIUM"
    custom_sla_minutes: Optional[int] = None
    backdate_minutes: Optional[int] = None


@app.get("/api/v1/sla/{target_tenant_id}/policy")
def get_tenant_sla_policy(target_tenant_id: str) -> Dict[str, Any]:
    try:
        return sla_engine.get_sla_policy(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.put("/api/v1/sla/{target_tenant_id}/policy")
def update_tenant_sla_policy(
    target_tenant_id: str, req: SLAPolicyUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant SLA policy update denied.")
        return sla_engine.update_sla_policy(target_tenant_id, resolved_role, req.timers_minutes)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/sla/{target_tenant_id}/roster")
def get_tenant_roster(target_tenant_id: str) -> Dict[str, Any]:
    try:
        return sla_engine.get_on_duty_roster(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/sla/{target_tenant_id}/roster")
def add_tenant_shift(target_tenant_id: str, req: ShiftCreateReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant shift roster update denied.")
        return sla_engine.add_shift(
            target_tenant_id, resolved_role, req.person_name, req.role_title,
            req.department, req.start_hour, req.end_hour, req.is_supervisor, req.escalation_tier,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/sla/{target_tenant_id}/work-orders")
def create_sla_work_order(target_tenant_id: str, req: WorkOrderSLAReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant work order creation denied.")
        wo = asset_wo_engine.create_work_order(target_tenant_id, resolved_role, req.space_id, req.description)
        created_at_override = (
            datetime.now(timezone.utc) - timedelta(minutes=int(req.backdate_minutes))
            if req.backdate_minutes and int(req.backdate_minutes) > 0
            else None
        )
        return sla_engine.attach_sla_to_work_order(
            target_tenant_id,
            wo["ticket_id"],
            req.category,
            req.priority,
            req.custom_sla_minutes,
            created_at_override=created_at_override,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/sla/{target_tenant_id}/work-orders/{ticket_id}/acknowledge")
def ack_sla_work_order(
    target_tenant_id: str,
    ticket_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("FACILITY_MANAGER"),
    actor_name: str = Query("On-Duty Staff"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant work order acknowledgement denied.")
        return sla_engine.acknowledge_work_order(target_tenant_id, resolved_role, ticket_id, actor_name)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/sla/{target_tenant_id}/watchdog")
def run_tenant_sla_watchdog(target_tenant_id: str) -> Dict[str, Any]:
    try:
        res = sla_engine.run_sla_watchdog(target_tenant_id)
        escalated = res.get("escalations") or res.get("escalated") or []
        if escalated:
            notification_dispatcher.dispatch(
                target_tenant_id,
                "SLA_BREACH_ESCALATION",
                f"SLA Breach Escalation ({len(escalated)} ticket(s))",
                f"SLA watchdog escalated {len(escalated)} overdue work order(s) to on-duty supervisors.",
                data={"escalated_count": len(escalated), "tickets": escalated[:5]},
                severity="CRITICAL",
            )
        return res
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Pre-Stage 6 Upgrade 4: Zone-Level Energy, Carbon & ESG Telemetry
# ------------------------------------------------------------------
class SustainabilityRecordReq(BaseModel):
    tenant_id: str
    role: str = "FACILITY_MANAGER"
    space_id: str
    idle_hours: float = 1.5
    hvac_kw: float = 3.2
    lighting_kw: float = 0.6
    grid_emission_factor: Optional[float] = None


@app.get("/api/v1/sustainability/{target_tenant_id}/dashboard")
def get_tenant_sustainability(
    target_tenant_id: str,
    grid_emission_factor: Optional[float] = Query(None),
) -> Dict[str, Any]:
    try:
        return sustainability_engine.get_sustainability_dashboard(target_tenant_id, grid_emission_factor)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/sustainability/{target_tenant_id}/record")
def record_tenant_sustainability(
    target_tenant_id: str, req: SustainabilityRecordReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant sustainability logging denied.")
        return sustainability_engine.record_zone_savings(
            target_tenant_id, resolved_role, req.space_id, req.idle_hours,
            req.hvac_kw, req.lighting_kw, req.grid_emission_factor,
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Pre-Stage 6 Upgrade 5: Offline-First PWA & Room Kiosk Mode
# ------------------------------------------------------------------
class KioskActionReq(BaseModel):
    action_type: str  # QR_CHECK_IN | EARLY_RELEASE | REPORT_FAULT | TURNOVER_COMPLETE
    idempotency_key: str
    payload: Optional[Dict[str, Any]] = None
    client_timestamp: Optional[str] = None


class KioskOfflineSyncReq(BaseModel):
    actions: List[Dict[str, Any]]


@app.get("/manifest.json")
def serve_pwa_manifest() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def serve_service_worker() -> FileResponse:
    return FileResponse(
        str(FRONTEND_DIR / "sw.js"),
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )


@app.get("/kiosk/{target_tenant_id}/{space_id}")
def serve_room_kiosk(target_tenant_id: str, space_id: str) -> FileResponse:
    try:
        store.get_by_tenant(store.spaces, target_tenant_id, space_id)
        return FileResponse(str(FRONTEND_DIR / "kiosk.html"))
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/kiosk/{target_tenant_id}/{space_id}/status")
def get_room_kiosk_status(target_tenant_id: str, space_id: str) -> Dict[str, Any]:
    try:
        return kiosk_engine.get_kiosk_status(target_tenant_id, space_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/kiosk/{target_tenant_id}/{space_id}/action")
def post_room_kiosk_action(target_tenant_id: str, space_id: str, req: KioskActionReq) -> Dict[str, Any]:
    try:
        return kiosk_engine.execute_kiosk_action(
            target_tenant_id, space_id, req.action_type,
            req.idempotency_key, req.payload, req.client_timestamp,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/kiosk/{target_tenant_id}/{space_id}/sync")
def sync_room_kiosk_queue(target_tenant_id: str, space_id: str, req: KioskOfflineSyncReq) -> Dict[str, Any]:
    try:
        return kiosk_engine.sync_offline_queue(target_tenant_id, space_id, req.actions)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Stage 6: Production Hardening, DB Backup Verifier & Outbound Notifications
# ------------------------------------------------------------------
class DBSnapshotReq(BaseModel):
    role: str = "CENTRAL_ADMIN"
    label: str = "manual"


class DBVerifyRestoreReq(BaseModel):
    role: str = "CENTRAL_ADMIN"
    snapshot_id: Optional[str] = None


class NotificationConfigUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    enabled: Optional[bool] = None
    enabled_events: Optional[List[str]] = None
    webhook: Optional[Dict[str, Any]] = None
    email: Optional[Dict[str, Any]] = None
    whatsapp: Optional[Dict[str, Any]] = None


class NotificationTestReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    event_type: str = "TEST_NOTIFICATION"
    title: str = "OmniSpace Stage 6 Test Alert"
    message: str = "Verification ping from OmniSpace notification dispatcher."
    severity: str = "INFO"


@app.get("/api/v1/ops/security-status")
def get_ops_security_status() -> Dict[str, Any]:
    return {
        "rate_limiting": {
            "enabled": rate_limiter.enabled,
            "default_rpm": rate_limiter.default_rpm,
            "write_rpm": rate_limiter.write_rpm,
            "auth_rpm": rate_limiter.auth_rpm,
            "window_seconds": rate_limiter.window_seconds,
        },
        "cors_allowed_origins": CORS_ALLOWED_ORIGINS,
        "security_headers": ["Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy", "Strict-Transport-Security"],
        "jwt_refresh_and_revocation": True,
        "persistence": persistence.status(),
    }


@app.post("/api/v1/ops/db-snapshot")
def create_ops_db_snapshot(req: DBSnapshotReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return db_backup_verifier.create_snapshot(role=resolved_role, label=req.label)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/ops/db-verify-restore")
def verify_ops_db_restore(req: DBVerifyRestoreReq, request: Request) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return db_backup_verifier.verify_restore(role=resolved_role, snapshot_id=req.snapshot_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/ops/db-snapshots")
def list_ops_db_snapshots(request: Request, role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return db_backup_verifier.list_snapshots(role=resolved_role)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/notifications/{target_tenant_id}/config")
def get_tenant_notification_config(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, _ = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant notification config read denied.")
        return notification_dispatcher.get_config(target_tenant_id, mask_secrets=True)
    except Exception as exc:
        _handle_err(exc)


@app.put("/api/v1/notifications/{target_tenant_id}/config")
def update_tenant_notification_config(
    target_tenant_id: str, req: NotificationConfigUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant notification config update denied.")
        return notification_dispatcher.update_config(
            target_tenant_id,
            resolved_role,
            {
                "enabled": req.enabled,
                "enabled_events": req.enabled_events,
                "webhook": req.webhook,
                "email": req.email,
                "whatsapp": req.whatsapp,
            },
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/notifications/{target_tenant_id}/test")
def test_tenant_notification(
    target_tenant_id: str, req: NotificationTestReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant notification test denied.")
        if resolved_role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            raise PermissionDeniedError(f"Role '{resolved_role}' cannot dispatch test notifications.")
        return notification_dispatcher.dispatch(
            target_tenant_id,
            req.event_type,
            req.title,
            req.message,
            data={"triggered_by_role": resolved_role, "test": True},
            severity=req.severity,
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/notifications/{target_tenant_id}/log")
def get_tenant_notification_log(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    limit: int = Query(30, ge=1, le=120),
) -> Dict[str, Any]:
    try:
        resolved_tenant, _ = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant notification log read denied.")
        return notification_dispatcher.list_log(target_tenant_id, limit=limit)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Alexa-Style 3-Tier Voice Recognition & Hands-Free Assistant APIs
# ------------------------------------------------------------------
class VoiceConfigUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    enabled: Optional[bool] = None
    wake_word: Optional[str] = None
    continuous_listening_default: Optional[bool] = None
    language: Optional[str] = None
    speak_responses: Optional[bool] = None
    chimes_enabled: Optional[bool] = None
    speech_rate: Optional[float] = None
    stt_provider: Optional[str] = None
    tts_provider: Optional[str] = None
    stt_endpoint_url: Optional[str] = None
    tts_endpoint_url: Optional[str] = None
    stt_model: Optional[str] = None
    tts_voice: Optional[str] = None
    api_bearer_token: Optional[str] = None


class VoiceCommandReq(BaseModel):
    tenant_id: str
    role: str = "STANDARD_USER"
    transcript: str
    source: str = "VOICE_WEB"
    require_wake_word: bool = False
    space_id_context: Optional[str] = None
    alternatives: Optional[List[str]] = None


class VoiceTranscribeReq(BaseModel):
    tenant_id: str
    role: str = "STANDARD_USER"
    audio_b64: str
    mime_type: str = "audio/webm"
    language: str = "en-US"


class VoiceSpeakReq(BaseModel):
    tenant_id: str
    role: str = "STANDARD_USER"
    text: str
    voice: Optional[str] = None


@app.get("/api/v1/voice/{target_tenant_id}/config")
def get_voice_config(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("STANDARD_USER"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, _ = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice configuration read denied.")
        return voice_engine.get_config(target_tenant_id, mask_secrets=True)
    except Exception as exc:
        _handle_err(exc)


@app.put("/api/v1/voice/{target_tenant_id}/config")
def update_voice_config(
    target_tenant_id: str, req: VoiceConfigUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice configuration update denied.")
        return voice_engine.update_config(
            target_tenant_id,
            resolved_role,
            req.model_dump(exclude={"tenant_id", "role"}, exclude_none=True),
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/voice/{target_tenant_id}/command")
def execute_voice_command(
    target_tenant_id: str, req: VoiceCommandReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice command execution denied.")
        return voice_engine.execute_voice_command(
            target_tenant_id,
            resolved_role,
            req.transcript,
            source=req.source,
            require_wake_word=req.require_wake_word,
            space_id_context=req.space_id_context,
            alternatives=req.alternatives,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/voice/{target_tenant_id}/transcribe")
def transcribe_voice_audio(
    target_tenant_id: str, req: VoiceTranscribeReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice transcription denied.")
        return voice_engine.transcribe_audio(
            target_tenant_id,
            resolved_role,
            req.audio_b64,
            mime_type=req.mime_type,
            language=req.language,
        )
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/voice/{target_tenant_id}/speak")
def speak_voice_text(
    target_tenant_id: str, req: VoiceSpeakReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice TTS denied.")
        return voice_engine.synthesize_speech(
            target_tenant_id,
            resolved_role,
            req.text,
            voice=req.voice,
        )
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/voice/{target_tenant_id}/audit")
def get_voice_audit(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("STANDARD_USER"),
    limit: int = Query(25, ge=1, le=60),
) -> Dict[str, Any]:
    try:
        resolved_tenant, _ = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice audit read denied.")
        return voice_engine.list_audit(target_tenant_id, limit=limit)
    except Exception as exc:
        _handle_err(exc)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=True)
