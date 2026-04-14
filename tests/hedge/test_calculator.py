from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, cast

import pytest

from src.execution.wallet_position_provider import WalletQuote
from src.hedge.calculator import HedgeCalculator
from src.hedge.models import HedgeMarket, HedgeResearchSnapshot


class _StubFeeClient:
    def __init__(self, fee_map: dict[str, int]) -> None:
        self._fee_map = fee_map

    async def get_fee_rate_bps(self, token_id: str) -> int:
        return int(self._fee_map[token_id])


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


def _fresh_quote(token_id: str, best_ask: float) -> WalletQuote:
    return WalletQuote(
        token_id=token_id,
        mark_price=best_ask,
        best_bid=max(best_ask - 0.01, 0.0),
        best_ask=best_ask,
        timestamp=datetime.now(timezone.utc) - timedelta(seconds=1),
    )


@pytest.mark.asyncio
async def test_calculator_worst_case_net_formula(monkeypatch: pytest.MonkeyPatch) -> None:
    calculator = HedgeCalculator(
        clob_host="https://clob.polymarket.com",
        fee_client=cast(Any, _StubFeeClient({"tok-yes": 0, "tok-no": 0})),
        slippage_reserve_pct=0.0,
    )
    quotes = {
        "tok-yes": _fresh_quote("tok-yes", 0.40),
        "tok-no": _fresh_quote("tok-no", 0.50),
    }

    async def _fake_fetch_books(_token_ids: list[str]) -> dict[str, WalletQuote]:
        return quotes

    monkeypatch.setattr(calculator, "_fetch_books", _fake_fetch_books)
    snapshot = await calculator.calculate(market=_market(), stake_per_outcome=10.0)

    assert snapshot.total_capital == pytest.approx(20.0)
    assert snapshot.size_a == pytest.approx(25.0)
    assert snapshot.size_b == pytest.approx(20.0)
    assert snapshot.net_if_a_wins == pytest.approx(5.0)
    assert snapshot.net_if_b_wins == pytest.approx(0.0)
    assert snapshot.worst_case_net == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_calculator_reserve_application(monkeypatch: pytest.MonkeyPatch) -> None:
    calculator = HedgeCalculator(
        clob_host="https://clob.polymarket.com",
        fee_client=cast(Any, _StubFeeClient({"tok-yes": 100, "tok-no": 100})),
        slippage_reserve_pct=1.0,
    )
    quotes = {
        "tok-yes": _fresh_quote("tok-yes", 0.40),
        "tok-no": _fresh_quote("tok-no", 0.50),
    }

    async def _fake_fetch_books(_token_ids: list[str]) -> dict[str, WalletQuote]:
        return quotes

    monkeypatch.setattr(calculator, "_fetch_books", _fake_fetch_books)
    snapshot = await calculator.calculate(market=_market(), stake_per_outcome=10.0)

    assert snapshot.fee_reserve_total == pytest.approx(0.2)
    assert snapshot.slippage_reserve_total == pytest.approx(0.2)
    assert snapshot.net_if_a_wins == pytest.approx(4.6)
    assert snapshot.net_if_b_wins == pytest.approx(-0.4)
    assert snapshot.worst_case_net == pytest.approx(-0.4)
    assert snapshot.executable is False



@pytest.mark.asyncio
async def test_calculator_mc_fallback_uses_base_score(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime_payload = {
        "hybrid": {
            "feature_flag": True,
        },
        "monte_carlo": {
            "enabled": True,
            "interactive_paths": 200,
        },
    }
    calculator = HedgeCalculator(
        clob_host="https://clob.polymarket.com",
        fee_client=cast(Any, _StubFeeClient({"tok-yes": 50, "tok-no": 50})),
        runtime_config_payload=runtime_payload,
        slippage_reserve_pct=1.0,
    )
    quotes = {
        "tok-yes": _fresh_quote("tok-yes", 0.40),
        "tok-no": _fresh_quote("tok-no", 0.50),
    }

    async def _fake_fetch_books(_token_ids: list[str]) -> dict[str, WalletQuote]:
        return quotes

    def _broken_mc_run(**_kwargs: object) -> object:
        raise RuntimeError("mc unavailable")

    monkeypatch.setattr(calculator, "_fetch_books", _fake_fetch_books)
    monkeypatch.setattr(calculator._monte_carlo_engine, "run", _broken_mc_run)

    research = HedgeResearchSnapshot(
        source_weights={"grok": 0.5, "gemini_search": 0.3, "serpapi": 0.2},
        uncertainty_score=0.7,
        mispricing_symmetry=0.4,
        hrs=0.58,
        hrs_label="Marginal Hedge",
        model_prob_a=0.55,
        model_prob_b=0.45,
    )

    snapshot = await calculator.calculate(
        market=_market(),
        stake_per_outcome=10.0,
        research_snapshot=research,
        sizing_mode="balanced",
    )

    assert snapshot.mc_status == "fallback"
    assert snapshot.mc_risk_score is None
    assert snapshot.final_hybrid_score == pytest.approx(snapshot.base_hybrid_score)

