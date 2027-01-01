"""
A language model on this institution's own server: Ollama, vLLM, llama.cpp or anything else that speaks the
OpenAI way of asking. Nothing leaves the building.

Only whoever runs the server chooses the address (LOCAL_LLM_URL), never somebody on the page. When the model is slow,
switched off or broken the assistant goes on without it.
"""

from __future__ import annotations

import base64
import json
import os
import re
from array import array
from math import isfinite, sqrt
from time import monotonic
from typing import Any, Callable, Dict, List, Optional

from backend.gpu_adapter import SpatialGPUAdapter

Transport = Callable[[str, Dict[str, Any], float], Dict[str, Any]]
THINKING_TOKENS = 1_600  # for one sum or date: most take 300 to 1,000. Who needs more goes round in circles, and a second try gets out of it
ANSWER_TOKENS = 3_000  # with room for a model that thinks before it answers; the time limit ends it earlier
SHORT_TOKENS = 1_000  # one that answers at once needs no more for a few sentences, also in Tamil or Gujarati. Small models sometimes go on without an end
_THOUGHTS = re.compile(r"<think>.*?(?:</think>|\Z)", re.DOTALL)


class LocalModelError(Exception):
    """The model gave no usable answer. The text is for the log, not for people."""


def _part(part: Dict[str, Any]) -> Dict[str, Any]:
    """{"text"} or a picture as {"mime", "data"}, the way that every model here is asked, in the OpenAI form."""
    if "mime" in part:
        return {"type": "image_url", "image_url": {"url": f"data:{part['mime']};base64,{part['data']}"}}
    return part if "type" in part else {"type": "text", "text": part["text"]}


