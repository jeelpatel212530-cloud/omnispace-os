"""Rooms for many classes at once. The rules and the solver are in backend/allocation.py."""

from __future__ import annotations

import base64
import binascii
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from backend.deps import _authorize, _handle_err, _session_email, require_access, room_planner
from backend.routers.body import Body, FileText

router = APIRouter(tags=["rooms for classes"], dependencies=[Depends(require_access)])
BASE = "/api/v1/room-plans/{target_tenant_id}"


class ClassReq(Body):
    class_id: str = Field(default="", max_length=20)  # of a class the plan has already
    code: str = Field(default="", max_length=60)
    title: str = Field(default="", max_length=120)
    groups: List[str] = Field(default_factory=list, max_length=60)
    department: str = Field(default="", max_length=80)
    students: int = 0  # 0: as many as the lists of the groups say
    days: List[int] = Field(default_factory=list, max_length=7)  # 0 is Monday
    date: str = Field(default="", max_length=10)  # instead of days of the week
    start: str = Field(default="", max_length=5)
    end: str = Field(default="", max_length=5)
    needs: List[str] = Field(default_factory=list, max_length=20)  # keys of core.EQUIPMENT
    kind: str = Field(default="", max_length=40)  # a type of room, such as computer_lab
    step_free: bool = False
    exam: bool = False
    building_id: str = Field(default="", max_length=80)
    room: str = Field(default="", max_length=80)  # chosen by hand


class PlanReq(Body):
    name: str = Field(max_length=100)
    first_day: str = Field(max_length=10)
    last_day: str = Field(max_length=10)
    weights: Dict[str, int] = Field(default_factory=dict, max_length=20)
    classes: List[ClassReq] = Field(default_factory=list, max_length=1000)


class FileReq(Body):
    file_name: str
    file_base64: FileText


class TimetableReq(Body):
    first_day: str = Field(max_length=10)
    last_day: str = Field(max_length=10)
    only_trouble: bool = True


class RoomReq(Body):
    space_id: str = Field(default="", max_length=80)  # empty: the solver chooses


class RevisionReq(Body):
    revision: str = Field(max_length=40)  # of the result that somebody has looked at


class RemarkReq(Body):
    remark: str = Field(default="", max_length=300)


def _who(request: Request, tenant_id: str) -> tuple[str, Optional[str]]:
    _, role = _authorize(request, tenant_id)
    return role, _session_email(request)


@router.get(BASE)
def list_room_plans(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        return room_planner.plans(target_tenant_id, _who(request, target_tenant_id)[0])
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/read-file")
def read_classes(target_tenant_id: str, req: FileReq, request: Request) -> Dict[str, Any]:
    try:
        role, _ = _who(request, target_tenant_id)
        try:
            data = base64.b64decode(req.file_base64, validate=True)
        except binascii.Error:
            raise ValueError("The file did not arrive completely. Please choose it again.") from None
        return room_planner.read_file(target_tenant_id, role, req.file_name, data)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/from-timetable")
def plan_from_timetable(target_tenant_id: str, req: TimetableReq, request: Request) -> Dict[str, Any]:
    """Classes that are in the timetable already, to give them other rooms."""
    try:
        role, email = _who(request, target_tenant_id)
        return room_planner.from_timetable(target_tenant_id, role, req.first_day, req.last_day, req.only_trouble, email)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans")
def new_room_plan(target_tenant_id: str, req: PlanReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return room_planner.save(target_tenant_id, role, req.model_dump(), email)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/plans/{{plan_id}}")
def change_room_plan(target_tenant_id: str, plan_id: str, req: PlanReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return room_planner.save(target_tenant_id, role, req.model_dump(), email, plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/plans/{{plan_id}}")
def delete_room_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        return room_planner.delete(target_tenant_id, _who(request, target_tenant_id)[0], plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/solve")
def solve_room_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        return room_planner.solve(target_tenant_id, _who(request, target_tenant_id)[0], plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/plans/{{plan_id}}/classes/{{class_id}}/rooms")
def rooms_for_class(target_tenant_id: str, plan_id: str, class_id: str, request: Request) -> Dict[str, Any]:
    """Every room, and what is against it for this class."""
    try:
        return room_planner.rooms_for(target_tenant_id, _who(request, target_tenant_id)[0], plan_id, class_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/classes/{{class_id}}/room")
def choose_room(target_tenant_id: str, plan_id: str, class_id: str, req: RoomReq, request: Request) -> Dict[str, Any]:
    try:
        return room_planner.choose_room(target_tenant_id, _who(request, target_tenant_id)[0], plan_id, class_id, req.space_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/ask-approval")
def ask_approval(target_tenant_id: str, plan_id: str, req: RevisionReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return room_planner.ask_approval(target_tenant_id, role, plan_id, email, req.revision)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/send-back")
def send_back(target_tenant_id: str, plan_id: str, req: RemarkReq, request: Request) -> Dict[str, Any]:
    try:
        return room_planner.send_back(target_tenant_id, _who(request, target_tenant_id)[0], plan_id, req.remark)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/approve")
def approve_room_plan(target_tenant_id: str, plan_id: str, req: RevisionReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return room_planner.approve(target_tenant_id, role, plan_id, email, req.revision)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/plans/{{plan_id}}/withdraw")
def withdraw_room_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        return room_planner.withdraw(target_tenant_id, _who(request, target_tenant_id)[0], plan_id)
    except Exception as exc:
        _handle_err(exc)
