from __future__ import annotations

import asyncio
import inspect
import os
from dataclasses import dataclass
import threading
import time
from typing import Any, Callable, Literal, Protocol, cast

import structlog

from src.config import settings
from src.db.models import RiskProfileConfig
from src.enrichment.data_gatherer import DataGatherer
from src.enrichment.dual_signal_extractor import DualSignalExtractor
from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.deepseek_text_client import DeepSeekTextClient
from src.enrichment.fallback_llm_client import FallbackLLMClient
from src.enrichment.gemini_text_client import GeminiTextClient
from src.live_trading.prefilter.prefilter_queue import PrefilterPriorityQueue
from src.enrichment.provider_breaker_instances import build_circuit_breaker
from src.enrichment.provider_circuit import ProviderCircuitBreaker, ProviderName
from src.enrichment.pytrends_adapter import PyTrendsAdapter
from src.enrichment.serp_client import SerpApiClient
from src.enrichment.signal_extractor import SignalExtractor
from src.events.schemas import EnrichedSignalEvent, ExecutionResultEvent, MarketCandidateEvent, TradeDecisionEvent, utc_now
from src.execution.clob_client import CLOBClient
from src.execution.maker_execution_manager import MakerExecutionManager
from src.execution.nash_equilibrium import (
    NashEquilibriumPolicy,
    NashExecutionState,
    apply_nash_assignment,
    assignment_with_actual_quote_role,
)
from src.execution.order_builder import SignedOrderBuilder
from src.execution.quote_resolver import MAX_ENTRY_PRICE, MIN_ENTRY_PRICE, PolymarketQuoteResolver
from src.execution.trade_executor import ExecutionQuote, TradeExecutor, resolve_minimum_tradable_stake_usdc
from src.gui.models.open_orders_fetcher import OpenOrdersFetcher
from src.gui.event_bus import AppEventBus
from src.ingestion.polymarket_client import PolymarketAPIError, PolymarketClient, filter_markets_for_live_trading
from src.live_trading.information_ledger import InformationTradeLedger
from src.live_trading.information_reconciler import InformationSettlementReconciler
from src.paper_trading.runtime import _PROFILE_FALLBACKS, _default_profile_loader, _setting_value
from src.pipeline.bayesian_updater import BayesianStateStore, BayesianUpdater
from src.pipeline.decision_engine import DecisionEngine
from src.utils.signal_api_lock import evaluate_signal_api_lock

logger: Any = structlog.get_logger()

DEFAULT_CYCLE_SECONDS = 300.0
DEFAULT_MARKET_LIMIT = 30
_LIVE_STATUS_SOURCE = "live_trading.runtime"
DEFAULT_MIN_TRADE_LIQUIDITY = 10_000.0
LIVE_LOW_BALANCE_THRESHOLD_USDC = 20.0
LIVE_LOW_BALANCE_FIXED_STAKE_USDC = 1.0
LIVE_LOW_BALANCE_MARKET_MIN_UPLIFT_MAX_USDC = 5.0
LIVE_QUARTER_KELLY_FRACTION = 0.25


def _max_concurrent_live_orders() -> int:
    try:
        return max(int(getattr(settings, "max_concurrent_live_orders", 5)), 1)
    except (TypeError, ValueError):
        return 5


def _enrich_only_timeout_sec() -> float:
    raw = os.getenv("ENRICH_ONLY_TIMEOUT_SEC", "")
    if raw.strip():
        try:
            return max(float(raw), 10.0)
        except ValueError:
            pass
    return 600.0


def _minimum_trade_liquidity() -> float:
    try:
        return max(float(getattr(settings, "min_trade_liquidity", DEFAULT_MIN_TRADE_LIQUIDITY)), 0.0)
    except (TypeError, ValueError):
        return DEFAULT_MIN_TRADE_LIQUIDITY


def _live_low_balance_threshold_usdc() -> float:
    try:
        return max(float(os.getenv("LIVE_LOW_BALANCE_THRESHOLD_USDC", LIVE_LOW_BALANCE_THRESHOLD_USDC)), 0.0)
    except ValueError:
        return LIVE_LOW_BALANCE_THRESHOLD_USDC


def _live_low_balance_fixed_stake_usdc() -> float:
    try:
        return max(float(os.getenv("LIVE_LOW_BALANCE_FIXED_STAKE_USDC", LIVE_LOW_BALANCE_FIXED_STAKE_USDC)), 0.0)
    except ValueError:
        return LIVE_LOW_BALANCE_FIXED_STAKE_USDC


def _live_low_balance_market_min_uplift_max_usdc() -> float:
    try:
        value = float(
            os.getenv(
                "LIVE_LOW_BALANCE_MARKET_MIN_UPLIFT_MAX_USDC",
                LIVE_LOW_BALANCE_MARKET_MIN_UPLIFT_MAX_USDC,
            )
        )
    except ValueError:
        return LIVE_LOW_BALANCE_MARKET_MIN_UPLIFT_MAX_USDC
    return max(value, _live_low_balance_fixed_stake_usdc())


def _live_quarter_kelly_fraction() -> float:
    try:
        value = float(os.getenv("LIVE_TRADING_KELLY_FRACTION", LIVE_QUARTER_KELLY_FRACTION))
    except ValueError:
        return LIVE_QUARTER_KELLY_FRACTION
    return min(max(value, 0.01), 1.0)


def _live_sizing_profile_and_mode(profile: RiskProfileConfig, bankroll: float) -> tuple[RiskProfileConfig, str]:
    if bankroll < _live_low_balance_threshold_usdc():
        return profile, _setting_value(settings.sizing_mode)
    return profile.model_copy(update={"kelly_fraction": _live_quarter_kelly_fraction()}), "kelly"


