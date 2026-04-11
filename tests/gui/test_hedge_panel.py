from __future__ import annotations

from typing import Any, Literal

import pytest

import src.gui.panels.base as base_panel_module
import src.gui.panels.hedge as hedge_module
from src.gui.event_bus import AppEventBus


class _FakeDPG:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.configured: dict[str, dict[str, Any]] = {}
        self.buttons: list[dict[str, Any]] = []
        self.texts: list[dict[str, Any]] = []

    class _Ctx:
        def __enter__(self) -> "_FakeDPG._Ctx":
            return self

        def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> Literal[False]:
            return False

    def does_item_exist(self, _tag: str) -> bool:
        return True

    def set_value(self, tag: str, value: Any) -> None:
        self.values[tag] = value

    def get_value(self, tag: str) -> Any:
        return self.values.get(tag)

    def configure_item(self, tag: str, **kwargs: Any) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def delete_item(self, _tag: str, children_only: bool = False) -> None:
        if children_only:
            self.buttons = []

    def add_button(self, *_, **kwargs: Any) -> None:
        self.buttons.append(dict(kwargs))

    def add_text(self, *args: Any, **kwargs: Any) -> None:
        text = args[0] if args else kwargs.get("default_value", "")
        record = dict(kwargs)
        record["text"] = text
        self.texts.append(record)

    def add_spacer(self, *_, **__: Any) -> None:
        return None

    def add_separator(self, *_, **__: Any) -> None:
        return None

    def add_input_float(self, *_, **kwargs: Any) -> None:
        tag = kwargs.get("tag")
        if tag is not None and "default_value" in kwargs:
            self.values[tag] = kwargs["default_value"]

    def add_group(self, *_, **__: Any) -> None:
        return None

    def add_combo(self, *_, **kwargs: Any) -> None:
        tag = kwargs.get("tag")
        if tag is not None and "default_value" in kwargs:
            self.values[tag] = kwargs["default_value"]

    def group(self, *_, **__: Any) -> "_FakeDPG._Ctx":
        return _FakeDPG._Ctx()


class _StubThread:
    def __init__(self, target: Any = None, args: tuple[Any, ...] | None = None, kwargs: dict[str, Any] | None = None, **_extra: Any) -> None:
        self._target = target
        self._args = args or ()
        self._kwargs = kwargs or {}

    def start(self) -> None:
        return None


class _StubResolver:
    async def resolve(self, _link: str) -> Any:
        return None


class _StubResearch:
    async def run(self, **_kwargs: Any) -> Any:
        return None


def _patch_fake_dpg(monkeypatch: pytest.MonkeyPatch, fake_dpg: _FakeDPG) -> None:
    monkeypatch.setattr(hedge_module, "dpg", fake_dpg)
    monkeypatch.setattr(base_panel_module, "dpg", fake_dpg)


def test_quick_stake_buttons_replace_input(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())

    panel._on_quick_stake(None, None, user_data=10.0)
    assert fake_dpg.values[hedge_module._TAG_STAKE_INPUT] == 10.0


