"""
Exam timetables, worked out with constraint programming (Google OR-Tools, CP-SAT).

Somebody gives the exams (course, groups, number of students, minutes), the days and the times of a day. The solver looks for a
time, rooms and invigilators for each of them. Three questions, one after the other:
    1. When is each exam? A group never has two at once, never more than so many a day, and rather a free day in between.
    2. In which rooms? Every student has a seat, one exam to a room, as few rooms as possible.
    3. Who looks after which room? Nobody in two rooms at once, nobody who teaches at that time, everybody about equally often.
When 2 has no answer for the exams that 1 put together, 1 is asked again without that combination.

Students who need more time or a step-free room (backend/exam_seats.py) write at the same time in rooms of their own. Inside this
file they are a second exam with the key "with", which has to begin together with the first one. Where there are lists of students,
two groups with a student in common are never examined at the same time. Only roll numbers are looked at for that, and none is kept.

Nothing is in the timetable before somebody publishes the plan. Then everything is checked once more, because others may have
booked, closed or changed something in the meantime. From then on the timetable is what counts: where an exam is, and whether it
was cancelled, is always read from there. Plans know of each other: a group or a teacher with an exam in a published plan is not
free at that time.
"""

from __future__ import annotations

import csv
import io
import math
import re
import uuid
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from time import monotonic
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Set, Tuple

from backend import source_reader
from backend.core import (
    ROLE_PERMISSIONS,
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    campus_timezone,
    campus_when,
    class_title,
    iso_now,
    parse_iso,
    takes_classes,
    utc_now,
)
from backend.days_off import names_on

MOST_EXAMS, MOST_DAYS, MOST_SESSIONS, MOST_PLANS = 400, 60, 6, 40
MOST_EXTRA = 240  # minutes more for somebody who needs them
MOST_TO_COUNT = 300_000  # exams x times x sizes of rooms, more would take too long
SECONDS = 20.0  # for the whole plan: somebody is waiting
SETTINGS: Dict[str, Any] = {
    "sessions": ["10:00", "14:30"], "per_day": 1, "room_fill": 50, "seats_per_invigilator": 40, "sundays": False, "only_exam_rooms": False, "invigilators": [], "away": [], "per_row": 6,
}
COLUMNS = {
    "code": "coursecode subjectcode papercode code course subject paper",
    "title": "coursename subjectname papername coursetitle title name",
    "groups": "groups group sections section batches batch classes class cohort semester",
    "students": "students noofstudents numberofstudents strength candidates count attendees",
    "minutes": "minutes durationminutes duration mins",
    "department": "department dept branch school",
}


def _key(text: Any) -> str:
    return re.sub(r"[\W_]+", "", str(text or "").lower())


def groups_in(text: Any) -> List[str]:
    """'CSE 4A, CSE 4B' as a list."""
    found = {_key(part): re.sub(r"\s+", " ", part).strip() for part in re.split(r"[,;+&\n]|\band\b", str(text or "")) if _key(part)}
    return list(found.values())


def read_minutes(text: str) -> Optional[int]:
    """'180', '3 hours', '2h 30m', '2.5 h' or '1:30'. None if any part of it is not understood."""
    said = text.strip().lower().rstrip(".")
    clock = re.fullmatch(r"(\d{1,2}):([0-5]\d)(?::\d\d)?(?:\s*(?:h|hrs?|hours?))?", said)
    if clock:
        return int(clock[1]) * 60 + int(clock[2])
    hours = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:h|hrs?|hours?)\.?\s*(?:(?:and\s+|,\s*)?([0-5]?\d)\s*(?:m|mins?|minutes?)?)?", said)
    if hours and not (hours[2] and "." in hours[1]):
        return round(float(hours[1]) * 60) + int(hours[2] or 0)
    minutes = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|mins?|minutes?)?", said)
    if not minutes:
        return None
    value = float(minutes[1])
    return round(value * 60) if value <= 6 and not minutes[2] else round(value)


def read_count(text: str) -> Optional[int]:
    """'60', '1,200', '60.0' or '60 students'. None if any part of it is not understood, such as '30-35'."""
    number = re.fullmatch(r"(\d{1,3}(?:,\d{2,3})*,\d{3}|\d+)(?:\.0+)?(?:\s*(?:students?|candidates?))?", text.strip().lower())
    return int(number[1].replace(",", "")) if number else None


class Slot(NamedTuple):
    day: date
    start: datetime
    free: Dict[int, Dict[str, int]]  # minutes of an exam -> room -> places for an exam. Only rooms that are free for so long.

    @property
    def seats(self) -> Dict[str, int]:
        """All rooms that are free for at least the shortest exam."""
        return self.free[min(self.free)]

    def has_no_more_than(self, other: "Slot") -> bool:
        return all(rooms.items() <= other.free[minutes].items() for minutes, rooms in self.free.items())


class Taken(NamedTuple):
    """An exam of another plan that is published."""
    plan: str
    code: str
    groups: Set[str]
    invigilators: Set[str]
    start: datetime
    end: datetime


class CannotPlan(ValueError):
    """There is no such timetable. Says why, as far as that can be found out."""


class NotEnoughRooms(CannotPlan):
    """As far as rooms were counted, which is sometimes a little too carefully."""


