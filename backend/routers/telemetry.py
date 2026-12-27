"""Telemetry, Strict Zero-PII Validation & Connectors APIRouter (Steps 2 & 5)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import ConfigDict, Field

from backend.deps import (
    OPS_ROLES,
    STAFF_ROLES,
    _authorize,
    _authorize_device,
    _handle_err,
    _resolve_actor,
    _session_email,
    asset_wo_engine,
    calendar_connector,
    notify_ghost_rooms,
    qr_plaque_renderer,
    rbac,
    require_mutation_auth,
    telemetry_engine,
    wifi_snmp_collector,
)
from backend.extra_rights import role_for
from backend.public_address import public_address
from backend.routers.body import Body, FileText

router = APIRouter(dependencies=[Depends(require_mutation_auth)])


class QRActionReq(Body):
    tenant_id: str
    role: str
    space_id: str
    action: str  # CHECK_IN | CLAIM_ADHOC | CLASS_IS_HERE | EARLY_RELEASE
    reason_code: str = "FINISHED_EARLY"


class StrictTelemetryWebhookReq(Body):
    """Step 2: Strict Zero-PII schema (`extra='forbid'`) rejecting MACs, emails, or PII at validation boundary."""

    model_config = ConfigDict(extra="forbid")

    space_id: str
    anon_device_count: int = Field(default=1, ge=0, le=5000)
    active_session_mins: int = Field(default=60, ge=1, le=1440)
    sensor_type: Optional[str] = None
    event_type: Optional[str] = None


class StrictWiFiSNMPReading(Body):
    """Step 2: Strict Zero-PII AP reading schema (`extra='forbid'`)."""

    model_config = ConfigDict(extra="forbid")

    ap_id: Optional[str] = None
    ap_name: Optional[str] = None
    space_id: Optional[str] = None
    room_code: Optional[str] = None
    anon_device_count: Optional[int] = Field(default=None, ge=0, le=5000)
    client_count: Optional[int] = Field(default=None, ge=0, le=5000)
    bsnAPIfLoadNumOfClients: Optional[int] = Field(default=None, ge=0, le=5000)
    num_sta: Optional[int] = Field(default=None, ge=0, le=5000)


class StrictWiFiSNMPIngestReq(Body):
    """Step 2: Strict Zero-PII SNMP batch schema (`extra='forbid'`)."""

    model_config = ConfigDict(extra="forbid")

    readings: List[StrictWiFiSNMPReading]
    collector_version: Optional[str] = None
    timestamp: Optional[str] = None


class ICSImportReq(Body):
    tenant_id: str
    role: str
    ics_text: Optional[FileText] = None
    ics_url: Optional[str] = None
    source_label: str = "google_calendar_ics"
    default_priority: int = 50


class APMappingReq(Body):
    tenant_id: str
    role: str
    ap_id: str
    space_id: str


class QRScanReq(Body):
    tenant_id: str
    role: str
    qr_payload: str
    action: str = "CHECK_IN"
    reason_code: str = "FINISHED_EARLY"


@router.get("/api/v1/telemetry/qr/{space_id}")
def get_qr_plaque(
    space_id: str, tenant_id: str = Query("horizon-univ"), request: Request = None  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize(request, tenant_id, STAFF_ROLES)  # with this code a student could check in from anywhere
        return telemetry_engine.generate_qr_token(tenant_id, space_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/telemetry/qr-action")
def perform_qr_action(req: QRActionReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        if req.action == "EARLY_RELEASE" and req.reason_code == "EQUIPMENT_FAULT":
            role_for("report_faults", role)  # refused before anything is changed
        res = telemetry_engine.qr_action(tenant_id, role, req.space_id, req.action, req.reason_code, who=_session_email(request))
        if req.action == "EARLY_RELEASE" and req.reason_code == "EQUIPMENT_FAULT":
            wo = asset_wo_engine.create_work_order(
                tenant_id, role, req.space_id,
                "Auto-triggered by Instructor Early Release (EQUIPMENT_FAULT)",
                source="EQUIPMENT_FAULT_HOOK",
            )
            res["auto_work_order"] = wo
        return res
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/telemetry/webhook")
def ingest_webhook(
    payload: StrictTelemetryWebhookReq, tenant_id: str = Query("horizon-univ"), request: Request = None  # type: ignore[assignment]
) -> Dict[str, Any]:
    try:
        _authorize_device(request, tenant_id, OPS_ROLES)
        raw_payload = payload.model_dump(exclude_none=True)
        return telemetry_engine.ingest_iot_webhook(tenant_id, raw_payload)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/telemetry/evaluate-ghosts")
def evaluate_ghosts(tenant_id: str = Query("horizon-univ"), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        res = telemetry_engine.run_ghost_room_evaluation(tenant_id)
        notify_ghost_rooms(tenant_id, res["evaluated_ghosts"])
        return res
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/connectors/calendar/ics-import")
def import_calendar_ics(req: ICSImportReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        rbac.check(role, "schedule_events")  # before anything is fetched
        raw_ics = (req.ics_text or "").strip()
        if not raw_ics and req.ics_url:
            raw_ics = calendar_connector.fetch_ics_url(req.ics_url)
        if not raw_ics:
            raise ValueError("Provide either 'ics_text' or 'ics_url'.")
        return calendar_connector.import_ics(
            tenant_id, role, raw_ics, source_label=req.source_label, default_priority=req.default_priority,
            created_by=_session_email(request),
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/connectors/calendar/export.ics")
def export_calendar_ics(tenant_id: str = Query("horizon-univ"), request: Request = None) -> Response:  # type: ignore[assignment]
    try:
        _authorize(request, tenant_id)
        ics_data = calendar_connector.export_tenant_ics(tenant_id)
        return Response(
            content=ics_data,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="omnispace-{tenant_id}.ics"'},
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/connectors/qr-scan")
def scan_qr_code(req: QRScanReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        sp = qr_plaque_renderer.resolve_qr_scan_payload(tenant_id, req.qr_payload, signed_only=role not in STAFF_ROLES)
        at_door = qr_plaque_renderer.room_of_door_code(tenant_id, req.qr_payload) is not None  # typing the number of a room proves nothing
        if req.action == "EARLY_RELEASE" and req.reason_code == "EQUIPMENT_FAULT":
            role_for("report_faults", role)
        res = telemetry_engine.qr_action(tenant_id, role, sp["space_id"], req.action, req.reason_code, at_door=at_door, who=_session_email(request))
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


@router.get("/api/v1/connectors/qr-plaque/{space_id}.svg")
def get_qr_plaque_svg(
    space_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Response:
    try:
        tenant_id, resolved_role = _resolve_actor(request, tenant_id, role)
        svg = qr_plaque_renderer.render_door_plaque_svg(tenant_id, space_id, public_address(request), role=resolved_role)
        return Response(content=svg, media_type="image/svg+xml; charset=utf-8")
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/connectors/qr-plaque/{space_id}.png")
def get_qr_plaque_png(
    space_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Response:
    try:
        tenant_id, resolved_role = _resolve_actor(request, tenant_id, role)
        png = qr_plaque_renderer.render_door_plaque_png(tenant_id, space_id, public_address(request), role=resolved_role)
        return Response(
            content=png,
            media_type="image/png",
            headers={"Content-Disposition": f'inline; filename="omnispace-{space_id}-qr.png"'},
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/connectors/qr-plaques/sheet.html")
def get_qr_plaques_sheet(
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    building_id: Optional[str] = Query(None),
    role: str = Query("CENTRAL_ADMIN"),
) -> HTMLResponse:
    try:
        tenant_id, resolved_role = _resolve_actor(request, tenant_id, role)
        doc = qr_plaque_renderer.render_block_plaques_html(
            tenant_id, public_address(request), building_id, role=resolved_role
        )
        return HTMLResponse(content=doc)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/connectors/wifi-snmp/mappings")
def list_wifi_snmp_mappings(tenant_id: str = Query("horizon-univ"), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        return {"tenant_id": tenant_id, "mappings": wifi_snmp_collector.list_ap_mappings(tenant_id)}
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/connectors/wifi-snmp/mappings")
def upsert_wifi_snmp_mapping(req: APMappingReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return wifi_snmp_collector.upsert_ap_mapping(tenant_id, role, req.ap_id, req.space_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/connectors/wifi-snmp/ingest")
def ingest_wifi_snmp(
    payload: StrictWiFiSNMPIngestReq,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
) -> Dict[str, Any]:
    try:
        _authorize_device(request, tenant_id, OPS_ROLES)
        raw_payload = payload.model_dump(exclude_none=True)
        return wifi_snmp_collector.ingest_ap_readings(
            tenant_id, raw_payload, pre_authorized=True,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/connectors/wifi-snmp/collector-script")
def download_snmp_collector_script(request: Request, tenant_id: str = Query("horizon-univ")) -> PlainTextResponse:
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        script = wifi_snmp_collector.generate_collector_script(tenant_id, public_address(request))
        return PlainTextResponse(
            content=script,
            media_type="text/x-python; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="omnispace_snmp_collector_{tenant_id}.py"'},
        )
    except Exception as exc:
        _handle_err(exc)
