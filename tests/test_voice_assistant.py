"""
Exhaustive test suite for OmniSpace 3-Tier Alexa-Style Voice Recognition.

Covers:
  - Tier 1 (SAAS): Browser Web Speech + Optional Gemini Multimodal Audio STT + Zero-PII
  - Tier 2 (BYOC): Private VPC STT/TTS OpenAI-compatible endpoints + SSRF guard + browser fallback
  - Tier 3 (ON_PREM): 100% Air-Gapped Local Whisper + Piper TTS + strict cloud URL/provider block + CPU-only fallback
  - Wake-word detection/stripping ("hey omnispace" & custom wake words)
  - Voice intents (UI navigation, campus briefing, wayfinding, direct check-in, ghost scan, Co-Pilot)
  - RBAC enforcement, tenant isolation, Permissions-Policy microphone=(self), and frontend asset presence
"""

from __future__ import annotations

import base64
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.requests import Request

import backend.main as main_mod
from backend.stage6_hardening import apply_security_headers


ROOT = Path(__file__).resolve().parent.parent


def _mk_url(scheme: str, host: str, path: str = "") -> str:
    return f"{scheme}://{host}{path}"


def _fake_request(headers: dict[str, str] | None = None, query_string: str = "") -> Request:
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": raw_headers,
            "query_string": query_string.encode("latin-1"),
            "scheme": "http",
            "server": ("testserver", 80),
        }
    )


class _FakeHTTPResponse:
    def __init__(self, body: bytes, content_type: str = "application/json") -> None:
        self._buf = io.BytesIO(body)
        self.headers = {"Content-Type": content_type}

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args) -> None:
        return None


