from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Literal, Protocol

if TYPE_CHECKING:
    from src.btc_auto import BTCAutoConfig
    from src.btc_auto.executor_modules.types import _CLOBClientLike, _OrderBuilderLike
    from src.btc_auto.resilience import OrderValidator

from src.btc_auto import SignalResult
from src.btc_auto.candidate_selector import ArbOpportunity, DCAOpportunity, StrategyOpportunity
from src.btc_auto.ev_engine import calculate_kelly_size, route_execution_mode
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError
from .types import Position, _coerce_position_result, _utc_now

_LOGGER = logging.getLogger(__name__)


if TYPE_CHECKING:
    class _OrderFlowDependencies(Protocol):
        async def _fetch_clob_market_info(self, market: Any) -> dict[str, Any] | None: ...

        def _clob_market_not_accepting_reason(self, clob_market_info: dict[str, Any] | None) -> str | None: ...

        async def _resolve_tick_size(
            self,
            *,
            market: Any,
            token_id: str | None,
            clob_market_info: dict[str, Any] | None = None,
        ) -> str: ...

        def _is_market_like_enabled(self, execution_mode: str | None = None) -> bool: ...

        async def _resolve_market_like_price(
            self,
            *,
            token_id: str | None,
            fallback_price: float,
            tick_size: str = "0.01",
        ) -> float: ...

        def _resolve_neg_risk(self, *, market: Any, clob_market_info: dict[str, Any] | None = None) -> bool: ...

        @staticmethod
        def _normalize_order_price(price: float, tick_size: str = "0.01") -> float: ...

        def _ensure_min_marketable_buy_size(self, *, size_shares: float, price: float) -> float: ...

        def _resolve_min_shares(self, market: Any, clob_market_info: dict[str, Any] | None = None) -> float: ...

        def _extract_min_size_from_error(self, exc: Exception) -> float | None: ...

        def _classify_market_like_skip_error(self, error_text: str) -> tuple[str, str, str]: ...

        def _set_skip_info(self, code: str, message: str, **kwargs: Any) -> None: ...

        def _persist_trade(
            self,
            *,
            position: Position,
            signal: SignalResult,
            status: str,
            session_id: str = "",
        ) -> None: ...

        async def _write_dca_state(
            self,
            market_id: str,
            side: str,
            entry_price: float,
            entry_size: float,
            closes_at: datetime,
        ) -> None: ...

        async def _fetch_market_snapshot(self, market_id: str) -> dict[str, Any] | None: ...

        def _resolve_winner(self, snapshot: dict[str, Any] | None) -> Literal["YES", "NO"] | None: ...

        def _persist_settlement(self, *, position: Position, pnl_usdc: float, winner: str) -> None: ...
else:
    class _OrderFlowDependencies:
        pass


