from __future__ import annotations

import asyncio

import pytest

from src.btc_auto.wallet_copy.scanner import DuneWalletScanner


class _FakeRepo:
    def count_wallet_profiles(self) -> int:
        return 0

    def upsert_wallet_profile(self, profile) -> None:
        _ = profile

    def bulk_insert_wallet_trades(self, trades) -> None:
        _ = trades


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
