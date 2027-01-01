"""
Computers of an institution that do heavy work for it: planning rooms and exams on their processors, and the institution's own
language model on their graphics card. So the server that shows the pages can stay small, and what is asked stays in the campus.

The server never reaches into the campus. The program there (backend/campus_program.py) asks "is there something to do?", again and
again, does it, and brings the answer. Its key is good for nothing else, and it only gets work of its own institution.

What is to be done is only kept in memory and only as long as somebody waits for it, because it can hold a question that somebody typed.
Each worker process of the server has a list of its own: with several of them a computer needs a moment longer to find the work.
"""

from __future__ import annotations

import os
import uuid
from collections import deque
from threading import Condition
from time import monotonic
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from backend.core import iso_now
from backend.local_llm import LocalModel

KINDS = ("solve", "chat", "embed", "pictures")
GONE_AFTER = 90.0  # seconds without a word
MOST_WAITING = 20  # for one institution


class ComputerProblem(Exception):
    """No computer of the institution did it, and why."""


class _Job:
    def __init__(self, tenant_id: str, kind: str, content: Dict[str, Any], until: float) -> None:
        self.job_id, self.tenant_id, self.kind, self.content, self.until = uuid.uuid4().hex, tenant_id, kind, content, until
        self.taken_by, self.answer, self.problem = "", None, ""  # type: str, Optional[Dict[str, Any]], str
        self.over = False


