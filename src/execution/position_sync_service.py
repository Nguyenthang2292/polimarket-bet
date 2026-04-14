from __future__ import annotations

from decimal import Decimal
import threading
from types import SimpleNamespace
from typing import Any, Protocol, cast
import structlog

from src.config import settings
from src.db.engine import get_table
from src.events.schemas import utc_now

logger = structlog.get_logger()


class OpenOrdersFetcherLike(Protocol):
    last_fetch_failed: bool

    def is_configured(self) -> bool: ...

    def fetch_open_orders(self) -> list[dict[str, Any]]: ...


class TradesReaderLike(Protocol):
    last_fetch_failed: bool

    def fetch_trades(self) -> list[dict[str, Any]]: ...


class DynamoReaderLike(Protocol):
    def get_account_balance_allowance(self) -> dict[str, Any] | None: ...


class MartingaleSessionManagerLike(Protocol):
    def on_position_closed(
        self,
        position: Any,
        bankroll: float,
        base_stake: float,
        auto_ctx: Any | None = None,
    ) -> None: ...


class PositionSyncService:
    def __init__(
        self,
        *,
        open_orders_fetcher: OpenOrdersFetcherLike,
        trades_reader: TradesReaderLike,
        dynamo_reader: DynamoReaderLike,
        martingale_manager: MartingaleSessionManagerLike | None = None,
        poll_seconds: float = 60.0,
    ) -> None:
        self._open_orders_fetcher = open_orders_fetcher
        self._trades_reader = trades_reader
        self._dynamo_reader = dynamo_reader
        self._martingale_manager = martingale_manager
        self._poll_seconds = max(float(poll_seconds), 0.1)
        self._positions_table = get_table("positions")
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="position-sync-service",
        )
        self._thread.start()
        logger.info("position_sync.started", poll_seconds=self._poll_seconds)

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        logger.info("position_sync.stopped")

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                closed_count = self._reconcile_cycle()
                logger.debug("position_sync.cycle_complete", closed_count=closed_count)
            except Exception as exc:
                logger.warning("position_sync.cycle_failed", error=str(exc))
            self._stop_event.wait(timeout=self._poll_seconds)

    def _reconcile_cycle(self) -> int:
        open_positions = self._scan_open_positions()
        if not open_positions:
            return 0

        if not self._open_orders_fetcher.is_configured():
            logger.warning("position_sync.skip_not_configured")
            return 0

        try:
            live_orders = self._open_orders_fetcher.fetch_open_orders()
        except Exception as exc:
            logger.warning("position_sync.live_orders_failed", error=str(exc))
            return 0

        if self._open_orders_fetcher.last_fetch_failed:
            logger.warning("position_sync.live_orders_error")
            return 0

        live_order_ids = {_extract_order_id(order) for order in live_orders}
        live_order_ids = {order_id for order_id in live_order_ids if order_id}

        trades = self._trades_reader.fetch_trades()
        if self._trades_reader.last_fetch_failed:
            logger.warning("position_sync.trades_error")
            return 0

        closed_count = 0
        for position in open_positions:
            order_id = _extract_order_id(position)
            if not order_id:
                continue
            if order_id in live_order_ids:
                continue

            realized_pnl = _calculate_realized_pnl(order_id, trades)
            position_closed = self._close_position_in_db(position=position, realized_pnl=realized_pnl)
            if not position_closed:
                continue

            closed_count += 1
            if not settings.martingale_enabled:
                continue
            if self._martingale_manager is None:
                continue

            bankroll = self._resolve_bankroll()
            self._trigger_martingale(position=position, realized_pnl=realized_pnl, bankroll=bankroll)

        return closed_count

    def _scan_open_positions(self) -> list[dict[str, Any]]:
        try:
            response: dict[str, Any] = self._positions_table.scan(
                FilterExpression="#state = :open",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={":open": "OPEN"},
            )
        except Exception as exc:
            logger.warning("position_sync.scan_failed", error=str(exc))
            return []

        items_raw: Any = response.get("Items", [])
        if not isinstance(items_raw, list):
            return []
        items_list = cast(list[Any], items_raw)

        normalized: list[dict[str, Any]] = []
        for item in items_list:
            if isinstance(item, dict):
                item_map = cast(dict[Any, Any], item)
                normalized_item: dict[str, Any] = {}
                for key, value in item_map.items():
                    normalized_item[str(key)] = value
                normalized.append(normalized_item)
        return normalized

    def _close_position_in_db(self, position: dict[str, Any], realized_pnl: float) -> bool:
        market_id = str(position.get("market_id") or "").strip()
        order_id = _extract_order_id(position)
        pk = str(position.get("pk") or f"POSITION#{market_id}")
        sk = str(position.get("sk") or f"ORDER#{order_id}")

        if not pk or not sk:
            logger.warning("position_sync.missing_keys", market_id=market_id, order_id=order_id)
            return False

        try:
            self._positions_table.update_item(
                Key={"pk": pk, "sk": sk},
                UpdateExpression="SET #state = :closed, realized_pnl = :pnl, closed_at = :closed_at",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={
                    ":closed": "CLOSED",
                    ":pnl": Decimal(str(realized_pnl)),
                    ":closed_at": utc_now().isoformat(),
                    ":open": "OPEN",
                },
                ConditionExpression="#state = :open",
            )
        except Exception as exc:
            error_code = _extract_client_error_code(exc)
            if error_code == "ConditionalCheckFailedException":
                logger.debug(
                    "position_sync.close_skipped_already_closed",
                    market_id=market_id,
                    order_id=order_id,
                )
                return False
            logger.warning(
                "position_sync.close_failed",
                market_id=market_id,
                order_id=order_id,
                error=str(exc),
            )
            return False

        logger.info(
            "position_sync.position_closed",
            market_id=market_id,
            order_id=order_id,
            realized_pnl=realized_pnl,
        )
        return True

    def _trigger_martingale(self, position: dict[str, Any], realized_pnl: float, bankroll: float) -> None:
        if self._martingale_manager is None:
            return

        position_id = str(position.get("position_id") or _extract_order_id(position) or position.get("market_id") or "")
        if not position_id:
            position_id = "unknown-position"

        base_stake = _resolve_base_stake()
        closed_position = SimpleNamespace(realized_pnl=float(realized_pnl), position_id=position_id)
        try:
            self._martingale_manager.on_position_closed(
                closed_position,
                float(bankroll),
                float(base_stake),
            )
            logger.info(
                "position_sync.martingale_triggered",
                position_id=position_id,
                realized_pnl=realized_pnl,
                bankroll=bankroll,
                base_stake=base_stake,
            )
        except Exception as exc:
            logger.warning(
                "position_sync.martingale_trigger_failed",
                position_id=position_id,
                error=str(exc),
            )

    def _resolve_bankroll(self) -> float:
        fallback = float(getattr(settings, "paper_starting_bankroll", 1000.0))
        try:
            payload = self._dynamo_reader.get_account_balance_allowance()
        except Exception as exc:
            logger.warning("position_sync.bankroll_fetch_failed", error=str(exc))
            return fallback

        if isinstance(payload, dict):
            raw_balance = payload.get("account_balance")
            parsed = _safe_float(raw_balance)
            if parsed is not None and parsed > 0:
                return parsed
        return fallback


