from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, cast

import pytest

from src.btc_auto import BTCAutoConfig
from src.btc_auto import vision_filter as vision_filter_module
from src.btc_auto.chart_renderer import CandleChartRenderer, ChartRenderError
from src.btc_auto.gemini_chart_judge import GeminiChartJudgement
from src.btc_auto.vision_filter import VisionFilterResult, VisionOrderFilter


def _fake_candles(count: int = 60) -> list[list[float]]:
    rows: list[list[float]] = []
    price = 100.0
    for idx in range(count):
        open_price = price
        close_price = price + (0.6 if idx % 2 == 0 else -0.2)
        high_price = max(open_price, close_price) + 0.4
        low_price = min(open_price, close_price) - 0.4
        rows.append([idx, open_price, high_price, low_price, close_price, 1000.0 + idx])
        price += 0.3
    return rows


class _FakeExchange:
    def __init__(self, candles: list[list[float]]) -> None:
        self._candles = candles

    async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
        _ = (symbol, timeframe, limit)
        return self._candles

    async def close(self) -> None:
        return None


class _FakeJudge:
    def __init__(self, judgement: GeminiChartJudgement) -> None:
        self._judgement = judgement

    def judge_image(self, image_path: Path) -> GeminiChartJudgement:
        assert image_path.exists()
        return self._judgement


@pytest.mark.asyncio
async def test_vision_filter_allows_when_gemini_matches_and_confidence_is_high(tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    renderer = CandleChartRenderer(width=480, height=320)
    judge = _FakeJudge(GeminiChartJudgement(direction="UP", confidence=0.88, reason="trend continuation"))
    filter_ = VisionOrderFilter(
        config=config,
        exchange_factory=lambda _name: _FakeExchange(_fake_candles()),
        chart_renderer=renderer,
        gemini_judge=cast(Any, judge),
    )

    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="UP", ml_passes_gate=True)

    assert result.allow is True
    assert result.reason_code == "VISION_FILTER_APPROVED"
    assert result.gemini_direction == "UP"
    assert result.gemini_confidence == 0.88
    assert (tmp_path / "latest.png").exists()


@pytest.mark.asyncio
async def test_vision_filter_blocks_when_ml_gate_is_false(tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(
        config=config,
        exchange_factory=lambda _name: (_ for _ in ()).throw(AssertionError("fetch should not run")),
        gemini_judge=cast(Any, _FakeJudge(GeminiChartJudgement(direction="UP", confidence=0.99, reason="unused"))),
    )

    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="UP", ml_passes_gate=False)

    assert result.allow is False
    assert result.reason_code == "ML_GATE_BLOCKED"


@pytest.mark.asyncio
async def test_vision_filter_blocks_on_direction_mismatch(tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(
        config=config,
        exchange_factory=lambda _name: _FakeExchange(_fake_candles()),
        gemini_judge=cast(Any, _FakeJudge(GeminiChartJudgement(direction="DOWN", confidence=0.93, reason="reversal"))),
    )

    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="UP", ml_passes_gate=True)

    assert result.allow is False
    assert result.reason_code == "GEMINI_DIRECTION_MISMATCH"
    assert result.gemini_direction == "DOWN"


@pytest.mark.asyncio
async def test_vision_filter_blocks_on_low_confidence(tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(
        config=config,
        exchange_factory=lambda _name: _FakeExchange(_fake_candles()),
        gemini_judge=cast(Any, _FakeJudge(GeminiChartJudgement(direction="UP", confidence=0.42, reason="weak"))),
    )

    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="UP", ml_passes_gate=True)

    assert result.allow is False
    assert result.reason_code == "GEMINI_LOW_CONFIDENCE"


def test_chart_renderer_overwrites_latest_image(tmp_path: Path) -> None:
    renderer = CandleChartRenderer(width=480, height=320)
    output = tmp_path / "latest.png"
    output.write_bytes(b"old-data")
    original_size = output.stat().st_size

    renderer.render(
        candles=_fake_candles(),
        symbol="BTC/USDT",
        indicator_direction="UP",
        output_path=output,
    )

    assert output.exists()
    assert output.stat().st_size != original_size


