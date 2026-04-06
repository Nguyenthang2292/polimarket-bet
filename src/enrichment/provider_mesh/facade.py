from __future__ import annotations

import asyncio
import hashlib
import inspect
import threading
from typing import Any, Awaitable, Callable

from src.config import Settings
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.provider_mesh.budget import BudgetManager
from src.enrichment.provider_mesh.cache import ShortCache
from src.enrichment.provider_mesh.circuit_breaker import KeyCircuitBreaker
from src.enrichment.provider_mesh.degrade import DegradeEvaluator
from src.enrichment.provider_mesh.key_pool import KeyPool, mask_key, parse_key_string
from src.enrichment.provider_mesh.models import DegradeMetadata, ProviderResult, RoutedCallOutcome
from src.enrichment.provider_mesh.router import ProviderRouter
from src.enrichment.serp_client import SerpApiClient, SerpResult


class MeshGeminiClientAdapter:
    def __init__(self, *, mesh: ProviderMeshFacade, cache_namespace: str) -> None:
        self._mesh = mesh
        self._cache_namespace = cache_namespace
        self._last_metadata: DegradeMetadata | None = None

    @property
    def last_metadata(self) -> DegradeMetadata | None:
        return self._last_metadata

    async def complete(self, prompt: str, cache_key_hint: str | None = None) -> str:
        result = await self._mesh.gemini_complete(
            prompt,
            cache_namespace=self._cache_namespace,
            cache_key_hint=cache_key_hint,
        )
        self._last_metadata = result.metadata
        return result.value

    async def complete_with_search(self, prompt: str) -> str:
        result = await self._mesh.gemini_search(
            prompt,
            cache_namespace=f"{self._cache_namespace}:search",
        )
        self._last_metadata = result.metadata
        return result.value


class MeshSerpClientAdapter:
    def __init__(self, *, mesh: ProviderMeshFacade) -> None:
        self._mesh = mesh
        self._last_metadata: DegradeMetadata | None = None

    @property
    def last_metadata(self) -> DegradeMetadata | None:
        return self._last_metadata

    async def search_news(self, query: str) -> list[SerpResult]:
        result = await self._mesh.fetch_serp_news(query)
        self._last_metadata = result.metadata
        return result.value


