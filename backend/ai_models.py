"""
Every language model OmniSpace can use, behind one way of asking: the institution's own server (backend/local_llm.py),
Gemini, OpenAI and Claude.

Who decides what:
- Whoever runs the server gives the keys, the names of the models and what they cost, as settings of the server.
- The admin of an institution chooses which one answers, and whether another may stand in when it does not. Nothing goes to a
  service that the admin did not name, whatever fails, and an institution on its own server never reaches one outside.
- Each call is written down: who answered, how long it took, how many tokens, what it cost. Never what was asked or answered.

Messages have the form that OpenAI made common. A list as content holds {"text": ...} and {"mime": ..., "data": base64}.
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta
from time import monotonic
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Protocol, Tuple

from backend import institution_parts, measuring
from backend.branches import family
from backend.campus_computers import campus_model
from backend.core import OmniSpaceStore, campus_timezone, iso_now, parse_iso, utc_now
from backend.gpu_adapter import SpatialGPUAdapter
from backend.local_llm import ANSWER_TOKENS, LocalModel, LocalModelError
from backend.prompts import Prompt

Message = Dict[str, Any]
Used = Tuple[Optional[int], Optional[int]]  # tokens in, tokens out
OUTSIDE_SECONDS = 25.0  # for all models of one service together: somebody is waiting
CALLS_PER_DAY = 500  # to services outside, for one institution, until its admin or the server says something else


class Service(NamedTuple):
    choice: str  # what organization["ai_copilot_mode"] says
    title: str
    env: str  # beginning of the names of its settings
    usual: Tuple[str, ...]  # models to use when the server names none


SERVICES = {
    "gemini": Service("GEMINI_FREE_API", "Gemini by Google", "GEMINI", ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")),
    "openai": Service("OPENAI_API", "OpenAI", "OPENAI", ()),
    "anthropic": Service("ANTHROPIC_API", "Claude by Anthropic", "ANTHROPIC", ()),
}
LOCAL = "LOCAL_LLM"
OUTSIDE = {s.choice: name for name, s in SERVICES.items()}


class AiModel(Protocol):
    seconds: float

    def chat(self, messages: List[Message], tools: Optional[List[Dict[str, Any]]] = None, give_up_at: Optional[float] = None) -> Dict[str, Any]: ...


def is_on_premise(org: Dict[str, Any]) -> bool:
    return str(org.get("deployment_tier", "")).upper() == "ON_PREM"


def may_use(org: Dict[str, Any], choice: str) -> bool:
    """Whether this institution's admin named it, and it is allowed for where the institution runs."""
    if choice not in (LOCAL, *OUTSIDE) or org.get("ai_copilot_mode") not in (LOCAL, *OUTSIDE):  # built in, or switched off
        return False
    return choice in (org["ai_copilot_mode"], org.get("ai_stand_in")) and not (choice in OUTSIDE and is_on_premise(org))


# ---- how each service wants to be asked --------------------------------------------------------------------------------
def _parts(content: Any) -> List[Dict[str, Any]]:
    return content if isinstance(content, list) else [{"text": content}] if content else []


def _arguments(text: Any) -> Dict[str, Any]:
    found = json.loads(text or "{}") if isinstance(text, str) or text is None else text
    return found if isinstance(found, dict) else {}


def _together(turns: List[Dict[str, Any]], what: str) -> List[Dict[str, Any]]:
    """Neighbours of the same role in one turn: Claude and Gemini want all results of one round in a single one."""
    joined: List[Dict[str, Any]] = []
    for turn in turns:
        if joined and joined[-1]["role"] == turn["role"] and turn["role"] == "user":
            joined[-1] = {**joined[-1], what: [*joined[-1][what], *turn[what]]}
        else:
            joined.append(turn)
    return joined


