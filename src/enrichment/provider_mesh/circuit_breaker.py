from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import math
import time
from typing import Callable


class BreakerState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass(slots=True)
class _MetricPoint:
    ts: float
    latency_ms: float
    success: bool
    timeout: bool
    server_error: bool


class KeyCircuitBreaker:
    def __init__(
        self,
        *,
        timeout_threshold: int = 5,
        fail_rate_threshold: float = 0.35,
        min_requests: int = 8,
        window_seconds: int = 30,
        open_cooldown_seconds: int = 20,
        half_open_probe_requests: int = 2,
        time_source: Callable[[], float] | None = None,
    ) -> None:
        self._timeout_threshold = max(int(timeout_threshold), 1)
        self._fail_rate_threshold = max(0.0, min(float(fail_rate_threshold), 1.0))
        self._min_requests = max(int(min_requests), 1)
        self._window_seconds = max(int(window_seconds), 1)
        self._open_cooldown_seconds = max(int(open_cooldown_seconds), 1)
        self._half_open_probe_requests = max(int(half_open_probe_requests), 1)
        self._time_source = time_source or time.monotonic

        self.state = BreakerState.CLOSED
        self._opened_at: float | None = None
        self._consecutive_timeouts = 0
        self._half_open_total = 0
        self._half_open_failures = 0
        self._metrics: deque[_MetricPoint] = deque()

    def allows_request(self) -> bool:
        now = self._time_source()
        self._prune_old_metrics(now)

        if self.state == BreakerState.CLOSED:
            return True
        if self.state == BreakerState.OPEN:
            if self._opened_at is not None and now - self._opened_at >= self._open_cooldown_seconds:
                self.state = BreakerState.HALF_OPEN
                self._half_open_total = 0
                self._half_open_failures = 0
                return True
            return False

        if self._half_open_total >= self._half_open_probe_requests:
            return False
        return True

    def record_success(self, latency_ms: float) -> None:
        now = self._time_source()
        self._append_metric(
            _MetricPoint(
                ts=now,
                latency_ms=max(float(latency_ms), 0.0),
                success=True,
                timeout=False,
                server_error=False,
            ),
        )
        self._consecutive_timeouts = 0

        if self.state == BreakerState.HALF_OPEN:
            self._half_open_total += 1
            if self._half_open_total >= self._half_open_probe_requests and self._half_open_failures == 0:
                self._reset_closed()
            return

        if self.state != BreakerState.CLOSED:
            self._reset_closed()

    def record_failure(self, *, kind: str, latency_ms: float) -> None:
        timeout = kind == "timeout"
        server_error = kind == "server_error"
        now = self._time_source()

        self._append_metric(
            _MetricPoint(
                ts=now,
                latency_ms=max(float(latency_ms), 0.0),
                success=False,
                timeout=timeout,
                server_error=server_error,
            ),
        )

        if timeout:
            self._consecutive_timeouts += 1
        else:
            self._consecutive_timeouts = 0

        if self.state == BreakerState.HALF_OPEN:
            self._half_open_total += 1
            self._half_open_failures += 1
            self._trip_open(now)
            return

        self._evaluate_open_rules(now)

    def health_score(self) -> float:
        now = self._time_source()
        self._prune_old_metrics(now)
        if not self._metrics:
            base = 0.0
        else:
            total = len(self._metrics)
            timeout_rate = sum(1 for metric in self._metrics if metric.timeout) / total
            server_error_rate = sum(1 for metric in self._metrics if metric.server_error) / total
            latencies = sorted(metric.latency_ms for metric in self._metrics)
            p95 = self._percentile(latencies, 95)
            latency_norm = min(p95 / 5000.0, 1.0)
            base = (timeout_rate * 0.5) + (latency_norm * 0.3) + (server_error_rate * 0.2)

        if self.state == BreakerState.OPEN:
            return base + 1.0
        if self.state == BreakerState.HALF_OPEN:
            return base + 0.2
        return base

    def snapshot(self) -> dict[str, float | int | str]:
        now = self._time_source()
        self._prune_old_metrics(now)
        total = len(self._metrics)
        failures = sum(1 for metric in self._metrics if not metric.success)
        return {
            "state": self.state.value,
            "requests": total,
            "failures": failures,
            "fail_rate": (failures / total) if total else 0.0,
            "consecutive_timeouts": self._consecutive_timeouts,
            "health_score": self.health_score(),
        }

    def _evaluate_open_rules(self, now: float) -> None:
        if self._consecutive_timeouts >= self._timeout_threshold:
            self._trip_open(now)
            return

        self._prune_old_metrics(now)
        total = len(self._metrics)
        if total < self._min_requests:
            return
        failures = sum(1 for metric in self._metrics if not metric.success)
        fail_rate = failures / total
        if fail_rate > self._fail_rate_threshold:
            self._trip_open(now)

    def _trip_open(self, now: float) -> None:
        self.state = BreakerState.OPEN
        self._opened_at = now

    def _reset_closed(self) -> None:
        self.state = BreakerState.CLOSED
        self._opened_at = None
        self._half_open_total = 0
        self._half_open_failures = 0
        self._consecutive_timeouts = 0

    def _append_metric(self, point: _MetricPoint) -> None:
        self._metrics.append(point)
        self._prune_old_metrics(point.ts)

    def _prune_old_metrics(self, now: float) -> None:
        cutoff = now - self._window_seconds
        while self._metrics and self._metrics[0].ts < cutoff:
            self._metrics.popleft()

    @staticmethod
    def _percentile(values: list[float], pct: int) -> float:
        if not values:
            return 0.0
        if len(values) == 1:
            return values[0]
        rank = math.ceil((pct / 100) * len(values)) - 1
        index = min(max(rank, 0), len(values) - 1)
        return values[index]
