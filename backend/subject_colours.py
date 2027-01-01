"""
A colour for every subject in the timetable and in the exam plans. A subject has the same one everywhere, and two subjects that a
class shares never have the same one. OmniSpace gives the colours; a teacher, or whoever looks after the timetable, can choose another
that no subject of the same classes has.

There are 24 colours (.sc0 to .sc23 in frontend/styles.css): 12 hues, each dark and light. White text is readable on all of them, and
the name of the subject always stands beside the colour. Kept in `subject_colours`, by institution: {"of": {subject: {"n": 3, "at": when
somebody chose it}}}. So a subject keeps its colour when others come and go.
"""

from __future__ import annotations

import math
import threading
import zlib
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any, Dict, Iterable, List, Mapping, Set, Tuple

from backend.core import ROLE_PERMISSIONS, OmniSpaceStore, PermissionDeniedError, iso_now, utc_now
from backend.engines import _groups_of

HUES = range(20, 380, 30)
COLOURS: Tuple[Tuple[float, float, float], ...] = tuple(  # lightness and the two axes of OKLab, where a distance is what an eye sees
    (light, chroma * math.cos(math.radians(hue + turn)), chroma * math.sin(math.radians(hue + turn)))
    for light, chroma, turn in ((0.37, 0.09, 0), (0.53, 0.12, 15)) for hue in HUES)
MANY = len(COLOURS)
LOOK_BACK = timedelta(days=30)  # the subjects of an earlier term need no colour any more
WITHOUT = ""  # subjects of which nobody said for which class they are


def key_of(course: Any) -> str:
    return " ".join(str(course or "").split()).casefold()


def _typed(ev: Mapping[str, Any]) -> bool:
    """A booking somebody made by hand: what they typed is no subject, and may name a person."""
    return bool(ev.get("created_by")) and not (ev.get("sync_source") or ev.get("exam_plan_id") or ev.get("room_plan_id") or str(ev.get("event_id", "")).startswith("ev-csv-"))


class _Subject:
    def __init__(self, name: str) -> None:
        self.name = name
        self.groups: Dict[str, str] = {}

    def add(self, groups: Iterable[str]) -> None:
        for group in groups:
            self.groups.setdefault(key_of(group), group)


