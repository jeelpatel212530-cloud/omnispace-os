"""Authentication, RBAC, Persistent Role-Switch & Scoped Kiosk Device Tokens APIRouter (Steps 1, 4 & 5)."""

from __future__ import annotations

import logging
import secrets
import urllib.parse
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import Field

from backend.auth import REFRESH_COOKIE_NAME, REFRESH_COOKIE_PATH, SESSION_COOKIE_NAME, STATE_COOKIE_NAME, AuthError
from backend.branches import short_name
from backend.campus_computers import computers
from backend.core import PermissionDeniedError, TenantIsolationError
from backend.database import DatabaseUnavailableError
from backend.deps import (
    OPS_ROLES,
    PLATFORM_ROLES,
    InstitutionClosedError,
    _authorize,
    _current_session,
    _handle_err,
    _resolve_actor,
    auth_manager,
    branches,
    festive,
    governance_engine,
    http_logger,
    local_accounts,
    people,
    persistence,
    platform_access,
    platform_gate,
    rbac,
    require_mutation_auth,
    store,
)
from backend.layout import PLATFORM
from backend.local_accounts import LONGEST
from backend.logging_utils import log_event
from backend.public_address import is_https, public_address, sender_of
from backend.routers.body import Body

router = APIRouter(dependencies=[Depends(require_mutation_auth)])


class UserRoleUpdateReq(Body):
    role: str
    tenant_id: Optional[str] = None


class RoleVisibilityReq(Body):
    show_role_publicly: bool


class RoleSwitchToggleReq(Body):
    enabled: bool


class RefreshTokenReq(Body):
    refresh_token: Optional[str] = None


class RevokeTokenReq(Body):
    token: Optional[str] = None
    reason: str = "manual_revoke"


class GuestTokenReq(Body):
    tenant_id: str
    role: str
    room_scope: List[str]
    ttl_minutes: int = 120
    label: str = "Visiting Faculty"


class PasswordReq(Body):
    email: str = Field(max_length=200)
    password: str = Field(max_length=LONGEST)
    code: str = Field("", max_length=100)


class SignInCodeReq(Body):
    role: str = "CENTRAL_ADMIN"


class KioskDeviceTokenReq(Body):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    space_id: str
    zone_id: str = ""
    label: str = "Room Kiosk"
    ttl_days: int = 90


def _keep_signed_in(resp: Response, access: str, refresh: str, secure: bool) -> None:
    resp.set_cookie(key=SESSION_COOKIE_NAME, value=access, max_age=86400 * 7, path="/", httponly=True, samesite="lax", secure=secure)
    resp.set_cookie(key=REFRESH_COOKIE_NAME, value=refresh, max_age=86400 * 30, path=REFRESH_COOKIE_PATH, httponly=True, samesite="lax", secure=secure)


@router.post("/api/v1/auth/password")
def sign_in_with_password(req: PasswordReq, request: Request) -> JSONResponse:
    """Only on an institution's own server. With a code from the admin the password becomes the new one."""
    try:
        cookie = local_accounts.cookie_name(req.email)
        user, done = local_accounts.sign_in(store, req.email, req.password, req.code, sender_of(request), request.cookies.get(cookie, ""))
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    resp = JSONResponse({"status": done})
    resp.set_cookie(cookie, local_accounts.known_browser(req.email), max_age=86400 * 365, path="/api/v1/auth/password", httponly=True, samesite="lax", secure=is_https(request))
    _keep_signed_in(resp, auth_manager.issue_session_token(user), auth_manager.issue_refresh_token(user), is_https(request))
    return resp


def _may_make_code(request: Request, tenant_id: str, email: str) -> None:
    """
    Whoever has a code can sign in as that person, in every branch. So it is made where the person belongs, and only by an admin of the main
    branch if they are on the list of another branch too: its admin has not agreed that somebody elsewhere can act in their name.
    """
    family, home = branches.family_of(tenant_id), auth_manager.home_of(email)
    lists = [t for t in family if t == home or any(m["email"].lower() == email.lower() for m in governance_engine.members(t))]
    if home != tenant_id and home in family:
        raise PermissionDeniedError(f"They belong to {short_name(store.organizations[home])}. Ask the admin there for a code.")
    session = _current_session(request) or {}
    if len(lists) > 1 and (session.get("home_tenant_id"), session.get("home_role")) != (family[0], "CENTRAL_ADMIN"):
        raise PermissionDeniedError("They are in several branches, so only an admin of the main branch can make a code for them.")


