"""
OmniSpace 3-Tier Alexa-Style Voice Recognition & Hands-Free Assistant Engine.

Supports all 3 OmniSpace Deployment Tiers with zero extra pip dependencies:
- Tier 1 (SAAS — Managed SaaS):
    Browser Web Speech API (SpeechRecognition + SpeechSynthesis) + optional
    Gemini Cloud Multimodal Audio STT (via GEMINI_API_KEY) + Zero-PII scrubbing.
- Tier 2 (BYOC — Trusted Bring-Your-Own-Cloud):
    Private VPC STT/TTS endpoints (OpenAI-compatible / AWS Transcribe / Azure
    Speech / Vertex Speech VPC proxies) with SSRF guard + browser fallback.
- Tier 3 (ON_PREM — 100% On-Premise Air-Gapped LAN):
    Local self-hosted Whisper (faster-whisper-server / whisper.cpp via
    LOCAL_STT_URL) + local Piper TTS (via LOCAL_TTS_URL) + offline browser
    fallback. Strictly blocks external cloud internet URLs in ON_PREM mode.
"""

from __future__ import annotations

import base64
import copy
import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    iso_now,
)
from backend.engines import (
    AICopilotAgent,
    AssetAndWorkOrderEngine,
    CopilotDisabledError,
    PriorityPreemptionScheduler,
    RBACEnforcer,
    SafeguardedBMSController,
    SanitizedETLWorker,
    TelemetryAndGhostRoomEngine,
)


SUPPORTED_TIERS = ("SAAS", "BYOC", "ON_PREM")
DEFAULT_WAKE_WORD = "hey omnispace"
DEFAULT_WAKE_ALIASES = (
    "hey omnispace",
    "hey omni space",
    "hey omni-space",
    "hey omny space",
    "hey omnie space",
    "hey only space",
    "hey how many space",
    "hey how many spaces",
    "hey on my space",
    "hey on the space",
    "hey all my space",
    "hey army space",
    "hey harmony space",
    "hey homey space",
    "hey hominy space",
    "hey mini space",
    "ok omnispace",
    "ok omni space",
    "ok only space",
    "okay omnispace",
    "okay omni space",
    "okay only space",
    "omnispace",
    "omni space",
    "omni-space",
)

_LEADING_FILLER = r"(?:(?:uh|um|oh|so|and|the|a|well|please)[\s,]+){0,2}"
_DEFAULT_WAKE_REGEX = re.compile(
    rf"^\s*{_LEADING_FILLER}(?:(?:hey|ok|okay|hi|a)[\s,]+(?:"
    r"omni[\s-]?spaces?|omny\s+spaces?|omnie\s+spaces?|only\s+spaces?|"
    r"how\s+many\s+spaces?|on\s+(?:my|the|a)\s+spaces?|all\s+my\s+spaces?|"
    r"army\s+spaces?|harmony\s+spaces?|homey\s+spaces?|hominy\s+spaces?|"
    r"amni\s+spaces?|a\s+mini\s+spaces?|mini\s+spaces?|any\s+spaces?|"
    r"honest\s+spaces?|emily\s+spaces?|own\s+spaces?|home\s+spaces?|"
    r"i['’]?m\s+(?:in|a)\s+spaces?|am\s+i\s+spaces?|omnis?\s+spaces?|omni"
    r")|omni[\s-]?spaces?)[\s,.:;!?-]*",
    re.IGNORECASE,
)

_CARD_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_PAN_CI_RE = re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")
_PHONE_INDIA_SPACED_RE = re.compile(r"(?:\+91[\s.-]?)?\b[6-9]\d{4}[\s.-]?\d{5}\b")
_PHONE_INTL_10_RE = re.compile(r"\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")

VOICE_CONFIG_ADMIN_ROLES = frozenset({
    "MASTER_OWNER",
    "MASTER_ADMIN",
    "CENTRAL_ADMIN",
    "FACILITY_MANAGER",
    "PLATFORM_ADMIN",
    "ON_PREM_ADMIN",
})

METADATA_BLOCKED_HOSTS = frozenset({
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "::1",
    "metadata.google.internal",
    "169.254.169.254",
})


def scrub_transcript_pii(text: str) -> Tuple[str, int]:
    """Strip emails, cards, Aadhaar, phone numbers (Indian/spaced/10-digit), and PANs from transcripts (Zero-PII)."""
    cleaned = str(text or "")
    redactions = 0
    for pattern, token in (
        (SanitizedETLWorker.EMAIL_RE, "[REDACTED_EMAIL]"),
        (_CARD_RE, "[REDACTED_CARD]"),
        (SanitizedETLWorker.AADHAAR_RE, "[REDACTED_AADHAAR]"),
        (SanitizedETLWorker.PHONE_RE, "[REDACTED_PHONE]"),
        (_PHONE_INDIA_SPACED_RE, "[REDACTED_PHONE]"),
        (_PHONE_INTL_10_RE, "[REDACTED_PHONE]"),
        (_PAN_CI_RE, "[REDACTED_PAN]"),
    ):
        cleaned, count = pattern.subn(token, cleaned)
        redactions += count
    return cleaned.strip(), redactions


