from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import structlog

from src.execution.clob_client import CLOBClient, CLOBError, OrderResult
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError, SignedOrderBuilder
from src.execution.wallet_position_provider import WalletPosition
from src.gui.event_bus import AppEventBus

logger = structlog.get_logger()


@dataclass(slots=True)
class PositionCloseResult:
    token_id: str
    success: bool
    retry_count: int
    order_id: str | None = None
    status: str | None = None
    fill_price: float | None = None
    fill_size: float | None = None
    ref_price: float | None = None
    limit_price: float | None = None
    error: str | None = None


class MarketCloseExecutor:
    """Close a wallet position with FOK-only order placement and retry."""

    def __init__(
        self,
        *,
        clob_client: CLOBClient,
        order_builder: SignedOrderBuilder,
        event_bus: AppEventBus | None = None,
        slippage_pct: float = 2.0,
        max_retries: int = 3,
        retry_backoff_sec: float = 1.0,
    ) -> None:
        self._clob_client = clob_client
        self._order_builder = order_builder
        self._event_bus = event_bus
        self._slippage_pct = 0.0
        self._max_retries = 1
        self._retry_backoff_sec = 0.1
        self.update_config(
            slippage_pct=slippage_pct,
            max_retries=max_retries,
            retry_backoff_sec=retry_backoff_sec,
        )

    def update_config(
        self,
        *,
        slippage_pct: float | None = None,
        max_retries: int | None = None,
        retry_backoff_sec: float | None = None,
    ) -> None:
        if slippage_pct is not None:
            self._slippage_pct = self._normalize_float(slippage_pct, default=2.0, minimum=0.0, maximum=100.0)
        if max_retries is not None:
            self._max_retries = self._normalize_int(max_retries, default=3, minimum=1, maximum=20)
        if retry_backoff_sec is not None:
            self._retry_backoff_sec = self._normalize_float(retry_backoff_sec, default=1.0, minimum=0.1, maximum=60.0)

    async def close_position(self, position: WalletPosition) -> PositionCloseResult:
        token_id = str(position.token_id or "").strip()
        qty = float(position.net_qty or 0.0)
        if not token_id:
            return PositionCloseResult(token_id="-", success=False, retry_count=0, error="missing token_id")
        if qty <= 0:
            return PositionCloseResult(token_id=token_id, success=False, retry_count=0, error="position size must be > 0")

        ref_price = self._pick_reference_price(position)
        if ref_price is None or ref_price <= 0:
            return PositionCloseResult(
                token_id=token_id,
                success=False,
                retry_count=0,
                ref_price=ref_price,
                error="missing valid reference price",
            )

        limit_price = max(ref_price * (1.0 - self._slippage_pct / 100.0), 0.0001)

        last_error: str | None = None
        for attempt in range(1, self._max_retries + 1):
            self._publish_log(
                f"Close attempt {attempt}/{self._max_retries} for token={token_id} qty={qty:.6f} ref={ref_price:.4f} limit={limit_price:.4f}",
                level="info",
            )
            try:
                signed_order = self._order_builder.build_limit_order(
                    LimitOrderRequest(
                        token_id=token_id,
                        side="SELL",
                        price=limit_price,
                        size=qty,
                    )
                )
                result = await self._clob_client.post_signed_order(
                    signed_order,
                    order_type="FOK",
                    post_only=False,
                )
            except (OrderBuilderError, CLOBError, Exception) as exc:
                last_error = str(exc)
                logger.warning(
                    "tp_position.close_attempt_exception",
                    token_id=token_id,
                    attempt=attempt,
                    error=last_error,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_backoff_sec * attempt)
                    continue
                return PositionCloseResult(
                    token_id=token_id,
                    success=False,
                    retry_count=attempt,
                    ref_price=ref_price,
                    limit_price=limit_price,
                    error=last_error,
                )

            close_result = self._build_result(
                token_id=token_id,
                attempt=attempt,
                ref_price=ref_price,
                limit_price=limit_price,
                result=result,
            )
            if close_result.success:
                if result.status == "DRY_RUN":
                    self._publish_log("DRY RUN - order not sent.", level="info")
                return close_result

            last_error = close_result.error
            logger.warning(
                "tp_position.close_attempt_failed",
                token_id=token_id,
                attempt=attempt,
                error=last_error,
            )
            if attempt < self._max_retries:
                await asyncio.sleep(self._retry_backoff_sec * attempt)

        return PositionCloseResult(
            token_id=token_id,
            success=False,
            retry_count=self._max_retries,
            ref_price=ref_price,
            limit_price=limit_price,
            error=last_error or "close failed",
        )

    @staticmethod
    def _pick_reference_price(position: WalletPosition) -> float | None:
        for raw in (position.best_bid, position.mark_price, position.best_ask):
            if raw is None:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if value > 0:
                return value
        return None

    @staticmethod
    def _normalize_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = default
        return max(minimum, min(parsed, maximum))

    @staticmethod
    def _normalize_float(value: Any, *, default: float, minimum: float, maximum: float) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            parsed = default
        return max(minimum, min(parsed, maximum))

    def _build_result(
        self,
        *,
        token_id: str,
        attempt: int,
        ref_price: float,
        limit_price: float,
        result: OrderResult,
    ) -> PositionCloseResult:
        success = bool(result.success)
        if not success:
            error = str(result.error or "order rejected").strip() or "order rejected"
            return PositionCloseResult(
                token_id=token_id,
                success=False,
                retry_count=attempt,
                order_id=result.order_id,
                status=result.status,
                fill_price=result.fill_price,
                fill_size=result.fill_size,
                ref_price=ref_price,
                limit_price=limit_price,
                error=error,
            )

        self._publish_log(
            f"Close success token={token_id} order_id={result.order_id} status={result.status or '-'}",
            level="info",
        )
        return PositionCloseResult(
            token_id=token_id,
            success=True,
            retry_count=attempt,
            order_id=result.order_id,
            status=result.status,
            fill_price=result.fill_price,
            fill_size=result.fill_size,
            ref_price=ref_price,
            limit_price=limit_price,
            error=None,
        )

    def _publish_log(self, message: str, *, level: str) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "LOG_LINE",
            {
                "scope": "take_profit_position",
                "source": "market_close_executor",
                "level": level,
                "message": message,
            },
        )
