"""
What the attendance of a group shows beyond percentages: who has begun to stay away, who misses always the same
weekday, which class was unusually empty, and where a machine and the teacher disagree.

Only counting and exact tests, no AI: every sentence can be checked against the register. A finding is a reason to
ask somebody, never a judgement, and nothing is sent or changed because of it.
"""

from __future__ import annotations

from datetime import timedelta
from math import comb, sqrt
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

from backend.attendance import Attendance, _key, _unpack_numbers, still_needed, unpack
from backend.attendance_trends import Trends
from backend.core import campus_timezone, parse_iso, utc_now

LOOK_BACK = timedelta(days=120)
RECENT = timedelta(days=14)
FEWEST_RECENT, FEWEST_BEFORE = 5, 8  # classes: with fewer, one bad week looks like a change
CLEAR_DROP = 0.25  # a real change can still be too small to talk about
IN_A_ROW = 4  # absences, on at least two days
FALSE_ALARMS = 0.05  # of all findings of one kind in a group, so many at most are chance (Benjamini and Hochberg)
UNUSUAL = 3.5  # robust standard deviations below the usual (Iglewicz and Hoaglin)
FEWEST_CLASSES, CLEARLY_EMPTY = 6, 0.2
MACHINE_WORKED = 0.7  # it saw so many of those marked present; with fewer it was probably off
DAYS = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")


def chance_of_so_few(there: int, classes: int, there_other: int, classes_other: int) -> float:
    """Fisher's exact test, one side: how likely `there` or fewer of `classes` is, if both kinds of classes are attended alike."""
    total, all_there = classes + classes_other, there + there_other
    ways = sum(comb(classes, k) * comb(classes_other, all_there - k) for k in range(max(0, all_there - classes_other), there + 1))
    return ways / comb(total, all_there)


def _not_by_chance(found: List[Tuple[float, Any]], tested: int) -> List[Any]:
    """Sixty students are sixty chances to be wrong, so the more were tested, the clearer a finding has to be."""
    ordered = sorted(found, key=lambda f: f[0])
    good = max((n for n, (chance, _) in enumerate(ordered, 1) if chance <= FALSE_ALARMS * n / tested), default=0)
    return [finding for _, finding in ordered[:good]]


