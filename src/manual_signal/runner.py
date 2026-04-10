from __future__ import annotations

import asyncio
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import asdict
import threading
from typing import Any, Literal, Protocol, cast

from src.db.models import MartingaleEventType
from src.events.schemas import utc_now
from src.manual_signal.aggregator import WeightedAggregator
from src.manual_signal.models import (
    ManualSignalReport,
    ManualSizingAdvice,
    MarketLookupResult,
    MatchInput,
    SourceResult,
    WinnerPrediction,
    parse_match_input,
)
from src.manual_signal.polymarket_link import PolymarketLinkResolver, is_supported_polymarket_link
from src.manual_signal.sizing_advisor import GeminiSizingAdvisor
from src.manual_signal.sources import (
    GeminiSignalSource,
    GrokSignalSource,
    SerpSignalSource,
)

_LOSS_EVENT_TYPES = frozenset(
    {
        MartingaleEventType.STEP_ADVANCED,
        MartingaleEventType.STEP_HELD,
    }
)


class _EventBusLike(Protocol):
    def publish(self, event_type: str, payload: Any = None) -> None: ...

    def subscribe(self, event_type: str, callback: Any) -> None: ...


class _IChingFilterLike(Protocol):
    async def check_candidate(self, market_id: str) -> bool: ...


class _DynamoReaderLike(Protocol):
    def get_account_balance_allowance(self) -> dict[str, Any] | None: ...


class _MartingaleRepoLike(Protocol):
    def get_active_session(self) -> Any | None: ...

    def get_events(self, session_id: str) -> list[Any]: ...


class _MarketLookupLike(Protocol):
    async def lookup(self, match: MatchInput) -> MarketLookupResult: ...


