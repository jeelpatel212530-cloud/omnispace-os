"""Computers of an institution that do heavy work for it. What they are for is in backend/campus_computers.py."""

from __future__ import annotations

import asyncio
import hashlib
from time import monotonic
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field

from backend.auth import COMPUTING, AuthError
from backend.campus_computers import computers
from backend.core import TenantIsolationError
from backend.deps import ORG_ADMIN_ROLES, _authorize, _connector_key, _handle_err, auth_manager, require_access, store
from backend.routers.body import Body
from backend.solving import here_up_to

router = APIRouter(tags=["computers of the institution"], dependencies=[Depends(require_access)])
BASE = "/api/v1/connectors/{target_tenant_id}"
LONGEST_WAIT = 25.0  # a request that is held longer is cut off by some networks


class TakeReq(Body):
    offers: Dict[Literal["solve", "chat", "embed", "pictures", "about"], str] = Field(default_factory=dict)
    wants: List[Literal["solve", "chat", "embed", "pictures"]] = Field(max_length=4)
    wait: float = Field(default=20, ge=0, le=60)


class DoneReq(Body):
    answer: Optional[Dict[str, Any]] = None
    problem: str = Field(default="", max_length=1000)


def _computer(request: Request, tenant_id: str) -> Tuple[str, str]:
    """
    (id of its key, its name). A key that was good is remembered for a while: these requests come all day long, and a database that is
    asked every few seconds never sleeps.
    """
    raw = _connector_key(request) or ""
    digest = hashlib.sha256(raw.encode()).hexdigest()
    known = computers.known_key(digest)
    if known is None:
        own = auth_manager.sensor_key(raw)
        if own is None:
            raise AuthError("This key does not exist or was ended. Make one for computing under Room sensors.")
        auth_manager.may_send(raw, str(own["tenant_id"]), COMPUTING)  # says what the key is for if it is another purpose
        known = (str(own["tenant_id"]), str(own["token_id"]), str(own["label"]))
        computers.remember_key(digest, *known)
    if known[0] != tenant_id or tenant_id not in store.organizations:
        raise AuthError("This key belongs to another institution.")
    return known[1], known[2]


@router.post(f"{BASE}/jobs/take")
async def take_job(target_tenant_id: str, req: TakeReq, request: Request) -> Dict[str, Any]:
    """Is there something to do? The question is held for some seconds, so that work begins at once and few questions are needed."""
    try:
        key_id, name = await run_in_threadpool(_computer, request, target_tenant_id)
        until = monotonic() + min(req.wait, LONGEST_WAIT)
        while True:
            job = computers.take(target_tenant_id, key_id, name, dict(req.offers), list(req.wants))
            if job or monotonic() >= until:
                return {"job": job}
            await asyncio.sleep(0.25)
            if await request.is_disconnected() or not computers.is_known(key_id):
                return {"job": None}
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/jobs/{{job_id}}/done")
def job_done(target_tenant_id: str, job_id: str, req: DoneReq, request: Request) -> Dict[str, Any]:
    try:
        key_id, _ = _computer(request, target_tenant_id)
        return {"taken": computers.finish(target_tenant_id, key_id, job_id, req.answer, req.problem)}
    except Exception as exc:
        _handle_err(exc)


@router.get(f"{BASE}/computers")
def list_computers(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    """For the admin: which computers are there, what they can do, and what they have done since this server started."""
    try:
        _authorize(request, target_tenant_id, ORG_ADMIN_ROLES)
        if target_tenant_id not in store.organizations:
            raise TenantIsolationError("This institution does not exist.")
        return {"computers": computers.status(target_tenant_id), "server_limit": here_up_to()}
    except Exception as exc:
        _handle_err(exc)
