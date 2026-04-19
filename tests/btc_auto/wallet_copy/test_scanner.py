from __future__ import annotations

import asyncio
from typing import Literal

import pytest
import respx
import httpx

from src.btc_auto.wallet_copy import scanner as scanner_module
from src.btc_auto.wallet_copy.scanner import (
    DuneClient,
    DuneWalletScanner,
    PolymarketTokenSideResolver,
    _extract_dune_error_message,
)


class _FakeRepo:
    def count_wallet_profiles(self) -> int:
        return 0

    def upsert_wallet_profile(self, profile) -> None:
        _ = profile

    def bulk_insert_wallet_trades(self, trades) -> None:
        _ = trades


class _FakeRepoWithProfiles(_FakeRepo):
    def count_wallet_profiles(self) -> int:
        return 3


class _StatefulProfileRepo(_FakeRepo):
    def __init__(self) -> None:
        # Simulate existing data before backfill/rescan.
        self.current: dict[str, dict[str, float]] = {
            "0xabc": {"roi_30d": 0.0, "roi_7d": 0.0}
        }

    def count_wallet_profiles(self) -> int:
        return len(self.current)

    def upsert_wallet_profile(self, profile) -> None:
        self.current[profile.address] = {
            "roi_30d": float(profile.roi_30d),
            "roi_7d": float(profile.roi_7d),
        }


class _FakeDuneClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    async def run_query(self, *, query_id: int, parameters=None):
        _ = (query_id, parameters)
        self.calls += 1
        if not self._responses:
            return []
        current = self._responses.pop(0)
        if isinstance(current, Exception):
            raise current
        return current


class _DuneClientFailWithDetail(DuneClient):
    async def _execute_query(self, *, query_id: int, parameters=None) -> str:  # type: ignore[override]
        _ = (query_id, parameters)
        return "execution-1"

    async def _wait_until_finished(self, *, execution_id: str, poll_interval_sec: float):  # type: ignore[override]
        _ = (execution_id, poll_interval_sec)
        return "QUERY_STATE_FAILED", "line 6:24: Column 'maker_asset_id' cannot be resolved"

    async def _fetch_results(self, *, execution_id: str):  # type: ignore[override]
        _ = execution_id
        return []


class _DuneClientAlwaysPending(DuneClient):
    async def _execute_query(self, *, query_id: int, parameters=None) -> str:  # type: ignore[override]
        _ = (query_id, parameters)
        return "execution-pending-1"

    async def _request(self, method: str, url: str, **kwargs):  # type: ignore[override]
        _ = (method, url, kwargs)
        return {"state": "QUERY_STATE_PENDING"}


def test_scanner_retries_and_succeeds() -> None:
    dune_client = _FakeDuneClient(
        [
            RuntimeError("timeout"),
            RuntimeError("rate limit"),
            [{"maker_address": "0xabc", "total_trades": 25}],
        ]
    )
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=100,
        dune_client=dune_client,
        max_retries=3,
        retry_backoff_sec=0.01,
    )

    rows = asyncio.run(
        scanner._run_query_with_retry(query_id=100, parameters={"limit": 1})
    )

    assert dune_client.calls == 3
    assert len(rows) == 1
    assert rows[0]["maker_address"] == "0xabc"


def test_scanner_raises_after_max_retries() -> None:
    dune_client = _FakeDuneClient(
        [
            RuntimeError("timeout"),
            RuntimeError("rate limit"),
            RuntimeError("still failing"),
        ]
    )
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=100,
        dune_client=dune_client,
        max_retries=3,
        retry_backoff_sec=0.01,
    )

    with pytest.raises(RuntimeError, match="failed after 3 attempts"):
        asyncio.run(scanner._run_query_with_retry(query_id=100, parameters={"limit": 1}))
    assert dune_client.calls == 3


