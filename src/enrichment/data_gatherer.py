from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import re
import time
from typing import Awaitable, Literal, Mapping, Sequence, TypeVar

import structlog

from src.config import settings
from src.enrichment.call_telemetry import current_call_source
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.provider_circuit import (
    CircuitKind,
    ProviderCircuitBreaker,
    classify_provider_operator_reason,
    is_provider_operator_error,
)
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.exceptions import (
    DataGatheringError,
    GeminiBrowserRateLimitError,
    GeminiRateLimitError,
    GrokAPIError,
    GrokAuthError,
    GrokBrowserRateLimitError,
    GrokRateLimitError,
    GrokTimeoutError,
    SerpAPIAuthError,
    SerpAPIError,
    SerpAPIQuotaError,
)
from src.enrichment.grok_client import GrokClient
from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.pytrends_adapter import PyTrendsAdapter, TrendContext
from src.enrichment.serp_client import SerpApiClient, SerpResult
from src.events.schemas import MarketCandidateEvent

logger = structlog.get_logger()
T = TypeVar("T")


from src.enrichment.protocols import GeminiLike, GrokLike


@dataclass(frozen=True)
class GatheredData:
    serp_results: list[SerpResult]
    narrative: str | None
    trend_context: TrendContext
    source_used: Literal["serp", "grok", "gemini_search", "pytrends_only"]
    degraded: bool = False
    missing_sources: list[str] = field(default_factory=list)
    penalty_applied: float = 0.0
    fallback_used: bool = False


