"""
OmniSpace Unified Full-Stack FastAPI Application — Bounded APIRouter Composition Root (Steps 5 & 6).

Mounts:
- backend/routers/health.py     (/health/live, /health/ready, /api/health, /api/v1/ops/*, /api/v1/notifications/*)
- backend/routers/auth.py       (/api/auth/*, /api/v1/auth/*, scoped kiosk device tokens, persistent role-switch)
- backend/routers/kiosks.py     (/manifest.json, /sw.js, /kiosk/*, /api/v1/kiosk/*, /api/v1/stream*, /api/v1/gatepasses/*, /api/v1/sla/*, /api/v1/sustainability/*)
- backend/routers/telemetry.py  (/api/v1/telemetry/*, /api/v1/connectors/* with strict extra="forbid" Zero-PII schemas)
- backend/routers/copilot.py    (/api/v1/copilot/*, /api/v1/analytics/*, /api/v1/voice/*)
- backend/routers/spaces.py     (/api/v1/state, /api/v1/governance/*, /api/v1/vault/*, /api/v1/storage/*, /api/v1/campus/*, /api/v1/spatial/*, etc.)
"""

from __future__ import annotations

import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.deps import (
    CORS_ALLOWED_ORIGINS,
    FRONTEND_DIR,
    asset_wo_engine,
    auth_manager,
    background_scheduler,
    bms_engine,
    calendar_connector,
    copilot_agent,
    db_backup_verifier,
    etl_engine,
    gatepass_engine,
    governance_engine,
    gpu_adapter,
    grid_engine,
    hierarchy_engine,
    hoarding_engine,
    http_logger,
    kiosk_engine,
    license_verifier,
    notification_dispatcher,
    org_workspace_engine,
    persistence,
    platform_access,
    phase6_engine,
    qr_plaque_renderer,
    rate_limiter,
    rbac,
    realtime_broker,
    require_mutation_auth,
    right_sizing_engine,
    scheduler_engine,
    settings,
    sla_engine,
    spatial_ai_engine,
    startup_security_report,
    storage_engine,
    store,
    sustainability_engine,
    telemetry_engine,
    tenant_vault,
    triage_engine,
    vertical_engine,
    voice_engine,
    wifi_snmp_collector,
    _current_session,
    _handle_err,
    _resolve_actor,
)
from backend.auth import SESSION_COOKIE_NAME, verify_jwt
from backend.logging_utils import log_event
from backend.persistence import DatabaseUnavailableError
from backend.routers import (
    auth as _auth_mod,
    auth_router,
    copilot as _copilot_mod,
    copilot_router,
    health as _health_mod,
    health_router,
    kiosks as _kiosks_mod,
    kiosks_router,
    spaces as _spaces_mod,
    spaces_router,
    telemetry as _telemetry_mod,
    telemetry_router,
)
from backend.routers.auth import (
    RoleSwitchToggleReq,
    auth_me,
    auth_toggle_role_switch,
)
from backend.routers.spaces import (
    StorageConnectionCreateReq,
    add_org_storage_connection,
    get_master_owner_dashboard,
    get_org_workspace,
    test_org_storage_connection,
)
from backend.stage6_hardening import apply_security_headers

__all__ = [
    "CORS_ALLOWED_ORIGINS",
    "FRONTEND_DIR",
    "RoleSwitchToggleReq",
    "StorageConnectionCreateReq",
    "_current_session",
    "_handle_err",
    "_resolve_actor",
    "add_org_storage_connection",
    "app",
    "asset_wo_engine",
    "auth_manager",
    "auth_me",
    "auth_toggle_role_switch",
    "background_scheduler",
    "bms_engine",
    "calendar_connector",
    "copilot_agent",
    "db_backup_verifier",
    "etl_engine",
    "gatepass_engine",
    "get_master_owner_dashboard",
    "get_org_workspace",
    "governance_engine",
    "gpu_adapter",
    "grid_engine",
    "hierarchy_engine",
    "hoarding_engine",
    "http_logger",
    "kiosk_engine",
    "license_verifier",
    "notification_dispatcher",
    "org_workspace_engine",
    "persistence",
    "platform_access",
    "phase6_engine",
    "qr_plaque_renderer",
    "rate_limiter",
    "rbac",
    "realtime_broker",
    "require_mutation_auth",
    "right_sizing_engine",
    "scheduler_engine",
    "settings",
    "sla_engine",
    "spatial_ai_engine",
    "startup_security_report",
    "storage_engine",
    "store",
    "sustainability_engine",
    "telemetry_engine",
    "tenant_vault",
    "test_org_storage_connection",
    "triage_engine",
    "vertical_engine",
    "voice_engine",
    "wifi_snmp_collector",
]

