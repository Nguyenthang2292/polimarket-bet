from __future__ import annotations

import importlib
import asyncio
import sys
import tempfile
import threading
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from src.btc_auto import PRESET_WEIGHTS


class _Ctx:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeDPG:
    mvTable_SizingFixedFit = 0
    mvTable_SizingStretchProp = 1

    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.configured: dict[str, dict[str, object]] = {}

    def set_value(self, tag: str, value: object) -> None:
        self.values[tag] = value

    def get_value(self, tag: str) -> object:
        return self.values.get(tag, "")

    def configure_item(self, tag: str, **kwargs: object) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def does_item_exist(self, _tag: str) -> bool:
        return True

    def add_text(self, text: str = "", tag: str | None = None, **_kwargs: object):
        if tag is not None:
            self.values[tag] = text
        return None

    def add_separator(self, **_kwargs: object) -> None:
        return None

    def add_spacer(self, **_kwargs: object) -> None:
        return None

    def add_checkbox(self, tag: str | None = None, default_value: bool = False, **_kwargs: object):
        if tag is not None:
            self.values[tag] = bool(default_value)
        return None

    def add_input_float(self, tag: str | None = None, default_value: float = 0.0, **_kwargs: object):
        if tag is not None:
            self.values[tag] = default_value
        return None

    def add_input_int(self, tag: str | None = None, default_value: int = 0, **_kwargs: object):
        if tag is not None:
            self.values[tag] = default_value
        return None

    def add_combo(self, items=None, default_value: str = "", tag: str | None = None, **_kwargs: object):
        if tag is not None:
            self.values[tag] = default_value or ((items or [""])[0] if items else "")
        return None

    def add_slider_int(self, tag: str | None = None, default_value: int = 0, **_kwargs: object):
        if tag is not None:
            self.values[tag] = default_value
        return None

    def add_progress_bar(self, tag: str | None = None, default_value: float = 0.0, **_kwargs: object):
        if tag is not None:
            self.values[tag] = default_value
        return None

    def add_button(self, **_kwargs: object):
        tag = _kwargs.get("tag")
        label = _kwargs.get("label", "")
        if isinstance(tag, str):
            self.values.setdefault(tag, label)
        return None

    def add_input_text(self, tag: str | None = None, default_value: str = "", **_kwargs: object):
        if tag is not None:
            self.values[tag] = default_value
        return None

    def add_table_column(self, **_kwargs: object):
        return None

    def add_child_window(self, tag: str | None = None, **_kwargs: object):
        if tag is not None:
            self.values.setdefault(tag, "")
        return None

    def bind_item_theme(self, *_args: object, **_kwargs: object) -> None:
        return None

    def delete_item(self, *_args: object, **_kwargs: object) -> None:
        return None

    def set_y_scroll(self, *_args: object, **_kwargs: object) -> None:
        return None

    def child_window(self, **_kwargs: object) -> _Ctx:
        return _Ctx()

    def group(self, **_kwargs: object) -> _Ctx:
        return _Ctx()

    def table(self, **_kwargs: object) -> _Ctx:
        return _Ctx()

    def table_row(self, **_kwargs: object) -> _Ctx:
        return _Ctx()


def _to_float(value: object) -> float:
    if isinstance(value, (int, float, str)):
        return float(value)
    raise AssertionError(f"Value {value!r} is not numeric-convertible")


def _install_dpg_stub() -> None:
    sys.modules["dearpygui"] = types.ModuleType("dearpygui")
    sys.modules["dearpygui.dearpygui"] = types.ModuleType("dearpygui.dearpygui")


