from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, TypedDict, cast

import httpx

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.ev_engine import (
    BayesianResult,
    calculate_clob_fee_per_share,
    calculate_ev,
    check_brownian_gate,
    check_longshot,
    update_bayesian,
)
from src.btc_auto.market_finder import Market
from src.db.engine import get_table

_LOGGER = logging.getLogger(__name__)


class SignalEngineLike(Protocol):
    async def get_signal(self) -> SignalResult: ...

    def latest_candles(self) -> list[list[float]]: ...


class SymbolSignalSnapshot(TypedDict, total=False):
    symbol: str
    direction: str
    score: int
    breakdown: dict[str, Any]
    error: str


@dataclass(slots=True)
class TradeOpportunity:
    """Pure value object that describes a trade opportunity without infrastructure state."""
    symbol: str
    market: Market
    signal: SignalResult
    score: int
    fee_rate: float = 0.0
    priority_boost: bool = False
    candles: list[list[float]] = field(default_factory=list)


@dataclass(slots=True)
class ArbOpportunity:
    market: Market
    yes_price: float
    no_price: float
    combined_price: float
    fee_rate: float
    expected_profit_usdc: float


@dataclass(slots=True)
class DCAOpportunity:
    market: Market
    side: Literal["YES", "NO"]
    current_price: float
    existing_entries: int
    current_avg_cost: float
    fee_rate: float


Opportunity = ArbOpportunity | DCAOpportunity | TradeOpportunity


