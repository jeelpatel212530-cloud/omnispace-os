"""
Attendance of students and staff. Off until an institution's admin switches it on. See docs/attendance.md.

Names and email addresses of students exist only in the list of their group, encrypted with the
institution's own key. Everything else knows roll numbers: a class keeps "who was P, L, E or A", and the
sums per course are added up as classes are saved, so that old classes can move to the archive.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

from backend import institution_parts, source_reader
from backend.core import ConflictError, OmniSpaceStore, PermissionDeniedError, campus_timezone, class_title, iso_now, parse_iso, utc_now
from backend.extra_rights import CLASS_REPRESENTATIVE
from backend.platform_access import PLATFORM_ROLES
from backend.room_names import RoomNames

ADMINS = PLATFORM_ROLES | {"CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN"}  # the platform's own only in a demo institution, see deps.platform_gate
STAFF = ("CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR")
TAKERS = ADMINS | {"INSTRUCTOR", CLASS_REPRESENTATIVE}
MARKS = ("P", "L", "E", "A")  # present, late, excused, absent
DEFAULTS: Dict[str, Any] = {"students": False, "staff": False, "late_after": 10, "by_itself": False, "enough": 75, "keep_days": 1095, "term_first": "", "term_last": ""}
LIMITS = {"late_after": (0, 60), "enough": (0, 100), "keep_days": (90, 3650)}
TEACHER_DAYS, ADMIN_DAYS, STUDENT_DAYS = 7, 30, 1  # how long after a class its attendance can be corrected
SAME_READING = 5  # minutes
BEFORE_CLASS = timedelta(minutes=20)  # somebody who comes that early came for this class
NOBODY_TOOK_IT = timedelta(minutes=10)  # after a class, until the machine's list counts by itself
TWICE = timedelta(minutes=10)  # a finger put down again this soon says the same thing, not that somebody leaves
MOST_STUDENTS, MOST_GROUPS, MOST_PUNCHES = 1000, 3000, 40
ROLL = re.compile(r"[A-Za-z0-9][A-Za-z0-9/._-]{0,29}")
_OFF = "Attendance is switched off for this institution. Its admin can switch it on under Attendance."


def _key(text: Any) -> str:
    """To compare names of groups and courses. C, C++ and C# are three courses, but 'DBMS+Lab' is 'DBMS + Lab', and 'Room #4' is 'Room 4'."""
    written = re.sub(r"\s+(?=\+\+|#)", "", str(text or "").lower())
    return re.sub(r"[^a-z0-9+#]+|(?<!\+)\+(?!\+)|(?<![a-z+])\+\+|(?<![a-z])#|#(?=\d)", "", written)


def _some(names: List[str], shown: int = 5) -> str:
    return ", ".join(names[:shown]) + (f" and {len(names) - shown} more" if len(names) > shown else "")


# Sixty marks as one short text instead of sixty entries: a campus keeps tens of thousands of classes at hand.
def pack(marks: Dict[str, str]) -> Dict[str, str]:
    return {mark: " ".join(roll for roll, m in marks.items() if m == mark) for mark in MARKS if mark in marks.values()}


def unpack(packed: Dict[str, str]) -> Dict[str, str]:
    return {roll: mark for mark, rolls in packed.items() for roll in rolls.split()}


def _pack_numbers(numbers: Dict[str, List[int]]) -> str:
    return " ".join(f"{roll}={','.join(map(str, values))}" for roll, values in numbers.items())


def _unpack_numbers(packed: str) -> Dict[str, List[int]]:
    return {roll: [int(n) for n in values.split(",")] for roll, _, values in (part.rpartition("=") for part in packed.split())}


def percent(sums: Iterable[int]) -> Optional[int]:
    """Present and late, of all classes that count. Excused ones do not."""
    present, late, _excused, absent = sums
    return round(100 * (present + late) / (present + late + absent)) if present + late + absent else None


def still_needed(sums: Iterable[int], enough: int) -> Dict[str, int]:
    """How many classes in a row somebody has to come to until they have enough, or how many they can miss and still have it."""
    present, late, _excused, absent = sums
    there = present + late

    def has_enough(more: int, missed: int = 0) -> bool:
        return (percent((there + more, 0, 0, absent + missed)) or 0) >= enough  # rounded, as everywhere on the page

    if has_enough(0) or not there + absent:
        return {"needed": 0, "can_miss": _first(lambda n: not has_enough(0, n)) - 1 if enough and there else 0}
    return {"needed": _first(has_enough), "can_miss": 0}


def _first(true_from: Callable[[int], bool]) -> int:
    """The first number from 1 on for which it is true. From there on it has to stay true."""
    high = 1
    while not true_from(high):
        high *= 2
    low = high // 2
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (low, middle) if true_from(middle) else (middle, high)
    return high


def _cell(value: Any) -> Any:
    """A spreadsheet runs text that begins like this as a formula."""
    return f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def _csv(rows: Iterable[Iterable[Any]]) -> str:
    out = io.StringIO()
    csv.writer(out).writerows([_cell(value) for value in row] for row in rows)
    return "\ufeff" + out.getvalue()  # so that Excel reads names in every script


class Option(NamedTuple):
    """A group that may be the one sitting in a class."""

    group: Dict[str, Any]
    course: str
    teacher: str
    named: bool = False  # the timetable says that this group sits there; otherwise it is one of those that have this course


class _Groups:
    """The groups of one institution, by name and by course."""

    def __init__(self, store: OmniSpaceStore, tenant_id: str) -> None:
        self.all = [g for g in store.student_groups.values() if g["tenant_id"] == tenant_id]
        self.by_name = {_key(g["name"]): g for g in self.all}
        self.by_course: Dict[str, List[Option]] = {}
        for g in self.all:
            for c in g["courses"]:
                self.by_course.setdefault(_key(c["course"]), []).append(Option(g, c["course"], c["teacher"]))

    def options(self, ev: Dict[str, Any]) -> List[Option]:
        """The timetable names the group, or else every group that has this course."""
        named = self._named(str(ev.get("cohort_id") or ""))
        courses = list(dict.fromkeys(filter(None, (_key(ev.get("course_or_dept_code")), _key(ev.get("title"))))))
        with_course = {o.group["group_id"]: o for course in reversed(courses) for o in self.by_course.get(course, [])}
        if named:
            return [(with_course.get(g["group_id"]) or Option(g, str(ev.get("course_or_dept_code") or class_title(ev)), ""))._replace(named=True) for g in named]
        return list(with_course.values())

    def _named(self, cohort: str) -> List[Dict[str, Any]]:
        """The groups in 'CSE 4A', 'CSE 4A, CSE 4B' or 'CSE 4A & 4B', also when only the first one is written out."""
        found: Dict[str, Dict[str, Any]] = {}
        before = ""
        for part in [cohort] if _key(cohort) in self.by_name else re.split(r"[,;+&]|\band\b", cohort):
            for piece in [part] if _key(part) in self.by_name else part.split("/"):
                key = _key(piece)
                if key and key not in self.by_name and before:
                    key = before[:-len(key)] + key
                if key in self.by_name:
                    found[key], before = self.by_name[key], key
        return list(found.values())


