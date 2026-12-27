"""Who changed what in an institution. How it is kept and checked is in backend/audit_trail.py."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Request, Response

from backend.deps import _authorize, _handle_err, audit_trail, require_access

router = APIRouter(tags=["audit"], dependencies=[Depends(require_access)])
BASE = "/api/v1/audit/{target_tenant_id}"


@router.get(BASE)
def who_changed_what(target_tenant_id: str, request: Request, before: Optional[int] = Query(None, ge=0), search: str = Query("", max_length=100)) -> Dict[str, Any]:
    try:
        _, role = _authorize(request, target_tenant_id)
        return audit_trail.page(target_tenant_id, role, before, search)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/check")
def check_the_list(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        _, role = _authorize(request, target_tenant_id)
        return audit_trail.check(target_tenant_id, role)
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/list.csv")
def list_as_spreadsheet(target_tenant_id: str, request: Request) -> Response:
    try:
        _, role = _authorize(request, target_tenant_id)
        return Response(audit_trail.as_csv(target_tenant_id, role), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="who-changed-what.csv"'})
    except Exception as exc:
        _handle_err(exc)
