"""
An institution's permission for the platform's own people to open its data.

The platform owner and master admins run the platform: they create institutions, choose plans,
appoint platform admins and watch system health. They see nothing that belongs to an institution
(rooms, 2D/3D models, people, visitors, documents) until that institution's admin allows it.
The admin can allow, refuse, limit and take back that permission, and can see every use of it.

backend.deps.platform_gate() applies this to every request.
"""

from __future__ import annotations

import copy
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional

from backend.core import OmniSpaceStore, PermissionDeniedError, TenantIsolationError, iso_now, parse_iso, utc_now
from backend.layout import without_old

PLATFORM_ROLES = frozenset({"MASTER_OWNER", "MASTER_ADMIN"})

# Who a permission covers. The owner is always part of their own team.
GRANTEES = {"OWNER": frozenset({"MASTER_OWNER"}), "TEAM": PLATFORM_ROLES}

# The built-in demo institutions. They hold invented data until a real person joins.
SAMPLE_ORGS = frozenset({"horizon-univ", "apex-coaching"})

MAX_HOURS = 30 * 24
LOG_LIMIT = 500  # lines of each institution that always stay; older ones for as long as layout.SECURITY_LOG_DAYS says

# First part of an API path -> what the institution's admin reads in the log.
AREAS = {
    "state": "Rooms and timetable", "stream": "Live updates", "spaces": "Rooms and timetable",
    "buildings": "Rooms and timetable", "scheduler": "Rooms and timetable", "connectors": "Timetable and sensors",
    "telemetry": "Timetable and sensors", "spatial": "Campus models", "campus": "Campus models",
    "gatepasses": "Visitor passes", "records": "Older records", "governance": "Members and roles", "auth": "Members and roles",
    "org-workspace": "Documents and tasks", "org-profile": "Institution profile", "org": "Institution profile", "organization": "Institution settings", "storage": "Storage settings",
    "vault": "Encryption settings", "sla": "Repairs and shifts", "work-orders": "Repairs and shifts",
    "notifications": "Notification settings", "copilot": "AI assistant", "voice": "Voice assistant",
}


class InstitutionClosedError(PermissionDeniedError):
    """The institution has not allowed the platform to open its data."""


def area_of(path: str) -> str:
    parts = [p for p in path.split("/") if p and p not in ("api", "v1")]
    return AREAS.get(parts[0], parts[0].replace("-", " ").capitalize()) if parts else "Other"


