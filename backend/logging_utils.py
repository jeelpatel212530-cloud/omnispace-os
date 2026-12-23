"""
OmniSpace Structured JSON Logging Utility (Step 6).

Emits machine-parseable JSON log lines carrying request_id, opaque tenant_id,
route, status_code, and latency_ms — strictly scrubbing tokens, auth headers, and PII.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Optional


SENSITIVE_KEY_FRAGMENTS = (
    "authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "connector_key",
    "x-connector-key",
    "x-kiosk-token",
    "email",
    "phone",
    "aadhaar",
    "ssn",
    "mac_address",
    "client_mac",
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-~+/]+=*")
JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b")


def sanitize_log_value(val: Any) -> Any:
    if isinstance(val, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in val.items():
            k_low = str(k).lower()
            if any(frag in k_low for frag in SENSITIVE_KEY_FRAGMENTS):
                cleaned[str(k)] = "[REDACTED]"
            else:
                cleaned[str(k)] = sanitize_log_value(v)
        return cleaned
    if isinstance(val, (list, tuple)):
        return [sanitize_log_value(item) for item in val]
    if isinstance(val, str):
        text = BEARER_RE.sub("Bearer [REDACTED]", val)
        text = JWT_RE.sub("[REDACTED_JWT]", text)
        text = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
        return text
    return val


class StructuredJSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": sanitize_log_value(record.getMessage()),
        }
        extra = getattr(record, "structured_fields", None)
        if isinstance(extra, dict):
            payload.update(sanitize_log_value(extra))
        return json.dumps(payload, separators=(",", ":"), default=str)


def get_json_logger(name: str = "omnispace") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(StructuredJSONFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def log_event(
    logger: logging.Logger,
    event: str,
    *,
    level: int = logging.INFO,
    request_id: Optional[str] = None,
    tenant_id: Optional[str] = None,
    route: Optional[str] = None,
    method: Optional[str] = None,
    status_code: Optional[int] = None,
    latency_ms: Optional[float] = None,
    **fields: Any,
) -> Dict[str, Any]:
    record_fields: Dict[str, Any] = {}
    if request_id is not None:
        record_fields["request_id"] = request_id
    if tenant_id is not None:
        record_fields["tenant_id"] = tenant_id
    if route is not None:
        record_fields["route"] = route
    if method is not None:
        record_fields["method"] = method
    if status_code is not None:
        record_fields["status_code"] = status_code
    if latency_ms is not None:
        record_fields["latency_ms"] = round(float(latency_ms), 2)
    record_fields.update(fields)
    sanitized = sanitize_log_value(record_fields)
    logger.log(level, event, extra={"structured_fields": sanitized})
    return {"event": sanitize_log_value(event), **sanitized}
