from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

import src.hedge.quick_orchestrator as quick_module
from src.execution.clob_client import OrderResult
from src.gui.event_bus import AppEventBus
from src.hedge.execution import HedgeExecutionError, HedgeExecutionService
from src.hedge.models import HedgeCalculationSnapshot, HedgeMarket, HedgeResearchSnapshot
from src.hedge.quick_orchestrator import QuickHedgeOrchestrator
from src.hedge.research import HedgeResearchError, HedgeResearchOrchestrator
from src.hedge.runtime_config import build_hedge_runtime_config, default_hedge_runtime_config_payload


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
        market_prob_a=0.58,
        market_prob_b=0.42,
        gemini_prob_a=0.60,
        gemini_prob_b=0.40,
        gemini_confidence=0.7,
        model_prob_a=0.59,
        model_prob_b=0.41,
    )


def _snapshot(
    *,
    worst_case_net: float,
    executable: bool,
    final_hybrid_score: float = 0.6,
    execute_allowed: bool = True,
) -> HedgeCalculationSnapshot:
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
        net_if_b_wins=worst_case_net,
        worst_case_net=worst_case_net,
        best_case_net=4.6,
        executable=executable,
        quote_age_seconds=0.5,
        sizing_mode="balanced",
        stake_a=10.0,
        stake_b=10.0,
        sizing_weight_a=0.5,
        sizing_weight_b=0.5,
        market_prob_a=0.44,
        market_prob_b=0.56,
        ev_net=0.3,
        ev_roi=0.015,
        ev_score=0.58,
        base_hybrid_score=0.57,
        final_hybrid_score=final_hybrid_score,
        hybrid_label="Marginal Hedge",
        execute_allowed=execute_allowed,
        mc_status="ok",
        mc_risk_score=0.55,
    )


@dataclass
class _QueueCalculator:
    snapshots: list[HedgeCalculationSnapshot]
    feature_flag: bool = False
    runtime_config: Any = field(init=False)

    def __post_init__(self) -> None:
        payload = default_hedge_runtime_config_payload()
        payload["hybrid"]["feature_flag"] = bool(self.feature_flag)
        self.runtime_config = build_hedge_runtime_config(payload)

    async def calculate(
        self,
        *,
        market: HedgeMarket,
        stake_per_outcome: float,
        research_snapshot: HedgeResearchSnapshot | None = None,
        sizing_mode: str | None = None,
    ) -> HedgeCalculationSnapshot:
        _ = (market, stake_per_outcome, research_snapshot, sizing_mode)
        if not self.snapshots:
            raise RuntimeError("no snapshots left")
        return self.snapshots.pop(0)


class _StubOrderBuilder:
    def build_limit_order(self, _request: object) -> dict[str, object]:
        return {"signature": "0xabc", "feeRateBps": 0}


class _StubCLOB:
    def __init__(self, responses: list[OrderResult]) -> None:
        self._responses = list(responses)

    async def get_fee_rate_bps(self, _token_id: str) -> int:
        return 5

    async def post_signed_order(self, _signed_order: dict[str, object], order_type: str = "GTC", post_only: bool = False) -> OrderResult:
        assert order_type == "FOK"
        assert post_only is False
        if self._responses:
            return self._responses.pop(0)
        return OrderResult(order_id="ord-missing", success=False, status="REJECTED", error="missing response")


@pytest.mark.asyncio
async def test_manual_flow_profitable_hedge_success() -> None:
    bus = AppEventBus()
    calculator = _QueueCalculator([_snapshot(worst_case_net=0.1, executable=True)], feature_flag=True)
    service = HedgeExecutionService(
        bus=bus,
        calculator=calculator,  # type: ignore[arg-type]
        clob_client=_StubCLOB(
            responses=[
                OrderResult(order_id="leg1", success=True, status="MATCHED"),
                OrderResult(order_id="leg2", success=True, status="MATCHED"),
            ]
        ),  # type: ignore[arg-type]
        order_builder=_StubOrderBuilder(),  # type: ignore[arg-type]
    )

    result = await service.execute(market=_market(), stake_per_outcome=10.0, research_snapshot=_research())
    assert result.success is True
    assert result.partial_fill_alert is False


def test_quick_hedge_profitable_success(monkeypatch: pytest.MonkeyPatch) -> None:
    class _ImmediateThread:
        def __init__(self, target: Any, kwargs: dict[str, Any] | None = None, **_unused: Any) -> None:
            self._target = target
            self._kwargs = kwargs or {}

        def start(self) -> None:
            self._target(**self._kwargs)

    class _Resolver:
        async def resolve(self, _market_link: str) -> HedgeMarket:
            return _market()

    class _Research:
        async def run(self, *, market: HedgeMarket, time_check_context: dict[str, Any] | None = None) -> HedgeResearchSnapshot:
            _ = (market, time_check_context)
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
            _ = (market, stake_per_outcome, research_snapshot, sizing_mode)
            return _snapshot(worst_case_net=0.1, executable=True)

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
            _ = (market, stake_per_outcome, research_snapshot, sizing_mode)
            return {"ok": True}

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


@pytest.mark.asyncio
async def test_market_moved_between_analyze_and_calculate() -> None:
    calculator = _QueueCalculator([_snapshot(worst_case_net=-0.2, executable=False)], feature_flag=False)
    calc = await calculator.calculate(market=_market(), stake_per_outcome=10.0)
    assert calc.worst_case_net < 0
    assert calc.executable is False


