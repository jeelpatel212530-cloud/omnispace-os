"""Attendance of students and staff. The rules are in backend/attendance.py, the agreement in docs/attendance.md."""

from __future__ import annotations

import base64
import binascii
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import ConfigDict, Field

from backend.attendance import ADMINS
from backend.attendance_insights import insights
from backend.core import parse_campus_time
from backend.auth import ATTENDANCE
from backend.deps import (
    _authorize, _authorize_device, _handle_err, _require_role, _session_email, attendance, attendance_codes, attendance_trends, exam_seats, require_access, store,
)
from backend.public_address import public_address
from backend.routers.body import Body, FileText

router = APIRouter(tags=["attendance"], dependencies=[Depends(require_access)])
BASE = "/api/v1/attendance/{target_tenant_id}"

Mark = Literal["P", "L", "E", "A"]


class SettingsReq(Body):
    students: Optional[bool] = None
    staff: Optional[bool] = None
    late_after: Optional[int] = None
    by_itself: Optional[bool] = None
    enough: Optional[int] = None
    keep_days: Optional[int] = None
    term_first: Optional[str] = Field(default=None, max_length=10)
    term_last: Optional[str] = Field(default=None, max_length=10)


class Course(Body):
    course: str = Field(max_length=120)
    teacher: str = Field(default="", max_length=200)


class GroupReq(Body):
    name: str = Field(max_length=80)
    courses: Optional[List[Course]] = Field(default=None, max_length=60)
    department: Optional[str] = Field(default=None, max_length=80)


class StudentsReq(Body):
    file_name: str
    file_base64: FileText
    group: str = Field(default="", max_length=80)  # empty: the list has a column for it, or one sheet for each group
    columns: Dict[str, str] = Field(default_factory=dict, max_length=10)
    apply: bool = False


class StudentReq(Body):
    roll: str = Field(max_length=60)
    name: str = Field(default="", max_length=100)
    email: str = Field(default="", max_length=200)
    remove: bool = False
    forget: bool = False  # also everything that was recorded about them


class MarksReq(Body):
    group_id: Optional[str] = None
    marks: Dict[str, Mark] = Field(default_factory=dict, max_length=1000)
    rest: Optional[Mark] = None


class HereReq(Body):
    here: bool


class StaffDayReq(Body):
    email: str = Field(max_length=200)
    day: str
    came: str = ""
    went: str = ""


class NumbersReq(Body):
    numbers: Dict[str, str] = Field(max_length=10_000)


class Seen(Body):
    """One person at one machine. Nothing else is taken, so that no picture and no fingerprint can slip in."""

    model_config = ConfigDict(extra="forbid", str_max_length=200)
    person: str = Field(min_length=1, max_length=60)
    at: str
    room: Optional[str] = None
    direction: Optional[Literal["IN", "OUT"]] = None


class SeenReq(Body):
    events: List[Seen] = Field(max_length=5000)


def _who(request: Request, tenant_id: str) -> tuple[str, Optional[str]]:
    _, role = _authorize(request, tenant_id)
    return role, _session_email(request)


