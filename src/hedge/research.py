from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Awaitable, Callable, cast

import structlog

from src.hedge.models import HedgeMarket, HedgeResearchSnapshot, compute_hrs
from src.hedge.runtime_config import build_hedge_runtime_config

logger = structlog.get_logger()

_REQUIRED_SOURCES = ("grok", "gemini_search", "serpapi")
_GEMINI_SEARCH_MAX_ATTEMPTS = 2
_GEMINI_SEARCH_RETRY_BACKOFF_SECONDS = 0.25
_GEMINI_SEARCH_DEADLINE_GUARD_SECONDS = 0.1
_GEMINI_SEARCH_FALLBACK_MAX_TIMEOUT_SECONDS = 20.0
_GEMINI_SEARCH_FALLBACK_RESERVE_SECONDS = 8.0


class HedgeResearchError(RuntimeError):
    """Raised when the hedge research pipeline fails closed."""


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = str(raw_text or "").strip()
    if not text:
        raise HedgeResearchError("Meta-judge returned empty output")
    try:
        payload_obj: object = json.loads(text)
    except (ValueError, json.JSONDecodeError):
        match = re.search(r"\{[\s\S]*\}", text)
        if match is None:
            raise HedgeResearchError("Meta-judge output does not contain JSON")
        payload_obj = json.loads(match.group(0))
    if not isinstance(payload_obj, dict):
        raise HedgeResearchError("Meta-judge JSON payload must be an object")
    return cast(dict[str, Any], payload_obj)


def _format_exception_message(exc: BaseException) -> str:
    text = str(exc).strip()
    if isinstance(exc, HedgeResearchError):
        return text or "Hedge research failed"
    prefix = type(exc).__name__
    return f"{prefix}: {text}" if text else prefix


def parse_meta_judge_payload(
    raw_text: str,
) -> tuple[dict[str, float], float, float, dict[str, dict[str, Any]], float, float, float]:
    payload = _extract_json_object(raw_text)

    weights_obj = payload.get("weights", payload.get("source_weights"))
    if not isinstance(weights_obj, dict):
        raise HedgeResearchError("Meta-judge JSON missing 'weights' object")

    parsed_weights: dict[str, float] = {}
    for raw_key, raw_value in cast(dict[Any, Any], weights_obj).items():
        source_key = str(raw_key).strip().lower()
        if source_key in {"gemini", "gemini-search"}:
            source_key = "gemini_search"
        if source_key in {"serp", "serp_api"}:
            source_key = "serpapi"
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            raise HedgeResearchError(f"Invalid weight for source '{source_key}'")
        if not (0.0 <= value <= 1.0):
            raise HedgeResearchError(f"Weight out of range for source '{source_key}'")
        parsed_weights[source_key] = value

    for required_key in _REQUIRED_SOURCES:
        if required_key not in parsed_weights:
            raise HedgeResearchError(f"Meta-judge JSON missing weight '{required_key}'")

    uncertainty_raw = payload.get("uncertainty_score")
    symmetry_raw = payload.get("mispricing_symmetry")
    if uncertainty_raw is None or symmetry_raw is None:
        raise HedgeResearchError("Meta-judge JSON missing required score fields")

    try:
        uncertainty = float(uncertainty_raw)
        symmetry = float(symmetry_raw)
    except (TypeError, ValueError):
        raise HedgeResearchError("Meta-judge score fields must be numeric")

    if not (0.0 <= uncertainty <= 1.0):
        raise HedgeResearchError("uncertainty_score must be within [0, 1]")
    if not (0.0 <= symmetry <= 1.0):
        raise HedgeResearchError("mispricing_symmetry must be within [0, 1]")

    source_details: dict[str, dict[str, Any]] = {}
    raw_details = payload.get("source_details")
    if isinstance(raw_details, dict):
        for src_key, detail in cast(dict[Any, Any], raw_details).items():
            if isinstance(detail, dict):
                winner = str(detail.get("winner") or "").strip()
                try:
                    confidence = float(detail.get("confidence") or 0.0)
                    confidence = max(0.0, min(confidence, 1.0))
                except (TypeError, ValueError):
                    confidence = 0.0
                source_details[str(src_key)] = {"winner": winner, "confidence": confidence}

    gemini_prob_a_raw = payload.get("p_gemini_a", payload.get("gemini_prob_a"))
    gemini_prob_b_raw = payload.get("p_gemini_b", payload.get("gemini_prob_b"))
    gemini_confidence_raw = payload.get("confidence", payload.get("gemini_confidence"))
    if gemini_prob_a_raw is None or gemini_prob_b_raw is None or gemini_confidence_raw is None:
        raise HedgeResearchError("Meta-judge JSON missing Gemini probability fields")
    try:
        gemini_prob_a = float(gemini_prob_a_raw)
        gemini_prob_b = float(gemini_prob_b_raw)
        gemini_confidence = float(gemini_confidence_raw)
    except (TypeError, ValueError):
        raise HedgeResearchError("Gemini probability fields must be numeric")
    if gemini_prob_a < 0.0 or gemini_prob_b < 0.0:
        raise HedgeResearchError("Gemini probabilities must be non-negative")
    if not (0.0 <= gemini_confidence <= 1.0):
        raise HedgeResearchError("Gemini confidence must be within [0,1]")

    return (
        {key: parsed_weights[key] for key in _REQUIRED_SOURCES},
        uncertainty,
        symmetry,
        source_details,
        gemini_prob_a,
        gemini_prob_b,
        gemini_confidence,
    )