class CandidateSelector:
    def __init__(
        self,
        config: BTCAutoConfig,
        signal_engine_factory: Callable[[str], SignalEngineLike],
        *,
        gamma_base_url: str = "",
        clob_base_url: str = "",
        timeout: float = 10.0,
        dca_table: Any | None = None,
        table_prefix: str | None = None,
    ) -> None:
        self._config = config
        self._signal_engine_factory = signal_engine_factory
        self._gamma_base = gamma_base_url.rstrip("/")
        self._clob_base = clob_base_url.rstrip("/")
        self._timeout = timeout
        self._dca_table = dca_table
        self._table_prefix = table_prefix
        self._fee_cache: dict[str, float] = {}
        self.last_ccxt_errors: int = 0
        self.last_evaluated_symbols: list[str] = []
        self.last_symbol_signals: list[SymbolSignalSnapshot] = []
        # Engine map for the latest cycle: symbol -> engine that already ran get_signal().
        # _tick() reads the engine from here to reuse ML state (_latest_feature_vector)
        # when calling on_trade_result() after trade settlement, without creating a new engine.
        self.last_engines: dict[str, SignalEngineLike] = {}

    async def select_best_opportunity(self, markets: list[Market]) -> Opportunity | None:
        arb_opportunities: list[ArbOpportunity] = []
        dca_opportunities: list[DCAOpportunity] = []
        momentum_opportunities: list[TradeOpportunity] = []
        self.last_ccxt_errors = 0
        self.last_evaluated_symbols = []
        self.last_symbol_signals = []
        self.last_engines = {}
        self._fee_cache = {}

        gates_enabled = bool(
            self._config.ev_gate.enabled or self._config.bayesian_gate.enabled
        )

        for market in markets:
            fee_rate = await self._fetch_market_fee(market)
            arb = await self._check_arb(market, fee_rate)
            if arb is not None:
                arb_opportunities.append(arb)

            dca = await self._check_dca(market, fee_rate)
            if dca is not None:
                dca_opportunities.append(dca)

            symbol = str(market.ccxt_symbol or "").strip().upper()
            if not symbol:
                continue

            self.last_evaluated_symbols.append(symbol)
            try:
                signal_engine = self._signal_engine_factory(symbol)
                signal = await signal_engine.get_signal()
                candles = signal_engine.latest_candles() if hasattr(signal_engine, "latest_candles") else []
                self.last_engines[symbol] = signal_engine
            except Exception as exc:
                self.last_ccxt_errors += 1
                self.last_symbol_signals.append(
                    {
                        "symbol": symbol,
                        "error": str(exc),
                    }
                )
                _LOGGER.warning(
                    "[BTCA] ohlcv fetch failed for %s: %s, skipping symbol",
                    symbol,
                    exc,
                )
                continue

            self.last_symbol_signals.append(
                {
                    "symbol": symbol,
                    "direction": str(signal.direction),
                    "score": int(signal.score),
                    "breakdown": signal.breakdown,
                }
            )

            if signal.direction == "NEUTRAL":
                continue

            raw_breakdown = signal.breakdown if isinstance(signal.breakdown, dict) else {}
            ml_probability = raw_breakdown.get("ml_probability") if isinstance(raw_breakdown, dict) else None
            if gates_enabled and ml_probability is None and not self._config.brownian_gate.enabled:
                _LOGGER.info("[BTCA][MLBLOCK] symbol=%s reason=no_ml_probability", symbol)
                continue

            entry_price = self._entry_price_for_signal(signal.direction, market)
            priority_boost = False

            if self._config.longshot.enabled:
                longshot = check_longshot(
                    entry_price,
                    self._config.longshot.longshot_max_price,
                    self._config.longshot.nearcertainty_min_price,
                )
                signal.breakdown["longshot_mispricing_pct"] = float(longshot.mispricing_pct)
                signal.breakdown["longshot_priority_boost"] = 1.0 if longshot.priority_boost else 0.0
                if longshot.is_longshot:
                    _LOGGER.info(
                        "[BTCA][LONGSHOT] symbol=%s price=%.4f mispricing_pct=%.2f block=true",
                        symbol,
                        entry_price,
                        longshot.mispricing_pct,
                    )
                    continue
                priority_boost = longshot.priority_boost
                if longshot.priority_boost:
                    _LOGGER.info(
                        "[BTCA][LONGSHOT] symbol=%s price=%.4f mispricing_pct=%.2f priority_boost=true",
                        symbol,
                        entry_price,
                        longshot.mispricing_pct,
                    )

            if self._config.ev_gate.enabled and ml_probability is not None:
                ev_result = calculate_ev(
                    entry_price,
                    float(ml_probability),
                    self._config.ev_gate.min_ev_threshold,
                    fee_rate=fee_rate,
                )
                signal.breakdown["ev"] = float(ev_result.ev)
                signal.breakdown["ev_roi"] = float(ev_result.roi)
                signal.breakdown["fee_rate"] = float(fee_rate)
                signal.breakdown["ev_passes"] = 1.0 if ev_result.passes else 0.0
                _LOGGER.info(
                    "[BTCA][EV] symbol=%s price=%.4f p=%.4f fee=%.4f ev=%.6f roi=%.4f passes=%s",
                    symbol,
                    entry_price,
                    float(ev_result.your_probability),
                    float(fee_rate),
                    float(ev_result.ev),
                    float(ev_result.roi),
                    ev_result.passes,
                )
                if not ev_result.passes:
                    continue

            if self._config.bayesian_gate.enabled and ml_probability is not None:
                bayes: BayesianResult = update_bayesian(
                    prior=float(ml_probability),
                    signal=signal,
                    market=market,
                    config=self._config.bayesian_gate,
                )
                signal.breakdown["bayesian_prior"] = float(bayes.prior)
                signal.breakdown["posterior_probability"] = float(bayes.posterior)
                signal.breakdown["bayesian_evidence"] = [item.to_dict() for item in bayes.evidence_log]
                _LOGGER.info(
                    "[BTCA][BAYES] symbol=%s prior=%.4f posterior=%.4f evidence=%s",
                    symbol,
                    float(bayes.prior),
                    float(bayes.posterior),
                    [item.label for item in bayes.evidence_log],
                )
            elif ml_probability is not None:
                signal.breakdown["posterior_probability"] = float(ml_probability)

            if self._config.brownian_gate.enabled:
                closes_at = market.closes_at
                if closes_at.tzinfo is None:
                    closes_at = closes_at.replace(tzinfo=timezone.utc)
                now = datetime.now(timezone.utc)
                time_remaining = max(0.0, (closes_at - now).total_seconds())
                bm_result = check_brownian_gate(
                    direction=str(signal.direction),
                    candles=candles,
                    time_remaining_sec=time_remaining,
                    entry_price=entry_price,
                    config=self._config.brownian_gate,
                )
                signal.breakdown["bm_probability"] = float(bm_result.bm_probability)
                signal.breakdown["bm_realized_vol"] = float(bm_result.realized_vol)
                signal.breakdown["bm_btc_delta_pct"] = float(bm_result.btc_delta_pct)
                signal.breakdown["bm_time_remaining_sec"] = float(bm_result.time_remaining_sec)
                signal.breakdown["bm_directional_aligned"] = 1.0 if bm_result.directional_aligned else 0.0
                signal.breakdown["bm_passes_probability"] = 1.0 if bm_result.passes_probability else 0.0
                signal.breakdown["bm_passes_margin_of_safety"] = 1.0 if bm_result.passes_margin_of_safety else 0.0
                signal.breakdown["bm_passes"] = 1.0 if bm_result.passes else 0.0
                signal.breakdown["bm_skip_reason"] = bm_result.skip_reason
                _LOGGER.info(
                    "[BTCA][BM] symbol=%s delta=%.4f vol=%.4f t_rem=%.0fs bm_prob=%.4f aligned=%s passes_prob=%s passes_mos=%s skip=%s",
                    symbol,
                    float(bm_result.btc_delta_pct),
                    float(bm_result.realized_vol),
                    float(bm_result.time_remaining_sec),
                    float(bm_result.bm_probability),
                    bm_result.directional_aligned,
                    bm_result.passes_probability,
                    bm_result.passes_margin_of_safety,
                    bm_result.skip_reason,
                )

                if ml_probability is None and bm_result.passes:
                    ml_probability = float(bm_result.bm_probability)
                    signal.breakdown["ml_probability"] = float(bm_result.bm_probability)
                    signal.breakdown["posterior_probability"] = float(bm_result.bm_probability)
                    signal.breakdown["probability_source"] = "brownian_motion"
                    _LOGGER.info(
                        "[BTCA][BM] symbol=%s bm_as_primary_prob=%.4f reason=ml_cold_start",
                        symbol,
                        float(bm_result.bm_probability),
                    )

                if not bm_result.passes:
                    _LOGGER.info(
                        "[BTCA][BM] symbol=%s bm_gate=BLOCK reason=%s",
                        symbol,
                        bm_result.skip_reason,
                    )
                    continue

            momentum_opportunities.append(
                TradeOpportunity(
                    symbol=symbol,
                    market=market,
                    signal=signal,
                    score=int(signal.score),
                    fee_rate=fee_rate,
                    priority_boost=priority_boost,
                    candles=candles,
                )
            )

        return self._rank_all(arb_opportunities, dca_opportunities, momentum_opportunities)

    async def _check_arb(self, market: Market, fee_rate: float) -> ArbOpportunity | None:
        if not self._config.arb.enabled:
            return None

        yes = float(market.yes_price)
        no = float(market.no_price)
        combined = yes + no
        if combined >= float(self._config.arb.max_combined_price):
            return None

        yes_fee = calculate_clob_fee_per_share(yes, fee_rate)
        no_fee = calculate_clob_fee_per_share(no, fee_rate)
        profit_per_unit = 1.0 - combined - yes_fee - no_fee
        if profit_per_unit < float(self._config.arb.min_edge_usdc):
            return None

        return ArbOpportunity(
            market=market,
            yes_price=yes,
            no_price=no,
            combined_price=combined,
            fee_rate=max(0.0, float(fee_rate)),
            expected_profit_usdc=profit_per_unit,
        )

    async def _check_dca(self, market: Market, fee_rate: float) -> DCAOpportunity | None:
        if not self._config.dca.enabled:
            return None

        yes = float(market.yes_price)
        no = float(market.no_price)
        threshold = float(self._config.dca.entry_price_threshold)
        if yes < threshold:
            cheap_side: Literal["YES", "NO"] = "YES"
            cheap_price = yes
        elif no < threshold:
            cheap_side = "NO"
            cheap_price = no
        else:
            return None

        state = await self._read_dca_state(str(market.market_id), cheap_side)
        if state is None:
            state = {"entries": 0, "total_cost": 0.0, "total_size": 0.0}

        entries = max(0, int(self._coerce_float(state.get("entries"), default=0.0)))
        if entries >= int(self._config.dca.max_entries):
            return None

        total_cost = self._coerce_float(state.get("total_cost"), default=0.0)
        total_size = self._coerce_float(state.get("total_size"), default=0.0)
        avg_cost = (total_cost / total_size) if total_size > 0 else 0.0
        if avg_cost > 0.0 and avg_cost >= float(self._config.dca.max_avg_cost):
            return None

        return DCAOpportunity(
            market=market,
            side=cheap_side,
            current_price=cheap_price,
            existing_entries=entries,
            current_avg_cost=avg_cost,
            fee_rate=max(0.0, float(fee_rate)),
        )

    async def _fetch_market_fee(self, market: Market) -> float:
        market_id = str(getattr(market, "market_id", "") or "")
        if market_id in self._fee_cache:
            return self._fee_cache[market_id]

        inline_fee = self._extract_fee_rate(market)
        if inline_fee is not None:
            self._fee_cache[market_id] = inline_fee
            return inline_fee

        fee_rate = 0.02
        token_id = str(getattr(market, "yes_token", "") or "").strip()
        if self._clob_base and token_id:
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(
                        f"{self._clob_base}/fee-rate",
                        params={"token_id": token_id},
                    )
                if response.status_code == 200:
                    extracted = self._extract_fee_rate(response.json())
                    if extracted is not None:
                        self._fee_cache[market_id] = extracted
                        return extracted
            except Exception:
                pass

        condition_id = str(getattr(market, "condition_id", "") or "").strip()
        if self._clob_base and condition_id:
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(f"{self._clob_base}/markets/{condition_id}")
                if response.status_code == 200:
                    extracted = self._extract_fee_rate(response.json())
                    if extracted is not None:
                        self._fee_cache[market_id] = extracted
                        return extracted
            except Exception:
                pass

        if not self._gamma_base:
            self._fee_cache[market_id] = fee_rate
            return fee_rate

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(
                    f"{self._gamma_base}/markets",
                    params={"id": market_id, "limit": "1"},
                )
            if response.status_code == 200:
                payload = response.json()
                snapshot: dict[str, Any] | None = None
                if isinstance(payload, list):
                    rows = cast(list[object], payload)
                    for item in rows:
                        if isinstance(item, dict) and str(item.get("id")) == market_id:
                            snapshot = cast(dict[str, Any], item)
                            break
                    if snapshot is None and rows and isinstance(rows[0], dict):
                        snapshot = cast(dict[str, Any], rows[0])
                elif isinstance(payload, dict):
                    snapshot = cast(dict[str, Any], payload)
                extracted = self._extract_fee_rate(snapshot)
                if extracted is not None:
                    fee_rate = extracted
        except Exception:
            fee_rate = 0.02

        self._fee_cache[market_id] = fee_rate
        return fee_rate

    async def _read_dca_state(self, market_id: str, side: str) -> dict[str, Any] | None:
        try:
            table = self._resolve_dca_table()
            response = table.get_item(Key={"pk": f"DCA#{market_id}#{side}", "sk": "STATE"})
            item = response.get("Item") if isinstance(response, dict) else None
            return cast(dict[str, Any], item) if isinstance(item, dict) else None
        except Exception:
            return None

    def _resolve_dca_table(self) -> Any:
        if self._dca_table is None:
            self._dca_table = get_table("btc_auto_dca_state", prefix=self._table_prefix)
        return self._dca_table

    @staticmethod
    def _extract_fee_rate(payload: Any) -> float | None:
        if payload is None:
            return None
        candidates: list[Any] = []
        for key in (
            "base_fee",
            "baseFee",
            "taker_base_fee",
            "takerBaseFee",
            "taker_fee",
            "takerFee",
            "fee_rate",
            "feeRate",
        ):
            candidates.append(getattr(payload, key, None))
            if isinstance(payload, dict):
                candidates.append(payload.get(key))
        if isinstance(payload, dict):
            fees = payload.get("fees")
            if isinstance(fees, dict):
                candidates.extend(
                    [
                        fees.get("taker_base_fee"),
                        fees.get("takerBaseFee"),
                        fees.get("taker"),
                    ]
                )
        for raw in candidates:
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if value >= 0.0:
                return value
        return None

    @staticmethod
    def _coerce_float(value: Any, *, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _rank_all(
        self,
        arb: list[ArbOpportunity],
        dca: list[DCAOpportunity],
        momentum: list[TradeOpportunity],
    ) -> Opportunity | None:
        if arb:
            return max(arb, key=lambda item: item.expected_profit_usdc)
        if dca:
            return min(dca, key=lambda item: (item.existing_entries, item.current_price))
        if momentum:
            momentum.sort(key=self._ranking_key)
            return momentum[0]
        return None

    def _entry_price_for_signal(self, direction: str, market: Market) -> float:
        if str(direction).upper() == "DOWN":
            return float(market.no_price)
        return float(market.yes_price)

    @staticmethod
    def _ranking_key(opportunity: TradeOpportunity) -> tuple[int, int, datetime, float, str]:
        return (
            -int(opportunity.score),
            -int(opportunity.priority_boost),
            opportunity.market.closes_at,
            -float(opportunity.market.liquidity),
            str(opportunity.symbol),
        )
