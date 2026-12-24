"""
OmniSpace Hardened Ed25519 Offline License Verifier (Step 1).

- Pins the verification public key inside the container image (`deploy/keys/omnispace_license_pub.pem`).
- Supports `cryptography` Ed25519 when installed, plus a pure-Python RFC 8032 Ed25519 verifier
  so air-gapped & zero-extra-dependency environments verify real Ed25519 signatures identically.
- Logs every validation failure as structured JSON.
- Implements bounded clock-skew tolerance and a bounded grace period so transient clock hiccups
  or short expiry windows never lock out an active campus mid-day.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional

from backend.logging_utils import get_json_logger, log_event

_Ed25519PublicKey: Any = None
try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey as _CryptoEd25519PublicKey,
    )

    _Ed25519PublicKey = _CryptoEd25519PublicKey
except ImportError:
    _Ed25519PublicKey = None


# ---------------------------------------------------------------------------
# Pure-Python RFC 8032 Ed25519 Verification (Zero External Dependencies)
# ---------------------------------------------------------------------------
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * _inv(_D * y * y + 1) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BY = 4 * _inv(5) % _P
_BX = _xrecover(_BY)
_B = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)


def _ed_add(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * _D * t1 * t2) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _ed_scalarmult(p: tuple[int, int, int, int], e: int) -> tuple[int, int, int, int]:
    q = (0, 1, 1, 0)
    while e > 0:
        if e & 1:
            q = _ed_add(q, p)
        p = _ed_add(p, p)
        e >>= 1
    return q


def _ed_encodepoint(p: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = p
    zi = _inv(z)
    x = (x * zi) % _P
    y = (y * zi) % _P
    bits = y | ((x & 1) << 255)
    return bits.to_bytes(32, "little")


def _ed_decodepoint(s: bytes) -> Optional[tuple[int, int, int, int]]:
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little") & ((1 << 255) - 1)
    if y >= _P:
        return None
    sign = (s[31] >> 7) & 1
    x = _xrecover(y)
    if (x * x * (_D * y * y + 1) - (y * y - 1)) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return (x, y, 1, (x * y) % _P)


def ed25519_public_from_seed(seed32: bytes) -> bytes:
    """Derive 32-byte Ed25519 public key from 32-byte private seed (used by tests & keygen)."""
    h = hashlib.sha512(seed32).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _ed_encodepoint(_ed_scalarmult(_B, a))


def ed25519_sign(message: bytes, seed32: bytes) -> bytes:
    """Sign a message using RFC 8032 Ed25519 (pure Python, deterministic)."""
    h = hashlib.sha512(seed32).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    prefix = h[32:]
    pk = _ed_encodepoint(_ed_scalarmult(_B, a))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_pt = _ed_encodepoint(_ed_scalarmult(_B, r))
    k = int.from_bytes(hashlib.sha512(r_pt + pk + message).digest(), "little") % _L
    s = (r + k * a) % _L
    return r_pt + s.to_bytes(32, "little")


def ed25519_verify(message: bytes, signature: bytes, public_key_bytes: bytes) -> bool:
    """Verify an RFC 8032 Ed25519 signature."""
    if len(signature) != 64 or len(public_key_bytes) != 32:
        return False
    if _Ed25519PublicKey is not None:
        try:
            _Ed25519PublicKey.from_public_bytes(public_key_bytes).verify(signature, message)
            return True
        except Exception:
            return False
    r_bytes = signature[:32]
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    a_pt = _ed_decodepoint(public_key_bytes)
    r_pt = _ed_decodepoint(r_bytes)
    if a_pt is None or r_pt is None:
        return False
    k = int.from_bytes(hashlib.sha512(r_bytes + public_key_bytes + message).digest(), "little") % _L
    lhs = _ed_scalarmult(_B, s)
    rhs = _ed_add(r_pt, _ed_scalarmult(a_pt, k))
    return _ed_encodepoint(lhs) == _ed_encodepoint(rhs)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _parse_public_key_bytes(raw: str) -> Optional[bytes]:
    text = (raw or "").strip()
    if not text:
        return None
    if "BEGIN PUBLIC KEY" in text:
        body = "".join(line.strip() for line in text.splitlines() if not line.startswith("-----"))
        der = base64.b64decode(body)
        # RFC 8410 SubjectPublicKeyInfo for Ed25519 ends with the 32-byte raw key
        if len(der) >= 32:
            return der[-32:]
        return None
    try:
        raw_bytes = bytes.fromhex(text)
        if len(raw_bytes) == 32:
            return raw_bytes
    except ValueError:
        pass
    try:
        raw_bytes = _b64url_decode(text)
        if len(raw_bytes) == 32:
            return raw_bytes
    except (ValueError, TypeError):
        return None
    return None


def sign_license_envelope(claims: Dict[str, Any], private_seed32: bytes) -> str:
    """Create a signed Ed25519 license token: `<b64url(payload_json)>.<b64url(sig64)>`."""
    payload_bytes = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = ed25519_sign(payload_b64.encode("ascii"), private_seed32)
    return f"{payload_b64}.{_b64url_encode(sig)}"


class Ed25519LicenseVerifier:
    """
    Verifies hardware-bound / offline Ed25519 licenses with:
    - Pinned public key from container image or env
    - Structured JSON logging on every validation failure
    - Bounded clock-skew tolerance and bounded grace period
    """

    def __init__(
        self,
        *,
        public_key_path: Optional[str] = None,
        public_key_hex: Optional[str] = None,
        clock_skew_seconds: int = 300,
        grace_hours: int = 72,
    ) -> None:
        self.logger = get_json_logger("omnispace.licensing")
        self.public_key_path = Path(public_key_path) if public_key_path else None
        self.public_key_hex = (public_key_hex or "").strip()
        self.clock_skew_seconds = max(0, int(clock_skew_seconds))
        self.grace_seconds = max(0, int(grace_hours) * 3600)
        self.public_key_bytes = self._load_pinned_public_key()
        self.last_validation: Dict[str, Any] = {
            "status": "unverified",
            "key_pinned": self.public_key_bytes is not None,
        }

    def _load_pinned_public_key(self) -> Optional[bytes]:
        if self.public_key_hex:
            parsed = _parse_public_key_bytes(self.public_key_hex)
            if parsed:
                return parsed
        if self.public_key_path and self.public_key_path.exists():
            return _parse_public_key_bytes(self.public_key_path.read_text(encoding="utf-8"))
        return None

    def _fail(self, reason: str, **details: Any) -> Dict[str, Any]:
        log_event(
            self.logger,
            "license_validation_failed",
            level=logging.WARNING,
            reason=reason,
            **details,
        )
        res = {"valid": False, "in_grace_period": False, "status": "invalid", "reason": reason}
        self.last_validation = res
        return res

    def verify(self, license_token: str, now_ts: Optional[int] = None) -> Dict[str, Any]:
        now = int(now_ts if now_ts is not None else time.time())
        if not self.public_key_bytes:
            return self._fail("pinned_public_key_missing")
        token = (license_token or "").strip()
        if not token or "." not in token:
            return self._fail("malformed_license_token")

        parts = token.split(".")
        if len(parts) != 2:
            return self._fail("malformed_license_segments")

        payload_b64, sig_b64 = parts
        try:
            sig = _b64url_decode(sig_b64)
            claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except Exception as exc:
            return self._fail("license_decode_error", error=str(exc))

        if not ed25519_verify(payload_b64.encode("ascii"), sig, self.public_key_bytes):
            return self._fail("invalid_ed25519_signature", tenant_id=claims.get("tenant_id"))

        nbf = int(claims.get("nbf", 0))
        if nbf and now + self.clock_skew_seconds < nbf:
            return self._fail("license_not_yet_valid", nbf=nbf, now=now)

        exp = int(claims.get("exp", 0))
        if exp and now > exp + self.clock_skew_seconds:
            overdue = now - exp
            if overdue <= self.grace_seconds:
                log_event(
                    self.logger,
                    "license_grace_period_active",
                    level=logging.WARNING,
                    tenant_id=claims.get("tenant_id"),
                    overdue_seconds=overdue,
                    grace_remaining_seconds=self.grace_seconds - overdue,
                )
                res = {
                    "valid": True,
                    "in_grace_period": True,
                    "status": "grace_period",
                    "grace_remaining_seconds": self.grace_seconds - overdue,
                    "claims": claims,
                }
                self.last_validation = res
                return res
            return self._fail("license_expired_past_grace", exp=exp, now=now, overdue_seconds=overdue)

        res = {
            "valid": True,
            "in_grace_period": False,
            "status": "valid",
            "claims": claims,
        }
        self.last_validation = res
        return res

    def status(self) -> Dict[str, Any]:
        return {
            "key_pinned": self.public_key_bytes is not None,
            "clock_skew_seconds": self.clock_skew_seconds,
            "grace_hours": self.grace_seconds // 3600,
            "last_validation_status": self.last_validation.get("status", "unverified"),
        }