class _OpenAI:
    url = "https://api.openai.com/v1/chat/completions"

    @staticmethod
    def headers(key: str) -> Dict[str, str]:
        return {"Authorization": f"Bearer {key}"}

    @staticmethod
    def body(model: str, messages: List[Message], tools: Optional[List[Dict[str, Any]]], as_json: bool) -> Dict[str, Any]:
        def part(p: Dict[str, Any]) -> Dict[str, Any]:
            if "text" in p:
                return {"type": "text", "text": p["text"]}
            if not p["mime"].startswith("image/"):
                raise LocalModelError("only pictures can be sent there")
            return {"type": "image_url", "image_url": {"url": f"data:{p['mime']};base64,{p['data']}"}}

        sent = [{k: v for k, v in m.items() if k != "native"} for m in messages]
        sent = [{**m, "content": [part(p) for p in m["content"]]} if isinstance(m.get("content"), list) else m for m in sent]
        body: Dict[str, Any] = {"model": model, "messages": sent, "max_completion_tokens": ANSWER_TOKENS}
        if tools:
            body["tools"] = tools
        if as_json:
            body["response_format"] = {"type": "json_object"}
        return body

    @staticmethod
    def read(said: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, Dict[str, Any]]], Any, Used]:
        message = said["choices"][0]["message"]
        calls = [(str(c["id"]), str(c["function"]["name"]), _arguments(c["function"].get("arguments"))) for c in message.get("tool_calls") or []]
        used = said.get("usage") or {}
        return message.get("content") or "", calls, None, (used.get("prompt_tokens"), used.get("completion_tokens"))


class _Anthropic:
    url = "https://api.anthropic.com/v1/messages"

    @staticmethod
    def headers(key: str) -> Dict[str, str]:
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}

    @staticmethod
    def body(model: str, messages: List[Message], tools: Optional[List[Dict[str, Any]]], as_json: bool) -> Dict[str, Any]:
        def part(p: Dict[str, Any]) -> Dict[str, Any]:
            if "text" in p:
                return {"type": "text", "text": p["text"]}
            if not p["mime"].startswith("image/"):
                raise LocalModelError("only pictures can be sent there")
            return {"type": "image", "source": {"type": "base64", "media_type": p["mime"], "data": p["data"]}}

        turns: List[Dict[str, Any]] = []
        for m in messages:
            if m["role"] == "tool":
                turns.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}]})
            elif m["role"] == "assistant":
                calls = [{"type": "tool_use", "id": c["id"], "name": c["function"]["name"], "input": _arguments(c["function"]["arguments"])} for c in m.get("tool_calls") or []]
                turns.append({"role": "assistant", "content": m.get("native", {}).get("anthropic") or [*map(part, _parts(m["content"])), *calls]})
            elif m["role"] == "user":
                turns.append({"role": "user", "content": [part(p) for p in _parts(m["content"])]})
        body: Dict[str, Any] = {"model": model, "max_tokens": ANSWER_TOKENS, "messages": _together(turns, "content")}
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [{"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]} for t in tools]
        return body

    @staticmethod
    def read(said: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, Dict[str, Any]]], Any, Used]:
        blocks = said["content"]
        used = said.get("usage") or {}
        return (
            "".join(b["text"] for b in blocks if b["type"] == "text"),
            [(str(b["id"]), str(b["name"]), _arguments(b["input"])) for b in blocks if b["type"] == "tool_use"], blocks,
            (used.get("input_tokens"), used.get("output_tokens")))


class _Gemini:
    url = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    @staticmethod
    def headers(key: str) -> Dict[str, str]:
        return {"x-goog-api-key": key}

    @staticmethod
    def body(model: str, messages: List[Message], tools: Optional[List[Dict[str, Any]]], as_json: bool) -> Dict[str, Any]:
        def part(p: Dict[str, Any]) -> Dict[str, Any]:
            return {"text": p["text"]} if "text" in p else {"inlineData": {"mimeType": p["mime"], "data": p["data"]}}

        names: Dict[str, str] = {}
        turns: List[Dict[str, Any]] = []
        for m in messages:
            if m["role"] == "tool":
                turns.append({"role": "user", "parts": [{"functionResponse": {
                    "id": m["tool_call_id"], "name": names.get(m["tool_call_id"], "tool"), "response": {"result": m["content"]}}}]})
            elif m["role"] == "assistant":
                calls = m.get("tool_calls") or []
                names.update({c["id"]: c["function"]["name"] for c in calls})
                own = m.get("native", {}).get("gemini")  # with the marks that Gemini wants to see again
                turns.append({"role": "model", "parts": own or [*map(part, _parts(m["content"])), *(
                    {"functionCall": {"id": c["id"], "name": c["function"]["name"], "args": _arguments(c["function"]["arguments"])}} for c in calls)]})
            elif m["role"] == "user":
                turns.append({"role": "user", "parts": [part(p) for p in _parts(m["content"])]})
        settings: Dict[str, Any] = {"maxOutputTokens": ANSWER_TOKENS}
        if model.startswith("gemini-3"):
            settings["thinkingConfig"] = {"thinkingLevel": "LOW"}
        if as_json:
            settings["responseMimeType"] = "application/json"
        body: Dict[str, Any] = {"contents": _together(turns, "parts"), "generationConfig": settings}
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [t["function"] for t in tools]}]
        return body

    @staticmethod
    def read(said: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, Dict[str, Any]]], Any, Used]:
        parts = said["candidates"][0]["content"]["parts"]
        for n, p in enumerate(parts):
            if "functionCall" in p and not p["functionCall"].get("id"):  # so that the result can name the call it belongs to
                p["functionCall"]["id"] = f"call-{n}"
        used = said.get("usageMetadata") or {}
        tokens_out = None if used.get("candidatesTokenCount") is None else used["candidatesTokenCount"] + (used.get("thoughtsTokenCount") or 0)
        return (
            "".join(p["text"] for p in parts if p.get("text") and not p.get("thought")),
            [(str(c["id"]), str(c["name"]), _arguments(c.get("args") or {})) for c in (p["functionCall"] for p in parts if "functionCall" in p)], parts,
            (used.get("promptTokenCount"), tokens_out))


