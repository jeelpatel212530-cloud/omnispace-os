"""Health, Liveness/Readiness, Persistence, Ops & Notifications APIRouter (Steps 5 & 6)."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from backend import measuring
from backend.core import PermissionDeniedError, TenantIsolationError
from backend.deps import (
    METRICS_PATH,
    CORS_ALLOWED_ORIGINS,
    OPS_ROLES,
    PLATFORM_ROLES,
    _current_session,
    _handle_err,
    _metrics_key,
    _require_role,
    _resolve_actor,
    auth_manager,
    local_accounts,
    background_scheduler,
    copilot_agent,
    db_backup_verifier,
    gpu_adapter,
    license_verifier,
    notification_dispatcher,
    persistence,
    rate_limiter,
    require_mutation_auth,
    settings,
    store,
    tenant_vault,
)
from backend.public_address import passed_on, public_address, sender_of, trusted_hops
from backend.routers.body import Body
from backend.voice_assistant import VoiceRecognitionEngine

router = APIRouter(dependencies=[Depends(require_mutation_auth)])


class DBSnapshotReq(Body):
    role: str = "CENTRAL_ADMIN"
    label: str = "manual"


class DBVerifyRestoreReq(Body):
    role: str = "CENTRAL_ADMIN"
    snapshot_id: Optional[str] = None


class NotificationConfigUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    enabled: Optional[bool] = None
    enabled_events: Optional[List[str]] = None
    webhook: Optional[Dict[str, Any]] = None
    email: Optional[Dict[str, Any]] = None
    whatsapp: Optional[Dict[str, Any]] = None


class NotificationTestReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    event_type: str = "TEST_NOTIFICATION"
    title: str = "OmniSpace Stage 6 Test Alert"
    message: str = "Verification ping from OmniSpace notification dispatcher."
    severity: str = "INFO"


@router.get("/health/live")
@router.get("/api/v1/health/live")
def health_live() -> Dict[str, Any]:
    """Cheap zero-DB liveness probe for container orchestrators."""
    return {"status": "alive", "deploy_mode": settings.deploy_mode}


@router.get("/health/ready")
@router.get("/api/v1/health/ready")
def health_ready(response: Response = None) -> Dict[str, Any]:  # type: ignore[assignment]
    """
    Dual-mode readiness probe reporting:
    - Generic Postgres/SQLite ping latency
    - Problems the operator should fix (they do not make the app unready)
    - Scheduler last-run timestamps for SLA / ghost-room / backup jobs
    - GPU inference status (healthy / degraded / disabled_cpu_only — never fatal)
    - Ed25519 license status
    """
    db_ping = persistence.ping()
    gpu_status = gpu_adapter.health_status()
    sched_status = background_scheduler.status()
    ready = bool(db_ping["db_ok"])
    problems = persistence.problems() + tenant_vault.problems()
    if auth_manager.require_auth and not auth_manager.is_configured() and not local_accounts.on:
        problems.append("Nobody can sign in: neither Google (GOOGLE_CLIENT_ID) nor passwords (LOCAL_ACCOUNTS=true) are set up. See docs/local_accounts.md.")
    if not settings.backup_key:
        problems.append("No backups are made: BACKUP_KEY is not set. See README, Backups.")
    if str(sched_status["jobs"]["daily_db_snapshot"]["last_status"]).startswith("error"):
        problems.append("The last daily backup failed. It is tried again every 15 minutes. See README, Backups.")
    if response is not None and not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready and not problems else "degraded",
        "ready": ready,
        "deploy_mode": settings.deploy_mode,
        "database": db_ping,
        "problems": problems,
        "scheduler": sched_status,
        "gpu": gpu_status,
        "license": license_verifier.status(),
    }


@router.get("/api/health")
@router.get("/api/v1/health")
def health(request: Request) -> Dict[str, Any]:
    if auth_manager.require_auth and _current_session(request) is None:
        return {
            "status": "ok",
            "app": "OmniSpace Unified 6-Phase Web App",
            "require_auth": True,
        }
    return {
        "status": "ok",
        "app": "OmniSpace Unified 6-Phase Web App",
        "deploy_mode": settings.deploy_mode,
        "persistence": persistence.status(),
        "auth": auth_manager.status_summary(public_address(request)),
        "ai_copilot": copilot_agent.status(),
        "gpu": gpu_adapter.health_status(),
        "scheduler": background_scheduler.status(),
        "license": license_verifier.status(),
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


def _require_platform_session(request: Optional[Request], owner: bool = False) -> None:
    """The server and its whole database are the platform team's business, not one organisation's."""
    session = _current_session(request) if request is not None else None
    if session is None and not auth_manager.require_auth:
        return
    if session is None or session.get("role") not in PLATFORM_ROLES:
        raise PermissionDeniedError("Only the platform team can open this.")
    if owner and session["role"] != "MASTER_OWNER":
        raise PermissionDeniedError("Only the platform owner can change this.")


@router.get(METRICS_PATH)
def metrics(request: Request) -> Response:
    """Numbers about this server for Prometheus: with METRICS_TOKEN, or for the platform team. See docs/monitoring.md."""
    if not _metrics_key(request):
        try:
            _require_platform_session(request)
        except PermissionDeniedError as exc:
            _handle_err(exc)
    ready = health_ready()
    return Response(measuring.as_text(ready["database"], ready["scheduler"]["jobs"], len(ready["problems"])), media_type="text/plain; version=0.0.4")


@router.get("/api/v1/persistence/status")
def persistence_status(request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _require_platform_session(request)
        return persistence.status()
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/persistence/reset")
def persistence_reset(request: Request, role: str = Query("STANDARD_USER")) -> Dict[str, Any]:
    session = _current_session(request)
    actual_role = session["role"] if session else (None if auth_manager.require_auth else role)
    if actual_role != "MASTER_OWNER":
        raise HTTPException(status_code=403, detail="Only the platform owner can reset the data.")
    if any(u["role"] not in PLATFORM_ROLES for u in persistence.list_users()):
        raise HTTPException(status_code=409, detail="Real people have joined, so the data can no longer be reset here.")
    persistence.reset_store(store)
    return {"status": "reset_complete", "persistence": persistence.status()}


@router.get("/api/v1/ops/security-status")
def get_ops_security_status(request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _require_platform_session(request)
    except Exception as exc:
        _handle_err(exc)
    return {
        "rate_limiting": {
            "enabled": rate_limiter.enabled,
            "default_rpm": rate_limiter.default_rpm,
            "write_rpm": rate_limiter.write_rpm,
            "auth_rpm": rate_limiter.auth_rpm,
            "window_seconds": rate_limiter.window_seconds,
        },
        "your_address": {"taken": sender_of(request), "from_the_end": trusted_hops(), "passed_on": passed_on(request)[-10:]} if request is not None else None,
        "cors_allowed_origins": CORS_ALLOWED_ORIGINS,
        "security_headers": [
            "Content-Security-Policy",
            "X-Content-Type-Options",
            "X-Frame-Options",
            "Referrer-Policy",
            "Permissions-Policy",
            "Strict-Transport-Security",
        ],
        "jwt_refresh_and_revocation": True,
        "rls_role_audit": persistence.verify_rls_role_safety(),
        "license": license_verifier.status(),
        "persistence": persistence.status(),
    }


@router.post("/api/v1/ops/db-snapshot")
def create_ops_db_snapshot(req: DBSnapshotReq, request: Request) -> Dict[str, Any]:
    try:
        _require_platform_session(request)
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return db_backup_verifier.create_snapshot(role=resolved_role, label=req.label)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/ops/db-verify-restore")
def verify_ops_db_restore(req: DBVerifyRestoreReq, request: Request) -> Dict[str, Any]:
    try:
        _require_platform_session(request)
        _, resolved_role = _resolve_actor(request, "horizon-univ", req.role)
        return db_backup_verifier.verify_restore(role=resolved_role, snapshot_id=req.snapshot_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/ops/db-snapshots")
def list_ops_db_snapshots(request: Request, role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        _require_platform_session(request)
        _, resolved_role = _resolve_actor(request, "horizon-univ", role)
        return db_backup_verifier.list_snapshots(role=resolved_role)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/notifications/{target_tenant_id}/config")
def get_tenant_notification_config(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant notification config read denied.")
        _require_role(resolved_role, OPS_ROLES)
        return notification_dispatcher.get_config(target_tenant_id, mask_secrets=True)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/notifications/{target_tenant_id}/config")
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


@router.post("/api/v1/notifications/{target_tenant_id}/test")
def test_tenant_notification(
    target_tenant_id: str, req: NotificationTestReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant notification test denied.")
        if resolved_role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            raise PermissionDeniedError("Only the facility team and admins can send a test message.")
        return notification_dispatcher.dispatch(
            target_tenant_id,
            req.event_type,
            req.title,
            req.message,
            data={"triggered_by_role": resolved_role, "test": True},
            severity=req.severity,
            at_once=True,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/notifications/{target_tenant_id}/log")
def get_tenant_notification_log(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    limit: int = Query(30, ge=1, le=120),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant notification log read denied.")
        _require_role(resolved_role, OPS_ROLES)
        return notification_dispatcher.list_log(target_tenant_id, limit=limit)
    except Exception as exc:
        _handle_err(exc)
