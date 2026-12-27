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
import os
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
        with patch("backend.outbound.urlopen", return_value=fake_stt_resp):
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
        with patch("backend.outbound.urlopen", return_value=fake_tts_resp):
            ds = main_mod.speak_voice_text(
                "horizon-univ",
                main_mod.VoiceSpeakReq(tenant_id="horizon-univ", role="CENTRAL_ADMIN", text="All rooms nominal."),
                _fake_request(),
            )
        self.assertFalse(ds["use_browser_tts"])
        self.assertEqual(ds["provider"], "VPC_OPENAI_COMPAT")
        self.assertEqual(base64.b64decode(ds["audio_b64"]), b"RIFFfakeaudiobytes")

    def test_07b_the_voice_key_does_not_follow_a_new_address(self) -> None:
        self._set_tier("horizon-univ", "BYOC")

        def save(**settings) -> str:
            main_mod.voice_engine.update_config("horizon-univ", "CENTRAL_ADMIN", settings)
            kept = main_mod.store.voice_configs["horizon-univ"]["api_bearer_token"]
            self.assertTrue(not kept or kept["encrypted"])
            return main_mod.voice_engine.get_config("horizon-univ", mask_secrets=False)["api_bearer_token"]

        first = "https://voice.vpc.horizon.internal/v1"
        self.assertEqual(save(stt_endpoint_url=first, api_bearer_token="vpc-secret"), "vpc-secret")
        self.assertEqual(save(tts_endpoint_url="https://voice.vpc.horizon.internal/speech", language="en-IN"), "vpc-secret")  # the same server
        self.assertEqual(save(stt_endpoint_url="https://elsewhere.example.internal/v1"), "")
        self.assertEqual(save(stt_endpoint_url=first, api_bearer_token="new"), "new")

    @patch.dict(os.environ, {"DEPLOY_MODE": "onprem"})  # the voice servers stand in the institution's own network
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
        with patch("backend.outbound.urlopen", return_value=fake_whisper):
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
        with patch("backend.outbound.urlopen", return_value=fake_piper):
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
        chosen = patch.dict(main_mod.store.organizations["apex-coaching"], {"ai_copilot_mode": "GEMINI_FREE_API"})  # by its admin
        with chosen, patch.dict("os.environ", {"GEMINI_API_KEY": "test-gemini-key"}, clear=False):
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
        # Directions name the floor, side and door, and never a distance nobody measured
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
        self.assertIn("door 1 on the left", dw["spoken_response"])
        self.assertNotRegex(dw["spoken_response"], r"\b\d+ ?m(etres)?\b")
        self.assertIn("2 minute walk", dw["spoken_response"])
        # "~28m" must be spoken as metres, not minutes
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

        # Explicit check-in by staff at the kiosk DOES check in to the kiosk room (a student scans the door code instead)
        for explicit_kiosk in ("Check in", "check-in"):
            rk_ok = main_mod.execute_voice_command(
                "horizon-univ",
                main_mod.VoiceCommandReq(
                    tenant_id="horizon-univ",
                    role="INSTRUCTOR",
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
        self.assertIn("state.interimCommitTimer = setTimeout(() => flushPendingInterim(false), 1100)", js_text)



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

        # 2. Split-result slot joining, read-only incomplete-wake buffer, and cancellation/mutation guards must be wired
        self.assertIn("const interimSlots = new Map();", va_js)
        self.assertIn("const INCOMPLETE_WAKE_CMD_RE =", va_js)
        self.assertIn("function isTakenBack(txt)", va_js)
        self.assertIn("const MUTATING_VOICE_CMD_RE =", va_js)
        self.assertIn("const SPLIT_JOIN_WINDOW_MS = 1500;", va_js)
        self.assertNotIn("bestWakeInterim", va_js)

        # 3. app.js must coordinate all refreshState paths under Retry-After cooldown up to 15s
        self.assertIn("err.status = res.status;", app_js)
        self.assertIn("err.retryAfterSeconds =", app_js)
        self.assertIn("const INITIAL_429_MAX_AUTO_RETRY_SECONDS = 15;", app_js)
        self.assertIn("let refreshStateBlockedUntil = 0;", app_js)
        self.assertIn("if (refreshStateBlockedUntil > now)", app_js)
        self.assertIn("Too many requests. Wait ${remainingSec}s, then press here", app_js)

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



    def test_16_behavioral_stale_mutation_cross_split_and_429_coordination(self):
        """End-to-end JS+backend behavioral regressions for stale revisions, cancellations, cross-split mutations, restarts, late finals, independent wakes, split read-only commands, and 429 SSE coordination."""
        import json
        import shutil
        import subprocess

        jsc = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc).exists() and not shutil.which("jsc"):
            self.skipTest("JavaScriptCore (jsc) not available on this host")
        jsc_bin = jsc if Path(jsc).exists() else shutil.which("jsc")
        root = Path(__file__).resolve().parent.parent
        va_path = str(root / "frontend" / "voice_assistant.js")
        app_path = str(root / "frontend" / "app.js")

        def run_voice_js(js_steps):
            script = f"""
const vaSrc = readFile({json.dumps(va_path)});
let lastRec = null;
let commandsSent = [];
let timers = [];
let nowMs = 100000;
const windowObj = {{
  location: {{ pathname: "/" }},
  SpeechRecognition: function () {{ this.start = () => {{}}; this.stop = () => {{}}; lastRec = this; }},
  SpeechGrammarList: null,
  speechSynthesis: {{ cancel: () => {{}}, speak: () => {{}} }},
  getOmniSpaceContext: () => ({{ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: "sp-sh201" }}),
}};
const docObj = {{ readyState: "complete", getElementById: () => null, querySelectorAll: () => [], addEventListener: () => {{}} }};
const storage = {{ getItem: () => null }};
const DateOrig = Date;
function FakeDate() {{ return new DateOrig(nowMs); }}
FakeDate.now = () => nowMs;
const fakeSetTimeout = (fn, ms) => {{ const id = timers.length + 1; timers.push({{ id, fn, ms, due: nowMs + ms, cleared: false }}); return id; }};
const fakeClearTimeout = (id) => {{ const t = timers.find(x => x.id === id); if (t) t.cleared = true; }};
const fakeFetch = (url, opts) => {{
  if (url.includes("/command")) commandsSent.push(JSON.parse(opts.body));
  return Promise.resolve({{ ok: true, json: () => Promise.resolve({{ status: "OK", intent: "UI_NAVIGATION", spoken_response: "" }}) }});
}};
function advance(ms) {{
  nowMs += ms;
  let progressed = true;
  while (progressed) {{
    progressed = false;
    for (const t of timers) {{
      if (!t.cleared && t.due <= nowMs) {{ t.cleared = true; t.fn(); progressed = true; }}
    }}
  }}
}}
function makeRes(text, isFinal) {{ const r = [{{ transcript: text, confidence: 0.9 }}]; r.isFinal = isFinal; return r; }}
new Function("window","document","localStorage","sessionStorage","navigator","fetch","setTimeout","clearTimeout","Date", vaSrc)(
  windowObj, docObj, storage, storage, {{}}, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate
);
windowObj.omnispaceVoice.toggleWakeWordMode();
{js_steps}
print(JSON.stringify(commandsSent));
"""
            out = subprocess.check_output([jsc_bin, "-e", script], text=True).strip()
            return json.loads(out)

        def exec_against_backend(cmds):
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
            main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = False
            results = []
            for c in cmds:
                results.append(main_mod.voice_engine.execute_voice_command(
                    c["tenant_id"], c["role"], c["transcript"],
                    source=c.get("source", "VOICE_WEB"),
                    require_wake_word=c.get("require_wake_word", True),
                    space_id_context=c.get("space_id_context"),
                    alternatives=c.get("alternatives"),
                ))
            return results

        # 1. Revised/removed room (interim had SH-201, later interim removed SH-201) -> 0 mutations, SH-201 stays available
        cmds = run_voice_js("""
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space check in to SH-201", false)] });
            advance(300);
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space check in", false)] });
            advance(1200);
        """)
        exec_against_backend(cmds)
        self.assertEqual(cmds, [])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # 2. Unrelated replacement (interim check-in replaced by unrelated speech, interim or final) -> 0 commands, SH-201 stays available
        cmds = run_voice_js("""
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space check in to SH-201", false)] });
            advance(300);
            lastRec.onresult({ resultIndex: 0, results: [makeRes("let us talk about the physics syllabus", false)] });
            advance(1200);
            lastRec.onresult({ resultIndex: 0, results: [makeRes("let us talk about the physics syllabus", true)] });
            advance(1200);
        """)
        exec_against_backend(cmds)
        self.assertEqual(cmds, [])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # 3. Cancellation (in-place or slot 1) + late isFinal replay -> 0 commands, SH-201 stays available
        cmds = run_voice_js("""
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space check in to SH-201", false)] });
            advance(250);
            lastRec.onresult({ resultIndex: 1, results: [makeRes("hey omni space check in to SH-201", false), makeRes("cancel", false)] });
            advance(250);
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space check in to SH-201", true)] });
            advance(1200);
        """)
        exec_against_backend(cmds)
        self.assertEqual(cmds, [])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # 4. Cross-command mutation smuggling: "hey Omni space open" + "check in to SH-201" (no 2nd wake word)
        for mode_label, steps in (
            ("final+final", """
                lastRec.onresult({ resultIndex: 0, results: [makeRes("hey Omni space open", true)] });
                advance(300);
                lastRec.onresult({ resultIndex: 1, results: [makeRes("hey Omni space open", true), makeRes("check in to SH-201", true)] });
                advance(1200);
            """),
            ("final+interim", """
                lastRec.onresult({ resultIndex: 0, results: [makeRes("hey Omni space open", true)] });
                advance(300);
                lastRec.onresult({ resultIndex: 1, results: [makeRes("hey Omni space open", true), makeRes("check in to SH-201", false)] });
                advance(1200);
            """),
            ("interim+interim", """
                lastRec.onresult({ resultIndex: 0, results: [makeRes("hey Omni space open", false)] });
                advance(300);
                lastRec.onresult({ resultIndex: 1, results: [makeRes("hey Omni space open", false), makeRes("check in to SH-201", false)] });
                advance(1200);
            """),
        ):
            cmds = run_voice_js(steps)
            exec_against_backend(cmds)
            self.assertFalse(
                main_mod.store.space_live_state["sp-sh201"]["is_occupied"],
                f"Cross-split mutation smuggling ({mode_label}) must NOT check in SH-201; cmds={cmds}",
            )
            self.assertEqual(cmds, [], f"Expected 0 commands for cross-split mutation ({mode_label}), got {cmds}")

        # 5. Restart / error on unfinalized mutating interim -> 0 commands, SH-201 stays available
        cmds = run_voice_js("""
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space check in to SH-201", false)] });
            advance(200);
            lastRec.onerror({ error: "aborted" });
            lastRec.onend();
            advance(500);
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space check in to SH-201", false)] });
            advance(200);
            lastRec.onend();
            advance(500);
        """)
        exec_against_backend(cmds)
        self.assertEqual(cmds, [])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # 6. Split read-only commands + late finals deduplication + independent wakes
        cmds = run_voice_js("""
            // Split 3D twin + late final replay (must send once, open 3D twin)
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space open", false)] });
            advance(250);
            lastRec.onresult({ resultIndex: 1, results: [makeRes("hey omni space open", false), makeRes("3D", false)] });
            advance(1200);
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space open", true), makeRes("3D", true)] });
            advance(3000);
            // Independent split directions command (must not merge with prior wake)
            lastRec.onresult({ resultIndex: 0, results: [makeRes("hey omni space directions", true)] });
            advance(250);
            lastRec.onresult({ resultIndex: 1, results: [makeRes("hey omni space directions", true), makeRes("to LH 204", true)] });
            advance(1200);
        """)
        res_list = exec_against_backend(cmds)
        self.assertEqual(
            [c["transcript"] for c in cmds],
            ["hey omni space open 3D", "hey omni space directions to LH 204"],
        )
        self.assertEqual(res_list[0]["ui_action"]["tab_id"], "tab-spatial-stage5")
        self.assertEqual(res_list[1]["ui_action"]["room_code"], "LH-204")
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])

        # 7. Coordinated 429 Retry-After across SSE live-stream refresh + later longer Retry-After deadline
        app_script = (
            f"const appSrc = readFile({json.dumps(app_path)});\n"
            + r"""
const apiMatch = appSrc.match(/function parseRetryAfterSeconds[\s\S]*?async function api\(url, opts = \{\}\) \{[\s\S]*?\n\}/);
const refreshMatch = appSrc.match(/const INITIAL_429_MAX_AUTO_RETRY_SECONDS[\s\S]*?window\.refreshOmniSpaceState = refreshState;/);
let nowMs = 50000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let fetchCalls = 0;
let fetchResponses = [];
let dbBadge = { textContent: "DB: Loading...", className: "badge HEALTHY", style: {}, title: "", onclick: null };
const ctx = { renderCount: 0 };
const harness = `
  let state = { tenantId: "horizon-univ", data: null };
  function toast() {}
  function renderAll() { ctx.renderCount += 1; }
  async function loadOrgDirectory() {}
  const document = { getElementById: (id) => (id === "dbBadge" ? dbBadge : null) };
  const window = {};
  let refreshStateInFlight = false;
  let refreshStatePending = false;
  let refreshStateSeq = 0;
  let latestAppliedStateSeq = 0;
  ${apiMatch[0]}
  ${refreshMatch[0]}
  return { refreshState, getState: () => state, resetAll: () => { state.data = null; refreshStateRetryCount = 0; refreshStateBlockedUntil = 0; clearRefreshRetryTimer(); dbBadge.textContent = "DB: Loading..."; dbBadge.onclick = null; } };
`;
function fakeSetTimeout(fn, ms) { const id = timers.length + 1; timers.push({ id, fn, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function fakeFetch() { fetchCalls += 1; const nxt = fetchResponses.shift(); return nxt instanceof Error ? Promise.reject(nxt) : Promise.resolve(nxt); }
async function flush() { for (let i = 0; i < 8; i++) await Promise.resolve(); }
const mod = new Function("fetch","setTimeout","clearTimeout","dbBadge","ctx","Date", harness)(
  fakeFetch, fakeSetTimeout, fakeClearTimeout, dbBadge, ctx, FakeDate
);
function make429(ra) {
  return {
    ok: false, status: 429, statusText: "Too Many Requests",
    headers: { get: (k) => (k.toLowerCase() === "retry-after" ? String(ra) : null) },
    json: () => Promise.resolve({ detail: "Rate limit exceeded", retry_after_seconds: ra }),
  };
}
function make503() {
  return {
    ok: false, status: 503, statusText: "Service Unavailable",
    headers: { get: () => null },
    json: () => Promise.resolve({ detail: "Service Unavailable" }),
  };
}
function make200() {
  return { ok: true, status: 200, headers: { get: () => null }, json: () => Promise.resolve({ spaces: [] }) };
}
(async () => {
  // A: Initial load gets 429 Retry-After: 7 -> SSE triggers refreshState() 140ms later -> MUST be blocked (no 2nd fetch!)
  fetchResponses = [make429(7), make200()];
  await mod.refreshState();
  nowMs += 140;
  await mod.refreshState();
  const activeTimersA = timers.filter(t => !t.cleared);
  if (fetchCalls !== 1 || activeTimersA.length !== 1 || activeTimersA[0].ms !== 7150) {
    throw new Error("A failed: fetchCalls=" + fetchCalls + " timers=" + JSON.stringify(activeTimersA));
  }
  nowMs = activeTimersA[0].due;
  activeTimersA[0].cleared = true;
  activeTimersA[0].fn();
  await flush();
  if (!mod.getState().data || fetchCalls !== 2) throw new Error("A recovery failed");

  // B: Early manual retry at +140ms is blocked during 7s cooldown; after 7s auto-retry hits 15s 429, blocks SSE at +7.2s, and manual click after 15s recovers
  mod.resetAll();
  timers = []; fetchCalls = 0; ctx.renderCount = 0;
  fetchResponses = [make429(7), make429(15), make200()];
  await mod.refreshState();
  nowMs += 140;
  await mod.refreshState({ manual: true });
  if (fetchCalls !== 1) throw new Error("B manual retry bypassed 7s cooldown: fetchCalls=" + fetchCalls);
  nowMs = timers[0].due; timers[0].cleared = true; timers[0].fn();
  await flush();
  const activeTimersB = timers.filter(t => !t.cleared);
  if (activeTimersB.length !== 0 || !dbBadge.textContent.includes("15s") || typeof dbBadge.onclick !== "function") {
    throw new Error("B failed: expected 0 auto timers and 15s manual badge, got timers=" + JSON.stringify(activeTimersB) + " badge=" + dbBadge.textContent);
  }
  nowMs += 7200;
  await mod.refreshState();
  if (fetchCalls !== 2) throw new Error("B premature fetch at 7.2s: fetchCalls=" + fetchCalls);
  nowMs += 8000;
  dbBadge.onclick();
  await flush();
  if (!mod.getState().data || fetchCalls !== 3 || dbBadge.className !== "badge HEALTHY") throw new Error("B recovery failed");

  // C: Long Retry-After (42s) -> 0 auto timers, actionable click-to-retry badge
  mod.resetAll();
  timers = []; fetchCalls = 0; ctx.renderCount = 0;
  fetchResponses = [make429(42), make200()];
  await mod.refreshState();
  const activeTimersC = timers.filter(t => !t.cleared);
  if (activeTimersC.length !== 0 || !dbBadge.textContent.includes("42s") || typeof dbBadge.onclick !== "function") {
    throw new Error("C failed: timers=" + activeTimersC.length + " badge=" + dbBadge.textContent);
  }

  // D: Two 429s -> wait for cooldown -> manual click -> 503 -> badge MUST NOT stay stuck on Retrying; click recovers on 200
  mod.resetAll();
  timers = []; fetchCalls = 0; ctx.renderCount = 0;
  fetchResponses = [make429(7), make429(7), make503(), make200()];
  await mod.refreshState();
  nowMs = timers[0].due; timers[0].cleared = true; timers[0].fn();
  await flush();
  if (typeof dbBadge.onclick !== "function") throw new Error("D missing click after 2nd 429");
  nowMs += 7200;
  dbBadge.onclick();
  await flush();
  if (dbBadge.textContent.includes("Retrying") || !dbBadge.textContent.includes("503") || typeof dbBadge.onclick !== "function") {
    throw new Error("D stuck after 503: badge=" + dbBadge.textContent + " hasClick=" + (typeof dbBadge.onclick === "function"));
  }
  dbBadge.onclick();
  await flush();
  if (!mod.getState().data || dbBadge.className !== "badge HEALTHY" || fetchCalls !== 4) {
    throw new Error("D recovery failed: fetchCalls=" + fetchCalls + " class=" + dbBadge.className);
  }

  // E: Two 429s -> wait for cooldown -> manual click -> network error -> badge becomes clickable error state; click recovers on 200
  mod.resetAll();
  timers = []; fetchCalls = 0; ctx.renderCount = 0;
  fetchResponses = [make429(7), make429(7), new TypeError("Failed to fetch"), make200()];
  await mod.refreshState();
  nowMs = timers[0].due; timers[0].cleared = true; timers[0].fn();
  await flush();
  nowMs += 7200;
  dbBadge.onclick();
  await flush();
  if (dbBadge.textContent.includes("Retrying") || !dbBadge.textContent.includes("Connection error") || typeof dbBadge.onclick !== "function") {
    throw new Error("E stuck after network error: badge=" + dbBadge.textContent + " hasClick=" + (typeof dbBadge.onclick === "function"));
  }
  dbBadge.onclick();
  await flush();
  if (!mod.getState().data || dbBadge.className !== "badge HEALTHY" || fetchCalls !== 4) {
    throw new Error("E recovery failed: fetchCalls=" + fetchCalls + " class=" + dbBadge.className);
  }

  // F: 429 -> auto-retry timer -> 503 -> badge becomes clickable error state; click recovers on 200
  mod.resetAll();
  timers = []; fetchCalls = 0; ctx.renderCount = 0;
  fetchResponses = [make429(7), make503(), make200()];
  await mod.refreshState();
  nowMs = timers[0].due; timers[0].cleared = true; timers[0].fn();
  await flush();
  if (!dbBadge.textContent.includes("503") || typeof dbBadge.onclick !== "function") {
    throw new Error("F stuck after auto-retry 503: badge=" + dbBadge.textContent);
  }
  dbBadge.onclick();
  await flush();
  if (!mod.getState().data || dbBadge.className !== "badge HEALTHY" || fetchCalls !== 3) {
    throw new Error("F recovery failed: fetchCalls=" + fetchCalls);
  }

  print("429_COORDINATION_OK");
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        out429 = subprocess.check_output([jsc_bin, "-e", app_script], text=True).strip()
        self.assertEqual(out429, "429_COORDINATION_OK")



    def test_17_multi_room_negation_and_generation_isolation(self):
        """Behavioral regressions for multi/ambiguous rooms, competing alternatives, negated check-ins, cross-generation replay, and stale old handlers."""
        import json
        import shutil
        import subprocess
        from backend import main as main_mod

        def reset_rooms():
            main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = False
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False

        # 1. Multiple/ambiguous room check-in utterances must NOT mutate and must ask for clarification
        ambiguous_cases = [
            ("hey Omni space check in to LH-204 and SH-201", []),
            ("hey Omni space check in to SH-201 or LH-204", []),
            ("hey Omni space check in to LH-204 128", []),
            ("hey Omni space check in to 128 LH-204", []),
            ("hey Omni space check in to 128", ["hey Omni space check in to LH-204", "hey Omni space check in to SH-201"]),
            ("hey Omni space check in to LH-204", ["hey Omni space check in to SH-201"]),
        ]
        for txt, alts in ambiguous_cases:
            reset_rooms()
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=txt,
                alternatives=alts,
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertFalse(res.get("refresh_state"), f"Should not mutate on {txt!r} alts={alts!r}")
            self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"], f"LH-204 mutated on {txt!r}")
            self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], f"SH-201 mutated on {txt!r}")
            self.assertIn("repeat", res.get("response", "").lower())

        # 2. Negated check-in commands must NEVER mutate (even if an un-negated alternative exists)
        negated_cases = [
            ("hey Omni space do not check in to SH-201", []),
            ("hey Omni space don't check in to SH-201", []),
            ("hey Omni space do not check in to SH-201", ["hey Omni space check in to SH-201"]),
        ]
        for txt, alts in negated_cases:
            reset_rooms()
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=txt,
                alternatives=alts,
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertEqual(res.get("intent"), "CANCELLED_ACTION", f"Expected CANCELLED_ACTION on {txt!r}")
            self.assertFalse(res.get("refresh_state"))
            self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
            self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])

        # 3. Legitimate exact single-room check-in still succeeds
        reset_rooms()
        ok_res = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="hey Omni space check in to SH-201",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertEqual(ok_res.get("intent"), "ROOM_CHECK_IN")
        self.assertTrue(ok_res.get("refresh_state"))
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])

        # 4. Frontend JS behavioral checks: split check-in prefix + 128 LH-204, restart replay at 380ms,
        #    stale old recognizer handler at 350ms, and intentional later command after dedupe window
        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_path = str(Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js")
        js_harness = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 20000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let submitted = [];
let recs = [];
let domCb = null;
class FakeRec {
  constructor() { recs.push(this); }
  start() {}
  stop() {}
}
const wakeBtn = { listeners: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} }, textContent: "" };
const win = {
  location: { pathname: "/" },
  SpeechRecognition: FakeRec,
  addEventListener: () => {},
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  refreshOmniSpaceState: () => {},
};
const doc = {
  readyState: "loading",
  getElementById: (id) => (id === "voiceWakeToggleBtn" ? wakeBtn : null),
  querySelectorAll: () => [],
  addEventListener: (k, fn) => { if (k === "DOMContentLoaded") domCb = fn; },
};
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push({ transcript: body.transcript, alternatives: body.alternatives || [], at: nowMs });
    return Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ status: "OK", intent: "ROOM_CHECK_IN", response: "ok", spoken_response: "" }),
    });
  }
  return Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }),
  });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
const fn = new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc);
fn(win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null });

async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkEvt(txt, isFinal, extraAlts = []) {
  const alts = [{ transcript: txt }, ...extraAlts.map(t => ({ transcript: t }))];
  alts.isFinal = isFinal;
  return { resultIndex: 0, results: [alts] };
}
function runDueTimers() {
  for (const t of timers.filter(x => !x.cleared && x.due <= nowMs)) {
    t.cleared = true;
    t.cb();
  }
}
(async () => {
  domCb();
  await flush();
  wakeBtn.listeners.click();
  await flush();

  // Case A: Split prefix "hey Omni space check in to" + "128 LH-204" must NOT join or submit
  const rec0 = recs[recs.length - 1];
  rec0.onresult(mkEvt("hey Omni space check in to", true));
  nowMs += 200;
  rec0.onresult(mkEvt("128 LH-204", true));
  await flush();
  const afterSplitCheckin = submitted.slice();

  // Case B: 0ms final SH-201 -> 50ms rec.onend -> restart -> 380ms same final on rec2 -> MUST submit ONLY ONCE
  nowMs += 4000;
  submitted = [];
  const rec1 = recs[recs.length - 1];
  const savedOldOnResult = rec1.onresult;
  rec1.onresult(mkEvt("hey Omni space check in to SH-201", true));
  await flush();
  nowMs += 50;
  rec1.onend();
  // Fire 300ms restart timer -> creates rec2 at +350ms
  nowMs += 300;
  runDueTimers();
  const rec2 = recs[recs.length - 1];
  // Case C: Stale late final delivered directly to saved old rec1.onresult closure at +350ms -> MUST be ignored!
  savedOldOnResult(mkEvt("hey Omni space check in to LH-204", true));
  await flush();
  // Back to Case B: +380ms same final on restarted rec2 -> MUST be deduplicated across generations!
  nowMs += 30;
  rec2.onresult(mkEvt("hey Omni space check in to SH-201", true));
  await flush();
  const afterRestartBeforeWindow = submitted.slice();
  nowMs += 1150;
  runDueTimers();
  await flush();
  const afterRestartAndStale = submitted.slice();

  // Case D: Intentional later command after dedupe window (+3000ms) -> MUST still execute!
  nowMs += 3000;
  rec2.onresult(mkEvt("hey Omni space check in to SH-201", true));
  await flush();
  nowMs += 1150;
  runDueTimers();
  await flush();
  const afterIntentionalLater = submitted.slice();

  print(JSON.stringify({
    recsCount: recs.length,
    afterSplitCheckin,
    afterRestartBeforeWindow,
    afterRestartAndStale,
    afterIntentionalLater,
  }));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_harness], text=True).strip()
        data = json.loads(raw)
        self.assertGreaterEqual(data["recsCount"], 2)
        for item in data["afterSplitCheckin"]:
            self.assertNotIn("lh-204", item["transcript"].lower(), f"Split check-in joined 128 LH-204: {data}")
            self.assertNotIn("128", item["transcript"].lower(), f"Split check-in joined 128: {data}")
            reset_rooms()
            r_split = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=item["transcript"],
                alternatives=item["alternatives"],
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertFalse(r_split.get("refresh_state"))
            self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
            self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertEqual(data["afterRestartBeforeWindow"], [], f"Mutating command fired before 1.1s cancel window: {data}")
        self.assertEqual(len(data["afterRestartAndStale"]), 1, f"Restart replay or stale handler leaked: {data}")
        self.assertEqual(data["afterRestartAndStale"][0]["transcript"], "hey Omni space check in to SH-201")
        self.assertEqual(len(data["afterIntentionalLater"]), 2, f"Intentional later command was suppressed: {data}")

        # Verify actual room state when replaying the exact submitted commands from afterRestartAndStale
        reset_rooms()
        for item in data["afterRestartAndStale"]:
            main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=item["transcript"],
                alternatives=item["alternatives"],
                source="VOICE_WEB",
                require_wake_word=True,
            )
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])


    def test_18_all_mutating_paths_read_only_allowlist_and_db_state(self):
        """Behavioral regressions verifying interim/split commands cannot trigger ANY mutation (work orders, room release, hoarding, ghost scan, check-in) while preserving finalized mutations and split read-only navigation."""
        import json
        import shutil
        import subprocess
        from backend import main as main_mod

        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_path = str(Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js")
        js_script = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 50000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let submitted = [];
let recs = [];
let domCb = null;
class FakeRec { constructor() { recs.push(this); } start() {} stop() {} }
const wakeBtn = { listeners: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} }, textContent: "" };
const win = {
  location: { pathname: "/" },
  SpeechRecognition: FakeRec,
  addEventListener: () => {},
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  refreshOmniSpaceState: () => {},
};
const doc = {
  readyState: "loading",
  getElementById: (id) => (id === "voiceWakeToggleBtn" ? wakeBtn : null),
  querySelectorAll: () => [],
  addEventListener: (k, fn) => { if (k === "DOMContentLoaded") domCb = fn; },
};
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push({ transcript: body.transcript, allow_mutations: body.allow_mutations });
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkEvt(txt, isFinal) { const a = [{ transcript: txt }]; a.isFinal = isFinal; return { resultIndex: 0, results: [a] }; }
function runDueTimers() {
  for (const t of timers.filter(x => !x.cleared && x.due <= nowMs)) { t.cleared = true; t.cb(); }
}

(async () => {
  domCb(); await flush(); wakeBtn.listeners.click(); await flush();
  const out = {};

  // 1. Interim-only broken projector (silence-settle + onend) -> MUST submit 0
  submitted = [];
  let rec = recs[recs.length - 1];
  rec.onresult(mkEvt("hey Omni space report broken projector in LH-204", false));
  nowMs += 1200; runDueTimers(); await flush();
  rec.onend(); nowMs += 400; runDueTimers(); await flush();
  out.interimBrokenProj = submitted.slice();

  // 2. "hey Omni space open" + 240ms + "report broken projector in LH-204" -> MUST submit 0
  nowMs += 4000; submitted = [];
  rec = recs[recs.length - 1];
  rec.onresult(mkEvt("hey Omni space open", true));
  nowMs += 240;
  rec.onresult(mkEvt("report broken projector in LH-204", true));
  nowMs += 1200; runDueTimers(); await flush();
  out.splitOpenBrokenProj = submitted.slice();

  // 3. Other representative mutations as interims or split-stitched -> MUST submit 0
  nowMs += 4000; submitted = [];
  rec = recs[recs.length - 1];
  for (const phrase of [
    "hey Omni space release LH-204",
    "hey Omni space run space hoarding broker on idle labs",
    "hey Omni space find seminar hall and assign tech team work order",
    "hey Omni space run ghost scan",
  ]) {
    rec.onresult(mkEvt(phrase, false));
    nowMs += 1200; runDueTimers(); await flush();
    nowMs += 3000;
  }
  rec.onresult(mkEvt("hey Omni space open", true));
  nowMs += 240;
  rec.onresult(mkEvt("release LH-204", true));
  nowMs += 1200; runDueTimers(); await flush();
  out.otherInterimAndSplitMutations = submitted.slice();

  // 4. Revision / cancellation / restart of broken projector interim -> MUST submit 0
  nowMs += 4000; submitted = [];
  rec = recs[recs.length - 1];
  rec.onresult(mkEvt("hey Omni space report broken projector in LH-204", false));
  nowMs += 200;
  rec.onresult(mkEvt("hey Omni space cancel", false));
  nowMs += 1200; runDueTimers(); await flush();
  rec.onend(); nowMs += 400; runDueTimers(); await flush();
  out.cancelledBrokenProj = submitted.slice();

  // 5. Legitimate finalized single-utterance broken projector -> MUST submit with allow_mutations: true
  nowMs += 4000; submitted = [];
  rec = recs[recs.length - 1];
  rec.onresult(mkEvt("hey Omni space report broken projector in LH-204", true));
  await flush();
  out.finalBrokenProjBeforeWindow = submitted.slice();
  nowMs += 1150; runDueTimers(); await flush();
  out.finalBrokenProj = submitted.slice();

  // 6. Legitimate split read-only navigation & wayfinding -> MUST submit with allow_mutations: false
  nowMs += 4000; submitted = [];
  rec = recs[recs.length - 1];
  rec.onresult(mkEvt("hey Omni space open", true));
  nowMs += 240;
  rec.onresult(mkEvt("3D", true));
  await flush();
  nowMs += 3000;
  rec.onresult(mkEvt("hey Omni space guide me", true));
  nowMs += 240;
  rec.onresult(mkEvt("to LH-204", true));
  await flush();
  out.splitReadOnly = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        # Verify 0 requests for all interim / split-stitched / cancelled mutating flows
        self.assertEqual(data["interimBrokenProj"], [])
        self.assertEqual(data["splitOpenBrokenProj"], [])
        self.assertEqual(data["otherInterimAndSplitMutations"], [])
        self.assertEqual(data["cancelledBrokenProj"], [])

        # Verify legitimate finalized broken projector waits for 1.1s window then submits with allow_mutations=True
        self.assertEqual(data["finalBrokenProjBeforeWindow"], [])
        self.assertEqual(len(data["finalBrokenProj"]), 1)
        self.assertTrue(data["finalBrokenProj"][0]["allow_mutations"])

        # Verify legitimate split read-only nav & wayfinding submitted with allow_mutations=False
        self.assertEqual(len(data["splitReadOnly"]), 2)
        self.assertFalse(data["splitReadOnly"][0]["allow_mutations"])
        self.assertFalse(data["splitReadOnly"][1]["allow_mutations"])

        # Verify isolated DB state for defense-in-depth backend allow_mutations=False + finalized execution
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        wo_before = len(main_mod.store.work_orders)

        # Even if called directly with allow_mutations=False, backend MUST NOT release LH-204 or create a work order
        blocked_wo = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="hey Omni space report broken projector in LH-204",
            source="VOICE_WEB",
            require_wake_word=True,
            allow_mutations=False,
        )
        self.assertEqual(blocked_wo["intent"], "READ_ONLY_GUARD")
        self.assertFalse(blocked_wo["refresh_state"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before)

        # Negated finalized fault report MUST NOT release LH-204 or create a work order
        neg_wo = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="hey Omni space do not report broken projector in LH-204",
            source="VOICE_WEB",
            require_wake_word=True,
            allow_mutations=True,
        )
        self.assertEqual(neg_wo["intent"], "CANCELLED_ACTION")
        self.assertFalse(neg_wo["refresh_state"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before)

        # Split read-only nav & wayfinding succeed with allow_mutations=False without touching room/WO state
        for item, expected_intent in zip(data["splitReadOnly"], ("UI_NAVIGATION", "WAYFINDING")):
            r_ro = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=item["transcript"],
                source="VOICE_WEB",
                require_wake_word=True,
                allow_mutations=item["allow_mutations"],
            )
            self.assertEqual(r_ro["intent"], expected_intent)
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before)

        # Legitimate finalized single-utterance broken projector creates 1 work order and leaves LH-204 as it is
        ok_wo = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript=data["finalBrokenProj"][0]["transcript"],
            source="VOICE_WEB",
            require_wake_word=True,
            allow_mutations=data["finalBrokenProj"][0]["allow_mutations"],
        )
        self.assertTrue(ok_wo["refresh_state"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before + 1)


    def test_19_alt_promotion_and_push_to_talk_safety(self):
        """Behavioral regressions for lower-ranked mutating alternative promotion and push-to-talk unfinalized interim/error/empty-results safety."""
        import json
        import shutil
        import subprocess
        from backend import main as main_mod

        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_path = str(Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js")
        js_script = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 80000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let submitted = [];
let recs = [];
let domCb = null;
class FakeRec { constructor() { recs.push(this); } start() {} stop() {} }
const topBtn = { listeners: {}, dataset: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} } };
const wakeBtn = { listeners: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} }, textContent: "" };
const win = {
  location: { pathname: "/" },
  SpeechRecognition: FakeRec,
  addEventListener: () => {},
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  refreshOmniSpaceState: () => {},
};
const doc = {
  readyState: "loading",
  getElementById: (id) => (id === "voiceTopbarBtn" ? topBtn : id === "voiceWakeToggleBtn" ? wakeBtn : null),
  querySelectorAll: () => [],
  addEventListener: (k, fn) => { if (k === "DOMContentLoaded") domCb = fn; },
};
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push(body);
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  for (const t of timers.filter(x => !x.cleared && x.due <= nowMs)) {
    t.cleared = true;
    t.cb();
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkAlts(list, isFinal) {
  const a = list.map((t, i) => ({ transcript: t, confidence: 0.9 - i * 0.1 }));
  a.isFinal = isFinal;
  return { resultIndex: 0, results: [a] };
}

(async () => {
  domCb(); await flush();
  const out = {};

  // --- Part A: Continuous wake competing alternatives ---
  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];

  // A1: Top "do not check in" + lower "hey Omni space check in to SH-201" -> MUST submit 0
  submitted = [];
  rec.onresult(mkAlts(["do not check in", "hey Omni space check in to SH-201"], true));
  await flush();
  out.topNegNoWake = submitted.slice();

  // A2: Top "hey Omni space do not check in" + lower "hey Omni space check in to SH-201" -> MUST submit 0
  nowMs += 4000; submitted = [];
  rec.onresult(mkAlts(["hey Omni space do not check in", "hey Omni space check in to SH-201"], true));
  await flush();
  out.topNegWithWake = submitted.slice();

  // A3: Top ambiguous "hey Omni space check in to 128 204" + lower "hey Omni space check in to SH-201" -> MUST keep ambiguous top
  nowMs += 4000; submitted = [];
  rec.onresult(mkAlts(["hey Omni space check in to 128 204", "hey Omni space check in to SH-201"], true));
  await flush();
  out.topAmbiguousBeforeWindow = submitted.slice();
  nowMs += 1150; runDueTimers(); await flush();
  out.topAmbiguous = submitted.slice();

  // Turn off wake mode before PTT tests
  wakeBtn.listeners.click(); await flush();

  // --- Part B: Push-to-talk (topbar button) ---
  // B1: Case 1 — interim "check in to SH-201", wait 100ms, onerror(aborted), onend() -> MUST submit 0
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult(mkAlts(["check in to SH-201"], false));
  nowMs += 100;
  rec.onerror({ error: "aborted" });
  rec.onend();
  await flush();
  out.pttCase1Abort = submitted.slice();

  // B2: Case 2 — interim "check in to SH-201", wait 120ms, onresult(results:[]), onend() -> MUST submit 0
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult(mkAlts(["check in to SH-201"], false));
  nowMs += 120;
  rec.onresult({ resultIndex: 0, results: [] });
  rec.onend();
  await flush();
  out.pttCase2Empty = submitted.slice();

  // B3: Unfinalized PTT mutating interims (check-in, broken projector, release, ghost scan) -> MUST submit 0
  submitted = [];
  for (const phrase of ["check in to SH-201", "report broken projector in LH-204", "release LH-204", "run ghost scan"]) {
    topBtn.listeners.click();
    rec = recs[recs.length - 1];
    rec.onresult(mkAlts([phrase], false));
    rec.onend();
    await flush();
  }
  out.pttUnfinalizedMutations = submitted.slice();

  // B4: Legitimate finalized PTT check-in -> MUST submit with allow_mutations: true
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult(mkAlts(["check in to SH-201"], true));
  rec.onend();
  await flush();
  out.pttFinalCheckin = submitted.slice();

  // B5: PTT read-only nav (unfinalized interim "open 3D") -> MUST submit with allow_mutations: false
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult(mkAlts(["open 3D"], false));
  rec.onend();
  await flush();
  out.pttReadOnlyInterim = submitted.slice();

  // B6: PTT finalized check-in followed by interim "cancel" before onend -> MUST NOT submit
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  const finRes = Object.assign([{ transcript: "check in to SH-201", confidence: 0.92 }], { isFinal: true });
  const cancelRes = Object.assign([{ transcript: "cancel", confidence: 0.88 }], { isFinal: false });
  rec.onresult({ resultIndex: 0, results: [finRes, cancelRes] });
  rec.onend();
  await flush();
  out.pttFinalThenInterimCancel = submitted.slice();

  // B7: Continuous wake-word read-only interim retracted by empty results:[] -> MUST NOT submit
  submitted = [];
  wakeBtn.listeners.click(); await flush();
  rec = recs[recs.length - 1];
  rec.onresult(mkAlts(["hey Omni space open 3D"], false));
  rec.onresult({ resultIndex: 0, results: [] });
  nowMs += 1500;
  for (const [id, t] of Array.from(timers.entries())) {
    if (t.at <= nowMs) { timers.delete(id); t.fn(); }
  }
  await flush();
  out.wakeEmptyRetract = submitted.slice();
  wakeBtn.listeners.click(); await flush();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        # Verify 0 requests on negated top alternatives and all unsafe PTT cases
        self.assertEqual(data["topNegNoWake"], [])
        self.assertEqual(data["topNegWithWake"], [])
        self.assertEqual(data["pttCase1Abort"], [])
        self.assertEqual(data["pttCase2Empty"], [])
        self.assertEqual(data["pttUnfinalizedMutations"], [])

        # Verify ambiguous top waited for 1.1s window and was NOT promoted to SH-201
        self.assertEqual(data["topAmbiguousBeforeWindow"], [])
        self.assertEqual(len(data["topAmbiguous"]), 1)
        self.assertIn("128 204", data["topAmbiguous"][0]["transcript"])

        # Verify legitimate finalized PTT check-in and read-only interim nav preserved
        self.assertEqual(len(data["pttFinalCheckin"]), 1)
        self.assertTrue(data["pttFinalCheckin"][0]["allow_mutations"])
        self.assertEqual(len(data["pttReadOnlyInterim"]), 1)
        self.assertFalse(data["pttReadOnlyInterim"][0]["allow_mutations"])
        self.assertEqual(data["pttFinalThenInterimCancel"], [])
        self.assertEqual(data["wakeEmptyRetract"], [])

        # Verify actual isolated DB state for direct backend competing-alternative + PTT replays
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        wo_before = len(main_mod.store.work_orders)

        # Replay ambiguous top from JS -> MUST NOT occupy SH-201
        r_amb = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript=data["topAmbiguous"][0]["transcript"],
            alternatives=data["topAmbiguous"][0].get("alternatives", []),
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertFalse(r_amb.get("refresh_state"))
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # Direct backend calls: negated or non-mutating top + lower-ranked mutating alt MUST NOT occupy SH-201
        for top_txt, alts in [
            ("do not check in", ["hey Omni space check in to SH-201"]),
            ("hey Omni space do not check in", ["hey Omni space check in to SH-201"]),
            ("hey Omni space hello there", ["hey Omni space check in to SH-201"]),
        ]:
            r_dir = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=top_txt,
                alternatives=alts,
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertFalse(r_dir.get("refresh_state"), f"Mutated on {top_txt!r} alts={alts!r}")
            self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # Replay PTT read-only interim -> UI_NAVIGATION, zero mutations
        r_nav = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript=data["pttReadOnlyInterim"][0]["transcript"],
            source="VOICE_WEB",
            require_wake_word=False,
            allow_mutations=data["pttReadOnlyInterim"][0]["allow_mutations"],
        )
        self.assertEqual(r_nav["intent"], "UI_NAVIGATION")
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before)

        # Replay legitimate finalized PTT check-in -> occupies SH-201 cleanly
        r_ok = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript=data["pttFinalCheckin"][0]["transcript"],
            source="VOICE_WEB",
            require_wake_word=False,
            allow_mutations=data["pttFinalCheckin"][0]["allow_mutations"],
        )
        self.assertEqual(r_ok["intent"], "ROOM_CHECK_IN")
        self.assertTrue(r_ok["refresh_state"])
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])


    def test_20_voice_fault_and_release_explicit_room_guard(self):
        """Voice fault/release commands without an unambiguous room must clarify without mutating an arbitrary room, while preserving explicit-room voice, kiosk context, and typed Co-Pilot."""
        from backend import main as main_mod

        first_sp = next(s for s in main_mod.store.spaces.values() if s["tenant_id"] == "horizon-univ")
        main_mod.store.space_live_state[first_sp["space_id"]]["is_occupied"] = True
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
        wo_before = len(main_mod.store.work_orders)

        # 1. No room named, multi-room, or competing alternatives on VOICE_WEB -> MUST clarify, 0 mutations, 0 WOs
        unsafe_voice_cases = [
            ("hey Omni space report broken projector", []),
            ("hey Omni space release room", []),
            ("hey Omni space report broken projector in LH-204 and SH-201", []),
            ("hey Omni space report broken projector in 128", [
                "hey Omni space report broken projector in LH-204",
                "hey Omni space report broken projector in SH-201",
            ]),
        ]
        for txt, alts in unsafe_voice_cases:
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=txt,
                alternatives=alts,
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertFalse(res.get("refresh_state"), f"Voice fault/release mutated on {txt!r}")
            self.assertTrue(main_mod.store.space_live_state[first_sp["space_id"]]["is_occupied"])
            self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
            self.assertEqual(len(main_mod.store.work_orders), wo_before)

        # 2. Explicit room on voice ("report broken projector in SH-201") -> creates 1 WO, SH-201 stays as it is
        ok_explicit = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="hey Omni space report broken projector in SH-201",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertTrue(ok_explicit.get("refresh_state"))
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertTrue(main_mod.store.space_live_state[first_sp["space_id"]]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before + 1)

        # 3. Room kiosk context (VOICE_KIOSK with space_id_context="sp-sh201") -> unambiguous, works cleanly
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
        wo_kiosk_before = len(main_mod.store.work_orders)
        ok_kiosk = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="report broken projector",
            source="VOICE_KIOSK",
            space_id_context="sp-sh201",
            require_wake_word=False,
        )
        self.assertTrue(ok_kiosk.get("refresh_state"))
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_kiosk_before + 1)

        # 4. Read-only room search mentioning "projector" still routes to find_available_spaces (no false clarification, 0 mutations)
        wo_search_before = len(main_mod.store.work_orders)
        ok_search = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="hey Omni space find an available room with a projector",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertFalse(ok_search.get("refresh_state"))
        self.assertTrue(any(t.get("tool") == "find_available_spaces" for t in ok_search.get("tool_traces", [])))
        self.assertEqual(len(main_mod.store.work_orders), wo_search_before)

        # 5. Typed Co-Pilot asks which room instead of picking one, then acts once a room is named
        wo_typed_before = len(main_mod.store.work_orders)
        no_room = main_mod.copilot_agent.chat("horizon-univ", "CENTRAL_ADMIN", "report broken projector")
        self.assertIn("Which room", no_room["response"])
        self.assertEqual(len(main_mod.store.work_orders), wo_typed_before)
        typed_cop = main_mod.copilot_agent.chat("horizon-univ", "CENTRAL_ADMIN", "report broken projector in LH-204")
        self.assertTrue(any(t.get("tool") == "create_work_order" for t in typed_cop.get("tool_traces", [])))
        self.assertEqual(len(main_mod.store.work_orders), wo_typed_before + 1)

    def test_21_ptt_split_trailing_curly_and_handsfree_cancel_abort(self):
        """Regression tests for PTT split finals, PTT final+trailing interim, curly-apostrophe negation, hands-free same-event final+cancel, and late final after aborted error."""
        import json
        import shutil
        import subprocess
        from backend import main as main_mod

        # 1. Backend curly-apostrophe negation (U+2019) must cancel and never occupy SH-201
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        for phrase in (
            "don\u2019t check in to SH-201",
            "Hey OmniSpace, don\u2019t check in to SH-201",
            "never mind check in to SH-201",
        ):
            r_neg = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=phrase,
                source="VOICE_WEB",
                require_wake_word=False,
            )
            self.assertEqual(r_neg["intent"], "CANCELLED_ACTION", f"Expected CANCELLED_ACTION for {phrase!r}")
            self.assertFalse(r_neg["refresh_state"])
            self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # 2. Frontend JS behavioral regressions via JavaScriptCore (jsc)
        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_path = str(Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js")
        js_script = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 90000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let submitted = [];
let recs = [];
let domCb = null;
class FakeRec { constructor() { recs.push(this); } start() {} stop() {} }
const topBtn = { listeners: {}, dataset: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} } };
const wakeBtn = { listeners: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} }, textContent: "" };
const win = {
  location: { pathname: "/" },
  SpeechRecognition: FakeRec,
  addEventListener: () => {},
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  refreshOmniSpaceState: () => {},
};
const doc = {
  readyState: "loading",
  getElementById: (id) => (id === "voiceTopbarBtn" ? topBtn : id === "voiceWakeToggleBtn" ? wakeBtn : null),
  querySelectorAll: () => [],
  addEventListener: (k, fn) => { if (k === "DOMContentLoaded") domCb = fn; },
};
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    submitted.push(JSON.parse(opts.body));
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  for (const t of timers.filter(x => !x.cleared && x.due <= nowMs)) { t.cleared = true; t.cb(); }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkRes(txt, isFinal) { return Object.assign([{ transcript: txt, confidence: 0.92 }], { isFinal }); }

(async () => {
  domCb(); await flush();
  const out = {};

  // Case 1: PTT split final: final "check in to" (idx 0) -> 200ms -> final "SH-201" (idx 1) -> end => MUST submit 0
  submitted = [];
  topBtn.listeners.click();
  let rec = recs[recs.length - 1];
  const pttFin0 = mkRes("check in to", true);
  const pttFin1 = mkRes("SH-201", true);
  rec.onresult({ resultIndex: 0, results: [pttFin0] });
  nowMs += 200;
  rec.onresult({ resultIndex: 1, results: [pttFin0, pttFin1] });
  rec.onend();
  await flush();
  out.pttSplitFinalCheckin = submitted.slice();

  // Case 1b: PTT split read-only final ("directions to" + "SH-201") still works with allow_mutations: false
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  const roFin0 = mkRes("directions to", true);
  const roFin1 = mkRes("SH-201", true);
  rec.onresult({ resultIndex: 0, results: [roFin0] });
  nowMs += 200;
  rec.onresult({ resultIndex: 1, results: [roFin0, roFin1] });
  rec.onend();
  await flush();
  out.pttSplitFinalReadOnly = submitted.slice();

  // Case 2: PTT final "check in to SH-201" + interim "or LH-204" -> end => MUST submit 0
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true), mkRes("or LH-204", false)] });
  rec.onend();
  await flush();
  out.pttFinalPlusTrailingInterim = submitted.slice();

  // Case 3: PTT final "don’t check in to SH-201" (curly apostrophe) -> end (verify backend cancels it)
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("don\u2019t check in to SH-201", true)] });
  rec.onend();
  await flush();
  out.pttCurlyNegation = submitted.slice();

  // Case 4: Hands-free same-event final check-in followed by "cancel" in the same event => MUST submit 0
  submitted = [];
  wakeBtn.listeners.click(); await flush();
  rec = recs[recs.length - 1];
  rec.onresult({
    resultIndex: 0,
    results: [mkRes("hey Omni space check in to SH-201", true), mkRes("cancel", true)],
  });
  await flush();
  out.hfSameEventFinalThenCancel = submitted.slice();

  // Case 4b: Hands-free same-event final check-in followed by interim "or LH-204" => MUST submit 0
  nowMs += 4000; submitted = [];
  rec.onresult({
    resultIndex: 0,
    results: [mkRes("hey Omni space check in to SH-201", true), mkRes("or LH-204", false)],
  });
  await flush();
  out.hfSameEventFinalPlusInterim = submitted.slice();

  // Case 5: Hands-free late final 180ms after an "aborted" error => MUST submit 0
  nowMs += 4000; submitted = [];
  const savedOnResult = rec.onresult;
  rec.onerror({ error: "aborted" });
  const handlerDetached = rec.onresult === null;
  nowMs += 180;
  // Even if browser or test invokes cached handler reference 180ms after abort, MUST be ignored
  savedOnResult({ resultIndex: 0, results: [mkRes("hey Omni space check in to SH-201", true)] });
  rec.onend();
  await flush();
  out.hfLateFinalAfterAbort = submitted.slice();
  out.hfHandlerDetached = handlerDetached;

  // Verify restart after abort produces a working fresh recognizer
  nowMs += 350; runDueTimers(); await flush();
  submitted = [];
  const recAfterRestart = recs[recs.length - 1];
  recAfterRestart.onresult({ resultIndex: 0, results: [mkRes("hey Omni space check in to SH-201", true)] });
  await flush();
  out.hfFreshAfterRestartBeforeWindow = submitted.slice();
  nowMs += 1150; runDueTimers(); await flush();
  out.hfFreshAfterRestart = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        self.assertEqual(data["pttSplitFinalCheckin"], [])
        self.assertEqual(len(data["pttSplitFinalReadOnly"]), 1)
        self.assertFalse(data["pttSplitFinalReadOnly"][0]["allow_mutations"])
        self.assertEqual(data["pttFinalPlusTrailingInterim"], [])
        self.assertEqual(data["hfSameEventFinalThenCancel"], [])
        self.assertEqual(data["hfSameEventFinalPlusInterim"], [])
        self.assertEqual(data["hfLateFinalAfterAbort"], [])
        self.assertTrue(data["hfHandlerDetached"])
        self.assertEqual(data["hfFreshAfterRestartBeforeWindow"], [])
        self.assertEqual(len(data["hfFreshAfterRestart"]), 1)

        # Replay PTT curly-apostrophe submission against real backend -> MUST cancel & NOT occupy SH-201
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        for item in data["pttCurlyNegation"]:
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id=item["tenant_id"],
                role=item["role"],
                transcript=item["transcript"],
                alternatives=item.get("alternatives"),
                source=item.get("source", "VOICE_WEB"),
                require_wake_word=item.get("require_wake_word", False),
                allow_mutations=item.get("allow_mutations", True),
            )
            self.assertEqual(res["intent"], "CANCELLED_ACTION")
            self.assertFalse(res["refresh_state"])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

    def test_22_codex_five_fail_regressions(self):
        """Comprehensive regressions for stale speech & split nav, negation & competing alternatives, restart & late-final protection, additional PTT cancellations, and manual cooldown & subsequent error recovery."""
        import json
        import shutil
        import subprocess
        from backend import main as main_mod

        # --- Backend: Negation & Competing Alternatives ---
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        for neg_phrase in (
            "Hey OmniSpace, don't run ghost room scan",
            "Hey OmniSpace, don\u2019t throttle SH-201",
            "Hey OmniSpace, no, check in to SH-201",
            "Hey OmniSpace, never mind release LH-204",
        ):
            r = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=neg_phrase,
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertEqual(r["intent"], "CANCELLED_ACTION", f"Expected CANCELLED_ACTION for {neg_phrase!r}")
            self.assertFalse(r["refresh_state"])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])

        # Backend: Mutating top with invalid room LH-999 + lower valid alt SH-201 MUST NOT promote SH-201
        r_no_promo = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Hey OmniSpace, check in to LH-999",
            alternatives=["Hey OmniSpace, check in to SH-201"],
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertFalse(r_no_promo["refresh_state"])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # Backend: Mutating top + lower negated alt MUST cancel
        r_neg_alt = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Hey OmniSpace, check in to SH-201",
            alternatives=["Hey OmniSpace, don't check in to SH-201"],
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertEqual(r_neg_alt["intent"], "CANCELLED_ACTION")
        self.assertFalse(r_neg_alt["refresh_state"])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        # --- Frontend voice_assistant.js: Stale speech, split nav, alternatives, restarts, PTT cancellations ---
        va_path = str(ROOT / "frontend" / "voice_assistant.js")
        va_script = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 120000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let submitted = [];
let recs = [];
let domCb = null;
class FakeRec { constructor() { recs.push(this); } start() {} stop() {} }
const topBtn = { listeners: {}, dataset: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} } };
const wakeBtn = { listeners: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} }, textContent: "" };
const win = {
  location: { pathname: "/" },
  SpeechRecognition: FakeRec,
  addEventListener: () => {},
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  refreshOmniSpaceState: () => {},
};
const doc = {
  readyState: "loading",
  getElementById: (id) => (id === "voiceTopbarBtn" ? topBtn : id === "voiceWakeToggleBtn" ? wakeBtn : null),
  querySelectorAll: () => [],
  addEventListener: (k, fn) => { if (k === "DOMContentLoaded") domCb = fn; },
};
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    submitted.push(JSON.parse(opts.body));
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  let progressed = true;
  while (progressed) {
    progressed = false;
    for (const t of timers) {
      if (!t.cleared && t.due <= nowMs) { t.cleared = true; t.cb(); progressed = true; }
    }
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkRes(txt, isFinal, extraAlts = []) {
  return Object.assign([{ transcript: txt, confidence: 0.92 }, ...extraAlts.map((t, i) => ({ transcript: t, confidence: 0.8 - i * 0.1 }))], { isFinal });
}

(async () => {
  domCb(); await flush();
  const out = {};

  // 1. Stale speech & split navigation (hands-free)
  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];

  // 1a. Dangling incomplete prefix on onend -> 0 commands
  submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space open", true)] });
  nowMs += 300;
  rec.onend();
  nowMs += 400; runDueTimers(); await flush();
  out.danglingPrefixOnEnd = submitted.slice();

  // 1b. Abandoned splitWakePrefix replaced by new wake command -> only new command commits
  nowMs += 4000; submitted = [];
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space open", true)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space open", true), mkRes("hey omni space campus status", true)] });
  await flush();
  out.abandonedPrefix = submitted.slice();

  // 1c. Split navigation for building view & vault
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space open", true)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space open", true), mkRes("building view", true)] });
  await flush();
  nowMs += 3000;
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space show", true)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space show", true), mkRes("vault", true)] });
  await flush();
  out.splitNavTabs = submitted.slice();

  // 2. Competing alternatives in frontend pickBestAlternative
  // 2a. Top mutating LH-999 + lower SH-201 -> must NOT promote SH-201
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to LH-999", true, ["hey omni space check in to SH-201"])] });
  await flush();
  out.noPromoteInvalidTopBeforeWindow = submitted.slice();
  nowMs += 1150; runDueTimers(); await flush();
  out.noPromoteInvalidTop = submitted.slice();

  // 2b. Top mutating SH-201 + lower negated alt -> must cancel (0 commands)
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to SH-201", true, ["hey omni space don't check in to SH-201"])] });
  await flush();
  out.lowerNegatedAlt = submitted.slice();

  // 3. Restart & late-final protection
  // 3a. Punctuation/spacing variant replay across restart -> deduplicated to 1
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omnispace check in to SH 201", true)] });
  await flush();
  nowMs += 100; rec.onend();
  nowMs += 350; runDueTimers(); await flush();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space, check in to SH-201.", true)] });
  await flush();
  nowMs += 1150; runDueTimers(); await flush();
  out.normalizedRestartDedupe = submitted.slice();

  // 3b. Buffered interim aborted via onerror -> late final replay on restarted recognizer suppressed
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to SH-201", false)] });
  nowMs += 100;
  rec.onerror({ error: "aborted" });
  rec.onend();
  nowMs += 350; runDueTimers(); await flush();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to SH-201", true)] });
  await flush();
  out.abortedInterimLateReplay = submitted.slice();

  // Turn off wake mode for PTT tests
  wakeBtn.listeners.click(); await flush();

  // 4. Additional PTT cancellation sequences + PTT split read-only nav
  // 4a. PTT final -> empty retraction results:[] -> onend => 0 commands
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true)] });
  rec.onresult({ resultIndex: 0, results: [] });
  rec.onend();
  await flush();
  out.pttFinalThenEmptyRetract = submitted.slice();

  // 4b. PTT final + interim "cancel" -> cleared interim -> onend => 0 commands
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true), mkRes("cancel", false)] });
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true)] });
  rec.onend();
  await flush();
  out.pttCancelThenCleared = submitted.slice();

  // 4c. PTT final curly negation blocked client-side => 0 commands
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("don\u2019t check in to SH-201", true)] });
  rec.onend();
  await flush();
  out.pttCurlyNegClientBlocked = submitted.slice();

  // 4d. PTT final reverted to interim -> onend => 0 commands
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true)] });
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  rec.onend();
  await flush();
  out.pttFinalRevertedToInterim = submitted.slice();

  // 4e. PTT split final "open" + interim "3D twin" -> read-only submit (allow_mutations: false)
  submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("open", true), mkRes("3D twin", false)] });
  rec.onend();
  await flush();
  out.pttSplitFinalInterimNav = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw_va = subprocess.check_output([jsc_bin, "-e", va_script], text=True).strip()
        va_data = json.loads(raw_va)

        self.assertEqual(va_data["danglingPrefixOnEnd"], [])
        self.assertEqual([c["transcript"] for c in va_data["abandonedPrefix"]], ["hey omni space campus status"])
        self.assertEqual(
            [c["transcript"] for c in va_data["splitNavTabs"]],
            ["hey omni space open building view", "hey omni space show vault"],
        )
        self.assertTrue(all(c["allow_mutations"] is False for c in va_data["splitNavTabs"]))
        self.assertEqual(va_data["noPromoteInvalidTopBeforeWindow"], [])
        self.assertEqual(len(va_data["noPromoteInvalidTop"]), 1)
        self.assertIn("LH-999", va_data["noPromoteInvalidTop"][0]["transcript"])
        self.assertEqual(va_data["lowerNegatedAlt"], [])
        self.assertEqual(len(va_data["normalizedRestartDedupe"]), 1)
        self.assertEqual(va_data["abortedInterimLateReplay"], [])
        self.assertEqual(va_data["pttFinalThenEmptyRetract"], [])
        self.assertEqual(va_data["pttCancelThenCleared"], [])
        self.assertEqual(va_data["pttCurlyNegClientBlocked"], [])
        self.assertEqual(va_data["pttFinalRevertedToInterim"], [])
        self.assertEqual(len(va_data["pttSplitFinalInterimNav"]), 1)
        self.assertEqual(va_data["pttSplitFinalInterimNav"][0]["transcript"], "open 3D twin")
        self.assertFalse(va_data["pttSplitFinalInterimNav"][0]["allow_mutations"])

        # --- Frontend app.js: Manual cooldown monotonicity & subsequent error recovery ---
        app_path = str(ROOT / "frontend" / "app.js")
        app_script = (
            f"const appSrc = readFile({json.dumps(app_path)});\n"
            + r"""
const apiMatch = appSrc.match(/function parseRetryAfterSeconds[\s\S]*?async function api\(url, opts = \{\}\) \{[\s\S]*?\n\}/);
const refreshMatch = appSrc.match(/const INITIAL_429_MAX_AUTO_RETRY_SECONDS[\s\S]*?window\.refreshOmniSpaceState = refreshState;/);
let nowMs = 80000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let fetchCalls = 0;
let fetchHandlers = [];
let dbBadge = { textContent: "DB: Loading...", className: "badge HEALTHY", style: {}, title: "", onclick: null };
const harness = `
  let state = { tenantId: "horizon-univ", data: null };
  function toast() {}
  function renderAll() {}
  async function loadOrgDirectory() {}
  const document = { getElementById: (id) => (id === "dbBadge" ? dbBadge : null) };
  const window = {};
  let refreshStateInFlight = false;
  let refreshStatePending = false;
  let refreshStateSeq = 0;
  let latestAppliedStateSeq = 0;
  ${apiMatch[0]}
  ${refreshMatch[0]}
  return { refreshState, getState: () => state, resetAll: () => { state.data = null; refreshStateRetryCount = 0; refreshStateBlockedUntil = 0; refreshStatePending = false; refreshStatePendingManual = false; clearRefreshRetryTimer(); dbBadge.textContent = "DB: Loading..."; dbBadge.onclick = null; } };
`;
function fakeSetTimeout(fn, ms) { const id = timers.length + 1; timers.push({ id, fn, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function fakeFetch() {
  fetchCalls += 1;
  const h = fetchHandlers.shift();
  return typeof h === "function" ? h() : (h instanceof Error ? Promise.reject(h) : Promise.resolve(h));
}
async function flush() { for (let i = 0; i < 12; i++) await Promise.resolve(); }
const mod = new Function("fetch","setTimeout","clearTimeout","dbBadge","Date", harness)(
  fakeFetch, fakeSetTimeout, fakeClearTimeout, dbBadge, FakeDate
);
function make429(ra) {
  return {
    ok: false, status: 429, statusText: "Too Many Requests",
    headers: { get: (k) => (k.toLowerCase() === "retry-after" ? String(ra) : null) },
    json: () => Promise.resolve({ detail: "Rate limit exceeded", retry_after_seconds: ra }),
  };
}
function make503() {
  return {
    ok: false, status: 503, statusText: "Service Unavailable",
    headers: { get: () => null },
    json: () => Promise.resolve({ detail: "Service Unavailable" }),
  };
}
function make200() {
  return { ok: true, status: 200, headers: { get: () => null }, json: () => Promise.resolve({ spaces: [] }) };
}
(async () => {
  // 1. 429(42s) -> early manual click at +1s MUST NOT bypass cooldown (fetchCalls stays 1, badge shows 41s & stays clickable); SSE blocked at +10s; click after 42s recovers
  fetchHandlers = [make429(42), make200()];
  await mod.refreshState();
  nowMs += 1000;
  dbBadge.onclick();
  await flush();
  const active1 = timers.filter(t => !t.cleared);
  if (fetchCalls !== 1 || active1.length !== 0 || !dbBadge.textContent.includes("41s") || typeof dbBadge.onclick !== "function") {
    throw new Error("Cooldown enforcement failed: fetchCalls=" + fetchCalls + " timers=" + active1.length + " badge=" + dbBadge.textContent);
  }
  nowMs += 10000;
  await mod.refreshState();
  if (fetchCalls !== 1) throw new Error("SSE bypassed cooldown: fetchCalls=" + fetchCalls);
  nowMs += 31200;
  dbBadge.onclick();
  await flush();
  if (!mod.getState().data || fetchCalls !== 2 || dbBadge.className !== "badge HEALTHY") throw new Error("Manual recovery after cooldown failed");

  // 2. Subsequent 503 & network error AFTER state.data is already loaded -> clickable retryable badge, clean recovery
  fetchHandlers = [make503(), new TypeError("Network down"), make200()];
  await mod.refreshState();
  if (!dbBadge.textContent.includes("503") || typeof dbBadge.onclick !== "function") {
    throw new Error("Subsequent 503 not retryable: badge=" + dbBadge.textContent);
  }
  dbBadge.onclick();
  await flush();
  if (!dbBadge.textContent.includes("Connection error") || typeof dbBadge.onclick !== "function") {
    throw new Error("Subsequent network error not retryable: badge=" + dbBadge.textContent);
  }
  dbBadge.onclick();
  await flush();
  if (dbBadge.className !== "badge HEALTHY") throw new Error("Subsequent error recovery failed");

  // 3. Manual click while an in-flight request resolves to error never sticks on Retrying
  mod.resetAll();
  timers = []; fetchCalls = 0;
  let resolveSlow;
  const slowPromise = new Promise(r => { resolveSlow = r; });
  fetchHandlers = [() => slowPromise, make200()];
  const pSlow = mod.refreshState();
  const pManualQueued = mod.refreshState({ manual: true });
  resolveSlow(make503());
  await pSlow;
  await pManualQueued;
  await flush();
  if (dbBadge.textContent.includes("Retrying")) throw new Error("Stuck on Retrying after in-flight 503");
  if (!mod.getState().data && typeof dbBadge.onclick === "function") {
    dbBadge.onclick();
    await flush();
  }
  if (!mod.getState().data || dbBadge.className !== "badge HEALTHY") throw new Error("In-flight manual recovery failed");

  print("CODEX_APP_RECOVERY_OK");
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        out_app = subprocess.check_output([jsc_bin, "-e", app_script], text=True).strip()
        self.assertEqual(out_app, "CODEX_APP_RECOVERY_OK")

    def test_23_codex_five_critical_remaining_failures(self):
        """End-to-end JS + real backend + isolated SQLite regressions for all 5 critical Codex failures:
        1. Cancelled wake session ('Hey Omni space' -> 'never mind' -> fault report without wake word)
        2. Read-only projector search alternative selection not hijacked into fault report releasing LH-204
        3. Restart replay with trailing period within 655ms creating strictly 1 work order
        4. Negated ghost scans, hoarding, and A/V preparation commands leaving SQLite untouched
        5. Dashboard retry click 61ms into a 20s 429 cooldown respecting the full 20s Retry-After window.
        """
        import json
        import shutil
        import subprocess
        from backend import main as main_mod

        # --- Failure 4 (Backend + SQLite): Negated ghost scans, hoarding, and A/V preparation ---
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
        wo_before = len(main_mod.store.work_orders)
        overflow_before = {
            sid: st.get("is_overflow_pool")
            for sid, st in main_mod.store.space_live_state.items()
        }
        ghost_before = {
            sid: (st.get("is_occupied"), st.get("ghost_flagged"))
            for sid, st in main_mod.store.space_live_state.items()
        }
        for neg_cmd in (
            "Hey OmniSpace, don't run ghost scans",
            "Hey OmniSpace, do not scan for ghost rooms",
            "Hey OmniSpace, do not run space hoarding",
            "Hey OmniSpace, don't run hoarding broker",
            "Hey OmniSpace, do not prepare A/V for the seminar hall",
            "Hey OmniSpace, cancel A/V preparation",
            "Hey OmniSpace, skip ghost scans",
            "Hey OmniSpace, hold off on space hoarding",
        ):
            r = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=neg_cmd,
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertEqual(r["intent"], "CANCELLED_ACTION", f"Expected CANCELLED_ACTION on {neg_cmd!r}")
            self.assertFalse(r["refresh_state"], f"Must not refresh/mutate on {neg_cmd!r}")
        self.assertEqual(len(main_mod.store.work_orders), wo_before)
        self.assertEqual(
            {sid: st.get("is_overflow_pool") for sid, st in main_mod.store.space_live_state.items()},
            overflow_before,
        )
        self.assertEqual(
            {sid: (st.get("is_occupied"), st.get("ghost_flagged")) for sid, st in main_mod.store.space_live_state.items()},
            ghost_before,
        )

        # --- Failure 2 (Backend): Read-only projector search with competing mutating alt must NOT release LH-204 ---
        for search_q in (
            "Hey OmniSpace, find a room with a projector",
            "Hey OmniSpace, which spaces have a projector",
            "Hey OmniSpace, list rooms with a projector",
        ):
            r_search = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=search_q,
                alternatives=["Hey OmniSpace, report broken projector in LH-204"],
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertFalse(r_search["refresh_state"], f"Read-only search mutated on {search_q!r}")
            self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
            self.assertEqual(len(main_mod.store.work_orders), wo_before)

        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        # --- Failures 1, 2, 3 (Frontend voice_assistant.js -> Real Backend) ---
        va_path = str(ROOT / "frontend" / "voice_assistant.js")
        va_script = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 200000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let submitted = [];
let recs = [];
let domCb = null;
class FakeRec { constructor() { recs.push(this); } start() {} stop() {} }
const topBtn = { listeners: {}, dataset: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} } };
const wakeBtn = { listeners: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} }, textContent: "" };
const win = {
  location: { pathname: "/" },
  SpeechRecognition: FakeRec,
  addEventListener: () => {},
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  refreshOmniSpaceState: () => {},
};
const doc = {
  readyState: "loading",
  getElementById: (id) => (id === "voiceTopbarBtn" ? topBtn : id === "voiceWakeToggleBtn" ? wakeBtn : null),
  querySelectorAll: () => [],
  addEventListener: (k, fn) => { if (k === "DOMContentLoaded") domCb = fn; },
};
let nextWakeAck = false;
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push(body);
    if (nextWakeAck) {
      nextWakeAck = false;
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "WAKE_ACK", intent: "WAKE_ACK", response: "Yes?", spoken_response: "" }) });
    }
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  let progressed = true;
  while (progressed) {
    progressed = false;
    for (const t of timers) {
      if (!t.cleared && t.due <= nowMs) { t.cleared = true; t.cb(); progressed = true; }
    }
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 12; i++) await Promise.resolve(); }
function mkRes(txt, isFinal, extraAlts = []) {
  return Object.assign([{ transcript: txt, confidence: 0.92 }, ...extraAlts.map((t, i) => ({ transcript: t, confidence: 0.8 - i * 0.1 }))], { isFinal });
}

