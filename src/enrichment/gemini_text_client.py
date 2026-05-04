from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, cast

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.enrichment.provider_mesh.models import DegradeMetadata

_log = logging.getLogger(__name__)


_AUTO_MODEL_VALUES = {"", "auto", "latest"}
_SEARCH_AUTO_MODEL = "gemini-3.1-pro-preview"

# Fallback models thử lần lượt từ mới nhất → cũ nhất khi model hiện tại không khả dụng.
_FALLBACK_MODELS = [
    "gemini-3.1-pro-preview",
    "gemini-3-pro-preview",
    "gemini-3-flash-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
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
        self._owns_transport_client = client is None
        self._async_transport_fallback_active = False
        self._client = client or self._build_client(api_key)
        self._resolved_model: str | None = None
        self._resolved_search_model: str | None = None
        # NOTE: Lock được tạo lazily bên trong async context, KHÔNG tạo tại __init__.
        # asyncio.Lock() tạo ở init bị bind với event loop đầu tiên; khi loop đó
        # đóng (asyncio.run() kết thúc) và lần analyze tiếp theo mở loop mới,
        # lock cũ báo "Event loop is closed".
        self._resolve_lock: asyncio.Lock | None = None
        # Metadata used by enrichment/data gatherer to surface degraded state
        # Use a runtime-agnostic default to avoid circular imports; typing
        # will expose the real type during static analysis.
        self.last_metadata: "DegradeMetadata | None" = None

    def _get_or_create_lock(self) -> asyncio.Lock:
        """Trả về lock, tạo mới nếu chưa có hoặc bị stale từ event loop cũ.

        asyncio.Lock() không nên được tạo ở __init__ vì mỗi asyncio.run() tạo
        một event loop mới; lock từ loop trước sẽ báo 'Event loop is closed'.
        Tạo lazily trong async context đảm bảo lock luôn thuộc loop đang chạy.
        """
        lock = self._resolve_lock
        if lock is not None:
            # Trong Python < 3.10 Lock lưu loop nội bộ; kiểm tra để tránh dùng lock cũ.
            stored_loop = getattr(lock, "_loop", None)
            if stored_loop is not None and stored_loop.is_closed():
                lock = None
        if lock is None:
            lock = asyncio.Lock()
            self._resolve_lock = lock
        return lock

    @staticmethod
    def _build_client(api_key: str, *, force_httpx_async: bool = False) -> Any:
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

        http_options_kwargs: dict[str, Any] = {"timeout": 70_000}
        if force_httpx_async:
            try:
                import httpx
            except ImportError as exc:
                raise ImportError(
                    "httpx package is required for GeminiTextClient async transport fallback",
                ) from exc
            http_options_kwargs["httpxAsyncClient"] = httpx.AsyncClient(trust_env=True)

        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(**http_options_kwargs),
        )

    async def complete(self, prompt: str) -> str:
        response = await self._generate_content(prompt)
        return self._parse_response(response)

    async def complete_with_search(self, prompt: str) -> str:
        search_model = await self._resolve_search_model_name()
        response = await self._generate_content(
            prompt,
            config=self._build_google_search_config(),
            model_override=search_model,
        )
        return self._parse_response(response)

    async def preflight(self) -> None:
        """Validate fallback API readiness without generating content."""
        requested_model = self._requested_model.lower()
        async with self._get_or_create_lock():
            if requested_model in _AUTO_MODEL_VALUES:
                self._resolved_model = await self._discover_latest_model()
                self.model = self._resolved_model
                if self._resolved_search_model is None:
                    self._resolved_search_model = _SEARCH_AUTO_MODEL
                return

            await self._assert_model_available(self._requested_model)
            self._resolved_model = self._requested_model
            self._resolved_search_model = self._requested_model
            self.model = self._resolved_model

    async def _generate_content(
        self,
        prompt: str,
        *,
        config: Any | None = None,
        model_override: str | None = None,
    ) -> Any:
        model = model_override or await self._resolve_model_name()
        kwargs: dict[str, Any] = {
            "model": model,
            "contents": prompt,
        }
        if config is not None:
            kwargs["config"] = config
        try:
            return await self._client.aio.models.generate_content(**kwargs)
        except Exception as exc:
            if self._should_retry_with_async_transport_fallback(exc):
                _log.warning(
                    "Gemini aiohttp DNS failure detected. Retrying with async httpx fallback."
                )
                previous_client = self._client
                self._client = self._build_client(self.api_key, force_httpx_async=True)
                self._async_transport_fallback_active = True
                await self._close_client_quietly(previous_client)
                try:
                    return await self._client.aio.models.generate_content(**kwargs)
                except Exception as retry_exc:
                    exc = retry_exc
            if self._should_retry_with_client_rebuild(exc):
                _log.warning(
                    "Gemini async transport became stale. Rebuilding client and retrying once."
                )
                previous_client = self._client
                self._client = self._build_client(
                    self.api_key,
                    force_httpx_async=self._async_transport_fallback_active,
                )
                await self._close_client_quietly(previous_client)
                try:
                    return await self._client.aio.models.generate_content(**kwargs)
                except Exception as retry_exc:
                    exc = retry_exc
            if not self._is_model_not_found_error(exc):
                raise
            # Thử lần lượt từ mới nhất → cũ nhất, bỏ qua model vừa fail.
            remaining = [m for m in _FALLBACK_MODELS if m != model]
            last_exc: Exception = exc
            failed = model
            for fallback in remaining:
                _log.warning(
                    "Gemini model '%s' không khả dụng. Thử fallback: '%s'.",
                    failed,
                    fallback,
                )
                async with self._get_or_create_lock():
                    if model_override is None:
                        self._resolved_model = fallback
                        self.model = fallback
                    elif self._requested_model.lower() in _AUTO_MODEL_VALUES:
                        self._resolved_search_model = fallback
                kwargs["model"] = fallback
                try:
                    return await self._client.aio.models.generate_content(**kwargs)
                except Exception as inner_exc:
                    if not self._is_model_not_found_error(inner_exc):
                        raise
                    last_exc = inner_exc
                    failed = fallback
            raise last_exc

    async def _resolve_model_name(self) -> str:
        if self._resolved_model is not None:
            return self._resolved_model

        requested_model = self._requested_model.lower()
        if requested_model not in _AUTO_MODEL_VALUES:
            self._resolved_model = self._requested_model
            self.model = self._resolved_model
            return self._resolved_model

        # Dùng lock để tránh race condition: nhiều coroutine cùng gọi models.list() lúc khởi động.
        async with self._get_or_create_lock():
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

    async def _resolve_search_model_name(self) -> str:
        if self._resolved_search_model is not None:
            return self._resolved_search_model

        requested_model = self._requested_model.lower()
        if requested_model not in _AUTO_MODEL_VALUES:
            self._resolved_search_model = self._requested_model
            return self._resolved_search_model

        async with self._get_or_create_lock():
            if self._resolved_search_model is not None:
                return self._resolved_search_model

            self._resolved_search_model = _SEARCH_AUTO_MODEL
            return self._resolved_search_model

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

    async def _assert_model_available(self, requested_model: str) -> None:
        requested = requested_model.strip()
        requested_short = requested.rsplit("/", maxsplit=1)[-1]
        pager = await self._client.aio.models.list()
        async for item in pager:
            name = getattr(item, "name", None)
            if not isinstance(name, str):
                continue
            model_name = name.rsplit("/", maxsplit=1)[-1]
            if requested not in (name, model_name) and requested_short != model_name:
                continue
            if not self._supports_generate_content(item):
                raise ValueError(
                    f"Gemini model '{requested_model}' does not support generateContent"
                )
            return

        raise ValueError(
            f"Gemini model '{requested_model}' was not returned by models.list()"
        )

    @staticmethod
    def _is_model_not_found_error(exc: Exception) -> bool:
        """True khi API trả 404 / NOT_FOUND cho model name — thường xảy ra khi
        models.list() trả về model chưa có trên API version đang dùng."""
        text = str(exc).upper()
        return "404" in text or "NOT_FOUND" in text

    def _should_retry_with_async_transport_fallback(self, exc: Exception) -> bool:
        if self._async_transport_fallback_active or not self._owns_transport_client:
            return False
        class_name = type(exc).__name__
        if class_name == "ClientConnectorDNSError":
            return True
        text = str(exc)
        dns_markers = (
            "Could not contact DNS servers",
            "Temporary failure in name resolution",
            "Name or service not known",
            "nodename nor servname provided",
        )
        return any(marker in text for marker in dns_markers)

    def _should_retry_with_client_rebuild(self, exc: Exception) -> bool:
        if not self._owns_transport_client:
            return False
        return "Event loop is closed" in str(exc)

    @staticmethod
    async def _close_client_quietly(client: Any) -> None:
        aclose = getattr(client, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:
                _log.debug("Gemini client aclose() failed during transport fallback cleanup", exc_info=True)
            return
        close = getattr(client, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                _log.debug("Gemini client close() failed during transport fallback cleanup", exc_info=True)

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