def test_analyze_disabled_while_running(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    monkeypatch.setattr(hedge_module.threading, "Thread", _StubThread)
    fake_dpg.values[hedge_module._TAG_LINK_INPUT] = "https://polymarket.com/event/test-market"

    panel = hedge_module.HedgePanel(
        bus=AppEventBus(),
        resolver=_StubResolver(),
        research_orchestrator=_StubResearch(),
    )
    panel._on_analyze()

    assert fake_dpg.configured[hedge_module._TAG_ANALYZE_BTN]["enabled"] is False
    assert fake_dpg.values[hedge_module._TAG_LINK_STATUS] == "Analyzing..."


def test_calculate_disabled_until_analyze_success(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())

    panel.reset_research()
    assert fake_dpg.configured[hedge_module._TAG_CALCULATE_BTN]["enabled"] is False

    panel._on_research_result(
        {
            "source_weights": {"grok": 0.5, "gemini_search": 0.3, "serpapi": 0.2},
            "uncertainty_score": 0.7,
            "mispricing_symmetry": 0.4,
            "hrs": 0.58,
            "hrs_label": "Marginal Hedge",
            "source_outputs": {"serpapi": ""},
            "gemini_prob_a": 0.55,
            "gemini_prob_b": 0.45,
            "gemini_confidence": 0.66,
            "model_prob_a": 0.55,
            "model_prob_b": 0.45,
            "market_prob_a": 0.54,
            "market_prob_b": 0.46,
        }
    )
    assert fake_dpg.configured[hedge_module._TAG_CALCULATE_BTN]["enabled"] is True
    assert "(0 results)" in str(fake_dpg.values[hedge_module._TAG_SOURCE_SERP])


def test_research_source_done_uses_matrix_green(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())

    panel._on_research_source_done({"source": "grok", "success": True})

    assert fake_dpg.values[hedge_module._TAG_SOURCE_GROK] == "Grok: done"
    assert fake_dpg.configured[hedge_module._TAG_SOURCE_GROK]["color"] == hedge_module._MATRIX_TEXT_COLOR


def test_execute_button_driven_by_execute_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())

    payload = {
        "market_id": "mkt-1",
        "stake_per_outcome": 10.0,
        "outcome_a_label": "YES",
        "outcome_b_label": "NO",
        "entry_price_a": 0.4,
        "entry_price_b": 0.5,
        "size_a": 25.0,
        "size_b": 20.0,
        "total_capital": 20.0,
        "gross_payout_a": 25.0,
        "gross_payout_b": 20.0,
        "fee_reserve_total": 0.2,
        "slippage_reserve_total": 0.2,
        "net_if_a_wins": 4.6,
        "net_if_b_wins": -0.4,
        "worst_case_net": -0.4,
        "best_case_net": 4.6,
        "quote_age_seconds": 0.4,
        "executable": False,
        "sizing_mode": "balanced",
        "stake_a": 10.0,
        "stake_b": 10.0,
        "sizing_weight_a": 0.5,
        "sizing_weight_b": 0.5,
        "market_prob_a": 0.44,
        "market_prob_b": 0.56,
        "ev_net": 0.3,
        "ev_roi": 0.015,
        "ev_score": 0.58,
        "base_hybrid_score": 0.57,
        "final_hybrid_score": 0.45,
        "hybrid_label": "Below Threshold",
        "execute_allowed": False,
        "mc_status": "ok",
    }
    panel._on_calc_result(dict(payload))
    assert fake_dpg.configured[hedge_module._TAG_EXECUTE_BTN]["enabled"] is False

    payload["execute_allowed"] = True
    payload["final_hybrid_score"] = 0.55
    payload["hybrid_label"] = "Marginal Hedge"
    panel._on_calc_result(dict(payload))
    assert fake_dpg.configured[hedge_module._TAG_EXECUTE_BTN]["enabled"] is True


def test_calc_result_renders_recommendation_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())
    panel._research_snapshot = hedge_module.HedgeResearchSnapshot(
        source_weights={},
        uncertainty_score=0.0,
        mispricing_symmetry=0.0,
        hrs=0.40,
        hrs_label="Marginal Hedge",
        source_outputs={},
        source_details={},
        gemini_prob_a=0.52,
        gemini_prob_b=0.48,
        gemini_confidence=0.61,
        model_prob_a=0.51,
        model_prob_b=0.49,
    )

    panel._on_calc_result(
        {
            "market_id": "mkt-1",
            "stake_per_outcome": 10.0,
            "outcome_a_label": "YES",
            "outcome_b_label": "NO",
            "entry_price_a": 0.4,
            "entry_price_b": 0.5,
            "size_a": 25.0,
            "size_b": 20.0,
            "total_capital": 20.0,
            "gross_payout_a": 25.0,
            "gross_payout_b": 20.0,
            "fee_reserve_total": 0.2,
            "slippage_reserve_total": 0.2,
            "net_if_a_wins": 4.6,
            "net_if_b_wins": 0.4,
            "worst_case_net": 0.4,
            "best_case_net": 4.6,
            "quote_age_seconds": 0.4,
            "executable": True,
            "sizing_mode": "balanced",
            "stake_a": 10.0,
            "stake_b": 10.0,
            "sizing_weight_a": 0.5,
            "sizing_weight_b": 0.5,
            "market_prob_a": 0.44,
            "market_prob_b": 0.56,
            "ev_net": 0.3,
            "ev_roi": 0.015,
            "ev_score": 0.58,
            "base_hybrid_score": 0.57,
            "final_hybrid_score": 0.55,
            "hybrid_label": "Marginal Hedge",
            "execute_allowed": True,
            "mc_status": "ok",
            "mc_prob_profit": 0.62,
            "mc_p5_pnl": -1.2,
            "mc_p50_pnl": 0.3,
            "mc_p95_pnl": 2.4,
            "mc_cvar_95": -1.5,
        }
    )

    rendered = " | ".join(str(item.get("text") or "") for item in fake_dpg.texts)
    assert "Leg A (YES):" in rendered
    assert "Leg B (NO):" in rendered
    assert "recommendation:" in rendered
    assert "worst-case (reference):" in rendered


