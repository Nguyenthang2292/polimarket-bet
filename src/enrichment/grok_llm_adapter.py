from __future__ import annotations

from src.enrichment.grok_client import GrokClient


class GrokLLMAdapter:
    """Adapt GrokClient to the I-Ching LLMClient protocol with cached model resolution."""

    def __init__(self, grok_client: GrokClient) -> None:
        self._client = grok_client
        self._model: str | None = None

    async def complete(self, prompt: str) -> str:
        if self._model is None:
            self._model = await self._client.get_latest_model()
        return await self._client.chat_complete(
            model=self._model,
            messages=[{"role": "user", "content": prompt}],
        )
