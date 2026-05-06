from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from boto3.dynamodb.conditions import Attr
import structlog

from src.config import settings
from src.db.engine import get_table

logger = structlog.get_logger()


OpenPositionCounter = Callable[[], int]


@dataclass(frozen=True)
class SignalApiLockState:
    enabled: bool
    locked: bool
    open_positions: int
    max_open_positions: int
    reason: str


def _resolve_max_open_positions(value: int | None = None) -> int:
    raw = value
    if raw is None:
        raw = getattr(settings, "max_concurrent_live_orders", 1)
    try:
        return max(int(raw), 1)
    except (TypeError, ValueError):
        return 1


def evaluate_signal_api_lock(
    *,
    open_position_count: int | None = None,
    counter: OpenPositionCounter | None = None,
    max_open_positions: int | None = None,
) -> SignalApiLockState:
    limit = _resolve_max_open_positions(max_open_positions)
    enabled = bool(getattr(settings, "signal_api_lock_enabled", False))
    if not enabled:
        return SignalApiLockState(
            enabled=False,
            locked=False,
            open_positions=max(int(open_position_count or 0), 0),
            max_open_positions=limit,
            reason="signal api lock disabled",
        )

    count = max(int(open_position_count or 0), 0)
    if counter is not None:
        try:
            count = max(count, max(int(counter()), 0))
        except Exception as exc:
            logger.warning("signal_api_lock.counter_failed", error=str(exc))

    locked = count >= limit
    if locked:
        reason = f"signal api lock active: open_positions={count} max_open_positions={limit}"
    else:
        reason = f"signal api lock idle: open_positions={count} max_open_positions={limit}"
    return SignalApiLockState(
        enabled=True,
        locked=locked,
        open_positions=count,
        max_open_positions=limit,
        reason=reason,
    )


def build_default_open_position_counter() -> OpenPositionCounter:
    counters: list[OpenPositionCounter] = []

    if bool(settings.paper_mode):
        counters.append(lambda: _count_open_positions_from_table("paper_positions"))
    else:
        counters.append(lambda: _count_open_positions_from_table("positions"))
        try:
            from src.gui.models.open_orders_fetcher import OpenOrdersFetcher

            fetcher = OpenOrdersFetcher.from_runtime_settings(settings)
        except Exception as exc:
            logger.warning("signal_api_lock.open_orders_fetcher_unavailable", error=str(exc))
            fetcher = None

        if fetcher is not None:
            counters.append(fetcher.fetch_open_order_count)

    def _count() -> int:
        best = 0
        for counter in counters:
            try:
                best = max(best, max(int(counter()), 0))
            except Exception as exc:
                logger.warning("signal_api_lock.counter_execution_failed", error=str(exc))
        return best

    return _count


def _count_open_positions_from_table(logical_name: str) -> int:
    try:
        table = get_table(logical_name)
        response = table.scan(FilterExpression=Attr("state").eq("OPEN"))
    except Exception as exc:
        logger.warning("signal_api_lock.table_scan_failed", table=logical_name, error=str(exc))
        return 0

    items = response.get("Items", [])
    if isinstance(items, list):
        return len(items)
    return 0
