"""The campus from its own map. The rules are in backend/campus_maps.py."""

from __future__ import annotations

import base64
from typing import Any, Dict, List, Tuple

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from backend.campus_maps import MOST_PLACES
from backend.deps import _authorize, _handle_err, campus_maps, require_access
from backend.routers.body import Body, FileText

router = APIRouter(tags=["campus map"], dependencies=[Depends(require_access)])
BASE = "/api/v1/campus/{target_tenant_id}/map"


class MapReq(Body):
    filename: str = Field(max_length=200)
    file_base64: FileText
    long: float = Field(default=0, ge=0, le=20_000, allow_inf_nan=False)  # metres from the left to the right edge of the picture; 0: not known


class PlaceReq(Body):
    name: str = Field(max_length=120)
    kind: str = Field(max_length=40)
    kind_name: str = Field(default="", max_length=60)
    floors: int = Field(default=1, ge=0, le=60)
    shape: List[Tuple[float, float]] = Field(min_length=3, max_length=400)
    there: str = Field(default="", max_length=80)  # the building of the institution that this is


class RoadReq(Body):
    line: List[Tuple[float, float]] = Field(min_length=3, max_length=5000)
    holes: List[List[Tuple[float, float]]] = Field(default_factory=list, max_length=500)  # what lies between the roads


class AddReq(Body):
    size: Tuple[float, float]
    metre: float = Field(allow_inf_nan=False)
    places: List[PlaceReq] = Field(max_length=MOST_PLACES)
    roads: List[RoadReq] = Field(default_factory=list, max_length=500)
    north: float = Field(default=0, ge=0, le=360, allow_inf_nan=False)  # degrees from the upper edge of the picture to the right


@router.post(f"{BASE}/read")
def read_campus_map(target_tenant_id: str, req: MapReq, request: Request) -> Dict[str, Any]:
    """What is on a picture of the campus map. Nothing is stored."""
    try:
        actor_tenant, role = _authorize(request, target_tenant_id)
        try:
            data = base64.b64decode(req.file_base64.rpartition(",")[2], validate=True)
        except ValueError:
            raise ValueError("The file did not arrive completely. Please choose it again.") from None
        return campus_maps.read(target_tenant_id, role, actor_tenant, req.filename, data, req.long)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/add")
def add_from_campus_map(target_tenant_id: str, req: AddReq, request: Request) -> Dict[str, Any]:
    """The places that were left in the list, each where it stands on the map."""
    try:
        actor_tenant, role = _authorize(request, target_tenant_id)
        return campus_maps.add(target_tenant_id, role, actor_tenant, req.size, req.metre, [p.model_dump() for p in req.places], [r.model_dump() for r in req.roads], req.north)
    except Exception as exc:
        _handle_err(exc)
