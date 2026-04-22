from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Iterable

from .query_models import PageSnapshot, SortDescriptor, TableFilter, TableQuery, clamp_page

WalletRow = dict[str, Any]
PositionRow = dict[str, Any]


def build_wallets_page(
    rows: Iterable[WalletRow],
    query: TableQuery,
    *,
    high_score_threshold: float = 70.0,
) -> PageSnapshot:
    filtered = _apply_wallet_filters(list(rows), query.filter, high_score_threshold=high_score_threshold)
    sorted_rows = _stable_sort(
        filtered,
        sort=tuple(query.sort) or _default_wallet_sort(),
        key_builders=_wallet_sort_keys(),
        fallback_key=lambda row: str(row.get("address") or ""),
    )
    return _to_snapshot(sorted_rows, query)


def build_positions_page(rows: Iterable[PositionRow], query: TableQuery) -> PageSnapshot:
    filtered = _apply_positions_filters(list(rows), query.filter)
    sorted_rows = _stable_sort(
        filtered,
        sort=tuple(query.sort) or _default_positions_sort(),
        key_builders=_positions_sort_keys(),
        fallback_key=lambda row: str(row.get("market_id") or "") + "|" + str(row.get("wallet") or ""),
    )
    return _to_snapshot(sorted_rows, query)


def _to_snapshot(rows: list[dict[str, Any]], query: TableQuery) -> PageSnapshot:
    total = len(rows)
    page_size = int(query.page_size)
    max_page = max(1, ((total - 1) // page_size) + 1) if total > 0 else 1
    page = min(clamp_page(query.page), max_page)
    start = (page - 1) * page_size
    end = start + page_size
    items = rows[start:end]
    has_more = end < total
    return PageSnapshot(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_more=has_more,
        sort=query.sort,
        filter=query.filter,
    )


def _apply_wallet_filters(
    rows: list[WalletRow],
    filter_state: TableFilter,
    *,
    high_score_threshold: float,
) -> list[WalletRow]:
    preset = str(filter_state.preset or "all").lower()
    if preset == "tracked":
        rows = [row for row in rows if bool(row.get("tracked"))]
    elif preset == "disqualified":
        rows = [row for row in rows if bool(row.get("disqualified"))]
    elif preset == "high_score":
        rows = [row for row in rows if _to_float(row.get("score")) >= high_score_threshold]

    search = str(filter_state.search or "").strip().lower()
    if not search:
        return rows

    def _matches(row: WalletRow) -> bool:
        fields = [
            row.get("address"),
            row.get("reason"),
            row.get("score"),
            row.get("win_rate"),
            row.get("roi_90d"),
            row.get("roi_30d"),
            row.get("roi_7d"),
            row.get("total_trades"),
            row.get("tracked"),
            row.get("disqualified"),
        ]
        text = " ".join(str(value or "") for value in fields).lower()
        return search in text

    return [row for row in rows if _matches(row)]


def _apply_positions_filters(rows: list[PositionRow], filter_state: TableFilter) -> list[PositionRow]:
    preset = str(filter_state.preset or "all").lower()
    if preset == "open":
        rows = [row for row in rows if str(row.get("status") or "").upper() in {"PENDING", "FILLED", "OPEN", "RUNNING"}]
    elif preset == "closed":
        rows = [row for row in rows if str(row.get("status") or "").upper() == "CLOSED"]
    elif preset == "unresolved":
        rows = [row for row in rows if str(row.get("status") or "").upper() == "UNRESOLVED"]

    search = str(filter_state.search or "").strip().lower()
    if not search:
        return rows

    def _matches(row: PositionRow) -> bool:
        fields = [
            row.get("market_id"),
            row.get("wallet"),
            row.get("side"),
            row.get("status"),
            row.get("stake_usdc"),
            row.get("pnl_usdc"),
            row.get("opened_at"),
            row.get("closes_at"),
        ]
        text = " ".join(str(value or "") for value in fields).lower()
        return search in text

    return [row for row in rows if _matches(row)]


def _stable_sort(
    rows: list[dict[str, Any]],
    *,
    sort: tuple[SortDescriptor, ...],
    key_builders: dict[str, Callable[[dict[str, Any]], Any]],
    fallback_key: Callable[[dict[str, Any]], Any],
) -> list[dict[str, Any]]:
    ordered = list(rows)
    ordered.sort(key=fallback_key)

    for descriptor in reversed(sort):
        key_builder = key_builders.get(descriptor.column)
        if key_builder is None:
            continue
        reverse = descriptor.direction == "desc"
        ordered.sort(key=key_builder, reverse=reverse)
    return ordered


def _wallet_sort_keys() -> dict[str, Callable[[WalletRow], Any]]:
    return {
        "address": lambda row: str(row.get("address") or ""),
        "score": lambda row: _to_float(row.get("score")),
        "win_rate": lambda row: _to_float(row.get("win_rate")),
        "roi_90d": lambda row: _to_float(row.get("roi_90d")),
        "roi_30d": lambda row: _to_float(row.get("roi_30d")),
        "roi_7d": lambda row: _to_float(row.get("roi_7d")),
        "total_trades": lambda row: _to_int(row.get("total_trades")),
        "tracked": lambda row: 1 if bool(row.get("tracked")) else 0,
        "disqualified": lambda row: 1 if bool(row.get("disqualified")) else 0,
        "reason": lambda row: str(row.get("reason") or ""),
    }


def _positions_sort_keys() -> dict[str, Callable[[PositionRow], Any]]:
    return {
        "market_id": lambda row: str(row.get("market_id") or ""),
        "side": lambda row: str(row.get("side") or ""),
        "stake_usdc": lambda row: _to_float(row.get("stake_usdc")),
        "wallet": lambda row: str(row.get("wallet") or ""),
        "status": lambda row: str(row.get("status") or ""),
        "opened_at": lambda row: _to_datetime(row.get("opened_at")),
        "closes_at": lambda row: _to_datetime(row.get("closes_at")),
        "pnl_usdc": lambda row: _to_float(row.get("pnl_usdc")),
    }


def _default_wallet_sort() -> tuple[SortDescriptor, ...]:
    return (
        SortDescriptor(column="tracked", direction="desc"),
        SortDescriptor(column="score", direction="desc"),
        SortDescriptor(column="win_rate", direction="desc"),
        SortDescriptor(column="roi_90d", direction="desc"),
        SortDescriptor(column="roi_30d", direction="desc"),
        SortDescriptor(column="roi_7d", direction="desc"),
    )


def _default_positions_sort() -> tuple[SortDescriptor, ...]:
    return (
        SortDescriptor(column="opened_at", direction="desc"),
        SortDescriptor(column="market_id", direction="asc"),
    )


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _to_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _to_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    if not text:
        return datetime.min
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return datetime.min