def _share(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%"


class _Class:
    """One class of the group whose attendance was taken."""

    def __init__(self, record: Dict[str, Any], zone: Any) -> None:
        self.start = parse_iso(record["start_time"])
        self.day = self.start.astimezone(zone)
        self.course, self.by = record["course"], record.get("taken_by")
        self.marks = {roll: mark for roll, mark in unpack(record["marks"]).items() if mark != "E"}  # excused does not count, here as in the percentage
        self.came = _unpack_numbers(record.get("came", ""))
        self.there = sum(mark in "PL" for mark in self.marks.values())
        self.unusual = False

    def shown(self) -> Dict[str, Any]:
        return {"course": self.course, "start_time": self.start.isoformat(), "there": self.there, "of": len(self.marks)}


def insights(attendance: Attendance, tenant_id: str, role: str, email: Optional[str], group_id: str) -> Dict[str, Any]:
    """For the admin and the teachers of a group; a teacher only from the courses they may take."""
    report = attendance.report(tenant_id, role, email, group_id)  # with its rules about who may see what
    now, enough = utc_now(), report["enough"]
    zone = campus_timezone(attendance.store.organizations.get(tenant_id))
    allowed = {_key(c["course"]) for c in report["courses"]}
    records = [r for r in attendance.store.attendance_records.values() if r["tenant_id"] == tenant_id and r["group_id"] == group_id]
    records += attendance.persistence.archived_about(tenant_id, "attendance_records", group_id, now - LOOK_BACK, now)
    classes = [
        _Class(r, zone) for r in {r["record_id"]: r for r in records}.values()
        if r["state"] == "TAKEN" and not attendance._is_cancelled(r) and _key(r["course"]) in allowed and parse_iso(r["start_time"]) >= now - LOOK_BACK]
    classes = sorted((c for c in classes if c.marks), key=lambda c: c.start)

    unusual = _empty_classes(classes)
    names = {s["roll"]: s["name"] or s["roll"] for s in report["students"]}
    findings = _about_students([c for c in classes if not c.unusual], list(names), now)
    sums = attendance.course_sums(tenant_id, role, email, group_id)
    trends = Trends(attendance)
    left, recent = trends.classes_left(tenant_id), trends.recently(tenant_id, group_id)
    students, close = [], []
    for s in report["students"]:
        courses = [
            {"course": course, "percent": s["courses"][course], **still_needed(per_roll[s["roll"]], enough)}
            for course, per_roll in sums.items() if s["roll"] in per_roll and s["courses"].get(course) is not None]
        for c in courses:
            key = _key(c["course"])
            c["outlook"] = trends.outlook(sums[c["course"]][s["roll"]], left.get((group_id, key), 0), enough, recent.get((key, s["roll"]), (0, 0)))
        low = [c for c in courses if c["needed"]]
        soon = [c for c in courses if not c["needed"] and c["outlook"].get("chance", 100) < 50]
        if soon:
            close.append({"roll": s["roll"], "name": s["name"], "courses": soon})
        if findings.get(s["roll"]) or low:
            students.append({"roll": s["roll"], "name": s["name"], "percent": s["percent"], "findings": findings.get(s["roll"], []), "low": low})
    students.sort(key=lambda s: (-len(s["findings"]), s["percent"] if s["percent"] is not None else 101))
    return {
        "group_id": group_id, "group": report["group"], "enough": enough, "days": LOOK_BACK.days, "classes": len(classes),
        "enough_classes": len(classes) >= FEWEST_RECENT + FEWEST_BEFORE, "students": students, "close": close, "empty_classes": unusual, "please_check": _disagreements(classes, names),
    }


def _empty_classes(classes: List[_Class]) -> List[Dict[str, Any]]:
    """Classes with far fewer people than this course usually has. They are left out of what is said about single students."""
    found = []
    for course in {_key(c.course) for c in classes}:
        own = [c for c in classes if _key(c.course) == course]
        if len(own) < FEWEST_CLASSES:
            continue
        shares = [c.there / len(c.marks) for c in own]
        usual = median(shares)
        spread = median(abs(share - usual) for share in shares) / 0.6745
        for c, share in zip(own, shares, strict=True):
            of = len(c.marks)
            likely = (usual * of + 1) / (of + 2)  # in a group of four, one who is ill is already a quarter
            if usual - share >= CLEARLY_EMPTY and usual - share >= UNUSUAL * max(spread, sqrt(likely * (1 - likely) / of)):
                c.unusual = True
                found.append({**c.shown(), "usual": round(100 * usual)})
    return sorted(found, key=lambda c: c["start_time"], reverse=True)


def _about_students(classes: List[_Class], rolls: List[str], now: Any) -> Dict[str, List[Dict[str, str]]]:
    drops: List[Tuple[float, Any]] = []
    weekdays: List[Tuple[float, Any]] = []
    tested_drops = tested_days = 0
    found: Dict[str, List[Dict[str, str]]] = {}
    for roll in rolls:
        own = [(c, c.marks[roll] in "PL") for c in classes if roll in c.marks]
        recent = [there for c, there in own if c.start >= now - RECENT]
        before = [there for c, there in own if c.start < now - RECENT]
        if len(recent) >= FEWEST_RECENT and len(before) >= FEWEST_BEFORE:
            tested_drops += 1
            if sum(before) / len(before) - sum(recent) / len(recent) >= CLEAR_DROP:
                text = f"Came to {_share(sum(recent), len(recent))} of the classes in the last {RECENT.days} days, and to {_share(sum(before), len(before))} before."
                drops.append((chance_of_so_few(sum(recent), len(recent), sum(before), len(before)), (roll, "DROP", text)))
        for day, name in enumerate(DAYS):
            on = [there for c, there in own if c.day.weekday() == day]
            others = [there for c, there in own if c.day.weekday() != day]
            if len(on) < FEWEST_RECENT or len(others) < FEWEST_BEFORE:
                continue
            tested_days += 1
            if sum(others) / len(others) - sum(on) / len(on) >= CLEAR_DROP:
                text = f"Came to {_share(sum(on), len(on))} of the classes on {name}, and to {_share(sum(others), len(others))} on other days."
                weekdays.append((chance_of_so_few(sum(on), len(on), sum(others), len(others)), (roll, "WEEKDAY", text)))
        missed = 0
        while missed < len(own) and not own[-1 - missed][1]:
            missed += 1
        if missed >= IN_A_ROW and len({c.day.date() for c, _ in own[-missed:]}) >= 2:
            since = own[-missed][0].day
            found.setdefault(roll, []).append({"kind": "AWAY", "text": f"Missed the last {missed} classes, since {since.day} {since:%B}."})
    for roll, kind, text in [*_not_by_chance(drops, tested_drops), *_not_by_chance(weekdays, tested_days)]:
        found.setdefault(roll, []).append({"kind": kind, "text": text})
    return found


def _disagreements(classes: List[_Class], names: Dict[str, str]) -> List[Dict[str, Any]]:
    """Where the machine at the door and the teacher's list do not say the same. Either can be wrong."""
    found = []
    for c in reversed(classes):
        if not c.came or c.by == "MACHINE":
            continue
        present = [roll for roll, mark in c.marks.items() if mark in "PL" and roll in names]
        seen = [roll for roll in present if roll in c.came]
        came = [names[roll] for roll, mark in c.marks.items() if mark == "A" and roll in c.came and roll in names]
        not_seen = [names[roll] for roll in present if roll not in c.came] if present and len(seen) >= MACHINE_WORKED * len(present) else []
        if came or not_seen:
            found.append({**c.shown(), "absent_but_seen": came, "present_but_not_seen": not_seen})
    return found[:20]