def _apply_live_position_size_policy(decision: TradeDecisionEvent, bankroll: float) -> TradeDecisionEvent:
    if decision.action != "ENTER":
        return decision
    if bankroll >= _live_low_balance_threshold_usdc():
        return decision

    fixed_stake = _live_low_balance_fixed_stake_usdc()
    reasons = list(decision.reasons)
    reasons.append(
        (
            "live_low_balance_fixed_stake "
            f"balance={bankroll:.2f} threshold={_live_low_balance_threshold_usdc():.2f} "
            f"stake={fixed_stake:.2f}"
        )
    )
    return decision.model_copy(
        update={
            "stake_usdc": fixed_stake,
            "sizing_mode": "fixed_low_balance",
            "reasons": reasons,
        }
    )


def _apply_live_minimum_tradable_size_policy(
    decision: TradeDecisionEvent,
    quote: ExecutionQuote,
) -> TradeDecisionEvent:
    if decision.action != "ENTER":
        return decision
    if decision.sizing_mode != "fixed_low_balance":
        return decision
    if not decision.stake_usdc or decision.stake_usdc <= 0:
        return decision

    required_stake = resolve_minimum_tradable_stake_usdc(quote)
    if required_stake is None or required_stake <= decision.stake_usdc:
        return decision

    max_uplift_stake = _live_low_balance_market_min_uplift_max_usdc()
    reasons = list(decision.reasons)
    if required_stake > max_uplift_stake:
        reasons.append(
            (
                "live_low_balance_market_min_exceeds_cap "
                f"target_stake={decision.stake_usdc:.2f} required_stake={required_stake:.2f} "
                f"cap={max_uplift_stake:.2f}"
            )
        )
        return decision.model_copy(update={"reasons": reasons})

    reasons.append(
        (
            "live_low_balance_market_min_uplift "
            f"target_stake={decision.stake_usdc:.2f} required_stake={required_stake:.2f} "
            f"cap={max_uplift_stake:.2f}"
        )
    )
    return decision.model_copy(
        update={
            "stake_usdc": required_stake,
            "sizing_mode": "fixed_low_balance_market_min",
            "reasons": reasons,
        }
    )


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


def _candidate_is_tradable(candidate: MarketCandidateEvent, *, min_liquidity: float | None = None) -> bool:
    liquidity_floor = _minimum_trade_liquidity() if min_liquidity is None else max(float(min_liquidity), 0.0)
    return (
        MIN_ENTRY_PRICE <= candidate.implied_prob_yes <= MAX_ENTRY_PRICE
        and candidate.liquidity >= liquidity_floor
    )


def _is_polymarket_geoblocked_error(error_message: str | None) -> bool:
    if not error_message:
        return False
    normalized = error_message.lower()
    return "restricted in your region" in normalized or "geoblock" in normalized


@dataclass(frozen=True)
class _ExecutionCooldownState:
    retry_at: float
    reason: str
    detail: str | None = None


ExecutionFailureKind = Literal["none", "market", "transient", "account_circuit"]


def _classify_execution_failure(
    result: ExecutionResultEvent,
    exc: BaseException | None = None,
) -> tuple[ExecutionFailureKind, str]:
    message = str(result.error_message or exc or "")
    normalized = message.lower()

    if _is_polymarket_geoblocked_error(message):
        return "account_circuit", "geoblocked"

    if result.order_status and str(result.order_status).strip().upper() == "SKIPPED":
        return "none", "local_skip"

    market_markers = (
        "market missing clobtokenids",
        "gamma market payload is invalid",
        "invalid token",
        "market closed",
        "not accepting orders",
        "orderbook not found",
        "no such market",
    )
    if any(marker in normalized for marker in market_markers):
        return "market", "market_unavailable"

    transient_markers = (
        "timeout",
        "temporarily",
        "connection",
        "rate limit",
        "too many requests",
        "service not ready",
        "status_code=425",
        "maker-safe executable price",
        "best bid missing",
        "crosses book",
        "invalid post-only order",
    )
    if any(marker in normalized for marker in transient_markers):
        return "transient", "transient_execution_error"

    return "transient", "unknown_execution_error"

class DynamoReaderLike(Protocol):
    def get_open_positions(self) -> list[dict[str, Any]]: ...

    def get_account_balance_allowance(self) -> dict[str, Any] | None: ...


class MarketClientLike(Protocol):
    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]: ...


class EnrichmentServiceLike(Protocol):
    async def enrich_only(self, event: MarketCandidateEvent, call_source: str = "unspecified") -> Any: ...


class QuoteResolverLike(Protocol):
    async def resolve(self, decision: TradeDecisionEvent) -> ExecutionQuote: ...


class TradeExecutorLike(Protocol):
    async def execute_enter(self, decision: TradeDecisionEvent, quote: ExecutionQuote) -> ExecutionResultEvent: ...


class IChingFilterLike(Protocol):
    async def check_candidate(self, market_id: str) -> bool: ...


class _NullPublisher:
    def publish(self, _event: Any) -> None:
        return None


def _load_profile(profile_name: str) -> RiskProfileConfig:
    try:
        return _default_profile_loader(profile_name)
    except Exception:
        fallback = _PROFILE_FALLBACKS.get(profile_name.strip().lower())
        if fallback is not None:
            return fallback
        raise


def _build_default_enrichment_service() -> EnrichmentService:
    provider_circuit = build_circuit_breaker() if settings.provider_circuit_enabled else None

    deepseek_api_key = str(getattr(settings, "deepseek_api_key", "") or "").strip()
    if not deepseek_api_key:
        raise ValueError("DEEPSEEK_API_KEY is required for enrichment extraction")

    deepseek_client = DeepSeekTextClient(
        api_key=deepseek_api_key,
        model=str(getattr(settings, "deepseek_text_model", "auto")),
        base_url=str(getattr(settings, "deepseek_base_url", "https://api.deepseek.com")),
        flash_model=str(getattr(settings, "deepseek_flash_model", "deepseek-v4-flash")),
        pro_model=str(getattr(settings, "deepseek_pro_model", "deepseek-v4-pro")),
        timeout=float(getattr(settings, "deepseek_timeout", 70.0)),
    )
    gemini_fallback_client = (
        GeminiTextClient(
            api_key=settings.gemini_text_api_key,
            model=settings.gemini_text_model,
        )
        if settings.gemini_text_api_key
        else None
    )
    llm_client = (
        FallbackLLMClient(
            deepseek_client,
            gemini_fallback_client,
            primary_name="deepseek",
            fallback_name="gemini",
        )
        if gemini_fallback_client is not None
        else deepseek_client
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
        grok_client=None,
        pytrends_adapter=pytrends_adapter,
        gemini_client=llm_client,
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
        provider_circuit=provider_circuit,
    )
    gemini_extractor = SignalExtractor(
        gemini_client=llm_client,
        provider_circuit=provider_circuit,
    )
    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=None,
        grok_search_max_results=settings.grok_search_max_results,
        grok_extract_timeout_sec=None,
        provider_circuit=provider_circuit,
    )
    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        event_bus=None,
        signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
        enrichment_backoff_ttl_sec=settings.enrichment_backoff_ttl_sec,
        provider_circuit=provider_circuit,
    )


