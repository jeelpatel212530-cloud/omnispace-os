"""
Attendance over time and side by side: per day, week or month, per department, group, course, teacher, weekday and hour, with a forecast.
Only sums of classes, never a single student, except in `outlook`, which is for the teacher and the student themself.

Nothing here decides anything. A difference is only called one when it is unlikely to be chance, and a forecast comes with its range and
with how far off it was in the past.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from math import sqrt
from statistics import NormalDist
from typing import Any, Dict, List, Optional, Tuple

from backend.attendance import ADMINS, Attendance, _csv, _Groups, _key, still_needed, unpack
from backend.core import PermissionDeniedError, campus_timezone, parse_iso, utc_now
from backend.forecast import chance_of_reaching, forecast

BY = {"department": "Department", "group": "Group", "course": "Course", "teacher": "Teacher", "weekday": "Day", "hour": "Beginning of the class"}
STEPS = {"day": 1, "week": 7, "month": 31, "semester": 184}  # a semester begins on 1 January and 1 July here
FEW = 5  # classes: with fewer nothing is said about a difference
FEWEST_IN_STEP = 3  # classes, or a week says nothing about the usual attendance and is left out of the forecast
AHEAD = {"day": 10, "week": 4, "month": 2, "semester": 1}
RECENT = timedelta(days=21)
MOST_DAYS = 400
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Trends:
    def __init__(self, attendance: Attendance) -> None:
        self.attendance = attendance
        self.store = attendance.store

    # ---- which classes -------------------------------------------------------------
    def _days(self, tenant_id: str, first: str, last: str) -> Tuple[date, date, Any]:
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        settings, today = self.attendance.settings(tenant_id), utc_now().astimezone(zone).date()
        end = date.fromisoformat(last) if last else today
        begin = date.fromisoformat(first) if first else date.fromisoformat(settings["term_first"]) if settings["term_first"] and settings["term_first"] <= end.isoformat() else end - timedelta(days=120)
        if not timedelta(0) <= end - begin <= timedelta(days=MOST_DAYS):
            raise ValueError("Choose a first and a last day, 400 days at most.")
        return begin, end, zone

    def _classes(self, tenant_id: str, role: str, email: Optional[str], first: str, last: str, group_id: str = "", course: str = "", department: str = "") -> Tuple[List[Dict[str, Any]], date, date]:
        """The classes whose attendance was taken, as this person may see them, each with how many came."""
        mine = {g["group_id"] for g in self.attendance.my_groups(tenant_id, role, email)}  # with its rules about who may
        begin, end, zone = self._days(tenant_id, first, last)
        if group_id and group_id not in mine:
            raise PermissionDeniedError("You do not teach this group.")
        begins, ends = datetime(begin.year, begin.month, begin.day, tzinfo=zone), datetime(end.year, end.month, end.day, tzinfo=zone) + timedelta(days=1)
        by_group: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for r in self.store.attendance_records.values():
            if r["tenant_id"] == tenant_id and r["group_id"] in mine:
                by_group.setdefault(r["group_id"], {})[r["record_id"]] = r
        found = []
        for group in _Groups(self.store, tenant_id).all:
            named = {_key(c["course"]): c["teacher"] for c in group["courses"]}
            if group["group_id"] not in mine or group_id not in ("", group["group_id"]) or department and _key(department) != _key(group.get("department") or ""):
                continue
            records = {r["record_id"]: r for r in self.attendance.persistence.archived_about(tenant_id, "attendance_records", group["group_id"], begins, ends)}
            records.update(by_group.get(group["group_id"], {}))
            for r in records.values():
                start = parse_iso(r["start_time"])
                teacher = named.get(_key(r["course"]), "")
                if r["state"] != "TAKEN" or not begins <= start < ends or course and _key(course) != _key(r["course"]) or self.attendance._is_cancelled(r):
                    continue
                if role not in ADMINS and teacher not in ("", email):
                    continue
                marks = [m for m in unpack(r["marks"]).values() if m != "E"]  # excused does not count, as everywhere
                if marks:
                    at = start.astimezone(zone)
                    found.append({"there": sum(m in "PL" for m in marks), "of": len(marks), "day": at.date(), "hour": at.hour, "course": r["course"], "teacher": teacher,
                                  "group": group["name"], "department": group.get("department") or ""})
        return found, begin, end

    # ---- side by side --------------------------------------------------------------------
    def compare(self, tenant_id: str, role: str, email: Optional[str], by: str, first: str = "", last: str = "", **only: str) -> Dict[str, Any]:
        if by not in BY:
            raise ValueError("Compare by department, group, course, teacher, weekday or hour.")
        if by == "teacher" and role not in ADMINS:
            raise PermissionDeniedError("Only the admin can compare teachers.")
        classes, begin, end = self._classes(tenant_id, role, email, first, last, **only)
        parts: Dict[Any, List[Dict[str, Any]]] = {}
        for c in classes:
            parts.setdefault(c["day"].weekday() if by == "weekday" else c[by], []).append(c)
        names = {m["email"].lower(): m.get("display_name") or m["email"] for m in self.attendance.members(tenant_id)} if by == "teacher" else {}
        tested = sum(len(p) >= FEW and len(classes) - len(p) >= FEW for p in parts.values())
        rows = []
        for value, own in parts.items():
            others = [c for c in classes if (c["day"].weekday() if by == "weekday" else c[by]) != value]
            share, spread = _share(own)
            other, other_spread = _share(others)
            clear = ""
            if tested and len(own) >= FEW and len(others) >= FEW and spread + other_spread:
                enough = NormalDist().inv_cdf(1 - 0.025 / tested)  # the more is compared, the clearer it has to be
                far = (share - other) / sqrt(spread ** 2 + other_spread ** 2)
                clear = "" if abs(far) < enough or abs(share - other) < 0.03 else "LOWER" if far < 0 else "HIGHER"
            name = DAYS[value] if by == "weekday" else f"{value:02}:00" if by == "hour" else names.get(value, value) if by == "teacher" else value
            rows.append({"name": name or ("No department" if by == "department" else "No named teacher"), "classes": len(own), "percent": round(100 * share, 1),
                         "low": round(100 * max(0.0, share - 1.96 * spread), 1) if len(own) >= FEW else None, "high": round(100 * min(1.0, share + 1.96 * spread), 1) if len(own) >= FEW else None,
                         "clear": clear, "order": value})
        rows.sort(key=lambda r: r["order"] if by in ("weekday", "hour") else (r["percent"], r["name"]))
        for r in rows:
            del r["order"]
        return {"by": by, "title": BY[by], "first": begin.isoformat(), "last": end.isoformat(), "classes": len(classes), "percent": round(100 * _share(classes)[0], 1) if classes else None,
                "enough": self.attendance.settings(tenant_id)["enough"], "rows": rows}

    def compare_csv(self, *args: Any, **only: str) -> str:
        shown = self.compare(*args, **only)
        return _csv([[shown["title"], "Classes", "Attendance (%)", "From (%)", "To (%)", "Compared with the rest"],
                     *([r["name"], r["classes"], r["percent"], r["low"], r["high"], {"LOWER": "clearly lower", "HIGHER": "clearly higher"}.get(r["clear"], "")] for r in shown["rows"])])

    # ---- over time -------------------------------------------------------------------------
    def over_time(self, tenant_id: str, role: str, email: Optional[str], step: str, first: str = "", last: str = "", **only: str) -> Dict[str, Any]:
        if step not in STEPS:
            raise ValueError("Choose day, week, month or semester.")
        classes, begin, end = self._classes(tenant_id, role, email, first, last, **only)
        parts: Dict[date, List[Dict[str, Any]]] = {}
        for c in classes:
            parts.setdefault(_begin_of(c["day"], step), []).append(c)
        points: List[Dict[str, Any]] = [{"from": day.isoformat(), "classes": len(own), "percent": round(100 * _share(own)[0], 1)} for day, own in sorted(parts.items())]
        # The step we are in is not over yet, so it says little about what comes next.
        today = utc_now().astimezone(campus_timezone(self.store.organizations.get(tenant_id))).date()
        full = [p for p in points if (step == "day" or p["classes"] >= FEWEST_IN_STEP) and p["from"] < _begin_of(today, step).isoformat()]
        weekdays = len({date.fromisoformat(p["from"]).weekday() for p in full}) if step == "day" else 0
        comes = forecast([p["percent"] for p in full], AHEAD[step], weekdays, 0, 100)
        stops = self.attendance.settings(tenant_id)["term_last"]
        ahead: List[Dict[str, Any]] = []
        now = _begin_of(min(end, today), step)
        # The forecast begins after everything that has been, also after steps with too few classes to count on.
        at, teaches = max([_begin_of(now - timedelta(days=1), step), *(d for d in parts if d < _begin_of(today, step))]), {date.fromisoformat(p["from"]).weekday() for p in full}
        for point in comes["points"]:
            at = _next(at, step)
            while step == "day" and at.weekday() not in teaches:
                at = _next(at, step)
            if stops and at.isoformat() > stops:
                break
            ahead.append({"from": at.isoformat(), **{k: round(v, 1) for k, v in point.items()}})
        return {"step": step, "first": begin.isoformat(), "last": end.isoformat(), "classes": len(classes), "percent": round(100 * _share(classes)[0], 1) if classes else None,
                "enough": self.attendance.settings(tenant_id)["enough"], "points": points, "forecast": {**comes, "points": ahead}}

    def over_time_csv(self, *args: Any, **only: str) -> str:
        shown = self.over_time(*args, **only)
        return _csv([["From", "Classes", "Attendance (%)", "Lowest (%)", "Highest (%)", "What it is"],
                     *([p["from"], p["classes"], p["percent"], "", "", "counted"] for p in shown["points"]),
                     *([p["from"], "", p["value"], p["low"], p["high"], "forecast"] for p in shown["forecast"]["points"])])

    # ---- one student: can they still reach it? --------------------------------------------------
    def classes_left(self, tenant_id: str) -> Dict[Tuple[str, str], int]:
        """How many classes the timetable still has, per group and course, until the end of the term."""
        settings, now = self.attendance.settings(tenant_id), utc_now()
        until = now + timedelta(days=183)
        if settings["term_last"]:
            last = date.fromisoformat(settings["term_last"]) + timedelta(days=1)
            until = min(until, datetime(last.year, last.month, last.day, tzinfo=campus_timezone(self.store.organizations.get(tenant_id))))
        groups = _Groups(self.store, tenant_id)
        left: Dict[Tuple[str, str], int] = {}
        for ev in self.store.classes_between(tenant_id, now, until) if until > now else ():
            options = groups.options(ev) if ev["status"] != "CANCELLED" and parse_iso(ev["start_time"]) > now else []
            for o in options if options and (options[0].named or len(options) == 1) else ():  # otherwise nobody knows whose class it is
                key = (o.group["group_id"], _key(o.course))
                left[key] = left.get(key, 0) + 1
        return left

    def recently(self, tenant_id: str, group_id: str) -> Dict[Tuple[str, str], Tuple[int, int]]:
        """Per course and roll number: how often they came in the last weeks, and to how many classes they could have come."""
        found: Dict[Tuple[str, str], Tuple[int, int]] = {}
        since = utc_now() - RECENT
        for r in self.store.attendance_records.values():
            if r["group_id"] == group_id and r["tenant_id"] == tenant_id and r["state"] == "TAKEN" and parse_iso(r["start_time"]) >= since and not self.attendance._is_cancelled(r):
                for roll, mark in unpack(r["marks"]).items():
                    if mark != "E":
                        came, held = found.get((_key(r["course"]), roll), (0, 0))
                        found[_key(r["course"]), roll] = came + (mark in "PL"), held + 1
        return found

    @staticmethod
    def outlook(sums: List[int], left: int, enough: int, recent: Tuple[int, int] = (0, 0)) -> Dict[str, Any]:
        """For one student in one course. A range and a chance, never a verdict."""
        present, late, _excused, absent = sums
        there, of = present + late, present + late + absent
        return {"left": left, "can_reach": still_needed(sums, enough)["needed"] <= left, **(chance_of_reaching(there, of, left, enough, recent) if of >= FEW and left else {})}

    def mine(self, tenant_id: str, email: Optional[str], asked: Any) -> Dict[str, Any]:
        """A student's own attendance with what is still possible, and what became of their questions."""
        shown = self.attendance.mine(tenant_id, email)
        left = self.classes_left(tenant_id) if shown["courses"] else {}
        groups = {c["group_id"]: self.recently(tenant_id, c["group_id"]) for c in shown["courses"]}
        for c in shown["courses"]:
            key = _key(c["course"])
            c["outlook"] = self.outlook([c[k] for k in ("present", "late", "excused", "absent")], left.get((c["group_id"], key), 0), shown["enough"], groups[c["group_id"]].get((key, c["roll"]), (0, 0)))
        states = {(c["group_id"], c["roll"]): asked(tenant_id, c["group_id"], c["roll"]) for c in shown["classes"]}
        for c in shown["classes"]:
            c["asked"] = states[c["group_id"], c["roll"]].get(c["record_id"])
        return shown

    # ---- what waits, for the line at the top of the page ---------------------------------------------
    def alerts(self, tenant_id: str, role: str, email: Optional[str], waiting: int) -> Dict[str, Any]:
        """A student: the courses in which they are short, or soon will be. Whoever takes attendance: what waits for them."""
        settings = self.attendance.settings(tenant_id)
        if not settings["students"]:
            return {"low": [], "close": [], "waiting": 0}
        low, close = [], []
        if role == "STANDARD_USER":
            for c in self.attendance.mine(tenant_id, email)["courses"]:
                if c["percent"] is None or c["classes"] - c["excused"] < FEW:
                    continue  # after two classes a percentage says nothing
                shown = {k: c[k] for k in ("group", "course", "percent", "needed", "can_miss")}
                if c["needed"]:
                    low.append(shown)
                elif c["can_miss"] <= 1:
                    close.append(shown)
        return {"low": low, "close": close, "waiting": waiting, "enough": settings["enough"]}


def _share(classes: List[Dict[str, Any]]) -> Tuple[float, float]:
    """
    The share that came, and how far that is off by chance. Classes are what varies, not students: sixty who stay away from the same
    boring class are one event, not sixty.
    """
    of = sum(c["of"] for c in classes)
    if not of:
        return 0.0, 0.0
    share, n = sum(c["there"] for c in classes) / of, len(classes)
    return share, sqrt(n / (n - 1) * sum((c["there"] - share * c["of"]) ** 2 for c in classes)) / of if n > 1 else 0.0


def _begin_of(day: date, step: str) -> date:
    if step == "semester":
        return date(day.year, 1 if day.month < 7 else 7, 1)
    return day.replace(day=1) if step == "month" else day - timedelta(days=day.weekday()) if step == "week" else day


def _next(day: date, step: str) -> date:
    if step == "semester":
        return _begin_of(day + timedelta(days=STEPS[step]), step)
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1) if step == "month" else day + timedelta(days=STEPS[step])
