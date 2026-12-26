"""Unit tests for Phase 5 AICopilotAgent Gemini integration and zero-PII context."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from backend.core import OmniSpaceStore
from backend.assistant import AICopilotAgent
from backend.engines import (
    AssetAndWorkOrderEngine,
    PredictiveRightSizingEngine,
    PriorityPreemptionScheduler,
    RBACEnforcer,
    SafeguardedBMSController,
    SpaceHoardingBroker,
    TelemetryAndGhostRoomEngine,
)


class TestAICopilotGeminiUpgrade(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OmniSpaceStore()
        self.rbac = RBACEnforcer(self.store)
        self.scheduler = PriorityPreemptionScheduler(self.store, self.rbac)
        self.telemetry = TelemetryAndGhostRoomEngine(self.store, self.rbac)
        self.assets_wo = AssetAndWorkOrderEngine(self.store, self.rbac)
        self.hoarding = SpaceHoardingBroker(self.store)
        self.right_sizing = PredictiveRightSizingEngine(self.store)
        self.bms = SafeguardedBMSController(self.store, self.rbac)
        self.copilot = AICopilotAgent(
            self.store,
            self.rbac,
            self.scheduler,
            self.telemetry,
            self.assets_wo,
            self.hoarding,
            self.right_sizing,
            self.bms,
        )

    def test_gemini_status_defaults_and_custom_model(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_API_KEY", None)
            os.environ.pop("GEMINI_MODEL", None)
            st = self.copilot.gemini_status()
            self.assertFalse(st["configured"])
            self.assertEqual(st["model"], "gemini-3.5-flash-lite")
            self.assertEqual(st["fallback_model"], "gemini-3.1-flash-lite")
            self.assertTrue(st["zero_pii_enforced"])

        with patch.dict(os.environ, {"GEMINI_MODEL": "gemini-3.6-flash"}, clear=False):
            st2 = self.copilot.gemini_status()
            self.assertEqual(st2["model"], "gemini-3.6-flash")

    def test_zero_pii_context_contains_only_anonymized_metrics(self) -> None:
        ctx = self.copilot._build_zero_pii_context("horizon-univ", "CENTRAL_ADMIN")
        self.assertIn("horizon-univ", ctx)
        self.assertIn("LH-204", ctx)
        self.assertIn("BMS_EXCLUDED", ctx)
        self.assertNotIn("@", ctx)

    def test_open_ended_gemini_chat_and_fallback(self) -> None:
        self.store.organizations["horizon-univ"]["ai_copilot_mode"] = "GEMINI_FREE_API"
        env_patch = {"GEMINI_API_KEY": "demo-placeholder-key"}
        with patch.dict(os.environ, env_patch, clear=False):
            with patch.object(
                self.copilot,
                "_call_gemini_free",
                return_value=("Campus has 5 available spaces including SH-201.", "gemini-3.8-flash", None),
            ):
                res = self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "Give me a live campus briefing")
                self.assertEqual(res["llm_provider"], "gemini")
                self.assertEqual(res["llm_model"], "gemini-3.8-flash")
                self.assertIn("SH-201", res["response"])

            with patch.object(
                self.copilot,
                "_call_gemini_free",
                return_value=(None, "gemini-3.8-flash", "HTTP 429 on gemini-3.8-flash"),
            ):
                res_fb = self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "How should I plan the open house?")
                self.assertEqual(res_fb["llm_provider"], "local_built_in")
                self.assertIn("temporarily unavailable", res_fb["response"])

    def test_tool_backed_gemini_synthesis_preserves_rbac(self) -> None:
        self.store.organizations["horizon-univ"]["ai_copilot_mode"] = "GEMINI_FREE_API"
        env_patch = {"GEMINI_API_KEY": "demo-placeholder-key"}
        with patch.dict(os.environ, env_patch, clear=False):
            with patch.object(
                self.copilot,
                "_call_gemini_free",
                return_value=("BMS recommends eco-standby across empty non-excluded rooms.", "gemini-3.8-flash", None),
            ) as mock_call:
                res = self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "Evaluate BMS energy savings")
                self.assertEqual(res["llm_provider"], "gemini")
                self.assertTrue(any(t["tool"] == "evaluate_bms_savings" for t in res["tool_traces"]))
                self.assertTrue(any(t["tool"] == "gemini_synthesis" for t in res["tool_traces"]))
                mock_call.assert_called_once()


if __name__ == "__main__":
    unittest.main()