class HedgeResearchOrchestrator:
    def __init__(
        self,
        *,
        bus: Any,
        grok_client: Any | None,
        gemini_client: Any | None,
        serp_client: Any | None,
        runtime_config_payload: dict[str, Any] | None = None,
        source_timeout_seconds: float = 60.0,
        judge_timeout_seconds: float = 45.0,
    ) -> None:
        self._bus = bus
        self._grok_client = grok_client
        self._gemini_client = gemini_client
        self._serp_client = serp_client
        self._runtime_config = build_hedge_runtime_config(runtime_config_payload)
        self._source_timeout_seconds = max(float(source_timeout_seconds), 1.0)
        self._judge_timeout_seconds = max(float(judge_timeout_seconds), 1.0)

    async def run(
        self,
        *,
        market: HedgeMarket,
        time_check_context: dict[str, Any] | None = None,
    ) -> HedgeResearchSnapshot:
        self._bus.publish(
            "HEDGE_RESEARCH_STARTED",
            {
                "market_id": market.market_id,
                "market_link": market.input_link,
            },
        )

        try:
            source_outputs = await self._run_sources(market)
            judge_raw = await self._run_meta_judge(
                market=market,
                source_outputs=source_outputs,
                time_check_context=time_check_context,
            )
            (
                source_weights,
                uncertainty_score,
                mispricing_symmetry,
                source_details,
                gemini_prob_a_raw,
                gemini_prob_b_raw,
                gemini_confidence,
            ) = parse_meta_judge_payload(judge_raw)
            hrs = compute_hrs(uncertainty_score, mispricing_symmetry)
            hrs_label = self._label_from_hrs(hrs)

            market_prob_a, market_prob_b = self._compute_market_probabilities(market)
            gemini_prob_a, gemini_prob_b, normalize_note = self._normalize_prob_pair(
                gemini_prob_a_raw,
                gemini_prob_b_raw,
            )
            model_prob_a, model_prob_b, clamp_note = self._anchor_model_probabilities(
                market_prob_a=market_prob_a,
                gemini_prob_a=gemini_prob_a,
                hrs=hrs,
            )
            note_parts = [part for part in (normalize_note, clamp_note) if part]

            snapshot = HedgeResearchSnapshot(
                source_weights=source_weights,
                uncertainty_score=uncertainty_score,
                mispricing_symmetry=mispricing_symmetry,
                hrs=hrs,
                hrs_label=hrs_label,
                source_outputs=source_outputs,
                source_details=source_details,
                meta_judge_raw=judge_raw,
                market_prob_a=market_prob_a,
                market_prob_b=market_prob_b,
                gemini_prob_a=gemini_prob_a,
                gemini_prob_b=gemini_prob_b,
                gemini_confidence=gemini_confidence,
                model_prob_a=model_prob_a,
                model_prob_b=model_prob_b,
                probability_note="; ".join(note_parts) if note_parts else None,
            )
        except Exception as exc:
            message = _format_exception_message(exc)
            self._bus.publish(
                "HEDGE_RESEARCH_ERROR",
                {
                    "market_id": market.market_id,
                    "error": message,
                },
            )
            if isinstance(exc, HedgeResearchError):
                raise
            raise HedgeResearchError(message) from exc

        self._bus.publish(
            "HEDGE_RESEARCH_RESULT",
            {
                "market_id": market.market_id,
                **snapshot.to_payload(),
            },
        )
        return snapshot

    async def _run_sources(self, market: HedgeMarket) -> dict[str, str]:
        tasks = {
            "grok": asyncio.create_task(self._run_grok(market), name="hedge-research-grok"),
            "gemini_search": asyncio.create_task(
                self._run_gemini_search(market),
                name="hedge-research-gemini-search",
            ),
            "serpapi": asyncio.create_task(self._run_serpapi(market), name="hedge-research-serpapi"),
        }

        outputs: dict[str, str] = {}
        pending = dict(tasks)
        deadline = asyncio.get_running_loop().time() + self._source_timeout_seconds

        while pending:
            timeout = deadline - asyncio.get_running_loop().time()
            if timeout <= 0:
                break
            done, _ = await asyncio.wait(
                pending.values(),
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                break
            done_tasks = {task for task in done}
            for source_name, task in list(pending.items()):
                if task not in done_tasks:
                    continue
                del pending[source_name]
                try:
                    task_result = task.result()
                except Exception as exc:
                    error_message = _format_exception_message(exc)
                    self._bus.publish(
                        "HEDGE_RESEARCH_SOURCE_DONE",
                        {
                            "source": source_name,
                            "success": False,
                            "error": error_message,
                        },
                    )
                    raise HedgeResearchError(
                        f"Research source '{source_name}' failed: {error_message}",
                    ) from exc
                source_meta: dict[str, Any] = {}
                if (
                    isinstance(task_result, tuple)
                    and len(task_result) == 2
                    and isinstance(task_result[0], str)
                    and isinstance(task_result[1], dict)
                ):
                    raw_text = str(task_result[0] or "").strip()
                    source_meta = dict(cast(dict[str, Any], task_result[1]))
                else:
                    raw_text = str(task_result or "").strip()
                outputs[source_name] = raw_text
                self._bus.publish(
                    "HEDGE_RESEARCH_SOURCE_DONE",
                    {
                        "source": source_name,
                        "success": True,
                        "raw": raw_text,
                        **source_meta,
                    },
                )

        for source_name, task in pending.items():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            raise HedgeResearchError(f"Research source '{source_name}' timed out")

        for required_key in _REQUIRED_SOURCES:
            if required_key not in outputs:
                raise HedgeResearchError(f"Missing source output: {required_key}")

        return outputs

    async def _run_grok(self, market: HedgeMarket) -> str:
        client = self._grok_client
        if client is None:
            raise HedgeResearchError("Grok client unavailable")
        if not hasattr(client, "chat_complete_with_tools"):
            raise HedgeResearchError("Grok client missing chat_complete_with_tools")

        model = "grok"
        if hasattr(client, "get_latest_model"):
            model = await client.get_latest_model()

        prompt = self._build_source_prompt(market=market, source_name="grok")
        response = await client.chat_complete_with_tools(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            tools=[{"type": "web_search"}, {"type": "x_search"}],
        )
        return str(response or "").strip()

    async def _run_gemini_search(self, market: HedgeMarket) -> str:
        client = self._gemini_client
        if client is None:
            raise HedgeResearchError("Gemini client unavailable")
        method = getattr(client, "complete_with_search", None)
        if not callable(method):
            raise HedgeResearchError("Gemini client missing complete_with_search")
        fallback_method_raw = getattr(client, "complete", None)
        fallback_method: Callable[[str], Awaitable[Any]] | None = (
            cast(Callable[[str], Awaitable[Any]], fallback_method_raw)
            if callable(fallback_method_raw)
            else None
        )
        fallback_available = fallback_method is not None
        prompt = self._build_source_prompt(market=market, source_name="gemini_search")
        if hasattr(client, "last_metadata"):
            response = await method(prompt)
            return str(response or "").strip()

        last_exc: BaseException | None = None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._source_timeout_seconds
        attempts_run = 0

        for attempt in range(1, _GEMINI_SEARCH_MAX_ATTEMPTS + 1):
            remaining_seconds = deadline - loop.time()
            if remaining_seconds <= _GEMINI_SEARCH_DEADLINE_GUARD_SECONDS:
                break

            fallback_reserve_seconds = 0.0
            if fallback_available:
                fallback_reserve_seconds = min(
                    _GEMINI_SEARCH_FALLBACK_RESERVE_SECONDS,
                    _GEMINI_SEARCH_FALLBACK_MAX_TIMEOUT_SECONDS,
                    max(0.0, remaining_seconds * 0.5),
                )
            remaining_backoff_seconds = sum(
                _GEMINI_SEARCH_RETRY_BACKOFF_SECONDS * float(backoff_step)
                for backoff_step in range(attempt, _GEMINI_SEARCH_MAX_ATTEMPTS)
            )
            available_for_attempt = (
                remaining_seconds
                - remaining_backoff_seconds
                - _GEMINI_SEARCH_DEADLINE_GUARD_SECONDS
                - fallback_reserve_seconds
            )
            if available_for_attempt <= 0.0:
                break
            per_attempt_timeout = min(
                45.0,
                max(0.1, available_for_attempt),
            )

            try:
                attempts_run = attempt
                response = await asyncio.wait_for(method(prompt), timeout=per_attempt_timeout)
                return str(response or "").strip()
            except (asyncio.TimeoutError, TimeoutError) as exc:
                last_exc = exc
                logger.warning(
                    "hedge.gemini_search_timeout",
                    market_id=market.market_id,
                    attempt=attempt,
                    max_attempts=_GEMINI_SEARCH_MAX_ATTEMPTS,
                    timeout_seconds=per_attempt_timeout,
                )
                if attempt >= _GEMINI_SEARCH_MAX_ATTEMPTS:
                    break

                sleep_seconds = _GEMINI_SEARCH_RETRY_BACKOFF_SECONDS * float(attempt)
                remaining_after_timeout = deadline - loop.time()
                if remaining_after_timeout <= _GEMINI_SEARCH_DEADLINE_GUARD_SECONDS:
                    break
                sleep_budget = remaining_after_timeout - _GEMINI_SEARCH_DEADLINE_GUARD_SECONDS
                if sleep_budget <= 0.0:
                    break
                await asyncio.sleep(min(sleep_seconds, sleep_budget))
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "hedge.gemini_search_error",
                    market_id=market.market_id,
                    attempt=attempt,
                    max_attempts=_GEMINI_SEARCH_MAX_ATTEMPTS,
                    error=_format_exception_message(exc),
                )
                if attempt >= _GEMINI_SEARCH_MAX_ATTEMPTS:
                    break

                sleep_seconds = _GEMINI_SEARCH_RETRY_BACKOFF_SECONDS * float(attempt)
                remaining_after_error = deadline - loop.time()
                if remaining_after_error <= _GEMINI_SEARCH_DEADLINE_GUARD_SECONDS:
                    break
                sleep_budget = remaining_after_error - _GEMINI_SEARCH_DEADLINE_GUARD_SECONDS
                if sleep_budget <= 0.0:
                    break
                await asyncio.sleep(min(sleep_seconds, sleep_budget))

        if fallback_method is not None:
            fallback_remaining_seconds = deadline - loop.time()
            fallback_budget = fallback_remaining_seconds - _GEMINI_SEARCH_DEADLINE_GUARD_SECONDS
            if fallback_budget > 0.0:
                fallback_timeout = min(
                    _GEMINI_SEARCH_FALLBACK_MAX_TIMEOUT_SECONDS,
                    fallback_budget,
                )
                logger.warning(
                    "hedge.gemini_search_fallback_started",
                    market_id=market.market_id,
                    timeout_seconds=fallback_timeout,
                )
                try:
                    fallback_response = await asyncio.wait_for(fallback_method(prompt), timeout=fallback_timeout)
                    fallback_text = str(fallback_response or "").strip()
                    if fallback_text:
                        logger.warning(
                            "hedge.gemini_search_fallback_succeeded",
                            market_id=market.market_id,
                        )
                        return fallback_text
                    last_exc = HedgeResearchError("Gemini fallback returned an empty response")
                except Exception as exc:
                    last_exc = exc
                    logger.warning(
                        "hedge.gemini_search_fallback_failed",
                        market_id=market.market_id,
                        error=_format_exception_message(exc),
                    )

        attempts_label = attempts_run
        attempts_word = "attempt" if attempts_label == 1 else "attempts"
        raise HedgeResearchError(
            f"Gemini Search timed out after {attempts_label} {attempts_word}",
        ) from last_exc

    async def _run_serpapi(self, market: HedgeMarket) -> tuple[str, dict[str, Any]]:
        client = self._serp_client
        if client is None:
            raise HedgeResearchError("SerpAPI client unavailable")
        method = getattr(client, "search_news", None)
        if not callable(method):
            raise HedgeResearchError("SerpAPI client missing search_news")
        queries = self._build_serp_queries(market)
        attempts: list[dict[str, Any]] = []
        for query in queries:
            rows = await method(query)
            if not isinstance(rows, list):
                raise HedgeResearchError("SerpAPI returned an invalid payload")
            lines = self._rows_to_lines(cast(list[Any], rows))
            results_count = len(lines)
            attempts.append({"query": query, "results_count": results_count})
            if results_count > 0:
                logger.info(
                    "hedge.serpapi.query_success",
                    market_id=market.market_id,
                    query=query,
                    results_count=results_count,
                )
                return (
                    "\n".join(lines).strip(),
                    {
                        "results_count": results_count,
                        "query_used": query,
                        "attempted_queries": [attempt["query"] for attempt in attempts],
                    },
                )

        logger.warning(
            "hedge.serpapi.no_results",
            market_id=market.market_id,
            attempted_queries=[attempt["query"] for attempt in attempts],
        )
        return (
            "",
            {
                "results_count": 0,
                "query_used": "",
                "attempted_queries": [attempt["query"] for attempt in attempts],
            },
        )

    async def _run_meta_judge(
        self,
        *,
        market: HedgeMarket,
        source_outputs: dict[str, str],
        time_check_context: dict[str, Any] | None,
    ) -> str:
        gemini_client = self._gemini_client
        if gemini_client is None:
            raise HedgeResearchError("Gemini client unavailable for meta-judge")
        complete = getattr(gemini_client, "complete", None)
        if not callable(complete):
            raise HedgeResearchError("Gemini client missing complete() for meta-judge")

        prompt = self._build_meta_judge_prompt(
            market=market,
            source_outputs=source_outputs,
            time_check_context=time_check_context,
        )
        try:
            raw = await asyncio.wait_for(complete(prompt), timeout=self._judge_timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise HedgeResearchError("Gemini meta-judge timed out") from exc
        text = str(raw or "").strip()
        if not text:
            raise HedgeResearchError("Gemini meta-judge returned an empty response")
        return text

    @staticmethod
    def _build_source_prompt(*, market: HedgeMarket, source_name: str) -> str:
        return (
            f"Analyze this prediction market using {source_name} sources.\n"
            f"Market question: {market.question}\n"
            f"Outcomes: {market.outcome_labels[0]} | {market.outcome_labels[1]}\n"
            f"Current odds: {market.outcome_prices}\n"
            "Return concise reasoning about likely fair probability and potential mispricing."
        )

    @staticmethod
    def _build_meta_judge_prompt(
        *,
        market: HedgeMarket,
        source_outputs: dict[str, str],
        time_check_context: dict[str, Any] | None,
    ) -> str:
        return (
            "You are a strict hedge meta-judge.\n"
            "Use the source outputs, current market odds, and time context to score hedge quality.\n"
            "Return ONLY valid JSON with this exact schema:\n"
            "{\n"
            '  "weights": {\n'
            '    "grok": 0.0,\n'
            '    "gemini_search": 0.0,\n'
            '    "serpapi": 0.0\n'
            "  },\n"
            '  "source_details": {\n'
            '    "grok": {"winner": "<outcome label or empty string if unclear>", "confidence": 0.0},\n'
            '    "gemini_search": {"winner": "<outcome label or empty string if unclear>", "confidence": 0.0},\n'
            '    "serpapi": {"winner": "<outcome label or empty string if unclear>", "confidence": 0.0}\n'
            "  },\n"
            '  "uncertainty_score": 0.0,\n'
            '  "mispricing_symmetry": 0.0,\n'
            '  "p_gemini_a": 0.0,\n'
            '  "p_gemini_b": 0.0,\n'
            '  "confidence": 0.0\n'
            "}\n"
            "All numbers must be in [0, 1]. winner must be one of the outcome labels or an empty string.\n\n"
            f"Market: {market.question}\n"
            f"Outcomes: {market.outcome_labels[0]} | {market.outcome_labels[1]}\n"
            f"Odds: {market.outcome_prices}\n"
            f"Time check context: {time_check_context or {}}\n\n"
            f"Source output (grok):\n{source_outputs.get('grok', '')}\n\n"
            f"Source output (gemini_search):\n{source_outputs.get('gemini_search', '')}\n\n"
            f"Source output (serpapi):\n{source_outputs.get('serpapi', '')}\n"
        )

    @staticmethod
    def _rows_to_lines(rows: list[Any]) -> list[str]:
        lines: list[str] = []
        for row in rows:
            title = str(getattr(row, "title", "") or "").strip()
            snippet = str(getattr(row, "snippet", "") or "").strip()
            if title or snippet:
                lines.append(f"- {title}: {snippet}".strip())
        return lines

    @staticmethod
    def _build_serp_queries(market: HedgeMarket) -> list[str]:
        question = str(market.question or "").strip()
        outcome_a = str(market.outcome_labels[0] or "").strip()
        outcome_b = str(market.outcome_labels[1] or "").strip()

        raw_candidates = [
            f"{question} prediction latest",
            f"{question} prediction",
            f"{question} odds",
            f"{outcome_a} vs {outcome_b} prediction",
            f"{outcome_a} {outcome_b} prediction",
            f"{outcome_a} prediction",
            f"{outcome_b} prediction",
        ]

        seen: set[str] = set()
        queries: list[str] = []
        for candidate in raw_candidates:
            normalized = " ".join(str(candidate).strip().split())
            key = normalized.lower()
            if not normalized or key in seen:
                continue
            seen.add(key)
            queries.append(normalized)
        return queries

    @staticmethod
    def _label_from_hrs(hrs: float) -> str:
        if hrs >= 0.60:
            return "Strong Hedge"
        if hrs >= 0.35:
            return "Marginal Hedge"
        return "Hedge Exists"

    def _compute_market_probabilities(self, market: HedgeMarket) -> tuple[float, float]:
        outcome_a, outcome_b = market.outcome_labels
        raw_a = float(market.outcome_prices.get(outcome_a, 0.0))
        raw_b = float(market.outcome_prices.get(outcome_b, 0.0))
        if raw_a < 0.0 or raw_b < 0.0:
            raise HedgeResearchError("Invalid market outcome prices for probability baseline")
        prob_sum = raw_a + raw_b
        if prob_sum <= 0.0:
            raise HedgeResearchError("Market probability baseline unavailable (sum <= 0)")
        return (raw_a / prob_sum, raw_b / prob_sum)

    @staticmethod
    def _normalize_prob_pair(prob_a: float, prob_b: float) -> tuple[float, float, str | None]:
        prob_sum = float(prob_a) + float(prob_b)
        if prob_sum <= 0.0:
            raise HedgeResearchError("Gemini probabilities sum <= 0")
        norm_a = float(prob_a) / prob_sum
        norm_b = 1.0 - norm_a
        note = None
        if abs(prob_sum - 1.0) > 1e-9:
            note = f"gemini_prob_normalized_from_sum={prob_sum:.6f}"
        return (norm_a, norm_b, note)

    def _anchor_model_probabilities(
        self,
        *,
        market_prob_a: float,
        gemini_prob_a: float,
        hrs: float,
    ) -> tuple[float, float, str | None]:
        hrs_clamped = max(0.0, min(float(hrs), 1.0))
        delta_cap = self._runtime_config.hybrid.delta_cap_min + (
            (self._runtime_config.hybrid.delta_cap_max - self._runtime_config.hybrid.delta_cap_min)
            * hrs_clamped
        )
        lower = max(0.0, market_prob_a - delta_cap)
        upper = min(1.0, market_prob_a + delta_cap)
        model_a = max(lower, min(upper, float(gemini_prob_a)))
        note = None
        if abs(model_a - float(gemini_prob_a)) > 1e-9:
            note = (
                "model_prob_clamped "
                f"(gemini_a={gemini_prob_a:.4f}, market_a={market_prob_a:.4f}, delta_cap={delta_cap:.4f})"
            )
        return (model_a, 1.0 - model_a, note)