class _FakeSessionManager:
    def __init__(self) -> None:
        self.state = SimpleNamespace(
            session_id="",
            status="IDLE",
            capital_initial=0.0,
            capital_current=0.0,
            pnl_pct=0.0,
            tp_target_pct=10.0,
            sl_floor_pct=15.0,
            tp_target_value=0.0,
            sl_floor_value=0.0,
            trades_won=0,
            trades_lost=0,
            active_position=None,
            unresolved_positions=[],
            unresolved_version=1,
            started_at=None,
            stopped_reason=None,
        )

    def get_state(self):
        return self.state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float, *, config_snapshot=None):
        _ = config_snapshot
        self.state.status = "RUNNING"
        self.state.capital_initial = capital
        self.state.capital_current = capital
        self.state.tp_target_pct = tp_pct
        self.state.sl_floor_pct = sl_pct
        self.state.tp_target_value = capital * (1.0 + (tp_pct / 100.0))
        self.state.sl_floor_value = capital * (1.0 - (sl_pct / 100.0))

    def stop_session(self, reason: str):
        self.state.status = "STOPPED"
        self.state.stopped_reason = reason

    def set_active_position(self, position):
        self.state.active_position = dict(position)

    def clear_active_position(self):
        self.state.active_position = None

    def append_unresolved_position(self, position, *, max_queue=100):
        order_id = str((position or {}).get("order_id") or "")
        if order_id:
            for existing in self.state.unresolved_positions:
                existing_order_id = str((existing or {}).get("order_id") or "")
                if existing_order_id == order_id:
                    return False
        self.state.unresolved_positions.append(dict(position))
        queue_limit = max(1, int(max_queue))
        if len(self.state.unresolved_positions) > queue_limit:
            self.state.unresolved_positions = self.state.unresolved_positions[-queue_limit:]
        return True

    def set_unresolved_positions(self, positions, *, version=None):
        self.state.unresolved_positions = [dict(item) for item in positions if isinstance(item, dict)]
        if version is not None:
            self.state.unresolved_version = int(version)

    def on_trade_result(self, pnl_usdc: float):
        self.state.capital_current += float(pnl_usdc)
        return None

    def update_runtime_thresholds(self, *, tp_pct: float, sl_pct: float) -> None:
        self.state.tp_target_pct = float(tp_pct)
        self.state.sl_floor_pct = float(sl_pct)
        capital = float(self.state.capital_initial or 0.0)
        self.state.tp_target_value = capital * (1.0 + (self.state.tp_target_pct / 100.0))
        self.state.sl_floor_value = capital * (1.0 - (self.state.sl_floor_pct / 100.0))


class _FakeSignalEngine:
    def __init__(self, *args, **kwargs):
        _ = (args, kwargs)

    def update_weights(self, _weights):
        return None

    def on_trade_result(self, *, won: bool, signal_direction: str):
        _ = (won, signal_direction)
        return None


class _FakeMarketFinder:
    async def find_active_market(self):
        return None


class _FakeExecutor:
    def __init__(self, *args, **kwargs):
        _ = args
        self.config = kwargs.get("config")
        self.update_calls = 0

    def update_config(self, config):
        self.config = config
        self.update_calls += 1

    async def cancel_all(self):
        return None


class _FakeVisionFilter:
    def __init__(self, *args, **kwargs):
        _ = (args, kwargs)
        self.result = SimpleNamespace(
            allow=True,
            reason_code="VISION_FILTER_APPROVED",
            reason_text="approved",
            as_skip_detail=lambda: {"code": "VISION_FILTER_APPROVED", "message": "approved"},
        )

    def update_config(self, config):
        self.config = config

    async def evaluate(self, **_kwargs):
        return self.result


class _FakeTPProxy:
    def __init__(self, config: dict[str, bool | float | int] | None = None) -> None:
        self._config = config or {
            "tp_pos_enabled": False,
            "tp_pos_target_pct": 120.0,
            "tp_pos_slippage_pct": 2.0,
            "tp_pos_scan_interval_sec": 5,
            "tp_pos_retry_max": 3,
            "tp_pos_retry_backoff_sec": 1.0,
        }

    def get_take_profit_positions_config(self) -> dict[str, bool | float | int]:
        return dict(self._config)


class _FakeTPService:
    def __init__(self) -> None:
        self.set_calls: list[tuple[str, float]] = []
        self.clear_calls: list[str] = []

    def set_target_pct_override(self, token_id: str, target_pct: float) -> None:
        self.set_calls.append((token_id, target_pct))

    def clear_target_pct_override(self, token_id: str) -> bool:
        self.clear_calls.append(token_id)
        return True


def _make_panel(*, proxy=None, tp_service=None, config: dict[str, Any] | None = None):
    _install_dpg_stub()
    module: Any = importlib.import_module("src.gui.panels.btc_auto")
    fake_dpg = FakeDPG()
    module.dpg = fake_dpg
    base_module: Any = importlib.import_module("src.gui.panels.base")
    base_module.dpg = fake_dpg

    module.BTCSessionManager = lambda *args, **kwargs: _FakeSessionManager()
    module.BTCSignalEngine = lambda *args, **kwargs: _FakeSignalEngine()
    module.BTCMarketFinder = lambda *args, **kwargs: _FakeMarketFinder()
    module.BTCExecutor = lambda *args, **kwargs: _FakeExecutor()
    module.VisionOrderFilter = lambda *args, **kwargs: _FakeVisionFilter()

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "control_config.yaml"
        cfg_path.write_text(yaml.safe_dump(config or {"btc_auto": {"enabled": False}}), encoding="utf-8")
        panel = module.BTCAutoPanel(
            module.AppEventBus(),
            control_config_path=cfg_path,
            proxy=proxy,
            tp_service=tp_service,
        )
    return module, panel, fake_dpg