class DataGatherer:
    def __init__(
        self,
        serp_client: SerpApiClient,
        grok_client: GrokLike,
        pytrends_adapter: PyTrendsAdapter,
        gemini_client: GeminiLike | None = None,
        grok_search_max_results: int = 20,
        serp_min_results_for_primary: int = 3,
        serp_min_relevance_for_primary: float = 0.12,
        provider_circuit: ProviderCircuitBreaker | None = None,
        gemini_search_timeout_sec: float | None = None,
        grok_fallback_timeout_sec: float | None = None,
        gemini_search_fail_fast: bool = False,
        grok_fallback_fail_fast: bool = False,
        gemini_search_cache_ttl_sec: float | None = None,
    ):
        self.serp_client = serp_client
        self.grok_client = grok_client
        self.pytrends_adapter = pytrends_adapter
        self.gemini_client = gemini_client
        self.grok_search_max_results = grok_search_max_results
        self.serp_min_results_for_primary = max(int(serp_min_results_for_primary), 0)
        self.serp_min_relevance_for_primary = min(max(float(serp_min_relevance_for_primary), 0.0), 1.0)
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
        self.gemini_search_timeout_sec = _positive_timeout(
            settings.gemini_search_timeout_sec if gemini_search_timeout_sec is None else gemini_search_timeout_sec
        )
        self.grok_fallback_timeout_sec = _positive_timeout(
            settings.grok_fallback_timeout_sec if grok_fallback_timeout_sec is None else grok_fallback_timeout_sec
        )
        self.gemini_search_fail_fast = bool(gemini_search_fail_fast)
        self.grok_fallback_fail_fast = bool(grok_fallback_fail_fast)
        ttl = settings.gemini_search_cache_ttl_sec if gemini_search_cache_ttl_sec is None else gemini_search_cache_ttl_sec
        self.gemini_search_cache_ttl_sec = max(float(ttl), 0.0)
        self._gemini_search_cache: dict[str, tuple[str, float]] = {}

    async def gather(self, event: MarketCandidateEvent) -> GatheredData:
        keywords = self._build_keywords(event)
        trend_task = asyncio.create_task(self.pytrends_adapter.get_trend_context(keywords=keywords))

        gemini_narrative = await self._try_gemini_search(event=event)
        if gemini_narrative is not None:
            trend_context = await trend_task
            gemini_meta = _read_provider_metadata(self.gemini_client)
            return GatheredData(
                serp_results=[],
                narrative=gemini_narrative,
                trend_context=trend_context,
                source_used="gemini_search",
                degraded=gemini_meta.degraded if gemini_meta else False,
                missing_sources=list(gemini_meta.missing_sources) if gemini_meta else [],
                penalty_applied=gemini_meta.penalty_applied if gemini_meta else 0.0,
                fallback_used=gemini_meta.fallback_used if gemini_meta else False,
            )

        query = self._build_search_query(event)

        serp_results: list[SerpResult] | None = None
        serp_error: Exception | None = None
        serp_quality_issue: str | None = None
        try:
            serp_results = await self.serp_client.search_news(query=query)
        except Exception as exc:
            serp_error = exc

        trend_context = await trend_task

        if serp_error is None and serp_results is not None:
            serp_quality_issue = self._evaluate_serp_quality(query=query, results=serp_results)
            if serp_quality_issue is None:
                serp_meta = _read_provider_metadata(self.serp_client)
                return GatheredData(
                    serp_results=serp_results,
                    narrative=None,
                    trend_context=trend_context,
                    source_used="serp",
                    degraded=serp_meta.degraded if serp_meta else False,
                    missing_sources=list(serp_meta.missing_sources) if serp_meta else [],
                    penalty_applied=serp_meta.penalty_applied if serp_meta else 0.0,
                    fallback_used=serp_meta.fallback_used if serp_meta else False,
                )
            logger.warning(
                "enrichment.serp_low_quality",
                market_id=event.market_id,
                reason=serp_quality_issue,
                result_count=len(serp_results),
                query=query,
            )

        if isinstance(serp_error, SerpAPIQuotaError):
            logger.warning("enrichment.serp_quota_exhausted", market_id=event.market_id)
        elif isinstance(serp_error, SerpAPIAuthError):
            logger.error(
                "enrichment.serp_auth_error",
                market_id=event.market_id,
                error=str(serp_error),
            )
        elif isinstance(serp_error, SerpAPIError):
            logger.warning(
                "enrichment.serp_failed",
                market_id=event.market_id,
                error=str(serp_error),
            )

        if serp_error is not None or serp_quality_issue is not None:
            fallback_reason = str(serp_error) if serp_error is not None else str(serp_quality_issue)
            grok_narrative = await self._try_grok_fallback(event=event, reason=fallback_reason)
            if grok_narrative is not None:
                return GatheredData(
                    serp_results=[],
                    narrative=grok_narrative,
                    trend_context=trend_context,
                    source_used="grok",
                    degraded=False,
                    missing_sources=["serp_gemini"] if serp_error is not None else [],
                    penalty_applied=0.08 if serp_error is not None else 0.0,
                    fallback_used=serp_error is not None,
                )

        if not trend_context.is_empty:
            return GatheredData(
                serp_results=[],
                narrative=None,
                trend_context=trend_context,
                source_used="pytrends_only",
                degraded=True,
                missing_sources=["serp_gemini"],
                penalty_applied=0.08,
                fallback_used=True,
            )

        raise DataGatheringError("All sources failed")

    async def _try_grok_fallback(self, event: MarketCandidateEvent, reason: str) -> str | None:
        if self.grok_client is None:
            return None

        state = self.provider_circuit.get("grok")
        if state is not None:
            logger.info(
                "provider_circuit.hit",
                provider="grok",
                reason=state.reason,
                retry_after_sec=self.provider_circuit.retry_after_sec("grok"),
                call_site="data_gatherer.grok_fallback",
            )
            return None

        logger.info(
            "enrichment.grok_fallback_started",
            market_id=event.market_id,
            reason=reason,
        )
        request_started_at = time.monotonic()
        prompt_for_diagnostics = ""
        is_extraction_prompt = False
        try:
            # Handle transport pinning if client supports it
            reset_pin = getattr(self.grok_client, "reset_pin", None)
            if callable(reset_pin):
                reset_pin()

            model = await self.grok_client.get_latest_model()
            messages, tools = MarketPromptBuilder.build_search_prompt(
                event=event,
                max_search_results=self.grok_search_max_results,
            )
            prompt_for_diagnostics = _flatten_prompt_messages(messages)
            is_extraction_prompt = _is_signal_extraction_prompt_text(prompt_for_diagnostics)
            return await _await_with_optional_timeout(
                self.grok_client.chat_complete_with_tools(
                    model=model,
                    messages=messages,
                    tools=tools,
                ),
                timeout_sec=self.grok_fallback_timeout_sec,
            )
        except (GrokRateLimitError, GrokAPIError, Exception) as exc:
            if isinstance(exc, GrokAuthError):
                logger.error(
                    "enrichment.grok_auth_error",
                    market_id=event.market_id,
                    error=str(exc),
                )
                if bool(settings.grok_disable_on_operator_error):
                    kind: CircuitKind = "transient" if isinstance(exc, (GrokBrowserRateLimitError, GrokRateLimitError)) else "operator"
                    state = self.provider_circuit.open(
                        "grok",
                        kind=kind,
                        reason=classify_provider_operator_reason(exc),
                        detail=str(exc),
                    )
                    if state is not None:
                        logger.error(
                            "provider_circuit.opened",
                            provider="grok",
                            kind=state.kind,
                            reason=state.reason,
                            retry_after_sec=max(state.retry_at - time.monotonic(), 0.0),
                            error=str(exc),
                        )
            elif is_provider_operator_error(exc):
                state = None
                if bool(settings.grok_disable_on_operator_error):
                    kind = "transient" if isinstance(exc, (GrokBrowserRateLimitError, GrokRateLimitError)) else "operator"
                    state = self.provider_circuit.open(
                        "grok",
                        kind=kind,
                        reason=classify_provider_operator_reason(exc),
                        detail=str(exc),
                    )
                if state is not None:
                    logger.error(
                        "provider_circuit.opened",
                        provider="grok",
                        kind=state.kind,
                        reason=state.reason,
                        retry_after_sec=max(state.retry_at - time.monotonic(), 0.0),
                        error=str(exc),
                    )
            is_timeout = isinstance(exc, (TimeoutError, GrokTimeoutError))
            if is_timeout:
                logger.warning(
                    "enrichment.grok_timeout",
                    market_id=event.market_id,
                    error=str(exc),
                    timeout_sec=self.grok_fallback_timeout_sec,
                )
            else:
                logger.warning(
                    "enrichment.grok_fallback_failed",
                    market_id=event.market_id,
                    error=str(exc),
                )
            if self.grok_fallback_fail_fast:
                error_msg = _web_client_action_error(
                    provider="Grok",
                    detail=str(exc) or f"timed out after {self.grok_fallback_timeout_sec}s",
                    timeout=is_timeout,
                )
                _log_web_client_action_required(
                    provider="grok",
                    market_id=event.market_id,
                    error=error_msg,
                )
                if is_timeout:
                    elapsed_sec = max(time.monotonic() - request_started_at, 0.0)
                    await _capture_grok_timeout_diagnostics(
                        grok_client=self.grok_client,
                        market_id=event.market_id,
                        timeout_sec=self.grok_fallback_timeout_sec,
                        elapsed_sec=elapsed_sec,
                        prompt=prompt_for_diagnostics,
                        is_extraction_prompt=is_extraction_prompt,
                    )
                    raise DataGatheringError(
                        f"Grok web client timed out after {self.grok_fallback_timeout_sec:.0f}s; retry or check diagnostics"
                    ) from exc
                raise DataGatheringError("Grok web client failed; operator action required") from exc
            return None
        finally:
            # Reset pin after the request scope
            reset_pin = getattr(self.grok_client, "reset_pin", None)
            if callable(reset_pin):
                reset_pin()

    async def _try_gemini_search(self, event: MarketCandidateEvent) -> str | None:
        if self.gemini_client is None:
            return None

        state = self.provider_circuit.get("gemini")
        if state is not None:
            logger.info(
                "provider_circuit.hit",
                provider="gemini",
                reason=state.reason,
                retry_after_sec=self.provider_circuit.retry_after_sec("gemini"),
                call_site="data_gatherer.gemini_search",
            )
            return None

        cache_key = str(event.market_id)
        if self.gemini_search_cache_ttl_sec > 0:
            cached = self._gemini_search_cache.get(cache_key)
            if cached is not None:
                narrative, expires_at = cached
                if time.monotonic() < expires_at:
                    logger.info(
                        "gemini_search.cache_hit",
                        market_id=event.market_id,
                        call_source=current_call_source(),
                        ttl_sec=self.gemini_search_cache_ttl_sec,
                    )
                    return narrative
                self._gemini_search_cache.pop(cache_key, None)

        logger.info(
            "enrichment.gemini_search_started",
            market_id=event.market_id,
            call_source=current_call_source(),
        )
        logger.info(
            "gemini_api_call.started",
            provider="gemini",
            operation="search",
            call_source=current_call_source(),
            market_id=event.market_id,
        )
        try:
            # Handle transport pinning if client supports it
            reset_pin = getattr(self.gemini_client, "reset_pin", None)
            if callable(reset_pin):
                reset_pin()

            prompt = MarketPromptBuilder.build_gemini_search_prompt(event=event)
            narrative = await _await_with_optional_timeout(
                self.gemini_client.complete_with_search(prompt),
                timeout_sec=self.gemini_search_timeout_sec,
            )
            if self.gemini_search_cache_ttl_sec > 0:
                self._gemini_search_cache[cache_key] = (
                    narrative,
                    time.monotonic() + self.gemini_search_cache_ttl_sec,
                )
                logger.info(
                    "gemini_search.cache_store",
                    market_id=event.market_id,
                    call_source=current_call_source(),
                    ttl_sec=self.gemini_search_cache_ttl_sec,
                )
            return narrative
        except TimeoutError as exc:
            logger.warning(
                "enrichment.gemini_search_timeout",
                market_id=event.market_id,
                error=str(exc) or f"timed out after {self.gemini_search_timeout_sec}s",
                timeout_sec=self.gemini_search_timeout_sec,
            )
            if self.gemini_search_fail_fast:
                error_msg = _web_client_action_error(
                    provider="Gemini",
                    detail=f"timed out after {self.gemini_search_timeout_sec}s",
                    timeout=True,
                )
                _log_web_client_action_required(
                    provider="gemini",
                    market_id=event.market_id,
                    error=error_msg,
                )
                raise DataGatheringError(
                    f"Gemini web client timed out after {self.gemini_search_timeout_sec:.0f}s; retry or check diagnostics"
                ) from exc
            return None
        except Exception as exc:
            if is_provider_operator_error(exc):
                state = None
                if bool(settings.gemini_disable_on_operator_error):
                    kind: CircuitKind = "transient" if isinstance(exc, (GeminiBrowserRateLimitError, GeminiRateLimitError)) else "operator"
                    state = self.provider_circuit.open(
                        "gemini",
                        kind=kind,
                        reason=classify_provider_operator_reason(exc),
                        detail=str(exc),
                    )
                if state is not None:
                    logger.error(
                        "provider_circuit.opened",
                        provider="gemini",
                        kind=state.kind,
                        reason=state.reason,
                        retry_after_sec=max(state.retry_at - time.monotonic(), 0.0),
                        error=str(exc),
                    )
            else:
                logger.warning(
                    "enrichment.gemini_search_failed",
                    market_id=event.market_id,
                    error=str(exc),
                )
            if self.gemini_search_fail_fast:
                _log_web_client_action_required(
                    provider="gemini",
                    market_id=event.market_id,
                    error=_web_client_action_error(provider="Gemini", detail=str(exc)),
                )
                raise DataGatheringError("Gemini web client failed; operator action required") from exc
            return None
        finally:
            # Reset pin after the request scope
            reset_pin = getattr(self.gemini_client, "reset_pin", None)
            if callable(reset_pin):
                reset_pin()

    @classmethod
    def _build_search_query(cls, event: MarketCandidateEvent) -> str:
        terms = cls._collect_news_search_terms(event)
        if not terms:
            return event.sport.strip()

        query_terms: list[str] = []
        for term in terms[:3]:
            compact = cls._compact_phrase(term, max_words=6)
            if not compact:
                continue
            query_terms.append(compact)  # no exact-phrase quoting — natural language fragments

        if not query_terms:
            return event.sport.strip()
        return " ".join(query_terms)

    @classmethod
    def _build_keywords(cls, event: MarketCandidateEvent) -> list[str]:
        keywords: list[str] = []
        seen: set[str] = set()
        for term in cls._collect_news_search_terms(event):
            compact = cls._compact_phrase(term, max_words=6)
            if not compact:
                continue
            key = compact.lower()
            if key in seen:
                continue
            seen.add(key)
            keywords.append(compact)
            if len(keywords) >= 5:
                break
        return keywords

    @classmethod
    def _collect_news_search_terms(cls, event: MarketCandidateEvent) -> list[str]:
        """Collect terms ordered for web/news search.

        Prioritises event_title and market_title (natural language used by news
        outlets) over market_question (betting language that rarely appears in
        article headlines), which reduces exact-phrase mismatches when querying
        SerpAPI or Google Trends.
        """
        terms: list[str] = []
        seen: set[str] = set()
        raw_values: tuple[object, ...] = (
            event.event_title,
            event.market_title,
            event.sport,
            event.market_question,
        )
        for raw_value in raw_values:
            if not isinstance(raw_value, str):
                continue
            cleaned: str = raw_value.strip()
            if not cleaned:
                continue
            normalized: str = cleaned.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            terms.append(cleaned)
        return terms

    @staticmethod
    def _compact_phrase(value: str, max_words: int) -> str:
        words = [word for word in value.strip().split() if word]
        if not words:
            return ""
        compact = " ".join(words[:max_words])
        return compact[:80].strip()

    def _evaluate_serp_quality(self, query: str, results: list[SerpResult]) -> str | None:
        if self.serp_min_results_for_primary > 0 and len(results) < self.serp_min_results_for_primary:
            return f"results={len(results)} below min={self.serp_min_results_for_primary}"

        if self.serp_min_relevance_for_primary <= 0.0 or not results:
            return None

        relevance = self._average_relevance(query=query, results=results)
        if relevance < self.serp_min_relevance_for_primary:
            return (
                f"avg_relevance={relevance:.3f} "
                f"below min={self.serp_min_relevance_for_primary:.3f}"
            )
        return None

    @classmethod
    def _average_relevance(cls, query: str, results: list[SerpResult]) -> float:
        if not results:
            return 1.0

        query_terms = cls._tokenize(query)
        if not query_terms:
            return 1.0

        total = 0.0
        for result in results:
            text = " ".join([result.title, result.snippet, result.source])
            result_terms = cls._tokenize(text)
            if not result_terms:
                continue
            overlap = len(query_terms.intersection(result_terms))
            total += overlap / len(query_terms)
        return total / len(results)

    @staticmethod
    def _tokenize(value: str) -> set[str]:
        raw_tokens = re.findall(r"[a-z0-9]+", value.lower())
        return {token for token in raw_tokens if len(token) >= 3}


