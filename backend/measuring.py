"""
Numbers about this server for a monitoring system, in the text format of Prometheus (GET /api/v1/ops/metrics).

Counted in the memory of one worker process since it started. With several workers a scrape reaches one of them, so every
line carries `worker`, and the sums are made in the monitoring system. Never in here: an institution, a person, an
address with an id in it (the pattern of the route is used), or anything that was asked or answered.
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from typing import Any, Dict, List, Tuple

from backend.core import parse_iso, utc_now

STEPS = (0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)  # seconds
_STARTED = time.time()

Labels = Tuple[Tuple[str, str], ...]


class _Durations:
    """How many took how long."""

    def __init__(self) -> None:
        self.counts: Dict[Labels, List[int]] = defaultdict(lambda: [0] * (len(STEPS) + 1))
        self.seconds: Dict[Labels, float] = defaultdict(float)

    def add(self, labels: Labels, seconds: float) -> None:
        self.counts[labels][next((n for n, step in enumerate(STEPS) if seconds <= step), len(STEPS))] += 1
        self.seconds[labels] += seconds


_lock = threading.Lock()
_requests, _models = _Durations(), _Durations()


def request_done(method: str, route: str, status: int, seconds: float) -> None:
    with _lock:
        _requests.add((("method", method), ("route", route), ("status", f"{status // 100}xx")), seconds)


def model_done(service: str, model: str, worked: bool, seconds: float) -> None:
    with _lock:
        _models.add((("service", service), ("model", model), ("worked", "yes" if worked else "no")), seconds)


def _line(name: str, labels: Labels, value: float) -> str:
    def clean(text: str) -> str:
        return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")

    inside = ",".join(f'{k}="{clean(v)}"' for k, v in (*labels, ("worker", str(os.getpid()))))
    return f"{name}{{{inside}}} {value:g}" if value != int(value) else f"{name}{{{inside}}} {int(value)}"


def _histogram(name: str, about: str, d: _Durations) -> List[str]:
    lines = [f"# HELP {name} {about}", f"# TYPE {name} histogram"]
    for labels, counts in sorted(d.counts.items()):
        total = 0
        for step, count in zip((*(f"{s:g}" for s in STEPS), "+Inf"), counts, strict=True):
            total += count
            lines.append(_line(f"{name}_bucket", (*labels, ("le", step)), total))
        lines += [_line(f"{name}_sum", labels, round(d.seconds[labels], 6)), _line(f"{name}_count", labels, total)]
    return lines


def _gauge(name: str, about: str, rows: List[Tuple[Labels, float]]) -> List[str]:
    return [f"# HELP {name} {about}", f"# TYPE {name} gauge", *(_line(name, labels, value) for labels, value in rows)] if rows else []


def as_text(database: Dict[str, Any], jobs: Dict[str, Dict[str, Any]], problems: int) -> str:
    with _lock:
        lines = [
            *_histogram("omnispace_request_seconds", "How long requests took", _requests),
            *_histogram("omnispace_model_seconds", "How long language models took to answer", _models),
        ]
    ran = [((("job", name),), (utc_now() - parse_iso(job["last_run_at"])).total_seconds()) for name, job in jobs.items() if job.get("last_run_at")]
    lines += _gauge("omnispace_up_seconds", "Since when this worker runs", [((), round(time.time() - _STARTED))])
    lines += _gauge("omnispace_database_ok", "1 if the database answers", [((), int(bool(database.get("db_ok"))))])
    lines += _gauge("omnispace_problems", "Things the operator should put right, see /health/ready", [((), problems)])
    lines += _gauge("omnispace_job_age_seconds", "How long ago a regular job last ran", [(labels, round(age)) for labels, age in ran])
    lines += _gauge("omnispace_job_ok", "1 if the last run of a job went well", [((("job", name),), int(not str(job.get("last_status")).startswith("error"))) for name, job in jobs.items()])
    return "\n".join(lines) + "\n"