class Attendance:
    def __init__(
        self, store: OmniSpaceStore, vault: Any, persistence: Any,
        members: Callable[[str], List[Dict[str, Any]]] = lambda _tenant: [],
    ) -> None:
        self.store = store
        self.vault = vault
        self.persistence = persistence
        self.members = members
        self.forget_exams: Callable[[str, Dict[str, str], str], None] = lambda *_a: None  # backend/exam_seats.py also knows students. Set in backend/deps.py
        self.forget_all_exams: Callable[[str], None] = lambda _tenant: None
        self.class_is_here: Callable[..., Optional[datetime]] = lambda *_a, **_k: None  # set in backend/deps.py: people were seen in the room of a class

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def settings(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        saved = self.store.attendance_settings.get(tenant_id, {})
        return {name: saved.get(name, value) for name, value in DEFAULTS.items()}

    def is_on(self, tenant_id: str) -> Dict[str, bool]:
        there = institution_parts.is_on(self.store, tenant_id, "attendance")
        return {part: there and bool(self.settings(tenant_id)[part]) for part in ("students", "staff")}

    def change_settings(self, tenant_id: str, wanted: Dict[str, Any]) -> Dict[str, Any]:
        for name, (least, most) in LIMITS.items():
            if name in wanted and not least <= wanted[name] <= most:
                raise ValueError({
                    "late_after": f"Somebody counts as late after 0 to {most} minutes.",
                    "enough": "Give a percentage from 0 to 100.",
                    "keep_days": f"Choose between {least} days and {most // 365} years.",
                }[name])
        before = self.settings(tenant_id)
        first, last = (wanted.get(name, before[name]) for name in ("term_first", "term_last"))
        for day in filter(None, (first, last)):
            date.fromisoformat(day)
        if first and last and first >= last:
            raise ValueError("The term has to begin before it ends.")
        record = {**self.store.attendance_settings.get(tenant_id, {}), **before, **{k: v for k, v in wanted.items() if k in DEFAULTS}, "tenant_id": tenant_id}
        self.store.attendance_settings[tenant_id] = record
        for part, words in (("students", "of students"), ("staff", "of staff")):
            if before[part] != record[part]:
                self.store.emit_event(tenant_id, "ATTENDANCE_SWITCHED", {"what": f"Attendance {words}", "on": record[part]})
        return self.settings(tenant_id)

    def delete_everything(self, tenant_id: str) -> Dict[str, Any]:
        """All lists, all attendance, also the archived, and switched off."""
        for name in ("student_groups", "attendance_records", "attendance_totals", "attendance_requests", "staff_days"):
            kept = getattr(self.store, name)
            for record_id in [key for key, record in kept.items() if record["tenant_id"] == tenant_id]:
                del kept[record_id]
        for name in ("attendance_records", "staff_days"):
            self.persistence.delete_from_archive_about(tenant_id, name)
        self.forget_all_exams(tenant_id)
        self.store.attendance_settings.pop(tenant_id, None)
        self.store.emit_event(tenant_id, "ATTENDANCE_SWITCHED", {"what": "All attendance data was deleted. Attendance", "on": False})
        return self.settings(tenant_id)

    def _need(self, tenant_id: str, part: str) -> None:
        if not self.settings(tenant_id)[part]:
            raise PermissionDeniedError(_OFF)

    @staticmethod
    def _need_role(role: str, allowed: Iterable[str], refusal: str) -> None:
        if role not in allowed:
            raise PermissionDeniedError(refusal)

    def _only_admin(self, tenant_id: str, role: str) -> None:
        self._need_role(role, ADMINS, "Only the admin of this institution can do this.")
        self._need(tenant_id, "students")

    # ------------------------------------------------------------------
    # Groups and their students
    # ------------------------------------------------------------------
    def _group(self, tenant_id: str, group_id: str) -> Dict[str, Any]:
        return self.store.get_by_tenant(self.store.student_groups, tenant_id, group_id)

    def students(self, group: Dict[str, Any]) -> List[Dict[str, str]]:
        return self.vault.decrypt_tenant_json(group["tenant_id"], group["students"]) if group.get("students") else []

    def _keep_students(self, group: Dict[str, Any], students: List[Dict[str, str]]) -> None:
        if len(students) > MOST_STUDENTS:
            raise ValueError(f"A group can have {MOST_STUDENTS} students at most. {group['name']} would have {len(students)}.")
        def order(student: Dict[str, str]) -> List[Tuple[int, str]]:  # 2 before 10
            return [(int(part), "") if part.isdigit() else (-1, part) for part in re.findall(r"\d{1,18}|\D+|\d", student["roll"].upper())]
        group["students"] = self.vault.encrypt_tenant_json(group["tenant_id"], sorted(students, key=order), "attendance-students")
        group["count"] = len(students)

    def _spelled(self, group: Dict[str, Any]) -> Dict[str, str]:
        """How the roll numbers of a group are written here. Attendance is kept under them, so another spelling is not another student."""
        recorded = (roll for total in self._totals(group["tenant_id"], group["group_id"]) for roll in _unpack_numbers(total["sums"]))
        return {roll.lower(): roll for roll in (*recorded, *(s["roll"] for s in self.students(group)))}

    @staticmethod
    def _shown(group: Dict[str, Any]) -> Dict[str, Any]:
        return {"department": "", **{name: group[name] for name in ("group_id", "name", "courses", "count", "department") if name in group}}

    def groups(self, tenant_id: str, role: str) -> Dict[str, Any]:
        self._only_admin(tenant_id, role)
        found = sorted((self._shown(g) for g in _Groups(self.store, tenant_id).all), key=lambda g: g["name"].lower())
        classes = self.store.classes_between(tenant_id, utc_now() - timedelta(days=30), utc_now() + timedelta(days=60))
        teachers = sorted(({"email": m["email"].lower(), "name": m.get("display_name") or m["email"]} for m in self.members(tenant_id) if m["role"] in STAFF), key=lambda t: str(t["name"]).lower())
        return {"groups": found, "teachers": teachers, "courses_in_timetable": sorted({str(ev["course_or_dept_code"]) for ev in classes if ev.get("course_or_dept_code")})[:1000]}

    def save_group(self, tenant_id: str, role: str, name: str, courses: Optional[List[Dict[str, str]]], group_id: Optional[str] = None, department: Optional[str] = None) -> Dict[str, Any]:
        """A new group, or a changed one. `courses` or `department` None: they stay as they are."""
        self._only_admin(tenant_id, role)
        name = re.sub(r"\s+", " ", name).strip()
        if not _key(name):
            raise ValueError("Give the group a name, for example CSE 4A.")
        known = _Groups(self.store, tenant_id)
        same = known.by_name.get(_key(name))
        if same and same["group_id"] != group_id:
            raise ValueError(f"There is already a group {same['name']}.")
        if group_id:
            group = self._group(tenant_id, group_id)
        else:
            if len(known.all) >= MOST_GROUPS:
                raise ValueError(f"An institution can have {MOST_GROUPS} groups at most.")
            group = {"group_id": f"grp-{uuid.uuid4().hex[:10]}", "tenant_id": tenant_id, "courses": [], "count": 0, "students": None, "made_at": iso_now()}
            self.store.student_groups[group["group_id"]] = group
        group["name"] = name
        if department is not None:
            department = re.sub(r"\s+", " ", department).strip()
            group["department"] = next((g["department"] for g in known.all if g.get("department") and _key(g["department"]) == _key(department)), department)  # "cse" and "CSE" are one
        if courses is not None:
            chosen: Dict[str, Dict[str, str]] = {}
            for entry in courses:
                course, teacher = re.sub(r"\s+", " ", entry["course"]).strip(), entry.get("teacher", "").strip().lower()
                if not _key(course):
                    continue
                if teacher and "@" not in teacher.strip("@"):
                    raise ValueError(f"'{teacher}' is not an email address. Give the one the teacher signs in with.")
                if _key(course) in chosen:
                    raise ValueError(f"{course} is in the list twice.")
                chosen[_key(course)] = {"course": course, "teacher": teacher}
            group["courses"] = list(chosen.values())
        return self._shown(group)

    def delete_group(self, tenant_id: str, role: str, group_id: str) -> Dict[str, Any]:
        """With its students and all of their attendance, also the archived."""
        self._only_admin(tenant_id, role)
        group = self._group(tenant_id, group_id)
        for name in ("attendance_records", "attendance_totals", "attendance_requests"):
            kept = getattr(self.store, name)
            for record_id in [key for key, record in kept.items() if record["tenant_id"] == tenant_id and record["group_id"] == group_id]:
                del kept[record_id]
        self.persistence.delete_from_archive_about(tenant_id, "attendance_records", group_id)
        del self.store.student_groups[group_id]
        return {"deleted": group["name"]}

    def import_students(
        self, tenant_id: str, role: str, file_name: str, data: bytes, group_name: str = "", columns: Optional[Dict[str, str]] = None, apply: bool = False,
    ) -> Dict[str, Any]:
        """
        A list from Excel or CSV. The group is `group_name`, or in a column (section, batch), or the name of the sheet.
        The list replaces the students of the groups in it; their attendance so far stays.
        """
        self._only_admin(tenant_id, role)
        tables = source_reader.tables_of_file(file_name, data)
        lists: Dict[str, Dict[str, Dict[str, str]]] = {}
        titles: Dict[str, str] = {}
        left_out: List[Dict[str, Any]] = []
        usable = [(table, {**source_reader.guess(table.columns, "STUDENTS"), **{k: v for k, v in (columns or {}).items() if v in table.columns}}) for table in tables]
        with_rolls = [(table, chosen) for table, chosen in usable if "roll" in chosen]
        needs_group = len(with_rolls) == 1 and "group" not in with_rolls[0][1] and not _key(group_name)
        if needs_group:  # the name of a file or of its only sheet is not the name of a group
            if apply:
                raise ValueError("Which group are these students? Write its name, for example CSE 4A.")
            with_rolls = []
        for table, chosen in with_rolls:
            place = {meaning: table.columns.index(column) for meaning, column in chosen.items()}
            for number, row in enumerate(table.rows, table.first_line):
                said = {m: source_reader.text_of(row[i]) if i < len(row) else "" for m, i in place.items()}
                if not any(said.values()):
                    continue
                roll, title = re.sub(r"\s+", "", said["roll"]), (group_name or said.get("group", "") or (table.name if len(with_rolls) > 1 else "")).strip()
                email = said.get("email", "").strip().lower()
                problem = (
                    "It has no roll number." if not roll else f"'{roll}' is not a roll number: use letters, digits and - / . _ only." if not ROLL.fullmatch(roll)
                    else "Which group? Give a name for the group." if not _key(title) else f"{roll} is there twice." if roll.lower() in lists.get(_key(title), {})
                    else f"'{email}' is not an email address." if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) else "")
                if problem:
                    left_out.append({"line": number, "why": problem})
                    if not roll or not ROLL.fullmatch(roll) or not _key(title) or roll.lower() in lists.get(_key(title), {}):
                        continue
                    email = ""  # only the address is wrong
                titles.setdefault(_key(title), title)
                lists.setdefault(_key(title), {})[roll.lower()] = {"roll": roll, "name": said.get("name", "")[:100], "email": email}
        known = _Groups(self.store, tenant_id)
        found = []
        for key, students in lists.items():
            group = known.by_name.get(key)
            before = {s["roll"].lower() for s in self.students(group)} if group else set()
            if apply:
                spelled = self._spelled(group) if group else {}
                for roll, student in students.items():
                    student["roll"] = spelled.get(roll, student["roll"])
                group = group or self.store.student_groups[self.save_group(tenant_id, role, titles[key], [])["group_id"]]
                self._keep_students(group, list(students.values()))
            found.append({
                "group_id": group["group_id"] if group else None, "name": group["name"] if group else titles[key], "is_new": key not in known.by_name,
                "count": len(students), "new": len(students.keys() - before), "gone": len(before - students.keys())})
        return {
            "applied": apply, "count": sum(g["count"] for g in found), "groups": found, "left_out": left_out[:200], "left_out_count": len(left_out),
            "columns": (with_rolls or [u for u in usable if "roll" in u[1]] or [(None, {})])[0][1], "all_columns": [c for c in (with_rolls or usable)[0][0].columns if c],
            "needs_group": needs_group,
            "sample": [s for students in lists.values() for s in students.values()][:5],
        }

    def list_students(self, tenant_id: str, role: str, group_id: str) -> Dict[str, Any]:
        self._only_admin(tenant_id, role)
        group = self._group(tenant_id, group_id)
        return {**self._shown(group), "students": self.students(group)}

    def change_student(self, tenant_id: str, role: str, group_id: str, roll: str, name: str = "", email: str = "", remove: bool = False, forget: bool = False) -> Dict[str, Any]:
        """Add or change one student, or take one off the list; with `forget` also everything that was recorded."""
        self._only_admin(tenant_id, role)
        group, roll = self._group(tenant_id, group_id), re.sub(r"\s+", "", roll)
        students = {s["roll"].lower(): s for s in self.students(group)}
        if remove or forget:
            if roll.lower() not in students and not forget:
                raise ValueError(f"There is nobody with the roll number {roll} in {group['name']}.")
            student = students.pop(roll.lower(), {"roll": roll})
            roll = student["roll"]
            if forget:
                self.forget_exams(tenant_id, student, group["name"])
                self._forget(tenant_id, group_id, roll)
        else:
            if not ROLL.fullmatch(roll):
                raise ValueError(f"'{roll}' is not a roll number: use letters, digits and - / . _ only." if roll else "Give the roll number.")
            if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()):
                raise ValueError(f"'{email}' is not an email address.")
            students[roll.lower()] = {"roll": self._spelled(group).get(roll.lower(), roll), "name": name.strip()[:100], "email": email.strip().lower()}
        self._keep_students(group, list(students.values()))
        return self.list_students(tenant_id, role, group_id)

    def _forget(self, tenant_id: str, group_id: str, roll: str) -> None:
        def without(record: Dict[str, Any]) -> bool:
            marks, came = unpack(record["marks"]), _unpack_numbers(record.get("came", ""))
            if roll not in marks and roll not in came:
                return False
            marks.pop(roll, None)
            came.pop(roll, None)
            record.update(marks=pack(marks), came=_pack_numbers(came))
            return True

        for record in self.store.attendance_records.values():
            if record["tenant_id"] == tenant_id and record["group_id"] == group_id:
                without(record)
        for total in self.store.attendance_totals.values():
            if total["tenant_id"] == tenant_id and total["group_id"] == group_id:
                sums = _unpack_numbers(total["sums"])
                sums.pop(roll, None)
                total["sums"] = _pack_numbers(sums)
        for request_id in [k for k, r in self.store.attendance_requests.items() if r["tenant_id"] == tenant_id and r["group_id"] == group_id and r["roll"] == roll]:
            del self.store.attendance_requests[request_id]
        self.persistence.change_archive(tenant_id, "attendance_records", group_id, without)

    # ------------------------------------------------------------------
    # Taking attendance
    # ------------------------------------------------------------------
    def _roll_of(self, group: Dict[str, Any], email: str) -> Optional[str]:
        """The roll number of the student who signs in with this address."""
        return next((s["roll"] for s in self.students(group) if s["email"] == email or not s["email"] and s["roll"].lower() == email.partition("@")[0]), None)

    def may_take(self, role: str, email: Optional[str], ev: Dict[str, Any], option: Option) -> bool:
        if role in ADMINS:
            return True
        if role == CLASS_REPRESENTATIVE:  # a student whom the admin allows it, and only for the group they sit in
            return bool(email and self._roll_of(option.group, email.lower()))
        return role == "INSTRUCTOR" and bool(not option.teacher or email and email in (option.teacher, str(ev.get("created_by") or "").lower()))

    def is_theirs(self, email: Optional[str], ev: Dict[str, Any], options: List[Option]) -> bool:
        return bool(email) and (str(ev.get("created_by") or "").lower() == email or any(o.teacher == email for o in options))

    def _choose(self, tenant_id: str, role: str, email: Optional[str], event_id: str, group_id: Optional[str]) -> Tuple[Dict[str, Any], List[Option], Optional[Option]]:
        """The class, the groups this person may take attendance for, and the one that is meant if that is clear."""
        self._need(tenant_id, "students")
        self._need_role(role, TAKERS, "Only the teacher of a class and the admin can see its attendance.")
        ev = self.store.get_by_tenant(self.store.schedules, tenant_id, event_id)
        options = _Groups(self.store, tenant_id).options(ev)
        if not options:
            raise ValueError(f"There is no group of students for {class_title(ev)} yet. The admin adds it under Attendance.")
        mine = [o for o in options if self.may_take(role, email, ev, o)]
        if not mine and role == CLASS_REPRESENTATIVE:
            raise PermissionDeniedError("This is not a class of your own group.")
        if not mine:
            raise PermissionDeniedError(f"{options[0].course} is taught by {options[0].teacher}. Only they and the admin can see this.")
        if group_id:
            chosen = next((o for o in mine if o.group["group_id"] == group_id), None)
            if not chosen:
                raise PermissionDeniedError("This group does not belong to this class.")
            return ev, mine, chosen
        if mine[0].named:  # they sit there together: one after the other
            return ev, mine, next(iter(self._missing(event_id, mine)), mine[0])
        taken = [o for o in mine if f"{event_id}:{o.group['group_id']}" in self.store.attendance_records]
        return ev, mine, mine[0] if len(mine) == 1 else taken[0] if len(taken) == 1 else None

    def _missing(self, event_id: str, options: List[Option]) -> List[Option]:
        """The groups of a class whose attendance is not taken yet. Of groups that only might sit there, one is enough."""
        left = [o for o in options if self.store.attendance_records.get(f"{event_id}:{o.group['group_id']}", {}).get("state") != "TAKEN"]
        return left if len(left) == len(options) or options[0].named else []

    def why_not_now(self, role: str, ev: Dict[str, Any]) -> str:
        """Why this class cannot be taken or corrected now, or nothing."""
        now, days = utc_now(), ADMIN_DAYS if role in ADMINS else STUDENT_DAYS if role == CLASS_REPRESENTATIVE else TEACHER_DAYS
        if ev["status"] == "CANCELLED":
            return "This class was cancelled."
        if now < parse_iso(ev["start_time"]) - BEFORE_CLASS:
            return "This class has not begun yet."
        if now > parse_iso(ev["end_time"]) + timedelta(days=days):
            return f"This class was more than {days} day{'s' if days > 1 else ''} ago." + ("" if role in ADMINS else " The admin can correct it for 30 days.")
        return ""

    def _taken_by_a_teacher(self, role: str, email: Optional[str], event_id: str, group_id: str) -> str:
        """A student who takes attendance neither sees nor changes what the teacher has saved."""
        record = self.store.attendance_records.get(f"{event_id}:{group_id}", {})
        theirs = record.get("state") == "TAKEN" and {record.get("taken_by"), *(c["by"] for c in record.get("changes", []))} != {email}
        return "Your teacher has taken the attendance of this class." if role == CLASS_REPRESENTATIVE and theirs else ""

    def _room(self, ev: Dict[str, Any]) -> str:
        return str(self.store.spaces.get(ev["space_id"], {}).get("code") or "")

    def show(self, tenant_id: str, role: str, email: Optional[str], event_id: str, group_id: Optional[str] = None) -> Dict[str, Any]:
        """The class with its list of students, as far as this person may see it."""
        ev, options, chosen = self._choose(tenant_id, role, email, event_id, group_id)
        shown: Dict[str, Any] = {
            "event_id": event_id, "title": class_title(ev), "room": self._room(ev), "start_time": ev["start_time"], "end_time": ev["end_time"],
            "choices": [{
                "group_id": o.group["group_id"], "name": o.group["name"],
                "taken": self.store.attendance_records.get(f"{event_id}:{o.group['group_id']}", {}).get("state") == "TAKEN"} for o in options],
            "group_id": None, "group": None, "course": options[0].course, "why_not": self.why_not_now(role, ev), "students": [], "state": "OPEN",
        }
        done = self._taken_by_a_teacher(role, email, event_id, chosen.group["group_id"]) if chosen else ""
        if chosen is None or done:
            return {**shown, "why_not": done or shown["why_not"]}
        record = self.store.attendance_records.get(f"{event_id}:{chosen.group['group_id']}")
        marks, came = (unpack(record["marks"]), _unpack_numbers(record["came"])) if record else ({}, {})
        begins = parse_iso(ev["start_time"])
        students = [{
            "roll": s["roll"], "name": s["name"], "mark": marks.get(s["roll"]),
            "came_at": (begins + timedelta(minutes=came[s["roll"]][0])).isoformat() if s["roll"] in came else None,
        } for s in self.students(chosen.group)]
        shown.update(group_id=chosen.group["group_id"], group=chosen.group["name"], course=chosen.course, students=students)
        if record:
            shown.update({name: record.get(name) for name in ("state", "taken_by", "taken_at", "changes", "by_code")}, counts=self._counts(marks))
        return shown

    @staticmethod
    def _counts(marks: Dict[str, str]) -> Dict[str, int]:
        return {mark: sum(m == mark for m in marks.values()) for mark in MARKS}

    def take(
        self, tenant_id: str, role: str, email: Optional[str], event_id: str, group_id: Optional[str], marks: Dict[str, str], rest: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save who was there. Everybody needs a mark; `rest` is the one of all who are not in `marks`."""
        ev, options, chosen = self._choose(tenant_id, role, email, event_id, group_id)
        if chosen is None or not group_id and len(options) > 1:
            raise ValueError("Which group is this? Choose one.")
        problem = self.why_not_now(role, ev) or self._taken_by_a_teacher(role, email, event_id, chosen.group["group_id"])
        if problem:
            raise ValueError(problem)
        students = {s["roll"].lower(): s for s in self.students(chosen.group)}
        if not students:
            raise ValueError(f"{chosen.group['name']} has no students yet. The admin adds them under Attendance.")
        given = {}
        for roll, mark in marks.items():
            if roll.lower() not in students:
                raise ValueError(f"There is nobody with the roll number {roll} in {chosen.group['name']}.")
            given[students[roll.lower()]["roll"]] = mark
        missing = [s for s in students.values() if s["roll"] not in given]
        if missing and not rest:
            raise ValueError(f"Not marked yet: {_some([s['name'] or s['roll'] for s in missing])}.")
        given.update({s["roll"]: str(rest) for s in missing})
        saved = self._save(tenant_id, ev, chosen, given, email or role)
        return {**saved, "missing": [{"group_id": o.group["group_id"], "name": o.group["name"]} for o in self._missing(event_id, options)]}

    def _record(self, tenant_id: str, ev: Dict[str, Any], option: Option) -> Dict[str, Any]:
        """What is kept about this class and this group; made if there is nothing yet."""
        record_id = f"{ev['event_id']}:{option.group['group_id']}"
        record = self.store.attendance_records.get(record_id)
        if record is None:
            record = self.store.attendance_records[record_id] = {
                "record_id": record_id, "tenant_id": tenant_id, "event_id": ev["event_id"], "group_id": option.group["group_id"], "course": option.course,
                "space_id": ev["space_id"], "start_time": ev["start_time"], "end_time": ev["end_time"], "state": "MACHINE", "marks": {}, "came": "", "changes": [],
            }
        return record

    def _save(self, tenant_id: str, ev: Dict[str, Any], option: Option, marks: Dict[str, str], by: str) -> Dict[str, Any]:
        record = self._record(tenant_id, ev, option)
        before = unpack(record["marks"]) if record["state"] == "TAKEN" else {}
        marks = {**{roll: mark for roll, mark in before.items() if roll not in marks}, **marks}  # also of those who have left the group since
        changed = sum(before.get(roll) != mark for roll, mark in marks.items())
        if record["state"] == "TAKEN" and changed:
            record["changes"] = [*record["changes"], {"by": by, "at": iso_now(), "students": changed}][-20:]
        if record["state"] != "TAKEN":
            record.update(state="TAKEN", taken_by=by, taken_at=iso_now())
        record["marks"] = pack(marks)
        self._add_up(record, {} if record.pop("left_out", False) else before, marks)

        counts = self._counts(marks)
        there = counts["P"] + counts["L"]
        ev = self.store.schedules.get(ev["event_id"], ev)
        until = self._they_are_here(tenant_id, ev) if there else None
        if until:
            people = self._people_in(ev["event_id"])
            self.store.record_signal(ev["space_id"], "ATTENDANCE", True, until, people)
            self.store.log_occupancy(tenant_id, ev["space_id"], people, True, "ATTENDANCE")
        self.store.emit_event(tenant_id, "ATTENDANCE_TAKEN", {
            "space_id": ev["space_id"], "room": self._room(ev), "course": option.course, "group": option.group["name"], "present": there, "of": len(marks)})
        return {"event_id": ev["event_id"], "group_id": option.group["group_id"], "group": option.group["name"], "course": option.course, "state": "TAKEN", "counts": counts}

    def correct_one(self, tenant_id: str, role: str, email: Optional[str], event_id: str, group_id: str, roll: str, mark: str) -> None:
        """One mark of a class whose attendance was taken, because the student asked. Whoever calls this has asked who may."""
        ev = self.store.get_by_tenant(self.store.schedules, tenant_id, event_id)
        option = next((o for o in _Groups(self.store, tenant_id).options(ev) if o.group["group_id"] == group_id), None)
        record = self.store.attendance_records.get(f"{event_id}:{group_id}")
        problem = self.why_not_now(role, ev)
        if problem or not option or not record or roll not in unpack(record["marks"]):
            raise ValueError(problem or "The attendance of this class is not there any more.")
        self._save(tenant_id, ev, option, {roll: mark}, email or role)

    def came_with_code(self, tenant_id: str, ev: Dict[str, Any], option: Option, roll: str, at: datetime) -> None:
        """A student scanned the code in class (backend/attendance_codes.py): the same as if a machine had seen them."""
        record = self._record(tenant_id, ev, option)
        record["by_code"] = True
        if roll not in _unpack_numbers(record["came"]):
            after = int((at - parse_iso(ev["start_time"])).total_seconds() // 60)
            record["came"] = f"{record['came']} {roll}={after}".strip()
            if record["state"] == "MACHINE":
                record["marks"] = pack({**unpack(record["marks"]), roll: "L" if after > self.settings(tenant_id)["late_after"] else "P"})
        self._rooms_in_use(tenant_id, {ev["event_id"]: ev})

    def _people_in(self, event_id: str) -> int:
        """How many students are in a class, of all its groups. Where the teacher has taken attendance, that counts, otherwise what a machine saw."""
        marks = [mark for r in self.store.attendance_records.values() if r["event_id"] == event_id for mark in unpack(r["marks"]).values()]
        return sum(mark in "PL" for mark in marks)

    @staticmethod
    def _total_id(record: Dict[str, Any]) -> str:
        return f"{record['group_id']}:{_key(record['course'])}"

    def _add_up(self, record: Dict[str, Any], before: Dict[str, str], now: Dict[str, str]) -> None:
        total_id = self._total_id(record)
        total = self.store.attendance_totals.get(total_id)
        if total is None:
            total = self.store.attendance_totals[total_id] = {
                "total_id": total_id, "tenant_id": record["tenant_id"], "group_id": record["group_id"], "course": record["course"], "classes": 0, "sums": ""}
        self._shift(total, before, now)

    @staticmethod
    def _shift(total: Dict[str, Any], before: Dict[str, str], now: Dict[str, str]) -> None:
        """Take one class out of the sums as it was `before`, and put it in as it is `now`."""
        sums = _unpack_numbers(total["sums"])
        for marks, step in ((before, -1), (now, 1)):
            for roll, mark in marks.items():
                sums.setdefault(roll, [0, 0, 0, 0])[MARKS.index(mark)] += step
        total.update(classes=total["classes"] + bool(now) - bool(before), sums=_pack_numbers(sums))

    def _is_cancelled(self, record: Dict[str, Any]) -> bool:
        ev = self.store.schedules.get(record["event_id"])
        return ev["status"] == "CANCELLED" if ev else bool(record.get("left_out"))

    def _changed_since(self, tenant_id: str, group_id: str = "") -> List[Tuple[Dict[str, Any], Dict[str, str], Dict[str, str]]]:
        """
        A class can be cancelled after attendance was taken, and take place after all. The records for which the sums do not know that
        yet, with what the sums have and what they should have.
        """
        found = []
        for record in self.store.attendance_records.values():
            if record["tenant_id"] == tenant_id and group_id in ("", record["group_id"]) and record["state"] == "TAKEN":
                cancelled, marks = self._is_cancelled(record), unpack(record["marks"])
                if cancelled != bool(record.get("left_out")):
                    found.append((record, marks if cancelled else {}, {} if cancelled else marks))
        return found

    def has_cancelled(self, tenant_id: str) -> bool:
        return bool(self._changed_since(tenant_id))

    def leave_out_cancelled(self, tenant_id: str) -> int:
        """The regular round writes into the sums what every report already shows."""
        changed = self._changed_since(tenant_id)
        for record, before, now in changed:
            self._add_up(record, before, now)
            record["left_out"] = not now
        return len(changed)

    # ------------------------------------------------------------------
    # Lists and reports
    # ------------------------------------------------------------------
    def classes_of(self, tenant_id: str, day: date) -> List[Tuple[Dict[str, Any], List[Option]]]:
        """The classes of one day on campus that have a group of students. A class over midnight is also one of today as long as it is on."""
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        begins = datetime(day.year, day.month, day.day, tzinfo=zone)
        groups, now = _Groups(self.store, tenant_id), utc_now()
        found = []
        for ev in self.store.classes_between(tenant_id, begins, begins + timedelta(days=1)):
            if ev["status"] != "CANCELLED" and (parse_iso(ev["start_time"]) >= begins or begins <= now < parse_iso(ev["end_time"])):
                options = groups.options(ev)
                if options:
                    found.append((ev, options))
        return found

    def today(self, tenant_id: str, role: str, email: Optional[str], day: Optional[str] = None) -> Dict[str, Any]:
        self._need(tenant_id, "students")
        self._need_role(role, TAKERS, "Only teachers and the admin can see this.")
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        on = date.fromisoformat(day) if day else utc_now().astimezone(zone).date()
        classes = []
        for ev, options in self.classes_of(tenant_id, on):
            mine = [o for o in options if self.may_take(role, email, ev, o)]
            if not mine:
                continue
            records = [r for r in (self.store.attendance_records.get(f"{ev['event_id']}:{o.group['group_id']}") for o in mine) if r]
            taken = [r for r in records if r["state"] == "TAKEN"]
            counts = self._counts({f"{n}{roll}": mark for n, r in enumerate(taken) for roll, mark in unpack(r["marks"]).items()}) if taken else None
            missing = [o.group["name"] for o in self._missing(ev["event_id"], mine)]
            classes.append({
                "event_id": ev["event_id"], "title": class_title(ev), "course": mine[0].course, "room": self._room(ev), "start_time": ev["start_time"], "end_time": ev["end_time"],
                "group": ", ".join(o.group["name"] for o in mine if any(r["group_id"] == o.group["group_id"] for r in taken) or len(mine) == 1) or None,
                "groups": len(mine), "missing": missing, "counts": counts,
                "state": ("PARTLY" if missing else "TAKEN") if taken else "MACHINE" if records else "OPEN",
                "theirs": role not in ADMINS and self.is_theirs(email, ev, options), "why_not": self.why_not_now(role, ev),
            })
        return {"day": on.isoformat(), "classes": classes}

    def _courses_for(self, role: str, email: Optional[str], group: Dict[str, Any], totals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if role in ADMINS:
            return totals
        teachers = {_key(c["course"]): c["teacher"] for c in group["courses"]}
        return [t for t in totals if teachers.get(_key(t["course"]), "") in ("", email)]

    def _totals(self, tenant_id: str, group_id: str) -> List[Dict[str, Any]]:
        found = {total_id: dict(t) for total_id, t in self.store.attendance_totals.items() if t["tenant_id"] == tenant_id and t["group_id"] == group_id}
        for record, before, now in self._changed_since(tenant_id, group_id):
            if self._total_id(record) in found:
                self._shift(found[self._total_id(record)], before, now)
        return sorted(found.values(), key=lambda t: t["course"].lower())

    def report(self, tenant_id: str, role: str, email: Optional[str], group_id: str) -> Dict[str, Any]:
        """Everybody of a group with their percentage per course. A teacher sees only the courses they may take."""
        self._need(tenant_id, "students")
        self._need_role(role, ADMINS | {"INSTRUCTOR"}, "Only teachers and the admin can see this.")
        group = self._group(tenant_id, group_id)
        if role not in ADMINS and group["courses"] and all(c["teacher"] not in ("", email) for c in group["courses"]):
            raise PermissionDeniedError(f"You do not teach {group['name']}.")
        totals = [(t, _unpack_numbers(t["sums"])) for t in self._courses_for(role, email, group, self._totals(tenant_id, group_id))]
        students = []
        for s in self.students(group):
            per_course = {t["course"]: sums.get(s["roll"], [0, 0, 0, 0]) for t, sums in totals}
            together = [sum(values) for values in zip(*per_course.values(), strict=True)] or [0, 0, 0, 0]
            students.append({
                "roll": s["roll"], "name": s["name"], "percent": percent(together), **dict(zip(("present", "late", "excused", "absent"), together, strict=True)),
                "courses": {course: percent(sums) for course, sums in per_course.items()}})
        return {
            "group_id": group_id, "group": group["name"], "enough": self.settings(tenant_id)["enough"],
            "courses": [{"course": t["course"], "classes": t["classes"]} for t, _ in totals], "students": students}

    def course_sums(self, tenant_id: str, role: str, email: Optional[str], group_id: str) -> Dict[str, Dict[str, List[int]]]:
        """Per course of the group that this person may see: roll number -> present, late, excused, absent."""
        group = self._group(tenant_id, group_id)
        return {t["course"]: _unpack_numbers(t["sums"]) for t in self._courses_for(role, email, group, self._totals(tenant_id, group_id))}

    def my_groups(self, tenant_id: str, role: str, email: Optional[str]) -> List[Dict[str, Any]]:
        """The groups this teacher can see a report of."""
        self._need(tenant_id, "students")
        self._need_role(role, ADMINS | {"INSTRUCTOR"}, "Only teachers and the admin can see this.")
        found = [g for g in _Groups(self.store, tenant_id).all if role in ADMINS or not g["courses"] or any(c["teacher"] in ("", email) for c in g["courses"])]
        return sorted(({"group_id": g["group_id"], "name": g["name"], "count": g["count"]} for g in found), key=lambda g: g["name"].lower())

    def report_csv(self, tenant_id: str, role: str, email: Optional[str], group_id: str) -> str:
        shown = self.report(tenant_id, role, email, group_id)
        courses = [c["course"] for c in shown["courses"]]
        rows = [[s["roll"], s["name"], *(s["courses"][c] for c in courses), s["present"], s["late"], s["excused"], s["absent"], s["percent"]] for s in shown["students"]]
        return _csv([["Roll number", "Name", *(f"{c} (%)" for c in courses), "Present", "Late", "Excused", "Absent", "All (%)"], *rows])

    def register_csv(self, tenant_id: str, role: str, email: Optional[str], group_id: str, first: str, last: str, course: str = "") -> str:
        """The register as on paper: one line per student, one column per class, also from the archive."""
        shown = self.report(tenant_id, role, email, group_id)  # with the same rules about who may
        allowed = {_key(c["course"]) for c in shown["courses"]} if not course else {_key(course)} & {_key(c["course"]) for c in shown["courses"]}
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        begin, end = (datetime.combine(date.fromisoformat(day), datetime.min.time(), zone) for day in (first, last))
        end += timedelta(days=1)
        if not timedelta(0) < end - begin <= timedelta(days=367):
            raise ValueError("Choose a first and a last day, one year at most.")
        records = [r for r in self.store.attendance_records.values() if r["tenant_id"] == tenant_id and r["group_id"] == group_id]
        records += self.persistence.archived_about(tenant_id, "attendance_records", group_id, begin, end)
        records = sorted((r for r in records if r["state"] == "TAKEN" and not self._is_cancelled(r) and _key(r["course"]) in allowed and begin <= parse_iso(r["start_time"]) < end), key=lambda r: r["start_time"])
        marks = [unpack(r["marks"]) for r in records]
        head = [f"{parse_iso(r['start_time']).astimezone(zone):%d %b %Y %H:%M} {r['course']}" for r in records]
        return _csv([["Roll number", "Name", *head], *([s["roll"], s["name"], *(m.get(s["roll"], "") for m in marks)] for s in shown["students"])])

    def mine(self, tenant_id: str, email: Optional[str]) -> Dict[str, Any]:
        """A student's own attendance, found by the email address they sign in with."""
        self._need(tenant_id, "students")
        courses, classes, email = [], [], (email or "").lower()
        enough = self.settings(tenant_id)["enough"]
        for group in _Groups(self.store, tenant_id).all if email else []:
            roll = self._roll_of(group, email)
            if not roll:
                continue
            for total in self._totals(tenant_id, group["group_id"]):
                sums = _unpack_numbers(total["sums"]).get(roll)
                if sums and any(sums):
                    courses.append({
                        "group": group["name"], "group_id": group["group_id"], "roll": roll, "course": total["course"], "classes": sum(sums), "percent": percent(sums), **still_needed(sums, enough),
                        **dict(zip(("present", "late", "excused", "absent"), sums, strict=True))})
            for record in self.store.attendance_records.values():
                if record["tenant_id"] == tenant_id and record["group_id"] == group["group_id"] and record["state"] == "TAKEN" and not self._is_cancelled(record):
                    mark = unpack(record["marks"]).get(roll)
                    if mark:
                        classes.append({
                            "record_id": record["record_id"], "group_id": group["group_id"], "roll": roll, "course": record["course"], "start_time": record["start_time"], "mark": mark,
                            "can_ask": utc_now() <= parse_iso(record["end_time"]) + timedelta(days=TEACHER_DAYS)})
        classes.sort(key=lambda c: c["start_time"], reverse=True)
        return {"courses": courses, "classes": classes[:60], "enough": enough}

    def knows_name_in(self, tenant_id: str, text: str) -> bool:
        """Whether a sentence holds the name or roll number of a student, so that it is not kept and not sent anywhere."""
        if not self.is_on(tenant_id)["students"]:
            return False
        words = set(re.findall(r"[^\W_]{4,}", text.lower()))
        return any(
            words & set(re.findall(r"[^\W_]{4,}", f"{s['name']} {s['roll'] if not s['roll'].isdigit() else ''}".lower()))
            for group in _Groups(self.store, tenant_id).all for s in self.students(group))

    # ------------------------------------------------------------------
    # Smart attendance machines
    # ------------------------------------------------------------------
    def machine_saw(self, tenant_id: str, seen: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        [{"person": "21CS045", "at": time, "room": "LH-204" or None, "direction": "IN", "OUT" or None}] from a card, finger or
        face reader. A teacher's own marks are never changed by it.
        """
        settings = self.settings(tenant_id)
        if not (settings["students"] or settings["staff"]):
            raise PermissionDeniedError(_OFF)
        numbers = self.store.attendance_settings.get(tenant_id, {}).get("numbers", {})
        names = RoomNames(self.store, tenant_id)
        now = utc_now()
        good = [e["at"] for e in seen if now - timedelta(days=TEACHER_DAYS) <= e["at"] <= now + timedelta(minutes=5)]
        classes = self._classes_by_student(tenant_id, min(good), max(good)) if good and settings["students"] else {}
        used, not_used = 0, []
        for one in sorted(seen, key=lambda e: e["at"]):
            person, at, room_code = one["person"].strip(), one["at"], (one.get("room") or "").strip()
            rooms = names.find(room_code)
            room = rooms[0] if len(rooms) == 1 else None
            why = ""
            if at > now + timedelta(minutes=5):
                why = "The time is in the future. Check the clock of the machine."
            elif at < now - timedelta(days=TEACHER_DAYS):
                why = f"This is more than {TEACHER_DAYS} days ago."
            elif room_code and not room:
                why = names.which(room_code, rooms) if rooms else f"There is no room {one['room']}."
            elif settings["staff"] and person.lower() in numbers:
                email = numbers[person.lower()]
                corrected = self.store.staff_days.get(f"{tenant_id}:{self._day(tenant_id, at)}:{email}", {}).get("corrected_at")
                if corrected and at <= parse_iso(corrected):
                    why = "The admin has corrected this day since."
                else:
                    self._staff_punch(tenant_id, email, at, one.get("direction") or "", "MACHINE")
            elif settings["students"]:
                why = "" if one.get("direction") == "OUT" else self._student_came(tenant_id, classes.get(person.lower(), []), at, room["space_id"] if room else None, settings["late_after"])
            else:
                why = "Nobody has this number."
            if why:
                not_used.append({"person": person, "at": at.astimezone(campus_timezone(self.store.organizations.get(tenant_id))).isoformat(timespec="minutes"), "why": why})
            else:
                used += 1
        self._rooms_in_use(tenant_id, {ev["event_id"]: ev for one in seen for ev, _, _ in classes.get(one["person"].strip().lower(), []) if parse_iso(ev["start_time"]) <= now < parse_iso(ev["end_time"])})
        return {"used": used, "not_used": not_used[:100], "not_used_count": len(not_used)}

    def _they_are_here(self, tenant_id: str, ev: Dict[str, Any]) -> Optional[datetime]:
        """
        Attendance shows that the class takes place, so it gets its room back if that was freed (backend/live_release.py).
        Returns until when it has the room, or None: it is over, or somebody else has the room by now. The attendance is saved all the same.
        """
        if parse_iso(ev["start_time"]) <= utc_now() < parse_iso(ev["end_time"]) and ev["status"] in ("ACTIVE", "RELEASED_GHOST"):
            try:
                return self.class_is_here(tenant_id, ev)
            except ConflictError:
                return None
        return None

    def teachers(self, tenant_id: str) -> Callable[[Dict[str, Any]], List[str]]:
        """For a class: the teachers that are named for the course of its groups."""
        groups = _Groups(self.store, tenant_id) if self.is_on(tenant_id)["students"] else None
        return lambda ev: list(dict.fromkeys(o.teacher for o in groups.options(ev) if o.teacher)) if groups else []

    def _rooms_in_use(self, tenant_id: str, running: Dict[str, Dict[str, Any]]) -> None:
        """Students that a machine saw are people in the room of their class."""
        seen = {r["event_id"] for r in self.store.attendance_records.values() if r["tenant_id"] == tenant_id and r["event_id"] in running and r["state"] == "MACHINE" and unpack(r["marks"])}
        for event_id in seen:
            ev, people = self.store.schedules.get(event_id, running[event_id]), self._people_in(event_id)
            until = self._they_are_here(tenant_id, ev)
            if until is None:
                continue
            self.store.record_signal(ev["space_id"], "ATTENDANCE", True, until, people)
            self.store.log_occupancy(tenant_id, ev["space_id"], people, True, "ATTENDANCE")

    def _classes_by_student(self, tenant_id: str, first: datetime, last: datetime) -> Dict[str, List[Tuple[Dict[str, Any], Option, str]]]:
        """For each roll number the classes between two moments, earliest first. A machine sends hundreds of people at once."""
        groups, found = _Groups(self.store, tenant_id), defaultdict(list)
        rolls: Dict[str, List[str]] = {}
        for ev in self.store.classes_between(tenant_id, first, last + BEFORE_CLASS):
            for option in groups.options(ev) if ev["status"] != "CANCELLED" else ():
                if option.group["group_id"] not in rolls:
                    rolls[option.group["group_id"]] = [s["roll"] for s in self.students(option.group)]
                for roll in rolls[option.group["group_id"]]:
                    found[roll.lower()].append((ev, option, roll))
        return found

    def _student_came(self, tenant_id: str, classes: List[Tuple[Dict[str, Any], Option, str]], at: datetime, space_id: Optional[str], late_after: int) -> str:
        """Mark them in the class they came for. Returns why not, or nothing."""
        due = [c for c in classes if parse_iso(c[0]["start_time"]) - BEFORE_CLASS <= at < parse_iso(c[0]["end_time"]) and space_id in (None, c[0]["space_id"])]
        for n, (ev, option, roll) in enumerate(due):
            record = self.store.attendance_records.get(f"{ev['event_id']}:{option.group['group_id']}")
            after = int((at - parse_iso(ev["start_time"])).total_seconds() // 60)
            came = _unpack_numbers(record["came"]).get(roll) if record else None
            seen_before = came is not None
            if came is not None and abs(after - came[0]) <= SAME_READING:
                return ""  # machines send things twice; it is not about the next class
            nearly_over = parse_iso(ev["end_time"]) - at < timedelta(minutes=10)
            if n + 1 < len(due) and (seen_before or nearly_over):
                continue  # they came for the next one
            if seen_before:
                return ""
            record = self._record(tenant_id, ev, option)
            record["came"] = f"{record['came']} {roll}={after}".strip()
            if record["state"] == "MACHINE":
                record["marks"] = pack({**unpack(record["marks"]), roll: "L" if after > late_after else "P"})
                return ""
            return "Attendance for this class has been taken already. The teacher sees when they came."
        return "No class of this person is on then" + (" in this room." if space_id else ".")

    def finish_classes(self, tenant_id: str) -> int:
        """Where the institution wants it: the machine's list counts when a class is over and nobody took attendance."""
        settings = self.settings(tenant_id)
        if not (settings["students"] and settings["by_itself"]):
            return 0
        done, groups = 0, _Groups(self.store, tenant_id)
        for record in list(self.store.attendance_records.values()):
            if record["tenant_id"] != tenant_id or record["state"] != "MACHINE" or utc_now() < parse_iso(record["end_time"]) + NOBODY_TOOK_IT:
                continue
            ev = self.store.schedules.get(record["event_id"])
            option = next((o for o in groups.options(ev) if o.group["group_id"] == record["group_id"]), None) if ev and ev["status"] != "CANCELLED" else None
            if not option or not ev:
                continue
            came, students = unpack(record["marks"]), self.students(option.group)
            if len(came) < 0.2 * len(students):
                continue  # more likely the machine was off than that nobody came: the teacher decides
            self._save(tenant_id, ev, option, {s["roll"]: came.get(s["roll"], "A") for s in students}, "MACHINE")
            done += 1
        return done

    # ------------------------------------------------------------------
    # Staff
    # ------------------------------------------------------------------
    def _day(self, tenant_id: str, at: datetime) -> str:
        return at.astimezone(campus_timezone(self.store.organizations.get(tenant_id))).date().isoformat()

    def _staff_punch(self, tenant_id: str, email: str, at: datetime, direction: str, by: str) -> Dict[str, Any]:
        """Somebody came or went. Machines send things twice and late, so the day is worked out from all of its times."""
        day = self._day(tenant_id, at)
        record_id = f"{tenant_id}:{day}:{email}"
        record = self.store.staff_days.get(record_id) or {
            "record_id": record_id, "tenant_id": tenant_id, "email": email, "day": day, "over_at": (at + timedelta(days=1)).isoformat(), "times": []}
        times = [tuple(t) for t in record["times"]]
        if not any(abs((parse_iso(t[0]) - at).total_seconds()) < 60 and t[1] in ("", direction) for t in times) and len(times) < MOST_PUNCHES:
            times.append((at.isoformat(), direction, by))
        times.sort(key=lambda t: parse_iso(t[0]))
        here, came, went, before = False, None, None, None
        for when, way, _ in times:
            moment, last = parse_iso(when), before
            before = moment
            if not way and last and moment - last < TWICE:
                continue
            here = way == "IN" if way else not here  # a machine that does not know the direction: in, out, in
            if here:
                came, went = came or when, None
            else:
                went = when
        record.update(times=[list(t) for t in times], came_at=came, went_at=went)
        self.store.staff_days[record_id] = record
        return record

    @staticmethod
    def _shown_day(record: Optional[Dict[str, Any]], day: str) -> Dict[str, Any]:
        return {"day": day, **{name: (record or {}).get(name) for name in ("came_at", "went_at")}}

    def staff_here(self, tenant_id: str, role: str, email: Optional[str], here: bool) -> Dict[str, Any]:
        """Somebody of the staff says that they have come, or that they go."""
        self._need(tenant_id, "staff")
        self._need_role(role, ADMINS | set(STAFF), "Your teacher takes the attendance of students.")
        if not email:
            raise PermissionDeniedError("Please sign in first.")
        today = self._day(tenant_id, utc_now())
        record = self.store.staff_days.get(f"{tenant_id}:{today}:{email}")
        is_here = bool(record and record["came_at"] and not record["went_at"])
        if here != is_here:
            if not here and not record:
                raise ValueError("You have not said today that you came.")
            record = self._staff_punch(tenant_id, email, utc_now(), "IN" if here else "OUT", "SELF")
        return self._shown_day(record, today)

    def my_days(self, tenant_id: str, role: str, email: Optional[str]) -> Dict[str, Any]:
        self._need(tenant_id, "staff")
        self._need_role(role, ADMINS | set(STAFF), "This is for the staff.")
        today = self._day(tenant_id, utc_now())
        days = sorted((r for r in self.store.staff_days.values() if r["tenant_id"] == tenant_id and r["email"] == email and r["times"]), key=lambda r: r["day"], reverse=True)
        return {"today": self._shown_day(next((r for r in days if r["day"] == today), None), today), "days": [self._shown_day(r, r["day"]) for r in days]}

    def staff_today(self, tenant_id: str, role: str, day: Optional[str] = None) -> Dict[str, Any]:
        """Everybody of the staff, and who has come. For the admin and the facility manager."""
        self._need(tenant_id, "staff")
        self._need_role(role, ADMINS | {"FACILITY_MANAGER"}, "Only the admin and the facility manager can see who of the staff is here.")
        day = date.fromisoformat(day).isoformat() if day else self._day(tenant_id, utc_now())
        numbers = {email: number for number, email in self.store.attendance_settings.get(tenant_id, {}).get("numbers", {}).items()}
        people = []
        for m in self.members(tenant_id):
            if m["role"] in STAFF and m.get("status") == "ACTIVE":
                email = m["email"].lower()
                shown = self._shown_day(self.store.staff_days.get(f"{tenant_id}:{day}:{email}"), day)
                people.append({**shown, "email": email, "name": m.get("display_name") or email, "role": m["role"], **({"number": numbers.get(email, "")} if role in ADMINS else {})})
        people.sort(key=lambda p: (p["came_at"] is None, str(p["name"]).lower()))
        return {"day": day, "people": people, "here": sum(bool(p["came_at"] and not p["went_at"]) for p in people), "came": sum(bool(p["came_at"]) for p in people)}

    def correct_staff_day(self, tenant_id: str, role: str, email: str, day: str, came: str, went: str) -> Dict[str, Any]:
        """The admin sets when somebody came and went, as 09:05 on the campus clock. Both empty: they were not here."""
        self._need(tenant_id, "staff")
        self._need_role(role, ADMINS, "Only the admin can correct this.")
        email, on = email.strip().lower(), date.fromisoformat(day)
        day = on.isoformat()
        if not any(m["email"].lower() == email for m in self.members(tenant_id)):
            raise ValueError("Nobody with this email address is on the list of people.")
        zone, today = campus_timezone(self.store.organizations.get(tenant_id)), utc_now()
        if not today - timedelta(days=ADMIN_DAYS) <= datetime.combine(on, datetime.min.time(), zone) <= today:
            raise ValueError(f"Only the last {ADMIN_DAYS} days can be corrected.")
        times = []
        for text, way in ((came, "IN"), (went, "OUT")):
            if text:
                try:
                    times.append((datetime.combine(on, datetime.strptime(text, "%H:%M").time(), zone), way))
                except ValueError:
                    raise ValueError(f"'{text}' is not a time. Write it like 09:30.") from None
        if went and not came or len(times) == 2 and times[0][0] >= times[1][0]:
            raise ValueError("Give the time they came, and after it the time they went.")
        if times and times[-1][0] > today:
            raise ValueError(f"{times[-1][0]:%H:%M} has not come yet.")
        # The day is kept also when nobody came, so that a machine that sends its list later does not undo this.
        record_id = f"{tenant_id}:{day}:{email}"
        self.store.staff_days[record_id] = {
            "record_id": record_id, "tenant_id": tenant_id, "email": email, "day": day, "times": [], "came_at": None, "went_at": None,
            "over_at": datetime.combine(on + timedelta(days=1), datetime.min.time(), zone).isoformat(), "corrected_at": iso_now()}
        for at, way in times:
            self._staff_punch(tenant_id, email, at, way, "ADMIN")
        return self._shown_day(self.store.staff_days[record_id], day)

    def set_numbers(self, tenant_id: str, role: str, numbers: Dict[str, str]) -> Dict[str, Any]:
        """Which number a machine sends for whom: {"E-17": "asha@college.example"}."""
        self._need_role(role, ADMINS, "Only the admin can change this.")
        self._need(tenant_id, "staff")
        known = {m["email"].lower() for m in self.members(tenant_id)}
        clean = {}
        for number, email in numbers.items():
            number, email = number.strip().lower(), email.strip().lower()
            if not number or not email:
                continue
            if email not in known:
                raise ValueError(f"{email} is not on the list of people.")
            if number in clean:
                raise ValueError(f"The number {number} is there twice.")
            clean[number] = email
        record = self.store.attendance_settings[tenant_id]
        record["numbers"] = clean
        return {"numbers": clean}

    def staff_csv(self, tenant_id: str, role: str, month: str) -> str:
        """One line per person and day of a month (2027-01), also from the archive."""
        self._need(tenant_id, "staff")
        self._need_role(role, ADMINS, "Only the admin can download this.")
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
            raise ValueError("Give the month like 2027-01.")
        zone = campus_timezone(self.store.organizations.get(tenant_id))
        begin = datetime(int(month[:4]), int(month[5:]), 1, tzinfo=zone)
        records = [r for r in self.store.staff_days.values() if r["tenant_id"] == tenant_id]
        records += self.persistence.archived_about(tenant_id, "staff_days", "", begin - timedelta(days=1), begin + timedelta(days=33))
        names = {m["email"].lower(): m.get("display_name") or "" for m in self.members(tenant_id)}

        def clock(text: Optional[str]) -> str:
            return f"{parse_iso(text).astimezone(zone):%H:%M}" if text else ""

        rows = []
        for r in sorted((r for r in records if r["day"].startswith(month) and r["times"]), key=lambda r: (r["email"], r["day"])):
            hours = (parse_iso(r["went_at"]) - parse_iso(r["came_at"])).total_seconds() / 3600 if r["came_at"] and r["went_at"] else None
            rows.append([names.get(r["email"], ""), r["email"], r["day"], clock(r["came_at"]), clock(r["went_at"]), f"{hours:.1f}" if hours is not None else "",
                         {"SELF": "themselves", "MACHINE": "machine", "ADMIN": "admin"}.get(r["times"][-1][2], "") if r["times"] else ""])
        return _csv([["Name", "Email", "Day", "First in", "Last out", "Hours between", "Noted by"], *rows])
