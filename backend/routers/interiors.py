"""What an institution puts into its buildings in 3D, and its files for them. The rules are in backend/interiors.py and backend/own_files.py."""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any, Dict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field

from backend import interiors as rules
from backend.core import TenantIsolationError
from backend.deps import ORG_ADMIN_ROLES, _authorize, _current_session, _handle_err, interiors, own_files, require_access
from backend.routers.body import Body, FileText

router = APIRouter(tags=["buildings in 3D"], dependencies=[Depends(require_access)])
BASE = "/api/v1/interiors/{target_tenant_id}"
PIECE = 1_000_000  # bytes in one answer to a player that asks for a part of a video


class InteriorReq(Body):
    version: int
    content: Dict[str, Any]


class NewFileReq(Body):
    name: str = Field(max_length=200)
    file_base64: FileText


class WishReq(Body):
    text: str = Field(min_length=1, max_length=2000)
    content: Dict[str, Any]  # what is on the screen now, saved or not
    here: str = Field(default="", max_length=24)  # the room in which somebody stands


@router.get(f"{BASE}/lists")
def lists(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    """What can be chosen from in the editor."""
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return rules.catalogue()
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/buildings/{{building_id}}")
def show(target_tenant_id: str, building_id: str, request: Request) -> Dict[str, Any]:
    """For everybody of the institution: what they see in this building."""
    try:
        _authorize(request, target_tenant_id)
        return interiors.show(target_tenant_id, building_id)
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/buildings/{{building_id}}")
def save(target_tenant_id: str, building_id: str, req: InteriorReq, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return interiors.save(target_tenant_id, building_id, req.content, req.version)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/buildings/{{building_id}}/earlier")
def earlier(target_tenant_id: str, building_id: str, request: Request, version: int = 0) -> Dict[str, Any]:
    """The states before this one, or one of them as a draft."""
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return {"content": interiors.earlier(target_tenant_id, building_id, version)} if version else {"earlier": interiors.history(target_tenant_id, building_id)}
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/buildings/{{building_id}}/wish")
def wish(target_tenant_id: str, building_id: str, req: WishReq, request: Request) -> Dict[str, Any]:
    """What somebody would like, in their own words: a draft to look at. Nothing is saved by this."""
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return interiors.wish(target_tenant_id, building_id, req.text, req.content, req.here)
    except Exception as exc:
        _handle_err(exc)


# ---- files ----------------------------------------------------------------------------------------------------------------
@router.get(f"{BASE}/files")
def list_files(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return own_files.overview(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/files")
def add_file(target_tenant_id: str, req: NewFileReq, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        try:
            data = base64.b64decode(req.file_base64, validate=True)
        except binascii.Error as exc:
            raise ValueError("The file did not arrive completely. Please send it again.") from exc
        return {k: v for k, v in own_files.add(target_tenant_id, req.name, data).items() if k != "tenant_id"}
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/files/{{file_id}}")
def delete_file(target_tenant_id: str, file_id: str, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        name = own_files.one(target_tenant_id, file_id)["name"]
        if used := interiors.uses(target_tenant_id, file_id):
            raise ValueError(f"'{name}' is seen in {', '.join(used[:3])}. Take it out there first.")
        own_files.delete(target_tenant_id, file_id)
        return {"deleted": file_id}
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/files/{{file_id}}")
def file_content(target_tenant_id: str, file_id: str, request: Request) -> Response:
    """The file itself, for everybody of the institution. A player gets a video in parts."""
    try:
        _authorize(request, target_tenant_id)
        about = own_files.one(target_tenant_id, file_id)
        if (_current_session(request) or {}).get("visiting") and not interiors.uses(target_tenant_id, file_id):
            raise TenantIsolationError("This file is not there any more.")  # a draft of another branch is not theirs to see
        data = own_files.content(target_tenant_id, file_id)
        headers = {"Cache-Control": "private, max-age=604800, immutable", "Accept-Ranges": "bytes", "Content-Security-Policy": "default-src 'none'; sandbox"}
        asked = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", ""))
        if not asked or not (asked[1] or asked[2]):
            return Response(data, media_type=about["type"], headers=headers)
        first = int(asked[1]) if asked[1] else max(0, len(data) - int(asked[2]))
        last = min(len(data) - 1, first + PIECE - 1, int(asked[2]) if asked[1] and asked[2] else len(data))
        if first > last:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{len(data)}"})
        return Response(data[first:last + 1], status_code=206, media_type=about["type"], headers={**headers, "Content-Range": f"bytes {first}-{last}/{len(data)}"})
    except Exception as exc:
        _handle_err(exc)