def test_panel_build_smoke() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    assert fake_dpg.values["btc_auto_status"] == "IDLE"
    assert "btc_auto_btn_start" in fake_dpg.configured
    assert "btc_auto_btn_stop" in fake_dpg.configured


def test_panel_wires_market_signal_layer_into_candidate_selector() -> None:
    _, panel, _fake_dpg = _make_panel()

    assert panel._candidate_selector._market_signal_layer is not None


def test_panel_wires_strategy_modules_into_candidate_selector_when_enabled() -> None:
    _, panel, _fake_dpg = _make_panel(
        config={
            "btc_auto": {
                "enabled": False,
                "realtime_feed": {"enabled": True},
                "pair_accumulator": {"enabled": True},
                "smart_ape": {"enabled": True, "mode": "active"},
            }
        }
    )

    assert panel._candidate_selector._realtime_feed is not None
    assert panel._candidate_selector._pair_accumulator is not None
    assert panel._candidate_selector._smart_ape_strategy is not None


def test_start_stop_button_state() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    assert fake_dpg.configured["btc_auto_btn_start"]["enabled"] is True
    assert fake_dpg.configured["btc_auto_btn_stop"]["enabled"] is False

    panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)
    panel._refresh_start_stop_buttons()
    assert fake_dpg.configured["btc_auto_btn_start"]["enabled"] is False
    assert fake_dpg.configured["btc_auto_btn_stop"]["enabled"] is True

    panel._session_manager.stop_session("MANUAL")
    panel._refresh_start_stop_buttons()
    assert fake_dpg.configured["btc_auto_btn_start"]["enabled"] is True
    assert fake_dpg.configured["btc_auto_btn_stop"]["enabled"] is False


def test_profile_change_updates_weights() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()
    panel._on_profile_changed(None, "trend")

    for key, value in PRESET_WEIGHTS["trend"].items():
        assert fake_dpg.values[f"btc_auto_weight_{key}"] == int(round(float(value)))


def test_worker_start_stop_idempotent(monkeypatch) -> None:
    _, panel, _fake_dpg = _make_panel()
    panel.build()

    def _fake_loop():
        panel._stop_event.wait(timeout=0.1)

    monkeypatch.setattr(panel, "_run_loop", _fake_loop)
    panel._start_worker()
    first = panel._worker_thread
    assert first is not None
    panel._start_worker()
    assert panel._worker_thread is first

    panel._stop_worker()
    panel._stop_worker()
    assert panel._stop_event.is_set()


def test_log_updates_on_skip_entry_result() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_runtime_event({"type": "SKIP", "message": "neutral signal"})
    panel._on_runtime_event({"type": "ENTRY", "market_id": "m1"})
    panel._on_runtime_event({"type": "TRADE_RESULT", "pnl_usdc": 5.0})

    logs = str(fake_dpg.values["btc_auto_logs"])
    assert "skip: neutral signal" in logs
    assert "entry placed: m1" in logs
    assert "trade settled pnl=5.0" in logs


def test_ml_controls_render() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    assert "btc_auto_ml_enabled" in fake_dpg.values
    assert "btc_auto_ml_threshold" in fake_dpg.values
    assert "btc_auto_ml_w_xgb" in fake_dpg.values
    assert "btc_auto_ml_w_lstm" in fake_dpg.values
    assert "btc_auto_ml_w_bayes" in fake_dpg.values
    assert "btc_auto_vision_enabled" in fake_dpg.values
    assert "btc_auto_vision_threshold" in fake_dpg.values
    assert "btc_auto_vision_timeout_ms" in fake_dpg.values
    assert "btc_auto_signal_apply_btn" in fake_dpg.values
    assert "btc_auto_ml_filter_apply_btn" in fake_dpg.values
    assert "btc_auto_vision_apply_btn" in fake_dpg.values


def test_runtime_log_snapshot_renders_newest_first() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_runtime_event({"type": "SKIP", "message": "neutral signal"})
    panel._on_runtime_event({"type": "ENTRY", "market_id": "m1"})

    lines = str(fake_dpg.values["btc_auto_logs"]).splitlines()
    assert len(lines) >= 2
    assert "entry placed: m1" in lines[0]
    assert "skip: neutral signal" in lines[1]