def _build_default_trade_executor() -> TradeExecutor:
    order_builder = SignedOrderBuilder(
        host=settings.polymarket_host,
        chain_id=settings.polymarket_chain_id,
        private_key=settings.polymarket_private_key,
        api_key=settings.polymarket_api_key,
        api_secret=settings.polymarket_api_secret,
        api_passphrase=settings.polymarket_api_passphrase,
        signature_type=settings.polymarket_signature_type,
        funder_address=settings.polymarket_funder_address,
    )
    clob_client = CLOBClient(
        host=settings.polymarket_host,
        chain_id=settings.polymarket_chain_id,
        private_key=settings.polymarket_private_key,
        api_key=settings.polymarket_api_key,
        api_secret=settings.polymarket_api_secret,
        api_passphrase=settings.polymarket_api_passphrase,
        funder_address=settings.polymarket_funder_address,
        signature_type=settings.polymarket_signature_type,
        dry_run=False,
    )
    open_orders_fetcher = OpenOrdersFetcher.from_runtime_settings(settings)
    maker_execution_manager = MakerExecutionManager(open_orders_fetcher=open_orders_fetcher)
    return TradeExecutor(
        order_builder=cast(Any, order_builder),
        clob_client=clob_client,
        maker_execution_manager=maker_execution_manager,
    )


