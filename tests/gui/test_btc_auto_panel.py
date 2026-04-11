from __future__ import annotations

import importlib
import sys
import tempfile
import threading
import types
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import yaml


class _Ctx:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeDPG:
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
        return None

    def add_input_text(self, tag: str | None = None, default_value: str = "", **_kwargs: object):
        if tag is not None:
            self.values[tag] = default_value
        return None

    def child_window(self, **_kwargs: object) -> _Ctx:
        return _Ctx()

    def group(self, **_kwargs: object) -> _Ctx:
        return _Ctx()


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
            trades_won=0,
            trades_lost=0,
            active_position=None,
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

    def stop_session(self, reason: str):
        self.state.status = "STOPPED"
        self.state.stopped_reason = reason

    def set_active_position(self, position):
        self.state.active_position = dict(position)

    def clear_active_position(self):
        self.state.active_position = None

    def on_trade_result(self, pnl_usdc: float):
        self.state.capital_current += float(pnl_usdc)
        return None


class _FakeSignalEngine:
    def __init__(self, *args, **kwargs):
        _ = (args, kwargs)

    def update_weights(self, _weights):
        return None


class _FakeMarketFinder:
    async def find_active_market(self):
        return None


class _FakeExecutor:
    def __init__(self, *args, **kwargs):
        _ = (args, kwargs)

    async def cancel_all(self):
        return None


def _make_panel():
    _install_dpg_stub()
    module = importlib.import_module("src.gui.panels.btc_auto")
    fake_dpg = FakeDPG()
    module.dpg = fake_dpg
    base_module = importlib.import_module("src.gui.panels.base")
    base_module.dpg = fake_dpg

    module.BTCSessionManager = lambda *args, **kwargs: _FakeSessionManager()
    module.BTCSignalEngine = lambda *args, **kwargs: _FakeSignalEngine()
    module.BTCMarketFinder = lambda *args, **kwargs: _FakeMarketFinder()
    module.BTCExecutor = lambda *args, **kwargs: _FakeExecutor()

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "control_config.yaml"
        cfg_path.write_text(yaml.safe_dump({"btc_auto": {"enabled": False}}), encoding="utf-8")
        panel = module.BTCAutoPanel(module.AppEventBus(), control_config_path=cfg_path)
    return module, panel, fake_dpg


def test_panel_build_smoke() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    assert fake_dpg.values["btc_auto_status"] == "IDLE"
    assert "btc_auto_btn_start" in fake_dpg.configured
    assert "btc_auto_btn_stop" in fake_dpg.configured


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
    module, panel, fake_dpg = _make_panel()
    panel.build()
    panel._on_profile_changed(None, "trend")

    for key, value in module.PRESET_WEIGHTS["trend"].items():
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


def test_backtest_button_emits_progress() -> None:
    _, panel, fake_dpg = _make_panel()
    panel.build()

    panel._on_ml_backtest_progress({"progress": 0.5})
    assert float(fake_dpg.values["btc_auto_ml_progress"]) == 0.5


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
