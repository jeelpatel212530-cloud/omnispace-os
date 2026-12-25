"""
OmniSpace Stage 6: Production Hardening, Automated DB Backup Verification &
Real Outbound Notification Dispatch (Zero extra pip dependencies).

Provides:
1. SlidingWindowRateLimiter: per-IP, route-bucket sliding-window API rate limiting
   with standard X-RateLimit-* headers and HTTP 429 Retry-After.
2. Strict Production CORS & Security Headers (CSP, HSTS, X-Frame-Options,
   X-Content-Type-Options, Referrer-Policy, Permissions-Policy).
3. DatabaseBackupVerifier: SHA-256 checksummed Neon PostgreSQL / SQLite snapshot
   capture and isolated dry-run restore integrity checks.
4. NotificationDispatcher: Real outbound Webhook (Slack/Discord/Teams/generic with
   HMAC-SHA256 signing & SSRF guard), SMTP Email (stdlib smtplib), and WhatsApp
   Cloud API / Twilio dispatch for SLA breach escalations, host gatepass approvals,
   and ghost-room release notices — strictly Zero-PII sanitized.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import ipaddress
import json
import os
import smtplib
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

from backend.core import (
    OmniSpaceStore,
    PII_FORBIDDEN_KEYS,
    PermissionDeniedError,
    iso_now,
)


# ------------------------------------------------------------------
# 1. Strict Production CORS & Security Headers (CSP / HSTS)
# ------------------------------------------------------------------
_LOCAL_CORS_SPECS = (
    ("http", "localhost", 8000),
    ("http", "127.0.0.1", 8000),
    ("http", "localhost", 3000),
    ("http", "127.0.0.1", 3000),
)


def build_cors_origins() -> List[str]:
    """Return strict CORS allowlist from CORS_ALLOWED_ORIGINS / RENDER_EXTERNAL_URL or safe defaults."""
    origins: List[str] = []
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "").strip()
    if raw:
        origins.extend(o.strip().rstrip("/") for o in raw.split(",") if o.strip() and o.strip() != "*")
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url and render_url not in origins:
        origins.append(render_url)
    for scheme, host, port in _LOCAL_CORS_SPECS:
        origin = f"{scheme}://{host}:{port}"
        if origin not in origins:
            origins.append(origin)
    return origins


def build_csp_header() -> str:
    """Build strict Content-Security-Policy header."""
    oidc_issuer = os.getenv("OIDC_ISSUER", "").strip().rstrip("/")
    form_action = f"'self' {oidc_issuer}" if oidc_issuer else "'self'"
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https:; "
        "font-src 'self' data: https:; "
        "connect-src 'self'; "
        "media-src 'self' blob:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        f"form-action {form_action}"
    )


def apply_security_headers(response: Any, is_https: bool = False) -> None:
    """Attach strict production security headers to every HTTP response."""
    response.headers.setdefault("Content-Security-Policy", build_csp_header())
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), geolocation=(), microphone=(self)")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
    if is_https:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


# ------------------------------------------------------------------
# 2. Sliding-Window API Rate Limiter
# ------------------------------------------------------------------
class SlidingWindowRateLimiter:
    """In-memory per-IP + route-bucket sliding-window rate limiter."""

    EXEMPT_PREFIXES = ("/static/", "/api/health", "/manifest.json", "/sw.js", "/api/v1/stream")

    def __init__(
        self,
        enabled: Optional[bool] = None,
        default_rpm: Optional[int] = None,
        auth_rpm: Optional[int] = None,
        write_rpm: Optional[int] = None,
        window_seconds: int = 60,
    ) -> None:
        env_enabled = os.getenv("RATE_LIMIT_ENABLED", "true").strip().lower() != "false"
        self.enabled = env_enabled if enabled is None else enabled
        self.default_rpm = default_rpm or int(os.getenv("RATE_LIMIT_DEFAULT_RPM", "180"))
        self.auth_rpm = auth_rpm or int(os.getenv("RATE_LIMIT_AUTH_RPM", "30"))
        self.write_rpm = write_rpm or int(os.getenv("RATE_LIMIT_WRITE_RPM", "90"))
        self.window_seconds = window_seconds
        self._buckets: Dict[str, Deque[float]] = {}

    def classify(self, path: str, method: str) -> Tuple[str, int]:
        if path.startswith("/api/auth/"):
            return "auth", self.auth_rpm
        if method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
            return "write", self.write_rpm
        return "read", self.default_rpm

    def is_exempt(self, path: str) -> bool:
        return any(path == p or path.startswith(p) for p in self.EXEMPT_PREFIXES)

    def reset(self) -> None:
        self._buckets.clear()

    def check(self, client_ip: str, path: str, method: str, now: Optional[float] = None) -> Dict[str, Any]:
        if not self.enabled or self.is_exempt(path):
            return {"allowed": True, "exempt": True, "limit": self.default_rpm, "remaining": self.default_rpm, "reset_in": 0}

        ts = now if now is not None else time.monotonic()
        bucket_name, limit = self.classify(path, method)
        key = f"{client_ip}:{bucket_name}"
        q = self._buckets.setdefault(key, deque())
        cutoff = ts - self.window_seconds
        while q and q[0] <= cutoff:
            q.popleft()

        if len(q) >= limit:
            retry_after = max(1, int(self.window_seconds - (ts - q[0])))
            return {
                "allowed": False,
                "exempt": False,
                "bucket": bucket_name,
                "limit": limit,
                "remaining": 0,
                "reset_in": retry_after,
            }

        q.append(ts)
        remaining = max(0, limit - len(q))
        return {
            "allowed": True,
            "exempt": False,
            "bucket": bucket_name,
            "limit": limit,
            "remaining": remaining,
            "reset_in": self.window_seconds,
        }


# ------------------------------------------------------------------
# 3. Automated Neon PostgreSQL / SQLite Snapshot & Restore Verifier
# ------------------------------------------------------------------
class DatabaseBackupVerifier:
    """
    Captures SHA-256 checksummed state snapshots from PersistenceManager and
    validates restore integrity by loading into an isolated OmniSpaceStore copy.
    """

    def __init__(self, store: OmniSpaceStore, persistence: Any, backup_dir: Optional[Path] = None) -> None:
        self.store = store
        self.persistence = persistence
        default_dir = Path(__file__).resolve().parent.parent / "data" / "backups"
        self.backup_dir = backup_dir or default_dir

    def _assert_ops_role(self, role: str) -> None:
        if role not in ("MASTER_OWNER", "MASTER_ADMIN", "CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            raise PermissionDeniedError(f"Role '{role}' cannot run database backup/restore operations.")

    def create_snapshot(self, role: str = "CENTRAL_ADMIN", label: str = "scheduled") -> Dict[str, Any]:
        self._assert_ops_role(role)
        from backend.persistence import STATE_KEYS

        payload = {k: getattr(self.store, k) for k in STATE_KEYS}
        serialized = json.dumps(payload, sort_keys=True)
        sha256 = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        snap_id = f"dbsnap-{uuid.uuid4().hex[:10]}"
        filename = f"{snap_id}.json"
        snap_path = self.backup_dir / filename

        envelope = {
            "snapshot_id": snap_id,
            "label": label,
            "created_at": iso_now(),
            "persistence_backend": self.persistence.backend,
            "sha256": sha256,
            "state_key_count": len(STATE_KEYS),
            "tenant_count": len(self.store.organizations),
            "space_count": len(self.store.spaces),
            "payload": payload,
        }

        # Primary durable storage in Neon PostgreSQL / SQLite (survives Render ephemeral redeploys)
        db_saved = self.persistence.save_db_snapshot(envelope)
        size_bytes = int(db_saved.get("size_bytes", 0))

        # Optional local disk cache (never relied on as sole source of truth)
        disk_written = False
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            snap_path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
            size_bytes = snap_path.stat().st_size
            disk_written = True
        except Exception:
            disk_written = False

        meta = {
            "snapshot_id": snap_id,
            "label": label,
            "created_at": envelope["created_at"],
            "persistence_backend": db_saved.get("storage", envelope["persistence_backend"]),
            "durable_in_db": True,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "tenant_count": envelope["tenant_count"],
            "space_count": envelope["space_count"],
            "file_path": str(snap_path) if disk_written else None,
            "restore_verified": False,
        }
        self.store.db_snapshots.insert(0, meta)
        self.store.db_snapshots = self.store.db_snapshots[:50]
        return meta

    def verify_restore(self, role: str = "CENTRAL_ADMIN", snapshot_id: Optional[str] = None) -> Dict[str, Any]:
        """Dry-run restore into a fresh OmniSpaceStore and verify checksum & entity counts."""
        self._assert_ops_role(role)
        # Hydrate durable snapshot index from DB first (survives container redeploys)
        durable_rows = self.persistence.list_db_snapshots(limit=50)
        known_ids = {s.get("snapshot_id") for s in self.store.db_snapshots}
        for row in durable_rows:
            if row["snapshot_id"] not in known_ids:
                self.store.db_snapshots.append({
                    **row,
                    "file_path": None,
                    "restore_verified": False,
                })
                known_ids.add(row["snapshot_id"])

        if not self.store.db_snapshots and not snapshot_id:
            created = self.create_snapshot(role=role, label="auto_pre_verify")
            snapshot_id = created["snapshot_id"]

        target_meta = None
        if snapshot_id:
            target_meta = next((s for s in self.store.db_snapshots if s["snapshot_id"] == snapshot_id), None)
        elif self.store.db_snapshots:
            target_meta = self.store.db_snapshots[0]

        resolved_id = snapshot_id or (target_meta["snapshot_id"] if target_meta else None)
        if not resolved_id:
            raise ValueError(f"Snapshot '{snapshot_id}' not found.")

        envelope = None
        source = self.persistence.backend
        file_path_str = target_meta.get("file_path") if target_meta else None
        if file_path_str and Path(file_path_str).exists():
            envelope = json.loads(Path(file_path_str).read_text(encoding="utf-8"))
            source = "local_disk_cache"
        else:
            envelope = self.persistence.load_db_snapshot(resolved_id)
            source = self.persistence.backend

        if not envelope:
            raise ValueError(f"Snapshot '{resolved_id}' not found in durable DB ({self.persistence.backend}) or local disk.")

        if target_meta is None:
            target_meta = {
                "snapshot_id": resolved_id,
                "label": envelope.get("label", "restored"),
                "created_at": envelope.get("created_at", iso_now()),
                "persistence_backend": self.persistence.backend,
                "durable_in_db": True,
                "sha256": envelope.get("sha256", ""),
                "tenant_count": envelope.get("tenant_count", 0),
                "space_count": envelope.get("space_count", 0),
                "file_path": None,
                "restore_verified": False,
            }
            self.store.db_snapshots.insert(0, target_meta)

        payload = envelope.get("payload", {})
        recomputed_sha = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        checksum_ok = hmac.compare_digest(recomputed_sha, envelope.get("sha256", ""))

        from backend.persistence import STATE_KEYS
        test_store = OmniSpaceStore()
        restored_keys = 0
        for k in STATE_KEYS:
            if k in payload:
                setattr(test_store, k, copy.deepcopy(payload[k]))
                restored_keys += 1

        counts_ok = (
            len(test_store.organizations) == int(envelope.get("tenant_count", -1))
            and len(test_store.spaces) == int(envelope.get("space_count", -1))
        )
        verified = bool(checksum_ok and counts_ok and restored_keys == len(STATE_KEYS))
        target_meta["restore_verified"] = verified
        target_meta["last_verified_at"] = iso_now()

        return {
            "snapshot_id": target_meta["snapshot_id"],
            "persistence_backend": self.persistence.backend,
            "loaded_from": source,
            "survives_redeploy": True,
            "checksum_valid": checksum_ok,
            "counts_valid": counts_ok,
            "restored_keys": restored_keys,
            "expected_keys": len(STATE_KEYS),
            "tenants_restored": len(test_store.organizations),
            "spaces_restored": len(test_store.spaces),
            "verified": verified,
            "verified_at": target_meta["last_verified_at"],
        }

    def list_snapshots(self, role: str = "CENTRAL_ADMIN") -> Dict[str, Any]:
        self._assert_ops_role(role)
        durable_rows = self.persistence.list_db_snapshots(limit=50)
        by_id = {s["snapshot_id"]: dict(s) for s in self.store.db_snapshots if s.get("snapshot_id")}
        for row in durable_rows:
            sid = row["snapshot_id"]
            if sid in by_id:
                by_id[sid]["durable_in_db"] = True
            else:
                by_id[sid] = {**row, "file_path": None, "restore_verified": False}
        merged = sorted(by_id.values(), key=lambda x: str(x.get("created_at", "")), reverse=True)[:50]
        self.store.db_snapshots = merged
        return {
            "persistence": self.persistence.status(),
            "snapshots": merged,
        }


# ------------------------------------------------------------------
# 4. Real Outbound Notification Dispatch (Webhook / SMTP / WhatsApp)
# ------------------------------------------------------------------
SUPPORTED_NOTIFICATION_EVENTS = {
    "SLA_BREACH_ESCALATION",
    "GATEPASS_REQUESTED",
    "GATEPASS_APPROVED",
    "GHOST_ROOM_RELEASED",
    "TEST_NOTIFICATION",
}

BLOCKED_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"})


def _assert_safe_outbound_url(url: str) -> None:
    """SSRF guard: allow only public http/https URLs (block loopback, private RFC1918, link-local IPs)."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Outbound webhook URL must use an http or https scheme with a valid hostname.")
    host = parsed.hostname.lower()
    if host in BLOCKED_HOSTS:
        raise PermissionDeniedError(f"SSRF guard blocked disallowed outbound host '{host}'.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise PermissionDeniedError(f"SSRF guard blocked private/internal IP '{host}'.")
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
            for info in infos:
                addr = ipaddress.ip_address(info[4][0])
                if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
                    raise PermissionDeniedError(f"SSRF guard blocked host '{host}' resolving to internal IP.")
        except socket.gaierror:
            pass


def _sanitize_zero_pii_payload(obj: Any) -> Any:
    """Recursively strip any forbidden PII keys from outbound notification payloads."""
    if isinstance(obj, dict):
        clean: Dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).lower() in PII_FORBIDDEN_KEYS:
                continue
            clean[k] = _sanitize_zero_pii_payload(v)
        return clean
    if isinstance(obj, list):
        return [_sanitize_zero_pii_payload(x) for x in obj]
    return obj


