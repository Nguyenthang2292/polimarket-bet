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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
    result = asyncio.run(finder.find_symbol_candidates())
    assert len(result) == 2
    symbols = sorted([str(item.ccxt_symbol) for item in result])
    assert symbols == ["BNB/USDT", "HYPE/USDT"]


def test_find_symbol_candidates_supports_clob_crypto_additions(monkeypatch) -> None:
    finder = BTCMarketFinder()

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="link_1",
                question="Will Chainlink be up or down in the next 5 minute candle?",
                closes_in_sec=230,
            ),
            _market_payload(
                market_id="ena_1",
                question="Will Ethena be up or down in the next 5 minute candle?",
                closes_in_sec=240,
            ),
            _market_payload(
                market_id="pengu_1",
                question="Will PENGU be up or down in the next 5 minute candle?",
                closes_in_sec=250,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
    result = asyncio.run(finder.find_symbol_candidates())
    assert len(result) == 3
    symbols = sorted([str(item.ccxt_symbol) for item in result])
    assert symbols == ["ENA/USDT", "LINK/USDT", "PENGU/USDT"]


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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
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

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
    result = asyncio.run(finder.find_symbol_candidates())
    assert len(result) == 1
    assert result[0].market_id == "eth_valid"


def test_find_active_market_falls_back_to_earliest_when_symbol_not_found(monkeypatch) -> None:
    finder = BTCMarketFinder(config=BTCAutoConfig.from_mapping({"signal": {"symbol": "DOGE/USDT"}}))

    async def _fake_fetch() -> list[dict[str, object]]:
        return [
            _market_payload(
                market_id="eth_early",
                question="Will ETH be up or down in the next 5 minute candle?",
                closes_in_sec=180,
            ),
            _market_payload(
                market_id="btc_late",
                question="Will BTC be up or down in the next 5 minute candle?",
                closes_in_sec=260,
            ),
        ]

    monkeypatch.setattr(finder, "_fetch_raw_markets", _fake_fetch)
    result = asyncio.run(finder.find_active_market())
    assert result is not None
    assert result.market_id == "eth_early"


def test_find_symbol_candidates_sets_skip_reason_when_no_markets(monkeypatch) -> None:
    finder = BTCMarketFinder()
    monkeypatch.setattr(finder, "_fetch_raw_markets", lambda: asyncio.sleep(0, result=[]))
    result = asyncio.run(finder.find_symbol_candidates())
    assert result == []
    assert finder.last_skip_reason == "no_valid_market"


def test_parse_market_rejects_invalid_price_range() -> None:
    finder = BTCMarketFinder()
    payload = _market_payload(
        market_id="bad-price",
        question="Will BTC be up or down in the next 5 minute candle?",
        closes_in_sec=240,
    )
    payload["outcomePrices"] = json.dumps([1.2, -0.1])

    parsed = finder._parse_market(payload, datetime.now(timezone.utc))
    assert parsed is None
    assert finder.last_skip_reason == "price_range"


def test_parse_market_rejects_missing_tokens() -> None:
    finder = BTCMarketFinder()
    payload = _market_payload(
        market_id="missing-token",
        question="Will BTC be up or down in the next 5 minute candle?",
        closes_in_sec=240,
    )
    payload["clobTokenIds"] = json.dumps(["yes-only"])

    parsed = finder._parse_market(payload, datetime.now(timezone.utc))
    assert parsed is None
    assert finder.last_skip_reason == "missing_tokens"


def test_supported_market_recognizes_intraday_time_range() -> None:
    finder = BTCMarketFinder()
    assert finder._is_supported_up_down_market("Will BTC be up or down 9:55am - 10:00am?")


def test_parse_closes_at_accepts_naive_iso_datetime() -> None:
    finder = BTCMarketFinder()
    parsed = finder._parse_closes_at({"endDate": "2026-04-13T10:00:00"})
    assert parsed is not None
    assert parsed.tzinfo is not None


def test_get_market_snapshot_handles_list_dict_and_non_200(monkeypatch) -> None:
    class _Response:
        def __init__(self, status_code: int, payload: object) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> object:
            return self._payload

    class _AsyncClient:
        responses: list[_Response] = []

        def __init__(self, *args, **kwargs) -> None:  # noqa: ANN003
            _ = (args, kwargs)

        async def __aenter__(self):  # noqa: ANN204
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
            _ = (exc_type, exc, tb)

        async def get(self, *args, **kwargs):  # noqa: ANN002, ANN003
            _ = (args, kwargs)
            return self.responses.pop(0)

    monkeypatch.setattr("src.btc_auto.market_finder.httpx.AsyncClient", _AsyncClient)
    finder = BTCMarketFinder()

    _AsyncClient.responses = [_Response(200, [{"id": "m1", "x": 1}])]
    assert asyncio.run(finder.get_market_snapshot("m1")) == {"id": "m1", "x": 1}

    _AsyncClient.responses = [_Response(200, {"id": "m2", "x": 2})]
    assert asyncio.run(finder.get_market_snapshot("m2")) == {"id": "m2", "x": 2}

    _AsyncClient.responses = [_Response(503, [{"id": "m3"}])]
    assert asyncio.run(finder.get_market_snapshot("m3")) is None


def test_parse_market_extracts_strike_from_payload() -> None:
    finder = BTCMarketFinder()
    payload = _market_payload(
        market_id="strike_payload",
        question="Will BTC be up or down in the next 5 minute candle?",
        closes_in_sec=240,
    )
    payload["strikePrice"] = 65000

    parsed = finder._parse_market(payload, datetime.now(timezone.utc))

    assert parsed is not None
    assert parsed.strike_price == 65000.0
    assert parsed.strike_source == "payload:strikePrice"


def test_parse_market_extracts_strike_from_question() -> None:
    finder = BTCMarketFinder()
    payload = _market_payload(
        market_id="strike_question",
        question="Will BTC be up or down and close above $64,200 in the next 5 minute candle?",
        closes_in_sec=240,
    )

    parsed = finder._parse_market(payload, datetime.now(timezone.utc))

    assert parsed is not None
    assert parsed.strike_price == 64200.0
    assert parsed.strike_source == "question_context"


def test_fetch_raw_markets_handles_gamma_error(monkeypatch) -> None:
    from src.ingestion.gamma_client import GammaAPIError

    finder = BTCMarketFinder()

    async def _fake_ok(*_args, **_kwargs):
        return []

    async def _fake_err(*_args, **_kwargs):
        raise GammaAPIError("Gamma /markets returned 500")

    monkeypatch.setattr(finder._gamma, "fetch_markets", _fake_ok)
    assert asyncio.run(finder._fetch_raw_markets()) == []

    monkeypatch.setattr(finder._gamma, "fetch_markets", _fake_err)
    try:
        asyncio.run(finder._fetch_raw_markets())
        assert False, "expected runtime error"
    except RuntimeError as exc:
        assert "returned 500" in str(exc)


def test_fetch_raw_markets_limits_gamma_scan(monkeypatch) -> None:
    finder = BTCMarketFinder()
    captured: dict[str, object] = {}

    async def _fake_fetch(*_args, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(finder._gamma, "fetch_markets", _fake_fetch)
    assert asyncio.run(finder._fetch_raw_markets()) == []
    assert captured["limit"] == 1000
