from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.execution.market_close_executor import PositionCloseResult
from src.execution.position_take_profit.models import (
    FixedTierConfig,
    TierConfig,
    TokenRuntime as _TokenRuntime,
    TrailingTierConfig,
)
from src.execution.wallet_position_provider import WalletPosition


class PositionTakeProfitEventsMixin:
    def _publish_close_result(
        self: Any,
        position: WalletPosition,
        result: PositionCloseResult,
        runtime: _TokenRuntime,
    ) -> None:
        bus = self._event_bus
        if bus is None:
            return

        total_tiers = len(self._parsed_tiers) if self._tiers_have_override() else 0
        fill_size = self._as_float(result.fill_size)
        remaining_qty = max(position.net_qty - fill_size, 0.0)

        cost_usdc: float | None = None
        avg_entry_price = self._as_float(position.avg_entry_price)
        if fill_size > 0 and avg_entry_price > 0:
            cost_usdc = fill_size * avg_entry_price
        elif runtime.original_qty > 0 and fill_size > 0 and runtime.original_cost_usdc > 0:
            # Use original cost (not position.cost_usdc which shrinks after partial closes)
            cost_usdc = (fill_size / runtime.original_qty) * runtime.original_cost_usdc

        partial_close_pct: float | None = None
        if runtime.original_qty > 0 and fill_size > 0:
            partial_close_pct = (fill_size / runtime.original_qty) * 100.0

        next_tier_at_pct: str | float | None = None
        tiers: list[TierConfig] = getattr(self, "_parsed_tiers", [])
        if self._tiers_have_override() and runtime.tier_index + 1 < len(tiers):
            next_cfg = tiers[runtime.tier_index + 1]
            if isinstance(next_cfg, FixedTierConfig):
                next_tier_at_pct = next_cfg.at_pct
            elif isinstance(next_cfg, TrailingTierConfig):
                next_tier_at_pct = "trailing"

        bus.publish(
            "TP_POSITION_CLOSE_RESULT",
            {
                "token_id": position.token_id,
                "market": position.question or position.market_id or position.token_id,
                "market_id": position.market_id,
                "outcome": position.outcome,
                "success": result.success,
                "retry_count": runtime.retry_count,
                "order_id": result.order_id,
                "status": result.status,
                "fill_price": result.fill_price,
                "fill_size": result.fill_size,
                "error": result.error,
                "action": "CLOSE",
                "cycle_id": runtime.cycle_id,
                "idempotency_key": result.idempotency_key,
                "state": runtime.state,
                "t_detected": runtime.t_detected.isoformat() if runtime.t_detected is not None else None,
                "t_submit_ack": result.t_submit_ack,
                "t_first_fill": result.t_first_fill,
                "t_full_fill": result.t_full_fill,
                "stale_quote_used": bool(result.stale_quote_used),
                "pending_age_sec": self._max_pending_age_seconds(datetime.now(timezone.utc)),
                "tier_index": runtime.tier_index,
                "total_tiers": total_tiers,
                "partial_close_pct": partial_close_pct,
                "remaining_qty": remaining_qty,
                "next_tier_at_pct": next_tier_at_pct,
                "cost_usdc": cost_usdc,
            },
        )

    @staticmethod
    def _as_float(value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def _publish_triggered(self: Any, position: WalletPosition, row: dict[str, Any], runtime: _TokenRuntime) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "TP_POSITION_TRIGGERED",
            {
                "token_id": position.token_id,
                "market": position.question or position.market_id or position.token_id,
                "market_id": position.market_id,
                "outcome": position.outcome,
                "pnl_pct": row.get("pnl_pct"),
                "threshold_pct": row.get("threshold_pct"),
                "threshold_source": row.get("threshold_source"),
                "base_threshold_pct": row.get("base_threshold_pct"),
                "current_usdc": row.get("current_usdc"),
                "cost_usdc": row.get("cost_usdc"),
                "cycle_id": runtime.cycle_id,
                "idempotency_key": runtime.idempotency_key,
                "stale_quote_used": runtime.stale_quote_used,
                "t_detected": runtime.t_detected.isoformat() if runtime.t_detected is not None else None,
            },
        )

    def _publish_positions(self: Any, rows: list[dict[str, Any]]) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish("TP_POSITIONS_UPDATED", {"positions": rows})

    def _publish_engine_status(self: Any, state: str, *, reason: str, extra: dict[str, Any] | None = None) -> None:
        bus = self._event_bus
        if bus is None:
            return
        payload: dict[str, Any] = {
            "state": str(state).upper(),
            "reason": str(reason),
            "running": state.upper() == "RUNNING",
            "scan_enabled": bool(self._scan_enabled),
            "pending_count": self._pending_runtime_count(),
            "max_pending_age_sec": self._max_pending_age_seconds(datetime.now(timezone.utc)),
            "degraded_alert_count": self._degraded_alert_count,
            "scheduler_round": self._scheduler_round,
        }
        if isinstance(extra, dict):
            payload.update(extra)
        bus.publish("TP_ENGINE_STATUS", payload)

    def _publish_degraded_alert(self: Any, token_id: str, runtime: _TokenRuntime, position: WalletPosition) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "TP_POSITION_DEGRADED",
            {
                "token_id": token_id,
                "market_id": position.market_id,
                "market": position.question or position.market_id or token_id,
                "state": runtime.state,
                "cycle_id": runtime.cycle_id,
                "idempotency_key": runtime.idempotency_key,
                "retry_count": runtime.retry_count,
                "first_failure_at": runtime.first_failure_at.isoformat() if runtime.first_failure_at is not None else None,
                "last_error": runtime.last_error,
                "alert_after_sec": self._degraded_alert_sec,
            },
        )

    def _publish_log(self: Any, message: str, *, level: str = "info") -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "LOG_LINE",
            {
                "scope": "take_profit_position",
                "source": "position_take_profit_service",
                "level": level,
                "message": message,
            },
        )