def test_skip_log_includes_gemini_detail_when_available() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_runtime_event(
        {
            "type": "SKIP",
            "message": "gemini direction mismatched indicator",
            "symbol": "BTC/USDT",
            "skip_code": "GEMINI_DIRECTION_MISMATCH",
            "skip_detail": {
                "gemini_direction": "DOWN",
                "gemini_confidence": 0.8123,
                "message": "gemini direction mismatched indicator",
            },
        }
    )

    logs = str(fake_dpg.values["btc_auto_logs"])
    assert "gemini_direction=DOWN" in logs
    assert "gemini_confidence=0.812" in logs
    assert "reason=gemini direction mismatched indicator" in logs


def test_backtest_button_emits_progress() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_ml_backtest_progress({"progress": 0.5})
    assert _to_float(fake_dpg.values["btc_auto_ml_progress"]) == 0.5


def test_train_button_emits_complete() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_ml_train_complete({"metrics": {"ensemble_accuracy": 0.7}})
    assert fake_dpg.values["btc_auto_ml_status"] == "TRAINED"


def test_ml_runtime_display_updates_from_predict_event() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_ml_predict_event(
        {
            "probability": 0.73,
            "xgb_prob": 0.8,
            "lstm_prob": 0.7,
            "bayesian_prob": 0.6,
            "passes_gate": True,
        }
    )

    text = str(fake_dpg.values["btc_auto_ml_signal"])
    assert "P=0.730" in text
    assert "PASS=True" in text


def test_render_selected_symbol_candidate_count_fields() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    assert "btc_auto_selected_symbol" in fake_dpg.values
    assert "btc_auto_candidate_count" in fake_dpg.values
    assert "btc_auto_last_scanned_symbols" in fake_dpg.values


def test_runtime_event_updates_symbol_display() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_runtime_event(
        {
            "type": "SIGNAL",
            "symbol": "ETH/USDT",
            "direction": "UP",
            "score": 72,
            "candidate_count": 4,
            "breakdown": {},
        }
    )
    panel._last_scanned_symbols = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
    panel._sync_ui_from_state()

    assert "ETH/USDT" in str(fake_dpg.values["btc_auto_signal_direction"])
    assert fake_dpg.values["btc_auto_candidate_count"] == "Candidates: 4"
    assert "BTC/USDT" in str(fake_dpg.values["btc_auto_last_scanned_symbols"])


def test_signal_event_clears_stale_ratio_during_no_to_yes_transition() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_runtime_event(
        {
            "type": "RATIO",
            "symbol": "BTC/USDT",
            "entry_outcome": "NO",
            "entry_ratio_pct": 52.0,
            "yes_ratio_pct": 48.0,
        }
    )
    assert fake_dpg.values["btc_auto_signal_ratio"] == "Polymarket side ratio (NO): 52.00%"

    panel._on_runtime_event(
        {
            "type": "SIGNAL",
            "symbol": "ETH/USDT",
            "direction": "UP",
            "score": 72,
            "candidate_count": 3,
            "breakdown": {},
        }
    )
    assert fake_dpg.values["btc_auto_signal_ratio"] == "Polymarket side ratio: -"

    panel._on_runtime_event(
        {
            "type": "RATIO",
            "symbol": "ETH/USDT",
            "entry_outcome": "YES",
            "entry_ratio_pct": 61.5,
            "yes_ratio_pct": 61.5,
        }
    )
    assert fake_dpg.values["btc_auto_signal_ratio"] == "Polymarket side ratio (YES): 61.50%"


def test_signal_event_clears_stale_ratio_during_yes_to_no_transition() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_runtime_event(
        {
            "type": "RATIO",
            "symbol": "ETH/USDT",
            "entry_outcome": "YES",
            "entry_ratio_pct": 63.0,
            "yes_ratio_pct": 63.0,
        }
    )
    assert fake_dpg.values["btc_auto_signal_ratio"] == "Polymarket side ratio (YES): 63.00%"

    panel._on_runtime_event(
        {
            "type": "SIGNAL",
            "symbol": "BTC/USDT",
            "direction": "DOWN",
            "score": 31,
            "candidate_count": 3,
            "breakdown": {},
        }
    )
    assert fake_dpg.values["btc_auto_signal_ratio"] == "Polymarket side ratio: -"

    panel._on_runtime_event(
        {
            "type": "RATIO",
            "symbol": "BTC/USDT",
            "entry_outcome": "NO",
            "entry_ratio_pct": 56.0,
            "yes_ratio_pct": 44.0,
        }
    )
    assert fake_dpg.values["btc_auto_signal_ratio"] == "Polymarket side ratio (NO): 56.00%"

def test_fallback_symbol_label_is_rendered() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    assert "btc_auto_fallback_symbol" in fake_dpg.values


