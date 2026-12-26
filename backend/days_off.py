"""
Days without classes: holidays, festivals, a vacation. The weekly timetable makes a pause on them.

A paused class is kept as cancelled with the mark `day_off`, so every part of the app already knows that it does not take
place, and it comes back when the day is taken off the list. What was planned for that very day stays: a booking, an exam,
a line of a timetable or a calendar that names its date.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List

from backend.core import (
    ROLE_PERMISSIONS,
    OmniSpaceStore,
    PermissionDeniedError,
    TenantIsolationError,
    campus_timezone,
    parse_iso,
    utc_now,
)
from backend.layout import class_ids

LONGEST = 150  # days
MOST = 200
FAR = datetime(9999, 1, 1, tzinfo=timezone.utc)


def names_on(org: Dict[str, Any], day: date) -> List[str]:
    """Why there are no classes on this day; empty on an ordinary one."""
    return [entry["name"] for entry in org.get("days_off", []) if entry["first_day"] <= day.isoformat() <= entry["last_day"]]


def goes_on_weekly(ev: Dict[str, Any]) -> bool:
    """Whether a class came from a timetable that only knows the day of the week."""
    return bool(ev.get("sync_source")) and not ev.get("dated")


def settle(store: OmniSpaceStore, tenant_id: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Pause the coming classes on days without classes, and let the others take place again."""
    org, now = store._assert_tenant(tenant_id), utc_now()
    zone = campus_timezone(org)
    paused, back = {}, {}
    for event_id in class_ids(store.schedules, tenant_id, now, FAR):
        ev = store.schedules[event_id]
        if ev["tenant_id"] != tenant_id or parse_iso(ev["end_time"]) <= now or not (ev["status"] == "ACTIVE" or ev.get("day_off")):
            continue
        is_off = goes_on_weekly(ev) and bool(names_on(org, parse_iso(ev["start_time"]).astimezone(zone).date()))
        if is_off and not ev.get("day_off"):
            ev.update(status="CANCELLED", day_off=True)
            paused[event_id] = ev
        elif ev.get("day_off") and not is_off:
            ev["status"] = "ACTIVE"
            ev.pop("day_off")
            back[event_id] = ev
    return {"paused": paused, "back": back}


class DaysOff:
    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    def _org(self, tenant_id: str, role: str) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        if not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise PermissionDeniedError("Only the admin and the facility manager can change the days without classes.")
        return org

    def add(self, tenant_id: str, role: str, first_day: str, last_day: str, name: str) -> Dict[str, Any]:
        org, name = self._org(tenant_id, role), " ".join(name.split())[:80]
        try:
            first, last = date.fromisoformat(first_day), date.fromisoformat(last_day or first_day)
        except ValueError:
            raise ValueError(f"'{first_day}' or '{last_day}' is not a date. Write it like 2027-01-14.") from None
        if not name:
            raise ValueError("Give it a name, for example Uttarayan.")
        if last < first:
            raise ValueError("The last day is before the first day.")
        if last < utc_now().astimezone(campus_timezone(org)).date():
            raise ValueError("This day is over already.")
        if last - first >= timedelta(days=LONGEST):
            raise ValueError(f"One entry can be {LONGEST} days long at most.")
        known = org.get("days_off", [])
        if len(known) >= MOST:
            raise ValueError(f"There can be {MOST} entries at most. Take older ones off the list.")
        entry = {"day_id": f"off-{uuid.uuid4().hex[:8]}", "first_day": first.isoformat(), "last_day": last.isoformat(), "name": name}
        org["days_off"] = sorted([*known, entry], key=lambda e: (e["first_day"], e["last_day"]))
        paused = settle(self.store, tenant_id)["paused"]
        self.store.emit_event(tenant_id, "DAYS_OFF_CHANGED", {"name": name, "first_day": entry["first_day"], "last_day": entry["last_day"], "added": True})
        zone = campus_timezone(org)
        begin, end = (datetime(d.year, d.month, d.day, tzinfo=zone) for d in (first, last + timedelta(days=1)))
        stay = [ev for ev in self.store.classes_between(tenant_id, max(begin, utc_now()), end) if ev["status"] == "ACTIVE"]
        return {"day_off": entry, "classes": len(paused), "stay": len(stay)}

    def remove(self, tenant_id: str, role: str, day_id: str) -> Dict[str, Any]:
        org = self._org(tenant_id, role)
        entry = next((e for e in org.get("days_off", []) if e["day_id"] == day_id), None)
        if entry is None:
            raise TenantIsolationError("This day is not on the list any more.")
        org["days_off"] = [e for e in org["days_off"] if e["day_id"] != day_id]
        back = settle(self.store, tenant_id)["back"]
        self.store.emit_event(tenant_id, "DAYS_OFF_CHANGED", {"name": entry["name"], "first_day": entry["first_day"], "last_day": entry["last_day"], "added": False})
        return {"day_off": entry, "classes": len(back), "overlaps": self.store.overlapping_classes(tenant_id, back) if back else []}