class LiveTradingRuntime:
    """Full in-process live trading pipeline: fetch -> enrich -> decide -> execute."""

    def __init__(
        self,
        *,
        bus: AppEventBus,
        tp_cancelling: Callable[[str], bool] | threading.Event | None = None,
        prefilter_queue: PrefilterPriorityQueue | None = None,
        iching_filter: IChingFilterLike | None = None,
        dynamo_reader: DynamoReaderLike | None = None,
        market_client: MarketClientLike | None = None,
        enrichment_service: EnrichmentServiceLike | None = None,
        sentiment_service: EnrichmentServiceLike | None = None,
        trade_executor: TradeExecutorLike | None = None,
        quote_resolver: QuoteResolverLike | None = None,
        profile_loader: Any | None = None,
        open_position_counter: Callable[[], int] | None = None,
        poll_seconds: float = DEFAULT_CYCLE_SECONDS,
        market_limit: int = DEFAULT_MARKET_LIMIT,
        execution_market_cooldown_ttl_sec: float = 300.0,
        execution_transient_cooldown_ttl_sec: float = 60.0,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self._bus = bus
        self._dynamo_reader = dynamo_reader
        self._market_client = market_client or PolymarketClient()
        self._enrichment_service = enrichment_service or _build_default_enrichment_service()
        self._sentiment_service = sentiment_service
        self._trade_executor = trade_executor or _build_default_trade_executor()
        self._quote_resolver = quote_resolver or PolymarketQuoteResolver()
        self._iching_filter = iching_filter
        self._profile_loader = profile_loader or _load_profile
        self._open_position_counter = open_position_counter
        self._tp_cancelling = tp_cancelling
        self._prefilter_queue: PrefilterPriorityQueue | None = prefilter_queue
        self._poll_seconds = max(float(poll_seconds), 0.01)
        self._market_limit = max(int(market_limit), 1)
        self._execution_market_cooldown_ttl = max(float(execution_market_cooldown_ttl_sec), 0.0)
        self._execution_transient_cooldown_ttl = max(float(execution_transient_cooldown_ttl_sec), 0.0)
        self._execution_cooldown: dict[str, _ExecutionCooldownState] = {}
        self._execution_circuit_reason: str | None = None
        self._provider_circuit = provider_circuit
        self._bayesian_state_store = BayesianStateStore()
        self._bayesian_updater = BayesianUpdater(self._bayesian_state_store)
        self._nash_state = NashExecutionState.create(int(getattr(settings, "nash_window_size", 100)))
        self._nash_policy = NashEquilibriumPolicy(self._nash_state)

        self._ledger_enabled = bool(getattr(settings, "information_ledger_enabled", False))
        self._ledger = None
        self._reconciler = None
        if self._ledger_enabled:
            db_path = str(getattr(settings, "information_ledger_path", "runtime/information_trade_ledger.sqlite3"))
            self._ledger = InformationTradeLedger(db_path)
            self._reconciler = InformationSettlementReconciler(
                ledger=self._ledger,
                interval_sec=int(getattr(settings, "information_settlement_reconcile_interval_sec", 300)),
                max_records_per_cycle=int(getattr(settings, "information_settlement_max_records_per_cycle", 100)),
            )

        self._scan_enabled = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._reconciler_thread: threading.Thread | None = None
        self._async_task: asyncio.Task[None] | None = None
        self._async_loop_ref: asyncio.AbstractEventLoop | None = None
        self._async_stop_event: asyncio.Event | None = None
        self._async_wake_event: asyncio.Event | None = None

    def _tp_cancelling_all(self) -> bool:
        guard = self._tp_cancelling
        if guard is None:
            return False
        is_set = getattr(guard, "is_set", None)
        if callable(is_set):
            return bool(is_set())
        return False

    def _tp_cancelling_market(self, market_id: str) -> bool:
        guard = self._tp_cancelling
        if guard is None:
            return False
        is_set = getattr(guard, "is_set", None)
        if callable(is_set):
            return bool(is_set())
        if callable(guard):
            try:
                return bool(guard(market_id))
            except Exception:
                return False
        return False

    @staticmethod
    def _dedup_signals(signals: list[EnrichedSignalEvent]) -> EnrichedSignalEvent:
        if not signals:
            raise ValueError("No signals to deduplicate")

        def _score(signal: EnrichedSignalEvent) -> tuple[float, float, float]:
            confidence = signal.confidence_score if signal.confidence_score is not None else -1.0
            source_quality = signal.source_quality if signal.source_quality is not None else -1.0
            probability = signal.predicted_yes_probability if signal.predicted_yes_probability is not None else -1.0
            return (confidence, source_quality, probability)

        return max(signals, key=_score)

    async def _enrich_candidate(self, candidate: MarketCandidateEvent) -> EnrichedSignalEvent:
        timeout_sec = _enrich_only_timeout_sec()
        task_entries: list[tuple[str, asyncio.Task[EnrichedSignalEvent]]] = [
            (
                "primary",
                asyncio.create_task(
                    asyncio.wait_for(
                        self._call_enrich_only(candidate, call_source="main_scan"),
                        timeout=timeout_sec,
                    )
                ),
            )
        ]
        if self._sentiment_service is not None:
            task_entries.append(
                (
                    "sentiment",
                    asyncio.create_task(
                        asyncio.wait_for(self._sentiment_service.enrich_only(candidate), timeout=timeout_sec)
                    ),
                )
            )

        results = await asyncio.gather(*(task for _, task in task_entries), return_exceptions=True)
        successful_signals: list[EnrichedSignalEvent] = []
        failures: list[str] = []
        for (source_name, _), result in zip(task_entries, results):
            if isinstance(result, BaseException):
                logger.warning(
                    "live.enrichment_source_failed",
                    market_id=candidate.market_id,
                    source=source_name,
                    error=str(result),
                )
                failures.append(f"{source_name}: {result}")
                continue
            if result.enrichment_status == "success":
                successful_signals.append(result)
                continue
            status_reason = f"enrichment failed: status={result.enrichment_status or 'unknown'}"
            if result.raw_analysis:
                status_reason = f"{status_reason} detail={result.raw_analysis}"
            failures.append(f"{source_name}: {status_reason}")

        if successful_signals:
            winner = self._dedup_signals(successful_signals)
            logger.info(
                "live.signal_source_selected",
                market_id=candidate.market_id,
                source=winner.enrichment_source,
                candidate_count=len(successful_signals),
            )
            return winner

        raise RuntimeError("; ".join(failures) or "all enrichment sources failed")

    def _call_enrich_only(self, candidate: MarketCandidateEvent, *, call_source: str) -> Any:
        enrich_only = self._enrichment_service.enrich_only
        try:
            params = inspect.signature(enrich_only).parameters
        except (TypeError, ValueError):
            return enrich_only(candidate, call_source=call_source)
        supports_source = "call_source" in params or any(
            param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
        )
        if supports_source:
            return enrich_only(candidate, call_source=call_source)
        return enrich_only(candidate)

    def _get_execution_cooldown(self, market_id: str) -> _ExecutionCooldownState | None:
        state = self._execution_cooldown.get(str(market_id))
        if state is None:
            return None
        if time.monotonic() >= state.retry_at:
            self._execution_cooldown.pop(str(market_id), None)
            logger.info("live.execution_cooldown_expired", market_id=market_id, reason=state.reason)
            return None
        return state

    def _store_execution_cooldown(self, market_id: str, *, kind: str, reason: str, detail: str | None) -> None:
        ttl = self._execution_market_cooldown_ttl if kind == "market" else self._execution_transient_cooldown_ttl
        if kind == "transient":
            # Avoid flakiness for very small TTL values under variable cycle latency.
            ttl = max(ttl, 0.02)
        if ttl <= 0:
            return
        self._execution_cooldown[str(market_id)] = _ExecutionCooldownState(
            retry_at=time.monotonic() + ttl,
            reason=reason,
            detail=detail,
        )
        logger.info(
            "live.execution_cooldown_stored",
            market_id=market_id,
            kind=kind,
            reason=reason,
            ttl_sec=ttl,
            detail=detail,
        )

    def _open_execution_circuit(self, *, reason: str, detail: str | None) -> None:
        self._execution_circuit_reason = reason
        self._scan_enabled = False
        logger.error("live.execution_circuit_open", reason=reason, detail=detail)
        self._publish_live_status(
            engine_state="ERROR",
            scan_state="STOPPED",
            enrichment_paused_reason=reason,
        )

    def _publish_execution_cooldown_skip(
        self,
        *,
        candidate: MarketCandidateEvent,
        profile: RiskProfileConfig,
        cooldown: _ExecutionCooldownState,
    ) -> None:
        summary = f"execution cooldown active: {cooldown.reason}"
        self._publish_live_signal_event(
            decision=TradeDecisionEvent(
                market_id=candidate.market_id,
                action="SKIP",
                profile=profile.name,
                sizing_mode=_setting_value(settings.sizing_mode),
                reasons=[summary],
            ),
            result=ExecutionResultEvent(
                market_id=candidate.market_id,
                success=False,
                error_message=summary,
            ),
            signal=None,
            phase="SKIP",
            summary=summary,
        )

    def start(self) -> None:
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop is not None and running_loop.is_running():
            task = self._async_task
            if task is not None and not task.done():
                self._wake_runtime_loop()
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._async_loop_ref = running_loop
            self._async_stop_event = asyncio.Event()
            self._async_wake_event = asyncio.Event()
            self._async_task = running_loop.create_task(
                self._async_loop(),
                name="live-trading-runtime",
            )
            self._start_reconciler_thread()
            return

        thread = self._thread
        if thread is not None and thread.is_alive():
            self._wake_runtime_loop()
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="live-trading-runtime",
        )
        self._thread.start()

        self._start_reconciler_thread()

    def _start_reconciler_thread(self) -> None:
        if self._reconciler:
            thread = self._reconciler_thread
            if thread is not None and thread.is_alive():
                return
            self._reconciler_thread = threading.Thread(
                target=self._run_reconciler,
                daemon=True,
                name="live-trading-reconciler",
            )
            self._reconciler_thread.start()

    def _run_reconciler(self) -> None:
        if not self._reconciler:
            return
        asyncio.run(self._reconciler.run())

    def stop(self) -> None:
        self._scan_enabled = False
        self._request_runtime_stop()

        if self._reconciler:
            # reconciler stop is async, but we are in sync stop
            pass

        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        reconciler_thread = self._reconciler_thread
        if reconciler_thread is not None:
            reconciler_thread.join(timeout=5)
            self._reconciler_thread = None
        self._publish_live_status(engine_state="STOPPED", scan_state="STOPPED")

    async def astop(self, timeout: float = 10.0) -> None:
        self._scan_enabled = False
        self._request_runtime_stop()
        task = self._async_task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=timeout)
            except TimeoutError:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        thread = self._thread
        if thread is not None:
            await asyncio.to_thread(thread.join, timeout)
        reconciler_thread = self._reconciler_thread
        if reconciler_thread is not None:
            await asyncio.to_thread(reconciler_thread.join, timeout)
            self._reconciler_thread = None
        self._publish_live_status(engine_state="STOPPED", scan_state="STOPPED")

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)
        scan_state = "IDLE" if self._scan_enabled else "STOPPED"
        self._publish_live_status(engine_state="RUNNING", scan_state=scan_state)
        self._wake_runtime_loop()

    def is_scan_enabled(self) -> bool:
        return bool(self._scan_enabled)

    def trigger_scan_now(self, *, reset_provider_circuits: bool = True) -> dict[str, Any]:
        open_providers_before = self._open_provider_names()
        removed = {}
        if reset_provider_circuits and self._provider_circuit is not None:
            removed = self._provider_circuit.reset()
        self._scan_enabled = True
        self._wake_runtime_loop()
        wake_signal_sent = True
        self._publish_live_status(
            engine_state="RUNNING",
            scan_state="IDLE",
            grok_status=self._provider_status("grok"),
            gemini_status=self._provider_status("gemini"),
        )
        open_providers_after = self._open_provider_names()
        logger.info(
            "live.manual_scan_triggered",
            reset_provider_circuits=reset_provider_circuits,
            reset_providers=sorted(removed),
            scan_enabled=self._scan_enabled,
            wake_signal_sent=wake_signal_sent,
            open_providers_before=open_providers_before,
            open_providers_after=open_providers_after,
        )
        return {
            "scan_enabled": self._scan_enabled,
            "reset_providers": sorted(removed),
            "wake_signal_sent": wake_signal_sent,
        }

    def reset_provider_circuit(self, provider: ProviderName | None = None) -> dict[ProviderName, Any]:
        if self._provider_circuit is None:
            return {}
        open_providers_before = self._open_provider_names()
        removed = self._provider_circuit.reset(provider)
        open_providers_after = self._open_provider_names()
        logger.info(
            "live.provider_circuit_reset",
            provider=provider or "all",
            reset_providers=sorted(removed),
            scan_enabled=self._scan_enabled,
            open_providers_before=open_providers_before,
            open_providers_after=open_providers_after,
        )
        self._publish_live_status(
            engine_state="RUNNING",
            scan_state="IDLE if self._scan_enabled else STOPPED",
            grok_status=self._provider_status("grok"),
            gemini_status=self._provider_status("gemini"),
        )
        return removed

    def _loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._async_loop_ref = loop
        self._async_stop_event = asyncio.Event()
        self._async_wake_event = asyncio.Event()
        try:
            loop.run_until_complete(self._async_loop())
        finally:
            self._async_task = None
            self._async_stop_event = None
            self._async_wake_event = None
            self._async_loop_ref = None
            loop.close()

    async def _async_loop(self) -> None:
        self._publish_live_status(engine_state="RUNNING", scan_state="STOPPED")
        while not self._runtime_stop_requested():
            if not self._scan_enabled:
                await self._wait_for_runtime_wake(timeout=0.25)
                continue
            try:
                await self.run_cycle()
            except Exception as exc:
                logger.warning("live.runtime_cycle_failed", error=str(exc))
                self._publish_live_status(engine_state="RUNNING", scan_state="ERROR")
            await self._wait_for_runtime_wake(timeout=self._poll_seconds)
        self._publish_live_status(engine_state="STOPPED", scan_state="STOPPED")
        if asyncio.current_task() is self._async_task:
            self._async_task = None

    def _runtime_stop_requested(self) -> bool:
        async_stop_event = self._async_stop_event
        if async_stop_event is not None and async_stop_event.is_set():
            return True
        return self._stop_event.is_set()

    async def _wait_for_runtime_wake(self, *, timeout: float) -> None:
        async_wake_event = self._async_wake_event
        if async_wake_event is None:
            await asyncio.sleep(timeout)
            return
        async_wake_event.clear()
        try:
            await asyncio.wait_for(async_wake_event.wait(), timeout=timeout)
        except TimeoutError:
            return

    def _wake_runtime_loop(self) -> None:
        loop = self._async_loop_ref
        async_wake_event = self._async_wake_event
        if loop is not None and async_wake_event is not None and not loop.is_closed():
            loop.call_soon_threadsafe(async_wake_event.set)
            return
        self._wake_event.set()

    def _request_runtime_stop(self) -> None:
        self._stop_event.set()
        loop = self._async_loop_ref
        async_stop_event = self._async_stop_event
        async_wake_event = self._async_wake_event
        if loop is not None and async_stop_event is not None and not loop.is_closed():
            loop.call_soon_threadsafe(async_stop_event.set)
            if async_wake_event is not None:
                loop.call_soon_threadsafe(async_wake_event.set)
            return
        self._wake_event.set()

    async def run_cycle(self) -> None:
        if settings.paper_mode and isinstance(self._market_client, PolymarketClient):
            self._publish_live_status(engine_state="STOPPED", scan_state="STOPPED")
            return

        if self._tp_cancelling_all():
            self._publish_live_status(engine_state="RUNNING", scan_state="IDLE")
            return

        self._publish_live_status(engine_state="RUNNING", scan_state="SCANNING")

        try:
            markets = await self._market_client.fetch_sports_markets()
        except PolymarketAPIError as exc:
            logger.error("live.fetch_failed", error=str(exc))
            self._publish_live_status(engine_state="RUNNING", scan_state="ERROR")
            return
        start_window_hours = max(float(settings.sports_start_window_hours), 0.0)
        max_elapsed_fraction = min(max(float(settings.sports_max_elapsed_fraction), 0.0), 1.0)
        missing_start_horizon_hours = max(float(settings.sports_max_horizon_hours), 0.0)
        require_game_start_time = bool(settings.sports_require_game_start_time)
        max_event_duration_hours = max(float(settings.sports_max_event_duration_hours), 0.0)
        horizon_markets, horizon_filtered = filter_markets_for_live_trading(
            markets,
            start_window_hours=start_window_hours,
            max_elapsed_fraction=max_elapsed_fraction,
            missing_start_horizon_hours=missing_start_horizon_hours,
            require_game_start_time=require_game_start_time,
            max_event_duration_hours=max_event_duration_hours,
        )
        logger.info(
            "live.time_window_filter_applied",
            total_markets=len(markets),
            kept_markets=len(horizon_markets),
            filtered_markets=horizon_filtered,
            start_window_hours=start_window_hours,
            max_elapsed_fraction=round(max_elapsed_fraction, 3),
            missing_start_horizon_hours=missing_start_horizon_hours,
            require_game_start_time=require_game_start_time,
            max_event_duration_hours=max_event_duration_hours,
        )
        markets = horizon_markets

        bankroll = settings.paper_starting_bankroll
        open_position_count = 0
        if self._dynamo_reader is not None:
            try:
                balance_info = self._dynamo_reader.get_account_balance_allowance()
                if isinstance(balance_info, dict):
                    balance = balance_info.get("account_balance")
                    if balance is not None:
                        bankroll = float(balance)
                open_positions = self._dynamo_reader.get_open_positions()
                open_position_count = len(open_positions or [])
            except Exception as exc:
                logger.warning("live.dynamo_reader_failed", error=str(exc))

        profile = self._profile_loader(_setting_value(settings.risk_profile))
        open_orders_count = max(int(open_position_count), 0)
        db_position_count = open_orders_count
        if self._open_position_counter is not None:
            try:
                open_orders_count = max(open_orders_count, max(int(self._open_position_counter()), 0))
            except Exception as exc:
                logger.warning("live.open_orders_counter_failed", error=str(exc))
        open_position_count = open_orders_count
        max_live_orders = min(max(int(profile.max_open_positions), 1), _max_concurrent_live_orders())

        lock_state = evaluate_signal_api_lock(
            open_position_count=open_orders_count,
            counter=None,
            max_open_positions=max_live_orders,
        )
        if self._skip_new_enrichment_due_to_open_orders(db_position_count, max_open_orders=max_live_orders):
            logger.info(
                "live.enrichment_skipped_open_orders",
                db_position_count=db_position_count,
                open_orders_count=open_orders_count,
                max_live_orders=max_live_orders,
                reason="active_open_orders",
            )
            self._publish_live_status(
                engine_state="RUNNING",
                scan_state="IDLE",
                grok_status=self._provider_status("grok"),
                gemini_status=self._provider_status("gemini"),
                open_orders_count=open_orders_count,
                enrichment_paused_reason="active_open_orders",
            )
            return
        min_trade_liquidity = _minimum_trade_liquidity()
        price_tradable_markets = [
            market for market in markets if MIN_ENTRY_PRICE <= market.implied_prob_yes <= MAX_ENTRY_PRICE
        ]
        tradable_markets = [
            market for market in price_tradable_markets if _candidate_is_tradable(market, min_liquidity=min_trade_liquidity)
        ]

        priority_candidates = []
        try:
            if self._prefilter_queue is not None:
                flagged = self._prefilter_queue.drain(limit=self._market_limit)
            else:
                flagged = []
        except Exception:
            flagged = []

        tradable_by_id = {m.market_id: m for m in tradable_markets}
        for score in flagged:
            market = tradable_by_id.pop(score.market_id, None)
            if market is not None:
                priority_candidates.append(market)

        remaining_slots = max(self._market_limit - len(priority_candidates), 0)
        _countdown_enabled = bool(getattr(settings, "countdown_priority_enabled", False))
        if _countdown_enabled and remaining_slots > 0 and tradable_by_id:
            from src.live_trading.prefilter.countdown_prioritizer import CountdownPrioritizer, combined_score as _combined_score
            from datetime import datetime as _dt, timezone as _tz

            _now = _dt.now(_tz.utc)
            _prioritizer = CountdownPrioritizer(
                imminent_minutes=float(getattr(settings, "countdown_imminent_minutes", 30.0)),
                approaching_minutes=float(getattr(settings, "countdown_approaching_minutes", 60.0)),
                upcoming_minutes=float(getattr(settings, "countdown_upcoming_minutes", 120.0)),
            )
            _countdown_weight = float(getattr(settings, "countdown_priority_weight", 0.60))
            _remaining_list = list(tradable_by_id.values())
            _max_liq = max((m.liquidity for m in _remaining_list), default=1.0)
            _max_vol = max((m.volume for m in _remaining_list), default=1.0)

            _scored = []
            for _m in _remaining_list:
                _cp = _prioritizer.score(_m, now=_now)
                _s = _combined_score(_m, _cp, _max_liq, _max_vol, _countdown_weight)
                _scored.append((_s, _cp, _m))
            _scored.sort(key=lambda x: x[0], reverse=True)
            static_candidates = [m for _, _, m in _scored[:remaining_slots]]

            _tier_counts: dict[str, int] = {}
            for _, _cp, _ in _scored[:remaining_slots]:
                _tier_counts[_cp.tier] = _tier_counts.get(_cp.tier, 0) + 1
            logger.info(
                "live.countdown_ranking_applied",
                candidate_count=len(static_candidates),
                tier_distribution=_tier_counts,
                countdown_weight=_countdown_weight,
            )
        else:
            static_candidates = sorted(
                tradable_by_id.values(),
                key=lambda m: (m.liquidity, m.volume),
                reverse=True,
            )[:remaining_slots]

        candidates = priority_candidates + static_candidates
        logger.info(
            "live.candidate_window_selected",
            total_markets=len(markets),
            tradable_markets=len(tradable_markets),
            selected_candidates=len(candidates),
        )

        if _bayesian_updating_enabled():
            self._bayesian_state_store.prune_stale(_bayes_state_ttl_sec())

        for candidate in candidates:
            if self._stop_event.is_set():
                break

            if self._tp_cancelling_market(str(candidate.market_id)):
                logger.info("live.candidate_skipped_tp_cancelling", market_id=candidate.market_id)
                continue

            cooldown = self._get_execution_cooldown(candidate.market_id)
            if cooldown is not None:
                self._publish_execution_cooldown_skip(
                    candidate=candidate,
                    profile=profile,
                    cooldown=cooldown,
                )
                continue

            try:
                signal = await self._enrich_candidate(candidate)
            except Exception as exc:
                logger.error("live.enrichment_failed", market_id=candidate.market_id, error=str(exc))
                self._publish_live_signal_event(
                    decision=TradeDecisionEvent(
                        market_id=candidate.market_id,
                        action="SKIP",
                        profile=profile.name,
                        sizing_mode=_setting_value(settings.sizing_mode),
                        reasons=[f"enrichment failed: {exc}"],
                    ),
                    result=ExecutionResultEvent(
                        market_id=candidate.market_id,
                        success=False,
                        error_message=str(exc),
                    ),
                    signal=None,
                    phase="SKIP",
                    summary=str(exc),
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

            sizing_profile, live_sizing_mode = _live_sizing_profile_and_mode(profile, bankroll)
            decision_engine = DecisionEngine(
                bankroll=bankroll,
                open_positions=open_position_count,
                daily_loss_pct=0.0,
                event_bus=None,
            )
            decision = decision_engine.decide(
                candidate=candidate,
                signal=signal,
                profile=sizing_profile,
                sizing_mode=live_sizing_mode,
            )
            decision = _apply_live_position_size_policy(decision, bankroll)

            if decision.action != "ENTER":
                self._publish_live_signal_event(
                    decision=decision,
                    result=ExecutionResultEvent(
                        market_id=candidate.market_id,
                        success=False,
                        error_message="decision: SKIP",
                    ),
                    signal=signal,
                    phase="SKIP",
                    summary=", ".join(decision.reasons) or "decision: SKIP",
                )
                continue

            if self._iching_filter is not None and settings.iching_filter_enabled:
                try:
                    iching_approved = await self._iching_filter.check_candidate(candidate.market_id)
                except Exception as exc:
                    logger.error("live.iching_filter_failed", market_id=candidate.market_id, error=str(exc))
                    iching_approved = False

                if not iching_approved:
                    self._publish_live_signal_event(
                        decision=decision,
                        result=ExecutionResultEvent(
                            market_id=candidate.market_id,
                            success=False,
                            error_message="blocked by I-Ching filter",
                        ),
                        signal=signal,
                        phase="BLOCKED",
                        summary="blocked by I-Ching filter",
                    )
                    continue

            assignment = self._nash_policy.assign(
                candidate=candidate,
                signal=signal,
                decision=decision,
            )
            decision = apply_nash_assignment(decision, assignment)
            if assignment.action == "SKIP":
                self._publish_live_signal_event(
                    decision=decision,
                    result=ExecutionResultEvent(
                        market_id=candidate.market_id,
                        success=False,
                        error_message="decision: SKIP by Nash policy",
                    ),
                    signal=signal,
                    phase="SKIP",
                    summary=", ".join(decision.reasons) or "decision: SKIP by Nash policy",
                )
                continue

            try:
                quote = await self._quote_resolver.resolve(decision)
                decision = _apply_live_minimum_tradable_size_policy(decision, quote)
                
                if self._ledger:
                    try:
                        self._ledger.record_entry_decision(candidate, signal, decision)
                    except Exception as ledger_exc:
                        logger.error("live.ledger_entry_failed", market_id=candidate.market_id, error=str(ledger_exc))
                        if settings.information_gate_enabled:
                            self._publish_live_signal_event(
                                decision=decision,
                                result=ExecutionResultEvent(
                                    market_id=candidate.market_id,
                                    success=False,
                                    error_message="information_ledger_entry_failed",
                                ),
                                signal=signal,
                                phase="ERROR",
                                summary="information_ledger_entry_failed",
                            )
                            continue

                result = await self._trade_executor.execute_enter(decision, quote)
                
                if self._ledger:
                    try:
                        self._ledger.record_execution_result(decision, result, quote)
                    except Exception as ledger_exc:
                        logger.error("live.ledger_execution_update_failed", market_id=candidate.market_id, error=str(ledger_exc))

                execution_exc: BaseException | None = None
            except Exception as exc:
                execution_exc = exc
                logger.warning(
                    "live.execution_failed",
                    market_id=candidate.market_id,
                    side=decision.side,
                    stake_usdc=decision.stake_usdc,
                    error=str(exc),
                )
                result = ExecutionResultEvent(
                    market_id=candidate.market_id,
                    success=False,
                    error_message=str(exc),
                )
                quote = None

            phase = _resolve_live_phase(result)
            summary = _resolve_live_summary(result)
            self._publish_live_signal_event(
                decision=decision,
                result=result,
                signal=signal,
                phase=phase,
                summary=summary,
            )
            if quote is not None:
                self._nash_state.record(assignment_with_actual_quote_role(assignment, quote))

            if not result.success:
                failure_kind, failure_reason = _classify_execution_failure(result, execution_exc)
                if failure_kind == "account_circuit":
                    self._open_execution_circuit(reason=failure_reason, detail=result.error_message)
                    return
                if failure_kind in {"market", "transient"}:
                    self._store_execution_cooldown(
                        candidate.market_id,
                        kind=failure_kind,
                        reason=failure_reason,
                        detail=result.error_message,
                    )

            if result.success:
                open_position_count += 1
                open_orders_count = max(open_orders_count, open_position_count)
                if lock_state.enabled and open_position_count >= max_live_orders:
                    break

            if open_position_count >= max_live_orders:
                break

        self._publish_live_status(
            engine_state="RUNNING",
            scan_state="IDLE",
            grok_status=self._provider_status("grok"),
            gemini_status=self._provider_status("gemini"),
            open_orders_count=open_position_count,
        )

    def _provider_status(self, provider: str) -> str:
        breaker = self._provider_circuit
        if breaker is None:
            return "IDLE"
        state = breaker.get(provider)  # type: ignore[arg-type]
        if state is None:
            return "IDLE"
        return "LOCKED"

    @staticmethod
    def _skip_new_enrichment_due_to_open_orders(open_orders_count: int, *, max_open_orders: int | None = None) -> bool:
        if not bool(settings.skip_new_enrichment_when_open_orders):
            return False
        limit = _max_concurrent_live_orders() if max_open_orders is None else max(int(max_open_orders), 1)
        return max(int(open_orders_count), 0) >= limit

    def _provider_circuit_snapshot(self) -> dict[str, dict[str, Any]]:
        snapshot: dict[str, dict[str, Any]] = {}
        for provider in ("grok", "gemini", "twitter", "reddit", "comprehend"):
            state = self._provider_circuit.get(provider) if self._provider_circuit is not None else None  # type: ignore[arg-type]
            if state is None:
                snapshot[provider] = {"open": False}
                continue
            retry_after = self._provider_circuit.retry_after_sec(provider) if self._provider_circuit is not None else None  # type: ignore[arg-type]
            snapshot[provider] = {
                "open": True,
                "reason": state.reason,
                "retry_after_sec": retry_after,
            }
        return snapshot

    def _open_provider_names(self) -> list[str]:
        return sorted(
            provider
            for provider, state in self._provider_circuit_snapshot().items()
            if bool(state.get("open"))
        )

    def _publish_live_status(
        self,
        *,
        engine_state: str,
        scan_state: str,
        grok_status: str = "IDLE",
        gemini_status: str = "IDLE",
        open_orders_count: int | None = None,
        enrichment_paused_reason: str | None = None,
    ) -> None:
        self._bus.publish(
            "LIVE_STATUS",
            {
                "engine_state": engine_state,
                "scan_state": scan_state,
                "grok_status": grok_status,
                "gemini_status": gemini_status,
                "open_orders_count": open_orders_count,
                "enrichment_paused_reason": enrichment_paused_reason,
                "provider_circuits": self._provider_circuit_snapshot(),
                "source": _LIVE_STATUS_SOURCE,
                "timestamp": utc_now().isoformat(),
            },
        )

    def _publish_live_signal_event(
        self,
        *,
        decision: TradeDecisionEvent,
        result: ExecutionResultEvent,
        signal: EnrichedSignalEvent | None,
        phase: str,
        summary: str,
    ) -> None:
        self._bus.publish(
            "LIVE_SIGNAL_EVENT",
            {
                "market_id": decision.market_id,
                "phase": str(phase).upper(),
                "action": decision.action,
                "side": decision.side,
                "stake_usdc": decision.stake_usdc,
                "profile": decision.profile,
                "sizing_mode": decision.sizing_mode,
                "edge_score": decision.edge_score,
                "final_confidence": decision.final_confidence,
                "confidence_score": signal.confidence_score if signal is not None else None,
                "agreement_ratio": signal.agreement_ratio if signal is not None else None,
                "source_quality": signal.source_quality if signal is not None else None,
                "predicted_yes_probability": signal.predicted_yes_probability if signal is not None else None,
                "effective_yes_probability": (
                    signal.bayesian_posterior_yes_probability
                    if signal is not None and signal.bayesian_posterior_yes_probability is not None
                    else (signal.predicted_yes_probability if signal is not None else None)
                ),
                "enrichment_status": signal.enrichment_status if signal is not None else None,
                "enrichment_source": signal.enrichment_source if signal is not None else None,
                "bayesian_prior_yes_probability": signal.bayesian_prior_yes_probability if signal is not None else None,
                "bayesian_posterior_yes_probability": signal.bayesian_posterior_yes_probability if signal is not None else None,
                "information_entropy_bits": decision.information_entropy_bits,
                "information_kl_bits": decision.information_kl_bits,
                "information_ev_per_share": decision.information_ev_per_share,
                "information_gate_passed": decision.information_gate_passed,
                "information_gate_reason": decision.information_gate_reason,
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
                "reasons": list(decision.reasons),
                "summary": summary,
                "success": result.success,
                "order_id": result.order_id,
                "error_message": result.error_message,
                "source": _LIVE_STATUS_SOURCE,
                "timestamp": utc_now().isoformat(),
            },
        )


def _resolve_live_phase(result: ExecutionResultEvent) -> str:
    status = str(result.order_status or "").strip().upper()
    if status == "SKIPPED":
        return "SKIP"
    if status == "CANCELED":
        return "SKIP"
    if not result.success:
        return "ERROR"
    if status == "LIVE":
        return "EXECUTED"
    if status in {"MATCHED", "MINED"}:
        return "FILLED"
    return "ACCEPTED"


def _resolve_live_summary(result: ExecutionResultEvent) -> str:
    if result.error_message:
        return result.error_message
    if not result.success:
        return "execution failed"
    status = str(result.order_status or "").strip().upper()
    if not status:
        return "order accepted"
    if status == "LIVE":
        return "order is LIVE on book"
    if status in {"MATCHED", "MINED"}:
        return "order matched immediately (not open)"
    return f"order accepted with status={status}"
