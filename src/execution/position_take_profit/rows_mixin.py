from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.execution.market_close_executor import PositionCloseResult
from src.execution.position_take_profit.models import DUST_QTY as _DUST_QTY
from src.execution.position_take_profit.models import STALE_QUOTE_SECONDS as _STALE_QUOTE_SECONDS
from src.execution.position_take_profit.models import FixedTierConfig, TokenRuntime, TrailingTierConfig
from src.execution.wallet_position_provider import WalletPosition


class PositionTakeProfitRowsMixin:
    def _build_row(self: Any, position: WalletPosition) -> dict[str, Any]:
        token_id = str(position.token_id)
        state = self._position_state.get(token_id, {})
        last_action = str(state.get("last_action", "NONE"))
        last_error = str(state.get("last_error", ""))

        current_price: float | None = None
        for raw_price in (position.best_bid, position.mark_price):
            if raw_price is None:
                continue
            try:
                parsed_price = float(raw_price)
            except (TypeError, ValueError):
                continue
            if parsed_price > 0:
                current_price = parsed_price
                break

        current_usdc = current_price * position.net_qty if current_price is not None else None
        pnl_abs = None
        pnl_pct = None
        will_trigger = "NO"
        partial_close_qty: float | None = None

        with self._override_lock:
            override_threshold_pct = self._target_pct_overrides.get(token_id)
            if override_threshold_pct is None:
                effective_threshold_pct = float(self._target_pct)
                threshold_source = "global"
                has_override = False
            else:
                effective_threshold_pct = float(override_threshold_pct)
                threshold_source = "override"
                has_override = True

        runtime = self._token_runtime.get(token_id)
        if runtime is None and self._tiers_have_override() and position.net_qty > _DUST_QTY:
            runtime = TokenRuntime(token_id=token_id)
            self._token_runtime[token_id] = runtime

        if position.net_qty <= _DUST_QTY:
            will_trigger = "NO"
            last_action = "SKIPPED"
            last_error = "DUST"
            self._count_skip_reason(last_error)
            self._publish_log(
                f"Skip token={token_id}: DUST qty={position.net_qty}",
                level="warning",
            )
        elif position.cost_usdc <= 0:
            will_trigger = "NO"
            last_action = "SKIPPED"
            last_error = "COST_ZERO"
            self._count_skip_reason(last_error)
            self._publish_log(
                f"Skip token={token_id}: COST_ZERO cost={position.cost_usdc}",
                level="warning",
            )
        elif current_usdc is None:
            will_trigger = "NO"
            last_action = "SKIPPED"
            last_error = "QUOTE_MISSING"
            self._count_skip_reason(last_error)
            self._publish_log(
                f"Skip token={token_id}: QUOTE_MISSING",
                level="warning",
            )
        else:
            pnl_abs = current_usdc - position.cost_usdc
            pnl_pct = (current_usdc / position.cost_usdc - 1.0) * 100.0

            if runtime is not None:
                if runtime.original_qty == 0.0:
                    runtime.original_qty = float(position.net_qty)
                if runtime.original_cost_usdc == 0.0 and float(position.cost_usdc) > 0:
                    runtime.original_cost_usdc = float(position.cost_usdc)

            if self._tiers_have_override():
                partial_close_qty = self._get_close_qty(token_id, pnl_pct, position.net_qty)

            if partial_close_qty is not None and partial_close_qty > _DUST_QTY:
                sticky_non_retryable = (
                    runtime is not None
                    and runtime.state == "DONE"
                    and last_error == "NON_RETRYABLE_CLOSE_ERROR"
                )
                if sticky_non_retryable:
                    will_trigger = "NO"
                    last_action = "SKIPPED"
                    partial_close_qty = None
                elif self._allow_stale_quote_close or not self._is_row_stale(position):
                    will_trigger = "YES"
                    last_action = "TRIGGERED"
                    last_error = ""
                else:
                    will_trigger = "STALE"
                    last_action = "SKIPPED"
                    last_error = "STALE_QUOTE"
                    self._count_skip_reason(last_error)
                    partial_close_qty = None
            elif pnl_pct >= effective_threshold_pct and not self._tiers_have_override():
                sticky_non_retryable = (
                    runtime is not None
                    and runtime.state == "DONE"
                    and last_error == "NON_RETRYABLE_CLOSE_ERROR"
                )
                if sticky_non_retryable:
                    will_trigger = "NO"
                    last_action = "SKIPPED"
                elif self._allow_stale_quote_close or not self._is_row_stale(position):
                    will_trigger = "YES"
                    last_action = "TRIGGERED"
                    last_error = ""
                else:
                    will_trigger = "STALE"
                    last_action = "SKIPPED"
                    last_error = "STALE_QUOTE"
                    self._count_skip_reason(last_error)

        row: dict[str, Any] = {
            "token_id": token_id,
            "market": str(position.question or position.market_id or token_id),
            "market_id": position.market_id,
            "outcome": str(position.outcome or "-"),
            "qty": float(position.net_qty),
            "avg_entry": float(position.avg_entry_price),
            "cost_usdc": float(position.cost_usdc),
            "current_usdc": current_usdc,
            "quote_age_sec": position.quote_age_seconds,
            "pnl_abs_usdc": pnl_abs,
            "pnl_pct": pnl_pct,
            "threshold_pct": effective_threshold_pct,
            "base_threshold_pct": float(self._target_pct),
            "override_threshold_pct": override_threshold_pct,
            "threshold_source": threshold_source,
            "has_override": has_override,
            "will_trigger": will_trigger,
            "last_action": last_action,
            "last_error": last_error,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_stale": self._is_row_stale(position),
            "runtime_state": "IDLE",
            "retry_count": 0,
            "pending_age_sec": None,
            "partial_close_qty": partial_close_qty,
            "tier_index": runtime.tier_index if runtime is not None else 0,
            "total_tiers": len(self._parsed_tiers) if self._tiers_have_override() else 0,
            "original_qty": runtime.original_qty if runtime is not None else 0.0,
            "next_tier_at_pct": self._next_tier_at_pct(token_id),
        }
        self._position_state[token_id] = {
            "last_action": str(row["last_action"]),
            "last_error": str(row["last_error"]),
        }
        return row

    def _is_row_stale(self: Any, position: WalletPosition) -> bool:
        if bool(position.quote_is_stale):
            return True
        age = position.quote_age_seconds
        return age is not None and float(age) > _STALE_QUOTE_SECONDS

    def _apply_close_result(self: Any, row: dict[str, Any], result: PositionCloseResult) -> dict[str, Any]:
        token_id = str(row.get("token_id", ""))
        if result.success:
            row["last_action"] = "CLOSED"
            row["last_error"] = ""
            self._close_success_count += 1
        else:
            row["last_action"] = "FAILED"
            row["last_error"] = str(result.error or "close failed")
            self._close_failure_count += 1
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._position_state[token_id] = {
            "last_action": str(row["last_action"]),
            "last_error": str(row["last_error"]),
        }
        return row

    def _apply_runtime_overlay(self: Any, rows: list[dict[str, Any]]) -> None:
        now_utc = datetime.now(timezone.utc)
        for row in rows:
            token_id = str(row.get("token_id") or "").strip()
            runtime = self._token_runtime.get(token_id)
            if runtime is None:
                continue
            row["runtime_state"] = runtime.state
            row["retry_count"] = runtime.retry_count
            if runtime.t_detected is not None and runtime.state in {"TRIGGERED", "IN_FLIGHT", "RETRY_PENDING", "DEGRADED_ALERTED"}:
                row["pending_age_sec"] = max(0.0, (now_utc - runtime.t_detected).total_seconds())
            else:
                row["pending_age_sec"] = None
            row["tier_index"] = runtime.tier_index
            row["original_qty"] = runtime.original_qty

    def _next_tier_at_pct(self: Any, token_id: str) -> str | float | None:
        runtime = self._token_runtime.get(token_id)
        if runtime is None or not self._tiers_have_override():
            return None
        tiers = self._parsed_tiers
        if runtime.tier_index >= len(tiers):
            return None
        next_tier = tiers[runtime.tier_index]
        if isinstance(next_tier, FixedTierConfig):
            return next_tier.at_pct
        if isinstance(next_tier, TrailingTierConfig):
            return "trailing"
        return None
