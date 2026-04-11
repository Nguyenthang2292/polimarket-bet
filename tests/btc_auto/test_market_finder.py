from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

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
