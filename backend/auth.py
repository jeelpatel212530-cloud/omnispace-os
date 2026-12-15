"""
OmniSpace Google OAuth 2.0 (OIDC) & Self-Issued HS256 JWT Authentication Layer.

Uses Python standard library only (zero extra pip dependencies):
- Loads optional local `.env` without overriding Render / OS environment variables.
- Implements RFC 7519 HS256 JWT signing & verification with constant-time HMAC checks.
- Supports Google OIDC Discovery (`https://accounts.google.com/.well-known/openid-configuration`),
  CSRF `state` validation, authorization code exchange, and ID-token / UserInfo verification.
- Persists user records & institutional RBAC role mappings in Neon PostgreSQL (or SQLite fallback).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.core import PermissionDeniedError, ROLE_PERMISSIONS, iso_now


ALL_APP_ROLES = (
    "MASTER_OWNER",
    "MASTER_ADMIN",
    "CENTRAL_ADMIN",
    "PLATFORM_ADMIN",
    "ON_PREM_ADMIN",
    "FACILITY_MANAGER",
    "INSTRUCTOR",
    "STANDARD_USER",
)
MASTER_ROLES = ("MASTER_OWNER", "MASTER_ADMIN")

DEFAULT_OIDC_ISSUER = "https://accounts.google.com"
GOOGLE_FALLBACK_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_FALLBACK_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_FALLBACK_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
SESSION_COOKIE_NAME = "omnispace_session"
REFRESH_COOKIE_NAME = "omnispace_refresh"
STATE_COOKIE_NAME = "omnispace_oauth_state"


def load_local_dotenv(env_path: Optional[Path] = None) -> None:
    """Load key=value pairs from project `.env` if present, without overriding existing env vars."""
    path = env_path or (Path(__file__).resolve().parent.parent / ".env")
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def create_jwt(payload: Dict[str, Any], secret: str, ttl_seconds: int = 86400) -> str:
    """Create a signed HS256 JWT with unique jti for revocation tracking."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    claims = dict(payload)
    claims.setdefault("jti", secrets.token_hex(12))
    claims.setdefault("token_type", "access")
    claims.setdefault("iat", now)
    claims.setdefault("exp", now + ttl_seconds)
    claims.setdefault("iss", "omnispace-os")

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_jwt(token: str, secret: str) -> Optional[Dict[str, Any]]:
    """Verify an HS256 JWT signature and expiration. Returns claims dict or None."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig_b64 = parts
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if header.get("alg") != "HS256":
            return None
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        exp = claims.get("exp")
        if exp is not None and int(time.time()) >= int(exp):
            return None
        return claims
    except Exception:
        return None


def decode_unverified_jwt_payload(token: str) -> Dict[str, Any]:
    """Decode JWT payload segment (used only on tokens returned directly from Google's TLS token endpoint)."""
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    return json.loads(_b64url_decode(parts[1]).decode("utf-8"))


class AuthError(Exception):
    """Raised when OAuth exchange or token verification fails."""


class AuthManager:
    """Manages Google OAuth 2.0 (OIDC), self-issued JWT sessions, and institutional RBAC user mapping."""

    def __init__(self, persistence: Any) -> None:
        self.persistence = persistence
        self.client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        self.redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
        self.oidc_issuer = os.getenv("OIDC_ISSUER", DEFAULT_OIDC_ISSUER).strip().rstrip("/")
        self.jwt_secret = os.getenv("JWT_SECRET", "").strip() or secrets.token_hex(32)
        self.require_auth = os.getenv("REQUIRE_AUTH", "false").strip().lower() == "true"
        raw_admins = os.getenv("ADMIN_EMAILS", "")
        self.admin_emails = {e.strip().lower() for e in raw_admins.split(",") if e.strip()}
        self.master_owner_email = os.getenv("MASTER_OWNER_EMAIL", "jeelpatel212530@gmail.com").strip().lower()
        self._oidc_cache: Optional[Dict[str, str]] = None
        self._role_switch_enabled: Dict[str, bool] = {}

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def resolve_redirect_uri(self, request_base_url: str) -> str:
        """
        Use localhost callback when running locally on localhost/127.0.0.1 so the same
        codebase works seamlessly in both local dev and Render production.
        """
        base = request_base_url.rstrip("/")
        if "localhost" in base or "127.0.0.1" in base:
            return f"{base}/api/auth/callback"
        if self.redirect_uri:
            return self.redirect_uri
        return f"{base}/api/auth/callback"

    def get_oidc_endpoints(self) -> Dict[str, str]:
        if self._oidc_cache is not None:
            return self._oidc_cache
        discovery_url = f"{self.oidc_issuer}/.well-known/openid-configuration"
        try:
            req = urllib.request.Request(discovery_url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                doc = json.loads(resp.read().decode("utf-8"))
            self._oidc_cache = {
                "authorization_endpoint": doc.get("authorization_endpoint", GOOGLE_FALLBACK_AUTH_ENDPOINT),
                "token_endpoint": doc.get("token_endpoint", GOOGLE_FALLBACK_TOKEN_ENDPOINT),
                "userinfo_endpoint": doc.get("userinfo_endpoint", GOOGLE_FALLBACK_USERINFO_ENDPOINT),
            }
        except Exception:
            self._oidc_cache = {
                "authorization_endpoint": GOOGLE_FALLBACK_AUTH_ENDPOINT,
                "token_endpoint": GOOGLE_FALLBACK_TOKEN_ENDPOINT,
                "userinfo_endpoint": GOOGLE_FALLBACK_USERINFO_ENDPOINT,
            }
        return self._oidc_cache

    def build_login_url(self, state: str, redirect_uri: str) -> str:
        if not self.is_configured():
            raise AuthError("Google OAuth is not configured (missing GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).")
        endpoints = self.get_oidc_endpoints()
        params = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid profile email",
            "state": state,
            "access_type": "online",
            "prompt": "select_account",
        }
        return f"{endpoints['authorization_endpoint']}?{urllib.parse.urlencode(params)}"

    def exchange_code_for_profile(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        if not self.is_configured():
            raise AuthError("Google OAuth is not configured.")
        endpoints = self.get_oidc_endpoints()
        form_data = urllib.parse.urlencode({
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }).encode("utf-8")

        token_req = urllib.request.Request(
            endpoints["token_endpoint"],
            data=form_data,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(token_req, timeout=10) as resp:
                token_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            raise AuthError(f"Google token exchange failed ({exc.code}): {err_body[:240]}") from exc
        except Exception as exc:
            raise AuthError(f"Google token exchange failed: {exc}") from exc

        access_token = token_data.get("access_token")
        id_token = token_data.get("id_token")
        profile: Dict[str, Any] = {}

        if id_token:
            id_claims = decode_unverified_jwt_payload(id_token)
            aud = id_claims.get("aud")
            if aud and aud != self.client_id:
                raise AuthError("OIDC ID token audience mismatch.")
            profile.update(id_claims)

        if access_token:
            info_req = urllib.request.Request(
                endpoints["userinfo_endpoint"],
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            )
            try:
                with urllib.request.urlopen(info_req, timeout=8) as resp:
                    userinfo = json.loads(resp.read().decode("utf-8"))
                profile.update(userinfo)
            except Exception:
                if not profile.get("email"):
                    raise AuthError("Failed to fetch verified user profile from Google.")

        email = str(profile.get("email", "")).strip().lower()
        if not email:
            raise AuthError("Google account did not return an email address.")

        return {
            "sub": str(profile.get("sub", email)),
            "email": email,
            "name": str(profile.get("name") or email.split("@")[0]),
            "picture": str(profile.get("picture", "")),
            "email_verified": bool(profile.get("email_verified", True)),
        }

    def upsert_login_user(self, profile: Dict[str, Any], default_tenant: str = "horizon-univ") -> Dict[str, Any]:
        email = profile["email"].strip().lower()
        existing = self.persistence.get_user(email)
        is_master = bool(self.master_owner_email and email == self.master_owner_email)
        if existing:
            role = "MASTER_OWNER" if is_master else ("CENTRAL_ADMIN" if email in self.admin_emails else existing["role"])
            tenant_id = existing["tenant_id"]
            show_role_publicly = bool(existing.get("show_role_publicly", True))
        else:
            role = "MASTER_OWNER" if is_master else ("CENTRAL_ADMIN" if email in self.admin_emails else "STANDARD_USER")
            tenant_id = default_tenant
            show_role_publicly = True

        user_record = {
            "email": email,
            "sub": profile.get("sub", email),
            "name": profile.get("name") or email.split("@")[0],
            "picture": profile.get("picture", ""),
            "tenant_id": tenant_id,
            "role": role,
            "provider": "google_oidc",
            "last_login_at": iso_now(),
            "show_role_publicly": show_role_publicly,
        }
        self.persistence.upsert_user(user_record)
        return user_record

    def issue_session_token(self, user: Dict[str, Any], ttl_seconds: int = 86400 * 7) -> str:
        return create_jwt(
            {
                "sub": user["sub"],
                "email": user["email"],
                "name": user["name"],
                "picture": user.get("picture", ""),
                "tenant_id": user["tenant_id"],
                "role": user["role"],
                "provider": user.get("provider", "google_oidc"),
                "token_type": "access",
            },
            self.jwt_secret,
            ttl_seconds=ttl_seconds,
        )

    def issue_refresh_token(self, user: Dict[str, Any], ttl_seconds: int = 86400 * 30) -> str:
        return create_jwt(
            {
                "sub": user["sub"],
                "email": user["email"],
                "tenant_id": user["tenant_id"],
                "role": user["role"],
                "token_type": "refresh",
            },
            self.jwt_secret,
            ttl_seconds=ttl_seconds,
        )

    def revoke_jwt(self, token: Optional[str], reason: str = "logout") -> bool:
        if not token:
            return False
        claims = verify_jwt(token, self.jwt_secret)
        if not claims:
            return False
        jti = str(claims.get("jti", "")).strip()
        exp = int(claims.get("exp", int(time.time()) + 3600))
        if jti and hasattr(self.persistence, "revoke_token"):
            self.persistence.revoke_token(jti, exp, reason=reason)
            return True
        return False

    def refresh_session(self, refresh_token: str) -> Dict[str, Any]:
        claims = verify_jwt(refresh_token, self.jwt_secret)
        if not claims or claims.get("token_type") != "refresh":
            raise AuthError("Invalid or expired refresh token.")
        jti = str(claims.get("jti", "")).strip()
        if jti and hasattr(self.persistence, "is_token_revoked") and self.persistence.is_token_revoked(jti):
            raise AuthError("Refresh token has been revoked.")
        email = str(claims.get("email", "")).strip().lower()
        user = self.persistence.get_user(email) or {
            "sub": claims.get("sub", email),
            "email": email,
            "name": email.split("@")[0],
            "picture": "",
            "tenant_id": claims.get("tenant_id", "horizon-univ"),
            "role": claims.get("role", "STANDARD_USER"),
            "provider": "google_oidc",
        }
        # Rotate refresh token: revoke the used jti immediately
        if jti and hasattr(self.persistence, "revoke_token"):
            self.persistence.revoke_token(jti, int(claims.get("exp", int(time.time()) + 3600)), reason="rotated")
        new_access = self.issue_session_token(user)
        new_refresh = self.issue_refresh_token(user)
        return {"access_token": new_access, "refresh_token": new_refresh, "user": user}

    def get_session_from_headers_and_cookies(
        self, auth_header: Optional[str], cookie_token: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        token = None
        if auth_header and auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
        elif cookie_token:
            token = cookie_token.strip()
        if not token:
            return None
        claims = verify_jwt(token, self.jwt_secret)
        if not claims or claims.get("token_type") == "refresh":
            return None
        jti = str(claims.get("jti", "")).strip()
        if jti and hasattr(self.persistence, "is_token_revoked") and self.persistence.is_token_revoked(jti):
            return None
        # Refresh role/tenant/visibility from durable user store if updated
        email = str(claims.get("email", "")).strip().lower()
        is_master = bool(self.master_owner_email and email == self.master_owner_email)
        db_user = self.persistence.get_user(email)
        if db_user:
            if is_master and db_user.get("role") != "MASTER_OWNER":
                self.persistence.update_user_role(email, "MASTER_OWNER", db_user.get("tenant_id"))
                db_user["role"] = "MASTER_OWNER"
            claims["role"] = "MASTER_OWNER" if is_master else db_user["role"]
            claims["tenant_id"] = db_user["tenant_id"]
            claims["name"] = db_user["name"]
            claims["picture"] = db_user.get("picture", "")
            claims["show_role_publicly"] = bool(db_user.get("show_role_publicly", True))
        elif is_master:
            claims["role"] = "MASTER_OWNER"
        return claims

    def is_role_switch_enabled(self, email: str) -> bool:
        return bool(self._role_switch_enabled.get(str(email or "").strip().lower(), False))

    def get_role_switch_policy(self, session: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not session:
            return {
                "eligible": False,
                "enabled": False,
                "verified_role": None,
                "can_assume_master_owner": False,
                "allowed_roles": [],
            }
        verified_role = str(session.get("role", "STANDARD_USER"))
        email = str(session.get("email", "")).strip().lower()
        eligible = verified_role in MASTER_ROLES
        enabled = self.is_role_switch_enabled(email) if eligible else False
        if verified_role == "MASTER_OWNER":
            allowed_roles = list(ALL_APP_ROLES)
        elif verified_role == "MASTER_ADMIN":
            allowed_roles = [r for r in ALL_APP_ROLES if r != "MASTER_OWNER"]
        else:
            allowed_roles = []
        return {
            "eligible": eligible,
            "enabled": enabled,
            "verified_role": verified_role,
            "can_assume_master_owner": verified_role == "MASTER_OWNER",
            "allowed_roles": allowed_roles,
        }

    def set_role_switch_enabled(self, session: Optional[Dict[str, Any]], enabled: bool) -> Dict[str, Any]:
        if not session:
            raise AuthError("Authentication required to toggle Master Role-Switch mode.")
        verified_role = str(session.get("role", "STANDARD_USER"))
        if verified_role not in MASTER_ROLES:
            raise PermissionDeniedError(
                "Only MASTER_OWNER and MASTER_ADMIN can enable or disable Role-Switch testing mode."
            )
        email = str(session.get("email", "")).strip().lower()
        self._role_switch_enabled[email] = bool(enabled)
        return self.get_role_switch_policy(session)

    def resolve_actor(
        self,
        session: Optional[Dict[str, Any]],
        requested_tenant_id: str,
        requested_role: str,
    ) -> Tuple[str, str]:
        """
        Enforce JWT RBAC + tenant scoping with opt-in Master Role-Switch testing mode:
        - MASTER_OWNER: locked to MASTER_OWNER by default (preserving Zero-Visibility Firewall).
          When Master Role-Switch toggle is ON, may migrate to any valid role in ALL_APP_ROLES
          to inspect and test every feature across tenants.
        - MASTER_ADMIN: locked to MASTER_ADMIN by default. When Master Role-Switch toggle is ON,
          may migrate to any valid role EXCEPT MASTER_OWNER. Attempting to assume MASTER_OWNER
          is ALWAYS blocked with PermissionDeniedError (HTTP 403).
        - CENTRAL_ADMIN: allowed org-scoped operations, but cannot escalate to MASTER_OWNER
          or MASTER_ADMIN (HTTP 403).
        - Non-admin org members are locked to their verified JWT tenant_id and role.
        - If unauthenticated and REQUIRE_AUTH=true, reject with AuthError.
        """
        if session:
            verified_role = str(session.get("role", "STANDARD_USER"))
            verified_tenant = str(session.get("tenant_id", requested_tenant_id))
            email = str(session.get("email", "")).strip().lower()
            req_role = str(requested_role or "").strip()

            if verified_role == "MASTER_OWNER":
                if self.is_role_switch_enabled(email) and req_role:
                    if req_role not in ALL_APP_ROLES:
                        raise PermissionDeniedError(f"Invalid target role '{req_role}'.")
                    return requested_tenant_id, req_role
                return requested_tenant_id, "MASTER_OWNER"

            if verified_role == "MASTER_ADMIN":
                if req_role == "MASTER_OWNER":
                    raise PermissionDeniedError("MASTER_ADMIN cannot assume the MASTER_OWNER role.")
                if self.is_role_switch_enabled(email) and req_role:
                    if req_role not in ALL_APP_ROLES:
                        raise PermissionDeniedError(f"Invalid target role '{req_role}'.")
                    return requested_tenant_id, req_role
                return requested_tenant_id, "MASTER_ADMIN"

            if verified_role == "CENTRAL_ADMIN":
                if req_role in MASTER_ROLES:
                    raise PermissionDeniedError("CENTRAL_ADMIN cannot escalate to a Master platform role.")
                return requested_tenant_id, req_role or verified_role

            return verified_tenant, verified_role
        if self.require_auth:
            raise AuthError("Authentication required. Please sign in with Google.")
        return requested_tenant_id, requested_role

    def update_user_role(self, email: str, role: str, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        if role not in ROLE_PERMISSIONS:
            raise AuthError(f"Invalid role '{role}'. Must be one of {sorted(ROLE_PERMISSIONS.keys())}.")
        updated = self.persistence.update_user_role(email.strip().lower(), role, tenant_id)
        if not updated:
            raise AuthError(f"User '{email}' not found.")
        return updated

    def get_org_directory(self, tenant_id: str, viewer_session: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """
        Returns same-organization staff (Admin, Manager, Teacher) who permitted their role
        to be displayed. CENTRAL_ADMIN viewers also see hidden/all org members for management.
        """
        viewer_is_admin = bool(viewer_session and viewer_session.get("role") == "CENTRAL_ADMIN")
        viewer_email = (viewer_session or {}).get("email", "").lower()
        visible_roles = {"CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"}
        role_labels = {
            "MASTER_OWNER": "Master Owner (Shadow Wolf)",
            "MASTER_ADMIN": "Master Admin",
            "CENTRAL_ADMIN": "Admin",
            "FACILITY_MANAGER": "Facility Manager",
            "INSTRUCTOR": "Teacher / Instructor",
            "STANDARD_USER": "Member",
        }
        members = []
        for u in self.persistence.list_users(tenant_id=tenant_id):
            is_self = u["email"].lower() == viewer_email
            permitted = bool(u.get("show_role_publicly", True))
            if not viewer_is_admin and not is_self:
                if not permitted or u["role"] not in visible_roles:
                    continue
            entry: Dict[str, Any] = {
                "name": u["name"],
                "picture": u.get("picture", ""),
                "tenant_id": u["tenant_id"],
                "role": u["role"],
                "role_label": role_labels.get(u["role"], u["role"]),
                "show_role_publicly": permitted,
                "is_self": is_self,
            }
            if viewer_is_admin or is_self:
                entry["email"] = u["email"]
            members.append(entry)
        return members

    def status_summary(self, request_base_url: str = "") -> Dict[str, Any]:
        return {
            "configured": self.is_configured(),
            "provider": "Google OAuth 2.0 (OIDC)",
            "issuer": self.oidc_issuer,
            "redirect_uri": self.resolve_redirect_uri(request_base_url) if request_base_url else self.redirect_uri,
            "require_auth": self.require_auth,
            "admin_emails_configured": len(self.admin_emails),
        }