@pytest.mark.asyncio
async def test_market_moved_between_calculate_and_execute_blocked_by_recalc() -> None:
    bus = AppEventBus()
    calculator = _QueueCalculator(
        [
            _snapshot(worst_case_net=0.2, executable=True),
            _snapshot(worst_case_net=-0.2, executable=False),
        ],
        feature_flag=False,
    )
    _ = await calculator.calculate(market=_market(), stake_per_outcome=10.0)
    service = HedgeExecutionService(
        bus=bus,
        calculator=calculator,  # type: ignore[arg-type]
        clob_client=_StubCLOB([]),  # type: ignore[arg-type]
        order_builder=_StubOrderBuilder(),  # type: ignore[arg-type]
    )

    with pytest.raises(HedgeExecutionError):
        await service.execute(market=_market(), stake_per_outcome=10.0)


@pytest.mark.asyncio
async def test_feature_flag_on_uses_final_score_gate_not_worst_case() -> None:
    bus = AppEventBus()
    service = HedgeExecutionService(
        bus=bus,
        calculator=_QueueCalculator(
            [
                _snapshot(worst_case_net=-0.5, executable=False, final_hybrid_score=0.55, execute_allowed=True),
            ],
            feature_flag=True,
        ),  # type: ignore[arg-type]
        clob_client=_StubCLOB(
            responses=[
                OrderResult(order_id="leg1", success=True, status="MATCHED"),
                OrderResult(order_id="leg2", success=True, status="MATCHED"),
            ]
        ),  # type: ignore[arg-type]
        order_builder=_StubOrderBuilder(),  # type: ignore[arg-type]
    )

    result = await service.execute(market=_market(), stake_per_outcome=10.0)
    assert result.success is True


@pytest.mark.asyncio
async def test_leg1_success_leg2_fail_partial_fill_alert() -> None:
    bus = AppEventBus()
    service = HedgeExecutionService(
        bus=bus,
        calculator=_QueueCalculator([_snapshot(worst_case_net=0.1, executable=True)], feature_flag=True),  # type: ignore[arg-type]
        clob_client=_StubCLOB(
            responses=[
                OrderResult(order_id="leg1", success=True, status="MATCHED"),
                OrderResult(order_id="leg2", success=False, status="REJECTED", error="book moved"),
            ]
        ),  # type: ignore[arg-type]
        order_builder=_StubOrderBuilder(),  # type: ignore[arg-type]
    )

    result = await service.execute(market=_market(), stake_per_outcome=10.0)
    assert result.partial_fill_alert is True


@pytest.mark.asyncio
async def test_gemini_meta_judge_timeout_fail_closed() -> None:
    class _Grok:
        async def get_latest_model(self) -> str:
            return "grok-test"

        async def chat_complete_with_tools(self, **_kwargs: Any) -> str:
            return "WINNER: Team A"

    class _Gemini:
        async def complete_with_search(self, _prompt: str) -> str:
            return "WINNER: Team A"

        async def complete(self, _prompt: str) -> str:
            await asyncio.sleep(1.2)
            return '{"weights":{"grok":0.5,"gemini_search":0.3,"serpapi":0.2},"uncertainty_score":0.7,"mispricing_symmetry":0.4}'

    class _Serp:
        async def search_news(self, _query: str) -> list[Any]:
            return [SimpleNamespace(title="t", snippet="s")]

    orchestrator = HedgeResearchOrchestrator(
        bus=AppEventBus(),
        grok_client=_Grok(),
        gemini_client=_Gemini(),
        serp_client=_Serp(),
        source_timeout_seconds=1.0,
        judge_timeout_seconds=1.0,
    )

    with pytest.raises(HedgeResearchError):
        await orchestrator.run(market=_market(), time_check_context=None)


@pytest.mark.asyncio
async def test_feature_flag_on_blocks_when_final_score_below_threshold_even_if_worst_case_positive() -> None:
    bus = AppEventBus()
    service = HedgeExecutionService(
        bus=bus,
        calculator=_QueueCalculator(
            [
                _snapshot(
                    worst_case_net=0.20,
                    executable=True,
                    final_hybrid_score=0.40,
                    execute_allowed=False,
                ),
            ],
            feature_flag=True,
        ),  # type: ignore[arg-type]
        clob_client=_StubCLOB([]),  # type: ignore[arg-type]
        order_builder=_StubOrderBuilder(),  # type: ignore[arg-type]
    )

    with pytest.raises(HedgeExecutionError):
        await service.execute(market=_market(), stake_per_outcome=10.0)


@pytest.mark.asyncio
async def test_recalc_before_execute_can_drop_below_score_threshold_and_block() -> None:
    bus = AppEventBus()
    calculator = _QueueCalculator(
        [
            _snapshot(worst_case_net=0.2, executable=True, final_hybrid_score=0.60, execute_allowed=True),
            _snapshot(worst_case_net=0.2, executable=True, final_hybrid_score=0.40, execute_allowed=False),
        ],
        feature_flag=True,
    )
    _ = await calculator.calculate(market=_market(), stake_per_outcome=10.0)

    service = HedgeExecutionService(
        bus=bus,
        calculator=calculator,  # type: ignore[arg-type]
        clob_client=_StubCLOB([]),  # type: ignore[arg-type]
        order_builder=_StubOrderBuilder(),  # type: ignore[arg-type]
    )

    with pytest.raises(HedgeExecutionError):
        await service.execute(market=_market(), stake_per_outcome=10.0)