class OrderFlowMixin(_OrderFlowDependencies):
    _last_skip_info: dict[str, Any]
    _config: BTCAutoConfig
    _clob_client: _CLOBClientLike | None
    _order_validator: OrderValidator
    _order_builder: _OrderBuilderLike | None
    _is_order_in_flight: bool
    _fallback_order_idx: int
    _order_circuit: Callable[[Callable[..., Any]], Any]

    async def place_opportunity(
            self,
            opportunity: ArbOpportunity | DCAOpportunity | StrategyOpportunity,
            session: Any,
        ) -> Position | tuple[Position | None, Position | None] | None:
            if isinstance(opportunity, ArbOpportunity):
                return await self.place_arb_order(opportunity, session)
            if isinstance(opportunity, DCAOpportunity):
                return await self.place_dca_order(opportunity, session)
            if isinstance(opportunity, StrategyOpportunity):
                return await self.place_strategy_order(opportunity, session)
            raise TypeError(f"Unsupported opportunity type: {type(opportunity)!r}")

    async def place_order(
            self,
            market: Any,
            signal: SignalResult,
            sizing_mode: str,
            session: Any,
        ) -> Position | None:
            self._last_skip_info = {}
            raw_entry_price = float(market.yes_price if signal.direction == "UP" else market.no_price)
            if raw_entry_price <= 0:
                raise RuntimeError("Invalid entry price for BTC auto order")
            expected_entry_price = raw_entry_price

            if self._config.nash.enabled:
                nash = route_execution_mode(
                    entry_price=raw_entry_price,
                    maker_zone_min=self._config.nash.maker_zone_min,
                    maker_zone_max=self._config.nash.maker_zone_max,
                    config_override=self._config.nash.force_mode,
                )
                effective_mode = nash.recommended_mode
                _LOGGER.info(
                    "[BTCA][NASH] price=%.4f mode=%s reason=%s",
                    raw_entry_price,
                    nash.recommended_mode,
                    nash.reason,
                )
            else:
                effective_mode = self._config.entry.execution_mode

            outcome: Literal["YES", "NO"] = "YES" if signal.direction == "UP" else "NO"
            token_id = market.yes_token if outcome == "YES" else market.no_token
            clob_market_info = await self._fetch_clob_market_info(market)
            not_accepting_reason = self._clob_market_not_accepting_reason(clob_market_info)
            if not_accepting_reason is not None:
                market_id = str(getattr(market, "market_id", ""))
                condition_id = str(getattr(market, "condition_id", "") or "")
                self._set_skip_info(
                    "CLOB_MARKET_NOT_ACCEPTING",
                    "CLOB market is not accepting orders",
                    market_id=market_id,
                    condition_id=condition_id,
                    reason=not_accepting_reason,
                )
                _LOGGER.warning(
                    "[BTCA] CLOB market not accepting orders: market=%s condition_id=%s reason=%s",
                    market_id,
                    condition_id,
                    not_accepting_reason,
                )
                return None
            tick_size = await self._resolve_tick_size(
                market=market,
                token_id=token_id,
                clob_market_info=clob_market_info,
            )
            if self._is_market_like_enabled(effective_mode):
                raw_entry_price = await self._resolve_market_like_price(
                    token_id=token_id,
                    fallback_price=raw_entry_price,
                    tick_size=tick_size,
                )
            neg_risk = self._resolve_neg_risk(market=market, clob_market_info=clob_market_info)

            # Keep sizing consistent with the exact executable price sent to CLOB.
            # OrderBuilder rounds down to the exchange tick; if we size on raw price
            # and then round price down, notional can slip below $1 (exchange rejects BUY).
            entry_price = self._normalize_order_price(raw_entry_price, tick_size=tick_size)
            if entry_price <= 0:
                raise RuntimeError("Invalid normalized entry price for BTC auto order")

            amount = self._compute_order_amount(
                sizing_mode=sizing_mode,
                signal=signal,
                session_capital=float(getattr(session, "capital_current", 0.0)),
                entry_price=raw_entry_price,
            )
            if amount <= 0:
                raise RuntimeError("Computed order amount is not positive")

            size_shares = amount / max(entry_price, 1e-9)
            # CLOB validates marketable BUY notional at 2-decimal maker precision.
            # Ensure our effective rounded payload still satisfies min $1 after
            # SDK/CLOB style truncation (size 4dp, maker amount 2dp).
            size_shares = self._ensure_min_marketable_buy_size(size_shares=size_shares, price=entry_price)
            min_shares = self._resolve_min_shares(market, clob_market_info=clob_market_info)
            if min_shares > 0.0 and size_shares < min_shares:
                market_id = str(getattr(market, "market_id", ""))
                self._set_skip_info(
                    "BUDGET_BELOW_MARKET_MIN_SHARES",
                    "budget below minimum shares",
                    market_id=market_id,
                    budget_usdc=float(amount),
                    price=float(entry_price),
                    size_shares=float(size_shares),
                    min_shares=float(min_shares),
                )
                _LOGGER.warning(
                    "[BTCA] budget below minimum shares: market=%s budget_usdc=%.4f price=%.6f size_shares=%.6f min_shares=%.6f",
                    market_id,
                    float(amount),
                    float(entry_price),
                    float(size_shares),
                    float(min_shares),
                )
                return None

            # Keep notional synced with submitted size for settlement/PnL accounting.
            order_notional_usdc = float(size_shares * entry_price)

            order_id: str
            try:
                order_id = await self._submit_order(
                    market_id=str(market.market_id),
                    outcome=outcome,
                    size_shares=size_shares,
                    price=entry_price,
                    token_id=token_id,
                    execution_mode=effective_mode,
                    tick_size=tick_size,
                    neg_risk=neg_risk,
                    expected_price=expected_entry_price,
                )
            except Exception as exc:
                min_size_required = self._extract_min_size_from_error(exc)
                if min_size_required is None or size_shares >= min_size_required:
                    if self._is_market_like_enabled(effective_mode):
                        market_id = str(getattr(market, "market_id", ""))
                        code, message, log_template = self._classify_market_like_skip_error(str(exc))
                        self._set_skip_info(
                            code,
                            message,
                            market_id=market_id,
                            outcome=outcome,
                            error=str(exc),
                        )
                        _LOGGER.warning(log_template, market_id, outcome, str(exc))
                        return None
                    raise

                adjusted_size = float(min_size_required)
                adjusted_notional = float(adjusted_size * entry_price)
                session_capital = float(getattr(session, "capital_current", 0.0) or 0.0)
                if adjusted_notional > session_capital:
                    self._set_skip_info(
                        "CAPITAL_BELOW_EXCHANGE_MIN_SIZE",
                        "capital insufficient for min-size retry",
                        required_usdc=adjusted_notional,
                        capital_usdc=session_capital,
                        min_shares=adjusted_size,
                        price=float(entry_price),
                    )
                    _LOGGER.warning(
                        "[BTCA] min-size retry blocked by capital: required_usdc=%.4f capital=%.4f min_shares=%.6f",
                        adjusted_notional,
                        session_capital,
                        adjusted_size,
                    )
                    return None

                _LOGGER.warning(
                    "[BTCA] retry with exchange min size: requested_shares=%.6f min_shares=%.6f requested_usdc=%.4f adjusted_usdc=%.4f",
                    float(size_shares),
                    adjusted_size,
                    float(order_notional_usdc),
                    adjusted_notional,
                )
                size_shares = adjusted_size
                order_notional_usdc = adjusted_notional
                order_id = await self._submit_order(
                    market_id=str(market.market_id),
                    outcome=outcome,
                    size_shares=size_shares,
                    price=entry_price,
                    token_id=token_id,
                    execution_mode=effective_mode,
                    tick_size=tick_size,
                    neg_risk=neg_risk,
                    expected_price=expected_entry_price,
                )
            # Fix 2: Initial status is PENDING — not MATCHED — until settlement is confirmed.
            position = Position(
                str(market.market_id),
                outcome,
                order_notional_usdc,
                entry_price,
                market.closes_at,
                order_id,
                "PENDING",
            )
            session_id = str(getattr(session, "session_id", "") or "")
            self._persist_trade(position=position, signal=signal, status="PENDING", session_id=session_id)
            return position

    async def place_arb_order(
            self,
            opportunity: ArbOpportunity,
            session: Any,
        ) -> tuple[Position | None, Position | None]:
            self._last_skip_info = {}
            market = opportunity.market
            amount = self._compute_arb_leg_amount(session)
            if amount <= 0.0:
                raise RuntimeError("Computed arb leg amount is not positive")

            yes_task = self._place_single_leg(
                market=market,
                outcome="YES",
                price=float(opportunity.yes_price),
                amount=amount,
                token_id=market.yes_token,
                session=session,
                signal_score=99,
                signal_direction="UP",
                max_shares=float(opportunity.max_shares) if opportunity.max_shares is not None else None,
            )
            no_task = self._place_single_leg(
                market=market,
                outcome="NO",
                price=float(opportunity.no_price),
                amount=amount,
                token_id=market.no_token,
                session=session,
                signal_score=99,
                signal_direction="DOWN",
                max_shares=float(opportunity.max_shares) if opportunity.max_shares is not None else None,
            )
            yes_pos, no_pos = await asyncio.gather(yes_task, no_task, return_exceptions=True)

            if isinstance(yes_pos, Exception) or isinstance(no_pos, Exception):
                _LOGGER.warning("[BTCA][ARB] partial fill: yes=%s no=%s", yes_pos, no_pos)
            return _coerce_position_result(yes_pos), _coerce_position_result(no_pos)

    async def place_dca_order(self, opportunity: DCAOpportunity, session: Any) -> Position | None:
            direction: Literal["UP", "DOWN"] = "UP" if opportunity.side == "YES" else "DOWN"
            signal = SignalResult(
                direction=direction,
                score=99,
                breakdown={
                    "strategy": "dca",
                    "dca_existing_entries": float(opportunity.existing_entries),
                    "dca_current_avg_cost": float(opportunity.current_avg_cost),
                    "fee_rate": float(opportunity.fee_rate),
                },
                timestamp=_utc_now(),
            )
            position = await self.place_order(
                market=opportunity.market,
                signal=signal,
                sizing_mode=str(self._config.sizing.mode),
                session=session,
            )
            if position is None:
                return None

            entry_size = position.amount_usdc / max(position.entry_price, 1e-9)
            await self._write_dca_state(
                market_id=position.market_id,
                side=position.outcome,
                entry_price=position.entry_price,
                entry_size=entry_size,
                closes_at=position.closes_at,
            )
            return position

    async def place_strategy_order(self, opportunity: StrategyOpportunity, session: Any) -> Position | None:
            decision = opportunity.decision
            outcome = decision.outcome
            if outcome not in ("YES", "NO"):
                self._set_skip_info(
                    "INVALID_STRATEGY_DECISION",
                    "strategy decision does not specify an executable outcome",
                    strategy=str(decision.strategy),
                )
                return None

            amount = self._compute_strategy_order_amount(decision, session)
            if amount <= 0.0:
                self._set_skip_info(
                    "STRATEGY_AMOUNT_NOT_POSITIVE",
                    "strategy decision amount is not positive",
                    strategy=str(decision.strategy),
                    requested_amount_usdc=float(decision.amount_usdc),
                )
                return None

            token_id = decision.token_id or (
                opportunity.market.yes_token if outcome == "YES" else opportunity.market.no_token
            )
            signal_direction: Literal["UP", "DOWN"] = "UP" if outcome == "YES" else "DOWN"
            return await self._place_single_leg(
                market=opportunity.market,
                outcome=outcome,
                price=float(decision.price),
                amount=amount,
                token_id=token_id,
                session=session,
                signal_score=int(decision.score),
                signal_direction=signal_direction,
                strategy_label=str(decision.strategy),
                signal_breakdown={
                    "strategy": str(decision.strategy),
                    "strategy_reason": str(decision.reason),
                    "strategy_confidence": float(decision.confidence),
                    "strategy_metadata": dict(decision.metadata),
                    "fee_rate": float(opportunity.fee_rate),
                    "decision_direction": str(decision.direction),
                    "decision_price": float(decision.price),
                    "decision_amount_usdc": float(decision.amount_usdc),
                },
            )

    def _compute_strategy_order_amount(self, decision: Any, session: Any) -> float:
            requested = max(0.0, float(getattr(decision, "amount_usdc", 0.0) or 0.0))
            if requested <= 0.0:
                return 0.0
            capital = max(0.0, float(getattr(session, "capital_current", 0.0) or 0.0))
            if capital <= 0.0:
                return 0.0
            return min(
                requested,
                max(1.0, float(self._config.sizing.max_single_bet_usdc)),
                capital,
            )

    def _compute_arb_leg_amount(self, session: Any) -> float:
            capital = max(0.0, float(getattr(session, "capital_current", 0.0) or 0.0))
            return min(
                max(1.0, float(self._config.sizing.fixed_amount_usdc)),
                float(self._config.sizing.max_single_bet_usdc),
                capital / 2.0,
            )

    async def _place_single_leg(
            self,
            *,
            market: Any,
            outcome: Literal["YES", "NO"],
            price: float,
            amount: float,
            token_id: str | None,
            session: Any,
            signal_score: int,
            signal_direction: Literal["UP", "DOWN"],
            strategy_label: str | None = None,
            signal_breakdown: dict[str, Any] | None = None,
            max_shares: float | None = None,
        ) -> Position:
            if price <= 0.0:
                raise RuntimeError("Invalid arb/DCA entry price")
            clob_market_info = await self._fetch_clob_market_info(market)
            not_accepting_reason = self._clob_market_not_accepting_reason(clob_market_info)
            if not_accepting_reason is not None:
                raise RuntimeError(f"CLOB market is not accepting orders: {not_accepting_reason}")
            tick_size = await self._resolve_tick_size(
                market=market,
                token_id=token_id,
                clob_market_info=clob_market_info,
            )
            neg_risk = self._resolve_neg_risk(market=market, clob_market_info=clob_market_info)
            entry_price = self._normalize_order_price(price, tick_size=tick_size)
            if entry_price <= 0.0:
                raise RuntimeError("Invalid normalized arb/DCA entry price")

            size_shares = amount / max(entry_price, 1e-9)
            if max_shares is not None:
                size_shares = min(size_shares, max(0.0, float(max_shares)))
            size_shares = self._ensure_min_marketable_buy_size(size_shares=size_shares, price=entry_price)
            if max_shares is not None and size_shares > float(max_shares) + 1e-9:
                raise RuntimeError("Depth-capped arb size is below marketable minimum")
            order_notional_usdc = float(size_shares * entry_price)
            order_id = await self._submit_order(
                market_id=str(market.market_id),
                outcome=outcome,
                size_shares=size_shares,
                price=entry_price,
                token_id=token_id,
                execution_mode=self._config.entry.execution_mode,
                tick_size=tick_size,
                neg_risk=neg_risk,
                expected_price=price,
            )
            position = Position(
                str(market.market_id),
                outcome,
                order_notional_usdc,
                entry_price,
                market.closes_at,
                order_id,
                "PENDING",
            )
            breakdown = dict(signal_breakdown or {})
            if "strategy" not in breakdown:
                breakdown["strategy"] = strategy_label or "arb"
            signal = SignalResult(
                direction=signal_direction,
                score=signal_score,
                breakdown=breakdown,
                timestamp=_utc_now(),
            )
            session_id = str(getattr(session, "session_id", "") or "")
            self._persist_trade(position=position, signal=signal, status="PENDING", session_id=session_id)
            return position

    async def cancel_all(self) -> None:
            if self._clob_client is None:
                return
            await self._clob_client.cancel_all()

    async def cancel_market(self, condition_id: str) -> Any:
            if self._clob_client is None:
                return None
            cancel_market = getattr(self._clob_client, "cancel_market", None)
            if callable(cancel_market):
                result = cancel_market(condition_id)
                if asyncio.iscoroutine(result):
                    return await result
                return result
            return await self._clob_client.cancel_all()

    async def get_position_result(self, position: Position) -> float | None:
            """Return PnL in USDC if the market has settled, or None if still pending resolution."""
            snapshot = await self._fetch_market_snapshot(position.market_id)
            winner = self._resolve_winner(snapshot)
            if winner is None:
                # Market has not resolved yet — caller should retry later.
                return None

            if winner == position.outcome:
                pnl = position.amount_usdc * ((1.0 - position.entry_price) / max(position.entry_price, 1e-9))
            else:
                pnl = -position.amount_usdc
            self._persist_settlement(position=position, pnl_usdc=pnl, winner=winner)
            return pnl

    def _compute_order_amount(
            self,
            *,
            sizing_mode: str,
            signal: SignalResult,
            session_capital: float,
            entry_price: float,
        ) -> float:
            threshold = float(self._config.sizing.low_balance_threshold_usdc)
            if session_capital < threshold:
                safe = max(1.0, float(self._config.sizing.low_balance_fixed_usdc))
                _LOGGER.info(
                    "[BTCA][SIZING] mode=low_balance_guard balance=%.2f threshold=%.2f bet=%.2f",
                    session_capital,
                    threshold,
                    safe,
                )
                return safe

            if sizing_mode == "kelly":
                breakdown = signal.breakdown if isinstance(signal.breakdown, dict) else {}
                probability = None
                probability_source = "fixed_amount"
                for key in ("posterior_probability", "primary_probability", "ml_probability", "bm_probability"):
                    value = breakdown.get(key)
                    if value is not None:
                        probability = float(value)
                        probability_source = key
                        break
                if probability is None:
                    probability = float(signal.score) / 100.0
                    probability_source = "signal_score"

                kelly = calculate_kelly_size(
                    probability=probability,
                    probability_source=probability_source,
                    entry_price=entry_price,
                    bankroll=session_capital,
                    kelly_fraction=float(self._config.sizing.kelly_fraction),
                    max_single_bet_usdc=float(self._config.sizing.max_single_bet_usdc),
                    fallback_amount=float(self._config.sizing.fixed_amount_usdc),
                )
                _LOGGER.info(
                    "[BTCA][KELLY] prob_source=%s p=%.4f kelly_full=%.6f kelly_adj=%.6f bet=%.4f",
                    kelly.probability_source,
                    float(kelly.probability),
                    float(kelly.kelly_full),
                    float(kelly.kelly_adjusted),
                    float(kelly.amount),
                )
                return float(kelly.amount)
            return max(1.0, float(self._config.sizing.fixed_amount_usdc))

    async def _submit_order(
            self,
            *,
            market_id: str,
            outcome: str,
            size_shares: float,
            price: float,
            token_id: str | None,
            execution_mode: str | None = None,
            tick_size: str = "0.01",
            neg_risk: bool = False,
            expected_price: float | None = None,
        ) -> str:
            self._order_validator.validate(
                price=float(price),
                qty=float(size_shares),
                expected_price=expected_price,
                current_position_usdc=0.0,
            )

            if bool(self._config.resilience.enabled) and self._is_order_in_flight:
                raise RuntimeError("BTCExecutor has another order in flight")

            # Fix 1: No CLOB client → return a local fallback ID (dev/test mode).
            if self._clob_client is None:
                self._fallback_order_idx += 1
                return f"btc-auto-{self._fallback_order_idx}"

            # Fix 1: Build a properly signed EIP-712 order using SignedOrderBuilder.
            # Without an order_builder, we cannot sign the order for live trading.
            if self._order_builder is None:
                raise RuntimeError(
                    "BTCExecutor requires a SignedOrderBuilder for live order placement. "
                    "Pass order_builder= when constructing BTCExecutor."
                )

            token = token_id or ""
            use_market_like = self._is_market_like_enabled(execution_mode)
            max_attempts = max(1, int(self._config.entry.market_like_fok_retry_attempts)) if use_market_like else 1
            retry_delay_sec = (
                max(0.0, float(self._config.entry.market_like_fok_retry_delay_ms) / 1000.0)
                if use_market_like
                else 0.0
            )
            order_type = "FOK" if use_market_like else "GTC"

            last_error: str | None = None
            self._is_order_in_flight = True
            for attempt in range(1, max_attempts + 1):
                try:
                    # Build signed order (synchronous SDK call, wraps EIP-712 signing).
                    signed_order = await asyncio.to_thread(
                        self._order_builder.build_limit_order,
                        LimitOrderRequest(
                            token,
                            outcome,  # "YES" → BUY YES token, "NO" → BUY NO token
                            price,
                            size_shares,
                            tick_size,
                            neg_risk,
                        ),
                    )
                except OrderBuilderError as exc:
                    self._is_order_in_flight = False
                    raise RuntimeError(f"Failed to build signed order: {exc}") from exc
                except Exception:
                    self._is_order_in_flight = False
                    raise

                async def _post_order() -> Any:
                    if self._clob_client is None:
                        raise RuntimeError("CLOB client is not available")
                    post_result = await self._clob_client.post_signed_order(
                        signed_order,
                        order_type=order_type,
                        post_only=False,
                    )
                    if not post_result.success:
                        raise RuntimeError(str(post_result.error or "CLOB order failed"))
                    return post_result

                try:
                    if bool(self._config.resilience.enabled):
                        result = await self._order_circuit(_post_order)
                    else:
                        result = await _post_order()
                except Exception as exc:
                    last_error = str(exc)
                    should_retry = (
                        use_market_like
                        and attempt < max_attempts
                        and any(marker in last_error.lower() for marker in getattr(type(self), "_NO_MATCH_MARKERS", ()))
                    )
                    if should_retry:
                        if retry_delay_sec > 0:
                            await asyncio.sleep(retry_delay_sec)
                        continue
                    self._is_order_in_flight = False
                    raise RuntimeError(last_error or "CLOB order failed") from exc
                if result.success:
                    self._is_order_in_flight = False
                    return str(result.order_id)

                last_error = str(result.error or "CLOB order failed")
                if attempt < max_attempts and retry_delay_sec > 0:
                    await asyncio.sleep(retry_delay_sec)

            self._is_order_in_flight = False
            raise RuntimeError(last_error or "CLOB order failed")
