"""The parts, the plan and the look of an institution. The rules are in backend/institution_parts.py."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from backend import institution_parts as parts
from backend.deps import ORG_ADMIN_ROLES, _authorize, _handle_err, require_access, store
from backend.routers.body import Body
from backend.routers.health import _require_platform_session

router = APIRouter(tags=["institution"], dependencies=[Depends(require_access)])


class PartsReq(Body):
    parts_off: List[str] = Field(max_length=40)


class LookReq(Body):
    colour: str = Field(default="", max_length=7)
    logo: Optional[str] = Field(default=None, max_length=90_000)


class PlanReq(Body):
    name: str = Field(default="", max_length=60)
    until: str = Field(default="", max_length=10)
    parts: Optional[List[str]] = Field(default=None, max_length=40)  # None: all of them, also ones that are built later
    limits: Dict[str, Optional[int]] = Field(default_factory=dict, max_length=20)


@router.get("/api/v1/institution/{target_tenant_id}/parts")
def get_parts(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return parts.overview(store, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/institution/{target_tenant_id}/parts")
def set_parts(target_tenant_id: str, req: PartsReq, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        parts.switch(store._assert_tenant(target_tenant_id), req.parts_off)
        return parts.overview(store, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/institution/{target_tenant_id}/look")
def get_look(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id)
        return parts.look(store, target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/institution/{target_tenant_id}/look")
def set_look(target_tenant_id: str, req: LookReq, request: Request) -> Dict[str, Any]:
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        return parts.set_look(store, target_tenant_id, req.colour, req.logo)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/plans/{target_tenant_id}")
def get_plan(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _require_platform_session(request)
        return parts.plan(store._assert_tenant(target_tenant_id))
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/plans/{target_tenant_id}")
def set_plan(target_tenant_id: str, req: PlanReq, request: Request) -> Dict[str, Any]:
    try:
        _require_platform_session(request, owner=True)
        store._assert_tenant(target_tenant_id)
        return parts.set_plan(store.organizations, target_tenant_id, req.name, req.until, req.parts, req.limits)
    except Exception as exc:
        _handle_err(exc)