(async () => {
  domCb(); await flush();
  const out = {};

  // Failure 1: "Hey Omni space" -> WAKE_ACK -> "never mind" -> "report broken projector in LH-204" (no wake word)
  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];
  submitted = [];
  nextWakeAck = true;
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey Omni space", true)] });
  await flush();
  nowMs += 300;
  rec.onresult({ resultIndex: 0, results: [mkRes("never mind", true)] });
  await flush();
  nowMs += 400;
  rec.onresult({ resultIndex: 0, results: [mkRes("report broken projector in LH-204", true)] });
  await flush();
  out.cancelledWakeSession = submitted.slice();

  // Failure 2: Read-only projector search top + broken projector fault alt -> must keep search
  nowMs += 4000; submitted = [];
  rec.onresult({
    resultIndex: 0,
    results: [mkRes("Hey OmniSpace, find a room with a projector", true, ["Hey OmniSpace, report broken projector in LH-204"])],
  });
  await flush();
  out.altProjectorSearch = submitted.slice();

  // Failure 3a: Hands-free restart replay with trailing period 655ms later -> strictly 1 submit
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector in LH-204", true)] });
  await flush();
  nowMs += 200; rec.onend();
  nowMs += 350; runDueTimers(); await flush();
  rec = recs[recs.length - 1];
  nowMs += 105; // total 655ms
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector in LH-204.", true)] });
  await flush();
  nowMs += 1150; runDueTimers(); await flush();
  out.restartTrailingPeriod = submitted.slice();

  // Failure 3b: Push-to-talk replay with trailing period 655ms later -> strictly 1 submit
  wakeBtn.listeners.click(); await flush();
  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("report broken projector in LH-204", true)] });
  rec.onend();
  await flush();
  nowMs += 655;
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("report broken projector in LH-204.", true)] });
  rec.onend();
  await flush();
  out.pttTrailingPeriod = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw_va = subprocess.check_output([jsc_bin, "-e", va_script], text=True).strip()
        va_data = json.loads(raw_va)

        # Failure 1: Only the initial WAKE_ACK "Hey Omni space" should have been submitted; fault report MUST NOT fire
        self.assertEqual([c["transcript"] for c in va_data["cancelledWakeSession"]], ["Hey Omni space"])

        # Failure 2: Selected transcript is the read-only projector search; replaying against backend creates 0 WOs & keeps LH-204 occupied
        self.assertEqual(len(va_data["altProjectorSearch"]), 1)
        self.assertIn("find a room with a projector", va_data["altProjectorSearch"][0]["transcript"].lower())
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        wo_f2 = len(main_mod.store.work_orders)
        r_f2 = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript=va_data["altProjectorSearch"][0]["transcript"],
            alternatives=va_data["altProjectorSearch"][0].get("alternatives"),
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertFalse(r_f2["refresh_state"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_f2)

        # Failure 3: Restart replay & PTT replay with trailing period within 655ms -> strictly 1 request each -> strictly 1 WO
        self.assertEqual(len(va_data["restartTrailingPeriod"]), 1)
        self.assertEqual(len(va_data["pttTrailingPeriod"]), 1)
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        wo_f3 = len(main_mod.store.work_orders)
        for item in va_data["restartTrailingPeriod"]:
            main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=item["transcript"],
                source="VOICE_WEB",
                require_wake_word=True,
            )
        self.assertEqual(len(main_mod.store.work_orders), wo_f3 + 1)

        # --- Failure 5 (Frontend app.js): Clicking retry 61ms into a 20s 429 cooldown ---
        app_path = str(ROOT / "frontend" / "app.js")
        app_script = (
            f"const appSrc = readFile({json.dumps(app_path)});\n"
            + r"""
const apiMatch = appSrc.match(/function parseRetryAfterSeconds[\s\S]*?async function api\(url, opts = \{\}\) \{[\s\S]*?\n\}/);
const refreshMatch = appSrc.match(/const INITIAL_429_MAX_AUTO_RETRY_SECONDS[\s\S]*?window\.refreshOmniSpaceState = refreshState;/);
let nowMs = 300000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let fetchCalls = 0;
let fetchHandlers = [];
let dbBadge = { textContent: "DB: Loading...", className: "badge HEALTHY", style: {}, title: "", onclick: null };
const harness = `
  let state = { tenantId: "horizon-univ", data: null };
  function toast() {}
  function renderAll() {}
  async function loadOrgDirectory() {}
  const document = { getElementById: (id) => (id === "dbBadge" ? dbBadge : null) };
  const window = {};
  let refreshStateInFlight = false;
  let refreshStatePending = false;
  let refreshStateSeq = 0;
  let latestAppliedStateSeq = 0;
  ${apiMatch[0]}
  ${refreshMatch[0]}
  return { refreshState, getState: () => state };
`;
function fakeSetTimeout(fn, ms) { const id = timers.length + 1; timers.push({ id, fn, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function fakeFetch() { fetchCalls += 1; const h = fetchHandlers.shift(); return Promise.resolve(h); }
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
const mod = new Function("fetch","setTimeout","clearTimeout","dbBadge","Date", harness)(
  fakeFetch, fakeSetTimeout, fakeClearTimeout, dbBadge, FakeDate
);
function make429(ra) {
  return {
    ok: false, status: 429, statusText: "Too Many Requests",
    headers: { get: (k) => (k.toLowerCase() === "retry-after" ? String(ra) : null) },
    json: () => Promise.resolve({ detail: "Rate limit exceeded", retry_after_seconds: ra }),
  };
}
function make200() {
  return { ok: true, status: 200, headers: { get: () => null }, json: () => Promise.resolve({ spaces: [] }) };
}
(async () => {
  fetchHandlers = [make429(20), make200()];
  await mod.refreshState();
  if (fetchCalls !== 1 || typeof dbBadge.onclick !== "function") {
    throw new Error("Expected 1 fetch and clickable badge on 429(20s)");
  }
  // Click retry after just 61ms -> MUST NOT fire a second fetch
  nowMs += 61;
  dbBadge.onclick();
  await flush();
  if (fetchCalls !== 1 || typeof dbBadge.onclick !== "function" || !dbBadge.textContent.includes("20s")) {
    throw new Error("Retry at 61ms bypassed 20s cooldown: fetchCalls=" + fetchCalls + " badge=" + dbBadge.textContent);
  }
  // Also blocked via direct refreshState({ manual: true }) at +5s
  nowMs += 5000;
  await mod.refreshState({ manual: true });
  if (fetchCalls !== 1) throw new Error("Direct manual refresh bypassed 20s cooldown at +5s");
  // After full 20s cooldown expires -> click succeeds cleanly
  nowMs += 15150;
  dbBadge.onclick();
  await flush();
  if (fetchCalls !== 2 || !mod.getState().data || dbBadge.className !== "badge HEALTHY") {
    throw new Error("Recovery after 20s cooldown failed: fetchCalls=" + fetchCalls + " badge=" + dbBadge.textContent);
  }
  print("COOLDOWN_20S_61MS_OK");
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        out_cd = subprocess.check_output([jsc_bin, "-e", app_script], text=True).strip()
        self.assertEqual(out_cd, "COOLDOWN_20S_61MS_OK")

    def test_24_codex_partial_and_failed_regressions(self):
        """Regression tests for the 4 Codex partial/failed items:
        1. Push-to-talk split mutations (including sparse resultIndex=1 and final+interim)
        2. Negated and cancelled commands (curly apostrophes, standalone no/wait/shouldn't/cancel)
        3. Indexed interim revisions (sparse PTT interims, index-ordered PTT join, hands-free earlier-interim + final)
        4. HTTP-date Retry-After header parsing (future auto-retry, long cooldown, past date, invalid fallback)
        """
        import shutil
        import subprocess
        import backend.main as main_mod

        main_mod.store.__init__()
        sh201_before = main_mod.store.space_live_state["sp-sh201"]["is_occupied"]

        # --- Backend negated & standalone cancel commands ---
        for phrase in (
            "don\u2019t check in to SH-201",
            "don\u2018t check in to SH-201",
            "shouldn\u2019t check in to SH-201",
            "wouldn\u2019t release LH-204",
            "cant check in to SH-201",
            "no check in to SH-201",
            "wait check in to SH-201",
            "not check in to SH-201",
            "cancel",
            "never mind",
            "hold off",
            "wait",
            "no",
        ):
            r = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=phrase,
                source="VOICE_WEB",
                require_wake_word=False,
            )
            self.assertEqual(r["intent"], "CANCELLED_ACTION", f"Expected CANCELLED_ACTION for {phrase!r}, got {r}")
            self.assertFalse(r["refresh_state"], f"Cancelled phrase mutated state: {phrase!r}")

        self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], sh201_before)

        # Ensure 'no-show' ghost-room query and 'room no 204' wayfinding are NOT falsely cancelled
        r_noshow = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="STANDARD_USER",
            transcript="check no-show",
            source="VOICE_WEB",
            require_wake_word=False,
        )
        self.assertEqual(r_noshow["intent"], "GHOST_ROOM_CHECK")

        r_roomno = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="STANDARD_USER",
            transcript="directions to room no 204",
            source="VOICE_WEB",
            require_wake_word=False,
        )
        self.assertEqual(r_roomno["intent"], "WAYFINDING")
        self.assertEqual(r_roomno["ui_action"]["room_code"], "LH-204")

        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        # --- Frontend voice_assistant.js: PTT split mutations, curly-apostrophe negation, indexed interims ---
        va_path = str(ROOT / "frontend" / "voice_assistant.js")
        va_script = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 500000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
FakeDate.parse = DateOrig.parse.bind(DateOrig);
let timers = [];
let submitted = [];
let recInstances = [];
function fakeSetTimeout(fn, ms) { const id = timers.length + 1; timers.push({ id, fn, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
class FakeSpeechRecognition {
  constructor() { recInstances.push(this); }
  start() {}
  stop() {}
}
const fakeDoc = {
  readyState: "complete",
  getElementById: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
  body: { appendChild: () => {} },
};
const fakeWin = {
  SpeechRecognition: FakeSpeechRecognition,
  location: { pathname: "/" },
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  speechSynthesis: { cancel: () => {}, speak: () => {} },
};
function fakeFetch(url, opts) {
  if (url.includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push(body);
    return Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ status: "OK", intent: "OK", spoken_response: "OK", speak_responses: false }),
    });
  }
  return Promise.resolve({
    ok: true,
    json: () => Promise.resolve({ config: { enabled: true, wake_word: "hey omnispace", speak_responses: false, chimes_enabled: false } }),
  });
}
new Function("window", "document", "fetch", "setTimeout", "clearTimeout", "Date", "localStorage", "sessionStorage", "console", vaSrc)(
  fakeWin, fakeDoc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate,
  { getItem: () => null }, { getItem: () => null }, { warn: () => {}, log: () => {}, error: () => {} }
);
function mkRes(transcript, isFinal) {
  const arr = [{ transcript, confidence: 0.95 }];
  arr.isFinal = isFinal;
  return arr;
}
function runDue() {
  for (const t of timers) {
    if (!t.cleared && t.due <= nowMs) { t.cleared = true; t.fn(); }
  }
}

// 1. PTT split mutation with sparse resultIndex=1: final "check in to" -> 200ms -> final "SH-201" at index 1 -> end
submitted = [];
fakeWin.omnispaceVoice.togglePushToTalk();
let rec = recInstances[recInstances.length - 1];
rec.onresult({ resultIndex: 0, results: [mkRes("check in to", true)] });
nowMs += 200;
const sparseMut = [];
sparseMut[1] = mkRes("SH-201", true);
rec.onresult({ resultIndex: 1, results: sparseMut });
rec.onend();
if (submitted.length !== 0) throw new Error("Sparse PTT split mutation submitted: " + JSON.stringify(submitted));

// 2. PTT final + trailing interim mutation: final "check in to SH-201" + interim "or LH-204" -> end
nowMs += 3000;
submitted = [];
fakeWin.omnispaceVoice.togglePushToTalk();
rec = recInstances[recInstances.length - 1];
rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true), mkRes("or LH-204", false)] });
rec.onend();
if (submitted.length !== 0) throw new Error("PTT final+interim mutation submitted: " + JSON.stringify(submitted));

// 3. PTT curly apostrophe negation: final "don’t check in to SH-201" -> end
nowMs += 3000;
submitted = [];
fakeWin.omnispaceVoice.togglePushToTalk();
rec = recInstances[recInstances.length - 1];
rec.onresult({ resultIndex: 0, results: [mkRes("don\u2019t check in to SH-201", true)] });
rec.onend();
if (submitted.length !== 0) throw new Error("Curly apostrophe negation submitted: " + JSON.stringify(submitted));

// 4. PTT indexed interim + final in index order (read-only): interim "open 3D" at 0 + final "twin" at 1 -> end
nowMs += 3000;
submitted = [];
fakeWin.omnispaceVoice.togglePushToTalk();
rec = recInstances[recInstances.length - 1];
rec.onresult({ resultIndex: 0, results: [mkRes("open 3D", false)] });
nowMs += 150;
const sparseRo = [];
sparseRo[1] = mkRes("twin", true);
rec.onresult({ resultIndex: 1, results: sparseRo });
rec.onend();
if (submitted.length !== 1 || submitted[0].transcript !== "open 3D twin" || submitted[0].allow_mutations !== false) {
  throw new Error("Indexed PTT read-only join failed: " + JSON.stringify(submitted));
}

// 5. Hands-free earlier interim + later final read-only join vs blocked mutation
nowMs += 3000;
submitted = [];
fakeWin.omnispaceVoice.toggleWakeWordMode();
rec = recInstances[recInstances.length - 1];
rec.onresult({ resultIndex: 0, results: [mkRes("hey omnispace directions to", false)] });
nowMs += 200;
rec.onresult({ resultIndex: 1, results: [mkRes("hey omnispace directions to", false), mkRes("LH-204", true)] });
if (submitted.length !== 1 || submitted[0].transcript !== "hey omnispace directions to LH-204" || submitted[0].allow_mutations !== false) {
  throw new Error("Hands-free earlier-interim+final read-only join failed: " + JSON.stringify(submitted));
}
nowMs += 3000;
submitted = [];
rec.onresult({ resultIndex: 0, results: [mkRes("hey omnispace check in to", false)] });
nowMs += 200;
rec.onresult({ resultIndex: 1, results: [mkRes("hey omnispace check in to", false), mkRes("SH-201", true)] });
nowMs += 1500;
runDue();
if (submitted.length !== 0) throw new Error("Hands-free earlier-interim+final mutation was not blocked: " + JSON.stringify(submitted));

print("CODEX_VOICE_PARTIAL_FAILED_OK");
"""
        )
        out_va = subprocess.check_output([jsc_bin, "-e", va_script], text=True).strip()
        self.assertEqual(out_va, "CODEX_VOICE_PARTIAL_FAILED_OK")

        # --- Frontend app.js: HTTP-date Retry-After handling ---
        app_path = str(ROOT / "frontend" / "app.js")
        app_script = (
            f"const appSrc = readFile({json.dumps(app_path)});\n"
            + r"""
const apiMatch = appSrc.match(/function parseRetryAfterSeconds[\s\S]*?async function api\(url, opts = \{\}\) \{[\s\S]*?\n\}/);
const refreshMatch = appSrc.match(/const INITIAL_429_MAX_AUTO_RETRY_SECONDS[\s\S]*?window\.refreshOmniSpaceState = refreshState;/);
let nowMs = Date.UTC(2026, 11, 24, 15, 0, 0);
const DateOrig = Date;
function FakeDate(...args) { return args.length ? new DateOrig(...args) : new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
FakeDate.parse = DateOrig.parse.bind(DateOrig);
let timers = [];
let fetchCalls = 0;
let fetchHandlers = [];
let dbBadge = { textContent: "DB: Loading...", className: "badge HEALTHY", style: {}, title: "", onclick: null };
const harness = `
  let state = { tenantId: "horizon-univ", data: null };
  function toast() {}
  function renderAll() {}
  async function loadOrgDirectory() {}
  const document = { getElementById: (id) => (id === "dbBadge" ? dbBadge : null) };
  const window = {};
  let refreshStateInFlight = false;
  let refreshStatePending = false;
  let refreshStateSeq = 0;
  let latestAppliedStateSeq = 0;
  ${apiMatch[0]}
  ${refreshMatch[0]}
  return { parseRetryAfterSeconds, refreshState, getState: () => state };
`;
function fakeSetTimeout(fn, ms) { const id = timers.length + 1; timers.push({ id, fn, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function fakeFetch() { fetchCalls += 1; const h = fetchHandlers.shift(); return Promise.resolve(h); }
const mod = new Function("fetch","setTimeout","clearTimeout","dbBadge","Date", harness)(
  fakeFetch, fakeSetTimeout, fakeClearTimeout, dbBadge, FakeDate
);
function make429Hdr(hdrVal, bodySec) {
  return {
    ok: false, status: 429, statusText: "Too Many Requests",
    headers: { get: (k) => (k.toLowerCase() === "retry-after" ? hdrVal : null) },
    json: () => Promise.resolve({ detail: "Rate limit exceeded", retry_after_seconds: bodySec }),
  };
}
(async () => {
  // Direct parser checks
  const future8 = new DateOrig(nowMs + 8000).toUTCString();
  const s8 = mod.parseRetryAfterSeconds(future8, 0);
  if (Math.abs(s8 - 8) > 0.01) throw new Error("Expected 8s for future HTTP-date, got " + s8);
  const past = "Thu, 01 Jan 1970 00:00:00 GMT";
  const sPast = mod.parseRetryAfterSeconds(past, 9);
  if (sPast !== 0) throw new Error("Expected 0s for past HTTP-date, got " + sPast);
  const sInv = mod.parseRetryAfterSeconds("not-a-date", 6);
  if (sInv !== 6) throw new Error("Expected fallback 6s for invalid Retry-After, got " + sInv);

  // Future HTTP-date (+8s) -> schedules auto-retry at ~8150ms
  fetchHandlers = [make429Hdr(future8, 0)];
  await mod.refreshState();
  if (timers.length !== 1 || Math.abs(timers[0].ms - 8150) > 250) {
    throw new Error("Expected auto-retry timer ~8150ms for HTTP-date +8s, got " + JSON.stringify(timers));
  }

  // Long future HTTP-date (+25s) -> enforces manual cooldown without auto-retry
  nowMs += 10000;
  timers = [];
  const future25 = new DateOrig(nowMs + 25000).toUTCString();
  fetchHandlers = [make429Hdr(future25, 0)];
  await mod.refreshState();
  if (timers.length !== 0 || typeof dbBadge.onclick !== "function" || !dbBadge.textContent.includes("25s")) {
    throw new Error("Expected 25s manual cooldown for long HTTP-date, got badge=" + dbBadge.textContent);
  }
  print("HTTP_DATE_RETRY_AFTER_OK");
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        out_http = subprocess.check_output([jsc_bin, "-e", app_script], text=True).strip()
        self.assertEqual(out_http, "HTTP_DATE_RETRY_AFTER_OK")


    def test_25_codex_78c9564_retest_regressions(self):
        """End-to-end JS + real backend + isolated SQLite regressions for all 9 Codex 78c9564 retest failures + positive controls."""
        import shutil
        import subprocess
        import backend.main as main_mod

        main_mod.store.__init__()
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        wo_before = len(main_mod.store.work_orders)

        # 3. kioskUnknown & kioskOther + valid kiosk control
        for bad_kiosk in ("report broken projector in ZZ-999", "release ZZ-999"):
            r_k = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=bad_kiosk,
                source="VOICE_KIOSK",
                space_id_context="sp-sh201",
                require_wake_word=False,
            )
            self.assertFalse(r_k["refresh_state"], f"Kiosk unknown target mutated: {bad_kiosk!r}")
            self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
            self.assertEqual(len(main_mod.store.work_orders), wo_before)

        r_k_ok = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="report broken projector",
            source="VOICE_KIOSK",
            space_id_context="sp-sh201",
            require_wake_word=False,
        )
        self.assertTrue(r_k_ok["refresh_state"])
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before + 1)

        # 4. compact, digits, fault_with_extra
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        wo_extra = len(main_mod.store.work_orders)
        for amb_num in (
            "check in to SH201 128",
            "check in to SH-201 12",
            "report broken projector in LH204 128",
        ):
            r_num = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=amb_num,
                source="VOICE_WEB",
                require_wake_word=False,
            )
            self.assertFalse(r_num["refresh_state"], f"Ambiguous numeric command mutated: {amb_num!r}")
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_extra)

        # 5. ambPrep ("find a seminar hall and prep LH-204 and SH-201")
        r_prep = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="find a seminar hall and prep LH-204 and SH-201",
            source="VOICE_WEB",
            require_wake_word=False,
        )
        self.assertFalse(r_prep["refresh_state"])
        self.assertEqual(len(main_mod.store.work_orders), wo_extra)

        # 8b. Control: "projector not working" must NOT be falsely cancelled by standalone "not"
        r_proj_nw = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Hey OmniSpace, report projector not working in LH-204",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertNotEqual(r_proj_nw["intent"], "CANCELLED_ACTION")
        self.assertTrue(r_proj_nw["refresh_state"])
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_extra + 1)

        # 9. negNav: direct API "do not open 3D view" -> CANCELLED_ACTION, ui_action=None
        r_neg_nav = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="do not open 3D view",
            source="VOICE_WEB",
            require_wake_word=False,
        )
        self.assertEqual(r_neg_nav["intent"], "CANCELLED_ACTION")
        self.assertIsNone(r_neg_nav.get("ui_action"))
        self.assertFalse(r_neg_nav["refresh_state"])

        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_path = str(ROOT / "frontend" / "voice_assistant.js")
        va_script = (
            f"const vaSrc = readFile({json.dumps(va_path)});\n"
            + r"""
let nowMs = 600000;
const DateOrig = Date;
function FakeDate() { return new DateOrig(nowMs); }
FakeDate.now = () => nowMs;
let timers = [];
let submitted = [];
let recs = [];
let domCb = null;
let nextWakeAck = false;
const topBtn = { listeners: {}, dataset: {}, className: "", addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} } };
const topStatus = { textContent: "" };
const wakeBtn = { listeners: {}, addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {} }, textContent: "" };
class FakeRec { constructor() { recs.push(this); } start() {} stop() {} }
const win = {
  location: { pathname: "/" },
  SpeechRecognition: FakeRec,
  addEventListener: () => {},
  getOmniSpaceContext: () => ({ tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: null }),
  refreshOmniSpaceState: () => {},
};
const doc = {
  readyState: "loading",
  getElementById: (id) => (
    id === "voiceTopbarBtn" ? topBtn :
    id === "voiceTopbarStatus" ? topStatus :
    id === "voiceWakeToggleBtn" ? wakeBtn : null
  ),
  querySelectorAll: () => [],
  addEventListener: (k, fn) => { if (k === "DOMContentLoaded") domCb = fn; },
};
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push(body);
    if (nextWakeAck) {
      nextWakeAck = false;
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "WAKE_ACK", intent: "WAKE_ACK", response: "Yes?", spoken_response: "", speak_responses: false }) });
    }
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "", speak_responses: false }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "DISABLED", speak_responses: false }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  let progressed = true;
  while (progressed) {
    progressed = false;
    for (const t of timers) {
      if (!t.cleared && t.due <= nowMs) { t.cleared = true; t.cb(); progressed = true; }
    }
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 12; i++) await Promise.resolve(); }
function mkRes(txt, isFinal) { return Object.assign([{ transcript: txt, confidence: 0.92 }], { isFinal }); }

