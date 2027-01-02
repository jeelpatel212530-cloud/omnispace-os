"""Offline-First Kiosk, Idempotent Queue Sync, SSE Stream, Gatepasses, SLA & Sustainability APIRouter (Steps 2, 4 & 5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import ConfigDict, Field

from backend.core import TenantIsolationError, event_for_outsiders
from backend.deps import (
    FRONTEND_DIR,
    OPS_ROLES,
    STAFF_ROLES,
    _authorize,
    _authorize_device,
    _authorize_kiosk,
    _current_session,
    _handle_err,
    _kiosk_device,
    _require_role,
    _resolve_actor,
    _session_email,
    asset_wo_engine,
    auth_manager,
    gatepass_engine,
    kiosk_cookie_name,
    kiosk_engine,
    notification_dispatcher,
    notify_late_repairs,
    persistence,
    platform_access,
    realtime_broker,
    require_mutation_auth,
    sla_engine,
    store,
    sustainability_engine,
    may_see_event,
)
from backend.platform_access import PLATFORM_ROLES
from backend.public_address import is_https
from backend.routers.body import Body

router = APIRouter(dependencies=[Depends(require_mutation_auth)])


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class GatepassCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    visitor_label: str
    pass_type: str = "visitor"  # noqa: S105
    host_label: str = "Campus Host"
    destination_space_id: Optional[str] = None
    gate_id: str = "MAIN_GATE"
    parking_bay_id: Optional[str] = None
    valid_minutes: int = 120
    valid_until_iso: Optional[str] = None
    auto_approve: bool = False


class GatepassActionReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    approver: str = "Host Admin"
    reason: str = "Revoked"


class GatepassScanReq(Body):
    tenant_id: str
    qr_token: str
    action: str = "CHECK_IN"


class StrictGateParkingTelemetryReq(Body):
    """Step 2: Strict Zero-PII gate/parking telemetry schema (`extra='forbid'`)."""

    model_config = ConfigDict(extra="forbid")

    gate_id: Optional[str] = None
    parking_bay_id: Optional[str] = None
    occupied: Optional[bool] = None
    occupied_bays: Optional[int] = Field(default=None, ge=0, le=50000)
    total_bays: Optional[int] = Field(default=None, ge=0, le=50000)
    active_visitor_count: Optional[int] = Field(default=None, ge=0, le=50000)
    gate_capacity: Optional[int] = Field(default=None, ge=1, le=50000)
    queue_count: Optional[int] = Field(default=None, ge=0, le=10000)
    status: Optional[str] = None


class SLAPolicyUpdateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    timers_minutes: Dict[str, int]


class ShiftCreateReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    person_name: str
    role_title: str
    department: str = "Operations"
    start_hour: int = 8
    end_hour: int = 16
    is_supervisor: bool = False
    escalation_tier: int = 1


class WorkOrderSLAReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    space_id: str
    description: str
    category: str = ""
    priority: str = "MEDIUM"
    custom_sla_minutes: Optional[int] = None
    backdate_minutes: int = Field(default=0, ge=0, le=525600)


class SustainabilityRecordReq(Body):
    tenant_id: str
    role: str = "FACILITY_MANAGER"
    space_id: str
    idle_hours: float
    hvac_kw: Optional[float] = None  # what the equipment uses; without it only the hours are recorded
    lighting_kw: Optional[float] = None
    grid_emission_factor: Optional[float] = None


class KioskActionReq(Body):
    action_type: str  # QR_CHECK_IN | EARLY_RELEASE | REPORT_FAULT | TURNOVER_COMPLETE
    idempotency_key: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    client_timestamp: Optional[str] = None


class KioskOfflineSyncReq(Body):
    actions: List[Dict[str, Any]]
    sent_at: Optional[str] = None  # by the clock of the tablet, which can be wrong


# ------------------------------------------------------------------
# Tenant-Isolated Real-Time SSE Push Broker
# ------------------------------------------------------------------
def _authorize_stream(request: Request, tenant_id: str) -> Tuple[Optional[str], Callable[[], bool], Callable[[str], bool], Callable[[Dict[str, Any]], Dict[str, Any]]]:
    """
    Members get the events of their organisation that are for their role; a kiosk gets only its own room's events.
    Also returns a check the feed repeats, so it closes when that access ends, and which events are shown, and how much of each.
    """
    device = _kiosk_device(request, tenant_id) if _current_session(request) is None else None
    if device:
        return str(device["space_id"]), lambda: _kiosk_device(request, tenant_id, device["space_id"]) is not None, lambda _event_type: True, event_for_outsiders
    _, role = _authorize(request, tenant_id)
    return None, lambda: _still_a_member(request, tenant_id), lambda event_type: may_see_event(role, event_type), (lambda evt: evt) if role in STAFF_ROLES else event_for_outsiders


def _still_a_member(request: Request, tenant_id: str) -> bool:
    """Asked again before each event: the account, its institution and the platform team's permission can have ended."""
    session = _current_session(request)
    if session is None:
        return not auth_manager.require_auth
    if session["role"] in PLATFORM_ROLES:
        return platform_access.may_open(tenant_id, session["role"])
    return session["tenant_id"] == tenant_id


