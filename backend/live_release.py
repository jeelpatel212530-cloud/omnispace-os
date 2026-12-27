"""
Freeing booked rooms in which nobody shows up (operational_mode ACTIVE_RELEASE). See docs/freeing_rooms.md.

That nobody checked in proves little: teachers forget it. So a room is only freed for a reason (a sensor in it saw nobody, or
this class always checks in and today did not), never during an exam, never a lab or another protected room, never in the
break of a class that a sensor has seen, after its teacher was asked, and the class gets the room back with one press.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional

from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    READING_COUNTS_AFTER,
    SENSORS,
    UNUSED_AFTER,
    ConflictError,
    OmniSpaceStore,
    class_title,
    iso_now,
    parse_iso,
    sensors_that_work,
    utc_now,
)

ASK_AFTER = timedelta(minutes=10)
TIME_TO_ANSWER = timedelta(minutes=5)
STILL_NEWS = timedelta(minutes=15)  # an older reading says nothing about now
BETWEEN_HOURS = timedelta(minutes=15)  # the short break between two hours of the same class
HABIT = 2  # so many times in a row somebody checked in
LOOK_BACK = timedelta(days=30)  # as long as past classes stay at hand (backend/archive.py)
IMPORTANT = 80
EXAM = re.compile(
    r"\b(?:exam\w*|mid[\s-]?(?:terms?|sem\w*|\d+)|mid[\s-](?:i{1,3}|iv)|end[\s-]?sem\w*|vivas?|viva[\s-]voce|finals|tests?|quiz(?:zes)?|assessments?|board\s+meetings?)\b", re.I)


def never_freed(ev: Dict[str, Any]) -> bool:
    return int(ev.get("priority_weight") or 0) >= IMPORTANT or bool(EXAM.search(f"{ev.get('title') or ''} {ev.get('course_or_dept_code') or ''}"))


def protected(room: Dict[str, Any]) -> bool:
    """A lab with chemicals or a server room is not for whoever looks for a free room."""
    return bool(room.get("bms_exclusion_zone")) or room.get("type") in HARD_EXCLUDED_SPACE_TYPES


class LiveRelease:
    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store
        # Set in backend/deps.py: for one institution, who teaches a class (their email addresses)
        self.teachers_of: Callable[[str], Callable[[Dict[str, Any]], List[str]]] = lambda _tenant: booked_by
        self.ask_by_mail: Callable[[str, List[str], str, str], None] = lambda _tenant, _to, _title, _message: None

    # ------------------------------------------------------------------
    # The regular round
    # ------------------------------------------------------------------
    def round(self, tenant_id: str, states: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Ask, and free what can be freed. Returns [{room, event, event_id, action_taken, changed}] for the rooms that look empty."""
        now = utc_now()
        waiting = []
        for space_id, state in states.items():
            building = self.store.buildings.get(self.store.spaces[space_id]["building_id"], {})
            if not state["now"] or building.get("operational_mode") != "ACTIVE_RELEASE":
                continue
            ev = self.store.schedules[state["now"]["event_id"]]
            begun = self.store.in_room_since(ev)
            if state["is_occupied"] or state["live_state"] == "MAINTENANCE_ACTIVE" or now < begun + ASK_AFTER:
                continue
            if not self.store.somebody_came(ev):  # a class that was there keeps its room, whatever a sensor says later
                waiting.append((space_id, ev, begun, state["unused"]))
        if not waiting:
            return []

        asked_now = 0
        found = []
        teachers = self.teachers_of(tenant_id)
        new = [ev for space_id, ev, _, _ in waiting if self.store.asked_about(self.store.space_live_state[space_id]) is not ev]
        history = self._history(tenant_id, new) if new else {}  # looked up once per class: it means reading a month
        for space_id, ev, begun, unused in waiting:
            live = self.store.space_live_state[space_id]
            asked = live["asked"] if self.store.asked_about(live) is ev else None
            sensor = self._sensor_saw_nobody(live, begun)
            first = asked is None
            if asked is None:
                asked = live["asked"] = {
                    "event_id": ev["event_id"], "at": now.isoformat(), "who": teachers(ev), "kept_noted": False,
                    "habit": self._always_checked_in(history.get(_series(ev), []))}
            keep = protected(self.store.spaces[space_id])
            reason = "" if keep or never_freed(ev) else "SENSOR" if sensor else "HABIT" if asked["habit"] else ""
            if first:
                asked_now += bool(asked["who"])
                self._ask(tenant_id, space_id, ev, asked["who"], bool(reason))
            if asked["who"]:
                frees = max(begun + UNUSED_AFTER, parse_iso(asked["at"]) + TIME_TO_ANSWER)
            else:
                frees = begun + UNUSED_AFTER
            asked.update(frees_at=frees.isoformat() if reason else None, look_first=reason != "SENSOR", sensor=live.get("state_source") if sensor else None)
            if now < begun + UNUSED_AFTER:
                continue
            # `unused` also asks whether anything in this building is measured. A habit of checking in answers that.
            if reason and now >= frees:
                self._free(tenant_id, space_id, ev)
                found.append(self._line(space_id, ev, "AUTO_RELEASED: nobody came", changed=True))
            elif not reason and (unused or sensor):
                why = "KEPT_PROTECTED: wet labs, server rooms and other protected rooms are never freed" if keep else "KEPT_EXAM: exams and important bookings are never freed" if never_freed(ev) else "KEPT_UNSURE: no sensor that works is in the room and these classes do not always check in, so please look"
                found.append(self._line(space_id, ev, why, changed=not asked["kept_noted"]))
                asked["kept_noted"] = True
        if asked_now:
            self.store.emit_event(tenant_id, "CLASSES_NOT_CHECKED_IN", {"count": asked_now})
        return found

    def _line(self, space_id: str, ev: Dict[str, Any], action: str, changed: bool) -> Dict[str, Any]:
        return {
            "room": self.store.spaces[space_id]["code"], "event": class_title(ev), "event_id": ev["event_id"], "mode": "ACTIVE_RELEASE",
            "action_taken": action, "changed": changed,
        }

    @staticmethod
    def _sensor_saw_nobody(live: Dict[str, Any], begun: datetime) -> bool:
        """A sensor counts once it has seen people in this room itself: one that is broken always says "nobody". One that is silent now says nothing."""
        source, read_at = live.get("state_source"), live.get("last_telemetry_at")
        if source not in SENSORS or source not in sensors_that_work(live) or live.get("is_occupied") or not read_at:
            return False
        return parse_iso(read_at) >= max(begun + READING_COUNTS_AFTER, utc_now() - STILL_NEWS)

    def _history(self, tenant_id: str, classes: Iterable[Dict[str, Any]]) -> Dict[Any, List[Dict[str, Any]]]:
        """The earlier classes of the same series, newest first, without those that did not take place."""
        wanted, now = {_series(ev) for ev in classes}, utc_now()
        found: Dict[Any, List[Dict[str, Any]]] = {}
        for ev in self.store.classes_between(tenant_id, now - LOOK_BACK, now):
            took_place = ev["status"] == "ACTIVE" or ev["status"] == "RELEASED_EARLY" and ev.get("checked_in_at")
            if took_place and parse_iso(ev["end_time"]) <= now and _series(ev) in wanted:
                found.setdefault(_series(ev), []).insert(0, ev)
        return found

    @staticmethod
    def _always_checked_in(earlier: List[Dict[str, Any]]) -> bool:
        return len(earlier) >= HABIT and all(ev.get("checked_in_at") for ev in earlier[:HABIT])

    def _ask(self, tenant_id: str, space_id: str, ev: Dict[str, Any], who: List[str], would_free: bool) -> None:
        if who:
            code = self.store.spaces[space_id]["code"]
            self.ask_by_mail(tenant_id, who, f"Is your class in {code}?", (
                f"{class_title(ev)} in {code} began {int(ASK_AFTER.total_seconds() // 60)} minutes ago, and nobody has checked in. If you are there, open OmniSpace and "
                "press 'We are here'." + (" Otherwise the room is given to others in a few minutes." if would_free else "")))

    def _free(self, tenant_id: str, space_id: str, ev: Dict[str, Any]) -> None:
        ev.update(status="RELEASED_GHOST", released_at=iso_now())
        self.store.space_live_state[space_id]["state_source"] = "GHOST_AUTO_RELEASE"
        self.store.emit_event(tenant_id, "GHOST_ROOM_RELEASED", {
            "space_id": space_id, "room": self.store.spaces[space_id]["code"], "course": class_title(ev)})

    # ------------------------------------------------------------------
    # "We are here"
    # ------------------------------------------------------------------
    def class_of(self, tenant_id: str, space_id: str) -> Optional[Dict[str, Any]]:
        """The class that should be in this room now, also if the room was freed."""
        now = utc_now()
        on = self.store.classes_by_room(tenant_id, now, now).get(space_id, [])
        freed = self.freed_class(space_id)
        if freed and not on:
            return freed
        mine = next((ev for ev in on if ev["event_id"] == (self.store.space_live_state[space_id].get("asked") or {}).get("event_id")), None)
        return mine or freed or (on[0] if on else None)

    def freed_class(self, space_id: str) -> Optional[Dict[str, Any]]:
        """The class whose room was freed, until it would have ended."""
        ev = self.store.asked_about(self.store.space_live_state.get(space_id, {}))
        return ev if ev and ev["status"] == "RELEASED_GHOST" and parse_iso(ev["end_time"]) > utc_now() else None

    def one_stay(self, ev: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Who checks in, does it once: also for the next hours of the same class in this room, and for the classes that share
        the lecture. Without `ev` itself if it is not on any more.
        """
        now = utc_now()
        here = self.store.classes_by_room(ev["tenant_id"], now, now + timedelta(hours=12)).get(ev["space_id"], [])

        def together(one: Dict[str, Any], other: Dict[str, Any]) -> bool:
            first, second = sorted((one, other), key=lambda e: parse_iso(e["start_time"]))
            pause = parse_iso(second["start_time"]) - parse_iso(first["end_time"])
            return pause < timedelta(0) or pause <= BETWEEN_HOURS and _series(one) == _series(other)

        stay, left = [ev], [other for other in here if other is not ev]
        for one in stay:  # it grows while it is read: the next hour of one group is also the next hour of the others
            stay += [other for other in left if together(one, other)]
            left = [other for other in left if other not in stay]
        return [one for one in stay if one is not ev or ev in here]

    def checked_in(self, ev: Dict[str, Any]) -> datetime:
        """The class is there; returns until when. If the sensor in its room saw nobody, it does not count until it sees people again."""
        live = self.store.space_live_state[ev["space_id"]]
        asked = live.get("asked") or {}
        if self._sensor_saw_nobody(live, self.store.in_room_since(ev)) or (asked.get("event_id") == ev["event_id"] and asked.get("look_first") is False):
            live["sensor_works"] = [w for w in sensors_that_work(live) if w not in (live.get("state_source"), asked.get("sensor"))]
        stay = self.one_stay(ev)
        for one in (ev, *stay):
            one.setdefault("checked_in_at", iso_now())
        return max(parse_iso(one["end_time"]) for one in (ev, *stay))

    def finished(self, ev: Dict[str, Any]) -> None:
        """Whoever finishes early does not come for the next hour either, as far as anybody knows."""
        for one in self.one_stay(ev):
            if parse_iso(one["start_time"]) > utc_now():
                one.pop("checked_in_at", None)

    def give_back(self, tenant_id: str, ev: Dict[str, Any], who: Optional[str] = None, at_door: bool = False) -> None:
        """The class is there after all. Refused when somebody else has the room by now."""
        if ev["status"] != "RELEASED_GHOST":
            return
        space_id, now = ev["space_id"], utc_now()
        room, live = self.store.spaces[space_id], self.store.space_live_state[space_id]
        ends = parse_iso(ev["end_time"])
        taken = self.store.classes_by_room(tenant_id, now, ends)
        closed = self.store.closed_rooms(tenant_id)
        other = next(iter(taken.get(space_id, [])), None)
        holder = live.get("used_by")
        somebody = self.store.people_present(live, now) and live.get("state_source") == "QR_PLAQUE" and (
            holder != who if holder else not at_door)  # people nobody knows do not hold a room, and at the door they have met
        if other or somebody or space_id in closed:
            free = sorted((
                s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id and s["space_id"] not in taken and s["space_id"] not in closed and s["type"] == room["type"]
                and s["capacity"] >= int(ev.get("attendee_count") or 1) and not self.store.people_present(self.store.space_live_state.get(s["space_id"], {}), now)
            ), key=lambda s: (s["building_id"] != room["building_id"], s["capacity"]))[:3]
            raise ConflictError(
                f"{room['code']} was freed, and " + (
                    "is closed for repair now." if space_id in closed else f"{class_title(other)} has it now." if other else "somebody else is using it now.")
                + (f" Free now: {', '.join(s['code'] for s in free)}." if free else ""))
        ev.update(status="ACTIVE", given_back_at=iso_now())


def booked_by(ev: Dict[str, Any]) -> List[str]:
    """Whoever booked it by hand. An imported timetable was made by somebody in the office, who is not in the room."""
    imported = ev.get("sync_source") or str(ev.get("event_id", "")).startswith("ev-csv-")
    return [str(ev["created_by"]).lower()] if ev.get("created_by") and not imported else []


def _series(ev: Dict[str, Any]) -> Any:
    """What belongs together: the weekly classes of a course and group, or what one person books under the same name."""
    course = str(ev.get("course_or_dept_code") or class_title(ev)).lower()
    by = booked_by(ev)
    groups = frozenset(g.strip().lower() for g in str(ev.get("cohort_id") or "").split(","))  # "4B, 4A" is "4A, 4B"
    return ("person", by[0], course) if by else ("course", course, groups)
