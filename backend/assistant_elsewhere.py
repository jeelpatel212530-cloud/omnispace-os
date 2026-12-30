"""
Questions about the branches of an organisation: "Which branches do we have?", "What time is it in London?", "Which rooms are free in Dubai?"

A question that names another branch is answered there, with what this person may see there, and the answer says where that is and what the clock
shows. Nothing is changed from afar: for that somebody opens the branch first, so that nobody books a room in the wrong country by a slip.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from backend import assistant_reading as reading
from backend import extra_rights
from backend.branches import ADMIN, VISITOR, Branches, Standing, about, family, is_closed, names_of, short_name, without_name, world
from backend.core import OmniSpaceStore, campus_timezone, iso_now, note_outsider, outsider, parse_iso, utc_now
from backend.institution_parts import is_on

STAFF = (ADMIN, "FACILITY_MANAGER", "INSTRUCTOR")
MOST_AT_ONCE = 3  # branches in one question
_PLACES = r"(?:branch(?:es)?|campuses|locations|centres|centers|sites)"
_ALL = re.compile(rf"\b(?:which|what|how\s+many|list|show|name)\b.*\b{_PLACES}\b.*|\bwhere\s+(?:are|is)\s+(?:all\s+)?(?:our|the|we)\b.*\b{_PLACES}\b|\bin\s+(?:which|what)\s+(?:countries|cities)\b|\bhow\s+many\s+(?:countries|cities)\b")
_TIME = re.compile(r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:local\s+)?time|what\s+time\s+is\s+it|how\s+late\s+is\s+it|local\s+time|time\s+difference)\b")
_ABOUT_A_ROOM = re.compile(r"\b(?:rooms?|class(?:es)?|lectures?|exams?|librar(?:y|ies)|labs?|open|close[sd]?|begins?|starts?|ends?|free|booked)\b")
_GOES_ON = re.compile(r"^(?:and|or|what\s+about|how\s+about|and\s+what\s+about)\b")
_WHERE = re.compile(r"\b(?:where\s+is|address\s+of|how\s+do\s+i\s+get\s+to|which\s+country)\b")


class Elsewhere:
    def __init__(self, store: OmniSpaceStore, branches: Branches, agent: Any, account: Callable[[str], Optional[Dict[str, Any]]], rights_of: Callable[[str, str, str], Dict[str, bool]]) -> None:
        self.store, self.branches, self.agent, self.account, self.rights_of = store, branches, agent, account, rights_of
        self._questions: Dict[str, Tuple[datetime, str]] = {}  # the last question of each person, for "And in Sydney?". Only in memory, never saved

    def answer(self, tenant_id: str, role: str, prompt: str, email: Optional[str], **how: Any) -> Optional[Dict[str, Any]]:
        """None: this is about the branch that the person is looking at."""
        orgs = self.store.organizations
        everywhere = [t for t in family(orgs, tenant_id) if not is_closed(orgs[t])]
        if len(everywhere) < 2:
            return None
        text = reading.plain(prompt)
        named = self._named(prompt, tenant_id)
        if not named and _GOES_ON.match(text):
            named = self._last(tenant_id, role, email)
        if not named:
            if _TIME.search(text) and re.search(rf"\b(?:all|every|each|other)\b.*\b{_PLACES}\b|\bdifference\b", text):
                return self._say(tenant_id, role, prompt, email, "; ".join(f"{short_name(orgs[t])} {self._clock(t)}" for t in everywhere[:20]) + ".")
            if _ALL.search(text) and not _ABOUT_A_ROOM.search(text):
                return self._say(tenant_id, role, prompt, email, self._list(everywhere))
            return None
        if len(named) > MOST_AT_ONCE:
            return self._say(tenant_id, role, prompt, email, f"Please ask about {MOST_AT_ONCE} branches at most at once.")
        prompt = self._whole(prompt, text, named, tenant_id, role, email)
        text = reading.plain(prompt)
        change = reading.asked_change(text)
        if change and not reading.is_question(text):
            other = next(t for t in named if t != tenant_id)
            there = short_name(orgs[other])
            if self._standing(other, tenant_id, role, email) is None:
                return self._say(tenant_id, role, prompt, email, f"You have no access to {there}. Ask its admin to add you.")
            return self._say(tenant_id, role, prompt, email, f"You are looking at {short_name(orgs[tenant_id])}. Open {there} first and say it again there. Nothing was changed.", {"type": "open_branch", "tenant_id": other, "name": there})
        if _TIME.search(text) and not _ABOUT_A_ROOM.search(text):
            return self._say(tenant_id, role, prompt, email, " ".join(f"It is {self._clock(t)} in {short_name(orgs[t])}." for t in named), named=named)
        if _WHERE.search(text) and not _ABOUT_A_ROOM.search(text) and self._only_the_branch(prompt, named):
            return self._say(tenant_id, role, prompt, email, " ".join(self._where(t) for t in named), named=named)
        return self._ask_there(tenant_id, role, prompt, email, named, how)

    def _whole(self, prompt: str, text: str, named: List[str], tenant_id: str, role: str, email: Optional[str]) -> str:
        """'And in Sydney?' asks the last question again, about Sydney."""
        from backend.assistant import REMEMBERED, remembered_as

        person, now = remembered_as(tenant_id, email, role) or "", utc_now()
        left = re.sub(r"\b(?:and|or|what|how|about|in|at|the|branch|campus|there|one)\b|[^\w]|_", "", reading.plain(self._without(prompt, named)))
        when, question = self._questions.get(person, (now - REMEMBERED, ""))
        if not left and question and now - when < REMEMBERED:
            prompt = f"{question.rstrip('?. ')} in {' and '.join(short_name(self.store.organizations[t]) for t in named)}?"
        elif left and person:
            self._questions.pop(person, None)
            self._questions[person] = (now, self._without(prompt, named))
            for old in list(self._questions)[:-1000]:
                del self._questions[old]
        return prompt

    # ---- which branch ---------------------------------------------------------------------------
    def _named(self, prompt: str, tenant_id: str) -> List[str]:
        """A branch counts as named unless the word belongs to a building or a room here: 'London Hall' in Ahmedabad is not London."""
        text = prompt.lower()
        for here in (*self.store.buildings.values(), *self.store.spaces.values()):
            name = str(here.get("name") or "").strip().lower()
            if here["tenant_id"] == tenant_id and " " in name and name in text:
                text = text.replace(name, " ")
        return self.branches.named_in(text, tenant_id)

    def _only_the_branch(self, prompt: str, named: List[str]) -> bool:
        """'Where is the London branch?', not 'Where is room 101 in London?'"""
        left = reading.plain(self._without(prompt, named))
        return not re.sub(r"\b(?:where|is|are|the|address|of|how|do|does|i|we|get|to|which|what|country|in|and|branch|campus|our|please|office)\b|[^a-z0-9]", "", left)

    def _without(self, prompt: str, named: List[str]) -> str:
        orgs = self.store.organizations
        return without_name(prompt, [n for t in named for n in names_of(orgs[t])])

    def _last(self, tenant_id: str, role: str, email: Optional[str]) -> List[str]:
        """'And tomorrow?' after a question about London is about London again."""
        from backend.assistant import REMEMBERED, remembered_as

        person = remembered_as(tenant_id, email, role)
        last = next((r for r in self.store.copilot_audit if person and r["tenant_id"] == tenant_id and r.get("person") == person), None)
        fresh = last and utc_now() - parse_iso(last["timestamp"]) < REMEMBERED
        return [t for t in (last or {}).get("elsewhere", ()) if t in self.store.organizations] if fresh else []

    def _standing(self, branch: str, tenant_id: str, role: str, email: Optional[str]) -> Optional[Standing]:
        """What the person is in that branch. Without signing in, on somebody's own computer, the role that was chosen."""
        if not email:
            return Standing(role)
        user = self.account(email)
        if not user:
            return None
        there = Standing(user["role"]) if user["tenant_id"] == branch else self.branches.standing(user["tenant_id"], user["role"], email, branch)
        if there and role == VISITOR and there.role != VISITOR and user["role"] == ADMIN:
            return Standing(VISITOR, visiting=True)  # an admin who looks at the app as a student sees no more elsewhere
        return there

    # ---- answers --------------------------------------------------------------------------------
    def _clock(self, tenant_id: str) -> str:
        now = utc_now().astimezone(campus_timezone(self.store.organizations[tenant_id]))
        return f"{now:%H:%M} on {now:%A}"

    def _where(self, tenant_id: str) -> str:
        org = self.store.organizations[tenant_id]
        said = about(org)
        place = ", ".join(dict.fromkeys(filter(None, (said.get("address"), said.get("city"), world().get(said.get("country", ""), {}).get("name")))))
        return f"{short_name(org)}: {place or 'nobody has entered where it is'}."

    def _list(self, everywhere: List[str]) -> str:
        orgs = self.store.organizations
        countries = {about(orgs[t]).get("country") for t in everywhere} - {None, ""}
        shown = "; ".join(", ".join(filter(None, (short_name(orgs[t]), world().get(about(orgs[t]).get("country", ""), {}).get("name")))) for t in everywhere[:12])
        more = f"; and {len(everywhere) - 12} more on the page Branches" if len(everywhere) > 12 else ""
        return f"There are {len(everywhere)} branches in {len(countries)} countr{'y' if len(countries) == 1 else 'ies'}. {shown}{more}."

    def _ask_there(self, tenant_id: str, role: str, prompt: str, email: Optional[str], named: List[str], how: Dict[str, Any]) -> Dict[str, Any]:
        orgs, question, parts, found = self.store.organizations, self._without(prompt, named), [], None
        for branch in named:
            name, there = short_name(orgs[branch]), self._standing(branch, tenant_id, role, email)
            if there is None or about(orgs[branch]).get("server"):
                parts.append(f"{name}: " + ("this branch is on its own server, so ask there." if about(orgs[branch]).get("server") else "you have no access to this branch."))
                continue
            if not is_on(self.store, branch, "assistant") or orgs[branch].get("ai_copilot_mode") == "COPILOT_DISABLED":
                parts.append(f"{name}: the assistant is switched off there.")
                continue
            with self._as_there(branch, there.role, email):
                found = self.agent.reply(branch, there.role, question, email=email, only_read=True, on_screen=lambda _path: False, elsewhere=True, **{k: v for k, v in how.items() if k == "door_tablet"})
            parts.append(f"{name} ({self._clock(branch)} there): {found['response']}")
        said = self._say(tenant_id, role, prompt, email, " ".join(parts), named=named)
        if found:  # nothing to press: rooms of another branch are not on this page
            said.update(sources=found["sources"], private=found["private"], tool_traces=[*found["tool_traces"], *said["tool_traces"]])
        return said

    @contextmanager
    def _as_there(self, branch: str, role: str, email: Optional[str]) -> Iterator[None]:
        """What an admin has allowed or forbidden this person counts per branch, and so does whether they read what staff typed."""
        rights, reader = extra_rights._asking.get(), outsider()
        extra_rights._asking.set(extra_rights.Asking(self.rights_of(branch, email or "", role), False, email or ""))
        note_outsider(None if role in STAFF else (email or ""))
        try:
            yield
        finally:
            extra_rights._asking.set(rights)
            note_outsider(reader)

    def _say(self, tenant_id: str, role: str, prompt: str, email: Optional[str], text: str, ui_action: Optional[Dict[str, Any]] = None, named: Optional[List[str]] = None) -> Dict[str, Any]:
        from backend.assistant import NOT_READABLE, remembered_as

        record = {
            "timestamp": iso_now(), "tenant_id": tenant_id, "role": role, "person": remembered_as(tenant_id, email, role), "ai_copilot_mode": self.store.organizations[tenant_id].get("ai_copilot_mode", "LOCAL_BUILT_IN"),
            "llm_provider": "local_built_in", "llm_model": "deterministic_rbac_v1", "prompt": prompt, "tool_traces": [{"tool": "branches", "args": {}, "rbac_status": "ALLOWED"}], "response": text}
        self.store.copilot_audit.insert(0, {**record, "prompt": NOT_READABLE, "response": NOT_READABLE, "waiting": None, "words": None, "elsewhere": named or []})
        return {**record, "private": False, "intent": "BRANCHES", "changed": False, "ui_action": ui_action, "confirms": None, "sources": [], "suggestion": "", "needs_answer": False, "refused": False}