_WAYS: Dict[str, Any] = {"openai": _OpenAI, "anthropic": _Anthropic, "gemini": _Gemini}


class OutsideModel:
    """One model of a service on the internet. Asked the same way as the local one."""

    reckons_well = True  # all of them are large

    def __init__(self, service: str, key: str, model: str, line: SpatialGPUAdapter, seconds: float = OUTSIDE_SECONDS) -> None:
        self.service, self.key, self.model, self.seconds = service, key, model, seconds
        self._way, self._line = _WAYS[service], line

    def chat(self, messages: List[Message], tools: Optional[List[Dict[str, Any]]] = None, give_up_at: Optional[float] = None, as_json: bool = False) -> Dict[str, Any]:
        left = self.seconds if give_up_at is None else min(self.seconds, give_up_at - monotonic())
        if left < 1:
            raise LocalModelError("no time left")
        body = self._way.body(self.model, messages, tools, as_json)
        said, problem = self._line.invoke({"headers": self._way.headers(self.key), "body": body}, override_url=self._way.url.format(model=self.model), timeout_seconds=left)
        if said is None:
            raise LocalModelError(problem or "no answer")
        try:
            text, calls, native, used = self._way.read(said)
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            raise LocalModelError(f"not understood: {type(exc).__name__}") from exc
        if not text.strip() and not calls:
            raise LocalModelError("an empty answer")
        raw: Message = {"role": "assistant", "content": text}
        if calls:
            raw["tool_calls"] = [{"id": i, "type": "function", "function": {"name": name, "arguments": json.dumps(given)}} for i, name, given in calls]
        if native:
            raw["native"] = {self.service: native}
        return {"content": text.strip(), "tool_calls": calls, "raw": raw, "used": used}


def _send(url: str, request: Dict[str, Any], seconds: float) -> Dict[str, Any]:
    asked = urllib.request.Request(url, data=json.dumps(request["body"]).encode(), headers={"Content-Type": "application/json", **request["headers"]}, method="POST")
    with urllib.request.urlopen(asked, timeout=seconds) as answer:
        return json.loads(answer.read().decode())


# ---- which one, and what was used ----------------------------------------------------------------------------------------
class Counted:
    """A model for one question. Every call of it is written down."""

    def __init__(self, model: Any, service: str, note: Callable[..., None]) -> None:
        self.model, self.service, self.name, self.seconds, self._note = model, service, model.model, model.seconds, note
        self.reckons_well = bool(getattr(model, "reckons_well", False))
        self.thinks_for_sums = bool(getattr(model, "thinks_for_sums", False))

    def chat(self, messages: List[Message], tools: Optional[List[Dict[str, Any]]] = None, give_up_at: Optional[float] = None, **more: Any) -> Dict[str, Any]:
        began = monotonic()
        try:
            said = self.model.chat(messages, tools, give_up_at, **more)
        except LocalModelError as exc:
            self._note(self.service, self.name, monotonic() - began, (None, None), str(exc))
            measuring.model_done(self.service, self.name, False, monotonic() - began)
            raise
        self._note(self.service, self.name, monotonic() - began, said.get("used") or (None, None), "")
        measuring.model_done(self.service, self.name, True, monotonic() - began)
        return said


