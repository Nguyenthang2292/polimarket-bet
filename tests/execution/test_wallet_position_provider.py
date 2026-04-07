from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx
import pytest

from src.execution.wallet_position_provider import WalletPositionProvider


class _TradesReader:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def fetch_trades(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def add_trade(self, trade: dict[str, Any]) -> None:
        self._rows.append(dict(trade))


class _JsonResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


def _books_payload(token_id: str, price: float) -> list[dict[str, Any]]:
    return [
        {
            "asset_id": token_id,
            "bids": [{"price": price}],
            "asks": [{"price": price + 0.01}],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    ]


def test_rolling_notional_tracks_partial_sell(monkeypatch: pytest.MonkeyPatch) -> None:
    token_id = "tok-1"
    trades: list[dict[str, Any]] = [
        {"id": "1", "token_id": token_id, "side": "BUY", "size": 10.0, "price": 0.5, "timestamp": 1},
        {"id": "2", "token_id": token_id, "side": "SELL", "size": 4.0, "price": 0.6, "timestamp": 2},
    ]

    def _mock_post(_url: str, json: list[dict[str, Any]], timeout: float) -> _JsonResponse:  # noqa: ARG001
        return _JsonResponse(_books_payload(json[0]["token_id"], 0.6))

    monkeypatch.setattr(httpx, "post", _mock_post)

    provider = WalletPositionProvider(
        trades_reader=_TradesReader(trades),
        host="http://localhost",
        quote_stale_seconds=10.0,
    )

    positions = provider.sync_positions()

    assert len(positions) == 1
    pos = positions[0]
    assert pos.net_qty == 6.0
    assert pos.total_buy_qty == 10.0
    assert pos.total_sell_qty == 4.0
    assert abs(pos.avg_entry_price - 0.5) < 1e-9
    assert abs(pos.cost_usdc - 3.0) < 1e-9


def test_incremental_sync_updates_last_seen_trade_id(monkeypatch: pytest.MonkeyPatch) -> None:
    token_id = "tok-2"
    reader = _TradesReader([
        {"id": "101", "token_id": token_id, "side": "BUY", "size": 2.0, "price": 0.5, "timestamp": 1},
    ])

    def _mock_post(_url: str, json: list[dict[str, Any]], timeout: float) -> _JsonResponse:  # noqa: ARG001
        return _JsonResponse(_books_payload(json[0]["token_id"], 0.5))

    monkeypatch.setattr(httpx, "post", _mock_post)

    provider = WalletPositionProvider(
        trades_reader=reader,
        host="http://localhost",
        quote_stale_seconds=10.0,
    )

    first_positions = provider.sync_positions()
    assert first_positions and abs(first_positions[0].net_qty - 2.0) < 1e-9

    reader.add_trade(
        {"id": "102", "token_id": token_id, "side": "BUY", "size": 1.0, "price": 0.6, "timestamp": 2}
    )
    second_positions = provider.sync_positions()

    assert second_positions and abs(second_positions[0].net_qty - 3.0) < 1e-9


def test_quote_timeout_falls_back_to_cache_and_marks_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    token_id = "tok-3"
    trades: list[dict[str, Any]] = [
        {"id": "1", "token_id": token_id, "side": "BUY", "size": 3.0, "price": 0.5, "timestamp": 1},
    ]
    reader = _TradesReader(trades)

    call_count = {"n": 0}

    def _mock_post(_url: str, json: list[dict[str, Any]], timeout: float) -> _JsonResponse:  # noqa: ARG001
        call_count["n"] += 1
        if call_count["n"] == 1:
            return _JsonResponse(_books_payload(json[0]["token_id"], 0.7))
        raise httpx.TimeoutException("timeout")

    monkeypatch.setattr(httpx, "post", _mock_post)

    provider = WalletPositionProvider(
        trades_reader=reader,
        host="http://localhost",
        quote_stale_seconds=10.0,
    )

    first_positions = provider.sync_positions()
    assert first_positions and first_positions[0].mark_price is not None
    assert abs(first_positions[0].mark_price - 0.7) < 1e-9

    second_positions = provider.sync_positions()
    assert second_positions and second_positions[0].mark_price is not None
    assert abs(second_positions[0].mark_price - 0.7) < 1e-9
    assert second_positions[0].quote_is_stale is True


def test_dust_position_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    token_id = "tok-dust"
    trades: list[dict[str, Any]] = [
        {"id": "1", "token_id": token_id, "side": "BUY", "size": 1.0, "price": 0.5, "timestamp": 1},
        {"id": "2", "token_id": token_id, "side": "SELL", "size": 1.0, "price": 0.6, "timestamp": 2},
    ]

    def _mock_post(_url: str, json: list[dict[str, Any]], timeout: float) -> _JsonResponse:  # noqa: ARG001
        return _JsonResponse(_books_payload(json[0]["token_id"], 0.6))

    monkeypatch.setattr(httpx, "post", _mock_post)

    provider = WalletPositionProvider(
        trades_reader=_TradesReader(trades),
        host="http://localhost",
        quote_stale_seconds=10.0,
        dust_qty=1e-6,
    )

    positions = provider.sync_positions()
    assert positions == []


def test_manual_wallet_position_is_detected_from_trade_history(monkeypatch: pytest.MonkeyPatch) -> None:
    token_id = "manual-token"
    trades: list[dict[str, Any]] = [
        {
            "id": "501",
            "token_id": token_id,
            "side": "BUY",
            "size": 4.0,
            "price": 0.4,
            "timestamp": 100,
            "market_id": "external-market",
            "condition_id": "external-condition",
            "outcome": "NO",
            "question": "Manual open position",
        }
    ]

    def _mock_post(_url: str, json: list[dict[str, Any]], timeout: float) -> _JsonResponse:  # noqa: ARG001
        return _JsonResponse(_books_payload(json[0]["token_id"], 0.5))

    monkeypatch.setattr(httpx, "post", _mock_post)

    provider = WalletPositionProvider(
        trades_reader=_TradesReader(trades),
        host="http://localhost",
        quote_stale_seconds=10.0,
    )

    positions = provider.sync_positions()

    assert len(positions) == 1
    pos = positions[0]
    assert pos.token_id == token_id
    assert pos.market_id == "external-market"
    assert pos.outcome == "NO"
    assert abs(pos.net_qty - 4.0) < 1e-9


def test_quote_parser_uses_best_levels_not_first_level(monkeypatch: pytest.MonkeyPatch) -> None:
    token_id = "tok-best-level"
    trades: list[dict[str, Any]] = [
        {"id": "1", "token_id": token_id, "side": "BUY", "size": 10.0, "price": 0.5, "timestamp": 1}
    ]

    def _mock_post(_url: str, json: list[dict[str, Any]], timeout: float) -> _JsonResponse:  # noqa: ARG001
        return _JsonResponse(
            [
                {
                    "asset_id": json[0]["token_id"],
                    # Ascending bids like real /books payload.
                    "bids": [{"price": 0.01}, {"price": 0.2}, {"price": 0.56}],
                    # Descending asks like real /books payload.
                    "asks": [{"price": 0.99}, {"price": 0.8}, {"price": 0.71}],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            ]
        )

    monkeypatch.setattr(httpx, "post", _mock_post)

    provider = WalletPositionProvider(
        trades_reader=_TradesReader(trades),
        host="http://localhost",
        quote_stale_seconds=10.0,
    )

    positions = provider.sync_positions()

    assert len(positions) == 1
    pos = positions[0]
    assert pos.best_bid == pytest.approx(0.56)
    assert pos.best_ask == pytest.approx(0.71)
    assert pos.mark_price == pytest.approx(0.56)
