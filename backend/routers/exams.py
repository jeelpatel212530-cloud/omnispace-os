"""Exam timetables. The rules and the solver are in backend/exams.py."""

from __future__ import annotations

import base64
import binascii
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field

from backend.deps import _authorize, _handle_err, _session_email, exam_planner, require_access, subject_colours
from backend.routers.body import Body, FileText

router = APIRouter(tags=["exams"], dependencies=[Depends(require_access)])
BASE = "/api/v1/exams/{target_tenant_id}"


class ExamReq(Body):
    code: str = Field(default="", max_length=60)
    title: str = Field(default="", max_length=120)
    groups: List[str] = Field(default_factory=list, max_length=60)
    students: int = 0  # 0: as many as the lists of the groups say
    minutes: int = 180
    day: str = Field(default="", max_length=10)  # empty: any day
    department: str = Field(default="", max_length=80)
    special: int = 0  # so many write in a room of their own. If the lists of students say who needs that, they count
    extra: int = 0  # with so many minutes more
    step_free: bool = False


class AwayReq(Body):
    email: str = Field(max_length=200)
    day: str = Field(max_length=10)


class SettingsReq(Body):
    sessions: Optional[List[str]] = Field(default=None, max_length=10)
    per_day: Optional[int] = None
    room_fill: Optional[int] = None
    seats_per_invigilator: Optional[int] = None
    sundays: Optional[bool] = None
    only_exam_rooms: Optional[bool] = None
    invigilators: Optional[List[str]] = Field(default=None, max_length=1000)
    away: Optional[List[AwayReq]] = Field(default=None, max_length=1000)
    per_row: Optional[int] = None


class PlanReq(Body):
    name: str = Field(max_length=100)
    first_day: str
    last_day: str
    settings: SettingsReq = Field(default_factory=SettingsReq)
    exams: List[ExamReq] = Field(default_factory=list, max_length=1000)


class FileReq(Body):
    file_name: str
    file_base64: FileText


class PublishReq(Body):
    revision: str = Field(max_length=40)  # of the result that somebody has looked at


class CopyReq(Body):
    another: bool = False  # it has to be clearly different


class RemarkReq(Body):
    remark: str = Field(default="", max_length=300)


def _who(request: Request, tenant_id: str) -> tuple[str, Optional[str]]:
    _, role = _authorize(request, tenant_id)
    return role, _session_email(request)


@router.get(BASE)
def list_plans(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        found = exam_planner.plans(target_tenant_id, *_who(request, target_tenant_id))
        subject_colours.show_exams(target_tenant_id, found["plans"])
        return found
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/read-file")
def read_file(target_tenant_id: str, req: FileReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        try:
            data = base64.b64decode(req.file_base64, validate=True)
        except binascii.Error:
            raise ValueError("The file did not arrive completely. Please choose it again.") from None
        return exam_planner.read_file(target_tenant_id, role, req.file_name, data)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans")
def new_plan(target_tenant_id: str, req: PlanReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return exam_planner.save(target_tenant_id, role, req.model_dump(), email)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/plans/{{plan_id}}")
def change_plan(target_tenant_id: str, plan_id: str, req: PlanReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return exam_planner.save(target_tenant_id, role, req.model_dump(), email, plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/plans/{{plan_id}}")
def delete_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        return exam_planner.delete(target_tenant_id, _who(request, target_tenant_id)[0], plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/solve")
def solve_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        return exam_planner.solve(target_tenant_id, _who(request, target_tenant_id)[0], plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/copy")
def copy_plan(target_tenant_id: str, plan_id: str, req: CopyReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return exam_planner.copy(target_tenant_id, role, plan_id, req.another, email)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/ask-approval")
def ask_for_approval(target_tenant_id: str, plan_id: str, req: PublishReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return exam_planner.ask_approval(target_tenant_id, role, plan_id, email, req.revision)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/send-back")
def send_plan_back(target_tenant_id: str, plan_id: str, req: RemarkReq, request: Request) -> Dict[str, Any]:
    try:
        return exam_planner.send_back(target_tenant_id, _who(request, target_tenant_id)[0], plan_id, req.remark)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/publish")
def publish_plan(target_tenant_id: str, plan_id: str, req: PublishReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return exam_planner.publish(target_tenant_id, role, plan_id, email, req.revision)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/withdraw")
def withdraw_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        return exam_planner.withdraw(target_tenant_id, _who(request, target_tenant_id)[0], plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/plans/{{plan_id}}/plan.csv")
def download_plan(target_tenant_id: str, plan_id: str, request: Request) -> Response:
    try:
        text = exam_planner.as_csv(target_tenant_id, _who(request, target_tenant_id)[0], plan_id)
        return Response(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="exams.csv"'})
    except Exception as exc:
        _handle_err(exc)
