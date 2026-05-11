from __future__ import annotations

import logging
import os
from typing import Any

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.enrichment.provider_mesh.models import DegradeMetadata

_log = logging.getLogger(__name__)

_AUTO_MODEL_VALUES = {"", "auto", "latest", "newest"}
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_FLASH_MODEL = "deepseek-v4-flash"
DEFAULT_DEEPSEEK_PRO_MODEL = "deepseek-v4-pro"
_FALLBACK_MODELS = [DEFAULT_DEEPSEEK_FLASH_MODEL, DEFAULT_DEEPSEEK_PRO_MODEL]


class DeepSeekTextClient:
    """OpenAI-compatible DeepSeek client matching the Gemini text client surface."""

    def __init__(
        self,
        api_key: str,
        model: str = "auto",
        *,
        base_url: str = DEFAULT_DEEPSEEK_BASE_URL,
        flash_model: str = DEFAULT_DEEPSEEK_FLASH_MODEL,
        pro_model: str = DEFAULT_DEEPSEEK_PRO_MODEL,
        timeout: float = 70.0,
        client: Any | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY is required")
        self.api_key = api_key
        self.base_url = base_url.strip() or DEFAULT_DEEPSEEK_BASE_URL
        self._requested_model = model.strip()
        self.model = self._requested_model or "auto"
        self._flash_model = flash_model.strip() or DEFAULT_DEEPSEEK_FLASH_MODEL
        self._pro_model = pro_model.strip() or DEFAULT_DEEPSEEK_PRO_MODEL
        self._timeout = float(timeout)
        self._client = client or self._build_client(api_key, base_url=self.base_url, timeout=self._timeout)
        self.last_metadata: "DegradeMetadata | None" = None

    @staticmethod
    def _build_client(api_key: str, *, base_url: str, timeout: float) -> Any:
        try:
            from openai import AsyncOpenAI  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError("openai package is required for DeepSeekTextClient") from exc
        return AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=timeout)

    async def preflight(self) -> None:
        await self._chat_complete(
            "Return exactly: OK",
            model=self._resolve_complete_model(),
            thinking_enabled=False,
            reasoning_effort=None,
            max_tokens=8,
        )

    async def complete(self, prompt: str) -> str:
        return await self._chat_complete(
            prompt,
            model=self._resolve_complete_model(),
            thinking_enabled=False,
            reasoning_effort=None,
        )

    async def complete_with_search(self, prompt: str) -> str:
        # DeepSeek API exposes thinking/tool-calling, but official API docs do
        # not expose the web-search toggle available in the consumer app. Use
        # Pro + thinking for research synthesis and let upstream Serp/Grok or
        # Gemini fallback provide true external search when needed.
        return await self._chat_complete(
            prompt,
            model=self._resolve_search_model(),
            thinking_enabled=_env_flag("DEEPSEEK_SEARCH_THINKING_ENABLED", True),
            reasoning_effort=os.getenv("DEEPSEEK_SEARCH_REASONING_EFFORT", "high").strip() or "high",
        )

    async def _chat_complete(
        self,
        prompt: str,
        *,
        model: str,
        thinking_enabled: bool,
        reasoning_effort: str | None,
        max_tokens: int | None = None,
    ) -> str:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "extra_body": {"thinking": {"type": "enabled" if thinking_enabled else "disabled"}},
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = int(max_tokens)
        if reasoning_effort and thinking_enabled:
            kwargs["reasoning_effort"] = reasoning_effort
        if not thinking_enabled:
            kwargs["temperature"] = float(os.getenv("DEEPSEEK_TEMPERATURE", "0.2"))

        try:
            response = await self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            if self._requested_model.lower() not in _AUTO_MODEL_VALUES or not _is_model_unavailable_error(exc):
                raise
            fallback = self._fallback_model_after(model)
            if fallback is None:
                raise
            _log.warning(
                "deepseek_text_client.model_unavailable model=%s fallback_model=%s error=%s",
                model,
                fallback,
                exc,
            )
            kwargs["model"] = fallback
            response = await self._client.chat.completions.create(**kwargs)

        return self._parse_response(response)

    def _resolve_complete_model(self) -> str:
        if self._requested_model.lower() not in _AUTO_MODEL_VALUES:
            return self._requested_model
        return os.getenv("DEEPSEEK_FLASH_MODEL", self._flash_model).strip() or self._flash_model

    def _resolve_search_model(self) -> str:
        requested = os.getenv("DEEPSEEK_SEARCH_MODEL", "").strip()
        if requested:
            return requested
        if self._requested_model.lower() not in _AUTO_MODEL_VALUES:
            return self._requested_model
        return os.getenv("DEEPSEEK_PRO_MODEL", self._pro_model).strip() or self._pro_model

    def _fallback_model_after(self, model: str) -> str | None:
        for item in _FALLBACK_MODELS:
            if item != model:
                return item
        return None

    @staticmethod
    def _parse_response(response: Any) -> str:
        choices = getattr(response, "choices", None)
        if isinstance(choices, list) and choices:
            message = getattr(choices[0], "message", None)
            content = getattr(message, "content", None)
            if isinstance(content, str) and content.strip():
                return content.strip()
        raise ValueError("DeepSeek response does not contain text content")


def _is_model_unavailable_error(exc: Exception) -> bool:
    text = str(exc).upper()
    return any(marker in text for marker in ("404", "NOT_FOUND", "MODEL_NOT_FOUND", "UNSUPPORTED"))


def _env_flag(name: str, default: bool) -> bool:
    raw = str(os.getenv(name, "")).strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}