def test_idle_targets_fallback_to_ui_capital_tp_sl_values() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    state = panel._session_manager.get_state()
    state.status = "IDLE"
    state.capital_initial = 0.0
    state.tp_target_pct = 0.0
    state.sl_floor_pct = 0.0
    state.tp_target_value = 0.0
    state.sl_floor_value = 0.0

    fake_dpg.set_value("btc_auto_capital", 13.703)
    fake_dpg.set_value("btc_auto_tp_pct", 30.0)
    fake_dpg.set_value("btc_auto_sl_pct", 50.0)

    panel._sync_ui_from_state()

    assert fake_dpg.values["btc_auto_targets"] == "TP target: $17.81 | SL floor: $6.85"
    assert fake_dpg.values["btc_auto_targets_tp_value"] == "$17.81"
    assert fake_dpg.values["btc_auto_targets_sl_value"] == "$6.85"
    assert fake_dpg.configured["btc_auto_targets_tp_label"]["color"] == (123, 237, 159)
    assert fake_dpg.configured["btc_auto_targets_tp_value"]["color"] == (123, 237, 159)
    assert fake_dpg.configured["btc_auto_targets_sl_label"]["color"] == (255, 96, 96)
    assert fake_dpg.configured["btc_auto_targets_sl_value"]["color"] == (255, 96, 96)


def test_btca_tp_render_positions_supports_expand_detail_and_override_controls() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()
    panel._tp_positions = [
        {
            "_row_id": "token-1",
            "token_id": "token-1",
            "market": "BTC Up or Down - 15m",
            "outcome": "YES",
            "qty": "1.0000",
            "avg_entry": "0.4200",
            "cost": "42.00",
            "current": "44.00",
            "quote_age": "0.5",
            "countdown": "00:04:59",
            "pnl_abs": "2.00",
            "pnl_pct": "4.76%",
            "_pnl_abs_value": 2.0,
            "_pnl_pct_value": 4.76,
            "threshold": "10.00% OVERRIDE",
            "has_override": True,
            "override_input_default": 12.5,
            "will_trigger": "NO",
            "last_action": "-",
            "last_error": "-",
            "updated_at": "2026-04-12 00:00:00",
        }
    ]

    panel._tp_expanded_rows.add("token-1")
    panel._btca_tp_render_positions()

    assert fake_dpg.values["btca_tp_override_input_token-1"] == 12.5
    assert "btca_tp_override_set_btn_token-1" in fake_dpg.values
    assert "btca_tp_override_clear_btn_token-1" in fake_dpg.values


def test_btca_tp_override_actions_delegate_to_service() -> None:
    proxy = _FakeTPProxy()
    service = _FakeTPService()
    _, panel, fake_dpg = _make_panel(proxy=proxy, tp_service=service)
    panel.build()

    set_handler = getattr(panel, "_btca_tp_on_set_row_tp_override", None)
    clear_handler = getattr(panel, "_btca_tp_on_clear_row_tp_override", None)
    assert callable(set_handler)
    assert callable(clear_handler)

    fake_dpg.set_value("btca_tp_override_input_token-1", 17.5)
    set_handler(None, None, {"token_id": "token-1", "input_tag": "btca_tp_override_input_token-1"})
    clear_handler(None, None, {"token_id": "token-1", "input_tag": "btca_tp_override_input_token-1"})

    assert service.set_calls == [("token-1", 17.5)]
    assert service.clear_calls == ["token-1"]
    assert fake_dpg.values["btca_tp_override_input_token-1"] == 120.0


def test_data_updated_syncs_capital_from_effective_balance_when_session_not_running() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    fake_dpg.set_value("btc_auto_capital", 100.0)
    panel._on_data_updated(
        {
            "account_balance": {
                "account_balance": 321.5,
                "effective_balance": 456.75,
            }
        }
    )

    assert _to_float(fake_dpg.values["btc_auto_capital"]) == 456.75


def test_data_updated_does_not_sync_capital_while_session_running() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)
    fake_dpg.set_value("btc_auto_capital", 100.0)
    panel._on_data_updated(
        {
            "account_balance": {
                "account_balance": 321.5,
                "effective_balance": 456.75,
            }
        }
    )

    assert _to_float(fake_dpg.values["btc_auto_capital"]) == 100.0


def test_data_updated_falls_back_to_account_balance_when_effective_missing() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    fake_dpg.set_value("btc_auto_capital", 100.0)
    panel._on_data_updated(
        {
            "account_balance": {
                "account_balance": 222.25,
            }
        }
    )

    assert _to_float(fake_dpg.values["btc_auto_capital"]) == 222.25


