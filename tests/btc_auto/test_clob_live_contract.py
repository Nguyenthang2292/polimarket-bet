from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import CandidateSelector
from src.btc_auto.executor import BTCExecutor
from src.btc_auto.realtime_feed import RealtimeFeedConfig, RealtimeMarketFeed

pytestmark = pytest.mark.integration


def _require_live() -> None:
    if os.getenv("RUN_CLOB_LIVE", "").strip().lower() not in {"1", "true", "yes", "on"}:
        pytest.skip("Set RUN_CLOB_LIVE=1 to run live CLOB contract checks")


def _pick_live_market() -> tuple[str, str]:
    with httpx.Client(timeout=10.0) as client:
        response = client.get(
            "https://gamma-api.polymarket.com/markets",
            params={"active": "true", "closed": "false", "limit": "50"},
        )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list):
        raise AssertionError("Gamma /markets did not return a list")
    for row in payload:
        if not isinstance(row, dict):
            continue
        tokens_raw = row.get("clobTokenIds")
        condition_id = str(row.get("conditionId") or "").strip()
        if not tokens_raw or not condition_id:
            continue
        try:
            token_ids = json.loads(tokens_raw) if isinstance(tokens_raw, str) else tokens_raw
        except Exception:
            continue
        if isinstance(token_ids, list) and token_ids:
            token = str(token_ids[0]).strip()
            if token:
                return token, condition_id
    raise AssertionError("Could not find a live market with CLOB token ids")


def _pick_live_market_context() -> dict[str, str]:
    for context in _list_live_market_contexts(limit_candidates=40):
        return context
    raise AssertionError("Could not find a live market context with usable order books")


