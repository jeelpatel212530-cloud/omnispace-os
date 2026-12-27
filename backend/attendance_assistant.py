"""
The assistant's part about attendance: "All present except 12, 15 and 31". It says what it understood and saves only after
"yes". Nothing of this goes to a cloud model, and what was said is not kept (see backend/assistant.py, `private`).
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend import attendance_reading as hearing
from backend.assistant import Answer, Asked, Rooms
from backend.assistant_reading import CLEAR_YES
from backend.attendance import ADMINS, STAFF, Attendance, Option, _some, pack, percent, unpack
from backend.attendance_reading import CLOCK, Heard, Pupils
from backend.attendance_trends import BY, Trends
from backend.core import OmniSpaceStore, PermissionDeniedError, campus_timezone, parse_iso, utc_now
from backend.extra_rights import CLASS_REPRESENTATIVE, current_rights, role_for

SCREEN = "/api/v1/attendance/"  # the platform team has no access to this address, so none here either
NO = re.compile(r"^(?:no|nope|cancel|stop|don'?t|do\s+not|wrong|nahi|forget\s+it|leave\s+it|discard)\b(?!\s+(?:one|body))")
STAFF_WORDS = re.compile(r"\b(?:staff|teachers?|faculty|employees|colleagues|instructors?)\b")
STRONG = re.compile(r"\b(?:attendance|absent(?:ees?)?|roll\s*(?:no|number|call)|clock\s+(?:in|out)|punch\s+(?:in|out))\b")

ClassAndGroup = Tuple[Dict[str, Any], Option]


class AttendanceAssistant:
    def __init__(self, store: OmniSpaceStore, vault: Any, attendance: Attendance, trends: Optional[Trends] = None) -> None:
        self.store = store
        self.vault = vault
        self.attendance = attendance
        self.trends = trends or Trends(attendance)

    # -- what the next message completes: encrypted, because it holds roll numbers and names --
    def seal(self, tenant_id: str, content: Dict[str, Any]) -> Dict[str, Any]:
        return self.vault.encrypt_tenant_json(tenant_id, content, "attendance-draft")

    def open(self, tenant_id: str, sealed: Any) -> Dict[str, Any]:
        try:
            return dict(self.vault.decrypt_tenant_json(tenant_id, sealed))
        except Exception:  # the institution changed its key in between: start again
            return {}

    def names_a_student(self, a: Asked, text: str) -> bool:
        return (a.role in ADMINS or a.role in STAFF or "take_attendance" in current_rights()) and self.attendance.knows_name_in(a.tenant_id, text)

    # ------------------------------------------------------------------
    def answer(self, a: Asked, text: str, draft: Optional[Dict[str, Any]], only_read: bool, on_screen: Callable[[str], bool]) -> Optional[Answer]:
        """The answer, or None if this is not about attendance."""
        try:
            found = self._answer(a, text, draft or {}, only_read, on_screen)
        except PermissionDeniedError as exc:
            found = Answer(str(exc), "access_check", "RBAC_DENIED", refused=True)
        except ValueError as exc:
            found = Answer(str(exc), "attendance")
        if found:
            found.private = True
        return found

    def _answer(self, a: Asked, text: str, draft: Dict[str, Any], only_read: bool, on_screen: Callable[[str], bool]) -> Optional[Answer]:
        said = hearing.plain(text)
        if draft and CLEAR_YES.match(said) and draft.get("marks"):
            return Answer("Please finish your sentence. Nothing was saved.", "attendance") if only_read else self._save(self._taking(a), draft)
        if draft and NO.match(said):
            return Answer("All right, nothing was saved.", "attendance", "CANCELLED_ACTION")
        names = self._names(a)
        heard = hearing.hear(text, names)
        on = self.attendance.is_on(a.tenant_id)
        rooms = Rooms(self.store, a.tenant_id)
        if draft and (not heard or heard.kind == "TAKE" and not heard.all_said):
            added = hearing.more(text, draft.get("last") or "A", names)
            if draft.get("which") and (not added or not added.named or not hearing._MARK.search(said)):
                heard = Heard(**draft["which"])  # only the class was missing
            elif added and not a_question(said) and self._all_known(a, draft, added):
                heard = added
        if not heard:
            return None
        if heard.kind in ("WHO", "HOW_MANY") and rooms.named(text) and not STRONG.search(said):
            return None  # "how many people are in A101?" is about the room
        about_staff = heard.kind in ("STAFF_IN", "STAFF_OUT") or heard.kind == "MINE" and a.role in STAFF or bool(STAFF_WORDS.search(said)) and heard.kind in ("WHO", "HOW_MANY")
        if not on["staff" if about_staff else "students"]:
            if heard.kind in ("WHO", "HOW_MANY", "START") and not STRONG.search(said):
                return None
            raise PermissionDeniedError("Attendance is switched off for this institution. Its admin can switch it on under Attendance.")
        if not on_screen(SCREEN):
            raise PermissionDeniedError("Attendance is only for the institution itself. The platform team can never see it.")
        if heard.kind == "NOTHING":
            return Answer("All right, nothing was changed.", "attendance", "CANCELLED_ACTION")
        if about_staff:
            return self._staff(a, heard, only_read)
        if heard.kind == "MINE":
            return self._mine(a)
        if heard.kind in ("BELOW", "COMPARE", "OVER_TIME"):
            return self._many(replace(a, role=role_for("see_attendance", a.role)), heard, hearing.plain(text))
        a = self._taking(a)
        if a.role not in ADMINS and a.role not in ("INSTRUCTOR", CLASS_REPRESENTATIVE):
            raise PermissionDeniedError(
                "Your teacher takes the attendance. You can ask 'What is my attendance?'" if a.role == "STANDARD_USER" else "Only the teacher of a class and the admin can see its attendance.")
        chosen = self._class(a, said, rooms, draft, heard)
        if isinstance(chosen, Answer):
            return chosen
        if heard.kind == "START":
            return self._start(a, chosen)
        if heard.kind == "TAKE":
            return self._propose(a, chosen, heard, draft)
        return self._who(a, chosen, heard, names, text)

    @staticmethod
    def _taking(a: Asked) -> Asked:
        """With what the admin has allowed or forbidden this person on top of their basic role."""
        return replace(a, role=role_for("take_attendance", a.role))

    # -- which class ------------------------------------------------------
    def _names(self, a: Asked) -> List[str]:
        """Courses, groups and rooms, so that 'CSE 4A' is not taken for the roll number 4A."""
        groups = [g for g in self.store.student_groups.values() if g["tenant_id"] == a.tenant_id]
        codes = [str(s["code"]) for s in self.store.spaces.values() if s["tenant_id"] == a.tenant_id]
        return [c["course"] for g in groups for c in g["courses"]] + [g["name"] for g in groups] + codes

    def _label(self, a: Asked, chosen: ClassAndGroup) -> str:
        ev, option = chosen
        zone = campus_timezone(a.org)
        day = parse_iso(ev["start_time"]).astimezone(zone)
        when = f"{day:%H:%M} to {parse_iso(ev['end_time']).astimezone(zone):%H:%M}"
        return f"{option.course}, {option.group['name']}, {when}" + ("" if day.date() == a.now.date() else f" on {day:%a} {day.day} {day:%b}")

    def _class(self, a: Asked, said: str, rooms: Rooms, draft: Dict[str, Any], heard: Heard) -> Any:
        """The class that is meant: the one named, or else the one that is on, or the last one of today."""
        now = utc_now()

        def of_day(back: int) -> List[ClassAndGroup]:
            day = (a.now - timedelta(days=back)).date()
            return [
                (ev, o) for ev, options in self.attendance.classes_of(a.tenant_id, day) for o in options
                if self.attendance.may_take(a.role, a.email, ev, o) and parse_iso(ev["start_time"]) - timedelta(minutes=15) <= now]

        def is_said(name: str) -> bool:
            return bool(re.search(rf"(?<!\w){re.escape(hearing.plain(name))}(?!\w)", said))

        def fits(found: List[ClassAndGroup]) -> List[ClassAndGroup]:
            for part in (lambda ev, o: is_said(o.course), lambda ev, o: is_said(o.group["name"]), lambda ev, _o: ev["space_id"] in named_rooms, lambda ev, _o: hour == parse_iso(ev["start_time"]).astimezone(campus_timezone(a.org)).hour):
                some = [c for c in found if part(*c)]
                found = some or found
            return found

        named_rooms = {r["space_id"] for r in rooms.named(said)}
        clock = CLOCK.search(said)
        hour = (int(clock[1]) % 12 + (12 if clock[3].startswith("p") or clock[3].startswith("o") and int(clock[1]) < 7 else 0)) if clock else -1
        course = next((g_c for g_c in {c["course"] for g in self.store.student_groups.values() if g["tenant_id"] == a.tenant_id for c in g["courses"]} if is_said(g_c)), None)
        today = of_day(0)
        if draft.get("event_id") and not course:  # still about the same class
            same = [c for back in range(8) for c in (today if back == 0 else of_day(back)) if c[0]["event_id"] == draft["event_id"] and c[1].group["group_id"] == draft["group_id"]]
            if same:
                return same[0]
        found = fits(today)
        if course and not any(is_said(o.course) for _, o in found):
            found = []
            for back in range(1, 8) if heard.kind in ("WHO", "HOW_MANY") else ():
                found = [c for c in of_day(back) if is_said(c[1].course)]
                if found:
                    found = fits(found)[-1:]
                    break
            if not found:
                raise ValueError(f"There is no class of {course} that has begun today and that is yours.")
        if not found:
            raise ValueError("None of your classes has begun today. You can also choose the class under Attendance.")
        running = [c for c in found if now < parse_iso(c[0]["end_time"])]
        last = max(parse_iso(c[0]["end_time"]) for c in found)
        found = running or [c for c in found if parse_iso(c[0]["end_time"]) == last]
        if len(found) > 1:
            theirs = [c for c in found if self.attendance.is_theirs(a.email, c[0], [c[1]])]
            found = theirs or found
        if len(found) > 1:
            if len({c[0]["event_id"] for c in found}) == 1:
                choice = " or ".join(c[1].group["name"] for c in found[:6])
                question = f"Which group is this in {found[0][1].course}: {choice}?"
            else:
                choice = " or ".join(f"{o.course} in {rooms_code(self.store, ev)}" + (f" ({o.group['name']})" if sum(x[1].course == o.course for x in found) > 1 else "") for ev, o in found[:6])
                question = f"Which class: {choice}?"
            return self._wait(a, question, {"which": {"kind": heard.kind, "rest": heard.rest, "named": heard.named, "text": heard.text, "all_said": heard.all_said}})
        return found[0]

    def _wait(self, a: Asked, text: str, draft: Dict[str, Any], **more: Any) -> Answer:
        return Answer(text, "attendance", waiting=True, remember=self.seal(a.tenant_id, draft), **more)

    # -- taking it ----------------------------------------------------------
    def _all_known(self, a: Asked, draft: Dict[str, Any], heard: Heard) -> bool:
        """Whether everybody in a short addition like '15 too' is in the group; otherwise it was about something else."""
        group = self.store.student_groups.get(str(draft.get("group_id")))
        if heard.rest == "P" and heard.all_said or hearing._MARK.search(heard.text):
            return True
        pupils = Pupils(self.attendance.students(group)) if group else None
        return bool(pupils) and all(not pupils.find(one)[1] for ones in heard.named.values() for one in ones)  # type: ignore[union-attr]

    def _now(self, a: Asked, chosen: ClassAndGroup) -> Dict[str, Any]:
        ev, option = chosen
        return self.attendance.show(a.tenant_id, a.role, a.email, ev["event_id"], option.group["group_id"])

    def _start(self, a: Asked, chosen: ClassAndGroup) -> Answer:
        shown = self._now(a, chosen)
        if shown["why_not"]:
            raise ValueError(shown["why_not"])
        if not shown["students"]:
            raise ValueError(f"{shown['group']} has no students yet. The admin adds them under Attendance.")
        ui = {"type": "open_class", "event_id": shown["event_id"], "group_id": shown["group_id"], "label": shown["course"]}
        draft = {"event_id": shown["event_id"], "group_id": shown["group_id"]}
        label = self._label(a, chosen)
        if shown["state"] == "MACHINE":
            marks = {s["roll"]: s["mark"] or "A" for s in shown["students"]}
            return self._wait(a, f"{label}. From the machine: {self._in_words(shown['students'], marks)} Save it?", {**draft, "marks": pack(marks), "last": "A"}, ui_action=ui)
        if shown["state"] == "TAKEN":
            marks = {s["roll"]: s["mark"] for s in shown["students"] if s["mark"]}
            return self._wait(a, f"{label} is taken already: {self._in_words(shown['students'], marks)} Tell me what to correct.", draft, ui_action=ui)
        return self._wait(a, f"{label}, {len(shown['students'])} students. Who is absent? Say for example 'All present except 12 and 15'.", draft, ui_action=ui)

    def _propose(self, a: Asked, chosen: ClassAndGroup, heard: Heard, draft: Dict[str, Any]) -> Answer:
        """Work out everybody's mark, and ask before anything is saved."""
        shown = self._now(a, chosen)
        if shown["why_not"]:
            raise ValueError(shown["why_not"])
        students = shown["students"]
        if not students:
            raise ValueError(f"{shown['group']} has no students yet. The admin adds them under Attendance.")
        pupils = Pupils(students)
        marks: Dict[str, str] = {}
        if draft.get("marks") and draft.get("event_id") == shown["event_id"] and draft.get("group_id") == shown["group_id"]:
            marks = unpack(draft["marks"])
        elif shown["state"] in ("TAKEN", "MACHINE"):
            marks = {s["roll"]: s["mark"] or "A" for s in students}
        if heard.all_said or not marks:
            marks = {s["roll"]: heard.rest or "P" for s in students}
        unclear, last = [], "A"
        for mark, people in heard.named.items():
            for one in people:
                roll, why = pupils.find(one)
                if roll:
                    marks[roll], last = mark, mark
                else:
                    unclear.append(why)
        if unclear:
            raise ValueError(f"{' '.join(unclear[:3])} Nothing was saved. Please say it again with the roll number.")
        new = {"event_id": shown["event_id"], "group_id": shown["group_id"], "marks": pack(marks), "last": last}
        return self._wait(a, f"{self._label(a, chosen)}: {self._in_words(students, marks)} Save it?", new)

    @staticmethod
    def _in_words(students: List[Dict[str, Any]], marks: Dict[str, str]) -> str:
        there = [s for s in students if marks.get(s["roll"])]
        parts, names = [], []
        for mark, word in hearing.MARKS.items():
            ones = [f"{s['name']} ({s['roll']})" if s["name"] else s["roll"] for s in there if marks[s["roll"]] == mark]
            if ones:
                parts.append(f"{len(ones)} {word}")
                if mark != "P" and len(ones) < max(2, len(there)):
                    names.append(f"{word.capitalize()}: {_some(ones, 10)}.")
        if len(parts) == 1:
            return f"all {len(there)} {parts[0].split(' ')[1]}."
        return ", ".join(parts) + ". " + " ".join(names)

    def _save(self, a: Asked, draft: Dict[str, Any]) -> Answer:
        done = self.attendance.take(a.tenant_id, a.role, a.email, draft["event_id"], draft["group_id"], unpack(draft["marks"]))
        counts = ", ".join(f"{n} {hearing.MARKS[mark]}" for mark, n in done["counts"].items() if n)
        still = f" {_some([g['name'] for g in done['missing']])} of this class is not taken yet." if done["missing"] else ""
        return Answer(f"Saved: {done['course']}, {done['group']}, {counts}.{still}", "attendance", "ATTENDANCE_TAKEN", changed=True)

    # -- questions ----------------------------------------------------------
    def _who(self, a: Asked, chosen: ClassAndGroup, heard: Heard, names: List[str], text: str) -> Answer:
        shown, label = self._now(a, chosen), self._label(a, chosen)
        if shown["state"] == "OPEN" or not shown["students"]:
            return Answer(f"Attendance for {label} has not been taken yet.", "attendance")
        marks = {s["roll"]: s["mark"] for s in shown["students"] if s["mark"]}
        about = hearing.more(re.sub(r"\b(?:who|whom|which|is|was|were|are|did|not|missing|students?)\b", " ", hearing.plain(text)), "A", names)
        people = [one for ones in (about.named if about else {}).values() for one in ones]
        if len(people) == 1:
            roll, why = Pupils(shown["students"]).find(people[0])
            if roll:
                name = next(s["name"] for s in shown["students"] if s["roll"] == roll) or "Roll number"
                return Answer(f"{name} ({roll}) is {hearing.MARKS.get(marks.get(roll) or '', 'not marked yet')} in {label}.", "attendance")
        start = "From the machine, not confirmed yet: " if shown["state"] == "MACHINE" else ""
        return Answer(f"{label}. {start}{self._in_words(shown['students'], marks)}".strip(), "attendance")

    def _many(self, a: Asked, heard: Heard, said: str) -> Answer:
        """Questions about many classes: who is below the limit, which department is lower, how it goes on."""
        groups = self.attendance.my_groups(a.tenant_id, a.role, a.email)
        named = [g for g in groups if re.search(rf"(?<!\w){re.escape(hearing.plain(g['name']))}(?!\w)", said)]
        if heard.kind == "BELOW":
            number = re.search(r"(\d{1,3})\s*(?:%|per\s*cent|percent)", said)
            low, limit = [], 0
            for g in named or groups:
                report = self.attendance.report(a.tenant_id, a.role, a.email, g["group_id"])
                limit = int(number[1]) if number else report["enough"]
                low += [(s["percent"], f"{s['name'] or s['roll']} ({s['roll']}, {g['name']}) {s['percent']}%") for s in report["students"] if s["percent"] is not None and s["percent"] < limit]
            where = f" in {_some([g['name'] for g in named])}" if named else ""
            if not low:
                return Answer(f"Nobody{where} is below {limit}%, of those whose attendance was taken.", "attendance")
            return Answer(f"{len(low)} {'student is' if len(low) == 1 else 'students are'} below {limit}%{where}: {_some([text for _, text in sorted(low)], 15)}. A low number is a reason to ask, not a judgement.", "attendance")
        only = {"group_id": named[0]["group_id"]} if len(named) == 1 else {}
        if heard.kind == "COMPARE":
            words = {"department": "department|branch", "teacher": "teacher|faculty|instructor", "course": "course|subject", "weekday": "weekday|day", "hour": "hour|time"}
            by = next((k for k, w in words.items() if re.search(rf"\b(?:{w})s?\b", said)), "group")
            shown = self.trends.compare(a.tenant_id, a.role, a.email, by, **only)
            if not shown["rows"]:
                return Answer("No attendance has been taken in this time yet.", "attendance")
            if by == "department" and [r["name"] for r in shown["rows"]] == ["No department"]:
                return Answer("No group has a department yet. The admin writes it down under Attendance, Groups of students, Courses.", "attendance")
            lines = [f"{r['name']} {r['percent']}%{' (few classes)' if r['low'] is None else ''}" for r in shown["rows"]]
            clear = [f"{r['name']} is clearly {'lower' if r['clear'] == 'LOWER' else 'higher'} than the rest" for r in shown["rows"] if r["clear"]]
            return Answer(f"Attendance by {BY[by].lower()}: {_some(lines, 12)}. {'; '.join(clear) + '.' if clear else 'The differences can be chance.'}", "attendance")
        shown = self.trends.over_time(a.tenant_id, a.role, a.email, "month" if "month" in said else "week", **only)
        if not shown["points"]:
            return Answer("No attendance has been taken in this time yet.", "attendance")
        text = f"Attendance is {shown['percent']}% on average. Most recently: {', '.join(str(p['percent']) + '%' for p in shown['points'][-4:])}."
        comes = shown["forecast"]
        if comes["enough"] and comes["points"]:
            one = comes["points"][0]
            return Answer(f"{text} Next {shown['step']} probably {round(one['value'])}%, between {round(one['low'])}% and {round(one['high'])}%. This forecast was off by {comes['off']} points on average in the past.", "attendance")
        return Answer(f"{text} {comes.get('why', 'The term is over.')}", "attendance")

    def _mine(self, a: Asked) -> Answer:
        if a.role != "STANDARD_USER":
            raise ValueError("Attendance of staff is switched off for this institution.")
        mine = self.attendance.mine(a.tenant_id, a.email)
        if not mine["courses"]:
            return Answer("There is no attendance of yours yet. If that is wrong, ask your office whether your email address is in the list of your group.", "attendance")
        lines = [f"{c['course']} {c['percent']}% ({c['present'] + c['late']} of {c['classes'] - c['excused']})" for c in mine["courses"] if c["percent"] is not None]
        low = [c["course"] for c in mine["courses"] if c["percent"] is not None and c["percent"] < mine["enough"]]
        sums = [sum(c[name] for c in mine["courses"]) for name in ("present", "late", "excused", "absent")]
        return Answer(f"Your attendance is {percent(sums)}%. {', '.join(lines)}." + (f" Below {mine['enough']}%: {', '.join(low)}." if low else ""), "attendance")

    def _staff(self, a: Asked, heard: Heard, only_read: bool) -> Answer:
        zone = campus_timezone(a.org)

        def clock(text: str) -> str:
            return f"{parse_iso(text).astimezone(zone):%H:%M}"

        if heard.kind in ("STAFF_IN", "STAFF_OUT"):
            if only_read:
                return Answer("Please finish your sentence. Nothing was saved.", "attendance")
            day = self.attendance.staff_here(a.tenant_id, a.role, a.email, heard.kind == "STAFF_IN")
            text = f"You are marked as here since {clock(day['came_at'])}." if heard.kind == "STAFF_IN" else f"Noted: you left at {clock(day['went_at'])}. Goodbye."
            return Answer(text, "attendance", "STAFF_ATTENDANCE", changed=True)
        if heard.kind == "MINE":
            mine = self.attendance.my_days(a.tenant_id, a.role, a.email)
            this_month = [d for d in mine["days"] if d["day"].startswith(f"{a.now:%Y-%m}")]
            today = f"Today you came at {clock(mine['today']['came_at'])}." if mine["today"]["came_at"] else "You have not said today that you are here."
            return Answer(f"{today} This month: {len(this_month)} {'day' if len(this_month) == 1 else 'days'}.", "attendance")
        shown = self.attendance.staff_today(a.tenant_id, a.role)
        here = [p["name"] for p in shown["people"] if p["came_at"] and not p["went_at"]]
        return Answer(f"{shown['here']} of {len(shown['people'])} are here now" + (f": {_some(here, 10)}." if here else "."), "attendance")


def a_question(said: str) -> bool:
    return said.endswith("?")


def rooms_code(store: OmniSpaceStore, ev: Dict[str, Any]) -> str:
    return str(store.spaces.get(ev["space_id"], {}).get("code") or "a room")