def test_scanner_rejects_invalid_query_id() -> None:
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=100,
        dune_client=_FakeDuneClient([]),
    )

    with pytest.raises(ValueError, match="query_id must be > 0"):
        asyncio.run(scanner._run_query_with_retry(query_id=0, parameters={"limit": 1}))


def test_bootstrap_requires_top_query_id_when_repo_empty() -> None:
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=0,
        dune_client=_FakeDuneClient([]),
    )

    with pytest.raises(ValueError, match="dune_query_id_top_traders must be > 0"):
        asyncio.run(scanner.bootstrap(limit=10))


def test_bootstrap_skips_dune_when_profiles_exist() -> None:
    dune_client = _FakeDuneClient([])
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepoWithProfiles(),
        top_traders_query_id=0,
        dune_client=dune_client,
    )

    seeded = asyncio.run(scanner.bootstrap(limit=10))
    assert seeded == 0
    assert dune_client.calls == 0


def test_bootstrap_logs_empty_when_no_rows(caplog: pytest.LogCaptureFixture) -> None:
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=100,
        dune_client=_FakeDuneClient([[]]),
    )

    with caplog.at_level("WARNING", logger="src.btc_auto.wallet_copy.scanner"):
        seeded = asyncio.run(scanner.bootstrap(limit=10))

    assert seeded == 0
    assert any(record.message == "wallet_copy_bootstrap_empty" for record in caplog.records)


def test_dune_client_run_query_includes_error_detail() -> None:
    client = _DuneClientFailWithDetail(api_key="dummy")
    with pytest.raises(RuntimeError, match="maker_asset_id"):
        asyncio.run(client.run_query(query_id=7305488, parameters={"limit": 1}))


def test_dune_client_run_query_times_out_when_stays_pending(monkeypatch) -> None:
    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(scanner_module.asyncio, "sleep", _no_sleep)
    client = _DuneClientAlwaysPending(api_key="dummy", max_status_polls=2)
    with pytest.raises(TimeoutError, match="execution-pending-1"):
        asyncio.run(client.run_query(query_id=7314424, parameters={"limit": 1}, poll_interval_sec=0.0))


# ---------------------------------------------------------------------------
# PolymarketTokenSideResolver tests
# ---------------------------------------------------------------------------

_CLOB_RESPONSE = {
    "data": [
        {
            "condition_id": "0xabc",
            "tokens": [
                {"token_id": "111", "outcome": "Yes"},
                {"token_id": "222", "outcome": "No"},
            ],
        },
        {
            "condition_id": "0xdef",
            "tokens": [
                {"token_id": "333", "outcome": "Arizona State"},
                {"token_id": "444", "outcome": "Nevada"},
            ],
        },
    ]
}


@respx.mock
def test_resolver_maps_yes_no_correctly() -> None:
    respx.get("https://clob.polymarket.com/markets").mock(
        return_value=httpx.Response(200, json=_CLOB_RESPONSE)
    )
    resolver = PolymarketTokenSideResolver()
    result = asyncio.run(resolver.resolve({"111", "222"}))
    assert result["111"] == "YES"
    assert result["222"] == "NO"


@respx.mock
def test_resolver_maps_multi_outcome_to_yes() -> None:
    respx.get("https://clob.polymarket.com/markets").mock(
        return_value=httpx.Response(200, json=_CLOB_RESPONSE)
    )
    resolver = PolymarketTokenSideResolver()
    result = asyncio.run(resolver.resolve({"333", "444"}))
    # Non-binary outcomes: both map to YES (betting FOR that outcome)
    assert result["333"] == "YES"
    assert result["444"] == "YES"


@respx.mock
def test_resolver_defaults_to_yes_on_unknown_token() -> None:
    respx.get("https://clob.polymarket.com/markets").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    resolver = PolymarketTokenSideResolver()
    result = asyncio.run(resolver.resolve({"unknown_token"}))
    assert result["unknown_token"] == "YES"