def test_chart_renderer_requires_at_least_two_candles(tmp_path: Path) -> None:
    renderer = CandleChartRenderer()
    with pytest.raises(ChartRenderError, match="at least two candles"):
        renderer.render(
            candles=[[0, 1.0, 1.0, 1.0, 1.0, 10.0]],
            symbol="BTC/USDT",
            indicator_direction="UP",
            output_path=tmp_path / "chart.png",
        )


def test_chart_renderer_handles_zero_volume_candles(tmp_path: Path) -> None:
    renderer = CandleChartRenderer(width=480, height=320)
    output = tmp_path / "latest.png"
    candles = _fake_candles()
    for row in candles:
        row[5] = 0.0

    renderer.render(
        candles=candles,
        symbol="BTC/USDT",
        indicator_direction="UP",
        output_path=output,
    )

    assert output.exists()
    assert output.stat().st_size > 0


def test_vision_filter_result_as_skip_detail_contains_all_fields() -> None:
    result = VisionFilterResult(
        allow=False,
        reason_code="X",
        reason_text="detail",
        indicator_direction="UP",
        gemini_direction="DOWN",
        gemini_confidence=0.2,
        image_path="img.png",
    )

    detail = result.as_skip_detail()
    assert detail == {
        "code": "X",
        "message": "detail",
        "indicator_direction": "UP",
        "gemini_direction": "DOWN",
        "gemini_confidence": 0.2,
        "image_path": "img.png",
    }


@pytest.mark.asyncio
async def test_vision_filter_returns_disabled_when_feature_off(tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.enabled = False
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(
        config=config,
        exchange_factory=lambda _name: (_ for _ in ()).throw(AssertionError("must not fetch")),
    )

    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="UP", ml_passes_gate=True)
    assert result.allow is True
    assert result.reason_code == "VISION_FILTER_DISABLED"


@pytest.mark.asyncio
async def test_vision_filter_rejects_invalid_indicator_direction(tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(config=config, exchange_factory=lambda _name: _FakeExchange(_fake_candles()))

    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="NEUTRAL", ml_passes_gate=True)
    assert result.allow is False
    assert result.reason_code == "INDICATOR_DIRECTION_INVALID"


@pytest.mark.asyncio
async def test_vision_filter_timeout_returns_expected_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(
        config=config,
        exchange_factory=lambda _name: _FakeExchange(_fake_candles()),
        gemini_judge=cast(Any, _FakeJudge(GeminiChartJudgement(direction="UP", confidence=0.9, reason="ok"))),
    )

    async def _raise_timeout(awaitable, timeout):  # noqa: ANN001
        _ = timeout
        close_fn = getattr(awaitable, "close", None)
        if callable(close_fn):
            close_fn()
        raise TimeoutError

    async def _candles(*, symbol: str) -> list[list[float]]:
        _ = symbol
        return _fake_candles()

    monkeypatch.setattr(filter_, "_fetch_ohlcv", _candles)
    monkeypatch.setattr(vision_filter_module.asyncio, "wait_for", _raise_timeout)
    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="UP", ml_passes_gate=True)
    assert result.allow is False
    assert result.reason_code == "GEMINI_TIMEOUT"


@pytest.mark.asyncio
async def test_vision_filter_unexpected_error_returns_gemini_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(config=config, exchange_factory=lambda _name: _FakeExchange(_fake_candles()))

    async def _boom(*, symbol: str):  # noqa: ANN202
        _ = symbol
        raise RuntimeError("fetch failed")

    monkeypatch.setattr(filter_, "_fetch_ohlcv", _boom)
    result = await filter_.evaluate(symbol="BTC/USDT", indicator_direction="UP", ml_passes_gate=True)
    assert result.allow is False
    assert result.reason_code == "GEMINI_ERROR"
    assert "fetch failed" in result.reason_text


