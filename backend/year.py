"""
The year of an institution at a glance: days without classes, extra working days, weekly days off, and events with a time and a place.

Whether a day has classes is said in one place only, backend/days_off.py, and everything here that is about classes goes through it. So the
timetable, attendance, exams, the look ahead and the assistant always agree with this calendar. An event changes nothing about classes.
The year may begin in any month. A branch of an organisation is an institution of its own, so it has a calendar of its own.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping

from backend import festive_days
from backend.core import ROLE_PERMISSIONS, OmniSpaceStore, PermissionDeniedError, TenantIsolationError, campus_timezone, campus_timezone_name, utc_now
from backend.days_off import KINDS, DaysOff
from backend.festive import Festive, _day, _words, fitting

MOST_EVENTS, LONGEST = 400, 60  # days


class Year:
    def __init__(self, store: OmniSpaceStore, days_off: DaysOff, festive: Festive) -> None:
        self.store, self.days_off, self.festive = store, days_off, festive

    def _may(self, tenant_id: str, role: str) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        if not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise PermissionDeniedError("Only the admin and the facility manager can change the year calendar.")
        return org

    def _events(self, tenant_id: str) -> List[Dict[str, Any]]:
        return list(self.store.year_events.get(tenant_id, {}).get("events", []))

    def shown(self, tenant_id: str, year: int, for_editors: bool = False) -> Dict[str, Any]:
        """One year from its first month on. `year` is the year in which it begins, 0 for the one that runs now."""
        org = self.store._assert_tenant(tenant_id)
        today, month = utc_now().astimezone(campus_timezone(org)).date(), int(org.get("year_begins", 1))
        year = year or today.year - (today.month < month)
        if not 2000 <= year <= 2100:
            raise ValueError("Choose a year between 2000 and 2100.")
        first = date(year, month, 1)
        last = date(year + 1, month, 1) - timedelta(days=1)
        inside = lambda e: e["last_day"] >= first.isoformat() and e["first_day"] <= last.isoformat()  # noqa: E731
        runs = {r["entry"]: r for r in self.festive._runs(tenant_id) if r["entry"]}

        def entry(e: Dict[str, Any], kind: str) -> Dict[str, Any]:
            run = runs.get(e["day_id"])
            return {"start": "", "end": "", "place": "", **e, "kind": kind, "animation": {k: run[k] for k in ("run_id", "scene", "own", "on")} if run else None, "fits": fitting(e["name"])}

        entries = [entry(e, e.get("kind", "holiday")) for e in org.get("days_off", []) if inside(e)] + [entry(e, "working") for e in org.get("work_days", []) if inside(e)]
        entries += [entry(e, "event") for e in self._events(tenant_id) if inside(e)]
        found: Dict[str, Any] = {
            "year": year, "year_begins": month, "first_day": first.isoformat(), "last_day": last.isoformat(), "today": today.isoformat(), "rest_days": org.get("rest_days", []), "rest_some": org.get("rest_some", {}),
            "entries": sorted(entries, key=lambda e: (e["first_day"], e["start"], e["name"]))}
        if for_editors:
            names = {(e["name"].casefold(), e["first_day"]) for e in entries}
            found["ideas"] = [{**d, "there": any(d["first_day"] <= e["last_day"] and d["last_day"] >= e["first_day"] and (fitting(e["name"]) == d["scene"] != "" or (e["name"].casefold(), e["first_day"]) in names and e["name"].casefold() == d["name"].casefold()) for e in entries)}
                              for d in festive_days.around(max(first, today), last, campus_timezone_name(org)) if not d["season"]]
            found["known_until"], found["read_on"] = festive_days.known_until().isoformat(), festive_days.READ_ON
        return found

    # ---- changing ----------------------------------------------------------------------------------------------------------------
    def pattern(self, tenant_id: str, role: str, begins: int, rest_days: List[int], rest_some: Dict[str, List[int]]) -> Dict[str, Any]:
        """The month in which the year begins, and the days of the week without classes."""
        org = self._may(tenant_id, role)
        if not 1 <= begins <= 12:
            raise ValueError("The year begins in a month from 1 to 12.")
        done = self.days_off.rest(tenant_id, role, rest_days, rest_some)
        org["year_begins"] = begins
        return {**done, "year_begins": begins}

    def _checked(self, asked: Mapping[str, Any]) -> Dict[str, Any]:
        first, last = _day(asked.get("first_day")), _day(asked.get("last_day") or asked.get("first_day"))
        name, start, end = _words(asked.get("name"), 80), str(asked.get("start") or ""), str(asked.get("end") or "")
        if not name:
            raise ValueError("Give it a name, for example Annual function.")
        if last < first:
            raise ValueError("The last day is before the first day.")
        if last - first >= timedelta(days=LONGEST):
            raise ValueError(f"An event can be {LONGEST} days long at most.")
        for clock in (start, end):
            if clock and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", clock):
                raise ValueError("Write a time like 17:30.")
        if end and not start:
            raise ValueError("Say when it begins, not only when it ends.")
        if start and end and last == first and end <= start:
            raise ValueError("It ends before it begins.")
        return {"name": name, "first_day": first.isoformat(), "last_day": last.isoformat(), "start": start, "end": end, "place": _words(asked.get("place"), 120)}

    def add(self, tenant_id: str, role: str, asked: Mapping[str, Any]) -> Dict[str, Any]:
        """`kind`: holiday, vacation, working (an extra day with classes) or event."""
        self._may(tenant_id, role)
        kind = str(asked.get("kind") or "")
        if kind in (*KINDS, "working"):
            done = self.days_off.add(tenant_id, role, str(asked.get("first_day") or ""), str(asked.get("last_day") or ""), str(asked.get("name") or ""), kind)
            return {**done, "entry": done["day_off"]}
        if kind != "event":
            raise ValueError("Choose holiday, vacation, working day or event.")
        events = self._events(tenant_id)
        if len(events) >= MOST_EVENTS:
            raise ValueError(f"There can be {MOST_EVENTS} events at most. Take older ones off.")
        entry = {"day_id": f"evt-{uuid.uuid4().hex[:8]}", **self._checked(asked)}
        self.store.year_events[tenant_id] = {"events": sorted([*events, entry], key=lambda e: (e["first_day"], e["start"]))}
        return {"entry": entry}

    def change(self, tenant_id: str, role: str, day_id: str, asked: Mapping[str, Any]) -> Dict[str, Any]:
        """Other days, another name, time or place. What kind of entry it is stays as it is."""
        self._may(tenant_id, role)
        events = self._events(tenant_id)
        if any(e["day_id"] == day_id for e in events):
            new = {"day_id": day_id, **self._checked(asked)}
            self.store.year_events[tenant_id] = {"events": sorted([new if e["day_id"] == day_id else e for e in events], key=lambda e: (e["first_day"], e["start"]))}
            return {"entry": new}
        done = self.days_off.change(tenant_id, role, day_id, str(asked.get("first_day") or ""), str(asked.get("last_day") or ""), str(asked.get("name") or ""))
        return {**done, "entry": done["day_off"]}

    def remove(self, tenant_id: str, role: str, day_id: str) -> Dict[str, Any]:
        self._may(tenant_id, role)
        events = self._events(tenant_id)
        entry = next((e for e in events if e["day_id"] == day_id), None)
        if entry is not None:
            self.store.year_events[tenant_id] = {"events": [e for e in events if e["day_id"] != day_id]}
            self.festive.forget_entry(tenant_id, day_id)
            return {"entry": entry}
        done = self.days_off.remove(tenant_id, role, day_id)
        self.festive.forget_entry(tenant_id, day_id)
        return {**done, "entry": done["day_off"]}

    def take(self, tenant_id: str, role: str, items: List[Mapping[str, Any]], may_animate: bool) -> Dict[str, Any]:
        """Festivals and holidays from the list with checked dates (backend/festive_days.py), many at once. Only the list gives the dates."""
        org = self._may(tenant_id, role)
        zone, added, paused = campus_timezone_name(org), [], 0
        for item in items:
            key, kind = str(item.get("key")), str(item.get("kind"))
            day = festive_days.on(key, int(item.get("year") or 0), zone) if key in festive_days.BY_KEY else None
            if day is None or kind not in ("holiday", "event"):
                raise TenantIsolationError("There is no checked date for this one.")
            done = self.add(tenant_id, role, {"kind": kind, "name": day["name"], "first_day": day["first_day"], "last_day": day["last_day"]})
            paused += done.get("classes", 0)
            added.append(done["entry"]["name"])
            if item.get("animate") and may_animate and day["scene"]:
                self.festive.save(tenant_id, {"scene": day["scene"], "entry": done["entry"]["day_id"], "before": day["before"], "after": day["after"], "strip": True, "doors": True})
        return {"added": added, "classes": paused}

    def named(self, tenant_id: str, text: str) -> List[Dict[str, Any]]:
        """Coming entries whose name is in a question, for the assistant. The next one first."""
        today = utc_now().astimezone(campus_timezone(self.store._assert_tenant(tenant_id))).date().isoformat()
        plain = f" {re.sub(r'[^a-z0-9]+', ' ', text.casefold())} "
        return [e for e in self._events(tenant_id) if e["last_day"] >= today and (name := re.sub(r"[^a-z0-9]+", " ", e["name"].casefold()).strip()) and f" {re.sub(r' (?:19|20)[0-9][0-9]$', '', name)} " in plain]

