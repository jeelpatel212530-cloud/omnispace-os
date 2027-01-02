"""Drawings, models and pictures of architects as one building in 3D. The rules are in backend/architect.py."""

from __future__ import annotations

import base64
import urllib.parse
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import Field

from backend.deps import _authorize, _handle_err, _session_email, architect, require_access
from backend.routers.body import Body, FileText

router = APIRouter(tags=["from an architect"], dependencies=[Depends(require_access)])
BASE = "/api/v1/architect/{target_tenant_id}"


class NewReq(Body):
    name: str = Field(default="", max_length=200)


class DrawingReq(Body):
    filename: str = Field(max_length=1000)  # shortened by short_name()
    file_base64: FileText


class FileReq(Body):
    filename: str = Field(max_length=1000)  # shortened by short_name()
    bytes: int = Field(ge=0, le=4_000_000_000)
    sha256: str = Field(pattern=r"^([0-9a-f]{64})?$")  # empty where the browser cannot count it: then only the size is compared


class DoReq(Body):
    do: Literal["name", "layer", "sheet", "floor", "remove", "file", "point"]
    sheet: str = Field(default="", max_length=20)
    layer: Optional[int] = None
    everywhere: bool = False
    kind: Optional[str] = Field(default=None, max_length=30)
    shown: Optional[bool] = None
    height: Optional[float] = Field(default=None, allow_inf_nan=False)
    size: Optional[float] = Field(default=None, allow_inf_nan=False)
    forget: List[Literal["height", "size", "shown", "place"]] = Field(default_factory=list, max_length=3)
    level: Optional[int] = None
    length: Optional[float] = Field(default=None, allow_inf_nan=False)
    dx: Optional[float] = Field(default=None, allow_inf_nan=False)
    dy: Optional[float] = Field(default=None, allow_inf_nan=False)
    name: Optional[str] = Field(default=None, max_length=200)
    storey: Optional[float] = Field(default=None, allow_inf_nan=False)
    file: str = Field(default="", max_length=20)
    gone: bool = False
    around: Optional[bool] = None
    point: str = Field(default="", max_length=20)
    to: str = Field(default="", max_length=20)
    text: str = Field(default="", max_length=400)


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


# ---- models and pictures ------------------------------------------------------------------------------------------------------
async def _sent(request: Request) -> bytes:
    return await request.body()


@router.post(f"{BASE}/{{project_id}}/files")
def start_file(target_tenant_id: str, project_id: str, req: FileReq, request: Request) -> Dict[str, Any]:
    """Says that a model or a picture is coming, and hears in how many pieces."""
    try:
        _may(request, target_tenant_id)
        return architect.start_file(target_tenant_id, project_id, req.filename, req.bytes, req.sha256)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/{{project_id}}/files/{{file_id}}/pieces/{{number}}")
def one_piece(target_tenant_id: str, project_id: str, file_id: str, number: int, request: Request, data: bytes = Depends(_sent)) -> Dict[str, Any]:
    """The bytes themselves, and no JSON."""
    try:
        _may(request, target_tenant_id)
        return architect.file_piece(target_tenant_id, project_id, file_id, number, data)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{project_id}}/files/{{file_id}}/done")
def file_done(target_tenant_id: str, project_id: str, file_id: str, request: Request) -> Dict[str, Any]:
    try:
        _may(request, target_tenant_id)
        return architect.file_done(target_tenant_id, project_id, file_id)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/{{project_id}}/files/{{file_id}}")
def file_content(target_tenant_id: str, project_id: str, file_id: str, request: Request, original: bool = False) -> Response:
    """The file, byte for byte as it came. Of an IFC the shapes that were built from it, unless the original is asked for."""
    try:
        _may(request, target_tenant_id)
        data, size, kind, name = architect.file_content(target_tenant_id, project_id, file_id, original)
        headers = {"Content-Length": str(size), "Cache-Control": "private, max-age=604800, immutable", "Content-Security-Policy": "default-src 'none'; sandbox", "X-Content-Type-Options": "nosniff"}
        if original:
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}"
        return StreamingResponse(data, media_type=kind, headers=headers)
    except Exception as exc:
        _handle_err(exc)
