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

import asyncio
import contextlib
import json
import logging
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
from typing import Any, Callable, Dict, List, Optional

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend import audit_trail, branches as branches_, institution_parts, measuring
from backend.auth import SESSION_COOKIE_NAME, verify_jwt
from backend.deps import (
    BRANCH_HEADER,
    CORS_ALLOWED_ORIGINS,
    FRONTEND_DIR,
    _current_session,
    _handle_err,
    _resolve_actor,
    asset_wo_engine,
    auth_manager,
    background_scheduler,
    bms_engine,
    branch_asked_for,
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
    phase6_engine,
    platform_access,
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
)
from backend.layout import PLATFORM, Changes, current_work
from backend.logging_utils import log_event
from backend.persistence import ChangedMeanwhile, DatabaseUnavailableError, Work
from backend.platform_access import PLATFORM_ROLES
from backend.public_address import is_https, sender_of
from backend.routers import auth as _auth_mod
from backend.routers import (
    auth_router,
    copilot_router,
    health_router,
    kiosks_router,
    spaces_router,
    telemetry_router,
)
from backend.routers import copilot as _copilot_mod
from backend.routers import health as _health_mod
from backend.routers import kiosks as _kiosks_mod
from backend.routers import spaces as _spaces_mod
from backend.routers import telemetry as _telemetry_mod
from backend.routers.auth import (
    RoleSwitchToggleReq,
    auth_me,
    auth_toggle_role_switch,
)
from backend.routers.body import RequestLimit
from backend.routers.agent import router as agent_router
from backend.routers.attendance import router as attendance_router
from backend.routers.audit import router as audit_router
from backend.routers.allocation import router as allocation_router
from backend.routers.branches import router as branches_router
from backend.routers.tasks import router as tasks_router
from backend.routers.institution_parts import router as institution_parts_router
from backend.routers.festive import router as festive_router
from backend.routers.foresight import router as foresight_router
from backend.routers.architect import router as architect_router
from backend.routers.building_plans import router as building_plans_router
from backend.routers.campus_maps import router as campus_maps_router
from backend.routers.interiors import router as interiors_router
from backend.routers.computers import router as computers_router
from backend.routers.exams import router as exams_router
from backend.routers.knowledge import router as knowledge_router
from backend.routers.sources import router as sources_router
from backend.routers.spaces import (
    StorageConnectionCreateReq,
    add_org_storage_connection,
    get_master_owner_dashboard,
    get_org_workspace,
    test_org_storage_connection,
)
from backend.stage6_hardening import apply_security_headers
from backend.tenant_vault import ProtectedDataLockedError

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


async def _follow_other_workers() -> None:
    """Every second: share the request counts, and while someone here has a live screen open, look for changes made on other workers."""
    while True:
        await asyncio.sleep(1)
        try:
            if persistence.backend != "sqlite" and rate_limiter.wants_to_share():  # a local file has only one worker
                await run_in_threadpool(rate_limiter.share, persistence, auth_manager.jwt_secret)
            if realtime_broker.active_subscriber_count():
                await run_in_threadpool(persistence.refresh, store)
        except DatabaseUnavailableError:
            pass  # it may be back in a second
        except Exception as exc:  # this must go on as long as the server runs
            log_event(http_logger, "following_other_workers_failed", level=logging.ERROR, error=repr(exc))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await background_scheduler.start()
    following = asyncio.create_task(_follow_other_workers())
    try:
        yield
    finally:
        following.cancel()
        await background_scheduler.stop()


app = FastAPI(
    title="OmniSpace Institutional Operating System (Hardened Multi-Tier Platform)",
    version="1.1.0",
    lifespan=lifespan,
    openapi_url=None if settings.require_auth else "/openapi.json",  # the list of all addresses, for developers
)

