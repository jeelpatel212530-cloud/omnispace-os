"""The branches of an organisation: all of them on one page, adding, changing and closing one. The rules are in backend/branches.py."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from backend import branches as rules
from backend.core import ConflictError, PermissionDeniedError, TenantIsolationError
from backend.deps import ORG_ADMIN_ROLES, _authorize, _current_session, _handle_err, branches, governance_engine, people, require_access, storage_engine, store
from backend.routers.body import Body

router = APIRouter(tags=["branches"], dependencies=[Depends(require_access)])
BASE = "/api/v1/branches/{target_tenant_id}"


class Details(Body):
    name: Optional[str] = Field(default=None, max_length=80)
    country: Optional[str] = Field(default=None, max_length=2)
    city: Optional[str] = Field(default=None, max_length=80)
    address: Optional[str] = Field(default=None, max_length=300)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    timezone: Optional[str] = Field(default=None, max_length=64)
    rest_days: Optional[List[int]] = Field(default=None, max_length=7)
    visitors: Optional[bool] = None
    server: Optional[str] = Field(default=None, max_length=300)  # the branch runs OmniSpace on its own server, at this address
    lends_computers: Optional[bool] = None  # only the main branch: its computers may work for the others


class NewBranch(Details):
    admin_email: str = Field(default="", max_length=200)
    same_departments: bool = True


class ChangeBranch(Details):
    keep_clock: Optional[bool] = None  # with another time zone: coming classes keep the time on the clock (True) or the moment (False)


class CloseReq(Body):
    closed: bool


class MoveBuilding(Body):
    building_id: str = Field(max_length=60)
    to: str = Field(max_length=80)


def _me(request: Request, tenant_id: str) -> Tuple[str, str, str]:
    """(where somebody belongs, what they are there, their address), whichever branch they are looking at now."""
    session = _current_session(request)
    if session is None:  # without signing in, on somebody's own computer
        return rules.head_of(store.organizations, tenant_id), "CENTRAL_ADMIN", ""
    if session.get("home_role") in ("MASTER_OWNER", "MASTER_ADMIN"):  # let in by the admin of this one institution
        _authorize(request, tenant_id)
        return tenant_id, "CENTRAL_ADMIN", str(session["email"])
    return str(session["home_tenant_id"]), str(session["home_role"]), str(session["email"])


def _organisation_admin(request: Request, tenant_id: str) -> str:
    """The main branch, if this is one of its admins."""
    _authorize(request, tenant_id, ORG_ADMIN_ROLES)
    head = rules.head_of(store.organizations, tenant_id)
    home, role, _ = _me(request, tenant_id)
    if home != head or role != "CENTRAL_ADMIN":
        raise PermissionDeniedError("Only an admin of the main branch can do this.")
    return head


def _of_it(tenant_id: str, branch: str) -> Dict[str, Any]:
    if not rules.related(store.organizations, tenant_id, branch):
        raise TenantIsolationError("This branch does not belong to your organisation.")
    return store.organizations[branch]


@router.get(BASE)
def list_branches(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    """All branches of the organisation with their local time, and what the person may do in each."""
    try:
        home, role, email = _me(request, target_tenant_id)
        if not rules.related(store.organizations, home, target_tenant_id):
            _authorize(request, target_tenant_id)  # says no
            raise PermissionDeniedError("You do not have access to this organisation.")
        return branches.overview(target_tenant_id, home, role, email)
    except Exception as exc:
        _handle_err(exc)


@router.post(BASE)
def add_branch(target_tenant_id: str, req: NewBranch, request: Request) -> Dict[str, Any]:
    """A new branch, empty, with the plan and the settings of the organisation. Whoever is named as its admin gets that role when they sign in."""
    try:
        head = _organisation_admin(request, target_tenant_id)
        there, most = rules.family(store.organizations, head), branches.most(head)
        if most is not None and len(there) >= most:
            raise ConflictError(f"Branches: your plan allows {most}. Ask the people who run OmniSpace for you for more.")
        if len(there) >= rules.MOST:
            raise ConflictError(f"An organisation can have {rules.MOST} branches at most.")
        if not rules.about(store.organizations[head]).get("country"):
            raise ConflictError("First say where your main branch is: its country and time zone.")
        given = req.model_dump(exclude_unset=True, exclude={"admin_email", "same_departments", "lends_computers"})
        clean = branches.check(head, given, new=True)
        email = req.admin_email.strip()
        if email:
            people.check_free(email, head)
        main = store.organizations[head]
        made = storage_engine.provision_organization(f"{main['name']}, {clean['name']}", deployment_tier=main.get("deployment_tier", "SAAS"), preferred_cloud="OMNISPACE_MANAGED_ISOLATED", campus_name=clean["name"])
        tenant_id = made["organization"]["tenant_id"]
        branches.added(head, tenant_id, clean, req.same_departments)
        if email:
            governance_engine.invite_first_admin(tenant_id, email)
        return {"tenant_id": tenant_id, "name": clean["name"]}
    except Exception as exc:
        _handle_err(exc)


@router.patch(f"{BASE}/{{branch_id}}")
def change_branch(target_tenant_id: str, branch_id: str, req: ChangeBranch, request: Request) -> Dict[str, Any]:
    """Where a branch is, its time zone, its free days, and who may look around. Its own admin can do that, and the admins of the main branch."""
    try:
        _of_it(target_tenant_id, branch_id)
        if branch_id != target_tenant_id:
            _organisation_admin(request, target_tenant_id)
        else:
            _authorize(request, branch_id, ORG_ADMIN_ROLES)
        given = req.model_dump(exclude_unset=True, exclude={"keep_clock"})
        org = store.organizations[branch_id]
        if given.get("server") and (not org.get("group") or branches.sizes(branch_id, branches._count())["rooms"]):
            raise ConflictError("Only a branch without rooms here can be on its own server. Move its data there first.")
        if "lends_computers" in given and org.get("group"):
            raise ConflictError("Only the main branch can lend its computers.")
        clean = branches.check(branch_id, given)
        moved = branches.other_clock(branch_id, clean["timezone"], req.keep_clock) if "timezone" in clean else 0
        branches.save(branch_id, clean)
        return {"tenant_id": branch_id, "name": rules.short_name(org), "classes_moved": moved}
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/{{branch_id}}/closed")
def close_branch(target_tenant_id: str, branch_id: str, req: CloseReq, request: Request) -> Dict[str, Any]:
    """Nobody but the admins of the main branch gets into a closed branch. Nothing is deleted, and it can be opened again."""
    try:
        _of_it(target_tenant_id, branch_id)
        _organisation_admin(request, target_tenant_id)
        coming = branches.coming_classes(branch_id) if req.closed else 0
        org = branches.close(branch_id, req.closed)
        return {"tenant_id": branch_id, "name": rules.short_name(org), "closed": req.closed, "coming_classes": coming}
    except Exception as exc:
        _handle_err(exc)


@router.post(f"{BASE}/move-building")
def move_building(target_tenant_id: str, req: MoveBuilding, request: Request) -> Dict[str, Any]:
    """A building of this branch, with its rooms and drawings, goes to another one."""
    try:
        _organisation_admin(request, target_tenant_id)
        _of_it(target_tenant_id, req.to)
        return branches.move_building(req.building_id, target_tenant_id, req.to)
    except Exception as exc:
        _handle_err(exc)
