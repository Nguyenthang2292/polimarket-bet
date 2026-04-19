from __future__ import annotations

from src.btc_auto.wallet_copy.pagination import build_positions_page, build_wallets_page
from src.btc_auto.wallet_copy.query_models import SortDescriptor, TableFilter, TableQuery


def test_build_wallets_page_applies_search_preset_and_sort_stably() -> None:
    rows = [
        {
            "address": "0x-b",
            "score": 70.0,
            "win_rate": 0.50,
            "roi_90d": 0.10,
            "total_trades": 10,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x-a",
            "score": 70.0,
            "win_rate": 0.55,
            "roi_90d": 0.20,
            "total_trades": 12,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x-c",
            "score": 92.0,
            "win_rate": 0.60,
            "roi_90d": 0.30,
            "total_trades": 18,
            "tracked": False,
            "disqualified": True,
            "reason": "risk",
        },
    ]
    query = TableQuery(
        page=1,
        page_size=10,
        sort=(
            SortDescriptor(column="score", direction="desc"),
            SortDescriptor(column="address", direction="asc"),
        ),
        filter=TableFilter(search="0x", preset="tracked"),
    )

    snapshot = build_wallets_page(rows, query)

    assert snapshot.total == 2
    assert [item["address"] for item in snapshot.items] == ["0x-a", "0x-b"]
    assert snapshot.page == 1
    assert snapshot.page_size == 10
    assert snapshot.has_more is False


def test_build_wallets_page_computes_has_more_and_clamps_page() -> None:
    rows = [
        {
            "address": f"0x-{index}",
            "score": float(index),
            "win_rate": 0.5,
            "roi_90d": 0.1,
            "total_trades": index,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        }
        for index in range(5)
    ]
    query = TableQuery(page=99, page_size=2, filter=TableFilter(search="", preset="all"))

    snapshot = build_wallets_page(rows, query)

    assert snapshot.total == 5
    assert snapshot.page == 3
    assert len(snapshot.items) == 1
    assert snapshot.has_more is False