def _read_provider_metadata(client: object | None) -> DegradeMetadata | None:
    if client is None:
        return None
    metadata = getattr(client, "last_metadata", None)
    if isinstance(metadata, DegradeMetadata):
        return metadata
    return None


def _positive_timeout(value: float | int | None) -> float | None:
    if value is None:
        return None
    timeout = float(value)
    return timeout if timeout > 0 else None


async def _await_with_optional_timeout(awaitable: Awaitable[T], *, timeout_sec: float | None) -> T:
    if timeout_sec is None:
        return await awaitable
    return await asyncio.wait_for(awaitable, timeout=timeout_sec)


def _web_client_action_error(*, provider: str, detail: str, timeout: bool = False) -> str:
    detail_text = detail.strip() or "web client failed"
    if timeout:
        return (
            f"{provider} web client timed out: {detail_text}. "
            f"Action: retry, check diagnostics, or adjust "
            f"headless provider timeout / circuit policy. "
            "Automatic API/Serp fallback is disabled for live web-client failures."
        )
    return (
        f"{provider} web client failed: {detail_text}. "
        f"Action: refresh {provider} login on the Europe EC2 via noVNC, "
        f"or change the headless provider config and redeploy. "
        "Automatic API/Serp fallback is disabled for live web-client failures."
    )