class CampusComputers:
    def __init__(self) -> None:
        self._changed = Condition()
        self._waiting: Dict[str, Deque[_Job]] = {}
        self._taken: Dict[str, _Job] = {}
        self._computers: Dict[str, Dict[str, Dict[str, Any]]] = {}  # institution -> key -> computer
        self._keys: Dict[str, Tuple[str, str, str, float]] = {}  # hash of a key -> institution, id, name, until when
        # Whose computers may work for an institution: its own ones, then those of its organisation if it is a branch (backend/deps.py).
        self.helpers: Callable[[str], List[str]] = lambda tenant_id: [tenant_id]

    def clear(self) -> None:
        with self._changed:
            self._waiting, self._taken, self._computers, self._keys = {}, {}, {}, {}

    # ---- keys that were good a short while ago ----
    def remember_key(self, digest: str, tenant_id: str, key_id: str, name: str) -> None:
        with self._changed:
            self._keys[digest] = (tenant_id, key_id, name, monotonic() + (3600 if int(os.getenv("WEB_CONCURRENCY") or 1) < 2 else 60))  # another worker may end it

    def known_key(self, digest: str) -> Optional[Tuple[str, str, str]]:
        with self._changed:
            found = self._keys.get(digest)
            if found and found[3] < monotonic():
                del self._keys[digest]
                return None
            return found[:3] if found else None

    def is_known(self, key_id: str) -> bool:
        with self._changed:
            return any(k[1] == key_id for k in self._keys.values())

    # ---- for the computer ----
    def take(self, tenant_id: str, key_id: str, name: str, offers: Dict[str, str], wants: List[str]) -> Optional[Dict[str, Any]]:
        """Something to do, or None. That it asks at all also says that it is there and what it can do."""
        with self._changed:
            there = self._computers.setdefault(tenant_id, {}).setdefault(key_id, {"done": 0, "failed": 0, "last_job_at": None, "since": iso_now()})
            there.update(name=name, offers={k: str(v)[:80] for k, v in offers.items() if k in KINDS and v}, about=str(offers.get("about") or "")[:120], seen=monotonic(), seen_at=iso_now())
            waiting = self._waiting.get(tenant_id, deque())
            for job in [j for j in waiting if j.over or j.until <= monotonic()]:
                waiting.remove(job)
            job = next((j for j in waiting if j.kind in wants and j.kind in there["offers"]), None)
            if job is None:
                return None
            waiting.remove(job)
            job.taken_by = key_id
            self._taken[job.job_id] = job
            return {"job_id": job.job_id, "kind": job.kind, "content": job.content, "seconds": max(1.0, job.until - monotonic())}

    def finish(self, tenant_id: str, key_id: str, job_id: str, answer: Optional[Dict[str, Any]], problem: str) -> bool:
        """The answer. False: nobody waits for it any more, or it was given to another computer."""
        with self._changed:
            job = self._taken.get(job_id)
            if job is None or (job.tenant_id, job.taken_by) != (tenant_id, key_id):
                return False
            del self._taken[job_id]
            job.answer, job.problem, job.over = answer, problem[:300] or ("" if answer is not None else "it gave no answer"), True
            computer = self._computers.get(tenant_id, {}).get(key_id)
            if computer:
                computer["failed" if job.problem else "done"] += 1
                computer["last_job_at"] = iso_now()
            self._changed.notify_all()
            return True

    def forget(self, key_id: str) -> None:
        """Its key was ended."""
        with self._changed:
            for some in self._computers.values():
                some.pop(key_id, None)
            self._keys = {digest: k for digest, k in self._keys.items() if k[1] != key_id}

    # ---- for the server ----
    def _there(self, tenant_id: str, kind: str) -> List[Dict[str, Any]]:
        return [c for c in self._computers.get(tenant_id, {}).values() if monotonic() - c["seen"] < GONE_AFTER and kind in c["offers"]]

    def who_helps(self, tenant_id: str, kind: str) -> Optional[str]:
        """The institution whose computer does this kind of work for this one now."""
        helpers = self.helpers(tenant_id)
        with self._changed:
            return next((h for h in helpers if self._there(h, kind)), None)

    def there(self, tenant_id: str, kind: str) -> bool:
        return self.who_helps(tenant_id, kind) is not None

    def offered(self, tenant_id: str, kind: str) -> str:
        """The name of the model, or "" if no computer that is there now has one."""
        helpers = self.helpers(tenant_id)
        with self._changed:
            return next((c["offers"][kind] for h in helpers for c in self._there(h, kind)), "")

    def do(self, tenant_id: str, kind: str, content: Dict[str, Any], seconds: float) -> Dict[str, Any]:
        """Wait for a computer of this institution, or of its organisation, to do it."""
        tenant_id = self.who_helps(tenant_id, kind) or tenant_id
        with self._changed:
            if not self._there(tenant_id, kind):
                raise ComputerProblem("No computer of the institution is connected for this now")
            waiting = self._waiting.setdefault(tenant_id, deque())
            if len(waiting) >= MOST_WAITING:
                raise ComputerProblem("The computers of the institution have too much to do")
            job = _Job(tenant_id, kind, content, monotonic() + seconds)
            waiting.append(job)
            self._changed.wait_for(lambda: job.over, timeout=seconds)
            if not job.over:
                job.over = True
                self._taken.pop(job.job_id, None)
                raise ComputerProblem("The computer of the institution did not answer in time")
        if job.problem or job.answer is None:
            raise ComputerProblem(f"The computer of the institution could not do it: {job.problem}")
        return job.answer

    def connected(self, tenant_id: str) -> int:
        with self._changed:
            return sum(1 for c in self._computers.get(tenant_id, {}).values() if monotonic() - c["seen"] < GONE_AFTER)

    def status(self, tenant_id: str) -> List[Dict[str, Any]]:
        with self._changed:
            return sorted(({
                **{k: c[k] for k in ("name", "about", "offers", "done", "failed", "last_job_at", "since", "seen_at")}, "key_id": key_id, "connected": monotonic() - c["seen"] < GONE_AFTER}
                for key_id, c in self._computers.get(tenant_id, {}).items()), key=lambda c: (not c["connected"], c["name"]))


computers = CampusComputers()


class _Line:
    """In place of a network address: the same questions, answered by a computer in the campus."""

    def __init__(self, tenant_id: str, kind: str) -> None:
        self.tenant_id, self.kind = tenant_id, kind

    def invoke(self, body: Dict[str, Any], override_url: str = "", timeout_seconds: Optional[float] = None) -> Any:
        try:
            return computers.do(self.tenant_id, self.kind, body, timeout_seconds or 60.0), None
        except ComputerProblem as problem:
            return None, str(problem)

    @staticmethod
    def health_status() -> Dict[str, Any]:
        return {"circuit_state": "CLOSED"}


def campus_model(tenant_id: str, kind: str = "chat") -> Optional[LocalModel]:
    """The language model on a computer of this institution, asked like every other one. None if there is none now."""
    name = computers.offered(tenant_id, kind)
    if not name:
        return None
    model = LocalModel("campus", name, name if kind == "embed" else "", seconds=90, for_sums=kind == "chat")
    model._line = _Line(tenant_id, kind)  # type: ignore[assignment]
    return model
