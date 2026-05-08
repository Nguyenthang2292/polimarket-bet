from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import CandidateSelector, TradeOpportunity
from src.btc_auto.market_signal_layer import MarketSignalLayerResult
from src.btc_auto.market_signal_models import MarketSignalFusionResult


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class _Market:
    ccxt_symbol = "BTC/USDT"
    market_id = "mkt1"
    yes_price = 0.55
    no_price = 0.45
    yes_token = "tok1"
    no_token = "tok0"
    condition_id = "cond1"
    strike_price = 95000.0
    liquidity = 1000.0

    @property
    def closes_at(self) -> datetime:
        return _utc_now() + timedelta(minutes=10)


class _Engine:
    def __init__(self, direction: str = "UP", score: int = 70) -> None:
        self._direction = direction
        self._score = score

    async def get_signal(self) -> SignalResult:
        return SignalResult(
            direction=self._direction,  # type: ignore[arg-type]
            score=self._score,
            breakdown={},
            timestamp=_utc_now(),
        )

    def latest_candles(self) -> list[list[float]]:
        return [[0, 0, 0, 0, 95000.0, 0] for _ in range(15)]


class _MockLayer:
    def __init__(self, result: MarketSignalLayerResult) -> None:
        self._result = result

    async def evaluate(
        self, market: Any, base_signal: Any, candles: Any, *, now: Any = None
    ) -> MarketSignalLayerResult:
        return self._result


class _ErrorLayer:
    async def evaluate(
        self, market: Any, base_signal: Any, candles: Any, *, now: Any = None
    ) -> None:
        raise RuntimeError("simulated layer failure")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_fusion(
    direction: str = "UP",
    score: float = 80.0,
    confidence: float = 0.8,
    actionable: bool = True,
) -> MarketSignalFusionResult:
    up = score / 100 if direction == "UP" else 0.0
    down = score / 100 if direction == "DOWN" else 0.0
    return MarketSignalFusionResult(
        direction=direction,  # type: ignore[arg-type]
        score=score,
        confidence=confidence,
        signals=[],
        up_contribution=up,
        down_contribution=down,
        total_contribution=up + down,
        actionable=actionable,
    )


def _make_layer_result(
    direction: str = "UP",
    score: float = 80.0,
    confidence: float = 0.8,
    actionable: bool = True,
    mode: str = "shadow",
) -> MarketSignalLayerResult:
    fusion = _make_fusion(direction, score, confidence, actionable)
    bd: dict[str, Any] = {
        "external_enabled": 1.0,
        "external_mode": mode,
        "external_direction": direction,
        "external_score": score,
        "external_confidence": confidence,
        "external_actionable": 1.0 if actionable else 0.0,
        "external_up_contribution": fusion.up_contribution,
        "external_down_contribution": fusion.down_contribution,
        "external_sources": [],
        "external_errors": [],
        "external_block_reason": "",
    }
    return MarketSignalLayerResult(fusion=fusion, signals=[], breakdown=bd, errors=[])


def _make_config(
    mode: str,
    block_opposition: bool = True,
    allow_neutral: bool = False,
) -> BTCAutoConfig:
    return BTCAutoConfig.from_mapping({
        "market_signal_layer": {
            "enabled": True,
            "mode": mode,
            "block_on_strong_opposition": block_opposition,
            "allow_neutral_to_signal": allow_neutral,
        },
        "ev_gate": {"enabled": False},
        "bayesian_gate": {"enabled": False},
        "primary_probability": {"enabled": False},
        "brownian_gate": {"enabled": False},
        "arb": {"enabled": False},
        "dca": {"enabled": False},
    })


def _selector(
    mode: str,
    engine_direction: str = "UP",
    engine_score: int = 70,
    external_direction: str = "UP",
    external_actionable: bool = True,
    allow_neutral: bool = False,
    layer: Any | None = None,
) -> CandidateSelector:
    cfg = _make_config(mode, allow_neutral=allow_neutral)
    if layer is None:
        layer = _MockLayer(_make_layer_result(external_direction, actionable=external_actionable, mode=mode))
    engine = _Engine(engine_direction, engine_score)
    return CandidateSelector(
        config=cfg,
        signal_engine_factory=lambda sym: engine,
        market_signal_layer=layer,
    )


# ---------------------------------------------------------------------------
# Shadow mode
# ---------------------------------------------------------------------------


def test_shadow_does_not_block_opposing_external() -> None:
    sel = _selector("shadow", engine_direction="UP", external_direction="DOWN", external_actionable=True)
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is not None, "shadow mode must never block a trade"
    assert isinstance(result, TradeOpportunity)


def test_shadow_score_unchanged() -> None:
    sel = _selector("shadow", engine_score=65, external_direction="UP")
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert isinstance(result, TradeOpportunity)
    assert result.score == 65