def test_image_path_respects_keep_latest_only_flag(tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    config.vision_filter.keep_latest_only = False
    filter_ = VisionOrderFilter(config=config, exchange_factory=lambda _name: _FakeExchange(_fake_candles()))
    assert filter_._image_path() == tmp_path / "signal.png"


def test_judge_image_requires_api_key_when_not_injected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = BTCAutoConfig()
    config.vision_filter.image_dir = str(tmp_path)
    filter_ = VisionOrderFilter(config=config, exchange_factory=lambda _name: _FakeExchange(_fake_candles()))
    monkeypatch.setattr(vision_filter_module.settings, "gemini_text_api_key", "", raising=False)

    with pytest.raises(ValueError, match="GEMINI_TEXT_API_KEY is empty"):
        filter_._judge_image(tmp_path / "chart.png")


@pytest.mark.asyncio
async def test_fetch_ohlcv_prefers_cached_fallback_route(monkeypatch: pytest.MonkeyPatch) -> None:
    config = BTCAutoConfig.from_mapping({"signal": {"ccxt_exchange": "binance"}})
    filter_ = VisionOrderFilter(config=config, exchange_factory=lambda _name: None)
    attempted: list[tuple[str, str]] = []
    candles = _fake_candles()

    async def _fake_fetch_route(exchange_name: str, symbol: str, timeframe: str, lookback: int) -> list[list[float]]:
        _ = (timeframe, lookback)
        attempted.append((exchange_name, symbol))
        if exchange_name == "binance":
            raise RuntimeError("invalid symbol")
        if (exchange_name, symbol) == ("okx", "BTC/USD"):
            return candles
        raise RuntimeError("route failed")

    monkeypatch.setattr(
        filter_,
        "_build_fallback_routes",
        lambda primary_exchange, primary_symbol: [("bybit", "BTC/USDT"), ("okx", "BTC/USD")],
    )
    monkeypatch.setattr(filter_, "_fetch_ohlcv_on_route", _fake_fetch_route)
    VisionOrderFilter._ROUTE_CACHE[("binance", "BTC/USDT")] = ("okx", "BTC/USD")
    try:
        rows = await filter_._fetch_ohlcv(symbol="BTC/USDT")
    finally:
        VisionOrderFilter._ROUTE_CACHE.pop(("binance", "BTC/USDT"), None)

    assert rows == candles
    assert attempted[:2] == [("binance", "BTC/USDT"), ("okx", "BTC/USD")]


@pytest.mark.asyncio
async def test_fetch_ohlcv_on_route_filters_rows_and_closes_exchange() -> None:
    class _SyncExchange:
        def __init__(self) -> None:
            self.closed = False

        def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):  # noqa: ANN001
            _ = (symbol, timeframe, limit)
            return [
                "bad-row",
                [1, 100, 101],  # too short
                [1, 100, 101, 99, 100.5, 10],
                [2, 101, 102, 100, 101.5, 11],
            ]

        async def close(self) -> None:
            self.closed = True

    exchange = _SyncExchange()
    filter_ = VisionOrderFilter(config=BTCAutoConfig(), exchange_factory=lambda _name: exchange)
    rows = await filter_._fetch_ohlcv_on_route("binance", "BTC/USDT", "1m", 60)

    assert len(rows) == 2
    assert rows[0] == [1.0, 100.0, 101.0, 99.0, 100.5, 10.0]
    assert exchange.closed is True


@pytest.mark.asyncio
async def test_fetch_ohlcv_on_route_raises_symbol_error_after_attempts() -> None:
    class _Exchange:
        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):  # noqa: ANN001
            _ = (symbol, timeframe, limit)
            raise RuntimeError("invalid symbol")

        async def close(self) -> None:
            return None

    filter_ = VisionOrderFilter(config=BTCAutoConfig(), exchange_factory=lambda _name: _Exchange())
    with pytest.raises(RuntimeError, match="invalid symbol"):
        await filter_._fetch_ohlcv_on_route("binance", "BTC/USDT", "1m", 60)


@pytest.mark.asyncio
async def test_fetch_ohlcv_on_route_raises_when_no_rows_returned() -> None:
    class _Exchange:
        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):  # noqa: ANN001
            _ = (symbol, timeframe, limit)
            return "not-a-list"

        async def close(self) -> None:
            return None

    filter_ = VisionOrderFilter(config=BTCAutoConfig(), exchange_factory=lambda _name: _Exchange())
    with pytest.raises(RuntimeError, match="no candles returned for vision filter"):
        await filter_._fetch_ohlcv_on_route("binance", "BTC/USDT", "1m", 60)
