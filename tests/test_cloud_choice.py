"""Nothing goes to an AI service outside unless the admin of the institution named that service, also not because something else failed."""

import base64
import json
import unittest
from unittest.mock import MagicMock, patch

import backend.main as main_mod
from backend.ai_models import SERVICES, OutsideModel
from backend.local_llm import LocalModel
from tests.campus_case import COLLEGE, CampusCase

models = main_mod.copilot_agent.models
KEYS = {f"{s.env}_API_KEY": f"test-{name}-key" for name, s in SERVICES.items()} | {"OPENAI_MODEL": "gpt-test", "ANTHROPIC_MODEL": "claude-test", "GEMINI_MODEL": "gemini-test", "GEMINI_SECOND_MODEL": "gemini-test"}
ANSWERS = {
    "api.openai.com": {"choices": [{"message": {"content": "I do not know."}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}},
    "api.anthropic.com": {"content": [{"type": "text", "text": "I do not know."}], "usage": {"input_tokens": 1000, "output_tokens": 100}},
    "generativelanguage.googleapis.com": {"candidates": [{"content": {"parts": [{"text": "I do not know."}]}}], "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 90, "thoughtsTokenCount": 10}},
}
HOSTS = dict(zip(("openai", "anthropic", "gemini"), ANSWERS, strict=True))


class CloudCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.store.organizations[COLLEGE]
        self.asked: list = []
        self.down: set = set()

        def internet(request, timeout=None):
            self.asked.append(request)
            if request.host in self.down:
                raise OSError("not reachable")
            answer = MagicMock()
            answer.__enter__.return_value.read.return_value = json.dumps(ANSWERS[request.host]).encode()
            return answer

        models._lines.clear()
        self.addCleanup(models._lines.clear)
        self.addCleanup(self.store.ai_usage_log.clear)
        self.addCleanup(setattr, models, "local", models.local)
        for change in (patch.dict("os.environ", KEYS), patch.dict(self.org), patch("urllib.request.urlopen", internet)):
            change.start()
            self.addCleanup(change.stop)

    def choose(self, mode: str, tier: str = "SAAS", stand_in: str = "NOBODY") -> None:
        self.org.update(ai_copilot_mode=mode, deployment_tier=tier, ai_stand_in=stand_in)

    def hosts(self) -> list:
        return [r.host for r in self.asked]

    def ask(self, text: str = "How should I plan the open house?") -> dict:
        res = self.post("/api/v1/copilot/chat", self.student, prompt=text)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()


class TestCloudChoice(CloudCase):
    def test_who_may_use_what(self) -> None:
        choices = [s.choice for s in SERVICES.values()]
        for mode in ("LOCAL_BUILT_IN", "LOCAL_LLM", "COPILOT_DISABLED", *choices):
            for stand_in in ("NOBODY", *choices):
                for tier in ("SAAS", "BYOC", "ON_PREM"):
                    self.choose(mode, tier, stand_in)
                    wanted = [] if tier == "ON_PREM" or mode in ("LOCAL_BUILT_IN", "COPILOT_DISABLED") else [n for c in dict.fromkeys((mode, stand_in)) for n, s in SERVICES.items() if s.choice == c]
                    self.assertEqual(models.outside(self.org), wanted, (mode, tier, stand_in))

    def test_each_service_is_asked_only_when_chosen(self) -> None:
        for name, s in SERVICES.items():
            with self.subTest(name):
                self.asked.clear()
                self.choose(s.choice)
                self.assertEqual((self.ask()["llm_provider"], self.hosts()), (name, [HOSTS[name]]))
        for mode, tier in (("LOCAL_BUILT_IN", "SAAS"), ("LOCAL_LLM", "SAAS"), *((s.choice, "ON_PREM") for s in SERVICES.values())):
            with self.subTest((mode, tier)):
                self.asked.clear()
                self.choose(mode, tier)
                self.ask()
                self.assertEqual(self.asked, [])

    def test_another_answers_only_if_the_admin_named_it(self) -> None:
        self.down = {HOSTS["openai"]}
        self.choose("OPENAI_API")
        said = self.ask()
        self.assertIn("OpenAI is temporarily unavailable", said["response"])
        self.assertEqual((said["llm_provider"], self.hosts()), ("local_built_in", [HOSTS["openai"]]))
        self.choose("OPENAI_API", stand_in="ANTHROPIC_API")
        self.assertEqual(self.ask()["llm_provider"], "anthropic")
        self.assertEqual([(e["service"], e["worked"]) for e in self.store.ai_usage_log[:2]], [("anthropic", True), ("openai", False)])

    def test_the_own_model_can_stand_in_and_never_sends_outside_when_it_fails(self) -> None:
        def own(url, body, seconds):
            self.asked.append(MagicMock(host="own"))
            raise OSError("off")

        models.local = LocalModel("http://127.0.0.1:9/v1", "own-model", transport=own)
        self.choose("LOCAL_LLM")
        self.ask()
        self.assertEqual(set(self.hosts()), {"own"})
        self.choose("LOCAL_LLM", "ON_PREM", "GEMINI_FREE_API")
        self.ask()
        self.assertEqual(set(self.hosts()), {"own"})
        models.local = LocalModel("http://127.0.0.1:9/v1", "own-model", transport=lambda url, body, seconds: {"choices": [{"message": (
            {"content": "Ask the office."} if body["messages"][-1]["role"] == "tool" else {"content": "", "tool_calls": [{"function": {"name": "search_documents", "arguments": "{}"}}]})}]})
        self.down = {HOSTS["gemini"]}
        self.choose("GEMINI_FREE_API", stand_in="LOCAL_LLM")
        self.assertEqual((self.ask()["llm_provider"], self.ask()["response"]), ("local_llm", "Ask the office."))

    def test_a_building_description_stays_here(self) -> None:
        engine = main_mod.spatial_ai_engine
        for mode, tier, address in (("LOCAL_BUILT_IN", "SAAS", ""), ("LOCAL_LLM", "SAAS", "http://127.0.0.1:9"), ("GEMINI_FREE_API", "ON_PREM", "http://127.0.0.1:9")):
            self.choose(mode, tier)
            self.org["local_llm_url"] = address
            with self.subTest(mode), patch.object(engine, "_call_local_tier3_spatial_llm", return_value=(None, "off")):
                found = engine._run_spatial_inference("Add 2 labs to Arts Block", "RULES", tenant_id=COLLEGE)
                self.assertEqual((self.asked, found["inference_mode"]), ([], "DETERMINISTIC_FALLBACK"))

    def test_a_picture_of_a_building_goes_outside_only_when_somebody_allows_it(self) -> None:
        """The words go to the service that the admin chose; the picture needs a tick each time."""
        self.choose("GEMINI_FREE_API", "SAAS")
        sent: list = []
        with patch.object(OutsideModel, "chat", lambda _self, messages, *_a, **_k: sent.append(messages) or {"content": "{}"}):
            for allowed in (False, True):
                sent.clear()
                main_mod.spatial_ai_engine._run_spatial_inference("a plan", "none", blueprint_b64="iVBORw0KGgo=", tenant_id=COLLEGE, picture_outside=allowed)
                self.assertTrue(sent)
                self.assertEqual("iVBORw0KGgo=" in str(sent), allowed)

    def test_a_recording_stays_here(self) -> None:
        for mode in ("LOCAL_BUILT_IN", "OPENAI_API"):
            self.choose(mode)
            self.store.voice_configs[COLLEGE] = {**main_mod.voice_engine._default_config(COLLEGE), "stt_provider": "GEMINI_AUDIO"}
            self.addCleanup(self.store.voice_configs.clear)
            said = main_mod.voice_engine.transcribe_audio(COLLEGE, "INSTRUCTOR", base64.b64encode(b"sound").decode())
            self.assertEqual((self.asked, said["fallback_to_browser"]), ([], True))


class TestSettingsAndUse(CloudCase):
    PATH = f"/api/v1/organization/{COLLEGE}/language-models"

    def save(self, status: int = 200, **what) -> dict:
        res = self.call("PATCH", "/api/v1/organization/settings", self.admin, {"tenant_id": COLLEGE, **what})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def test_what_could_never_answer_cannot_be_chosen(self) -> None:
        self.assertEqual(self.save(ai_copilot_mode="OPENAI_API", ai_stand_in="GEMINI_FREE_API")["organization"]["ai_stand_in"], "GEMINI_FREE_API")
        self.assertIn("no language model", self.save(400, ai_stand_in="LOCAL_LLM")["detail"])
        self.assertIn("own server", self.save(400, deployment_tier="ON_PREM", ai_copilot_mode="OPENAI_API")["detail"])
        with patch.dict("os.environ", {"ANTHROPIC_MODEL": ""}):
            self.assertIn("no key", self.save(400, ai_copilot_mode="ANTHROPIC_API")["detail"])
        self.assertEqual(self.call("PATCH", "/api/v1/organization/settings", self.teacher, {"tenant_id": COLLEGE, "ai_copilot_mode": "OPENAI_API"}).status_code, 403)

    def test_what_was_used_and_what_it_cost_without_the_question(self) -> None:
        self.choose("OPENAI_API")
        with patch.dict("os.environ", {"AI_PRICES": "other=9/9, gpt-test=2/10"}):
            self.ask("How should I plan the party?")
        self.assertNotIn("party", json.dumps(self.store.ai_usage_log))
        found = self.call("GET", self.PATH, self.admin).json()
        row = found["rows"][0]
        self.assertEqual((row["service"], row["model"], row["calls"], row["tokens_in"], row["tokens_out"], row["cost_usd"], row["prompts"]), ("OpenAI", "gpt-test", 1, 1000, 100, 0.003, ["rooms_only/1"]))
        self.ask()
        self.assertIsNone(self.call("GET", self.PATH, self.admin).json()["rows"][0]["cost_usd"], "a call without a known price must not count as free")
        for who in (self.teacher, self.student, self.manager):
            self.assertEqual(self.call("GET", self.PATH, who).status_code, 403)

    def test_after_the_limit_of_the_day_nothing_goes_out(self) -> None:
        self.choose("GEMINI_FREE_API")
        self.save(ai_calls_per_day=2)
        said = [self.ask()["llm_provider"] for _ in range(3)]
        self.assertEqual((said, len(self.asked)), (["gemini", "gemini", "local_built_in"], 2))
        self.assertEqual(self.call("GET", self.PATH, self.admin).json()["left_today"], 0)


if __name__ == "__main__":
    unittest.main()