def _list_live_market_contexts(*, limit_candidates: int = 40) -> list[dict[str, str]]:
    contexts: list[dict[str, str]] = []
    with httpx.Client(timeout=10.0) as client:
        response = client.get(
            "https://gamma-api.polymarket.com/markets",
            params={"active": "true", "closed": "false", "limit": "100"},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise AssertionError("Gamma /markets did not return a list")

        for row in payload:
            if len(contexts) >= limit_candidates:
                break
            if not isinstance(row, dict):
                continue
            condition_id = str(row.get("conditionId") or "").strip()
            market_id = str(row.get("id") or "").strip()
            tokens_raw = row.get("clobTokenIds")
            if not condition_id or not market_id or not tokens_raw:
                continue
            try:
                token_ids = json.loads(tokens_raw) if isinstance(tokens_raw, str) else tokens_raw
            except Exception:
                continue
            if not isinstance(token_ids, list) or len(token_ids) < 2:
                continue
            yes_token = str(token_ids[0]).strip()
            no_token = str(token_ids[1]).strip()
            if not yes_token or not no_token:
                continue

            try:
                books_response = client.post(
                    "https://clob.polymarket.com/books",
                    json=[{"token_id": yes_token}, {"token_id": no_token}],
                )
            except Exception:
                continue
            if books_response.status_code != 200:
                continue
            books_payload = books_response.json()
            if not isinstance(books_payload, list):
                continue
            has_live_levels = False
            for book_row in books_payload:
                if not isinstance(book_row, dict):
                    continue
                row_token = str(
                    book_row.get("asset_id") or book_row.get("token_id") or book_row.get("assetId") or ""
                ).strip()
                if row_token not in {yes_token, no_token}:
                    continue
                bids = book_row.get("bids")
                asks = book_row.get("asks")
                if (isinstance(bids, list) and bids) or (isinstance(asks, list) and asks):
                    has_live_levels = True
                    break
            if not has_live_levels:
                continue
            contexts.append(
                {
                "market_id": market_id,
                "condition_id": condition_id,
                "yes_token": yes_token,
                "no_token": no_token,
                }
            )
    return contexts


class _LiveSignalEngine:
    async def get_signal(self) -> SignalResult:
        return SignalResult(direction="UP", score=50, breakdown={}, timestamp=datetime.now(timezone.utc))

    def latest_candles(self) -> list[list[float]]:
        return [[0.0, 1.0, 1.0, 1.0, 1.0, 1.0]]


class _NoopTradesTable:
    def put_item(self, **_kwargs: Any) -> Any:
        return {}


class _LiveCLOBClient:
    host = "https://clob.polymarket.com"


def test_clob_live_endpoints_contract_smoke() -> None:
    _require_live()
    token_id, condition_id = _pick_live_market()

    with httpx.Client(timeout=10.0) as client:
        books_response = client.post("https://clob.polymarket.com/books", json=[{"token_id": token_id}])
        book_response = client.get("https://clob.polymarket.com/book", params={"token_id": token_id})
        price_response = client.get("https://clob.polymarket.com/price", params={"token_id": token_id, "side": "SELL"})
        tick_response = client.get("https://clob.polymarket.com/tick-size", params={"token_id": token_id})
        fee_response = client.get("https://clob.polymarket.com/fee-rate", params={"token_id": token_id})
        market_response = client.get(f"https://clob.polymarket.com/markets/{condition_id}")

    assert books_response.status_code == 200
    books_payload = books_response.json()
    assert isinstance(books_payload, list)
    assert books_payload
    first_book = books_payload[0]
    assert isinstance(first_book, dict)
    assert "asks" in first_book
    assert "bids" in first_book

    assert book_response.status_code == 200
    book_payload = book_response.json()
    assert isinstance(book_payload, dict)
    assert isinstance(book_payload.get("asks"), list)
    assert isinstance(book_payload.get("bids"), list)

    assert price_response.status_code == 200
    price_payload = price_response.json()
    assert isinstance(price_payload, dict)
    price_raw = price_payload.get("price")
    assert price_raw is not None
    assert 0.0 < float(price_raw) <= 1.0

    assert tick_response.status_code == 200
    tick_payload = tick_response.json()
    assert isinstance(tick_payload, dict)
    assert str(tick_payload.get("minimum_tick_size") or "").strip() != ""

    assert fee_response.status_code == 200
    fee_payload = fee_response.json()
    assert isinstance(fee_payload, dict)
    fee_keys = {"base_fee", "fee_rate", "feeRate", "maker_base_fee", "taker_base_fee"}
    assert any(key in fee_payload for key in fee_keys)

    assert market_response.status_code == 200
    market_payload = market_response.json()
    assert isinstance(market_payload, dict)
    assert "active" in market_payload
    assert "closed" in market_payload


def test_realtime_feed_live_rest_snapshot_contract() -> None:
    _require_live()
    contexts = _list_live_market_contexts(limit_candidates=40)
    if not contexts:
        pytest.skip("No live market contexts with usable /books levels at this time")
    selected_snapshot = None
    selected_context: dict[str, str] | None = None
    for context in contexts:
        feed = RealtimeMarketFeed(
            RealtimeFeedConfig(
                enabled=False,
                clob_base_url="https://clob.polymarket.com",
                stale_after_sec=0.0,
                rest_timeout_sec=5.0,
            )
        )
        snapshot = asyncio.run(
            feed.get_snapshot(
                context["market_id"],
                context["yes_token"],
                context["no_token"],
            )
        )
        if snapshot is None:
            continue
        selected_snapshot = snapshot
        selected_context = context
        break
    if selected_snapshot is None or selected_context is None:
        pytest.skip("Realtime feed did not produce a snapshot from current live /books payloads")
    assert selected_snapshot.source == "rest"
    assert selected_snapshot.yes_token == selected_context["yes_token"]
    assert selected_snapshot.no_token == selected_context["no_token"]
    has_any_price = any(
        value is not None
        for value in (
            selected_snapshot.best_ask_yes,
            selected_snapshot.best_bid_yes,
            selected_snapshot.best_ask_no,
            selected_snapshot.best_bid_no,
        )
    )
    assert has_any_price


def test_candidate_selector_live_clob_fee_and_price_paths() -> None:
    _require_live()
    context = _pick_live_market_context()
    selector = CandidateSelector(
        config=BTCAutoConfig.from_mapping({"arb": {"enabled": False}}),
        signal_engine_factory=lambda _symbol: _LiveSignalEngine(),  # type: ignore[return-value]
        clob_base_url="https://clob.polymarket.com",
        gamma_base_url="https://gamma-api.polymarket.com",
    )
    market = SimpleNamespace(
        market_id=context["market_id"],
        condition_id=context["condition_id"],
        yes_token=context["yes_token"],
        no_token=context["no_token"],
        yes_price=0.5,
        no_price=0.5,
    )
    fee = asyncio.run(selector._fetch_market_fee(market))
    assert fee >= 0.0
    price, source = asyncio.run(selector._resolve_entry_price_for_signal("UP", market))
    assert source == "clob_price_sell"
    assert 0.0 < float(price) <= 1.0


def test_executor_live_endpoint_parsing_contract() -> None:
    _require_live()
    context = _pick_live_market_context()
    executor = BTCExecutor(
        config=BTCAutoConfig(),
        clob_client=_LiveCLOBClient(),  # type: ignore[arg-type]
        trades_table=_NoopTradesTable(),
    )
    tick_size = asyncio.run(executor._fetch_tick_size(token_id=context["yes_token"]))
    assert tick_size in {"0.1", "0.01", "0.001", "0.0001"}
    market_info = asyncio.run(
        executor._fetch_clob_market_info(SimpleNamespace(condition_id=context["condition_id"]))
    )
    assert isinstance(market_info, dict)
    assert "accepting_orders" in market_info
    best_ask = asyncio.run(executor._fetch_best_ask(token_id=context["yes_token"]))
    assert best_ask is not None
    assert best_ask > 0.0