class ProviderMeshFacade:
    def __init__(
        self,
        *,
        serp_keys: list[str],
        gemini_keys: list[str],
        gemini_model: str,
        serp_max_results: int,
        serp_timeout_seconds: float,
        global_deadline_ms: int,
        headroom_ms: int,
        stage_serp_timeout_ms: int,
        stage_gemini_timeout_ms: int,
        serp_attempt_timeouts_ms: list[int],
        gemini_attempt_timeouts_ms: list[int],
        serp_hedge_delay_ms: int,
        gemini_hedge_delay_ms: int,
        hedging_enabled: bool,
        serp_cache_ttl_seconds: int,
        serp_cache_stale_seconds: int,
        gemini_cache_ttl_seconds: int,
        gemini_cache_stale_seconds: int,
        breaker_timeout_threshold: int,
        breaker_fail_rate_threshold: float,
        breaker_min_requests: int,
        breaker_window_seconds: int,
        breaker_open_cooldown_seconds: int,
        breaker_half_open_probe_requests: int,
    ) -> None:
        self._global_deadline_ms = max(int(global_deadline_ms), 1)
        self._headroom_ms = max(int(headroom_ms), 0)
        self._stage_serp_timeout_ms = max(int(stage_serp_timeout_ms), 100)
        self._stage_gemini_timeout_ms = max(int(stage_gemini_timeout_ms), 100)
        self._serp_attempt_timeouts_ms = [max(int(value), 100) for value in serp_attempt_timeouts_ms]
        self._gemini_attempt_timeouts_ms = [max(int(value), 100) for value in gemini_attempt_timeouts_ms]
        self._serp_hedge_delay_ms = max(int(serp_hedge_delay_ms), 0)
        self._gemini_hedge_delay_ms = max(int(gemini_hedge_delay_ms), 0)
        self._serp_cache_ttl_seconds = max(int(serp_cache_ttl_seconds), 0)
        self._serp_cache_stale_seconds = max(int(serp_cache_stale_seconds), 0)
        self._gemini_cache_ttl_seconds = max(int(gemini_cache_ttl_seconds), 0)
        self._gemini_cache_stale_seconds = max(int(gemini_cache_stale_seconds), 0)

        self._degrade = DegradeEvaluator()
        self._serp_cache: ShortCache[list[SerpResult]] = ShortCache()
        self._gemini_cache: ShortCache[str] = ShortCache()

        self._inflight_lock = threading.Lock()
        self._inflight_tasks: set[asyncio.Task[Any]] = set()

        self._serp_clients: dict[str, SerpApiClient] = {}
        self._gemini_clients: dict[str, GeminiTextClient] = {}
        self._serp_router: ProviderRouter[list[SerpResult]] | None = None
        self._gemini_router: ProviderRouter[str] | None = None

        if serp_keys:
            self._serp_clients = {
                key: SerpApiClient(
                    api_key=key,
                    max_results=serp_max_results,
                    timeout=serp_timeout_seconds,
                )
                for key in serp_keys
            }
            serp_breakers = {
                key: KeyCircuitBreaker(
                    timeout_threshold=breaker_timeout_threshold,
                    fail_rate_threshold=breaker_fail_rate_threshold,
                    min_requests=breaker_min_requests,
                    window_seconds=breaker_window_seconds,
                    open_cooldown_seconds=breaker_open_cooldown_seconds,
                    half_open_probe_requests=breaker_half_open_probe_requests,
                )
                for key in serp_keys
            }
            self._serp_router = ProviderRouter(
                provider_name="serp",
                key_pool=KeyPool(serp_keys),
                breakers=serp_breakers,
                hedge_enabled=hedging_enabled,
                task_factory=self._create_tracked_task,
            )

        if gemini_keys:
            self._gemini_clients = {
                key: GeminiTextClient(api_key=key, model=gemini_model)
                for key in gemini_keys
            }
            gemini_breakers = {
                key: KeyCircuitBreaker(
                    timeout_threshold=breaker_timeout_threshold,
                    fail_rate_threshold=breaker_fail_rate_threshold,
                    min_requests=breaker_min_requests,
                    window_seconds=breaker_window_seconds,
                    open_cooldown_seconds=breaker_open_cooldown_seconds,
                    half_open_probe_requests=breaker_half_open_probe_requests,
                )
                for key in gemini_keys
            }
            self._gemini_router = ProviderRouter(
                provider_name="gemini",
                key_pool=KeyPool(gemini_keys),
                breakers=gemini_breakers,
                hedge_enabled=hedging_enabled,
                task_factory=self._create_tracked_task,
            )

    @classmethod
    def from_settings(cls, settings: Settings) -> ProviderMeshFacade:
        serp_key_string = settings.serpapi_api_keys or settings.serpapi_api_key
        gemini_key_string = settings.gemini_text_api_keys or settings.gemini_text_api_key

        return cls(
            serp_keys=parse_key_string(serp_key_string),
            gemini_keys=parse_key_string(gemini_key_string),
            gemini_model=settings.gemini_text_model,
            serp_max_results=settings.serpapi_max_results,
            serp_timeout_seconds=settings.serpapi_timeout,
            global_deadline_ms=settings.provider_mesh_global_deadline_ms,
            headroom_ms=settings.provider_mesh_headroom_ms,
            stage_serp_timeout_ms=settings.provider_mesh_stage_serp_timeout_ms,
            stage_gemini_timeout_ms=settings.provider_mesh_stage_gemini_timeout_ms,
            serp_attempt_timeouts_ms=[
                settings.provider_mesh_serp_attempt1_timeout_ms,
                settings.provider_mesh_serp_attempt2_timeout_ms,
            ],
            gemini_attempt_timeouts_ms=[
                settings.provider_mesh_gemini_attempt1_timeout_ms,
                settings.provider_mesh_gemini_attempt2_timeout_ms,
            ],
            serp_hedge_delay_ms=settings.provider_mesh_serp_hedge_delay_ms,
            gemini_hedge_delay_ms=settings.provider_mesh_gemini_hedge_delay_ms,
            hedging_enabled=settings.provider_hedging_enabled,
            serp_cache_ttl_seconds=settings.provider_mesh_cache_serp_ttl_sec,
            serp_cache_stale_seconds=settings.provider_mesh_cache_serp_stale_if_error_sec,
            gemini_cache_ttl_seconds=settings.provider_mesh_cache_gemini_ttl_sec,
            gemini_cache_stale_seconds=settings.provider_mesh_cache_gemini_stale_if_error_sec,
            breaker_timeout_threshold=settings.provider_mesh_breaker_timeout_threshold,
            breaker_fail_rate_threshold=settings.provider_mesh_breaker_fail_rate_threshold,
            breaker_min_requests=settings.provider_mesh_breaker_min_requests,
            breaker_window_seconds=settings.provider_mesh_breaker_window_seconds,
            breaker_open_cooldown_seconds=settings.provider_mesh_breaker_open_cooldown_seconds,
            breaker_half_open_probe_requests=settings.provider_mesh_breaker_half_open_probe_requests,
        )

    def build_gemini_client(self, *, cache_namespace: str = "gemini") -> MeshGeminiClientAdapter:
        return MeshGeminiClientAdapter(mesh=self, cache_namespace=cache_namespace)

    def build_serp_client(self) -> MeshSerpClientAdapter:
        return MeshSerpClientAdapter(mesh=self)

    def has_serp_pool(self) -> bool:
        return self._serp_router is not None

    def has_gemini_pool(self) -> bool:
        return self._gemini_router is not None

    async def fetch_serp_news(
        self,
        query: str,
        *,
        budget: BudgetManager | None = None,
    ) -> ProviderResult[list[SerpResult]]:
        if self._serp_router is None:
            raise RuntimeError("Provider mesh Serp pool is not configured")

        cache_key = self._normalize_query(query)
        fresh = self._serp_cache.get_fresh(cache_key)
        if fresh is not None:
            return ProviderResult(
                value=fresh,
                metadata=self._degrade.metadata(cache_state="hit"),
            )

        budget_manager = budget or self._new_budget()
        per_attempt_timeouts = self._stage_attempt_timeouts(
            budget_manager=budget_manager,
            stage_max_ms=self._stage_serp_timeout_ms,
            attempt_timeouts_ms=self._serp_attempt_timeouts_ms,
        )

        async def _call(key: str, timeout_seconds: float) -> list[SerpResult]:
            return await self._serp_clients[key].search_news(query, timeout=timeout_seconds)

        try:
            outcome = await self._serp_router.execute(
                call=_call,
                per_attempt_timeouts=per_attempt_timeouts,
                hedge_delay_seconds=self._serp_hedge_delay_ms / 1000.0,
                retryable=self._is_retryable_serp_error,
            )
        except Exception:
            stale = self._serp_cache.get_stale(cache_key)
            if stale is None:
                raise
            return ProviderResult(
                value=stale,
                metadata=self._degrade.metadata(
                    missing_sources=("serp",),
                    fallback_used=True,
                    cache_state="stale-if-error",
                    timeout_budget_remaining_ms=budget_manager.remaining_ms(),
                ),
            )

        self._serp_cache.set(
            key=cache_key,
            value=outcome.value,
            ttl_seconds=self._serp_cache_ttl_seconds,
            stale_if_error_seconds=self._serp_cache_stale_seconds,
        )
        return ProviderResult(
            value=outcome.value,
            metadata=self._metadata_from_outcome(
                outcome=outcome,
                budget_manager=budget_manager,
                cache_state="miss",
            ),
        )

    async def gemini_complete(
        self,
        prompt: str,
        *,
        cache_namespace: str = "gemini",
        cache_key_hint: str | None = None,
        budget: BudgetManager | None = None,
    ) -> ProviderResult[str]:
        return await self._gemini_call(
            operation="complete",
            prompt=prompt,
            cache_namespace=cache_namespace,
            missing_source_label="gemini",
            cache_key_hint=cache_key_hint,
            budget=budget,
            call_fn=lambda client, text: client.complete(text),
        )

    async def gemini_search(
        self,
        prompt: str,
        *,
        cache_namespace: str = "gemini_search",
        cache_key_hint: str | None = None,
        budget: BudgetManager | None = None,
    ) -> ProviderResult[str]:
        return await self._gemini_call(
            operation="search",
            prompt=prompt,
            cache_namespace=cache_namespace,
            missing_source_label="gemini_search",
            cache_key_hint=cache_key_hint,
            budget=budget,
            call_fn=lambda client, text: client.complete_with_search(text),
        )

    async def gemini_synthesize(
        self,
        prompt: str,
        *,
        cache_namespace: str = "serp_gemini",
        cache_key_hint: str | None = None,
        budget: BudgetManager | None = None,
    ) -> ProviderResult[str]:
        return await self._gemini_call(
            operation="synthesize",
            prompt=prompt,
            cache_namespace=cache_namespace,
            missing_source_label="serp_gemini",
            cache_key_hint=cache_key_hint,
            budget=budget,
            call_fn=lambda client, text: client.complete(text),
        )

    async def shutdown(self) -> None:
        with self._inflight_lock:
            tasks = list(self._inflight_tasks)

        if tasks:
            loops: dict[asyncio.AbstractEventLoop, list[asyncio.Task[Any]]] = {}
            for task in tasks:
                loops.setdefault(task.get_loop(), []).append(task)

            current_loop: asyncio.AbstractEventLoop | None = None
            try:
                current_loop = asyncio.get_running_loop()
            except RuntimeError:
                current_loop = None

            for loop, loop_tasks in loops.items():
                if current_loop is not None and loop is current_loop:
                    await self._cancel_tasks(loop_tasks)
                    continue
                future = asyncio.run_coroutine_threadsafe(self._cancel_tasks(loop_tasks), loop)
                try:
                    future.result(timeout=3.0)
                except Exception:
                    pass

        await self._close_gemini_clients()
        self._serp_cache.clear()
        self._gemini_cache.clear()

    async def _gemini_call(
        self,
        *,
        operation: str,
        prompt: str,
        cache_namespace: str,
        missing_source_label: str,
        cache_key_hint: str | None,
        budget: BudgetManager | None,
        call_fn: Callable[[GeminiTextClient, str], Awaitable[str]],
    ) -> ProviderResult[str]:
        if self._gemini_router is None:
            raise RuntimeError("Provider mesh Gemini pool is not configured")

        hashed = cache_key_hint.strip() if cache_key_hint else self._hash_text(prompt)
        cache_key = f"{cache_namespace}:{hashed}"

        fresh = self._gemini_cache.get_fresh(cache_key)
        if fresh is not None:
            return ProviderResult(
                value=fresh,
                metadata=self._degrade.metadata(cache_state="hit"),
            )

        budget_manager = budget or self._new_budget()
        per_attempt_timeouts = self._stage_attempt_timeouts(
            budget_manager=budget_manager,
            stage_max_ms=self._stage_gemini_timeout_ms,
            attempt_timeouts_ms=self._gemini_attempt_timeouts_ms,
        )

        async def _call(key: str, _timeout_seconds: float) -> str:
            client = self._gemini_clients[key]
            return await call_fn(client, prompt)

        try:
            outcome = await self._gemini_router.execute(
                call=_call,
                per_attempt_timeouts=per_attempt_timeouts,
                hedge_delay_seconds=self._gemini_hedge_delay_ms / 1000.0,
                retryable=self._is_retryable_gemini_error,
            )
        except Exception:
            stale = self._gemini_cache.get_stale(cache_key)
            if stale is None:
                raise
            return ProviderResult(
                value=stale,
                metadata=self._degrade.metadata(
                    missing_sources=(missing_source_label,),
                    fallback_used=True,
                    cache_state="stale-if-error",
                    timeout_budget_remaining_ms=budget_manager.remaining_ms(),
                ),
            )

        self._gemini_cache.set(
            key=cache_key,
            value=outcome.value,
            ttl_seconds=self._gemini_cache_ttl_seconds,
            stale_if_error_seconds=self._gemini_cache_stale_seconds,
        )
        return ProviderResult(
            value=outcome.value,
            metadata=self._metadata_from_outcome(
                outcome=outcome,
                budget_manager=budget_manager,
                cache_state="miss",
            ),
        )

    def _new_budget(self) -> BudgetManager:
        return BudgetManager(
            global_deadline_ms=self._global_deadline_ms,
            headroom_ms=self._headroom_ms,
        )

    @staticmethod
    def _normalize_query(query: str) -> str:
        return " ".join(str(query or "").strip().lower().split())

    @staticmethod
    def _hash_text(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _stage_attempt_timeouts(
        self,
        *,
        budget_manager: BudgetManager,
        stage_max_ms: int,
        attempt_timeouts_ms: list[int],
    ) -> list[float]:
        stage_seconds = budget_manager.allocate(max_stage_ms=stage_max_ms)
        remaining_stage_ms = int(stage_seconds * 1000)
        result: list[float] = []
        for timeout_ms in attempt_timeouts_ms:
            if remaining_stage_ms <= 0:
                break
            effective_ms = min(timeout_ms, remaining_stage_ms)
            result.append(max(effective_ms / 1000.0, 0.05))
            remaining_stage_ms -= effective_ms
        if not result:
            result.append(max(stage_seconds, 0.05))
        return result

    def _create_tracked_task(self, coro: Awaitable[tuple[Any, float]]) -> asyncio.Task[tuple[Any, float]]:
        task = asyncio.create_task(coro)
        with self._inflight_lock:
            self._inflight_tasks.add(task)

        def _cleanup(done: asyncio.Task[Any]) -> None:
            with self._inflight_lock:
                self._inflight_tasks.discard(done)

        task.add_done_callback(_cleanup)
        return task

    @staticmethod
    async def _cancel_tasks(tasks: list[asyncio.Task[Any]]) -> None:
        if not tasks:
            return
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _close_gemini_clients(self) -> None:
        for client in self._gemini_clients.values():
            raw_client = getattr(client, "_client", None)
            await self._try_close(raw_client)
            aio_client = getattr(raw_client, "aio", None)
            await self._try_close(aio_client)

    async def _try_close(self, obj: Any) -> None:
        if obj is None:
            return
        for attr in ("aclose", "close"):
            fn = getattr(obj, attr, None)
            if not callable(fn):
                continue
            try:
                result = fn()
                if inspect.isawaitable(result):
                    await result
            except Exception:
                pass
            break

    def _metadata_from_outcome(
        self,
        *,
        outcome: RoutedCallOutcome[Any],
        budget_manager: BudgetManager,
        cache_state: str,
    ) -> DegradeMetadata:
        return self._degrade.metadata(
            cache_state=cache_state,
            selected_key=mask_key(outcome.selected_key),
            hedged=outcome.hedged,
            attempt_count=outcome.attempt_count,
            timeout_budget_remaining_ms=budget_manager.remaining_ms(),
        )

    @staticmethod
    def _is_retryable_serp_error(exc: Exception) -> bool:
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return True
        text = str(exc).upper()
        return " 5" in text or "HTTP 5" in text or "STATUS=5" in text

    @staticmethod
    def _is_retryable_gemini_error(exc: Exception) -> bool:
        if isinstance(exc, asyncio.CancelledError):
            return False
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return True
        try:
            from src.iching.filter import _is_retryable_llm_error  # noqa: PLC0415

            if _is_retryable_llm_error(exc):
                return True
        except Exception:
            pass
        text = str(exc).upper()
        return "DEADLINE_EXCEEDED" in text or "DEADLINE EXCEEDED" in text