def _log_web_client_action_required(*, provider: str, market_id: str, error: str) -> None:
    logger.error(
        "enrichment.web_client_action_required",
        provider=provider,
        market_id=market_id,
        error=error,
    )


async def _capture_grok_timeout_diagnostics(
    *,
    grok_client: object,
    market_id: str,
    timeout_sec: float | None,
    elapsed_sec: float,
    prompt: str = "",
    is_extraction_prompt: bool = False,
) -> None:
    capture = getattr(grok_client, "capture_timeout_diagnostics", None)
    if not callable(capture):
        return
    try:
        await capture(
            market_id=market_id,
            timeout_sec=float(timeout_sec or 0),
            elapsed_sec=max(float(elapsed_sec), 0.0),
            prompt=prompt,
            is_extraction_prompt=is_extraction_prompt,
        )
    except Exception:
        logger.exception("enrichment.grok_timeout_diagnostics_capture_failed", market_id=market_id)


def _flatten_prompt_messages(messages: Sequence[Mapping[str, object]]) -> str:
    lines: list[str] = []
    for message in messages:
        role = str(message.get("role", "user"))
        content = message.get("content", "")
        lines.append(f"{role}: {content}")
    return "\n\n".join(lines)


def _is_signal_extraction_prompt_text(prompt: str) -> bool:
    normalized = prompt.lower()
    return "return valid json only" in normalized and "agreement_ratio" in normalized
