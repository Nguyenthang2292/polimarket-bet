from __future__ import annotations

from dataclasses import dataclass

import pytest

import src.hedge.quick_orchestrator as quick_module
from src.gui.event_bus import AppEventBus
from src.hedge.models import HedgeCalculationSnapshot, HedgeMarket, HedgeResearchSnapshot
from src.hedge.quick_orchestrator import QuickHedgeOrchestrator


def _market() -> HedgeMarket:
    return HedgeMarket(
        input_link="https://polymarket.com/event/test-market",
        market_id="mkt-001",
        slug="test-market",
        question="Will Team A win?",
        outcome_labels=("YES", "NO"),
        outcome_token_ids={"YES": "tok-yes", "NO": "tok-no"},
        outcome_prices={"YES": 0.58, "NO": 0.42},
        is_live=True,
        closed=False,
    )


def _research() -> HedgeResearchSnapshot:
    return HedgeResearchSnapshot(
        source_weights={"grok": 0.5, "gemini_search": 0.3, "serpapi": 0.2},
        uncertainty_score=0.7,
        mispricing_symmetry=0.4,
        hrs=0.58,
        hrs_label="Marginal Hedge",
    )


def _calc() -> HedgeCalculationSnapshot:
    return HedgeCalculationSnapshot(
        market_id="mkt-001",
        stake_per_outcome=10.0,
        outcome_a_label="YES",
        outcome_b_label="NO",
        entry_price_a=0.4,
        entry_price_b=0.5,
        size_a=25.0,
        size_b=20.0,
        total_capital=20.0,
        gross_payout_a=25.0,
        gross_payout_b=20.0,
        fee_reserve_total=0.2,
        slippage_reserve_total=0.2,
        net_if_a_wins=4.6,
        net_if_b_wins=-0.4,
        worst_case_net=-0.4,
        best_case_net=4.6,
        executable=False,
        quote_age_seconds=0.3,
    )


class _Resolver:
    async def resolve(self, _market_link: str) -> HedgeMarket:
        return _market()


class _Research:
    async def run(self, *, market: HedgeMarket, time_check_context: dict[str, object] | None = None) -> HedgeResearchSnapshot:
        assert market.market_id == "mkt-001"
        _ = time_check_context
        return _research()


class _Calculator:
    async def calculate(
        self,
        *,
        market: HedgeMarket,
        stake_per_outcome: float,
        research_snapshot: HedgeResearchSnapshot | None = None,
        sizing_mode: str | None = None,
    ) -> HedgeCalculationSnapshot:
        assert market.market_id == "mkt-001"
        assert stake_per_outcome > 0
        _ = (research_snapshot, sizing_mode)
        return _calc()


@dataclass
class _Execution:
    calls: int = 0

    async def execute(
        self,
        *,
        market: HedgeMarket,
        stake_per_outcome: float,
        research_snapshot: HedgeResearchSnapshot | None = None,
        sizing_mode: str | None = None,
    ) -> object:
        self.calls += 1
        assert market.market_id == "mkt-001"
        assert stake_per_outcome == pytest.approx(10.0)
        assert research_snapshot is not None
        assert sizing_mode == "balanced"
        return {"ok": True}


class _ImmediateThread:
    def __init__(self, target, kwargs=None, **_unused):
        self._target = target
        self._kwargs = kwargs or {}

    def start(self) -> None:
        self._target(**self._kwargs)


def test_quick_orchestrator_confirm_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quick_module.threading, "Thread", _ImmediateThread)

    bus = AppEventBus()
    execution = _Execution()
    orchestrator = QuickHedgeOrchestrator(
        bus=bus,
        resolver=_Resolver(),  # type: ignore[arg-type]
        research=_Research(),  # type: ignore[arg-type]
        calculator=_Calculator(),  # type: ignore[arg-type]
        execution=execution,  # type: ignore[arg-type]
    )

    assert orchestrator.run_preview_in_thread(
        market_link="https://polymarket.com/event/test-market",
        stake_per_outcome=10.0,
        time_check_context=None,
        sizing_mode="balanced",
    )
    bus.drain()

    orchestrator._on_confirmed(None)
    assert execution.calls == 1


def test_quick_orchestrator_cancel_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quick_module.threading, "Thread", _ImmediateThread)

    bus = AppEventBus()
    execution = _Execution()
    orchestrator = QuickHedgeOrchestrator(
        bus=bus,
        resolver=_Resolver(),  # type: ignore[arg-type]
        research=_Research(),  # type: ignore[arg-type]
        calculator=_Calculator(),  # type: ignore[arg-type]
        execution=execution,  # type: ignore[arg-type]
    )

    assert orchestrator.run_preview_in_thread(
        market_link="https://polymarket.com/event/test-market",
        stake_per_outcome=10.0,
        time_check_context=None,
        sizing_mode="balanced",
    )
    bus.drain()

    orchestrator._on_cancelled(None)
    assert execution.calls == 0