@router.get("/api/v1/stream/{target_tenant_id}")
async def sse_stream_tenant(
    target_tenant_id: str,
    request: Request,
    heartbeat_seconds: float = Query(15.0, ge=1.0, le=60.0),
    max_events: Optional[int] = Query(None, ge=1, le=500),
) -> StreamingResponse:
    try:
        only_space_id, still_allowed, sees, shown = _authorize_stream(request, target_tenant_id)
        store._assert_tenant(target_tenant_id)
        last_event_id = request.headers.get("last-event-id") or request.query_params.get("last_event_id")
        return StreamingResponse(
            realtime_broker.stream_tenant_events(
                target_tenant_id,
                heartbeat_seconds=heartbeat_seconds,
                max_events=max_events,
                last_event_id=last_event_id,
                only_space_id=only_space_id,
                still_allowed=still_allowed,
                sees=sees,
                shown=shown,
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


@router.get("/api/v1/stream")
async def sse_stream(
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    max_events: Optional[int] = Query(None, ge=1, le=500),
) -> StreamingResponse:
    try:
        only_space_id, still_allowed, sees, shown = _authorize_stream(request, tenant_id)
        store._assert_tenant(tenant_id)
        last_event_id = request.headers.get("last-event-id") or request.query_params.get("last_event_id")
        return StreamingResponse(
            realtime_broker.stream_tenant_events(
                tenant_id, max_events=max_events, last_event_id=last_event_id,
                only_space_id=only_space_id, still_allowed=still_allowed,
                sees=sees,
                shown=shown,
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


# ------------------------------------------------------------------
# Visitor, Gatepass & Parking Management
# ------------------------------------------------------------------
@router.get("/api/v1/gatepasses/{target_tenant_id}")
def list_tenant_gatepasses(target_tenant_id: str, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _, role = _authorize(request, target_tenant_id, STAFF_ROLES)
        listed = gatepass_engine.list_gatepasses(target_tenant_id)
        if role not in OPS_ROLES:  # a teacher sees the passes they asked for
            email = _session_email(request)
            listed["gatepasses"] = [p for p in listed["gatepasses"] if email and p.get("created_by") == email]
        return listed
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/gatepasses/{target_tenant_id}")
def create_tenant_gatepass(
    target_tenant_id: str, req: GatepassCreateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        _require_role(resolved_role, STAFF_ROLES)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass creation denied.")
        gp = gatepass_engine.create_gatepass(
            target_tenant_id, resolved_role, req.visitor_label, req.pass_type,
            req.host_label, req.destination_space_id, req.gate_id,
            req.parking_bay_id, req.valid_minutes, req.valid_until_iso, req.auto_approve,
            created_by=_session_email(request),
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


@router.post("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/approve")
def approve_tenant_gatepass(
    target_tenant_id: str, pass_id: str, req: GatepassActionReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass approval denied.")
        gp = gatepass_engine.approve_gatepass(target_tenant_id, resolved_role, pass_id, _session_email(request) or req.approver)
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


@router.post("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/revoke")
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


@router.post("/api/v1/gatepasses/{target_tenant_id}/scan")
def scan_tenant_gatepass(target_tenant_id: str, req: GatepassScanReq, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, target_tenant_id, OPS_ROLES)
        if req.tenant_id != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass scan denied.")
        return gatepass_engine.scan_gatepass(target_tenant_id, req.qr_token, req.action)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/qr.png")
def get_gatepass_qr_png(target_tenant_id: str, pass_id: str, request: Request = None) -> Response:  # type: ignore[assignment]
    try:
        _authorize(request, target_tenant_id, OPS_ROLES)
        png = gatepass_engine.render_gatepass_qr_png(target_tenant_id, pass_id)
        return Response(content=png, media_type="image/png")
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/gatepasses/{target_tenant_id}/telemetry")
def update_gate_parking_telemetry(
    target_tenant_id: str, payload: StrictGateParkingTelemetryReq, request: Request = None  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize_device(request, target_tenant_id, OPS_ROLES)
        data = payload.model_dump(exclude_none=True)
        for sent, stored in (("parking_bay_id", "bay_id"), ("occupied_bays", "occupied_slots"), ("total_bays", "total_slots")):
            if sent in data:
                data[stored] = data.pop(sent)
        return gatepass_engine.update_gate_parking_telemetry(target_tenant_id, data)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# SLA Escalation Engine & Shift/Roster
# ------------------------------------------------------------------
@router.get("/api/v1/sla/{target_tenant_id}/policy")
def get_tenant_sla_policy(target_tenant_id: str, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, target_tenant_id)
        return sla_engine.get_sla_policy(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/sla/{target_tenant_id}/policy")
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


@router.get("/api/v1/sla/{target_tenant_id}/roster")
def get_tenant_roster(target_tenant_id: str, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, target_tenant_id, OPS_ROLES)
        return sla_engine.get_on_duty_roster(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sla/{target_tenant_id}/roster")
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


@router.delete("/api/v1/sla/{target_tenant_id}/roster/{shift_id}")
def delete_tenant_shift(target_tenant_id: str, shift_id: str, request: Request, role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, target_tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant shift roster update denied.")
        return sla_engine.delete_shift(target_tenant_id, resolved_role, shift_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sla/{target_tenant_id}/work-orders")
def create_sla_work_order(target_tenant_id: str, req: WorkOrderSLAReq, request: Request) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant work order creation denied.")
        return asset_wo_engine.create_work_order(
            target_tenant_id, resolved_role, req.space_id, req.description, category=req.category, priority=req.priority,
            sla_minutes=req.custom_sla_minutes, since=datetime.now(timezone.utc) - timedelta(minutes=req.backdate_minutes),
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sla/{target_tenant_id}/work-orders/{ticket_id}/acknowledge")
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
        _require_role(resolved_role, OPS_ROLES)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant work order acknowledgement denied.")
        return sla_engine.acknowledge_work_order(target_tenant_id, resolved_role, ticket_id, _session_email(request) or actor_name)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sla/{target_tenant_id}/watchdog")
def run_tenant_sla_watchdog(target_tenant_id: str, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, target_tenant_id, OPS_ROLES)
        res = sla_engine.run_sla_watchdog(target_tenant_id)
        notify_late_repairs(target_tenant_id, res["escalations"])
        return res
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Zone-Level Energy, Carbon & ESG Telemetry
# ------------------------------------------------------------------
@router.get("/api/v1/sustainability/{target_tenant_id}/dashboard")
def get_tenant_sustainability(
    target_tenant_id: str,
    grid_emission_factor: Optional[float] = Query(None),
    request: Request = None,  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id)
        return sustainability_engine.get_sustainability_dashboard(target_tenant_id, grid_emission_factor)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sustainability/{target_tenant_id}/record")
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
# Offline-First PWA & Room Kiosk Mode (Steps 2 & 4)
# ------------------------------------------------------------------
@router.get("/manifest.json")
def serve_pwa_manifest() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "manifest.json"), media_type="application/manifest+json")


@router.get("/favicon.ico", include_in_schema=False)
def serve_icon() -> FileResponse:
    """Browsers ask for it themselves, for a picture or a file in its own tab for example, where no page names one."""
    return FileResponse(str(FRONTEND_DIR / "badges" / "shadow-wolf.svg"), media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=604800"})


@router.get("/sw.js")
def serve_service_worker() -> FileResponse:
    return FileResponse(
        str(FRONTEND_DIR / "sw.js"),
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )


@router.get("/kiosk/{target_tenant_id}/{space_id}")
def serve_room_kiosk(target_tenant_id: str, space_id: str) -> FileResponse:  # noqa: ARG001
    """The same empty page for every address, so that nobody can find out which rooms exist. The page itself asks, with the tablet's key."""
    return FileResponse(str(FRONTEND_DIR / "kiosk.html"), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@router.post("/api/v1/kiosk/{target_tenant_id}/{space_id}/session")
def start_room_kiosk_session(target_tenant_id: str, space_id: str, request: Request) -> JSONResponse:
    """Swap the one-time setup token for an HttpOnly cookie, so page scripts never hold the token."""
    raw = request.headers.get("x-kiosk-token")
    device = auth_manager.verify_kiosk_device_token(
        raw, expected_tenant_id=target_tenant_id, expected_space_id=space_id
    )
    if not device:
        raise HTTPException(status_code=401, detail="This kiosk setup link is invalid, expired or revoked.")
    resp = JSONResponse({"status": "registered", "tenant_id": target_tenant_id, "space_id": space_id})
    resp.set_cookie(
        key=kiosk_cookie_name(target_tenant_id, space_id),
        value=str(raw).strip(),
        max_age=86400 * 365,
        path="/api/v1/",
        httponly=True,
        samesite="strict",
        secure=is_https(request),
    )
    return resp


@router.get("/api/v1/kiosk/{target_tenant_id}/{space_id}/status")
def get_room_kiosk_status(target_tenant_id: str, space_id: str, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _, role = _authorize_kiosk(request, target_tenant_id, space_id)
        status = kiosk_engine.get_kiosk_status(target_tenant_id, space_id)
        if role not in STAFF_ROLES | {"KIOSK_DEVICE"}:
            status["qr_token"] = None  # with this code a student could check in from anywhere
        return status
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/kiosk/{target_tenant_id}/{space_id}/action")
def post_room_kiosk_action(
    target_tenant_id: str, space_id: str, req: KioskActionReq, request: Request
) -> Dict[str, Any]:
    try:
        _authorize_kiosk(request, target_tenant_id, space_id, STAFF_ROLES)
        idem_key = (request.headers.get("idempotency-key") or req.idempotency_key or "").strip()
        if not idem_key:
            raise ValueError("Idempotency-Key header or idempotency_key body field is required.")

        cached = persistence.get_idempotency_result(target_tenant_id, idem_key)
        if cached is not None:
            replay = dict(cached)
            replay["deduplicated"] = True
            return replay

        res = kiosk_engine.execute_kiosk_action(
            target_tenant_id, space_id, req.action_type,
            idem_key, req.payload, req.client_timestamp,
        )
        persistence.store_idempotency_result(target_tenant_id, idem_key, res)
        return res
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/kiosk/{target_tenant_id}/{space_id}/sync")
def sync_room_kiosk_queue(
    target_tenant_id: str, space_id: str, req: KioskOfflineSyncReq, request: Request = None  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize_kiosk(request, target_tenant_id, space_id, STAFF_ROLES)
        header_key = (request.headers.get("idempotency-key") if request is not None else "") or ""
        header_key = header_key.strip()
        if header_key:
            cached = persistence.get_idempotency_result(target_tenant_id, header_key)
            if cached is not None:
                replay = dict(cached)
                replay["deduplicated"] = True
                return replay

        # Deduplicate individual actions against durable idempotency table
        results = []
        applied = 0
        deduplicated = 0
        for act in req.actions:
            ak = str(act.get("idempotency_key") or "").strip()
            if ak:
                prev = persistence.get_idempotency_result(target_tenant_id, ak)
                if prev is not None:
                    item = dict(prev)
                    item["deduplicated"] = True
                    results.append(item)
                    deduplicated += 1
                    continue
            r = kiosk_engine.execute_kiosk_action(
                target_tenant_id,
                space_id,
                str(act.get("action_type", "QR_CHECK_IN")),
                ak or f"sync-{len(results)}",
                act.get("payload"),
                act.get("client_timestamp"),
                req.sent_at,
            )
            if r.get("deduplicated"):
                deduplicated += 1
            else:
                applied += 1
                if ak:
                    persistence.store_idempotency_result(target_tenant_id, ak, r)
            results.append(r)

        out = {
            "tenant_id": target_tenant_id,
            "space_id": space_id,
            "applied": applied,
            "deduplicated": deduplicated,
            "total": len(req.actions),
            "results": results,
            "kiosk_status": kiosk_engine.get_kiosk_status(target_tenant_id, space_id),
        }
        if header_key:
            persistence.store_idempotency_result(target_tenant_id, header_key, out)
        return out
    except Exception as exc:
        _handle_err(exc)
