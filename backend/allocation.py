"""
Rooms for many classes at once, worked out with constraint programming (Google OR-Tools, CP-SAT).

Somebody gives the classes (course, groups, number of students, days and times, what the room must have). Or they are taken from
the timetable: all of them, or only those whose room is closed, too small or given away twice. The solver looks for the rooms.

What always holds (`_unfit`, `_clashes`): enough seats, everything the class needs is in the room, step-free where that is asked
for, the room is not closed, nobody else is in it, one room for all days of a class. A class without such a room gets none, and
the plan says why: which rooms fall out for which reason, or which classes want the same rooms at the same time. It never makes
one up. What is only better or worse (WISHES) has a weight from 0 to 10 that the institution chooses.

Three steps, and nothing is in the timetable before the last one: somebody works the plan out, asks for approval, and somebody who
may approve does so. Then every rule is checked once more, by `problems()`, which knows nothing of the solver.
"""

from __future__ import annotations

import re
import uuid
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from time import monotonic
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Set, Tuple

from backend import source_reader
from backend.core import (
    EQUIPMENT,
    MAX_CAPACITY,
    ROLE_PERMISSIONS,
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    campus_timezone,
    campus_when,
    class_title,
    equipment_of,
    iso_now,
    parse_iso,
    takes_classes,
    utc_now,
)
from backend.days_off import names_on
from backend.exams import CannotPlan, _key, groups_in, read_count
from backend.solving import solve

MOST_CLASSES, MOST_DAYS, MOST_PLANS, MOST_TIMES, MOST_CHOICES = 600, 200, 40, 20_000, 200_000
SECONDS = 20.0  # for the whole plan: somebody is waiting
SHORT_BREAK = timedelta(minutes=30)  # classes of a group with no more than this between them count as one after the other
UNKNOWN_WALK = 5  # minutes between two buildings when nobody has entered them
WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SHARED = {"", "general", "room", "shared", "sharedpool", "common", "storage", "utility"}  # a room of nobody in particular
WISHES: Dict[str, Tuple[str, int]] = {
    "seats": ("Few empty seats", 5),
    "walking": ("Short ways between two classes of a group", 5),
    "department": ("Rooms of the own department", 4),
    "building": ("The building that was asked for", 6),
    "stay": ("Classes stay in the room they have", 8),
}
COLUMNS = {
    "code": "coursecode subjectcode code course subject",
    "title": "coursename subjectname coursetitle title name",
    "groups": "groups group sections section batches batch classes class cohort semester",
    "department": "department dept branch school",
    "students": "students expectedheadcount headcount noofstudents numberofstudents strength count attendees",
    "days": "days day weekday weekdays",
    "date": "date",
    "start": "starttime start from begins",
    "end": "endtime end to until ends",
    "needs": "needs equipment requirements facilities",
    "building": "building block",
}


class Busy(NamedTuple):
    start: datetime
    end: datetime
    ev: Dict[str, Any]


class Room:
    """What is known about a room, and when it is taken by others than the classes of this plan."""

    def __init__(self, space: Dict[str, Any], classes: List[Dict[str, Any]]) -> None:
        self.id, self.code, self.seats, self.building = space["space_id"], space["code"], int(space["capacity"]), space["building_id"]
        self.space, self.has = space, equipment_of(space)
        self.taken = sorted((Busy(parse_iso(ev["start_time"]), parse_iso(ev["end_time"]), ev) for ev in classes), key=lambda b: b.start)
        self.starts = [b.start for b in self.taken]
        self.latest: List[datetime] = []  # the latest end so far
        for b in self.taken:
            self.latest.append(max(b.end, self.latest[-1]) if self.latest else b.end)

    def clash(self, start: datetime, end: datetime) -> Optional[Dict[str, Any]]:
        n = bisect_left(self.starts, end) - 1
        while n >= 0 and self.latest[n] > start:
            if self.taken[n].end > start:
                return self.taken[n].ev
            n -= 1
        return None


class Time(NamedTuple):
    start: datetime
    end: datetime
    event_id: str  # of the class in the timetable, "" for a new one


class Problem(NamedTuple):
    """Everything the solver needs."""
    classes: List[Dict[str, Any]]
    times: List[List[Time]]
    rooms: Dict[str, Room]
    options: List[List[str]]  # the rooms that can take each class
    unfit: List[Dict[str, List[Tuple[str, str]]]]  # why each other room cannot
    together: Set[FrozenSet[int]]  # classes that are at the same time


def _span(cls: Dict[str, Any]) -> str:
    days = " and ".join((", ".join(WEEK[d] for d in cls["days"][:-1]), WEEK[cls["days"][-1]])) if len(cls["days"]) > 1 else WEEK[cls["days"][0]] if cls["days"] else ""
    return f"{cls['date'] or days} {cls['start']} to {cls['end']}"


def _some(words: Iterable[str], most: int = 4) -> str:
    found = list(dict.fromkeys(words))
    return ", ".join(found[:most]) + (f" and {len(found) - most} more" if len(found) > most else "")


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