def strip_wake_word(transcript: str, wake_word: str = DEFAULT_WAKE_WORD) -> Tuple[bool, Optional[str], str]:
    """Detect and strip an Alexa-style wake phrase from the start (or after brief leading filler) of a transcript."""
    raw = str(transcript or "").strip()
    if not raw:
        return False, None, ""
    # Unfuse fast-speech STT merges like 'hey omni spacetractions' -> 'hey omni space directions'
    raw = re.sub(r"\b(omni[\s-]?)?space[\s-]?tractions?\b", lambda m: f"{m.group(1) or ''}space directions", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\b(omni[\s-]?)?space[\s-]?directions?\b", lambda m: f"{m.group(1) or ''}space directions", raw, flags=re.IGNORECASE)

    candidates = [wake_word.strip().lower()] if wake_word and wake_word.strip() else []
    for alias in DEFAULT_WAKE_ALIASES:
        if alias not in candidates:
            candidates.append(alias)
    # Match longest phrases first so "hey omnispace" wins over "omnispace"
    candidates.sort(key=len, reverse=True)

    lowered = raw.lower()
    for phrase in candidates:
        flexible = r"[\s,]+".join(re.escape(part) for part in phrase.split())
        pattern = re.compile(rf"^\s*{_LEADING_FILLER}{flexible}[\s,.:;!?-]*", re.IGNORECASE)
        m = pattern.match(raw)
        if m:
            remainder = raw[m.end():].strip()
            return True, phrase, remainder
        if lowered == phrase:
            return True, phrase, ""

    m_rx = _DEFAULT_WAKE_REGEX.match(raw)
    if m_rx:
        matched = re.sub(r"[\s,.:;!?-]+$", "", m_rx.group(0)).strip().lower()
        remainder = raw[m_rx.end():].strip()
        return True, matched, remainder
    return False, None, raw


def _format_spoken_text(text: str) -> str:
    """Make an assistant response crisp and natural for spoken TTS playback."""
    s = str(text or "").strip()
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"\s*->\s*", ". ", s)
    # Expand distance & duration abbreviations so TTS never reads "~28m" as "28 minutes"
    s = re.sub(
        r"~\s*(\d+(?:\.\d+)?)\s*m\b",
        lambda m: f"about {m.group(1)} {'metre' if m.group(1) == '1' else 'metres'}",
        s,
    )
    s = re.sub(
        r"(?<![a-zA-Z])(\d+(?:\.\d+)?)\s*m\b",
        lambda m: f"{m.group(1)} {'metre' if m.group(1) == '1' else 'metres'}",
        s,
    )
    s = re.sub(
        r"\b(\d+)\s*min\s+walk\b",
        lambda m: f"{m.group(1)} minute walk",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\b(\d+)\s*mins?\b",
        lambda m: f"{m.group(1)} {'minute' if m.group(1) == '1' else 'minutes'}",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"~\s*(\d+(?:\.\d+)?)", r"about \1", s)
    s = re.sub(r"[`*_#<>|]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > 420:
        s = s[:417].rsplit(" ", 1)[0] + "..."
    return s


def _assert_byoc_voice_url(url: str) -> None:
    """SSRF guard for Tier 2 BYOC VPC voice endpoints (blocks loopback & cloud metadata)."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("BYOC voice endpoint URL must use http or https with a valid hostname.")
    host = parsed.hostname.lower()
    if host in METADATA_BLOCKED_HOSTS:
        raise PermissionDeniedError(
            f"BYOC SSRF guard blocked disallowed loopback/metadata host '{host}'."
        )
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise PermissionDeniedError(
                f"BYOC SSRF guard blocked disallowed IP '{host}'."
            )
    except ValueError:
        pass


def _assert_onprem_local_url(url: str) -> None:
    """Strict Air-Gap guard for Tier 3 ON_PREM voice endpoints (LAN / localhost / Docker only)."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("On-Premise voice endpoint URL must use http or https with a valid hostname.")
    host = parsed.hostname.lower()

    if host in ("localhost", "127.0.0.1", "::1"):
        return
    # Single-label Docker / internal service names (e.g. whisper-local, piper-tts, ollama)
    if "." not in host and re.fullmatch(r"[a-z0-9][a-z0-9_-]*", host):
        return
    if host.endswith((".local", ".lan", ".internal", ".corp", ".home")):
        return

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback:
            return
    except ValueError:
        pass

    raise PermissionDeniedError(
        f"Air-gap policy blocked external cloud voice URL '{host}' in Tier 3 ON_PREM mode. "
        "Use a local LAN IP, localhost, .local domain, or Docker service name (e.g. http://whisper-local:8000)."
    )


def _encode_multipart_audio(
    audio_bytes: bytes,
    filename: str,
    mime_type: str,
    model: str,
    language: str,
) -> Tuple[bytes, str]:
    """Build a standard RFC 7578 multipart/form-data payload using stdlib only."""
    boundary = f"----OmniSpaceVoice{uuid.uuid4().hex[:12]}"
    crlf = b"\r\n"
    parts: List[bytes] = []

    def _add_field(name: str, value: str) -> None:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )

    _add_field("model", model)
    if language:
        _add_field("language", language.split("-")[0])
    _add_field("response_format", "json")

    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8")
        + audio_bytes
        + crlf
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class VoiceRecognitionEngine:
    """
    Alexa-like 3-Tier Voice Recognition, Wake-Word, Intent Router, and
    Tier-Aware STT/TTS Adapter Engine.
    """

    def __init__(
        self,
        store: OmniSpaceStore,
        rbac: RBACEnforcer,
        copilot: AICopilotAgent,
        scheduler: PriorityPreemptionScheduler,
        telemetry: TelemetryAndGhostRoomEngine,
        assets_wo: AssetAndWorkOrderEngine,
        bms: SafeguardedBMSController,
    ) -> None:
        self.store = store
        self.rbac = rbac
        self.copilot = copilot
        self.scheduler = scheduler
        self.telemetry = telemetry
        self.assets_wo = assets_wo
        self.bms = bms

    # ------------------------------------------------------------------
    # Tier-Aware Adapter Descriptions & Configuration
    # ------------------------------------------------------------------
    @staticmethod
    def describe_tier_voice_adapter(tier: str) -> Dict[str, Any]:
        t = (tier or "BYOC").upper()
        gemini_ready = bool(os.getenv("GEMINI_API_KEY", "").strip())
        local_stt = os.getenv("LOCAL_STT_URL", "").strip()
        local_tts = os.getenv("LOCAL_TTS_URL", "").strip()
        byoc_stt = os.getenv("BYOC_VOICE_STT_URL", "").strip()
        byoc_tts = os.getenv("BYOC_VOICE_TTS_URL", "").strip()

        if t == "SAAS":
            return {
                "tier": "SAAS",
                "tier_label": "Tier 1: Managed SaaS",
                "stt_adapter": (
                    "Browser Web Speech API + Optional Gemini Cloud Audio STT"
                    if gemini_ready
                    else "Browser Web Speech API (Zero-Cost Cloud-Ready)"
                ),
                "tts_adapter": "Browser Neural SpeechSynthesis (Zero-Latency)",
                "wake_word_engine": "Continuous Browser Wake-Word Listener ('Hey OmniSpace')",
                "privacy_boundary": "Zero-PII transcript scrubbing before logging or Cloud AI calls",
                "external_cloud_allowed": True,
                "server_stt_configured": gemini_ready,
                "server_tts_configured": False,
            }
        if t == "BYOC":
            return {
                "tier": "BYOC",
                "tier_label": "Tier 2: Trusted BYOC (Private VPC)",
                "stt_adapter": (
                    f"Private VPC STT Endpoint ({byoc_stt})"
                    if byoc_stt
                    else "Client Private VPC STT (AWS Transcribe / Azure Speech / Vertex / Whisper VPC) + Browser Fallback"
                ),
                "tts_adapter": (
                    f"Private VPC TTS Endpoint ({byoc_tts})"
                    if byoc_tts
                    else "Client Private VPC TTS (Polly / Azure Neural / OpenAI-Compat) + Browser Fallback"
                ),
                "wake_word_engine": "Continuous Wake-Word Listener + Private VPC Audio Relay",
                "privacy_boundary": "Data stays inside client VPC; SSRF guard blocks loopback/metadata",
                "external_cloud_allowed": True,
                "server_stt_configured": bool(byoc_stt),
                "server_tts_configured": bool(byoc_tts),
            }
        return {
            "tier": "ON_PREM",
            "tier_label": "Tier 3: 100% On-Premise (Air-Gapped LAN)",
            "stt_adapter": (
                f"Local Air-Gapped Whisper LAN ({local_stt})"
                if local_stt
                else "Local Self-Hosted Whisper (faster-whisper / whisper.cpp on LAN) + Offline Fallback"
            ),
            "tts_adapter": (
                f"Local Air-Gapped Piper TTS LAN ({local_tts})"
                if local_tts
                else "Local Self-Hosted Piper TTS (Air-Gapped LAN) + Offline Browser Fallback"
            ),
            "wake_word_engine": "100% Air-Gapped Local Wake-Word & LAN Audio Capture",
            "privacy_boundary": "Strict Air-Gap: 0 external cloud calls; public internet URLs blocked",
            "external_cloud_allowed": False,
            "server_stt_configured": bool(local_stt),
            "server_tts_configured": bool(local_tts),
        }

    def _default_config(self, tenant_id: str) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        tier = org.get("deployment_tier", "BYOC").upper()
        if tier == "SAAS":
            stt_provider = "GEMINI_AUDIO" if os.getenv("GEMINI_API_KEY", "").strip() else "BROWSER_WEB_SPEECH"
            tts_provider = "BROWSER_SPEECH_SYNTHESIS"
            stt_url = ""
            tts_url = ""
            stt_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        elif tier == "BYOC":
            byoc_stt = os.getenv("BYOC_VOICE_STT_URL", "").strip()
            byoc_tts = os.getenv("BYOC_VOICE_TTS_URL", "").strip()
            stt_provider = "VPC_OPENAI_COMPAT" if byoc_stt else "BROWSER_WEB_SPEECH"
            tts_provider = "VPC_OPENAI_COMPAT" if byoc_tts else "BROWSER_SPEECH_SYNTHESIS"
            stt_url = byoc_stt
            tts_url = byoc_tts
            stt_model = os.getenv("BYOC_VOICE_STT_MODEL", "whisper-1").strip() or "whisper-1"
        else:
            local_stt = os.getenv("LOCAL_STT_URL", "").strip()
            local_tts = os.getenv("LOCAL_TTS_URL", "").strip()
            stt_provider = "LOCAL_WHISPER" if local_stt else "BROWSER_OFFLINE"
            tts_provider = "LOCAL_PIPER" if local_tts else "BROWSER_OFFLINE"
            stt_url = local_stt
            tts_url = local_tts
            stt_model = os.getenv("LOCAL_STT_MODEL", "Systran/faster-whisper-small").strip() or "Systran/faster-whisper-small"

        return {
            "tenant_id": tenant_id,
            "enabled": True,
            "deployment_tier": tier,
            "wake_word": DEFAULT_WAKE_WORD,
            "continuous_listening_default": False,
            "language": "en-US",
            "speak_responses": True,
            "chimes_enabled": True,
            "speech_rate": 1.05,
            "stt_provider": stt_provider,
            "tts_provider": tts_provider,
            "stt_endpoint_url": stt_url,
            "tts_endpoint_url": tts_url,
            "stt_model": stt_model,
            "tts_voice": "alloy",
            "api_bearer_token": "",
            "zero_pii_scrubbing": True,
            "updated_at": iso_now(),
        }

    def get_config(self, tenant_id: str, mask_secrets: bool = True) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        active_tier = org.get("deployment_tier", "BYOC").upper()
        stored = self.store.voice_configs.get(tenant_id)
        cfg = copy.deepcopy(stored) if stored else self._default_config(tenant_id)
        # Always reflect current org deployment_tier dynamically
        cfg["deployment_tier"] = active_tier
        cfg["tier_adapter"] = self.describe_tier_voice_adapter(active_tier)
        if mask_secrets and cfg.get("api_bearer_token"):
            cfg["api_bearer_token"] = "***configured***"
        return cfg

    def update_config(self, tenant_id: str, role: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        if role not in VOICE_CONFIG_ADMIN_ROLES:
            raise PermissionDeniedError(f"Role '{role}' cannot modify voice assistant configuration.")

        active_tier = org.get("deployment_tier", "BYOC").upper()
        cfg = copy.deepcopy(self.store.voice_configs.get(tenant_id) or self._default_config(tenant_id))
        cfg["deployment_tier"] = active_tier

        if "enabled" in updates and updates["enabled"] is not None:
            cfg["enabled"] = bool(updates["enabled"])
        if "wake_word" in updates and updates["wake_word"] is not None:
            ww = str(updates["wake_word"]).strip().lower()
            if len(ww) < 3 or len(ww) > 40:
                raise ValueError("Wake word must be between 3 and 40 characters.")
            cfg["wake_word"] = ww
        if "continuous_listening_default" in updates and updates["continuous_listening_default"] is not None:
            cfg["continuous_listening_default"] = bool(updates["continuous_listening_default"])
        if "language" in updates and updates["language"] is not None:
            cfg["language"] = str(updates["language"]).strip()[:16] or "en-US"
        if "speak_responses" in updates and updates["speak_responses"] is not None:
            cfg["speak_responses"] = bool(updates["speak_responses"])
        if "chimes_enabled" in updates and updates["chimes_enabled"] is not None:
            cfg["chimes_enabled"] = bool(updates["chimes_enabled"])
        if "speech_rate" in updates and updates["speech_rate"] is not None:
            rate = float(updates["speech_rate"])
            cfg["speech_rate"] = max(0.6, min(1.8, round(rate, 2)))

        if "stt_provider" in updates and updates["stt_provider"] is not None:
            prov = str(updates["stt_provider"]).strip().upper()
            if active_tier == "ON_PREM" and prov in ("GEMINI_AUDIO", "CLOUD_OPENAI"):
                raise PermissionDeniedError(
                    f"Air-gap policy blocked cloud STT provider '{prov}' in Tier 3 ON_PREM mode."
                )
            cfg["stt_provider"] = prov
        if "tts_provider" in updates and updates["tts_provider"] is not None:
            tprov = str(updates["tts_provider"]).strip().upper()
            if active_tier == "ON_PREM" and tprov in ("CLOUD_OPENAI", "ELEVENLABS"):
                raise PermissionDeniedError(
                    f"Air-gap policy blocked cloud TTS provider '{tprov}' in Tier 3 ON_PREM mode."
                )
            cfg["tts_provider"] = tprov

        for url_field in ("stt_endpoint_url", "tts_endpoint_url"):
            if url_field in updates and updates[url_field] is not None:
                url_val = str(updates[url_field]).strip()
                if url_val:
                    if active_tier == "ON_PREM":
                        _assert_onprem_local_url(url_val)
                    elif active_tier == "BYOC":
                        _assert_byoc_voice_url(url_val)
                    else:
                        _assert_byoc_voice_url(url_val)
                cfg[url_field] = url_val

        if "stt_model" in updates and updates["stt_model"] is not None:
            cfg["stt_model"] = str(updates["stt_model"]).strip()[:120]
        if "tts_voice" in updates and updates["tts_voice"] is not None:
            cfg["tts_voice"] = str(updates["tts_voice"]).strip()[:64]
        if updates.get("api_bearer_token") and updates["api_bearer_token"] != "***configured***":
            cfg["api_bearer_token"] = str(updates["api_bearer_token"]).strip()

        cfg["updated_at"] = iso_now()
        self.store.voice_configs[tenant_id] = cfg
        self.store.emit_event(tenant_id, "VOICE_CONFIG_UPDATED", {
            "tier": active_tier,
            "wake_word": cfg["wake_word"],
            "stt_provider": cfg["stt_provider"],
            "tts_provider": cfg["tts_provider"],
        })
        return self.get_config(tenant_id, mask_secrets=True)

    # ------------------------------------------------------------------
    # Alexa-Style Voice Command Router (RBAC + Zero-PII + All 3 Tiers)
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_spoken_room_codes(text_lower: str) -> str:
        """Normalize STT room-code artifacts (e.g. 's.h. 203' -> 'sh 203', 's h two oh one' -> 'sh 201', 'two hundred four' -> '204')."""
        s = text_lower
        # Collapse dotted single-letter room prefixes (e.g. 's.h. 203' -> 'sh 203', 'no. 204' -> 'no 204')
        s = re.sub(r"\b([a-z])\s*\.\s*([a-z])\s*\.?(?=\s|\d|-|$)", r"\1\2", s)
        s = re.sub(r"\bno\.\s*(\d)", r"no \1", s)
        # Collapse spaced single-letter room prefixes spoken by STT
        s = re.sub(r"\b(?:l|el|ell)\s+h\b", "lh", s)
        s = re.sub(r"\b(?:s|es)\s+h\b", "sh", s)
        s = re.sub(r"\bw\s+h\b", "wh", s)
        s = re.sub(r"\bc\s+r\b", "cr", s)
        s = re.sub(r"\bl\s+a\s+b\b", "lab", s)
        # Convert spoken hundreds like "two hundred [and] four" -> "204", "one hundred eleven" -> "111"
        hundreds_ones = {
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9,
        }
        teens_words = {
            "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
            "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
        }
        tens_words = {
            "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
            "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
        }
        h_alt = "|".join(hundreds_ones.keys())
        teens_alt = "|".join(teens_words.keys())
        tens_alt = "|".join(tens_words.keys())

        def _replace_hundred(m: re.Match) -> str:
            base = hundreds_ones[m.group(1)] * 100
            if m.group(2):
                base += teens_words[m.group(2)]
            elif m.group(3):
                base += tens_words[m.group(3)] + (hundreds_ones[m.group(4)] if m.group(4) else 0)
            elif m.group(5):
                base += hundreds_ones[m.group(5)]
            return str(base)

        s = re.sub(
            rf"\b({h_alt})\s+hundred(?:(?:\s+and)?\s+(?:({teens_alt})|({tens_alt})(?:[\s-]+({h_alt}))?|({h_alt})))?\b",
            _replace_hundred,
            s,
        )
        # Convert spoken 3-digit triples like "two zero four" / "two oh one" -> "204" / "201"
        digit_words = {
            "zero": "0", "oh": "0", "o": "0",
            "one": "1", "won": "1",
            "two": "2", "to": "2", "too": "2",
            "three": "3", "four": "4", "for": "4",
            "five": "5", "six": "6", "seven": "7",
            "eight": "8", "nine": "9",
        }
        dw_alt = "|".join(digit_words.keys())
        s = re.sub(
            rf"\b({dw_alt})\s+({dw_alt})\s+({dw_alt})\b",
            lambda m: digit_words[m.group(1)] + digit_words[m.group(2)] + digit_words[m.group(3)],
            s,
        )
        # Collapse spaced 3-digit room numbers after a prefix or preposition (e.g. "lh 2 0 4" or "to 2 0 4" -> "204")
        s = re.sub(
            r"\b(lh|sh|lab|wet|srv|wh|cr|ap|room|hall|to|for|at|number|no)\s+([1-9])\s+(\d)\s+(\d)\b",
            r"\1 \2\3\4",
            s,
        )
        return s

    @staticmethod
    def _has_ambiguous_room_numbers(normalized_lower: str) -> bool:
        """Return True when >1 room-like 2-4 digit number appears (catches compact codes like SH201 128 and 2-digit extras like SH-201 12)."""
        cleaned = re.sub(r"\b\d{1,2}:\d{2}\b", " ", normalized_lower)
        cleaned = re.sub(
            r"\b\d{1,4}\s*(?:minutes?|mins?|hours?|hrs?|seconds?|secs?|seats?|people|persons?|students?|capacity|am|pm|%|percent|degrees?|kwh|kw|metres?|meters?|ft|feet|floors?|floor)\b",
            " ",
            cleaned,
        )
        nums = [n for n in re.findall(r"\d+", cleaned) if 2 <= len(n) <= 4]
        return len(nums) > 1

    def _find_mentioned_space(self, tenant_id: str, text_lower: str, strict: bool = False) -> Optional[Dict[str, Any]]:
        spaces = self.store.get_enriched_spaces(tenant_id)
        normalized = self._normalize_spoken_room_codes(text_lower)
        # In strict mode (state-mutating commands), never guess when multiple room-like numbers appear
        # (e.g. "LH-204 and SH-201", "SH201 128", "SH-201 12", "LH-204 128", "128 204")
        if strict and self._has_ambiguous_room_numbers(normalized):
            return None

        # Collect all exact room code / full room name matches; reject ambiguity if >1 distinct room matches
        exact_matches: List[Dict[str, Any]] = []
        seen_ids = set()
        for sp in spaces:
            code = sp["code"].lower()
            matched = False
            for variant in (code, code.replace("-", " "), code.replace("-", "")):
                if re.search(rf"\b{re.escape(variant)}\b", normalized):
                    matched = True
                    break
            if not matched and re.search(rf"\b{re.escape(sp['name'].lower())}\b", normalized):
                matched = True
            if matched and sp["space_id"] not in seen_ids:
                seen_ids.add(sp["space_id"])
                exact_matches.append(sp)
        if len(exact_matches) == 1:
            return exact_matches[0]
        if len(exact_matches) > 1:
            return None

        # Union tenant prefixes with standard campus room prefixes so cross-tenant conflicts (e.g. LH-101 vs AP-101) never collide
        baseline_prefixes = {"lh", "sh", "lab", "wet", "srv", "wh", "cr", "ap", "sr", "mr", "rm", "tr", "aud", "lib"}
        known_prefixes = baseline_prefixes | {
            m.group(1).lower()
            for sp in spaces
            for m in [re.match(r"^([a-zA-Z]+)[-\s]*\d+", sp["code"])]
            if m
        }
        type_keywords = (
            ("lecture hall", "lh"),
            ("seminar hall", "sh"),
            ("wet lab", "wet"),
            ("server room", "srv"),
            ("classroom", "cr"),
            ("lab", "lab"),
        )
        strict_allowed_prev = {"", "room", "space", "number", "no", "to", "into", "at", "for", "in", "hall"}

        # In strict mode (state-mutating commands), never guess when multiple room-like numbers appear
        if strict and self._has_ambiguous_room_numbers(normalized):
            return None

        # Fallback: unique 3-digit room number ONLY when no conflicting room prefix/type was spoken
        # (e.g. "have age 204" -> LH-204 for read-only wayfinding, but "LH-201", "ZZ-204", "ZZ 204", or "lecture hall 201"
        #  will NEVER match; strict=True for state-mutating check-in also rejects garbled/numeric prefixes like "128 204")
        for m_num in re.finditer(r"(?<![a-z0-9])([a-z]{1,4}[-\s]*)?(\d{3})\b", normalized):
            raw_prefix_span = m_num.group(1) or ""
            has_hyphen = "-" in raw_prefix_span
            spoken_prefix = re.sub(r"[-\s]+$", "", raw_prefix_span).strip()
            num = m_num.group(2)
            matches = [sp for sp in spaces if re.search(rf"(?:^|[-\s]){re.escape(num)}$", sp["code"])]
            if len(matches) != 1:
                continue
            cand = matches[0]
            cand_prefix_m = re.match(r"^([a-zA-Z]+)", cand["code"])
            cand_prefix = cand_prefix_m.group(1).lower() if cand_prefix_m else ""
            # Reject if user spoke a different known prefix, an explicit hyphenated code (e.g. "zz-204"),
            # or a consonant-only/code-like 2-3 letter token (e.g. "zz 204", "xx 204")
            if spoken_prefix and spoken_prefix != cand_prefix:
                if spoken_prefix in known_prefixes or has_hyphen:
                    continue
                if 2 <= len(spoken_prefix) <= 3 and not re.search(r"[aeiou]", spoken_prefix):
                    continue
            # Reject if user spoke a conflicting room type phrase right before the number (e.g. "lecture hall [number] 201")
            before_num_raw = normalized[:m_num.start(2)].strip()
            before_num = re.sub(r"(?:\s+(?:room|number|no\.?|#))+$", "", before_num_raw).strip()
            conflict = False
            for phrase, expected_pref in type_keywords:
                if before_num.endswith(phrase) and expected_pref != cand_prefix:
                    conflict = True
                    break
            if conflict:
                continue
            # In strict mode (state-mutating check-in), reject stray/garbled words or numbers immediately before the room number
            if strict:
                prev_word_m = re.search(r"([a-z0-9]+)[\s-]*$", before_num_raw)
                prev_word = prev_word_m.group(1) if prev_word_m else ""
                if prev_word not in strict_allowed_prev:
                    continue
            return cand
        return None

    @staticmethod
    def _extract_named_target(ql: str, patterns: Tuple[str, ...]) -> Optional[str]:
        """Return any explicit room/destination phrase named by the user (excluding 'this room' / 'here')."""
        for pat in patterns:
            m = re.search(pat, ql)
            if m:
                cand = re.sub(r"[?.!,]+$", "", m.group(1)).strip()
                if cand and cand not in ("this room", "this space", "here", "current room", "the room", "room", "me"):
                    return cand
        return None

    _NON_ROOM_GENERIC_TARGETS = frozenset({
        "early", "now", "please", "it", "this", "here", "today", "projector", "ac",
        "hall", "space", "lab", "room", "all", "maintenance", "repair", "cleaning",
        "use", "class", "me", "my", "our", "them", "av", "a/v", "tech", "tech team",
        "av tech team", "a/v tech team", "maintenance team", "facilities", "facilities team",
        "it team", "support team", "staff", "team", "work", "work order", "ticket",
        "prep", "a/v prep", "av prep", "seminar", "seminar hall", "lecture hall",
        "thanks", "thank you", "ok", "okay", "got it", "appreciate it", "cheers",
    })
    _CONTEXT_ROOM_PHRASE_RE = re.compile(
        r"\b(?:this\s+room|this\s+space|selected\s+room|current\s+room|the\s+room|here)\b",
        re.IGNORECASE,
    )

    @classmethod
    def _clean_named_action_target(cls, raw_target: Optional[str]) -> Optional[str]:
        """Strip context phrases ('this room', 'here', etc.) and generic non-room filler so unknown room names are detected."""
        if not raw_target:
            return None
        s = str(raw_target).strip().lower()
        s = re.sub(
            r"\b(?:(?:or|and)\s+)?(?:this\s+room|this\s+space|selected\s+room|current\s+room|the\s+room|here|there|now|today|early|please|thank\s+you(?:\s+(?:so|very)\s+much)?|thanks(?:\s+a\s+lot)?|ok|okay|got\s+it|appreciate\s+it|cheers)\b",
            " ",
            s,
        )
        s = re.sub(r"\b\d+\s*(?:attendees|people|persons?|seats?|students?|minutes?|mins?|hours?|hrs?)\b", " ", s)
        s = re.sub(r"\b(?:(?:a/?v|av|maintenance|facilities|it|support|tech)\s+)+team\b", " ", s)
        s = re.sub(r"[?.!,;:]+", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        for _ in range(4):
            next_s = re.sub(r"^(?:the|a|an|in|at|for|to|of|or|and)\b\s*", "", s)
            next_s = re.sub(r"\s*\b(?:or|and|in|at|for|to|of)$", "", next_s).strip()
            if next_s == s:
                break
            s = next_s
        if not s or s in cls._NON_ROOM_GENERIC_TARGETS:
            return None
        return s

    @classmethod
    def _extract_mutating_destination(cls, ql: str, is_find_and_prep: bool = False) -> Optional[str]:
        """Extract the full destination expression across commas, periods, and choice clauses (e.g. 'this room. Or North Hall.')."""
        if is_find_and_prep:
            return cls._extract_named_target(
                ql,
                (
                    r"\bprep(?:are)?\s+(?:the\s+)?([^\n]{1,160})",
                    r"\b(?:work\s+orders?|tickets?|maintenance|a/?v\s*prep|assign(?:\s+(?:a|the))?(?:\s+(?:work\s+order|ticket|maintenance|a/?v\s*prep|prep))?)\s+(?:in|for|at|to)\s+(?:the\s+)?([^\n]{1,160})",
                ),
            )
        if re.search(r"\b(?:check[\s-]*in|check\s+into|checking\s+in|claim\s+room|claim\s+this|claim\s+[a-z0-9]|occupy)\b", ql):
            return cls._extract_named_target(
                ql,
                (
                    r"(?:check[\s-]*in(?:\s+(?:to|at|for|in))?|check\s+into|checking\s+in(?:\s+(?:to|at|for))?|claim(?:\s+room)?|occupy)\s+([^\n]{1,160})",
                    r"^([a-z]{1,4}[-\s]*\d{2,4}(?:\s*(?:[,;/.!?—]|\bor\b|\band\b)\s*[^\n]{1,80})?)",
                ),
            )
        return cls._extract_named_target(
            ql,
            (
                r"\b(?:release|prep(?:are)?)\s+(?:the\s+)?([^\n]{1,160})",
                r"\b(?:in|for|at|to)\s+(?:the\s+)?([^\n]{1,160})",
            ),
        )

    def _has_unresolved_room_choice(
        self,
        tenant_id: str,
        raw_dest: Optional[str],
        matched_space: Optional[Dict[str, Any]],
    ) -> bool:
        """Return True when a destination phrase mixes a valid room with an unresolved name or conflicting context clause."""
        if not raw_dest:
            return False
        norm_dest = self._normalize_spoken_room_codes(str(raw_dest).lower())
        norm_dest = re.sub(r"[.!?,;:\s]+$", "", norm_dest).strip()
        clauses = [
            c.strip()
            for c in re.split(
                r"(?:\s*[,;/.!?—]+\s*(?:or|and|vs\.?|versus)\b\s*|\s+\b(?:or|and|vs\.?|versus)\b\s+|\s*[,;/]\s*|\s*[.!?—]+\s+)",
                norm_dest,
            )
            if c and c.strip()
        ]
        if len(clauses) <= 1:
            return False
        has_matched_or_named = False
        has_context_clause = False
        for clause in clauses:
            sp = self._find_mentioned_space(tenant_id, clause, strict=True)
            if sp:
                has_matched_or_named = True
                if matched_space and sp["space_id"] != matched_space["space_id"]:
                    return True
                continue
            if self._CONTEXT_ROOM_PHRASE_RE.search(clause):
                has_context_clause = True
                if self._clean_named_action_target(clause):
                    return True
                continue
            if self._clean_named_action_target(clause):
                return True
        if has_matched_or_named and has_context_clause:
            return True
        return False

    def _detect_ui_navigation(self, ql: str) -> Optional[Dict[str, Any]]:
        # Direct 3D twin command even if leading verb was clipped or 'twin' was misheard by STT
        if (
            re.search(
                r"\b(?:3[\s-]?d|three\s+d|free\s+d)\s+(?:architectural\s+)?(?:twin|view|map|campus|model|train|screen|spin|win|town)\b",
                ql,
            )
            or re.search(r"\b(?:architectural|spatial|campus|treaty)\s+twin\b", ql)
            or re.fullmatch(r"(?:open\s+|show\s+|go\s+to\s+|view\s+|launch\s+)?(?:the\s+)?(?:3[\s-]?d|three\s+d|free\s+d)[.!?]*", ql.strip())
        ):
            return {"type": "switch_tab", "tab_id": "tab-spatial-stage5", "label": "3D Architectural Twin"}
        if not re.search(
            r"(?<![\w-])(?:open|go\s+to|show|switch\s+to|navigate\s+to\s+tab|take\s+me\s+to|launch|view|load)\s+",
            ql,
        ):
            return None
        mapping = [
            (("3d", "3-d", "3 d", "three d", "free d", "architectural", "spatial", "stage 5"), "tab-spatial-stage5", "3D Architectural Twin"),
            (("building view", "campus map", "wayfinding"), "tab-wayfinding", "Building View & Wayfinding"),
            (("floor plan", "live twin", "dashboard", "home"), "tab-command", "Live Floor Plan Twin"),
            (("scheduler", "timetable", "calendar", "grid builder"), "tab-scheduler", "Scheduler & ETL"),
            (("telemetry", "qr", "kiosk", "ghost"), "tab-telemetry", "Telemetry & Ghost Rooms"),
            (("asset", "work order", "maintenance", "ticket"), "tab-assets", "Assets & Work Orders"),
            (("copilot", "co-pilot", "bms", "energy", "voice settings", "triage"), "tab-ai", "AI Co-Pilot & Voice"),
            (("compliance", "pilot", "migration", "audit", "license"), "tab-devops", "Compliance & Pilot"),
            (("governance", "rbac", "roles", "master owner", "admin panel"), "tab-governance", "Governance & RBAC"),
            (("vault", "cmek", "cloud storage", "org profile"), "tab-org-vault", "Org Vault & Cloud"),
            (("vertical", "gatepass", "esg", "sla", "ops"), "tab-vertical-ops", "Vertical & Ops"),
        ]
        for keywords, tab_id, label in mapping:
            if any(k in ql for k in keywords):
                return {"type": "switch_tab", "tab_id": tab_id, "label": label}
        return None

    _NEGATION_RE = re.compile(
        r"(?:\b(?:do\s+not|don['’‘ʼ`′]?t|dont|did\s+not|didn['’‘ʼ`′]?t|will\s+not|won['’‘ʼ`′]?t|would\s+not|wouldn['’‘ʼ`′]?t|wouldnt|should\s+not|shouldn['’‘ʼ`′]?t|shouldnt|could\s+not|couldn['’‘ʼ`′]?t|couldnt|must\s+not|mustn['’‘ʼ`′]?t|mustnt|cannot|can['’‘ʼ`′]?t|cant|never\s*mind|never|stop|cancel|abort|undo|forget|scratch|disregard|hold\s+(?:on|off)|belay|skip(?:\s+that)?|avoid|wait|nope|nah)\b|\bnot\b(?!\s+(?:working|functioning|responding|turning|booting|cooling|heating|connecting|displaying|showing|available|occupied|empty|free)\b)|\bno\b(?!\s*-?\s*shows?\b|\.?\s*\d))",
        re.IGNORECASE,
    )
    _REVISION_MUTATION_RE = re.compile(
        r"\b(?:actually|i\s+mean|i\s+meant|sorry|oops|instead|rather|make\s+that|change\s+that|correction)\b",
        re.IGNORECASE,
    )
    _STANDALONE_CANCEL_RE = re.compile(
        r"^\s*(?:please\s+)?(?:cancel(?:\s+(?:that|it|this))?|abort(?:\s+(?:that|it|this))?|never\s*mind|stop(?:\s+(?:that|it|this))?|undo(?:\s+(?:that|it|this))?|forget(?:\s+(?:that|it|this))?|scratch(?:\s+(?:that|it|this))?|disregard(?:\s+(?:that|it|this))?|hold\s+(?:on|off)|belay(?:\s+that)?|skip(?:\s+that)?|wait|nope|nah|no|not|don['’‘ʼ`′]?t|do\s+not)[.!?,\s]*$",
        re.IGNORECASE,
    )
    _MUTATING_INTENT_RE = re.compile(
        r"\b(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?|releas(?:e|ed|es|ing)|book(?:\s+for|ing|ed|s)?|work\s+orders?|throttl(?:e|ed|es|ing)|report(?:ing|ed|s)?|broken|fault(?:y|s)?|damaged?|not\s+working|hoard(?:ing|er|ers|s)?|idle|overflow|underutilized|ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|ghost\s+rooms?|no[\s-]?shows?|assign(?:ing|ment|s)?|prep(?:are|aring|aration|ped|s)?|tech\s+team|maintenance|tickets?|fix(?:ing)?|repair(?:ing)?|close|reopen|lock|unlock|reset)\b",
        re.IGNORECASE,
    )
    _NAV_PREFIX_MUTATION_COLLISION_RE = re.compile(
        r"^\s*(?:please\s+)?(?:open|show(?:\s+me)?|go\s+to|switch\s+to|launch|view|load|directions?(?:\s+(?:to|for))?|route\s+to|wayfinding(?:\s+to)?|navigate\s+to)\b[\s,.:;!?-]*(?:the\s+)?(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?|releas(?:e|ed|es|ing)|book(?:\s+for|ing|ed|s)?|report(?:ing|ed|s)?|broken|fault(?:y|s)?|throttl(?:e|ed|es|ing)|run\s+(?:a\s+)?(?:ghost|space\s+hoarding|hoarding)|ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|hoard(?:ing|er|ers|s)?|assign(?:ing|ment|s)?|prep(?:are|aring|aration|ped|s)?|fix(?:ing)?|repair(?:ing)?|close|reopen|lock|unlock|reset)\b",
        re.IGNORECASE,
    )
    _READ_ONLY_EQUIP_SEARCH_RE = re.compile(
        r"\b(?:find|search|available|availability|which|list|show|have|has|with|need)\b",
        re.IGNORECASE,
    )
    _EQUIP_NOUN_RE = re.compile(r"\b(?:projector|ac)\b", re.IGNORECASE)

    _QUESTION_RE = re.compile(
        r"^(?:is|are|was|were|does|do|did|has|have|what|which|when|where|why|who|how)\b", re.IGNORECASE
    )
    QUESTION_REPLY = (
        "I have not changed anything. To act, tell me directly, for example "
        "'release LH-204' or 'report projector fault in LH-204'."
    )
    CANCELLED_REPLY = "Okay, cancelled — no room changes were made."

    def typed_command_guard(self, prompt: str) -> Optional[str]:
        """Return a reply if a typed prompt must not change anything (a question or a "do not"), else None."""
        ql = str(prompt or "").strip().lower()
        if not self._is_mutating_intent(ql):
            return None
        if self._NEGATION_RE.search(ql) or self._REVISION_MUTATION_RE.search(ql):
            return self.CANCELLED_REPLY
        if self._QUESTION_RE.match(ql):
            return self.QUESTION_REPLY
        return None

    @classmethod
    def _is_mutating_intent(cls, text: str) -> bool:
        q = str(text or "").strip().lower()
        if not q:
            return False
        if cls._MUTATING_INTENT_RE.search(q):
            return True
        if cls._EQUIP_NOUN_RE.search(q) and not cls._READ_ONLY_EQUIP_SEARCH_RE.search(q):
            return True
        return False

    def _is_wayfinding_intent(self, tenant_id: str, ql: str) -> bool:
        if any(p in ql for p in self._WAYFINDING_TRIGGERS):
            return True
        if (not self._is_mutating_intent(ql)) and re.search(r"\b(?:find|show\s+me)\b", ql) and self._find_mentioned_space(tenant_id, ql, strict=False):
            return True
        return False

    @classmethod
    def _mutating_action_tags(cls, text: str) -> set:
        q = str(text or "").strip().lower()
        tags = set()
        if not q:
            return tags
        if re.search(r"\b(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?)\b", q):
            tags.add("check_in")
        if re.search(r"\breleas(?:e|ed|es|ing)\b", q):
            tags.add("release")
        if (
            re.search(r"\b(?:broken|fault(?:y|s)?|damaged?|not\s+working|work\s+orders?|tickets?|fix(?:ing)?|repair(?:ing)?|prep(?:are|aring|aration|ped|s)?|assign(?:ing|ment|s)?|tech\s+team|maintenance)\b", q)
            or (re.search(r"\breport(?:ing|ed|s)?\b", q) and not re.search(r"\b(?:status|summary|briefing)\b", q))
        ):
            tags.add("maintenance")
        if re.search(r"\b(?:ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|ghost\s+rooms?|no[\s-]?shows?)\b", q):
            tags.add("ghost_scan")
        if re.search(r"\b(?:hoard(?:ing|er|ers|s)?|throttl(?:e|ed|es|ing))\b", q):
            tags.add("hoarding_or_bms")
        return tags

    @classmethod
    def _extract_explicit_room_code_tokens(cls, normalized_lower: str) -> set:
        tokens = set()
        for m in re.finditer(r"\b([a-z]{1,4})[-\s]*(\d{2,4})\b", normalized_lower):
            prefix, num = m.group(1), m.group(2)
            if prefix in ("to", "in", "at", "for", "room", "hall", "lab", "no", "num", "of", "and", "or", "the", "on", "by"):
                continue
            tokens.add(f"{prefix}-{num}")
        return tokens

    def _has_conflicting_mutating_alternatives(
        self,
        tenant_id: str,
        wake_word: str,
        raw_candidates: List[str],
        space_id_context: Optional[str] = None,
        source: str = "VOICE_WEB",
    ) -> Optional[str]:
        known_ids: Dict[str, str] = {}
        explicit_tokens = set()
        unresolved_named_targets = set()
        any_context_target = False
        unresolved_context_target = False
        action_tags = set()
        any_mutating = False
        ctx_space = self.store.spaces.get(space_id_context) if space_id_context else None
        if ctx_space and ctx_space.get("tenant_id") != tenant_id:
            ctx_space = None
        for raw_cand in raw_candidates:
            s_cand = str(raw_cand or "").strip()
            if not s_cand:
                continue
            _, _, cand_cmd = strip_wake_word(s_cand, wake_word)
            cand_q = (cand_cmd or s_cand).lower()
            is_cand_mut = self._is_mutating_intent(cand_q)
            if is_cand_mut:
                any_mutating = True
            action_tags |= self._mutating_action_tags(cand_q)
            norm_c = self._normalize_spoken_room_codes(cand_q)
            cand_explicit_tokens = self._extract_explicit_room_code_tokens(norm_c)
            explicit_tokens |= cand_explicit_tokens
            sp_cand = self._find_mentioned_space(tenant_id, cand_q, strict=True)
            if sp_cand:
                known_ids[sp_cand["space_id"]] = sp_cand["code"]
            if is_cand_mut:
                is_cand_find_prep = bool(re.search(r"\bfind\b.*\b(?:seminar|hall|room|lab|space)\b", cand_q)) and bool(
                    re.search(r"\b(?:prep(?:are|aring|aration|ped|s)?|work\s+orders?|assign(?:ing|ment|s)?|tech\s+team|maintenance|tickets?)\b", cand_q)
                )
                cand_dest = self._extract_mutating_destination(cand_q, is_find_and_prep=is_cand_find_prep)
                cleaned_dest = None if sp_cand else self._clean_named_action_target(cand_dest)
                if self._CONTEXT_ROOM_PHRASE_RE.search(cand_q):
                    any_context_target = True
                    if ctx_space:
                        known_ids[ctx_space["space_id"]] = ctx_space["code"]
                    else:
                        unresolved_context_target = True
                elif source == "VOICE_KIOSK" and not sp_cand and not cleaned_dest and not cand_explicit_tokens and not is_cand_find_prep and ctx_space:
                    any_context_target = True
                    known_ids[ctx_space["space_id"]] = ctx_space["code"]
                if sp_cand:
                    if len(raw_candidates) > 1 and self._has_unresolved_room_choice(tenant_id, cand_dest, sp_cand):
                        unresolved_named_targets.add(cand_dest or cand_q)
                elif cleaned_dest:
                    unresolved_named_targets.add(cleaned_dest)
        if not any_mutating:
            return None
        if len(known_ids) > 1:
            codes = ", ".join(sorted(known_ids.values()))
            return f"I heard conflicting rooms ({codes}). Please repeat a single room code and command."
        if len(explicit_tokens) > 1:
            codes = ", ".join(sorted(t.upper() for t in explicit_tokens))
            return f"I heard conflicting room codes ({codes}). Please repeat a single room code and command."
        if unresolved_context_target and (known_ids or explicit_tokens):
            return "I heard conflicting room targets across recognition alternatives. Please repeat a single room code and command."
        if unresolved_named_targets and (known_ids or any_context_target):
            return "I heard conflicting room targets across recognition alternatives. Please repeat a single room code and command."
        if len(action_tags) > 1:
            return "I heard conflicting actions in that utterance. Please repeat a single command cleanly."
        return None
    _WAYFINDING_TRIGGERS = (
        "direction", "where is", "how do i get to", "how to get to", "route to", "wayfinding to",
        "guide me to", "direct me to", "navigate to", "take me to", "walk to", "locate ", "way to ",
        "find room ", "show me room ",
    )

    def _select_best_candidate(
        self,
        tenant_id: str,
        wake_word: str,
        transcript: str,
        alternatives: Optional[List[str]],
        require_wake_word: bool,
    ) -> Tuple[str, int, bool, Optional[str], str]:
        """Score primary transcript + SpeechRecognition alternatives against wake word, rooms, and intents."""
        raw_list: List[str] = [transcript]
        for alt in (alternatives or []):
            s = str(alt or "").strip()
            if s and s not in raw_list:
                raw_list.append(s)

        best_tuple: Optional[Tuple[str, int, bool, Optional[str], str]] = None
        best_score = -10_000

        top_scrubbed, top_redactions = scrub_transcript_pii(raw_list[0])
        top_wake, top_matched_w, top_cmd = strip_wake_word(top_scrubbed, wake_word)
        top_q = (top_cmd or top_scrubbed).lower()
        top_norm = self._normalize_spoken_room_codes(top_q)
        top_is_negated = bool(self._NEGATION_RE.search(top_q))
        top_is_mutating = self._is_mutating_intent(top_q)
        top_is_ambiguous_mutation = top_is_mutating and self._has_ambiguous_room_numbers(top_norm)

        # If any candidate is negated while any candidate is mutating, return the negated candidate so it cancels safely
        any_mutating = top_is_mutating
        negated_candidate: Optional[Tuple[str, int, bool, Optional[str], str]] = (
            (top_scrubbed, top_redactions, top_wake, top_matched_w, top_cmd) if top_is_negated else None
        )
        for cand in raw_list[1:]:
            sc, rd = scrub_transcript_pii(cand)
            wk, mw, cm = strip_wake_word(sc, wake_word)
            qc = (cm or sc).lower()
            if self._is_mutating_intent(qc):
                any_mutating = True
            if negated_candidate is None and self._NEGATION_RE.search(qc):
                negated_candidate = (sc, rd, wk, mw, cm)
        if negated_candidate is not None and any_mutating:
            return negated_candidate

        # Never promote a lower-ranked alternative over a negated, mutating, or ambiguous top transcript
        if top_is_negated or top_is_ambiguous_mutation or top_is_mutating:
            return top_scrubbed, top_redactions, top_wake, top_matched_w, top_cmd

        for idx, cand in enumerate(raw_list):
            scrubbed, redactions = scrub_transcript_pii(cand)
            wake_det, matched_w, cmd_text = strip_wake_word(scrubbed, wake_word)
            if require_wake_word and not wake_det:
                if best_tuple is None:
                    best_tuple = (scrubbed, redactions, wake_det, matched_w, cmd_text)
                continue

            q_check = (cmd_text or scrubbed).lower()
            # Never promote a lower-ranked mutating alternative when the top transcript was not mutating
            if idx > 0 and self._is_mutating_intent(q_check):
                continue

            score = 0 if idx == 0 else -1
            if wake_det:
                score += 20
            q_cand = (cmd_text or scrubbed).lower()
            if q_cand:
                score += 4
                if self._detect_ui_navigation(q_cand):
                    score += 12
                elif any(p in q_cand for p in self._WAYFINDING_TRIGGERS):
                    score += 10
                elif any(p in q_cand for p in ("campus status", "status briefing", "daily briefing", "campus summary")):
                    score += 10
                elif re.search(r"\b(?:check[\s-]*in|check\s+into|checking\s+in|claim\s+room|claim\s+this|occupy)\b", q_cand):
                    score += 10
                elif any(p in q_cand for p in ("ghost room", "ghost rooms", "ghost scan", "no-show", "no show")):
                    score += 10
                if self._find_mentioned_space(tenant_id, q_cand, strict=True):
                    score += 14
                elif self._find_mentioned_space(tenant_id, q_cand, strict=False):
                    score += 6

            if score > best_score:
                best_score = score
                best_tuple = (scrubbed, redactions, wake_det, matched_w, cmd_text)

        if best_tuple is None:
            scrubbed, redactions = scrub_transcript_pii(transcript)
            wake_det, matched_w, cmd_text = strip_wake_word(scrubbed, wake_word)
            return scrubbed, redactions, wake_det, matched_w, cmd_text
        return best_tuple

    @staticmethod
    def _ops_role(role: str) -> str:
        """Map org-level infra admins (PLATFORM_ADMIN / ON_PREM_ADMIN) to CENTRAL_ADMIN for space/voice ops."""
        if role in ("PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            return "CENTRAL_ADMIN"
        return role

    def execute_voice_command(
        self,
        tenant_id: str,
        role: str,
        transcript: str,
        source: str = "VOICE_WEB",
        require_wake_word: bool = False,
        space_id_context: Optional[str] = None,
        alternatives: Optional[List[str]] = None,
        allow_mutations: bool = True,
    ) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        tier = org.get("deployment_tier", "BYOC").upper()
        cfg = self.get_config(tenant_id, mask_secrets=True)

        if not cfg.get("enabled", True):
            raise ValueError("Voice assistant is currently disabled for this organization.")

        scrubbed_raw, pii_redactions, wake_detected, matched_wake, command_text = self._select_best_candidate(
            tenant_id,
            cfg.get("wake_word", DEFAULT_WAKE_WORD),
            transcript,
            alternatives,
            require_wake_word,
        )

        if require_wake_word and not wake_detected:
            return {
                "status": "IGNORED_NO_WAKE_WORD",
                "wake_word_detected": False,
                "expected_wake_word": cfg.get("wake_word", DEFAULT_WAKE_WORD),
                "tier": tier,
                "spoken_response": "",
                "response": "",
                "pii_redactions": pii_redactions,
            }

        if wake_detected and not command_text:
            greeting = f"OmniSpace listening on {tier} tier. How can I help with your campus?"
            return {
                "status": "WAKE_ACK",
                "wake_word_detected": True,
                "matched_wake_word": matched_wake,
                "tier": tier,
                "intent": "WAKE_ONLY",
                "spoken_response": greeting,
                "response": greeting,
                "tool_traces": [],
                "ui_action": None,
                "refresh_state": False,
                "rbac_blocked": False,
                "pii_redactions": pii_redactions,
            }

        q = command_text or scrubbed_raw
        ql = q.lower()
        intent = "COPILOT_DELEGATED"
        ui_action: Optional[Dict[str, Any]] = None
        refresh_state = False
        rbac_blocked = False
        tool_traces: List[Dict[str, Any]] = []
        response_text = ""

        try:
            # 0. Explicit negation/revision of a state-mutating, navigation, or wayfinding action, or standalone cancel
            if (
                (self._NEGATION_RE.search(ql) and (self._is_mutating_intent(ql) or self._detect_ui_navigation(ql) or self._is_wayfinding_intent(tenant_id, ql)))
                or (self._is_mutating_intent(ql) and self._REVISION_MUTATION_RE.search(ql))
                or self._STANDALONE_CANCEL_RE.match(ql)
            ):
                intent = "CANCELLED_ACTION"
                refresh_state = False
                response_text = self.CANCELLED_REPLY
                tool_traces.append({"tool": "voice_negation_guard", "rbac_status": "ALLOWED"})

            # 0b. A question about a room or its equipment is never an instruction to change it
            elif self._QUESTION_RE.match(ql) and self._is_mutating_intent(ql) and not self._is_wayfinding_intent(tenant_id, ql):
                intent = "READ_ONLY_GUARD"
                response_text = self.QUESTION_REPLY
                tool_traces.append({"tool": "voice_question_guard", "rbac_status": "ALLOWED"})

            # 1a. Block combined single-final nav-prefix + mutation or multi-action mutation collisions BEFORE UI navigation
            elif self._NAV_PREFIX_MUTATION_COLLISION_RE.match(ql) or len(self._mutating_action_tags(ql)) > 1:
                intent = "READ_ONLY_GUARD"
                refresh_state = False
                response_text = "I heard two commands combined together. Please repeat a single command, such as 'release LH-204' or 'open 3D twin'."
                tool_traces.append({"tool": "voice_split_mutation_guard", "rbac_status": "ALLOWED"})

            # 1b. Voice-driven UI Navigation
            elif (nav_action := self._detect_ui_navigation(ql)):
                intent = "UI_NAVIGATION"
                ui_action = nav_action
                response_text = f"Opening {nav_action['label']}."
                tool_traces.append({"tool": "ui_navigate", "tab_id": nav_action["tab_id"], "rbac_status": "ALLOWED"})

            # 2. Campus Status / Alexa Daily Briefing
            elif any(p in ql for p in (
                "campus status", "status briefing", "daily briefing", "campus summary",
                "how many rooms", "room summary", "occupancy summary", "campus overview", "what's the status",
            )):
                self.rbac.check(self._ops_role(role), "read_spaces")
                intent = "CAMPUS_BRIEFING"
                spaces = self.store.get_enriched_spaces(tenant_id)
                avail = sum(1 for s in spaces if s["live_state"] == "AVAILABLE")
                occ = sum(1 for s in spaces if s["live_state"] == "OCCUPIED")
                ghost = sum(1 for s in spaces if s["live_state"] == "GHOST_CANDIDATE")
                maint = sum(1 for s in spaces if s["live_state"] == "MAINTENANCE_ACTIVE")
                open_wos = sum(
                    1 for w in self.store.work_orders.values()
                    if w["tenant_id"] == tenant_id and w.get("status") == "OPEN"
                )
                response_text = (
                    f"{org['name']} briefing on {tier} tier: {len(spaces)} total spaces — "
                    f"{avail} available, {occ} occupied, {ghost} ghost candidate(s), "
                    f"and {maint} in maintenance with {open_wos} open work order(s)."
                )
                tool_traces.append({
                    "tool": "campus_briefing",
                    "rbac_status": "ALLOWED",
                    "counts": {"total": len(spaces), "available": avail, "occupied": occ, "ghost": ghost, "open_wos": open_wos},
                })

            # 3. Room Wayfinding & Directions (strictly read-only — never hijack mutating 'find ... and prep/assign' commands)
            elif (not self._is_mutating_intent(ql)) and self._is_wayfinding_intent(tenant_id, ql):
                self.rbac.check(self._ops_role(role), "read_spaces")
                target = self._find_mentioned_space(tenant_id, ql, strict=False)
                named_target = self._extract_named_target(
                    ql,
                    (
                        r"(?:directions?(?:\s+(?:to|for))?|route\s+to|wayfinding\s+to|guide\s+me\s+to|direct\s+me\s+to|navigate\s+to|take\s+me\s+to|walk\s+to|locate|way\s+to|find\s+room|show\s+me\s+room|how\s+(?:do\s+i|to)\s+get\s+to|where\s+is)\s+(.+)",
                    ),
                )
                explicit_current_room = bool(re.search(r"\b(?:this\s+room|this\s+space|selected\s+room|current\s+room|here)\b", ql))
                # Never silently open the selected room on the dashboard when the destination was lost (e.g. bare 'directions')
                if not target and not named_target and space_id_context and (source == "VOICE_KIOSK" or explicit_current_room):
                    target = next((s for s in self.store.get_enriched_spaces(tenant_id) if s["space_id"] == space_id_context), None)
                intent = "WAYFINDING"
                if target:
                    nav = self.store.get_space_navigation(tenant_id, target["space_id"])
                    ui_action = {"type": "open_nav", "space_id": target["space_id"], "room_code": target["code"]}
                    indoor = nav.get("step_by_step", "")
                    response_text = f"Directions to {target['code']} ({target['name']}): {indoor}"
                    tool_traces.append({"tool": "space_wayfinding", "room": target["code"], "rbac_status": "ALLOWED"})
                elif named_target:
                    response_text = f"I couldn't match '{named_target}' to a room. Please repeat the room code, such as LH-204, SH-202, or LAB-205."
                else:
                    response_text = "Please name a room code such as LH-204, SH-202, or LAB-205 for walking directions."

            # 3b. Defense-in-depth: interim or split-joined voice calls (allow_mutations=False) may ONLY execute read-only nav/briefing/wayfinding
            elif not allow_mutations:
                intent = "READ_ONLY_GUARD"
                refresh_state = False
                response_text = "Please finish speaking your command before making room or maintenance changes."
                tool_traces.append({"tool": "voice_read_only_guard", "rbac_status": "ALLOWED"})

            # 3c. Reject conflicting room codes or conflicting mutating actions across SpeechRecognition alternatives
            elif (alt_conflict := self._has_conflicting_mutating_alternatives(tenant_id, cfg.get("wake_word", DEFAULT_WAKE_WORD), [transcript, *(alternatives or [])], space_id_context=space_id_context, source=source)):
                intent = "READ_ONLY_GUARD"
                refresh_state = False
                response_text = alt_conflict
                tool_traces.append({"tool": "voice_alternative_conflict_guard", "rbac_status": "ALLOWED"})

            # 4. Direct Room Check-In / Claim (strict explicit intent — never mutate on stray kiosk words like 'second' or 'check')
            elif re.search(r"\b(?:check[\s-]*in|check\s+into|checking\s+in|claim\s+room|claim\s+this|claim\s+[a-z0-9]|occupy)\b", ql):
                # Reject competing room matches across primary transcript + SpeechRecognition alternatives
                competing_by_id: Dict[str, Dict[str, Any]] = {}
                for raw_cand in [transcript, *(alternatives or [])]:
                    s_cand = str(raw_cand or "").strip()
                    if not s_cand:
                        continue
                    _, _, cand_cmd = strip_wake_word(s_cand, cfg.get("wake_word", DEFAULT_WAKE_WORD))
                    cand_q = (cand_cmd or s_cand).lower()
                    sp_cand = self._find_mentioned_space(tenant_id, cand_q, strict=True)
                    if sp_cand:
                        competing_by_id[sp_cand["space_id"]] = sp_cand

                norm_ql = self._normalize_spoken_room_codes(ql)
                multi_num_in_ql = self._has_ambiguous_room_numbers(norm_ql)
                competing_conflict = len(competing_by_id) > 1

                target = None if (competing_conflict or multi_num_in_ql) else self._find_mentioned_space(tenant_id, ql, strict=True)
                raw_checkin_dest = self._extract_mutating_destination(ql, is_find_and_prep=False)
                named_target = self._clean_named_action_target(raw_checkin_dest)
                mixed_room_choice = self._has_unresolved_room_choice(tenant_id, raw_checkin_dest, target)
                explicit_code_target = bool(
                    self._extract_explicit_room_code_tokens(norm_ql)
                    or re.search(r"\b(?:room|hall|lab|space|auditorium)\s+(?!here\b|now\b|please\b|for\b|with\b|today\b|and\b|or\b|to\b|in\b|at\b|is\b|that\b|which\b|it\b|the\b|of\b)[a-z0-9-]{2,20}\b", norm_ql)
                )
                explicit_current_room = bool(self._CONTEXT_ROOM_PHRASE_RE.search(ql))
                # Never mutate an unrelated selected room on the dashboard or fall back to kiosk room when an unknown or mixed target was spoken
                if not target and not competing_conflict and not multi_num_in_ql and not mixed_room_choice and not named_target and not explicit_code_target and space_id_context and (source == "VOICE_KIOSK" or explicit_current_room):
                    target = next((s for s in self.store.get_enriched_spaces(tenant_id) if s["space_id"] == space_id_context), None)
                intent = "ROOM_CHECK_IN"
                if competing_conflict:
                    codes = ", ".join(sorted(sp["code"] for sp in competing_by_id.values()))
                    response_text = f"I heard multiple rooms ({codes}). Please repeat the single room code you want to check in to."
                elif multi_num_in_ql or mixed_room_choice:
                    response_text = "I couldn't match a single room — multiple or ambiguous room targets were detected. Please repeat one room code, such as LH-204, before checking in."
                elif target:
                    res = self.telemetry.qr_action(tenant_id, self._ops_role(role), target["space_id"], "CHECK_IN")
                    refresh_state = True
                    response_text = f"Checked in to {res['room']}. Room status is now occupied."
                    tool_traces.append({"tool": "voice_check_in", "room": res["room"], "rbac_status": "ALLOWED"})
                elif named_target:
                    response_text = f"I couldn't match '{named_target}' to a room. Please repeat the room code, such as LH-204, before checking in."
                else:
                    response_text = "Which room would you like to check in to? Say for example, check in to LH-204."

            # 5. Ghost-Room Check
            elif any(p in ql for p in ("ghost room", "ghost rooms", "ghost scan", "no-show", "no show")):
                intent = "GHOST_ROOM_CHECK"
                try:
                    self.rbac.check(self._ops_role(role), "schedule_events")
                    res = self.telemetry.run_ghost_room_evaluation(tenant_id)
                    refresh_state = True
                    cnt = len(res["evaluated_ghosts"])
                    if cnt:
                        rooms_txt = ", ".join(f"{g['room']} ({g['mode']})" for g in res["evaluated_ghosts"][:3])
                        response_text = f"Ghost room scan evaluated {cnt} room(s): {rooms_txt}."
                    else:
                        response_text = "Ghost room scan complete. No unattended booked rooms detected right now."
                    tool_traces.append({"tool": "run_ghost_room_evaluation", "rbac_status": "ALLOWED", "findings": cnt})
                except PermissionDeniedError:
                    # Standard users can still read current ghost candidates without mutating state
                    self.rbac.check(self._ops_role(role), "read_spaces")
                    ghosts = [s["code"] for s in self.store.get_enriched_spaces(tenant_id) if s["live_state"] == "GHOST_CANDIDATE"]
                    response_text = (
                        f"Currently flagged ghost candidate rooms: {', '.join(ghosts)}."
                        if ghosts
                        else "There are no ghost candidate rooms flagged right now."
                    )
                    tool_traces.append({"tool": "read_ghost_candidates", "rbac_status": "ALLOWED", "count": len(ghosts)})

            # 6. Delegate to RBAC-enforced AI Co-Pilot (room search, BMS, hoarding, right-sizing, early release, fault reporting)
            else:
                effective_prompt = q
                is_hoarding_or_bms_or_rs = (
                    any(w in ql for w in ("hoard", "idle", "overflow", "underutilized", "right-siz", "right siz", "predict", "timetable", "optimize"))
                    or bool(re.search(r"\b(?:bms|hvac|energy|kwh|power)\b", ql))
                )
                is_prep_or_wo = bool(
                    re.search(
                        r"\b(?:prep(?:are|aring|aration|ped|s)?|work\s+orders?|assign(?:ing|ment|s)?|tech\s+team|maintenance|tickets?)\b",
                        ql,
                    )
                )
                is_room_search = (
                    (
                        any(w in ql for w in ("find", "available", "availability", "seminar", "hall", "room", "space", "spaces", "search"))
                        or bool(re.search(r"\b(?:which|list|has|have|with)\b", ql))
                    )
                    and not is_prep_or_wo
                    and not re.search(r"\b(?:release|broken|fault|damaged|report|fix|repair|not\s+working)\b", ql)
                )
                is_voice_fault_or_release = (
                    not is_hoarding_or_bms_or_rs
                    and not is_room_search
                    and (
                        is_prep_or_wo
                        or bool(re.search(r"\b(?:release|broken|fault|ac|projector|damaged|not\s+working)\b", ql))
                    )
                )
                needs_room_clarification = False
                if is_voice_fault_or_release:
                    competing_by_id: Dict[str, Dict[str, Any]] = {}
                    for raw_cand in [transcript, *(alternatives or [])]:
                        s_cand = str(raw_cand or "").strip()
                        if not s_cand:
                            continue
                        _, _, cand_cmd = strip_wake_word(s_cand, cfg.get("wake_word", DEFAULT_WAKE_WORD))
                        cand_q = (cand_cmd or s_cand).lower()
                        sp_cand = self._find_mentioned_space(tenant_id, cand_q, strict=True)
                        if sp_cand:
                            competing_by_id[sp_cand["space_id"]] = sp_cand
                    norm_ql = self._normalize_spoken_room_codes(ql)
                    multi_num_in_ql = self._has_ambiguous_room_numbers(norm_ql)
                    competing_conflict = len(competing_by_id) > 1
                    target_sp = None if (competing_conflict or multi_num_in_ql) else self._find_mentioned_space(tenant_id, ql, strict=True)
                    explicit_current_room = bool(self._CONTEXT_ROOM_PHRASE_RE.search(ql))
                    is_find_and_prep = bool(re.search(r"\bfind\b.*\b(?:seminar|hall|room|lab|space)\b", ql)) and is_prep_or_wo
                    # Detect an explicit unknown/unmatched room target (e.g. "ZZ-999", "LS-204", "in North Hall", "Room Alpha") so kiosk never falls back to its own room
                    explicit_code_target = bool(
                        self._extract_explicit_room_code_tokens(norm_ql)
                        or re.search(r"\b(?:room|hall|lab|space|auditorium|building)\s+(?!here\b|now\b|early\b|please\b|for\b|with\b|today\b|and\b|or\b|to\b|in\b|at\b|is\b|that\b|which\b|it\b|the\b|of\b)[a-z0-9-]{2,20}\b", norm_ql)
                    )
                    raw_action_dest = self._extract_mutating_destination(ql, is_find_and_prep=is_find_and_prep)
                    named_action_target = self._clean_named_action_target(raw_action_dest)
                    mixed_room_choice = self._has_unresolved_room_choice(tenant_id, raw_action_dest, target_sp)
                    # An explicit unknown room code or name (even mixed with 'or this room' / 'here' or punctuated with a comma) MUST NEVER fall back to space_id_context
                    explicit_unmatched_target = not target_sp and (
                        explicit_code_target
                        or bool(named_action_target)
                    )
                    if not target_sp and not competing_conflict and not multi_num_in_ql and not mixed_room_choice and not explicit_unmatched_target and not is_find_and_prep and space_id_context and (source == "VOICE_KIOSK" or explicit_current_room):
                        ctx_sp = self.store.spaces.get(space_id_context)
                        if ctx_sp and ctx_sp["tenant_id"] == tenant_id:
                            target_sp = ctx_sp
                    if competing_conflict or multi_num_in_ql or mixed_room_choice:
                        needs_room_clarification = True
                        response_text = "I heard multiple or ambiguous room targets. Please repeat a single room code, such as LH-204, before releasing, prepping, or reporting a fault."
                        tool_traces.append({"tool": "voice_room_clarification_guard", "rbac_status": "ALLOWED"})
                    elif explicit_unmatched_target:
                        needs_room_clarification = True
                        response_text = "I couldn't match that room code. Please repeat a valid room code, such as LH-204 or SH-201."
                        tool_traces.append({"tool": "voice_room_clarification_guard", "rbac_status": "ALLOWED"})
                    elif not target_sp and not is_find_and_prep:
                        needs_room_clarification = True
                        response_text = "Which room would you like to release, prep, or report a fault for? Please include a room code, such as LH-204."
                        tool_traces.append({"tool": "voice_room_clarification_guard", "rbac_status": "ALLOWED"})
                    elif target_sp and target_sp["code"].lower() not in ql:
                        effective_prompt = f"{q} in {target_sp['code']}"
                elif space_id_context and not self._find_mentioned_space(tenant_id, ql):
                    ctx_sp = self.store.spaces.get(space_id_context)
                    if ctx_sp and ctx_sp["tenant_id"] == tenant_id and re.search(r"\bthis\s+room\b", ql):
                        effective_prompt = f"{q} in {ctx_sp['code']}"

                if is_room_search and not any(w in ql for w in ("find", "available", "seminar", "hall", "room")):
                    effective_prompt = f"find {effective_prompt}"

                if not needs_room_clarification:
                    try:
                        cop = self.copilot.chat(tenant_id, self._ops_role(role), effective_prompt)
                        response_text = cop["response"]
                        tool_traces = cop.get("tool_traces", [])
                        refresh_state = any(
                            t.get("tool") in ("early_release_room", "create_work_order", "run_space_hoarding_broker")
                            and t.get("rbac_status") == "ALLOWED"
                            for t in tool_traces
                        )
                    except CopilotDisabledError:
                        # Tier 3 CPU-only fallback: still answer basic availability queries deterministically
                        intent = "ON_PREM_CPU_FALLBACK"
                        self.rbac.check(self._ops_role(role), "read_spaces")
                        spaces = self.store.get_enriched_spaces(tenant_id)
                        avail = [s for s in spaces if s["live_state"] == "AVAILABLE"]
                        top = ", ".join(f"{s['code']} ({s['capacity']} seats)" for s in avail[:3])
                        response_text = (
                            f"On-Premise CPU-only voice mode active. {len(avail)} room(s) currently available"
                            + (f": {top}." if top else ".")
                        )
                        tool_traces.append({"tool": "on_prem_cpu_fallback", "rbac_status": "ALLOWED"})

        except PermissionDeniedError as exc:
            rbac_blocked = True
            intent = "RBAC_DENIED"
            response_text = f"Access denied. {exc}"
            tool_traces.append({"tool": "rbac_guard", "rbac_status": "DENIED", "reason": str(exc)})

        spoken = _format_spoken_text(response_text)
        audit_entry = {
            "voice_event_id": f"vox-{uuid.uuid4().hex[:8]}",
            "timestamp": iso_now(),
            "tenant_id": tenant_id,
            "deployment_tier": tier,
            "role": role,
            "source": source,
            "wake_word_detected": wake_detected,
            "matched_wake_word": matched_wake,
            "intent": intent,
            "transcript_sanitized": q,
            "pii_redactions": pii_redactions,
            "rbac_blocked": rbac_blocked,
            "tool_traces": tool_traces,
            "spoken_response": spoken,
        }
        self.store.voice_audit_log.insert(0, audit_entry)
        self.store.voice_audit_log = self.store.voice_audit_log[:60]

        self.store.emit_event(tenant_id, "VOICE_COMMAND_EXECUTED", {
            "voice_event_id": audit_entry["voice_event_id"],
            "tier": tier,
            "intent": intent,
            "rbac_blocked": rbac_blocked,
            "pii_redactions": pii_redactions,
        })

        return {
            "status": "DENIED" if rbac_blocked else "OK",
            "voice_event_id": audit_entry["voice_event_id"],
            "tier": tier,
            "wake_word_detected": wake_detected,
            "matched_wake_word": matched_wake,
            "intent": intent,
            "transcript_sanitized": q,
            "pii_redactions": pii_redactions,
            "rbac_blocked": rbac_blocked,
            "response": response_text,
            "spoken_response": spoken,
            "tool_traces": tool_traces,
            "ui_action": ui_action,
            "refresh_state": refresh_state,
            "speak_responses": cfg.get("speak_responses", True),
            "speech_rate": cfg.get("speech_rate", 1.05),
        }

    # ------------------------------------------------------------------
    # Tier-Aware Server Audio STT Proxy (SAAS Gemini / BYOC VPC / ON_PREM Whisper)
    # ------------------------------------------------------------------
    def transcribe_audio(
        self,
        tenant_id: str,
        role: str,
        audio_b64: str,
        mime_type: str = "audio/webm",
        language: str = "en-US",
    ) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        self.rbac.check(self._ops_role(role), "read_spaces")
        tier = org.get("deployment_tier", "BYOC").upper()
        cfg = self.store.voice_configs.get(tenant_id) or self._default_config(tenant_id)

        if not audio_b64 or not str(audio_b64).strip():
            raise ValueError("Missing base64-encoded audio payload.")
        try:
            audio_bytes = base64.b64decode(audio_b64.split(",")[-1], validate=False)
        except Exception as exc:
            raise ValueError(f"Invalid base64 audio payload: {exc}")
        if len(audio_bytes) > 10 * 1024 * 1024:
            raise ValueError("Audio clip exceeds 10 MB limit.")

        # Tier 1 SAAS: Optional Gemini Multimodal Audio STT
        if tier == "SAAS":
            gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
            if cfg.get("stt_provider") == "GEMINI_AUDIO" and gemini_key:
                model = cfg.get("stt_model") or self.copilot.gemini_status()["model"]
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                payload = json.dumps({
                    "contents": [{
                        "parts": [
                            {"text": "Transcribe the user's spoken campus command verbatim in plain text with no commentary."},
                            {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(audio_bytes).decode("ascii")}},
                        ]
                    }]
                }).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={"Content-Type": "application/json", "x-goog-api-key": gemini_key},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=20) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    raw_text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
                clean_text, redactions = scrub_transcript_pii(raw_text)
                return {
                    "tier": tier,
                    "provider": "GEMINI_AUDIO",
                    "model": model,
                    "transcript": clean_text,
                    "pii_redactions": redactions,
                }
            return {
                "tier": tier,
                "provider": "BROWSER_WEB_SPEECH",
                "transcript": "",
                "fallback_to_browser": True,
                "note": "Tier 1 SAAS uses browser Web Speech API by default. Set GEMINI_API_KEY and stt_provider=GEMINI_AUDIO for server audio STT.",
            }

        # Tier 2 BYOC or Tier 3 ON_PREM: OpenAI-compatible /v1/audio/transcriptions
        endpoint = (cfg.get("stt_endpoint_url") or "").strip()
        if not endpoint:
            return {
                "tier": tier,
                "provider": "BROWSER_OFFLINE" if tier == "ON_PREM" else "BROWSER_WEB_SPEECH",
                "transcript": "",
                "fallback_to_browser": True,
                "note": (
                    "No LOCAL_STT_URL configured; using offline browser fallback. Start --profile voice or configure local Whisper URL."
                    if tier == "ON_PREM"
                    else "No BYOC VPC STT endpoint configured; using browser fallback."
                ),
            }

        if tier == "ON_PREM":
            _assert_onprem_local_url(endpoint)
        else:
            _assert_byoc_voice_url(endpoint)

        target_url = endpoint if endpoint.rstrip("/").endswith("/transcriptions") else endpoint.rstrip("/") + "/v1/audio/transcriptions"
        ext = "wav" if "wav" in mime_type else ("mp3" if "mpeg" in mime_type else "webm")
        body, content_type = _encode_multipart_audio(
            audio_bytes,
            filename=f"command.{ext}",
            mime_type=mime_type,
            model=cfg.get("stt_model") or "whisper-1",
            language=language or cfg.get("language", "en-US"),
        )
        headers = {"Content-Type": content_type, "User-Agent": "OmniSpace-Voice/1.0"}
        if cfg.get("api_bearer_token"):
            headers["Authorization"] = f"Bearer {cfg['api_bearer_token']}"

        req = urllib.request.Request(target_url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw) if raw.strip().startswith("{") else {"text": raw.strip()}
            raw_text = str(parsed.get("text", "")).strip()

        clean_text, redactions = scrub_transcript_pii(raw_text)
        return {
            "tier": tier,
            "provider": cfg.get("stt_provider") or ("LOCAL_WHISPER" if tier == "ON_PREM" else "VPC_OPENAI_COMPAT"),
            "endpoint": target_url,
            "transcript": clean_text,
            "pii_redactions": redactions,
            "air_gapped": tier == "ON_PREM",
        }

    # ------------------------------------------------------------------
    # Tier-Aware TTS Synthesis Proxy (Browser / BYOC VPC / ON_PREM Piper)
    # ------------------------------------------------------------------
    def synthesize_speech(
        self,
        tenant_id: str,
        role: str,
        text: str,
        voice: Optional[str] = None,
    ) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        self.rbac.check(self._ops_role(role), "read_spaces")
        tier = org.get("deployment_tier", "BYOC").upper()
        cfg = self.store.voice_configs.get(tenant_id) or self._default_config(tenant_id)
        spoken = _format_spoken_text(text)

        endpoint = (cfg.get("tts_endpoint_url") or "").strip()
        if tier == "SAAS" or not endpoint:
            return {
                "tier": tier,
                "provider": "BROWSER_SPEECH_SYNTHESIS",
                "use_browser_tts": True,
                "spoken_text": spoken,
                "speech_rate": cfg.get("speech_rate", 1.05),
            }

        if tier == "ON_PREM":
            _assert_onprem_local_url(endpoint)
        else:
            _assert_byoc_voice_url(endpoint)

        target_url = endpoint if endpoint.rstrip("/").endswith("/speech") else endpoint.rstrip("/") + "/v1/audio/speech"
        payload = json.dumps({
            "model": "tts-1",
            "input": spoken,
            "voice": voice or cfg.get("tts_voice", "alloy"),
            "response_format": "wav",
        }).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "OmniSpace-Voice/1.0"}
        if cfg.get("api_bearer_token"):
            headers["Authorization"] = f"Bearer {cfg['api_bearer_token']}"

        req = urllib.request.Request(target_url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            audio_bytes = resp.read()
            ctype = resp.headers.get("Content-Type", "audio/wav")

        return {
            "tier": tier,
            "provider": cfg.get("tts_provider") or ("LOCAL_PIPER" if tier == "ON_PREM" else "VPC_OPENAI_COMPAT"),
            "use_browser_tts": False,
            "mime_type": ctype,
            "audio_b64": base64.b64encode(audio_bytes).decode("ascii"),
            "spoken_text": spoken,
            "air_gapped": tier == "ON_PREM",
        }

    def list_audit(self, tenant_id: str, limit: int = 25) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        rows = [r for r in self.store.voice_audit_log if r["tenant_id"] == tenant_id][:limit]
        return {"tenant_id": tenant_id, "count": len(rows), "events": rows}
