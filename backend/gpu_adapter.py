"""
OmniSpace Environment-Agnostic GPU Inference Adapter (Step 3).

Decouples local CUDA OmniSpace-Spatial-7B inference from the FastAPI application plane:
- Strict request timeout (`timeout_seconds`)
- Bounded concurrency semaphore (`max_concurrency`)
- 3-state circuit breaker (CLOSED -> OPEN -> HALF_OPEN)
- Graceful degradation on CPU-only campus nodes or when the GPU container is offline/saturated,
  ensuring digital twin rendering, kiosks, and telemetry are never blocked.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple

from backend.logging_utils import get_json_logger, log_event


class SpatialGPUAdapter:
    def __init__(
        self,
        endpoint_url: str = "",
        model_name: str = "omnispace-spatial-7b",
        *,
        timeout_seconds: float = 12.0,
        max_concurrency: int = 4,
        failure_threshold: int = 3,
        recovery_seconds: float = 30.0,
        transport: Optional[Callable[[str, Dict[str, Any], float], Dict[str, Any]]] = None,
    ) -> None:
        self.endpoint_url = (endpoint_url or "").strip()
        self.model_name = (model_name or "omnispace-spatial-7b").strip()
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self.max_concurrency = max(1, int(max_concurrency))
        self.failure_threshold = max(1, int(failure_threshold))
        self.recovery_seconds = max(1.0, float(recovery_seconds))
        self._transport = transport
        self._sem = threading.BoundedSemaphore(self.max_concurrency)
        self._lock = threading.Lock()
        self._state = "CLOSED"  # CLOSED | OPEN | HALF_OPEN
        self._consecutive_failures = 0
        self._opened_at: float = 0.0
        self._last_error: Optional[str] = None
        self._last_latency_ms: Optional[float] = None
        self.logger = get_json_logger("omnispace.gpu_adapter")

    def configure(self, endpoint_url: Optional[str] = None, model_name: Optional[str] = None) -> None:
        with self._lock:
            if endpoint_url is not None:
                self.endpoint_url = endpoint_url.strip()
                self._state = "CLOSED"
                self._consecutive_failures = 0
                self._last_error = None
            if model_name is not None and model_name.strip():
                self.model_name = model_name.strip()

    def _current_circuit_state(self) -> str:
        with self._lock:
            if self._state == "OPEN" and (time.monotonic() - self._opened_at) >= self.recovery_seconds:
                self._state = "HALF_OPEN"
            return self._state

    def _record_success(self, latency_ms: float) -> None:
        with self._lock:
            self._state = "CLOSED"
            self._consecutive_failures = 0
            self._last_error = None
            self._last_latency_ms = round(latency_ms, 2)

    def _record_failure(self, err: str) -> None:
        with self._lock:
            self._consecutive_failures += 1
            self._last_error = err
            if self._consecutive_failures >= self.failure_threshold:
                self._state = "OPEN"
                self._opened_at = time.monotonic()
        log_event(
            self.logger,
            "gpu_inference_degraded",
            level=logging.WARNING,
            circuit_state=self._state,
            consecutive_failures=self._consecutive_failures,
            reason=err,
        )

    def _default_http_call(self, url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def invoke(
        self,
        payload: Dict[str, Any],
        *,
        override_url: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Execute a bounded, circuit-broken GPU inference request.
        Returns (response_dict, None) on success or (None, fallback_reason) on graceful degradation.
        """
        url = (override_url if override_url is not None else self.endpoint_url).strip()
        if not url:
            return None, "disabled_cpu_only"

        state = self._current_circuit_state()
        if state == "OPEN":
            return None, "gpu_circuit_open"

        acquired = self._sem.acquire(timeout=min(1.5, self.timeout_seconds))
        if not acquired:
            self._record_failure("gpu_concurrency_saturated")
            return None, "gpu_concurrency_saturated"

        t0 = time.perf_counter()
        try:
            call_fn = self._transport or self._default_http_call
            res = call_fn(url, payload, float(timeout_seconds or self.timeout_seconds))
            self._record_success((time.perf_counter() - t0) * 1000.0)
            return res, None
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            self._record_failure(reason)
            return None, reason
        finally:
            self._sem.release()

    def health_status(self) -> Dict[str, Any]:
        if not self.endpoint_url:
            return {
                "status": "disabled_cpu_only",
                "fatal": False,
                "configured": False,
                "model": self.model_name,
                "circuit_state": "CLOSED",
            }
        state = self._current_circuit_state()
        status = "healthy" if state == "CLOSED" and self._consecutive_failures == 0 else "degraded"
        return {
            "status": status,
            "fatal": False,
            "configured": True,
            "model": self.model_name,
            "circuit_state": state,
            "consecutive_failures": self._consecutive_failures,
            "max_concurrency": self.max_concurrency,
            "timeout_seconds": self.timeout_seconds,
            "last_latency_ms": self._last_latency_ms,
            "last_error": self._last_error,
        }
