from __future__ import annotations

import logging
from typing import Protocol

from src.enrichment.provider_mesh.models import DegradeMetadata

_log = logging.getLogger(__name__)


class _TextClientProtocol(Protocol):
    last_metadata: DegradeMetadata | None

    async def complete(self, prompt: str) -> str: ...

    async def complete_with_search(self, prompt: str) -> str: ...

    async def preflight(self) -> None: ...


class FallbackLLMClient:
    """Try a primary LLM client and fall back to a secondary client on failure."""

    def __init__(
        self,
        primary: _TextClientProtocol,
        fallback: _TextClientProtocol | None,
        *,
        primary_name: str,
        fallback_name: str,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._primary_name = primary_name
        self._fallback_name = fallback_name
        self.last_metadata: DegradeMetadata | None = None

    async def preflight(self) -> None:
        try:
            await self._primary.preflight()
            self.last_metadata = getattr(self._primary, "last_metadata", None)
        except Exception:
            if self._fallback is None:
                raise
            _log.warning(
                "llm_client.primary_preflight_failed primary=%s fallback=%s",
                self._primary_name,
                self._fallback_name,
                exc_info=True,
            )
            await self._fallback.preflight()
            self.last_metadata = getattr(self._fallback, "last_metadata", None)

    async def complete(self, prompt: str) -> str:
        return await self._call("complete", prompt)

    async def complete_with_search(self, prompt: str) -> str:
        return await self._call("complete_with_search", prompt)

    async def _call(self, method_name: str, prompt: str) -> str:
        method = getattr(self._primary, method_name)
        try:
            result = await method(prompt)
            self.last_metadata = getattr(self._primary, "last_metadata", None)
            return result
        except Exception:
            if self._fallback is None:
                raise
            _log.warning(
                "llm_client.primary_failed primary=%s fallback=%s method=%s",
                self._primary_name,
                self._fallback_name,
                method_name,
                exc_info=True,
            )
            fallback_method = getattr(self._fallback, method_name)
            result = await fallback_method(prompt)
            self.last_metadata = getattr(self._fallback, "last_metadata", None)
            return result