def test_start_session_pushes_latest_ui_config_into_executor() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()
    panel._save_config = lambda _config: None

    fake_dpg.set_value("btc_auto_fixed_amount", 1.0)
    fake_dpg.set_value("btc_auto_sizing_mode", "fixed")
    fake_dpg.set_value("btc_auto_capital", 50.0)

    panel._on_start_session()

    executor = panel._executor
    assert hasattr(executor, "update_calls")
    assert int(executor.update_calls) >= 1
    assert float(executor.config.sizing.fixed_amount_usdc) == 1.0


def test_apply_session_config_updates_running_session_targets() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()
    panel._save_config = lambda _config: None

    panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)
    fake_dpg.set_value("btc_auto_tp_pct", 30.0)
    fake_dpg.set_value("btc_auto_sl_pct", 40.0)

    panel._on_apply_session_config()

    state = panel._session_manager.get_state()
    assert state.tp_target_pct == 30.0
    assert state.sl_floor_pct == 40.0
    assert state.tp_target_value == 130.0
    assert state.sl_floor_value == 60.0
    assert fake_dpg.values["btc_auto_targets"] == "TP target: $130.00 | SL floor: $60.00"
    assert fake_dpg.values["btc_auto_targets_tp_value"] == "$130.00"
    assert fake_dpg.values["btc_auto_targets_sl_value"] == "$60.00"


def test_tick_unlocks_expired_unresolved_position_after_grace_timeout() -> None:
    from src.btc_auto import BTCAutoConfig

    _, panel, _fake_dpg = _make_panel()
    panel._config = BTCAutoConfig.from_mapping({"unresolved": {"unlock_enabled": True, "grace_sec": 60, "max_queue": 100}})
    state = panel._session_manager.get_state()
    state.status = "RUNNING"
    closes_at = datetime.now(timezone.utc) - timedelta(seconds=120)
    state.active_position = {
        "market_id": "m-1",
        "outcome": "YES",
        "amount_usdc": 10.0,
        "entry_price": 0.4,
        "closes_at": closes_at.isoformat(),
        "order_id": "ord-1",
        "status": "MATCHED",
        "symbol": "BTC/USDT",
    }

    class _Executor:
        async def get_position_result(self, _position):
            return None

        async def cancel_all(self):
            return None

    panel._executor = _Executor()
    asyncio.run(panel._tick())

    assert state.active_position is None
    assert len(state.unresolved_positions) == 1
    assert str(state.unresolved_positions[0].get("order_id")) == "ord-1"


def test_tick_keeps_lock_when_unresolved_unlock_disabled() -> None:
    from src.btc_auto import BTCAutoConfig

    _, panel, _fake_dpg = _make_panel()
    panel._config = BTCAutoConfig.from_mapping({"unresolved": {"unlock_enabled": False, "grace_sec": 60, "max_queue": 100}})
    state = panel._session_manager.get_state()
    state.status = "RUNNING"
    closes_at = datetime.now(timezone.utc) - timedelta(seconds=120)
    state.active_position = {
        "market_id": "m-2",
        "outcome": "NO",
        "amount_usdc": 8.0,
        "entry_price": 0.6,
        "closes_at": closes_at.isoformat(),
        "order_id": "ord-2",
        "status": "MATCHED",
        "symbol": "BTC/USDT",
    }

    class _Executor:
        async def get_position_result(self, _position):
            return None

        async def cancel_all(self):
            return None

    panel._executor = _Executor()
    asyncio.run(panel._tick())

    assert state.active_position is not None
    assert state.unresolved_positions == []


def test_tick_reconciles_deferred_unresolved_only_once() -> None:
    _, panel, _fake_dpg = _make_panel()
    state = panel._session_manager.get_state()
    state.status = "RUNNING"
    state.capital_initial = 100.0
    state.capital_current = 100.0
    closes_at = datetime.now(timezone.utc) - timedelta(seconds=180)
    state.unresolved_positions = [
        {
            "order_id": "ord-3",
            "position": {
                "market_id": "m-3",
                "outcome": "YES",
                "amount_usdc": 12.0,
                "entry_price": 0.5,
                "closes_at": closes_at.isoformat(),
                "order_id": "ord-3",
                "status": "MATCHED",
                "symbol": "BTC/USDT",
            },
            "attempt_count": 0,
        }
    ]

    class _Executor:
        def __init__(self):
            self.result_calls = 0

        async def get_position_result(self, _position):
            self.result_calls += 1
            return 5.0

        async def cancel_all(self):
            return None

    class _Finder:
        last_cycle_stats = {"gamma_markets": 0, "reject_counts": {}}

        async def find_symbol_candidates(self):
            return []

    panel._executor = _Executor()
    panel._market_finder = _Finder()
    asyncio.run(panel._tick())
    asyncio.run(panel._tick())

    assert panel._executor.result_calls == 1
    assert state.unresolved_positions == []
    assert state.capital_current == 105.0


