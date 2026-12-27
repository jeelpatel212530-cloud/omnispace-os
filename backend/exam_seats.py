"""
What an exam plan needs to know about single students, and what it says about them: who needs more time or a step-free room, who
sits where, and the exams of one student.

The lists of students belong to attendance (backend/attendance.py), so the rules for them hold here too: they are only stored
encrypted, the platform's own team never gets them, and there is nothing without attendance being switched on. A plan itself holds
numbers only. Who sits where is worked out from the lists, and written down (encrypted) when the plan is published, so that a seat
does not change because somebody joins the group later.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Dict, List, Optional, Set

from backend.attendance import ADMINS, Attendance, _key
from backend.core import ConflictError, OmniSpaceStore, PermissionDeniedError
from backend.exams import MOST_EXTRA, ExamPlanner

LABEL = "exam-seats"
Student = Dict[str, str]


def who_is(student: Student, group: str) -> str:
    """
    The same for one student in every list. A roll number alone is not enough: in many institutions every section begins at 1 again.
    So the name counts too, or the address. A short number with neither of them is only taken for the same person within one group.
    """
    roll = student["roll"].lower()
    more = _key(student.get("name")) or student.get("email", "").lower()
    return f"{roll}|{more}" if more else roll if len(roll) > 3 else f"{roll}|{group}"


class ExamSeats:
    def __init__(self, store: OmniSpaceStore, attendance: Attendance, planner: ExamPlanner) -> None:
        self.store, self.attendance, self.planner = store, attendance, planner

    def _lists(self, tenant_id: str) -> Dict[str, Dict[str, Student]]:
        """The students of each group that has a list, by who_is(). Nothing while attendance is off."""
        if not self.attendance.is_on(tenant_id)["students"]:
            return {}
        return {key: {who_is(s, key): s for s in self.attendance.students(g)} for g in self.store.student_groups.values() if g["tenant_id"] == tenant_id and g.get("students") for key in [_key(g["name"])]}

    def rolls(self, tenant_id: str) -> Dict[str, Set[str]]:
        return {group: set(students) for group, students in self._lists(tenant_id).items()}

    # -- who needs something --------------------------------------------
    def needs(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        kept = self.store.exam_needs.get(tenant_id)
        return self.attendance.vault.decrypt_tenant_json(tenant_id, kept["students"]) if kept and self.attendance.is_on(tenant_id)["students"] else {}

    def list_needs(self, tenant_id: str, role: str) -> Dict[str, Any]:
        self.attendance._only_admin(tenant_id, role)
        titles = {_key(g["name"]): g["name"] for g in self.store.student_groups.values() if g["tenant_id"] == tenant_id}
        known = {who: (s, titles[group]) for group, students in self._lists(tenant_id).items() for who, s in students.items()}
        nobody = ({"roll": "", "name": "No longer on a list"}, "")
        found = [{"id": who, "roll": s["roll"] or who.partition("|")[0], "name": s["name"], "group": group, **need} for who, need in self.needs(tenant_id).items() for s, group in [known.get(who, nobody)]]
        return {"students": sorted(found, key=lambda s: (s["group"], s["roll"]))}

    def change_need(self, tenant_id: str, role: str, roll: str, group: str, extra: int, step_free: bool, remove: bool) -> Dict[str, Any]:
        self.attendance._only_admin(tenant_id, role)
        roll, needs = roll.strip().lower(), self.needs(tenant_id)
        if remove:
            needs.pop(roll, None)  # here it is the "id" from list_needs()
        else:
            meant = {who for key, students in self._lists(tenant_id).items() if _key(group) in ("", key) for who, s in students.items() if s["roll"].lower() == roll}
            if not meant:
                raise ValueError("No student with this roll number is on a list.")
            if len(meant) > 1:
                raise ValueError("Several students have this roll number. Say which group you mean.")
            if not 0 <= extra <= MOST_EXTRA:
                raise ValueError(f"Give 0 to {MOST_EXTRA} minutes more.")
            needs[meant.pop()] = {"extra": extra, "step_free": step_free}
        self._keep(tenant_id, needs)
        return self.list_needs(tenant_id, role)

    def _keep(self, tenant_id: str, needs: Dict[str, Dict[str, Any]]) -> None:
        if needs:
            self.store.exam_needs[tenant_id] = {"tenant_id": tenant_id, "students": self.attendance.vault.encrypt_tenant_json(tenant_id, needs, "exam-needs")}
        else:
            self.store.exam_needs.pop(tenant_id, None)

    def forget(self, tenant_id: str, student: Student, group: str) -> None:
        """Everything about one student. Without a name (they are on no list any more) they are found by group and roll number."""
        who, roll, group, needs = who_is(student, _key(group)), student["roll"].lower(), _key(group), self.needs(tenant_id)
        if needs.pop(who, None):
            self._keep(tenant_id, needs)
        def is_them(seat: List[str], groups: Set[str]) -> bool:
            return seat[0] == who or not student.get("name") and seat[1].lower() == roll and group in groups
        for plan in self.store.exam_plans.values():
            if plan["tenant_id"] == tenant_id and plan.get("seats"):
                seats = self.attendance.vault.decrypt_tenant_json(tenant_id, plan["seats"])
                sit = {e["exam_id"]: set(map(_key, e["groups"])) for e in plan["exams"]}
                left = {e: {"rooms": [[["", ""] if is_them(one, sit[e]) else one for one in room] for room in s["rooms"]], "without": [one for one in s["without"] if not is_them(one, sit[e])]} for e, s in seats.items()}
                if left != seats:
                    plan["seats"] = self.attendance.vault.encrypt_tenant_json(tenant_id, left, LABEL)

    def forget_all(self, tenant_id: str) -> None:
        self.store.exam_needs.pop(tenant_id, None)
        for plan in self.store.exam_plans.values():
            if plan["tenant_id"] == tenant_id and plan.get("seats"):
                plan["seats"] = None

    # -- who sits where ---------------------------------------------------
    def _seats(self, plan: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """For each exam who sits in each of its rooms, as [who_is, roll number] in the order of the seats, and those for whom there is none."""
        tenant_id = plan["tenant_id"]
        lists, needs, found = self._lists(tenant_id), self.needs(tenant_id), {}
        for s in plan["result"]["sittings"]:
            seen: Set[str] = set()
            groups: List[deque[List[str]]] = []
            for group in dict.fromkeys(map(_key, s["groups"])):
                mine = [[who, st["roll"]] for who, st in lists.get(group, {}).items() if who not in seen]
                seen |= {who for who, _ in mine}
                groups.append(deque(mine))
            if not seen:
                continue
            mixed: List[List[str]] = []
            while any(groups):  # neighbours come from different groups as long as there are any
                mixed += [g.popleft() for g in groups if g]
            special = [one for one in mixed if one[0] in needs]
            others = [one for one in mixed if one[0] not in needs]
            if not special and all(room.get("own") for room in s["rooms"]):  # everybody has more time, so nobody had to be named
                special, others = others, []
            rooms: List[List[List[str]]] = [[] for _ in s["rooms"]]
            for own, waiting in ((True, special), (False, others)):
                here = [n for n, room in enumerate(s["rooms"]) if bool(room.get("own")) == own]
                for most in ("students", "seats"):  # as planned, and if the list has become longer, also on the seats that were left over
                    for n in here:
                        more = s["rooms"][n][most] - len(rooms[n])
                        rooms[n] += waiting[:max(0, more)]
                        del waiting[:max(0, more)]
            found[s["exam_id"]] = {"rooms": rooms, "without": special + others}
        return found

    def sealed(self, plan: Dict[str, Any]) -> Any:
        """For a plan that is being published."""
        seats = self._seats(plan)
        return self.attendance.vault.encrypt_tenant_json(plan["tenant_id"], seats, LABEL) if seats else None

    def _of(self, plan: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        if plan["status"] == "PUBLISHED":
            return self.attendance.vault.decrypt_tenant_json(plan["tenant_id"], plan["seats"]) if plan.get("seats") else {}
        return self._seats(plan)

    def show(self, tenant_id: str, role: str, email: Optional[str], plan_id: str) -> Dict[str, Any]:
        """
        The lists for the doors and the tables. The admin gets all of them, and whoever looks after a room gets the list of that room.
        The facility manager plans the exams, but gets no students here either.
        """
        self.attendance._need(tenant_id, "students")
        plan = self.planner._plan(tenant_id, plan_id)
        me, everything = (email or "").lower(), role in ADMINS
        if not everything and (role != "INSTRUCTOR" or plan["status"] != "PUBLISHED"):
            raise PermissionDeniedError("Only the admin, and whoever looks after a room, can see who sits there.")
        if not plan.get("result"):
            raise ConflictError("Work the plan out first.")
        names = {who: s["name"] for students in self._lists(tenant_id).values() for who, s in students.items()}
        seats, per_row, exams = self._of(plan), plan["settings"].get("per_row", 6), []
        for s in self.planner._as_it_is(plan)["result"]["sittings"]:
            known, rooms = seats.get(s["exam_id"]), []
            for n, room in enumerate(s["rooms"]):
                if everything or me in room["invigilators"]:
                    here = known["rooms"][n] if known and n < len(known["rooms"]) else []
                    rooms.append({
                        "code": room["code"], "students": room["students"], "own": bool(room.get("own")), "end_time": room.get("end_time") or s["end_time"], "cancelled": bool(room.get("cancelled")),
                        "seats": [{"seat": _seat(i, per_row), "roll": roll, "name": names.get(who, "")} for i, (who, roll) in enumerate(here) if roll]})
            if rooms:
                exams.append({**{k: s[k] for k in ("exam_id", "code", "title", "groups", "start_time", "end_time")}, "rooms": rooms, "has_list": bool(known),
                              "without": [roll for _, roll in known["without"]] if known and everything else []})
        return {"name": plan["name"], "exams": exams}

    def mine(self, tenant_id: str, email: Optional[str]) -> Dict[str, Any]:
        """The exams of a student in the plans that are published, found by the address they sign in with."""
        self.attendance._need(tenant_id, "students")
        me = (email or "").lower()
        mine: Dict[str, Set[str]] = {}
        for group, students in self._lists(tenant_id).items() if me else ():
            who = next((who for who, s in students.items() if s["email"] == me or not s["email"] and s["roll"].lower() == me.partition("@")[0]), None)
            if who:
                mine[group] = {who}
        found = []
        for plan in self.store.exam_plans.values() if mine else ():
            if plan["tenant_id"] != tenant_id or plan["status"] != "PUBLISHED":
                continue
            seats, per_row = self._of(plan), plan["settings"].get("per_row", 6)
            for s in self.planner._as_it_is(plan)["result"]["sittings"]:
                i_am = set().union(*(mine.get(_key(g), set()) for g in s["groups"]))
                if not i_am:
                    continue
                place = next(((s["rooms"][n], _seat(i, per_row)) for n, room in enumerate(seats.get(s["exam_id"], {}).get("rooms", [])) for i, one in enumerate(room) if one[0] in i_am), None)
                found.append({
                    "plan": plan["name"], "code": s["code"], "title": s["title"], "start_time": s["start_time"], "end_time": (place[0].get("end_time") if place else None) or s["end_time"],
                    "room": place[0]["code"] if place else "", "seat": place[1] if place else "", "cancelled": bool(place[0].get("cancelled") if place else s.get("cancelled")),
                    "rooms": [room["code"] for room in s["rooms"] if not room.get("own")] if not place else []})
        return {"exams": sorted(found, key=lambda e: e["start_time"])}


def _seat(place: int, per_row: int) -> str:
    return f"Row {place // per_row + 1}, seat {place % per_row + 1}"
