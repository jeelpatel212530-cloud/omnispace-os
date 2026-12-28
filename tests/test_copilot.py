"""Unit tests for Phase 5 AICopilotAgent Gemini integration and zero-PII context."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import MagicMock, patch

from backend import deps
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
from tests.campus_case import COLLEGE, CampusCase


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
            self.assertFalse(self.copilot.status()["configured"])
            os.environ["GEMINI_API_KEY"] = "demo-placeholder-key"
            self.assertEqual(self.copilot.models.names("gemini"), ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
            os.environ["GEMINI_MODEL"] = "gemini-3.6-flash"
            self.assertEqual(self.copilot.status()["model"], "gemini-3.6-flash")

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
                "_ask_outside",
                return_value=("Campus has 5 available spaces including SH-201.", "gemini", "gemini-3.8-flash", ""),
            ):
                res = self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "How should I plan the open house?")
                self.assertEqual(res["llm_provider"], "gemini")
                self.assertEqual(res["llm_model"], "gemini-3.8-flash")
                self.assertIn("SH-201", res["response"])

            with patch.object(
                self.copilot,
                "_ask_outside",
                return_value=(None, "gemini", "gemini-3.8-flash", "HTTP 429 on gemini-3.8-flash"),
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
                "_ask_outside",
                return_value=("BMS recommends eco-standby across empty non-excluded rooms.", "gemini", "gemini-3.8-flash", ""),
            ) as mock_call:
                res = self.copilot.chat("horizon-univ", "CENTRAL_ADMIN", "Evaluate BMS energy savings")
                self.assertEqual(res["llm_provider"], "gemini")
                self.assertTrue(any(t["tool"] == "evaluate_bms_savings" for t in res["tool_traces"]))
                self.assertTrue(any(t["tool"] == "cloud_wording" for t in res["tool_traces"]))
                mock_call.assert_called_once()


class TestWhatTheCloudModelGetsAndMaySay(CampusCase):
    """9. It is told only what this person may see, and never claims a change. Without it, or without a key, all still works."""

    def setUp(self) -> None:
        super().setUp()
        self.org = self.store.organizations[COLLEGE]
        self.org["ai_copilot_mode"] = "GEMINI_FREE_API"
        self.sent: list[dict] = []
        self.reply = "I do not know."

        def cloud(request, timeout=None):
            self.sent.append(json.loads(request.data))
            answer = MagicMock()
            answer.__enter__.return_value.read.return_value = json.dumps({"candidates": [{"content": {"parts": [{"text": self.reply}]}}]}).encode()
            return answer

        for change in (patch.dict(os.environ, {"GEMINI_API_KEY": "demo-placeholder-key"}), patch("urllib.request.urlopen", cloud)):
            change.start()
            self.addCleanup(change.stop)

    def ask(self, text: str, who: dict | None = None) -> dict:
        res = self.post("/api/v1/copilot/chat", who or self.student, prompt=text)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_it_is_told_only_what_this_person_may_see(self) -> None:
        self.add_class("A101", -10, 50, "Dr. Mehta's class", created_by="mehta@north.example")
        self.post("/api/v1/work-orders/report", self.student, space_id="A102", description="Lamp")
        for who, sees_repairs in ((self.student, False), (self.manager, True)):
            self.sent.clear()
            self.ask("How should I plan the open house?", who)
            told = json.dumps(self.sent)
            for word in ("A101", "North College"):
                self.assertIn(word, told)
            for word in ("Mehta", "@", "9876543210", "LH-204", "Horizon", "SH-201"):
                self.assertNotIn(word, told)
            self.assertEqual("open_repairs" in told, sees_repairs)

    def test_what_may_be_about_a_person_stays_here(self) -> None:
        for text in (
            "Why is Someone Unlisted always ill, she has epilepsy", "Is professor Asha Rao on leave because of her surgery", "Why does Kabir never come to room A101",
            "What about roll 21CS045", "What about 2101045", "Is she pregnant", "How should I plan the open house? Mail me at kabir@north.example", "Call me on 98 76 54 32 10 about the open house",
            "आशा राव बीमार क्यों है",
        ):
            for who in (self.student, self.teacher, self.manager, self.admin):
                self.sent.clear()
                with self.subTest(text):
                    said = self.ask(text, who)
                    self.assertEqual(self.sent, [])
                    self.assertEqual(said["llm_provider"], "local_built_in")
        self.assertIn("was not sent to Gemini", self.ask("Why is Someone Unlisted always ill")["response"])

    def test_questions_about_rooms_still_go_there(self) -> None:
        for text in ("How should I plan the open house?", "How can we save energy at night?", "How do we make the Science Block more sustainable?", "Why is it important to save water?"):
            self.sent.clear()
            with self.subTest(text):
                self.ask(text, self.manager)
                self.assertEqual(len(self.sent), 1)
                self.assertIn(text, self.sent[0]["contents"][0]["parts"][0]["text"])

    def test_a_summary_is_reworded_without_a_name_in_the_question(self) -> None:
        self.ask("campus status, Asha Rao is ill")
        self.assertEqual(self.sent, [])

    def test_names_of_classes_stay_here(self) -> None:
        with patch.object(deps.copilot_agent.right_sizing, "generate_recommendations", return_value={"recommendations": [{"suggested_action": "Trim Counselling Farida by 15 mins."}]}):
            self.assertIn("Farida", self.ask("run predictive right-sizing", self.manager)["response"])
        self.assertEqual(self.sent, [])

    def test_a_claim_that_something_was_done_is_not_shown(self) -> None:
        for claim in ("I have booked A101 for you.", "Done! A101 has been released.", "Your booking is confirmed for 3 pm.", "I've just reported it.", "Room A101 is now reserved."):
            self.reply = claim
            with self.subTest(claim):
                res = self.ask("make everything ready for my open house please", self.teacher)
                self.assertNotIn(claim, res["response"])
                self.assertEqual(res["llm_provider"], "local_built_in")

    def test_changes_refusals_and_exact_answers_do_not_go_there(self) -> None:
        self.reply = "Something else."
        self.add_class("A101", -10, 50)
        for text, who in (
            ("release A101", self.teacher), ("release A102", self.student), ("which rooms are free now", self.student), ("what is on in A101 today", self.student),
            ("report broken lamp in A103", self.student), ("my bookings", self.teacher), ("book A102", self.teacher),
        ):
            with self.subTest(text):
                self.assertNotIn("Something else", self.ask(text, who)["response"])
        self.assertEqual(self.sent, [])

    def test_a_reworded_summary_keeps_the_numbers(self) -> None:
        self.reply = "All 5 rooms are quiet, 5 of them free."
        self.assertEqual(self.ask("campus status")["response"], self.reply)
        self.reply = "All 5 rooms are quiet, 17 of them free."
        self.assertIn("5 free", self.ask("campus status")["response"])

    def test_an_institution_on_its_own_server_sends_nothing_out(self) -> None:
        self.org["deployment_tier"] = "ON_PREM"
        self.assertIn("A101", self.ask("How should I plan the open house?")["response"])
        self.assertEqual(self.sent, [])

    def test_without_a_key_everything_else_works(self) -> None:
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            self.assertIn("5 rooms", self.ask("which rooms are free now")["response"])
            answer = self.ask("How should I plan the open house?")["response"]
        self.assertIn("You can say", answer)
        self.assertNotRegex(answer, "GEMINI|KEY|Render|env")
        self.assertEqual(self.sent, [])


class TestWhatIsKeptOfAQuestion(CampusCase):
    """The words of a question and of its answer stand nowhere readable, and nobody else is shown them."""

    def ask(self, text: str, who: dict, **more: object) -> dict:
        res = self.post("/api/v1/copilot/chat", who, prompt=text, **more)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_it_is_not_readable_in_the_database(self) -> None:
        self.add_class("A101", -10, 50, "Counselling Farida")
        for text in ("Why is Someone Unlisted always ill?", "what is on in A101 today", "cancel the class of Someone Unlisted", "report that Someone Unlisted broke the lamp in A103"):
            self.ask(text, self.teacher)
        kept = json.dumps(self.store.copilot_audit)
        self.assertNotIn("Unlisted", kept)
        self.assertNotIn("Farida", kept)

    def test_the_office_is_not_shown_the_questions_of_others(self) -> None:
        self.ask("Why is Someone Unlisted always ill?", self.teacher)
        for who in (self.manager, self.admin):
            res = self.call("GET", "/api/v1/state", who, tenant_id=COLLEGE)
            self.assertEqual(res.status_code, 200)
            self.assertNotIn("Unlisted", res.text)

    def test_a_second_message_still_completes_the_first(self) -> None:
        self.ask("book A102 for Physics", self.teacher)
        self.assertFalse([e for e in self.store.schedules.values() if e["space_id"] == "A102" and e["tenant_id"] == COLLEGE])
        self.ask("tomorrow 3 to 4 pm", self.teacher)
        self.assertTrue([e for e in self.store.schedules.values() if e["space_id"] == "A102" and e["tenant_id"] == COLLEGE])


if __name__ == "__main__":
    unittest.main()