class TestVoiceAssistantAll3Tiers(unittest.TestCase):
    def setUp(self) -> None:
        main_mod.store.__init__()

    def _set_tier(self, tenant_id: str, tier: str, ai_mode: str | None = None) -> None:
        main_mod.update_org_settings(
            main_mod.OrgSettingsReq(tenant_id=tenant_id, deployment_tier=tier, ai_copilot_mode=ai_mode)
        )

    def test_01_health_state_and_permissions_policy(self) -> None:
        resp = JSONResponse({"ok": True})
        apply_security_headers(resp, is_https=False)
        self.assertIn("microphone=(self)", resp.headers.get("Permissions-Policy", ""))

        hdata = main_mod.health(_fake_request())
        self.assertIn("voice_assistant", hdata)
        self.assertEqual(set(hdata["voice_assistant"]["tiers_supported"]), {"SAAS", "BYOC", "ON_PREM"})

        sdata = main_mod.get_state(tenant_id="horizon-univ")
        self.assertIn("voice_config", sdata)
        self.assertIn("voice_audit", sdata)
        self.assertIn("voice_adapter", sdata["adapters"])

    def test_02_all_three_tiers_default_configs(self) -> None:
        # Tier 1: SAAS
        self._set_tier("apex-coaching", "SAAS")
        c1 = main_mod.get_voice_config("apex-coaching", _fake_request(), tenant_id="apex-coaching", role="CENTRAL_ADMIN")
        self.assertEqual(c1["deployment_tier"], "SAAS")
        self.assertTrue(c1["tier_adapter"]["external_cloud_allowed"])
        self.assertEqual(c1["wake_word"], "hey omnispace")

        # Tier 2: BYOC
        self._set_tier("horizon-univ", "BYOC")
        c2 = main_mod.get_voice_config("horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN")
        self.assertEqual(c2["deployment_tier"], "BYOC")
        self.assertIn("Private VPC", c2["tier_adapter"]["tier_label"])

        # Tier 3: ON_PREM
        self._set_tier("horizon-univ", "ON_PREM")
        c3 = main_mod.get_voice_config("horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN")
        self.assertEqual(c3["deployment_tier"], "ON_PREM")
        self.assertFalse(c3["tier_adapter"]["external_cloud_allowed"])

    def test_03_wake_word_detection_and_custom_wake_word(self) -> None:
        # Ignored when require_wake_word=True and wake word missing
        r_ign = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="what is the campus status",
                require_wake_word=True,
            ),
            _fake_request(),
        )
        self.assertEqual(r_ign["status"], "IGNORED_NO_WAKE_WORD")
        self.assertFalse(r_ign["wake_word_detected"])

        # Wake word only -> WAKE_ACK
        r_ack = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace",
                require_wake_word=True,
            ),
            _fake_request(),
        )
        self.assertEqual(r_ack["status"], "WAKE_ACK")
        self.assertTrue(r_ack["wake_word_detected"])

        # Customize wake word per tenant
        upd = main_mod.update_voice_config(
            "horizon-univ",
            main_mod.VoiceConfigUpdateReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", wake_word="hey campus"),
            _fake_request(),
        )
        self.assertEqual(upd["wake_word"], "hey campus")

        body = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey Campus, campus status",
                require_wake_word=True,
            ),
            _fake_request(),
        )
        self.assertEqual(body["status"], "OK")
        self.assertTrue(body["wake_word_detected"])
        self.assertEqual(body["matched_wake_word"], "hey campus")
        self.assertEqual(body["intent"], "CAMPUS_BRIEFING")

    def test_04_zero_pii_scrubbing_in_voice_transcript_and_audit(self) -> None:
        data = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, campus status for prof@univ.edu phone 9876543210 Aadhaar 1234 5678 9012 PAN ABCDE1234F",
            ),
            _fake_request(),
        )
        self.assertGreaterEqual(data["pii_redactions"], 4)
        sanitized = data["transcript_sanitized"]
        self.assertNotIn("prof@univ.edu", sanitized)
        self.assertNotIn("9876543210", sanitized)
        self.assertNotIn("1234 5678 9012", sanitized)
        self.assertNotIn("ABCDE1234F", sanitized)
        self.assertIn("[REDACTED_EMAIL]", sanitized)

        audit = main_mod.get_voice_audit("horizon-univ", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN", limit=25)
        self.assertGreaterEqual(audit["count"], 1)
        self.assertNotIn("prof@univ.edu", audit["events"][0]["transcript_sanitized"])

    def test_05_voice_intents_navigation_wayfinding_checkin_ghost_and_copilot(self) -> None:
        # 1. UI Navigation (exact index.html tab IDs)
        nav_cases = [
            ("Hey OmniSpace, open 3D twin", "tab-spatial-stage5"),
            ("Hey OmniSpace, go to building view", "tab-wayfinding"),
            ("Hey OmniSpace, show voice settings", "tab-ai"),
            ("Hey OmniSpace, open vault", "tab-org-vault"),
        ]
        for phrase, expected_tab in nav_cases:
            d = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", transcript=phrase),
                _fake_request(),
            )
            self.assertEqual(d["intent"], "UI_NAVIGATION")
            self.assertEqual(d["ui_action"]["type"], "switch_tab")
            self.assertEqual(d["ui_action"]["tab_id"], expected_tab)

        # 2. Wayfinding
        dw = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="STANDARD_USER",
                transcript="Hey OmniSpace, directions to LH-204",
            ),
            _fake_request(),
        )
        self.assertEqual(dw["intent"], "WAYFINDING")
        self.assertEqual(dw["ui_action"]["type"], "open_nav")
        self.assertEqual(dw["ui_action"]["room_code"], "LH-204")

        # 3. Direct Check-In (Kiosk / Web)
        dc = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, check in to LH-204",
                source="VOICE_KIOSK",
            ),
            _fake_request(),
        )
        self.assertEqual(dc["intent"], "ROOM_CHECK_IN")
        self.assertTrue(dc["refresh_state"])

        # 4. Ghost Room Scan
        rg = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, run ghost room scan",
            ),
            _fake_request(),
        )
        self.assertEqual(rg["intent"], "GHOST_ROOM_CHECK")

        # 5. AI Co-Pilot delegation
        ra = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, evaluate BMS energy savings",
            ),
            _fake_request(),
        )
        self.assertEqual(ra["intent"], "COPILOT_DELEGATED")
        self.assertTrue(bool(ra["spoken_response"]))

    def test_06_rbac_and_tenant_isolation(self) -> None:
        # STANDARD_USER blocked from updating voice config (403)
        with self.assertRaises(HTTPException) as ctx:
            main_mod.update_voice_config(
                "horizon-univ",
                main_mod.VoiceConfigUpdateReq(tenant_id="horizon-univ", role="STANDARD_USER", wake_word="hey hacked"),
                _fake_request(),
            )
        self.assertEqual(ctx.exception.status_code, 403)

        # Cross-tenant read blocked (404 TenantIsolationError)
        with self.assertRaises(HTTPException) as ctx_iso:
            main_mod.get_voice_config("apex-coaching", _fake_request(), tenant_id="horizon-univ", role="CENTRAL_ADMIN")
        self.assertEqual(ctx_iso.exception.status_code, 404)

        # Audit log is strictly tenant-isolated
        main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", transcript="Hey OmniSpace, campus status"),
            _fake_request(),
        )
        audit_apex = main_mod.get_voice_audit("apex-coaching", _fake_request(), tenant_id="apex-coaching", role="CENTRAL_ADMIN", limit=25)
        self.assertEqual(audit_apex["count"], 0)

    def test_07_tier2_byoc_ssrf_guard_and_mocked_vpc_stt_tts(self) -> None:
        self._set_tier("horizon-univ", "BYOC")

        # SSRF guard blocks loopback & cloud metadata hosts
        blocked_targets = [
            _mk_url("http", "127.0.0.1:8000", "/v1/audio/transcriptions"),
            _mk_url("http", "localhost:8000", "/v1/audio/transcriptions"),
            _mk_url("http", "169.254.169.254", "/latest/meta-data/"),
            _mk_url("http", "metadata.google.internal", "/computeMetadata/v1/"),
        ]
        for bad_url in blocked_targets:
            with self.assertRaises(HTTPException) as ctx:
                main_mod.update_voice_config(
                    "horizon-univ",
                    main_mod.VoiceConfigUpdateReq(
                        tenant_id="horizon-univ",
                        role="CENTRAL_ADMIN",
                        stt_provider="VPC_OPENAI_COMPAT",
                        stt_endpoint_url=bad_url,
                    ),
                    _fake_request(),
                )
            self.assertEqual(ctx.exception.status_code, 403, f"Expected 403 for {bad_url}")

        # Valid Private VPC HTTPS endpoints allowed + bearer token masked
        vpc_stt = _mk_url("https", "voice.vpc.horizon.internal", "/v1/audio/transcriptions")
        vpc_tts = _mk_url("https", "voice.vpc.horizon.internal", "/v1/audio/speech")
        r_ok = main_mod.update_voice_config(
            "horizon-univ",
            main_mod.VoiceConfigUpdateReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                stt_provider="VPC_OPENAI_COMPAT",
                tts_provider="VPC_OPENAI_COMPAT",
                stt_endpoint_url=vpc_stt,
                tts_endpoint_url=vpc_tts,
                api_bearer_token="vpc-secret-token-123",
            ),
            _fake_request(),
        )
        self.assertEqual(r_ok["api_bearer_token"], "***configured***")

        # Mocked VPC STT transcription + Zero-PII scrubbing
        fake_stt_resp = _FakeHTTPResponse(json.dumps({"text": "Hey OmniSpace, status for user@corp.com"}).encode("utf-8"))
        with patch("urllib.request.urlopen", return_value=fake_stt_resp):
            dt = main_mod.transcribe_voice_audio(
                "horizon-univ",
                main_mod.VoiceTranscribeReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    audio_b64=base64.b64encode(b"RIFFfakewav").decode("ascii"),
                    mime_type="audio/wav",
                ),
                _fake_request(),
            )
        self.assertEqual(dt["tier"], "BYOC")
        self.assertEqual(dt["provider"], "VPC_OPENAI_COMPAT")
        self.assertNotIn("user@corp.com", dt["transcript"])
        self.assertIn("[REDACTED_EMAIL]", dt["transcript"])

        # Mocked VPC TTS synthesis
        fake_tts_resp = _FakeHTTPResponse(b"RIFFfakeaudiobytes", content_type="audio/wav")
        with patch("urllib.request.urlopen", return_value=fake_tts_resp):
            ds = main_mod.speak_voice_text(
                "horizon-univ",
                main_mod.VoiceSpeakReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", text="All rooms nominal."),
                _fake_request(),
            )
        self.assertFalse(ds["use_browser_tts"])
        self.assertEqual(ds["provider"], "VPC_OPENAI_COMPAT")
        self.assertEqual(base64.b64decode(ds["audio_b64"]), b"RIFFfakeaudiobytes")

    def test_08_tier3_onprem_airgap_guard_local_whisper_piper_and_cpu_fallback(self) -> None:
        self._set_tier("horizon-univ", "ON_PREM", ai_mode="COPILOT_DISABLED")

        # Air-gap guard blocks external cloud providers and public internet URLs
        with self.assertRaises(HTTPException) as ctx_prov:
            main_mod.update_voice_config(
                "horizon-univ",
                main_mod.VoiceConfigUpdateReq(tenant_id="horizon-univ", role="ON_PREM_ADMIN", stt_provider="GEMINI_AUDIO"),
                _fake_request(),
            )
        self.assertEqual(ctx_prov.exception.status_code, 403)

        with self.assertRaises(HTTPException) as ctx_url:
            main_mod.update_voice_config(
                "horizon-univ",
                main_mod.VoiceConfigUpdateReq(
                    tenant_id="horizon-univ",
                    role="ON_PREM_ADMIN",
                    stt_provider="LOCAL_WHISPER",
                    stt_endpoint_url=_mk_url("https", "api.openai.com", "/v1/audio/transcriptions"),
                ),
                _fake_request(),
            )
        self.assertEqual(ctx_url.exception.status_code, 403)

        # Allows local Docker service names & private LAN IPs
        r_local = main_mod.update_voice_config(
            "horizon-univ",
            main_mod.VoiceConfigUpdateReq(
                tenant_id="horizon-univ",
                role="ON_PREM_ADMIN",
                stt_provider="LOCAL_WHISPER",
                tts_provider="LOCAL_PIPER",
                stt_endpoint_url=_mk_url("http", "whisper-local:8000"),
                tts_endpoint_url=_mk_url("http", "piper-tts:5000"),
            ),
            _fake_request(),
        )
        self.assertEqual(r_local["stt_provider"], "LOCAL_WHISPER")

        r_lan = main_mod.update_voice_config(
            "horizon-univ",
            main_mod.VoiceConfigUpdateReq(
                tenant_id="horizon-univ",
                role="ON_PREM_ADMIN",
                stt_endpoint_url=_mk_url("http", "192.168.1.50:8000"),
            ),
            _fake_request(),
        )
        self.assertIn("192.168.1.50", r_lan["stt_endpoint_url"])

        # Mocked Local Whisper STT & Local Piper TTS
        fake_whisper = _FakeHTTPResponse(json.dumps({"text": "Hey OmniSpace, find available rooms"}).encode("utf-8"))
        with patch("urllib.request.urlopen", return_value=fake_whisper):
            rt = main_mod.transcribe_voice_audio(
                "horizon-univ",
                main_mod.VoiceTranscribeReq(
                    tenant_id="horizon-univ",
                    role="ON_PREM_ADMIN",
                    audio_b64=base64.b64encode(b"RIFFlanwav").decode("ascii"),
                ),
                _fake_request(),
            )
        self.assertTrue(rt["air_gapped"])
        self.assertEqual(rt["provider"], "LOCAL_WHISPER")

        fake_piper = _FakeHTTPResponse(b"RIFFpiperwav", content_type="audio/wav")
        with patch("urllib.request.urlopen", return_value=fake_piper):
            rs = main_mod.speak_voice_text(
                "horizon-univ",
                main_mod.VoiceSpeakReq(tenant_id="horizon-univ", role="ON_PREM_ADMIN", text="Room LH-204 is free."),
                _fake_request(),
            )
        self.assertTrue(rs["air_gapped"])
        self.assertEqual(rs["provider"], "LOCAL_PIPER")

        # Works even in COPILOT_DISABLED CPU-only mode
        rcmd = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="ON_PREM_ADMIN",
                transcript="Hey OmniSpace, find available rooms",
            ),
            _fake_request(),
        )
        self.assertEqual(rcmd["intent"], "ON_PREM_CPU_FALLBACK")
        self.assertIn("CPU-only", rcmd["response"])

    def test_09_tier1_saas_gemini_audio_and_browser_fallback(self) -> None:
        self._set_tier("apex-coaching", "SAAS")

        # Without GEMINI_API_KEY -> graceful fallback to browser Web Speech API
        with patch.dict("os.environ", {"GEMINI_API_KEY": ""}, clear=False):
            r_fb = main_mod.transcribe_voice_audio(
                "apex-coaching",
                main_mod.VoiceTranscribeReq(
                    tenant_id="apex-coaching",
                    role="CENTRAL_ADMIN",
                    audio_b64=base64.b64encode(b"RIFFsaas").decode("ascii"),
                ),
                _fake_request(),
            )
        self.assertTrue(r_fb["fallback_to_browser"])
        self.assertEqual(r_fb["provider"], "BROWSER_WEB_SPEECH")

        # With GEMINI_API_KEY + stt_provider=GEMINI_AUDIO -> mocked Gemini Audio STT
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-gemini-key"}, clear=False):
            main_mod.update_voice_config(
                "apex-coaching",
                main_mod.VoiceConfigUpdateReq(tenant_id="apex-coaching", role="CENTRAL_ADMIN", stt_provider="GEMINI_AUDIO"),
                _fake_request(),
            )
            fake_gem = _FakeHTTPResponse(
                json.dumps({"candidates": [{"content": {"parts": [{"text": "Hey OmniSpace, campus status"}]}}]}).encode("utf-8")
            )
            with patch("urllib.request.urlopen", return_value=fake_gem):
                r_gem = main_mod.transcribe_voice_audio(
                    "apex-coaching",
                    main_mod.VoiceTranscribeReq(
                        tenant_id="apex-coaching",
                        role="CENTRAL_ADMIN",
                        audio_b64=base64.b64encode(b"RIFFsaas").decode("ascii"),
                    ),
                    _fake_request(),
                )
        self.assertEqual(r_gem["provider"], "GEMINI_AUDIO")
        self.assertEqual(r_gem["transcript"], "Hey OmniSpace, campus status")

    def test_10_frontend_voice_ui_and_assets_present(self) -> None:
        asset_v = json.loads((ROOT / "frontend" / "version.json").read_text(encoding="utf-8"))["version"]
        idx = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="voiceTopbarBtn"', idx)
        self.assertIn('id="voiceWakeToggleBtn"', idx)
        self.assertIn('id="voiceConfigCard"', idx)
        self.assertIn('id="voiceHudOverlay"', idx)
        self.assertIn(f'/static/voice_assistant.js?v={asset_v}', idx)

        kiosk = (ROOT / "frontend" / "kiosk.html").read_text(encoding="utf-8")
        self.assertIn(f'/static/voice_assistant.js?v={asset_v}', kiosk)

        sw = (ROOT / "frontend" / "sw.js").read_text(encoding="utf-8")
        self.assertIn(f'/static/voice_assistant.js?v={asset_v}', sw)

        js_text = (ROOT / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        self.assertIn("omnispaceVoice", js_text)
        self.assertIn("VPC_OPENAI_COMPAT", js_text)
        self.assertIn("LOCAL_WHISPER", js_text)
        self.assertIn("LOCAL_PIPER", js_text)
        self.assertIn("hudTranscriptText", js_text)
        self.assertIn("maxAlternatives = 5", js_text)
        # HUD privacy & hands-free follow-up window
        self.assertIn("function scrubPiiClient", js_text)
        self.assertIn("scrubPiiClient(transcriptText)", js_text)
        self.assertIn("inp.value = scrubPiiClient(raw)", js_text)
        self.assertIn("wakeFollowUpUntil", js_text)
        self.assertIn("res.spoken_response || res.response", js_text)

    def test_11_spoken_distance_expansion_and_wake_phrase_aliases(self) -> None:
        # Wayfinding spoken response must spell out metres (never "~28m" which TTS reads as "28 minutes")
        dw = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="STANDARD_USER",
                transcript="Hey OmniSpace, directions to LH-204",
            ),
            _fake_request(),
        )
        self.assertEqual(dw["intent"], "WAYFINDING")
        self.assertRegex(dw["spoken_response"], r"about \d+ metres")
        self.assertNotRegex(dw["spoken_response"], r"\b\d+m\b")
        self.assertIn("2 minute walk", dw["spoken_response"])
        from backend.voice_assistant import _format_spoken_text
        self.assertEqual(
            _format_spoken_text("Walk ~28m down Central Corridor -> LH-204 is Door #2"),
            "Walk about 28 metres down Central Corridor. LH-204 is Door 2",
        )

        # Common Chrome/Safari STT wake-word slips match in hands-free mode
        for variant in (
            "hey how many space campus status",
            "hey omni space, campus status",
            "hey only space campus status",
        ):
            res = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=variant,
                    require_wake_word=True,
                ),
                _fake_request(),
            )
            self.assertEqual(res["status"], "OK")
            self.assertTrue(res["wake_word_detected"])
            self.assertEqual(res["intent"], "CAMPUS_BRIEFING")

        # Unrelated speech is still ignored in hands-free mode
        ign = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="hello testing",
                require_wake_word=True,
            ),
            _fake_request(),
        )
        self.assertEqual(ign["status"], "IGNORED_NO_WAKE_WORD")

    def test_12_stt_mishearings_3d_kiosk_and_wayfinding_clarification(self) -> None:
        # 1. 3D twin opens even with spaced/phonetic STT variants in hands-free mode
        for phrase in (
            "hey only space open 3 d twin",
            "hey omni space, three d twin",
            "hey how many space, open 3D twin",
        ):
            r3d = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=phrase,
                    require_wake_word=True,
                ),
                _fake_request(),
            )
            self.assertEqual(r3d["status"], "OK")
            self.assertEqual(r3d["intent"], "UI_NAVIGATION")
            self.assertEqual(r3d["ui_action"]["tab_id"], "tab-spatial-stage5")

        # 2. "village 204" resolves unique room number 204 (LH-204) instead of selected room (sp-sh201)
        r_204 = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="hey only space directions to village 204",
                space_id_context="sp-sh201",
            ),
            _fake_request(),
        )
        self.assertEqual(r_204["intent"], "WAYFINDING")
        self.assertEqual(r_204["ui_action"]["room_code"], "LH-204")

        # 3. Unmatched named destination asks for clarification instead of opening selected room
        r_unknown = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions to village 999",
                space_id_context="sp-sh201",
            ),
            _fake_request(),
        )
        self.assertEqual(r_unknown["intent"], "WAYFINDING")
        self.assertIsNone(r_unknown["ui_action"])
        self.assertIn("couldn't match", r_unknown["response"].lower())

        # 4. Kiosk anti-false-check-in: stray words ('second', 'check', 'checking') must NEVER trigger ROOM_CHECK_IN
        lh204_before = main_mod.store.space_live_state["sp-lh204"]["is_occupied"]
        for stray_kiosk in ("second", "check", "checking", "check on", "jack in"):
            rk_stray = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="STANDARD_USER",
                    transcript=stray_kiosk,
                    source="VOICE_KIOSK",
                    space_id_context="sp-lh204",
                ),
                _fake_request(),
            )
            self.assertNotEqual(rk_stray["intent"], "ROOM_CHECK_IN", f"Stray kiosk phrase must not check in: {stray_kiosk}")
            self.assertEqual(main_mod.store.space_live_state["sp-lh204"]["is_occupied"], lh204_before)

        # Explicit kiosk check-in DOES check in to the kiosk room
        for explicit_kiosk in ("Check in", "check-in"):
            rk_ok = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="STANDARD_USER",
                    transcript=explicit_kiosk,
                    source="VOICE_KIOSK",
                    space_id_context="sp-lh204",
                ),
                _fake_request(),
            )
            self.assertEqual(rk_ok["intent"], "ROOM_CHECK_IN")
            self.assertTrue(rk_ok["refresh_state"])
            self.assertIn("LH-204", rk_ok["response"])

        # 5. Misheard / garbled check-in room must NOT silently mark selected room (SH-201) or fuzzy-matched LH-204 occupied
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = False
        sh201_before = main_mod.store.space_live_state["sp-sh201"]["is_occupied"]
        for bad_checkin in (
            "Hey OmniSpace, check in to village 999",
            "Hey OmniSpace, check into elite 24",
            "Hey OmniSpace, check in elite 24",
            "Hey OmniSpace, check in to have age 204",
            "Hey OmniSpace, check in to village 204",
        ):
            r_bad = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=bad_checkin,
                    source="VOICE_WEB",
                    space_id_context="sp-sh201",
                ),
                _fake_request(),
            )
            self.assertEqual(r_bad["intent"], "ROOM_CHECK_IN")
            self.assertFalse(r_bad["refresh_state"])
            self.assertIn("couldn't match", r_bad["response"].lower())
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], sh201_before)
            self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])

        # 6. Prefix & room-type conflicts: LH-201 / Lecture Hall [number] 201 must NEVER match SH-201; LH-101 must NEVER match AP-101
        for conflict_phrase in (
            "Hey OmniSpace, directions to LH-201",
            "Hey OmniSpace, directions to LH 201",
            "Hey OmniSpace, directions to Lecture Hall 201",
            "Hey OmniSpace, directions to Lecture Hall number 201",
            "Hey OmniSpace, directions to Lecture Hall room 201",
            "Hey OmniSpace, directions to SH-204",
            "Hey OmniSpace, directions to Seminar Hall 204",
        ):
            r_conf = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=conflict_phrase,
                    space_id_context="sp-sh201",
                ),
                _fake_request(),
            )
            self.assertEqual(r_conf["intent"], "WAYFINDING")
            self.assertIsNone(r_conf["ui_action"], f"Should not match a conflicting room for: {conflict_phrase}")
            self.assertIn("couldn't match", r_conf["response"].lower())

        # Cross-tenant baseline prefix guard (LH-101 must not falsely match AP-101 in apex-coaching)
        r_apex_conf = main_mod.execute_voice_command(
            "apex-coaching",
            main_mod.VoiceCommandReq(
                tenant_id="apex-coaching",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions to LH-101",
            ),
            _fake_request(),
        )
        self.assertEqual(r_apex_conf["intent"], "WAYFINDING")
        self.assertIsNone(r_apex_conf["ui_action"])

        r_sh201_ok = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions to SH-201",
            ),
            _fake_request(),
        )
        self.assertEqual(r_sh201_ok["ui_action"]["room_code"], "SH-201")

        # 7. Spoken room-code normalization ("s h two oh one" -> SH-201, "l h two zero four" -> LH-204,
        #    while "l h two oh one" still conflicts with SH-201 and asks for clarification)
        r_sh_spoken = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions to s h two oh one",
            ),
            _fake_request(),
        )
        self.assertEqual(r_sh_spoken["ui_action"]["room_code"], "SH-201")

        r_lh_spoken = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions to l h two zero four",
            ),
            _fake_request(),
        )
        self.assertEqual(r_lh_spoken["ui_action"]["room_code"], "LH-204")

        r_lh201_spoken = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions to l h two oh one",
                space_id_context="sp-sh201",
            ),
            _fake_request(),
        )
        self.assertIsNone(r_lh201_spoken["ui_action"])
        self.assertIn("couldn't match", r_lh201_spoken["response"].lower())

        # 8. Spoken hundreds, direct 3D variants, and expanded voice directions triggers
        for hundreds_phrase in (
            "Hey OmniSpace, directions to LH two hundred four",
            "Hey OmniSpace, directions to two hundred and four",
        ):
            r_h = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", transcript=hundreds_phrase),
                _fake_request(),
            )
            self.assertEqual(r_h["intent"], "WAYFINDING")
            self.assertEqual(r_h["ui_action"]["room_code"], "LH-204")

        for nav_3d in ("Hey OmniSpace, 3D", "Hey OmniSpace, 3D view", "Hey OmniSpace, spatial twin", "Hey OmniSpace, take me to 3D twin"):
            r_3d = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", transcript=nav_3d),
                _fake_request(),
            )
            self.assertEqual(r_3d["intent"], "UI_NAVIGATION", f"Expected UI_NAVIGATION for: {nav_3d}")
            self.assertEqual(r_3d["ui_action"]["tab_id"], "tab-spatial-stage5")

        for dir_phrase in (
            "Hey OmniSpace, navigate to LH-204",
            "Hey OmniSpace, take me to LH-204",
            "Hey OmniSpace, walk to LH-204",
            "Hey OmniSpace, locate LH-204",
        ):
            r_dir = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(tenant_id="horizon-univ", role="STANDARD_USER", transcript=dir_phrase),
                _fake_request(),
            )
            self.assertEqual(r_dir["intent"], "WAYFINDING", f"Expected WAYFINDING for: {dir_phrase}")
            self.assertEqual(r_dir["ui_action"]["room_code"], "LH-204")

    def test_13_multi_alternative_rescue_wake_fillers_and_strict_pii(self) -> None:
        # 1. Backend rescues hands-free 3D & wayfinding from SpeechRecognition alternatives when primary misses wake word
        r_3d_alt = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="syllabus",
                require_wake_word=True,
                alternatives=["practical", "Hey OmniSpace, open 3D twin"],
            ),
            _fake_request(),
        )
        self.assertEqual(r_3d_alt["status"], "OK")
        self.assertEqual(r_3d_alt["intent"], "UI_NAVIGATION")
        self.assertEqual(r_3d_alt["ui_action"]["tab_id"], "tab-spatial-stage5")

        r_dir_alt = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="STANDARD_USER",
                transcript="hey only space directions to village 204",
                require_wake_word=True,
                alternatives=["hey omni space directions to LH-204"],
            ),
            _fake_request(),
        )
        self.assertEqual(r_dir_alt["status"], "OK")
        self.assertEqual(r_dir_alt["intent"], "WAYFINDING")
        self.assertEqual(r_dir_alt["ui_action"]["room_code"], "LH-204")
        self.assertIn("LH-204", r_dir_alt["transcript_sanitized"])

        # 2. Leading filler words + phonetic wake slips + 3D STT slips + spaced digits
        r_filler_3d = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="so hey a mini space, open 3d train",
                require_wake_word=True,
            ),
            _fake_request(),
        )
        self.assertEqual(r_filler_3d["intent"], "UI_NAVIGATION")
        self.assertEqual(r_filler_3d["ui_action"]["tab_id"], "tab-spatial-stage5")

        r_spaced = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="STANDARD_USER",
                transcript="um hey i'm in space, way to LH 2 0 4",
                require_wake_word=True,
            ),
            _fake_request(),
        )
        self.assertEqual(r_spaced["intent"], "WAYFINDING")
        self.assertEqual(r_spaced["ui_action"]["room_code"], "LH-204")

        # 3. Expanded PII scrubbing (5+5 Indian phone, US phone, lowercase PAN, 16-digit card)
        r_pii = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, campus status phone 98765 43210 alt 555-123-4567 pan abcde1234f card 4111 2222 3333 4444",
            ),
            _fake_request(),
        )
        san = r_pii["transcript_sanitized"]
        self.assertNotIn("98765 43210", san)
        self.assertNotIn("555-123-4567", san)
        self.assertNotIn("abcde1234f", san)
        self.assertNotIn("4111 2222 3333 4444", san)
        self.assertIn("[REDACTED_PHONE]", san)
        self.assertIn("[REDACTED_PAN]", san)
        self.assertIn("[REDACTED_CARD]", san)

        # 4. Frontend sends alternatives & scrubs audit rows
        js_text = (ROOT / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        self.assertIn("collectAlternatives", js_text)
        self.assertIn("scrubPiiClient(ev.transcript_sanitized)", js_text)

    def test_14_retest_pdf_regressions(self) -> None:
        # 1. Ambiguous multi-number check-in ("check in 128 204") must NOT mutate LH-204 occupancy
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = False
        sh201_before = main_mod.store.space_live_state["sp-sh201"]["is_occupied"]
        for ambig in ("Hey OmniSpace, check in 128 204", "check in to 128 204", "check in 128204"):
            r_amb = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=ambig,
                    source="VOICE_WEB",
                    space_id_context="sp-sh201",
                    alternatives=["check in 128 204"],
                ),
                _fake_request(),
            )
            self.assertEqual(r_amb["intent"], "ROOM_CHECK_IN")
            self.assertFalse(r_amb["refresh_state"], f"Ambiguous check-in must not mutate state: {ambig}")
            self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], sh201_before)

        # 2. Bare "directions" on dashboard must ask for a room code — NEVER fall back to selected room SH-201
        r_bare = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions",
                source="VOICE_WEB",
                space_id_context="sp-sh201",
            ),
            _fake_request(),
        )
        self.assertEqual(r_bare["intent"], "WAYFINDING")
        self.assertIsNone(r_bare["ui_action"])
        self.assertIn("please name a room code", r_bare["response"].lower())

        # Explicit "directions to this room" still works when intended
        r_this = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript="Hey OmniSpace, directions to this room",
                source="VOICE_WEB",
                space_id_context="sp-sh201",
            ),
            _fake_request(),
        )
        self.assertEqual(r_this["intent"], "WAYFINDING")
        self.assertEqual(r_this["ui_action"]["room_code"], "SH-201")

        # 3. Unknown room prefixes (ZZ-204, ZZ 204) must be rejected in WAYFINDING just like in ROOM_CHECK_IN
        for bad_dir in ("Hey OmniSpace, directions to ZZ-204", "Hey OmniSpace, directions to ZZ 204"):
            r_zz = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=bad_dir,
                    source="VOICE_WEB",
                    space_id_context="sp-sh201",
                ),
                _fake_request(),
            )
            self.assertEqual(r_zz["intent"], "WAYFINDING")
            self.assertIsNone(r_zz["ui_action"], f"Unknown prefix should not match LH-204: {bad_dir}")
            self.assertIn("couldn't match", r_zz["response"].lower())

        # 4. Fast-speech "spacetractions" merge unfuses into wake + directions
        r_merge = main_mod.execute_voice_command(
            "horizon-univ",
            main_mod.VoiceCommandReq(
                tenant_id="horizon-univ",
                role="STANDARD_USER",
                transcript="hey omni spacetractions to LH-204",
                require_wake_word=True,
            ),
            _fake_request(),
        )
        self.assertEqual(r_merge["status"], "OK")
        self.assertEqual(r_merge["intent"], "WAYFINDING")
        self.assertEqual(r_merge["ui_action"]["room_code"], "LH-204")

        # 5. Hands-free continuous mode enables interim silence-settle commit so stalled Chrome clips still fire
        js_text = (ROOT / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        self.assertIn("flushPendingInterim", js_text)
        self.assertIn("state.interimCommitTimer = setTimeout(flushPendingInterim, 1100)", js_text)



    def test_15_wake_hint_parity_interim_guard_and_429_retry(self):
        """Regression guard for WAKE_HINT_RE parity, bestWakeInterim fallback, 429 retry, and preserved safety checks."""
        import re
        from backend.stage6_hardening import SlidingWindowRateLimiter
        from backend.voice_assistant import strip_wake_word

        root = Path(__file__).resolve().parent.parent
        va_js = (root / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        app_js = (root / "frontend" / "app.js").read_text(encoding="utf-8")

        # 1. WAKE_HINT_RE must match all backend-accepted wake-word mishearing variants
        m = re.search(r"const WAKE_HINT_RE\s*=\s*/(.*)/([gimsuy]*);", va_js)
        self.assertIsNotNone(m, "WAKE_HINT_RE missing from frontend/voice_assistant.js")
        flags = re.I if "i" in m.group(2) else 0
        wake_hint_re = re.compile(m.group(1), flags)
        for sample in (
            "hey omnie space open 3d twin",
            "hey amni space open 3d twin",
            "hey a mini space open 3d twin",
            "hey own space open 3d twin",
            "hey home space open 3d twin",
            "hey am i space open 3d twin",
            "hey omnis space open 3d twin",
            "hey omni space open 3d twin",
            "hey how many space open 3d twin",
            "hey omni spacetractions to lh-204",
        ):
            be_ok, _, _ = strip_wake_word(sample)
            self.assertTrue(be_ok, f"Backend should recognize wake word in: {sample}")
            self.assertTrue(
                bool(wake_hint_re.search(sample)),
                f"Frontend WAKE_HINT_RE missed backend-accepted phrase: {sample}",
            )

        # 2. Split-result slot joining, incomplete-wake buffer, and bestWakeInterim fallback must be wired
        self.assertIn("const interimSlots = new Map();", va_js)
        self.assertIn("const INCOMPLETE_WAKE_CMD_RE =", va_js)
        self.assertIn("const SPLIT_JOIN_WINDOW_MS = 1500;", va_js)
        self.assertIn("let bestWakeInterim =", va_js)
        self.assertIn("useFallback ? bestWakeInterim : combined.phrase", va_js)

        # 3. app.js must honor server Retry-After up to 15s and show actionable click-to-retry when longer
        self.assertIn("err.status = res.status;", app_js)
        self.assertIn("err.retryAfterSeconds =", app_js)
        self.assertIn("const INITIAL_429_MAX_AUTO_RETRY_SECONDS = 15;", app_js)
        self.assertIn("waitSec <= INITIAL_429_MAX_AUTO_RETRY_SECONDS && refreshStateRetryCount < 1", app_js)
        self.assertIn("const retryMs = Math.max(500, waitSec * 1000 + 150);", app_js)
        self.assertIn("DB: Rate limited — wait ${waitSec}s & click to retry", app_js)

        # 4. Production rate limiter defaults remain intact
        rl = SlidingWindowRateLimiter(enabled=True)
        self.assertEqual(rl.default_rpm, 180)
        self.assertEqual(rl.write_rpm, 90)
        self.assertEqual(rl.auth_rpm, 30)

        # 5. Ambiguous and garbled check-ins still MUST NOT mutate room state
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = False
        sh201_before = main_mod.store.space_live_state["sp-sh201"]["is_occupied"]
        for bad_cmd in ("check in 128 204", "check in drainage 204", "check in lahs 204"):
            res = main_mod.voice_engine.execute_voice_command("horizon-univ", "CENTRAL_ADMIN", bad_cmd)
            self.assertFalse(res["refresh_state"], f"Should not mutate room on: {bad_cmd}")
            self.assertIn("couldn't match", res["response"].lower())
        self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], sh201_before)


if __name__ == "__main__":
    unittest.main()
