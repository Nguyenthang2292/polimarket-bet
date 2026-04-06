from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, cast

_log = logging.getLogger(__name__)


_AUTO_MODEL_VALUES = {"", "auto", "latest"}

# Fallback models dùng khi auto-discovery (models.list) thất bại (timeout, firewall, v.v.)
_FALLBACK_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-flash-latest",
]


class GeminiTextClient:
    """Text-only Gemini client with a minimal surface area."""

    def __init__(
        self,
        api_key: str,
        model: str = "auto",
        client: Any | None = None,
    ):
        self.api_key = api_key
        self._requested_model = model.strip()
        self.model = self._requested_model or "auto"
        self._client = client or self._build_client(api_key)
        self._resolved_model: str | None = None
        self._resolve_lock = asyncio.Lock()

    @staticmethod
    def _build_client(api_key: str) -> Any:
        try:
            from google import genai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "google-genai package is required for GeminiTextClient",
            ) from exc
        try:
            from google.genai import types  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "google-genai package is required for GeminiTextClient",
            ) from exc

        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=70_000),
        )

    async def complete(self, prompt: str) -> str:
        response = await self._generate_content(prompt)
        return self._parse_response(response)

    async def complete_with_search(self, prompt: str) -> str:
        response = await self._generate_content(
            prompt,
            config=self._build_google_search_config(),
        )
        return self._parse_response(response)

    async def _generate_content(self, prompt: str, *, config: Any | None = None) -> Any:
        model = await self._resolve_model_name()
        kwargs: dict[str, Any] = {
            "model": model,
            "contents": prompt,
        }
        if config is not None:
            kwargs["config"] = config
        try:
            return await self._client.aio.models.generate_content(**kwargs)
        except Exception as exc:
            # Model đã được discover nhưng không khả dụng trên API version hiện tại (404 NOT_FOUND).
            # Reset về fallback model và thử lại một lần.
            if self._is_model_not_found_error(exc) and model != _FALLBACK_MODELS[0]:
                fallback = _FALLBACK_MODELS[0]
                _log.warning(
                    "Gemini model '%s' không khả dụng (%s). Retry với fallback: '%s'.",
                    model,
                    exc,
                    fallback,
                )
                async with self._resolve_lock:
                    self._resolved_model = fallback
                    self.model = fallback
                kwargs["model"] = fallback
                return await self._client.aio.models.generate_content(**kwargs)
            raise

    async def _resolve_model_name(self) -> str:
        if self._resolved_model is not None:
            return self._resolved_model

        requested_model = self._requested_model.lower()
        if requested_model not in _AUTO_MODEL_VALUES:
            self._resolved_model = self._requested_model
            self.model = self._resolved_model
            return self._resolved_model

        # Dùng lock để tránh race condition: nhiều coroutine cùng gọi models.list() lúc khởi động.
        async with self._resolve_lock:
            # Double-check sau khi giành được lock
            if self._resolved_model is not None:
                return self._resolved_model

            # Auto-discovery: nếu models.list() thất bại (timeout, firewall), fallback ngay
            try:
                self._resolved_model = await self._discover_latest_model()
            except Exception as exc:
                self._resolved_model = _FALLBACK_MODELS[0]
                _log.warning(
                    "Auto-discovery Gemini model thất bại (%s). "
                    "Dùng fallback: %s",
                    exc,
                    self._resolved_model,
                )

            self.model = self._resolved_model
            return self._resolved_model

    async def _discover_latest_model(self) -> str:
        candidates: list[str] = []
        pager = await self._client.aio.models.list()
        async for item in pager:
            name = getattr(item, "name", None)
            if not isinstance(name, str):
                continue

            model_name = name.rsplit("/", maxsplit=1)[-1]
            if not re.match(r"^gemini-\d", model_name):
                continue
            if not self._supports_generate_content(item):
                continue

            candidates.append(model_name)

        if not candidates:
            raise ValueError(
                "Unable to discover a Gemini text-generation model from API. "
                "Set GEMINI_TEXT_MODEL to an explicit model name.",
            )

        return max(candidates, key=self._model_rank)

    @staticmethod
    def _is_model_not_found_error(exc: Exception) -> bool:
        """True khi API trả 404 / NOT_FOUND cho model name — thường xảy ra khi
        models.list() trả về model chưa có trên API version đang dùng."""
        text = str(exc).upper()
        return "404" in text or "NOT_FOUND" in text

    @staticmethod
    def _build_google_search_config() -> Any:
        try:
            from google.genai import types  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "google-genai package is required for Gemini Google Search grounding",
            ) from exc

        return types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
        )

    @staticmethod
    def _supports_generate_content(model: Any) -> bool:
        methods = getattr(model, "supported_generation_methods", None)
        if methods is None:
            methods = getattr(model, "supportedGenerationMethods", None)

        if not isinstance(methods, list):
            return True

        normalized = {str(method).strip().lower() for method in cast(list[Any], methods)}
        return "generatecontent" in normalized

    @staticmethod
    def _model_rank(model_name: str) -> tuple[int, ...]:
        numbers = tuple(int(token) for token in re.findall(r"\d+", model_name))
        if not numbers:
            return (0,)

        model_lower = model_name.lower()
        preview_bonus = 1 if any(token in model_lower for token in ("preview", "exp", "experimental")) else 0
        return numbers + (preview_bonus,)

    def _parse_response(self, response: Any) -> str:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip()

        candidates = getattr(response, "candidates", None)
        if isinstance(candidates, list):
            parts: list[str] = []
            for candidate in cast(list[Any], candidates):
                content = getattr(candidate, "content", None)
                candidate_parts = getattr(content, "parts", None)
                if not isinstance(candidate_parts, list):
                    continue
                for part in cast(list[Any], candidate_parts):
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text.strip())
            if parts:
                return "\n".join(parts)

        raise ValueError("Gemini response does not contain text content")
