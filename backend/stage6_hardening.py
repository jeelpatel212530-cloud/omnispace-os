"""
OmniSpace Stage 6: Production Hardening, Backups &
Real Outbound Notification Dispatch (Zero extra pip dependencies).

Provides:
1. SlidingWindowRateLimiter: request limits per person or address, shared by all workers,
   with standard X-RateLimit-* headers and HTTP 429 Retry-After.
2. Strict Production CORS & Security Headers (CSP, HSTS, X-Frame-Options,
   X-Content-Type-Options, Referrer-Policy, Permissions-Policy).
3. DatabaseBackupVerifier: encrypted backup files outside the database, each proven by restoring it.
4. NotificationDispatcher: Real outbound Webhook (Slack/Discord/Teams/generic with
   HMAC-SHA256 signing & SSRF guard), SMTP Email (stdlib smtplib), and WhatsApp
   Cloud API / Twilio dispatch for SLA breach escalations, host gatepass approvals,
   and ghost-room release notices — strictly Zero-PII sanitized.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import hmac
import json
import os
import re
import smtplib
import ssl
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter, deque
from datetime import timedelta
from email.message import EmailMessage
from functools import partial
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

from backend import backup, outbound
from backend.core import (
    PII_FORBIDDEN_KEYS,
    OmniSpaceStore,
    PermissionDeniedError,
    iso_now,
    parse_iso,
    utc_now,
)
from backend.layout import current_work
from backend.persistence import PersistenceManager
from backend.tenant_vault import MESSAGE_ADDRESSES, MESSAGE_SEALED, MESSAGE_SECRETS, ProtectedDataLockedError, TenantVaultEngine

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
        "script-src 'self'; "  # only our own files; whatever gets into a page as text never runs
        "object-src 'none'; "
        "style-src 'self'; "
        "img-src 'self' data: blob: https:; "
        "font-src 'self' data: https:; "
        "connect-src 'self'; "
        "media-src 'self' blob: https:; "  # a video that an institution keeps at its own address; it is only loaded when somebody presses play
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
    response.headers.setdefault("Permissions-Policy", "camera=(self), geolocation=(self), microphone=(self)")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
    if is_https:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


# ------------------------------------------------------------------
# 2. Sliding-Window API Rate Limiter
# ------------------------------------------------------------------
class SlidingWindowRateLimiter:
    """
    How many requests one person (or one address) may make in a minute, counted for all workers together.
    Every worker counts its own at once, and tells the others once a second through share(). So a limit can be
    passed by at most what arrives within that second, and no request ever waits for the database.
    """

    EXEMPT_PREFIXES = ("/static/", "/api/health", "/manifest.json", "/sw.js", "/api/v1/stream")
    SLOT_SECONDS = 10  # what is told to the others is added up per ten seconds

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
        self.worker = uuid.uuid4().hex[:12]
        self.reset()

    def classify(self, path: str, method: str) -> Tuple[str, int]:
        if path.startswith("/api/auth/") or path == "/api/v1/auth/password":
            return "auth", self.auth_rpm
        if method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
            return "write", self.write_rpm
        return "read", self.default_rpm

    def is_exempt(self, path: str) -> bool:
        return any(path == p or path.startswith(p) for p in self.EXEMPT_PREFIXES)

    def reset(self) -> None:
        self._mine: Dict[str, Deque[float]] = {}  # who -> when their requests came to this worker
        self._others: Dict[str, Dict[int, int]] = {}  # who -> slot -> requests that went to other workers
        self._asked: Set[str] = set()  # who made a request since the last share()

    def check(self, client_ip: str, path: str, method: str, now: Optional[float] = None) -> Dict[str, Any]:
        if not self.enabled or self.is_exempt(path):
            return {"allowed": True, "exempt": True, "limit": self.default_rpm, "remaining": self.default_rpm, "reset_in": 0}

        ts = now if now is not None else time.time()
        bucket_name, limit = self.classify(path, method)
        key = f"{client_ip}:{bucket_name}"
        q = self._mine.setdefault(key, deque())
        self._asked.add(key)
        start = ts - self.window_seconds
        while q and q[0] <= start:
            q.popleft()
        elsewhere = {slot: hits for slot, hits in self._others.get(key, {}).items() if (slot + 1) * self.SLOT_SECONDS > start}
        used = len(q) + sum(elsewhere.values())
        allowed = used < limit
        if allowed:
            q.append(ts)
            used += 1
        oldest = min([*list(q)[:1], *(slot * self.SLOT_SECONDS for slot in elsewhere)])
        return {
            "allowed": allowed,
            "exempt": False,
            "bucket": bucket_name,
            "limit": limit,
            "remaining": max(0, limit - used),
            "reset_in": self.window_seconds if allowed else max(1, int(oldest + self.window_seconds - ts)),
        }

    def wants_to_share(self) -> bool:
        return bool(self._asked)

    def share(self, persistence: Any, secret: str, now: Optional[float] = None) -> None:
        """Tell the other workers how much was asked of this one, and hear the same from them."""
        ts = now if now is not None else time.time()
        first_slot = int((ts - self.window_seconds) // self.SLOT_SECONDS)
        asked, self._asked = self._asked, set()
        # Names and addresses stay here: the table only holds fingerprints of them.
        names = {hmac.new(secret.encode(), key.encode(), hashlib.sha256).hexdigest()[:32]: key for key in asked}
        rows = [
            (name, self.worker, slot, hits)
            for name, key in names.items()
            for slot, hits in Counter(int(at // self.SLOT_SECONDS) for at in list(self._mine.get(key, ()))).items()
        ]
        heard: Dict[str, Dict[int, int]] = {key: {} for key in asked}
        for name, slot, hits in persistence.share_request_counts(self.worker, rows, list(names), first_slot):
            heard[names[name]][slot] = hits
        self._others.update(heard)
        for key, times in list(self._mine.items()):  # who has not been here for a minute
            if key not in self._asked and (not times or times[-1] <= ts - self.window_seconds):
                self._mine.pop(key, None)
                self._others.pop(key, None)


# ------------------------------------------------------------------
# 3. Backups made by this server (format and restore: backend/backup.py)
# ------------------------------------------------------------------
class DatabaseBackupVerifier:
    """Writes encrypted backup files into a folder outside the database, and proves each can be restored."""

    KEEP_FILES = 30

    def __init__(self, persistence: Any, backup_dir: Optional[Path]) -> None:
        self.persistence = persistence
        self.backup_dir = backup_dir

    @staticmethod
    def _check_role(role: str) -> None:
        if role not in ("MASTER_OWNER", "MASTER_ADMIN", "CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            raise PermissionDeniedError(f"Role '{role}' cannot run database backup/restore operations.")

    def _folder(self) -> Path:
        if self.backup_dir is None:
            raise ValueError(
                "This server has no folder for backups. Set BACKUP_DIR to a folder outside the database, or run "
                "scripts/backup.py on another computer."
            )
        return self.backup_dir

    def _files(self) -> List[Path]:
        """Newest first."""
        files = self.backup_dir.glob("omnispace-*.json") if self.backup_dir else []
        return sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)

    @staticmethod
    def _describe(path: Path, document: Dict[str, Any]) -> Dict[str, Any]:
        header = {name: value for name, value in document.items() if name not in ("salt", "nonce", "data")}
        return {"snapshot_id": path.stem, "file_path": str(path), "size_bytes": path.stat().st_size, **header}

    def create_snapshot(self, role: str = "CENTRAL_ADMIN", label: str = "manual") -> Dict[str, Any]:
        self._check_role(role)
        folder = self._folder()
        document = backup.make(self.persistence)
        return {**self._describe(backup.write_file(document, folder), document), "label": label}

    def verify_restore(self, role: str = "CENTRAL_ADMIN", snapshot_id: Optional[str] = None) -> Dict[str, Any]:
        """Really restore a backup file, into a new temporary database, which compares it with the backup."""
        self._check_role(role)
        self._folder()
        path = next((path for path in self._files() if snapshot_id in (None, path.stem)), None)
        if path is None:
            raise ValueError("That backup does not exist." if snapshot_id else "No backup has been made yet.")
        document = json.loads(path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="omnispace-restore-check-") as folder:
            restored = backup.restore(PersistenceManager(database_url="", sqlite_path=f"{folder}/check.db"), document)
        return {**self._describe(path, document), "restored": restored, "verified": True, "verified_at": iso_now()}

    def list_snapshots(self, role: str = "CENTRAL_ADMIN") -> Dict[str, Any]:
        self._check_role(role)
        return {"snapshots": [self._describe(path, json.loads(path.read_text(encoding="utf-8"))) for path in self._files()]}

    def daily(self) -> Dict[str, Any]:
        made = self.create_snapshot(label="daily")
        self.verify_restore(snapshot_id=made["snapshot_id"])
        for old in self._files()[self.KEEP_FILES:]:
            old.unlink()
        return {"snapshot_id": made["snapshot_id"], "verified": True}


# ------------------------------------------------------------------
# 4. Real Outbound Notification Dispatch (Webhook / SMTP / WhatsApp)
# ------------------------------------------------------------------
SUPPORTED_NOTIFICATION_EVENTS = {
    "SLA_BREACH_ESCALATION",
    "GATEPASS_REQUESTED",
    "GATEPASS_APPROVED",
    "GHOST_ROOM_RELEASED",
    "CLASS_NOT_CHECKED_IN",
    "DATA_SOURCE_NEEDS_YOU",
    "CLOUD_BACKUP_FAILED",
    "AGENT_REPORT",
    "CLASS_MOVED",
    "TEST_NOTIFICATION",
}

# A message that did not arrive is tried again after these pauses, about 17 hours in all.
TRY_AGAIN_AFTER = tuple(timedelta(minutes=m) for m in (1, 5, 15, 60, 240, 720))
CLAIM = timedelta(minutes=2)  # longer than sending on all channels can take
TOO_OLD = timedelta(hours=24)

SAVED_SECRET = "***configured***"  # nosec B105 - shown in place of a saved secret


HIDDEN = "…"


def shown_address(address: str) -> str:
    """Where messages go, without the part of the address that lets anybody write there."""
    found = re.match(r"(https?://(?:[^/@?#]*@)?)([^/?#]+)(.*)", address)
    return f"{found[1].split('//')[0]}//{found[2]}/{HIDDEN}" if found and (found[3].strip("/") or "@" in found[1]) else address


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

    def __init__(self, store: OmniSpaceStore, realtime_broker: Any = None, vault: Optional[TenantVaultEngine] = None) -> None:
        self.store = store
        self.realtime_broker = realtime_broker
        self.vault = vault or TenantVaultEngine(store)

    def saved_config(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        """A copy of what is saved, with its secrets opened. Raises if they cannot be, so that nobody saves over them."""
        saved = copy.deepcopy(self.store.notification_configs.get(tenant_id))
        for channel, secret in MESSAGE_SEALED if saved else ():
            saved[channel][secret] = self.vault.unseal(tenant_id, saved[channel].get(secret))
        return saved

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
        """The settings in force. `missing` says in words what a way of sending still needs."""
        self.store._assert_tenant(tenant_id)
        cfg = self._effective_config(tenant_id)
        cfg["missing"] = []
        if cfg["email"]["enabled"] and not cfg["email"].get("smtp_password"):
            cfg["missing"].append(f"E-mail: no user name and password are saved for {cfg['email']['smtp_host']}. Most mail servers need them.")
        if cfg["whatsapp"]["enabled"] and not cfg["whatsapp"].get("bearer_token"):
            cfg["missing"].append("WhatsApp: no access token is saved. Most services need one.")
        for channel, name in (("webhook", "Slack, Teams or Discord"), ("email", "E-mail"), ("whatsapp", "WhatsApp")):
            if cfg[channel].pop("locked", False):
                cfg["missing"].append(f"{name}: what is saved cannot be opened, because the secret of this server was changed. Messages wait until it is put right.")
        if mask_secrets:
            for channel, secret in self._SECRETS:
                if cfg[channel].get(secret):
                    cfg[channel][secret] = SAVED_SECRET
            for channel, field in MESSAGE_ADDRESSES:
                cfg[channel][field] = shown_address(cfg[channel].get(field) or "")
        return cfg

    def update_config(self, tenant_id: str, role: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Only what is given changes: a part, or a field in it, that is left out or null stays as it is."""
        self.store._assert_tenant(tenant_id)
        if role not in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            raise PermissionDeniedError("Only the facility team and admins can change how messages are sent.")

        cfg = self.saved_config(tenant_id) or self._default_config(tenant_id)
        before = copy.deepcopy(cfg)
        if updates.get("enabled") is not None:
            cfg["enabled"] = bool(updates["enabled"])
        if updates.get("enabled_events") is not None:
            cfg["enabled_events"] = [e for e in updates["enabled_events"] if e in SUPPORTED_NOTIFICATION_EVENTS]

        for channel, address_field, secret_fields in self._SECRET_BINDINGS:
            part = cfg[channel]
            given = {k: v for k, v in (updates.get(channel) or {}).items() if v is not None and k in part}
            for field, value in given.items():
                if (channel, field) in self._SECRETS and value in ("", SAVED_SECRET):
                    continue  # it is never shown, so an empty box means: keep it
                if (channel, field) in MESSAGE_ADDRESSES and value and str(value).strip() == shown_address(part[field] or ""):
                    continue  # only its beginning is shown, and that came back
                if value != part[field]:
                    part[field] = self._checked(field, value)
            complete = bool(part[address_field]) and (channel != "email" or bool(part["to_emails"]))
            if given.get("enabled") and not complete:
                raise ValueError({
                    "webhook": "Give the address of the Slack, Teams or Discord webhook.",
                    "email": "For e-mail, give both the mail server and who gets the messages.",
                    "whatsapp": "Give the address of the WhatsApp service.",
                }[channel])
            part["enabled"] = part["enabled"] and complete
            # A saved secret only ever goes to the address it was entered for. If the address changes
            # and no new secret is given, drop the old one instead of sending it somewhere new.
            if part[address_field] != before[channel].get(address_field):
                for field in secret_fields:
                    if given.get(field) in (None, "", SAVED_SECRET):
                        part[field] = ""
        self._strip_platform_secrets(cfg)

        cfg["updated_at"] = iso_now()
        for channel, secret in MESSAGE_SEALED:
            cfg[channel][secret] = self.vault.seal(tenant_id, cfg[channel][secret])
        self.store.notification_configs[tenant_id] = cfg
        return self.get_config(tenant_id, mask_secrets=True)

    @staticmethod
    def _checked(field: str, value: Any) -> Any:
        """One new value for a setting, or a plain sentence why it cannot work."""
        if field in ("enabled", "use_tls"):
            return bool(value)
        if field == "smtp_port":
            if not str(value).isdigit() or not 1 <= int(value) <= 65535:
                raise ValueError("The port of the mail server is a number, usually 587 or 465.")
            return int(value)
        if field == "to_emails":
            addresses = [str(e).strip() for e in value if str(e).strip()]
            for address in addresses:
                NotificationDispatcher._check_email(address)
            return addresses
        text = str(value).strip()
        if field == "from_email" and text:
            NotificationDispatcher._check_email(text)
        if field in ("url", "api_url") and text:
            if HIDDEN in text:
                raise ValueError("Enter the whole address. Only its beginning is shown here.")
            outbound.check_address(text)
        if field == "smtp_host" and text:
            if not re.fullmatch(r"[A-Za-z0-9.-]+", text):
                raise ValueError("The mail server is a name without http or port, for example smtp.gmail.com.")
            outbound.check_address(f"https://{text}")
        return text

    @staticmethod
    def _check_email(address: str) -> None:
        if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+", address):
            raise ValueError(f"'{address}' is not an e-mail address.")

    _SECRETS = MESSAGE_SECRETS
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
        try:
            cfg = self.saved_config(tenant_id)
        except ProtectedDataLockedError:
            # Nothing is sent this way until it can be opened again: without its secret a message would arrive unsigned.
            cfg = copy.deepcopy(self.store.notification_configs[tenant_id])
            for channel, secret in MESSAGE_SEALED:
                try:
                    cfg[channel][secret] = self.vault.unseal(tenant_id, cfg[channel].get(secret))
                except ProtectedDataLockedError:
                    cfg[channel].update({secret: "", "locked": True})
        if not cfg:
            return platform
        for channel, address_field, secret_fields in self._SECRET_BINDINGS:
            if not cfg[channel].get("locked") and cfg[channel].get(address_field) and cfg[channel][address_field] == platform[channel][address_field]:
                for field in secret_fields:
                    cfg[channel][field] = cfg[channel].get(field) or platform[channel][field]
        return cfg

    def _send_webhook(self, wh: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
        url = wh.get("url", "").strip()
        body_bytes = json.dumps(envelope).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "OmniSpace-OS-Notifier/1.0",
            "X-OmniSpace-Event": envelope["event_type"],
            "X-OmniSpace-Tenant": envelope["tenant_id"],
            "X-OmniSpace-Delivery": envelope["dispatch_id"],
        }
        secret = wh.get("signing_secret", "").strip()
        if secret:
            sig = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
            headers["X-OmniSpace-Signature-256"] = f"sha256={sig}"

        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        try:
            with outbound.urlopen(req, timeout=5) as resp:
                return {"channel": "webhook", "status": "DELIVERED", "http_status": resp.status}
        except urllib.error.HTTPError as exc:
            refused = exc.code < 500 and exc.code not in (408, 429)  # it will say the same again
            return {"channel": "webhook", "status": "FAILED", "http_status": exc.code, "error": str(exc.reason), "final": refused}
        except Exception as exc:
            return {"channel": "webhook", "status": "FAILED", "error": str(exc)[:180], "final": isinstance(exc, PermissionDeniedError)}

    @staticmethod
    @contextlib.contextmanager
    def _connect_mail(host: str, port: int, typed_in: bool) -> Iterator[smtplib.SMTP]:
        """A mail server that somebody typed in may not be an internal one: checked before connecting, and where it really arrived."""
        if typed_in:
            outbound.check_address(f"https://{host}")
        secure = ssl.create_default_context()
        # On port 465 the connection is encrypted from the start, on the others it is switched to that.
        with smtplib.SMTP_SSL(host, port, timeout=6, context=secure) if port == 465 else smtplib.SMTP(host, port, timeout=6) as server:
            if typed_in:
                outbound.check_reached(server.sock, host)
            yield server

    def _send_email(self, em: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
        host = em.get("smtp_host", "").strip()
        port = int(em.get("smtp_port", 587))
        to_emails = em.get("to_emails") or []
        if not host or not to_emails:
            return {"channel": "email", "status": "SKIPPED", "reason": "SMTP host or recipients not configured"}
        typed_in = host != os.getenv("SMTP_HOST", "").strip()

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
            secure = ssl.create_default_context()
            with self._connect_mail(host, port, typed_in) as server:
                if em.get("use_tls", True) and port != 465:
                    server.starttls(context=secure)
                if em.get("smtp_user") and em.get("smtp_password"):
                    server.login(em["smtp_user"], em["smtp_password"])
                server.send_message(msg)
            return {"channel": "email", "status": "DELIVERED", "recipients": len(to_emails)}
        except Exception as exc:
            refused = isinstance(exc, (smtplib.SMTPAuthenticationError, PermissionDeniedError)) or isinstance(exc, smtplib.SMTPResponseException) and exc.smtp_code >= 500
            return {"channel": "email", "status": "FAILED", "error": str(exc)[:180], "final": refused}

    def _send_whatsapp(self, wa: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
        api_url = wa.get("api_url", "").strip()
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
            with outbound.urlopen(req, timeout=5) as resp:
                return {"channel": "whatsapp", "status": "DELIVERED", "http_status": resp.status}
        except urllib.error.HTTPError as exc:
            refused = exc.code < 500 and exc.code not in (408, 429)  # it will say the same again
            return {"channel": "whatsapp", "status": "FAILED", "http_status": exc.code, "error": str(exc.reason), "final": refused}
        except Exception as exc:
            return {"channel": "whatsapp", "status": "FAILED", "error": str(exc)[:180], "final": isinstance(exc, PermissionDeniedError)}

    def dispatch(
        self,
        tenant_id: str,
        event_type: str,
        title: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        severity: str = "INFO",
        at_once: bool = False,
        only_to: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """
        Tell the institution about something. Inside a request or a job the message is saved together with
        the change it is about, and sent right after that: if the server stops in between, or the receiver is
        down, it is still there and send_waiting() sends it. `at_once` waits for the result, for a test message.
        `only_to`: for these people alone, by email, and not at all if the institution has no mail server.
        """
        self.store._assert_tenant(tenant_id)
        message_record = {
            "dispatch_id": f"ntf-{uuid.uuid4().hex[:10]}",
            "tenant_id": tenant_id,
            "event_type": event_type,
            "severity": severity,
            "title": title,
            "message": message,
            "data": _sanitize_zero_pii_payload(data or {}),
            "timestamp": iso_now(),
        }
        if only_to:
            message_record["only_to"] = list(only_to)
            if not self._channels(tenant_id, event_type, only_to):
                return {**message_record, "deliveries": []}
        work = current_work.get()
        if at_once or work is None or not self._channels(tenant_id, event_type, only_to):
            return self._record(message_record, self._send(message_record))
        self.store.waiting_messages[message_record["dispatch_id"]] = {
            **message_record, "deliveries": [], "tries": 0, "next_try_at": message_record["timestamp"]}
        work.afterwards.append(partial(self.deliver, work.persistence, tenant_id, message_record["dispatch_id"]))
        return {**message_record, "deliveries": []}

    def _channels(self, tenant_id: str, event_type: str, only_to: Sequence[str] = ()) -> Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]]:
        """The ways this institution wants to hear of this kind of event."""
        cfg = self._effective_config(tenant_id)
        if not cfg.get("enabled", True) or event_type not in cfg.get("enabled_events", []):
            return {}
        if only_to:
            mail = cfg["email"]
            if mail.get("enabled") and mail.get("locked"):
                return {"email": partial(self._send_later, "email")}
            return {"email": partial(self._send_email, {**mail, "to_emails": list(only_to)})} if mail.get("enabled") and mail.get("smtp_host") else {}
        ways = (("webhook", "url", self._send_webhook), ("email", "smtp_host", self._send_email), ("whatsapp", "api_url", self._send_whatsapp))
        return {name: partial(self._send_later, name) if cfg[name].get("locked") else partial(send, cfg[name])
                for name, address, send in ways if cfg[name].get("enabled") and (cfg[name].get("locked") or cfg[name].get(address))}

    @staticmethod
    def _send_later(channel: str, _message: Dict[str, Any]) -> Dict[str, Any]:
        return {"channel": channel, "status": "FAILED", "error": "The saved password or address cannot be opened. Tell whoever runs the server.", "final": False}

    def _send(self, message: Dict[str, Any], already: Iterable[str] = ()) -> List[Dict[str, Any]]:
        results = []
        for name, send in self._channels(message["tenant_id"], message["event_type"], message.get("only_to", ())).items():
            if name not in already:
                try:
                    results.append(send(message))
                except (ValueError, PermissionDeniedError) as exc:  # an address that is not allowed will not be allowed later either
                    results.append({"channel": name, "status": "FAILED", "error": str(exc)[:180], "final": True})
        return results

    def _record(self, message: Dict[str, Any], deliveries: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Write down for good what became of a message."""
        record = {**{k: v for k, v in message.items() if k != "only_to"}, "deliveries": deliveries or [{  # who it went to is nobody else's business
            "channel": "sse_in_app",
            "status": "DELIVERED_IN_APP_ONLY",
            "note": "No external webhook/SMTP/WhatsApp channel enabled for this tenant.",
        }]}
        self.store.notification_dispatch_log.insert(0, record)
        self.store.emit_event(message["tenant_id"], "NOTIFICATION_DISPATCHED", {
            "dispatch_id": message["dispatch_id"],
            "event_type": message["event_type"],
            "severity": message["severity"],
            "title": message["title"],
            "channels": [d["channel"] for d in record["deliveries"]],
        })
        return record

    def deliver(self, persistence: Any, tenant_id: str, dispatch_id: str) -> None:
        """
        Send one waiting message, and try again later whatever did not arrive. It is claimed first, so that
        two workers do not both send it. Sending itself keeps nobody waiting. If the server stops between
        sending and writing that down, the message goes out twice, with the same X-OmniSpace-Delivery.
        """
        with persistence.change(self.store, tenant_id):
            waiting = self.store.waiting_messages.get(dispatch_id)
            now = utc_now()
            if waiting is None or parse_iso(waiting["next_try_at"]) > now:
                return
            waiting["tries"] += 1
            waiting["next_try_at"] = (now + CLAIM).isoformat()
            message = copy.deepcopy(waiting)
        arrived = [d for d in message["deliveries"] if d["status"] == "DELIVERED"]
        if now - parse_iso(message["timestamp"]) > TOO_OLD:  # for example out of a restored backup
            results = [{"channel": "all", "status": "FAILED", "error": "Not sent: it was too old to be useful.", "final": True}]
        else:
            results = self._send(message, already=[d["channel"] for d in arrived])
        with persistence.change(self.store, tenant_id):
            waiting = self.store.waiting_messages.get(dispatch_id)
            if waiting is None:
                return
            again = [d for d in results if d["status"] == "FAILED" and not d.pop("final", False)]
            waiting["deliveries"] = arrived + results
            if again and message["tries"] <= len(TRY_AGAIN_AFTER):
                waiting["next_try_at"] = (utc_now() + TRY_AGAIN_AFTER[message["tries"] - 1]).isoformat()
            else:
                del self.store.waiting_messages[dispatch_id]
                waiting.pop("next_try_at")
                self._record(waiting, waiting.pop("deliveries"))

    def send_waiting(self, persistence: Any) -> Dict[str, Any]:
        """The regular round: everything that is due, several at a time so that one dead address does not hold up the rest."""
        persistence.refresh(self.store)
        due = [
            (m["tenant_id"], m["dispatch_id"]) for m in self.store.waiting_messages.values() if parse_iso(m["next_try_at"]) <= utc_now()
        ]
        list(persistence.later.map(lambda m: self.deliver(persistence, *m), due))
        return {"tried": len(due), "still_waiting": len(self.store.waiting_messages)}

    def list_log(self, tenant_id: str, limit: int = 30) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        entries = [e for e in self.store.notification_dispatch_log if e["tenant_id"] == tenant_id][:limit]
        waiting = [{k: v for k, v in m.items() if k != "only_to"} for m in self.store.waiting_messages.values() if m["tenant_id"] == tenant_id]
        return {"tenant_id": tenant_id, "count": len(entries), "dispatches": entries, "waiting": waiting}
