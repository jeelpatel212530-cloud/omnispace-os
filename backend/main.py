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
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    ZeroPIIViolationError,
)
from backend.persistence import PersistenceManager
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

# Initialize unified store with Double-Safety Persistence (Neon PostgreSQL + SQLite fallback)
store = OmniSpaceStore()
persistence = PersistenceManager()
if not persistence.load_store(store):
    persistence.save_store(store)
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

app = FastAPI(
    title="OmniSpace Institutional Operating System (6-Phase Unified Web App)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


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


# ------------------------------------------------------------------
# Frontend Entry & Health
# ------------------------------------------------------------------
@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "app": "OmniSpace Unified 6-Phase Web App",
        "persistence": persistence.status(),
    }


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
            "organizations": list(store.organizations.values()),
            "active_org": org,
            "adapters": AdapterRegistry.describe_tier(
                org["deployment_tier"], org["ai_copilot_mode"], org["wifi_polling_enabled"]
            ),
            "buildings": store.list_by_tenant(store.buildings, tenant_id),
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
def cascade_zone(zone_id: str, req: ZoneCascadeReq) -> Dict[str, Any]:
    try:
        return hierarchy_engine.set_zone_status(req.tenant_id, req.role, zone_id, req.status)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/auth/guest-tokens")
def create_guest_token(req: GuestTokenReq) -> Dict[str, Any]:
    try:
        return rbac.issue_guest_token(req.tenant_id, req.role, req.room_scope, req.ttl_minutes, req.label)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 2 Endpoints: Grid Builder, Sanitized Legacy ETL, Scheduler
# ------------------------------------------------------------------
@app.post("/api/v1/grid-builder/spaces")
def publish_grid_space(req: GridSpaceReq) -> Dict[str, Any]:
    try:
        return grid_engine.add_grid_space(
            req.tenant_id, req.role, req.code, req.name, req.type,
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
def book_schedule(req: ScheduleBookReq) -> Dict[str, Any]:
    try:
        return scheduler_engine.book_with_preemption(
            req.tenant_id, req.role, req.course_code, req.min_capacity,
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
def perform_qr_action(req: QRActionReq) -> Dict[str, Any]:
    try:
        res = telemetry_engine.qr_action(req.tenant_id, req.role, req.space_id, req.action, req.reason_code)
        # Automatic Phase 4 EQUIPMENT_FAULT hook
        if req.action == "EARLY_RELEASE" and req.reason_code == "EQUIPMENT_FAULT":
            wo = asset_wo_engine.create_work_order(
                req.tenant_id, req.role, req.space_id,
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


@app.post("/api/v1/telemetry/evaluate-ghosts")
def evaluate_ghosts(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return telemetry_engine.run_ghost_room_evaluation(tenant_id)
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
def create_wo(req: WorkOrderReq) -> Dict[str, Any]:
    try:
        return asset_wo_engine.create_work_order(req.tenant_id, req.role, req.space_id, req.description, req.asset_id)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/work-orders/{ticket_id}/resolve")
def resolve_wo(ticket_id: str, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        return asset_wo_engine.resolve_work_order(tenant_id, role, ticket_id)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 5 Endpoints: AI Co-Pilot, Analytics Models, BMS, Triage
# ------------------------------------------------------------------
@app.post("/api/v1/copilot/chat")
def copilot_chat(req: CopilotChatReq) -> Dict[str, Any]:
    try:
        return copilot_agent.chat(req.tenant_id, req.role, req.prompt)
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
def unlock_bms(req: BMSUnlockReq) -> Dict[str, Any]:
    try:
        return bms_engine.unlock_automation(req.tenant_id, req.role, req.pilot_ref)
    except Exception as exc:
        _handle_err(exc)


@app.post("/api/v1/bms/spaces/{space_id}/throttle")
def throttle_bms(space_id: str, tenant_id: str = Query("horizon-univ"), role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        return bms_engine.throttle_space(tenant_id, role, space_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/triage/disclaimer")
def triage_disclaimer() -> Dict[str, str]:
    return {"statutory_disclaimer": STATUTORY_EMERGENCY_DISCLAIMER}


@app.get("/api/v1/triage/overlay")
def triage_overlay(
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
    acknowledged: bool = Query(False),
) -> Dict[str, Any]:
    try:
        return triage_engine.get_overlay(tenant_id, role, acknowledged)
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Phase 6 Endpoints: Cross-Tier Migration & Pilot Audit Report
# ------------------------------------------------------------------
@app.post("/api/v1/migration/snapshot")
def migration_snapshot(req: MigrationReq) -> Dict[str, Any]:
    try:
        return phase6_engine.generate_encrypted_migration_snapshot(req.tenant_id, req.role, req.target_tier)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/pilot/audit-report")
def pilot_audit_report(tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        return phase6_engine.generate_pilot_audit_report(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@app.get("/api/v1/stream")
async def sse_stream(tenant_id: str = Query("horizon-univ")) -> StreamingResponse:
    async def event_gen():
        last_id = None
        for _ in range(30):
            events = [e for e in store.event_feed if e["tenant_id"] == tenant_id]
            top = events[0] if events else None
            if top and top["id"] != last_id:
                last_id = top["id"]
                yield f"data: {json.dumps(top)}\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(event_gen(), media_type="text/event-stream")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=True)
