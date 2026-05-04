from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from src.enrichment.provider_mesh.models import DegradeMetadata


@runtime_checkable
class GrokLike(Protocol):
    async def get_latest_model(self) -> str: ...

    async def chat_complete_with_tools(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> str: ...

    async def chat_complete(
        self,
        model: str,
        messages: list[dict[str, Any]],
        search_parameters: dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str: ...


@runtime_checkable
class GeminiLike(Protocol):
    last_metadata: DegradeMetadata | None

    async def complete_with_search(self, prompt: str) -> str: ...

    async def complete(self, prompt: str) -> str: ...


@runtime_checkable
class EnrichmentExtractorLike(Protocol):
    async def extract(self, gathered_data: Any, event: Any) -> Any: ...
