"""
OmniSpace Hardened Authentication, RBAC, Scoped Kiosk Tokens & Persistent Role-Switch (Step 1).

- Fail-closed default: REQUIRE_AUTH defaults to "true" (outside explicit dev/test mode).
- Persists role-switch state in PostgreSQL / SQLite (never volatile process memory).
- Issues, verifies (constant-time), and revokes Kiosk Device Tokens bound to an explicit
  tenant_id and space_id / zone_id scope.
- Implements constant-time X-Connector-Key verification (hmac.compare_digest).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.core import PermissionDeniedError, iso_now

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
# Roles an organisation admin can give to people in their own organisation.
ORG_ASSIGNABLE_ROLES = ("CENTRAL_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER")

DEFAULT_OIDC_ISSUER = "https://accounts.google.com"
GOOGLE_FALLBACK_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_FALLBACK_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_FALLBACK_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
SESSION_COOKIE_NAME = "omnispace_session"
REFRESH_COOKIE_NAME = "omnispace_refresh"
REFRESH_COOKIE_PATH = "/api"  # /api/auth and /api/v1/auth both need it, to renew and to sign out
SENSOR_KEY = "snk"  # how the key of an institution's own devices begins. Then comes what it is for: snk_counts_...
COUNTS, ATTENDANCE, LISTS, COMPUTING = "counts", "attendance", "lists", "computing"  # how many are in a room; who came; timetable and other lists; heavy work
PURPOSES = {COUNTS: "counting people in rooms", ATTENDANCE: "attendance", LISTS: "timetables and other lists", COMPUTING: "computing"}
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


class _PersistentRoleSwitchProxy:
    """
    Backwards-compatible proxy for `_role_switch_enabled` that delegates all reads/writes
    to durable persistence (PostgreSQL / SQLite) rather than process memory.
    """

    def __init__(self, persistence: Any) -> None:
        self._persistence = persistence

    def get(self, email: str, default: bool = False) -> bool:
        if hasattr(self._persistence, "get_role_switch_enabled"):
            return bool(self._persistence.get_role_switch_enabled(email))
        return default

    def __setitem__(self, email: str, value: bool) -> None:
        if hasattr(self._persistence, "set_role_switch_enabled"):
            self._persistence.set_role_switch_enabled(email, bool(value))

    def clear(self) -> None:
        if hasattr(self._persistence, "clear_role_switch_state"):
            self._persistence.clear_role_switch_state()


class AuthManager:
    """Manages Google OAuth 2.0 (OIDC), self-issued JWT sessions, scoped Kiosk Tokens, and RBAC."""

    def __init__(self, persistence: Any, *, require_auth_default: Optional[bool] = None) -> None:
        self.persistence = persistence
        self.client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        self.redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
        self.oidc_issuer = os.getenv("OIDC_ISSUER", DEFAULT_OIDC_ISSUER).strip().rstrip("/")
        self.jwt_secret = os.getenv("JWT_SECRET", "").strip() or secrets.token_hex(32)

        # Step 1: Fail-closed default (`REQUIRE_AUTH=true`) outside explicit dev/test mode
        raw_req_auth = os.getenv("REQUIRE_AUTH")
        if raw_req_auth is not None and raw_req_auth.strip():
            self.require_auth = raw_req_auth.strip().lower() == "true"
        elif require_auth_default is not None:
            self.require_auth = bool(require_auth_default)
        else:
            is_dev = os.getenv("OMNISPACE_DEV_MODE", "").strip().lower() == "true"
            is_test = bool(
                os.getenv("PYTEST_CURRENT_TEST")
                or os.getenv("OMNISPACE_TESTING", "").strip().lower() == "true"
                or "pytest" in sys.modules
                or "unittest" in sys.modules
            )
            self.require_auth = not (is_dev or is_test)

        raw_admins = os.getenv("ADMIN_EMAILS", "")
        self.admin_emails = {e.strip().lower() for e in raw_admins.split(",") if e.strip()}
        self.master_owner_email = os.getenv("MASTER_OWNER_EMAIL", "").strip().lower()
        # Optional hook: email -> {"tenant_id", "role"} for people an organisation has invited.
        # Set by backend.people: who was invited, who was removed, and what to do when someone joins.
        self.invitation_lookup: Optional[Callable[[str], Optional[Dict[str, str]]]] = None
        self.removed_lookup: Callable[[str, str], bool] = lambda tenant_id, email: False
        self.master_admin_status: Callable[[str], Optional[str]] = lambda email: None  # ACTIVE, SUSPENDED or not one
        self.member_joined: Callable[[Dict[str, Any]], None] = lambda user: None
        # When True, only the owner, ADMIN_EMAILS, invited people and approved domains can sign up.
        self.invite_only = False
        self.shared_server = False  # several institutions use it (DEPLOY_MODE=saas), set in backend/deps.py
        self.allowed_domains = self._parse_allowed_domains(os.getenv("ALLOWED_EMAIL_DOMAINS", ""))
        self._oidc_cache: Optional[Dict[str, str]] = None
        # Step 1: Durable role-switch state (Postgres / SQLite)
        self._role_switch_enabled = _PersistentRoleSwitchProxy(persistence)

    @staticmethod
    def _parse_allowed_domains(raw: str) -> Dict[str, str]:
        """Parse "college.edu=horizon-univ,school.org=apex-coaching" into {domain: tenant_id}."""
        domains: Dict[str, str] = {}
        for item in raw.split(","):
            domain, _, tenant_id = item.partition("=")
            if domain.strip() and tenant_id.strip():
                domains[domain.strip().lower().lstrip("@")] = tenant_id.strip()
        return domains

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def verify_connector_key(self, provided_key: Optional[str]) -> bool:
        """Is this the server's own key (CONNECTOR_API_KEY)? Compared in constant time."""
        expected = os.getenv("CONNECTOR_API_KEY", "").strip()
        if not expected:
            return not self.require_auth
        if not provided_key:
            return False
        return hmac.compare_digest(provided_key.strip(), expected)

    # ------------------------------------------------------------------
    # Step 1: Scoped & Revocable Kiosk Device Tokens
    # ------------------------------------------------------------------
    @staticmethod
    def _hash_kiosk_secret(raw_secret: str) -> str:
        return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    def issue_kiosk_device_token(
        self,
        tenant_id: str,
        space_id: str,
        zone_id: str = "",
        label: str = "Room Kiosk",
        ttl_days: int = 90,
        purpose: str = "",
    ) -> Dict[str, Any]:
        """A key for one device. A door tablet's names its room; another device's names what it is for."""
        kind = "kdt" if space_id else f"{SENSOR_KEY}_{purpose}" if purpose else SENSOR_KEY
        token_id = f"{kind}_{secrets.token_hex(8)}"
        secret_part = secrets.token_urlsafe(24)
        raw_token = f"{token_id}.{secret_part}"
        expires_at = (datetime.now(timezone.utc) + timedelta(days=max(1, int(ttl_days)))).isoformat()
        record = {
            "token_id": token_id,
            "tenant_id": tenant_id,
            "space_id": space_id,
            "zone_id": zone_id or "",
            "token_hash": self._hash_kiosk_secret(secret_part),
            "label": label,
            "revoked": False,
            "revoked_reason": "",
            "expires_at": expires_at,
        }
        self.persistence.store_kiosk_token(record)
        return {
            "token_id": token_id,
            "kiosk_token": raw_token,
            "tenant_id": tenant_id,
            "space_id": space_id,
            "zone_id": zone_id or "",
            "label": label,
            "expires_at": expires_at,
        }

    def sensor_key(self, raw_key: Optional[str]) -> Optional[Dict[str, Any]]:
        """The institution's own key this is, if it is one that still works."""
        return self._device(raw_key) if (raw_key or "").strip().startswith(f"{SENSOR_KEY}_") else None

    def sensor_keys(self, tenant_id: str) -> List[Dict[str, Any]]:
        """An institution's own sensor keys that still work, without their secret part."""
        now = datetime.now(timezone.utc)
        return [
            {"key_id": k["token_id"], "label": k["label"], "expires_at": k["expires_at"], "purpose": self.purpose_of(k["token_id"])}
            for k in self.persistence.list_kiosk_tokens(tenant_id)
            if not k["space_id"] and not k["revoked"] and datetime.fromisoformat(k["expires_at"]) > now
        ]

    @staticmethod
    def purpose_of(key_id: str) -> str:
        """It is part of the saved id, so nobody can change it. Keys from before 28 December 2026 name none: they only count."""
        purpose = key_id.removeprefix(f"{SENSOR_KEY}_").rpartition("_")[0]
        return purpose if purpose in PURPOSES else COUNTS

    def may_send(self, raw_key: Optional[str], tenant_id: str, purpose: str) -> bool:
        """
        An institution's own key writes only there, and only what it is for. The server's key only counts, and ends for good when the
        institution makes a key of its own. On a server that several share it also ends when the institution has people.
        """
        own = self.sensor_key(raw_key)
        if own:
            if own["tenant_id"] != tenant_id:
                return False
            if self.purpose_of(own["token_id"]) != purpose:
                raise PermissionDeniedError(f"This key is for another purpose. Make one for {PURPOSES[purpose]} under Room sensors.")
            return True
        if not raw_key or purpose != COUNTS or not self.verify_connector_key(raw_key):
            return False
        if any(not k["space_id"] for k in self.persistence.list_kiosk_tokens(tenant_id)):  # also one that was ended
            return False
        return not (self.shared_server and self.persistence.has_users(tenant_id))

    def verify_kiosk_device_token(
        self,
        raw_token: Optional[str],
        *,
        expected_tenant_id: Optional[str] = None,
        expected_space_id: Optional[str] = None,
        expected_zone_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        record = self._device(raw_token)
        if not record or not record["space_id"]:
            return None
        if expected_tenant_id and record["tenant_id"] != expected_tenant_id:
            return None
        if expected_space_id and record["space_id"] != expected_space_id:
            return None
        if expected_zone_id and record.get("zone_id") and record["zone_id"] != expected_zone_id:
            return None
        return {
            "token_id": record["token_id"],
            "tenant_id": record["tenant_id"],
            "space_id": record["space_id"],
            "zone_id": record.get("zone_id", ""),
            "label": record.get("label", "Room Kiosk"),
            "token_type": "kiosk_device",
        }

    def _device(self, raw_token: Optional[str]) -> Optional[Dict[str, Any]]:
        """The saved record of a device key that is right, not ended and not out of date."""
        if not raw_token or "." not in raw_token:
            return None
        token_id, secret_part = raw_token.strip().split(".", 1)
        record = self.persistence.get_kiosk_token(token_id)
        if not record or record.get("revoked"):
            return None
        provided_hash = self._hash_kiosk_secret(secret_part)
        if not hmac.compare_digest(provided_hash, str(record.get("token_hash", ""))):
            return None
        try:
            exp_dt = datetime.fromisoformat(str(record["expires_at"]).replace("Z", "+00:00"))
            if datetime.now(timezone.utc) >= exp_dt:
                return None
        except Exception:
            return None
        return record

    def revoke_kiosk_device_token(self, token_id: str, reason: str = "manual_revoke") -> bool:
        return bool(self.persistence.revoke_kiosk_token(token_id, reason=reason))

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
        if str(profile.get("email_verified", "")).strip().lower() != "true":
            raise AuthError("This Google account's email address is not verified.")

        return {
            "sub": str(profile.get("sub", email)),
            "email": email,
            "name": str(profile.get("name") or email.split("@")[0]),
            "picture": str(profile.get("picture", "")),
            "email_verified": True,
        }

    def home_of(self, email: str, default_tenant: str = "horizon-univ") -> str:
        """The institution this address belongs to, or would join by signing in."""
        email = email.strip().lower()
        found = self.persistence.get_user(email) or (self.invitation_lookup(email) if self.invitation_lookup else None) or {}
        return found.get("tenant_id") or self.allowed_domains.get(email.rpartition("@")[2]) or default_tenant

    def upsert_login_user(self, profile: Dict[str, Any], default_tenant: str = "horizon-univ") -> Dict[str, Any]:
        email = profile["email"].strip().lower()
        existing = self.persistence.get_user(email)
        is_master = bool(self.master_owner_email and email == self.master_owner_email)
        appointed = self.master_admin_status(email)
        if appointed == "SUSPENDED" and not is_master:
            raise AuthError("This platform account is suspended. Ask the platform owner.")
        if existing:
            role = "MASTER_OWNER" if is_master else ("CENTRAL_ADMIN" if email in self.admin_emails else existing["role"])
            tenant_id = existing["tenant_id"]
            show_role_publicly = bool(existing.get("show_role_publicly", True))
        else:
            invitation = self.invitation_lookup(email) if self.invitation_lookup else None
            domain_tenant = self.allowed_domains.get(email.rpartition("@")[2])
            if is_master:
                role, tenant_id = "MASTER_OWNER", default_tenant
            elif appointed:
                role, tenant_id = "MASTER_ADMIN", default_tenant
            elif email in self.admin_emails:
                role, tenant_id = "CENTRAL_ADMIN", (invitation or {}).get("tenant_id", default_tenant)
            elif invitation:
                role, tenant_id = invitation["role"], invitation["tenant_id"]
            elif domain_tenant:
                role, tenant_id = "STANDARD_USER", domain_tenant
            elif self.invite_only:
                raise AuthError("This account has not been invited yet. Ask your organisation's admin to add your email.")
            else:
                role, tenant_id = "STANDARD_USER", default_tenant
            if not is_master and self.removed_lookup(tenant_id, email):
                raise AuthError("Your access to this organisation was removed. Ask its admin to invite you again.")
            show_role_publicly = True

        user_record = {
            "email": email,
            "sub": profile.get("sub", email),
            "name": profile.get("name") or email.split("@")[0],
            "picture": profile.get("picture", ""),
            "tenant_id": tenant_id,
            "role": role,
            "provider": profile.get("provider", "google_oidc"),
            "last_login_at": iso_now(),
            "show_role_publicly": show_role_publicly,
            # New for everyone who joins, also a second time: sessions from an earlier membership stay ended.
            "account_id": existing["account_id"] if existing else secrets.token_hex(8),
        }
        self.persistence.upsert_user(user_record)
        self.member_joined(user_record)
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
                "account_id": user.get("account_id", ""),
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
                "account_id": user.get("account_id", ""),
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
        self.persistence.revoke_token(claims["jti"], int(claims["exp"]), reason=reason)
        return True

    def refresh_session(self, refresh_token: str) -> Dict[str, Any]:
        claims = verify_jwt(refresh_token, self.jwt_secret)
        if not claims or claims.get("token_type") != "refresh":
            raise AuthError("Invalid or expired refresh token.")
        user = self.persistence.get_user(str(claims.get("email", "")))
        if not user or user["account_id"] != claims.get("account_id", ""):
            raise AuthError("This account no longer has access. Please sign in again.")
        if not self.persistence.revoke_token(claims["jti"], int(claims["exp"]), reason="rotated"):
            raise AuthError("Refresh token has been revoked.")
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
        email = str(claims.get("email", "")).strip().lower()
        is_master = bool(self.master_owner_email and email == self.master_owner_email)
        db_user = self.persistence.get_user(email)
        if db_user and db_user["account_id"] != claims.get("account_id", ""):
            return None  # from before this person was removed and invited again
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
        else:
            return None  # the account was removed after this sign-in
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
                # An admin may preview the roles below them, never a platform-level one.
                if req_role not in ORG_ASSIGNABLE_ROLES:
                    return verified_tenant, verified_role
                return verified_tenant, req_role

            return verified_tenant, verified_role
        if self.require_auth:
            raise AuthError("Authentication required. Please sign in with Google.")
        return requested_tenant_id, requested_role

    def update_user_role(self, email: str, role: str, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        if role not in ORG_ASSIGNABLE_ROLES:
            raise AuthError(f"Invalid role '{role}'. Must be one of {sorted(ORG_ASSIGNABLE_ROLES)}.")
        updated = self.persistence.update_user_role(email.strip().lower(), role, tenant_id)
        if not updated:
            raise AuthError(f"User '{email}' not found.")
        return updated

    def get_org_directory(self, tenant_id: str, viewer_session: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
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
            "role_switch_storage": self.persistence.backend,
            "admin_emails_configured": len(self.admin_emails),
        }
