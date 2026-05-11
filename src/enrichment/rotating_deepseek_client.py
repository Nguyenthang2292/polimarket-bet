from __future__ import annotations

import asyncio
import itertools
import os
from typing import Protocol


_SEARCH_HEDGE_DELAY_SECONDS = 5.0


class _DeepSeekClientProtocol(Protocol):
    async def preflight(self) -> None: ...

    async def complete(self, prompt: str) -> str: ...

    async def complete_with_search(self, prompt: str) -> str: ...


class RotatingDeepSeekClient:
    """Round-robin wrapper across multiple DeepSeek API keys."""

    def __init__(
        self,
        api_keys: list[str],
        model: str = "auto",
        *,
        base_url: str = "https://api.deepseek.com",
        flash_model: str = "deepseek-v4-flash",
        pro_model: str = "deepseek-v4-pro",
        timeout: float = 70.0,
    ) -> None:
        from src.enrichment.deepseek_text_client import DeepSeekTextClient

        if not api_keys:
            raise ValueError("RotatingDeepSeekClient requires at least one API key")
        self._clients: list[_DeepSeekClientProtocol] = [
            DeepSeekTextClient(
                api_key=key,
                model=model,
                base_url=base_url,
                flash_model=flash_model,
                pro_model=pro_model,
                timeout=timeout,
            )
            for key in api_keys
        ]
        self._counter = itertools.count()
        self.last_metadata = None

    @classmethod
    def from_key_string(
        cls,
        key_string: str,
        model: str = "auto",
        *,
        base_url: str = "https://api.deepseek.com",
        flash_model: str = "deepseek-v4-flash",
        pro_model: str = "deepseek-v4-pro",
        timeout: float = 70.0,
    ) -> "RotatingDeepSeekClient":
        keys = [key.strip() for key in key_string.split(",") if key.strip()]
        if not keys:
            raise ValueError("DEEPSEEK_API_KEY is empty - at least one key is required")
        return cls(
            api_keys=keys,
            model=model,
            base_url=base_url,
            flash_model=flash_model,
            pro_model=pro_model,
            timeout=timeout,
        )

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

    async def _complete_with_search_hedged(self, prompt: str, clients: list[_DeepSeekClientProtocol]) -> str:
        active_tasks: set[asyncio.Task[str]] = set()
        remaining_clients = list(clients)
        errors: list[Exception] = []

        def _start_next_client() -> bool:
            if not remaining_clients:
                return False
            client = remaining_clients.pop(0)
            active_tasks.add(asyncio.create_task(client.complete_with_search(prompt)))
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
    raw = os.getenv("DEEPSEEK_SEARCH_HEDGE_ENABLED", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}