def test_quick_preview_popup_shows_summary_values(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())

    panel._on_quick_preview(
        {
            "outcomes": ["PARIVISION", "Wildcard"],
            "sizing_mode": "aggressive",
            "stake_a": 12.0,
            "stake_b": 8.0,
            "sizing_weight_a": 0.6,
            "sizing_weight_b": 0.4,
            "base_hybrid_score": 0.58,
            "mc_risk_score": 0.61,
            "final_hybrid_score": 0.59,
            "execute_allowed": True,
            "hybrid_label": "Marginal Hedge",
            "mc_status": "ok",
            "worst_case_net": 0.12,
            "best_case_net": 0.66,
            "hrs": 0.58,
            "hrs_label": "Marginal Hedge",
            "fee_reserve_total": 0.21,
            "slippage_reserve_total": 0.18,
        }
    )

    summary = str(fake_dpg.values[hedge_module._TAG_QUICK_SUMMARY])
    assert "Sizing mode: aggressive" in summary
    assert "Leg A (PARIVISION):" in summary
    assert "Leg B (Wildcard):" in summary
    assert "Final Hybrid: 0.590" in summary
    assert "Worst-case net: 0.1200 USDC" in summary
    assert fake_dpg.configured[hedge_module._TAG_QUICK_POPUP]["show"] is True


def test_quick_cancel_places_no_orders(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    bus = AppEventBus()
    panel = hedge_module.HedgePanel(bus=bus)
    panel._quick_preview = {"market_id": "mkt-1"}

    cancelled: list[Any] = []
    confirmed: list[Any] = []
    bus.subscribe("HEDGE_QUICK_CANCELLED", lambda payload: cancelled.append(payload))
    bus.subscribe("HEDGE_QUICK_CONFIRMED", lambda payload: confirmed.append(payload))

    panel._on_quick_cancel_click()
    bus.drain()

    assert len(cancelled) == 1
    assert confirmed == []


def test_partial_fill_alert_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())

    panel._on_partial_fill_alert(None)
    assert "HEDGE_PARTIAL_FILL_ALERT" in str(fake_dpg.values[hedge_module._TAG_ALERT_TEXT])


def test_scanner_has_hedge_gap_column_sorted_desc(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    bus = AppEventBus()

    class _Scanner:
        async def scan_with_diagnostics(self, **_kwargs: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
            return (
                [
                    {"market_id": "m2", "question": "Q2", "home_odds": 0.58, "away_odds": 0.50, "elapsed_pct": 0.7},
                    {"market_id": "m1", "question": "Q1", "home_odds": 0.40, "away_odds": 0.50, "elapsed_pct": 0.8},
                ],
                {},
            )

    fake_dpg.values["hg_elapsed_input"] = 60.0
    fake_dpg.values["hg_momentum_input"] = 60.0
    panel = hedge_module.HedgePanel(bus=bus, scanner=_Scanner())

    panel._run_scan()
    event_type, payload = bus._queue.get_nowait()

    assert event_type == "HEDGE_SCAN_RESULT"
    rows = payload["candidates"]
    assert all("hedge_gap" in row for row in rows)
    assert rows[0]["hedge_gap"] >= rows[1]["hedge_gap"]


def test_build_calculation_block_includes_sizing_mode_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = hedge_module.HedgePanel(bus=AppEventBus())

    panel._build_calculation_block()

    assert fake_dpg.values[hedge_module._TAG_SIZING_MODE] == "balanced"

