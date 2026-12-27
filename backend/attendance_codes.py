"""
Two things students do themselves about their attendance: check in with a code that the teacher shows in class, and ask for a correction.

The code on the screen changes every twenty seconds, so a photo of it is of no use soon after. It puts a student on the same list as a
machine does: the teacher sees it and has the last word. No place, no picture and nothing about the phone is asked for or kept.
Somebody in the room can still send the code to a friend within those seconds. The teacher sees how many have come, and can look up.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional

from backend.attendance import ADMINS, BEFORE_CLASS, TEACHER_DAYS, Attendance, _Groups, _unpack_numbers, unpack
from backend.connectors import encode_qr_matrix
from backend.core import ConflictError, PermissionDeniedError, class_title, iso_now, parse_iso, utc_now
from backend.extra_rights import CLASS_REPRESENTATIVE

NEW_CODE, STILL_GOOD = 20, 1  # seconds, and how many codes back
KEEP_DECIDED = timedelta(days=30)
WISHES = {"P": "I was there", "L": "I came late", "E": "I was excused"}


class Codes:
    def __init__(self, attendance: Attendance) -> None:
        self.attendance = attendance
        self.store = attendance.store

    # ---- the code in class ----------------------------------------------------------------
    def _shown_codes(self, tenant_id: str) -> Dict[str, Any]:
        return dict(self.store.attendance_settings.get(tenant_id, {}).get("codes", {}))

    @staticmethod
    def _code(key: str, step: int) -> str:
        return hmac.new(key.encode(), str(step).encode(), hashlib.sha256).hexdigest()[:16]

    def _class(self, tenant_id: str, role: str, email: Optional[str], event_id: str) -> Dict[str, Any]:
        ev, mine, _ = self.attendance._choose(tenant_id, role, email, event_id, None)
        if role == CLASS_REPRESENTATIVE:
            raise PermissionDeniedError("Only the teacher can show the code.")
        now = utc_now()
        if ev["status"] == "CANCELLED" or not parse_iso(ev["start_time"]) - BEFORE_CLASS <= now < parse_iso(ev["end_time"]):
            raise ValueError("The code can be shown from 20 minutes before a class until it ends.")
        return {**ev, "groups": [o.group for o in mine]}

    def show(self, tenant_id: str, role: str, email: Optional[str], event_id: str, on: bool) -> Dict[str, Any]:
        """Begin to show the code, or stop. After that no code of this class works any more."""
        ev = self._class(tenant_id, role, email, event_id)
        codes = {k: v for k, v in self._shown_codes(tenant_id).items() if parse_iso(v["until"]) > utc_now() and k != event_id}
        if on:
            codes[event_id] = {"key": secrets.token_hex(16), "until": ev["end_time"]}
        self.store.attendance_settings[tenant_id] = {**self.store.attendance_settings[tenant_id], "codes": codes}
        return {"on": on}

    def now(self, tenant_id: str, role: str, email: Optional[str], event_id: str, address: str) -> Dict[str, Any]:
        """The code of this moment as a picture, and how many have come."""
        ev = self._class(tenant_id, role, email, event_id)
        shown = self._shown_codes(tenant_id).get(event_id)
        if not shown:
            raise ValueError("The code of this class is not shown.")
        seconds = int(utc_now().timestamp())
        link = f"{address.rstrip('/')}/?attend={event_id}.{self._code(shown['key'], seconds // NEW_CODE)}"
        came = sum(len(_unpack_numbers(self.store.attendance_records[key]["came"])) for key in (f"{event_id}:{g['group_id']}" for g in ev["groups"]) if key in self.store.attendance_records)
        rows = encode_qr_matrix(link)
        path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(rows) for x, cell in enumerate(row) if cell)
        return {"title": class_title(ev), "size": len(rows), "path": path, "link": link, "seconds": NEW_CODE - seconds % NEW_CODE, "came": came, "of": sum(g["count"] for g in ev["groups"])}

    def scanned(self, tenant_id: str, email: Optional[str], text: str) -> Dict[str, Any]:
        """A student scanned the code. The address they sign in with says who they are."""
        self.attendance._need(tenant_id, "students")
        event_id, _, code = text.strip().rpartition("attend=")[2].rpartition(".")
        shown, now = self._shown_codes(tenant_id).get(event_id), utc_now()
        step = int(now.timestamp()) // NEW_CODE
        if not shown or parse_iso(shown["until"]) <= now:
            raise ValueError("This code is not shown any more. Ask your teacher.")
        if not any(hmac.compare_digest(self._code(shown["key"], step - back).encode(), code.encode()) for back in range(STILL_GOOD + 1)):
            raise ValueError("The code has changed since. Scan the one that is on the screen now.")
        ev = self.store.get_by_tenant(self.store.schedules, tenant_id, event_id)
        for option in _Groups(self.store, tenant_id).options(ev):
            roll = self.attendance._roll_of(option.group, (email or "").lower()) if email else None
            if roll:
                self.attendance.came_with_code(tenant_id, ev, option, roll, now)
                return {"course": option.course, "group": option.group["name"], "at": now.isoformat()}
        raise PermissionDeniedError("You are not on the list of this class. Ask your office whether your email address is in the list of your group.")

    # ---- asking for a correction ----------------------------------------------------------------
    def ask(self, tenant_id: str, email: Optional[str], record_id: str, wants: str) -> Dict[str, Any]:
        self.attendance._need(tenant_id, "students")
        record = self.store.attendance_records.get(record_id)
        group = self.store.student_groups.get(record["group_id"]) if record and record["tenant_id"] == tenant_id else None
        roll = self.attendance._roll_of(group, (email or "").lower()) if group and email else None
        mark = unpack(record["marks"]).get(roll or "") if record and record["state"] == "TAKEN" else None
        if not record or not roll or not mark:
            raise ValueError("There is no attendance of yours for this class.")
        if utc_now() > parse_iso(record["end_time"]) + timedelta(days=TEACHER_DAYS):
            raise ValueError(f"This was more than {TEACHER_DAYS} days ago. Talk to your office: they can correct it for 30 days.")
        if wants not in WISHES or wants == mark:
            raise ValueError("Say what is right: there, late or excused.")
        before = [r for r in self.store.attendance_requests.values() if r["record_id"] == record_id and r["roll"] == roll]
        if any(r["state"] == "WAITING" and r["wants"] != mark for r in before):
            raise ValueError("You have asked already. Your teacher will answer.")
        if len(before) >= 2:
            raise ValueError("Your teacher has answered twice. Please talk to them.")
        request_id = f"ask-{uuid.uuid4().hex[:12]}"
        self.store.attendance_requests[request_id] = {
            "request_id": request_id, "tenant_id": tenant_id, "record_id": record_id, "group_id": record["group_id"], "event_id": record["event_id"], "course": record["course"],
            "start_time": record["start_time"], "roll": roll, "was": mark, "wants": wants, "state": "WAITING", "at": iso_now()}
        self.store.emit_event(tenant_id, "ATTENDANCE_CORRECTION_ASKED", {"course": record["course"], "group": group["name"] if group else ""})
        return {"state": "WAITING"}

    def _mark(self, request: Dict[str, Any]) -> Optional[str]:
        """The mark as it is at present. The teacher may have corrected the class since the student asked."""
        record = self.store.attendance_records.get(request["record_id"])
        return unpack(record["marks"]).get(request["roll"]) if record else None

    def _may_decide(self, tenant_id: str, role: str, email: Optional[str], request: Dict[str, Any]) -> bool:
        if role in ADMINS:
            return True
        ev, group = self.store.schedules.get(request["event_id"]), self.store.student_groups.get(request["group_id"])
        option = next((o for o in _Groups(self.store, tenant_id).options(ev) if o.group["group_id"] == request["group_id"]), None) if ev and group else None
        return bool(ev and option) and role == "INSTRUCTOR" and self.attendance.may_take(role, email, ev or {}, option)  # type: ignore[arg-type]

    def requests(self, tenant_id: str, role: str, email: Optional[str], count_only: bool = False) -> List[Dict[str, Any]]:
        """What this person can decide about, the oldest first."""
        self.attendance._need(tenant_id, "students")
        found = [r for r in self.store.attendance_requests.values() if r["tenant_id"] == tenant_id and r["state"] == "WAITING" and self._mark(r) != r["wants"] and self._may_decide(tenant_id, role, email, r)]
        if count_only:
            return found
        names: Dict[str, Dict[str, str]] = {}
        shown = []
        for r in sorted(found, key=lambda r: r["at"]):
            group = self.store.student_groups[r["group_id"]]
            if r["group_id"] not in names:
                names[r["group_id"]] = {s["roll"]: s["name"] for s in self.attendance.students(group)}
            came = _unpack_numbers(self.store.attendance_records.get(r["record_id"], {}).get("came", "")).get(r["roll"])
            shown.append({**{k: r[k] for k in ("request_id", "course", "start_time", "roll", "wants", "at")}, "was": self._mark(r) or r["was"], "group": group["name"], "name": names[r["group_id"]].get(r["roll"], ""),
                          "came_at": (parse_iso(r["start_time"]) + timedelta(minutes=came[0])).isoformat() if came else None})
        return shown

    def decide(self, tenant_id: str, role: str, email: Optional[str], request_id: str, accept: bool, seen: str = "") -> Dict[str, Any]:
        """`seen`: the mark that was on the screen of whoever decides."""
        self.attendance._need(tenant_id, "students")
        request = self.store.get_by_tenant(self.store.attendance_requests, tenant_id, request_id)
        if not self._may_decide(tenant_id, role, email, request):
            raise PermissionDeniedError("Only the teacher of this class and the admin can decide this.")
        if request["state"] != "WAITING":
            raise ValueError("This was decided already.")
        now = self._mark(request)
        if accept and now and now not in (seen or request["was"], request["wants"]):
            raise ConflictError("The attendance of this student was corrected since then. Look at the mark as it is now, and decide again.")
        if accept and now != request["wants"]:
            self.attendance.correct_one(tenant_id, role, email, request["event_id"], request["group_id"], request["roll"], request["wants"])
        request.update(state="ACCEPTED" if accept else "DECLINED", decided_by=email or role, decided_at=iso_now())
        return {"state": request["state"]}

    def of_student(self, tenant_id: str, group_id: str, roll: str) -> Dict[str, str]:
        """For a student's own list: the class, and what became of their last question about it."""
        asked = sorted((r for r in self.store.attendance_requests.values() if r["tenant_id"] == tenant_id and r["group_id"] == group_id and r["roll"] == roll), key=lambda r: r["at"])
        return {r["record_id"]: "ACCEPTED" if r["state"] == "WAITING" and self._mark(r) == r["wants"] else r["state"] for r in asked}

    def too_old(self, tenant_id: str) -> List[str]:
        """Questions nobody needs any more: decided a month ago, or never answered while the class could be corrected."""
        before = (utc_now() - KEEP_DECIDED).isoformat()
        return [k for k, r in self.store.attendance_requests.items() if r["tenant_id"] == tenant_id and r.get("decided_at", r["at"]) < before]
