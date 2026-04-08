from __future__ import annotations

from typing import Any

import structlog

from src.execution.clob_client import CLOBClient
from src.execution.order_builder import LimitOrderRequest, SignedOrderBuilder
from src.hedge.calculator import HedgeCalculator
from src.hedge.models import (
    HedgeExecutionResult,
    HedgeLegResult,
    HedgeMarket,
    HedgeResearchSnapshot,
)

logger = structlog.get_logger()


class HedgeExecutionError(RuntimeError):
    """Raised when execution cannot continue safely."""


class HedgeExecutionService:
    def __init__(
        self,
        *,
        bus: Any,
        calculator: HedgeCalculator,
        clob_client: CLOBClient | None,
        order_builder: SignedOrderBuilder | None,
        slippage_cap_pct: float = 2.0,
        metrics_publisher: Any | None = None,
    ) -> None:
        self._bus = bus
        self._calculator = calculator
        self._clob_client = clob_client
        self._order_builder = order_builder
        self._slippage_cap_pct = max(float(slippage_cap_pct), 0.0)
        self._metrics = metrics_publisher

    async def execute(
        self,
        *,
        market: HedgeMarket,
        stake_per_outcome: float,
        research_snapshot: HedgeResearchSnapshot | None = None,
        sizing_mode: str | None = None,
    ) -> HedgeExecutionResult:
        if self._clob_client is None or self._order_builder is None:
            raise HedgeExecutionError("Execution dependencies are not configured")

        self._bus.publish(
            "HEDGE_EXEC_STARTED",
            {
                "market_id": market.market_id,
                "stake_per_outcome": float(stake_per_outcome),
                "hrs": None if research_snapshot is None else float(research_snapshot.hrs),
                "sizing_mode": sizing_mode,
            },
        )

        recalc = await self._calculator.calculate(
            market=market,
            stake_per_outcome=stake_per_outcome,
            research_snapshot=research_snapshot,
            sizing_mode=sizing_mode,
        )

        if self._calculator.runtime_config.hybrid.feature_flag:
            threshold = self._calculator.runtime_config.hybrid.execute_threshold
            if recalc.final_hybrid_score < threshold:
                error = "Execution blocked: final_hybrid_score < threshold"
                self._bus.publish(
                    "HEDGE_EXEC_ERROR",
                    {
                        "market_id": market.market_id,
                        "error": error,
                        "threshold": threshold,
                        "scores": {
                            "final_hybrid_score": recalc.final_hybrid_score,
                            "base_hybrid_score": recalc.base_hybrid_score,
                            "mc_risk_score": recalc.mc_risk_score,
                        },
                        "mc_status": recalc.mc_status,
                        "sizing_mode": recalc.sizing_mode,
                        "recalc_snapshot": recalc.to_payload(),
                    },
                )
                self._emit_metric("hedge_execute_blocked_by_score_total", 1.0, mode=recalc.sizing_mode)
                raise HedgeExecutionError(error)
        else:
            if recalc.worst_case_net <= 0.0:
                error = "Execution blocked: recalc worst_case_net <= 0"
                self._bus.publish(
                    "HEDGE_EXEC_ERROR",
                    {
                        "market_id": market.market_id,
                        "error": error,
                        "recalc_snapshot": recalc.to_payload(),
                    },
                )
                raise HedgeExecutionError(error)

        self._emit_metric("hedge_execute_allowed_total", 1.0, mode=recalc.sizing_mode)

        logger.info(
            "hedge.pre_trade_snapshot",
            market_id=market.market_id,
            stake_per_outcome=stake_per_outcome,
            sizing_mode=recalc.sizing_mode,
            stake_a=recalc.stake_a,
            stake_b=recalc.stake_b,
            worst_case_net=recalc.worst_case_net,
            best_case_net=recalc.best_case_net,
            base_hybrid_score=recalc.base_hybrid_score,
            final_hybrid_score=recalc.final_hybrid_score,
            mc_risk_score=recalc.mc_risk_score,
            mc_status=recalc.mc_status,
            hrs=None if research_snapshot is None else research_snapshot.hrs,
        )

        outcome_a, outcome_b = market.outcome_labels
        token_a = market.token_for_outcome(outcome_a)
        token_b = market.token_for_outcome(outcome_b)

        leg_1 = await self._place_buy_leg(
            leg_label=outcome_a,
            token_id=token_a,
            base_price=recalc.entry_price_a,
            size=recalc.size_a,
        )
        if not leg_1.success:
            result = HedgeExecutionResult(
                market_id=market.market_id,
                success=False,
                recalc_snapshot=recalc,
                leg_1=leg_1,
                error=leg_1.error or "leg_1_failed",
            )
            self._bus.publish("HEDGE_EXEC_ERROR", result.to_payload())
            return result

        leg_2 = await self._place_buy_leg(
            leg_label=outcome_b,
            token_id=token_b,
            base_price=recalc.entry_price_b,
            size=recalc.size_b,
        )
        if not leg_2.success:
            result = HedgeExecutionResult(
                market_id=market.market_id,
                success=False,
                recalc_snapshot=recalc,
                leg_1=leg_1,
                leg_2=leg_2,
                partial_fill_alert=True,
                error=leg_2.error or "leg_2_failed_after_leg_1_fill",
            )
            self._bus.publish("HEDGE_PARTIAL_FILL_ALERT", result.to_payload())
            logger.warning(
                "hedge.partial_fill_alert",
                market_id=market.market_id,
                leg_1=leg_1.to_payload(),
                leg_2=leg_2.to_payload(),
                sizing_mode=recalc.sizing_mode,
                base_hybrid_score=recalc.base_hybrid_score,
                final_hybrid_score=recalc.final_hybrid_score,
                mc_risk_score=recalc.mc_risk_score,
                mc_status=recalc.mc_status,
            )
            return result

        result = HedgeExecutionResult(
            market_id=market.market_id,
            success=True,
            recalc_snapshot=recalc,
            leg_1=leg_1,
            leg_2=leg_2,
            partial_fill_alert=False,
            error=None,
        )
        self._bus.publish("HEDGE_EXEC_RESULT", result.to_payload())
        logger.info(
            "hedge.post_trade_snapshot",
            market_id=market.market_id,
            leg_1=leg_1.to_payload(),
            leg_2=leg_2.to_payload(),
            success=True,
            sizing_mode=recalc.sizing_mode,
            base_hybrid_score=recalc.base_hybrid_score,
            final_hybrid_score=recalc.final_hybrid_score,
            mc_risk_score=recalc.mc_risk_score,
            mc_status=recalc.mc_status,
        )
        return result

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
                unit="Count",
                dimensions=dimensions,
            )
        except Exception:
            logger.debug("hedge.metric_emit_failed", metric_name=metric_name)


    async def _place_buy_leg(
        self,
        *,
        leg_label: str,
        token_id: str,
        base_price: float,
        size: float,
    ) -> HedgeLegResult:
        if self._clob_client is None or self._order_builder is None:
            raise HedgeExecutionError("Execution dependencies are not configured")

        capped_price = min(base_price * (1.0 + self._slippage_cap_pct / 100.0), 0.9999)
        request = LimitOrderRequest(
            token_id=token_id,
            side="BUY",
            price=capped_price,
            size=size,
        )
        try:
            signed_order = self._order_builder.build_limit_order(request)
            signed_order["feeRateBps"] = await self._clob_client.get_fee_rate_bps(token_id)
            order_result = await self._clob_client.post_signed_order(
                signed_order,
                order_type="FOK",
                post_only=False,
            )
        except Exception as exc:
            return HedgeLegResult(
                leg_label=leg_label,
                token_id=token_id,
                success=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        if not order_result.success:
            return HedgeLegResult(
                leg_label=leg_label,
                token_id=token_id,
                success=False,
                order_id=order_result.order_id,
                status=order_result.status,
                fill_price=order_result.fill_price,
                fill_size=order_result.fill_size,
                error=order_result.error or "order rejected",
            )

        return HedgeLegResult(
            leg_label=leg_label,
            token_id=token_id,
            success=True,
            order_id=order_result.order_id,
            status=order_result.status,
            fill_price=order_result.fill_price,
            fill_size=order_result.fill_size,
            error=None,
        )



