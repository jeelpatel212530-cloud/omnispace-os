"""Drawings, models and pictures of architects as one building in 3D. The rules are in backend/architect.py."""

from __future__ import annotations

import base64
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from backend.deps import _authorize, _handle_err, _session_email, architect, require_access
from backend.routers.body import Body, FileText

router = APIRouter(tags=["from an architect"], dependencies=[Depends(require_access)])
BASE = "/api/v1/architect/{target_tenant_id}"


class NewReq(Body):
    name: str = Field(default="", max_length=200)


class DrawingReq(Body):
    filename: str = Field(max_length=200)
    file_base64: FileText


class DoReq(Body):
    do: Literal["name", "layer", "sheet", "floor", "remove"]
    sheet: str = Field(default="", max_length=20)
    layer: Optional[int] = None
    everywhere: bool = False
    kind: Optional[str] = Field(default=None, max_length=30)
    shown: Optional[bool] = None
    height: Optional[float] = Field(default=None, allow_inf_nan=False)
    size: Optional[float] = Field(default=None, allow_inf_nan=False)
    forget: List[Literal["height", "size", "shown"]] = Field(default_factory=list, max_length=3)
    level: Optional[int] = None
    length: Optional[float] = Field(default=None, allow_inf_nan=False)
    dx: Optional[float] = Field(default=None, allow_inf_nan=False)
    dy: Optional[float] = Field(default=None, allow_inf_nan=False)
    name: Optional[str] = Field(default=None, max_length=200)
    storey: Optional[float] = Field(default=None, allow_inf_nan=False)


class ChangeReq(Body):
    version: int
    does: List[DoReq] = Field(min_length=1, max_length=100)


def _may(request: Request, tenant_id: str) -> None:
    actor_tenant, role = _authorize(request, tenant_id)
    architect._need(role, actor_tenant, tenant_id)


@router.get(BASE)
def all_projects(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _may(request, target_tenant_id)
        return architect.list(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(BASE)
def new_project(target_tenant_id: str, req: NewReq, request: Request) -> Dict[str, Any]:
    try:
        _may(request, target_tenant_id)
        return architect.new(target_tenant_id, req.name, _session_email(request))
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/{{project_id}}")
def one_project(target_tenant_id: str, project_id: str, request: Request) -> Dict[str, Any]:
    try:
        _may(request, target_tenant_id)
        return architect.show(target_tenant_id, project_id)
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/{{project_id}}")
def delete_project(target_tenant_id: str, project_id: str, request: Request) -> Dict[str, Any]:
    try:
        _may(request, target_tenant_id)
        return architect.delete(target_tenant_id, project_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{project_id}}/drawings")
def add_drawing(target_tenant_id: str, project_id: str, req: DrawingReq, request: Request) -> Dict[str, Any]:
    """A DXF, PDF or SVG with its layers."""
    try:
        _may(request, target_tenant_id)
        try:
            data = base64.b64decode(req.file_base64.rpartition(",")[2], validate=True)
        except ValueError:
            raise ValueError("The file did not arrive completely. Please choose it again.") from None
        return architect.add_drawing(target_tenant_id, project_id, req.filename, data)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/{{project_id}}/sheets/{{sheet_id}}")
def lines_of_sheet(target_tenant_id: str, project_id: str, sheet_id: str, request: Request) -> Dict[str, Any]:
    """Every line of one drawing, in metres."""
    try:
        _may(request, target_tenant_id)
        return architect.lines(target_tenant_id, project_id, sheet_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{project_id}}/change")
def change_project(target_tenant_id: str, project_id: str, req: ChangeReq, request: Request) -> Dict[str, Any]:
    """What a person says about layers, drawings and floors."""
    try:
        _may(request, target_tenant_id)
        return architect.change(target_tenant_id, project_id, req.version, [d.model_dump() for d in req.does])
    except Exception as exc:
        _handle_err(exc)
