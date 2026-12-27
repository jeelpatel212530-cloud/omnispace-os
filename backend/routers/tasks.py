"""Tasks of several steps, and what waits for a yes. The rules are in backend/supervisor.py."""

from __future__ import annotations

from typing import Any, Dict, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from backend.deps import _authorize, _handle_err, _session_email, operations_agent, require_access, supervisor
from backend.routers.body import Body

router = APIRouter(tags=["tasks"], dependencies=[Depends(require_access)])
BASE = "/api/v1/tasks/{target_tenant_id}"
ONE = f"{BASE}/{{task_id}}"


class NewTaskReq(Body):
    text: str = Field(default="", max_length=4000)
    key: str = Field(min_length=8, max_length=64)  # made by the page, so that the same request twice is one task
    recipe: str = Field(default="", max_length=20)
    args: Dict[str, Any] = Field(default_factory=dict, max_length=10)


class AnswerReq(Body):
    args: Dict[str, Any] = Field(max_length=10)


class StepReq(Body):
    token: str = Field(default="", max_length=64)


def _who(request: Request, tenant_id: str) -> Tuple[str, Optional[str], str]:
    actor, role = _authorize(request, tenant_id)
    return role, _session_email(request), actor


@router.get(BASE)
def list_tasks(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email, _ = _who(request, target_tenant_id)
        return supervisor.overview(target_tenant_id, role, email, operations_agent)
    except Exception as exc:
        _handle_err(exc)


@router.post(BASE)
def new_task(target_tenant_id: str, req: NewTaskReq, request: Request) -> Dict[str, Any]:
    try:
        role, email, _ = _who(request, target_tenant_id)
        return supervisor.new(target_tenant_id, role, email, req.text, req.key, req.recipe, req.args)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{ONE}/answer")
def answer_task(target_tenant_id: str, task_id: str, req: AnswerReq, request: Request) -> Dict[str, Any]:
    try:
        role, email, _ = _who(request, target_tenant_id)
        return supervisor.answer(target_tenant_id, role, email, task_id, req.args)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{ONE}/step")
def next_step(target_tenant_id: str, task_id: str, req: StepReq, request: Request) -> Dict[str, Any]:
    try:
        role, email, actor = _who(request, target_tenant_id)
        return supervisor.step(target_tenant_id, role, email, actor, task_id, req.token)
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{ONE}/{{decision}}")
def decide_task(target_tenant_id: str, task_id: str, decision: Literal["yes", "no", "cancel"], request: Request) -> Dict[str, Any]:
    try:
        role, email, actor = _who(request, target_tenant_id)
        if decision == "cancel":
            return supervisor.cancel(target_tenant_id, role, email, task_id)
        return supervisor.decide(target_tenant_id, role, email, actor, task_id, decision == "yes")
    except Exception as exc:
        _handle_err(exc)


@router.delete(ONE)
def delete_task(target_tenant_id: str, task_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email, _ = _who(request, target_tenant_id)
        return supervisor.delete(target_tenant_id, role, email, task_id)
    except Exception as exc:
        _handle_err(exc)
