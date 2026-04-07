from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import time
import threading
from typing import TYPE_CHECKING, Any

import structlog

from src.config import settings
from src.execution.market_close_executor import MarketCloseExecutor, PositionCloseResult
from src.execution.wallet_position_provider import WalletPosition, WalletPositionProvider
from src.gui.event_bus import AppEventBus

if TYPE_CHECKING:
    from src.execution.positions_api_provider import PositionsApiProvider

_DUST_QTY = 1e-4

logger = structlog.get_logger()

_STALE_QUOTE_SECONDS = 10.0


class PositionTakeProfitService:
    """Position-level TP scanner for live Polymarket wallet positions."""

    def __init__(
        self,
        *,
        wallet_provider: WalletPositionProvider | PositionsApiProvider | None,
        close_executor: MarketCloseExecutor | None,
        event_bus: AppEventBus | None,
        enabled: bool = False,
        target_pct: float = 10.0,
        slippage_pct: float = 2.0,
        scan_interval_sec: int = 5,
        retry_max: int = 3,
        retry_backoff_sec: float = 1.0,
    ) -> None:
        self._wallet_provider = wallet_provider
        self._close_executor = close_executor
        self._event_bus = event_bus

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._event_loop: asyncio.AbstractEventLoop | None = None

        self._scan_enabled = bool(enabled)
        self._target_pct = 10.0
        self._scan_interval_sec = 5
        self._retry_max = 3
        self._retry_backoff_sec = 1.0
        self._slippage_pct = 2.0

        self._tp_cancelling_tokens: set[str] = set()
        self._tp_cancelling_market_ids: set[str] = set()
        self._tp_cancelling_lock = threading.RLock()
        self._tp_cancelling_event = threading.Event()

        self._position_state: dict[str, dict[str, str]] = {}
        self._target_pct_overrides: dict[str, float] = {}
        self._override_lock = threading.RLock()
        self._trigger_count = 0
        self._close_success_count = 0
        self._close_failure_count = 0
        self._skip_reason_count: dict[str, int] = {}
        self.apply_config(
            enabled=enabled,
            target_pct=target_pct,
            slippage_pct=slippage_pct,
            scan_interval_sec=scan_interval_sec,
            retry_max=retry_max,
            retry_backoff_sec=retry_backoff_sec,
        )

    @property
    def tp_cancelling_event(self) -> threading.Event:
        return self._tp_cancelling_event

    def is_market_cancelling(self, market_id: str) -> bool:
        """Return True if a TP close is in progress for any token in this market."""
        if not market_id:
            return False
        with self._tp_cancelling_lock:
            return market_id in self._tp_cancelling_market_ids

    def start(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="tp-position-service")
        self._thread.start()
        self._publish_engine_status("RUNNING", reason="service thread started")

    def stop(self) -> None:
        self._scan_enabled = False
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        self._thread = None
        self._clear_cancelling_tokens()
        self._publish_engine_status("STOPPED", reason="service thread stopped")

    def shutdown(self) -> None:
        self.stop()

    def is_scan_enabled(self) -> bool:
        return bool(self._scan_enabled)

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)
        if enabled:
            self.start()
        else:
            self.stop()
        self._wake_event.set()

    def set_enabled(self, enabled: bool) -> None:
        self.set_scan_enabled(enabled)

    def set_target_pct_override(self, token_id: str, target_pct: float) -> None:
        token_key = str(token_id or "").strip()
        if not token_key:
            return
        normalized_target = self._normalize_float(
            target_pct,
            default=self._target_pct,
            minimum=0.1,
            maximum=1000.0,
        )
        with self._override_lock:
            self._target_pct_overrides[token_key] = float(normalized_target)
        self._wake_event.set()

    def clear_target_pct_override(self, token_id: str) -> bool:
        token_key = str(token_id or "").strip()
        if not token_key:
            return False
        removed = False
        with self._override_lock:
            if token_key in self._target_pct_overrides:
                del self._target_pct_overrides[token_key]
                removed = True
        self._wake_event.set()
        return removed

    def get_target_pct_override(self, token_id: str) -> float | None:
        token_key = str(token_id or "").strip()
        if not token_key:
            return None
        with self._override_lock:
            return self._target_pct_overrides.get(token_key)

    def prune_target_pct_overrides(self, active_token_ids: set[str]) -> None:
        with self._override_lock:
            stale_tokens = [
                token_id
                for token_id in self._target_pct_overrides
                if token_id not in active_token_ids
            ]
            for token_id in stale_tokens:
                del self._target_pct_overrides[token_id]

    def apply_config(
        self,
        payload: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        data = dict(payload) if isinstance(payload, dict) else {}
        data.update(kwargs)

        enabled_raw = data.get("enabled")
        if enabled_raw is not None:
            self._scan_enabled = bool(enabled_raw)

        self._target_pct = self._normalize_float(
            data.get("target_pct", self._target_pct),
            default=self._target_pct,
            minimum=0.1,
            maximum=1000.0,
        )
        self._slippage_pct = self._normalize_float(
            data.get("slippage_pct", self._slippage_pct),
            default=self._slippage_pct,
            minimum=0.0,
            maximum=100.0,
        )
        self._scan_interval_sec = self._normalize_int(
            data.get("scan_interval_sec", self._scan_interval_sec),
            default=self._scan_interval_sec,
            minimum=1,
            maximum=300,
        )
        self._retry_max = self._normalize_int(
            data.get("retry_max", self._retry_max),
            default=self._retry_max,
            minimum=1,
            maximum=20,
        )
        self._retry_backoff_sec = self._normalize_float(
            data.get("retry_backoff_sec", self._retry_backoff_sec),
            default=self._retry_backoff_sec,
            minimum=0.1,
            maximum=60.0,
        )

        executor = self._close_executor
        if executor is not None:
            executor.update_config(
                slippage_pct=self._slippage_pct,
                max_retries=self._retry_max,
                retry_backoff_sec=self._retry_backoff_sec,
            )
        self._wake_event.set()

    def _loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._event_loop = loop
        try:
            while not self._stop_event.is_set():
                try:
                    self._run_scan_cycle()
                except Exception as exc:
                    logger.warning("tp_position.cycle_failed", error=str(exc))
                    self._publish_engine_status("RUNNING", reason=f"cycle error: {exc}")
                    self._publish_log(f"TP cycle error: {exc}", level="warning")
                self._wake_event.wait(timeout=float(self._scan_interval_sec))
                self._wake_event.clear()
        finally:
            self._event_loop = None
            try:
                loop.close()
            except Exception:
                pass
            asyncio.set_event_loop(None)

    def _run_scan_cycle(self) -> None:
        cycle_started = time.perf_counter()
        if bool(settings.paper_mode):
            self._publish_engine_status("STOPPED", reason="paper mode enabled")
            self._publish_positions([])
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        if bool(settings.dry_run):
            self._publish_engine_status("RUNNING", reason="dry run mode")
            self._publish_log("DRY RUN - orders will not be sent", level="info")

        if not self._scan_enabled:
            self._publish_engine_status("STOPPED", reason="scan disabled")
            self._publish_positions([])
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        if self._wallet_provider is None:
            self._publish_engine_status("RUNNING", reason="wallet provider unavailable")
            self._publish_log("Wallet provider unavailable.", level="warning")
            self._publish_positions([])
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        self._publish_engine_status("RUNNING", reason="scanning")
        positions = self._wallet_provider.sync_positions()
        last_sync_error = getattr(self._wallet_provider, "last_sync_error", None)
        if last_sync_error:
            self._publish_log(
                f"Skip TP scan cycle: sync_positions failed ({last_sync_error})",
                level="warning",
            )
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        active_token_ids = {str(position.token_id or "").strip() for position in positions if str(position.token_id or "").strip()}
        self.prune_target_pct_overrides(active_token_ids)
        stale_position_state = [
            token_id
            for token_id in self._position_state
            if token_id not in active_token_ids
        ]
        for token_id in stale_position_state:
            del self._position_state[token_id]

        rows: list[dict[str, Any]] = []

        for position in positions:
            row = self._build_row(position)
            token_id = position.token_id

            if row["will_trigger"] != "YES":
                rows.append(row)
                continue

            row["last_action"] = "CLOSING"
            self._trigger_count += 1
            self._set_cancelling_token(token_id, True, position.market_id)
            self._publish_triggered(position, row)
            self._publish_log(
                f"Trigger close token={token_id} pnl={row['pnl_pct']} target={row['threshold_pct']:.2f}%",
                level="info",
            )
            result = self._execute_close(position)
            row = self._apply_close_result(row, result)
            self._publish_close_result(position, result)
            self._set_cancelling_token(token_id, False, position.market_id)
            rows.append(row)

        self._publish_positions(rows)
        self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)

    def _execute_close(self, position: WalletPosition) -> PositionCloseResult:
        executor = self._close_executor
        if executor is None:
            return PositionCloseResult(
                token_id=position.token_id,
                success=False,
                retry_count=0,
                error="close executor unavailable",
            )

        loop = self._event_loop
        try:
            if loop is not None:
                return loop.run_until_complete(executor.close_position(position))
            # Fallback when called outside the service thread (e.g. tests)
            return asyncio.run(executor.close_position(position))
        except Exception as exc:
            logger.warning("tp_position.execute_close_failed", token_id=position.token_id, error=str(exc))
            return PositionCloseResult(
                token_id=position.token_id,
                success=False,
                retry_count=self._retry_max,
                error=str(exc),
            )

    def _build_row(self, position: WalletPosition) -> dict[str, Any]:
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
        elif position.quote_is_stale or (position.quote_age_seconds is not None and position.quote_age_seconds > _STALE_QUOTE_SECONDS):
            will_trigger = "STALE"
            last_action = "SKIPPED"
            last_error = "STALE_QUOTE"
            self._count_skip_reason(last_error)
            self._publish_log(
                f"Skip token={token_id}: STALE_QUOTE age={position.quote_age_seconds}",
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
            if pnl_pct >= effective_threshold_pct:
                will_trigger = "YES"
                last_action = "TRIGGERED"
                last_error = ""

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
            "is_stale": bool(position.quote_is_stale),
        }
        self._position_state[token_id] = {
            "last_action": str(row["last_action"]),
            "last_error": str(row["last_error"]),
        }
        return row

    def _apply_close_result(self, row: dict[str, Any], result: PositionCloseResult) -> dict[str, Any]:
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

    def _publish_metrics(self, cycle_elapsed_ms: float) -> None:
        logger.info(
            "tp_position.metrics",
            tp_scan_cycle_ms=round(cycle_elapsed_ms, 2),
            tp_trigger_count=self._trigger_count,
            tp_close_success_count=self._close_success_count,
            tp_close_failure_count=self._close_failure_count,
            tp_skip_reason_count=dict(self._skip_reason_count),
        )

    def _publish_close_result(self, position: WalletPosition, result: PositionCloseResult) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "TP_POSITION_CLOSE_RESULT",
            {
                "token_id": position.token_id,
                "market": position.question or position.market_id or position.token_id,
                "market_id": position.market_id,
                "outcome": position.outcome,
                "success": result.success,
                "retry_count": result.retry_count,
                "order_id": result.order_id,
                "status": result.status,
                "fill_price": result.fill_price,
                "fill_size": result.fill_size,
                "error": result.error,
                "action": "CLOSE",
            },
        )

    def _publish_triggered(self, position: WalletPosition, row: dict[str, Any]) -> None:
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
            },
        )

    def _publish_positions(self, rows: list[dict[str, Any]]) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish("TP_POSITIONS_UPDATED", {"positions": rows})

    def _publish_engine_status(self, state: str, *, reason: str) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "TP_ENGINE_STATUS",
            {
                "state": str(state).upper(),
                "reason": str(reason),
                "running": state.upper() == "RUNNING",
                "scan_enabled": bool(self._scan_enabled),
            },
        )

    def _publish_log(self, message: str, *, level: str = "info") -> None:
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

    def _set_cancelling_token(self, token_id: str, value: bool, market_id: str | None = None) -> None:
        with self._tp_cancelling_lock:
            if value:
                self._tp_cancelling_tokens.add(token_id)
                if market_id:
                    self._tp_cancelling_market_ids.add(market_id)
            else:
                self._tp_cancelling_tokens.discard(token_id)
                if market_id:
                    self._tp_cancelling_market_ids.discard(market_id)
            if self._tp_cancelling_tokens:
                self._tp_cancelling_event.set()
            else:
                self._tp_cancelling_event.clear()

    def _clear_cancelling_tokens(self) -> None:
        with self._tp_cancelling_lock:
            self._tp_cancelling_tokens.clear()
            self._tp_cancelling_market_ids.clear()
            self._tp_cancelling_event.clear()

    def _count_skip_reason(self, reason: str) -> None:
        key = str(reason).strip().upper()
        if not key:
            return
        self._skip_reason_count[key] = self._skip_reason_count.get(key, 0) + 1

    @staticmethod
    def _normalize_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = int(default)
        return max(minimum, min(parsed, maximum))

    @staticmethod
    def _normalize_float(value: Any, *, default: float, minimum: float, maximum: float) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            parsed = float(default)
        return max(minimum, min(parsed, maximum))
