from __future__ import annotations

import asyncio
import time
from typing import Any, cast

import httpx
import structlog

from src.enrichment.exceptions import (
    GrokAPIError,
    GrokAuthError,
    GrokModelNotFoundError,
    GrokRateLimitError,
    GrokServerError,
    GrokTimeoutError,
)

logger = structlog.get_logger()


class GrokClient:
    BASE_URL = "https://api.x.ai"
    MODEL_CACHE_TTL = 3600

    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        timeout: float = 15.0,
        max_retries: int = 3,
        model_cache_ttl: int = MODEL_CACHE_TTL,
    ):
        self.api_key = api_key
        self.base_url = (base_url or self.BASE_URL).rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.model_cache_ttl = model_cache_ttl
        self._cached_models: list[str] = []
        self._cache_expires_at: float = 0.0

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _is_model_cache_valid(self) -> bool:
        return bool(self._cached_models) and time.time() < self._cache_expires_at

    async def get_model_list(self) -> list[str]:
        if self._is_model_cache_valid():
            return list(self._cached_models)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.get(
                    f"{self.base_url}/v1/models",
                    headers=self._headers(),
                )
            except httpx.TimeoutException as exc:
                raise GrokTimeoutError("Timeout while fetching Grok model list") from exc
            except httpx.HTTPError as exc:
                raise GrokAPIError(f"Failed to fetch Grok model list: {exc}") from exc

        self._raise_for_response_error(response=response)

        payload_obj = response.json()
        if not isinstance(payload_obj, dict):
            raise GrokAPIError("Invalid /v1/models payload from Grok API")

        payload_dict = cast(dict[str, object], payload_obj)
        payload = payload_dict
        raw_models_obj = payload.get("data")
        if raw_models_obj is None:
            raw_models_obj = payload_dict
        if not isinstance(raw_models_obj, list):
            raise GrokAPIError("Invalid /v1/models payload from Grok API")

        raw_models = cast(list[object], raw_models_obj)

        parsed_models: list[tuple[str, int]] = []
        for item_obj in raw_models:
            if not isinstance(item_obj, dict):
                continue
            item = cast(dict[str, object], item_obj)
            model_id = item.get("id")
            if not isinstance(model_id, str) or not model_id.strip():
                continue
            created_value = item.get("created", 0)
            if isinstance(created_value, int):
                created_ts = created_value
            elif isinstance(created_value, float):
                created_ts = int(created_value)
            elif isinstance(created_value, (str, bytes, bytearray)):
                try:
                    created_ts = int(created_value)
                except (TypeError, ValueError):
                    created_ts = 0
            else:
                created_ts = 0
            parsed_models.append((model_id.strip(), created_ts))

        parsed_models.sort(key=lambda entry: entry[1], reverse=True)
        models: list[str] = []
        seen: set[str] = set()
        for model_id, _ in parsed_models:
            if model_id in seen:
                continue
            seen.add(model_id)
            models.append(model_id)

        if not models:
            raise GrokModelNotFoundError("No Grok models returned by /v1/models")

        self._cached_models = models
        self._cache_expires_at = time.time() + self.model_cache_ttl
        return list(models)

    async def get_latest_model(self) -> str:
        models = await self.get_model_list()
        if not models:
            raise GrokModelNotFoundError("No Grok model available")
        return models[0]

    async def chat_complete(
        self,
        model: str,
        messages: list[dict[str, Any]],
        search_parameters: dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str:
        """Standard chat completions (no web search). Use chat_complete_with_tools for search."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }
        if response_format is not None:
            payload["response_format"] = response_format

        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/v1/chat/completions",
                        headers=self._headers(),
                        json=payload,
                    )
            except httpx.TimeoutException as exc:
                if attempt < self.max_retries:
                    await asyncio.sleep(2**attempt)
                    continue
                raise GrokTimeoutError("Grok chat completion timed out after retries") from exc
            except httpx.HTTPError as exc:
                if attempt < self.max_retries:
                    await asyncio.sleep(2**attempt)
                    continue
                raise GrokAPIError(f"Grok chat completion failed: {exc}") from exc

            if response.status_code >= 500:
                if attempt < self.max_retries:
                    logger.warning(
                        "grok.server_retry",
                        status_code=response.status_code,
                        attempt=attempt + 1,
                    )
                    await asyncio.sleep(2**attempt)
                    continue
                raise GrokServerError(
                    f"Grok server error {response.status_code}: {response.text[:300]}",
                )

            self._raise_for_response_error(response=response, model=model)
            return self._extract_message_content(response.json())

        raise GrokAPIError("Unexpected retry exhaustion in chat_complete")

    async def chat_complete_with_tools(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> str:
        """Call /v1/responses (Agent Tools API) with web_search / x_search tools.

        This replaces the deprecated `search_parameters` on /v1/chat/completions.
        """
        payload: dict[str, Any] = {
            "model": model,
            "input": messages,
        }
        if tools:
            payload["tools"] = tools

        # Web/X search can take significantly longer than plain completions.
        search_timeout = max(self.timeout, 60.0)
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=search_timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/v1/responses",
                        headers=self._headers(),
                        json=payload,
                    )
            except httpx.TimeoutException as exc:
                if attempt < self.max_retries:
                    await asyncio.sleep(2**attempt)
                    continue
                raise GrokTimeoutError("Grok responses timed out after retries") from exc
            except httpx.HTTPError as exc:
                if attempt < self.max_retries:
                    await asyncio.sleep(2**attempt)
                    continue
                raise GrokAPIError(f"Grok responses failed: {exc}") from exc

            if response.status_code >= 500:
                if attempt < self.max_retries:
                    logger.warning(
                        "grok.server_retry",
                        status_code=response.status_code,
                        attempt=attempt + 1,
                    )
                    await asyncio.sleep(2**attempt)
                    continue
                raise GrokServerError(
                    f"Grok server error {response.status_code}: {response.text[:300]}",
                )

            self._raise_for_response_error(response=response, model=model)
            return self._extract_responses_content(response.json())

        raise GrokAPIError("Unexpected retry exhaustion in chat_complete_with_tools")

    @staticmethod
    def _extract_message_content(payload: dict[str, Any]) -> str:
        choices_obj = payload.get("choices")
        if not isinstance(choices_obj, list) or not choices_obj:
            raise GrokAPIError("Grok response missing choices")

        choices = cast(list[object], choices_obj)
        first_choice_obj = choices[0]
        if not isinstance(first_choice_obj, dict):
            raise GrokAPIError("Grok response has malformed choice payload")
        first_choice = cast(dict[str, object], first_choice_obj)

        message_obj = first_choice.get("message", {})
        if not isinstance(message_obj, dict):
            raise GrokAPIError("Grok response missing message payload")
        message = cast(dict[str, object], message_obj)

        content_obj = message.get("content")
        if isinstance(content_obj, str) and content_obj.strip():
            return content_obj.strip()

        if isinstance(content_obj, list):
            parts: list[str] = []
            content_parts = cast(list[object], content_obj)
            for part_obj in content_parts:
                if not isinstance(part_obj, dict):
                    continue
                part = cast(dict[str, object], part_obj)
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
            if parts:
                return "\n".join(parts)

        raise GrokAPIError("Grok response does not include message content")

    @staticmethod
    def _extract_responses_content(payload: dict[str, Any]) -> str:
        """Extract text content from the /v1/responses API payload."""
        # Convenience shortcut returned by some xAI response shapes
        top_level_text = payload.get("output_text")
        if isinstance(top_level_text, str) and top_level_text.strip():
            return top_level_text.strip()

        # Standard shape: output is a list of items (messages + tool call records)
        output_obj = payload.get("output")
        if isinstance(output_obj, list):
            parts: list[str] = []
            output = cast(list[object], output_obj)
            for item_obj in output:
                if not isinstance(item_obj, dict):
                    continue
                item = cast(dict[str, object], item_obj)
                # Message items have a 'content' list of content blocks
                content_blocks_obj = item.get("content")
                if isinstance(content_blocks_obj, list):
                    content_blocks = cast(list[object], content_blocks_obj)
                    for block_obj in content_blocks:
                        if not isinstance(block_obj, dict):
                            continue
                        block = cast(dict[str, object], block_obj)
                        if block.get("type") == "output_text":
                            text = block.get("text", "")
                            if isinstance(text, str) and text.strip():
                                parts.append(text.strip())
                # Fallback: direct text field on the item itself
                else:
                    fallback_text = item.get("text")
                    if isinstance(fallback_text, str) and fallback_text.strip():
                        parts.append(fallback_text.strip())
            if parts:
                return "\n".join(parts)

        raise GrokAPIError("Grok /v1/responses did not return any text content")

    def _raise_for_response_error(self, response: httpx.Response, model: str | None = None) -> None:
        status = response.status_code
        detail = response.text[:300]
        if status in (401, 403):
            raise GrokAuthError(f"Grok auth failed ({status}): {detail}")
        if status == 404:
            if model:
                raise GrokModelNotFoundError(f"Grok model not found: {model}")
            raise GrokModelNotFoundError(f"Grok endpoint not found (404): {detail}")
        if status == 429:
            raise GrokRateLimitError(f"Grok rate limit hit: {detail}")
        if status >= 500:
            raise GrokServerError(f"Grok server error {status}: {detail}")
        if status == 402:
            raise GrokAPIError(f"Grok credits exhausted - insufficient credits ({status}): {detail}")
        if status >= 400:
            raise GrokAPIError(f"Grok API error {status}: {detail}")