def _extract_order_id(item: dict[str, Any]) -> str:
    for key in ("order_id", "orderID", "id"):
        value = item.get(key)
        if value is None:
            continue
        order_id = str(value).strip()
        if order_id:
            return order_id
    return ""


def _calculate_realized_pnl(order_id: str, trades: list[dict[str, Any]]) -> float:
    needle = str(order_id or "").strip()
    if not needle:
        return 0.0

    pnl = 0.0
    matched = False
    for trade in trades:
        trade_order_id = _extract_order_id(trade)
        if trade_order_id != needle:
            continue

        side = str(trade.get("side") or "").strip().upper()
        price = _safe_float(trade.get("price"))
        size = _safe_float(trade.get("size"))
        if price is None or size is None:
            continue

        matched = True
        contribution = price * size
        if side == "BUY":
            pnl -= contribution
        elif side == "SELL":
            pnl += contribution

    if not matched:
        return 0.0
    return float(pnl)


def _extract_client_error_code(exc: Exception) -> str:
    response: Any = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return ""
    response_map = cast(dict[str, Any], response)
    error_payload = response_map.get("Error")
    if not isinstance(error_payload, dict):
        return ""
    error_map = cast(dict[str, Any], error_payload)
    code = error_map.get("Code")
    if code is None:
        return ""
    return str(code)


def _resolve_base_stake() -> float:
    starting_bankroll = _safe_float(getattr(settings, "paper_starting_bankroll", 1000.0)) or 1000.0
    max_stake_trade_pct = _safe_float(getattr(settings, "max_stake_trade_pct", None))
    if max_stake_trade_pct is None:
        max_stake_trade_pct = 10.0
    base_stake = starting_bankroll * (max_stake_trade_pct / 100.0)
    if base_stake <= 0:
        return 10.0
    return float(base_stake)


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