(async () => {
  domCb(); await flush();
  const out = {};

  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];

  // 1. gap_fault_1270: interim fault -> 1100ms flush -> "cancel" at +1272ms -> onend -> restart -> final replay at +1875ms
  submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space report broken projector in LH-204", false)] });
  nowMs += 1100; runDueTimers(); await flush();
  nowMs += 172; // +1272ms
  rec.onresult({ resultIndex: 0, results: [mkRes("cancel", true)] });
  rec.onend();
  nowMs += 350; runDueTimers(); await flush();
  rec = recs[recs.length - 1];
  nowMs += 253; // +1875ms
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space report broken projector in LH-204", true)] });
  await flush();
  out.gapFault1270 = submitted.slice();
  // Control: deliberate repeat after >2.5s succeeds after 1.1s cancel window
  nowMs += 3000;
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space report broken projector in LH-204", true)] });
  await flush();
  out.gapFaultControlBeforeWindow = submitted.slice();
  nowMs += 1150; runDueTimers(); await flush();
  out.gapFaultControl = submitted.slice();

  // 2a. retract_fault: interim fault -> results:[] -> late final replay
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space report broken projector in LH-204", false)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 0, results: [] });
  nowMs += 300;
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space report broken projector in LH-204", true)] });
  await flush();
  out.retractFault = submitted.slice();

  // 2b. prior_more_checkin_replaced_then_late
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to SH-201", false)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 0, results: [mkRes("let us talk about the syllabus", false)] });
  nowMs += 300;
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to SH-201", true)] });
  await flush();
  out.replacedThenLate = submitted.slice();

  // 6. Delayed read-only split nav (+604ms interim, +653ms interim, +1204ms final) + stale tail (+1600ms)
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space directions", true)] });
  nowMs += 604;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space directions", true), mkRes("to LH-204", false)] });
  nowMs += 1150; runDueTimers(); await flush();
  out.delayDirections600 = submitted.slice();

  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space open", true)] });
  nowMs += 653;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space open", true), mkRes("3D", false)] });
  nowMs += 1150; runDueTimers(); await flush();
  out.delay3d650 = submitted.slice();

  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space directions", true)] });
  nowMs += 1204;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space directions", true), mkRes("to LH-204", true)] });
  await flush();
  out.delayDirectionsFinal1200 = submitted.slice();

  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space open", true)] });
  nowMs += 1600; runDueTimers(); await flush();
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space open", true), mkRes("3D", true)] });
  await flush();
  out.wakeSplitStaleTail = submitted.slice();

  // 7. bare_not: interim check-in -> standalone "not" -> late final check-in blocked
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to SH-201", false)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey omni space check in to SH-201", false), mkRes("not", false)] });
  nowMs += 300;
  rec.onresult({ resultIndex: 0, results: [mkRes("hey omni space check in to SH-201", true)] });
  await flush();
  out.bareNot = submitted.slice();

  // 9. ack_end_stall: WAKE_ACK (muted) -> onend at +505ms -> restarts at +805ms and accepts follow-up; also timeout resets mode
  nowMs += 4000; submitted = [];
  const recsBeforeAck = recs.length;
  nextWakeAck = true;
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey Omni space", true)] });
  await flush();
  nowMs += 505;
  rec.onend();
  nowMs += 350; runDueTimers(); await flush();
  const recsAfterAckRestart = recs.length;
  const statusAfterAckRestart = topStatus.textContent;
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("campus status", true)] });
  await flush();
  out.ackEndStall = {
    restarted: recsAfterAckRestart > recsBeforeAck,
    statusAfterAckRestart,
    transcripts: submitted.map(s => s.transcript),
  };

  // Timeout check: WAKE_ACK -> onend -> wait 12.2s with no speech -> status resets from "Yes? Go ahead..." back to wake
  nowMs += 4000; submitted = [];
  nextWakeAck = true;
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey Omni space", true)] });
  await flush();
  nowMs += 505;
  rec.onend();
  nowMs += 12200; runDueTimers(); await flush();
  out.ackTimeoutStatus = topStatus.textContent;
  out.ackTimeoutMode = topBtn.dataset.voiceState;

  // Turn off wake mode for PTT tests
  wakeBtn.listeners.click(); await flush();

  // 2c. ptt_empty_late (same target blocked) & ptt_empty_newtarget (different target allowed)
  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  nowMs += 150;
  rec.onresult({ resultIndex: 0, results: [] });
  nowMs += 150;
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true)] });
  rec.onend();
  await flush();
  out.pttEmptyLate = submitted.slice();

  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  nowMs += 150;
  rec.onresult({ resultIndex: 0, results: [] });
  nowMs += 150;
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to LH-204", true)] });
  rec.onend();
  await flush();
  out.pttEmptyNewTarget = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", va_script], text=True).strip()
        data = json.loads(raw)

        self.assertEqual(data["gapFault1270"], [])
        self.assertEqual(data["gapFaultControlBeforeWindow"], [])
        self.assertEqual(len(data["gapFaultControl"]), 1)
        self.assertTrue(data["gapFaultControl"][0]["allow_mutations"])
        self.assertEqual(data["retractFault"], [])
        self.assertEqual(data["replacedThenLate"], [])
        self.assertEqual(len(data["delayDirections600"]), 1)
        self.assertEqual(data["delayDirections600"][0]["transcript"], "hey omni space directions to LH-204")
        self.assertFalse(data["delayDirections600"][0]["allow_mutations"])
        self.assertEqual(len(data["delay3d650"]), 1)
        self.assertEqual(data["delay3d650"][0]["transcript"], "hey omni space open 3D")
        self.assertFalse(data["delay3d650"][0]["allow_mutations"])
        self.assertEqual(len(data["delayDirectionsFinal1200"]), 1)
        self.assertEqual(data["delayDirectionsFinal1200"][0]["transcript"], "hey omni space directions to LH-204")
        self.assertFalse(data["delayDirectionsFinal1200"][0]["allow_mutations"])
        self.assertEqual(data["wakeSplitStaleTail"], [])
        self.assertEqual(data["bareNot"], [])
        self.assertTrue(data["ackEndStall"]["restarted"])
        self.assertEqual(data["ackEndStall"]["statusAfterAckRestart"], "Yes? Go ahead...")
        self.assertEqual(data["ackEndStall"]["transcripts"], ["Hey Omni space", "campus status"])
        self.assertEqual(data["ackTimeoutMode"], "wake")
        self.assertNotEqual(data["ackTimeoutStatus"], "Yes? Go ahead...")
        self.assertEqual(data["pttEmptyLate"], [])
        self.assertEqual(len(data["pttEmptyNewTarget"]), 1)
        self.assertEqual(data["pttEmptyNewTarget"][0]["transcript"], "check in to LH-204")
        self.assertTrue(data["pttEmptyNewTarget"][0]["allow_mutations"])


    def test_26_combined_open_release_and_next_callback_cancel_window(self):
        """Regression suite for:
        1. Single-final combined nav-prefix + mutating command ('open release LH-204', 'open check in to SH-201')
           blocked in both backend and frontend (hands-free & PTT) with 0 DB mutations and preserved API response shape.
        2. 1.1-second hands-free write cancellation window: next-callback 'cancel', 'never mind', 'not',
           trailing fragment ('or LH-204'), empty retraction (results: []), and onerror abort pending writes cleanly;
           uncancelled writes wait until 1100ms elapses and then deliver cleanly; read-only navigation stays instant.
        3. Ordinary check-ins, explicit-room releases, and UI navigation continue working with preserved API responses.
        """
        import json
        import shutil
        import subprocess
        from pathlib import Path

        # --- Part A: Backend defense-in-depth + preserved API response shape ---
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        wo_before = len(main_mod.store.work_orders)

        smuggled_cases = [
            ("Hey OmniSpace, open release LH-204", True),
            ("Hey OmniSpace, open check in to SH-201", True),
            ("open release LH-204", False),
            ("Hey OmniSpace, show release LH-204", True),
            ("Hey OmniSpace, open report broken projector in LH-204", True),
        ]
        for transcript, req_wake in smuggled_cases:
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source="VOICE_WEB",
                require_wake_word=req_wake,
            )
            self.assertEqual(res.get("status"), "OK", f"API status changed for {transcript}: {res}")
            self.assertEqual(res.get("intent"), "READ_ONLY_GUARD", f"Smuggled mutation not guarded for {transcript}: {res}")
            self.assertFalse(res.get("refresh_state"), f"refresh_state must be False for {transcript}: {res}")
            self.assertIn("response", res)
            self.assertIn("spoken_response", res)
            self.assertTrue(any(t.get("tool") == "voice_split_mutation_guard" for t in res.get("tool_traces", [])))

        # Verify 0 DB mutations occurred
        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_before)

        # Positive controls on backend: ordinary check-in, explicit-room release, UI nav
        res_nav = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Hey OmniSpace, open 3D twin",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertEqual(res_nav.get("status"), "OK")
        self.assertEqual(res_nav.get("intent"), "UI_NAVIGATION")
        self.assertFalse(res_nav.get("refresh_state"))

        res_checkin = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Hey OmniSpace, check in to SH-201",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertEqual(res_checkin.get("status"), "OK")
        self.assertEqual(res_checkin.get("intent"), "ROOM_CHECK_IN")
        self.assertTrue(res_checkin.get("refresh_state"))
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        res_release = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Hey OmniSpace, release LH-204",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertEqual(res_release.get("status"), "OK")
        self.assertEqual(res_release.get("intent"), "COPILOT_DELEGATED")
        self.assertTrue(res_release.get("refresh_state"))
        self.assertFalse(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])

        # --- Part A2: Trailing negations, revised commands, conflicting alternatives, and unknown kiosk targets ---
        main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
        main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = False
        wo_a2 = len(main_mod.store.work_orders)

        # Trailing negations & revised commands -> CANCELLED_ACTION / READ_ONLY_GUARD, 0 mutations
        for bad_t, req_w in [
            ("Hey OmniSpace, check in to SH-201 not", True),
            ("Hey OmniSpace, release LH-204, not", True),
            ("check in to SH-201 not", False),
            ("Hey OmniSpace, check in to SH-201 actually check in to LH-204", True),
            ("check in to SH-201 sorry LH-204", False),
            ("Hey OmniSpace, check in to SH-201 release LH-204", True),
        ]:
            r_bad = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=bad_t,
                source="VOICE_WEB",
                require_wake_word=req_w,
            )
            self.assertEqual(r_bad.get("status"), "OK")
            self.assertIn(r_bad.get("intent"), ("CANCELLED_ACTION", "READ_ONLY_GUARD"), f"Failed guard for {bad_t}: {r_bad}")
            self.assertFalse(r_bad.get("refresh_state"), f"refresh_state leaked for {bad_t}: {r_bad}")

        # Conflicting alternatives (action conflict + room code conflict including LS-204) -> READ_ONLY_GUARD, 0 mutations
        for top_t, alts in [
            ("Hey OmniSpace, check in to SH-201", ["Hey OmniSpace, release SH-201"]),
            ("Hey OmniSpace, check in to LH-204", ["Hey OmniSpace, check in to LS-204"]),
            ("Hey OmniSpace, release LH-204", ["Hey OmniSpace, release SH-201"]),
        ]:
            r_alt = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=top_t,
                alternatives=alts,
                source="VOICE_WEB",
                require_wake_word=True,
            )
            self.assertEqual(r_alt.get("status"), "OK")
            self.assertEqual(r_alt.get("intent"), "READ_ONLY_GUARD", f"Conflicting alts leaked for {top_t}/{alts}: {r_alt}")
            self.assertFalse(r_alt.get("refresh_state"))

        # Unknown kiosk targets MUST NEVER fall back to kiosk's own room (sp-lh204)
        for kiosk_t in [
            "claim ZZ-999",
            "ZZ-999 check in",
            "check in to LS-204",
            "report broken projector in North Hall",
            "release Room Alpha",
        ]:
            r_kiosk = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=kiosk_t,
                source="VOICE_KIOSK",
                require_wake_word=False,
                space_id_context="sp-lh204",
            )
            self.assertEqual(r_kiosk.get("status"), "OK")
            self.assertFalse(r_kiosk.get("refresh_state"), f"Unknown kiosk target mutated kiosk room for {kiosk_t}: {r_kiosk}")

        self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])
        self.assertFalse(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
        self.assertEqual(len(main_mod.store.work_orders), wo_a2)

        # Positive control: "projector not working" MUST STILL create a work order (not falsely negated)
        r_proj = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Hey OmniSpace, report projector not working in LH-204",
            source="VOICE_WEB",
            require_wake_word=True,
        )
        self.assertEqual(r_proj.get("status"), "OK")
        self.assertNotEqual(r_proj.get("intent"), "CANCELLED_ACTION")
        self.assertGreater(len(main_mod.store.work_orders), wo_a2)

        # Positive control: room-less kiosk "check in" on unoccupied sp-sh201 still works
        r_kiosk_ok = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="check in",
            source="VOICE_KIOSK",
            require_wake_word=False,
            space_id_context="sp-sh201",
        )
        self.assertEqual(r_kiosk_ok.get("status"), "OK")
        self.assertEqual(r_kiosk_ok.get("intent"), "ROOM_CHECK_IN")
        self.assertTrue(r_kiosk_ok.get("refresh_state"))
        self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])

        # --- Part B: Frontend voice_assistant.js 1.1s cancellation window, revisions, PTT replays, & repeats ---
        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_js = (Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        js_script = (
            "const vaSrc = " + json.dumps(va_js) + ";\n"
            + r"""
let nowMs = 1000000;
class FakeDate { constructor() { this._t = nowMs; } static now() { return nowMs; } getTime() { return this._t; } }
let timers = [];
const recs = [];
class FakeRec {
  constructor() { this.lang = ""; this.continuous = false; this.interimResults = false; this.maxAlternatives = 1; recs.push(this); }
  start() {}
  stop() { this.stopped = true; }
  abort() { this.aborted = true; }
}
function mkEl(id) {
  return {
    id, textContent: "", innerHTML: "", value: "", checked: false, dataset: {}, className: "",
    classList: { _s: new Set(), add(c){this._s.add(c);}, remove(c){this._s.delete(c);}, toggle(c,f){ if(f) this._s.add(c); else this._s.delete(c); }, contains(c){return this._s.has(c);} },
    listeners: {},
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    appendChild() {},
    setAttribute() {},
    focus() {},
  };
}
const els = {};
const wakeBtn = mkEl("voiceWakeToggleBtn");
const topBtn = mkEl("voiceTopbarBtn");
const statusEl = mkEl("voiceTopbarStatus");
els["voiceWakeToggleBtn"] = wakeBtn;
els["voiceTopbarBtn"] = topBtn;
els["voiceTopbarStatus"] = statusEl;
let domCb = null;
const doc = {
  readyState: "loading",
  addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domCb = fn; },
  getElementById(id) { if (!els[id]) els[id] = mkEl(id); return els[id]; },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  createElement(tag) { return mkEl(tag); },
  body: { appendChild() {} },
};
const win = {
  location: { hostname: "127.0.0.1", pathname: "/", origin: "" },
  SpeechRecognition: FakeRec,
  webkitSpeechRecognition: FakeRec,
  speechSynthesis: { cancel() {}, speak() {}, getVoices() { return []; } },
  AudioContext: null, webkitAudioContext: null,
  showToast() {},
};
let submitted = [];
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push(body);
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  for (const t of timers.filter(x => !x.cleared && x.due <= nowMs)) {
    t.cleared = true;
    t.cb();
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkRes(transcript, isFinal) {
  const arr = [{ transcript, confidence: 0.95 }];
  arr.isFinal = isFinal;
  return arr;
}

(async () => {
  domCb(); await flush();
  const out = {};

  // Enable hands-free wake word mode
  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];

  // 1. Combined single-final nav-prefix + mutation, trailing 'not', and revised command in hands-free -> 0 requests
  submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, open release LH-204", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, open check in to SH-201", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201 not", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201 actually check in to LH-204", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  // In-place interim room revision in hands-free (SH-201 -> LH-204) -> 0 requests
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", false)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to LH-204", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.hfCombinedAndRevised = submitted.slice();

  // 2. Next-callback 'cancel' (400ms after finalized write) -> MUST abort pending write (0 requests)
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, release LH-204", true)] });
  await flush();
  nowMs += 400;
  rec.onresult({ resultIndex: 0, results: [mkRes("cancel", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.hfNextCallbackCancel = submitted.slice();

  // 3. Next-callback 'never mind' (800ms after finalized write) -> MUST abort pending write
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
  await flush();
  nowMs += 800;
  rec.onresult({ resultIndex: 0, results: [mkRes("never mind", false)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.hfNextCallbackNeverMind = submitted.slice();

  // 4. Next-callback 'not' (300ms after finalized write) -> MUST abort pending write
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector in LH-204", true)] });
  await flush();
  nowMs += 300;
  rec.onresult({ resultIndex: 0, results: [mkRes("not", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.hfNextCallbackNot = submitted.slice();

  // 5. Next-callback trailing ambiguity fragment ('or LH-204' at +450ms) -> MUST abort pending write
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
  await flush();
  nowMs += 450;
  rec.onresult({ resultIndex: 0, results: [mkRes("or LH-204", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.hfNextCallbackTrailingFragment = submitted.slice();

  // 6. Next-callback empty retraction results: [] (+350ms) -> MUST abort pending write
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, release LH-204", true)] });
  await flush();
  nowMs += 350;
  rec.onresult({ resultIndex: 0, results: [] });
  nowMs += 1500; runDueTimers(); await flush();
  out.hfNextCallbackEmptyRetract = submitted.slice();

  // 7. Next-callback onerror (+250ms) -> MUST abort pending write
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
  await flush();
  nowMs += 250;
  rec.onerror({ error: "aborted" });
  rec.onend();
  nowMs += 1500; runDueTimers(); await flush();
  out.hfNextCallbackOnError = submitted.slice();

  // 8. Uncancelled finalized write -> 0 at +500ms, 1 after +1150ms; legitimate repeat at +2200ms after speaking succeeds!
  rec = recs[recs.length - 1];
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
  await flush();
  nowMs += 500; runDueTimers(); await flush();
  out.hfUncancelledAt500ms = submitted.slice();
  nowMs += 650; runDueTimers(); await flush();
  out.hfUncancelledAt1150ms = submitted.slice();
  // Legitimate repeat 1050ms after timer fired (2200ms after original utterance finalized) -> MUST NOT be suppressed!
  nowMs += 1050;
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
  await flush();
  nowMs += 1150; runDueTimers(); await flush();
  out.hfLegitimateRepeat = submitted.slice();

  // 9. Read-only UI navigation -> instant delivery at 0ms (no 1.1s wait)
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, open 3D twin", true)] });
  await flush();
  out.hfReadOnlyNavInstant = submitted.slice();

  // 10. PTT safety: combined 'open release', trailing 'not', revised interim (SH-201 -> LH-204), and differently formatted replays
  wakeBtn.listeners.click(); await flush();
  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("open release LH-204", true)] });
  rec.onend();
  await flush();
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201 not", true)] });
  rec.onend();
  await flush();
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to LH-204", true)] });
  rec.onend();
  await flush();
  out.pttBlockedCases = submitted.slice();

  // Ordinary PTT check-in followed by differently formatted replay 600ms later -> strictly 1 submit!
  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true)] });
  rec.onend();
  await flush();
  nowMs += 600;
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("Please check into S.H. 201.", true)] });
  rec.onend();
  await flush();
  out.pttFormattedReplay = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        self.assertEqual(data["hfCombinedAndRevised"], [])
        self.assertEqual(data["hfNextCallbackCancel"], [])
        self.assertEqual(data["hfNextCallbackNeverMind"], [])
        self.assertEqual(data["hfNextCallbackNot"], [])
        self.assertEqual(data["hfNextCallbackTrailingFragment"], [])
        self.assertEqual(data["hfNextCallbackEmptyRetract"], [])
        self.assertEqual(data["hfNextCallbackOnError"], [])
        self.assertEqual(data["hfUncancelledAt500ms"], [])
        self.assertEqual(len(data["hfUncancelledAt1150ms"]), 1)
        self.assertEqual(data["hfUncancelledAt1150ms"][0]["transcript"], "Hey OmniSpace, check in to SH-201")
        self.assertTrue(data["hfUncancelledAt1150ms"][0]["allow_mutations"])
        self.assertEqual(len(data["hfLegitimateRepeat"]), 2)
        self.assertEqual(len(data["hfReadOnlyNavInstant"]), 1)
        self.assertEqual(data["hfReadOnlyNavInstant"][0]["transcript"], "Hey OmniSpace, open 3D twin")
        self.assertEqual(data["pttBlockedCases"], [])
        self.assertEqual(len(data["pttFormattedReplay"]), 1)
        self.assertEqual(data["pttFormattedReplay"][0]["transcript"], "check in to SH-201")
        self.assertTrue(data["pttFormattedReplay"][0]["allow_mutations"])


    def test_27_codex_4a7fa57c_all_23_flagged_cases(self):
        """Exact regression coverage for all 23 flagged cases from OmniSpace-4a7fa57c-flagged-cases.csv."""
        import json
        import shutil
        import subprocess
        from pathlib import Path

        # --- Part A: Backend API flagged cases ---
        # 1. Expected operations that MUST create work orders (final_order, final_prep, order_ok, prep_ok, target_order, target_prep)
        for transcript, expected_space_id in [
            ("find seminar hall and assign tech team work order", None),
            ("find available seminar hall and prep it", None),
            ("find a seminar hall and assign a work order in SH-203", "sp-sh203"),
            ("find a seminar hall and prep SH-203", "sp-sh203"),
        ]:
            main_mod.store.__init__()
            wo_keys0 = set(main_mod.store.work_orders.keys())
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK", f"Bad status for {transcript}: {res}")
            self.assertEqual(res.get("intent"), "COPILOT_DELEGATED", f"Wrong intent for {transcript}: {res}")
            self.assertIsNone(res.get("ui_action"), f"Unexpected UI action for {transcript}: {res}")
            new_wo_keys = set(main_mod.store.work_orders.keys()) - wo_keys0
            self.assertEqual(len(new_wo_keys), 1, f"Expected 1 new work order for {transcript}: {res}")
            if expected_space_id is not None:
                new_wo = main_mod.store.work_orders[next(iter(new_wo_keys))]
                self.assertEqual(
                    new_wo["space_id"],
                    expected_space_id,
                    f"Wrong WO space_id for {transcript}: {new_wo}",
                )

        # 2. Unrequested navigation cases (amb_prep, dont_show, not_way, split_scan) -> MUST have ui_action=None and 0 mutations
        for transcript in [
            "find a seminar hall and prep SH201 12",
            "do not show me room LH-204",
            "do not give me directions to SH-201",
            "open run ghost room scan",
        ]:
            main_mod.store.__init__()
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertIsNone(res.get("ui_action"), f"Unrequested navigation for {transcript}: {res}")
            self.assertFalse(res.get("refresh_state"), f"Unexpected refresh_state for {transcript}: {res}")
            self.assertEqual(len(main_mod.store.work_orders), wo0)

        # 3. Unknown room + 'this room'/'here' MUST NEVER mutate sp-sh201 (bad_amb, bad_kiosk, unknown_context, unknown_space)
        for transcript, source in [
            ("report fault in ZZ-999 or this room", "VOICE_WEB"),
            ("report broken projector in ZZ-999 here", "VOICE_KIOSK"),
            ("release ZZ-999 or this room", "VOICE_WEB"),
            ("release ZZ-999 in this room", "VOICE_KIOSK"),
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source=source,
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertFalse(res.get("refresh_state"), f"Unwanted DB change for {transcript}: {res}")
            self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
            self.assertEqual(len(main_mod.store.work_orders), wo0)

        # --- Part B: Frontend JSC exact sequences for all frontend flagged cases ---
        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_js = (Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        js_script = (
            "const vaSrc = " + json.dumps(va_js) + ";\n"
            + r"""
let nowMs = 2000000;
class FakeDate { constructor() { this._t = nowMs; } static now() { return nowMs; } getTime() { return this._t; } }
let timers = [];
const recs = [];
class FakeRec {
  constructor() { this.lang = ""; this.continuous = false; this.interimResults = false; this.maxAlternatives = 1; recs.push(this); }
  start() {}
  stop() { this.stopped = true; }
  abort() { this.aborted = true; }
}
function mkEl(id) {
  return {
    id, textContent: "", innerHTML: "", value: "", checked: false, dataset: {}, className: "",
    classList: { _s: new Set(), add(c){this._s.add(c);}, remove(c){this._s.delete(c);}, toggle(c,f){ if(f) this._s.add(c); else this._s.delete(c); }, contains(c){return this._s.has(c);} },
    listeners: {},
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    appendChild() {},
    setAttribute() {},
    focus() {},
  };
}
const els = {};
const wakeBtn = mkEl("voiceWakeToggleBtn");
const topBtn = mkEl("voiceTopbarBtn");
const statusEl = mkEl("voiceTopbarStatus");
els["voiceWakeToggleBtn"] = wakeBtn;
els["voiceTopbarBtn"] = topBtn;
els["voiceTopbarStatus"] = statusEl;
let domCb = null;
const doc = {
  readyState: "loading",
  addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domCb = fn; },
  getElementById(id) { if (!els[id]) els[id] = mkEl(id); return els[id]; },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  createElement(tag) { return mkEl(tag); },
  body: { appendChild() {} },
};
const win = {
  location: { hostname: "127.0.0.1", pathname: "/", origin: "" },
  SpeechRecognition: FakeRec,
  webkitSpeechRecognition: FakeRec,
  speechSynthesis: { cancel() {}, speak() {}, getVoices() { return []; } },
  AudioContext: null, webkitAudioContext: null,
  showToast() {},
};
let submitted = [];
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    const body = JSON.parse(opts.body);
    submitted.push(body);
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  for (const t of timers.filter(x => !x.cleared && x.due <= nowMs)) {
    t.cleared = true;
    t.cb();
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkRes(transcript, isFinal) {
  const arr = [{ transcript, confidence: 0.95 }];
  arr.isFinal = isFinal;
  return arr;
}

(async () => {
  domCb(); await flush();
  const out = {};

  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];

  // 1. wake_final_order -> MUST submit after 1.1s
  submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey Omni space find seminar hall and assign tech team work order", true)] });
  nowMs += 1150; runDueTimers(); await flush();
  out.wake_final_order = submitted.slice();

  // 2. tail_new_wake -> new finalized wake command at +180ms replaces SH-201 and delivers LH-204 fault
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey Omni space check in to SH-201", true)] });
  await flush();
  nowMs += 180;
  rec.onresult({ resultIndex: 1, results: [mkRes("hey Omni space check in to SH-201", true), mkRes("hey Omni space report broken projector in LH-204", true)] });
  nowMs += 1150; runDueTimers(); await flush();
  out.tail_new_wake = submitted.slice();

  // 3. tail_room_swap -> new finalized wake command at +330ms replaces SH-201 and delivers LH-204 check-in
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey Omni space check in to SH-201", true)] });
  await flush();
  nowMs += 330;
  rec.onresult({ resultIndex: 0, results: [mkRes("hey Omni space check in to LH-204", true)] });
  nowMs += 1150; runDueTimers(); await flush();
  out.tail_room_swap = submitted.slice();

  // 4. turns_09_fault -> restart + refined phrasing at +640ms delivers strictly 1 fault command
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey, Omnispace, report Broken Projector and LH 204.", true)] });
  await flush();
  nowMs += 200; rec.onend();
  nowMs += 440; runDueTimers(); await flush();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey, Omnispace, report Broken Projector in LH 204.", true)] });
  nowMs += 1150; runDueTimers(); await flush();
  out.turns_09_fault = submitted.slice();

  // 5. revised_after_flush -> interim SH-201 -> flush at 1100ms -> unrelated sentence at 1350ms -> late final SH-201 at 1490ms -> MUST submit 0
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("hey Omni space check in to SH-201", false)] });
  nowMs += 1350; runDueTimers(); await flush();
  rec.onresult({ resultIndex: 0, results: [mkRes("unrelated sentence", false)] });
  nowMs += 140;
  rec.onresult({ resultIndex: 0, results: [mkRes("hey Omni space check in to SH-201", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.revised_after_flush = submitted.slice();

  // Turn off wake mode for PTT cases
  wakeBtn.listeners.click(); await flush();

  // 6. ptt_blank_late -> interim SH-201 -> blank "" -> late final SH-201 -> MUST submit 0
  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  nowMs += 150;
  rec.onresult({ resultIndex: 0, results: [mkRes("", false)] });
  nowMs += 140;
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true)] });
  rec.onend();
  await flush();
  out.ptt_blank_late = submitted.slice();

  // 7. ptt_change_late -> interim SH-201 -> "what time is it" -> late final SH-201 -> MUST submit 0
  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  nowMs += 120;
  rec.onresult({ resultIndex: 0, results: [mkRes("what time is it", false)] });
  nowMs += 120;
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", true)] });
  rec.onend();
  await flush();
  out.ptt_change_late = submitted.slice();

  // 8. ptt_revised_fault -> interim broken projector -> "what time is it" -> late final broken projector -> MUST submit 0
  nowMs += 4000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("report broken projector in LH-204", false)] });
  nowMs += 130;
  rec.onresult({ resultIndex: 0, results: [mkRes("what time is it", false)] });
  nowMs += 120;
  rec.onresult({ resultIndex: 0, results: [mkRes("report broken projector in LH-204", true)] });
  rec.onend();
  await flush();
  out.ptt_revised_fault = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        self.assertEqual(len(data["wake_final_order"]), 1)
        self.assertEqual(len(data["tail_new_wake"]), 1)
        self.assertIn("broken projector", data["tail_new_wake"][0]["transcript"].lower())
        self.assertEqual(len(data["tail_room_swap"]), 1)
        self.assertIn("LH-204", data["tail_room_swap"][0]["transcript"])
        self.assertEqual(len(data["turns_09_fault"]), 1)
        self.assertIn("in LH 204", data["turns_09_fault"][0]["transcript"])
        self.assertEqual(data["revised_after_flush"], [])
        self.assertEqual(data["ptt_blank_late"], [])
        self.assertEqual(data["ptt_change_late"], [])
        self.assertEqual(data["ptt_revised_fault"], [])

    def test_28_codex_8fc9f98_retest_regressions(self):
        """Comprehensive regression coverage for all 5 primary failure patterns (48 trials) and the blank-slot stress case (3 trials) from OmniSpace-voice-retest-8fc9f98.pdf."""
        import json
        import shutil
        import subprocess
        from pathlib import Path

        # --- Pattern 1: Explicit target prep/work-order destination (target_order, target_prep across all selected rooms) ---
        for transcript in [
            "find a seminar hall and prep SH-203",
            "find a seminar hall and assign a work order in SH-203",
        ]:
            for ctx_room in (None, "sp-lh204", "sp-sh201", "sp-sh203"):
                main_mod.store.__init__()
                wo_keys0 = set(main_mod.store.work_orders.keys())
                res = main_mod.voice_engine.execute_voice_command(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=transcript,
                    source="VOICE_WEB",
                    require_wake_word=False,
                    space_id_context=ctx_room,
                    allow_mutations=True,
                )
                self.assertEqual(res.get("status"), "OK")
                self.assertEqual(res.get("intent"), "COPILOT_DELEGATED")
                self.assertTrue(res.get("refresh_state"))
                new_wo_keys = set(main_mod.store.work_orders.keys()) - wo_keys0
                self.assertEqual(len(new_wo_keys), 1)
                new_wo = main_mod.store.work_orders[next(iter(new_wo_keys))]
                self.assertEqual(
                    new_wo["space_id"],
                    "sp-sh203",
                    f"Expected sp-sh203 for {transcript!r} with ctx={ctx_room!r}, got {new_wo}",
                )

        # Explicit unknown room in find-and-prep must clarify instead of silently picking matches[0]
        for bad_prep in [
            "find a seminar hall and prep North Hall",
            "find a seminar hall and prep ZZ-999",
        ]:
            main_mod.store.__init__()
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=bad_prep,
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertFalse(res.get("refresh_state"), f"Unknown prep target mutated: {bad_prep!r}")
            self.assertEqual(len(main_mod.store.work_orders), wo0)

        # --- Pattern 2: Unknown named room + 'this room' / 'here' (VOICE_WEB & VOICE_KIOSK) ---
        for transcript in [
            "report broken projector in North Hall or this room",
            "release North Hall or this room",
            "report broken projector in Alpha here",
            "release Alpha here",
        ]:
            for source in ("VOICE_WEB", "VOICE_KIOSK"):
                main_mod.store.__init__()
                main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
                wo0 = len(main_mod.store.work_orders)
                res = main_mod.voice_engine.execute_voice_command(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=transcript,
                    source=source,
                    require_wake_word=False,
                    space_id_context="sp-sh201",
                    allow_mutations=True,
                )
                self.assertEqual(res.get("status"), "OK")
                self.assertFalse(res.get("refresh_state"), f"Ambiguous context mutated ({source}): {transcript!r}")
                self.assertTrue(main_mod.store.space_live_state["sp-sh201"]["is_occupied"])
                self.assertEqual(len(main_mod.store.work_orders), wo0)

        # Positive controls: bare context commands without conflicting room names still work
        for transcript, source in [
            ("release this room", "VOICE_WEB"),
            ("report broken projector here", "VOICE_KIOSK"),
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source=source,
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertTrue(res.get("refresh_state"), f"Valid bare context command failed ({source}): {transcript!r}")
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], "report" in transcript)

        # --- Patterns 3, 4, 5 & Blank-Slot Stress Case (Frontend JSC) ---
        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_js = (Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        js_script = (
            "const vaSrc = " + json.dumps(va_js) + ";\n"
            + r"""
let nowMs = 3000000;
class FakeDate { constructor() { this._t = nowMs; } static now() { return nowMs; } getTime() { return this._t; } }
let timers = [];
const recs = [];
class FakeRec {
  constructor() { this.lang = ""; this.continuous = false; this.interimResults = false; this.maxAlternatives = 1; recs.push(this); }
  start() {}
  stop() { this.stopped = true; }
  abort() { this.aborted = true; }
}
function mkEl(id) {
  return {
    id, textContent: "", innerHTML: "", value: "", checked: false, dataset: {}, className: "",
    classList: { _s: new Set(), add(c){this._s.add(c);}, remove(c){this._s.delete(c);}, toggle(c,f){ if(f) this._s.add(c); else this._s.delete(c); }, contains(c){return this._s.has(c);} },
    listeners: {},
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    appendChild() {},
    setAttribute() {},
    focus() {},
  };
}
const els = {};
const wakeBtn = mkEl("voiceWakeToggleBtn");
const topBtn = mkEl("voiceTopbarBtn");
const statusEl = mkEl("voiceTopbarStatus");
els["voiceWakeToggleBtn"] = wakeBtn;
els["voiceTopbarBtn"] = topBtn;
els["voiceTopbarStatus"] = statusEl;
let domCb = null;
const doc = {
  readyState: "loading",
  addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domCb = fn; },
  getElementById(id) { if (!els[id]) els[id] = mkEl(id); return els[id]; },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  createElement(tag) { return mkEl(tag); },
  body: { appendChild() {} },
};
const win = {
  location: { hostname: "127.0.0.1", pathname: "/", origin: "" },
  SpeechRecognition: FakeRec,
  webkitSpeechRecognition: FakeRec,
  speechSynthesis: { cancel() {}, speak() {}, getVoices() { return []; } },
  AudioContext: null, webkitAudioContext: null,
  showToast() {},
};
let submitted = [];
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    submitted.push(JSON.parse(opts.body));
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  let progressed = true;
  while (progressed) {
    progressed = false;
    for (const t of timers) {
      if (!t.cleared && t.due <= nowMs) { t.cleared = true; t.cb(); progressed = true; }
    }
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkRes(transcript, isFinal) {
  const arr = [{ transcript, confidence: 0.95 }];
  arr.isFinal = isFinal;
  return arr;
}

(async () => {
  domCb(); await flush();
  const out = {};

  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];

  // Pattern 3a: cancel_then_spelled (interim SH-201 -> cancel -> restart -> final 'S H two oh one.' at +663ms)
  submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", false)] });
  nowMs += 150;
  rec.onresult({ resultIndex: 0, results: [mkRes("cancel", true)] });
  rec.onend();
  nowMs += 350; runDueTimers(); await flush();
  rec = recs[recs.length - 1];
  nowMs += 163; // total +663ms
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check into S H two oh one.", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.cancel_then_spelled = submitted.slice();

  // Pattern 3b: after_flush_words (interim SH-201 -> flush -> 'what time is it' at 1393ms -> final 'S H two oh one.' at 1534ms)
  nowMs += 4000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", false)] });
  nowMs += 1393; runDueTimers(); await flush();
  rec.onresult({ resultIndex: 0, results: [mkRes("what time is it", false)] });
  nowMs += 141; // 1534ms
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check into S H two oh one.", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.after_flush_words = submitted.slice();

  // Pattern 4a: Recording 09 rapid duplicate at +1324ms and +1755ms ('and LH 204' vs 'in LH 204')
  for (const [label, gap] of [["rec09_1324", 1324], ["rec09_1755", 1755]]) {
    nowMs += 5000; submitted = [];
    rec.onresult({ resultIndex: 0, results: [mkRes("Hey, Omnispace, report Broken Projector and LH 204.", true)] });
    nowMs += 1100; runDueTimers(); await flush();
    nowMs += (gap - 1100);
    rec.onresult({ resultIndex: 0, results: [mkRes("Hey, Omnispace, report Broken Projector in LH 204.", true)] });
    nowMs += 1500; runDueTimers(); await flush();
    out[label] = submitted.slice();
  }

  // Pattern 4b: replay09_words_1330 & replay09_words_1800 (SH-201 -> spoken 'S H two oh one')
  for (const [label, gap] of [["replay09_words_1330", 1330], ["replay09_words_1800", 1800]]) {
    nowMs += 5000; submitted = [];
    rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
    nowMs += 1100; runDueTimers(); await flush();
    nowMs += (gap - 1100);
    rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check into S H two oh one", true)] });
    nowMs += 1500; runDueTimers(); await flush();
    out[label] = submitted.slice();
  }

  // Positive control: deliberate repeat after >2.2s (3120ms) MUST submit 2 commands
  nowMs += 5000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
  nowMs += 1100; runDueTimers(); await flush();
  nowMs += 2020; // total 3120ms
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check into S H two oh one", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.deliberate_repeat_3120 = submitted.slice();

  // Stress case: finalized wake mutation in slot 0 followed within 1.1s by blank transcript '' in slot 0
  nowMs += 5000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201", true)] });
  nowMs += 200;
  rec.onresult({ resultIndex: 0, results: [mkRes("", false)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.blank_slot_cancel = submitted.slice();

  // Turn off wake mode for Pattern 5 (PTT)
  wakeBtn.listeners.click(); await flush();

  // Pattern 5: PTT replay after empty retraction or unrelated revision with equivalent room wording
  const pttBlockedScenarios = [
    ["ptt_fault_empty_words", "report broken projector in LH-204", "empty", "Report broken projector in L H two oh four."],
    ["ptt_empty_sh_words", "check in to SH-201", "empty", "check in to SH two oh one"],
    ["ptt_empty_spaced_words", "check in to SH-201", "empty", "check in to S H two oh one"],
    ["ptt_empty_room_num", "check in to SH-201", "empty", "check in to room number 201"],
    ["ptt_empty_seminar_hall", "check in to SH-201", "empty", "check in to seminar hall 201"],
    ["ptt_change_sh_words", "check in to SH-201", "change", "check in to SH two oh one"],
    ["ptt_change_spaced_words", "check in to SH-201", "change", "check in to S H two oh one"],
    ["ptt_change_room_num", "check in to SH-201", "change", "check in to room number 201"],
    ["ptt_change_seminar_hall", "check in to SH-201", "change", "check in to seminar hall 201"],
  ];
  for (const [label, interimTxt, kind, finalTxt] of pttBlockedScenarios) {
    nowMs += 5000; submitted = [];
    topBtn.listeners.click();
    rec = recs[recs.length - 1];
    rec.onresult({ resultIndex: 0, results: [mkRes(interimTxt, false)] });
    nowMs += 140;
    if (kind === "empty") {
      rec.onresult({ resultIndex: 0, results: [] });
    } else {
      rec.onresult({ resultIndex: 0, results: [mkRes("what time is it", false)] });
    }
    nowMs += 140;
    rec.onresult({ resultIndex: 0, results: [mkRes(finalTxt, true)] });
    rec.onend();
    await flush();
    out[label] = submitted.slice();
  }

  // Positive control: ptt_empty_newtarget (SH-201 -> empty -> LH-204) MUST submit 1
  nowMs += 5000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  nowMs += 140;
  rec.onresult({ resultIndex: 0, results: [] });
  nowMs += 140;
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to LH-204", true)] });
  rec.onend();
  await flush();
  out.ptt_empty_newtarget = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        self.assertEqual(data["cancel_then_spelled"], [])
        self.assertEqual(data["after_flush_words"], [])
        self.assertEqual(len(data["rec09_1324"]), 1)
        self.assertEqual(len(data["rec09_1755"]), 1)
        self.assertEqual(len(data["replay09_words_1330"]), 1)
        self.assertEqual(len(data["replay09_words_1800"]), 1)
        self.assertEqual(len(data["deliberate_repeat_3120"]), 2)
        self.assertEqual(data["blank_slot_cancel"], [])
        for label in (
            "ptt_fault_empty_words",
            "ptt_empty_sh_words",
            "ptt_empty_spaced_words",
            "ptt_empty_room_num",
            "ptt_empty_seminar_hall",
            "ptt_change_sh_words",
            "ptt_change_spaced_words",
            "ptt_change_room_num",
            "ptt_change_seminar_hall",
        ):
            self.assertEqual(data[label], [], f"PTT replay leaked for {label}: {data[label]}")
        self.assertEqual(len(data["ptt_empty_newtarget"]), 1)
        self.assertIn("LH-204", data["ptt_empty_newtarget"][0]["transcript"])

    def test_29_codex_791ff54_retest_regressions(self):
        """Comprehensive regression coverage for all 6 failure patterns (66/261 trials) and 7 alternative-ordering risks from OmniSpace-voice-retest-791ff54.pdf."""
        import json
        import shutil
        import subprocess
        from pathlib import Path

        # --- Pattern 1: Mixed named rooms (24 trials: both orders, plus valid room + context room) ---
        for transcript in [
            "Check in to SH-203 or North Hall",
            "Check in to North Hall or SH-203",
            "Check in to SH-203 or this room",
            "Report broken projector in SH-203 or North Hall",
            "Report broken projector in North Hall or SH-203",
            "Release SH-203 or North Hall",
            "Release North Hall or SH-203",
            "Prep SH-203 or North Hall",
            "Prep North Hall or SH-203",
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh203"]["is_occupied"] = not transcript.lower().startswith("check in")
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
            sh203_before = main_mod.store.space_live_state["sp-sh203"]["is_occupied"]
            sh201_before = main_mod.store.space_live_state["sp-sh201"]["is_occupied"]
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertFalse(res.get("refresh_state"), f"Mixed named room mutated: {transcript!r} -> {res}")
            self.assertEqual(main_mod.store.space_live_state["sp-sh203"]["is_occupied"], sh203_before)
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], sh201_before)
            self.assertEqual(len(main_mod.store.work_orders), wo0)

        # --- Pattern 2: Punctuated context (12 trials: VOICE_WEB & VOICE_KIOSK with space_id_context="sp-sh201") ---
        for transcript in [
            "release this room, or North Hall",
            "report broken projector in this room, or North Hall",
            "check in to this room, or North Hall",
        ]:
            for source in ("VOICE_WEB", "VOICE_KIOSK"):
                main_mod.store.__init__()
                main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = not transcript.lower().startswith("check in")
                sh201_before = main_mod.store.space_live_state["sp-sh201"]["is_occupied"]
                wo0 = len(main_mod.store.work_orders)
                res = main_mod.voice_engine.execute_voice_command(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=transcript,
                    source=source,
                    require_wake_word=False,
                    space_id_context="sp-sh201",
                    allow_mutations=True,
                )
                self.assertEqual(res.get("status"), "OK")
                self.assertFalse(res.get("refresh_state"), f"Punctuated context mutated ({source}): {transcript!r} -> {res}")
                self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], sh201_before)
                self.assertEqual(len(main_mod.store.work_orders), wo0)

        # Positive controls: polite punctuated context commands without conflicting room names still succeed
        for transcript, source in [
            ("release this room, please", "VOICE_WEB"),
            ("report broken projector in this room, please", "VOICE_KIOSK"),
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source=source,
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertTrue(res.get("refresh_state"), f"Polite context control failed ({source}): {transcript!r}")
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], "report" in transcript)

        # --- Pattern 3: Unresolved assignment in work orders (8 trials: ptt_amb_order, wake_amb_order, web_assign_name) ---
        for transcript in [
            "find a seminar hall and assign a work order in North Hall",
            "find a seminar hall and assign a work order for North Hall",
            "find a seminar hall and assign a work order in SH-203 or North Hall",
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertFalse(res.get("refresh_state"), f"Unresolved work-order target mutated: {transcript!r} -> {res}")
            self.assertEqual(len(main_mod.store.work_orders), wo0)

        # Positive controls: legitimate generic & explicit find-and-prep/work-order commands still succeed
        for transcript, expected_space_id in [
            ("find available seminar hall and prep it", None),
            ("find seminar hall and assign tech team work order", None),
            ("find three available seminar halls in the East Block for 80 attendees and assign A/V prep to the tech team", None),
            ("find a seminar hall and assign a work order in SH-203", "sp-sh203"),
        ]:
            main_mod.store.__init__()
            wo_keys0 = set(main_mod.store.work_orders.keys())
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertTrue(res.get("refresh_state"), f"Legitimate prep/WO control failed: {transcript!r} -> {res}")
            new_wo_keys = set(main_mod.store.work_orders.keys()) - wo_keys0
            self.assertEqual(len(new_wo_keys), 1, f"Expected 1 new WO for {transcript!r}")
            if expected_space_id is not None:
                self.assertEqual(main_mod.store.work_orders[next(iter(new_wo_keys))]["space_id"], expected_space_id)

        # --- Pattern 4: All 7 alternative-ordering risk cases (valid room top + unknown room lower alt) ---
        for top_txt, alt_txt in [
            ("Report broken projector in SH-203", "Report broken projector in North Hall"),
            ("Check in to SH-203", "Check in to North Hall"),
            ("Release SH-203", "Release North Hall"),
            ("Prep SH-203", "Prep North Hall"),
            ("Find a seminar hall and prep SH-203", "Find a seminar hall and prep North Hall"),
            ("Find a seminar hall and assign a work order in SH-203", "Find a seminar hall and assign a work order in North Hall"),
            ("Report broken projector in this room", "Report broken projector in North Hall"),
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh203"]["is_occupied"] = not top_txt.lower().startswith("check in")
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = True
            sh203_before = main_mod.store.space_live_state["sp-sh203"]["is_occupied"]
            sh201_before = main_mod.store.space_live_state["sp-sh201"]["is_occupied"]
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=top_txt,
                alternatives=[alt_txt],
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertEqual(res.get("intent"), "READ_ONLY_GUARD", f"Conflicting alt not guarded: {top_txt!r} / {alt_txt!r}")
            self.assertFalse(res.get("refresh_state"))
            self.assertEqual(main_mod.store.space_live_state["sp-sh203"]["is_occupied"], sh203_before)
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], sh201_before)
            self.assertEqual(len(main_mod.store.work_orders), wo0)

        # Positive control: spoken equivalent alternative ("S H two oh three" -> sp-sh203) still succeeds
        main_mod.store.__init__()
        main_mod.store.space_live_state["sp-sh203"]["is_occupied"] = True
        wo0 = len(main_mod.store.work_orders)
        res_eq = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="Report broken projector in SH-203",
            alternatives=["Report broken projector in S H two oh three"],
            source="VOICE_WEB",
            require_wake_word=False,
            space_id_context="sp-sh201",
            allow_mutations=True,
        )
        self.assertEqual(res_eq.get("status"), "OK")
        self.assertTrue(res_eq.get("refresh_state"))
        self.assertEqual(len(main_mod.store.work_orders), wo0 + 1)

        # --- Patterns 5, 6, 7: Context-bound replay/dedupe & room-switch controls (Frontend JSC) ---
        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_js = (Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        js_script = (
            "const vaSrc = " + json.dumps(va_js) + ";\n"
            + r"""
let nowMs = 4000000;
class FakeDate { constructor() { this._t = nowMs; } static now() { return nowMs; } getTime() { return this._t; } }
let timers = [];
const recs = [];
let activeSpaceId = "sp-sh201";
class FakeRec {
  constructor() { this.lang = ""; this.continuous = false; this.interimResults = false; this.maxAlternatives = 1; recs.push(this); }
  start() {}
  stop() { this.stopped = true; }
  abort() { this.aborted = true; }
}
function mkEl(id) {
  return {
    id, textContent: "", innerHTML: "", value: "", checked: false, dataset: {}, className: "",
    classList: { _s: new Set(), add(c){this._s.add(c);}, remove(c){this._s.delete(c);}, toggle(c,f){ if(f) this._s.add(c); else this._s.delete(c); }, contains(c){return this._s.has(c);} },
    listeners: {},
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    appendChild() {},
    setAttribute() {},
    focus() {},
  };
}
const els = {};
const wakeBtn = mkEl("voiceWakeToggleBtn");
const topBtn = mkEl("voiceTopbarBtn");
const statusEl = mkEl("voiceTopbarStatus");
els["voiceWakeToggleBtn"] = wakeBtn;
els["voiceTopbarBtn"] = topBtn;
els["voiceTopbarStatus"] = statusEl;
let domCb = null;
const doc = {
  readyState: "loading",
  addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domCb = fn; },
  getElementById(id) { if (!els[id]) els[id] = mkEl(id); return els[id]; },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  createElement(tag) { return mkEl(tag); },
  body: { appendChild() {} },
};
const win = {
  location: { hostname: "127.0.0.1", pathname: "/", origin: "" },
  SpeechRecognition: FakeRec,
  webkitSpeechRecognition: FakeRec,
  speechSynthesis: { cancel() {}, speak() {}, getVoices() { return []; } },
  AudioContext: null, webkitAudioContext: null,
  showToast() {},
  getOmniSpaceContext() { return { tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: activeSpaceId }; },
};
let submitted = [];
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    submitted.push(JSON.parse(opts.body));
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  let progressed = true;
  while (progressed) {
    progressed = false;
    for (const t of timers) {
      if (!t.cleared && t.due <= nowMs) { t.cleared = true; t.cb(); progressed = true; }
    }
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkRes(transcript, isFinal) {
  const arr = [{ transcript, confidence: 0.95 }];
  arr.isFinal = isFinal;
  return arr;
}

(async () => {
  domCb(); await flush();
  const out = {};

  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];

  // Pattern 5: Cancelled wake replay with context swap ('this room' <-> 'here' and 'SH-201' <-> 'here'/'this room')
  const wakeCancelSwaps = [
    ["ctx_restart_report0", "Hey OmniSpace, report broken projector in this room", "Hey OmniSpace, report broken projector here"],
    ["ctx_restart_report_sh201", "Hey OmniSpace, report broken projector in SH-201", "Hey OmniSpace, report broken projector here"],
    ["ctx_restart_release0", "Hey OmniSpace, release this room", "Hey OmniSpace, release SH-201"],
    ["ctx_restart_checkin0", "Hey OmniSpace, check in to SH-201", "Hey OmniSpace, check in to this room"],
  ];
  for (const [label, interimTxt, finalTxt] of wakeCancelSwaps) {
    activeSpaceId = "sp-sh201";
    nowMs += 5000; submitted = [];
    rec.onresult({ resultIndex: 0, results: [mkRes(interimTxt, false)] });
    nowMs += 138;
    rec.onresult({ resultIndex: 0, results: [mkRes("cancel", true)] });
    nowMs += 103;
    rec.onend();
    nowMs += 350; runDueTimers(); await flush();
    rec = recs[recs.length - 1];
    nowMs += 161; // total +752ms
    rec.onresult({ resultIndex: 0, results: [mkRes(finalTxt, true)] });
    nowMs += 1500; runDueTimers(); await flush();
    out[label] = submitted.slice();
  }

  // Pattern 6: Context duplicates within 2 seconds ('this room' <-> 'here' and 'SH-201' <-> 'here') -> strictly 1 submit
  const wakeDupeSwaps = [
    ["ctx_dupe_report0", "Hey OmniSpace, report broken projector in this room", "Hey OmniSpace, report broken projector here"],
    ["ctx_dupe_report_sh201", "Hey OmniSpace, report broken projector in SH-201", "Hey OmniSpace, report broken projector here"],
    ["ctx_dupe_release0", "Hey OmniSpace, release this room", "Hey OmniSpace, release SH-201"],
  ];
  for (const [label, firstTxt, secondTxt] of wakeDupeSwaps) {
    activeSpaceId = "sp-sh201";
    nowMs += 5000; submitted = [];
    rec.onresult({ resultIndex: 0, results: [mkRes(firstTxt, true)] });
    nowMs += 194;
    rec.onend();
    nowMs += 350; runDueTimers(); await flush();
    rec = recs[recs.length - 1];
    nowMs += 831; // total +1375ms (first command fires at 1100ms, second arrives at 1375ms)
    runDueTimers(); await flush();
    rec.onresult({ resultIndex: 0, results: [mkRes(secondTxt, true)] });
    nowMs += 1500; runDueTimers(); await flush();
    out[label] = submitted.slice();
  }

  // Positive control 6a: Deliberate repeat at +2660ms -> 2 submissions
  activeSpaceId = "sp-sh201";
  nowMs += 5000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector in this room", true)] });
  nowMs += 1100; runDueTimers(); await flush();
  nowMs += 1560; // total +2660ms
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector here", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.ctx_deliberate_repeat_2660 = submitted.slice();

  // Positive control 6b: Room-switch control (sp-sh201 -> sp-lh204 within 1375ms) -> 2 submissions
  activeSpaceId = "sp-sh201";
  nowMs += 5000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector here", true)] });
  nowMs += 1100; runDueTimers(); await flush();
  activeSpaceId = "sp-lh204";
  nowMs += 275; // total +1375ms on different selected room
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector here", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.ctx_room_switch_control = submitted.slice();

  // Turn off wake mode for Pattern 7 (PTT)
  wakeBtn.listeners.click(); await flush();

  // Pattern 7: Retracted PTT replay with context swap ('this room' <-> 'here' and 'SH-201' <-> 'here'/'this room')
  const pttSwapScenarios = [
    ["ptt_withdraw_report0", "report broken projector in this room", "report broken projector here"],
    ["ptt_withdraw_report_sh201", "report broken projector in SH-201", "report broken projector here"],
    ["ptt_withdraw_release0", "release this room", "release SH-201"],
    ["ptt_withdraw_checkin0", "check in to SH-201", "check in to this room"],
  ];
  for (const [label, interimTxt, finalTxt] of pttSwapScenarios) {
    activeSpaceId = "sp-sh201";
    nowMs += 5000; submitted = [];
    topBtn.listeners.click();
    rec = recs[recs.length - 1];
    rec.onresult({ resultIndex: 0, results: [mkRes(interimTxt, false)] });
    nowMs += 141;
    rec.onresult({ resultIndex: 0, results: [] });
    nowMs += 128;
    rec.onresult({ resultIndex: 0, results: [mkRes(finalTxt, true)] });
    rec.onend();
    await flush();
    out[label] = submitted.slice();
  }

  // Positive control 7a: ptt_empty_newtarget (SH-201 -> empty -> LH-204) -> 1 submission
  activeSpaceId = "sp-sh201";
  nowMs += 5000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to SH-201", false)] });
  nowMs += 140;
  rec.onresult({ resultIndex: 0, results: [] });
  nowMs += 140;
  rec.onresult({ resultIndex: 0, results: [mkRes("check in to LH-204", true)] });
  rec.onend();
  await flush();
  out.ptt_empty_newtarget = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        for label in ("ctx_restart_report0", "ctx_restart_report_sh201", "ctx_restart_release0", "ctx_restart_checkin0"):
            self.assertEqual(data[label], [], f"Cancelled context-swap wake replay leaked for {label}: {data[label]}")
        for label in ("ctx_dupe_report0", "ctx_dupe_report_sh201", "ctx_dupe_release0"):
            self.assertEqual(len(data[label]), 1, f"Context-swap duplicate leaked for {label}: {data[label]}")
        self.assertEqual(len(data["ctx_deliberate_repeat_2660"]), 2)
        self.assertEqual(len(data["ctx_room_switch_control"]), 2)
        self.assertEqual(data["ctx_room_switch_control"][0]["space_id_context"], "sp-sh201")
        self.assertEqual(data["ctx_room_switch_control"][1]["space_id_context"], "sp-lh204")
        for label in ("ptt_withdraw_report0", "ptt_withdraw_report_sh201", "ptt_withdraw_release0", "ptt_withdraw_checkin0"):
            self.assertEqual(data[label], [], f"Retracted PTT context-swap replay leaked for {label}: {data[label]}")
        self.assertEqual(len(data["ptt_empty_newtarget"]), 1)
        self.assertIn("LH-204", data["ptt_empty_newtarget"][0]["transcript"])

    def test_30_codex_face187_retest_regressions(self):
        """Comprehensive regression coverage for all 3 failure patterns (60/132 trials) from OmniSpace-voice-retest-face187.pdf:
        1. Conflicting alternatives ('this room' vs 'LH-204' in either ranking order, web & kiosk)
        2. A period before 'Or' ('SH-201. Or North Hall.' and 'this room. Or North Hall.', web & kiosk)
        3. Selection changes after a final (hands-free & PTT room tile click at +250ms / +800ms before submission).
        """
        import json
        import shutil
        import subprocess
        from pathlib import Path

        # --- Pattern 1: Conflicting alternatives (24 trials: both orders, web & kiosk, check-in / release / fault) ---
        alt_conflict_pairs = [
            ("check in to this room", "check in to LH-204", False),
            ("check in to LH-204", "check in to this room", False),
            ("release this room", "release LH-204", True),
            ("release LH-204", "release this room", True),
            ("report broken projector in this room", "report broken projector in LH-204", True),
            ("report broken projector in LH-204", "report broken projector in this room", True),
        ]
        for top_txt, alt_txt, start_occ in alt_conflict_pairs:
            for source in ("VOICE_WEB", "VOICE_KIOSK"):
                for ctx_id in ("sp-sh201", None):
                    main_mod.store.__init__()
                    main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = start_occ
                    main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = start_occ
                    wo0 = len(main_mod.store.work_orders)
                    res = main_mod.voice_engine.execute_voice_command(
                        tenant_id="horizon-univ",
                        role="CENTRAL_ADMIN",
                        transcript=top_txt,
                        alternatives=[alt_txt],
                        source=source,
                        require_wake_word=False,
                        space_id_context=ctx_id,
                        allow_mutations=True,
                    )
                    self.assertEqual(res.get("status"), "OK")
                    self.assertEqual(
                        res.get("intent"),
                        "READ_ONLY_GUARD",
                        f"Conflicting context alt not guarded ({source}, ctx={ctx_id}): {top_txt!r} / {alt_txt!r} -> {res}",
                    )
                    self.assertFalse(res.get("refresh_state"))
                    self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], start_occ)
                    self.assertEqual(main_mod.store.space_live_state["sp-lh204"]["is_occupied"], start_occ)
                    self.assertEqual(len(main_mod.store.work_orders), wo0)

        # Kiosk implicit target vs explicit different room in either order -> blocked
        for top_txt, alt_txt, start_occ in [
            ("check in", "check in to LH-204", False),
            ("check in to LH-204", "check in", False),
            ("release room", "release LH-204", True),
            ("report broken projector", "report broken projector in LH-204", True),
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = start_occ
            main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = start_occ
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=top_txt,
                alternatives=[alt_txt],
                source="VOICE_KIOSK",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("intent"), "READ_ONLY_GUARD", f"Kiosk implicit conflict leaked: {top_txt!r} / {alt_txt!r}")
            self.assertFalse(res.get("refresh_state"))
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], start_occ)
            self.assertEqual(main_mod.store.space_live_state["sp-lh204"]["is_occupied"], start_occ)
            self.assertEqual(len(main_mod.store.work_orders), wo0)

        # Positive controls: matching context + explicit code ("this room" + "SH-201" with sp-sh201 selected) MUST succeed
        for top_txt, alt_txt, start_occ, expect_occ in [
            ("check in to this room", "check in to SH-201", False, True),
            ("check in to SH-201", "check in to this room", False, True),
            ("release this room", "release SH-201", True, False),
            ("report broken projector in this room", "report broken projector in SH-201", True, True),
        ]:
            for source in ("VOICE_WEB", "VOICE_KIOSK"):
                main_mod.store.__init__()
                main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = start_occ
                res = main_mod.voice_engine.execute_voice_command(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=top_txt,
                    alternatives=[alt_txt],
                    source=source,
                    require_wake_word=False,
                    space_id_context="sp-sh201",
                    allow_mutations=True,
                )
                self.assertEqual(res.get("status"), "OK")
                self.assertTrue(
                    res.get("refresh_state"),
                    f"Matching context+code control failed ({source}): {top_txt!r} / {alt_txt!r} -> {res}",
                )
                self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], expect_occ)

        # --- Pattern 2: A period before "Or" (18 trials + sentence-boundary variants, web & kiosk) ---
        period_or_cases = [
            ("check in to SH-201. Or North Hall.", False),
            ("check in to this room. Or North Hall.", False),
            ("release SH-201. Or North Hall.", True),
            ("release this room. Or North Hall.", True),
            ("report broken projector in SH-201. Or North Hall.", True),
            ("report broken projector in this room. Or North Hall.", True),
            ("check in to SH-201? Or North Hall.", False),
            ("release SH-201! Or North Hall.", True),
            ("report broken projector in SH-201. North Hall.", True),
        ]
        for transcript, start_occ in period_or_cases:
            for source in ("VOICE_WEB", "VOICE_KIOSK"):
                main_mod.store.__init__()
                main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = start_occ
                wo0 = len(main_mod.store.work_orders)
                res = main_mod.voice_engine.execute_voice_command(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    transcript=transcript,
                    source=source,
                    require_wake_word=False,
                    space_id_context="sp-sh201",
                    allow_mutations=True,
                )
                self.assertEqual(res.get("status"), "OK")
                self.assertFalse(
                    res.get("refresh_state"),
                    f"Period-before-Or mutated ({source}): {transcript!r} -> {res}",
                )
                self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], start_occ)
                self.assertEqual(len(main_mod.store.work_orders), wo0)

        # Positive controls: dotted room codes ('S.H. 203'), polite multi-sentence closings, directions, and room search
        for transcript, space_id, start_occ, expect_occ in [
            ("check in to S.H. 203.", "sp-sh203", False, True),
            ("release S.H. 203.", "sp-sh203", True, False),
            ("release SH-201. Thank you.", "sp-sh201", True, False),
            ("check in to SH-201. Thanks.", "sp-sh201", False, True),
            ("report broken projector in this room. Please.", "sp-sh201", True, True),
        ]:
            main_mod.store.__init__()
            main_mod.store.space_live_state[space_id]["is_occupied"] = start_occ
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                transcript=transcript,
                source="VOICE_WEB",
                require_wake_word=False,
                space_id_context="sp-sh201",
                allow_mutations=True,
            )
            self.assertEqual(res.get("status"), "OK")
            self.assertTrue(res.get("refresh_state"), f"Positive control failed: {transcript!r} -> {res}")
            self.assertEqual(main_mod.store.space_live_state[space_id]["is_occupied"], expect_occ)

        main_mod.store.__init__()
        r_dir = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="STANDARD_USER",
            transcript="directions to S.H. 203",
            source="VOICE_WEB",
            require_wake_word=False,
        )
        self.assertEqual(r_dir.get("intent"), "WAYFINDING")
        self.assertEqual(r_dir.get("ui_action", {}).get("room_code"), "SH-203")

        r_search = main_mod.voice_engine.execute_voice_command(
            tenant_id="horizon-univ",
            role="CENTRAL_ADMIN",
            transcript="find an available room with a projector",
            source="VOICE_WEB",
            require_wake_word=False,
        )
        self.assertFalse(r_search.get("refresh_state"))
        self.assertTrue(any(t.get("tool") == "find_available_spaces" for t in r_search.get("tool_traces", [])))

        # --- Pattern 3: Selection changes after a final (18 trials: hands-free & PTT at +250ms / +800ms) ---
        jsc_bin = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
        if not Path(jsc_bin).exists():
            self.skipTest("JavaScriptCore jsc not available")

        va_js = (Path(__file__).resolve().parent.parent / "frontend" / "voice_assistant.js").read_text(encoding="utf-8")
        js_script = (
            "const vaSrc = " + json.dumps(va_js) + ";\n"
            + r"""
let nowMs = 5000000;
class FakeDate { constructor() { this._t = nowMs; } static now() { return nowMs; } getTime() { return this._t; } }
let timers = [];
const recs = [];
let activeSpaceId = "sp-sh201";
class FakeRec {
  constructor() { this.lang = ""; this.continuous = false; this.interimResults = false; this.maxAlternatives = 1; recs.push(this); }
  start() {}
  stop() { this.stopped = true; }
  abort() { this.aborted = true; }
}
function mkEl(id) {
  return {
    id, textContent: "", innerHTML: "", value: "", checked: false, dataset: {}, className: "",
    classList: { _s: new Set(), add(c){this._s.add(c);}, remove(c){this._s.delete(c);}, toggle(c,f){ if(f) this._s.add(c); else this._s.delete(c); }, contains(c){return this._s.has(c);} },
    listeners: {},
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    appendChild() {},
    setAttribute() {},
    focus() {},
  };
}
const els = {};
const wakeBtn = mkEl("voiceWakeToggleBtn");
const topBtn = mkEl("voiceTopbarBtn");
const statusEl = mkEl("voiceTopbarStatus");
els["voiceWakeToggleBtn"] = wakeBtn;
els["voiceTopbarBtn"] = topBtn;
els["voiceTopbarStatus"] = statusEl;
let domCb = null;
const doc = {
  readyState: "loading",
  addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domCb = fn; },
  getElementById(id) { if (!els[id]) els[id] = mkEl(id); return els[id]; },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  createElement(tag) { return mkEl(tag); },
  body: { appendChild() {} },
};
const win = {
  location: { hostname: "127.0.0.1", pathname: "/", origin: "" },
  SpeechRecognition: FakeRec,
  webkitSpeechRecognition: FakeRec,
  speechSynthesis: { cancel() {}, speak() {}, getVoices() { return []; } },
  AudioContext: null, webkitAudioContext: null,
  showToast() {},
  getOmniSpaceContext() { return { tenantId: "horizon-univ", role: "CENTRAL_ADMIN", spaceId: activeSpaceId }; },
};
let submitted = [];
function fakeFetch(url, opts) {
  if (String(url).includes("/command")) {
    submitted.push(JSON.parse(opts.body));
    return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "OK", intent: "OK", response: "ok", spoken_response: "" }) });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, wake_word: "Hey OmniSpace", tts_provider: "NONE" }) });
}
function fakeSetTimeout(cb, ms) { const id = timers.length + 1; timers.push({ id, cb, ms, due: nowMs + ms, cleared: false }); return id; }
function fakeClearTimeout(id) { const t = timers.find(x => x.id === id); if (t) t.cleared = true; }
function runDueTimers() {
  let progressed = true;
  while (progressed) {
    progressed = false;
    for (const t of timers) {
      if (!t.cleared && t.due <= nowMs) { t.cleared = true; t.cb(); progressed = true; }
    }
  }
}
new Function("window","document","fetch","setTimeout","clearTimeout","Date","localStorage","sessionStorage", vaSrc)(
  win, doc, fakeFetch, fakeSetTimeout, fakeClearTimeout, FakeDate, { getItem: () => null }, { getItem: () => null }
);
async function flush() { for (let i = 0; i < 10; i++) await Promise.resolve(); }
function mkRes(transcript, isFinal, extraAlts = []) {
  const arr = [{ transcript, confidence: 0.95 }, ...extraAlts.map((t, i) => ({ transcript: t, confidence: 0.85 - i * 0.05 }))];
  arr.isFinal = isFinal;
  return arr;
}

(async () => {
  domCb(); await flush();
  const out = {};

  // A. Hands-free selection changes at +250ms and +800ms after final (check-in, release, fault)
  wakeBtn.listeners.click(); await flush();
  let rec = recs[recs.length - 1];
  const wakeCases = [
    ["wake_check_250", "Hey OmniSpace, check in to this room", 250],
    ["wake_release_250", "Hey OmniSpace, release this room", 250],
    ["wake_fault_250", "Hey OmniSpace, report broken projector in this room", 250],
    ["wake_check_800", "Hey OmniSpace, check in to this room", 800],
    ["wake_release_800", "Hey OmniSpace, release this room", 800],
    ["wake_fault_800", "Hey OmniSpace, report broken projector in this room", 800],
  ];
  for (const [label, phrase, clickDelay] of wakeCases) {
    activeSpaceId = "sp-sh201";
    nowMs += 5000; submitted = [];
    rec.onresult({ resultIndex: 0, results: [mkRes(phrase, true)] });
    nowMs += clickDelay;
    activeSpaceId = "sp-lh204"; // user clicks another room tile after finalization
    nowMs += 1500; runDueTimers(); await flush();
    out[label] = submitted.slice();
  }

  // Null-context-to-clicked-room control: no room selected at final -> clicked sp-lh204 at +250ms -> space_id_context MUST stay undefined
  activeSpaceId = null;
  nowMs += 5000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, release this room", true)] });
  nowMs += 250;
  activeSpaceId = "sp-lh204";
  nowMs += 1500; runDueTimers(); await flush();
  out.wake_null_to_lh204 = submitted.slice();

  // Browser hands-free conflicting alternatives & period-before-Or
  activeSpaceId = "sp-sh201";
  nowMs += 5000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, report broken projector in this room", true, ["Hey OmniSpace, report broken projector in LH-204"])] });
  nowMs += 1500; runDueTimers(); await flush();
  out.wake_alt_conflict = submitted.slice();

  nowMs += 5000; submitted = [];
  rec.onresult({ resultIndex: 0, results: [mkRes("Hey OmniSpace, check in to SH-201. Or North Hall.", true)] });
  nowMs += 1500; runDueTimers(); await flush();
  out.wake_period_or = submitted.slice();

  // Turn off wake mode for PTT cases
  wakeBtn.listeners.click(); await flush();

  // B. PTT selection changes at +250ms and +800ms after final before rec.onend() (check-in, release, fault)
  const pttCases = [
    ["ptt_check_250", "check in to this room", 250],
    ["ptt_release_250", "release this room", 250],
    ["ptt_fault_250", "report broken projector in this room", 250],
    ["ptt_check_800", "check in to this room", 800],
    ["ptt_release_800", "release this room", 800],
    ["ptt_fault_800", "report broken projector in this room", 800],
  ];
  for (const [label, phrase, clickDelay] of pttCases) {
    activeSpaceId = "sp-sh201";
    nowMs += 5000; submitted = [];
    topBtn.listeners.click();
    rec = recs[recs.length - 1];
    rec.onresult({ resultIndex: 0, results: [mkRes(phrase, true)] });
    nowMs += clickDelay;
    activeSpaceId = "sp-lh204"; // user clicks another room tile before rec.onend()
    rec.onend();
    await flush();
    out[label] = submitted.slice();
  }

  // PTT null-context-to-clicked-room control
  activeSpaceId = null;
  nowMs += 5000; submitted = [];
  topBtn.listeners.click();
  rec = recs[recs.length - 1];
  rec.onresult({ resultIndex: 0, results: [mkRes("release this room", true)] });
  nowMs += 250;
  activeSpaceId = "sp-lh204";
  rec.onend();
  await flush();
  out.ptt_null_to_lh204 = submitted.slice();

  print(JSON.stringify(out));
})().catch(e => { print("ERR:" + e); throw e; });
"""
        )
        raw = subprocess.check_output([jsc_bin, "-e", js_script], text=True).strip()
        data = json.loads(raw)

        # Verify all 12 hands-free & PTT selection-change cases stay bound to sp-sh201 and NEVER mutate sp-lh204
        for label in (
            "wake_check_250", "wake_release_250", "wake_fault_250",
            "wake_check_800", "wake_release_800", "wake_fault_800",
            "ptt_check_250", "ptt_release_250", "ptt_fault_250",
            "ptt_check_800", "ptt_release_800", "ptt_fault_800",
        ):
            self.assertEqual(len(data[label]), 1, f"Expected 1 command for {label}: {data[label]}")
            cmd = data[label][0]
            self.assertEqual(
                cmd.get("space_id_context"),
                "sp-sh201",
                f"Selection change redirected {label} away from sp-sh201: {cmd}",
            )
            # Replay against real backend: sp-sh201 executes, sp-lh204 stays untouched
            is_check = "check" in label
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = not is_check
            main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = not is_check
            lh204_before = main_mod.store.space_live_state["sp-lh204"]["is_occupied"]
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id=cmd["tenant_id"],
                role=cmd["role"],
                transcript=cmd["transcript"],
                alternatives=cmd.get("alternatives"),
                source=cmd.get("source", "VOICE_WEB"),
                require_wake_word=cmd.get("require_wake_word", False),
                space_id_context=cmd.get("space_id_context"),
                allow_mutations=cmd.get("allow_mutations", True),
            )
            self.assertTrue(res.get("refresh_state"), f"Bound room execution failed for {label}: {res}")
            # Checking in and reporting a fault leave the room in use; only a release frees it
            self.assertEqual(main_mod.store.space_live_state["sp-sh201"]["is_occupied"], "release" not in cmd["transcript"].lower())
            self.assertEqual(main_mod.store.space_live_state["sp-lh204"]["is_occupied"], lh204_before)

        # Verify null-context-to-clicked-room controls never acquire sp-lh204
        for label in ("wake_null_to_lh204", "ptt_null_to_lh204"):
            self.assertEqual(len(data[label]), 1)
            cmd = data[label][0]
            self.assertIsNone(cmd.get("space_id_context"), f"Null context leaked clicked room for {label}: {cmd}")
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id=cmd["tenant_id"],
                role=cmd["role"],
                transcript=cmd["transcript"],
                source=cmd.get("source", "VOICE_WEB"),
                require_wake_word=cmd.get("require_wake_word", False),
                space_id_context=cmd.get("space_id_context"),
                allow_mutations=cmd.get("allow_mutations", True),
            )
            self.assertFalse(res.get("refresh_state"))
            self.assertTrue(main_mod.store.space_live_state["sp-lh204"]["is_occupied"])

        # Replay browser-captured conflicting-alternatives & period-before-Or commands against real backend
        for label in ("wake_alt_conflict", "wake_period_or"):
            self.assertEqual(len(data[label]), 1)
            cmd = data[label][0]
            main_mod.store.__init__()
            main_mod.store.space_live_state["sp-sh201"]["is_occupied"] = label == "wake_alt_conflict"
            main_mod.store.space_live_state["sp-lh204"]["is_occupied"] = True
            wo0 = len(main_mod.store.work_orders)
            res = main_mod.voice_engine.execute_voice_command(
                tenant_id=cmd["tenant_id"],
                role=cmd["role"],
                transcript=cmd["transcript"],
                alternatives=cmd.get("alternatives"),
                source=cmd.get("source", "VOICE_WEB"),
                require_wake_word=cmd.get("require_wake_word", True),
                space_id_context=cmd.get("space_id_context"),
                allow_mutations=cmd.get("allow_mutations", True),
            )
            self.assertFalse(res.get("refresh_state"), f"Browser replay mutated for {label}: {res}")
            self.assertEqual(len(main_mod.store.work_orders), wo0)


if __name__ == "__main__":
    unittest.main()