# Requests that wait for an outside service (AI, speech, cloud). They must not keep a whole institution
# waiting, so they run without its turn, and once more with it if its data changed in the meantime.
SLOW_PATHS = re.compile(r"^/api/v1/(copilot/chat$|voice/|spatial/[^/]+/(generate|extract)|(storage|notifications)/.+/test$|storage/.+/backups$|sources/[^/]+/(look|preview|connect|.+/read)$|exams/[^/]+/plans/[^/]+/solve$|tasks/[^/]+/[^/]+/step$|room-plans/[^/]+/plans/[^/]+/(solve|classes/[^/]+/room)$|building-plans/[^/]+(/drawing|/[^/]+/names)?$|architect/[^/]+/[^/]+/(drawings|files/[^/]+/done)$|foresight/[^/]+/what-if$|interiors/[^/]+/buildings/[^/]+/wish$|knowledge/[^/]+$)")
# These open no change of their own here. Signing in makes its change itself, in backend/people.py and backend/local_accounts.py.
NO_DATA_PATHS = re.compile(
    r"^/(static/.*|sw\.js|manifest\.json|health/live|api/v1/health/live|api/v1/persistence/reset|api/(v1/)?auth/callback|api/v1/auth/password|api/v1/connectors/[^/]+/jobs/(take|[0-9a-f]+/done))?$"
)
# A thread here may wait for an institution's turn. Handlers and saving use other threads, so the request
# whose turn it is can always go on.
_waiting = ThreadPoolExecutor(max_workers=64, thread_name_prefix="waiting-for-turn")


async def _in_waiting_thread(call: Callable[[], Any], if_cancelled: Callable[[Any], None] = lambda _result: None) -> Any:
    future = _waiting.submit(call)
    try:
        return await asyncio.wrap_future(future)
    except asyncio.CancelledError:
        future.add_done_callback(lambda f: None if f.cancelled() or f.exception() else if_cancelled(f.result()))
        raise


