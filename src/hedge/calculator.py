from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx
import structlog

from src.execution.clob_client import CLOBClient
from src.execution.order_builder import normalize_buy_size_for_price
from src.execution.wallet_position_provider import WalletQuote, _parse_books_payload
from src.hedge.decision import HedgeDecisionEngine
from src.hedge.models import HedgeCalculationSnapshot, HedgeMarket, HedgeResearchSnapshot, map_recommendation_label
from src.hedge.monte_carlo import HedgeMonteCarloEngine, HedgeMonteCarloResult
from src.hedge.runtime_config import HedgeRuntimeConfig, build_hedge_runtime_config
from src.hedge.sizing import HedgeSizingResult, HedgeSizingStrategyEngine

logger = structlog.get_logger()


class HedgeCalculatorError(RuntimeError):
    """Raised when quote/fee data is missing or stale."""


class HedgeCalculator:
    def __init__(
        self,
        *,
        clob_host: str = "https://clob.polymarket.com",
        fee_client: CLOBClient | None,
        bus: Any | None = None,
        metrics_publisher: Any | None = None,
        runtime_config_payload: dict[str, Any] | None = None,
        quote_timeout_seconds: float = 8.0,
        quote_stale_seconds: float = 10.0,
        slippage_reserve_pct: float = 1.0,
    ) -> None:
        self._clob_host = str(clob_host or "").rstrip("/")
        self._fee_client = fee_client
        self._bus = bus
        self._metrics = metrics_publisher
        self._quote_timeout_seconds = max(float(quote_timeout_seconds), 0.1)
        self._quote_stale_seconds = max(float(quote_stale_seconds), 0.1)
        self._slippage_reserve_pct = max(float(slippage_reserve_pct), 0.0)

        self._runtime_config = build_hedge_runtime_config(runtime_config_payload)
        self._sizing_engine = HedgeSizingStrategyEngine(runtime_config=self._runtime_config)
        self._decision_engine = HedgeDecisionEngine(runtime_config=self._runtime_config)
        self._monte_carlo_engine = HedgeMonteCarloEngine(runtime_config=self._runtime_config)

    @property
    def runtime_config(self) -> HedgeRuntimeConfig:
        return self._runtime_config

    async def calculate(
        self,
        *,
        market: HedgeMarket,
        stake_per_outcome: float,
        research_snapshot: HedgeResearchSnapshot | None = None,
        sizing_mode: str | None = None,
    ) -> HedgeCalculationSnapshot:
        if stake_per_outcome <= 0:
            raise HedgeCalculatorError("stake_per_outcome must be > 0")

        if self._bus is not None:
            self._bus.publish(
                "HEDGE_CALC_STARTED",
                {
                    "market_id": market.market_id,
                    "stake_per_outcome": float(stake_per_outcome),
                    "sizing_mode": sizing_mode or self._runtime_config.sizing.default_mode,
                },
            )

        try:
            snapshot = await self._calculate_snapshot(
                market=market,
                stake_per_outcome=stake_per_outcome,
                research_snapshot=research_snapshot,
                sizing_mode=sizing_mode,
            )
        except Exception as exc:
            if self._bus is not None:
                self._bus.publish(
                    "HEDGE_CALC_ERROR",
                    {
                        "market_id": market.market_id,
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                )
            raise

        if self._bus is not None:
            self._bus.publish(
                "HEDGE_CALC_RESULT",
                {
                    **snapshot.to_payload(),
                },
            )
        return snapshot

    async def _calculate_snapshot(
        self,
        *,
        market: HedgeMarket,
        stake_per_outcome: float,
        research_snapshot: HedgeResearchSnapshot | None,
        sizing_mode: str | None,
    ) -> HedgeCalculationSnapshot:
        if self._fee_client is None:
            raise HedgeCalculatorError("Fee client is not configured")
        if not self._clob_host:
            raise HedgeCalculatorError("CLOB host is not configured")

        outcome_a, outcome_b = market.outcome_labels
        token_a = market.token_for_outcome(outcome_a)
        token_b = market.token_for_outcome(outcome_b)

        quote_map = await self._fetch_books([token_a, token_b])
        quote_a = quote_map.get(token_a)
        quote_b = quote_map.get(token_b)
        if quote_a is None or quote_b is None:
            raise HedgeCalculatorError("Missing orderbook quote for one or more outcomes")

        ask_a = self._ensure_best_ask(quote_a, token_a)
        ask_b = self._ensure_best_ask(quote_b, token_b)
        age_a = self._ensure_fresh_quote(quote_a, token_a)
        age_b = self._ensure_fresh_quote(quote_b, token_b)

        entry_price_a = self._aggressive_buy_estimate(ask_a)
        entry_price_b = self._aggressive_buy_estimate(ask_b)
        market_prob_a, market_prob_b = self._market_probabilities_from_entry_prices(
            entry_price_a,
            entry_price_b,
        )

        p_model_a, p_model_b, hrs = self._resolve_model_probabilities(
            market_prob_a=market_prob_a,
            market_prob_b=market_prob_b,
            research_snapshot=research_snapshot,
        )
        total_capital = 2.0 * stake_per_outcome

        fee_bps_a = await self._fee_client.get_fee_rate_bps(token_a)
        fee_bps_b = await self._fee_client.get_fee_rate_bps(token_b)
        fee_rate_a = max(float(fee_bps_a) / 10_000.0, 0.0)
        fee_rate_b = max(float(fee_bps_b) / 10_000.0, 0.0)
        slippage_rate_a = self._slippage_reserve_pct / 100.0
        slippage_rate_b = self._slippage_reserve_pct / 100.0

        selected_mode = str(sizing_mode or self._runtime_config.sizing.default_mode).strip().lower()

        sizing_result = self._sizing_engine.compute(
            market_prob_a=market_prob_a,
            market_prob_b=market_prob_b,
            entry_price_a=entry_price_a,
            entry_price_b=entry_price_b,
            fee_rate_a=fee_rate_a,
            fee_rate_b=fee_rate_b,
            slippage_rate_a=slippage_rate_a,
            slippage_rate_b=slippage_rate_b,
            total_capital=total_capital,
            mode=selected_mode,
        )

        net_if_a_wins, net_if_b_wins, fee_reserve_total, slippage_reserve_total = self._scenario_nets(
            stake_a=sizing_result.stake_a,
            stake_b=sizing_result.stake_b,
            total_capital=total_capital,
            entry_price_a=entry_price_a,
            entry_price_b=entry_price_b,
            fee_rate_a=fee_rate_a,
            fee_rate_b=fee_rate_b,
            slippage_rate_a=slippage_rate_a,
            slippage_rate_b=slippage_rate_b,
        )
        decision = self._decision_engine.evaluate(
            net_if_a_wins=net_if_a_wins,
            net_if_b_wins=net_if_b_wins,
            total_capital=total_capital,
            p_model_a=p_model_a,
            p_model_b=p_model_b,
            hrs=hrs,
            mc_risk_score=None,
        )

        mc_result: HedgeMonteCarloResult | None = None
        mc_status = "not_run"
        active_sizing = sizing_result
        active_decision = decision
        active_nets = (net_if_a_wins, net_if_b_wins, fee_reserve_total, slippage_reserve_total)

        if self._runtime_config.hybrid.feature_flag and self._runtime_config.monte_carlo.enabled:
            try:
                delta_cap = self._runtime_config.hybrid.delta_cap_min + (
                    (self._runtime_config.hybrid.delta_cap_max - self._runtime_config.hybrid.delta_cap_min)
                    * max(0.0, min(hrs, 1.0))
                )
                candidates = self._sizing_engine.candidate_weight_grid(
                    base_weight_a=sizing_result.weight_a,
                    mode=sizing_result.mode,
                    low_prob_leg=sizing_result.low_prob_leg,
                    high_prob_leg=sizing_result.high_prob_leg,
                )
                mc_result = self._monte_carlo_engine.run(
                    mode=sizing_result.mode,
                    candidate_weights_a=candidates,
                    total_capital=total_capital,
                    entry_price_a=entry_price_a,
                    entry_price_b=entry_price_b,
                    fee_rate_a=fee_rate_a,
                    fee_rate_b=fee_rate_b,
                    slippage_rate_a=slippage_rate_a,
                    slippage_rate_b=slippage_rate_b,
                    p_model_a=p_model_a,
                    p_mkt_a=market_prob_a,
                    hrs=hrs,
                    high_prob_leg=sizing_result.high_prob_leg,
                    delta_cap=delta_cap,
                )
                mc_status = "ok"
            except Exception:
                mc_result = None
                mc_status = "fallback"

            if mc_result is not None:
                if abs(mc_result.selected_weight_a - sizing_result.weight_a) > 1e-6:
                    refined_mode_note = "mc_refined_allocation"
                    refined_weight_a = mc_result.selected_weight_a
                    refined_weight_b = 1.0 - refined_weight_a
                    active_sizing = HedgeSizingResult(
                        mode=sizing_result.mode,
                        weight_a=refined_weight_a,
                        weight_b=refined_weight_b,
                        stake_a=total_capital * refined_weight_a,
                        stake_b=total_capital * refined_weight_b,
                        low_prob_leg=sizing_result.low_prob_leg,
                        high_prob_leg=sizing_result.high_prob_leg,
                        sizing_note=self._combine_note(sizing_result.sizing_note, refined_mode_note),
                    )
                    active_nets = self._scenario_nets(
                        stake_a=active_sizing.stake_a,
                        stake_b=active_sizing.stake_b,
                        total_capital=total_capital,
                        entry_price_a=entry_price_a,
                        entry_price_b=entry_price_b,
                        fee_rate_a=fee_rate_a,
                        fee_rate_b=fee_rate_b,
                        slippage_rate_a=slippage_rate_a,
                        slippage_rate_b=slippage_rate_b,
                    )
                active_decision = self._decision_engine.evaluate(
                    net_if_a_wins=active_nets[0],
                    net_if_b_wins=active_nets[1],
                    total_capital=total_capital,
                    p_model_a=p_model_a,
                    p_model_b=p_model_b,
                    hrs=hrs,
                    mc_risk_score=mc_result.stats.mc_risk_score,
                )
            else:
                active_decision = decision

        gross_payout_a = active_sizing.stake_a / entry_price_a
        gross_payout_b = active_sizing.stake_b / entry_price_b
        worst_case_net = min(active_nets[0], active_nets[1])
        best_case_net = max(active_nets[0], active_nets[1])
        executable = bool(worst_case_net > 0.0)

        if self._runtime_config.hybrid.feature_flag:
            hybrid_label = active_decision.hybrid_label
            execute_allowed = active_decision.execute_allowed
        else:
            hybrid_label = map_recommendation_label(worst_case_net=worst_case_net, hrs=hrs)
            execute_allowed = executable

        logger.info(
            "hedge.decision_snapshot",
            market_id=market.market_id,
            sizing_mode=active_sizing.mode,
            stake_a=active_sizing.stake_a,
            stake_b=active_sizing.stake_b,
            sizing_weight_a=active_sizing.weight_a,
            sizing_weight_b=active_sizing.weight_b,
            hrs=hrs,
            p_mkt_a=market_prob_a,
            p_mkt_b=market_prob_b,
            p_gemini_a=None if research_snapshot is None else research_snapshot.gemini_prob_a,
            p_gemini_b=None if research_snapshot is None else research_snapshot.gemini_prob_b,
            p_model_a=p_model_a,
            p_model_b=p_model_b,
            ev_roi=active_decision.ev_roi,
            ev_score=active_decision.ev_score,
            base_hybrid_score=active_decision.base_hybrid_score,
            mc_risk_score=None if mc_result is None else mc_result.stats.mc_risk_score,
            final_hybrid_score=active_decision.final_hybrid_score,
            mc_prob_profit=None if mc_result is None else mc_result.stats.prob_profit,
            mc_p5_pnl=None if mc_result is None else mc_result.stats.p5_pnl,
            mc_cvar_95=None if mc_result is None else mc_result.stats.cvar_95,
            worst_case_net=worst_case_net,
            execute_allowed=execute_allowed,
            mc_status=mc_status,
        )

        self._emit_metric("hedge_base_hybrid_score", active_decision.base_hybrid_score)
        self._emit_metric("hedge_final_hybrid_score", active_decision.final_hybrid_score)
        self._emit_metric("hedge_ev_roi", active_decision.ev_roi)
        self._emit_metric("hedge_sizing_mode_selected_total", 1.0, mode=active_sizing.mode)
        if mc_result is not None:
            self._emit_metric("hedge_mc_risk_score", mc_result.stats.mc_risk_score)
            self._emit_metric("hedge_mc_prob_profit", mc_result.stats.prob_profit)

        # Normalize BUY sizes to exchange-safe precision (cap to 4 decimals)
        raw_size_a = active_sizing.stake_a / entry_price_a
        raw_size_b = active_sizing.stake_b / entry_price_b
        # Tick size unavailable from books payload — use builder default tick of 0.01
        norm_size_a = normalize_buy_size_for_price(raw_size_a, entry_price_a, tick_size="0.01")
        norm_size_b = normalize_buy_size_for_price(raw_size_b, entry_price_b, tick_size="0.01")

        return HedgeCalculationSnapshot(
            market_id=market.market_id,
            stake_per_outcome=float(stake_per_outcome),
            outcome_a_label=outcome_a,
            outcome_b_label=outcome_b,
            entry_price_a=entry_price_a,
            entry_price_b=entry_price_b,
            size_a=norm_size_a,
            size_b=norm_size_b,
            total_capital=total_capital,
            gross_payout_a=gross_payout_a,
            gross_payout_b=gross_payout_b,
            fee_reserve_total=active_nets[2],
            slippage_reserve_total=active_nets[3],
            net_if_a_wins=active_nets[0],
            net_if_b_wins=active_nets[1],
            worst_case_net=worst_case_net,
            best_case_net=best_case_net,
            executable=executable,
            quote_age_seconds=max(age_a, age_b),
            sizing_mode=active_sizing.mode,
            stake_a=active_sizing.stake_a,
            stake_b=active_sizing.stake_b,
            sizing_weight_a=active_sizing.weight_a,
            sizing_weight_b=active_sizing.weight_b,
            market_prob_a=market_prob_a,
            market_prob_b=market_prob_b,
            ev_net=active_decision.ev_net,
            ev_roi=active_decision.ev_roi,
            ev_score=active_decision.ev_score,
            base_hybrid_score=active_decision.base_hybrid_score,
            mc_risk_score=None if mc_result is None else mc_result.stats.mc_risk_score,
            final_hybrid_score=active_decision.final_hybrid_score,
            hybrid_label=hybrid_label,
            execute_allowed=execute_allowed,
            mc_status=mc_status,
            mc_expected_pnl=None if mc_result is None else mc_result.stats.expected_pnl,
            mc_expected_roi=None if mc_result is None else mc_result.stats.expected_roi,
            mc_prob_profit=None if mc_result is None else mc_result.stats.prob_profit,
            mc_prob_breakeven_or_better=None if mc_result is None else mc_result.stats.prob_breakeven_or_better,
            mc_p5_pnl=None if mc_result is None else mc_result.stats.p5_pnl,
            mc_p50_pnl=None if mc_result is None else mc_result.stats.p50_pnl,
            mc_p95_pnl=None if mc_result is None else mc_result.stats.p95_pnl,
            mc_cvar_95=None if mc_result is None else mc_result.stats.cvar_95,
            mc_max_draw_proxy=None if mc_result is None else mc_result.stats.max_draw_proxy,
            sizing_note=active_sizing.sizing_note,
        )

    def _emit_metric(self, metric_name: str, value: float, *, mode: str | None = None) -> None:
        if self._metrics is None:
            return
        dimensions: list[dict[str, str]] = []
        if mode is not None:
            dimensions.append({"Name": "Mode", "Value": str(mode)})
        try:
            self._metrics._put(
                metric_name,
                value=float(value),
                unit="None",
                dimensions=dimensions,
            )
        except Exception:
            logger.debug("hedge.metric_emit_failed", metric_name=metric_name)


    async def _fetch_books(self, token_ids: list[str]) -> dict[str, WalletQuote]:
        request_payload = [{"token_id": token_id} for token_id in token_ids]
        async with httpx.AsyncClient(timeout=self._quote_timeout_seconds) as client:
            response = await client.post(
                f"{self._clob_host}/books",
                json=request_payload,
            )
        if response.status_code != 200:
            raise HedgeCalculatorError(
                f"Orderbook request failed ({response.status_code})",
            )
        payload_obj: object = response.json()
        quote_rows = _parse_books_payload(payload_obj)
        if not quote_rows:
            raise HedgeCalculatorError("Orderbook payload is empty")
        return {quote.token_id: quote for quote in quote_rows}

    @staticmethod
    def _ensure_best_ask(quote: WalletQuote, token_id: str) -> float:
        best_ask = quote.best_ask
        if best_ask is None:
            raise HedgeCalculatorError(f"Missing best_ask for token {token_id}")
        if not (0.0 < best_ask < 1.0):
            raise HedgeCalculatorError(f"Invalid best_ask for token {token_id}: {best_ask}")
        return float(best_ask)

    def _ensure_fresh_quote(self, quote: WalletQuote, token_id: str) -> float:
        if quote.timestamp is None:
            raise HedgeCalculatorError(f"Missing orderbook timestamp for token {token_id}")
        now = datetime.now(timezone.utc)
        age_seconds = max((now - quote.timestamp).total_seconds(), 0.0)
        if age_seconds > self._quote_stale_seconds:
            raise HedgeCalculatorError(
                f"Orderbook quote is stale for token {token_id} ({age_seconds:.1f}s)",
            )
        return age_seconds

    @staticmethod
    def _aggressive_buy_estimate(best_ask: float) -> float:
        return min(max(float(best_ask), 0.0001), 0.9999)

    @staticmethod
    def _market_probabilities_from_entry_prices(entry_price_a: float, entry_price_b: float) -> tuple[float, float]:
        prob_sum = float(entry_price_a) + float(entry_price_b)
        if prob_sum <= 0.0:
            raise HedgeCalculatorError("Cannot derive market probability baseline from entry prices")
        return (entry_price_a / prob_sum, entry_price_b / prob_sum)

    def _resolve_model_probabilities(
        self,
        *,
        market_prob_a: float,
        market_prob_b: float,
        research_snapshot: HedgeResearchSnapshot | None,
    ) -> tuple[float, float, float]:
        if research_snapshot is None:
            return (market_prob_a, market_prob_b, 0.5)

        p_model_a = float(getattr(research_snapshot, "model_prob_a", market_prob_a))
        p_model_b = float(getattr(research_snapshot, "model_prob_b", market_prob_b))
        prob_sum = p_model_a + p_model_b
        if prob_sum <= 0.0:
            raise HedgeCalculatorError("Research model probabilities are invalid")
        p_model_a = p_model_a / prob_sum
        p_model_b = 1.0 - p_model_a
        hrs = max(0.0, min(float(research_snapshot.hrs), 1.0))
        return (p_model_a, p_model_b, hrs)

    @staticmethod
    def _scenario_nets(
        *,
        stake_a: float,
        stake_b: float,
        total_capital: float,
        entry_price_a: float,
        entry_price_b: float,
        fee_rate_a: float,
        fee_rate_b: float,
        slippage_rate_a: float,
        slippage_rate_b: float,
    ) -> tuple[float, float, float, float]:
        fee_reserve_total = (stake_a * fee_rate_a) + (stake_b * fee_rate_b)
        slippage_reserve_total = (stake_a * slippage_rate_a) + (stake_b * slippage_rate_b)
        payout_a = stake_a / entry_price_a
        payout_b = stake_b / entry_price_b
        net_if_a_wins = payout_a - total_capital - fee_reserve_total - slippage_reserve_total
        net_if_b_wins = payout_b - total_capital - fee_reserve_total - slippage_reserve_total
        return (
            net_if_a_wins,
            net_if_b_wins,
            fee_reserve_total,
            slippage_reserve_total,
        )

    @staticmethod
    def _combine_note(primary: str | None, secondary: str | None) -> str | None:
        note_parts = [part for part in (primary, secondary) if part]
        if not note_parts:
            return None
        return "; ".join(note_parts)