class RoomPlanner:
    def __init__(self, store: OmniSpaceStore, walk: Callable[[str, str, str], Optional[int]]) -> None:
        self.store, self.walk = store, walk  # minutes on foot between two buildings
        self.teachers_of: Callable[[str], Callable[[Dict[str, Any]], List[str]]] = lambda _tenant: lambda _ev: []  # who is named for the course of a group. This and the next two are set in backend/deps.py
        self.rolls: Callable[[str], Dict[str, Set[str]]] = lambda _tenant: {}  # the students of each group
        self.members: Callable[[str], List[Dict[str, Any]]] = lambda _tenant: []
        self.seconds = SECONDS

    # ------------------------------------------------------------------
    # Plans
    # ------------------------------------------------------------------
    @staticmethod
    def may_plan(role: str) -> bool:
        return bool(ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"))

    @staticmethod
    def may_approve(role: str) -> bool:
        return bool(ROLE_PERMISSIONS.get(role, {}).get("preempt_events"))

    def _need(self, role: str) -> None:
        if not self.may_plan(role):
            raise PermissionDeniedError("Only the admin and the facility manager can give out rooms.")

    def _need_approver(self, role: str) -> None:
        if not self.may_approve(role):
            raise PermissionDeniedError("Only the admin, or somebody the admin has allowed to, can approve a plan. Ask for approval.")

    def _plan(self, tenant_id: str, plan_id: str) -> Dict[str, Any]:
        return self.store.get_by_tenant(self.store.room_plans, tenant_id, plan_id)

    def plans(self, tenant_id: str, role: str) -> Dict[str, Any]:
        self._need(role)
        self.store._assert_tenant(tenant_id)
        mine = [dict(p) for p in self.store.room_plans.values() if p["tenant_id"] == tenant_id]
        return {
            "plans": sorted(mine, key=lambda p: (p["first_day"], p["name"]), reverse=True), "may_approve": self.may_approve(role),
            "wishes": [{"key": k, "label": label, "weight": weight} for k, (label, weight) in WISHES.items()],
            "equipment": [{"key": k, "label": label} for k, label in EQUIPMENT.items()], "in_trouble": self.in_trouble(tenant_id)}

    def save(self, tenant_id: str, role: str, wanted: Dict[str, Any], email: Optional[str], plan_id: Optional[str] = None) -> Dict[str, Any]:
        self._need(role)
        name = re.sub(r"\s+", " ", str(wanted.get("name") or "")).strip()[:100]
        if not name:
            raise ValueError("Give the plan a name, for example Rooms for the summer term.")
        first, last = self._days(wanted["first_day"], wanted["last_day"])
        weights = self._weights(wanted.get("weights") or {})
        plan = self._open(tenant_id, plan_id) if plan_id else None
        classes = self._classes(tenant_id, wanted.get("classes") or [], {c["class_id"]: c for c in plan["classes"]} if plan else {})
        if plan is None:
            plan = self._new(tenant_id, email)
        plan.update(name=name, first_day=first.isoformat(), last_day=last.isoformat(), weights=weights, classes=classes, status="DRAFT", result=None, remark="")
        return dict(plan)

    def _open(self, tenant_id: str, plan_id: str) -> Dict[str, Any]:
        """A plan that can still be changed."""
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] == "PUBLISHED":
            raise ConflictError("This plan is in the timetable. Take it back first, then change it.")
        if plan["status"] == "WAITING":
            raise ConflictError("This plan is waiting for approval. Take it back first, then change it.")
        return plan

    def _new(self, tenant_id: str, email: Optional[str]) -> Dict[str, Any]:
        if sum(p["tenant_id"] == tenant_id for p in self.store.room_plans.values()) >= MOST_PLANS:
            raise ValueError(f"There can be {MOST_PLANS} plans at most. Delete an old one.")
        plan_id = f"rooms-{uuid.uuid4().hex[:10]}"
        self.store.room_plans[plan_id] = {"plan_id": plan_id, "tenant_id": tenant_id, "made_by": email, "made_at": iso_now()}
        return self.store.room_plans[plan_id]

    def delete(self, tenant_id: str, role: str, plan_id: str) -> Dict[str, Any]:
        self._need(role)
        plan = self._open(tenant_id, plan_id)
        del self.store.room_plans[plan_id]
        return {"deleted": plan["name"]}

    @staticmethod
    def _days(first: str, last: str) -> Tuple[date, date]:
        try:
            begin, end = date.fromisoformat(first), date.fromisoformat(last)
        except ValueError:
            raise ValueError("Give the first and the last day like 2027-01-04.") from None
        if end < begin:
            raise ValueError("The last day is before the first day.")
        if end - begin >= timedelta(days=MOST_DAYS):
            raise ValueError(f"A plan can cover {MOST_DAYS} days at most.")
        return begin, end

    @staticmethod
    def _weights(wanted: Dict[str, Any]) -> Dict[str, int]:
        weights = {k: int(wanted[k]) if wanted.get(k) is not None else weight for k, (_, weight) in WISHES.items()}
        for key, weight in weights.items():
            if not 0 <= weight <= 10:
                raise ValueError(f"{WISHES[key][0]}: how important it is goes from 0 to 10.")
        return weights

    def _sizes(self, tenant_id: str) -> Dict[str, int]:
        return {_key(g["name"]): g["count"] or 0 for g in self.store.student_groups.values() if g["tenant_id"] == tenant_id}

    def _enrolled(self, tenant_id: str, cls: Dict[str, Any], sizes: Dict[str, int]) -> int:
        """How many students the timetable, or else the lists of the groups, give this class at present. 0: they do not say."""
        together: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for event_id in cls["events"]:
            ev = self.store.schedules.get(event_id)
            if ev and ev["tenant_id"] == tenant_id and ev["status"] == "ACTIVE":
                together[ev["start_time"]].append(ev)
        most = max(map(people_in, together.values()), default=0)
        if most:
            return min(MAX_CAPACITY, most)
        known = [sizes.get(_key(g)) or 0 for g in cls["groups"]]
        return min(MAX_CAPACITY, sum(known)) if known and all(known) else 0

    def _grown(self, tenant_id: str, cls: Dict[str, Any], sizes: Dict[str, int]) -> int:
        """The new number of students if it has grown since the class came into the plan, else 0. A smaller number that somebody chose stays."""
        now = self._enrolled(tenant_id, cls, sizes)
        return now if now > max(cls["students"], cls.get("counted", 0)) else 0

    def _with_new_numbers(self, tenant_id: str, classes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sizes = self._sizes(tenant_id)
        grown = [self._grown(tenant_id, c, sizes) for c in classes]
        return [{**c, "students": now, "counted": now} if now else c for c, now in zip(classes, grown, strict=True)]

    def _classes(self, tenant_id: str, wanted: List[Dict[str, Any]], before: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        """`before`: the classes the plan has. When and where a class is that comes from the timetable is only ever read from there."""
        if len(wanted) > MOST_CLASSES:
            raise ValueError(f"One plan can have {MOST_CLASSES} classes at most.")
        sizes = self._sizes(tenant_id)
        found: List[Dict[str, Any]] = []
        used: Set[str] = set()
        for number, cls in enumerate(wanted, 1):
            old = before.get(str(cls.get("class_id") or ""))
            code, title, department = (re.sub(r"\s+", " ", str(cls.get(k) or "")).strip()[:most] for k, most in (("code", 60), ("title", 120), ("department", 80)))
            label = code or title
            if not label:
                raise ValueError(f"Class {number} has no course.")
            groups = groups_in(", ".join(cls["groups"]) if isinstance(cls.get("groups"), list) else cls.get("groups"))
            students = int(cls.get("students") or 0) or (sum(sizes.get(_key(g)) or 0 for g in groups) if groups and all(sizes.get(_key(g)) for g in groups) else 0)
            if not students:
                raise ValueError(f"How many students are in {label}? There is no list of students for its groups, so please enter the number.")
            if not 1 <= students <= MAX_CAPACITY:
                raise ValueError(f"{label}: the number of students is between 1 and {MAX_CAPACITY}.")
            needs = list(dict.fromkeys(str(n) for n in cls.get("needs") or []))
            strange = [n for n in needs if n not in EQUIPMENT]
            if strange:
                raise ValueError(f"{label}: '{strange[0]}' is not on the list of equipment.")
            kind, building, room = (str(cls.get(k) or "") for k in ("kind", "building_id", "room"))
            if building:
                self.store.get_by_tenant(self.store.buildings, tenant_id, building)
            if room:
                self.store.get_by_tenant(self.store.spaces, tenant_id, room)
            if old and old["events"]:
                when = {k: old[k] for k in ("days", "date", "start", "end", "events", "was")}
            else:
                when = {**self._when(label, cls), "events": [], "was": ""}
            class_id = old["class_id"] if old and old["class_id"] not in used else f"c{uuid.uuid4().hex[:8]}"
            used.add(class_id)
            if old and students == old["students"]:  # the page may still show the number from before
                students = self._grown(tenant_id, old, sizes) or students
            found.append({
                "class_id": class_id, "code": label, "title": title, "groups": groups, "department": department, "students": students, "needs": needs, "kind": kind[:40],
                "step_free": bool(cls.get("step_free")), "exam": bool(cls.get("exam")), "building_id": building, "room": room, **when})
            found[-1]["counted"] = self._enrolled(tenant_id, found[-1], sizes)
        return found

    @staticmethod
    def _when(label: str, cls: Dict[str, Any]) -> Dict[str, Any]:
        on = str(cls.get("date") or "").strip()
        days = sorted({int(d) for d in cls.get("days") or []})
        if on:
            try:
                on, days = date.fromisoformat(on).isoformat(), []
            except ValueError:
                raise ValueError(f"{label}: '{on}' is not a day. Write it like 2027-01-04.") from None
        elif not days or not all(0 <= d <= 6 for d in days):
            raise ValueError(f"On which days of the week is {label}? Or give one date.")
        start, end = (str(cls.get(k) or "").strip().zfill(5) for k in ("start", "end"))
        if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in (start, end)) or end <= start:
            raise ValueError(f"{label}: give a start and an end on the same day, for example 09:00 and 10:00.")
        return {"days": days, "date": on, "start": start, "end": end}

    # ------------------------------------------------------------------
    # Classes from a file, and from the timetable
    # ------------------------------------------------------------------
    def read_file(self, tenant_id: str, role: str, file_name: str, data: bytes) -> Dict[str, Any]:
        """The classes in an Excel or CSV file, to look at. Saves nothing."""
        from backend.engines import SanitizedETLWorker as Timetable

        self._need(role)
        self.store._assert_tenant(tenant_id)
        buildings = {_key(b["name"]): b["building_id"] for b in self.store.buildings.values() if b["tenant_id"] == tenant_id}
        equipment = {_key(word): key for key, label in EQUIPMENT.items() for word in (key, label, f"{label}s")}
        classes, left_out = [], []
        for table in source_reader.tables_of_file(file_name, data):
            left = {_key(c): i for i, c in enumerate(table.columns) if c}
            place: Dict[str, int] = {}
            for meaning, names in COLUMNS.items():
                match = next((n for n in names.split() if n in left), None)
                if match:
                    place[meaning] = left.pop(match)
            if not ({"code", "title"} & place.keys() and {"days", "date"} & place.keys() and {"start", "end"} <= place.keys()):
                continue
            for line, row in enumerate(table.rows, table.first_line):
                said = {m: source_reader.text_of(row[i]) if i < len(row) else "" for m, i in place.items()}
                if not any(said.values()):
                    continue
                try:
                    label = said.get("code") or said.get("title")
                    if not label:
                        raise ValueError("It has no course.")
                    students = read_count(said.get("students") or "0")
                    if students is None:  # half understood would be a wrong room
                        raise ValueError(f"The number of students is not clear: {said['students'][:40]}.")
                    needs = [_key(part) for part in re.split(r"[,;+/]", said.get("needs", "")) if _key(part)]
                    unknown = next((n for n in needs if n not in equipment), None)
                    if unknown:
                        raise ValueError(f"'{unknown[:40]}' is not on the list of equipment: {', '.join(EQUIPMENT.values())}.")
                    building = _key(said.get("building"))
                    if building and building not in buildings:
                        raise ValueError(f"There is no building '{said['building'][:60]}'.")
                    on = said.get("date", "")[:10]
                    classes.append({
                        "code": label, "title": said.get("title", ""), "groups": groups_in(said.get("groups")), "department": said.get("department", ""), "students": students,
                        "needs": list(dict.fromkeys(equipment[n] for n in needs)), "building_id": buildings.get(building, ""),
                        **self._when(label, {"date": on, "days": [] if on else Timetable._week_days(said.get("days", "")),
                                             **{k: Timetable._clock(said[k]).strftime("%H:%M") for k in ("start", "end")}})})
                except ValueError as exc:
                    left_out.append({"line": line, "why": str(exc)})
        if len(classes) > MOST_CLASSES:
            raise ValueError(f"There are {len(classes)} classes in this file, and one plan can have {MOST_CLASSES} at most. Nothing was read. Please split the file.")
        if not classes and left_out:
            raise ValueError(f"No classes could be read. Line {left_out[0]['line']}: {left_out[0]['why']}")
        if not classes:
            raise ValueError("No classes were found. The first line needs headings such as Course code, Groups, Students, Day, Start time, End time, Equipment.")
        return {"classes": classes, "left_out": left_out[:100], "left_out_in_all": len(left_out)}

    def in_trouble(self, tenant_id: str, days: int = 30) -> List[Dict[str, Any]]:
        """Coming classes whose room cannot be right: closed, too small, or given to two classes at once."""
        now, found = utc_now(), []
        closed = self.store.closed_rooms(tenant_id)
        for space_id, classes in self.store.classes_by_room(tenant_id, now, now + timedelta(days=days)).items():
            space, last = self.store.spaces[space_id], None
            for ev in classes:
                start, end = parse_iso(ev["start_time"]), parse_iso(ev["end_time"])
                why = ""
                if space_id in closed:
                    why = f"{space['code']} is closed"
                elif (ev.get("attendee_count") or 0) > space["capacity"]:
                    why = f"{space['code']} has {space['capacity']} seats for {ev['attendee_count']} students"
                elif last and parse_iso(last["end_time"]) > start and not _on_purpose(ev, last):
                    why = f"{class_title(last)} is in {space['code']} at the same time"
                if why and start > now:
                    found.append({"event_id": ev["event_id"], "title": class_title(ev), "room": space["code"], "start_time": ev["start_time"], "end_time": ev["end_time"], "why": why,
                                  "exam": bool(ev.get("exam_plan_id"))})
                if last is None or end > parse_iso(last["end_time"]):
                    last = ev
        return sorted(found, key=lambda f: (f["start_time"], f["title"]))

    def from_timetable(self, tenant_id: str, role: str, first_day: str, last_day: str, only_trouble: bool, email: Optional[str]) -> Dict[str, Any]:
        """A new plan with the classes that are in the timetable already, to give them other rooms. Exams stay with their own plan. A class over midnight belongs to the day it begins."""
        self._need(role)
        first, last = self._days(first_day, last_day)
        zone = campus_timezone(self.store._assert_tenant(tenant_id))
        begin, end = datetime.combine(first, time(), zone), datetime.combine(last + timedelta(days=1), time(), zone)
        now = utc_now()
        wanted = {t["event_id"] for t in self.in_trouble(tenant_id, max(1, (last - now.date()).days + 2))} if only_trouble else None
        found: Dict[Tuple[Any, ...], List[Tuple[datetime, datetime, Dict[str, Any]]]] = defaultdict(list)  # entries that sit together, for one day
        for ev in self.store.classes_between(tenant_id, begin, end):
            start, until = parse_iso(ev["start_time"]).astimezone(zone), parse_iso(ev["end_time"]).astimezone(zone)
            if ev["status"] != "ACTIVE" or ev.get("exam_plan_id") or start <= now or start < begin or until - start >= timedelta(days=1) or (wanted is not None and ev["event_id"] not in wanted):
                continue
            found[ev["space_id"], start, until, ev.get("sync_source") or ev["event_id"]].append((start, until, ev))
        series: Dict[Tuple[Any, ...], List[Tuple[datetime, datetime, Dict[str, Any]]]] = defaultdict(list)  # the same on every day
        for (space_id, start, until, _source), some in found.items():
            names = tuple(sorted((class_title(ev), str(ev.get("course_or_dept_code") or ""), str(ev.get("cohort_id") or "")) for _, _, ev in some))
            series[space_id, names, start.time(), until.time()] += some
        if not series:
            raise ValueError("No coming class has a problem with its room in this time." if only_trouble else "There are no coming classes in this time.")
        if len(series) > MOST_CLASSES:
            raise ValueError(f"There are {len(series)} classes in this time, and one plan can have {MOST_CLASSES} at most. Choose fewer days.")
        sizes = self._sizes(tenant_id)
        classes = []
        for (space_id, names, _start, _until), times in series.items():
            space = self.store.spaces[space_id]
            title, code = (" + ".join(dict.fromkeys(name[n] for name in names if name[n])) for n in (0, 1))
            groups = [g for g in groups_in(", ".join(name[2] for name in names)) if g not in ("CSV-IMPORT", "COHORT-GENERAL")]
            single = len({s for s, _, _ in times}) == 1
            classes.append({
                "class_id": f"c{uuid.uuid4().hex[:8]}", "code": str(code or title)[:60], "title": title[:120], "groups": groups, "department": "",
                "students": 0,
                "needs": ["projector"] if space.get("has_projector") else [], "kind": special_kind(space),
                "step_free": False, "exam": False, "building_id": "", "room": "", "days": [] if single else sorted({s.weekday() for s, _, _ in times}),
                "date": times[0][0].date().isoformat() if single else "", "start": f"{times[0][0]:%H:%M}", "end": f"{times[0][1]:%H:%M}",
                "events": [ev["event_id"] for _, _, ev in times], "was": space_id})
            counted = self._enrolled(tenant_id, classes[-1], sizes)
            classes[-1].update(students=counted or min(MAX_CAPACITY, space["capacity"]), counted=counted)
        classes.sort(key=lambda c: (c["code"], c["days"], c["start"]))
        plan = self._new(tenant_id, email)
        plan.update(name="Other rooms for classes with a problem" if only_trouble else f"Rooms from {first.isoformat()}", first_day=first.isoformat(), last_day=last.isoformat(),
                    weights=self._weights({}), classes=classes, status="DRAFT", result=None, remark="")
        return dict(plan)

    # ------------------------------------------------------------------
    # The rules
    # ------------------------------------------------------------------
    @staticmethod
    def _unfit(cls: Dict[str, Any], room: Room) -> List[Tuple[str, str]]:
        """Why this room is wrong for this class at any time: (kind of reason, in words)."""
        space, why = room.space, []
        if cls["kind"]:
            if space["type"] != cls["kind"]:
                why.append(("kind", f"{room.code} is another kind of room"))
        elif not takes_classes(space):
            why.append(("kind", f"{room.code} is not a room for classes"))
        elif special_kind(space) and "workstations" not in cls["needs"]:
            why.append(("kind", f"{room.code} is a lab, and this class does not ask for one"))
        if space["live_state"] == "MAINTENANCE_ACTIVE":
            why.append(("closed", f"{room.code} is closed"))
        if room.seats < cls["students"]:
            why.append(("seats", f"{room.code} has {room.seats} seats for {cls['students']} students"))
        lacking = [EQUIPMENT[n].lower() for n in cls["needs"] if n not in room.has]
        if lacking:
            why.append(("equipment", f"{room.code} has no {' and no '.join(lacking)}"))
        if cls["step_free"] and not space.get("step_free"):
            why.append(("step_free", f"{room.code} is not marked as step-free"))
        if cls["exam"] and not space.get("exam_grade"):
            why.append(("exam", f"{room.code} is not marked for exams"))
        return why

    def _times(self, tenant_id: str, plan: Dict[str, Any], cls: Dict[str, Any]) -> List[Time]:
        """When a class is, as far as it is still to come."""
        org, now = self.store._assert_tenant(tenant_id), utc_now()
        if cls["events"]:
            events = [self.store.schedules.get(e) for e in cls["events"]]
            zone = campus_timezone(org)
            found = [Time(parse_iso(ev["start_time"]), parse_iso(ev["end_time"]), ev["event_id"]) for ev in events if ev and ev["tenant_id"] == tenant_id and ev["status"] == "ACTIVE"
                     and plan["first_day"] <= parse_iso(ev["start_time"]).astimezone(zone).date().isoformat() <= plan["last_day"]]
        else:
            zone, first, last = campus_timezone(org), date.fromisoformat(plan["first_day"]), date.fromisoformat(plan["last_day"])
            days = [date.fromisoformat(cls["date"])] if cls["date"] else [first + timedelta(days=n) for n in range((last - first).days + 1)]
            begins, ends = time.fromisoformat(cls["start"]), time.fromisoformat(cls["end"])
            found = [Time(datetime.combine(d, begins, zone), datetime.combine(d, ends, zone), "") for d in days
                     if first <= d <= last and (cls["date"] or d.weekday() in cls["days"]) and not names_on(org, d)]
        return sorted(t for t in found if t.start > now)

    def _rooms(self, tenant_id: str, times: Iterable[List[Time]]) -> Dict[str, Room]:
        every = [t for some in times for t in some]
        leaving = {t.event_id for t in every if t.event_id}
        taken = self.store.classes_by_room(tenant_id, min(t.start for t in every), max(t.end for t in every)) if every else {}
        return {sp["space_id"]: Room(sp, [ev for ev in taken.get(sp["space_id"], []) if ev["event_id"] not in leaving]) for sp in self.store.get_enriched_spaces(tenant_id)}

    def _why_not(self, tenant_id: str, cls: Dict[str, Any], times: List[Time], room: Room) -> List[Tuple[str, str]]:
        """Every reason against this room, also that somebody else is in it."""
        why = self._unfit(cls, room)
        for t in times:
            ev = room.clash(t.start, t.end)
            if ev:
                why.append(("taken", f"{room.code} is taken by {class_title(ev)}, {campus_when(ev['start_time'], ev['end_time'], self.store.organizations[tenant_id])}"))
                break
        return why

    def _problem(self, tenant_id: str, plan: Dict[str, Any]) -> Problem:
        classes = plan["classes"]
        times = [self._times(tenant_id, plan, c) for c in classes]
        for cls, some in zip(classes, times, strict=True):
            if not some:
                raise CannotPlan(f"{cls['code']} ({_span(cls)}) is on no day of this plan that is still to come: its days are over, days without classes, or not between the first and the last day.")
        if sum(map(len, times)) > MOST_TIMES:
            raise ValueError(f"These classes would be held {sum(map(len, times))} times in all, and {MOST_TIMES} is the most for one plan. Choose fewer days, or split the plan.")
        rooms = self._rooms(tenant_id, times)
        options: List[List[str]] = []
        unfit: List[Dict[str, List[Tuple[str, str]]]] = []
        for cls, some in zip(classes, times, strict=True):
            why = {r: self._why_not(tenant_id, cls, some, room) for r, room in rooms.items() if not cls["room"] or r == cls["room"]}
            options.append([r for r, reasons in why.items() if not reasons])
            unfit.append({r: reasons for r, reasons in why.items() if reasons})
        if sum(map(len, options)) > MOST_CHOICES:
            raise ValueError("There are too many classes and rooms for one plan. Split it, for example by building or by department.")
        return Problem(classes, times, rooms, options, unfit, self._together(times))

    @staticmethod
    def _together(times: List[List[Time]]) -> Set[FrozenSet[int]]:
        """Which classes are going on at the same moment. It is enough to look at the moments when one begins."""
        found: Set[FrozenSet[int]] = set()
        going: List[Tuple[datetime, int]] = []
        for t, c in sorted((t, c) for c, some in enumerate(times) for t in some):
            going = [(end, other) for end, other in going if end > t.start] + [(t.end, c)]
            those = frozenset(other for _, other in going)
            if len(those) > 1:
                found.add(those)
        return found

    # ------------------------------------------------------------------
    # Working it out
    # ------------------------------------------------------------------
    def solve(self, tenant_id: str, role: str, plan_id: str) -> Dict[str, Any]:
        self._need(role)
        plan = self._open(tenant_id, plan_id)
        if not plan["classes"]:
            raise ValueError("Add the classes first.")
        give_up_at = monotonic() + self.seconds
        numbers = {c["class_id"]: c["students"] for c in plan["classes"]}
        plan["classes"] = self._with_new_numbers(tenant_id, plan["classes"])
        more = [f"{c['code']} {c['students']} instead of {numbers[c['class_id']]}" for c in plan["classes"] if c["students"] != numbers[c["class_id"]]]
        p = self._problem(tenant_id, plan)
        before = {c["class_id"]: c["space_id"] for c in (plan.get("result") or {}).get("classes", [])}
        chosen, proven, best = self._choose(tenant_id, plan, p, before, give_up_at)
        result = self._result(tenant_id, plan, p, chosen, proven, best, before, give_up_at)
        if more:
            result["notes"].insert(0, f"More students than before: {_some(more, 6)}.")
        wrong = self.problems(tenant_id, {**plan, "result": result})
        if wrong:  # would be a mistake in this file. Better no plan than a wrong one
            raise RuntimeError(f"The plan breaks a rule: {wrong[0]}")
        plan.update(status="PLANNED", result=result, remark="")
        return dict(plan)

    def choose_room(self, tenant_id: str, role: str, plan_id: str, class_id: str, space_id: str) -> Dict[str, Any]:
        """Somebody chooses the room of one class themselves, or with "" leaves it to the solver again. The others stay where they are if they can."""
        self._need(role)
        plan = self._open(tenant_id, plan_id)
        cls = next((c for c in plan["classes"] if c["class_id"] == class_id), None)
        if cls is None:
            raise ValueError("This class is not in the plan any more.")
        if space_id:
            room = next((r for r in self.rooms_for(tenant_id, role, plan_id, class_id)["rooms"] if r["space_id"] == space_id), None)
            if room is None:
                raise ValueError("That room does not exist.")
            if room["why_not"]:
                raise ConflictError(f"{'. '.join(room['why_not'])}.")
        plan["classes"] = [{**c, "room": space_id} if c is cls else c for c in plan["classes"]]
        return self.solve(tenant_id, role, plan_id)

    def rooms_for(self, tenant_id: str, role: str, plan_id: str, class_id: str) -> Dict[str, Any]:
        """Every room for one class: free or not at its times, and why not. `used_by`: the class of this plan that would have to move."""
        self._need(role)
        plan = self._plan(tenant_id, plan_id)
        cls = next((c for c in plan["classes"] if c["class_id"] == class_id), None)
        if cls is None:
            raise ValueError("This class is not in the plan any more.")
        cls = self._with_new_numbers(tenant_id, [cls])[0]
        times = {c["class_id"]: self._times(tenant_id, plan, c) for c in plan["classes"]}
        rooms, mine = self._rooms(tenant_id, times.values()), times[class_id]
        used: Dict[str, List[str]] = defaultdict(list)
        for other in (plan.get("result") or {}).get("classes", []):
            if other["class_id"] != class_id and _meet(mine, times.get(other["class_id"], [])):
                used[other["space_id"]].append(other["code"])
        found = [{
            "space_id": r, "code": room.code, "seats": room.seats, "building": room.space.get("building_name", ""),
            "why_not": [text for _, text in self._why_not(tenant_id, cls, mine, room)], "used_by": used.get(r, [])} for r, room in rooms.items()]
        return {"rooms": sorted(found, key=lambda r: (len(r["why_not"]), bool(r["used_by"]), abs(r["seats"] - cls["students"]), r["code"]))}

    def _cost(self, plan: Dict[str, Any], cls: Dict[str, Any], room: Room, before: str) -> int:
        """How far this room is from what is wished for, apart from the ways. Each wish from 0 to 10, times its weight."""
        weights = plan["weights"]
        own, theirs = _key(cls["department"]), _key(room.space.get("department"))
        return (
            weights["seats"] * round(10 * (room.seats - cls["students"]) / room.seats)
            + weights["department"] * (0 if not own or own == theirs else 3 if theirs in SHARED else 10)
            + weights["building"] * (10 if cls["building_id"] not in ("", room.building) else 0)
            + weights["stay"] * (10 if (before or cls["was"]) not in ("", room.id) else 0))

    def _minutes(self, tenant_id: str, a: str, b: str) -> int:
        if a == b:
            return 0
        known = self.walk(tenant_id, a, b)
        return UNKNOWN_WALK if known is None else known

    @staticmethod
    def _followers(p: Problem) -> Dict[Tuple[int, int], timedelta]:
        """Two classes of the same group with a short break in between, and the shortest break."""
        by_group: Dict[str, List[Tuple[Time, int]]] = defaultdict(list)
        for c, cls in enumerate(p.classes):
            for group in {_key(g) for g in cls["groups"]}:
                by_group[group] += [(t, c) for t in p.times[c]]
        found: Dict[Tuple[int, int], timedelta] = {}
        for some in by_group.values():
            some.sort()
            for (a, first), (b, second) in zip(some, some[1:], strict=False):
                pause = b.start - a.end
                if first != second and timedelta(0) <= pause <= SHORT_BREAK:
                    pair = (min(first, second), max(first, second))
                    found[pair] = min(pause, found.get(pair, pause))
        return found

    def _choose(
        self, tenant_id: str, plan: Dict[str, Any], p: Problem, before: Dict[str, str], give_up_at: float,
    ) -> Tuple[Dict[int, str], bool, bool]:
        """A room for as many classes as possible, then the best ones. Also: is it proven that no more fit, and that it is the best."""
        from ortools.sat.python import cp_model  # takes a second to load, and most workers never need it

        model, x = self._model(p, range(len(p.classes)))
        missing = {c: model.new_bool_var(f"missing{c}") for c in range(len(p.classes))}
        for c in missing:
            model.add_exactly_one([missing[c], *(x[c, r] for r in p.options[c])])
        left = sum((MAX_CAPACITY * len(p.classes) + p.classes[c]["students"]) * var for c, var in missing.items())  # few classes, and rather a small one
        model.minimize(left)
        solver = solve(model, max(1.0, (give_up_at - monotonic()) * 0.4), tenant_id)
        status = solver.status
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise CannotPlan("No plan was found in time. Split the classes into two plans.")
        proven = status == cp_model.OPTIMAL
        chosen = {c: r for (c, r), var in x.items() if solver.value(var)}
        model.add(left <= round(solver.objective_value))

        cost = [self._cost(plan, p.classes[c], p.rooms[r], before.get(p.classes[c]["class_id"], "")) * var for (c, r), var in x.items()]
        weight = plan["weights"]["walking"]
        for (a, b) in self._followers(p) if weight else ():
            in_a, in_b = ({h: [x[c, r] for r in p.options[c] if p.rooms[r].building == h] for h in {p.rooms[r].building for r in p.options[c]}} for c in (a, b))
            minutes = {(h, k): min(20, self._minutes(tenant_id, h, k)) for h in in_a for k in in_b}
            longest = max(minutes.values(), default=0)
            if longest:
                way = model.new_int_var(0, longest, f"way{a}_{b}")
                for h, here in in_a.items():
                    model.add(way >= sum(minutes[h, k] * sum(there) for k, there in in_b.items()) - longest * (1 - sum(here)))
                cost.append(weight * way)
        model.minimize(sum(cost))
        for (c, r), var in x.items():
            model.add_hint(var, chosen.get(c) == r)
        for c, var in missing.items():
            model.add_hint(var, c not in chosen)
        solver = solve(model, max(1.0, (give_up_at - monotonic()) * 0.6), tenant_id)
        status = solver.status
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            chosen = {c: r for (c, r), var in x.items() if solver.value(var)}
        return chosen, proven, proven and status == cp_model.OPTIMAL

    @staticmethod
    def _model(p: Problem, some: Iterable[int]) -> Tuple[Any, Dict[Tuple[int, str], Any]]:
        """The rule that two classes at the same time are not in the same room, for the classes in `some`."""
        from ortools.sat.python import cp_model

        model, those = cp_model.CpModel(), set(some)
        x = {(c, r): model.new_bool_var(f"x{c}_{r}") for c in sorted(those) for r in p.options[c]}
        for group in {frozenset(g & those) for g in p.together}:
            by_room: Dict[str, List[Any]] = defaultdict(list)
            for c in sorted(group):
                for r in p.options[c]:
                    by_room[r].append(x[c, r])
            for want in by_room.values():
                if len(want) > 1:
                    model.add_at_most_one(want)
        return model, x

    # ------------------------------------------------------------------
    # Saying why
    # ------------------------------------------------------------------
    def _result(
        self, tenant_id: str, plan: Dict[str, Any], p: Problem, chosen: Dict[int, str], proven: bool, best: bool, before: Dict[str, str], give_up_at: float,
    ) -> Dict[str, Any]:
        near: Dict[int, Set[int]] = defaultdict(set)
        for group in p.together:
            for c in group:
                near[c] |= group - {c}
        in_use = {c: {chosen[o] for o in near[c] if o in chosen} for c in range(len(p.classes))}
        classes, without, moved = [], [], []
        for c, cls in enumerate(p.classes):
            about = {"class_id": cls["class_id"], "code": cls["code"], "title": cls["title"], "groups": cls["groups"], "students": cls["students"], "when": _span(cls), "times": _days(p.times[c])}
            if c not in chosen:
                without.append({**about, **self._why_none(tenant_id, p, c, chosen, near, in_use, proven, give_up_at)})
                continue
            room = p.rooms[chosen[c]]
            others = sorted((r for r in p.options[c] if r != room.id and r not in in_use[c]), key=lambda r: (self._cost(plan, cls, p.rooms[r], room.id), p.rooms[r].code))
            was = before.get(cls["class_id"]) or cls["was"]
            if before.get(cls["class_id"], room.id) != room.id:
                moved.append(f"{cls['code']} from {p.rooms[was].code if was in p.rooms else 'its room'} to {room.code}")
            classes.append({
                **about, "seen": {t.event_id: self._seen(t.event_id) for t in p.times[c] if t.event_id}, "space_id": room.id, "room": room.code, "building": room.space.get("building_name", ""), "seats": room.seats,
                "was": self.store.spaces[cls["was"]]["code"] if cls["was"] in self.store.spaces else "", "by_hand": bool(cls["room"]),
                "because": self._because(p, c, room, in_use[c]),
                "alternatives": [{"space_id": r, "room": p.rooms[r].code, "seats": p.rooms[r].seats, "building": p.rooms[r].space.get("building_name", "")} for r in others[:5]]})
        notes = self._notes(tenant_id, p, chosen)
        if moved:
            notes.insert(0, f"Other rooms than before: {_some(moved, 6)}.")
        return {
            "revision": uuid.uuid4().hex[:12], "planned_at": iso_now(), "proven": proven, "best_possible": best, "classes": classes, "without_room": without, "notes": notes,
            "figures": self._figures(p, chosen)}

    @staticmethod
    def _because(p: Problem, c: int, room: Room, in_use: Set[str]) -> List[str]:
        """What speaks for this room. Only things that can be looked up."""
        cls, said = p.classes[c], []
        if cls["room"]:
            said.append("Chosen by hand.")
        said.append(f"{room.seats} seats for {_n(cls['students'], 'student')}.")
        if cls["needs"]:
            said.append(f"Has what is needed: {', '.join(EQUIPMENT[n].lower() for n in cls['needs'])}.")
        if cls["step_free"]:
            said.append("It is step-free.")
        if cls["building_id"]:
            said.append("In the building that was asked for." if cls["building_id"] == room.building else "Not in the building that was asked for.")
        if _key(cls["department"]) and _key(cls["department"]) == _key(room.space.get("department")):
            said.append(f"It belongs to {room.space['department']}.")
        if cls["was"]:
            said.append("It stays where it is." if cls["was"] == room.id else "The room it had does not do." if cls["was"] in p.unfit[c] else "It leaves its room, which would do too.")
        if not cls["room"]:
            taken = [r for r, why in p.unfit[c].items() if p.rooms[r].seats < room.seats and {kind for kind, _ in why} == {"taken"}]
            smaller = [r for r in p.options[c] if p.rooms[r].seats < room.seats]
            free = [p.rooms[r].code for r in smaller if r not in in_use]
            if free:
                said.append(f"{_some(free, 2)} is smaller and free too, but this one fits the wishes better." if len(free) == 1 else f"{_some(free, 2)} are smaller and free too, but this one fits the wishes better.")
            elif taken or smaller:
                said.append(f"No smaller room that would do is free then: {_some(p.rooms[r].code for r in [*taken, *smaller])}.")
        return said

    def _why_none(
        self, tenant_id: str, p: Problem, c: int, chosen: Dict[int, str], near: Dict[int, Set[int]], in_use: Dict[int, Set[str]], proven: bool, give_up_at: float,
    ) -> Dict[str, Any]:
        """Which rules are in each other's way, and what would help."""
        cls, helps = p.classes[c], []
        if p.options[c]:
            if proven:
                rivals = self._rivals(p, c, chosen, near, max(monotonic() + 1, min(give_up_at, monotonic() + 3)))
            else:
                rivals = set()
            if rivals:
                rooms = {r for o in rivals for r in p.options[o]}
                why = (f"{_some(p.classes[o]['code'] for o in sorted(rivals))} overlap in time, and only {_some((p.rooms[r].code for r in sorted(rooms, key=lambda r: p.rooms[r].code)), 6)} "
                       f"can take any of them. There is no way to give each of them a room.")
            else:
                why = "The rooms that would do are taken by other classes of this plan. " + ("There is no way to give all of them a room." if proven else "No better way was found in the time there was, but there may be one.")
            helps.append("Put one of these classes at another time, or open another room that fits.")
        elif cls["room"]:
            why = f"Chosen by hand, but {'; '.join(text for _, text in p.unfit[c][cls['room']])}."
            helps.append("Leave the choice of the room open.")
        else:
            count = Counter(why[0][0] for why in p.unfit[c].values())
            words = {
                "seats": f"too few seats for {cls['students']}", "equipment": f"without {' or '.join(EQUIPMENT[n].lower() for n in cls['needs'])}", "closed": "closed", "taken": "taken at that time",
                "step_free": "not marked as step-free", "exam": "not marked for exams", "kind": "not for this kind of class"}
            why = f"No room can take it. Of {_n(len(p.rooms), 'room')}: {', '.join(f'{n} {words[kind]}' for kind, n in count.most_common())}."
            only: Dict[str, List[Tuple[Room, str]]] = defaultdict(list)  # rooms with a single thing against them
            for r, reasons in p.unfit[c].items():
                if len(reasons) == 1:
                    only[reasons[0][0]].append((p.rooms[r], reasons[0][1]))
            if only["taken"]:
                helps.append(f"It would fit if this were not so: {_some((text for _, text in only['taken']), 2)}.")
            if only["seats"]:
                helps.append(f"With at most {max(room.seats for room, _ in only['seats'])} students it would fit into {max(only['seats'], key=lambda x: x[0].seats)[0].code}.")
            for kind in ("equipment", "step_free", "exam", "closed"):
                if only[kind]:
                    helps.append(f"Only one thing is in the way here: {_some((text for _, text in only[kind]), 2)}.")
        return {"why": why, "helps": helps, "other_times": [] if cls["events"] or cls["room"] else self._other_times(tenant_id, p, c, chosen)}

    @staticmethod
    def _rivals(p: Problem, c: int, chosen: Dict[int, str], near: Dict[int, Set[int]], give_up_at: float) -> Set[int]:
        """
        A small set of classes, `c` among them, that cannot all have a room. The classes with a room together with `c` are such a set,
        otherwise the plan would have one for `c` too. From there every class is left out that is not needed for it. Empty if there was no time.
        """
        def fits(some: Set[int]) -> bool:
            from ortools.sat.python import cp_model

            model, x = RoomPlanner._model(p, some)
            for o in some:
                model.add_exactly_one([x[o, r] for r in p.options[o]])
            return bool(solve(model, 1.0).status != cp_model.INFEASIBLE)

        those = {c}
        while fits(those):  # the classes around it first: mostly that is enough
            wider = those | {o for one in those for o in near[one] if o in chosen}
            if wider == those or monotonic() > give_up_at:
                return set()
            those = wider
        for o in sorted(those - {c}, key=lambda o: (o in near[c], o)):
            if monotonic() > give_up_at:
                break
            if not fits(those - {o}):
                those = those - {o}
        return those

    def _other_times(self, tenant_id: str, p: Problem, c: int, chosen: Dict[int, str]) -> List[Dict[str, str]]:
        """The same days at another hour, with a room that is free then and none of its groups in another class."""
        cls, org = p.classes[c], self.store.organizations[tenant_id]
        zone, groups = campus_timezone(org), {_key(g) for g in cls["groups"]}
        fitting = [room for r, room in sorted(p.rooms.items(), key=lambda x: (x[1].seats, x[1].code)) if not self._unfit(cls, room)]
        first, last = p.times[c][0], p.times[c][-1]
        same_group = [Time(parse_iso(ev["start_time"]), parse_iso(ev["end_time"]), "") for ev in self.store.classes_between(tenant_id, first.start - timedelta(days=1), last.end + timedelta(days=1))
                      if ev["status"] == "ACTIVE" and groups & {_key(g) for g in groups_in(ev.get("cohort_id"))}] if groups else []
        same_group += [t for o, other in enumerate(p.classes) if o != c and groups & {_key(g) for g in other["groups"]} for t in p.times[o]]
        same_group.sort()
        in_room: Dict[str, List[Time]] = defaultdict(list)
        for o, r in chosen.items():
            in_room[r] += p.times[o]
        for some in in_room.values():
            some.sort()
        length = first.end - first.start
        start = datetime.combine(date(2000, 1, 1), time(8, int(cls["start"][3:])))
        found: List[Dict[str, str]] = []
        while start.hour < 18 and len(found) < 3 and fitting:
            clock = start.time()
            start += timedelta(hours=1)
            if f"{clock:%H:%M}" == cls["start"]:
                continue
            times = [Time(at, at + length, "") for at in (datetime.combine(t.start.astimezone(zone).date(), clock, zone) for t in p.times[c])]
            if times[0].start <= utc_now() or _meet(times, same_group):
                continue
            room = next((room for room in fitting if not _meet(times, in_room[room.id]) and not any(room.clash(t.start, t.end) for t in times)), None)
            if room:
                found.append({"start": f"{clock:%H:%M}", "end": f"{(datetime.combine(date(2000, 1, 1), clock) + length):%H:%M}", "room": room.code})
        return found

    def _notes(self, tenant_id: str, p: Problem, chosen: Dict[int, str]) -> List[str]:
        """What the person should know before it goes on: things that other rooms cannot put right."""
        notes = []
        groups = [{_key(g): g for g in cls["groups"]} for cls in p.classes]
        twice = {f"{groups[a][g]} has {p.classes[a]['code']} and {p.classes[b]['code']}" for some in p.together for a in some for b in some if a < b for g in groups[a].keys() & groups[b].keys()}
        if twice:
            notes.append(f"Two classes of a group at the same time: {_some(sorted(twice), 5)}. Other rooms do not help here, one of them needs another time.")
        mine = {t.event_id for some in p.times for t in some if t.event_id}
        every = [t for some in p.times for t in some]
        in_way: Set[str] = set()
        known: Dict[str, List[Tuple[Time, str]]] = defaultdict(list)
        for ev in self.store.classes_between(tenant_id, min(t.start for t in every), max(t.end for t in every)):
            if ev["status"] == "ACTIVE" and ev["event_id"] not in mine:
                for g in groups_in(ev.get("cohort_id")):
                    known[_key(g)].append((Time(parse_iso(ev["start_time"]), parse_iso(ev["end_time"]), ""), class_title(ev)))
        for c, cls in enumerate(p.classes):
            for g, name in groups[c].items():
                in_way |= {f"{name} has {title} at the time of {cls['code']}" for t, title in known.get(g, ()) if _meet(p.times[c], [t])}
        if in_way:
            notes.append(f"Already in the timetable: {_some(sorted(in_way), 5)}.")
        notes += self._people_twice(tenant_id, p, mine)
        far, unknown = [], False
        for (a, b), pause in self._followers(p).items():
            if a in chosen and b in chosen:
                h, k = p.rooms[chosen[a]], p.rooms[chosen[b]]
                unknown |= h.building != k.building and self.walk(tenant_id, h.building, k.building) is None
                minutes = self._minutes(tenant_id, h.building, k.building)
                if timedelta(minutes=minutes) > pause:
                    far.append(f"{p.classes[a]['code']} in {h.code} and {p.classes[b]['code']} in {k.code}, about {minutes} minutes on foot with {int(pause.total_seconds() // 60)} in between")
        if far:
            notes.append(f"Little time for the way: {_some(far, 4)}.")
        if unknown:
            notes.append(f"For some buildings nobody has entered how long the way is, so {UNKNOWN_WALK} minutes were counted.")
        return notes

    def _people_twice(self, tenant_id: str, p: Problem, mine: Set[str]) -> List[str]:
        """
        Teachers with two classes at once, and students who are in the groups of two. Whoever plans rooms may not see the lists of students,
        so a note says how many they are and never who.
        """
        teachers_of, rolls = self.teachers_of(tenant_id), self.rolls(tenant_id)
        names = {str(m["email"]).lower(): str(m.get("display_name") or m["email"]) for m in self.members(tenant_id)}

        def about(ev: Dict[str, Any]) -> Tuple[Set[str], Set[str]]:
            return {str(who).lower() for who in teachers_of(ev)}, {_key(g) for g in groups_in(ev.get("cohort_id"))}

        def shared(one: Set[str], other: Set[str]) -> int:  # a group that has both is said already
            return 0 if one & other else len(set().union(*(rolls.get(g, set()) for g in one)) & set().union(*(rolls.get(g, set()) for g in other)))

        people = [about({"cohort_id": ", ".join(cls["groups"]), "course_or_dept_code": cls["code"], "title": cls["title"]}) for cls in p.classes]
        teaching, sitting = set(), set()
        for a, b in {(a, b) for some in p.together for a in some for b in some if a < b}:
            pair = " and ".join(sorted((p.classes[a]["code"], p.classes[b]["code"])))
            teaching |= {f"{names.get(who, who)} has {pair}" for who in people[a][0] & people[b][0]}
            both = shared(people[a][1], people[b][1])
            if both:
                sitting.add(f"{_n(both, 'student')} of both {pair}")
        entries = [t for some in p.times for t in some]
        by_teacher: Dict[str, List[Tuple[Time, str]]] = defaultdict(list)
        by_group: Dict[str, List[Tuple[Time, str]]] = defaultdict(list)
        for ev in self.store.classes_between(tenant_id, min(t.start for t in entries), max(t.end for t in entries)):
            if ev["status"] == "ACTIVE" and ev["event_id"] not in mine:
                teachers, groups = about(ev)
                here = (Time(parse_iso(ev["start_time"]), parse_iso(ev["end_time"]), ""), class_title(ev))
                for who in teachers:
                    by_teacher[who].append(here)
                for g in groups:
                    by_group[g].append(here)
        for c, cls in enumerate(p.classes):
            teachers, groups = people[c]
            teaching |= {f"{names.get(who, who)} has {title} at the time of {cls['code']}" for who in teachers for t, title in by_teacher.get(who, ()) if _meet(p.times[c], [t])}
            for g in by_group.keys() - groups if rolls else ():
                both = shared(groups, {g})
                if both:
                    sitting |= {f"{_n(both, 'student')} of {cls['code']} {'has' if both == 1 else 'have'} {title} then" for t, title in by_group[g] if _meet(p.times[c], [t])}
        notes = []
        if teaching:
            notes.append(f"A teacher in two classes at the same time: {_some(sorted(teaching), 5)}. One of them needs another time or another teacher.")
        if sitting:
            notes.append(f"Students in two classes at the same time: {_some(sorted(sitting), 5)}. One of them needs another time.")
        return notes

    @staticmethod
    def _figures(p: Problem, chosen: Dict[int, str]) -> Dict[str, Any]:
        """How well the rooms are used by this plan."""
        hours: Dict[str, float] = defaultdict(float)
        seats = students = 0.0
        by_room: Dict[str, List[float]] = defaultdict(lambda: [0.0, 0.0])
        for c, r in chosen.items():
            for start, end in {(t.start, t.end) for t in p.times[c]}:
                length = (end - start).total_seconds() / 3600
                hours[r] += length
                seats += length * p.rooms[r].seats
                students += length * p.classes[c]["students"]
                by_room[r][0] += length * p.rooms[r].seats
                by_room[r][1] += length * p.classes[c]["students"]
        return {
            "rooms_used": len(hours), "hours": round(sum(hours.values()), 1), "seats_used_percent": round(100 * students / seats) if seats else 0,
            "by_room": [{"room": p.rooms[r].code, "seats": p.rooms[r].seats, "hours": round(h, 1), "seats_used_percent": round(100 * by_room[r][1] / by_room[r][0])}
                        for r, h in sorted(hours.items(), key=lambda x: p.rooms[x[0]].code)]}

    # ------------------------------------------------------------------
    # Checking, approving, taking back
    # ------------------------------------------------------------------
    def problems(self, tenant_id: str, plan: Dict[str, Any]) -> List[str]:
        """Every rule once more, against the timetable and the rooms as they are now. It looks only at the finished plan."""
        spaces = {sp["space_id"]: sp for sp in self.store.get_enriched_spaces(tenant_id)}
        wanted = {c["class_id"]: c for c in plan["classes"]}
        found: List[str] = []
        planned: Dict[str, List[Tuple[Time, Dict[str, Any]]]] = defaultdict(list)
        leaving: Set[str] = set()
        sizes = self._sizes(tenant_id)
        for done in plan["result"]["classes"]:
            cls = wanted.pop(done["class_id"])
            grown = self._grown(tenant_id, cls, sizes)
            if grown:
                found.append(f"{cls['code']} has {grown} students now, not {cls['students']}")
            times = self._times(tenant_id, plan, cls)
            for t in times:
                then = done.get("seen", {}).get(t.event_id)
                now = self._seen(t.event_id) if t.event_id else None
                if then and now and now != then and now != [done["space_id"], *then[1:]]:  # not over what somebody has decided since
                    found.append(f"{cls['code']} was moved to {spaces[now[0]]['code'] if now[0] in spaces else 'another room'}, {campus_when(now[1], now[2], self.store.organizations[tenant_id])}")
                    break
            if _days(times) != done["times"]:
                found.append(f"{cls['code']} is on {_n(_days(times), 'day')} now, not on {done['times']}")
            if not times:
                continue
            space = spaces.get(done["space_id"])
            if space is None:
                found.append(f"{done['room']} is gone")
                continue
            if cls["room"] and cls["room"] != done["space_id"]:
                found.append(f"{cls['code']} is not in the room that was chosen by hand")
            found += [f"{cls['code']}: {text}" for _, text in self._unfit(cls, Room(space, []))]
            leaving |= {t.event_id for t in times if t.event_id}
            planned[done["space_id"]] += [(t, cls) for t in times]
        for missing in plan["result"]["without_room"]:  # it is still to get another room, so it is not in the way of the others. Nothing is approved before it has one
            leaving.update((wanted.pop(missing["class_id"], None) or {}).get("events", ()))
        found += [f"{cls['code']} was left out" for cls in wanted.values()]
        for space_id, some in planned.items():
            some.sort(key=lambda x: x[0])
            code, last = spaces[space_id]["code"], some[0]
            for t, cls in some:
                if t.start < last[0].end and cls is not last[1]:
                    found.append(f"{code} would have {last[1]['code']} and {cls['code']} at the same time")
                last = (t, cls) if t.end > last[0].end else last
            for ev in self.store.classes_by_room(tenant_id, some[0][0].start, last[0].end).get(space_id, []):
                start, end = parse_iso(ev["start_time"]), parse_iso(ev["end_time"])
                if ev["event_id"] not in leaving and any(t.start < end and start < t.end for t, _ in some):
                    found.append(f"{code} is taken by {class_title(ev)}, {campus_when(ev['start_time'], ev['end_time'], self.store.organizations[tenant_id])}")
        return list(dict.fromkeys(found))

    def _seen(self, event_id: str) -> List[str]:
        """Where and when a class of the timetable is at present."""
        ev = self.store.schedules[event_id]
        return [ev["space_id"], ev["start_time"], ev["end_time"]]

    def _looked_at(self, plan: Dict[str, Any], revision: str) -> None:
        if not plan.get("result"):
            raise ConflictError("Work the plan out first.")
        if revision != plan["result"]["revision"]:
            raise ConflictError("Somebody has worked this plan out again since you opened it. Look at the new one first.")

    def _is_whole(self, tenant_id: str, plan: Dict[str, Any]) -> None:
        without = plan["result"]["without_room"]
        if without:
            raise ConflictError(f"{_some(c['code'] for c in without)} {'have' if len(without) > 1 else 'has'} no room. Change what is in the way, or take {'them' if len(without) > 1 else 'it'} out of the plan.")
        wrong = self.problems(tenant_id, plan)
        if wrong:
            raise ConflictError(f"Something has changed since this was planned: {'; '.join(wrong[:4])}{f'; and {len(wrong) - 4} more' if len(wrong) > 4 else ''}. Work it out again.")

    def ask_approval(self, tenant_id: str, role: str, plan_id: str, email: Optional[str], revision: str) -> Dict[str, Any]:
        self._need(role)
        plan = self._open(tenant_id, plan_id)
        self._looked_at(plan, revision)
        self._is_whole(tenant_id, plan)
        plan.update(status="WAITING", asked_by=email, asked_at=iso_now(), remark="")
        self.store.emit_event(tenant_id, "ROOM_PLAN_WAITING", {"name": plan["name"], "classes": len(plan["classes"])})
        return dict(plan)

    def send_back(self, tenant_id: str, role: str, plan_id: str, remark: str) -> Dict[str, Any]:
        """The approver wants something changed, or the planner does not want it approved yet."""
        self._need(role)
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] != "WAITING":
            raise ConflictError("This plan is not waiting for approval.")
        plan.update(status="PLANNED", remark=re.sub(r"\s+", " ", remark).strip()[:300])
        self.store.emit_event(tenant_id, "ROOM_PLAN_SENT_BACK", {"name": plan["name"]})
        return dict(plan)

    def approve(self, tenant_id: str, role: str, plan_id: str, email: Optional[str], revision: str) -> Dict[str, Any]:
        """Puts the plan into the timetable, all of it or nothing."""
        self._need_approver(role)
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] == "PUBLISHED":
            raise ConflictError("This plan is in the timetable already.")
        self._looked_at(plan, revision)
        self._is_whole(tenant_id, plan)
        wanted, made, moved = {c["class_id"]: c for c in plan["classes"]}, 0, 0
        done, moves = [], []
        for one in plan["result"]["classes"]:
            cls, events = wanted[one["class_id"]], []
            for t in self._times(tenant_id, plan, cls):
                if t.event_id:
                    ev = self.store.schedules[t.event_id]
                    if ev["space_id"] != one["space_id"]:
                        moves.append((ev, one["space_id"]))
                        events.append({"event_id": t.event_id, "from": ev["space_id"]})
                    continue
                event_id = f"ev-{uuid.uuid4().hex[:10]}"
                self.store.schedules[event_id] = {
                    "event_id": event_id, "tenant_id": tenant_id, "space_id": one["space_id"], "title": cls["title"] or cls["code"], "course_or_dept_code": cls["code"],
                    "cohort_id": ", ".join(cls["groups"]), "start_time": t.start.isoformat(), "end_time": t.end.isoformat(), "priority_weight": 50, "buffer_mins": 10,
                    "status": "ACTIVE", "attendee_count": cls["students"], "created_by": plan["made_by"], "room_plan_id": plan_id}
                events.append({"event_id": event_id, "from": ""})
                made += 1
            done.append({**one, "events": events})
        for ev, space_id in moves:
            self._put(ev, space_id)
            moved += 1
        plan.update(status="PUBLISHED", result={**plan["result"], "classes": done}, approved_by=email, approved_at=iso_now(), remark="")
        self.store.emit_event(tenant_id, "ROOM_PLAN_APPROVED", {"name": plan["name"], "bookings": made, "moved": moved})
        return {"plan_id": plan_id, "status": "PUBLISHED", "bookings": made, "moved": moved}

    def _put(self, ev: Dict[str, Any], space_id: str) -> None:
        """Another room for a class of the timetable. Which room the timetable gave it stays known, so that reading it in again changes nothing."""
        ev.update(planned_space_id=self.store.planned_room(ev), relocated_from=self.store.spaces[ev["space_id"]]["code"], space_id=space_id, moved_at=iso_now())

    def withdraw(self, tenant_id: str, role: str, plan_id: str) -> Dict[str, Any]:
        """
        Takes what has not begun yet out of the timetable again. A class that was there before goes back to its old room if that is
        open and free; otherwise it stays where it is, and the answer says so. A booking that this plan made goes, also if somebody
        has moved it since: it would be there twice once the plan is approved again.
        """
        self._need_approver(role)
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] != "PUBLISHED":
            raise ConflictError("This plan is not in the timetable.")
        now, gone, back, stay = utc_now(), 0, [], []
        for one in plan["result"]["classes"]:
            for made in one.get("events", ()):
                ev = self.store.schedules.get(made["event_id"])
                if not ev or ev["status"] != "ACTIVE" or parse_iso(ev["start_time"]) <= now:
                    continue
                if made["from"]:
                    if ev["space_id"] == one["space_id"]:
                        back.append((ev, made["from"]))
                else:
                    ev.update(status="CANCELLED", cancelled_in_app=True)
                    gone += 1
        closed, returned = self.store.closed_rooms(tenant_id), 0
        going = {ev["event_id"] for ev, _ in back}
        while back:  # one that cannot go back keeps its room, and then another one may not be able to go there
            blocked = [
                (ev, old) for n, (ev, old) in enumerate(back) if any(o == old and _overlap(ev, other) and not (_on_purpose(ev, other) and ev["space_id"] == other["space_id"]) for other, o in back[:n]) or old not in self.store.spaces or old in closed or any(
                    other["event_id"] not in going for other in self.store.classes_by_room(tenant_id, parse_iso(ev["start_time"]), parse_iso(ev["end_time"])).get(old, []))]
            if not blocked:
                break
            stay += [class_title(ev) for ev, _ in blocked]
            going -= {ev["event_id"] for ev, _ in blocked}
            back = [(ev, old) for ev, old in back if ev["event_id"] in going]
        for ev, old in back:
            self._put(ev, old)
            if self.store.planned_room(ev) == old:
                for name in ("planned_space_id", "relocated_from", "moved_at"):
                    ev.pop(name, None)
            returned += 1
        plan.update(status="PLANNED", result={**plan["result"], "classes": [{k: v for k, v in one.items() if k != "events"} for one in plan["result"]["classes"]]})
        self.store.emit_event(tenant_id, "ROOM_PLAN_WITHDRAWN", {"name": plan["name"]})
        return {"plan_id": plan_id, "status": "PLANNED", "bookings": gone, "moved_back": returned, "stay": list(dict.fromkeys(stay))}


