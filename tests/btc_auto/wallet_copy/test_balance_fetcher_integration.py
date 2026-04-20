from __future__ import annotations

import os
import time

import pytest

from src.btc_auto.wallet_copy.balance_fetcher import BalanceFetcher


pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DEFAULT_INTEGRATION_RPC_URL = "https://polygon-bor-rpc.publicnode.com"
KNOWN_WHALE_WITH_BALANCE = "0x6db8383d616f5a2bfd3d8f3e073fc33d7783b4c1"
ZERO_BALANCE_ADDR = "0x0000000000000000000000000000000000000000"


def _should_run_integration() -> bool:
    return str(os.getenv("WCOPY_RUN_INTEGRATION", "0")).strip() == "1"


def _rpc_url() -> str:
    return str(os.getenv("POLYGON_RPC_URL", DEFAULT_INTEGRATION_RPC_URL)).strip()


def _whale_addr() -> str:
    return str(os.getenv("WCOPY_KNOWN_WHALE_ADDRESS", KNOWN_WHALE_WITH_BALANCE)).strip()


async def test_real_source_wallet_balance_is_positive() -> None:
    if not _should_run_integration():
        pytest.skip("Set WCOPY_RUN_INTEGRATION=1 to run integration tests")

    fetcher = BalanceFetcher(polygon_rpc_url=_rpc_url())
    value = await fetcher.get_usdc_balance(_whale_addr())

    assert value is not None
    assert value > 0.0


async def test_real_source_wallet_balance_is_float() -> None:
    if not _should_run_integration():
        pytest.skip("Set WCOPY_RUN_INTEGRATION=1 to run integration tests")

    fetcher = BalanceFetcher(polygon_rpc_url=_rpc_url())
    value = await fetcher.get_usdc_balance(_whale_addr())

    assert isinstance(value, float)


async def test_real_zero_balance_address_returns_0() -> None:
    if not _should_run_integration():
        pytest.skip("Set WCOPY_RUN_INTEGRATION=1 to run integration tests")

    fetcher = BalanceFetcher(polygon_rpc_url=_rpc_url())
    value = await fetcher.get_usdc_balance(ZERO_BALANCE_ADDR)

    assert value == 0.0


async def test_real_our_funder_address_returns_float() -> None:
    if not _should_run_integration():
        pytest.skip("Set WCOPY_RUN_INTEGRATION=1 to run integration tests")

    funder = str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip()
    if not funder:
        pytest.skip("POLYMARKET_FUNDER_ADDRESS is not set")

    fetcher = BalanceFetcher(polygon_rpc_url=_rpc_url())
    value = await fetcher.get_usdc_balance(funder)

    assert isinstance(value, float)
    assert value >= 0.0


async def test_real_polygon_rpc_responds_within_timeout() -> None:
    if not _should_run_integration():
        pytest.skip("Set WCOPY_RUN_INTEGRATION=1 to run integration tests")

    fetcher = BalanceFetcher(polygon_rpc_url=_rpc_url(), timeout_sec=5.0)
    started = time.perf_counter()
    value = await fetcher.get_usdc_balance(_whale_addr())
    elapsed = time.perf_counter() - started

    assert value is not None
    assert elapsed < 5.5


async def test_bad_rpc_url_returns_none() -> None:
    if not _should_run_integration():
        pytest.skip("Set WCOPY_RUN_INTEGRATION=1 to run integration tests")

    fetcher = BalanceFetcher(polygon_rpc_url="https://not-a-real-rpc.invalid", timeout_sec=1.0)
    value = await fetcher.get_usdc_balance(_whale_addr())
    assert value is None


async def test_two_different_wallets_different_balances() -> None:
    if not _should_run_integration():
        pytest.skip("Set WCOPY_RUN_INTEGRATION=1 to run integration tests")

    fetcher = BalanceFetcher(polygon_rpc_url=_rpc_url())
    whale_balance = await fetcher.get_usdc_balance(_whale_addr())
    zero_balance = await fetcher.get_usdc_balance(ZERO_BALANCE_ADDR)

    assert whale_balance is not None
    assert zero_balance is not None
    assert whale_balance != zero_balance