@router.post("/api/v1/auth/{target_tenant_id}/codes/{member_id}")
def make_sign_in_code(target_tenant_id: str, member_id: str, req: SignInCodeReq, request: Request) -> Dict[str, Any]:
    """A code with which one person on the list chooses a password. Shown once, never again."""
    try:
        admin = _institution_admin(request, target_tenant_id, req.role)
        member = governance_engine.member_by_id(target_tenant_id, member_id)
        _may_make_code(request, target_tenant_id, member["email"])
        return local_accounts.make_code(store, target_tenant_id, member, admin)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/auth/status")
@router.get("/api/v1/auth/status")
def auth_status(request: Request) -> Dict[str, Any]:
    return auth_manager.status_summary(public_address(request))


@router.get("/api/auth/login")
@router.get("/api/v1/auth/login")
def auth_login(request: Request) -> RedirectResponse:
    if not auth_manager.is_configured():
        return RedirectResponse(url="/?auth_error=Google+OAuth+is+not+configured+yet", status_code=302)
    state = secrets.token_urlsafe(24)
    redirect_uri = auth_manager.resolve_redirect_uri(public_address(request))
    login_url = auth_manager.build_login_url(state=state, redirect_uri=redirect_uri)
    resp = RedirectResponse(url=login_url, status_code=302)
    secure = redirect_uri.startswith("https://")
    resp.set_cookie(
        key=STATE_COOKIE_NAME,
        value=state,
        max_age=600,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    return resp


@router.get("/api/auth/callback")
@router.get("/api/v1/auth/callback")
def auth_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
) -> RedirectResponse:
    if error:
        return RedirectResponse(url=f"/?auth_error={urllib.parse.quote(error)}", status_code=302)
    expected_state = request.cookies.get(STATE_COOKIE_NAME)
    if not code or not state or not expected_state or not secrets.compare_digest(state, expected_state):
        return RedirectResponse(url="/?auth_error=Invalid+OAuth+state+or+missing+code", status_code=302)
    redirect_uri = auth_manager.resolve_redirect_uri(public_address(request))
    try:
        profile = auth_manager.exchange_code_for_profile(code=code, redirect_uri=redirect_uri)
        user = people.sign_in(profile, store)
        jwt_token = auth_manager.issue_session_token(user)
        refresh_token = auth_manager.issue_refresh_token(user)
        resp = RedirectResponse(url="/?auth=success", status_code=302)
        _keep_signed_in(resp, jwt_token, refresh_token, redirect_uri.startswith("https://"))
        resp.delete_cookie(STATE_COOKIE_NAME, path="/")
        return resp
    except (AuthError, DatabaseUnavailableError) as exc:
        reason = str(exc)
    except Exception as exc:
        log_event(http_logger, "sign_in_failed", level=logging.ERROR, error=repr(exc))
        reason = "Signing in did not work. Please try again."
    return RedirectResponse(url=f"/?auth_error={urllib.parse.quote(reason[:180])}", status_code=302)


