from __future__ import annotations

import asyncio
import itertools
import os
from typing import Protocol


_SEARCH_HEDGE_DELAY_SECONDS = 5.0


class _GeminiClientProtocol(Protocol):
    async def preflight(self) -> None: ...

    async def complete(self, prompt: str) -> str: ...

    async def complete_with_search(self, prompt: str) -> str: ...


class RotatingGeminiClient:
    """Round-robin wrapper across multiple GeminiTextClient instances.

    Distributes concurrent calls (e.g. parallel i-ching RAG steps) across
    multiple API keys to avoid per-key rate limits.

    Usage — single entry point for both single and multi-key scenarios::

        client = RotatingGeminiClient.from_key_string(
            "key1,key2,key3", model="auto"
        )
        response = await client.complete(prompt)
    """

    def __init__(self, api_keys: list[str], model: str = "auto") -> None:
        from src.enrichment.gemini_text_client import GeminiTextClient

        if not api_keys:
            raise ValueError("RotatingGeminiClient requires at least one API key")
        self._clients: list[_GeminiClientProtocol] = [
            GeminiTextClient(api_key=k, model=model) for k in api_keys
        ]
        self._counter = itertools.count()

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def from_key_string(cls, key_string: str, model: str = "auto") -> RotatingGeminiClient:
        """Parse a comma-separated key string and return a client instance.

        Works transparently for both single-key and multi-key configs::

            GEMINI_TEXT_API_KEY=key1            # single key — 1 client
            GEMINI_TEXT_API_KEY=key1,key2,key3  # rotation — 3 clients
        """
        keys = [k.strip() for k in key_string.split(",") if k.strip()]
        if not keys:
            raise ValueError("GEMINI_TEXT_API_KEY is empty — at least one key is required")
        return cls(api_keys=keys, model=model)

    # ------------------------------------------------------------------
    # LLMClient protocol — mirrors GeminiTextClient public interface
    # ------------------------------------------------------------------

    def _pick_index(self) -> int:
        return next(self._counter) % len(self._clients)

    def _pick(self):  # type: ignore[return]
        return self._clients[self._pick_index()]

    def _ordered_clients(self):  # type: ignore[return]
        start_idx = self._pick_index()
        return [
            self._clients[(start_idx + offset) % len(self._clients)]
            for offset in range(len(self._clients))
        ]

    async def preflight(self) -> None:
        await asyncio.gather(*(client.preflight() for client in self._clients))

    async def complete(self, prompt: str) -> str:
        return await self._pick().complete(prompt)

    async def complete_with_search(self, prompt: str) -> str:
        ordered_clients = self._ordered_clients()
        if len(ordered_clients) == 1:
            return await ordered_clients[0].complete_with_search(prompt)
        if not _search_hedge_enabled():
            return await ordered_clients[0].complete_with_search(prompt)
        return await self._complete_with_search_hedged(prompt, ordered_clients)

    async def _complete_with_search_hedged(self, prompt: str, clients: list[_GeminiClientProtocol]) -> str:
        active_tasks: set[asyncio.Task[str]] = set()
        remaining_clients = list(clients)
        errors: list[Exception] = []

        def _start_next_client() -> bool:
            if not remaining_clients:
                return False
            client = remaining_clients.pop(0)
            task = asyncio.create_task(client.complete_with_search(prompt))
            active_tasks.add(task)
            return True

        _start_next_client()
        try:
            done, pending = await asyncio.wait(active_tasks, timeout=_SEARCH_HEDGE_DELAY_SECONDS)
            active_tasks = set(pending)
            for task in done:
                try:
                    return task.result()
                except Exception as exc:
                    errors.append(exc)

            if not active_tasks:
                if not _start_next_client():
                    raise errors[-1]
            else:
                _start_next_client()

            while active_tasks:
                done, pending = await asyncio.wait(active_tasks, return_when=asyncio.FIRST_COMPLETED)
                active_tasks = set(pending)
                for task in done:
                    try:
                        return task.result()
                    except Exception as exc:
                        errors.append(exc)
                        _start_next_client()

            raise errors[-1]
        finally:
            for task in active_tasks:
                task.cancel()
            if active_tasks:
                await asyncio.gather(*active_tasks, return_exceptions=True)


def _search_hedge_enabled() -> bool:
    raw = os.getenv("GEMINI_SEARCH_HEDGE_ENABLED", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}
