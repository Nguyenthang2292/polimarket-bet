from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

import pytest

from src.execution.clob_client import OrderResult
from src.gui.event_bus import AppEventBus
from src.hedge.execution import HedgeExecutionError, HedgeExecutionService
from src.hedge.models import HedgeCalculationSnapshot, HedgeMarket, HedgeResearchSnapshot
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


def _snapshot(
    *,
    worst_case_net: float,
    executable: bool = True,
    final_hybrid_score: float = 0.6,
    base_hybrid_score: float = 0.55,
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
        quote_age_seconds=0.4,
        sizing_mode="balanced",
        stake_a=10.0,
        stake_b=10.0,
        sizing_weight_a=0.5,
        sizing_weight_b=0.5,
        ev_net=0.5,
        ev_roi=0.025,
        ev_score=0.62,
        base_hybrid_score=base_hybrid_score,
        final_hybrid_score=final_hybrid_score,
        hybrid_label="Marginal Hedge",
        execute_allowed=execute_allowed,
        mc_status="ok",
    )


@dataclass
class _StubCalculator:
    snapshot: HedgeCalculationSnapshot
    feature_flag: bool = False
    calls: int = 0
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
        self.calls += 1
        _ = (market, stake_per_outcome, research_snapshot, sizing_mode)
        return self.snapshot


class _StubOrderBuilder:
    def build_limit_order(self, _request: object) -> dict[str, object]:
        return {"signature": "0xabc", "feeRateBps": 0}


class _StubCLOBClient:
    def __init__(self, responses: list[OrderResult], *, fee_bps: int = 5) -> None:
        self._responses = list(responses)
        self._fee_bps = fee_bps
        self.post_calls = 0

    async def get_fee_rate_bps(self, _token_id: str) -> int:
        return self._fee_bps

    async def post_signed_order(
        self,
        _signed_order: dict[str, object],
        order_type: str = "GTC",
        post_only: bool = False,
    ) -> OrderResult:
        self.post_calls += 1
        assert order_type == "FOK"
        assert post_only is False
        if self._responses:
            return self._responses.pop(0)
        return OrderResult(order_id="ord-fallback", success=False, status="REJECTED", error="missing response")


@pytest.mark.asyncio
async def test_execution_recalc_blocks_negative_worst_case_when_feature_flag_off() -> None:
    bus = AppEventBus()
    service = HedgeExecutionService(
        bus=bus,
        calculator=cast(Any, _StubCalculator(_snapshot(worst_case_net=0.0, executable=False), feature_flag=False)),
        clob_client=cast(Any, _StubCLOBClient([])),
        order_builder=cast(Any, _StubOrderBuilder()),
    )

    with pytest.raises(HedgeExecutionError):
        await service.execute(market=_market(), stake_per_outcome=10.0)


@pytest.mark.asyncio
async def test_execution_recalc_blocks_by_final_score_when_feature_flag_on() -> None:
    bus = AppEventBus()
    service = HedgeExecutionService(
        bus=bus,
        calculator=cast(
            Any,
            _StubCalculator(
            _snapshot(
                worst_case_net=1.0,
                executable=True,
                final_hybrid_score=0.30,
                base_hybrid_score=0.45,
                execute_allowed=False,
            ),
            feature_flag=True,
            ),
        ),
        clob_client=cast(Any, _StubCLOBClient([])),
        order_builder=cast(Any, _StubOrderBuilder()),
    )

    with pytest.raises(HedgeExecutionError):
        await service.execute(market=_market(), stake_per_outcome=10.0)


@pytest.mark.asyncio
async def test_execution_partial_fill_alert_path() -> None:
    bus = AppEventBus()
    service = HedgeExecutionService(
        bus=bus,
        calculator=cast(Any, _StubCalculator(_snapshot(worst_case_net=0.1, executable=True), feature_flag=True)),
        clob_client=cast(
            Any,
            _StubCLOBClient(
            responses=[
                OrderResult(order_id="leg1", success=True, status="MATCHED", fill_price=0.41, fill_size=25.0),
                OrderResult(order_id="leg2", success=False, status="REJECTED", error="book moved"),
            ]
            ),
        ),
        order_builder=cast(Any, _StubOrderBuilder()),
    )

    result = await service.execute(market=_market(), stake_per_outcome=10.0)

    assert result.success is False
    assert result.partial_fill_alert is True
    assert result.leg_1 is not None and result.leg_1.success is True
    assert result.leg_2 is not None and result.leg_2.success is False