def test_tick_skips_when_vision_filter_rejects() -> None:
    _, panel, _fake_dpg = _make_panel()
    state = panel._session_manager.get_state()
    state.status = "RUNNING"
    panel._entry_locked_by_auto_ml = False
    emitted: list[dict[str, object]] = []
    panel._emit_runtime = lambda payload: emitted.append(dict(payload))

    market = SimpleNamespace(
        market_id="m-vision",
        yes_ratio_pct=60.0,
        closes_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        liquidity=100.0,
        ccxt_symbol="BTC/USDT",
    )
    signal = SimpleNamespace(direction="UP", score=71, breakdown={"ml_passes_gate": 1.0})
    panel._market_finder = SimpleNamespace(last_cycle_stats={"gamma_markets": 1, "parsed_markets": 1, "reject_counts": {}}, find_symbol_candidates=lambda: asyncio.sleep(0, result=[market]))
    panel._candidate_selector = SimpleNamespace(
        select_best_opportunity=lambda _markets: asyncio.sleep(0, result=SimpleNamespace(symbol="BTC/USDT", market=market, signal=signal)),
        last_engines={},
    )
    panel._signal_engine = _FakeSignalEngine()
    panel._executor = SimpleNamespace(place_order=lambda **_kwargs: asyncio.sleep(0, result=None))
    panel._vision_filter.result = SimpleNamespace(
        allow=False,
        reason_code="GEMINI_DIRECTION_MISMATCH",
        reason_text="gemini direction mismatched indicator",
        as_skip_detail=lambda: {"code": "GEMINI_DIRECTION_MISMATCH", "message": "gemini direction mismatched indicator"},
    )

    asyncio.run(panel._tick())

    assert any(item.get("skip_code") == "GEMINI_DIRECTION_MISMATCH" for item in emitted)


def test_tick_executes_strategy_opportunity_without_trade_fields() -> None:
    from src.btc_auto.candidate_selector import StrategyOpportunity
    from src.btc_auto.executor import Position
    from src.btc_auto.strategies.models import StrategyDecision

    _, panel, _fake_dpg = _make_panel()
    state = panel._session_manager.get_state()
    state.status = "RUNNING"
    state.capital_current = 100.0

    emitted: list[dict[str, object]] = []
    panel._emit_runtime = lambda payload: emitted.append(dict(payload))

    market = SimpleNamespace(
        market_id="m-strategy",
        yes_price=0.42,
        no_price=0.33,
        yes_ratio_pct=42.0,
        closes_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        liquidity=100.0,
        ccxt_symbol="BTC/USDT",
        asset_code="BTC",
    )
    decision = StrategyDecision(
        strategy="pair_accumulator",
        direction="NEUTRAL",
        outcome="NO",
        token_id="no-token",
        price=0.33,
        amount_usdc=7.0,
        score=80,
        confidence=0.2,
        priority=2,
        reason="pair state",
    )
    opportunity = StrategyOpportunity(market=market, decision=decision, fee_rate=0.02)

    class _Selector:
        last_ccxt_errors = 0
        last_symbol_signals: list[dict[str, object]] = []

        def __init__(self) -> None:
            self.record_calls = 0

        async def select_best_opportunity(self, _markets):
            return opportunity

        def record_strategy_fill(self, _opportunity, _position) -> None:
            self.record_calls += 1

    class _Executor:
        def __init__(self) -> None:
            self.calls = 0

        async def place_strategy_order(self, _opportunity, _state):
            self.calls += 1
            return Position(
                market_id="m-strategy",
                outcome="NO",
                amount_usdc=7.0,
                entry_price=0.33,
                closes_at=market.closes_at,
                order_id="strategy-order-1",
                status="PENDING",
            )

    selector = _Selector()
    executor = _Executor()
    panel._market_finder = SimpleNamespace(
        last_cycle_stats={"gamma_markets": 1, "parsed_markets": 1, "reject_counts": {}},
        find_symbol_candidates=lambda: asyncio.sleep(0, result=[market]),
    )
    panel._candidate_selector = selector
    panel._executor = executor

    asyncio.run(panel._tick())

    assert executor.calls == 1
    assert selector.record_calls == 1
    assert state.active_position is not None
    assert state.active_position["outcome"] == "NO"
    assert any(item.get("type") == "ENTRY" and item.get("strategy") == "pair_accumulator" for item in emitted)