@respx.mock
def test_resolver_caches_results() -> None:
    route = respx.get("https://clob.polymarket.com/markets").mock(
        return_value=httpx.Response(200, json=_CLOB_RESPONSE)
    )
    resolver = PolymarketTokenSideResolver()
    asyncio.run(resolver.resolve({"111", "222"}))
    asyncio.run(resolver.resolve({"111", "222"}))  # second call uses cache
    assert route.call_count == 1


@respx.mock
def test_resolver_defaults_to_yes_on_api_error() -> None:
    respx.get("https://clob.polymarket.com/markets").mock(
        return_value=httpx.Response(500, text="internal error")
    )
    resolver = PolymarketTokenSideResolver()
    result = asyncio.run(resolver.resolve({"999"}))
    assert result["999"] == "YES"


def test_row_to_wallet_trade_uses_side_map() -> None:
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=100,
        dune_client=_FakeDuneClient([]),
    )
    row = {
        "trade_id": "tx1",
        "market_id": "token_no",
        "entry_price": 0.4,
        "size": 10.0,
        "stake_usdc": 4.0,
        "outcome": "OPEN",
        "opened_at": "2024-01-01T00:00:00Z",
    }
    side_map: dict[str, Literal["YES", "NO"]] = {"token_no": "NO"}
    trade = scanner._row_to_wallet_trade("0xwallet", row, side_map)
    assert trade is not None
    assert trade.side == "NO"


def test_row_to_wallet_trade_falls_back_to_row_side() -> None:
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=100,
        dune_client=_FakeDuneClient([]),
    )
    row = {
        "trade_id": "tx2",
        "market_id": "token_yes",
        "side": "YES",
        "entry_price": 0.6,
        "size": 5.0,
        "stake_usdc": 3.0,
        "outcome": "OPEN",
        "opened_at": "2024-01-01T00:00:00Z",
    }
    trade = scanner._row_to_wallet_trade("0xwallet", row, side_map=None)
    assert trade is not None
    assert trade.side == "YES"


def test_row_to_wallet_profile_reads_roi_30d_and_roi_7d() -> None:
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=_FakeRepo(),
        top_traders_query_id=100,
        dune_client=_FakeDuneClient([]),
    )
    profile = scanner._row_to_wallet_profile(
        {
            "maker_address": "0xabc",
            "win_rate": 0.7,
            "roi_90d": 0.9,
            "roi_30d": 0.4,
            "roi_7d": 0.1,
            "total_trades": 42,
        }
    )

    assert profile.address == "0xabc"
    assert profile.roi_90d == pytest.approx(0.9)
    assert profile.roi_30d == pytest.approx(0.4)
    assert profile.roi_7d == pytest.approx(0.1)


def test_daily_rescan_backfills_roi_30d_and_roi_7d_for_existing_wallet() -> None:
    repo = _StatefulProfileRepo()
    dune_client = _FakeDuneClient(
        [
            [
                {
                    "maker_address": "0xabc",
                    "win_rate": 0.72,
                    "roi_90d": 1.1,
                    "roi_30d": 0.52,
                    "roi_7d": 0.18,
                    "total_trades": 30,
                }
            ]
        ]
    )
    scanner = DuneWalletScanner(
        dune_api_key="dummy",
        repo=repo,
        top_traders_query_id=7339503,
        dune_client=dune_client,
    )

    updated = asyncio.run(scanner.daily_rescan(limit=500))

    assert updated == ["0xabc"]
    assert repo.current["0xabc"]["roi_30d"] == pytest.approx(0.52)
    assert repo.current["0xabc"]["roi_7d"] == pytest.approx(0.18)


def test_extract_dune_error_message_from_payload() -> None:
    payload = {"error": {"type": "FAILED", "message": "invalid column maker_asset_id"}}
    message = _extract_dune_error_message(payload)
    assert message == "invalid column maker_asset_id"


def test_extract_dune_error_message_from_error_message_field() -> None:
    payload = {"error_message": "query timed out after 180s"}
    message = _extract_dune_error_message(payload)
    assert message == "query timed out after 180s"