class ExamPlanner:
    def __init__(self, store: OmniSpaceStore, members: Callable[[str], List[Dict[str, Any]]] = lambda _tenant: []) -> None:
        self.store = store
        self.members = members
        self.teachers_of: Callable[[str], Callable[[Dict[str, Any]], List[str]]] = lambda _tenant: lambda _ev: []  # set in backend/deps.py
        self.rolls: Callable[[str], Dict[str, Set[str]]] = lambda _tenant: {}  # the students of each group, by roll number. This and the next two are set in backend/deps.py
        self.needs: Callable[[str], Dict[str, Dict[str, Any]]] = lambda _tenant: {}  # who needs more time or a step-free room
        self.seats: Callable[[Dict[str, Any]], Any] = lambda _plan: None  # who sits where, encrypted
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

    def _need_approver(self, role: str) -> None:
        if not self.may_approve(role):
            raise PermissionDeniedError("Only the admin, or somebody the admin has allowed to, can publish exams. Ask for approval.")

    def _need(self, role: str) -> None:
        if not self.may_plan(role):
            raise PermissionDeniedError("Only the admin and the facility manager can plan exams.")

    def _plan(self, tenant_id: str, plan_id: str) -> Dict[str, Any]:
        return self.store.get_by_tenant(self.store.exam_plans, tenant_id, plan_id)

    def plans(self, tenant_id: str, role: str, email: Optional[str]) -> Dict[str, Any]:
        """Planners see everything. Everybody else sees published plans, and who looks after a room only if it is themselves."""
        self.store._assert_tenant(tenant_id)
        mine, planner = (email or "").lower(), self.may_plan(role)
        found = []
        for plan in self.store.exam_plans.values():
            if plan["tenant_id"] != tenant_id or not (planner or plan["status"] == "PUBLISHED"):
                continue
            plan = self._as_it_is(plan)
            if planner:
                found.append({k: v for k, v in plan.items() if k != "seats"})
                continue
            sittings = [{**s, "rooms": [
                {k: v for k, v in room.items() if k not in ("invigilators", "event_id")} | {"you": bool(mine) and mine in room["invigilators"]} for room in s["rooms"]
                if not room.get("own") or mine and mine in room["invigilators"]  # a small room with more time would say something about whoever goes there
            ]} for s in plan["result"]["sittings"]]
            found.append({k: plan[k] for k in ("plan_id", "name", "status", "first_day", "last_day")} | {"result": {"sittings": sittings}})
        return {"plans": sorted(found, key=lambda p: (p["first_day"], p["name"]), reverse=True), "may_plan": planner, "may_approve": self.may_approve(role),
                "teachers": self._teachers(tenant_id) if planner else [], "defaults": SETTINGS if planner else {}}

    def _as_it_is(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        """A published plan as the timetable has it now: an exam may have been moved to another room or cancelled there."""
        if plan["status"] != "PUBLISHED" or not plan.get("result"):
            return plan
        sittings = []
        for s in plan["result"]["sittings"]:
            rooms = []
            for room in s["rooms"]:
                ev = self.store.schedules.get(room.get("event_id") or "")
                if ev is None:  # over, and already with the older records
                    rooms.append(room)
                    continue
                space = self.store.spaces.get(ev["space_id"]) or {}
                rooms.append({**room, "space_id": ev["space_id"], "code": space.get("code", room["code"]), "cancelled": ev["status"] == "CANCELLED"})
                if ev["status"] != "CANCELLED" and not room.get("end_time"):  # those with more time end later
                    s = {**s, "start_time": ev["start_time"], "end_time": ev["end_time"]}
            sittings.append({**s, "rooms": rooms, "cancelled": all(room.get("cancelled") for room in rooms)})
        sittings.sort(key=lambda x: (parse_iso(x["start_time"]), x["code"]))
        return {**plan, "result": {**plan["result"], "sittings": sittings}}

    def _taken(self, tenant_id: str, but: str) -> List[Taken]:
        """The exams of the other plans that are published."""
        return [
            Taken(plan["name"], s["code"], {_key(g) for g in s["groups"]}, {who for room in s["rooms"] if not room.get("cancelled") for who in room["invigilators"]},
                  parse_iso(s["start_time"]), max(map(parse_iso, [s["end_time"], *(room["end_time"] for room in s["rooms"] if room.get("end_time"))])))
            for plan in map(self._as_it_is, self.store.exam_plans.values())
            if plan["tenant_id"] == tenant_id and plan["status"] == "PUBLISHED" and plan["plan_id"] != but
            for s in plan["result"]["sittings"] if not s.get("cancelled")]

    def _teachers(self, tenant_id: str) -> List[Dict[str, str]]:
        found = [{"email": str(m["email"]).lower(), "name": str(m.get("display_name") or m["email"])} for m in self.members(tenant_id) if m["role"] == "INSTRUCTOR"]
        return sorted(found, key=lambda t: t["name"].lower())

    def save(self, tenant_id: str, role: str, wanted: Dict[str, Any], email: Optional[str], plan_id: Optional[str] = None) -> Dict[str, Any]:
        self._need(role)
        name = re.sub(r"\s+", " ", str(wanted.get("name") or "")).strip()[:100]
        if not name:
            raise ValueError("Give the plan a name, for example Mid-semester exams.")
        first, last = self._days(wanted["first_day"], wanted["last_day"])
        settings = self._settings(tenant_id, wanted)
        exams = self._exams(tenant_id, wanted.get("exams") or [], settings["sessions"], self._plan(tenant_id, plan_id)["exams"] if plan_id else [])
        if plan_id:
            plan = self._open(tenant_id, plan_id)
        else:
            plan = self._new(tenant_id, email)
        plan.update(name=name, first_day=first.isoformat(), last_day=last.isoformat(), settings=settings, exams=exams, status="DRAFT", result=None, remark="")
        return dict(plan)

    def _open(self, tenant_id: str, plan_id: str) -> Dict[str, Any]:
        """A plan that can still be changed."""
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] == "PUBLISHED":
            raise ConflictError("This plan is published. Take it back first, then change it.")
        if plan["status"] == "WAITING":
            raise ConflictError("This plan is waiting for approval. Take it back first, then change it.")
        return plan

    def copy(self, tenant_id: str, role: str, plan_id: str, another: bool, email: Optional[str]) -> Dict[str, Any]:
        """The same exams once more, to try something else. `another`: the new plan has to be clearly different from this one."""
        self._need(role)
        old = self._plan(tenant_id, plan_id)
        if another and not old.get("result"):
            raise ConflictError("Work the plan out first.")
        names = {p["name"] for p in self.store.exam_plans.values() if p["tenant_id"] == tenant_id}
        base = re.sub(r" \(\d+\)$", "", old["name"])[:90]
        plan = self._new(tenant_id, email)
        plan.update(name=next(f"{base} ({n})" for n in range(2, MOST_PLANS + 3) if f"{base} ({n})" not in names), first_day=old["first_day"], last_day=old["last_day"],
                    settings=dict(old["settings"]), exams=[dict(e) for e in old["exams"]], status="DRAFT", result=None, remark="",
                    unlike={s["exam_id"]: s["start_time"] for s in old["result"]["sittings"]} if another else {})
        return dict(plan)

    def _new(self, tenant_id: str, email: Optional[str]) -> Dict[str, Any]:
        if sum(p["tenant_id"] == tenant_id for p in self.store.exam_plans.values()) >= MOST_PLANS:
            raise ValueError(f"There can be {MOST_PLANS} plans at most. Delete an old one.")
        plan_id = f"exam-{uuid.uuid4().hex[:10]}"
        self.store.exam_plans[plan_id] = {"plan_id": plan_id, "tenant_id": tenant_id, "made_by": email, "made_at": iso_now()}
        return self.store.exam_plans[plan_id]

    @staticmethod
    def _days(first: str, last: str) -> Tuple[date, date]:
        try:
            begin, end = date.fromisoformat(first), date.fromisoformat(last)
        except ValueError:
            raise ValueError("Give the first and the last day like 2027-03-01.") from None
        if end < begin:
            raise ValueError("The last day is before the first day.")
        if end - begin >= timedelta(days=MOST_DAYS):
            raise ValueError(f"An exam period can be {MOST_DAYS} days long at most.")
        return begin, end

    def _settings(self, tenant_id: str, wanted: Dict[str, Any]) -> Dict[str, Any]:
        said = {**SETTINGS, **{k: v for k, v in (wanted.get("settings") or {}).items() if k in SETTINGS and v is not None}}
        sessions = sorted({str(s).strip().zfill(5) for s in said["sessions"] if str(s).strip()})
        if not 1 <= len(sessions) <= MOST_SESSIONS or not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", s) for s in sessions):
            raise ValueError(f"Give 1 to {MOST_SESSIONS} starting times, for example 10:00 and 14:30.")
        for field, least, most, what in (
            ("per_day", 1, MOST_SESSIONS, "Exams a day for one group"), ("room_fill", 10, 100, "The part of the seats that is used"),
            ("seats_per_invigilator", 5, 500, "The number of students for one invigilator"), ("per_row", 1, 60, "The number of students in one row"),
        ):
            if not least <= int(said[field]) <= most:
                raise ValueError(f"{what} is between {least} and {most}.")
            said[field] = int(said[field])
        known = {t["email"] for t in self._teachers(tenant_id)}
        chosen = list(dict.fromkeys(str(e).strip().lower() for e in said["invigilators"] if str(e).strip()))
        strangers = [e for e in chosen if e not in known]
        if strangers:
            raise ValueError(f"{strangers[0]} is not a teacher of this institution.")
        away = []
        for one in said["away"]:
            who, day = str(one.get("email") or "").strip().lower(), str(one.get("day") or "").strip()
            if who not in known:
                raise ValueError(f"{who or 'Somebody'} is not a teacher of this institution.")
            try:
                away.append({"email": who, "day": date.fromisoformat(day).isoformat()})
            except ValueError:
                raise ValueError(f"On which day is {who} not there? Write it like 2027-03-01.") from None
        said["away"] = [a for n, a in enumerate(away) if a not in away[:n]]
        return {**said, "sessions": sessions, "invigilators": chosen, "sundays": bool(said["sundays"]), "only_exam_rooms": bool(said["only_exam_rooms"])}

    def _enrolled(self, tenant_id: str) -> Callable[[List[str]], int]:
        """How many students some groups have at present, each student once. 0: one of the groups has no list."""
        sizes = {_key(g["name"]): g["count"] for g in self.store.student_groups.values() if g["tenant_id"] == tenant_id}
        rolls = self.rolls(tenant_id)

        def count(groups: List[str]) -> int:
            if all(rolls.get(_key(g)) for g in groups):
                return len(set().union(*(rolls[_key(g)] for g in groups)))
            return sum(sizes[_key(g)] for g in groups) if all(sizes.get(_key(g)) for g in groups) else 0
        return count

    @staticmethod
    def _grown(exam: Dict[str, Any], enrolled: Callable[[List[str]], int]) -> int:
        """The new number of students if the lists have grown since the exam came into the plan, else 0. A smaller number that somebody chose stays."""
        now = enrolled(exam["groups"])
        return now if now > max(exam["students"], exam.get("counted", 0)) else 0

    def _exams(self, tenant_id: str, wanted: List[Dict[str, Any]], sessions: List[str], before: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if len(wanted) > MOST_EXAMS:
            raise ValueError(f"One plan can have {MOST_EXAMS} exams at most.")
        enrolled = self._enrolled(tenant_id)
        old = {(_key(e["code"]), tuple(sorted(map(_key, e["groups"])))): e for e in before}
        starts = [int(s[:2]) * 60 + int(s[3:]) for s in sessions]
        longest = min((b - a for a, b in zip(starts, starts[1:], strict=False)), default=24 * 60)
        found, seen = [], set()
        for number, exam in enumerate(wanted, 1):
            code = re.sub(r"\s+", " ", str(exam.get("code") or "")).strip()[:60]
            title = re.sub(r"\s+", " ", str(exam.get("title") or "")).strip()[:120]
            groups = groups_in(", ".join(exam["groups"]) if isinstance(exam.get("groups"), list) else exam.get("groups"))
            label = code or title
            if not label:
                raise ValueError(f"Exam {number} has no course.")
            if not groups:
                raise ValueError(f"Which group writes {label}? Without it nobody can tell which exams must not be at the same time.")
            same = (_key(label), tuple(sorted(map(_key, groups))))
            if same in seen:
                raise ValueError(f"{label} for {', '.join(groups)} is in the list twice.")
            seen.add(same)
            students = int(exam.get("students") or 0)
            if not students:
                students = enrolled(groups)
                if not students:
                    unknown = next((g for g in groups if not enrolled([g])), groups[0])
                    raise ValueError(f"How many students write {label}? There is no list of students for {unknown}, so please enter the number.")
            elif same in old and students == old[same]["students"]:  # the page may still show the number from before
                students = self._grown(old[same], enrolled) or students
            if not 1 <= students <= 20_000:
                raise ValueError(f"How many students write {label}?")
            minutes = int(exam.get("minutes") or 180)
            if not 15 <= minutes <= 480:
                raise ValueError(f"{label}: an exam takes 15 minutes to 8 hours.")
            if minutes > longest:
                raise ValueError(f"{label} takes {minutes} minutes, but the next exams of the day begin {longest} minutes later. Change the starting times.")
            if starts[-1] + minutes > 24 * 60:
                raise ValueError(f"{label} takes {minutes} minutes, so with a start at {sessions[-1]} it would go on past midnight. Change the starting times.")
            special, extra = int(exam.get("special") or 0), int(exam.get("extra") or 0)
            if not 0 <= special <= students or not 0 <= extra <= MOST_EXTRA:
                raise ValueError(f"{label}: at most all {students} students write in a room of their own, with 0 to {MOST_EXTRA} minutes more.")
            fixed = str(exam.get("day") or "").strip()
            if fixed:
                try:
                    fixed = date.fromisoformat(fixed).isoformat()
                except ValueError:
                    raise ValueError(f"{label}: '{fixed}' is not a day. Write it like 2027-03-01.") from None
            found.append({"exam_id": f"x{number}", "code": code or title, "title": title, "groups": groups, "students": students, "counted": enrolled(groups), "minutes": minutes, "day": fixed,
                          "department": re.sub(r"\s+", " ", str(exam.get("department") or "")).strip()[:80], "special": special, "extra": extra, "step_free": bool(exam.get("step_free")) and special > 0})
        return found

    def read_file(self, tenant_id: str, role: str, file_name: str, data: bytes) -> Dict[str, Any]:
        """The exams in an Excel or CSV file, to look at. Saves nothing."""
        self._need(role)
        self.store._assert_tenant(tenant_id)
        exams, left_out, used = [], [], {}
        for table in source_reader.tables_of_file(file_name, data):
            left = {_key(c): i for i, c in enumerate(table.columns) if c}
            place: Dict[str, int] = {}
            for meaning, names in COLUMNS.items():
                match = next((n for n in names.split() if n in left), None)
                if match:
                    place[meaning] = left.pop(match)
            if not {"code", "title"} & place.keys():
                continue
            used = {meaning: table.columns[i] for meaning, i in place.items()}
            for line, row in enumerate(table.rows, table.first_line):
                said = {m: source_reader.text_of(row[i]) if i < len(row) else "" for m, i in place.items()}
                if not any(said.values()):
                    continue
                if not (said.get("code") or said.get("title")):
                    left_out.append({"line": line, "why": "It has no course."})
                    continue
                students, minutes = read_count(said.get("students") or "0"), read_minutes(said.get("minutes") or "180")
                if students is None or minutes is None:  # half understood would be a wrong room
                    what, text = ("number of students", said["students"]) if students is None else ("time", said["minutes"])
                    left_out.append({"line": line, "why": f"The {what} is not clear: {text[:40]}."})
                    continue
                exams.append({
                    "code": said.get("code") or said["title"], "title": said.get("title", ""), "groups": groups_in(said.get("groups")),
                    "students": students, "minutes": minutes, "day": "", "department": said.get("department", "")})
        if len(exams) > MOST_EXAMS:
            raise ValueError(f"There are {len(exams)} exams in this file, and one plan can have {MOST_EXAMS} at most. Nothing was read. Please split the file.")
        if not exams and left_out:
            raise ValueError(f"No exams could be read. Line {left_out[0]['line']}: {left_out[0]['why']}")
        if not exams:
            raise ValueError("No exams were found. The first line needs headings such as Course code, Course name, Groups, Students, Minutes.")
        return {"exams": exams, "left_out": left_out[:100], "columns": used, "left_out_in_all": len(left_out)}

    def delete(self, tenant_id: str, role: str, plan_id: str) -> Dict[str, Any]:
        self._need(role)
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] == "PUBLISHED":
            raise ConflictError("This plan is published. Take it back first, then delete it.")
        del self.store.exam_plans[plan_id]
        return {"deleted": plan["name"]}

    # ------------------------------------------------------------------
    # Working it out
    # ------------------------------------------------------------------
    @staticmethod
    def _usable(space: Dict[str, Any], settings: Dict[str, Any]) -> bool:
        return space["live_state"] != "MAINTENANCE_ACTIVE" and takes_classes(space) and bool(space.get("exam_grade") or not settings["only_exam_rooms"])

    @staticmethod
    def _places(space: Dict[str, Any], settings: Dict[str, Any]) -> int:
        return math.floor(space["capacity"] * settings["room_fill"] / 100)

    def _slots(self, tenant_id: str, plan: Dict[str, Any], lengths: Set[int]) -> List[Slot]:
        org, settings = self.store._assert_tenant(tenant_id), plan["settings"]
        zone, now = campus_timezone(org), utc_now()
        places = {sp["space_id"]: self._places(sp, settings) for sp in self.store.get_enriched_spaces(tenant_id) if self._usable(sp, settings)}
        slots, day, last = [], date.fromisoformat(plan["first_day"]), date.fromisoformat(plan["last_day"])
        while day <= last:
            if not names_on(org, day) and (settings["sundays"] or day.weekday() != 6):
                for session in settings["sessions"]:
                    start = datetime.combine(day, time.fromisoformat(session), zone)
                    if start > now:
                        free = {}
                        for minutes in lengths:
                            taken = self.store.classes_by_room(tenant_id, start, start + timedelta(minutes=minutes))
                            free[minutes] = {room: n for room, n in places.items() if n > 0 and room not in taken}
                        slots.append(Slot(day, start, free))
            day += timedelta(days=1)
        return slots

    def solve(self, tenant_id: str, role: str, plan_id: str) -> Dict[str, Any]:
        self._need(role)
        plan = self._open(tenant_id, plan_id)
        if not plan["exams"]:
            raise ValueError("Add the exams first.")
        enrolled = self._enrolled(tenant_id)
        grown = [self._grown(e, enrolled) for e in plan["exams"]]
        plan["exams"] = [{**e, "students": now, "counted": now} if now else e for e, now in zip(plan["exams"], grown, strict=True)]
        exams = self._with_own_rooms(tenant_id, plan)
        give_up_at = monotonic() + self.seconds
        slots = self._slots(tenant_id, plan, {e["minutes"] for e in exams})
        self._obvious(plan, exams, slots, {r for r, sp in self.store.spaces.items() if sp.get("step_free")})
        try:
            chosen, best = self._times_and_rooms(plan, exams, slots, self._taken(tenant_id, plan_id), give_up_at, _near(self.rolls(tenant_id)))
        except CannotPlan as exc:
            if plan.get("unlike"):
                raise CannotPlan(f"No timetable was found that keeps every rule and is clearly different from the other plan. {exc}") from None
            raise
        spaces = self.store.spaces
        sittings: List[Dict[str, Any]] = []
        own: Dict[int, List[Dict[str, Any]]] = {}
        for e, (s, rooms) in sorted(chosen.items(), key=lambda c: "with" not in exams[c[0]]):  # the rooms of their own first
            exam, slot = exams[e], slots[s]
            left, in_rooms = exam["students"], []
            total = sum(slot.seats[r] for r in rooms)
            for n, room in enumerate(sorted(rooms, key=lambda r: spaces[r]["code"])):  # about equally full
                here = left if n == len(rooms) - 1 else min(left, round(exam["students"] * slot.seats[room] / total))
                here = max(here, left - sum(slot.seats[r] for r in sorted(rooms, key=lambda r: spaces[r]["code"])[n + 1:]))
                left -= here
                in_rooms.append({"space_id": room, "code": spaces[room]["code"], "students": here, "seats": slot.seats[room], "invigilators": []})
            if exam.get("own"):
                until = (slot.start + timedelta(minutes=exam["minutes"])).isoformat()
                in_rooms = [{**room, "own": True, "extra": exam["extra"], "end_time": until} for room in in_rooms]
            if "with" in exam:
                own[exam["with"]] = in_rooms
                continue
            exam, in_rooms = plan["exams"][int(exam["exam_id"][1:]) - 1], in_rooms + own.get(e, [])
            sittings.append({
                "exam_id": exam["exam_id"], "code": exam["code"], "title": exam["title"], "groups": exam["groups"], "department": exam.get("department", ""), "students": exam["students"],
                "start_time": slot.start.isoformat(), "end_time": (slot.start + timedelta(minutes=exam["minutes"])).isoformat(), "rooms": in_rooms})
        sittings.sort(key=lambda x: (parse_iso(x["start_time"]), x["code"]))
        short = self._invigilators(tenant_id, plan, sittings, max(2.0, give_up_at - monotonic()))
        plan.update(status="PLANNED", result={
            "revision": uuid.uuid4().hex[:12], "sittings": sittings, "planned_at": iso_now(), "best_possible": best, "invigilators_missing": short, "notes": self._notes(tenant_id, plan, sittings, short),
            "figures": self._figures(tenant_id, sittings, short)}, remark="")
        return dict(plan)

    def _nameless(self, tenant_id: str, plan: Dict[str, Any]) -> List[str]:
        """Exams for which somebody said how many write in a room of their own, but not who, although there is a list of the students. A group without a list needs only the number."""
        needs, rolls, found = self.needs(tenant_id), self.rolls(tenant_id), []
        for e in plan["exams"]:
            some = set().union(*(rolls.get(_key(g), set()) for g in e["groups"]))
            named = sum(r in needs for r in some)
            if some and named < e.get("special", 0) < e["students"]:
                found.append(f"{e['code']} has {named} of {e['special']}")
        return found

    def _with_own_rooms(self, tenant_id: str, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The exams, each one followed by a second one for those who write in a room of their own. The lists say who that is, or else the plan how many."""
        needs, rolls = self.needs(tenant_id), self.rolls(tenant_id)
        starts = [int(s[:2]) * 60 + int(s[3:]) for s in plan["settings"]["sessions"]]
        longest = min([24 * 60 - starts[-1], *(b - a for a, b in zip(starts, starts[1:], strict=False))])
        found: List[Dict[str, Any]] = []
        for exam in plan["exams"]:
            here = [needs[r] for r in set().union(*(rolls.get(_key(g), set()) for g in exam["groups"])) if r in needs]
            count, extra, step_free = min(exam["students"], len(here)), max((n["extra"] for n in here), default=0), any(n["step_free"] for n in here)
            if not here:
                count, extra, step_free = exam.get("special", 0), exam.get("extra", 0), exam.get("step_free", False)
            if count and exam["minutes"] + extra > longest:
                raise CannotPlan(f"{exam['code']} takes {exam['minutes']} minutes and {extra} more for some students, but there are only {longest} until the next exams begin. Change the starting times.")
            second = {**exam, "students": count, "minutes": exam["minutes"] + extra, "extra": extra, "step_free": step_free, "own": True}
            first = {**exam, "step_free": False}
            if count == exam["students"]:
                found.append(second)
                continue
            found.append({**first, "students": exam["students"] - count})
            if count:
                found.append({**second, "groups": [], "with": len(found) - 1})
        return found

    @staticmethod
    def _obvious(plan: Dict[str, Any], exams: List[Dict[str, Any]], slots: List[Slot], step_free: Set[str]) -> None:
        """What can be said without looking for a solution, in words that tell what to change."""
        if not slots:
            raise CannotPlan("There is no day for exams in this time: every day is over, a Sunday or a day without classes.")
        days, per_day = len({s.day for s in slots}), plan["settings"]["per_day"]
        count: Dict[str, List[str]] = defaultdict(list)
        for exam in exams:
            for group in exam["groups"]:
                count[_key(group)].append(group)
            if exam["day"] and not any(s.day.isoformat() == exam["day"] for s in slots):
                raise CannotPlan(f"{exam['code']} has to be on {exam['day']}, but that day is not in the plan or has no exams.")
            most = max(sum(n for room, n in s.free[exam["minutes"]].items() if not exam["step_free"] or room in step_free) for s in slots if not exam["day"] or s.day.isoformat() == exam["day"])
            if exam["students"] > most and exam["step_free"]:
                raise CannotPlan(f"{exam['students']} student{'s' if exam['students'] != 1 else ''} of {exam['code']} need{'s' if exam['students'] == 1 else ''} a step-free room, but at most {most} places are free in rooms marked as step-free. Mark the rooms under Find your way.")
            if exam["students"] > most:
                raise CannotPlan(
                    f"{exam['code']} has {exam['students']} students, but at most {most} places are free at one time. "
                    "Use more of the seats, or make rooms free: with days without classes, the weekly timetable makes a pause.")
        for names in count.values():
            if len(names) > days * per_day:
                raise CannotPlan(f"{names[0]} has {len(names)} exams, but there are only {days} days with {per_day} a day. Add days, or allow more exams a day.")

    def _times_and_rooms(
        self, plan: Dict[str, Any], exams: List[Dict[str, Any]], slots: List[Slot], taken: List[Taken], give_up_at: float, near: Dict[str, Set[str]]
    ) -> Tuple[Dict[int, Tuple[int, List[str]]], bool]:
        cuts: List[Tuple[Set[int], int]] = []
        every = {n for slot in slots for n in slot.seats.values()}
        steps = _sizes(every)
        while True:
            try:
                times, best = self._times(plan, exams, slots, taken, cuts, give_up_at, steps, near)
            except NotEnoughRooms:
                # Some rooms counted as smaller than they are. That is quicker, but proves nothing when it is tight.
                if len(steps) == len(every) or len(exams) * len(slots) * len(every) > MOST_TO_COUNT or monotonic() > give_up_at:
                    raise
                steps = sorted(every)
                continue
            together: Dict[int, List[int]] = defaultdict(list)
            for e, s in times.items():
                together[s].append(e)
            chosen: Dict[int, Tuple[int, List[str]]] = {}
            found_all = True
            for s, some in together.items():
                rooms = self._rooms(exams, some, slots[s])
                if rooms is None:
                    # The same exams do not fit into any other time with the same or fewer rooms either.
                    cuts += [(set(some), other) for other, slot in enumerate(slots) if slot.has_no_more_than(slots[s])]
                    found_all = False
                else:
                    chosen.update({e: (s, r) for e, r in rooms.items()})
            if found_all:
                return chosen, best
            if monotonic() > give_up_at:
                raise CannotPlan("No plan was found in time. Give it more days or another starting time, or use more of the seats.")

    def _times(
        self, plan: Dict[str, Any], exams: List[Dict[str, Any]], slots: List[Slot], taken: List[Taken], cuts: List[Tuple[Set[int], int]], give_up_at: float, sizes: List[int],
        near: Dict[str, Set[str]],
    ) -> Tuple[Dict[int, int], bool]:
        """
        A time for each exam. `sizes`: rooms with the same number of places are as good as each other, so it is enough to count how
        many of each size an exam uses. Every room counts as the next smaller size. Without sizes, rooms do not matter.
        A room may be free long enough for one exam and not for another. The rooms for a longer exam are always among those for a
        shorter one, so it is enough that the exams of each length and all longer ones find room among the rooms for that length.
        """
        from ortools.sat.python import cp_model  # takes a second to load, and most workers never need it

        model = cp_model.CpModel()
        x = {}
        for e, exam in enumerate(exams):
            minutes, groups = exam["minutes"], {_key(g) for g in exam["groups"]}
            until = max([minutes, *(o["minutes"] for o in exams if o.get("with") == e)])  # some of them write for longer, in a room of their own
            groups |= set().union(*(near.get(g, set()) for g in groups))
            others = [t for t in taken if t.groups & groups]
            in_the_way = ""
            for s, slot in enumerate(slots):
                if exam["day"] not in ("", slot.day.isoformat()):
                    continue
                other = next((t for t in others if t.start < slot.start + timedelta(minutes=until) and slot.start < t.end), None)
                if other:
                    in_the_way = f"{exam['code']} cannot be at any of these times: its groups write {other.code} then ({other.plan})."
                elif not sizes or sum(slot.free[minutes].values()) >= exam["students"]:
                    x[e, s] = model.new_bool_var(f"x{e}_{s}")
            if in_the_way and not any((e, s) in x for s in range(len(slots))):
                raise CannotPlan(in_the_way)
            model.add_exactly_one(x[e, s] for s in range(len(slots)) if (e, s) in x)
            if "with" in exam:
                for s in range(len(slots)):
                    if (e, s) in x or (exam["with"], s) in x:
                        model.add(x.get((e, s), 0) == x.get((exam["with"], s), 0))
        for s, slot in enumerate(slots if sizes else ()):
            here = [e for e in range(len(exams)) if (e, s) in x]
            lengths = sorted({exams[e]["minutes"] for e in here})
            number = {minutes: [0] * len(sizes) for minutes in lengths}
            for minutes in lengths:
                for places in slot.free[minutes].values():
                    number[minutes][bisect_right(sizes, places) - 1] += 1
            used: Dict[Tuple[int, int], List[Any]] = defaultdict(list)
            for e in here:
                places_of_e = []
                for k, size in enumerate(sizes):
                    there = number[exams[e]["minutes"]][k]
                    if there:
                        n = model.new_int_var(0, min(there, math.ceil(exams[e]["students"] / size)), f"n{e}_{s}_{k}")
                        for minutes in lengths:
                            if minutes <= exams[e]["minutes"]:
                                used[minutes, k].append(n)
                        places_of_e.append(size * n)
                model.add(sum(places_of_e) >= exams[e]["students"] * x[e, s])
            for (minutes, k), some in used.items():
                model.add(sum(some) <= number[minutes][k])
        for some_exams, s in cuts:
            model.add(sum(x[e, s] for e in some_exams if (e, s) in x) <= len(some_exams) - 1)

        days = sorted({s.day for s in slots})
        by_group: Dict[str, List[int]] = defaultdict(list)
        for e, exam in enumerate(exams):
            for group in {_key(g) for g in exam["groups"]}:
                by_group[group].append(e)
        cost: List[Any] = []
        unlike = [x[e, s] for e, exam in enumerate(exams) if "with" not in exam for s, slot in enumerate(slots) if (e, s) in x and (plan.get("unlike") or {}).get(exam["exam_id"]) == slot.start.isoformat()]
        if unlike:
            model.add(sum(unlike) <= len(plan["exams"]) // 2)
        for a, first in enumerate(exams):  # a few students are in both: never at once, and rather not on one day
            own = {_key(g) for g in first["groups"]}
            around = set().union(*(near.get(g, set()) for g in own))
            for b in range(a + 1, len(exams)):
                theirs = {_key(g) for g in exams[b]["groups"]}
                if theirs & own or not theirs & around:
                    continue
                for s in range(len(slots)):
                    if (a, s) in x and (b, s) in x:
                        model.add_at_most_one(x[a, s], x[b, s])
                for day in days:
                    both = [x[e, s] for e in (a, b) for s, slot in enumerate(slots) if slot.day == day and (e, s) in x]
                    if len(both) > 1:
                        together = model.new_bool_var(f"both{a}_{b}{day}")
                        model.add(sum(both) <= 1 + together)
                        cost.append(3 * together)
        for group, mine in by_group.items():
            before: Dict[date, int] = defaultdict(int)  # exams of this group on that day in other plans
            for other in taken:
                if group in other.groups:
                    before[other.start.astimezone(slots[0].start.tzinfo).date()] += 1
            if len(mine) < 2 and not before:
                continue
            for s in range(len(slots)):
                model.add_at_most_one(x[e, s] for e in mine if (e, s) in x)
            on = {day: sum(x[e, s] for e in mine for s, slot in enumerate(slots) if slot.day == day and (e, s) in x) for day in days}
            for day in days:
                model.add(on[day] <= max(0, plan["settings"]["per_day"] - before[day]))
                if plan["settings"]["per_day"] > 1:
                    twice = model.new_int_var(0, len(mine), f"twice{group}{day}")
                    model.add(twice >= on[day] - 1)
                    cost.append(5 * twice)
                following = day + timedelta(days=1)
                if following in on:
                    close = model.new_int_var(0, 2 * len(mine), f"close{group}{day}")
                    model.add(close >= on[day] + on[following] - 1)
                    cost.append(2 * close)
        if cost:
            model.minimize(sum(cost))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = max(1.0, min(give_up_at - monotonic(), self.seconds * 0.5))
        solver.parameters.num_workers = 4
        solver.parameters.random_seed = 7
        status = solver.solve(model)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return {e: s for (e, s), var in x.items() if solver.value(var)}, status == cp_model.OPTIMAL
        if status == cp_model.INFEASIBLE:
            if sizes:
                self._times(plan, exams, slots, taken, [], monotonic() + 5, [], near)  # says so if the groups alone are the reason
                raise NotEnoughRooms("There are not enough free rooms for all exams in this time. Add days or a starting time, or use more of the seats.")
            raise CannotPlan("The exams of the groups cannot be spread over these days. Add days, or allow more exams a day for one group.")
        raise CannotPlan("No plan was found in time. Give it more days or another starting time.")

    def _rooms(self, exams: List[Dict[str, Any]], some: List[int], slot: Slot) -> Optional[Dict[int, List[str]]]:
        """Rooms for the exams that are at the same time, or None if they do not fit."""
        from ortools.sat.python import cp_model

        lengths = sorted({exams[e]["minutes"] for e in some})
        Kind = Tuple[int, str, bool]  # places, building, step-free
        by_size: Dict[int, Dict[Kind, List[str]]] = {}  # rooms of one kind are as good as each other, so only their number is worked out
        for minutes in lengths:
            by_size[minutes] = defaultdict(list)
            for room, places in sorted(slot.free[minutes].items()):
                space = self.store.spaces[room]
                by_size[minutes][places, space["building_id"], bool(space.get("step_free"))].append(room)
        model = cp_model.CpModel()
        n = {(e, size): model.new_int_var(0, min(len(rooms), math.ceil(exams[e]["students"] / size[0])), f"n{e}_{size}")
             for e in some for size, rooms in by_size[exams[e]["minutes"]].items() if size[2] or not exams[e]["step_free"]}
        for minutes in lengths:  # see _times()
            for size, rooms in by_size[minutes].items():
                model.add(sum(n[e, size] for e in some if exams[e]["minutes"] >= minutes and (e, size) in n) <= len(rooms))
        for e in some:
            model.add(sum(size[0] * var for (other, size), var in n.items() if other == e) >= exams[e]["students"])
        most = sum(slot.seats.values()) + 1
        cost = [(10 * most + size[0]) * var for (_, size), var in n.items()]  # few rooms first, then few buildings, then few empty seats
        for e, building in {(e, size[1]) for e, size in n}:
            uses = model.new_bool_var(f"uses{e}_{building}")
            for (other, size), var in n.items():
                if (other, size[1]) == (e, building):
                    model.add(var == 0).only_enforce_if(~uses)
            cost.append(3 * most * uses)
        model.minimize(sum(cost))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 1.0
        solver.parameters.num_workers = 4
        solver.parameters.random_seed = 7
        if solver.solve(model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None
        chosen: Dict[int, List[str]] = {}
        given: Set[str] = set()
        for e in sorted(some, key=lambda e: -exams[e]["minutes"]):  # the longest first: they have the least choice
            chosen[e] = []
            for size, rooms in by_size[exams[e]["minutes"]].items():
                mine = [room for room in reversed(rooms) if room not in given][:solver.value(n[e, size])] if (e, size) in n else []
                chosen[e] += mine
                given.update(mine)
        return chosen

    def _busy(self, tenant_id: str, first: datetime, last: datetime, taken: List[Taken], away: List[Dict[str, str]]) -> Dict[str, List[Tuple[datetime, datetime, str]]]:
        """When each teacher teaches, looks after an exam of another plan, or is not there."""
        busy: Dict[str, List[Tuple[datetime, datetime, str]]] = defaultdict(list)
        teachers_of = self.teachers_of(tenant_id)
        for ev in self.store.classes_between(tenant_id, first, last):
            if ev["status"] == "ACTIVE":
                for who in teachers_of(ev):
                    busy[str(who).lower()].append((parse_iso(ev["start_time"]), parse_iso(ev["end_time"]), class_title(ev)))
        for exam in taken:
            for who in exam.invigilators:
                busy[who].append((exam.start, exam.end, f"the exam {exam.code}"))
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        for one in away:
            begins = datetime.combine(date.fromisoformat(one["day"]), time(), zone)
            busy[one["email"]].append((begins, begins + timedelta(days=1), "a day off"))
        return busy

    def _invigilators(self, tenant_id: str, plan: Dict[str, Any], sittings: List[Dict[str, Any]], seconds: float) -> int:
        """Puts people into the rooms of `sittings`. Returns how many are missing."""
        from ortools.sat.python import cp_model

        settings = plan["settings"]
        people = settings["invigilators"] or [t["email"] for t in self._teachers(tenant_id)]
        duties = [(s, room, math.ceil(room["students"] / settings["seats_per_invigilator"])) for s in sittings for room in s["rooms"]]
        needed = sum(n for _, _, n in duties)
        if not people:
            return needed
        first, last = parse_iso(sittings[0]["start_time"]), max(_ends(s, room) for s in sittings for room in s["rooms"])
        busy = self._busy(tenant_id, first, last, self._taken(tenant_id, plan["plan_id"]), settings.get("away", []))
        own = {(_key(c["course"]), c["teacher"]) for g in self.store.student_groups.values() if g["tenant_id"] == tenant_id for c in g["courses"] if c["teacher"]}

        model = cp_model.CpModel()
        a: Dict[Tuple[str, int], Any] = {}
        same_time: Dict[Tuple[str, str], List[Any]] = defaultdict(list)
        load: Dict[str, List[Any]] = defaultdict(list)
        cost = []
        there: Dict[Tuple[str, str, str], List[Any]] = defaultdict(list)
        for d, (sitting, room, n) in enumerate(duties):
            begins, ends = parse_iso(sitting["start_time"]), _ends(sitting, room)
            for who in people:
                if any(b < ends and begins < e for b, e, _ in busy[who]):
                    continue
                a[who, d] = var = model.new_bool_var(f"a{who}_{d}")
                same_time[who, sitting["start_time"]].append(var)
                load[who].append(var)
                there[who, sitting["start_time"][:10], self.store.spaces[room["space_id"]]["building_id"]].append(var)
                if (_key(sitting["code"]), who) in own or (_key(sitting["title"]), who) in own:
                    cost.append(3 * var)  # rather not in the exam of their own course
            missing = model.new_int_var(0, n, f"missing{d}")
            model.add(sum(a[who, d] for who in people if (who, d) in a) + missing == n)
            cost.append(1000 * missing)
        for some in same_time.values():
            model.add_at_most_one(some)
        for key, some in there.items():  # rather not in two buildings on one day
            goes = model.new_bool_var(f"goes{key}")
            model.add_max_equality(goes, some)
            cost.append(goes)
        busiest = model.new_int_var(0, len(duties), "busiest")
        for some in load.values():
            model.add(sum(some) <= busiest)
        model.minimize(sum(cost) + 10 * busiest)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = seconds
        solver.parameters.num_workers = 4
        solver.parameters.random_seed = 7
        if solver.solve(model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return needed
        for (who, d), var in a.items():
            if solver.value(var):
                duties[d][1]["invigilators"].append(who)
        return needed - sum(len(room["invigilators"]) for _, room, _ in duties)

    def _days_of_students(self, tenant_id: str, sittings: List[Dict[str, Any]]) -> Dict[str, List[date]]:
        """On which days each student writes. Without a list, a group counts as one student."""
        rolls, zone = self.rolls(tenant_id), campus_timezone(self.store.organizations.get(tenant_id))
        found: Dict[str, List[date]] = defaultdict(list)
        for s in sittings:
            for who in set().union(*(rolls.get(_key(g)) or {f"group {_key(g)}"} for g in s["groups"])):
                found[who].append(parse_iso(s["start_time"]).astimezone(zone).date())
        return found

    def _figures(self, tenant_id: str, sittings: List[Dict[str, Any]], short: int) -> Dict[str, int]:
        """A few numbers to compare one plan with another."""
        rooms = [room for s in sittings for room in s["rooms"]]
        duties = Counter(who for room in rooms for who in room["invigilators"])
        days = self._days_of_students(tenant_id, sittings).values()
        buildings = [len({self.store.spaces[room["space_id"]]["building_id"] for room in s["rooms"]}) for s in sittings]
        return {
            "exams": len(sittings), "days": len({s["start_time"][:10] for s in sittings}), "rooms": len(rooms), "seats_used_percent": round(100 * sum(r["students"] for r in rooms) / sum(r["seats"] for r in rooms)),
            "two_on_a_day": sum(len(on) != len(set(on)) for on in days), "days_in_a_row": sum(any(b - a == timedelta(days=1) for a in on for b in on) for on in days),
            "in_two_buildings": sum(n > 1 for n in buildings), "most_duties": max(duties.values(), default=0), "invigilators_missing": short}

    def _notes(self, tenant_id: str, plan: Dict[str, Any], sittings: List[Dict[str, Any]], short: int) -> List[str]:
        """What the person should know before publishing."""
        zone, notes = campus_timezone(self.store.organizations.get(tenant_id)), []
        days: Dict[str, List[date]] = defaultdict(list)
        name: Dict[str, str] = {}
        for s in sittings:
            for group in s["groups"]:
                name.setdefault(_key(group), group)
                days[_key(group)].append(parse_iso(s["start_time"]).astimezone(zone).date())
        in_a_row = sorted(name[g] for g, on in days.items() if any(b - a == timedelta(days=1) for a in on for b in on))
        if in_a_row:
            notes.append(f"Exams on two days in a row: {', '.join(in_a_row[:8])}{' and more' if len(in_a_row) > 8 else ''}.")
        rolls = self.rolls(tenant_id)
        if nameless := self._nameless(tenant_id, plan):
            notes.append(f"Names are missing for the room of their own: {'; '.join(nameless[:8])}{' and more' if len(nameless) > 8 else ''}. Enter the students who get more time, or change the number, and work the plan out again. "
                         "Until then the plan cannot be published.")
        many = sum(max(map(on.count, on)) > plan["settings"]["per_day"] for on in self._days_of_students(tenant_id, sittings).values()) if rolls else 0
        if many:
            notes.append(f"{many} student{'s are' if many != 1 else ' is'} in several groups and {'have' if many != 1 else 'has'} more than {plan['settings']['per_day']} on one day, but never two at once.")
        if short:
            notes.append(f"{short} invigilator{'s are' if short != 1 else ' is'} missing. Add teachers, or let one look after more students.")
        clashes = 0
        for s in sittings:
            groups = {_key(g) for g in s["groups"]}
            for ev in self.store.classes_between(tenant_id, parse_iso(s["start_time"]), parse_iso(s["end_time"])):
                clashes += ev["status"] == "ACTIVE" and bool(groups & {_key(g) for g in groups_in(ev.get("cohort_id"))})
        if clashes:
            notes.append(f"{clashes} ordinary class{'es' if clashes != 1 else ''} of these groups {'are' if clashes != 1 else 'is'} at the same time as an exam. "
                         "Enter the exam days as days without classes, and the weekly timetable makes a pause.")
        return notes

    # ------------------------------------------------------------------
    # Into the timetable, and out of it again
    # ------------------------------------------------------------------
    def _is_good(self, tenant_id: str, plan: Dict[str, Any], revision: str) -> None:
        if plan["status"] not in ("PLANNED", "WAITING"):
            raise ConflictError("This plan is published already." if plan["status"] == "PUBLISHED" else "Work the plan out first.")
        if revision != plan["result"].get("revision"):
            raise ConflictError("Somebody has worked this plan out again since you opened it. Look at the new one first.")
        problems = self._changed_since(tenant_id, plan)
        if problems:
            unique = list(dict.fromkeys(problems))
            raise ConflictError(f"Something has changed since this was planned: {'; '.join(unique[:4])}{f'; and {len(unique) - 4} more' if len(unique) > 4 else ''}. Work it out again.")

    def ask_approval(self, tenant_id: str, role: str, plan_id: str, email: Optional[str], revision: str) -> Dict[str, Any]:
        self._need(role)
        plan = self._open(tenant_id, plan_id)
        self._is_good(tenant_id, plan, revision)
        plan.update(status="WAITING", asked_by=email, asked_at=iso_now(), remark="")
        self.store.emit_event(tenant_id, "EXAMS_WAITING", {"name": plan["name"], "exams": len(plan["exams"])})
        return dict(plan)

    def send_back(self, tenant_id: str, role: str, plan_id: str, remark: str) -> Dict[str, Any]:
        """The approver wants something changed, or the planner does not want it approved yet."""
        self._need(role)
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] != "WAITING":
            raise ConflictError("This plan is not waiting for approval.")
        plan.update(status="PLANNED", remark=re.sub(r"\s+", " ", remark).strip()[:300])
        self.store.emit_event(tenant_id, "EXAMS_SENT_BACK", {"name": plan["name"]})
        return dict(plan)

    def publish(self, tenant_id: str, role: str, plan_id: str, email: Optional[str], revision: str) -> Dict[str, Any]:
        """`revision` says which result somebody looked at: another planner may have changed the plan and worked it out again since then."""
        self._need_approver(role)
        plan = self._plan(tenant_id, plan_id)
        self._is_good(tenant_id, plan, revision)
        if nameless := self._nameless(tenant_id, plan):
            raise ConflictError(f"Names are missing for the room of their own: {'; '.join(nameless[:3])}{f' and {len(nameless) - 3} more' if len(nameless) > 3 else ''}. "
                                "Enter the students who get more time, or change the number, and work the plan out again.")
        made, sittings = 0, []
        for s in plan["result"]["sittings"]:
            rooms = []
            for room in s["rooms"]:
                event_id = f"ev-{uuid.uuid4().hex[:10]}"
                self.store.schedules[event_id] = {
                    "event_id": event_id, "tenant_id": tenant_id, "space_id": room["space_id"], "title": f"{s['title'] or s['code']} exam", "course_or_dept_code": s["code"],
                    "cohort_id": ", ".join(s["groups"]), "start_time": s["start_time"], "end_time": room.get("end_time") or s["end_time"], "priority_weight": 100, "buffer_mins": 10,
                    "status": "ACTIVE", "attendee_count": room["students"], "created_by": email, "exam_plan_id": plan_id}
                rooms.append({**room, "event_id": event_id})
                made += 1
            sittings.append({**s, "rooms": rooms})
        plan.update(status="PUBLISHED", result={**plan["result"], "sittings": sittings}, published_at=iso_now(), published_by=email, remark="")
        plan["seats"] = self.seats(plan)
        self.store.emit_event(tenant_id, "EXAMS_PUBLISHED", {"name": plan["name"], "exams": len(plan["result"]["sittings"])})
        return {"plan_id": plan_id, "status": "PUBLISHED", "exams": len(plan["result"]["sittings"]), "bookings": made}

    def _changed_since(self, tenant_id: str, plan: Dict[str, Any]) -> List[str]:
        """What no longer holds of a plan that was worked out some time ago."""
        org, settings, problems = self.store._assert_tenant(tenant_id), plan["settings"], []
        zone, sittings = campus_timezone(org), plan["result"]["sittings"]
        states = {sp["space_id"]: sp for sp in self.store.get_enriched_spaces(tenant_id)}
        others = self._taken(tenant_id, plan["plan_id"])
        busy = self._busy(tenant_id, parse_iso(sittings[0]["start_time"]), max(_ends(s, room) for s in sittings for room in s["rooms"]), others, settings.get("away", []))
        near = _near(self.rolls(tenant_id))
        for n, s in enumerate(sittings):  # somebody may have joined a second group since then
            around = set().union(*({_key(g)} | near.get(_key(g), set()) for g in s["groups"]))
            problems += [f"a student writes {s['code']} and {o['code']} at the same time" for o in sittings[n + 1:] if o["start_time"] == s["start_time"] and around & {_key(g) for g in o["groups"]}]
        enrolled = self._enrolled(tenant_id)
        problems += [f"{e['code']} has {now} students now, not {e['students']}" for e in plan["exams"] if (now := self._grown(e, enrolled))]
        needs, rolls = self.needs(tenant_id), self.rolls(tenant_id)
        for s in sittings:  # who gets more time may have been entered after the plan was worked out
            named = sum(r in needs for r in set().union(*(rolls.get(_key(g), set()) for g in s["groups"])))
            planned = sum(room["students"] for room in s["rooms"] if room.get("own"))
            if named and named != planned:
                problems.append(f"{named} student{'s' if named != 1 else ''} of {s['code']} write{'s' if named == 1 else ''} in a room of their own now, not {planned}")
        teachers = {t["email"]: t["name"] for t in self._teachers(tenant_id)}
        for s in sittings:
            start, end = parse_iso(s["start_time"]), parse_iso(s["end_time"])
            if start <= utc_now():
                problems.append(f"{s['code']} would have begun already")
            day = start.astimezone(zone).date()
            if names_on(org, day):
                problems.append(f"{day.isoformat()} is a day without classes now")
            longest = max([end, *(_ends(s, room) for room in s["rooms"])])
            for other in others:
                if other.start < longest and start < other.end and other.groups & set().union(*({_key(g)} | near.get(_key(g), set()) for g in s["groups"])):
                    problems.append(f"a group of {s['code']} writes {other.code} at that time ({other.plan})")
            for room in s["rooms"]:
                end = _ends(s, room)
                taken = self.store.classes_by_room(tenant_id, start, end)
                known = states.get(room["space_id"])
                if known is None or known["live_state"] == "MAINTENANCE_ACTIVE":
                    problems.append(f"{room['code']} is {'closed' if known else 'gone'}")
                elif room["space_id"] in taken:
                    ev = taken[room["space_id"]][0]
                    problems.append(f"{room['code']} is taken by {class_title(ev)}, {campus_when(ev['start_time'], ev['end_time'], org)}")
                elif not self._usable(known, settings):
                    problems.append(f"{room['code']} is not a room for exams any more")
                elif self._places(known, settings) < room["students"]:
                    problems.append(f"{room['code']} has only {self._places(known, settings)} places for an exam now, and {room['students']} students are in it")
                for who in room["invigilators"]:
                    if who not in teachers:
                        problems.append(f"{who} is not a teacher here any more")
                    for b, e, what in busy[who]:
                        if b < end and start < e:
                            problems.append(f"{teachers.get(who, who)} has {what} at the time of {s['code']}")
        return problems

    def withdraw(self, tenant_id: str, role: str, plan_id: str) -> Dict[str, Any]:
        """Takes what has not begun yet out of the timetable. The plan itself stays and can be changed."""
        self._need_approver(role)
        plan = self._plan(tenant_id, plan_id)
        if plan["status"] != "PUBLISHED":
            raise ConflictError("This plan is not published.")
        first, last = (parse_iso(plan["result"]["sittings"][i]["start_time"]) for i in (0, -1))
        gone = 0
        for ev in self.store.classes_between(tenant_id, max(first, utc_now()), last + timedelta(days=1)):
            if ev.get("exam_plan_id") == plan_id and ev["status"] == "ACTIVE" and parse_iso(ev["start_time"]) > utc_now():
                self.store.schedules[ev["event_id"]].update(status="CANCELLED", cancelled_in_app=True)
                gone += 1
        plan.update(status="PLANNED", seats=None)
        self.store.emit_event(tenant_id, "EXAMS_WITHDRAWN", {"name": plan["name"]})
        return {"plan_id": plan_id, "status": "PLANNED", "bookings": gone}

    def as_csv(self, tenant_id: str, role: str, plan_id: str) -> str:
        plan = self._as_it_is(self._plan(tenant_id, plan_id))
        self._need(role)
        if not plan.get("result"):
            raise ValueError("Work the plan out first.")
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        out = io.StringIO()
        write = csv.writer(out)
        write.writerow(["Day", "Start", "End", "Course", "Name", "Groups", "Department", "Room", "Students", "Invigilators", "Remark"])
        for s in plan["result"]["sittings"]:
            start, end = (parse_iso(s[k]).astimezone(zone) for k in ("start_time", "end_time"))
            for room in s["rooms"]:
                end = _ends(s, room).astimezone(zone)
                row = [f"{start:%Y-%m-%d}", f"{start:%H:%M}", f"{end:%H:%M}", s["code"], s["title"], ", ".join(s["groups"]), s.get("department", ""), f"{room['code']} (cancelled)" if room.get("cancelled") else room["code"], room["students"], ", ".join(room["invigilators"]),
                       f"Own room, {room['extra']} minutes more" if room.get("own") else ""]
                write.writerow([f"'{v}" if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else v for v in row])
        return "\ufeff" + out.getvalue()


def _near(rolls: Dict[str, Set[str]]) -> Dict[str, Set[str]]:
    """For each group the others that share a student with it."""
    groups_of: Dict[str, Set[str]] = defaultdict(set)
    for group, some in rolls.items():
        for roll in some:
            groups_of[roll].add(group)
    found: Dict[str, Set[str]] = defaultdict(set)
    for groups in {frozenset(g) for g in groups_of.values() if len(g) > 1}:
        for group in groups:
            found[group] |= groups - {group}
    return dict(found)


def _ends(sitting: Dict[str, Any], room: Dict[str, Any]) -> datetime:
    """Some students have more time, and their room is needed for longer."""
    return parse_iso(room.get("end_time") or sitting["end_time"])


def _sizes(places: Set[int], most: int = 12) -> List[int]:
    """The sizes of rooms to count with, smallest first. When there are more than `most`, some count as a little smaller than they are."""
    sizes = sorted(places)
    step = max(1, math.ceil(len(sizes) / most))
    return sizes[::step]
