from __future__ import annotations

import asyncio
import threading
from typing import Any

from src.hedge.calculator import HedgeCalculator
from src.hedge.execution import HedgeExecutionService
from src.hedge.models import HedgeCalculationSnapshot, HedgeMarket, HedgeResearchSnapshot
from src.hedge.resolver import HedgeResolver
from src.hedge.research import HedgeResearchOrchestrator


class QuickHedgeOrchestrator:
    """Runs resolve -> research -> calc, then waits for confirm/cancel events."""

    def __init__(
        self,
        *,
        bus: Any,
        resolver: HedgeResolver,
        research: HedgeResearchOrchestrator,
        calculator: HedgeCalculator,
        execution: HedgeExecutionService,
    ) -> None:
        self._bus = bus
        self._resolver = resolver
        self._research = research
        self._calculator = calculator
        self._execution = execution

        self._lock = threading.RLock()
        self._running = False
        self._pending: dict[str, Any] | None = None
        self._subscriptions_bound = False
        self._bind_subscriptions()

    def run_preview_in_thread(
        self,
        *,
        market_link: str,
        stake_per_outcome: float,
        time_check_context: dict[str, Any] | None,
        sizing_mode: str | None,
    ) -> bool:
        with self._lock:
            if self._running:
                return False
            self._running = True

        thread = threading.Thread(
            target=self._run_preview_sync,
            kwargs={
                "market_link": market_link,
                "stake_per_outcome": stake_per_outcome,
                "time_check_context": time_check_context,
                "sizing_mode": sizing_mode,
            },
            daemon=True,
            name="hedge-quick-preview",
        )
        thread.start()
        return True

    def confirm_in_thread(self) -> bool:
        with self._lock:
            pending = dict(self._pending or {})
            if not pending:
                return False
            self._running = True

        thread = threading.Thread(
            target=self._run_execute_sync,
            kwargs={"pending": pending},
            daemon=True,
            name="hedge-quick-execute",
        )
        thread.start()
        return True

    async def _run_preview_async(
        self,
        *,
        market_link: str,
        stake_per_outcome: float,
        time_check_context: dict[str, Any] | None,
        sizing_mode: str | None,
    ) -> tuple[Any, Any, Any]:
        market = await self._resolver.resolve(market_link)
        research = await self._research.run(
            market=market,
            time_check_context=time_check_context,
        )
        calc = await self._calculator.calculate(
            market=market,
            stake_per_outcome=stake_per_outcome,
            research_snapshot=research,
            sizing_mode=sizing_mode,
        )
        return market, research, calc

    def _run_preview_sync(
        self,
        *,
        market_link: str,
        stake_per_outcome: float,
        time_check_context: dict[str, Any] | None,
        sizing_mode: str | None,
    ) -> None:
        try:
            market, research, calc = asyncio.run(
                self._run_preview_async(
                    market_link=market_link,
                    stake_per_outcome=stake_per_outcome,
                    time_check_context=time_check_context,
                    sizing_mode=sizing_mode,
                )
            )
            with self._lock:
                self._pending = {
                    "market": market,
                    "research": research,
                    "calc": calc,
                    "stake_per_outcome": stake_per_outcome,
                    "sizing_mode": sizing_mode,
                }
        except Exception as exc:
            self._bus.publish(
                "HEDGE_CALC_ERROR",
                {"error": f"Quick Hedge failed: {type(exc).__name__}: {exc}"},
            )
            with self._lock:
                self._pending = None
                self._running = False
            return

        preview_payload = self._build_preview_payload(
            market=market,
            research=research,
            calc=calc,
        )
        self._bus.publish("HEDGE_QUICK_PREVIEW", preview_payload)
        with self._lock:
            self._running = False

    def _run_execute_sync(self, *, pending: dict[str, Any]) -> None:
        market = pending["market"]
        research = pending["research"]
        stake_per_outcome = pending["stake_per_outcome"]
        sizing_mode = pending.get("sizing_mode")
        try:
            asyncio.run(
                self._execution.execute(
                    market=market,
                    stake_per_outcome=stake_per_outcome,
                    research_snapshot=research,
                    sizing_mode=sizing_mode,
                )
            )
        finally:
            with self._lock:
                self._pending = None
                self._running = False

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("HEDGE_QUICK_CONFIRMED", self._on_confirmed)
        self._bus.subscribe("HEDGE_QUICK_CANCELLED", self._on_cancelled)
        self._subscriptions_bound = True

    def _on_confirmed(self, _payload: Any) -> None:
        self.confirm_in_thread()

    def _on_cancelled(self, _payload: Any) -> None:
        with self._lock:
            self._pending = None
            self._running = False

    @staticmethod
    def _build_preview_payload(
        *,
        market: HedgeMarket,
        research: HedgeResearchSnapshot,
        calc: HedgeCalculationSnapshot,
    ) -> dict[str, Any]:
        return {
            "market_id": market.market_id,
            "question": market.question,
            "outcomes": [market.outcome_labels[0], market.outcome_labels[1]],
            "sizing_mode": calc.sizing_mode,
            "stake_a": calc.stake_a,
            "stake_b": calc.stake_b,
            "sizing_weight_a": calc.sizing_weight_a,
            "sizing_weight_b": calc.sizing_weight_b,
            "worst_case_net": calc.worst_case_net,
            "best_case_net": calc.best_case_net,
            "fee_reserve_total": calc.fee_reserve_total,
            "slippage_reserve_total": calc.slippage_reserve_total,
            "hrs": research.hrs,
            "hrs_label": research.hrs_label,
            "source_weights": dict(research.source_weights),
            "stake_per_outcome": calc.stake_per_outcome,
            "market_prob_a": calc.market_prob_a,
            "market_prob_b": calc.market_prob_b,
            "gemini_prob_a": research.gemini_prob_a,
            "gemini_prob_b": research.gemini_prob_b,
            "gemini_confidence": research.gemini_confidence,
            "model_prob_a": research.model_prob_a,
            "model_prob_b": research.model_prob_b,
            "base_hybrid_score": calc.base_hybrid_score,
            "mc_risk_score": calc.mc_risk_score,
            "final_hybrid_score": calc.final_hybrid_score,
            "execute_allowed": calc.execute_allowed,
            "hybrid_label": calc.hybrid_label,
            "mc_status": calc.mc_status,
        }
