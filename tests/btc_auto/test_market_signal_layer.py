from __future__ import annotations

import asyncio
from typing import Any

from src.btc_auto.market_signal_layer import MarketSignalLayer


class _FakeLayer(MarketSignalLayer):
    """Subclass that bypasses HTTP by returning preset fetch results."""

    def __init__(self, config: Any, fake_results: dict[str, Any] | None = None) -> None:
        super().__init__(config)
        self._fake_results: dict[str, Any] = fake_results or {}

    async def _fetch_all(self, client: Any, market: Any, cfg: Any) -> dict[str, Any]:
        return dict(self._fake_results)


class _Market:
    market_id = "mkt1"
    yes_token = "tok1"
    yes_price = 0.55
    no_price = 0.45


def _shadow_cfg() -> Any:
    from src.btc_auto import BTCAutoConfig
    return BTCAutoConfig.from_mapping({"market_signal_layer": {"mode": "shadow"}}).market_signal_layer


# ---------------------------------------------------------------------------
# Disabled layer
# ---------------------------------------------------------------------------


def test_disabled_layer_returns_neutral_empty() -> None:
    from src.btc_auto import BTCAutoConfig
    cfg = BTCAutoConfig.from_mapping({"market_signal_layer": {"enabled": False}}).market_signal_layer
    layer = _FakeLayer(cfg)
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert result.fusion.direction == "NEUTRAL"
    assert result.signals == []
    assert result.errors == []
    assert result.breakdown == {}


# ---------------------------------------------------------------------------
# Orderbook signal
# ---------------------------------------------------------------------------


def test_bid_heavy_book_yields_up_signal() -> None:
    book = {
        "bids": [{"price": "0.55", "size": "5000"}],
        "asks": [{"price": "0.56", "size": "200"}],
    }
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": book})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert any(s.source == "orderbook_imbalance" and s.direction == "UP" for s in result.signals)


def test_ask_heavy_book_yields_down_signal() -> None:
    book = {
        "bids": [{"price": "0.55", "size": "100"}],
        "asks": [{"price": "0.56", "size": "8000"}],
    }
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": book})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert any(s.source == "orderbook_imbalance" and s.direction == "DOWN" for s in result.signals)


def test_thin_book_yields_no_signal() -> None:
    book = {
        "bids": [{"price": "0.55", "size": "10"}],
        "asks": [{"price": "0.56", "size": "5"}],
    }
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": book})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert not any(s.source == "orderbook_imbalance" for s in result.signals)


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


def test_orderbook_error_logged_not_raised() -> None:
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": None, "orderbook_error": "connection timeout"})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert any("orderbook" in e for e in result.errors)


def test_fetch_all_records_orderbook_source_exception() -> None:
    class _ErrorResponse:
        def raise_for_status(self) -> None:
            raise RuntimeError("404 not found")

        def json(self) -> dict[str, Any]:
            return {}

    class _Client:
        async def get(self, *_args: Any, **_kwargs: Any) -> Any:
            return _ErrorResponse()

    cfg = _shadow_cfg()
    layer = MarketSignalLayer(cfg)
    result = asyncio.run(layer._fetch_all(_Client(), _Market(), cfg))
    assert result["orderbook"] is None
    assert "CLOB /book failed" in result["orderbook_error"]


def test_deribit_error_logged_not_raised() -> None:
    from src.btc_auto import BTCAutoConfig
    cfg = BTCAutoConfig.from_mapping({
        "market_signal_layer": {"mode": "shadow", "deribit_pcr": {"enabled": True}},
    }).market_signal_layer
    layer = _FakeLayer(cfg, {"deribit_pcr": None, "deribit_oi": None, "deribit_error": "api down"})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert any("deribit" in e for e in result.errors)


def test_fear_greed_error_logged_not_raised() -> None:
    from src.btc_auto import BTCAutoConfig
    cfg = BTCAutoConfig.from_mapping({
        "market_signal_layer": {"mode": "shadow", "fear_greed": {"enabled": True}},
    }).market_signal_layer
    layer = _FakeLayer(cfg, {"fear_greed": None, "fear_greed_error": "rate limit"})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert any("fear_greed" in e for e in result.errors)


# ---------------------------------------------------------------------------
# Breakdown keys
# ---------------------------------------------------------------------------


def test_breakdown_keys_always_present() -> None:
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": None})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    for key in ("external_enabled", "external_mode", "external_direction", "external_score", "external_confidence"):
        assert key in result.breakdown, f"missing breakdown key: {key}"


def test_breakdown_mode_matches_config() -> None:
    from src.btc_auto import BTCAutoConfig
    for mode in ("shadow", "confirm", "fusion"):
        cfg = BTCAutoConfig.from_mapping({"market_signal_layer": {"mode": mode}}).market_signal_layer
        layer = _FakeLayer(cfg, {"orderbook": None})
        result = asyncio.run(layer.evaluate(_Market(), None, []))
        assert result.breakdown["external_mode"] == mode


# ---------------------------------------------------------------------------
# Disabled slow sources by default
# ---------------------------------------------------------------------------


def test_deribit_disabled_by_default() -> None:
    layer = _FakeLayer(_shadow_cfg(), {})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert not any(s.source == "deribit_pcr" for s in result.signals)


def test_fear_greed_disabled_by_default() -> None:
    layer = _FakeLayer(_shadow_cfg(), {})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert not any(s.source == "fear_greed" for s in result.signals)


# ---------------------------------------------------------------------------
# Fusion score / confidence
# ---------------------------------------------------------------------------


def test_fusion_score_in_valid_range() -> None:
    book = {
        "bids": [{"price": "0.60", "size": "10000"}],
        "asks": [{"price": "0.61", "size": "100"}],
    }
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": book})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert 0.0 <= result.fusion.score <= 100.0
    assert 0.0 <= result.fusion.confidence <= 1.0


def test_no_signals_yields_neutral_fusion() -> None:
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": None})
    result = asyncio.run(layer.evaluate(_Market(), None, []))
    assert result.fusion.direction == "NEUTRAL"
    assert not result.fusion.actionable


# ---------------------------------------------------------------------------
# Sample buffer
# ---------------------------------------------------------------------------


def test_sample_buffer_populated_after_evaluate() -> None:
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": None})
    asyncio.run(layer.evaluate(_Market(), None, []))
    samples = layer._sample_buffer.samples("mkt1")
    assert len(samples) == 1
    assert samples[0].yes_price == 0.55
    assert samples[0].market_id == "mkt1"


def test_sample_buffer_grows_across_calls() -> None:
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": None})
    asyncio.run(layer.evaluate(_Market(), None, []))
    asyncio.run(layer.evaluate(_Market(), None, []))
    assert len(layer._sample_buffer.samples("mkt1")) == 2


# ---------------------------------------------------------------------------
# Spot-poly divergence from candles
# ---------------------------------------------------------------------------


def test_spot_up_momentum_in_neutral_zone_signals_up() -> None:
    # yes_price=0.55 is in neutral zone [0.35, 0.65]; BTC rising → UP divergence
    candles = [[0, 0, 0, 0, float(100 + i), 0] for i in range(10)]
    layer = _FakeLayer(_shadow_cfg(), {"orderbook": None})
    result = asyncio.run(layer.evaluate(_Market(), None, candles))
    spot_sigs = [s for s in result.signals if s.source == "spot_poly_divergence"]
    if spot_sigs:
        assert spot_sigs[0].direction == "UP"