class SaveChanges:
    """
    Gives every request its own copy of the data it changes, and saves that before the answer is sent.
    How a change is made safely is described in backend/persistence.py.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or NO_DATA_PATHS.match(path):
            await self.app(scope, receive, send)
            return
        reading = scope["method"] in ("GET", "HEAD", "OPTIONS")
        request = Request(scope, receive)
        body = b"" if reading else await request.body()
        free = reading or bool(SLOW_PATHS.match(path))  # runs without waiting for a turn
        self._note_branch(scope, request, body)
        about = self._institution(request, body) if not free or _signed_in(request) else []
        hold = [] if free else about
        try:
            if path.startswith("/api/v1/stream"):
                await self._stream(scope, receive, send)
                return
            try:
                answer = await self._run(scope, receive, body, hold, reading, strict=free, about=about)
            except ChangedMeanwhile as exc:
                # Nothing was saved or sent, so do it again, this time with every turn it needs.
                answer = await self._run(scope, receive, body, sorted({*hold, *exc.institutions}), reading=False, strict=False, about=about)
        except (ChangedMeanwhile, institution_parts.LimitReached, ProtectedDataLockedError) as exc:
            answer = self._error(409, str(exc))
        except DatabaseUnavailableError as exc:
            answer = self._error(503, str(exc) if reading else f"Your change could not be saved. {exc}")
        for message in answer:
            await send(message)

    async def _run(
        self, scope: Dict[str, Any], receive: Any, body: bytes, hold: List[str], reading: bool, strict: bool, about: List[str]
    ) -> List[Dict[str, Any]]:
        """Run the request on its own copy, save, and return the answer to send."""
        answer: List[Dict[str, Any]] = []
        rest = [{"type": "http.request", "body": body, "more_body": False}]

        async def replay() -> Dict[str, Any]:
            return rest.pop() if rest else await receive()

        async def keep(message: Dict[str, Any]) -> None:
            answer.append(message)

        if hold:
            work = await _in_waiting_thread(partial(Work, persistence, store, hold, about=about), Work.abandon)
        else:
            work = await run_in_threadpool(Work, persistence, store, (), reading, about)
        token = current_work.set(work)
        try:
            inner = dict(scope)
            await self.app(inner, replay, keep)
            status = answer[0]["status"]
            scope.setdefault("measured", {})["route"] = getattr(inner.get("route"), "path", "")
            if status < 500:
                note = partial(self._check_and_line, inner, answer[0], body, work)
                save = partial(work.finish, refused=status >= 400, strict=strict, note=note)
                if hold:
                    await run_in_threadpool(save)
                elif status == 403 or self._is_download(answer[0]) or await run_in_threadpool(work.view.changes, status >= 400):
                    await _in_waiting_thread(save)
        finally:
            current_work.reset(token)
            work.abandon()
        return answer

    async def _stream(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        """A live feed: what signing in to it changed is saved first, then it follows the shared data."""
        work = await run_in_threadpool(Work, persistence, store, (), True)
        token = current_work.set(work)

        async def save_then_send(message: Dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                with contextlib.suppress(ChangedMeanwhile):  # only a count of uses, and someone else just counted
                    await _in_waiting_thread(partial(work.finish, refused=message["status"] >= 400))
            await send(message)

        try:
            await self.app(scope, receive, save_then_send)
        finally:
            current_work.reset(token)
            work.abandon()

    @staticmethod
    def _is_download(start: Dict[str, Any]) -> bool:
        return any(name == b"content-disposition" and value.startswith(b"attachment") for name, value in start["headers"])

    def _check_and_line(self, scope: Dict[str, Any], start: Dict[str, Any], body: bytes, work: Work, changes: Changes) -> Optional[Dict[str, Any]]:
        if start["status"] < 400 and not scope["path"].startswith(("/api/auth/", "/api/v1/auth/")):  # nobody is locked out by a limit
            institution_parts.check_limits({tenant: {name for name, _, _ in rows} for tenant, rows in changes.rows.items()}, work.view.base, work.view, store.count)
        return self._line(scope, start, body, work, changes)

    def _line(self, scope: Dict[str, Any], start: Dict[str, Any], body: bytes, work: Work, changes: Changes) -> Optional[Dict[str, Any]]:
        """This request in the list of who changed what. Never what was sent: only which records it was about."""
        request = Request(scope)
        claims = scope.get("signed_in_as") or _signed_in(request)  # the token may be older than somebody's role
        route = scope.get("route")
        if not claims or route is None:
            return None
        about = {k: v for k, v in scope.get("path_params", {}).items() if k not in ("tenant_id", "target_tenant_id")}
        changed = {name for rows in changes.rows.values() for name, _, _ in rows} | work.touched
        tenant_id = scope.get("platform_in") if claims.get("role") in PLATFORM_ROLES else claims.get("tenant_id")
        if tenant_id not in store.organizations:
            tenant_id = self._institution(request, body)[0]
        return audit_trail.of_request(claims, tenant_id, scope["method"], route.path, about, start["status"], changed, self._is_download(start))

    @staticmethod
    def _named_in(body: bytes) -> Optional[str]:
        if body[:1] == b"{" and b'"tenant_id"' in body:
            with contextlib.suppress(ValueError):
                named = json.loads(body).get("tenant_id")
                return named if isinstance(named, str) else None
        return None

    def _note_branch(self, scope: Dict[str, Any], request: Request, body: bytes) -> None:
        """An institution named only in what is sent counts too. Otherwise something meant for London could be done at home."""
        home = str((_signed_in(request) or {}).get("tenant_id") or "")
        if body and len(branches_.family(store.organizations, home)) > 1:
            scope["branch_in_body"] = self._named_in(body)

    @staticmethod
    def _institution(request: Request, body: bytes) -> List[str]:
        """
        Whose turn to wait for. If this is wrong the change is still safe: the check when saving finds
        out if something was overtaken, and the request runs again.
        """
        claims = _signed_in(request)
        if claims and claims.get("role") not in PLATFORM_ROLES:
            if claims.get("tenant_id") not in store.organizations:
                return [PLATFORM]
            named = (*request.url.path.split("/"), request.query_params.get("tenant_id"), request.scope.get("branch_in_body"))
            return [branch_asked_for(claims["tenant_id"], named, request.headers.get(BRANCH_HEADER))]
        named = [*request.url.path.split("/"), request.query_params.get("tenant_id"), SaveChanges._named_in(body)]
        return [name for name in named if isinstance(name, str) and name in store.organizations][:1] or [PLATFORM]

    @staticmethod
    def _error(status: int, detail: str) -> List[Dict[str, Any]]:
        response = JSONResponse({"detail": detail}, status_code=status, headers={"Retry-After": "5"})
        return [
            {"type": "http.response.start", "status": status, "headers": response.raw_headers},
            {"type": "http.response.body", "body": response.body},
        ]


app.add_middleware(SaveChanges)  # first added = innermost: refused callers never get this far

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Idempotency-Key",
        "X-Branch",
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
    measured = request.scope.setdefault("measured", {})
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    measuring.request_done(request.method, measured.get("route") or "other", response.status_code, latency_ms / 1000)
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


def _signed_in(request: Request) -> Optional[Dict[str, Any]]:
    """What the caller's sign-in token says, checked by its signature only."""
    auth_header = request.headers.get("authorization", "")
    token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else request.cookies.get(SESSION_COOKIE_NAME)
    return verify_jwt(token, auth_manager.jwt_secret) if token else None


