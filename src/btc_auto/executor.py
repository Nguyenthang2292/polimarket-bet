from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from typing import Any, Literal, Protocol, cast

import httpx

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import ArbOpportunity, DCAOpportunity, StrategyOpportunity
from src.btc_auto.ev_engine import calculate_kelly_size, route_execution_mode
from src.btc_auto.resilience import CircuitBreaker, OrderValidator
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError
from src.db.engine import get_table

_LOGGER = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_decimal(value: object) -> object:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        dict_value = cast(dict[object, object], value)
        return {str(key): _to_decimal(inner) for key, inner in dict_value.items()}
    if isinstance(value, list):
        list_value = cast(list[object], value)
        return [_to_decimal(item) for item in list_value]
    return value


@dataclass(slots=True)
class Position:
    market_id: str
    outcome: Literal["YES", "NO"]
    amount_usdc: float
    entry_price: float
    closes_at: datetime
    order_id: str
    status: Literal["PENDING", "MATCHED", "SETTLED", "CANCELLED"]


def _coerce_position_result(value: object) -> Position | None:
    if isinstance(value, BaseException):
        return None
    return cast(Position, value)


class _CLOBClientLike(Protocol):
    async def post_signed_order(
        self,
        payload: Any,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ) -> Any: ...

    async def cancel_all(self) -> Any: ...


class _OrderBuilderLike(Protocol):
    def build_limit_order(self, request: LimitOrderRequest) -> Any: ...


