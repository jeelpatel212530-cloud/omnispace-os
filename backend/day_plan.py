"""
How a day is divided: the shifts of an institution (morning, noon, night) and its breaks. Kept in the organization record as
`day_plan`, because every screen that shows the timetable needs it and it says nothing about a person.

A time is a clock time on the campus. What ends at or before the time at which it begins ends on the next day, so a night shift
can go from 21:00 to 05:00. A break belongs to one shift, or to everybody. frontend/bookings.js draws both.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from backend.core import ROLE_PERMISSIONS, OmniSpaceStore, PermissionDeniedError, campus_timezone, class_title, parse_iso, utc_now

DAY = 24 * 60
MOST_SHIFTS, MOST_BREAKS = 6, 30
LONGEST_SHIFT, LONGEST_BREAK = 16 * 60, 4 * 60
LOOK_AHEAD = timedelta(days=14)


def minutes(text: str) -> int:
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", text)
    if not match:
        raise ValueError(f"'{text[:20]}' is not a time. Write it like 09:30.")
    return int(match[1]) * 60 + int(match[2])


def window(entry: Mapping[str, str]) -> Tuple[int, int]:
    """Begin and end in minutes after midnight; the end is more than 24 hours if it is on the next day."""
    start, end = minutes(entry["start"]), minutes(entry["end"])
    return start, end if end > start else end + DAY


def inside(shift: Mapping[str, str], start: int) -> int:
    """This minute of a day as a minute of the shift: 01:00 of a night shift is on the next day."""
    return start + DAY if start < window(shift)[0] else start


class DayPlan:
    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    @staticmethod
    def of(org: Mapping[str, Any]) -> Dict[str, List[Dict[str, str]]]:
        plan = org.get("day_plan") or {}
        return {"shifts": list(plan.get("shifts", [])), "breaks": list(plan.get("breaks", []))}

    @staticmethod
    def _named(entries: Iterable[Mapping[str, Any]], what: str, most: int, longest: int) -> List[Dict[str, str]]:
        found = []
        for entry in entries:
            name = re.sub(r"\s+", " ", str(entry.get("name") or "")).strip()
            if not name or len(name) > 40:
                raise ValueError(f"Give every {what} a name of up to 40 letters.")
            one = {"name": name, "start": str(entry.get("start") or ""), "end": str(entry.get("end") or "")}
            if one["start"] == one["end"]:
                raise ValueError(f"{name} ends when it begins.")
            begin, end = window(one)
            if end - begin > longest:
                raise ValueError(f"{name} would be {(end - begin) / 60:.3g} hours long, from {one['start']} to {one['end']}. A {what} can have {longest // 60}.")
            found.append(one)
        if len(found) > most:
            raise ValueError(f"There can be {most} {what}s at most.")
        return found

    def save(self, tenant_id: str, role: str, shifts: List[Mapping[str, Any]], breaks: List[Mapping[str, Any]]) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        if not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise PermissionDeniedError("Only the admin and whoever looks after the timetable can change shifts and breaks.")
        new_shifts = sorted(self._named(shifts, "shift", MOST_SHIFTS, LONGEST_SHIFT), key=lambda s: s["start"])
        by_name = {s["name"].casefold(): s for s in new_shifts}
        if len(by_name) < len(new_shifts):
            raise ValueError("Two shifts have the same name.")
        new_breaks = self._named(breaks, "break", MOST_BREAKS, LONGEST_BREAK)
        for one, asked in zip(new_breaks, breaks, strict=True):
            wanted = str(asked.get("shift") or "").strip().casefold()
            if not wanted:
                one["shift"] = ""
                continue
            shift = by_name.get(wanted)
            if not shift:
                raise ValueError(f"{one['name']} belongs to a shift that is not there any more. Choose one of the shifts.")
            begin, end = window(one)
            first, last = window(shift)
            if inside(shift, begin) + end - begin > last or not first <= inside(shift, begin) < last:
                raise ValueError(f"{one['name']}, {one['start']} to {one['end']}, is not inside the shift {shift['name']}, {shift['start']} to {shift['end']}.")
            one["shift"] = shift["name"]
        new_breaks.sort(key=lambda b: (b["start"], b["shift"]))
        for n, one in enumerate(new_breaks):
            for other in new_breaks[n + 1:]:
                if (not one["shift"] or not other["shift"] or one["shift"] == other["shift"]) and self._meet(one, other):
                    raise ValueError(f"{one['name']} ({one['start']} to {one['end']}) and {other['name']} ({other['start']} to {other['end']}) are at the same time.")
        org["day_plan"] = {"shifts": new_shifts, "breaks": new_breaks}
        self.store.emit_event(tenant_id, "DAY_PLAN_CHANGED", {"shifts": len(new_shifts), "breaks": len(new_breaks)})
        return {"day_plan": self.of(org), "run_into": self.run_into(tenant_id)}

    @staticmethod
    def _meet(one: Mapping[str, str], other: Mapping[str, str]) -> bool:
        (a, b), (c, d) = window(one), window(other)
        return any(a + k < d and c < b + k for k in (-DAY, 0, DAY))

    def run_into(self, tenant_id: str) -> List[Dict[str, Any]]:
        """
        Classes of the coming two weeks that take place during a break, each course and time once. Nothing is moved: a practical may
        well go on over a break. A break of one shift only counts for classes that begin in it.
        """
        org = self.store._assert_tenant(tenant_id)
        plan, zone = self.of(org), campus_timezone(org)
        shifts = {s["name"]: s for s in plan["shifts"]}
        found: Dict[Tuple[str, str, str, str], set[str]] = defaultdict(set)
        if not plan["breaks"]:
            return []
        for ev in self.store.classes_between(tenant_id, utc_now(), utc_now() + LOOK_AHEAD):
            if ev["status"] != "ACTIVE":
                continue
            start, end = (parse_iso(ev[k]).astimezone(zone) for k in ("start_time", "end_time"))
            begin = start.hour * 60 + start.minute
            until = begin + int((end - start).total_seconds() // 60)
            for pause in plan["breaks"]:
                shift = shifts.get(pause["shift"])
                if shift and not window(shift)[0] <= inside(shift, begin) < window(shift)[1]:
                    continue
                first, last = window(pause)
                if any(begin < last + k and first + k < until for k in (-DAY, 0, DAY)):
                    found[(class_title(ev), f"{start:%H:%M}", f"{end:%H:%M}", pause["name"])].add(f"{start:%A}")
        return [{"title": title, "start": start, "end": end, "break": name, "days": sorted(days)} for (title, start, end, name), days in sorted(found.items())][:200]