def _rate_limit_identity(request: Request) -> str:
    """
    Count signed-in people by account, so a campus behind one address does not share a limit.
    Everyone else is counted by address.
    """
    claims = _signed_in(request)
    if claims and claims.get("email"):
        return f"user:{claims['email']}"
    return sender_of(request)


@app.exception_handler(RequestValidationError)
async def not_as_expected(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Says what is wrong with which field, but does not send back what was typed in: it can be long, or a secret."""
    return JSONResponse(status_code=422, content={"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]})


@app.exception_handler(DatabaseUnavailableError)
async def database_unavailable(_request: Request, exc: DatabaseUnavailableError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)}, headers={"Retry-After": "5"})


@app.middleware("http")
async def security_headers_and_rate_limit(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("sec-fetch-site") == "cross-site" and request.headers.get("origin", "") not in CORS_ALLOWED_ORIGINS:
        # The cookies are SameSite=Lax already, so this is a second lock: every browser of today says where a request comes from.
        return JSONResponse(status_code=403, content={"detail": "This came from another website, so nothing was changed. Please do it in OmniSpace itself."})
    client_ip = _rate_limit_identity(request)
    rl = rate_limiter.check(client_ip, request.url.path, request.method)
    if not rl["allowed"]:
        resp = JSONResponse(
            status_code=429,
            content={
                "detail": f"Too many requests in a short time. Please try again in {rl['reset_in']} seconds.",
                "retry_after_seconds": rl["reset_in"],
            },
        )
        resp.headers["Retry-After"] = str(rl["reset_in"])
        resp.headers["X-RateLimit-Limit"] = str(rl["limit"])
        resp.headers["X-RateLimit-Remaining"] = "0"
        apply_security_headers(resp, is_https=is_https(request))
        return resp

    response = await call_next(request)
    if not rl.get("exempt"):
        response.headers["X-RateLimit-Limit"] = str(rl["limit"])
        response.headers["X-RateLimit-Remaining"] = str(rl["remaining"])
        response.headers["X-RateLimit-Reset"] = str(rl["reset_in"])
    apply_security_headers(response, is_https=is_https(request))
    return response


app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)  # not pictures, videos, sounds and the live connection

app.add_middleware(RequestLimit)  # last added = outermost: nothing reads a request that is too large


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
app.include_router(sources_router)
app.include_router(attendance_router)
app.include_router(exams_router)
app.include_router(allocation_router)
app.include_router(building_plans_router)
app.include_router(campus_maps_router)
app.include_router(architect_router)
app.include_router(interiors_router)
app.include_router(computers_router)
app.include_router(foresight_router)
app.include_router(tasks_router)
app.include_router(institution_parts_router)
app.include_router(festive_router)
app.include_router(branches_router)
app.include_router(audit_router)
app.include_router(agent_router)
app.include_router(knowledge_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=True)