class BTCExecutor:
    # Do not enforce an arbitrary share floor when market metadata doesn't
    # provide one. Polymarket UI allows small notional orders (e.g. $1).
    _DEFAULT_MIN_SHARES: float = 0.0
    _MIN_SIZE_ERROR_RE = re.compile(
        r"Size\s*\([^\)]*\)\s*lower than the minimum:\s*([0-9]+(?:\.[0-9]+)?)",
        re.IGNORECASE,
    )
    _MARKETABLE_BUY_MIN_NOTIONAL_USDC = Decimal("1.00")
    _CLOB_SIZE_STEP = Decimal("0.0001")
    _CLOB_NOTIONAL_STEP = Decimal("0.01")
    _INVALID_AMOUNT_MARKERS = (
        "invalid amounts",
        "maker amount supports a max accuracy",
        "taker amount a max accuracy",
        "invalid amount for a marketable buy order",
    )
    _NO_MATCH_MARKERS = (
        "no immediate match",
        "did not match",
        "fok did not match",
        "unmatched",
        "not matched",
    )

    def __init__(
        self,
        *,
        config: BTCAutoConfig,
        clob_client: _CLOBClientLike | None = None,
        order_builder: _OrderBuilderLike | None = None,
        table_prefix: str | None = None,
        trades_table: Any | None = None,
        dca_table: Any | None = None,
        gamma_base_url: str = "https://gamma-api.polymarket.com",
        timeout: float = 10.0,
    ) -> None:
        self._config = config
        self._clob_client = clob_client
        self._order_builder = order_builder
        self._trades_table = trades_table or get_table("btc_auto_trades", prefix=table_prefix)
        self._dca_table = dca_table
        self._table_prefix = table_prefix
        self._trades_storage_available = True
        self._dca_storage_available = True
        self._gamma_base = gamma_base_url.rstrip("/")
        self._timeout = timeout
        self._fallback_order_idx = 0
        self._last_skip_info: dict[str, Any] = {}
        self._tick_size_cache: dict[str, str] = {}
        self._clob_market_info_cache: dict[str, dict[str, Any]] = {}
        self._is_order_in_flight = False
        self._configure_resilience(config)

    def _configure_resilience(self, config: BTCAutoConfig) -> None:
        self._order_validator = OrderValidator(
            max_order_usdc=config.resilience.max_order_usdc,
            min_order_usdc=config.resilience.min_order_usdc,
            max_slippage_pct=config.resilience.max_slippage_pct,
            max_position_usdc=config.resilience.max_position_usdc,
            enabled=config.resilience.enabled,
        )
        self._order_circuit = CircuitBreaker(
            name="btc_executor",
            failure_threshold=config.resilience.circuit_failure_threshold,
            success_threshold=config.resilience.circuit_success_threshold,
            timeout_sec=config.resilience.circuit_timeout_sec,
        )

    def update_config(self, config: BTCAutoConfig) -> None:
        self._config = config
        self._configure_resilience(config)

    def get_last_skip_info(self) -> dict[str, Any]:
        return dict(self._last_skip_info)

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

    def _set_skip_info(self, code: str, message: str, **extra: Any) -> None:
        payload: dict[str, Any] = {
            "code": str(code),
            "message": str(message),
        }
        for key, value in extra.items():
            payload[str(key)] = value
        self._last_skip_info = payload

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
            market_id=str(market.market_id),
            outcome=outcome,
            amount_usdc=order_notional_usdc,
            entry_price=entry_price,
            closes_at=market.closes_at,
            order_id=order_id,
            status="PENDING",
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
            market_id=str(market.market_id),
            outcome=outcome,
            amount_usdc=order_notional_usdc,
            entry_price=entry_price,
            closes_at=market.closes_at,
            order_id=order_id,
            status="PENDING",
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

    def _resolve_min_shares(self, market: Any, clob_market_info: dict[str, Any] | None = None) -> float:
        raw_candidates = [
            getattr(market, "min_shares", None),
            getattr(market, "min_size", None),
            getattr(market, "minimum_size", None),
            getattr(market, "order_min_size", None),
            getattr(market, "minimum_order_size", None),
        ]
        if clob_market_info:
            raw_candidates.extend(
                [
                    clob_market_info.get("minimum_order_size"),
                    clob_market_info.get("minimumOrderSize"),
                    clob_market_info.get("min_size"),
                ]
            )
        for raw in raw_candidates:
            value = self._coerce_float(raw, default=-1.0)
            if value > 0:
                return value
        return float(self._DEFAULT_MIN_SHARES)

    async def _resolve_tick_size(
        self,
        *,
        market: Any,
        token_id: str | None,
        clob_market_info: dict[str, Any] | None = None,
    ) -> str:
        raw_candidates = [
            getattr(market, "minimum_tick_size", None),
            getattr(market, "tick_size", None),
            getattr(market, "minimumTickSize", None),
        ]
        if clob_market_info:
            raw_candidates.extend(
                [
                    clob_market_info.get("minimum_tick_size"),
                    clob_market_info.get("minimumTickSize"),
                    clob_market_info.get("tick_size"),
                ]
            )
        for raw in raw_candidates:
            tick = self._normalize_tick_size_value(raw)
            if tick is not None:
                return tick

        fetched = await self._fetch_tick_size(token_id=token_id)
        return fetched or "0.01"

    def _resolve_neg_risk(self, *, market: Any, clob_market_info: dict[str, Any] | None = None) -> bool:
        raw = getattr(market, "neg_risk", None)
        if bool(raw):
            return True
        if clob_market_info is not None:
            return bool(clob_market_info.get("neg_risk") or clob_market_info.get("negRisk") or False)
        return False

    @classmethod
    def _clob_market_not_accepting_reason(cls, clob_market_info: dict[str, Any] | None) -> str | None:
        if clob_market_info is None:
            return None

        closed = cls._optional_bool(clob_market_info.get("closed"))
        if closed is True:
            return "closed"

        active = cls._optional_bool(clob_market_info.get("active"))
        if active is False:
            return "inactive"

        accepting_orders = cls._optional_bool(
            clob_market_info.get("accepting_orders", clob_market_info.get("acceptingOrders"))
        )
        if accepting_orders is False:
            return "not_accepting_orders"

        order_book_enabled = cls._optional_bool(
            clob_market_info.get("enable_order_book", clob_market_info.get("enableOrderBook"))
        )
        if order_book_enabled is False:
            return "order_book_disabled"

        return None

    @staticmethod
    def _optional_bool(value: Any) -> bool | None:
        if isinstance(value, bool):
            return value
        if value is None:
            return None
        text = str(value).strip().lower()
        if text in {"true", "1", "yes"}:
            return True
        if text in {"false", "0", "no"}:
            return False
        return None

    async def _fetch_tick_size(self, *, token_id: str | None) -> str | None:
        token = str(token_id or "").strip()
        if not token:
            return None
        if token in self._tick_size_cache:
            return self._tick_size_cache[token]
        clob_client = self._clob_client
        host = str(getattr(clob_client, "host", "") or "").rstrip("/") if clob_client is not None else ""
        if not host:
            return None
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(f"{host}/tick-size", params={"token_id": token})
            if response.status_code != 200:
                return None
            payload = response.json()
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None
        tick = self._normalize_tick_size_value(payload.get("minimum_tick_size") or payload.get("minimumTickSize"))
        if tick is not None:
            self._tick_size_cache[token] = tick
        return tick

    async def _fetch_clob_market_info(self, market: Any) -> dict[str, Any] | None:
        condition_id = str(getattr(market, "condition_id", "") or "").strip()
        if not condition_id:
            return None
        if condition_id in self._clob_market_info_cache:
            return self._clob_market_info_cache[condition_id]
        clob_client = self._clob_client
        host = str(getattr(clob_client, "host", "") or "").rstrip("/") if clob_client is not None else ""
        if not host:
            return None
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(f"{host}/markets/{condition_id}")
            if response.status_code != 200:
                return None
            payload = response.json()
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None
        info = cast(dict[str, Any], payload)
        self._clob_market_info_cache[condition_id] = info
        return info

    @staticmethod
    def _normalize_tick_size_value(value: Any) -> str | None:
        try:
            number = Decimal(str(value))
        except Exception:
            return None
        allowed = {Decimal("0.1"), Decimal("0.01"), Decimal("0.001"), Decimal("0.0001")}
        if number in allowed:
            return format(number, "f")
        return None

    def _is_market_like_enabled(self, execution_mode: str | None = None) -> bool:
        mode = str(execution_mode or self._config.entry.execution_mode).strip().lower()
        return mode == "market_like_fok"

    async def _resolve_market_like_price(
        self,
        *,
        token_id: str | None,
        fallback_price: float,
        tick_size: str = "0.01",
    ) -> float:
        best_ask = await self._fetch_best_ask(token_id=token_id)
        if best_ask is None or best_ask <= 0:
            return fallback_price

        try:
            tick = float(Decimal(str(tick_size)))
        except Exception:
            tick = 0.01
        if tick <= 0.0:
            tick = 0.01
        buffer_ticks = max(0, int(self._config.entry.market_like_best_ask_buffer_ticks))
        buffered_ask = best_ask + float(buffer_ticks) * tick
        # Clamp to valid probability range.
        return max(0.0001, min(0.9999, max(fallback_price, buffered_ask)))

    async def _fetch_best_ask(self, *, token_id: str | None) -> float | None:
        if token_id is None:
            return None
        token = str(token_id).strip()
        if not token:
            return None
        clob_client = self._clob_client
        if clob_client is None:
            return None

        host = str(getattr(clob_client, "host", "") or "").rstrip("/")
        if not host:
            return None

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(f"{host}/books", json=[{"token_id": token}])
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            payload = response.json()
        except Exception:
            return None

        rows: list[object]
        if isinstance(payload, list):
            rows = cast(list[object], payload)
        elif isinstance(payload, dict):
            payload_dict = cast(dict[str, object], payload)
            candidate = payload_dict.get("data")
            rows = cast(list[object], candidate) if isinstance(candidate, list) else []
        else:
            rows = []

        for row in rows:
            if not isinstance(row, dict):
                continue
            row_dict = cast(dict[str, object], row)
            row_token = str(
                row_dict.get("asset_id") or row_dict.get("token_id") or row_dict.get("assetId") or ""
            ).strip()
            if row_token and row_token != token:
                continue
            asks_obj = row_dict.get("asks")
            if not isinstance(asks_obj, list):
                continue
            asks = cast(list[object], asks_obj)
            prices = [
                self._coerce_float(
                    cast(dict[str, object], item).get("price") if isinstance(item, dict) else item,
                    default=-1.0,
                )
                for item in asks
            ]
            valid_prices = [price for price in prices if price > 0]
            if valid_prices:
                return min(valid_prices)
        return None

    @staticmethod
    def _normalize_order_price(price: float, tick_size: str = "0.01") -> float:
        tick = Decimal(tick_size)
        value = Decimal(str(price))
        normalized = value.quantize(tick, rounding=ROUND_DOWN)
        return float(normalized)

    @classmethod
    def _extract_min_size_from_error(cls, exc: Exception) -> float | None:
        message = str(exc)
        match = cls._MIN_SIZE_ERROR_RE.search(message)
        if not match:
            return None
        try:
            value = float(match.group(1))
        except (TypeError, ValueError):
            return None
        if value <= 0:
            return None
        return value

    @classmethod
    def _classify_market_like_skip_error(cls, error_text: str) -> tuple[str, str, str]:
        lowered = str(error_text or "").lower()
        if any(marker in lowered for marker in cls._INVALID_AMOUNT_MARKERS):
            return (
                "MARKET_LIKE_INVALID_ORDER_AMOUNT",
                "market-like order rejected: invalid amount precision",
                "[BTCA] market-like entry rejected (invalid amount precision): market=%s outcome=%s error=%s",
            )
        if any(marker in lowered for marker in cls._NO_MATCH_MARKERS):
            return (
                "MARKET_LIKE_NO_MATCH",
                "market-like did not match after retries",
                "[BTCA] market-like entry not filled after retries: market=%s outcome=%s error=%s",
            )
        return (
            "MARKET_LIKE_ORDER_FAILED",
            "market-like entry failed",
            "[BTCA] market-like entry failed: market=%s outcome=%s error=%s",
        )

    @classmethod
    def _ensure_min_marketable_buy_size(cls, *, size_shares: float, price: float) -> float:
        if size_shares <= 0 or price <= 0:
            return size_shares

        price_dec = Decimal(str(price))
        size_dec = Decimal(str(size_shares))

        # Reflect SDK truncation used in marketable BUY flow.
        rounded_size = size_dec.quantize(cls._CLOB_SIZE_STEP, rounding=ROUND_DOWN)
        maker_notional = (rounded_size * price_dec).quantize(cls._CLOB_NOTIONAL_STEP, rounding=ROUND_DOWN)
        if maker_notional >= cls._MARKETABLE_BUY_MIN_NOTIONAL_USDC:
            return size_shares

        required_size = (cls._MARKETABLE_BUY_MIN_NOTIONAL_USDC / price_dec).quantize(
            cls._CLOB_SIZE_STEP,
            rounding=ROUND_UP,
        )
        while (
            (required_size * price_dec).quantize(cls._CLOB_NOTIONAL_STEP, rounding=ROUND_DOWN)
            < cls._MARKETABLE_BUY_MIN_NOTIONAL_USDC
        ):
            required_size += cls._CLOB_SIZE_STEP

        return float(required_size)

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
                    and any(marker in last_error.lower() for marker in self._NO_MATCH_MARKERS)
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

    async def _fetch_market_snapshot(self, market_id: str) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{self._gamma_base}/markets", params={"id": market_id, "limit": "1"})
        if response.status_code != 200:
            return None
        payload = response.json()
        if isinstance(payload, list):
            payload_list = cast(list[object], payload)
            for item in payload_list:
                if isinstance(item, dict):
                    item_dict = cast(dict[str, object], item)
                    if str(item_dict.get("id")) == market_id:
                        return cast(dict[str, Any], item_dict)
            if payload_list and isinstance(payload_list[0], dict):
                return cast(dict[str, Any], payload_list[0])
            return None
        if isinstance(payload, dict):
            return cast(dict[str, Any], payload)
        return None

    def _resolve_winner(self, snapshot: dict[str, Any] | None) -> Literal["YES", "NO"] | None:
        if not snapshot:
            return None

        winner = str(snapshot.get("winner") or snapshot.get("outcome") or "").strip().lower()
        if winner in {"yes", "up"}:
            return "YES"
        if winner in {"no", "down"}:
            return "NO"

        outcomes = self._parse_json_list(snapshot.get("outcomes"))
        prices = self._parse_json_list(snapshot.get("outcomePrices"))
        normalized_outcomes = [str(item).strip().lower() for item in outcomes]
        if len(normalized_outcomes) >= 2 and len(prices) >= 2:
            if "yes" in normalized_outcomes and "no" in normalized_outcomes:
                yes_idx = normalized_outcomes.index("yes")
                no_idx = normalized_outcomes.index("no")
            elif "up" in normalized_outcomes and "down" in normalized_outcomes:
                yes_idx = normalized_outcomes.index("up")
                no_idx = normalized_outcomes.index("down")
            else:
                return None
            yes_price = self._coerce_float(prices[yes_idx], default=0.0)
            no_price = self._coerce_float(prices[no_idx], default=0.0)
            if yes_price >= 0.99:
                return "YES"
            if no_price >= 0.99:
                return "NO"
        return None

    async def _read_dca_state(self, market_id: str, side: str) -> dict[str, Any] | None:
        if not self._dca_storage_available:
            return None
        try:
            table = self._resolve_dca_table()
            response = table.get_item(Key={"pk": f"DCA#{market_id}#{side}", "sk": "STATE"})
            item = response.get("Item") if isinstance(response, dict) else None
            return cast(dict[str, Any], item) if isinstance(item, dict) else None
        except Exception as exc:
            self._dca_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return None
            return None

    async def _write_dca_state(
        self,
        market_id: str,
        side: str,
        entry_price: float,
        entry_size: float,
        closes_at: datetime,
    ) -> None:
        if not self._dca_storage_available:
            return

        pk = f"DCA#{market_id}#{side}"
        existing = await self._read_dca_state(market_id, side) or {
            "entries": 0,
            "total_cost": 0.0,
            "total_size": 0.0,
        }
        entries = int(self._coerce_float(existing.get("entries"), default=0.0))
        total_cost = self._coerce_float(existing.get("total_cost"), default=0.0)
        total_size = self._coerce_float(existing.get("total_size"), default=0.0)
        close_dt = closes_at
        if close_dt.tzinfo is None:
            close_dt = close_dt.replace(tzinfo=timezone.utc)

        new_state: dict[str, object] = {
            "pk": pk,
            "sk": "STATE",
            "market_id": str(market_id),
            "side": str(side),
            "entries": entries + 1,
            "total_cost": total_cost + (float(entry_price) * float(entry_size)),
            "total_size": total_size + float(entry_size),
            "last_entry_at": _utc_now().isoformat(),
            "ttl": int(close_dt.timestamp()),
        }
        try:
            table = self._resolve_dca_table()
            table.put_item(Item={key: _to_decimal(value) for key, value in new_state.items()})
        except Exception as exc:
            self._dca_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    def _resolve_dca_table(self) -> Any:
        if self._dca_table is None:
            self._dca_table = get_table("btc_auto_dca_state", prefix=self._table_prefix)
        return self._dca_table

    def _persist_trade(
        self,
        *,
        position: Position,
        signal: SignalResult,
        status: str,
        session_id: str = "",  # Fix 3: always carry session linkage
    ) -> None:
        if not self._trades_storage_available:
            return
        breakdown = signal.breakdown if isinstance(signal.breakdown, dict) else {}
        item: dict[str, object] = {
            "pk": f"BTC_TRADE#{position.order_id}",
            "sk": "META",
            "trade_id": position.order_id,
            "session_id": session_id,  # Fix 3: linked to session
            "market_id": position.market_id,
            "outcome": position.outcome,
            "amount_usdc": position.amount_usdc,
            "entry_price": position.entry_price,
            "signal_score": signal.score,
            "signal_direction": signal.direction,
            "strategy": (
                str(breakdown.get("strategy"))
                if breakdown.get("strategy") is not None
                else None
            ),
            "strategy_reason": (
                str(breakdown.get("strategy_reason"))
                if breakdown.get("strategy_reason") is not None
                else None
            ),
            "strategy_confidence": breakdown.get("strategy_confidence"),
            "strategy_metadata": breakdown.get("strategy_metadata"),
            "fee_rate": breakdown.get("fee_rate"),
            "probability_source": (
                str(breakdown.get("probability_source"))
                if breakdown.get("probability_source") is not None
                else None
            ),
            "primary_probability": (
                breakdown.get("primary_probability")
            ),
            "posterior_probability": (
                breakdown.get("posterior_probability")
            ),
            "primary_base_probability": (
                breakdown.get("primary_base_probability")
            ),
            "primary_sigma_annual": (
                breakdown.get("primary_sigma_annual")
            ),
            "primary_skip_reason": (
                breakdown.get("primary_skip_reason")
            ),
            "status": status,
            "placed_at": _utc_now().isoformat(),
        }
        try:
            self._trades_table.put_item(Item={key: _to_decimal(value) for key, value in item.items() if value is not None})
        except Exception as exc:
            self._trades_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    def _persist_settlement(
        self,
        *,
        position: Position,
        pnl_usdc: float,
        winner: str,
    ) -> None:
        if not self._trades_storage_available:
            return
        try:
            self._trades_table.update_item(
                Key={"pk": f"BTC_TRADE#{position.order_id}", "sk": "META"},
                UpdateExpression="SET #status = :status, pnl_usdc = :pnl, settled_at = :settled_at, winner = :winner",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":status": "SETTLED",
                    ":pnl": _to_decimal(float(pnl_usdc)),
                    ":settled_at": _utc_now().isoformat(),
                    ":winner": winner,
                },
            )
        except Exception as exc:
            self._trades_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    @staticmethod
    def _parse_json_list(value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return cast(list[Any], value)
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                return []
            return cast(list[Any], parsed) if isinstance(parsed, list) else []
        return []

    @staticmethod
    def _coerce_float(value: Any, *, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)