class AiModels:
    def __init__(self, store: OmniSpaceStore, local: Optional[LocalModel] = None) -> None:
        self.store = store
        self.local = local or LocalModel()
        self.eyes = LocalModel.that_sees()
        self._lines: Dict[Tuple[str, str], SpatialGPUAdapter] = {}

    # ---- what there is ----
    @staticmethod
    def names(service: str) -> List[str]:
        """The models of a service in the order in which they are tried. Empty: the server has no key or no model for it."""
        env, usual = SERVICES[service].env, SERVICES[service].usual
        if not os.getenv(f"{env}_API_KEY", "").strip():
            return []
        first = os.getenv(f"{env}_MODEL", "").strip()
        second = os.getenv(f"{env}_SECOND_MODEL", "").strip()
        return list(dict.fromkeys(m for m in (first or next(iter(usual), ""), second, *(usual if not second else ())) if m))

    def status(self) -> Dict[str, Dict[str, Any]]:
        """For the page: which ones this server has."""
        return {service: {"id": service, "title": s.title, "choice": s.choice, "configured": bool(self.names(service)), "model": next(iter(self.names(service)), "")} for service, s in SERVICES.items()}

    def own(self, org: Dict[str, Any]) -> LocalModel:
        """The institution's own language model: on a computer in its campus if one is connected, otherwise on this server."""
        return campus_model(org["tenant_id"]) or self.local

    def check_choice(self, org: Dict[str, Any], choice: str) -> None:
        """Refuses, with the reason, what could never answer."""
        if choice == LOCAL and not self.own(org).is_there:
            raise ValueError("This server has no language model yet, and no computer of your institution that has one is connected. Connect one under Our institution, or see docs/local_model.md.")
        if choice in OUTSIDE:
            if is_on_premise(org):
                raise ValueError("An institution on its own server uses no service outside. Choose the language model on your own server.")
            if not self.names(OUTSIDE[choice]):
                raise ValueError(f"This server has no key for {SERVICES[OUTSIDE[choice]].title} yet. Whoever runs it can add one: see docs/language_models.md.")

    # ---- for one institution ----
    def that_see(self, org: Dict[str, Any], task: str, prompt: Prompt, outside: bool = False) -> List[Counted]:
        """
        The models that may look at a picture of this institution. Its own ones always may, because nothing leaves the building then. `outside`: a person has
        allowed it for this picture; it still is only a service that the admin chose, and never one for an institution on its own server.
        """
        own = campus_model(org["tenant_id"], "pictures") or self.eyes
        found = [Counted(own, "local", self._noting(org, task, prompt))] if own.is_there else []
        for service in self.outside(org) if outside else ():
            if self.calls_left(org) > 0:
                found += self.one(org, service, task, prompt)
        return found

    def sees(self, org: Dict[str, Any]) -> Dict[str, str]:
        """For the page: which model of its own looks at plans, and which service outside could be asked too."""
        own = campus_model(org["tenant_id"], "pictures") or self.eyes
        return {"own": own.model if own.is_there else "", "outside": next((SERVICES[s].title for s in self.outside(org)), "")}

    def order(self, org: Dict[str, Any]) -> List[str]:
        """The services that may answer for this institution, first the chosen one, then the one that stands in: "local" or a name of SERVICES."""
        chosen = dict.fromkeys(c for c in (org.get("ai_copilot_mode"), org.get("ai_stand_in")) if c and may_use(org, c))
        return ["local" if c == LOCAL else OUTSIDE[c] for c in chosen if (self.own(org).is_there if c == LOCAL else bool(self.names(OUTSIDE[c])))]

    def outside(self, org: Dict[str, Any]) -> List[str]:
        return [s for s in self.order(org) if s != "local"]

    def one(self, org: Dict[str, Any], service: str, task: str, prompt: Prompt) -> List[Counted]:
        """The models of a service that this institution may ask now, for a task named by `task`."""
        if service not in self.order(org):
            return []
        if service == "local":
            return [Counted(self.own(org), "local", self._noting(org, task, prompt))]
        key = os.environ[f"{SERVICES[service].env}_API_KEY"].strip()
        note = self._noting(org, task, prompt)
        return [Counted(OutsideModel(service, key, model, self._line(service, model)), service, note) for model in self.names(service)]

    def ask_outside(self, org: Dict[str, Any], task: str, prompt: Prompt, messages: List[Message], as_json: bool = False, only: Tuple[str, ...] = ()) -> Tuple[Optional[str], str, str, str]:
        """Ask the services outside that this institution chose, one after the other: (answer or None, service, model, what went wrong)."""
        services = [s for s in self.outside(org) if not only or s in only]
        problems, last = [], ("", "")
        for service in services:
            give_up_at = monotonic() + OUTSIDE_SECONDS
            for model in self.one(org, service, task, prompt):
                last = last if last[0] else (service, model.name)
                if self.calls_left(org) <= 0:
                    return None, *last, "the limit of today is used up"
                try:
                    return model.chat(messages, None, give_up_at, as_json=as_json)["content"], service, model.name, ""
                except LocalModelError as exc:
                    problems.append(f"{model.name}: {str(exc)[:100]}")
        return None, *last, "; ".join(problems) or "no service is set up"

    def _line(self, service: str, model: str) -> SpatialGPUAdapter:
        """With its own memory of failures: after three in a row it is left alone for half a minute."""
        return self._lines.setdefault((service, model), SpatialGPUAdapter(SERVICES[service].title, model, timeout_seconds=OUTSIDE_SECONDS, max_concurrency=8, transport=_send))

    # ---- what was used ----
    def _noting(self, org: Dict[str, Any], task: str, prompt: Prompt) -> Callable[..., None]:
        def note(service: str, model: str, seconds: float, used: Used, problem: str) -> None:
            self.store.ai_usage_log.insert(0, {
                "timestamp": iso_now(), "tenant_id": org["tenant_id"], "task": task, "prompt": prompt.label, "service": service, "model": model, "seconds": round(seconds, 2),
                "tokens_in": used[0], "tokens_out": used[1], "cost_usd": 0.0 if service == "local" else cost(model, used), "worked": not problem, "problem": problem[:120]})
        return note

    def calls_per_day(self, org: Dict[str, Any]) -> int:
        own = org.get("ai_calls_per_day")
        return institution_parts.ai_calls(org, int(own if own is not None else os.getenv("AI_CALLS_PER_DAY") or CALLS_PER_DAY))

    def calls_left(self, org: Dict[str, Any]) -> int:
        start = utc_now().astimezone(campus_timezone(org)).replace(hour=0, minute=0, second=0, microsecond=0)
        left = self.calls_per_day(org) - sum(1 for e in self._since([org["tenant_id"]], start) if e["service"] != "local")
        everywhere = family(self.store.organizations, org["tenant_id"])
        if len(everywhere) > 1:  # what the plan allows is for all branches together
            made = sum(1 for e in self._since(everywhere, start) if e["service"] != "local")
            left = min(left, institution_parts.ai_calls(org, left + made) - made)
        return max(0, left)

    def _since(self, tenants: Iterable[str], start: datetime) -> List[Dict[str, Any]]:
        return [e for e in self.store.ai_usage_log if e["tenant_id"] in tenants and parse_iso(e["timestamp"]) >= start]

    def used(self, tenant_id: str, days: int = 30) -> Dict[str, Any]:
        """Added up per service, model and task. A cost is an estimate from the prices this server was given, None if it has none."""
        org = self.store._assert_tenant(tenant_id)
        groups: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = defaultdict(list)
        for e in self._since([tenant_id], utc_now() - timedelta(days=days)):
            groups[e["service"], e["model"], e["task"]].append(e)

        def row(of: Tuple[str, str, str], entries: List[Dict[str, Any]]) -> Dict[str, Any]:
            good = [e for e in entries if e["worked"]]
            costs = [e["cost_usd"] for e in good]
            times = sorted(e["seconds"] for e in good)
            return {
                "service": SERVICES[of[0]].title if of[0] in SERVICES else "Own server", "model": of[1], "task": of[2], "calls": len(entries), "failed": len(entries) - len(good),
                "tokens_in": sum(e["tokens_in"] or 0 for e in good), "tokens_out": sum(e["tokens_out"] or 0 for e in good),
                "usual_seconds": times[len(times) // 2] if times else None,
                "cost_usd": None if None in costs else round(sum(costs), 4), "prompts": sorted({e["prompt"] for e in entries})}

        return {"days": days, "rows": sorted((row(k, v) for k, v in groups.items()), key=lambda r: -r["calls"]), "calls_per_day": self.calls_per_day(org), "left_today": self.calls_left(org)}


def cost(model: str, used: Used) -> Optional[float]:
    """In US dollars, from AI_PRICES: "model=in/out" per million tokens, separated by commas. None if the price or the tokens are not known."""
    for entry in os.getenv("AI_PRICES", "").split(","):
        name, _, price = entry.strip().partition("=")
        if name == model and None not in used:
            try:
                price_in, price_out = (float(p) for p in price.split("/"))
            except ValueError:
                return None
            return round((used[0] * price_in + used[1] * price_out) / 1_000_000, 6)  # type: ignore[operator]
    return None