def _days(times: List[Time]) -> int:
    """On how many days, or how often. Two entries of the timetable that sit together count once."""
    return len({t.start for t in times})


def _meet(some: List[Time], others: List[Time]) -> bool:
    """Is any of these at the same time as any of the others? Both sorted by their start, neither overlapping much."""
    n = 0
    for t in some:
        while n < len(others) and others[n].end <= t.start:
            n += 1
        for other in others[n:]:
            if other.start >= t.end:
                break
            if other.end > t.start:
                return True
    return False


def _overlap(ev: Dict[str, Any], other: Dict[str, Any]) -> bool:
    return parse_iso(ev["start_time"]) < parse_iso(other["end_time"]) and parse_iso(other["start_time"]) < parse_iso(ev["end_time"])


def special_kind(space: Dict[str, Any]) -> str:
    """"" for a room that any class can have, else its kind: only a class that asks for this kind gets it."""
    return "" if takes_classes(space) and space["type"] not in ("computer_lab", "lab") else str(space["type"])


def people_in(some: List[Dict[str, Any]]) -> int:
    """
    How many people entries of the timetable that sit together bring: the groups added up, also if the room has fewer seats. A group
    that is there twice, for example with two courses, counts once.
    """
    groups: Dict[str, int] = {}
    for n, ev in enumerate(some):
        group = str(ev.get("cohort_id") or "")
        key = _key(group) if group not in ("", "CSV-IMPORT", "COHORT-GENERAL") else f"#{n}"
        groups[key] = max(groups.get(key, 0), int(ev.get("attendee_count") or 0))
    return sum(groups.values())


def _on_purpose(ev: Dict[str, Any], other: Dict[str, Any]) -> bool:
    """The timetable of the institution puts both into one room, for example two sections that sit together."""
    return bool(ev.get("sync_source")) and ev.get("sync_source") == other.get("sync_source")
