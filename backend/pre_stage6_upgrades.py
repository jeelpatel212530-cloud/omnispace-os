"""
OmniSpace Pre-Stage 6 High-Impact Platform Upgrades (Upgrades 1-5).

1. RealtimeEventBroker: Tenant-isolated SSE push broker with heartbeats and thread-safe fan-out.
2. VisitorGatepassAndParkingEngine: Pure-Python QR gatepasses (reusing backend/connectors.py),
   lifecycle enforcement, automatic expiry, and zero-PII gate/parking capacity alerts.
3. SLAEscalationAndShiftEngine: Vertical/priority SLA timers, shift/roster awareness,
   and automated breach watchdog escalating to on-duty supervisors with immutable audit trail.
4. SustainabilityTelemetryEngine: Zone-level kWh saved, peak load shaved, and CO2 avoided,
   strictly respecting hard BMS locks (ICU, OT, Negative-Pressure, Wet Labs, Cold Storage, Server Rooms).
5. KioskActionEngine: Room Kiosk live state + idempotent offline action queue sync.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncGenerator, Callable, Dict, List, Optional, Tuple

from fastapi.concurrency import run_in_threadpool

from backend.connectors import render_qr_png_bytes
from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    OPEN_TICKET_STATES,
    ROLE_PERMISSIONS,
    UNUSED_AFTER,
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    campus_timezone,
    campus_timezone_name,
    iso_now,
    parse_campus_time,
    parse_iso,
    repair_shown,
    utc_now,
    validate_zero_pii,
)
from backend.engines import (
    MAX_DESCRIPTION,
    AssetAndWorkOrderEngine,
    BMSExclusionViolationError,
    TelemetryAndGhostRoomEngine,
    check_sla_minutes,
    set_due_time,
    sla_policy,
)
from backend.live_release import ASK_AFTER
from backend.vertical_blueprints import VerticalBlueprintEngine, redact_phi_text

# ==============================================================================
# UPGRADE 1: Real-Time Tenant-Isolated Event Push (SSE Broker)
# ==============================================================================

class RealtimeEventBroker:
    """
    Lightweight, tenant-isolated Server-Sent Events (SSE) broker.
    Supports thread-safe fan-out from synchronous FastAPI routes into async SSE streams.
    """

    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._subscribers: Dict[str, List[Tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        self.store.register_event_listener(self.publish_event)

    def publish_event(self, evt: Dict[str, Any]) -> None:
        tenant_id = evt.get("tenant_id")
        if not tenant_id:
            return
        with self._lock:
            subs = list(self._subscribers.get(tenant_id, []))
        for loop, queue in subs:
            try:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(self._safe_put, queue, copy.deepcopy(evt))
            except Exception:
                pass

    @staticmethod
    def _safe_put(queue: asyncio.Queue, evt: Dict[str, Any]) -> None:
        try:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(evt)
        except Exception:
            pass

    def emit_structured(
        self,
        tenant_id: str,
        event_type: str,
        space_id: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        body = dict(payload or {})
        if space_id is not None:
            body.setdefault("space_id", space_id)
        return self.store.emit_event(tenant_id, event_type, body)

    def active_subscriber_count(self, tenant_id: Optional[str] = None) -> int:
        with self._lock:
            if tenant_id:
                return len(self._subscribers.get(tenant_id, []))
            return sum(len(v) for v in self._subscribers.values())

    async def stream_tenant_events(
        self,
        tenant_id: str,
        heartbeat_seconds: float = 15.0,
        max_events: Optional[int] = None,
        include_recent: int = 3,
        last_event_id: Optional[str] = None,
        only_space_id: Optional[str] = None,
        still_allowed: Callable[[], bool] = lambda: True,
        sees: Callable[[str], bool] = lambda _event_type: True,
        shown: Callable[[Dict[str, Any]], Dict[str, Any]] = lambda evt: evt,
    ) -> AsyncGenerator[str, None]:
        self.store._assert_tenant(tenant_id)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        entry = (loop, queue)
        with self._lock:
            self._subscribers.setdefault(tenant_id, []).append(entry)

        sent = 0
        sent_ids: set[str] = set()
        if last_event_id:
            sent_ids.add(str(last_event_id).strip())

        def _visible(ev: Dict[str, Any]) -> bool:
            if only_space_id is None:
                return sees(str(ev.get("event_type")))
            return (ev.get("space_id") or (ev.get("payload") or {}).get("space_id")) == only_space_id

        def _evt_id(ev: Dict[str, Any]) -> str:
            return str(ev.get("id") or f"{ev.get('event_type', 'EVT')}:{ev.get('timestamp', '')}")

        try:
            # Initial connection handshake frame
            hello = {
                "event_type": "STREAM_CONNECTED",
                "tenant_id": tenant_id,
                "space_id": None,
                "payload": {"status": "connected", "protocol": "sse"},
                "timestamp": iso_now(),
            }
            yield f"event: STREAM_CONNECTED\ndata: {json.dumps(hello)}\n\n"
            sent += 1
            if max_events is not None and sent >= max_events:
                return

            # Replay up to `include_recent` recent tenant-only events (skipping already-delivered Last-Event-ID)
            if include_recent > 0:
                recent = list(reversed([e for e in self.store.event_feed if e.get("tenant_id") == tenant_id][:include_recent]))
                if last_event_id:
                    trimmed = []
                    seen_anchor = False
                    for ev in recent:
                        eid = _evt_id(ev)
                        if eid == str(last_event_id).strip():
                            seen_anchor = True
                            continue
                        if seen_anchor:
                            trimmed.append(ev)
                    recent = trimmed if seen_anchor else [ev for ev in recent if _evt_id(ev) not in sent_ids]
                for ev in recent:
                    eid = _evt_id(ev)
                    if eid in sent_ids or not _visible(ev):
                        continue
                    if not await run_in_threadpool(still_allowed):
                        return
                    sent_ids.add(eid)
                    ev_type = ev.get("event_type", "EVENT")
                    yield f"id: {eid}\nevent: {ev_type}\ndata: {json.dumps(shown(ev))}\n\n"
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        return

            while True:
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                    if evt.get("tenant_id") != tenant_id or not _visible(evt):
                        continue
                    eid = _evt_id(evt)
                    if eid in sent_ids:
                        continue
                    if not await run_in_threadpool(still_allowed):
                        return
                    sent_ids.add(eid)
                    if len(sent_ids) > 500:
                        sent_ids = set(list(sent_ids)[-250:])
                    ev_type = evt.get("event_type", "EVENT")
                    yield f"id: {eid}\nevent: {ev_type}\ndata: {json.dumps(shown(evt))}\n\n"
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        return
                except asyncio.TimeoutError:
                    if not await run_in_threadpool(still_allowed):
                        return
                    hb = {
                        "event_type": "HEARTBEAT",
                        "tenant_id": tenant_id,
                        "space_id": None,
                        "payload": {"alive": True},
                        "timestamp": iso_now(),
                    }
                    yield f": heartbeat {hb['timestamp']}\nevent: HEARTBEAT\ndata: {json.dumps(hb)}\n\n"
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        return
        finally:
            with self._lock:
                subs = self._subscribers.get(tenant_id, [])
                if entry in subs:
                    subs.remove(entry)


# ==============================================================================
# UPGRADE 2: Visitor, Gatepass & Parking Management Module
# ==============================================================================

VALID_PASS_TYPES = {"visitor", "contractor", "delivery", "vip_guest"}
VALID_PASS_STATES = {"requested", "approved", "checked_in", "checked_out", "expired", "revoked"}


class VisitorGatepassAndParkingEngine:
    """
    Time-bound, host-approved QR gatepasses + zero-PII gate & parking occupancy tracking.
    Reuses pure-Python QR generator from backend.connectors.
    """

    def __init__(self, store: OmniSpaceStore, broker: RealtimeEventBroker) -> None:
        self.store = store
        self.broker = broker

    def _ensure_telemetry(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        if tenant_id not in self.store.gate_parking_telemetry:
            self.store.gate_parking_telemetry[tenant_id] = {
                "tenant_id": tenant_id,
                "gates": {
                    "MAIN_GATE": {
                        "gate_id": "MAIN_GATE",
                        "label": "Main Entry Gatehouse",
                        "active_visitor_count": 0,
                        "gate_capacity": 25,
                        "updated_at": iso_now(),
                    },
                    "SERVICE_GATE": {
                        "gate_id": "SERVICE_GATE",
                        "label": "Delivery & Contractor Gate",
                        "active_visitor_count": 0,
                        "gate_capacity": 15,
                        "updated_at": iso_now(),
                    },
                },
                "parking_bays": {
                    "VISITOR_LOT_A": {
                        "bay_id": "VISITOR_LOT_A",
                        "label": "Visitor Parking Lot A",
                        "occupied_slots": 0,
                        "total_slots": 20,
                        "updated_at": iso_now(),
                    },
                },
            }
        lots = self.store.gate_parking_telemetry[tenant_id]["parking_bays"]
        # The parking places of the campus are where visitors park, with the number and the name they have now.
        places = {b["building_id"]: b for b in self.store.buildings.values() if b["tenant_id"] == tenant_id and b.get("kind") == "parking" and b.get("holds")}
        for lot_id in [k for k, lot in lots.items() if lot.get("is_place") and k not in places]:
            del lots[lot_id]
        for lot_id, b in places.items():
            old = lots.get(lot_id) or {"bay_id": lot_id, "occupied_slots": 0, "updated_at": iso_now(), "is_place": True}
            if (old.get("label"), old.get("total_slots")) != (b["name"], b["holds"]):
                lots[lot_id] = {**old, "label": b["name"], "total_slots": b["holds"]}
        return self.store.gate_parking_telemetry[tenant_id]

    def _known_gate(self, tenant_id: str, gate_id: str) -> Dict[str, Any]:
        gates = self._ensure_telemetry(tenant_id)["gates"]
        gate = gates.get(gate_id)
        if not gate:
            raise ValueError(f"There is no gate called {gate_id}. Yours are: {', '.join(sorted(gates))}.")
        return gate

    def _known_lot(self, tenant_id: str, bay_id: str) -> Dict[str, Any]:
        lots = self._ensure_telemetry(tenant_id)["parking_bays"]
        lot = lots.get(bay_id) or next((lot for name, lot in lots.items() if name.lower() == bay_id.strip().lower()), None)
        if not lot:
            raise ValueError(f"There is no parking lot called {bay_id}.")
        return lot

    def _lot_of(self, rec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Where the visitor of this pass parks. None as well when that place was taken away since: nobody is held at the gate for it."""
        return self._ensure_telemetry(rec["tenant_id"])["parking_bays"].get(rec.get("parking_bay_id") or "")

    @staticmethod
    def _check_not_full(lot: Dict[str, Any]) -> None:
        if lot["occupied_slots"] >= lot["total_slots"]:
            raise ValueError(f"{lot['label']} is full ({lot['occupied_slots']} of {lot['total_slots']}).")

    def _sign_pass(self, pass_id: str, tenant_id: str) -> str:
        msg = f"{pass_id}:{tenant_id}".encode("utf-8")
        return hmac.new(self.store.secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:16]

    def create_gatepass(
        self,
        tenant_id: str,
        role: str,
        visitor_label: str,
        pass_type: str = "visitor",
        host_label: str = "Campus Host",
        destination_space_id: Optional[str] = None,
        gate_id: str = "MAIN_GATE",
        parking_bay_id: Optional[str] = None,
        valid_minutes: int = 120,
        valid_until_iso: Optional[str] = None,
        auto_approve: bool = False,
        created_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        ptype = pass_type.strip().lower()
        if ptype not in VALID_PASS_TYPES:
            raise ValueError(f"Invalid pass_type '{pass_type}'. Allowed: {sorted(VALID_PASS_TYPES)}")
        if destination_space_id:
            self.store.get_by_tenant(self.store.spaces, tenant_id, destination_space_id)

        gate_id = gate_id.strip().upper() or "MAIN_GATE"
        self._known_gate(tenant_id, gate_id)
        if parking_bay_id:
            lot = self._known_lot(tenant_id, parking_bay_id)
            self._check_not_full(lot)
            parking_bay_id = lot["bay_id"]

        now = utc_now()
        if valid_until_iso:
            valid_until = parse_campus_time(valid_until_iso, org)
        elif 5 <= valid_minutes <= 7 * 24 * 60:
            valid_until = now + timedelta(minutes=valid_minutes)
        else:
            raise ValueError("A pass can last from 5 minutes to 7 days.")

        pass_id = f"gp-{uuid.uuid4().hex[:8]}"
        sig = self._sign_pass(pass_id, tenant_id)
        qr_token = f"OSGP1|{pass_id}|{tenant_id}|{sig}"
        status = "approved" if (auto_approve and role in ("CENTRAL_ADMIN", "FACILITY_MANAGER")) else "requested"

        record = {
            "pass_id": pass_id,
            "tenant_id": tenant_id,
            "visitor_badge_ref": visitor_label.strip() or "Guest Pass",
            "pass_type": ptype,
            "host_label": host_label.strip() or "Host",
            "destination_space_id": destination_space_id,
            "gate_id": gate_id,
            "parking_bay_id": parking_bay_id or None,
            "status": status,
            "qr_token": qr_token,
            "valid_from": now.isoformat(),
            "valid_until": valid_until.isoformat(),
            "approved_by": (created_by or role) if status == "approved" else None,
            "created_by": created_by,
            "checked_in_at": None,
            "checked_out_at": None,
            "created_at": now.isoformat(),
        }
        self.store.gatepasses[pass_id] = record
        self.broker.emit_structured(
            tenant_id,
            "GATEPASS_CREATED",
            space_id=destination_space_id,
            payload={"pass_id": pass_id, "pass_type": ptype, "status": status, "gate_id": record["gate_id"]},
        )
        return copy.deepcopy(record)

    def approve_gatepass(self, tenant_id: str, role: str, pass_id: str, approver: str = "Host Admin") -> Dict[str, Any]:
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER"):
            raise PermissionDeniedError("The admin or the facility manager approves visitor passes.")
        rec = self.store.gatepasses.get(pass_id)
        if not rec or rec["tenant_id"] != tenant_id:
            raise TenantIsolationError("No visitor pass has this code. Check it, or look for the visitor in the list.")
        if rec["status"] != "requested":
            raise ValueError(f"Gatepass '{pass_id}' is in state '{rec['status']}', expected 'requested'.")
        rec["status"] = "approved"
        rec["approved_by"] = approver
        rec["approved_at"] = iso_now()
        self.broker.emit_structured(
            tenant_id,
            "GATEPASS_APPROVED",
            space_id=rec.get("destination_space_id"),
            payload={"pass_id": pass_id, "gate_id": rec["gate_id"], "status": "approved"},
        )
        return copy.deepcopy(rec)

    def revoke_gatepass(self, tenant_id: str, role: str, pass_id: str, reason: str = "Revoked by host") -> Dict[str, Any]:
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER"):
            raise PermissionDeniedError(f"Role '{role}' cannot revoke gatepasses.")
        rec = self.store.gatepasses.get(pass_id)
        if not rec or rec["tenant_id"] != tenant_id:
            raise TenantIsolationError("No visitor pass has this code. Check it, or look for the visitor in the list.")
        if rec["status"] in ("checked_out", "expired", "revoked"):
            raise ValueError(f"This pass is already {rec['status'].replace('_', ' ')}, so there is nothing to revoke.")
        was_checked_in = rec["status"] == "checked_in"
        rec["status"] = "revoked"
        rec["revoked_reason"] = reason
        rec["revoked_at"] = iso_now()
        if was_checked_in:
            self._adjust_zero_pii_counts(tenant_id, rec["gate_id"], self._lot_of(rec), delta=-1)
        self.broker.emit_structured(
            tenant_id,
            "GATEPASS_REVOKED",
            space_id=rec.get("destination_space_id"),
            payload={"pass_id": pass_id, "status": "revoked"},
        )
        return copy.deepcopy(rec)

    def _adjust_zero_pii_counts(
        self,
        tenant_id: str,
        gate_id: str,
        bay: Optional[Dict[str, Any]],
        delta: int,
    ) -> List[Dict[str, Any]]:
        alerts: List[Dict[str, Any]] = []
        gate = self._known_gate(tenant_id, gate_id)
        gate["active_visitor_count"] = max(0, int(gate["active_visitor_count"]) + delta)
        gate["updated_at"] = iso_now()
        validate_zero_pii(gate)

        if gate["gate_capacity"] > 0 and (gate["active_visitor_count"] / gate["gate_capacity"]) >= 0.9:
            alert = {
                "alert_type": "GATE_CAPACITY_ALERT",
                "gate_id": gate_id,
                "active_visitor_count": gate["active_visitor_count"],
                "gate_capacity": gate["gate_capacity"],
                "utilization_pct": round(gate["active_visitor_count"] / gate["gate_capacity"] * 100.0, 1),
            }
            alerts.append(alert)
            self.broker.emit_structured(tenant_id, "GATE_CAPACITY_ALERT", payload=alert)

        if bay:
            bay["occupied_slots"] = max(0, int(bay["occupied_slots"]) + delta)
            bay["updated_at"] = iso_now()
            validate_zero_pii(bay)
            if bay["total_slots"] > 0 and (bay["occupied_slots"] / bay["total_slots"]) >= 0.9:
                p_alert = {
                    "alert_type": "PARKING_CAPACITY_ALERT",
                    "bay_id": bay["bay_id"],
                    "occupied_slots": bay["occupied_slots"],
                    "total_slots": bay["total_slots"],
                    "utilization_pct": round(bay["occupied_slots"] / bay["total_slots"] * 100.0, 1),
                }
                alerts.append(p_alert)
                self.broker.emit_structured(tenant_id, "PARKING_CAPACITY_ALERT", payload=p_alert)
        return alerts

    def scan_gatepass(
        self,
        tenant_id: str,
        qr_token_or_pass_id: str,
        action: str = "CHECK_IN",
        now_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        raw = qr_token_or_pass_id.strip()
        if raw.startswith("OSGP1|"):
            parts = raw.split("|")
            if len(parts) != 4:
                raise ValueError("This is not the code of a visitor pass.")
            _, pass_id, tok_tenant, sig = parts
            if tok_tenant != tenant_id:
                raise TenantIsolationError("This visitor pass is for another institution.")
            expected = self._sign_pass(pass_id, tenant_id)
            if not hmac.compare_digest(sig, expected):
                raise PermissionDeniedError("This visitor pass is not genuine.")
        else:
            pass_id = raw

        rec = self.store.gatepasses.get(pass_id)
        if not rec or rec["tenant_id"] != tenant_id:
            raise TenantIsolationError("No visitor pass has this code. Check it, or look for the visitor in the list.")
        now = now_override or utc_now()
        valid_until = datetime.fromisoformat(rec["valid_until"].replace("Z", "+00:00"))
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=timezone.utc)

        act, note = action.strip().upper(), ""
        if act == "CHECK_IN":
            if rec["status"] in ("revoked", "checked_out", "expired"):
                raise ValueError(f"Gatepass '{pass_id}' cannot check in from state '{rec['status']}'.")
            if now > valid_until:
                rec["status"] = "expired"
                self.broker.emit_structured(
                    tenant_id,
                    "GATEPASS_EXPIRED",
                    space_id=rec.get("destination_space_id"),
                    payload={"pass_id": pass_id, "gate_id": rec["gate_id"]},
                )
                return {"accepted": False, "reason": "Gatepass has expired.", "gatepass": copy.deepcopy(rec), "alerts": []}
            if rec["status"] != "approved":
                raise ValueError(f"Gatepass '{pass_id}' must be approved before check-in (current: '{rec['status']}').")
            self._known_gate(tenant_id, rec["gate_id"])
            lot = self._lot_of(rec)
            if lot:
                self._check_not_full(lot)
            elif rec.get("parking_bay_id"):
                note = "The parking place on this pass is not there any more. Send the visitor to another one."
            rec["status"] = "checked_in"
            rec["checked_in_at"] = now.isoformat()
            alerts = self._adjust_zero_pii_counts(tenant_id, rec["gate_id"], lot, delta=1)
        elif act == "CHECK_OUT":
            if rec["status"] != "checked_in":
                raise ValueError(f"Gatepass '{pass_id}' is not currently checked in (current: '{rec['status']}').")
            rec["status"] = "checked_out"
            rec["checked_out_at"] = now.isoformat()
            alerts = self._adjust_zero_pii_counts(tenant_id, rec["gate_id"], self._lot_of(rec), delta=-1)
        else:
            raise ValueError("action must be CHECK_IN or CHECK_OUT.")

        # Emit strictly zero-PII scan event
        self.broker.emit_structured(
            tenant_id,
            "GATEPASS_SCANNED",
            space_id=rec.get("destination_space_id"),
            payload={
                "pass_id": pass_id,
                "pass_type": rec["pass_type"],
                "action": act,
                "status": rec["status"],
                "gate_id": rec["gate_id"],
            },
        )
        return {
            "accepted": True,
            "action": act,
            "gatepass": copy.deepcopy(rec),
            "note": note,
            "alerts": alerts,
            "telemetry": copy.deepcopy(self._ensure_telemetry(tenant_id)),
        }

    def render_gatepass_qr_png(self, tenant_id: str, pass_id: str) -> bytes:
        rec = self.store.gatepasses.get(pass_id)
        if not rec or rec["tenant_id"] != tenant_id:
            raise TenantIsolationError("No visitor pass has this code. Check it, or look for the visitor in the list.")
        return render_qr_png_bytes(rec["qr_token"], scale=6, border=4)

    def list_gatepasses(self, tenant_id: str) -> Dict[str, Any]:
        passes = self.store.list_by_tenant(self.store.gatepasses, tenant_id)
        now = utc_now()
        for p in passes:
            if p["status"] in ("requested", "approved"):
                vu = datetime.fromisoformat(p["valid_until"].replace("Z", "+00:00"))
                if vu.tzinfo is None:
                    vu = vu.replace(tzinfo=timezone.utc)
                if now > vu:
                    p["status"] = "expired"
                    self.store.gatepasses[p["pass_id"]]["status"] = "expired"
        return {
            "tenant_id": tenant_id,
            "gatepasses": sorted(passes, key=lambda x: x["created_at"], reverse=True),
            "telemetry": copy.deepcopy(self._ensure_telemetry(tenant_id)),
        }

    def update_gate_parking_telemetry(
        self,
        tenant_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        validate_zero_pii(payload)
        tel = self._ensure_telemetry(tenant_id)
        alerts: List[Dict[str, Any]] = []

        if "gate_id" in payload:
            gid = str(payload["gate_id"]).upper()
            if payload.get("gate_capacity"):  # saying how big it is adds a new gate
                tel["gates"].setdefault(gid, {"gate_id": gid, "label": gid, "active_visitor_count": 0})
            gate = self._known_gate(tenant_id, gid)
            if "active_visitor_count" in payload:
                gate["active_visitor_count"] = max(0, int(payload["active_visitor_count"]))
            if "gate_capacity" in payload:
                gate["gate_capacity"] = max(1, int(payload["gate_capacity"]))
            gate["updated_at"] = iso_now()
            if gate["active_visitor_count"] / gate["gate_capacity"] >= 0.9:
                al = {
                    "alert_type": "GATE_CAPACITY_ALERT",
                    "gate_id": gid,
                    "active_visitor_count": gate["active_visitor_count"],
                    "gate_capacity": gate["gate_capacity"],
                }
                alerts.append(al)
                self.broker.emit_structured(tenant_id, "GATE_CAPACITY_ALERT", payload=al)

        if "bay_id" in payload:
            bid = str(payload["bay_id"]).strip()
            if payload.get("total_slots") and bid.lower() not in {name.lower() for name in tel["parking_bays"]}:
                tel["parking_bays"][bid.upper()] = {"bay_id": bid.upper(), "label": bid.upper(), "occupied_slots": 0}
            bay = self._known_lot(tenant_id, bid)
            if "occupied_slots" in payload:
                bay["occupied_slots"] = max(0, int(payload["occupied_slots"]))
            if "total_slots" in payload:
                bay["total_slots"] = max(1, int(payload["total_slots"]))
            bay["updated_at"] = iso_now()
            if bay["occupied_slots"] / bay["total_slots"] >= 0.9:
                al = {
                    "alert_type": "PARKING_CAPACITY_ALERT",
                    "bay_id": bay["bay_id"],
                    "occupied_slots": bay["occupied_slots"],
                    "total_slots": bay["total_slots"],
                }
                alerts.append(al)
                self.broker.emit_structured(tenant_id, "PARKING_CAPACITY_ALERT", payload=al)

        return {"tenant_id": tenant_id, "telemetry": copy.deepcopy(tel), "alerts": alerts}


# ==============================================================================
# UPGRADE 3: SLA Escalation Engine & Shift/Roster Awareness
# ==============================================================================

SLA_ESCALATION_WAIT = timedelta(minutes=30)


class SLAEscalationAndShiftEngine:
    """
    Vertical/priority SLA timers, shift/roster on-duty resolution,
    and SLA breach watchdog with immutable audit logging and SSE escalation pushes.
    """

    def __init__(self, store: OmniSpaceStore, broker: RealtimeEventBroker) -> None:
        self.store = store
        self.broker = broker

    def _ensure_roster(self, tenant_id: str) -> List[Dict[str, Any]]:
        self.store._assert_tenant(tenant_id)
        if tenant_id not in self.store.shift_rosters:
            self.store.shift_rosters[tenant_id] = [
                {
                    "shift_id": f"sh-{tenant_id[:4]}-day-sup",
                    "tenant_id": tenant_id,
                    "person_name": "Shift Supervisor (Day Operations)",
                    "role_title": "On-Duty Operations Supervisor",
                    "department": "Facilities & Engineering",
                    "start_hour": 6,
                    "end_hour": 18,
                    "is_supervisor": True,
                    "escalation_tier": 1,
                    "active": True,
                },
                {
                    "shift_id": f"sh-{tenant_id[:4]}-night-sup",
                    "tenant_id": tenant_id,
                    "person_name": "Shift Supervisor (Night Operations)",
                    "role_title": "On-Duty Night Supervisor",
                    "department": "Facilities & Engineering",
                    "start_hour": 18,
                    "end_hour": 6,
                    "is_supervisor": True,
                    "escalation_tier": 1,
                    "active": True,
                },
                {
                    "shift_id": f"sh-{tenant_id[:4]}-chief-esc",
                    "tenant_id": tenant_id,
                    "person_name": "Chief Operations Director",
                    "role_title": "Tier-2 Escalation Authority",
                    "department": "Executive Operations",
                    "start_hour": 0,
                    "end_hour": 24,
                    "is_supervisor": True,
                    "escalation_tier": 2,
                    "active": True,
                },
            ]
        return self.store.shift_rosters[tenant_id]

    def get_sla_policy(self, tenant_id: str) -> Dict[str, Any]:
        return copy.deepcopy(sla_policy(self.store, tenant_id))

    def update_sla_policy(self, tenant_id: str, role: str, timers_minutes: Dict[str, int]) -> Dict[str, Any]:
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER"):
            raise PermissionDeniedError(f"Role '{role}' cannot modify SLA policies.")
        for name, minutes in timers_minutes.items():
            if not name.strip():
                raise ValueError("Give the kind of repair a name.")
            check_sla_minutes(minutes)
        pol = sla_policy(self.store, tenant_id)
        pol["timers_minutes"].update({name.strip().lower(): minutes for name, minutes in timers_minutes.items()})
        pol["updated_at"] = iso_now()
        return copy.deepcopy(pol)

    def add_shift(
        self,
        tenant_id: str,
        role: str,
        person_name: str,
        role_title: str,
        department: str = "Operations",
        start_hour: int = 8,
        end_hour: int = 16,
        is_supervisor: bool = False,
        escalation_tier: int = 1,
    ) -> Dict[str, Any]:
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER"):
            raise PermissionDeniedError(f"Role '{role}' cannot manage shift rosters.")
        if not (person_name.strip() and role_title.strip()):
            raise ValueError("Give the person's name and their job.")
        if not (0 <= start_hour <= 23 and 0 <= end_hour <= 24):
            raise ValueError("A shift starts at an hour from 0 to 23 and ends at an hour from 0 to 24.")
        roster = self._ensure_roster(tenant_id)
        shift = {
            "shift_id": f"sh-{uuid.uuid4().hex[:8]}",
            "tenant_id": tenant_id,
            "person_name": person_name.strip(),
            "role_title": role_title.strip(),
            "department": department.strip(),
            "start_hour": start_hour,
            "end_hour": end_hour,
            "is_supervisor": bool(is_supervisor),
            "escalation_tier": max(1, int(escalation_tier)),
            "active": True,
        }
        roster.append(shift)
        return copy.deepcopy(shift)

    def delete_shift(self, tenant_id: str, role: str, shift_id: str) -> Dict[str, Any]:
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER"):
            raise PermissionDeniedError(f"Role '{role}' cannot manage shift rosters.")
        roster = self._ensure_roster(tenant_id)
        shift = next((s for s in roster if s["shift_id"] == shift_id), None)
        if shift is None:
            raise TenantIsolationError("This shift is not on the list any more.")
        self.store.shift_rosters[tenant_id] = [s for s in roster if s["shift_id"] != shift_id]
        return copy.deepcopy(shift)

    @staticmethod
    def _is_hour_in_shift(hour: int, start_hour: int, end_hour: int) -> bool:
        if start_hour == 0 and end_hour == 24:
            return True
        if start_hour == end_hour:
            return True
        if start_hour < end_hour:
            return start_hour <= hour < end_hour
        # Overnight wrap-around (e.g. 18 -> 6)
        return hour >= start_hour or hour < end_hour

    def get_on_duty_roster(self, tenant_id: str, at_time: Optional[datetime] = None) -> Dict[str, Any]:
        roster = self._ensure_roster(tenant_id)
        now = at_time or utc_now()
        hr = now.astimezone(campus_timezone(self.store.organizations.get(tenant_id))).hour
        on_duty = [
            copy.deepcopy(s) for s in roster
            if s.get("active", True) and self._is_hour_in_shift(hr, int(s["start_hour"]), int(s["end_hour"]))
        ]
        supervisors = sorted(
            [s for s in on_duty if s.get("is_supervisor")],
            key=lambda x: x.get("escalation_tier", 1),
        )
        return {
            "tenant_id": tenant_id,
            "evaluated_at": now.isoformat(),
            "evaluated_hour_local": hr,
            "on_duty_staff": on_duty,
            "primary_supervisor": supervisors[0] if supervisors else None,
            "escalation_chain": supervisors,
            "all_shifts": copy.deepcopy(roster),
        }

    def attach_sla_to_work_order(
        self,
        tenant_id: str,
        ticket_id: str,
        category: str = "",
        priority: str = "MEDIUM",
        custom_sla_minutes: Optional[int] = None,
        created_at_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        wo = self.store.get_by_tenant(self.store.work_orders, tenant_id, ticket_id)
        set_due_time(self.store, wo, category, priority, custom_sla_minutes, created_at_override)
        return copy.deepcopy(wo)

    def acknowledge_work_order(self, tenant_id: str, role: str, ticket_id: str, actor_name: str = "On-Duty Staff") -> Dict[str, Any]:
        wo = self.store.get_by_tenant(self.store.work_orders, tenant_id, ticket_id)
        if wo["status"] not in OPEN_TICKET_STATES:
            raise ValueError("This repair is already done.")
        wo["acknowledged_at"] = iso_now()
        wo["acknowledged_by"] = actor_name
        if wo.get("sla_status") == "ON_TRACK":
            wo["sla_status"] = "ACKNOWLEDGED"
        self.broker.emit_structured(
            tenant_id,
            "WORK_ORDER_ACKNOWLEDGED",
            space_id=wo.get("space_id"),
            payload={"ticket_id": ticket_id, "acknowledged_by": actor_name, "role": role},
        )
        return copy.deepcopy(wo)

    def run_sla_watchdog(
        self,
        tenant_id: str,
        now_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        now = now_override or utc_now()
        duty = self.get_on_duty_roster(tenant_id, at_time=now)
        chain = duty["escalation_chain"]
        escalated: List[Dict[str, Any]] = []

        for wo in self.store.work_orders.values():
            if wo.get("tenant_id") != tenant_id:
                continue
            if wo.get("status") not in ("OPEN", "IN_PROGRESS"):
                continue
            if not wo.get("sla_due_at"):  # made by an older version
                set_due_time(self.store, wo, since=parse_iso(wo["created_at"]))
            due_dt = parse_iso(wo["sla_due_at"])

            if now > due_dt and not wo.get("acknowledged_at"):
                level = int(wo.get("escalation_level", 0))
                last = wo.get("last_escalated_at")
                # Give each person time to respond, and stop once the last one has been told.
                if level >= max(1, len(chain)) or (last and now - parse_iso(last) < SLA_ESCALATION_WAIT):
                    continue
                next_level = level + 1
                target = chain[min(next_level - 1, len(chain) - 1)] if chain else {
                    "person_name": "Default Operations Escalation",
                    "role_title": "Supervisor",
                    "shift_id": "default",
                }
                wo["escalation_level"] = next_level
                wo["sla_status"] = "BREACHED_ESCALATED"
                wo["escalated_to"] = target["person_name"]
                wo["last_escalated_at"] = now.isoformat()

                audit_entry = {
                    "audit_id": f"sla-{uuid.uuid4().hex[:8]}",
                    "tenant_id": tenant_id,
                    "ticket_id": wo["ticket_id"],
                    "space_id": wo.get("space_id"),
                    "sla_category": wo.get("sla_category", "general"),
                    "sla_minutes": wo.get("sla_minutes"),
                    "escalation_level": next_level,
                    "escalated_to": target["person_name"],
                    "escalated_role": target.get("role_title", "Supervisor"),
                    "shift_id": target.get("shift_id"),
                    "breached_by_mins": round((now - due_dt).total_seconds() / 60.0, 1),
                    "timestamp": now.isoformat(),
                    "immutable": True,
                }
                self.store.sla_audit_log.insert(0, audit_entry)
                escalated.append(audit_entry)

                self.broker.emit_structured(
                    tenant_id,
                    "SLA_ESCALATION_ALERT",
                    space_id=wo.get("space_id"),
                    payload={
                        "ticket_id": wo["ticket_id"],
                        "sla_category": wo.get("sla_category"),
                        "escalation_level": next_level,
                        "escalated_to": target["person_name"],
                        "breached_by_mins": audit_entry["breached_by_mins"],
                    },
                )

        return {
            "tenant_id": tenant_id,
            "checked_at": now.isoformat(),
            "escalated_count": len(escalated),
            "escalations": escalated,
            "on_duty_supervisor": duty["primary_supervisor"],
            "audit_log": [a for a in self.store.sla_audit_log if a["tenant_id"] == tenant_id][:25],
        }


# ==============================================================================
# UPGRADE 4: Zone-Level Energy, Carbon & Sustainability Telemetry
# ==============================================================================

DEFAULT_GRID_EMISSION_FACTOR_KG_PER_KWH = 0.716  # India CEA weighted average kg CO2 / kWh


class SustainabilityTelemetryEngine:
    """
    Hours in which staff turned an empty room down, written down by them. Energy is only worked out when
    they also gave the power of the equipment, and CO2 from that energy. Nothing is estimated.
    """

    MOST_KW = 500

    def __init__(
        self,
        store: OmniSpaceStore,
        vertical_engine: VerticalBlueprintEngine,
        broker: RealtimeEventBroker,
    ) -> None:
        self.store = store
        self.vertical_engine = vertical_engine
        self.broker = broker

    def _is_hard_locked(self, tenant_id: str, space: Dict[str, Any]) -> bool:
        locked_types = self.vertical_engine.get_hard_bms_locked_types(tenant_id) | HARD_EXCLUDED_SPACE_TYPES
        return bool(space.get("bms_exclusion_zone")) or str(space.get("type", "")).lower() in locked_types

    def _hours_today(self, tenant_id: str, space_id: str) -> float:
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        today = utc_now().astimezone(zone).date()
        return sum(
            log["idle_hours"] for log in self.store.sustainability_logs
            if log["tenant_id"] == tenant_id and log["space_id"] == space_id and parse_iso(log["timestamp"]).astimezone(zone).date() == today
        )

    def record_zone_savings(
        self,
        tenant_id: str,
        role: str,
        space_id: str,
        idle_hours: float,
        hvac_kw: Optional[float] = None,
        lighting_kw: Optional[float] = None,
        grid_emission_factor: Optional[float] = None,
    ) -> Dict[str, Any]:
        if not ROLE_PERMISSIONS.get(role, {}).get("manage_bms"):
            raise PermissionDeniedError("Only the facility team and admins can record saved energy.")
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        if self._is_hard_locked(tenant_id, sp):
            raise BMSExclusionViolationError(f"{sp['code']} is a protected {str(sp['type']).replace('_', ' ')}: it is never turned down, so there is nothing to record.")
        if not 0 < idle_hours <= 24:
            raise ValueError("The hours must be more than 0 and at most 24.")
        already = self._hours_today(tenant_id, space_id)
        if already + idle_hours > 24:
            raise ValueError(f"{already:g} hours are already recorded for {sp['code']} today; a day has 24, so {24 - already:g} are left.")
        for kw in (hvac_kw, lighting_kw):
            if kw is not None and not 0 <= kw <= self.MOST_KW:
                raise ValueError(f"The power must be between 0 and {self.MOST_KW} kW.")
        factor = DEFAULT_GRID_EMISSION_FACTOR_KG_PER_KWH if grid_emission_factor is None else grid_emission_factor
        if not 0 <= factor <= 2:
            raise ValueError("The CO2 of the grid must be between 0 and 2 kg per kWh.")
        if self.store.room_states(tenant_id)[space_id]["is_occupied"]:
            raise ConflictError(f"{sp['code']} is in use now, so nothing is saved there.")

        kw = None if hvac_kw is None and lighting_kw is None else round((hvac_kw or 0) + (lighting_kw or 0), 3)
        kwh = None if kw is None else round(kw * idle_hours, 3)
        entry = {
            "log_id": f"esg-{uuid.uuid4().hex[:8]}",
            "tenant_id": tenant_id,
            "building_id": sp.get("building_id"),
            "floor_id": sp.get("floor_id"),
            "zone_id": sp.get("zone_id"),
            "space_id": space_id,
            "space_code": sp.get("code"),
            "idle_hours": idle_hours,
            "power_kw": kw,
            "kwh_saved": kwh,
            "co2_avoided_kg": None if kwh is None else round(kwh * factor, 3),
            "grid_emission_factor": factor,
            "timestamp": iso_now(),
        }
        self.store.sustainability_logs.insert(0, entry)
        self.broker.emit_structured(
            tenant_id,
            "SUSTAINABILITY_SAVINGS_LOGGED",
            space_id=space_id,
            payload={k: entry[k] for k in ("space_code", "idle_hours", "kwh_saved", "co2_avoided_kg")},
        )
        return copy.deepcopy(entry)

    def get_sustainability_dashboard(self, tenant_id: str, grid_emission_factor: Optional[float] = None) -> Dict[str, Any]:
        """`grid_emission_factor` works the CO2 out again with another figure than the one recorded with each entry."""
        self.store._assert_tenant(tenant_id)
        spaces = self.store.get_enriched_spaces(tenant_id)
        logs = [log for log in self.store.sustainability_logs if log.get("tenant_id") == tenant_id]

        def recorded() -> Dict[str, float]:
            return {"idle_hours": 0, "kwh_saved": 0, "co2_avoided_kg": 0}

        zones: Dict[str, Dict[str, Any]] = {}
        buildings: Dict[str, Dict[str, Any]] = {}
        locked_spaces: List[Dict[str, Any]] = []
        for sp in spaces:
            zone = zones.setdefault(sp["zone_id"], {
                "zone_id": sp["zone_id"], "zone_name": sp["zone_name"], "building_id": sp["building_id"], "floor_id": sp.get("floor_id"),
                "locked_critical_spaces": 0, "eligible_idle_spaces": 0, **recorded(),
            })
            buildings.setdefault(sp["building_id"], {"building_id": sp["building_id"], "building_name": sp["building_name"], **recorded()})
            if self._is_hard_locked(tenant_id, sp):
                zone["locked_critical_spaces"] += 1
                locked_spaces.append({"space_id": sp["space_id"], "code": sp["code"], "type": sp["type"]})
            elif sp["live_state"] == "AVAILABLE":
                zone["eligible_idle_spaces"] += 1

        for log in logs:
            for place in (zones.get(log["zone_id"]), buildings.get(log["building_id"])):
                for field in recorded() if place else ():
                    place[field] = round(place[field] + (log.get(field) or 0), 2)  # type: ignore[index]

        hours = round(sum(log["idle_hours"] for log in logs), 2)
        with_energy = [log for log in logs if log.get("kwh_saved") is not None]
        kwh = round(sum(log["kwh_saved"] for log in with_energy), 2) if with_energy else None
        if not logs:
            message = "Nothing measured yet."
        elif kwh is None:
            message = f"{hours:g} hours recorded. Enter the power of the equipment in kW to see the energy."
        else:
            left_out = len(logs) - len(with_energy)
            message = f"{hours:g} hours recorded, {kwh:g} kWh saved" + (f"; {left_out} entries without a power are not in the kWh." if left_out else ".")
        co2 = sum(log["co2_avoided_kg"] if grid_emission_factor is None else log["kwh_saved"] * grid_emission_factor for log in with_energy)
        return {
            "tenant_id": tenant_id,
            "message": message,
            "grid_emission_factor_kg_per_kwh": DEFAULT_GRID_EMISSION_FACTOR_KG_PER_KWH if grid_emission_factor is None else grid_emission_factor,
            "totals": {
                "recorded_idle_hours": hours,
                "logged_kwh_saved": kwh,
                "logged_co2_avoided_kg": round(co2, 2) if with_energy else None,
            },
            "hard_locked_critical_zones": locked_spaces,
            "by_zone": list(zones.values()),
            "by_building": list(buildings.values()),
            "recent_logs": copy.deepcopy(logs[:20]),
        }


# ==============================================================================
# UPGRADE 5: Offline-First PWA & Room Kiosk Action Engine
# ==============================================================================

class KioskActionEngine:
    """
    Powers /kiosk/{tenant_id}/{space_id} with live zero-PII room status,
    one-tap QR check-in / fault reporting, and idempotent offline queue replay.
    """

    def __init__(
        self,
        store: OmniSpaceStore,
        telemetry_engine: TelemetryAndGhostRoomEngine,
        asset_wo_engine: AssetAndWorkOrderEngine,
        vertical_engine: VerticalBlueprintEngine,
        sla_engine: SLAEscalationAndShiftEngine,
        broker: RealtimeEventBroker,
    ) -> None:
        self.store = store
        self.telemetry_engine = telemetry_engine
        self.asset_wo_engine = asset_wo_engine
        self.vertical_engine = vertical_engine
        self.sla_engine = sla_engine
        self.broker = broker

    def get_kiosk_status(self, tenant_id: str, space_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        sp = next((s for s in self.store.get_enriched_spaces(tenant_id) if s["space_id"] == space_id), None)
        if not sp:
            raise TenantIsolationError(f"Space '{space_id}' not found in tenant '{tenant_id}'.")

        vprofile = self.vertical_engine.get_vertical_profile(tenant_id)
        open_wos = [
            {
                "ticket_id": w["ticket_id"],
                "description": redact_phi_text(w.get("description", "")) if vprofile["vertical_id"] == "healthcare" else w.get("description", ""),
                "status": w["status"],
                "sla_status": w.get("sla_status", "ON_TRACK"),
                "sla_due_at": w.get("sla_due_at"),
            }
            for w in self.store.work_orders.values()
            if w.get("tenant_id") == tenant_id and w.get("space_id") == space_id and w.get("status") in ("OPEN", "IN_PROGRESS")
        ]
        qr_info = self.telemetry_engine.generate_qr_token(tenant_id, space_id)

        bp = vprofile.get("blueprint", vprofile)
        return {
            "tenant_id": tenant_id,
            "vertical_id": vprofile["vertical_id"],
            "vertical_display_name": bp.get("display_name", vprofile["vertical_id"]),
            "terminology": bp.get("terminology", {}),
            "space": sp,
            "current_booking": self._booking(sp["now"]),
            "next_booking": self._booking(sp["next"]),
            "changes_at": self._next_change(sp),
            "timezone": campus_timezone_name(self.store.organizations.get(tenant_id)),
            "open_work_orders": [{**w, "description": repair_shown(w)["description"]} for w in open_wos],
            "qr_token": qr_info["rotating_qr_token"],
            "stream_url": f"/api/v1/stream/{tenant_id}",
            "timestamp": iso_now(),
        }

    def _booking(self, summary: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """The whole class for the tablet, without the email address of whoever booked it and without the teacher: everybody in the corridor reads it."""
        if summary is None:
            return None
        hidden = {"course_or_dept_code": "Booked"} if summary["title"] == "Booked" else {}
        return {**{k: v for k, v in self.store.schedules[summary["event_id"]].items() if k not in ("created_by", "teachers")}, "title": summary["title"], **hidden}

    def _next_change(self, sp: Dict[str, Any]) -> Optional[str]:
        """The next moment this room shows something else by itself: a class or a check-in begins or ends."""
        moments = []
        if sp["now"]:
            moments.append(parse_iso(sp["now"]["end_time"]))
            if not sp["is_occupied"]:
                moments.append(parse_iso(sp["now"]["start_time"]) + UNUSED_AFTER)
                if sp.get("operational_mode") == "ACTIVE_RELEASE":  # by then it says until when somebody has to check in
                    moments.append(parse_iso(sp["now"]["start_time"]) + ASK_AFTER + timedelta(minutes=1))
        if sp["next"]:
            moments.append(parse_iso(sp["next"]["start_time"]))
        until = self.store.space_live_state.get(sp["space_id"], {}).get("occupied_until")
        if sp["is_occupied"] and until:
            moments.append(parse_iso(until))
        coming = [m for m in moments if m > utc_now()]
        return min(coming).isoformat() if coming else None

    @staticmethod
    def _tapped_at(client_timestamp: Optional[str], sent_at: Optional[str]) -> datetime:
        """When somebody pressed. Without a readable time, now."""
        now = utc_now()
        try:
            tapped = parse_iso(client_timestamp) if client_timestamp else now
            # With both times, which are from the same clock, it does not matter whether that clock is right.
            return min(now, now - (parse_iso(sent_at) - tapped) if sent_at and client_timestamp else tapped.astimezone(timezone.utc))
        except ValueError:
            return now

    def _is_outdated_tap(self, tenant_id: str, space_id: str, action: str, tapped: datetime) -> bool:
        """True for a tap that arrived late, once something newer is known about the room, or for a class that began after it."""
        now = utc_now()
        delay = now - tapped
        early = timedelta(minutes=15) if action == "QR_CHECK_IN" else timedelta(0)  # they may come while the class before is still on
        if any(parse_iso(ev["start_time"]) > tapped + early for ev in self.store.classes_by_room(tenant_id, now, now).get(space_id, [])):
            return True
        if delay <= timedelta(minutes=2):
            return False
        last_seen = self.store.space_live_state.get(space_id, {}).get("last_telemetry_at")
        return delay > timedelta(minutes=60) or bool(last_seen and parse_iso(last_seen) > tapped)

    def execute_kiosk_action(
        self,
        tenant_id: str,
        space_id: str,
        action_type: str,
        idempotency_key: str,
        payload: Optional[Dict[str, Any]] = None,
        client_timestamp: Optional[str] = None,
        sent_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        ikey = idempotency_key.strip()
        if not ikey:
            raise ValueError("idempotency_key is required for kiosk actions.")

        tenant_syncs = self.store.kiosk_sync_ids.setdefault(tenant_id, {})
        if ikey in tenant_syncs:
            return {
                "deduplicated": True,
                "idempotency_key": ikey,
                "result": copy.deepcopy(tenant_syncs[ikey]),
            }

        act = action_type.strip().upper()
        data = dict(payload or {})
        vprofile = self.vertical_engine.get_vertical_profile(tenant_id)

        tapped = self._tapped_at(client_timestamp, sent_at)
        if act in ("QR_CHECK_IN", "CLASS_IS_HERE", "EARLY_RELEASE", "TURNOVER_COMPLETE") and self._is_outdated_tap(tenant_id, space_id, act, tapped):
            res = {"space_id": space_id, "action": act, "skipped": True, "reason": "Recorded too late to change the room."}
        elif act == "QR_CHECK_IN":
            res = self.telemetry_engine.qr_action(tenant_id, "INSTRUCTOR", space_id, "CHECK_IN", at_door=True, at=tapped)
        elif act == "CLASS_IS_HERE":
            res = self.telemetry_engine.qr_action(tenant_id, "INSTRUCTOR", space_id, "CLASS_IS_HERE", at_door=True)
        elif act == "EARLY_RELEASE":
            res = self.telemetry_engine.qr_action(
                tenant_id, "INSTRUCTOR", space_id, "EARLY_RELEASE",
                reason_code=str(data.get("reason_code", "FINISHED_EARLY")), at_door=True,
            )
        elif act == "REPORT_FAULT":
            desc = str(data.get("description") or "").strip()[:MAX_DESCRIPTION] or "Reported on the door tablet"
            if vprofile["vertical_id"] == "healthcare":
                desc = redact_phi_text(desc)
            wo = self.asset_wo_engine.create_work_order(
                tenant_id, "FACILITY_MANAGER", space_id, desc, source="ROOM_KIOSK",
                category=str(data.get("sla_category", "")), priority=str(data.get("priority", "HIGH")), closes_room=False,
            )
            res = {"work_order": copy.deepcopy(wo)}
        elif act == "TURNOVER_COMPLETE":
            live = self.store.space_live_state.setdefault(space_id, {"space_id": space_id, "tenant_id": tenant_id})
            live["is_occupied"] = False
            self.store.forget_who_is_in(live)
            live["state_source"] = "KIOSK_TURNOVER"
            live["last_telemetry_at"] = iso_now()
            evt = self.broker.emit_structured(
                tenant_id,
                "ROOM_TURNOVER_COMPLETE",
                space_id=space_id,
                payload={"space_id": space_id, "status": "READY"},
            )
            res = {"space_id": space_id, "turnover_status": "READY", "event_id": evt["id"]}
        else:
            raise ValueError(f"Unsupported kiosk action_type '{action_type}'.")

        emitted_event_id = res.get("event_id") if isinstance(res, dict) else None
        stored = {
            "idempotency_key": ikey,
            "action_type": act,
            "space_id": space_id,
            "event_id": emitted_event_id,
            "client_timestamp": client_timestamp or iso_now(),
            "synced_at": iso_now(),
            "outcome": res,
        }
        tenant_syncs[ikey] = stored
        return {"deduplicated": False, "idempotency_key": ikey, "event_id": emitted_event_id, "result": copy.deepcopy(stored)}

    def sync_offline_queue(
        self,
        tenant_id: str,
        space_id: str,
        actions: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        # Sort chronologically by client_timestamp if provided
        ordered = sorted(actions, key=lambda x: str(x.get("client_timestamp", "")))
        results = []
        processed = 0
        deduplicated = 0
        emitted_event_ids: List[str] = []
        for item in ordered:
            r = self.execute_kiosk_action(
                tenant_id=tenant_id,
                space_id=space_id,
                action_type=str(item.get("action_type", "")),
                idempotency_key=str(item.get("idempotency_key", "")),
                payload=item.get("payload"),
                client_timestamp=item.get("client_timestamp"),
            )
            if r["deduplicated"]:
                deduplicated += 1
            else:
                processed += 1
            eid = r.get("event_id") or (r.get("result") or {}).get("event_id")
            if eid:
                emitted_event_ids.append(str(eid))
            results.append(r)
        return {
            "tenant_id": tenant_id,
            "space_id": space_id,
            "processed_count": processed,
            "deduplicated_count": deduplicated,
            "emitted_event_ids": emitted_event_ids,
            "results": results,
        }
