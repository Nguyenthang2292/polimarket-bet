from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import structlog

from src.execution.market_close_executor import PositionCloseResult
from src.execution.position_take_profit import utils as _tp_utils
from src.execution.position_take_profit.models import (
    METRIC_WINDOWS_SEC as _METRIC_WINDOWS_SEC,
    LatencySample as _LatencySample,
    TokenRuntime as _TokenRuntime,
)

logger = structlog.get_logger()


class PositionTakeProfitMetricsMixin:
    def _record_latency_sample(self: Any, runtime: _TokenRuntime, result: PositionCloseResult, now_utc: datetime) -> None:
        detected = runtime.t_detected
        if detected is None:
            return

        ack_dt = self._parse_iso_dt(result.t_submit_ack)
        first_fill_dt = self._parse_iso_dt(result.t_first_fill)
        full_fill_dt = self._parse_iso_dt(result.t_full_fill)

        ack_ms = (ack_dt - detected).total_seconds() * 1000.0 if ack_dt is not None else None
        first_fill_ms = (first_fill_dt - detected).total_seconds() * 1000.0 if first_fill_dt is not None else None
        full_fill_ms = (full_fill_dt - detected).total_seconds() * 1000.0 if full_fill_dt is not None else None

        cycle_key = runtime.idempotency_key or f"{runtime.token_id}:{runtime.cycle_id}"
        sample = self._latency_samples_by_cycle.get(cycle_key)
        if sample is None:
            sample = _LatencySample(
                recorded_at=detected,
                ack_ms=ack_ms,
                first_fill_ms=first_fill_ms,
                full_fill_ms=full_fill_ms,
                sla_b_hit=bool(ack_ms is not None and ack_ms <= 1000.0),
                # SLA C is completion SLA (detect -> full fill), not first partial fill.
                sla_c_hit=bool(full_fill_ms is not None and full_fill_ms <= 3000.0),
                stale_quote_used=bool(result.stale_quote_used),
            )
        else:
            if ack_ms is not None:
                sample.ack_ms = ack_ms if sample.ack_ms is None else min(sample.ack_ms, ack_ms)
            if first_fill_ms is not None:
                sample.first_fill_ms = (
                    first_fill_ms
                    if sample.first_fill_ms is None
                    else min(sample.first_fill_ms, first_fill_ms)
                )
            if full_fill_ms is not None:
                sample.full_fill_ms = (
                    full_fill_ms
                    if sample.full_fill_ms is None
                    else min(sample.full_fill_ms, full_fill_ms)
                )
            sample.stale_quote_used = sample.stale_quote_used or bool(result.stale_quote_used)

        sample.sla_b_hit = bool(sample.ack_ms is not None and sample.ack_ms <= 1000.0)
        sample.sla_c_hit = bool(sample.full_fill_ms is not None and sample.full_fill_ms <= 3000.0)
        self._latency_samples_by_cycle[cycle_key] = sample

        cutoff = now_utc - timedelta(seconds=max(_METRIC_WINDOWS_SEC))
        stale_cycle_keys = [
            key
            for key, value in self._latency_samples_by_cycle.items()
            if value.recorded_at < cutoff
        ]
        for stale_key in stale_cycle_keys:
            del self._latency_samples_by_cycle[stale_key]

    def _publish_metrics(self: Any, cycle_elapsed_ms: float) -> None:
        now_utc = datetime.now(timezone.utc)
        windows_payload: dict[str, Any] = {}
        for window_sec in _METRIC_WINDOWS_SEC:
            windows_payload[f"w{window_sec}s"] = self._compute_window_metrics(now_utc, window_sec)

        stale_ratio = float(self._stale_trigger_count) / float(self._trigger_count) if self._trigger_count > 0 else 0.0

        metrics_payload: dict[str, Any] = {
            "tp_scan_cycle_ms": round(cycle_elapsed_ms, 2),
            "tp_trigger_count": self._trigger_count,
            "tp_close_success_count": self._close_success_count,
            "tp_close_failure_count": self._close_failure_count,
            "tp_skip_reason_count": dict(self._skip_reason_count),
            "pending_count": self._pending_runtime_count(),
            "max_pending_age_sec": self._max_pending_age_seconds(now_utc),
            "degraded_alert_count": self._degraded_alert_count,
            "stale_quote_trigger_ratio": stale_ratio,
            "latency_windows": windows_payload,
        }
        # This metric is emitted each scan cycle; keep it at debug to avoid
        # flooding terminal output while still available when needed.
        logger.debug("tp_position.metrics", **metrics_payload)

        bus = self._event_bus
        if bus is not None:
            bus.publish("TP_REALTIME_METRICS", metrics_payload)

    def _compute_window_metrics(self: Any, now_utc: datetime, window_sec: int) -> dict[str, Any]:
        cutoff = now_utc - timedelta(seconds=window_sec)
        samples = [sample for sample in self._latency_samples_by_cycle.values() if sample.recorded_at >= cutoff]
        total = len(samples)
        ack_values = [float(sample.ack_ms) for sample in samples if sample.ack_ms is not None]
        first_fill_values = [float(sample.first_fill_ms) for sample in samples if sample.first_fill_ms is not None]
        full_fill_values = [float(sample.full_fill_ms) for sample in samples if sample.full_fill_ms is not None]

        sla_b_ratio = (sum(1 for sample in samples if sample.sla_b_hit) / total) if total > 0 else None
        sla_c_ratio = (sum(1 for sample in samples if sample.sla_c_hit) / total) if total > 0 else None

        return {
            "count": total,
            "detect_to_ack_ms": self._percentiles(ack_values),
            "detect_to_first_fill_ms": self._percentiles(first_fill_values),
            "detect_to_full_fill_ms": self._percentiles(full_fill_values),
            "sla_b_hit_ratio": sla_b_ratio,
            "sla_c_hit_ratio": sla_c_ratio,
        }

    @staticmethod
    def _percentiles(values: list[float]) -> dict[str, float | None]:
        return _tp_utils.percentiles(values)

    @staticmethod
    def _percentile(sorted_values: list[float], p: float) -> float:
        return _tp_utils.percentile(sorted_values, p)

    def _max_pending_age_seconds(self: Any, now_utc: datetime) -> float:
        ages: list[float] = []
        for runtime in self._token_runtime.values():
            if runtime.t_detected is None:
                continue
            if runtime.state not in {"TRIGGERED", "IN_FLIGHT", "RETRY_PENDING", "DEGRADED_ALERTED"}:
                continue
            ages.append(max(0.0, (now_utc - runtime.t_detected).total_seconds()))
        return max(ages) if ages else 0.0

    def _pending_runtime_count(self: Any) -> int:
        return sum(
            1
            for runtime in self._token_runtime.values()
            if runtime.state in {"TRIGGERED", "IN_FLIGHT", "RETRY_PENDING", "DEGRADED_ALERTED"}
        )