def _only_thoughts(said: Dict[str, Any]) -> bool:
    """It was still thinking when its tokens were used up."""
    try:
        return not _THOUGHTS.sub("", said["choices"][0]["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        return False


class LocalModel:
    def __init__(self, url: str = "", model: str = "", embed_model: str = "", seconds: float = 60, at_once: int = 2, transport: Optional[Transport] = None, thinking: bool = True, for_sums: bool = False) -> None:
        self.url = url.strip().rstrip("/")
        self.model = model.strip()
        self.embed_model = embed_model.strip()
        self.seconds, self.thinking, self.for_sums = seconds, thinking, for_sums
        self._line = SpatialGPUAdapter(self.url, self.model or "none", timeout_seconds=seconds, max_concurrency=at_once, transport=transport)

    @classmethod
    def from_env(cls) -> "LocalModel":
        thinking = os.getenv("LOCAL_LLM_THINKING", "").strip().lower()
        return cls(
            os.getenv("LOCAL_LLM_URL", ""), os.getenv("LOCAL_LLM_MODEL", ""), os.getenv("LOCAL_EMBED_MODEL", ""),
            float(os.getenv("LOCAL_LLM_SECONDS") or 60), int(os.getenv("LOCAL_LLM_AT_ONCE") or 2), thinking=thinking not in ("no", "false", "off", "sums"), for_sums=thinking == "sums")

    @classmethod
    def that_sees(cls) -> "LocalModel":
        """The one for pictures of floor plans, on the same server. It can be another model than the one that talks."""
        name = os.getenv("LOCAL_VISION_MODEL", "").strip()
        return cls(os.getenv("LOCAL_LLM_URL", "") if name else "", name, "", max(120.0, float(os.getenv("LOCAL_LLM_SECONDS") or 60)), 1, thinking=False)

    @property
    def is_there(self) -> bool:
        return bool(self.url and self.model)

    @property
    def reckons_well(self) -> bool:
        """Ten billion parameters and more, by its name: such a model adds up rightly and says how, where a small one guesses (backend/steps.py)."""
        size = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)b\b", self.model.lower())
        return bool(size) and float(size[1]) >= 10

    @property
    def thinks_for_sums(self) -> bool:
        """It answers at once, and can think first where it is asked to (`think` in `chat`). On a computer of the institution the setting there decides."""
        return self.for_sums

    @property
    def can_embed(self) -> bool:
        return bool(self.url and self.embed_model)

    def status(self) -> Dict[str, Any]:
        health = self._line.health_status()
        return {"configured": self.is_there, "model": self.model, "reads_meaning": self.can_embed, "working": self.is_there and health["circuit_state"] != "OPEN"}

    def chat(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, give_up_at: Optional[float] = None, short: bool = False, think: bool = False) -> Dict[str, Any]:
        """The next message of the model: {"content": text, "tool_calls": [(id, name, arguments)], "raw": to send back, "used": tokens in and out}. `short`: a few sentences are wanted. `think`: it may think first this time; `thought` in the answer says whether it did."""
        left = self.seconds if give_up_at is None else min(self.seconds, give_up_at - monotonic())
        if left < 1:
            raise LocalModelError("no time left")
        messages = [{**m, "content": [_part(p) for p in m["content"]]} if isinstance(m.get("content"), list) else m for m in messages]
        at_once = not self.thinking or "instruct" in self.model or self.model.startswith("omnispace")  # models that do not think first
        body: Dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": SHORT_TOKENS if short and at_once else ANSWER_TOKENS, "stream": False}
        if think:
            body["max_tokens"] = THINKING_TOKENS
            if self.url == "campus":
                body["think_first"] = True  # for the program on that computer, which takes it out again
        elif not self.thinking:
            body["reasoning_effort"] = "none"  # understood by Ollama; others leave it out
        if tools:
            body["tools"] = tools
        said, problem = self._line.invoke(body, override_url=f"{self.url}/chat/completions", timeout_seconds=left)
        if said is None and tools and "HTTP Error 500" in (problem or "") and (give_up_at is None or give_up_at - monotonic() > 1):
            # Ollama could not read the call of a tool that the model wrote. Without tools it answers from what it has been given
            body.pop("tools")
            said, problem = self._line.invoke(body, override_url=f"{self.url}/chat/completions", timeout_seconds=self.seconds if give_up_at is None else min(self.seconds, give_up_at - monotonic()))
        lost = "HTTP Error 500" in (problem or "") if said is None else _only_thoughts(said)
        if lost and (think or said is None) and (give_up_at is None or give_up_at - monotonic() > 1):
            # Ollama stopped the model, which happens when memory is short, and starts it again. Or it could not read what the model thought, or that went in circles until the end: at temperature 0 it would end the same way
            said, problem = self._line.invoke({**body, "temperature": 0.5 if think else 0}, override_url=f"{self.url}/chat/completions", timeout_seconds=self.seconds if give_up_at is None else min(self.seconds, give_up_at - monotonic()))
        if said is None:
            raise LocalModelError(problem or "no answer")
        try:
            message = said["choices"][0]["message"]
            content = _THOUGHTS.sub("", message.get("content") or "").strip()
            calls = []
            for n, call in enumerate(message.get("tool_calls") or []):
                arguments = call["function"].get("arguments") or "{}"
                arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
                calls.append((str(call.get("id") or f"call-{n}"), str(call["function"]["name"]), arguments if isinstance(arguments, dict) else {}))
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            raise LocalModelError(f"not understood: {type(exc).__name__}") from exc
        raw = {"role": "assistant", "content": content, **({"tool_calls": [
            {"id": i, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}} for i, name, arguments in calls]} if calls else {})}
        used = said.get("usage") if isinstance(said.get("usage"), dict) else {}
        thought = bool(message.get("reasoning") or message.get("reasoning_content") or message.get("thinking") or "<think>" in (message.get("content") or ""))
        return {"content": content, "tool_calls": calls, "raw": raw, "thought": thought, "used": (used.get("prompt_tokens"), used.get("completion_tokens"))}

    def embed(self, texts: List[str]) -> List[List[float]]:
        """What each text means, as a list of numbers: texts about the same thing have similar ones."""
        found: List[List[float]] = []
        for start in range(0, len(texts), 32):
            part = texts[start:start + 32]
            said, problem = self._line.invoke({"model": self.embed_model, "input": part}, override_url=f"{self.url}/embeddings")
            if said is None:
                raise LocalModelError(problem or "no answer")
            try:
                rows = sorted(said["data"], key=lambda row: row.get("index", 0))
                found += [[float(x) for x in row["embedding"]] for row in rows]
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                raise LocalModelError(f"not understood: {type(exc).__name__}") from exc
        if len(found) != len(texts) or len({len(f) for f in found}) > 1 or not all(isfinite(x) for f in found for x in f):
            raise LocalModelError("the model did not answer for every text")
        return found


def pack_vector(vector: List[float]) -> str:
    """Of length 1, in four bytes per number, as text."""
    length = sqrt(sum(x * x for x in vector)) or 1.0
    return base64.b64encode(array("f", [x / length for x in vector]).tobytes()).decode()


def unpack_vector(text: str) -> array[float]:
    numbers: array[float] = array("f")
    numbers.frombytes(base64.b64decode(text))
    return numbers


def alike(one: array[float], other: array[float]) -> Optional[float]:
    """1 for the same meaning, 0 for nothing in common; None if two different models made them."""
    return sum(a * b for a, b in zip(one, other, strict=True)) if len(one) == len(other) else None