class ManualSignalRunner:
    """Manual signal pipeline orchestrator."""

    def __init__(
        self,
        *,
        bus: _EventBusLike,
        grok_client: Any | None,
        gemini_client: Any | None,
        serp_client: Any | None,
        pytrends_adapter: Any | None = None,
        iching_filter: _IChingFilterLike | None,
        dynamo_reader: _DynamoReaderLike | None,
        martingale_repo: _MartingaleRepoLike | None,
        market_lookup: _MarketLookupLike | None = None,
        link_resolver: PolymarketLinkResolver | None = None,
    ) -> None:
        self._bus = bus
        self._grok_source = GrokSignalSource(grok_client)
        self._gemini_source = GeminiSignalSource(gemini_client)
        self._serp_source = SerpSignalSource(serp_client, gemini_client, pytrends_adapter)
        self._aggregator = WeightedAggregator()
        self._sizing_advisor = GeminiSizingAdvisor(gemini_client)
        self._iching_filter = iching_filter
        self._dynamo_reader = dynamo_reader
        self._martingale_repo = martingale_repo
        self._market_lookup = market_lookup
        self._link_resolver = link_resolver or PolymarketLinkResolver()
        self._lock = threading.Lock()
        self._running = False
        self._loop_lock = threading.Lock()
        self._loop_ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def event_loop(self) -> asyncio.AbstractEventLoop | None:
        loop = self._loop
        return loop if loop is not None and not loop.is_closed() else None

    def ensure_event_loop(self) -> asyncio.AbstractEventLoop:
        return self._ensure_async_loop()

    def run_in_thread(self, raw_input: str) -> bool:
        raw = str(raw_input or "").strip()
        if not raw:
            self._bus.publish(
                "MANUAL_SIGNAL_ERROR",
                {"stage": "input", "error": "Input is empty"},
            )
            return False

        with self._lock:
            if self._running:
                return False
            self._running = True

        self._bus.publish("MANUAL_SIGNAL_STARTED", {"match_raw": raw})
        try:
            loop = self._ensure_async_loop()
            task = asyncio.run_coroutine_threadsafe(self._run(raw), loop)
            task.add_done_callback(self._on_task_done)
            return True
        except Exception as exc:
            self._bus.publish(
                "MANUAL_SIGNAL_ERROR",
                {"stage": "runner", "error": f"{type(exc).__name__}: {exc}"},
            )
            with self._lock:
                self._running = False
            return False

    def _on_task_done(self, task: Future[Any]) -> None:
        try:
            task.result()
        except Exception as exc:
            self._bus.publish(
                "MANUAL_SIGNAL_ERROR",
                {"stage": "runner", "error": f"{type(exc).__name__}: {exc}"},
            )
        finally:
            with self._lock:
                self._running = False

    def _ensure_async_loop(self) -> asyncio.AbstractEventLoop:
        with self._loop_lock:
            loop = self._loop
            thread = self._loop_thread
            if loop is not None and not loop.is_closed() and thread is not None and thread.is_alive():
                return loop

            self._loop_ready.clear()
            self._loop_thread = threading.Thread(
                target=self._loop_thread_entry,
                daemon=True,
                name="manual-signal-runner-loop",
            )
            self._loop_thread.start()

        if not self._loop_ready.wait(timeout=2.0):
            raise RuntimeError("manual signal async loop failed to start")

        loop = self._loop
        if loop is None or loop.is_closed():
            raise RuntimeError("manual signal async loop unavailable")
        return loop

    def _loop_thread_entry(self) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._loop_ready.set()
            loop.run_forever()
        except Exception:
            self._loop = None
            self._loop_ready.set()

    async def _run(self, raw_input: str) -> None:
        errors: list[str] = []
        try:
            match = await self._resolve_match_input(raw_input)
        except ValueError as exc:
            self._bus.publish("MANUAL_SIGNAL_ERROR", {"stage": "input", "error": str(exc)})
            return

        source_task = asyncio.create_task(self._run_sources(match), name="manual_signal_sources")
        lookup_task: asyncio.Task[MarketLookupResult] | None = None
        if self._market_lookup is not None:
            lookup_task = asyncio.create_task(self._market_lookup.lookup(match), name="manual_signal_market_lookup")

        sources = await source_task
        lookup_result = await self._collect_market_lookup(lookup_task)
        if lookup_result is not None:
            self._bus.publish("MANUAL_SIGNAL_MARKET_LOOKUP", asdict(lookup_result))

        errors = [r.error for r in sources if r.error]
        prediction = self._aggregator.aggregate(sources)
        if lookup_result is not None:
            self._annotate_prediction_with_lookup(prediction, match, lookup_result)

        self._bus.publish(
            "MANUAL_SIGNAL_PREDICTION",
            {
                "recommended_team": prediction.recommended_team,
                "weighted_score": prediction.weighted_score,
                "sources_agreement": prediction.sources_agreement,
                "polymarket_odds": prediction.polymarket_odds,
                "polymarket_odds_filter": prediction.polymarket_odds_filter,
                "polymarket_market_type": prediction.polymarket_market_type,
            },
        )
        if prediction.sources_agreement == "no_data":
            self._bus.publish(
                "MANUAL_SIGNAL_ERROR",
                {"stage": "prediction", "error": "All research sources failed"},
            )
            return

        iching_verdict, iching_interpretation = await self._run_iching(match.slug)
        self._bus.publish(
            "MANUAL_SIGNAL_ICHING",
            {
                "verdict": iching_verdict,
                "interpretation": iching_interpretation,
            },
        )

        balance = self._get_balance()
        martingale_step, consecutive_losses = self._get_martingale_context()
        sizing = await self._sizing_advisor.advise(
            balance_usdc=balance,
            winner_prediction=prediction,
            iching_verdict=iching_verdict,
            iching_interpretation=iching_interpretation,
            martingale_step=martingale_step,
            consecutive_losses=consecutive_losses,
        )
        self._bus.publish("MANUAL_SIGNAL_SIZING", asdict(sizing))

        report = ManualSignalReport(
            match_input=match,
            winner_prediction=prediction,
            iching_verdict=iching_verdict,
            iching_interpretation=iching_interpretation,
            sizing_advice=sizing,
            generated_at=utc_now(),
            errors=errors,
            market_lookup=lookup_result,
        )
        self._bus.publish(
            "MANUAL_SIGNAL_COMPLETE",
            {
                "match_raw": match.raw,
                "recommended_team": prediction.recommended_team,
                "weighted_score": prediction.weighted_score,
                "iching_verdict": iching_verdict,
                "base_stake": sizing.base_stake,
                "martingale_stake": sizing.martingale_stake,
                "errors": list(report.errors),
                "polymarket_odds_filter": prediction.polymarket_odds_filter,
            },
        )

    async def _collect_market_lookup(
        self,
        task: asyncio.Task[MarketLookupResult] | None,
    ) -> MarketLookupResult | None:
        if task is None:
            return None
        try:
            return await asyncio.wait_for(task, timeout=10.0)
        except asyncio.TimeoutError:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            return None
        except Exception:
            return None

    @staticmethod
    def _odds_for_team(team: str, match: MatchInput, lookup: MarketLookupResult) -> float | None:
        if team == match.home_team:
            return lookup.home_odds
        if team == match.away_team:
            return lookup.away_odds
        return None

    def _annotate_prediction_with_lookup(
        self,
        prediction: WinnerPrediction,
        match: MatchInput,
        lookup: MarketLookupResult,
    ) -> None:
        prediction.polymarket_market_type = lookup.market_type
        prediction.polymarket_warning = lookup.warning

        recommended_odds = self._odds_for_team(prediction.recommended_team, match, lookup)
        prediction.polymarket_odds = recommended_odds

        if recommended_odds is not None:
            prediction.polymarket_odds_filter = self._apply_odds_filter(recommended_odds)
        else:
            prediction.polymarket_odds_filter = lookup.odds_filter

    @staticmethod
    def _apply_odds_filter(odds: float) -> Literal["PASS", "CAUTION", "BLOCK"]:
        if odds < 0.45:
            return "BLOCK"
        if odds < 0.55:
            return "CAUTION"
        return "PASS"

    async def _run_sources(self, match: MatchInput) -> list[SourceResult]:
        source_entries: list[tuple[str, float, asyncio.Task[SourceResult]]] = []
        for source_name, source in (
            ("grok", self._grok_source),
            ("gemini", self._gemini_source),
            ("serp", self._serp_source),
        ):
            task = asyncio.create_task(source.predict(match))
            source_entries.append((source_name, source.weight, task))

        tasks = {task: (name, weight) for name, weight, task in source_entries}
        results: list[SourceResult] = []
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 90.0

        while tasks:
            timeout = max(0.0, deadline - loop.time())
            if timeout <= 0.0:
                break
            done, _ = await asyncio.wait(
                tasks.keys(),
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                break

            for task in done:
                source_name, weight = tasks.pop(task)
                try:
                    result = task.result()
                except Exception as exc:
                    result = SourceResult(
                        source=source_name,
                        weight=weight,
                        predicted_winner=None,
                        reasoning="",
                        confidence=0.0,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                results.append(result)
                self._bus.publish(
                    "MANUAL_SIGNAL_SOURCE_DONE",
                    {
                        "source": result.source,
                        "winner": result.predicted_winner,
                        "confidence": result.confidence,
                        "reasoning": result.reasoning,
                        "error": result.error,
                        "degraded": result.degraded,
                        "missing_sources": list(result.missing_sources),
                        "penalty_applied": result.penalty_applied,
                        "fallback_used": result.fallback_used,
                    },
                )

        for task, (source_name, weight) in list(tasks.items()):
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            timeout_result = SourceResult(
                source=source_name,
                weight=weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error="Timeout while waiting for source result",
            )
            results.append(timeout_result)
            self._bus.publish(
                "MANUAL_SIGNAL_SOURCE_DONE",
                {
                    "source": timeout_result.source,
                    "winner": timeout_result.predicted_winner,
                    "confidence": timeout_result.confidence,
                    "reasoning": timeout_result.reasoning,
                    "error": timeout_result.error,
                    "degraded": timeout_result.degraded,
                    "missing_sources": list(timeout_result.missing_sources),
                    "penalty_applied": timeout_result.penalty_applied,
                    "fallback_used": timeout_result.fallback_used,
                },
            )

        order = {"grok": 0, "gemini": 1, "serp": 2}
        results.sort(key=lambda item: order.get(item.source, 99))
        return results

    async def _run_iching(self, slug: str) -> tuple[str, str]:
        if self._iching_filter is None:
            return "NO", "I-Ching not available"

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[tuple[str, str]] = loop.create_future()
        check_result = False

        def _capture(payload: dict[str, Any] | None) -> None:
            if not isinstance(payload, dict):
                return
            if str(payload.get("market_id")) != slug:
                return
            if fut.done():
                return
            verdict = str(payload.get("verdict", "NO"))
            interpretation = str(payload.get("final_interpretation", ""))
            loop.call_soon_threadsafe(fut.set_result, (verdict, interpretation))

        self._bus.subscribe("ICHING_RESULT", _capture)
        try:
            check_result = bool(await self._iching_filter.check_candidate(slug))
            try:
                verdict, interpretation = await asyncio.wait_for(fut, timeout=10.0)
            except asyncio.TimeoutError:
                fallback_verdict = "YES" if check_result else "NO"
                return fallback_verdict, "I-Ching: timeout waiting for bus drain"
            return verdict, interpretation
        except Exception as exc:
            return "NO", f"I-Ching error: {exc}"
        finally:
            subscribers_obj: object = getattr(self._bus, "_subscribers", None)
            if isinstance(subscribers_obj, dict):
                subscribers = cast(dict[str, object], subscribers_obj)
                callbacks_obj = subscribers.get("ICHING_RESULT")
                if isinstance(callbacks_obj, list):
                    callbacks = cast(list[object], callbacks_obj)
                    with suppress(ValueError):
                        callbacks.remove(_capture)

    def _get_balance(self) -> float:
        if self._dynamo_reader is None:
            return 0.0
        try:
            balance_data = self._dynamo_reader.get_account_balance_allowance()
        except Exception:
            return 0.0
        if not isinstance(balance_data, dict):
            return 0.0
        try:
            return max(0.0, float(balance_data.get("account_balance") or 0.0))
        except (TypeError, ValueError):
            return 0.0

    def _get_martingale_context(self) -> tuple[int, int]:
        if self._martingale_repo is None:
            return 0, 0
        try:
            session = self._martingale_repo.get_active_session()
        except Exception:
            return 0, 0
        if session is None:
            return 0, 0

        step = int(getattr(session, "step", 0) or 0)
        consecutive_losses = self._count_consecutive_losses(
            getattr(session, "session_id", ""),
            fallback=max(0, step),
        )
        return max(0, step), max(0, consecutive_losses)

    def _count_consecutive_losses(self, session_id: str, *, fallback: int = 0) -> int:
        if not session_id or self._martingale_repo is None:
            return fallback
        try:
            events = self._martingale_repo.get_events(session_id)
        except Exception:
            return fallback

        consecutive_losses = 0
        for event in reversed(events):
            event_type = getattr(event, "event_type", None)
            if event_type in _LOSS_EVENT_TYPES:
                consecutive_losses += 1
                continue
            break
        return consecutive_losses

    @staticmethod
    def _parse_match_input(raw_input: str) -> MatchInput:
        return parse_match_input(raw_input)

    async def _resolve_match_input(self, raw_input: str) -> MatchInput:
        raw = str(raw_input or "").strip()
        if is_supported_polymarket_link(raw):
            linked_market = await self._link_resolver.resolve(raw)
            normalized_input = f"{linked_market.home_team} vs {linked_market.away_team} / {linked_market.league}"
            parsed = self._parse_match_input(normalized_input)
            parsed.raw = raw
            parsed.slug = linked_market.slug
            return parsed
        return self._parse_match_input(raw)


class MockManualSignalRunner:
    """Simple in-memory mock for GUI mock mode."""

    def __init__(self, *, bus: _EventBusLike) -> None:
        self._bus = bus
        self._lock = threading.Lock()
        self._running = False

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def run_in_thread(self, raw_input: str) -> bool:
        with self._lock:
            if self._running:
                return False
            self._running = True
        raw = str(raw_input or "").strip()
        self._bus.publish("MANUAL_SIGNAL_STARTED", {"match_raw": raw})
        thread = threading.Thread(target=self._thread_entry, args=(raw,), daemon=True, name="manual-signal-mock")
        thread.start()
        return True

    def _thread_entry(self, raw_input: str) -> None:
        try:
            match = parse_match_input(raw_input)
            mock_sources = [
                SourceResult(
                    source="grok",
                    weight=0.60,
                    predicted_winner=match.home_team,
                    reasoning="Mock: Grok nghiêng về đội chủ nhà.",
                    confidence=0.78,
                ),
                SourceResult(
                    source="gemini",
                    weight=0.20,
                    predicted_winner=match.home_team,
                    reasoning="Mock: Gemini đánh giá phong độ đội chủ nhà tốt hơn.",
                    confidence=0.66,
                ),
                SourceResult(
                    source="serp",
                    weight=0.20,
                    predicted_winner=match.away_team,
                    reasoning="Mock: Tin tức gần đây cho thấy đội khách có thể gây bất ngờ.",
                    confidence=0.55,
                ),
            ]
            for result in mock_sources:
                self._bus.publish(
                    "MANUAL_SIGNAL_SOURCE_DONE",
                    {
                        "source": result.source,
                        "winner": result.predicted_winner,
                        "confidence": result.confidence,
                        "reasoning": result.reasoning,
                        "error": None,
                        "degraded": result.degraded,
                        "missing_sources": list(result.missing_sources),
                        "penalty_applied": result.penalty_applied,
                        "fallback_used": result.fallback_used,
                    },
                )
            prediction = WeightedAggregator().aggregate(mock_sources)
            self._bus.publish(
                "MANUAL_SIGNAL_PREDICTION",
                {
                    "recommended_team": prediction.recommended_team,
                    "weighted_score": prediction.weighted_score,
                    "sources_agreement": prediction.sources_agreement,
                },
            )
            self._bus.publish(
                "MANUAL_SIGNAL_ICHING",
                {
                    "verdict": "YES",
                    "interpretation": "Mock: Quẻ cho thấy khả năng thuận lợi.",
                },
            )
            sizing = ManualSizingAdvice(
                balance_usdc=1000.0,
                base_stake=20.0,
                martingale_strategy="DALEMBERT",
                martingale_stake=35.0,
                martingale_step=1,
                strategy_rationale="Mock: Đồng thuận nguồn cao, ưu tiên tiếp cận thận trọng.",
                risk_warning="NONE",
            )
            self._bus.publish("MANUAL_SIGNAL_SIZING", asdict(sizing))
            self._bus.publish(
                "MANUAL_SIGNAL_COMPLETE",
                {
                    "match_raw": match.raw,
                    "recommended_team": prediction.recommended_team,
                    "weighted_score": prediction.weighted_score,
                    "iching_verdict": "YES",
                    "base_stake": sizing.base_stake,
                    "martingale_stake": sizing.martingale_stake,
                    "errors": [],
                },
            )
        except Exception as exc:
            self._bus.publish(
                "MANUAL_SIGNAL_ERROR",
                {"stage": "mock", "error": f"{type(exc).__name__}: {exc}"},
            )
        finally:
            with self._lock:
                self._running = False