def test_tick_uses_selected_outcome_ratio_for_down_signal_gate() -> None:
    _, panel, _fake_dpg = _make_panel()
    state = panel._session_manager.get_state()
    state.status = "RUNNING"
    panel._entry_locked_by_auto_ml = False
    panel._config.entry.poly_ratio_min = 51.0
    panel._config.entry.poly_ratio_max = 75.0

    emitted: list[dict[str, object]] = []
    panel._emit_runtime = lambda payload: emitted.append(dict(payload))

    market = SimpleNamespace(
        market_id="m-down",
        yes_price=0.48,
        no_price=0.52,
        yes_ratio_pct=48.0,
        closes_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        liquidity=100.0,
        ccxt_symbol="BTC/USDT",
    )
    signal = SimpleNamespace(direction="DOWN", score=74, breakdown={"ml_passes_gate": 1.0})

    class _Executor:
        def __init__(self) -> None:
            self.place_order_calls = 0

        async def place_order(self, **_kwargs):
            self.place_order_calls += 1
            return None

    executor = _Executor()
    panel._market_finder = SimpleNamespace(
        last_cycle_stats={"gamma_markets": 1, "parsed_markets": 1, "reject_counts": {}},
        find_symbol_candidates=lambda: asyncio.sleep(0, result=[market]),
    )
    panel._candidate_selector = SimpleNamespace(
        select_best_opportunity=lambda _markets: asyncio.sleep(0, result=SimpleNamespace(symbol="BTC/USDT", market=market, signal=signal)),
        last_engines={},
    )
    panel._signal_engine = _FakeSignalEngine()
    panel._executor = executor

    asyncio.run(panel._tick())

    assert executor.place_order_calls == 1
    assert any(
        item.get("type") == "RATIO"
        and item.get("entry_outcome") == "NO"
        and item.get("entry_ratio_pct") == 52.0
        and item.get("yes_ratio_pct") == 48.0
        for item in emitted
    )
    assert not any(
        item.get("type") == "SKIP" and "ratio gate rejected" in str(item.get("message") or "")
        for item in emitted
    )


def test_ratio_runtime_event_updates_ui_with_selected_outcome_ratio() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()
    panel._config.entry.poly_ratio_min = 51.0
    panel._config.entry.poly_ratio_max = 75.0

    panel._on_runtime_event(
        {
            "type": "RATIO",
            "symbol": "BTC/USDT",
            "entry_outcome": "NO",
            "entry_ratio_pct": 52.0,
            "yes_ratio_pct": 48.0,
        }
    )

    assert fake_dpg.values["btc_auto_signal_ratio"] == "Polymarket side ratio (NO): 52.00%"


def test_auto_ml_controls_are_rendered() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    assert "btc_auto_ml_auto_enabled" in fake_dpg.values
    assert "btc_auto_ml_auto_interval_hours" in fake_dpg.values
    assert "btc_auto_ml_auto_next_run" in fake_dpg.values
    assert "btc_auto_ml_auto_status" in fake_dpg.values
    assert "btc_auto_ml_auto_lock_state" in fake_dpg.values
    assert "btc_auto_ml_auto_last_run" in fake_dpg.values


def test_auto_ml_state_event_locks_manual_buttons() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_auto_ml_state_event(
        {
            "status": "RUNNING",
            "next_run_at": None,
            "entry_lock": True,
            "busy": True,
            "last_run_started_at": datetime.now(timezone.utc).isoformat(),
            "last_run_finished_at": None,
            "last_error": None,
            "interval_hours": 1,
            "enabled": True,
        }
    )

    assert fake_dpg.values["btc_auto_ml_auto_lock_state"] == "ON"
    assert fake_dpg.configured["btc_auto_ml_btn_backtest"]["enabled"] is False
    assert fake_dpg.configured["btc_auto_ml_btn_train"]["enabled"] is False


def test_auto_ml_failed_event_stops_session() -> None:
    _, panel, _fake_dpg = _make_panel()
    panel.build()
    panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)

    panel._on_auto_ml_failed_event(
        {
            "error_type": "RuntimeError",
            "error": "train failed",
            "phase": "train",
            "trace_tail": "RuntimeError: train failed",
            "stopped_session_reason": "AUTO_ML_FAILED",
        }
    )

    assert panel._session_manager.get_state().status == "STOPPED"
    assert panel._session_manager.get_state().stopped_reason == "AUTO_ML_FAILED"