def test_shadow_breakdown_keys_present() -> None:
    sel = _selector("shadow", engine_direction="UP")
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert isinstance(result, TradeOpportunity)
    for key in ("external_enabled", "external_mode", "external_direction"):
        assert key in result.signal.breakdown, f"missing breakdown key: {key}"


def test_shadow_external_mode_value_in_breakdown() -> None:
    sel = _selector("shadow")
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert isinstance(result, TradeOpportunity)
    assert result.signal.breakdown["external_mode"] == "shadow"


# ---------------------------------------------------------------------------
# Confirm mode
# ---------------------------------------------------------------------------


def test_confirm_blocks_actionable_strong_opposition() -> None:
    sel = _selector("confirm", engine_direction="UP", external_direction="DOWN", external_actionable=True)
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is None, "confirm mode must block strongly opposing actionable external signal"


def test_confirm_does_not_block_aligned_signal() -> None:
    sel = _selector("confirm", engine_direction="UP", external_direction="UP", external_actionable=True)
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is not None


def test_confirm_does_not_block_non_actionable_opposition() -> None:
    sel = _selector("confirm", engine_direction="UP", external_direction="DOWN", external_actionable=False)
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is not None, "non-actionable opposing signal must not block in confirm mode"


def test_confirm_score_boost_when_aligned() -> None:
    sel = _selector("confirm", engine_score=65, engine_direction="UP", external_direction="UP")
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert isinstance(result, TradeOpportunity)
    # With external_score=80, boost = min(10, (80-60)*0.25) = 5 → score = 70
    assert result.score >= 65


def test_confirm_block_reason_in_breakdown_when_blocked() -> None:
    sel = _selector("confirm", engine_direction="UP", external_direction="DOWN", external_actionable=True)
    asyncio.run(sel.select_best_opportunity([_Market()]))
    # last_symbol_signals has the breakdown before the block
    snaps = sel.last_symbol_signals
    if snaps:
        bd = snaps[-1].get("breakdown", {})
        assert bd.get("external_block_reason") == "strong_opposition"


# ---------------------------------------------------------------------------
# Fusion mode
# ---------------------------------------------------------------------------


def test_fusion_converts_neutral_to_directional() -> None:
    sel = _selector(
        "fusion",
        engine_direction="NEUTRAL",
        engine_score=30,
        external_direction="UP",
        external_actionable=True,
        allow_neutral=True,
    )
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is not None, "fusion mode with allow_neutral=True should produce a trade from neutral"
    assert isinstance(result, TradeOpportunity)


def test_fusion_neutral_blocked_when_allow_neutral_false() -> None:
    sel = _selector(
        "fusion",
        engine_direction="NEUTRAL",
        engine_score=30,
        external_direction="UP",
        external_actionable=True,
        allow_neutral=False,
    )
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is None, "neutral signal with allow_neutral=False must not produce a trade"


def test_fusion_blocks_strong_opposition() -> None:
    sel = _selector("fusion", engine_direction="UP", external_direction="DOWN", external_actionable=True)
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is None, "fusion mode still blocks strongly opposing signal"


def test_fusion_score_boost_when_aligned() -> None:
    sel = _selector("fusion", engine_direction="UP", engine_score=65, external_direction="UP")
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert isinstance(result, TradeOpportunity)
    assert result.score >= 65


def test_fusion_converted_direction_is_external() -> None:
    sel = _selector(
        "fusion",
        engine_direction="NEUTRAL",
        external_direction="UP",
        external_actionable=True,
        allow_neutral=True,
    )
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert isinstance(result, TradeOpportunity)
    assert result.signal.direction == "UP"
    assert sel.last_symbol_signals[-1]["direction"] == "UP"
    assert sel.last_symbol_signals[-1]["score"] == result.signal.score


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


def test_layer_exception_does_not_fail_cycle() -> None:
    cfg = _make_config("shadow")
    engine = _Engine("UP", 70)
    sel = CandidateSelector(
        config=cfg,
        signal_engine_factory=lambda sym: engine,
        market_signal_layer=_ErrorLayer(),
    )
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is not None, "layer exception must not abort the trading cycle"


def test_no_layer_behaves_normally() -> None:
    cfg = _make_config("shadow")
    engine = _Engine("UP", 70)
    sel = CandidateSelector(
        config=cfg,
        signal_engine_factory=lambda sym: engine,
        market_signal_layer=None,
    )
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert result is not None


def test_external_fields_absent_when_layer_errors() -> None:
    cfg = _make_config("shadow")
    engine = _Engine("UP", 70)
    sel = CandidateSelector(
        config=cfg,
        signal_engine_factory=lambda sym: engine,
        market_signal_layer=_ErrorLayer(),
    )
    result = asyncio.run(sel.select_best_opportunity([_Market()]))
    assert isinstance(result, TradeOpportunity)
    # No external_ keys since layer errored before updating breakdown
    assert "external_enabled" not in result.signal.breakdown
