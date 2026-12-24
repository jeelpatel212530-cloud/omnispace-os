"""
OmniSpace Distributed-Lock Background Scheduler (Step 3).

Runs periodic institutional maintenance jobs:
- `sla_watchdog` (60s): evaluates overdue work orders across tenants
- `ghost_room_eval` (300s): evaluates ghost rooms across tenants
- `daily_db_snapshot` (86400s): creates a verified DB snapshot and dry-run restore check

Multi-worker safety:
- Every job acquires a cross-worker lease via `persistence.try_acquire_scheduler_lease(...)`
  (Redis SET NX EX or PostgreSQL/SQLite lease table) so booting N Uvicorn/Gunicorn workers
  runs each job exactly once per interval.
- Disabled automatically during pytest/unittest or when `ENABLE_EMBEDDED_SCHEDULER=false`
  (allowing a dedicated single-replica `omnispace-scheduler` container in Docker Compose).
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from backend.logging_utils import get_json_logger, log_event


class BackgroundJobScheduler:
    def __init__(
        self,
        persistence: Any,
        *,
        sla_runner: Callable[[], Dict[str, Any]],
        ghost_runner: Callable[[], Dict[str, Any]],
        backup_runner: Callable[[], Dict[str, Any]],
        sla_interval_seconds: int = 60,
        ghost_interval_seconds: int = 300,
        backup_interval_seconds: int = 86400,
        enabled: bool = True,
        worker_id: Optional[str] = None,
    ) -> None:
        self.persistence = persistence
        self.enabled = bool(enabled)
        self.worker_id = worker_id or f"worker-{os.getpid()}-{secrets.token_hex(4)}"
        self.logger = get_json_logger("omnispace.scheduler")
        self._tasks: list[asyncio.Task[Any]] = []
        self._stop_event: Optional[asyncio.Event] = None

        self.jobs: Dict[str, Dict[str, Any]] = {
            "sla_watchdog": {
                "interval_seconds": max(5, int(sla_interval_seconds)),
                "runner": sla_runner,
                "last_run_at": None,
                "last_status": "idle",
                "run_count": 0,
            },
            "ghost_room_eval": {
                "interval_seconds": max(15, int(ghost_interval_seconds)),
                "runner": ghost_runner,
                "last_run_at": None,
                "last_status": "idle",
                "run_count": 0,
            },
            "daily_db_snapshot": {
                "interval_seconds": max(60, int(backup_interval_seconds)),
                "runner": backup_runner,
                "last_run_at": None,
                "last_status": "idle",
                "run_count": 0,
            },
        }

    def run_job_once(self, job_name: str, *, lease_ttl_seconds: Optional[int] = None) -> Dict[str, Any]:
        """
        Attempt to acquire the distributed lease for `job_name` and execute it once.
        Safe to invoke concurrently from multiple workers or threads.
        """
        meta = self.jobs[job_name]
        ttl = int(lease_ttl_seconds if lease_ttl_seconds is not None else max(5, meta["interval_seconds"] - 1))
        acquired = self.persistence.try_acquire_scheduler_lease(job_name, self.worker_id, ttl)
        if not acquired:
            log_event(
                self.logger,
                "scheduler_job_skipped_lease_held",
                job_name=job_name,
                worker_id=self.worker_id,
                worker_pid=os.getpid(),
                lease_acquired=False,
            )
            return {"job_name": job_name, "executed": False, "lease_acquired": False, "worker_id": self.worker_id}

        t0 = time.perf_counter()
        status = "ok"
        detail: Dict[str, Any] = {}
        try:
            detail = meta["runner"]() or {}
        except Exception as exc:
            status = f"error:{type(exc).__name__}"
            detail = {"error": str(exc)}
            log_event(
                self.logger,
                "scheduler_job_failed",
                level=logging.ERROR,
                job_name=job_name,
                worker_id=self.worker_id,
                worker_pid=os.getpid(),
                lease_acquired=True,
                status=status,
                error=str(exc),
            )
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        now_iso = datetime.now(timezone.utc).isoformat()
        meta["last_run_at"] = now_iso
        meta["last_status"] = status
        meta["run_count"] += 1
        if hasattr(self.persistence, "record_scheduler_run"):
            try:
                self.persistence.record_scheduler_run(job_name, status=status)
            except Exception as exc:
                log_event(
                    self.logger,
                    "scheduler_run_record_failed",
                    level=logging.WARNING,
                    job_name=job_name,
                    worker_id=self.worker_id,
                    error=str(exc),
                )

        log_event(
            self.logger,
            "scheduler_job_completed",
            job_name=job_name,
            worker_id=self.worker_id,
            worker_pid=os.getpid(),
            lease_acquired=True,
            status=status,
            duration_ms=duration_ms,
        )
        return {
            "job_name": job_name,
            "executed": True,
            "lease_acquired": True,
            "worker_id": self.worker_id,
            "status": status,
            "duration_ms": duration_ms,
            "last_run_at": now_iso,
            "detail": detail,
        }

    async def _loop(self, job_name: str) -> None:
        interval = self.jobs[job_name]["interval_seconds"]
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                await asyncio.to_thread(self.run_job_once, job_name)

    async def start(self) -> None:
        if not self.enabled or self._tasks:
            return
        self._stop_event = asyncio.Event()
        for job_name in self.jobs:
            self._tasks.append(asyncio.create_task(self._loop(job_name), name=f"omnispace-sched-{job_name}"))
        log_event(
            self.logger,
            "scheduler_started",
            worker_id=self.worker_id,
            worker_pid=os.getpid(),
            jobs=list(self.jobs.keys()),
        )

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._stop_event = None

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "worker_id": self.worker_id,
            "jobs": {
                name: {
                    "interval_seconds": meta["interval_seconds"],
                    "last_run_at": meta["last_run_at"],
                    "last_status": meta["last_status"],
                    "run_count": meta["run_count"],
                }
                for name, meta in self.jobs.items()
            },
        }