class PlatformAccess:
    def __init__(self, store: OmniSpaceStore, persistence: Any) -> None:
        self.store = store
        self.persistence = persistence

    # -- reading -------------------------------------------------------
    def is_sample(self, tenant_id: str) -> bool:
        """True for a demo institution that no real person has joined."""
        if tenant_id not in SAMPLE_ORGS:
            return False
        return all(u["role"] in PLATFORM_ROLES for u in self.persistence.list_users(tenant_id=tenant_id))

    def _records(self, tenant_id: str) -> List[Dict[str, Any]]:
        rows = [r for r in self.store.platform_access.values() if r["tenant_id"] == tenant_id]
        for r in rows:
            if r["status"] == "OPEN" and utc_now() >= parse_iso(r["expires_at"]):
                r["status"] = "ENDED"
        return sorted(rows, key=lambda r: r["created_at"], reverse=True)

    def active(self, tenant_id: str, role: str) -> Optional[Dict[str, Any]]:
        """The permission that lets `role` open this institution right now, or None."""
        for r in self._records(tenant_id):
            if r["status"] == "OPEN" and role in GRANTEES[r["who"]]:
                return r
        return None

    def may_open(self, tenant_id: str, role: str) -> bool:
        return self.active(tenant_id, role) is not None or self.is_sample(tenant_id)

    def status_for(self, tenant_id: str, role: str) -> Dict[str, Any]:
        """What the platform's own people see about one institution: only their own standing."""
        self.store._assert_tenant(tenant_id)
        now = self.active(tenant_id, role)
        mine = [r for r in self._records(tenant_id) if r.get("asked_role") == role]
        if now:
            status, record = "OPEN", now
        elif self.is_sample(tenant_id):
            status, record = "SAMPLE", None
        elif mine and mine[0]["status"] in ("PENDING", "REFUSED"):
            status, record = mine[0]["status"], mine[0]
        else:
            status, record = "CLOSED", None
        return {
            "tenant_id": tenant_id,
            "status": status,
            "can_change": bool(record and record["can_change"]),
            "expires_at": record["expires_at"] if record else None,
        }

    def overview(self, tenant_id: str) -> Dict[str, Any]:
        """Everything the institution's admin needs to decide and to check."""
        self.store._assert_tenant(tenant_id)
        rows = [copy.deepcopy(r) for r in self._records(tenant_id)]
        return {
            "tenant_id": tenant_id,
            "open": next((r for r in rows if r["status"] == "OPEN"), None),
            "waiting": [r for r in rows if r["status"] == "PENDING"],
            "past": [r for r in rows if r["status"] not in ("OPEN", "PENDING")][:20],
            "log": [copy.deepcopy(e) for e in self.store.platform_access_log if e["tenant_id"] == tenant_id][:100],
        }

    # -- the platform asks ---------------------------------------------
    def ask(self, tenant_id: str, role: str, email: str, reason: str, hours: int, can_change: bool = False) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        if role not in PLATFORM_ROLES:
            raise PermissionDeniedError("Only the platform owner or a master admin can ask for access.")
        if not reason.strip():
            raise ValueError("Say why you need access. The institution's admin will read this.")
        for r in self._records(tenant_id):
            if r["status"] == "PENDING" and r["asked_role"] == role:
                r["status"] = "REPLACED"
        record = self._new(tenant_id, "OWNER" if role == "MASTER_OWNER" else "TEAM", hours, can_change, status="PENDING")
        record.update(reason=reason.strip()[:500], asked_by=email, asked_role=role)
        self._log(tenant_id, "ASKED", email, record["reason"])
        self.store.emit_event(tenant_id, "PLATFORM_ACCESS_ASKED", {"access_id": record["access_id"]})
        return copy.deepcopy(record)

    # -- the institution decides ---------------------------------------
    def allow(
        self, tenant_id: str, admin: str, who: str, hours: int, can_change: bool, request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Open the institution to the owner, or the owner and their team. Replaces any earlier permission."""
        self.store._assert_tenant(tenant_id)
        if who not in GRANTEES:
            raise ValueError(f"who must be one of {sorted(GRANTEES)}.")
        self._check_hours(hours)
        request = self._get(tenant_id, request_id, "PENDING") if request_id else None
        for r in self._records(tenant_id):
            if r["status"] == "OPEN":
                r["status"] = "REPLACED"
        record = request or self._new(tenant_id, who, hours, can_change, status="OPEN")
        record.update(
            who=who, hours=hours, can_change=bool(can_change), status="OPEN", decided_by=admin, decided_at=iso_now(),
            expires_at=(utc_now() + timedelta(hours=hours)).isoformat(),
        )
        self._log(tenant_id, "ALLOWED", admin, f"{'owner' if who == 'OWNER' else 'owner and admins'}, {hours} hours, {'can change' if can_change else 'view only'}")
        return copy.deepcopy(record)

    def refuse(self, tenant_id: str, admin: str, request_id: str) -> Dict[str, Any]:
        record = self._get(tenant_id, request_id, "PENDING")
        record.update(status="REFUSED", decided_by=admin, decided_at=iso_now())
        self._log(tenant_id, "REFUSED", admin, record.get("reason", ""))
        return copy.deepcopy(record)

    def take_back(self, tenant_id: str, admin: str, access_id: str) -> Dict[str, Any]:
        record = self._get(tenant_id, access_id, "OPEN")
        record.update(status="TAKEN_BACK", ended_by=admin, ended_at=iso_now())
        self._log(tenant_id, "TAKEN_BACK", admin, "")
        return copy.deepcopy(record)

    # -- the record of use ---------------------------------------------
    def record_use(self, tenant_id: str, email: str, path: str, changed: bool) -> None:
        """One log line per person, area and hour, with a count."""
        event, what, now = "CHANGED" if changed else "USED", area_of(path), utc_now()
        for e in self.store.platform_access_log:
            if e["tenant_id"] != tenant_id:
                continue
            if now - parse_iso(e["at"]) > timedelta(hours=1):
                break
            if (e["event"], e["who"], e["what"]) == (event, email, what):
                e["times"] += 1
                return
        self._log(tenant_id, event, email, what)

    # -- internals -----------------------------------------------------
    @staticmethod
    def _check_hours(hours: int) -> None:
        if not 1 <= int(hours) <= MAX_HOURS:
            raise ValueError(f"Choose between 1 hour and {MAX_HOURS // 24} days.")

    def _new(self, tenant_id: str, who: str, hours: int, can_change: bool, status: str) -> Dict[str, Any]:
        self._check_hours(hours)
        record = {
            "access_id": f"pa-{uuid.uuid4().hex[:12]}", "tenant_id": tenant_id, "who": who, "hours": int(hours),
            "can_change": bool(can_change), "status": status, "reason": "", "asked_by": None, "asked_role": None,
            "decided_by": None, "decided_at": None, "expires_at": None, "created_at": iso_now(),
        }
        self.store.platform_access[record["access_id"]] = record
        return record

    def _get(self, tenant_id: str, access_id: Optional[str], status: str) -> Dict[str, Any]:
        record = self.store.platform_access.get(access_id or "")
        if not record or record["tenant_id"] != tenant_id:
            raise TenantIsolationError("That request does not exist.")
        self._records(tenant_id)
        if record["status"] != status:
            raise ValueError(f"This is already {record['status'].replace('_', ' ').lower()}.")
        return record

    def _log(self, tenant_id: str, event: str, who: str, what: str) -> None:
        log = self.store.platform_access_log
        log.insert(0, {
            "id": f"pal-{uuid.uuid4().hex[:12]}", "tenant_id": tenant_id, "at": iso_now(),
            "event": event, "who": who, "what": what, "times": 1,
        })
        mine = [e for e in log if e["tenant_id"] == tenant_id]
        if len(mine) > LOG_LIMIT:
            stays = {e["id"] for e in without_old(mine, LOG_LIMIT, "at")}
            for e in mine:
                if e["id"] not in stays:
                    log.remove(e)
        self.store.needs_save = True
