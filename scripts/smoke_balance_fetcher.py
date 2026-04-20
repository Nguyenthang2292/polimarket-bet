from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.btc_auto.wallet_copy.balance_fetcher import BalanceFetcher

DEFAULT_RPC_URL = "https://polygon-bor-rpc.publicnode.com"
DEFAULT_WHALE_ADDRESS = "0x6db8383d616f5a2bfd3d8f3e073fc33d7783b4c1"
ZERO_BALANCE_ADDR = "0x0000000000000000000000000000000000000000"


async def _run() -> int:
    load_dotenv()

    rpc_url = str(os.getenv("POLYGON_RPC_URL", DEFAULT_RPC_URL)).strip()
    fetcher = BalanceFetcher(polygon_rpc_url=rpc_url)

    source_wallet = str(os.getenv("WCOPY_SMOKE_SOURCE_ADDRESS", DEFAULT_WHALE_ADDRESS)).strip()

    funder_wallet = str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip()
    addresses: list[tuple[str, str]] = [
        ("source", source_wallet),
        ("zero", ZERO_BALANCE_ADDR),
    ]
    if funder_wallet:
        addresses.append(("funder", funder_wallet))

    print(f"rpc_url={rpc_url}")
    exit_code = 0
    observed: dict[str, float] = {}

    for label, address in addresses:
        balance = await fetcher.get_usdc_balance(address)
        if balance is None:
            exit_code = 1
            print(f"{label}: {address} -> ERROR")
            continue
        observed[label] = float(balance)
        print(f"{label}: {address} -> {balance:.6f} USDC")

    source_balance = observed.get("source")
    if source_balance is None or source_balance <= 0.0:
        print("ASSERT FAIL: source wallet should have > 0 USDC for whale smoke check")
        exit_code = 1

    zero_balance = observed.get("zero")
    if zero_balance is None or zero_balance != 0.0:
        print("ASSERT FAIL: zero wallet should return exactly 0.0 USDC")
        exit_code = 1

    funder_balance = observed.get("funder")
    if funder_wallet and funder_balance is None:
        print("ASSERT FAIL: funder wallet should parse into float")
        exit_code = 1

    return exit_code


def main() -> int:
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
