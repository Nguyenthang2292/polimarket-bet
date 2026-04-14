from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, cast

import yaml

from src.btc_auto import SignalResult
from src.btc_auto.candidate_selector import TradeOpportunity
from src.btc_auto.market_finder import Market
from src.gui.panels.btc_auto_parts.btc_auto_constants import RUNTIME_EVENT
from tests.gui import test_btc_auto_panel as _panel_test_module


_MakePanelFn = Callable[..., tuple[Any, Any, Any]]
make_panel = cast(_MakePanelFn, getattr(_panel_test_module, "_make_panel"))


def _to_float(value: object) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    return float(str(value))


def _load_cfg_yaml(cfg_path: Path) -> dict[str, Any]:
    raw: object = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        return cast(dict[str, Any], raw)
    return {}


def test_toggle_auto_persists_config() -> None:
    _module, panel, fake_dpg = make_panel()
    panel.build()

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "control_config.yaml"
        cfg_path.write_text(yaml.safe_dump({"btc_auto": {"enabled": False}}), encoding="utf-8")
        panel._control_config_path = cfg_path

        fake_dpg.set_value("btc_auto_ml_auto_enabled", True)
        panel._on_auto_ml_enabled_changed(None, None)

        payload = _load_cfg_yaml(cfg_path)
        assert bool(payload["btc_auto"]["ml"]["auto_pipeline"]["enabled"]) is True


def test_interval_change_persists_and_recomputes_next_run() -> None:
    _module, panel, fake_dpg = make_panel()
    panel.build()

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "control_config.yaml"
        cfg_path.write_text(yaml.safe_dump({"btc_auto": {"enabled": False}}), encoding="utf-8")
        panel._control_config_path = cfg_path

        panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)

        fake_dpg.set_value("btc_auto_ml_auto_enabled", True)
        panel._on_auto_ml_enabled_changed(None, None)

        fake_dpg.set_value("btc_auto_ml_auto_interval_hours", 1)
        panel._on_auto_ml_interval_changed(None, None)
        first_next = panel._auto_ml_orchestrator.snapshot().next_run_at
        assert first_next is not None

        fake_dpg.set_value("btc_auto_ml_auto_interval_hours", 2)
        panel._on_auto_ml_interval_changed(None, None)
        second_next = panel._auto_ml_orchestrator.snapshot().next_run_at
        assert second_next is not None
        assert second_next.hour % 2 == 0

        payload = _load_cfg_yaml(cfg_path)
        assert float(payload["btc_auto"]["ml"]["auto_pipeline"]["interval_hours"]) == 2.0


def test_fractional_interval_persists_and_updates_runtime_state() -> None:
    _module, panel, fake_dpg = make_panel()
    panel.build()

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "control_config.yaml"
        cfg_path.write_text(yaml.safe_dump({"btc_auto": {"enabled": False}}), encoding="utf-8")
        panel._control_config_path = cfg_path

        panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)

        fake_dpg.set_value("btc_auto_ml_auto_enabled", True)
        panel._on_auto_ml_enabled_changed(None, None)

        fake_dpg.set_value("btc_auto_ml_auto_interval_hours", 0.5)
        panel._on_auto_ml_interval_changed(None, None)

        snapshot = panel._auto_ml_orchestrator.snapshot()
        assert snapshot.interval_hours == 0.5
        assert snapshot.next_run_at is not None

        payload = _load_cfg_yaml(cfg_path)
        assert float(payload["btc_auto"]["ml"]["auto_pipeline"]["interval_hours"]) == 0.5


def test_interval_step_buttons_adjust_by_half_hour() -> None:
    _module, panel, fake_dpg = make_panel()
    panel.build()

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "control_config.yaml"
        cfg_path.write_text(yaml.safe_dump({"btc_auto": {"enabled": False}}), encoding="utf-8")
        panel._control_config_path = cfg_path

        panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)

        fake_dpg.set_value("btc_auto_ml_auto_enabled", True)
        panel._on_auto_ml_enabled_changed(None, None)
        fake_dpg.set_value("btc_auto_ml_auto_interval_hours", 1.0)

        panel._on_auto_ml_interval_decrement(None, None)
        assert _to_float(fake_dpg.get_value("btc_auto_ml_auto_interval_hours")) == 0.5

        panel._on_auto_ml_interval_increment(None, None)
        panel._on_auto_ml_interval_increment(None, None)
        assert _to_float(fake_dpg.get_value("btc_auto_ml_auto_interval_hours")) == 1.5

        payload = _load_cfg_yaml(cfg_path)
        assert float(payload["btc_auto"]["ml"]["auto_pipeline"]["interval_hours"]) == 1.5


