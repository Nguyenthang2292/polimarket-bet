from __future__ import annotations

import asyncio
import os
from decimal import Decimal
import threading
from typing import Any, Protocol

import structlog

from src.config import settings
from src.db.engine import get_table
from src.db.models import RiskProfileConfig
from src.enrichment.data_gatherer import DataGatherer
from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.exceptions import DataGatheringError
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.grok_client import GrokClient
from src.enrichment.pytrends_adapter import PyTrendsAdapter
from src.enrichment.serp_client import SerpApiClient
from src.enrichment.signal_extractor import SignalExtractor
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, TradeDecisionEvent, utc_now
from src.execution.quote_resolver import PolymarketQuoteResolver, QuoteResolutionError
from src.execution.nash_equilibrium import (
    NashEquilibriumPolicy,
    NashExecutionState,
    apply_nash_assignment,
    assignment_with_actual_quote_role,
)
from src.gui.event_bus import AppEventBus
from src.ingestion.polymarket_client import PolymarketAPIError, PolymarketClient
from src.paper_trading.event_helpers import publish_paper_log_line, publish_paper_status
from src.paper_trading.executor import PaperTradeExecutor
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager
from src.pipeline.bayesian_updater import BayesianStateStore, BayesianUpdater
from src.pipeline.decision_engine import DecisionEngine
from src.utils.signal_api_lock import evaluate_signal_api_lock

logger = structlog.get_logger()

DEFAULT_SCAN_INTERVAL_SECONDS = 30
DEFAULT_SCAN_MARKET_LIMIT = 5

_PROFILE_FALLBACKS: dict[str, RiskProfileConfig] = {
    "light": RiskProfileConfig(
        name="light",
        max_loss_day_pct=2.0,
        max_stake_trade_pct=1.0,
        max_open_positions=3,
        kelly_fraction=0.25,
        kelly_cap_pct=2.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=3,
        martingale_max_exposure_pct=5.0,
    ),
    "balanced": RiskProfileConfig(
        name="balanced",
        max_loss_day_pct=5.0,
        max_stake_trade_pct=3.0,
        max_open_positions=7,
        kelly_fraction=0.5,
        kelly_cap_pct=5.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=5,
        martingale_max_exposure_pct=10.0,
    ),
    "aggressive": RiskProfileConfig(
        name="aggressive",
        max_loss_day_pct=10.0,
        max_stake_trade_pct=30.0,
        max_open_positions=15,
        kelly_fraction=0.75,
        kelly_cap_pct=10.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=8,
        martingale_max_exposure_pct=20.0,
    ),
}


class MarketClientLike(Protocol):
    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]: ...


class EnrichmentServiceLike(Protocol):
    async def process(self, event: MarketCandidateEvent) -> EnrichedSignalEvent: ...


class QuoteResolverLike(Protocol):
    async def resolve(self, decision: Any) -> Any: ...


class IChingFilterLike(Protocol):
    async def check_candidate(self, market_id: str) -> bool: ...


class _NullPublisher:
    def publish(self, _event: Any) -> None:
        return None


def _setting_value(value: Any) -> str:
    return str(getattr(value, "value", value))


def _coerce_number(value: Any) -> float:
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _bayesian_updating_enabled() -> bool:
    value = str(os.getenv("BAYESIAN_UPDATING_ENABLED", "true")).strip().lower()
    if not value:
        return True
    return value in {"1", "true", "yes", "on"}


def _bayes_state_ttl_sec() -> float:
    raw = str(os.getenv("BAYES_STATE_TTL_SEC", "")).strip()
    if not raw:
        return 3600.0
    try:
        return max(float(raw), 1.0)
    except ValueError:
        return 3600.0


