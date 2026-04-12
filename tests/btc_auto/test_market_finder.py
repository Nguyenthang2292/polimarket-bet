from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from src.btc_auto import BTCAutoConfig
from src.btc_auto.market_finder import BTCMarketFinder


def _market_payload(
    *,
    market_id: str,
    question: str,
    closes_in_sec: int,
    liquidity: float = 120.0,
) -> dict[str, object]:
    closes_at = (datetime.now(timezone.utc) + timedelta(seconds=closes_in_sec)).isoformat()
    return {
        "id": market_id,
        "question": question,
        "endDate": closes_at,
        "liquidity": liquidity,
        "outcomes": json.dumps(["Up", "Down"]),
        "outcomePrices": json.dumps([0.58, 0.42]),
        "clobTokenIds": json.dumps(["yes-token", "no-token"]),
    }


def test_filter_keyword_btc_5min(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="m1",
                question="Will Bitcoin be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            )
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_market())
    assert result is not None
    assert result.market_id == "m1"


def test_filter_keyword_eth_15min(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="m15",
                question="Will Ethereum be up or down in the next 15 minute candle?",
                closes_in_sec=840,
            )
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_market())
    assert result is not None
    assert result.market_id == "m15"


def test_reject_market_when_closes_under_90s(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="m1",
                question="BTC up down 5 minute?",
                closes_in_sec=45,
            )
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_market())
    assert result is None


def test_reject_illiquid_market(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="m1",
                question="BTC up down 5 minute?",
                closes_in_sec=240,
                liquidity=30.0,
            )
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_market())
    assert result is None


def test_pick_earliest_valid_market(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="later",
                question="Bitcoin up down 5-minute market",
                closes_in_sec=330,
            ),
            _market_payload(
                market_id="earlier",
                question="Bitcoin up down 5-minute market",
                closes_in_sec=180,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_market())
    assert result is not None
    assert result.market_id == "earlier"


def test_reject_ambiguous_asset_match(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="amb",
                question="Will BTC or ETH be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            )
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_markets())
    assert result == []


def test_parse_eth_sol_xrp_from_question(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="eth_1",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            ),
            _market_payload(
                market_id="sol_1",
                question="Will SOL be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            ),
            _market_payload(
                market_id="xrp_1",
                question="Will XRP be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_markets())

    symbols = sorted(str(item.ccxt_symbol) for item in result)
    assert symbols == ["ETH/USDT", "SOL/USDT", "XRP/USDT"]


def test_accept_15minute_market(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="eth_15m",
                question="Will ETH be up or down in the next 15 minute candle?",
                closes_in_sec=840,
            )
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_markets())

    assert len(result) == 1
    assert result[0].market_id == "eth_15m"


def test_find_active_markets_returns_pre_dedup(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="eth_1",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=210,
            ),
            _market_payload(
                market_id="eth_2",
                question="Will Ethereum be up or down in the next 5-minute candle?",
                closes_in_sec=240,
            ),
            _market_payload(
                market_id="sol_1",
                question="Will SOL be up or down in the next 5 minute candle?",
                closes_in_sec=220,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_markets())
    assert len(result) == 3
    assert len([item for item in result if item.ccxt_symbol == "ETH/USDT"]) == 2


def test_find_symbol_candidates_returns_post_dedup(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="eth_1",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=210,
            ),
            _market_payload(
                market_id="eth_2",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            ),
            _market_payload(
                market_id="xrp_1",
                question="Will XRP be up or down in the next 5 minute candle?",
                closes_in_sec=220,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_symbol_candidates())
    assert len(result) == 2
    symbols = sorted([str(item.ccxt_symbol) for item in result])
    assert symbols == ["ETH/USDT", "XRP/USDT"]


def test_find_symbol_candidates_supports_bnb_and_hype(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="bnb_1",
                question="Will BNB be up or down in the next 5 minute candle?",
                closes_in_sec=230,
            ),
            _market_payload(
                market_id="hype_1",
                question="Will HYPE be up or down in the next 5 minute candle?",
                closes_in_sec=250,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_symbol_candidates())
    assert len(result) == 2
    symbols = sorted([str(item.ccxt_symbol) for item in result])
    assert symbols == ["BNB/USDT", "HYPE/USDT"]


def test_dedup_tiebreak_closes_at_then_liquidity_then_market_id(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="eth_z",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=220,
                liquidity=150.0,
            ),
            _market_payload(
                market_id="eth_a",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=220,
                liquidity=150.0,
            ),
            _market_payload(
                market_id="eth_better_liq",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=220,
                liquidity=180.0,
            ),
            _market_payload(
                market_id="eth_earlier",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=200,
                liquidity=50.0,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_symbol_candidates())
    assert len(result) == 1
    assert result[0].market_id == "eth_earlier"


def test_dedup_reads_close_window_min_from_config(monkeypatch) -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "market_selection": {
                "close_window_min_sec": 200,
                "close_window_max_sec": 420,
                "min_liquidity": 50.0,
            }
        }
    )
    finder = BTCMarketFinder(config=config)

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="eth_too_close",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=180,
            ),
            _market_payload(
                market_id="eth_valid",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_active_markets", _fake_fetch)
    result = asyncio.run(finder.find_symbol_candidates())
    assert len(result) == 1
    assert result[0].market_id == "eth_valid"