class _LockedOrchestrator:
    def heartbeat(self, _now: datetime) -> None:
        return

    def is_entry_locked(self) -> bool:
        return True


class _SingleCandidateFinder:
    def __init__(self, market: Market) -> None:
        self._market = market
        self.last_cycle_stats: dict[str, Any] = {
            "gamma_markets": 1,
            "parsed_markets": 1,
            "symbol_candidates": 1,
            "reject_counts": {},
        }

    async def find_symbol_candidates(self) -> list[Market]:
        return [self._market]


class _SingleCandidateSelector:
    def __init__(self, opportunity: TradeOpportunity) -> None:
        self._opportunity = opportunity
        self.last_engines: dict[str, Any] = {}
        self.last_ccxt_errors = 0
        self.last_symbol_signals: list[dict[str, Any]] = []

    async def select_best_opportunity(self, _markets: list[Market]) -> TradeOpportunity | None:
        return self._opportunity


class _RecordingExecutor:
    def __init__(self) -> None:
        self.place_order_calls = 0

    async def place_order(self, **_kwargs: Any) -> None:
        self.place_order_calls += 1
        return None

    async def cancel_all(self) -> None:
        return None

    async def get_position_result(self, _position: Any) -> None:
        return None


def _capture_runtime_events(panel: Any) -> list[dict[str, Any]]:
    captured: list[dict[str, Any]] = []

    def _on_runtime(payload: Any) -> None:
        if isinstance(payload, dict):
            captured.append(cast(dict[str, Any], payload))

    panel._bus.subscribe(RUNTIME_EVENT, _on_runtime)
    return captured


class _NoCandidateFinder:
    def __init__(self) -> None:
        self.last_cycle_stats: dict[str, Any] = {
            "gamma_markets": 3,
            "parsed_markets": 2,
            "symbol_candidates": 0,
            "reject_counts": {"liquidity": 1},
        }

    async def find_symbol_candidates(self) -> list[Market]:
        return []


def test_runtime_payload_shape_no_market_skip() -> None:
    _module, panel, _fake_dpg = make_panel()
    panel.build()

    panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)
    panel._market_finder = _NoCandidateFinder()
    captured = _capture_runtime_events(panel)

    asyncio.run(panel._tick())
    panel._bus.drain()

    assert len(captured) == 1
    skip_payload = captured[0]
    assert skip_payload.get("type") == "SKIP"
    assert set(skip_payload.keys()) == {
        "type",
        "message",
        "candidate_count",
        "gamma_markets",
        "reject_breakdown",
    }


def test_entry_lock_blocks_place_order() -> None:
    _module, panel, fake_dpg = make_panel()
    panel.build()

    panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)

    market = Market(
        market_id="m-locked",
        question="BTC up/down",
        yes_price=0.55,
        no_price=0.45,
        yes_ratio_pct=55.0,
        liquidity=1000.0,
        closes_at=datetime.now(timezone.utc) + timedelta(minutes=20),
        yes_token="yes",
        no_token="no",
        asset_code="BTC",
        ccxt_symbol="BTC/USDT",
    )
    signal = SignalResult(
        direction="UP",
        score=80,
        breakdown={"rsi": 25.0},
        timestamp=datetime.now(timezone.utc),
    )
    opportunity = TradeOpportunity(symbol="BTC/USDT", market=market, signal=signal, score=80)

    panel._auto_ml_orchestrator = _LockedOrchestrator()
    panel._market_finder = _SingleCandidateFinder(market)
    panel._candidate_selector = _SingleCandidateSelector(opportunity)
    panel._executor = _RecordingExecutor()
    captured = _capture_runtime_events(panel)

    asyncio.run(panel._tick())
    panel._bus.drain()

    assert panel._executor.place_order_calls == 0
    assert "auto ml job running" in str(fake_dpg.values["btc_auto_logs"])
    assert [event.get("type") for event in captured] == [
        "CYCLE_SUMMARY",
        "SIGNAL",
        "RATIO",
        "SKIP",
    ]
    assert set(captured[0].keys()) == {
        "type",
        "gamma_markets",
        "parsed_markets",
        "symbol_candidates",
        "best_symbol",
        "best_score",
    }
    assert set(captured[1].keys()) == {
        "type",
        "symbol",
        "direction",
        "score",
        "breakdown",
        "candidate_count",
    }
    assert set(captured[2].keys()) == {
        "type",
        "symbol",
        "entry_outcome",
        "entry_ratio_pct",
        "yes_ratio_pct",
    }
    assert set(captured[3].keys()) == {
        "type",
        "message",
        "symbol",
        "candidate_count",
        "skip_code",
    }
