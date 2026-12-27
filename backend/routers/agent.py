"""The operations agent: what it found, what it did, and what people decide about it. The work is in backend/operations_agent.py."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Request

from backend.deps import _authorize, _handle_err, _session_email, operations_agent, require_access
from backend.routers.body import Body

router = APIRouter(tags=["operations agent"], dependencies=[Depends(require_access)])
BASE = "/api/v1/agent/{target_tenant_id}"


class AgentSettingsReq(Body):
    mode: Literal["OFF", "SUGGEST", "ACT"]
    by_itself: List[str] = []


def _who(request: Request, tenant_id: str) -> Tuple[str, Optional[str]]:
    _, role = _authorize(request, tenant_id)
    return role, _session_email(request)


@router.get(BASE)
def overview(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        return operations_agent.overview(target_tenant_id, _who(request, target_tenant_id)[0])
    except Exception as exc:
        _handle_err(exc)


@router.put(f"{BASE}/settings")
def change_settings(target_tenant_id: str, req: AgentSettingsReq, request: Request) -> Dict[str, Any]:
    try:
        return operations_agent.change_settings(target_tenant_id, _who(request, target_tenant_id)[0], req.mode, req.by_itself)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/run")
def run_now(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        operations_agent._may(_who(request, target_tenant_id)[0])
        return operations_agent.run(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/proposals/{{proposal_id}}/{{decision}}")
def decide(target_tenant_id: str, proposal_id: str, decision: Literal["approve", "decline", "undo"], request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        do = {"approve": operations_agent.approve, "decline": operations_agent.decline, "undo": operations_agent.undo}[decision]
        return do(target_tenant_id, role, email, proposal_id)
    except Exception as exc:
        _handle_err(exc)
