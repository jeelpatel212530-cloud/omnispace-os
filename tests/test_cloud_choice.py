"""Nothing goes to an AI service in the cloud unless the admin of the institution chose that, also not because something else failed."""

import base64
import unittest
from unittest.mock import patch

import backend.main as main_mod
from backend.assistant import cloud_key
from tests.campus_case import COLLEGE, CampusCase


class TestCloudChoice(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.store.organizations[COLLEGE]
        for change in (patch.dict("os.environ", {"GEMINI_API_KEY": "test-nonsecret-key"}), patch.dict(self.org)):
            change.start()
            self.addCleanup(change.stop)

    def choose(self, mode: str, tier: str) -> None:
        self.org.update(ai_copilot_mode=mode, deployment_tier=tier)

    def test_who_may_use_it(self) -> None:
        for mode in ("LOCAL_BUILT_IN", "LOCAL_LLM", "COPILOT_DISABLED", "GEMINI_FREE_API"):
            for tier in ("SAAS", "BYOC", "ON_PREM"):
                self.choose(mode, tier)
                self.assertEqual(bool(cloud_key(self.org)), mode == "GEMINI_FREE_API" and tier != "ON_PREM", (mode, tier))

    def test_a_building_description_stays_here(self) -> None:
        engine = main_mod.spatial_ai_engine
        for mode, tier, address in (("LOCAL_BUILT_IN", "SAAS", ""), ("LOCAL_LLM", "SAAS", "http://127.0.0.1:9"), ("GEMINI_FREE_API", "ON_PREM", "http://127.0.0.1:9")):
            self.choose(mode, tier)
            self.org["local_llm_url"] = address
            with self.subTest(mode), patch.object(engine, "_call_gemini_spatial_llm") as cloud, patch.object(engine, "_call_local_tier3_spatial_llm", return_value=(None, "off")):
                found = engine._run_spatial_inference("Add 2 labs to Arts Block", "RULES", tenant_id=COLLEGE)
                cloud.assert_not_called()
                self.assertEqual(found["inference_mode"], "DETERMINISTIC_FALLBACK")

    def test_a_recording_stays_here(self) -> None:
        self.choose("LOCAL_BUILT_IN", "SAAS")
        with patch("urllib.request.urlopen") as sent:
            said = main_mod.voice_engine.transcribe_audio(COLLEGE, "INSTRUCTOR", base64.b64encode(b"sound").decode())
            sent.assert_not_called()
        self.assertTrue(said["fallback_to_browser"])


if __name__ == "__main__":
    unittest.main()
