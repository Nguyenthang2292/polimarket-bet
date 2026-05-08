from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from datetime import datetime, timezone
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
    t_submit_ack: str | None = None
    t_first_fill: str | None = None
    t_full_fill: str | None = None
    idempotency_key: str | None = None
    stale_quote_used: bool = False


class MarketCloseExecutor:
    """Close a wallet position with market-like fallback execution."""

    def __init__(
        self,
        *,
        clob_client: CLOBClient,
        order_builder: SignedOrderBuilder,
        event_bus: AppEventBus | None = None,
        slippage_pct: float = 2.0,
        max_retries: int = 3,
        retry_backoff_sec: float = 1.0,
        fill_wait_timeout_sec: float = 3.0,
        fill_poll_interval_sec: float = 0.25,
        cancel_open_orders_before_close: bool = True,
        pre_close_settle_sec: float = 0.3,
    ) -> None:
        self._clob_client = clob_client
        self._order_builder = order_builder
        self._event_bus = event_bus
        self._cancel_open_orders_before_close = bool(cancel_open_orders_before_close)
        self._pre_close_settle_sec = max(0.0, float(pre_close_settle_sec))
        self._slippage_pct = 0.0
        self._max_retries = 1
        self._retry_backoff_sec = 0.1
        self._fill_wait_timeout_sec = self._normalize_float(
            fill_wait_timeout_sec,
            default=3.0,
            minimum=0.5,
            maximum=30.0,
        )
        self._fill_poll_interval_sec = self._normalize_float(
            fill_poll_interval_sec,
            default=0.25,
            minimum=0.05,
            maximum=5.0,
        )
        self.update_config(
            slippage_pct=slippage_pct,
            max_retries=max_retries,
            retry_backoff_sec=retry_backoff_sec,
        )

        # Retry/fallback policy for close execution:
        # 1) FOK with progressive slippage
        # 2) IOC fallback
        # 3) Chunked IOC fallback
        self._fok_retry_before_ioc = 2
        self._chunk_count = 4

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

    async def close_position(
        self,
        position: WalletPosition,
        *,
        idempotency_key: str | None = None,
        stale_quote_used: bool = False,
        override_qty: float | None = None,
    ) -> PositionCloseResult:
        token_id = str(position.token_id or "").strip()
        qty = float(override_qty) if override_qty is not None else float(position.net_qty or 0.0)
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

        if self._cancel_open_orders_before_close:
            await self._run_pre_close_cancel(token_id)

        attempt = 0
        last_failure: PositionCloseResult | None = None
        attempt_budget = max(1, int(self._max_retries))

        fok_attempts = max(1, min(self._fok_retry_before_ioc, attempt_budget))
        for fok_idx in range(1, fok_attempts + 1):
            attempt += 1
            close_result = await self._submit_close_attempt(
                token_id=token_id,
                qty=qty,
                ref_price=ref_price,
                order_type="FOK",
                attempt=attempt,
                slippage_multiplier=float(fok_idx),
                idempotency_key=self._derive_idempotency_key(idempotency_key, f"fok{fok_idx}"),
                stale_quote_used=stale_quote_used,
            )
            if close_result.success:
                return close_result
            last_failure = close_result

        if attempt >= attempt_budget:
            return last_failure if last_failure is not None else PositionCloseResult(
                token_id=token_id,
                success=False,
                retry_count=attempt,
                ref_price=ref_price,
                error="close attempt budget exhausted",
                stale_quote_used=bool(stale_quote_used),
            )

        self._publish_log(
            (
                "FOK fallback exhausted; trying IOC "
                f"token={token_id} qty={qty:.6f} last_error={str(last_failure.error or '-') if last_failure else '-'}"
            ),
            level="warning",
        )

        attempt += 1
        ioc_result = await self._submit_close_attempt(
            token_id=token_id,
            qty=qty,
            ref_price=ref_price,
            order_type="IOC",
            attempt=attempt,
            slippage_multiplier=float(fok_attempts + 1),
            idempotency_key=self._derive_idempotency_key(idempotency_key, "ioc"),
            stale_quote_used=stale_quote_used,
        )
        if ioc_result.success:
            return ioc_result
        last_failure = ioc_result

        if attempt >= attempt_budget:
            return ioc_result

        ioc_filled_qty = min(self._filled_size(ioc_result.fill_size), qty)
        remaining_after_ioc = max(qty - ioc_filled_qty, 0.0)
        if remaining_after_ioc <= 1e-6:
            return ioc_result

        chunk_attempt_budget = max(attempt_budget - attempt, 0)
        if chunk_attempt_budget <= 0:
            return ioc_result

        self._publish_log(
            (
                "IOC fallback failed; trying chunked close "
                f"token={token_id} qty={remaining_after_ioc:.6f} chunks={min(self._chunk_count, chunk_attempt_budget)}"
            ),
            level="warning",
        )

        chunk_result = await self._submit_chunked_close(
            token_id=token_id,
            qty=remaining_after_ioc,
            total_target_qty=qty,
            ref_price=ref_price,
            start_attempt=attempt,
            base_idempotency_key=idempotency_key,
            stale_quote_used=stale_quote_used,
            start_slippage_multiplier=float(fok_attempts + 2),
            max_chunk_attempts=chunk_attempt_budget,
            seed_filled_qty=ioc_filled_qty,
            seed_weighted_fill_notional=(
                float(ioc_result.fill_price) * ioc_filled_qty
                if ioc_result.fill_price is not None and ioc_filled_qty > 0
                else 0.0
            ),
            seed_missing_fill_price=bool(ioc_filled_qty > 0 and ioc_result.fill_price is None),
            seed_submit_ack=ioc_result.t_submit_ack,
            seed_first_fill=ioc_result.t_first_fill,
            seed_last_order_id=ioc_result.order_id,
        )
        if chunk_result.success:
            return chunk_result

        return chunk_result

    async def _submit_chunked_close(
        self,
        *,
        token_id: str,
        qty: float,
        total_target_qty: float,
        ref_price: float,
        start_attempt: int,
        base_idempotency_key: str | None,
        stale_quote_used: bool,
        start_slippage_multiplier: float,
        max_chunk_attempts: int,
        seed_filled_qty: float,
        seed_weighted_fill_notional: float,
        seed_missing_fill_price: bool,
        seed_submit_ack: str | None,
        seed_first_fill: str | None,
        seed_last_order_id: str | None,
    ) -> PositionCloseResult:
        remaining = float(qty)
        total_filled = max(0.0, float(seed_filled_qty))
        attempts = int(start_attempt)
        first_ack: str | None = seed_submit_ack
        first_fill: str | None = seed_first_fill
        last_order_id: str | None = seed_last_order_id
        weighted_fill_notional = max(0.0, float(seed_weighted_fill_notional))
        missing_fill_price = bool(seed_missing_fill_price)
        last_error = "chunked close did not fill any quantity"
        planned_chunks = max(1, min(self._chunk_count, max_chunk_attempts))

        for chunk_idx in range(1, planned_chunks + 1):
            if remaining <= 1e-6:
                break

            # Keep chunk sizes even for better fill predictability; flush remainder on last chunk.
            chunk_qty = remaining if chunk_idx == planned_chunks else max(remaining / float(planned_chunks - chunk_idx + 1), 1e-6)
            chunk_qty = min(chunk_qty, remaining)

            attempts += 1
            chunk_result = await self._submit_close_attempt(
                token_id=token_id,
                qty=chunk_qty,
                ref_price=ref_price,
                order_type="IOC",
                attempt=attempts,
                slippage_multiplier=float(start_slippage_multiplier + (chunk_idx - 1)),
                idempotency_key=self._derive_idempotency_key(base_idempotency_key, f"chunk{chunk_idx}"),
                stale_quote_used=stale_quote_used,
            )

            if first_ack is None and chunk_result.t_submit_ack is not None:
                first_ack = chunk_result.t_submit_ack
            if first_fill is None and chunk_result.t_first_fill is not None:
                first_fill = chunk_result.t_first_fill
            if chunk_result.order_id:
                last_order_id = chunk_result.order_id

            filled_chunk = self._filled_size(chunk_result.fill_size)
            if chunk_result.success and filled_chunk <= 0:
                filled_chunk = float(chunk_qty)

            if filled_chunk > 0:
                used_fill_qty = min(filled_chunk, chunk_qty)
                total_filled += used_fill_qty
                remaining = max(remaining - used_fill_qty, 0.0)
                if chunk_result.fill_price is not None:
                    weighted_fill_notional += float(chunk_result.fill_price) * used_fill_qty
                else:
                    missing_fill_price = True
            else:
                last_error = str(chunk_result.error or last_error)

            if total_filled >= max(total_target_qty - 1e-6, 0.0):
                avg_fill_price = (
                    None
                    if missing_fill_price or total_filled <= 0
                    else weighted_fill_notional / total_filled
                )
                return PositionCloseResult(
                    token_id=token_id,
                    success=True,
                    retry_count=attempts,
                    order_id=last_order_id,
                    status="MATCHED",
                    fill_price=avg_fill_price,
                    fill_size=total_filled,
                    ref_price=ref_price,
                    limit_price=self._build_limit_price(
                        ref_price=ref_price,
                        slippage_multiplier=float(start_slippage_multiplier + (chunk_idx - 1)),
                    ),
                    error=None,
                    t_submit_ack=first_ack,
                    t_first_fill=first_fill,
                    t_full_fill=datetime.now(timezone.utc).isoformat(),
                    idempotency_key=self._derive_idempotency_key(base_idempotency_key, f"chunk{chunk_idx}"),
                    stale_quote_used=bool(stale_quote_used),
                )

        partial_error = (
            f"chunked close partial fill: filled={total_filled:.6f}/{total_target_qty:.6f}; last_error={last_error}"
            if total_filled > 0
            else f"chunked close failed: {last_error}"
        )

        return PositionCloseResult(
            token_id=token_id,
            success=False,
            retry_count=attempts,
            order_id=last_order_id,
            status="PARTIAL" if total_filled > 0 else "FAILED",
            fill_price=(
                None
                if missing_fill_price or total_filled <= 0
                else weighted_fill_notional / total_filled
            ),
            fill_size=total_filled if total_filled > 0 else None,
            ref_price=ref_price,
            limit_price=self._build_limit_price(
                ref_price=ref_price,
                slippage_multiplier=float(start_slippage_multiplier + max(planned_chunks - 1, 0)),
            ),
            error=partial_error,
            t_submit_ack=first_ack,
            t_first_fill=first_fill,
            t_full_fill=None,
            idempotency_key=self._derive_idempotency_key(base_idempotency_key, "chunked"),
            stale_quote_used=bool(stale_quote_used),
        )

    async def _submit_close_attempt(
        self,
        *,
        token_id: str,
        qty: float,
        ref_price: float,
        order_type: str,
        attempt: int,
        slippage_multiplier: float,
        idempotency_key: str | None,
        stale_quote_used: bool,
    ) -> PositionCloseResult:
        effective_slippage_pct = max(0.0, float(self._slippage_pct) * max(1.0, slippage_multiplier))
        limit_price = self._build_limit_price(ref_price=ref_price, slippage_multiplier=slippage_multiplier)

        self._publish_log(
            (
                f"Close attempt {attempt} [{order_type}] for token={token_id} qty={qty:.6f} "
                f"ref={ref_price:.4f} limit={limit_price:.4f} slippage={effective_slippage_pct:.2f}%"
            ),
            level="info",
        )

        try:
            signed_order = self._order_builder.build_limit_order(
                LimitOrderRequest(
                    token_id=token_id,
                    side="SELL",
                    price=limit_price,
                    size=qty,
                    tick_size="0.01",
                    neg_risk=False,
                )
            )
            result = await self._clob_client.post_signed_order(
                signed_order,
                order_type=order_type,
                post_only=False,
                idempotency_key=idempotency_key,
            )
        except (OrderBuilderError, CLOBError, Exception) as exc:
            error_message = str(exc)
            logger.warning(
                "tp_position.close_attempt_exception",
                token_id=token_id,
                attempt=attempt,
                order_type=order_type,
                error=error_message,
            )
            return PositionCloseResult(
                token_id=token_id,
                success=False,
                retry_count=attempt,
                ref_price=ref_price,
                limit_price=limit_price,
                error=error_message,
                idempotency_key=idempotency_key,
                stale_quote_used=bool(stale_quote_used),
            )

        ack_at = datetime.now(timezone.utc).isoformat()
        close_result = await self._resolve_close_result(
            token_id=token_id,
            qty=qty,
            attempt=attempt,
            ref_price=ref_price,
            limit_price=limit_price,
            ack_at=ack_at,
            result=result,
            idempotency_key=idempotency_key,
            stale_quote_used=stale_quote_used,
            order_type=order_type,
        )
        if close_result.success and result.status == "DRY_RUN":
            self._publish_log("DRY RUN - order not sent.", level="info")
        if not close_result.success:
            logger.warning(
                "tp_position.close_attempt_failed",
                token_id=token_id,
                attempt=attempt,
                order_type=order_type,
                error=close_result.error,
            )
        return close_result

    def _build_limit_price(self, *, ref_price: float, slippage_multiplier: float) -> float:
        effective_slippage_pct = max(0.0, float(self._slippage_pct) * max(1.0, slippage_multiplier))
        raw_price = ref_price * (1.0 - effective_slippage_pct / 100.0)
        return self._normalize_price_to_tick(raw_price, tick_size="0.01")

    @staticmethod
    def _normalize_price_to_tick(price: float, *, tick_size: str) -> float:
        tick = MarketCloseExecutor._safe_tick_decimal(tick_size)
        value = Decimal(str(price))
        normalized = value.quantize(tick, rounding=ROUND_DOWN)
        floor = tick
        ceiling = Decimal("1") - tick
        if normalized < floor:
            normalized = floor
        elif normalized > ceiling:
            normalized = ceiling
        return float(normalized)

    @staticmethod
    def _safe_tick_decimal(tick_size: str) -> Decimal:
        try:
            tick = Decimal(str(tick_size).strip())
        except (InvalidOperation, ValueError):
            return Decimal("0.01")
        if tick <= 0:
            return Decimal("0.01")
        return tick

    @staticmethod
    def _derive_idempotency_key(base: str | None, suffix: str) -> str | None:
        if base is None:
            return None
        base_text = str(base).strip()
        if not base_text:
            return None
        suffix_text = str(suffix or "").strip()
        if not suffix_text:
            return base_text
        return f"{base_text}:{suffix_text}"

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

    async def _resolve_close_result(
        self,
        *,
        token_id: str,
        qty: float,
        attempt: int,
        ref_price: float,
        limit_price: float,
        ack_at: str,
        result: OrderResult,
        idempotency_key: str | None,
        stale_quote_used: bool,
        order_type: str,
    ) -> PositionCloseResult:
        if not result.success:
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
                t_submit_ack=ack_at,
                idempotency_key=idempotency_key,
                stale_quote_used=bool(stale_quote_used),
            )

        if self._is_terminal_fill(result=result, expected_qty=qty, order_type=order_type):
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
                t_submit_ack=ack_at,
                t_first_fill=ack_at,
                t_full_fill=ack_at,
                idempotency_key=idempotency_key,
                stale_quote_used=bool(stale_quote_used),
            )

        if self._is_terminal_partial_fill(result=result, expected_qty=qty, order_type=order_type):
            return self._build_partial_fill_result(
                token_id=token_id,
                qty=qty,
                attempt=attempt,
                ref_price=ref_price,
                limit_price=limit_price,
                ack_at=ack_at,
                result=result,
                idempotency_key=idempotency_key,
                stale_quote_used=stale_quote_used,
                first_fill_at=ack_at,
            )

        if (result.order_id or "").strip() and result.status != "DRY_RUN":
            return await self._wait_for_fill(
                token_id=token_id,
                qty=qty,
                attempt=attempt,
                ref_price=ref_price,
                limit_price=limit_price,
                ack_at=ack_at,
                initial=result,
                idempotency_key=idempotency_key,
                stale_quote_used=stale_quote_used,
                order_type=order_type,
            )

        error = str(result.error or "order acknowledged but not fully filled").strip()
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
            t_submit_ack=ack_at,
            idempotency_key=idempotency_key,
            stale_quote_used=bool(stale_quote_used),
        )

    async def _wait_for_fill(
        self,
        *,
        token_id: str,
        qty: float,
        attempt: int,
        ref_price: float,
        limit_price: float,
        ack_at: str,
        initial: OrderResult,
        idempotency_key: str | None,
        stale_quote_used: bool,
        order_type: str,
    ) -> PositionCloseResult:
        order_id = str(initial.order_id or "").strip()
        last_status = initial.status
        last_error = initial.error
        fill_price = initial.fill_price
        fill_size = initial.fill_size
        first_fill_at: str | None = ack_at if self._filled_size(fill_size) > 0 else None
        deadline = asyncio.get_running_loop().time() + self._fill_wait_timeout_sec

        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(self._fill_poll_interval_sec)
            try:
                snapshot = await self._clob_client.get_order(order_id)
            except (CLOBError, Exception) as exc:
                last_error = str(exc)
                continue

            last_status = snapshot.status or last_status
            last_error = snapshot.error or last_error
            fill_price = snapshot.fill_price if snapshot.fill_price is not None else fill_price
            fill_size = snapshot.fill_size if snapshot.fill_size is not None else fill_size
            observed_at = datetime.now(timezone.utc).isoformat()

            if first_fill_at is None and self._filled_size(fill_size) > 0:
                first_fill_at = observed_at

            if self._is_terminal_fill(result=snapshot, expected_qty=qty, order_type=order_type):
                self._publish_log(
                    f"Close success token={token_id} order_id={order_id} status={snapshot.status or '-'}",
                    level="info",
                )
                return PositionCloseResult(
                    token_id=token_id,
                    success=True,
                    retry_count=attempt,
                    order_id=order_id,
                    status=last_status,
                    fill_price=fill_price,
                    fill_size=fill_size,
                    ref_price=ref_price,
                    limit_price=limit_price,
                    error=None,
                    t_submit_ack=ack_at,
                    t_first_fill=first_fill_at or observed_at,
                    t_full_fill=observed_at,
                    idempotency_key=idempotency_key,
                    stale_quote_used=bool(stale_quote_used),
                )

            if self._is_terminal_partial_fill(result=snapshot, expected_qty=qty, order_type=order_type):
                return self._build_partial_fill_result(
                    token_id=token_id,
                    qty=qty,
                    attempt=attempt,
                    ref_price=ref_price,
                    limit_price=limit_price,
                    ack_at=ack_at,
                    result=snapshot,
                    idempotency_key=idempotency_key,
                    stale_quote_used=stale_quote_used,
                    first_fill_at=first_fill_at or observed_at,
                )

        cancel_note = ""
        try:
            canceled = await self._clob_client.cancel_order(order_id)
            if not canceled:
                cancel_note = " (cancel not confirmed)"
        except (CLOBError, Exception) as exc:
            cancel_note = f" (cancel failed: {exc})"

        error = (
            f"order acknowledged but not fully filled within {self._fill_wait_timeout_sec:.2f}s"
            f"{cancel_note}"
        )
        if last_error:
            error = f"{error}; last_error={last_error}"

        return PositionCloseResult(
            token_id=token_id,
            success=False,
            retry_count=attempt,
            order_id=order_id,
            status=last_status,
            fill_price=fill_price,
            fill_size=fill_size,
            ref_price=ref_price,
            limit_price=limit_price,
            error=error,
            t_submit_ack=ack_at,
            t_first_fill=first_fill_at,
            t_full_fill=None,
            idempotency_key=idempotency_key,
            stale_quote_used=bool(stale_quote_used),
        )

    @staticmethod
    def _filled_size(value: float | None) -> float:
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def _is_terminal_fill(self, *, result: OrderResult, expected_qty: float, order_type: str) -> bool:
        status = str(result.status or "").strip().upper()
        if status == "DRY_RUN":
            return True
        if self._filled_size(result.fill_size) >= max(expected_qty - 1e-6, 0.0):
            return True
        return str(order_type or "").strip().upper() == "FOK" and status in {"MATCHED", "MINED"}

    def _is_terminal_partial_fill(self, *, result: OrderResult, expected_qty: float, order_type: str) -> bool:
        if str(order_type or "").strip().upper() == "FOK":
            return False
        filled_qty = self._filled_size(result.fill_size)
        if filled_qty <= 1e-6 or filled_qty >= max(expected_qty - 1e-6, 0.0):
            return False
        status = str(result.status or "").strip().upper()
        return status in {"MATCHED", "MINED", "CANCELED", "CANCELLED", "EXPIRED"}

    def _build_partial_fill_result(
        self,
        *,
        token_id: str,
        qty: float,
        attempt: int,
        ref_price: float,
        limit_price: float,
        ack_at: str,
        result: OrderResult,
        idempotency_key: str | None,
        stale_quote_used: bool,
        first_fill_at: str | None,
    ) -> PositionCloseResult:
        filled_qty = min(self._filled_size(result.fill_size), qty)
        error = f"order partially filled: filled={filled_qty:.6f}/{qty:.6f}"
        if result.error:
            error = f"{error}; last_error={result.error}"
        return PositionCloseResult(
            token_id=token_id,
            success=False,
            retry_count=attempt,
            order_id=result.order_id,
            status="PARTIAL",
            fill_price=result.fill_price,
            fill_size=filled_qty if filled_qty > 0 else None,
            ref_price=ref_price,
            limit_price=limit_price,
            error=error,
            t_submit_ack=ack_at,
            t_first_fill=first_fill_at,
            t_full_fill=None,
            idempotency_key=idempotency_key,
            stale_quote_used=bool(stale_quote_used),
        )

    async def _run_pre_close_cancel(self, token_id: str) -> None:
        try:
            canceled = await self._clob_client.cancel_open_orders_for_token(token_id)
        except (CLOBError, Exception) as exc:
            logger.warning("tp_position.pre_close_cancel_error", token_id=token_id, error=str(exc))
            return
        if canceled > 0:
            logger.info(
                "tp_position.pre_close_canceled_orders",
                token_id=token_id,
                canceled=canceled,
            )
            if self._pre_close_settle_sec > 0:
                await asyncio.sleep(self._pre_close_settle_sec)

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
