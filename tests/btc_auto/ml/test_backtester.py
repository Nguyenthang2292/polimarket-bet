from __future__ import annotations

import asyncio
import builtins
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from src.btc_auto import BTCAutoConfig
from src.btc_auto.ml.backtester import BTCBacktester


class _FakeExchange:
    def __init__(self, rows):
        self._rows = rows
        self._served = False

    async def watch_ohlcv(self, _symbol, timeframe="1m", limit=1000):
        _ = (timeframe, limit)
        if self._served:
            return []
        self._served = True
        return self._rows

    async def close(self):
        return None


def _rows(count: int = 220):
    out = []
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    price = 45000.0
    for idx in range(count):
        ts = int((now + timedelta(minutes=idx)).timestamp() * 1000)
        price += (1.2 if idx % 3 else -0.4)
        out.append([ts, price - 2.0, price + 5.0, price - 6.0, price, 900.0 + idx])
    return out


def test_backtester_output_schema(tmp_path: Path) -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "signal": {
                "score_threshold": 55,
                "weights": {
                    "rsi": 10,
                    "ema_cross": 40,
                    "macd": 30,
                    "volume": 10,
                    "bollinger": 10,
                },
            },
            "ml": {"model_dir": str(tmp_path / "btc_ml")},
        }
    )
    rows = _rows(260)
    backtester = BTCBacktester(cfg, exchange_factory=lambda _name: _FakeExchange(rows))
    result = asyncio.run(backtester.run(months=1))
    assert result.n_samples > 0
    assert 0.0 <= result.win_rate <= 1.0
    if hasattr(result.df, "columns"):
        assert "label" in result.df.columns
        assert "signal_direction" in result.df.columns
        assert "score" in result.df.columns


def test_label_logic_up_down(tmp_path: Path, monkeypatch) -> None:
    cfg = BTCAutoConfig.from_mapping({"ml": {"model_dir": str(tmp_path / "btc_ml")}})
    rows = _rows(260)
    backtester = BTCBacktester(cfg, exchange_factory=lambda _name: _FakeExchange(rows))

    original = backtester._indicator_score_and_direction

    def _patched(values):
        score, _ = original(values)
        direction = np.where(np.arange(values.shape[0]) % 2 == 0, 1, -1).astype(np.int8)
        return score, direction

    monkeypatch.setattr(backtester, "_indicator_score_and_direction", _patched)
    result = asyncio.run(backtester.run(months=1))

    labels = result.df["label"].to_numpy() if hasattr(result.df, "columns") else np.asarray(result.df["label"])
    assert labels.size > 0
    assert int(np.sum(labels == 1)) > 0
    assert int(np.sum(labels == 0)) > 0


def test_neutral_signals_filtered(tmp_path: Path, monkeypatch) -> None:
    cfg = BTCAutoConfig.from_mapping({"ml": {"model_dir": str(tmp_path / "btc_ml")}})
    rows = _rows(260)
    backtester = BTCBacktester(cfg, exchange_factory=lambda _name: _FakeExchange(rows))

    original = backtester._indicator_score_and_direction

    def _all_neutral(values):
        score, _ = original(values)
        direction = np.zeros(values.shape[0], dtype=np.int8)
        return score, direction

    monkeypatch.setattr(backtester, "_indicator_score_and_direction", _all_neutral)

    try:
        asyncio.run(backtester.run(months=1))
    except RuntimeError as exc:
        assert "NEUTRAL" in str(exc)
    else:
        raise AssertionError("expected RuntimeError when all signals are neutral")


def test_default_exchange_factory_fallback_async_support(monkeypatch) -> None:
    class _AsyncExchange:
        def __init__(self, options):
            self.options = options

    fake_async = types.SimpleNamespace(binance=_AsyncExchange)
    real_import = builtins.__import__

    def _fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "ccxt.pro":
            raise ModuleNotFoundError("ccxt.pro unavailable")
        if name == "ccxt.async_support":
            return fake_async
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    exchange = BTCBacktester._default_exchange_factory("binance")

    assert isinstance(exchange, _AsyncExchange)
    assert exchange.options.get("enableRateLimit") is True
    assert "newUpdates" not in exchange.options



def test_default_exchange_factory_fallback_binance_rest_when_ccxt_missing(monkeypatch) -> None:
    real_import = builtins.__import__

    def _fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name in {"ccxt.pro", "ccxt.async_support"}:
            raise ModuleNotFoundError(f"{name} unavailable")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    exchange = BTCBacktester._default_exchange_factory("binance")

    assert hasattr(exchange, "fetch_ohlcv")
    assert callable(exchange.fetch_ohlcv)