class SubjectColours:
    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store
        self._giving = threading.Lock()

    def _subjects(self, tenant_id: str) -> Dict[str, _Subject]:
        since = (utc_now() - LOOK_BACK).isoformat()
        pairs: Set[Tuple[str, str]] = set()
        for ev in list(self.store.schedules.values()):
            if ev["tenant_id"] == tenant_id and ev["end_time"] >= since and not _typed(ev) and (ev["status"] != "CANCELLED" or ev.get("day_off")):
                pairs.add((str(ev.get("course_or_dept_code") or ev.get("title") or ""), str(ev.get("cohort_id") or "")))
        found: Dict[str, _Subject] = {}
        for course, cohort in sorted(pairs):
            if key_of(course):
                found.setdefault(key_of(course), _Subject(course)).add(_groups_of(cohort))
        for plan in list(self.store.exam_plans.values()):
            if plan["tenant_id"] == tenant_id and plan["last_day"] >= since[:10]:
                for s in (plan.get("result") or {}).get("sittings", []):
                    found.setdefault(key_of(s["code"]), _Subject(s["code"])).add(s["groups"])
        for group in list(self.store.student_groups.values()):  # the lists for attendance say which subjects a class has
            if group["tenant_id"] == tenant_id:
                for c in group["courses"]:
                    if key_of(c["course"]) in found:
                        found[key_of(c["course"])].add([group["name"]])
        return found

    @staticmethod
    def _beside(subjects: Dict[str, _Subject]) -> Dict[str, Dict[str, str]]:
        """For each subject the others that one of its classes has too, and that class. Without classes, as long as it can work, all of those count as one."""
        in_group: Dict[str, List[str]] = defaultdict(list)
        name: Dict[str, str] = {}
        for key, subject in subjects.items():
            for group, called in subject.groups.items():
                in_group[group].append(key)
                name[group] = called
        alone = [key for key, subject in subjects.items() if not subject.groups]
        if len(alone) <= MANY:
            in_group[WITHOUT] = alone
        beside: Dict[str, Dict[str, str]] = {key: {} for key in subjects}
        for group, keys in in_group.items():
            for key in keys:
                for other in keys:
                    if other != key:
                        beside[key].setdefault(other, name.get(group, ""))
        return beside

    def of(self, tenant_id: str) -> Dict[str, int]:
        """The colour of every subject. One that is new gets the free colour that is furthest from those of the same classes."""
        return self._given(tenant_id)[0]

    def _given(self, tenant_id: str) -> Tuple[Dict[str, int], Dict[str, _Subject], Dict[str, Dict[str, str]]]:
        with self._giving:
            subjects = self._subjects(tenant_id)
            beside = self._beside(subjects)
            known: Dict[str, Dict[str, Any]] = self.store.subject_colours.get(tenant_id, {}).get("of", {})
            # What somebody chose first stays first. If two subjects only later come into one class, the later choice gives way.
            order = sorted(subjects, key=lambda k: (k not in known, known.get(k, {}).get("at") or "~", k))
            given: Dict[str, int] = {}
            often: Counter[int] = Counter()
            for key in order:
                near = [given[other] for other in beside[key] if other in given]
                n = known.get(key, {}).get("n")
                if n is None or n in near:
                    n = self._free(key, near, often)
                given[key] = n
                often[n] += 1
            kept = {key: entry for key, entry in known.items() if key not in subjects and entry.get("at")}  # of another term
            new = kept | {key: {"n": n, **({"at": known[key]["at"]} if known.get(key, {}).get("at") and known[key]["n"] == n else {})} for key, n in given.items()}
            if new != known:
                self.store.subject_colours[tenant_id] = {"tenant_id": tenant_id, "of": new}
            return given, subjects, beside

    @staticmethod
    def _free(key: str, near: List[int], often: Mapping[int, int]) -> int:
        taken = Counter(near)
        least = min(taken[n] for n in range(MANY))  # 0, unless one class has more than 24 subjects
        begin = zlib.crc32(key.encode()) % MANY

        def how_good(n: int) -> Tuple[float, int, int]:
            apart = min((math.dist(COLOURS[n], COLOURS[other]) for other in taken), default=1.0)
            return round(apart, 3), -often.get(n, 0), -((n - begin) % MANY)

        return max((n for n in range(MANY) if taken[n] == least), key=how_good)

    def overview(self, tenant_id: str, course: str = "") -> Dict[str, Any]:
        """Every class with a timetable; and for one subject its colour and which ones are taken, by what and in which class."""
        given, subjects, beside = self._given(tenant_id)
        groups = {group: called for subject in subjects.values() for group, called in subject.groups.items()}
        found: Dict[str, Any] = {"groups": sorted(groups.values(), key=str.casefold)}
        key = key_of(course)
        if key in subjects:
            taken: Dict[int, str] = {}
            for other, group in beside[key].items():
                taken.setdefault(given[other], f"{subjects[other].name} in {group}" if group else subjects[other].name)
            found["subject"] = {"course": subjects[key].name, "colour": given[key], "taken": {str(n): by for n, by in sorted(taken.items())},
                                "chosen": bool(self.store.subject_colours[tenant_id]["of"][key].get("at"))}
        return found

    def choose(self, tenant_id: str, role: str, course: str, colour: int) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        if role != "INSTRUCTOR" and not ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"):
            raise PermissionDeniedError("Teachers and whoever looks after the timetable can change the colour of a subject.")
        if not 0 <= colour < MANY:
            raise ValueError("Choose one of the colours.")
        seen = self.overview(tenant_id, course).get("subject")
        if not seen:
            raise ValueError("This subject is not in the timetable any more.")
        by = seen["taken"].get(str(colour))
        if by:
            raise ValueError(f"This colour belongs to {by}. Choose another one.")
        with self._giving:
            known = self.store.subject_colours[tenant_id]["of"]
            self.store.subject_colours[tenant_id] = {"tenant_id": tenant_id, "of": {**known, key_of(course): {"n": colour, "at": iso_now()}}}
        self.store.emit_event(tenant_id, "SUBJECT_COLOUR_CHANGED", {"course": seen["course"]})
        return self.overview(tenant_id, course)

    def show(self, tenant_id: str, classes: List[Dict[str, Any]]) -> None:
        """Write into these copies of classes the colour, and the classes of students who have it."""
        if not classes:
            return
        given, subjects, _ = self._given(tenant_id)
        for ev in classes:
            key = "" if _typed(ev) else key_of(ev.get("course_or_dept_code") or ev.get("title"))
            ev["colour"] = given.get(key)
            ev["groups"] = [] if _typed(ev) else _groups_of(ev.get("cohort_id")) or (list(subjects[key].groups.values()) if key in subjects else [])

    def show_exams(self, tenant_id: str, plans: List[Dict[str, Any]]) -> None:
        """The same for exam plans. They share their sittings with the store, so new ones are written."""
        given = self.of(tenant_id) if any(p.get("result") for p in plans) else {}
        for plan in plans:
            if plan.get("result"):
                plan["result"] = {**plan["result"], "sittings": [{**s, "colour": given.get(key_of(s["code"]))} for s in plan["result"]["sittings"]]}
