"""How many rooms will be needed, and what if. The counting is in backend/foresight.py."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from backend.core import PermissionDeniedError
from backend.deps import _authorize, _handle_err, foresight, require_access
from backend.routers.body import Body

router = APIRouter(tags=["looking ahead"], dependencies=[Depends(require_access)])
BASE = "/api/v1/foresight/{target_tenant_id}"
MAY = ("CENTRAL_ADMIN", "FACILITY_MANAGER")


class NewRooms(Body):
    count: int
    seats: int


class WhatIfReq(Body):
    week: str = Field(max_length=10)
    more_students: int = 0  # percent
    closed: List[str] = Field(default_factory=list, max_length=500)  # ids of buildings and rooms
    new_rooms: List[NewRooms] = Field(default_factory=list, max_length=10)


def _look(request: Request, tenant_id: str) -> None:
    _, role = _authorize(request, tenant_id)
    if role not in MAY:
        raise PermissionDeniedError("Only the admin and facility managers can look ahead.")


@router.get(BASE)
def look_ahead(
    target_tenant_id: str, request: Request, measure: str = Query(default="hours", max_length=10), scope: str = Query(default="", max_length=90),
) -> Dict[str, Any]:
    try:
        _look(request, target_tenant_id)
        return foresight.ahead(target_tenant_id, measure, scope)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/what-if")
def what_if(target_tenant_id: str, req: WhatIfReq, request: Request) -> Dict[str, Any]:
    """Only counts. Nothing is changed or saved."""
    try:
        _look(request, target_tenant_id)
        return foresight.what_if(target_tenant_id, req.week, req.more_students, req.closed, [(r.count, r.seats) for r in req.new_rooms])
    except Exception as exc:
        _handle_err(exc)
