"""Plans of buildings. The rules are in backend/building_plans.py, the drawing and the checks in backend/plan_geometry.py."""

from __future__ import annotations

import base64
from typing import Any, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import Field

from backend.deps import _authorize, _handle_err, _session_email, building_plans, require_access
from backend.routers.body import Body, FileText

router = APIRouter(tags=["building plans"], dependencies=[Depends(require_access)])
BASE = "/api/v1/building-plans/{target_tenant_id}"


class RoomsReq(Body):
    kind: str = Field(max_length=40)
    count: int = 1
    on: Union[Literal["each"], List[int], None] = None  # which floors; None: wherever there is place
    seats: int = 0  # 0: decide it yourself
    w: float = 0
    d: float = 0
    near: str = Field(default="", max_length=40)


class SpecReq(Body):
    name: str = Field(default="", max_length=100)
    floors: Optional[int] = None
    rooms: List[RoomsReq] = Field(max_length=200)
    capacity: int = 0
    stairs: Optional[int] = None
    lifts: Optional[int] = None
    entrances: Optional[int] = None
    accessible: bool = False
    washrooms: bool = True
    corridor: Optional[float] = None
    storey: Optional[float] = None
    site: Optional[List[float]] = Field(default=None, max_length=2)


class NewReq(Body):
    text: str = Field(default="", max_length=4000)
    spec: Optional[SpecReq] = None
    building_id: str = Field(default="", max_length=80)
    file: Optional[Dict[str, Any]] = None


class DrawingReq(Body):
    filename: str = Field(max_length=200)
    file_base64: FileText
    length: float = Field(default=0, ge=0, le=1000, allow_inf_nan=False)  # of the building, in metres; 0: not known
    outside: bool = False  # the picture may go to the AI service that the admin chose


class NamesReq(Body):
    version: int
    floor: int
    outside: bool = False


class DoReq(Body):
    do: Literal["add", "remove", "place", "door", "set", "floors", "scale"]
    id: str = Field(default="", max_length=20)
    floor: int = 1
    count: int = 1
    kind: Optional[str] = Field(default=None, max_length=40)
    code: Optional[str] = Field(default=None, max_length=20)
    name: Optional[str] = Field(default=None, max_length=100)
    department: Optional[str] = Field(default=None, max_length=80)
    seats: Optional[int] = Field(default=None, ge=0, le=5000)
    x: Optional[float] = Field(default=None, allow_inf_nan=False)
    y: Optional[float] = Field(default=None, allow_inf_nan=False)
    w: Optional[float] = Field(default=None, allow_inf_nan=False)
    d: Optional[float] = Field(default=None, allow_inf_nan=False)
    neighbours: bool = False  # the wall belongs to both rooms
    side: Literal["N", "S", "E", "W"] = "S"
    at: Optional[float] = Field(default=None, allow_inf_nan=False)
    out: bool = False
    more: bool = False  # a further door, not another place for the one that is there


class ChangeReq(Body):
    version: int
    does: List[DoReq] = Field(default_factory=list, max_length=100)
    name: str = Field(default="", max_length=100)


class GoReq(Body):
    version: int
    to: int


class AgainReq(Body):
    version: int
    spec: SpecReq


class PublishReq(Body):
    version: int
    compared: bool = False  # with the drawing that it was read from


def _who(request: Request, tenant_id: str) -> tuple[str, str, Optional[str]]:
    actor_tenant, role = _authorize(request, tenant_id)
    return role, actor_tenant, _session_email(request)


@router.get(BASE)
def all_plans(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, actor, _ = _who(request, target_tenant_id)
        building_plans._need(role, actor, target_tenant_id)
        return building_plans.list(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(BASE)
def new_plan(target_tenant_id: str, req: NewReq, request: Request) -> Dict[str, Any]:
    try:
        role, actor, email = _who(request, target_tenant_id)
        return building_plans.new(target_tenant_id, role, actor, email, req.text, req.spec.model_dump() if req.spec else None, req.building_id, req.file)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/drawing")
def plan_from_drawing(target_tenant_id: str, req: DrawingReq, request: Request) -> Dict[str, Any]:
    """A photo, scan, PDF, DXF or SVG of a floor plan becomes a plan that can be corrected."""
    try:
        role, actor, email = _who(request, target_tenant_id)
        try:
            data = base64.b64decode(req.file_base64.rpartition(",")[2], validate=True)
        except ValueError:
            raise ValueError("The file did not arrive completely. Please choose it again.") from None
        return building_plans.from_drawing(target_tenant_id, role, actor, email, req.filename, data, req.length, req.outside)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{plan_id}}/names")
def read_names(target_tenant_id: str, plan_id: str, req: NamesReq, request: Request) -> Dict[str, Any]:
    """The next rooms of one floor are read from the picture by a language model."""
    try:
        role, actor, email = _who(request, target_tenant_id)
        return building_plans.read_names(target_tenant_id, role, actor, email, plan_id, req.version, req.floor, req.outside)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/{{plan_id}}/drawing.jpg")
def drawing(target_tenant_id: str, plan_id: str, request: Request, floor: int = Query(1)) -> Response:
    try:
        role, actor, _ = _who(request, target_tenant_id)
        building_plans._need(role, actor, target_tenant_id)
        return Response(building_plans.picture(target_tenant_id, plan_id, floor), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/{{plan_id}}")
def one_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, actor, _ = _who(request, target_tenant_id)
        building_plans._need(role, actor, target_tenant_id)
        return building_plans.show(target_tenant_id, plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{plan_id}}/change")
def change_plan(target_tenant_id: str, plan_id: str, req: ChangeReq, request: Request) -> Dict[str, Any]:
    try:
        role, actor, email = _who(request, target_tenant_id)
        return building_plans.change(target_tenant_id, role, actor, email, plan_id, req.version, [d.model_dump() for d in req.does], req.name)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{plan_id}}/go")
def go_to_version(target_tenant_id: str, plan_id: str, req: GoReq, request: Request) -> Dict[str, Any]:
    try:
        role, actor, _ = _who(request, target_tenant_id)
        return building_plans.go(target_tenant_id, role, actor, plan_id, req.version, req.to)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{plan_id}}/again")
def draw_again(target_tenant_id: str, plan_id: str, req: AgainReq, request: Request) -> Dict[str, Any]:
    try:
        role, actor, email = _who(request, target_tenant_id)
        return building_plans.again(target_tenant_id, role, actor, email, plan_id, req.version, req.spec.model_dump(exclude_none=True, exclude_defaults=False))
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{plan_id}}/publish")
def publish_plan(target_tenant_id: str, plan_id: str, req: PublishReq, request: Request) -> Dict[str, Any]:
    try:
        role, actor, email = _who(request, target_tenant_id)
        return building_plans.publish(target_tenant_id, role, actor, email, plan_id, req.version, req.compared)
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/{{plan_id}}")
def delete_plan(target_tenant_id: str, plan_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, actor, _ = _who(request, target_tenant_id)
        return building_plans.delete(target_tenant_id, role, actor, plan_id)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/{{plan_id}}/plan.{{kind}}")
def plan_file(target_tenant_id: str, plan_id: str, kind: Literal["json", "svg", "dxf", "gltf"], request: Request, floor: int = Query(1)) -> Response:
    try:
        role, actor, _ = _who(request, target_tenant_id)
        building_plans._need(role, actor, target_tenant_id)
        content, media, name = building_plans.as_file(target_tenant_id, plan_id, kind, floor)
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    except Exception as exc:
        _handle_err(exc)
