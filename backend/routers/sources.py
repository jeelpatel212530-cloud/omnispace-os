"""An institution connects the data it already has. See docs/connect_your_data.md."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from pydantic import ConfigDict, Field

from backend import campus_program
from backend.auth import LISTS
from backend.deps import _authorize_device, _handle_err, _session_email, data_sources, require_access
from backend.routers.auth import _institution_admin
from backend.routers.body import Body, FileText

router = APIRouter(tags=["sources"], dependencies=[Depends(require_access)])

What = Literal["TIMETABLE", "ROOMS"]


class Given(Body):
    """Where the data is. SAVED: the same place as a source that is already connected."""

    kind: Literal["FILE", "WEB", "POSTGRESQL", "MYSQL", "SQL_SERVER", "CAMPUS_PROGRAM", "SAVED"]
    source_id: Optional[str] = None
    file_name: Optional[str] = None
    file_base64: Optional[FileText] = None
    url: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = Field(default=None, ge=0, le=65535)
    database: Optional[str] = None
    user: Optional[str] = None
    password: Optional[str] = None
    own_certificate: bool = False


class Link(Body):
    table: str
    key: str
    text: str


class Plan(Body):
    """What is read, and which column is what."""

    what: What
    table: str = ""
    columns: Dict[str, str] = Field(default_factory=dict, max_length=20)
    links: Dict[str, Link] = Field(default_factory=dict, max_length=10)
    periods: Dict[str, List[str]] = Field(default_factory=dict, max_length=40)
    first_day_number: Literal["MONDAY_1", "MONDAY_0", "SUNDAY_1", "SUNDAY_0"] = "MONDAY_1"
    first_day: Optional[str] = None
    last_day: Optional[str] = None
    building: str = Field(default="", max_length=120)  # rooms: where they are, if the list does not say it
    same_number: Optional[Literal["OTHER", "MOVED"]] = None  # rooms: a known number in another building is another room, or the room moved


class LookReq(Body):
    role: str = ""
    what: What
    given: Given


class PreviewReq(Body):
    role: str = ""
    given: Given
    plan: Plan


class ConnectReq(PreviewReq):
    name: str = Field(default="", max_length=80)
    every_hours: int = Field(default=24, ge=0, le=168)  # 0: only when the admin asks


class ReadReq(Body):
    role: str = ""
    anyway: bool = False  # yes to what is waiting, although it cancels surprisingly much
    change: Optional[str] = None  # the id of what was shown (`waiting.id`)


class ChangeReq(Body):
    role: str = ""
    every_hours: int = Field(ge=0, le=168)


class Line(Body):
    """One finished line from the program inside the campus. Nothing else is taken, so nothing personal can slip in."""

    model_config = ConfigDict(extra="forbid", str_max_length=300)
    line: int = 0
    course_code: Optional[str] = None
    room_code: Optional[str] = None
    day: Optional[str] = None
    date: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    expected_headcount: Optional[str] = None
    group: Optional[str] = None  # of students, like CSE 4A
    code: Optional[str] = None
    name: Optional[str] = None
    building: Optional[str] = None
    floor: Optional[int] = None
    floor_text: Optional[str] = None  # when the floor is not clear
    capacity: Optional[int] = None
    type: Optional[str] = None


class LinesReq(Body):
    source_id: str
    lines: List[Line] = Field(max_length=50_000)


def _admin(request: Request, tenant_id: str, role: str) -> str:
    """Only the institution's own admin connects its data."""
    return _institution_admin(request, tenant_id, role or "CENTRAL_ADMIN")


@router.get("/api/v1/sources/{target_tenant_id}")
def list_sources(target_tenant_id: str, request: Request, role: str = "") -> Dict[str, Any]:
    try:
        _admin(request, target_tenant_id, role)
        return data_sources.listed(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sources/{target_tenant_id}/look")
def look_at_source(target_tenant_id: str, req: LookReq, request: Request) -> Dict[str, Any]:
    try:
        _admin(request, target_tenant_id, req.role)
        return data_sources.look(target_tenant_id, req.what, req.given.model_dump())
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sources/{target_tenant_id}/preview")
def preview_source(target_tenant_id: str, req: PreviewReq, request: Request) -> Dict[str, Any]:
    try:
        _admin(request, target_tenant_id, req.role)
        return data_sources.preview(target_tenant_id, req.given.model_dump(), req.plan.model_dump())
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sources/{target_tenant_id}/connect")
def connect_source(target_tenant_id: str, req: ConnectReq, request: Request) -> Dict[str, Any]:
    try:
        _admin(request, target_tenant_id, req.role)
        return data_sources.connect(
            target_tenant_id, req.name, req.given.model_dump(), req.plan.model_dump(), req.every_hours, _session_email(request))
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/sources/{target_tenant_id}/{source_id}/read")
def read_source(target_tenant_id: str, source_id: str, req: ReadReq, request: Request) -> Dict[str, Any]:
    try:
        _admin(request, target_tenant_id, req.role)
        return data_sources.read_again(target_tenant_id, source_id, req.anyway, req.change)
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/v1/sources/{target_tenant_id}/{source_id}")
def change_source(target_tenant_id: str, source_id: str, req: ChangeReq, request: Request) -> Dict[str, Any]:
    try:
        _admin(request, target_tenant_id, req.role)
        return data_sources.change(target_tenant_id, source_id, req.every_hours)
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/sources/{target_tenant_id}/{source_id}")
def stop_source(target_tenant_id: str, source_id: str, request: Request, role: str = "") -> Dict[str, Any]:
    try:
        _admin(request, target_tenant_id, role)
        return data_sources.stop(target_tenant_id, source_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/sources/{target_tenant_id}/campus-program.py")
def download_campus_program(target_tenant_id: str, request: Request, role: str = "") -> PlainTextResponse:
    """The program for a database that is only reachable inside the campus. It holds no key and no password."""
    try:
        _admin(request, target_tenant_id, role)
        return PlainTextResponse(
            campus_program.text(), media_type="text/x-python; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="omnispace_campus.py"'})
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/connectors/{target_tenant_id}/source-lines")
def receive_source_lines(target_tenant_id: str, req: LinesReq, request: Request) -> Dict[str, Any]:
    """Finished lines from the program inside the campus, with a key that this institution's admin made."""
    try:
        _authorize_device(request, target_tenant_id, (), LISTS)
        return data_sources.received(target_tenant_id, req.source_id, [
            {k: v for k, v in line.model_dump().items() if v is not None or k in ("capacity", "floor", "building", "name", "code") and line.code is not None}
            for line in req.lines
        ])
    except Exception as exc:
        _handle_err(exc)