def _as_file(text: str, name: str) -> Response:
    return Response(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get(f"{BASE}/settings")
def get_settings(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        _require_role(role, ADMINS)
        return {**attendance.settings(target_tenant_id), "numbers": store.attendance_settings.get(target_tenant_id, {}).get("numbers", {})}
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/settings")
def change_settings(target_tenant_id: str, req: SettingsReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        _require_role(role, ADMINS)
        return attendance.change_settings(target_tenant_id, req.model_dump(exclude_none=True))
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/everything")
def delete_everything(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        _require_role(role, ADMINS)
        return attendance.delete_everything(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


# -- groups --------------------------------------------------------------------
@router.get(f"{BASE}/groups")
def list_groups(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.groups(target_tenant_id, role)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/groups")
def add_group(target_tenant_id: str, req: GroupReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.save_group(target_tenant_id, role, req.name, [c.model_dump() for c in req.courses or []], department=req.department)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/groups/{{group_id}}")
def change_group(target_tenant_id: str, group_id: str, req: GroupReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.save_group(target_tenant_id, role, req.name, None if req.courses is None else [c.model_dump() for c in req.courses], group_id, req.department)
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/groups/{{group_id}}")
def delete_group(target_tenant_id: str, group_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.delete_group(target_tenant_id, role, group_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/students")
def import_students(target_tenant_id: str, req: StudentsReq, request: Request) -> Dict[str, Any]:
    """A list of students from Excel or CSV, for one group or many. Without `apply` it only shows what would happen."""
    try:
        role, _ = _who(request, target_tenant_id)
        try:
            data = base64.b64decode(req.file_base64.rpartition(",")[2], validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("This file could not be read. Please choose it again.") from None
        return attendance.import_students(target_tenant_id, role, req.file_name, data, req.group, req.columns, req.apply)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/groups/{{group_id}}/students")
def list_students(target_tenant_id: str, group_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.list_students(target_tenant_id, role, group_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/groups/{{group_id}}/student")
def change_student(target_tenant_id: str, group_id: str, req: StudentReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.change_student(target_tenant_id, role, group_id, req.roll, req.name, req.email, req.remove, req.forget)
    except Exception as exc:
        _handle_err(exc)


# -- classes --------------------------------------------------------------------
@router.get(f"{BASE}/today")
def classes_today(target_tenant_id: str, request: Request, day: Optional[str] = Query(None, max_length=10)) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance.today(target_tenant_id, role, email, day)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/classes/{{event_id}}")
def show_class(target_tenant_id: str, event_id: str, request: Request, group_id: Optional[str] = Query(None, max_length=40)) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance.show(target_tenant_id, role, email, event_id, group_id)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/classes/{{event_id}}")
def take_attendance(target_tenant_id: str, event_id: str, req: MarksReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance.take(target_tenant_id, role, email, event_id, req.group_id, dict(req.marks), req.rest)
    except Exception as exc:
        _handle_err(exc)


# -- reports --------------------------------------------------------------------
@router.get(f"{BASE}/reports")
def groups_with_reports(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return {"groups": attendance.my_groups(target_tenant_id, role, email)}
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/groups/{{group_id}}/report")
def group_report(target_tenant_id: str, group_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance.report(target_tenant_id, role, email, group_id)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/groups/{{group_id}}/insights")
def group_insights(target_tenant_id: str, group_id: str, request: Request) -> Dict[str, Any]:
    """Who has begun to stay away, which class was unusually empty, and where the machine and the teacher disagree."""
    try:
        role, email = _who(request, target_tenant_id)
        return insights(attendance, target_tenant_id, role, email, group_id)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/groups/{{group_id}}/report.csv")
def group_report_file(target_tenant_id: str, group_id: str, request: Request) -> Response:
    try:
        role, email = _who(request, target_tenant_id)
        return _as_file(attendance.report_csv(target_tenant_id, role, email, group_id), "attendance.csv")
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/groups/{{group_id}}/register.csv")
def group_register_file(
    target_tenant_id: str, group_id: str, request: Request,
    first: str = Query(max_length=10), last: str = Query(max_length=10), course: str = Query("", max_length=120),
) -> Response:
    try:
        role, email = _who(request, target_tenant_id)
        return _as_file(attendance.register_csv(target_tenant_id, role, email, group_id, first, last, course), "register.csv")
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/mine")
def my_attendance(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _, email = _who(request, target_tenant_id)
        return attendance_trends.mine(target_tenant_id, email, attendance_codes.of_student)
    except Exception as exc:
        _handle_err(exc)


class CorrectionReq(Body):
    record_id: str = Field(max_length=120)
    wants: Literal["P", "L", "E"]  # a choice and no words, so that nobody writes down why they were ill


class ScannedReq(Body):
    code: str = Field(max_length=300)


class CodeReq(Body):
    on: bool


class DecisionReq(Body):
    accept: bool
    seen: str = Field(default="", max_length=2)  # the mark on the screen


@router.post(f"{BASE}/mine/ask")
def ask_for_a_correction(target_tenant_id: str, req: CorrectionReq, request: Request) -> Dict[str, Any]:
    try:
        return attendance_codes.ask(target_tenant_id, _who(request, target_tenant_id)[1], req.record_id, req.wants)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/mine/scan")
def check_in_with_the_code(target_tenant_id: str, req: ScannedReq, request: Request) -> Dict[str, Any]:
    try:
        return attendance_codes.scanned(target_tenant_id, _who(request, target_tenant_id)[1], req.code)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/alerts")
def what_needs_me(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    """The line at the top of the page: courses in which a student is short, or questions of students that wait for a teacher."""
    try:
        role, email = _who(request, target_tenant_id)
        on = attendance.is_on(target_tenant_id)["students"]
        waiting = len(attendance_codes.requests(target_tenant_id, role, email, count_only=True)) if on and store.attendance_requests else 0
        return attendance_trends.alerts(target_tenant_id, role, email, waiting)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/classes/{{event_id}}/code")
def code_of_this_moment(target_tenant_id: str, event_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance_codes.now(target_tenant_id, role, email, event_id, public_address(request))
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/classes/{{event_id}}/code")
def show_or_hide_the_code(target_tenant_id: str, event_id: str, req: CodeReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance_codes.show(target_tenant_id, role, email, event_id, req.on)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/requests")
def corrections_asked_for(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return {"requests": attendance_codes.requests(target_tenant_id, role, email)}
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/requests/{{request_id}}")
def decide_a_correction(target_tenant_id: str, request_id: str, req: DecisionReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance_codes.decide(target_tenant_id, role, email, request_id, req.accept, req.seen)
    except Exception as exc:
        _handle_err(exc)


# -- side by side and over time ----------------------------------------------------------
def _only(
    first: str = Query("", max_length=10), last: str = Query("", max_length=10), group_id: str = Query("", max_length=40),
    course: str = Query("", max_length=120), department: str = Query("", max_length=80),
) -> Dict[str, str]:
    return {"first": first, "last": last, "group_id": group_id, "course": course, "department": department}


@router.get(f"{BASE}/compare")
def compare(target_tenant_id: str, request: Request, by: str = Query("group", max_length=20), only: Dict[str, str] = Depends(_only)) -> Dict[str, Any]:
    try:
        return attendance_trends.compare(target_tenant_id, *_who(request, target_tenant_id), by, **only)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/compare.csv")
def compare_file(target_tenant_id: str, request: Request, by: str = Query("group", max_length=20), only: Dict[str, str] = Depends(_only)) -> Response:
    try:
        return _as_file(attendance_trends.compare_csv(target_tenant_id, *_who(request, target_tenant_id), by, **only), "attendance-compared.csv")
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/over-time")
def over_time(target_tenant_id: str, request: Request, step: str = Query("week", max_length=10), only: Dict[str, str] = Depends(_only)) -> Dict[str, Any]:
    try:
        return attendance_trends.over_time(target_tenant_id, *_who(request, target_tenant_id), step, **only)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/over-time.csv")
def over_time_file(target_tenant_id: str, request: Request, step: str = Query("week", max_length=10), only: Dict[str, str] = Depends(_only)) -> Response:
    try:
        return _as_file(attendance_trends.over_time_csv(target_tenant_id, *_who(request, target_tenant_id), step, **only), "attendance-over-time.csv")
    except Exception as exc:
        _handle_err(exc)


# -- exams: what is about single students. The plans are in routers/exams.py -----------
class ExamNeedReq(Body):
    roll: str = Field(max_length=200)  # to remove: the "id" of the entry
    group: str = Field(default="", max_length=80)
    extra: int = 0
    step_free: bool = False
    remove: bool = False


@router.get(f"{BASE}/my-exams")
def my_exams(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        return exam_seats.mine(target_tenant_id, _who(request, target_tenant_id)[1])
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/exam-seats/{{plan_id}}")
def who_sits_where(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return exam_seats.show(target_tenant_id, role, email, plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/exam-needs")
def exam_needs(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    """Who needs more time or a step-free room in exams."""
    try:
        return exam_seats.list_needs(target_tenant_id, _who(request, target_tenant_id)[0])
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/exam-needs")
def change_exam_need(target_tenant_id: str, req: ExamNeedReq, request: Request) -> Dict[str, Any]:
    try:
        return exam_seats.change_need(target_tenant_id, _who(request, target_tenant_id)[0], req.roll, req.group, req.extra, req.step_free, req.remove)
    except Exception as exc:
        _handle_err(exc)


# -- staff --------------------------------------------------------------------
@router.post(f"{BASE}/staff/here")
def staff_here(target_tenant_id: str, req: HereReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance.staff_here(target_tenant_id, role, email, req.here)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/staff/mine")
def my_staff_days(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return attendance.my_days(target_tenant_id, role, email)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/staff/today")
def staff_today(target_tenant_id: str, request: Request, day: Optional[str] = Query(None, max_length=10)) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.staff_today(target_tenant_id, role, day)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/staff/day")
def correct_staff_day(target_tenant_id: str, req: StaffDayReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.correct_staff_day(target_tenant_id, role, req.email, req.day, req.came, req.went)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/staff/numbers")
def set_staff_numbers(target_tenant_id: str, req: NumbersReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        return attendance.set_numbers(target_tenant_id, role, req.numbers)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/staff/month.csv")
def staff_month_file(target_tenant_id: str, request: Request, month: str = Query(max_length=7)) -> Response:
    try:
        role, _ = _who(request, target_tenant_id)
        return _as_file(attendance.staff_csv(target_tenant_id, role, month), f"staff-{month}.csv")
    except Exception as exc:
        _handle_err(exc)


# -- machines --------------------------------------------------------------------
@router.post("/api/v1/connectors/{target_tenant_id}/attendance")
def machine_saw(target_tenant_id: str, req: SeenReq, request: Request) -> Dict[str, Any]:
    """From a card, finger or face reader, with a key that this institution's admin made."""
    try:
        _authorize_device(request, target_tenant_id, (), ATTENDANCE)
        org = store._assert_tenant(target_tenant_id)
        events = []
        for seen in req.events:
            try:
                at: datetime = parse_campus_time(seen.at, org)
            except ValueError:
                raise ValueError(f"'{seen.at[:40]}' is not a time. Write it like 2027-01-05T09:03:00.") from None
            events.append({**seen.model_dump(), "at": at})
        return attendance.machine_saw(target_tenant_id, events)
    except Exception as exc:
        _handle_err(exc)
