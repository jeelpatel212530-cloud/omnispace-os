"""The four ways of asking a language model come to the same thing, and what a service needs to get back it gets back unchanged."""

import hashlib
import json
import unittest
from unittest.mock import patch

from backend.ai_models import OutsideModel, _send, cost
from backend.assistant_model import TOOLS
from backend.gpu_adapter import SpatialGPUAdapter
from backend.local_llm import LocalModel, LocalModelError
from backend.prompts import PROMPTS

SYSTEM, QUESTION = {"role": "system", "content": "Be brief."}, {"role": "user", "content": "Which rooms are free?"}
CALL = {"day": "today", "start": "15:00", "end": "16:00"}
CALLS = {  # the same two calls, as each service says them
    "openai": {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "a", "type": "function", "function": {"name": "find_free_rooms", "arguments": json.dumps(CALL)}}, {"id": "b", "type": "function", "function": {"name": "coming_problems", "arguments": ""}}]}}]},
    "anthropic": {"content": [{"type": "thinking", "thinking": "hm", "signature": "seal"}, {"type": "tool_use", "id": "a", "name": "find_free_rooms", "input": CALL}, {"type": "tool_use", "id": "b", "name": "coming_problems", "input": {}}], "stop_reason": "tool_use"},
    "gemini": {"candidates": [{"content": {"parts": [{"functionCall": {"name": "find_free_rooms", "args": CALL, "id": "a"}, "thoughtSignature": "seal"}, {"functionCall": {"name": "coming_problems", "args": {}, "id": "b"}}]}}]},
}


