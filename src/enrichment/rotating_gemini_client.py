from __future__ import annotations

import itertools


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
        self._clients = [GeminiTextClient(api_key=k, model=model) for k in api_keys]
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

    def _pick(self):  # type: ignore[return]
        idx = next(self._counter) % len(self._clients)
        return self._clients[idx]

    async def complete(self, prompt: str) -> str:
        return await self._pick().complete(prompt)

    async def complete_with_search(self, prompt: str) -> str:
        return await self._pick().complete_with_search(prompt)
