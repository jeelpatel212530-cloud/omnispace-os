"""Offline-First Kiosk, Idempotent Queue Sync, SSE Stream, Gatepasses, SLA & Sustainability APIRouter (Steps 2, 4 & 5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.core import PermissionDeniedError, TenantIsolationError
from backend.deps import (
    FRONTEND_DIR,
    asset_wo_engine,
    gatepass_engine,
    kiosk_engine,
    notification_dispatcher,
    persistence,
    realtime_broker,
    require_mutation_auth,
    sla_engine,
    store,
    sustainability_engine,
    _current_session,
    _handle_err,
    _resolve_actor,
)

router = APIRouter(dependencies=[Depends(require_mutation_auth)])


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class GatepassCreateReq(BaseModel):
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


class GatepassActionReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    approver: str = "Host Admin"
    reason: str = "Revoked"


class GatepassScanReq(BaseModel):
    tenant_id: str
    qr_token: str
    action: str = "CHECK_IN"


class StrictGateParkingTelemetryReq(BaseModel):
    """Step 2: Strict Zero-PII gate/parking telemetry schema (`extra='forbid'`)."""

    model_config = ConfigDict(extra="forbid")

    gate_id: Optional[str] = None
    parking_bay_id: Optional[str] = None
    occupied: Optional[bool] = None
    occupied_bays: Optional[int] = Field(default=None, ge=0, le=50000)
    total_bays: Optional[int] = Field(default=None, ge=0, le=50000)
    queue_count: Optional[int] = Field(default=None, ge=0, le=10000)
    status: Optional[str] = None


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


class SustainabilityRecordReq(BaseModel):
    tenant_id: str
    role: str = "FACILITY_MANAGER"
    space_id: str
    idle_hours: float = 1.5
    hvac_kw: float = 3.2
    lighting_kw: float = 0.6
    grid_emission_factor: Optional[float] = None


class KioskActionReq(BaseModel):
    action_type: str  # QR_CHECK_IN | EARLY_RELEASE | REPORT_FAULT | TURNOVER_COMPLETE
    idempotency_key: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    client_timestamp: Optional[str] = None


class KioskOfflineSyncReq(BaseModel):
    actions: List[Dict[str, Any]]


# ------------------------------------------------------------------
# Tenant-Isolated Real-Time SSE Push Broker
# ------------------------------------------------------------------
@router.get("/api/v1/stream/{target_tenant_id}")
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


@router.get("/api/v1/stream")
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
# Visitor, Gatepass & Parking Management
# ------------------------------------------------------------------
@router.get("/api/v1/gatepasses/{target_tenant_id}")
def list_tenant_gatepasses(target_tenant_id: str) -> Dict[str, Any]:
    try:
        return gatepass_engine.list_gatepasses(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/gatepasses/{target_tenant_id}")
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


@router.post("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/approve")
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
def scan_tenant_gatepass(target_tenant_id: str, req: GatepassScanReq) -> Dict[str, Any]:
    try:
        if req.tenant_id != target_tenant_id:
            raise TenantIsolationError("Cross-tenant gatepass scan denied.")
        return gatepass_engine.scan_gatepass(target_tenant_id, req.qr_token, req.action)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/gatepasses/{target_tenant_id}/{pass_id}/qr.png")
def get_gatepass_qr_png(target_tenant_id: str, pass_id: str) -> Response:
    try:
        png = gatepass_engine.render_gatepass_qr_png(target_tenant_id, pass_id)
        return Response(content=png, media_type="image/png")
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/gatepasses/{target_tenant_id}/telemetry")
def update_gate_parking_telemetry(
    target_tenant_id: str, payload: StrictGateParkingTelemetryReq
) -> Dict[str, Any]:
    try:
        return gatepass_engine.update_gate_parking_telemetry(
            target_tenant_id, payload.model_dump(exclude_none=True)
        )
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# SLA Escalation Engine & Shift/Roster
# ------------------------------------------------------------------
@router.get("/api/v1/sla/{target_tenant_id}/policy")
def get_tenant_sla_policy(target_tenant_id: str) -> Dict[str, Any]:
    try:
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
def get_tenant_roster(target_tenant_id: str) -> Dict[str, Any]:
    try:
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


@router.post("/api/v1/sla/{target_tenant_id}/work-orders")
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
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant work order acknowledgement denied.")
        return sla_engine.acknowledge_work_order(target_tenant_id, resolved_role, ticket_id, actor_name)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sla/{target_tenant_id}/watchdog")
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
# Zone-Level Energy, Carbon & ESG Telemetry
# ------------------------------------------------------------------
@router.get("/api/v1/sustainability/{target_tenant_id}/dashboard")
def get_tenant_sustainability(
    target_tenant_id: str,
    grid_emission_factor: Optional[float] = Query(None),
) -> Dict[str, Any]:
    try:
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
def serve_room_kiosk(target_tenant_id: str, space_id: str) -> FileResponse:
    try:
        store.get_by_tenant(store.spaces, target_tenant_id, space_id)
        return FileResponse(
            str(FRONTEND_DIR / "kiosk.html"),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/kiosk/{target_tenant_id}/{space_id}/status")
def get_room_kiosk_status(target_tenant_id: str, space_id: str) -> Dict[str, Any]:
    try:
        return kiosk_engine.get_kiosk_status(target_tenant_id, space_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/kiosk/{target_tenant_id}/{space_id}/action")
def post_room_kiosk_action(
    target_tenant_id: str, space_id: str, req: KioskActionReq, request: Request
) -> Dict[str, Any]:
    try:
        idem_key = (request.headers.get("idempotency-key") or req.idempotency_key or "").strip()
        if not idem_key:
            raise ValueError("Idempotency-Key header or idempotency_key body field is required.")

        with persistence.distributed_lock(f"kiosk:{target_tenant_id}:{space_id}"):
            cached = persistence.get_idempotency_result(target_tenant_id, idem_key)
            if cached is not None:
                replay = dict(cached)
                replay["deduplicated"] = True
                return replay

            res = kiosk_engine.execute_kiosk_action(
                target_tenant_id, space_id, req.action_type,
                idem_key, req.payload, req.client_timestamp,
            )
            live = store.space_live_state.get(space_id, {})
            persistence.upsert_space_live_state(target_tenant_id, space_id, live)
            persistence.record_kiosk_checkin(
                target_tenant_id, space_id, req.action_type, idem_key, req.payload or {}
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
        header_key = (request.headers.get("idempotency-key") if request is not None else "") or ""
        header_key = header_key.strip()
        with persistence.distributed_lock(f"kiosk:{target_tenant_id}:{space_id}"):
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
                )
                if r.get("deduplicated"):
                    deduplicated += 1
                else:
                    applied += 1
                    live = store.space_live_state.get(space_id, {})
                    persistence.upsert_space_live_state(target_tenant_id, space_id, live)
                    persistence.record_kiosk_checkin(
                        target_tenant_id,
                        space_id,
                        str(act.get("action_type", "QR_CHECK_IN")),
                        ak or f"sync-{len(results)}",
                        act.get("payload") or {},
                    )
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