_ROUTER_MODULES = (
    _health_mod,
    _auth_mod,
    _kiosks_mod,
    _telemetry_mod,
    _copilot_mod,
    _spaces_mod,
)


def __getattr__(name: str):
    """Backward-compatible attribute lookup for route handlers & request schemas moved into backend/routers/*."""
    for mod in _ROUTER_MODULES:
        if hasattr(mod, name):
            return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await background_scheduler.start()
    try:
        yield
    finally:
        await background_scheduler.stop()


app = FastAPI(
    title="OmniSpace Institutional Operating System (Hardened Multi-Tier Platform)",
    version="1.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Idempotency-Key",
        "X-Connector-Key",
        "X-Kiosk-Token",
        "X-Request-ID",
        "X-Requested-With",
    ],
)


@app.middleware("http")
async def structured_json_request_logging(request: Request, call_next):
    """Step 6: Structured JSON HTTP logging with request_id, opaque tenant_id, route, status_code, latency_ms — never raw tokens or PII."""
    req_id = (request.headers.get("x-request-id") or "").strip() or uuid.uuid4().hex[:16]
    t0 = time.perf_counter()
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    response.headers["X-Request-ID"] = req_id

    # Extract opaque tenant_id without logging PII, emails, headers, or tokens
    tenant_id = request.query_params.get("tenant_id") or "-"
    if tenant_id == "-":
        parts = [p for p in request.url.path.split("/") if p]
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "v1":
            if parts[2] in (
                "kiosk", "gatepasses", "sla", "sustainability", "voice",
                "vault", "storage", "org-workspace", "org-profile",
                "campus", "spatial", "notifications", "stream",
            ):
                tenant_id = parts[3]

    log_event(
        http_logger,
        "http_request",
        request_id=req_id,
        tenant_id=tenant_id,
        method=request.method,
        route=request.url.path,
        status_code=response.status_code,
        latency_ms=latency_ms,
    )
    return response


def _rate_limit_identity(request: Request) -> str:
    """
    Count signed-in people by account, so a campus behind one address does not share a limit.
    Everyone else is counted by address: only the entry added by our own proxy is trusted,
    because earlier entries in X-Forwarded-For are written by the caller.
    """
    auth_header = request.headers.get("authorization", "")
    token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else request.cookies.get(SESSION_COOKIE_NAME)
    claims = verify_jwt(token, auth_manager.jwt_secret) if token else None
    if claims and claims.get("email"):
        return f"user:{claims['email']}"
    hops = max(0, int(os.getenv("TRUSTED_PROXY_HOPS", "0") or "0"))
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if hops and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else "unknown"


@app.exception_handler(DatabaseUnavailableError)
async def database_unavailable(_request: Request, exc: DatabaseUnavailableError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)}, headers={"Retry-After": "5"})


@app.middleware("http")
async def security_headers_and_rate_limit(request: Request, call_next):
    client_ip = _rate_limit_identity(request)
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
    changed = request.method in ("POST", "PATCH", "PUT", "DELETE") and 200 <= response.status_code < 300
    if changed or store.needs_save:
        path = request.url.path
        # High-churn kiosk/telemetry routes write directly to normalized tables;
        # still keep primary_snapshot consistent under distributed lock for non-reset mutations.
        if not path.endswith("/persistence/reset"):
            try:
                store.needs_save = False
                persistence.save_store(store)
            except DatabaseUnavailableError as exc:
                return JSONResponse(
                    status_code=503, content={"detail": f"Your change could not be saved. {exc}"}
                )
    return response


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(
        str(FRONTEND_DIR / "index.html"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


# Mount all 6 bounded domain APIRouters
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(kiosks_router)
app.include_router(telemetry_router)
app.include_router(copilot_router)
app.include_router(spaces_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=True)