def _default_profile_loader(profile_name: str) -> RiskProfileConfig:
    normalized = profile_name.strip().lower()
    table = get_table("risk_profile_configs")
    response = table.get_item(Key={"pk": "RISK_PROFILE", "sk": normalized})
    item = response.get("Item")
    if isinstance(item, dict):
        return RiskProfileConfig(
            name=str(item["name"]),
            max_loss_day_pct=_coerce_number(item["max_loss_day_pct"]),
            max_stake_trade_pct=_coerce_number(item["max_stake_trade_pct"]),
            max_open_positions=int(item["max_open_positions"]),
            kelly_fraction=_coerce_number(item["kelly_fraction"]),
            kelly_cap_pct=_coerce_number(item["kelly_cap_pct"]),
            martingale_strategy=str(item.get("martingale_strategy") or "CLASSIC"),
            martingale_max_steps=int(item.get("martingale_max_steps", 5)),
            martingale_max_exposure_pct=_coerce_number(item.get("martingale_max_exposure_pct", 10.0)),
        )
    fallback = _PROFILE_FALLBACKS.get(normalized)
    if fallback is None:
        raise KeyError(f"Unknown risk profile: {profile_name}")
    return fallback


def build_default_enrichment_service(event_bus: AppEventBus) -> EnrichmentService:
    grok_client = GrokClient(
        api_key=settings.grok_api_key,
        base_url=settings.grok_base_url,
        timeout=settings.grok_timeout,
        max_retries=settings.grok_max_retries,
    )

    if not settings.gemini_text_api_key:
        raise ValueError("GEMINI_TEXT_API_KEY is required for enrichment extraction")

    gemini_client = GeminiTextClient(
        api_key=settings.gemini_text_api_key,
        model=settings.gemini_text_model,
    )
    serp_client = SerpApiClient(
        api_key=settings.serpapi_api_key,
        max_results=settings.serpapi_max_results,
        timeout=settings.serpapi_timeout,
    )
    pytrends_adapter = PyTrendsAdapter(
        alpha_api_key=settings.google_trends_alpha_api_key,
        alpha_bearer_token=settings.google_trends_alpha_bearer_token,
    )
    data_gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
    )
    extractor = SignalExtractor(gemini_client=gemini_client)
    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        event_bus=event_bus,
    )