def test_build_wallets_page_supports_roi_30d_and_roi_7d_sort() -> None:
    rows = [
        {
            "address": "0x-a",
            "score": 10.0,
            "win_rate": 0.5,
            "roi_90d": 0.1,
            "roi_30d": 0.3,
            "roi_7d": 0.01,
            "total_trades": 10,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x-b",
            "score": 11.0,
            "win_rate": 0.5,
            "roi_90d": 0.2,
            "roi_30d": 0.3,
            "roi_7d": 0.05,
            "total_trades": 11,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x-c",
            "score": 12.0,
            "win_rate": 0.5,
            "roi_90d": 0.3,
            "roi_30d": 0.1,
            "roi_7d": 0.90,
            "total_trades": 12,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
    ]
    query = TableQuery(
        page=1,
        page_size=10,
        sort=(
            SortDescriptor(column="roi_30d", direction="desc"),
            SortDescriptor(column="roi_7d", direction="asc"),
        ),
        filter=TableFilter(search="", preset="all"),
    )

    snapshot = build_wallets_page(rows, query)

    assert [item["address"] for item in snapshot.items] == ["0x-a", "0x-b", "0x-c"]


def test_build_wallets_page_default_sort_uses_roi_30d_then_roi_7d() -> None:
    rows = [
        {
            "address": "0x-c",
            "score": 90.0,
            "win_rate": 0.8,
            "roi_90d": 0.5,
            "roi_30d": 0.2,
            "roi_7d": 0.20,
            "total_trades": 30,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x-b",
            "score": 90.0,
            "win_rate": 0.8,
            "roi_90d": 0.5,
            "roi_30d": 0.2,
            "roi_7d": 0.10,
            "total_trades": 30,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x-a",
            "score": 90.0,
            "win_rate": 0.8,
            "roi_90d": 0.5,
            "roi_30d": 0.3,
            "roi_7d": 0.05,
            "total_trades": 30,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
    ]
    query = TableQuery(
        page=1,
        page_size=10,
        sort=(),
        filter=TableFilter(search="", preset="all"),
    )

    snapshot = build_wallets_page(rows, query)

    assert [item["address"] for item in snapshot.items] == ["0x-a", "0x-c", "0x-b"]


def test_build_wallets_page_search_matches_roi_30d_and_roi_7d_fields() -> None:
    rows = [
        {
            "address": "0x-a",
            "score": 80.0,
            "win_rate": 0.7,
            "roi_90d": 0.4,
            "roi_30d": 0.33,
            "roi_7d": 0.07,
            "total_trades": 20,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x-b",
            "score": 79.0,
            "win_rate": 0.7,
            "roi_90d": 0.4,
            "roi_30d": 0.11,
            "roi_7d": 0.03,
            "total_trades": 20,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
    ]
    query = TableQuery(
        page=1,
        page_size=10,
        filter=TableFilter(search="0.33", preset="all"),
    )

    snapshot = build_wallets_page(rows, query)

    assert snapshot.total == 1
    assert snapshot.items[0]["address"] == "0x-a"


def test_build_positions_page_applies_open_preset_and_search() -> None:
    rows = [
        {
            "market_id": "m1",
            "wallet": "0x1",
            "side": "YES",
            "status": "PENDING",
            "stake_usdc": 10,
            "pnl_usdc": 1.0,
            "opened_at": "2026-01-01T01:00:00+00:00",
            "closes_at": "2026-01-01T02:00:00+00:00",
        },
        {
            "market_id": "m2",
            "wallet": "0x2",
            "side": "NO",
            "status": "CLOSED",
            "stake_usdc": 9,
            "pnl_usdc": -1.0,
            "opened_at": "2026-01-01T01:00:00+00:00",
            "closes_at": "2026-01-01T02:00:00+00:00",
        },
        {
            "market_id": "m3",
            "wallet": "0x3",
            "side": "YES",
            "status": "UNRESOLVED",
            "stake_usdc": 7,
            "pnl_usdc": None,
            "opened_at": "2026-01-01T01:00:00+00:00",
            "closes_at": "2026-01-01T02:00:00+00:00",
        },
    ]
    query = TableQuery(
        page=1,
        page_size=10,
        filter=TableFilter(search="m1", preset="open"),
    )

    snapshot = build_positions_page(rows, query)

    assert snapshot.total == 1
    assert [item["market_id"] for item in snapshot.items] == ["m1"]


def test_build_positions_page_supports_stable_multi_sort() -> None:
    rows = [
        {
            "market_id": "m2",
            "wallet": "0x2",
            "side": "NO",
            "status": "PENDING",
            "stake_usdc": 8,
            "pnl_usdc": 0.2,
            "opened_at": "2026-01-01T01:00:00+00:00",
            "closes_at": "2026-01-01T02:00:00+00:00",
        },
        {
            "market_id": "m1",
            "wallet": "0x1",
            "side": "YES",
            "status": "PENDING",
            "stake_usdc": 12,
            "pnl_usdc": 1.2,
            "opened_at": "2026-01-01T01:00:00+00:00",
            "closes_at": "2026-01-01T03:00:00+00:00",
        },
        {
            "market_id": "m3",
            "wallet": "0x3",
            "side": "YES",
            "status": "PENDING",
            "stake_usdc": 12,
            "pnl_usdc": 0.7,
            "opened_at": "2026-01-01T01:00:00+00:00",
            "closes_at": "2026-01-01T04:00:00+00:00",
        },
    ]
    query = TableQuery(
        page=1,
        page_size=2,
        sort=(
            SortDescriptor(column="stake_usdc", direction="desc"),
            SortDescriptor(column="market_id", direction="asc"),
        ),
        filter=TableFilter(search="", preset="all"),
    )

    snapshot = build_positions_page(rows, query)

    assert snapshot.total == 3
    assert snapshot.has_more is True
    assert [item["market_id"] for item in snapshot.items] == ["m1", "m3"]
