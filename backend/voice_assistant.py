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

from backend import assistant_reading as reading
from backend.assistant import DIRECTIONS, AICopilotAgent, Rooms, scrub_personal_data
from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    iso_now,
)
from backend.engines import RBACEnforcer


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
    ) -> None:
        self.store = store
        self.rbac = rbac
        self.copilot = copilot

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
            raise PermissionDeniedError("Only the facility team and admins can change the voice settings.")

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
    # A spoken command: which of the heard alternatives counts, screen navigation, and the rest goes to the assistant
    # ------------------------------------------------------------------
    _TABS = (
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
    )
    _OPEN = re.compile(r"(?<![\w-])(?:open|go\s+to|show|switch\s+to|navigate\s+to\s+tab|take\s+me\s+to|launch|view|load)\s+")
    _OPEN_THEN_CHANGE = re.compile(
        r"^\s*(?:please\s+)?(?:open|show(?:\s+me)?|go\s+to|switch\s+to|launch|view|load|directions?(?:\s+(?:to|for))?|route\s+to|wayfinding(?:\s+to)?|navigate\s+to)\b[\s,.:;!?-]*"
        r"(?:the\s+)?(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?|releas(?:e|es|ing)|book(?:\s+for|ing|s)?|report(?:ing|s)?"
        r"|throttl(?:e|ed|es|ing)|run\s+(?:a\s+)?(?:ghost|space\s+hoarding|hoarding)|ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|hoard(?:ing|er|ers|s)?"
        r"|assign(?:ing|ment|s)?|prep(?:are|aring|aration|ped|s)?|fix(?:ing)?|repair(?:ing)?|close|reopen|lock|unlock|reset)\b"
    )

    def _detect_ui_navigation(self, tenant_id: str, ql: str) -> Optional[Dict[str, Any]]:
        # Direct 3D twin command even if the leading verb was clipped or 'twin' was misheard
        if (
            re.search(r"\b(?:3[\s-]?d|three\s+d|free\s+d)\s+(?:architectural\s+)?(?:twin|view|map|campus|model|train|screen|spin|win|town)\b", ql)
            or re.search(r"\b(?:architectural|spatial|campus|treaty)\s+twin\b", ql)
            or re.fullmatch(r"(?:open\s+|show\s+|go\s+to\s+|view\s+|launch\s+)?(?:the\s+)?(?:3[\s-]?d|three\s+d|free\s+d)[.!?]*", ql.strip())
        ):
            return {"type": "switch_tab", "tab_id": "tab-spatial-stage5", "label": "3D Architectural Twin"}
        if not self._OPEN.search(ql) or re.search(r"\bmy\b", ql) or Rooms(self.store, tenant_id).named(ql):
            return None  # "show my timetable" and "show the timetable of A101" are questions
        for keywords, tab_id, label in self._TABS:
            if re.search(rf"\b(?:{'|'.join(map(re.escape, keywords))})s?\b", ql):
                return {"type": "switch_tab", "tab_id": tab_id, "label": label}
        return None

    @staticmethod
    def _mutating_action_tags(q: str) -> set:
        tags = set()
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

    def _conflicting_alternatives(self, rooms: Rooms, commands: List[str], here: Optional[Dict[str, Any]], at_door: bool) -> Optional[str]:
        """Speech recognition gives several versions of one sentence. If they name different rooms or changes, ask instead of guessing."""
        named: Dict[str, str] = {}
        codes, tags, elsewhere, nowhere = set(), set(), False, False
        for q in commands:
            change = reading.asked_change(q)
            found = rooms.named(q)
            named.update({room["space_id"]: room["code"] for room in found})
            if change in ("book", "cancel_booking"):  # other codes and numbers are times, courses and head counts
                continue
            tags |= self._mutating_action_tags(q)
            spoken_codes = reading.code_like(reading.spoken_codes(q))
            codes |= set(spoken_codes)
            if not change and not reading.asks_for_change(q):
                continue
            place = rooms.destination(q)
            other = None if found else rooms.other_place(place)
            if reading.THIS_ROOM.search(q) or (at_door and here and not found and not other and not spoken_codes and change != "prepare"):
                if here:
                    named[here["space_id"]] = here["code"]
                else:
                    nowhere = True
            elsewhere = elsewhere or bool(other) or (len(commands) > 1 and bool(found) and rooms.names_a_second_place(q, found[0]))
        if not any(reading.asks_for_change(q) for q in commands):
            return None
        again = "Please repeat one command with one room code."
        if len(named) > 1:
            return f"I heard different rooms ({', '.join(sorted(named.values()))}). {again}"
        if len(codes) > 1:
            return f"I heard different room codes ({', '.join(sorted(c.upper() for c in codes))}). {again}"
        if (nowhere and (named or codes)) or (elsewhere and (named or nowhere)):
            return f"I heard more than one place. {again}"
        if len(tags) > 1:
            return f"I heard more than one command. {again}"
        return None

    def _select_best_candidate(
        self,
        tenant_id: str,
        wake_word: str,
        transcript: str,
        alternatives: Optional[List[str]],
        require_wake_word: bool,
    ) -> Tuple[str, int, bool, Optional[str], str]:
        """Which of the heard versions to use: (text, personal data removed, wake word heard, which one, the command)."""
        heard: List[Tuple[str, int, bool, Optional[str], str]] = []
        for raw in dict.fromkeys([transcript, *(str(a or "").strip() for a in alternatives or [])]):
            if raw or not heard:
                scrubbed, redactions = scrub_personal_data(raw)
                heard.append((scrubbed, redactions, *strip_wake_word(scrubbed, wake_word)))
        commands = [reading.plain(h[4] or h[0]) for h in heard]
        is_change = [reading.asks_for_change(q) for q in commands]

        # One version says "do not", another tells to change something: do not.
        refused = next((h for h, q in zip(heard, commands, strict=True) if reading.is_refused(q)), None)
        if refused and any(is_change):
            return refused
        # A lower version never replaces a first one that is refused, changes something or names several rooms
        if refused is heard[0] or is_change[0] or len(reading.room_numbers(reading.spoken_codes(commands[0]))) > 1:
            return heard[0]

        rooms = Rooms(self.store, tenant_id)
        best, best_score = heard[0], -10_000
        for n, (version, q) in enumerate(zip(heard, commands, strict=True)):
            if (require_wake_word and not version[2]) or (n and is_change[n]):
                continue
            score = (0 if n == 0 else -1) + (20 if version[2] else 0) + 4 * bool(q)
            if self._detect_ui_navigation(tenant_id, q):
                score += 12
            elif DIRECTIONS.search(q) or re.search(r"\b(?:campus status|status briefing|daily briefing|campus summary)\b", q):
                score += 10
            score += 14 if rooms.named(q) else 6 if rooms.by_number(q) else 0
            if score > best_score:
                best, best_score = version, score
        return best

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
        email: Optional[str] = None,
    ) -> Dict[str, Any]:
        org = self.store._assert_tenant(tenant_id)
        tier = org.get("deployment_tier", "BYOC").upper()
        cfg = self.get_config(tenant_id, mask_secrets=True)
        wake_word = cfg.get("wake_word", DEFAULT_WAKE_WORD)

        if not cfg.get("enabled", True):
            raise ValueError("The voice assistant is switched off for this institution.")

        scrubbed_raw, pii_redactions, wake_detected, matched_wake, command_text = self._select_best_candidate(
            tenant_id, wake_word, transcript, alternatives, require_wake_word,
        )

        if require_wake_word and not wake_detected:
            return {
                "status": "IGNORED_NO_WAKE_WORD",
                "wake_word_detected": False,
                "expected_wake_word": wake_word,
                "tier": tier,
                "spoken_response": "",
                "response": "",
                "pii_redactions": pii_redactions,
            }

        if wake_detected and not command_text:
            greeting = "I am listening. How can I help?"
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
        ql = reading.plain(q)
        rooms = Rooms(self.store, tenant_id)
        at_door = source == "VOICE_KIOSK"
        here = self.store.spaces.get(space_id_context or "")
        here = here if here and here["tenant_id"] == tenant_id else None
        is_order = not (reading.is_question(ql) or reading.is_refused(ql) or reading.SECOND_THOUGHT.search(ql))
        commands = [reading.plain(strip_wake_word(str(c), wake_word)[2] or str(c)) for c in [transcript, *(alternatives or [])] if str(c or "").strip()]

        intent, response_text, ui_action, tool = "READ_ONLY_GUARD", "", None, ""
        done: Dict[str, Any] = {}
        nav_action = self._detect_ui_navigation(tenant_id, ql) if is_order else None
        if is_order and (self._OPEN_THEN_CHANGE.match(ql) or len(self._mutating_action_tags(ql)) > 1):
            response_text = f"I heard two commands in one sentence. Please say one at a time{rooms.such_as().replace('for example', 'for example release')}."
            tool = "voice_split_mutation_guard"
        elif nav_action:
            intent, ui_action, tool = "UI_NAVIGATION", nav_action, "ui_navigate"
            response_text = f"Opening {nav_action['label']}."
        elif is_order and allow_mutations and (conflict := self._conflicting_alternatives(rooms, commands, here, at_door)):
            response_text, tool = conflict, "voice_alternative_conflict_guard"
        else:
            done = self.copilot.reply(
                tenant_id, self._ops_role(role), q, email=email, space_id=space_id_context, at_door=at_door, only_read=not allow_mutations,
            )
            intent, response_text, ui_action = done["intent"], done["response"], done["ui_action"]
            if done["ai_copilot_mode"] == "COPILOT_DISABLED" and intent == "COPILOT_DELEGATED":
                intent, response_text = "ON_PREM_CPU_FALLBACK", f"CPU-only mode. {response_text}"
        tool_traces = done.get("tool_traces") or [{"tool": tool, "rbac_status": "ALLOWED"}]
        rbac_blocked = bool(done.get("refused"))
        refresh_state = bool(done.get("changed"))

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
            "needs_answer": bool(done.get("needs_answer")),
            "speak_responses": cfg.get("speak_responses", True),
            "speech_rate": cfg.get("speech_rate", 1.05),
        }

    @staticmethod
    def _ops_role(role: str) -> str:
        """Map org-level infra admins (PLATFORM_ADMIN / ON_PREM_ADMIN) to CENTRAL_ADMIN for space/voice ops."""
        return "CENTRAL_ADMIN" if role in ("PLATFORM_ADMIN", "ON_PREM_ADMIN") else role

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
                clean_text, redactions = scrub_personal_data(raw_text)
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

        clean_text, redactions = scrub_personal_data(raw_text)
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