@router.get("/api/auth/me")
@router.get("/api/v1/auth/me")
def auth_me(request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    return {
        "authenticated": session is not None,
        "user": session,
        "auth_configured": auth_manager.is_configured(),
        "sign_in_with": {"google": auth_manager.is_configured(), "password": local_accounts.on},
        "require_auth": auth_manager.require_auth,
        "role_switch": auth_manager.get_role_switch_policy(session),
        **({} if session else {"site": _site()}),
    }


def _site() -> Dict[str, Any]:
    """What the platform owner has chosen for the sign-in page (backend/festive.py). With this answer, so that a visitor asks nothing else."""
    found = festive.shown(PLATFORM)
    return {**found, "own": {r["own"]: festive.own(PLATFORM, r["own"]) for r in found["runs"] if r["own"]}}


@router.patch("/api/auth/me/role-switch")
@router.patch("/api/v1/auth/me/role-switch")
def auth_toggle_role_switch(req: RoleSwitchToggleReq, request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Sign in required to toggle Master Role-Switch mode.")
    try:
        policy = auth_manager.set_role_switch_enabled(session, req.enabled)
        store.emit_event(
            session.get("tenant_id", "horizon-univ"),
            "MASTER_ROLE_SWITCH_TOGGLED",
            {"verified_role": session.get("role"), "enabled": policy["enabled"]},
        )
        return {"role_switch": policy}
    except Exception as exc:
        _handle_err(exc)


@router.patch("/api/auth/me/visibility")
@router.patch("/api/v1/auth/me/visibility")
def auth_update_my_visibility(req: RoleVisibilityReq, request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Sign in required to update role visibility.")
    updated = persistence.update_user_visibility(session["email"], req.show_role_publicly)
    if not updated:
        raise HTTPException(status_code=404, detail="User record not found.")
    return {"user": updated}


@router.get("/api/auth/directory")
@router.get("/api/v1/auth/directory")
def auth_org_directory(request: Request, tenant_id: str = Query("horizon-univ")) -> Dict[str, Any]:
    try:
        session = _current_session(request)
        if session and session["role"] not in PLATFORM_ROLES:
            tenant_id = session["tenant_id"]
        elif session:
            _authorize(request, tenant_id)
        store._assert_tenant(tenant_id)
        return {
            "tenant_id": tenant_id,
            "members": auth_manager.get_org_directory(tenant_id, viewer_session=session),
        }
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/auth/logout")
@router.post("/api/v1/auth/logout")
def auth_logout(request: Request) -> JSONResponse:
    auth_hdr = request.headers.get("authorization")
    bearer = auth_hdr[7:].strip() if auth_hdr and auth_hdr.lower().startswith("bearer ") else None
    revoked_access = auth_manager.revoke_jwt(bearer or request.cookies.get(SESSION_COOKIE_NAME), reason="logout")
    revoked_refresh = auth_manager.revoke_jwt(request.cookies.get(REFRESH_COOKIE_NAME), reason="logout")
    resp = JSONResponse({
        "status": "logged_out",
        "revoked_access_token": revoked_access,
        "revoked_refresh_token": revoked_refresh,
    })
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    resp.delete_cookie(REFRESH_COOKIE_NAME, path=REFRESH_COOKIE_PATH)
    return resp


@router.post("/api/auth/refresh")
@router.post("/api/v1/auth/refresh")
def auth_refresh_session(request: Request, req: Optional[RefreshTokenReq] = None) -> JSONResponse:
    token = (req.refresh_token if req else None) or request.cookies.get(REFRESH_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Missing refresh token.")
    try:
        rotated = auth_manager.refresh_session(token)
        resp = JSONResponse({
            "status": "refreshed",
            "access_token": rotated["access_token"],
            "refresh_token": rotated["refresh_token"],
            "user": rotated["user"],
        })
        _keep_signed_in(resp, rotated["access_token"], rotated["refresh_token"], is_https(request))
        return resp
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/auth/revoke")
@router.post("/api/v1/auth/revoke")
def auth_revoke_token(request: Request, req: Optional[RevokeTokenReq] = None) -> Dict[str, Any]:
    auth_hdr = request.headers.get("authorization")
    bearer = auth_hdr[7:].strip() if auth_hdr and auth_hdr.lower().startswith("bearer ") else None
    target = (req.token if req else None) or bearer or request.cookies.get(SESSION_COOKIE_NAME)
    revoked = auth_manager.revoke_jwt(target, reason=(req.reason if req else "manual_revoke"))
    return {"revoked": revoked}


@router.get("/api/auth/users")
@router.get("/api/v1/auth/users")
def auth_list_users(request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    role = (session or {}).get("role")
    if role in PLATFORM_ROLES:
        users = [u for u in persistence.list_users() if u["role"] in PLATFORM_ROLES or platform_access.may_open(u["tenant_id"], role)]
        for tenant_id in {u["tenant_id"] for u in users if u["role"] not in PLATFORM_ROLES}:
            platform_gate(request, session, tenant_id, role)  # so that the institution sees its people were looked at
        return {"users": users}
    if role != "CENTRAL_ADMIN":
        raise HTTPException(status_code=403, detail="CENTRAL_ADMIN session required to view users.")
    return {"users": persistence.list_users(tenant_id=session["tenant_id"])}


@router.patch("/api/auth/users/{email}")
@router.patch("/api/v1/auth/users/{email}")
def auth_update_user_role(email: str, req: UserRoleUpdateReq, request: Request) -> Dict[str, Any]:
    session = _current_session(request)
    role = (session or {}).get("role")
    if role not in PLATFORM_ROLES and role != "CENTRAL_ADMIN":
        raise HTTPException(status_code=403, detail="CENTRAL_ADMIN session required to update roles.")
    try:
        if role in PLATFORM_ROLES and not platform_access.is_sample(str((persistence.get_user(email.strip().lower()) or {}).get("tenant_id"))):
            # Same answer for everybody, so that it does not tell who has an account.
            raise InstitutionClosedError("Only the admin of an institution can change the roles of its people.")
        target = persistence.get_user(email.strip().lower())
        if role == "CENTRAL_ADMIN":
            # Same answer whether the person is missing or in another organisation.
            if not target or target["tenant_id"] != session["tenant_id"]:
                raise HTTPException(status_code=404, detail="No such user in your organisation.")
            if req.tenant_id and req.tenant_id != session["tenant_id"]:
                raise PermissionDeniedError("Only the platform owner can move people between organisations.")
        if target and target["role"] in PLATFORM_ROLES:
            raise PermissionDeniedError("Platform roles cannot be changed here.")
        if req.tenant_id:
            store._assert_tenant(req.tenant_id)
        for tenant_id in filter(None, (target and target["tenant_id"], req.tenant_id)):
            platform_gate(request, session, tenant_id, role)
        if target and target["role"] == "CENTRAL_ADMIN" and (req.role != "CENTRAL_ADMIN" or req.tenant_id not in (None, target["tenant_id"])):
            people.check_an_admin_remains(target["tenant_id"], email)
        updated = auth_manager.update_user_role(email, req.role, req.tenant_id)
        people.account_changed(updated)
        return {"user": updated}
    except Exception as exc:
        _handle_err(exc)


# ------------------------------------------------------------------
# Platform team access: an institution opens its data to the platform owner or their team
# ------------------------------------------------------------------
class AccessAskReq(Body):
    role: str = "MASTER_OWNER"
    reason: str
    hours: int = 24
    can_change: bool = False


class AccessAllowReq(Body):
    """Every choice is spelled out by the admin, so nothing opens because a field was left out."""

    role: str = "CENTRAL_ADMIN"
    who: str
    hours: int
    can_change: bool
    request_id: Optional[str] = None


class AccessRefuseReq(Body):
    role: str = "CENTRAL_ADMIN"
    request_id: str


def _caller(request: Request, tenant_id: str, role: str) -> Tuple[str, str, str]:
    """(institution, role, name) of the caller. Without login (local demo) the chosen role is taken as given."""
    session = _current_session(request)
    if session:
        return session["tenant_id"], session["role"], session["email"]
    if auth_manager.require_auth:
        raise AuthError("Authentication required. Please sign in.")
    return tenant_id, role, role


def _institution_admin(request: Request, tenant_id: str, role: str) -> str:
    """Only the institution's own admin decides who opens its data or sends into it; nobody appointed by the platform can."""
    own_tenant, own_role, name = _caller(request, tenant_id, role)
    if own_tenant != tenant_id or own_role != "CENTRAL_ADMIN":
        raise PermissionDeniedError("Only this institution's own admin can decide this.")
    return name


@router.get("/api/v1/platform-access/{target_tenant_id}")
def get_platform_access(target_tenant_id: str, request: Request, role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        _, own_role, _ = _caller(request, target_tenant_id, role)
        if own_role in PLATFORM_ROLES:
            return platform_access.status_for(target_tenant_id, own_role)
        _institution_admin(request, target_tenant_id, role)
        return platform_access.overview(target_tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/platform-access/{target_tenant_id}/ask")
def ask_for_platform_access(target_tenant_id: str, req: AccessAskReq, request: Request) -> Dict[str, Any]:
    try:
        _, own_role, name = _caller(request, target_tenant_id, req.role)
        return platform_access.ask(target_tenant_id, own_role, name, req.reason, req.hours, req.can_change)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/platform-access/{target_tenant_id}/allow")
def allow_platform_access(target_tenant_id: str, req: AccessAllowReq, request: Request) -> Dict[str, Any]:
    try:
        admin = _institution_admin(request, target_tenant_id, req.role)
        return platform_access.allow(target_tenant_id, admin, req.who, req.hours, req.can_change, req.request_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/platform-access/{target_tenant_id}/refuse")
def refuse_platform_access(target_tenant_id: str, req: AccessRefuseReq, request: Request) -> Dict[str, Any]:
    try:
        admin = _institution_admin(request, target_tenant_id, req.role)
        return platform_access.refuse(target_tenant_id, admin, req.request_id)
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/platform-access/{target_tenant_id}/{access_id}")
def take_back_platform_access(
    target_tenant_id: str, access_id: str, request: Request, role: str = Query("CENTRAL_ADMIN")
) -> Dict[str, Any]:
    try:
        admin = _institution_admin(request, target_tenant_id, role)
        return platform_access.take_back(target_tenant_id, admin, access_id)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/auth/guest-tokens")
def create_guest_token(req: GuestTokenReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        return rbac.issue_guest_token(tenant_id, role, req.room_scope, req.ttl_minutes, req.label)
    except Exception as exc:
        _handle_err(exc)


class SensorKeyReq(Body):
    role: str = "CENTRAL_ADMIN"
    label: str = Field(min_length=1, max_length=80)
    purpose: Literal["counts", "attendance", "lists", "computing"] = "counts"


@router.post("/api/v1/connectors/{target_tenant_id}/keys")
def create_sensor_key(target_tenant_id: str, req: SensorKeyReq, request: Request) -> Dict[str, Any]:
    """A key for one device of this institution, good for one purpose: counts, attendance or lists. Shown once, never again."""
    try:
        _institution_admin(request, target_tenant_id, req.role)
        store._assert_tenant(target_tenant_id)
        made = auth_manager.issue_kiosk_device_token(target_tenant_id, "", label=req.label.strip(), ttl_days=730, purpose=req.purpose)
        return {"key_id": made["token_id"], "key": made["kiosk_token"], "label": made["label"], "expires_at": made["expires_at"], "purpose": req.purpose}
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/connectors/{target_tenant_id}/keys")
def list_sensor_keys(target_tenant_id: str, request: Request, role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        _institution_admin(request, target_tenant_id, role)
        return {"tenant_id": target_tenant_id, "keys": auth_manager.sensor_keys(target_tenant_id)}
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/connectors/{target_tenant_id}/keys/{key_id}")
def end_sensor_key(target_tenant_id: str, key_id: str, request: Request, role: str = Query("CENTRAL_ADMIN")) -> Dict[str, Any]:
    try:
        _institution_admin(request, target_tenant_id, role)
        if key_id not in {k["key_id"] for k in auth_manager.sensor_keys(target_tenant_id)}:
            raise TenantIsolationError("This key does not exist or was already ended.")
        ended = auth_manager.revoke_kiosk_device_token(key_id, reason="ended_by_admin")
        computers.forget(key_id)
        return {"key_id": key_id, "ended": ended}
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/auth/kiosk-tokens")
def issue_kiosk_token(req: KioskDeviceTokenReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "MASTER_OWNER"):
            raise PermissionDeniedError(f"Role '{role}' cannot issue kiosk device tokens.")
        sp = store.get_by_tenant(store.spaces, tenant_id, req.space_id)
        return auth_manager.issue_kiosk_device_token(
            tenant_id=tenant_id,
            space_id=sp["space_id"],
            zone_id=req.zone_id or sp.get("zone_id", ""),
            label=req.label,
            ttl_days=req.ttl_days,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/auth/kiosk-tokens")
def list_kiosk_tokens(
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "MASTER_OWNER"):
            raise PermissionDeniedError(f"Role '{resolved_role}' cannot list kiosk device tokens.")
        return {"tenant_id": resolved_tenant, "tokens": [t for t in persistence.list_kiosk_tokens(resolved_tenant) if t["space_id"]]}
    except Exception as exc:
        _handle_err(exc)


@router.delete("/api/v1/auth/kiosk-tokens/{token_id}")
def revoke_kiosk_token(
    token_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("CENTRAL_ADMIN"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_role not in OPS_ROLES:
            raise PermissionDeniedError(f"Role '{resolved_role}' cannot revoke kiosk device tokens.")
        record = persistence.get_kiosk_token(token_id)
        if not record or record["tenant_id"] != resolved_tenant:
            raise TenantIsolationError("No such kiosk token in this organisation.")
        revoked = auth_manager.revoke_kiosk_device_token(token_id, reason="admin_revoked")
        return {"token_id": token_id, "revoked": revoked}
    except Exception as exc:
        _handle_err(exc)
