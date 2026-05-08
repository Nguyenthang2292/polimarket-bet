from __future__ import annotations

import asyncio
import importlib
import threading
from datetime import timedelta
from typing import TYPE_CHECKING, Any, cast

from src.btc_auto import BTCAutoConfig
from src.btc_auto.candidate_selector import (
    ArbOpportunity,
    DCAOpportunity,
    Opportunity,
    StrategyOpportunity,
    TradeOpportunity,
)
from src.btc_auto.executor import Position
from src.gui.panels.btc_auto_parts.btc_auto_constants import (
    ML_PREDICT_EVENT as _ML_PREDICT_EVENT,
    ML_UPDATED_EVENT as _ML_UPDATED_EVENT,
    RUNTIME_EVENT as _RUNTIME_EVENT,
    safe_float as _safe_float,
    safe_int as _safe_int,
    try_int as _try_int,
    utc_now as _utc_now,
)


class _DPGProxy:
    def __getattr__(self, name: str) -> Any:
        panel_module = importlib.import_module("src.gui.panels.btc_auto")
        return getattr(getattr(panel_module, "dpg"), name)


dpg = _DPGProxy()


def _panel_module() -> Any:
    return importlib.import_module("src.gui.panels.btc_auto")


class BTCAutoRuntimeMixin:
    if TYPE_CHECKING:
        _config: BTCAutoConfig
        _executor: Any
        _ml_engine: Any
        _signal_engine: Any
        _market_finder: Any
        _candidate_selector: Any
        _vision_filter: Any
        _selected_symbol: str
        _last_scanned_symbols: list[str]
        _candidate_count: int
        _ml_live_trade_count: int
        _entry_locked_by_auto_ml: bool
        _worker_thread: threading.Thread | None
        _stop_event: Any
        _session_manager: Any
        _auto_ml_orchestrator: Any
        _bus: Any
        _latest_signal: dict[str, Any]
        _latest_ratio: float | None
        _latest_ratio_outcome: str | None

        def _collect_config_from_ui(self) -> BTCAutoConfig: ...
        def _build_ml_engine(self, config: BTCAutoConfig) -> Any: ...
        def _make_signal_engine(self, symbol: str) -> Any: ...
        def _build_candidate_selector(self) -> Any: ...
        def _build_vision_filter(self, config: BTCAutoConfig) -> Any: ...
        def _save_config(self, config: BTCAutoConfig) -> None: ...
        def _append_log(self, message: str, *, level: str | None = None) -> None: ...
        def _sync_ui_from_state(self) -> None: ...
        def _render_auto_ml_status(self) -> None: ...
        def _refresh_start_stop_buttons(self) -> None: ...
        @staticmethod
        def _parse_iso(value: Any) -> Any: ...

        @staticmethod
        def _position_from_state(payload: dict[str, Any]) -> Position: ...

        @staticmethod
        def _position_to_dict(position: Position, *, symbol: str | None = None) -> dict[str, Any]: ...

        @staticmethod
        def _payload_dict(payload: Any) -> dict[str, Any]: ...

    @staticmethod
    def _string_keyed_dict(value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        typed_value = cast(dict[object, Any], value)
        return {str(key): item for key, item in typed_value.items()}

    @staticmethod
    def _bounded_backoff_seconds(error_streak: int, poll_interval_sec: float) -> float:
        base = max(0.1, float(poll_interval_sec))
        streak = max(1, min(int(error_streak), 5))
        return min(base * float(2 ** (streak - 1)), base * 8.0)

    @staticmethod
    def _entry_outcome_for_direction(direction: Any) -> str:
        return "YES" if str(direction or "").strip().upper() == "UP" else "NO"

    @staticmethod
    def _market_yes_ratio_pct(market: Any) -> float:
        yes_ratio = _safe_float(getattr(market, "yes_ratio_pct", None), float("nan"))
        if yes_ratio == yes_ratio:
            return yes_ratio
        yes_price = _safe_float(getattr(market, "yes_price", None), float("nan"))
        if yes_price == yes_price:
            return yes_price * 100.0
        return float("nan")

    @classmethod
    def _market_ratio_pct_for_outcome(cls, market: Any, outcome: str) -> tuple[float, float]:
        yes_ratio = cls._market_yes_ratio_pct(market)
        if str(outcome).upper() == "NO":
            no_price = _safe_float(getattr(market, "no_price", None), float("nan"))
            if no_price == no_price:
                return no_price * 100.0, yes_ratio
            if yes_ratio == yes_ratio:
                return max(0.0, 100.0 - yes_ratio), yes_ratio
            return float("nan"), yes_ratio
        return yes_ratio, yes_ratio

    def _on_apply_session_config(self, *_args: Any) -> None:
        panel_module = _panel_module()
        was_running = self._session_manager.get_state().status == "RUNNING"

        self._config = self._collect_config_from_ui()
        if hasattr(self._executor, "update_config") and callable(getattr(self._executor, "update_config")):
            self._executor.update_config(self._config)

        self._ml_engine = self._build_ml_engine(self._config)
        current_symbol = str(self._selected_symbol or self._config.signal.symbol)
        self._signal_engine = self._make_signal_engine(current_symbol)
        self._market_finder = panel_module.BTCMarketFinder(config=self._config)
        self._candidate_selector = self._build_candidate_selector()

        update_vision_config = getattr(self._vision_filter, "update_config", None)
        if callable(update_vision_config):
            update_vision_config(self._config)
        else:
            self._vision_filter = self._build_vision_filter(self._config)

        if was_running:
            runtime_threshold_updater = getattr(self._session_manager, "update_runtime_thresholds", None)
            if callable(runtime_threshold_updater):
                runtime_threshold_updater(
                    tp_pct=float(self._config.session.tp_pct),
                    sl_pct=float(self._config.session.sl_pct),
                )
            self._append_log("applied session config (running)")
        else:
            self._append_log("applied session config")

        self._auto_ml_orchestrator.on_auto_settings_changed()
        self._save_config(self._config)
        self._sync_ui_from_state()
        self._render_auto_ml_status()
        self._refresh_start_stop_buttons()

    def _on_start_session(self, *_args: Any) -> None:
        panel_module = _panel_module()
        self._config = self._collect_config_from_ui()
        if hasattr(self._executor, "update_config") and callable(getattr(self._executor, "update_config")):
            self._executor.update_config(self._config)
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = self._make_signal_engine(self._config.signal.symbol)
        self._market_finder = panel_module.BTCMarketFinder(config=self._config)
        self._candidate_selector = self._build_candidate_selector()
        self._vision_filter = self._build_vision_filter(self._config)
        self._selected_symbol = str(self._config.signal.symbol)
        self._last_scanned_symbols = []
        self._candidate_count = 0
        self._ml_live_trade_count = 0
        capital = float(dpg.get_value("btc_auto_capital") or 0.0)
        self._session_manager.start_session(
            capital=capital,
            tp_pct=float(self._config.session.tp_pct),
            sl_pct=float(self._config.session.sl_pct),
            config_snapshot=self._config.as_dict(),
        )
        self._save_config(self._config)
        self._append_log("session started")
        self._auto_ml_orchestrator.on_session_started()
        self._start_worker()
        self._sync_ui_from_state()
        self._render_auto_ml_status()
        self._refresh_start_stop_buttons()

    def _on_stop_session(self, *_args: Any) -> None:
        # Avoid calling asyncio.run() on the GUI main thread.
        def _cancel_and_stop() -> None:
            try:
                asyncio.run(self._executor.cancel_all())
            except Exception:
                pass

        threading.Thread(target=_cancel_and_stop, daemon=True).start()
        self._session_manager.stop_session("MANUAL")
        self._auto_ml_orchestrator.on_session_stopped()
        self._stop_worker()
        self._append_log("session stopped manually")
        self._sync_ui_from_state()
        self._render_auto_ml_status()
        self._refresh_start_stop_buttons()

    def _start_worker(self) -> None:
        if self._worker_thread is not None and self._worker_thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="btc-auto-worker",
        )
        self._worker_thread.start()

    def _stop_worker(self) -> None:
        self._stop_event.set()
        thread = self._worker_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)

    def _run_loop(self) -> None:
        error_streak = 0
        poll_interval = float(self._config.signal.poll_interval_sec)
        while not self._stop_event.is_set():
            wait_timeout = poll_interval
            try:
                asyncio.run(self._tick())
                error_streak = 0
            except Exception as exc:
                error_streak += 1
                wait_timeout = self._bounded_backoff_seconds(error_streak, poll_interval)
                self._emit_runtime(
                    {
                        "type": "ERROR",
                        "message": f"tick failed: {exc}",
                        "error_streak": error_streak,
                        "backoff_sec": wait_timeout,
                    }
                )
            if self._stop_event.wait(timeout=wait_timeout):
                break

    async def _tick(self) -> None:
        state = self._session_manager.get_state()
        if state.status != "RUNNING":
            return

        await self._reconcile_unresolved_positions()
        state = self._session_manager.get_state()
        if state.status != "RUNNING":
            return

        now = _utc_now()
        self._auto_ml_orchestrator.heartbeat(now)
        self._entry_locked_by_auto_ml = bool(self._auto_ml_orchestrator.is_entry_locked())

        if state.active_position:
            closes_at = self._parse_iso(state.active_position.get("closes_at"))
            if closes_at and _utc_now() >= closes_at:
                position = self._position_from_state(state.active_position)
                pnl = await self._executor.get_position_result(position)
                if pnl is None:
                    grace_sec = max(0, int(self._config.unresolved.grace_sec))
                    should_unlock = bool(self._config.unresolved.unlock_enabled) and (
                        _utc_now() >= (closes_at + timedelta(seconds=grace_sec))
                    )
                    if should_unlock:
                        unresolved_record = self._build_unresolved_record(state.active_position)
                        self._session_manager.append_unresolved_position(
                            unresolved_record,
                            max_queue=int(self._config.unresolved.max_queue),
                        )
                        self._session_manager.clear_active_position()
                        self._emit_runtime(
                            {
                                "type": "UNRESOLVED_DEFERRED",
                                "order_id": unresolved_record.get("order_id"),
                                "message": f"position unresolved after grace {grace_sec}s, deferred",
                            }
                        )
                        return
                    self._emit_runtime({"type": "SKIP", "message": "position awaiting resolution"})
                    return
                reason = self._session_manager.on_trade_result(pnl)
                self._signal_engine.on_trade_result(won=float(pnl) >= 0.0, signal_direction=position.outcome)
                pnl_recorder = getattr(self._candidate_selector, "record_realized_pnl", None)
                if callable(pnl_recorder):
                    pnl_recorder(
                        market_id=str(state.active_position.get("market_id") or position.market_id),
                        condition_id=str(state.active_position.get("condition_id") or ""),
                        strategy=str(state.active_position.get("strategy") or ""),
                        pnl_usdc=float(pnl),
                    )
                self._ml_live_trade_count += 1
                self._bus.publish(
                    _ML_UPDATED_EVENT,
                    {
                        "trade_count": int(self._ml_live_trade_count),
                        "model": "online",
                    },
                )
                self._session_manager.clear_active_position()
                self._emit_runtime({"type": "TRADE_RESULT", "pnl_usdc": pnl, "stop_reason": reason})
                if reason:
                    await self._executor.cancel_all()
                    self._session_manager.stop_session(reason)
                    self._emit_runtime({"type": "STOPPED", "reason": reason})
            else:
                self._emit_runtime({"type": "SKIP", "message": "active position pending settlement"})
            return

        markets = await self._market_finder.find_symbol_candidates()
        self._candidate_count = len(markets)
        self._last_scanned_symbols = [str(m.ccxt_symbol or "") for m in markets if str(m.ccxt_symbol or "")]
        if not markets:
            stats = self._market_finder.last_cycle_stats
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": "no valid market",
                    "candidate_count": 0,
                    "gamma_markets": stats.get("gamma_markets", 0),
                    "reject_breakdown": stats.get("reject_counts", {}),
                }
            )
            return

        best: Opportunity | None = await self._candidate_selector.select_best_opportunity(markets)
        if best is None:
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": "no signal candidate",
                    "candidate_count": len(markets),
                    "ccxt_errors": int(self._candidate_selector.last_ccxt_errors),
                    "symbol_signals": list(self._candidate_selector.last_symbol_signals),
                }
            )
            return

        if isinstance(best, ArbOpportunity):
            positions = await self._executor.place_arb_order(best, state)
            filled_positions = [position for position in positions if position is not None]
            arb_recorder = getattr(self._candidate_selector, "record_arb_fills", None)
            if callable(arb_recorder):
                arb_recorder(best, filled_positions)
            if not filled_positions:
                self._emit_runtime(
                    {
                        "type": "SKIP",
                        "message": "arb entry skipped",
                        "candidate_count": len(markets),
                        "skip_code": "ARB_ORDER_FAILED",
                    }
                )
                return
            tracked_position = filled_positions[0]
            symbol_text = str(best.market.ccxt_symbol or best.market.asset_code or "")
            position_dict = self._position_to_dict(tracked_position, symbol=symbol_text or None)
            position_dict["strategy"] = "parallax_arb"
            position_dict["condition_id"] = str(getattr(best.market, "condition_id", "") or "")
            for extra_position in filled_positions[1:]:
                extra_payload = self._position_to_dict(extra_position, symbol=symbol_text or None)
                extra_payload["strategy"] = "parallax_arb"
                extra_payload["condition_id"] = str(getattr(best.market, "condition_id", "") or "")
                self._session_manager.append_unresolved_position(
                    self._build_unresolved_record(extra_payload),
                    max_queue=int(self._config.unresolved.max_queue),
                )
            self._session_manager.set_active_position(position_dict)
            self._emit_runtime(
                {
                    "type": "ENTRY",
                    "symbol": symbol_text,
                    "position": position_dict,
                    "market_id": best.market.market_id,
                    "entry_outcome": "ARB",
                    "entry_ratio_pct": best.combined_price * 100.0,
                    "yes_ratio_pct": best.market.yes_ratio_pct,
                    "strategy": "arb",
                    "filled_legs": len(filled_positions),
                    "expected_profit_usdc": float(best.expected_profit_usdc),
                }
            )
            return

        if isinstance(best, DCAOpportunity):
            position = await self._executor.place_dca_order(best, state)
            if position is None:
                self._emit_runtime(
                    {
                        "type": "SKIP",
                        "message": "dca entry skipped",
                        "candidate_count": len(markets),
                        "skip_code": "DCA_ORDER_SKIPPED",
                    }
                )
                return
            symbol_text = str(best.market.ccxt_symbol or best.market.asset_code or "")
            position_dict = self._position_to_dict(position, symbol=symbol_text or None)
            position_dict["strategy"] = "dca"
            position_dict["condition_id"] = str(getattr(best.market, "condition_id", "") or "")
            self._session_manager.set_active_position(position_dict)
            self._emit_runtime(
                {
                    "type": "ENTRY",
                    "symbol": symbol_text,
                    "position": position_dict,
                    "market_id": best.market.market_id,
                    "entry_outcome": best.side,
                    "entry_ratio_pct": best.current_price * 100.0,
                    "yes_ratio_pct": best.market.yes_ratio_pct,
                    "strategy": "dca",
                    "existing_entries": int(best.existing_entries),
                    "current_avg_cost": float(best.current_avg_cost),
                }
            )
            return

        if isinstance(best, StrategyOpportunity):
            position = await self._executor.place_strategy_order(best, state)
            if position is None:
                self._emit_runtime(
                    {
                        "type": "SKIP",
                        "message": "strategy entry skipped",
                        "candidate_count": len(markets),
                        "skip_code": "STRATEGY_ORDER_SKIPPED",
                        "strategy": str(best.decision.strategy),
                        "strategy_reason": str(best.decision.reason),
                    }
                )
                return

            recorder = getattr(self._candidate_selector, "record_strategy_fill", None)
            if callable(recorder):
                recorder(best, position)

            symbol_text = str(best.market.ccxt_symbol or best.market.asset_code or "")
            position_dict = self._position_to_dict(position, symbol=symbol_text or None)
            position_dict["strategy"] = str(best.decision.strategy)
            position_dict["condition_id"] = str(getattr(best.market, "condition_id", "") or "")
            self._session_manager.set_active_position(position_dict)
            self._emit_runtime(
                {
                    "type": "ENTRY",
                    "symbol": symbol_text,
                    "position": position_dict,
                    "market_id": best.market.market_id,
                    "entry_outcome": str(best.decision.outcome or ""),
                    "entry_ratio_pct": float(best.decision.price) * 100.0,
                    "yes_ratio_pct": best.market.yes_ratio_pct,
                    "strategy": str(best.decision.strategy),
                    "strategy_score": int(best.decision.score),
                    "strategy_confidence": float(best.decision.confidence),
                    "strategy_reason": str(best.decision.reason),
                }
            )
            return

        selected_symbol = str(best.symbol)
        self._selected_symbol = selected_symbol
        engine = self._candidate_selector.last_engines.get(selected_symbol)
        self._signal_engine = engine if engine is not None else self._make_signal_engine(selected_symbol)
        signal = best.signal
        market = best.market

        cycle_stats = self._market_finder.last_cycle_stats
        self._emit_runtime(
            {
                "type": "CYCLE_SUMMARY",
                "gamma_markets": int(cycle_stats.get("gamma_markets", 0) or 0),
                "parsed_markets": int(cycle_stats.get("parsed_markets", 0) or 0),
                "symbol_candidates": int(len(markets)),
                "best_symbol": selected_symbol,
                "best_score": int(signal.score),
            }
        )

        self._emit_runtime(
            {
                "type": "SIGNAL",
                "symbol": selected_symbol,
                "direction": signal.direction,
                "score": signal.score,
                "breakdown": signal.breakdown,
                "candidate_count": len(markets),
            }
        )

        entry_outcome = self._entry_outcome_for_direction(signal.direction)
        ratio, yes_ratio = self._market_ratio_pct_for_outcome(market, entry_outcome)
        self._emit_runtime(
            {
                "type": "RATIO",
                "symbol": selected_symbol,
                "entry_outcome": entry_outcome,
                "entry_ratio_pct": ratio if ratio == ratio else None,
                "yes_ratio_pct": yes_ratio if yes_ratio == yes_ratio else None,
            }
        )
        if ratio != ratio or ratio < float(self._config.entry.poly_ratio_min) or ratio > float(self._config.entry.poly_ratio_max):
            ratio_text = f"{entry_outcome} {ratio:.2f}%" if ratio == ratio else f"{entry_outcome} unavailable"
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": f"ratio gate rejected ({ratio_text})",
                    "symbol": selected_symbol,
                    "candidate_count": len(markets),
                }
            )
            return

        if self._entry_locked_by_auto_ml:
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": f"auto ml job running, entry locked [{selected_symbol}]",
                    "symbol": selected_symbol,
                    "candidate_count": len(markets),
                    "skip_code": "AUTO_ML_ENTRY_LOCK",
                }
            )
            return

        ml_passes_gate = True
        if bool(self._config.ml.enabled):
            ml_passes_gate = bool((signal.breakdown.get("ml_passes_gate") or 0.0) >= 1.0)

        vision_result = await self._vision_filter.evaluate(
            symbol=selected_symbol,
            indicator_direction=str(signal.direction),
            ml_passes_gate=ml_passes_gate,
        )
        if not bool(vision_result.allow):
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": str(vision_result.reason_text),
                    "symbol": selected_symbol,
                    "candidate_count": len(markets),
                    "skip_code": str(vision_result.reason_code),
                    "skip_detail": vision_result.as_skip_detail(),
                }
            )
            return

        entry_position: Position | None = await self._executor.place_order(
            market=market,
            signal=signal,
            sizing_mode=str(self._config.sizing.mode),
            session=state,
        )
        if entry_position is None:
            skip_info: dict[str, Any] = {}
            get_skip_info = getattr(self._executor, "get_last_skip_info", None)
            if callable(get_skip_info):
                raw_skip_info = get_skip_info()
                if isinstance(raw_skip_info, dict):
                    skip_info = self._string_keyed_dict(raw_skip_info)

            skip_message = str(skip_info.get("message") or "entry skipped")
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": skip_message,
                    "symbol": selected_symbol,
                    "candidate_count": len(markets),
                    "skip_code": str(skip_info.get("code") or ""),
                    "skip_detail": skip_info,
                }
            )
            return
        position_dict = self._position_to_dict(entry_position, symbol=selected_symbol)
        position_dict["strategy"] = "momentum"
        position_dict["condition_id"] = str(getattr(market, "condition_id", "") or "")
        self._session_manager.set_active_position(position_dict)
        self._emit_runtime(
            {
                "type": "ENTRY",
                "symbol": selected_symbol,
                "position": position_dict,
                "market_id": market.market_id,
                "entry_outcome": entry_outcome,
                "entry_ratio_pct": ratio if ratio == ratio else None,
                "yes_ratio_pct": yes_ratio if yes_ratio == yes_ratio else None,
            }
        )

    async def _reconcile_unresolved_positions(self) -> None:
        state = self._session_manager.get_state()
        raw_queue = list(getattr(state, "unresolved_positions", []) or [])
        if not raw_queue:
            return

        next_queue: list[dict[str, Any]] = []
        queue_changed = False
        for idx, record in enumerate(raw_queue):
            normalized = self._normalize_unresolved_record(record)
            if normalized is None:
                queue_changed = True
                continue

            position_payload = cast(dict[str, Any], normalized["position"])
            order_id = str(normalized.get("order_id") or position_payload.get("order_id") or "")
            position = self._position_from_state(position_payload)
            pnl = await self._executor.get_position_result(position)
            if pnl is None:
                normalized["attempt_count"] = int(normalized.get("attempt_count") or 0) + 1
                normalized["last_checked_at"] = _utc_now().isoformat()
                next_queue.append(normalized)
                continue

            queue_changed = True
            reason = self._session_manager.on_trade_result(pnl)
            self._signal_engine.on_trade_result(won=float(pnl) >= 0.0, signal_direction=position.outcome)
            pnl_recorder = getattr(self._candidate_selector, "record_realized_pnl", None)
            if callable(pnl_recorder):
                pnl_recorder(
                    market_id=str(position_payload.get("market_id") or position.market_id),
                    condition_id=str(position_payload.get("condition_id") or ""),
                    strategy=str(position_payload.get("strategy") or ""),
                    pnl_usdc=float(pnl),
                )
            self._ml_live_trade_count += 1
            self._bus.publish(
                _ML_UPDATED_EVENT,
                {
                    "trade_count": int(self._ml_live_trade_count),
                    "model": "online",
                },
            )
            self._emit_runtime(
                {
                    "type": "TRADE_RESULT",
                    "pnl_usdc": pnl,
                    "stop_reason": reason,
                    "order_id": order_id,
                    "deferred": True,
                }
            )
            if reason:
                await self._executor.cancel_all()
                self._session_manager.stop_session(reason)
                self._emit_runtime({"type": "STOPPED", "reason": reason})
                for tail in raw_queue[idx + 1 :]:
                    tail_normalized = self._normalize_unresolved_record(tail)
                    if tail_normalized is not None:
                        next_queue.append(tail_normalized)
                break

        if queue_changed or len(next_queue) != len(raw_queue):
            self._session_manager.set_unresolved_positions(next_queue, version=1)

    @staticmethod
    def _build_unresolved_record(position_payload: dict[str, Any]) -> dict[str, Any]:
        payload = dict(position_payload)
        return {
            "order_id": str(payload.get("order_id") or ""),
            "position": payload,
            "deferred_at": _utc_now().isoformat(),
            "last_checked_at": None,
            "attempt_count": 0,
        }

    @staticmethod
    def _normalize_unresolved_record(record: Any) -> dict[str, Any] | None:
        if not isinstance(record, dict):
            return None

        normalized = BTCAutoRuntimeMixin._string_keyed_dict(record)
        raw_position = normalized.get("position")
        if isinstance(raw_position, dict):
            position_payload = BTCAutoRuntimeMixin._string_keyed_dict(raw_position)
        else:
            position_payload = dict(normalized)

        order_id = str(normalized.get("order_id") or position_payload.get("order_id") or "")
        if not order_id:
            return None

        return {
            "order_id": order_id,
            "position": position_payload,
            "deferred_at": str(normalized.get("deferred_at") or _utc_now().isoformat()),
            "last_checked_at": normalized.get("last_checked_at"),
            "attempt_count": int(_try_int(normalized.get("attempt_count")) or 0),
        }

    def _emit_runtime(self, payload: dict[str, Any]) -> None:
        self._bus.publish(_RUNTIME_EVENT, payload)

    def _on_runtime_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        event_type = str(data.get("type") or "").upper()
        try:
            if event_type == "ERROR":
                self._append_log(str(data.get("message") or "runtime error"), level="error")
            elif event_type == "UNRESOLVED_DEFERRED":
                order_id = str(data.get("order_id") or "-")
                msg = str(data.get("message") or "position deferred for later reconciliation")
                self._append_log(f"deferred unresolved: {order_id} | {msg}", level="warning")
            elif event_type == "SKIP":
                self._handle_skip_runtime_event(data)
            elif event_type == "SIGNAL":
                self._latest_signal = {
                    "symbol": data.get("symbol"),
                    "direction": data.get("direction"),
                    "score": data.get("score"),
                    "breakdown": data.get("breakdown") or {},
                }
                # Prevent stale ratio/outcome from previous cycle while waiting
                # for the upcoming RATIO event.
                self._latest_ratio = None
                self._latest_ratio_outcome = None
                if data.get("symbol"):
                    self._selected_symbol = str(data.get("symbol"))
                if data.get("candidate_count") is not None:
                    try:
                        self._candidate_count = int(data.get("candidate_count") or 0)
                    except (TypeError, ValueError):
                        pass
                breakdown = self._string_keyed_dict(self._latest_signal.get("breakdown"))
                if "ml_probability" in breakdown:
                    self._bus.publish(
                        _ML_PREDICT_EVENT,
                        {
                            "probability": float(breakdown.get("ml_probability") or 0.0),
                            "xgb_prob": float(breakdown.get("ml_xgb_prob") or 0.0),
                            "lstm_prob": float(breakdown.get("ml_lstm_prob") or 0.0),
                            "bayesian_prob": float(breakdown.get("ml_bayesian_prob") or 0.0),
                            "passes_gate": bool((breakdown.get("ml_passes_gate") or 0.0) >= 1.0),
                            "is_cold_start": bool((breakdown.get("ml_is_cold_start") or 0.0) >= 1.0),
                        },
                    )
            elif event_type == "RATIO":
                ratio = _safe_float(data.get("entry_ratio_pct", data.get("yes_ratio_pct")), float("nan"))
                self._latest_ratio = ratio if ratio == ratio else None
                raw_outcome = str(data.get("entry_outcome") or "").strip().upper()
                self._latest_ratio_outcome = raw_outcome or None
            elif event_type == "ENTRY":
                symbol_text = f"{data.get('symbol')} -> " if data.get("symbol") else ""
                self._append_log(f"entry placed: {symbol_text}{data.get('market_id')}")
            elif event_type == "CYCLE_SUMMARY":
                gamma = _safe_int(data.get("gamma_markets"), 0)
                parsed = _safe_int(data.get("parsed_markets"), 0)
                symbols = _safe_int(data.get("symbol_candidates"), 0)
                best_symbol = str(data.get("best_symbol") or "-")
                best_score = _safe_int(data.get("best_score"), 0)
                self._append_log(
                    (
                        "cycle summary: "
                        f"gamma={gamma} parsed={parsed} symbols={symbols} "
                        f"best={best_symbol} score={best_score}"
                    )
                )
            elif event_type == "TRADE_RESULT":
                pnl = data.get("pnl_usdc")
                self._append_log(f"trade settled pnl={pnl}")
            elif event_type == "STOPPED":
                self._append_log(f"session auto-stopped: {data.get('reason')}", level="warning")
                self._stop_worker()
        except Exception as exc:
            self._append_log(f"runtime handler error[{event_type or 'UNKNOWN'}]: {exc}", level="error")
        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def _handle_skip_runtime_event(self, data: dict[str, Any]) -> None:
        extra = ""
        if data.get("symbol"):
            extra = f" [{data.get('symbol')}]"
        elif data.get("candidate_count") is not None:
            extra = f" [candidates={data.get('candidate_count')}]"
        msg = str(data.get("message") or "")
        gamma = data.get("gamma_markets")
        breakdown = data.get("reject_breakdown")
        ccxt_errors = data.get("ccxt_errors")
        if gamma is not None:
            msg += f" | gamma={gamma}"
        if breakdown and isinstance(breakdown, dict):
            typed_breakdown: dict[str, int] = {}
            normalized_breakdown = self._string_keyed_dict(breakdown)
            for raw_key, raw_value in normalized_breakdown.items():
                value_int = _try_int(raw_value)
                if value_int is None:
                    continue
                typed_breakdown[str(raw_key)] = value_int
            if typed_breakdown:
                sorted_items = sorted(typed_breakdown.items(), key=lambda item: item[1], reverse=True)
                parts = " ".join(f"{key}={value}" for key, value in sorted_items)
                msg += f" | {parts}"
        if ccxt_errors is not None:
            ccxt_error_count = _try_int(ccxt_errors)
            if ccxt_error_count is not None and ccxt_error_count > 0:
                msg += f" | ccxt_errors={ccxt_error_count}"

        skip_detail = data.get("skip_detail")
        if isinstance(skip_detail, dict):
            detail = self._string_keyed_dict(skip_detail)

            raw_gemini_direction = str(detail.get("gemini_direction") or "").strip()
            if raw_gemini_direction:
                msg += f" | gemini_direction={raw_gemini_direction.upper()}"

            gemini_confidence = _safe_float(detail.get("gemini_confidence"), float("nan"))
            if gemini_confidence == gemini_confidence:
                msg += f" | gemini_confidence={gemini_confidence:.3f}"

            reason_text = str(detail.get("reason") or detail.get("message") or "").strip()
            if reason_text:
                msg += f" | reason={reason_text}"

        symbol_signals = data.get("symbol_signals")
        if msg == "no signal candidate" and isinstance(symbol_signals, list):
            symbol_signal_rows = cast(list[Any], symbol_signals)
            best_signal: dict[str, Any] | None = None
            best_score = -10**9
            preview_parts: list[str] = []
            for row in symbol_signal_rows:
                if not isinstance(row, dict):
                    continue
                row_dict = cast(dict[str, Any], row)
                symbol = str(row_dict.get("symbol") or "-")
                err = row_dict.get("error")
                if err:
                    if len(preview_parts) < 4:
                        preview_parts.append(f"{symbol}:ERR")
                    continue
                direction = str(row_dict.get("direction") or "-")
                score_val = _try_int(row_dict.get("score"))
                if score_val is None:
                    continue
                if len(preview_parts) < 4:
                    preview_parts.append(f"{symbol}:{direction}/{score_val}")
                if score_val > best_score:
                    best_score = score_val
                    best_signal = row_dict

            if best_signal is not None:
                signal_symbol = str(best_signal.get("symbol") or "-")
                signal_direction = str(best_signal.get("direction") or "-")
                signal_score = _safe_int(best_signal.get("score"), 0)
                signal_breakdown = self._string_keyed_dict(best_signal.get("breakdown"))
                self._latest_signal = {
                    "symbol": signal_symbol,
                    "direction": signal_direction,
                    "score": signal_score,
                    "breakdown": signal_breakdown,
                }
                self._selected_symbol = signal_symbol

                if "ml_probability" in signal_breakdown:
                    self._bus.publish(
                        _ML_PREDICT_EVENT,
                        {
                            "probability": float(signal_breakdown.get("ml_probability") or 0.0),
                            "xgb_prob": float(signal_breakdown.get("ml_xgb_prob") or 0.0),
                            "lstm_prob": float(signal_breakdown.get("ml_lstm_prob") or 0.0),
                            "bayesian_prob": float(signal_breakdown.get("ml_bayesian_prob") or 0.0),
                            "passes_gate": bool((signal_breakdown.get("ml_passes_gate") or 0.0) >= 1.0),
                            "is_cold_start": bool((signal_breakdown.get("ml_is_cold_start") or 0.0) >= 1.0),
                        },
                    )

                msg += f" | top={signal_symbol}:{signal_direction}/{signal_score}"

            if preview_parts:
                msg += " | scan=" + ", ".join(preview_parts)
        self._append_log(f"skip{extra}: {msg}")