class PaperTradingRuntime:
    def __init__(
        self,
        *,
        bus: AppEventBus,
        repository: PaperRepository,
        session_manager: PaperSessionManager,
        market_client: MarketClientLike | None = None,
        enrichment_service: EnrichmentServiceLike | None = None,
        quote_resolver: QuoteResolverLike | None = None,
        executor: PaperTradeExecutor | None = None,
        profile_loader: Any | None = None,
        poll_seconds: int = DEFAULT_SCAN_INTERVAL_SECONDS,
        market_limit: int = DEFAULT_SCAN_MARKET_LIMIT,
    ) -> None:
        self._bus = bus
        self._repository = repository
        self._session_manager = session_manager
        self._market_client = market_client or PolymarketClient()
        self._enrichment_service = enrichment_service or build_default_enrichment_service(bus)
        self._quote_resolver = quote_resolver or PolymarketQuoteResolver()
        self._executor = executor or PaperTradeExecutor(repository=repository, session_manager=session_manager)
        self._profile_loader = profile_loader or _default_profile_loader
        self._bayesian_state_store = BayesianStateStore()
        self._bayesian_updater = BayesianUpdater(self._bayesian_state_store)
        self._nash_state = NashExecutionState.create(int(getattr(settings, "nash_window_size", 100)))
        self._nash_policy = NashEquilibriumPolicy(self._nash_state)
        self._poll_seconds = poll_seconds
        self._market_limit = market_limit
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._scan_enabled = bool(settings.paper_mode)
        self._iching_filter: IChingFilterLike | None = None
        self._thread_started = False
        self._thread = threading.Thread(target=self._loop, daemon=True, name="paper-trading-runtime")

    def start(self) -> None:
        if self._thread.is_alive():
            self._wake_event.set()
            return
        publish_paper_status(
            self._bus,
            source="paper-runtime",
            scope="engine",
            state="RUNNING" if self._scan_enabled and settings.paper_mode else "STOPPED",
            reason="paper trading runtime starting",
        )
        publish_paper_log_line(
            self._bus,
            source="paper-runtime",
            message="paper trading runtime starting",
            state="RUNNING" if self._scan_enabled and settings.paper_mode else "STOPPED",
            poll_seconds=self._poll_seconds,
            market_limit=self._market_limit,
        )
        self._thread_started = True
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        publish_paper_status(
            self._bus,
            source="paper-runtime",
            scope="engine",
            state="STOPPED",
            reason="paper trading runtime stopping",
        )
        publish_paper_log_line(
            self._bus,
            source="paper-runtime",
            message="paper trading runtime stopping",
            state="STOPPED",
        )
        if self._thread_started:
            self._thread.join(timeout=5)

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)
        publish_paper_status(
            self._bus,
            source="paper-runtime",
            scope="engine",
            state="RUNNING" if self._scan_enabled and settings.paper_mode else "STOPPED",
            reason="paper trading runtime scan enabled" if self._scan_enabled else "paper trading runtime scan disabled",
        )
        publish_paper_status(
            self._bus,
            source="paper-runtime",
            scope="scan",
            state="IDLE" if self._scan_enabled and settings.paper_mode else "STOPPED",
            reason="paper trading runtime waiting for next scan" if self._scan_enabled else "paper trading runtime paused",
        )
        publish_paper_log_line(
            self._bus,
            source="paper-runtime",
            message="paper trading runtime scan started" if self._scan_enabled else "paper trading runtime scan stopped",
            state="RUNNING" if self._scan_enabled and settings.paper_mode else "STOPPED",
        )
        self._wake_event.set()

    def is_scan_enabled(self) -> bool:
        return bool(self._scan_enabled)

    def _build_iching_filter(self) -> IChingFilterLike | None:
        if not bool(settings.iching_filter_enabled):
            return None

        api_key = _setting_value(settings.gemini_text_api_key).strip()
        if not api_key:
            raise ValueError("iching_filter_enabled=True but GEMINI_TEXT_API_KEY is empty")

        from src.iching.filter import IChingFilter

        llm_client = GeminiTextClient(
            api_key=api_key,
            model=_setting_value(settings.gemini_text_model),
        )
        return IChingFilter(llm_client=llm_client, bus=self._bus)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            if not self._scan_enabled:
                self._wake_event.wait(0.25)
                self._wake_event.clear()
                continue
            try:
                asyncio.run(self.run_cycle())
            except Exception as exc:
                logger.warning("paper.runtime_cycle_failed", error=str(exc))
                publish_paper_status(
                    self._bus,
                    source="paper-runtime",
                    scope="scan",
                    state="ERROR",
                    reason="paper runtime cycle failed",
                    error=str(exc),
                )
                publish_paper_log_line(
                    self._bus,
                    source="paper-runtime",
                    level="warning",
                    message=f"paper runtime cycle failed: {exc}",
                    state="ERROR",
                )
            self._wake_event.wait(self._poll_seconds)
            self._wake_event.clear()

    async def run_cycle(self) -> None:
        if not settings.paper_mode:
            publish_paper_status(
                self._bus,
                source="paper-runtime",
                scope="engine",
                state="STOPPED",
                reason="paper mode disabled",
            )
            return

        if not self._repository.is_storage_available():
            publish_paper_status(
                self._bus,
                source="paper-runtime",
                scope="scan",
                state="ERROR",
                reason="paper storage unavailable",
            )
            publish_paper_log_line(
                self._bus,
                source="paper-runtime",
                level="warning",
                message="paper runtime storage unavailable",
                state="ERROR",
            )
            return

        publish_paper_status(
            self._bus,
            source="paper-runtime",
            scope="engine",
            state="RUNNING",
            reason="paper mode enabled",
        )
        publish_paper_status(
            self._bus,
            source="paper-runtime",
            scope="scan",
            state="SCANNING",
            reason="market scan started",
        )
        publish_paper_log_line(
            self._bus,
            source="paper-runtime",
            message="paper market scan started",
            state="SCANNING",
        )

        try:
            markets = await self._market_client.fetch_sports_markets()
        except PolymarketAPIError as exc:
            publish_paper_status(
                self._bus,
                source="paper-runtime",
                scope="scan",
                state="ERROR",
                reason="polymarket market scan failed",
                error=str(exc),
            )
            publish_paper_log_line(
                self._bus,
                source="paper-runtime",
                level="warning",
                message=f"paper market scan failed: {exc}",
                state="ERROR",
            )
            return

        session = self._session_manager.get_active_session()
        profile = self._profile_loader(_setting_value(settings.risk_profile))
        open_positions = self._repository.list_open_positions(session_id=session.session_id)
        open_market_ids = {position.market_id for position in open_positions}
        available_slots = max(profile.max_open_positions - len(open_positions), 0)
        lock_state = evaluate_signal_api_lock(open_position_count=len(open_positions))

        if lock_state.locked:
            publish_paper_status(
                self._bus,
                source="paper-runtime",
                scope="scan",
                state="IDLE",
                reason=lock_state.reason,
                open_positions=lock_state.open_positions,
            )
            publish_paper_log_line(
                self._bus,
                source="paper-runtime",
                message=f"paper scan idle: {lock_state.reason}",
                state="IDLE",
                open_positions=lock_state.open_positions,
            )
            return

        scan_limit = min(self._market_limit, available_slots)
        candidates = sorted(
            (market for market in markets if market.market_id not in open_market_ids),
            key=lambda market: (market.liquidity, market.volume),
            reverse=True,
        )[:scan_limit]

        logger.info(
            "paper.runtime_scan_selected",
            fetched=len(markets),
            selected=len(candidates),
            open_positions=len(open_positions),
            available_slots=available_slots,
        )
        publish_paper_log_line(
            self._bus,
            source="paper-runtime",
            message=(
                f"paper market scan selected fetched={len(markets)} "
                f"selected={len(candidates)} open_positions={len(open_positions)} "
                f"available_slots={available_slots}"
            ),
            state="SCANNING",
        )

        if available_slots <= 0:
            publish_paper_status(
                self._bus,
                source="paper-runtime",
                scope="scan",
                state="IDLE",
                reason="max open positions reached",
                open_positions=len(open_positions),
            )
            publish_paper_log_line(
                self._bus,
                source="paper-runtime",
                message="paper scan idle: max open positions reached",
                state="IDLE",
                open_positions=len(open_positions),
            )
            return

        if _bayesian_updating_enabled():
            self._bayesian_state_store.prune_stale(_bayes_state_ttl_sec())

        scanned = 0
        entered = 0
        for candidate in candidates:
            if self._stop_event.is_set():
                break
            scanned += 1
            logger.info("paper.runtime_scan_market", market_id=candidate.market_id, liquidity=candidate.liquidity)
            publish_paper_log_line(
                self._bus,
                source="paper-runtime",
                message=f"paper scanning market {candidate.market_id}",
                state="SCANNING",
                market_id=candidate.market_id,
            )

            try:
                signal = await self._enrichment_service.process(candidate)
            except DataGatheringError as exc:
                logger.warning(
                    "paper.runtime_data_gathering_failed",
                    market_id=candidate.market_id,
                    error=str(exc),
                )
                publish_paper_log_line(
                    self._bus,
                    source="paper-runtime",
                    level="warning",
                    message=f"paper enrichment data gathering failed for {candidate.market_id}: {exc}",
                    state="ERROR",
                    market_id=candidate.market_id,
                )
                continue

            if _bayesian_updating_enabled():
                try:
                    signal = self._bayesian_updater.update_signal(candidate=candidate, signal=signal)
                except Exception as exc:
                    logger.warning(
                        "bayesian_updater_failed_open",
                        market_id=candidate.market_id,
                        error=str(exc),
                    )

            current_session = self._session_manager.get_active_session()
            current_open_positions = self._repository.list_open_positions(session_id=current_session.session_id)
            decision_engine = DecisionEngine(
                bankroll=current_session.current_bankroll,
                open_positions=len(current_open_positions),
                daily_loss_pct=self._estimate_session_loss_pct(current_session),
                event_bus=self._bus,
            )
            decision = decision_engine.decide(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=_setting_value(settings.sizing_mode),
            )
            if decision.action != "ENTER":
                continue

            if bool(settings.iching_filter_enabled):
                if self._iching_filter is None:
                    try:
                        self._iching_filter = self._build_iching_filter()
                    except Exception as exc:
                        logger.warning("paper.runtime_iching_init_failed", error=str(exc))
                        publish_paper_log_line(
                            self._bus,
                            source="paper-runtime",
                            level="warning",
                            message=f"I-Ching filter init failed: {exc}. skip {candidate.market_id}",
                            state="ERROR",
                            market_id=candidate.market_id,
                        )
                        continue

                if self._iching_filter is None:
                    publish_paper_log_line(
                        self._bus,
                        source="paper-runtime",
                        level="warning",
                        message=f"I-Ching filter unavailable. skip {candidate.market_id}",
                        state="ERROR",
                        market_id=candidate.market_id,
                    )
                    continue

                try:
                    iching_approved = await self._iching_filter.check_candidate(candidate.market_id)
                except Exception as exc:
                    logger.warning("paper.runtime_iching_failed", market_id=candidate.market_id, error=str(exc))
                    publish_paper_log_line(
                        self._bus,
                        source="paper-runtime",
                        level="warning",
                        message=f"I-Ching filter error: {exc}. skip {candidate.market_id}",
                        state="ERROR",
                        market_id=candidate.market_id,
                    )
                    continue

                if not iching_approved:
                    publish_paper_log_line(
                        self._bus,
                        source="paper-runtime",
                        level="info",
                        message=f"I-Ching filter: skip {candidate.market_id} (verdict NO)",
                        market_id=candidate.market_id,
                    )
                    continue

            assignment = self._nash_policy.assign(
                candidate=candidate,
                signal=signal,
                decision=decision,
            )
            decision = apply_nash_assignment(decision, assignment)
            if assignment.action == "SKIP":
                self._publish_paper_signal_event(
                    decision=decision,
                    signal=signal,
                    phase="SKIP",
                    summary=", ".join(decision.reasons) or "decision: SKIP by Nash policy",
                    success=False,
                    error_message="decision: SKIP by Nash policy",
                )
                publish_paper_log_line(
                    self._bus,
                    source="paper-runtime",
                    level="info",
                    message=f"Nash policy: skip {candidate.market_id}",
                    market_id=candidate.market_id,
                )
                continue

            try:
                quote = await self._quote_resolver.resolve(decision)
                result = await self._executor.execute_enter(
                    decision, quote, resolve_time=candidate.resolve_time
                )
                self._nash_state.record(assignment_with_actual_quote_role(assignment, quote))
            except QuoteResolutionError as exc:
                logger.warning("paper.runtime_quote_resolution_failed", market_id=candidate.market_id, error=str(exc))
                publish_paper_log_line(
                    self._bus,
                    source="paper-runtime",
                    level="warning",
                    message=f"paper quote resolution failed for {candidate.market_id}: {exc}",
                    state="ERROR",
                    market_id=candidate.market_id,
                )
                continue

            if result.success:
                entered += 1
                open_market_ids.add(candidate.market_id)
                logger.info(
                    "paper.runtime_trade_entered",
                    market_id=candidate.market_id,
                    side=decision.side,
                    stake_usdc=decision.stake_usdc,
                    price=quote.price,
                )
                publish_paper_log_line(
                    self._bus,
                    source="paper-runtime",
                    message=(
                        f"paper trade entered market={candidate.market_id} "
                        f"side={decision.side} stake={decision.stake_usdc:.2f} price={quote.price:.4f}"
                    ),
                    market_id=candidate.market_id,
                )
                if lock_state.enabled:
                    publish_paper_log_line(
                        self._bus,
                        source="paper-runtime",
                        message=f"paper signal api lock armed after {candidate.market_id}",
                        state="IDLE",
                        market_id=candidate.market_id,
                    )
                    break
            else:
                logger.warning(
                    "paper.runtime_trade_rejected",
                    market_id=candidate.market_id,
                    error=result.error_message,
                )
                publish_paper_log_line(
                    self._bus,
                    source="paper-runtime",
                    level="warning",
                    message=f"paper trade rejected for {candidate.market_id}: {result.error_message}",
                    state="ERROR",
                    market_id=candidate.market_id,
                )

            current_open_positions = self._repository.list_open_positions(session_id=current_session.session_id)
            if len(current_open_positions) >= profile.max_open_positions:
                break

        publish_paper_status(
            self._bus,
            source="paper-runtime",
            scope="scan",
            state="IDLE",
            reason="market scan completed",
            scanned=scanned,
            entered=entered,
        )
        publish_paper_log_line(
            self._bus,
            source="paper-runtime",
            message=f"paper market scan completed scanned={scanned} entered={entered}",
            state="IDLE",
        )

    def _publish_paper_signal_event(
        self,
        *,
        decision: TradeDecisionEvent,
        signal: EnrichedSignalEvent | None,
        phase: str,
        summary: str,
        success: bool,
        error_message: str | None,
    ) -> None:
        self._bus.publish(
            "PAPER_SIGNAL_EVENT",
            {
                "market_id": decision.market_id,
                "phase": str(phase).upper(),
                "action": decision.action,
                "side": decision.side,
                "stake_usdc": decision.stake_usdc,
                "profile": decision.profile,
                "sizing_mode": decision.sizing_mode,
                "execution_role": decision.execution_role,
                "execution_order_type": decision.execution_order_type,
                "execution_price_mode": decision.execution_price_mode,
                "market_category": decision.market_category,
                "nash_target_maker_ratio": decision.nash_target_maker_ratio,
                "nash_observed_maker_ratio": decision.nash_observed_maker_ratio,
                "nash_observed_taker_ratio": decision.nash_observed_taker_ratio,
                "nash_observed_contrarian_ratio": decision.nash_observed_contrarian_ratio,
                "nash_contrarian": decision.nash_contrarian,
                "nash_crowd_regime": decision.nash_crowd_regime,
                "nash_reason": decision.nash_reason,
                "model_yes_probability": decision.model_yes_probability,
                "market_yes_probability": decision.market_yes_probability,
                "edge_score": decision.edge_score,
                "final_confidence": decision.final_confidence,
                "confidence_score": signal.confidence_score if signal is not None else None,
                "predicted_yes_probability": signal.predicted_yes_probability if signal is not None else None,
                "effective_yes_probability": (
                    signal.bayesian_posterior_yes_probability
                    if signal is not None and signal.bayesian_posterior_yes_probability is not None
                    else (signal.predicted_yes_probability if signal is not None else None)
                ),
                "base_predicted_yes_probability": signal.base_predicted_yes_probability if signal is not None else None,
                "agreement_ratio": signal.agreement_ratio if signal is not None else None,
                "source_quality": signal.source_quality if signal is not None else None,
                "enrichment_status": signal.enrichment_status if signal is not None else None,
                "enrichment_source": signal.enrichment_source if signal is not None else None,
                "bayesian_prior_yes_probability": signal.bayesian_prior_yes_probability if signal is not None else None,
                "bayesian_posterior_yes_probability": (
                    signal.bayesian_posterior_yes_probability if signal is not None else None
                ),
                "bayesian_likelihood_ratio": signal.bayesian_likelihood_ratio if signal is not None else None,
                "bayesian_adjusted_likelihood_ratio": (
                    signal.bayesian_adjusted_likelihood_ratio if signal is not None else None
                ),
                "bayesian_reliability": signal.bayesian_reliability if signal is not None else None,
                "bayesian_update_count": signal.bayesian_update_count if signal is not None else 0,
                "bayesian_evidence_hash": signal.bayesian_evidence_hash if signal is not None else None,
                "bayesian_duplicate_evidence": signal.bayesian_duplicate_evidence if signal is not None else False,
                "bayesian_posterior_capped": signal.bayesian_posterior_capped if signal is not None else False,
                "bayesian_market_anchor_gap": signal.bayesian_market_anchor_gap if signal is not None else None,
                "degraded": signal.degraded if signal is not None else False,
                "missing_sources": list(signal.missing_sources) if signal is not None else [],
                "penalty_applied": signal.penalty_applied if signal is not None else 0.0,
                "fallback_used": signal.fallback_used if signal is not None else False,
                "reasons": list(decision.reasons),
                "summary": summary,
                "success": success,
                "error_message": error_message,
                "source": "paper_trading.runtime",
                "timestamp": utc_now().isoformat(),
            },
        )

    @staticmethod
    def _estimate_session_loss_pct(session: Any) -> float:
        starting_bankroll = float(getattr(session, "starting_bankroll", 0.0) or 0.0)
        current_bankroll = float(getattr(session, "current_bankroll", 0.0) or 0.0)
        if starting_bankroll <= 0 or current_bankroll >= starting_bankroll:
            return 0.0
        return ((starting_bankroll - current_bankroll) / starting_bankroll) * 100.0