class NotificationDispatcher:
    """
    Dispatches real outbound notifications over Webhook, SMTP Email, and WhatsApp
    Cloud API / Twilio for SLA breaches, gatepass approvals, and ghost-room releases.
    """

    def __init__(self, store: OmniSpaceStore, realtime_broker: Any = None) -> None:
        self.store = store
        self.realtime_broker = realtime_broker

    def _default_config(self, tenant_id: str) -> Dict[str, Any]:
        return {
            "tenant_id": tenant_id,
            "enabled": True,
            "enabled_events": sorted(SUPPORTED_NOTIFICATION_EVENTS),
            "webhook": {
                "enabled": bool(os.getenv("OMNISPACE_ALERT_WEBHOOK_URL", "").strip()),
                "url": os.getenv("OMNISPACE_ALERT_WEBHOOK_URL", "").strip(),
                "signing_secret": os.getenv("OMNISPACE_ALERT_WEBHOOK_SECRET", "").strip(),
            },
            "email": {
                "enabled": bool(os.getenv("SMTP_HOST", "").strip() and os.getenv("SMTP_TO_EMAIL", "").strip()),
                "smtp_host": os.getenv("SMTP_HOST", "").strip(),
                "smtp_port": int(os.getenv("SMTP_PORT", "587")),
                "smtp_user": os.getenv("SMTP_USER", "").strip(),
                "smtp_password": os.getenv("SMTP_PASSWORD", "").strip(),
                "from_email": os.getenv("SMTP_FROM_EMAIL", "alerts@omnispace.local").strip(),
                "to_emails": [e.strip() for e in os.getenv("SMTP_TO_EMAIL", "").split(",") if e.strip()],
                "use_tls": True,
            },
            "whatsapp": {
                "enabled": bool(os.getenv("WHATSAPP_WEBHOOK_URL", "").strip()),
                "api_url": os.getenv("WHATSAPP_WEBHOOK_URL", "").strip(),
                "bearer_token": os.getenv("WHATSAPP_BEARER_TOKEN", "").strip(),
                "recipient_id": os.getenv("WHATSAPP_RECIPIENT_ID", "").strip(),
            },
            "updated_at": iso_now(),
        }

    def get_config(self, tenant_id: str, mask_secrets: bool = True) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        cfg = self._effective_config(tenant_id)
        if mask_secrets:
            if cfg["webhook"].get("signing_secret"):
                cfg["webhook"]["signing_secret"] = "***configured***"
            if cfg["email"].get("smtp_password"):
                cfg["email"]["smtp_password"] = "***configured***"
            if cfg["whatsapp"].get("bearer_token"):
                cfg["whatsapp"]["bearer_token"] = "***configured***"
        return cfg

    def update_config(
        self,
        tenant_id: str,
        role: str,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            raise PermissionDeniedError(f"Role '{role}' cannot modify notification dispatch channels.")

        cfg = copy.deepcopy(self.store.notification_configs.get(tenant_id) or self._default_config(tenant_id))
        before = copy.deepcopy(cfg)
        if "enabled" in updates and updates["enabled"] is not None:
            cfg["enabled"] = bool(updates["enabled"])
        if "enabled_events" in updates and updates["enabled_events"] is not None:
            valid = [e for e in updates["enabled_events"] if e in SUPPORTED_NOTIFICATION_EVENTS]
            cfg["enabled_events"] = valid or sorted(SUPPORTED_NOTIFICATION_EVENTS)

        if isinstance(updates.get("webhook"), dict):
            wh = updates["webhook"]
            url = str(wh.get("url", cfg["webhook"].get("url", ""))).strip()
            if url:
                _assert_safe_outbound_url(url)
            cfg["webhook"]["url"] = url
            if "enabled" in wh:
                cfg["webhook"]["enabled"] = bool(wh["enabled"]) and bool(url)
            if wh.get("signing_secret") and wh["signing_secret"] != "***configured***":
                cfg["webhook"]["signing_secret"] = str(wh["signing_secret"]).strip()

        if isinstance(updates.get("email"), dict):
            em = updates["email"]
            for field in ("smtp_host", "smtp_user", "from_email"):
                if field in em and em[field] is not None:
                    cfg["email"][field] = str(em[field]).strip()
            if "smtp_port" in em and em["smtp_port"] is not None:
                cfg["email"]["smtp_port"] = int(em["smtp_port"])
            if "use_tls" in em and em["use_tls"] is not None:
                cfg["email"]["use_tls"] = bool(em["use_tls"])
            if "to_emails" in em and isinstance(em["to_emails"], list):
                cfg["email"]["to_emails"] = [str(e).strip() for e in em["to_emails"] if str(e).strip()]
            if em.get("smtp_password") and em["smtp_password"] != "***configured***":
                cfg["email"]["smtp_password"] = str(em["smtp_password"]).strip()
            if "enabled" in em:
                cfg["email"]["enabled"] = bool(em["enabled"]) and bool(cfg["email"]["smtp_host"]) and bool(cfg["email"]["to_emails"])

        if isinstance(updates.get("whatsapp"), dict):
            wa = updates["whatsapp"]
            api_url = str(wa.get("api_url", cfg["whatsapp"].get("api_url", ""))).strip()
            if api_url:
                _assert_safe_outbound_url(api_url)
            cfg["whatsapp"]["api_url"] = api_url
            if "recipient_id" in wa and wa["recipient_id"] is not None:
                cfg["whatsapp"]["recipient_id"] = str(wa["recipient_id"]).strip()
            if wa.get("bearer_token") and wa["bearer_token"] != "***configured***":
                cfg["whatsapp"]["bearer_token"] = str(wa["bearer_token"]).strip()
            if "enabled" in wa:
                cfg["whatsapp"]["enabled"] = bool(wa["enabled"]) and bool(api_url)

        # A saved secret only ever goes to the address it was entered for. If the address changes
        # and no new secret is given, drop the old one instead of sending it somewhere new.
        for channel, address_field, secret_fields in self._SECRET_BINDINGS:
            moved = cfg[channel].get(address_field) != before[channel].get(address_field)
            for field in secret_fields:
                supplied = (updates.get(channel) or {}).get(field)
                if moved and (not supplied or supplied == "***configured***"):
                    cfg[channel][field] = ""
        self._strip_platform_secrets(cfg)

        cfg["updated_at"] = iso_now()
        self.store.notification_configs[tenant_id] = cfg
        return self.get_config(tenant_id, mask_secrets=True)

    _SECRET_BINDINGS = (
        ("webhook", "url", ("signing_secret",)),
        ("email", "smtp_host", ("smtp_user", "smtp_password")),
        ("whatsapp", "api_url", ("bearer_token",)),
    )

    def _strip_platform_secrets(self, cfg: Dict[str, Any]) -> None:
        """Keep the platform's own secrets in the environment, never in an organisation's saved settings."""
        platform = self._default_config(cfg["tenant_id"])
        for channel, _address_field, secret_fields in self._SECRET_BINDINGS:
            for field in secret_fields:
                if field != "smtp_user" and cfg[channel].get(field) and cfg[channel][field] == platform[channel][field]:
                    cfg[channel][field] = ""

    def _effective_config(self, tenant_id: str) -> Dict[str, Any]:
        """The saved settings, with platform secrets filled in only for the platform's own address."""
        platform = self._default_config(tenant_id)
        saved = self.store.notification_configs.get(tenant_id)
        if not saved:
            return platform
        cfg = copy.deepcopy(saved)
        for channel, address_field, secret_fields in self._SECRET_BINDINGS:
            if cfg[channel].get(address_field) and cfg[channel][address_field] == platform[channel][address_field]:
                for field in secret_fields:
                    cfg[channel][field] = cfg[channel].get(field) or platform[channel][field]
        return cfg

    def _send_webhook(self, wh: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
        url = wh.get("url", "").strip()
        _assert_safe_outbound_url(url)
        body_bytes = json.dumps(envelope).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "OmniSpace-OS-Notifier/1.0",
            "X-OmniSpace-Event": envelope["event_type"],
            "X-OmniSpace-Tenant": envelope["tenant_id"],
        }
        secret = wh.get("signing_secret", "").strip()
        if secret:
            sig = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
            headers["X-OmniSpace-Signature-256"] = f"sha256={sig}"

        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return {"channel": "webhook", "status": "DELIVERED", "http_status": resp.status}
        except urllib.error.HTTPError as exc:
            return {"channel": "webhook", "status": "FAILED", "http_status": exc.code, "error": str(exc.reason)}
        except Exception as exc:
            return {"channel": "webhook", "status": "FAILED", "error": str(exc)[:180]}

    def _send_email(self, em: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
        host = em.get("smtp_host", "").strip()
        port = int(em.get("smtp_port", 587))
        to_emails = em.get("to_emails") or []
        if not host or not to_emails:
            return {"channel": "email", "status": "SKIPPED", "reason": "SMTP host or recipients not configured"}

        msg = EmailMessage()
        msg["Subject"] = f"[OmniSpace {envelope['severity']}] {envelope['title']}"
        msg["From"] = em.get("from_email") or "alerts@omnispace.local"
        msg["To"] = ", ".join(to_emails)
        msg.set_content(
            f"{envelope['title']}\n\n"
            f"Tenant: {envelope['tenant_id']}\n"
            f"Event: {envelope['event_type']}\n"
            f"Time: {envelope['timestamp']}\n\n"
            f"{envelope['message']}\n\n"
            f"Details (Zero-PII):\n{json.dumps(envelope['data'], indent=2)}\n"
        )
        try:
            with smtplib.SMTP(host, port, timeout=6) as server:
                if em.get("use_tls", True):
                    server.starttls(context=ssl.create_default_context())
                if em.get("smtp_user") and em.get("smtp_password"):
                    server.login(em["smtp_user"], em["smtp_password"])
                server.send_message(msg)
            return {"channel": "email", "status": "DELIVERED", "recipients": len(to_emails)}
        except Exception as exc:
            return {"channel": "email", "status": "FAILED", "error": str(exc)[:180]}

    def _send_whatsapp(self, wa: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
        api_url = wa.get("api_url", "").strip()
        _assert_safe_outbound_url(api_url)
        wa_payload = {
            "messaging_product": "whatsapp",
            "to": wa.get("recipient_id") or "ops-group",
            "type": "text",
            "text": {
                "body": f"[OmniSpace {envelope['severity']}] {envelope['title']} — {envelope['message']}"
            },
            "omnispace_event": envelope["event_type"],
            "tenant_id": envelope["tenant_id"],
        }
        body_bytes = json.dumps(wa_payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "OmniSpace-OS-Notifier/1.0"}
        if wa.get("bearer_token"):
            headers["Authorization"] = f"Bearer {wa['bearer_token']}"
        req = urllib.request.Request(api_url, data=body_bytes, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return {"channel": "whatsapp", "status": "DELIVERED", "http_status": resp.status}
        except urllib.error.HTTPError as exc:
            return {"channel": "whatsapp", "status": "FAILED", "http_status": exc.code, "error": str(exc.reason)}
        except Exception as exc:
            return {"channel": "whatsapp", "status": "FAILED", "error": str(exc)[:180]}

    def dispatch(
        self,
        tenant_id: str,
        event_type: str,
        title: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        severity: str = "INFO",
    ) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        cfg = self._effective_config(tenant_id)

        envelope = {
            "dispatch_id": f"ntf-{uuid.uuid4().hex[:10]}",
            "tenant_id": tenant_id,
            "event_type": event_type,
            "severity": severity,
            "title": title,
            "message": message,
            "data": _sanitize_zero_pii_payload(data or {}),
            "timestamp": iso_now(),
        }

        deliveries: List[Dict[str, Any]] = []
        if cfg.get("enabled", True) and event_type in cfg.get("enabled_events", []):
            if cfg["webhook"].get("enabled") and cfg["webhook"].get("url"):
                deliveries.append(self._send_webhook(cfg["webhook"], envelope))
            if cfg["email"].get("enabled") and cfg["email"].get("smtp_host"):
                deliveries.append(self._send_email(cfg["email"], envelope))
            if cfg["whatsapp"].get("enabled") and cfg["whatsapp"].get("api_url"):
                deliveries.append(self._send_whatsapp(cfg["whatsapp"], envelope))

        if not deliveries:
            deliveries.append({
                "channel": "sse_in_app",
                "status": "DELIVERED_IN_APP_ONLY",
                "note": "No external webhook/SMTP/WhatsApp channel enabled for this tenant.",
            })

        record = {
            **envelope,
            "deliveries": deliveries,
        }
        self.store.notification_dispatch_log.insert(0, record)
        self.store.notification_dispatch_log = self.store.notification_dispatch_log[:120]

        self.store.emit_event(tenant_id, "NOTIFICATION_DISPATCHED", {
            "dispatch_id": record["dispatch_id"],
            "event_type": event_type,
            "severity": severity,
            "title": title,
            "channels": [d["channel"] for d in deliveries],
        })
        return record

    def list_log(self, tenant_id: str, limit: int = 30) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        entries = [e for e in self.store.notification_dispatch_log if e["tenant_id"] == tenant_id][:limit]
        return {"tenant_id": tenant_id, "count": len(entries), "dispatches": entries}
