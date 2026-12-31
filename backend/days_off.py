"""
Days without classes: holidays, festivals, a vacation. The weekly timetable makes a pause on them.

A paused class is kept as cancelled with the mark `day_off`, so every part of the app already knows that it does not take
place, and it comes back when the day is taken off the list. What was planned for that very day stays: a booking, an exam,
a line of a timetable or a calendar that names its date.

This is the one place that says whether a day has classes: names_on(). Four things count, and the first beats the others:
  work_days   an extra day with classes, also in place of a holiday
  days_off    a holiday or a vacation
  rest_days   the days of the week without classes, once somebody has chosen them (Monday is 0)
  rest_some   the same for some weeks of a month: {"5": [2, 4]} is every second and fourth Saturday
frontend/app.js has the same rule for the screens (dayOff), and tests/test_year.py compares the two. The page for all of it: backend/year.py.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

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


WEEKLY = "weekly day off"
KINDS = {"holiday": "Holiday", "vacation": "Vacation"}


def names_on(org: Dict[str, Any], day: date, weekly: bool = True) -> List[str]:
    """Why there are no classes on this day; empty on an ordinary one. `weekly` False: only holidays and vacations count."""
    if works_anyway(org, day):
        return []
    named = [entry["name"] for entry in org.get("days_off", []) if entry["first_day"] <= day.isoformat() <= entry["last_day"]]
    return named or ([WEEKLY] if weekly and rests(org, day) else [])


def works_anyway(org: Dict[str, Any], day: date) -> bool:
    return any(entry["first_day"] <= day.isoformat() <= entry["last_day"] for entry in org.get("work_days", []))


def rests(org: Dict[str, Any], day: date) -> bool:
    """A day of the week without classes. Nothing counts as one before somebody has chosen it, so no class stops by itself."""
    return day.weekday() in org.get("rest_days", ()) or (day.day + 6) // 7 in org.get("rest_some", {}).get(str(day.weekday()), ())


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

    def _checked(self, org: Dict[str, Any], first_day: str, last_day: str, name: str) -> Dict[str, str]:
        name = " ".join(name.split())[:80]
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
        return {"first_day": first.isoformat(), "last_day": last.isoformat(), "name": name}

    def _changed(self, tenant_id: str, entry: Dict[str, Any], added: bool) -> Dict[str, Dict[str, Dict[str, Any]]]:
        """After every change here: the coming classes follow, and the news tells it."""
        done = settle(self.store, tenant_id)
        self.store.emit_event(tenant_id, "DAYS_OFF_CHANGED", {"name": entry["name"], "first_day": entry["first_day"], "last_day": entry["last_day"], "added": added})
        return done

    def stay(self, tenant_id: str, entry: Dict[str, Any]) -> int:
        """How many classes and bookings take place on these days all the same."""
        org = self.store._assert_tenant(tenant_id)
        zone = campus_timezone(org)
        first, last = date.fromisoformat(entry["first_day"]), date.fromisoformat(entry["last_day"])
        begin, end = (datetime(d.year, d.month, d.day, tzinfo=zone) for d in (first, last + timedelta(days=1)))
        return sum(ev["status"] == "ACTIVE" for ev in self.store.classes_between(tenant_id, max(begin, utc_now()), end))

    def add(self, tenant_id: str, role: str, first_day: str, last_day: str, name: str, kind: str = "holiday") -> Dict[str, Any]:
        """`kind`: one of KINDS, or "working" for an extra day with classes."""
        org = self._org(tenant_id, role)
        entry: Dict[str, Any] = {"day_id": f"off-{uuid.uuid4().hex[:8]}", **self._checked(org, first_day, last_day, name)}
        where = "work_days" if kind == "working" else "days_off"
        if where == "days_off" and kind not in KINDS:
            raise ValueError("Choose holiday, vacation or working day.")
        if kind == "vacation":
            entry["kind"] = kind
        known = org.get(where, [])
        if len(known) >= MOST:
            raise ValueError(f"There can be {MOST} entries at most. Take older ones off the list.")
        org[where] = sorted([*known, entry], key=lambda e: (e["first_day"], e["last_day"]))
        done = self._changed(tenant_id, entry, kind != "working")
        return {"day_off": entry, "classes": len(done["back" if kind == "working" else "paused"]), "stay": self.stay(tenant_id, entry),
                "overlaps": self.store.overlapping_classes(tenant_id, done["back"]) if done["back"] else []}

    def change(self, tenant_id: str, role: str, day_id: str, first_day: str, last_day: str, name: str) -> Dict[str, Any]:
        """Another name or other days. It stays the same entry, so an animation that follows it does so on the new days."""
        org = self._org(tenant_id, role)
        where, entry = self._find(org, day_id)
        new = {**entry, **self._checked(org, first_day, last_day, name)}
        org[where] = sorted([new if e["day_id"] == day_id else e for e in org[where]], key=lambda e: (e["first_day"], e["last_day"]))
        done = self._changed(tenant_id, new, where == "days_off")
        return {"day_off": new, "paused": len(done["paused"]), "back": len(done["back"]), "overlaps": self.store.overlapping_classes(tenant_id, done["back"]) if done["back"] else []}

    def rest(self, tenant_id: str, role: str, days: List[int], some: Optional[Dict[str, List[int]]] = None) -> Dict[str, Any]:
        """The days of the week without classes, 0 is Monday; `some`: only in these weeks of a month, 1 to 5."""
        org, some = self._org(tenant_id, role), some or {}
        if not all(0 <= d <= 6 for d in days) or len(set(days)) > 6:
            raise ValueError("At least one day of the week needs classes.")
        if not all(key in "0123456" and len(key) == 1 and weeks and all(1 <= w <= 5 for w in weeks) for key, weeks in some.items()):
            raise ValueError("Choose which weeks of the month: 1 to 5.")
        org["rest_days"] = sorted(set(days))
        org["rest_some"] = {key: sorted(set(weeks)) for key, weeks in sorted(some.items()) if int(key) not in org["rest_days"]}
        done = settle(self.store, tenant_id)
        return {"rest_days": org["rest_days"], "rest_some": org["rest_some"], "paused": len(done["paused"]), "back": len(done["back"]),
                "overlaps": self.store.overlapping_classes(tenant_id, done["back"]) if done["back"] else []}

    @staticmethod
    def _find(org: Dict[str, Any], day_id: str) -> Any:
        for where in ("days_off", "work_days"):
            entry = next((e for e in org.get(where, []) if e["day_id"] == day_id), None)
            if entry is not None:
                return where, entry
        raise TenantIsolationError("This day is not on the list any more.")

    def remove(self, tenant_id: str, role: str, day_id: str) -> Dict[str, Any]:
        org = self._org(tenant_id, role)
        where, entry = self._find(org, day_id)
        org[where] = [e for e in org[where] if e["day_id"] != day_id]
        done = self._changed(tenant_id, entry, where == "work_days")
        back = done["back"]
        return {"day_off": entry, "classes": len(back if where == "days_off" else done["paused"]), "overlaps": self.store.overlapping_classes(tenant_id, back) if back else []}