class TestServices(unittest.TestCase):
    def model(self, service: str, *answers: object) -> OutsideModel:
        self.sent: list = []
        left = list(answers)

        def transport(url, request, seconds):
            self.sent.append({"url": url, **json.loads(json.dumps(request))})
            return left.pop(0)

        return OutsideModel(service, "a-key", "some-model", SpatialGPUAdapter("x", transport=transport))

    def test_a_round_with_two_tools(self) -> None:
        for service, said in CALLS.items():
            with self.subTest(service):
                model = self.model(service, said, said)
                first = model.chat([SYSTEM, QUESTION], TOOLS)
                self.assertEqual([(name, given) for _, name, given in first["tool_calls"]], [("find_free_rooms", CALL), ("coming_problems", {})])
                model.chat([SYSTEM, QUESTION, first["raw"], *({"role": "tool", "tool_call_id": i, "content": f"result {i}"} for i, _, _ in first["tool_calls"])], TOOLS)
                back = self.sent[1]["body"]
                if service == "openai":
                    self.assertEqual([m["role"] for m in back["messages"]], ["system", "user", "assistant", "tool", "tool"])
                    self.assertNotIn("native", back["messages"][2])
                if service == "anthropic":
                    self.assertEqual((back["system"], back["messages"][1]["content"]), ("Be brief.", said["content"]))
                    self.assertEqual([(b["type"], b["tool_use_id"], b["content"]) for b in back["messages"][2]["content"]], [("tool_result", "a", "result a"), ("tool_result", "b", "result b")])
                    self.assertEqual(back["tools"][0]["input_schema"], TOOLS[0]["function"]["parameters"])
                if service == "gemini":
                    self.assertEqual(back["contents"][1]["parts"][0]["thoughtSignature"], "seal")
                    self.assertEqual([p["functionResponse"]["name"] for p in back["contents"][2]["parts"]], ["find_free_rooms", "coming_problems"])

    def test_one_service_can_go_on_where_another_stopped(self) -> None:
        for one, said in CALLS.items():
            raw = self.model(one, said).chat([QUESTION], TOOLS)["raw"]
            for other in CALLS:
                with self.subTest(f"{one} to {other}"):
                    self.model(other, CALLS[other]).chat([QUESTION, raw, {"role": "tool", "tool_call_id": "a", "content": "A101"}, {"role": "tool", "tool_call_id": "b", "content": "-"}])
                    text = json.dumps(self.sent)
                    self.assertIn("find_free_rooms", text)
                    self.assertEqual("seal" in text, one == other and one != "openai")

    def test_pictures_and_json(self) -> None:
        picture = [{"role": "user", "content": [{"text": "Read this"}, {"mime": "image/png", "data": "QUJD"}]}]
        for service, said in CALLS.items():
            with self.subTest(service):
                self.model(service, said).chat(picture, as_json=True)
                self.assertIn("QUJD", json.dumps(self.sent))
        for service in ("openai", "anthropic"):
            with self.assertRaises(LocalModelError):
                self.model(service).chat([{"role": "user", "content": [{"mime": "audio/webm", "data": "QUJD"}]}])

    def test_the_key_is_only_in_the_header(self) -> None:
        for service, said in CALLS.items():
            self.model(service, said).chat([QUESTION])
            self.assertIn("a-key", json.dumps(self.sent[0]["headers"]))
            self.assertNotIn("a-key", json.dumps([self.sent[0]["body"], self.sent[0]["url"]]))

    def test_answers_that_are_none(self) -> None:
        for service in CALLS:
            for said in ({}, {"choices": []}, {"content": []}, {"candidates": [{"finishReason": "SAFETY"}]}, {"content": "text"}, []):
                with self.subTest((service, said)), self.assertRaises(LocalModelError):
                    self.model(service, said).chat([QUESTION])

    def test_a_dead_service_is_left_alone_for_a_while(self) -> None:
        with patch("urllib.request.urlopen", side_effect=OSError("down")) as asked:
            model = OutsideModel("openai", "a-key", "m", SpatialGPUAdapter("x", transport=_send))
            for _ in range(5):
                with self.assertRaises(LocalModelError):
                    model.chat([QUESTION])
            self.assertEqual(asked.call_count, 3)

    def test_the_own_model_also_tells_its_tokens(self) -> None:
        said = {"choices": [{"message": {"content": "Yes."}}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}
        self.assertEqual(LocalModel("http://x/v1", "m", transport=lambda *_: said).chat([QUESTION])["used"], (7, 2))

    def test_a_thinking_model_can_be_told_to_answer_at_once(self) -> None:
        asked = []
        def transport(_url, body, _seconds):
            asked.append(body.get("reasoning_effort"))
            return {"choices": [{"message": {"content": "Yes."}}]}
        for setting in ("", "no"):
            with patch.dict("os.environ", {"LOCAL_LLM_URL": "http://x/v1", "LOCAL_LLM_MODEL": "m", "LOCAL_LLM_THINKING": setting}):
                model = LocalModel.from_env()
                model._line = SpatialGPUAdapter("http://x/v1", "m", transport=transport)
                model.chat([QUESTION])
        self.assertEqual(asked, [None, "none"])

    def test_cost(self) -> None:
        with patch.dict("os.environ", {"AI_PRICES": "a=1/2,b=cheap"}):
            self.assertEqual((cost("a", (1_000_000, 500_000)), cost("b", (1, 1)), cost("c", (1, 1)), cost("a", (None, 1))), (2.0, None, None, None))


class TestPrompts(unittest.TestCase):
    def test_a_changed_text_has_a_new_number(self) -> None:
        """If this fails: raise the version in backend/prompts.py, then put the new line here."""
        self.assertEqual({p.label: hashlib.sha256(p.text.encode()).hexdigest()[:12] for p in PROMPTS}, KNOWN)


KNOWN = {"work_out/1": "3587d5f864b4", "task/1": "4b8098911475", "design/3": "ce667f5b717d", "campus/3": "41760c875e5a", "translate/3": "944c96c0ee09", "say_in/1": "a025620c0f35", "rooms_only/1": "56e560d901ea", "building/1": "01e289941df2", "listen/1": "b6153d4eeb30",
         "read_rooms/1": "ec08c2bdcaf3", "read_drawing/1": "656dd4eece5e"}

if __name__ == "__main__":
    unittest.main()
