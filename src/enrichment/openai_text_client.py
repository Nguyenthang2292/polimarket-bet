from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

_log = logging.getLogger(__name__)

_AUTO_MODEL_VALUES = {"", "auto", "latest"}

# Fallback chain: newest → oldest (khi auto-discovery thất bại)
_FALLBACK_MODELS = [
    "gpt-4o",
    "gpt-4-turbo",
    "gpt-4",
    "gpt-3.5-turbo",
]


class OpenAITextClient:
    """Text-only OpenAI client with the same async interface as GeminiTextClient.

    Usage::

        client = OpenAITextClient(api_key="sk-...")
        result = await client.complete("Luận đoán quẻ này ...")
        print(client.model)   # tên model thực sự đã dùng
    """

    def __init__(
        self,
        api_key: str,
        model: str = "auto",
        client: Any | None = None,
    ) -> None:
        self.api_key = api_key
        self._requested_model = model.strip()
        self.model = self._requested_model or "auto"
        self._client: Any = client or self._build_client(api_key)
        self._resolved_model: str | None = None

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    @staticmethod
    def _build_client(api_key: str) -> Any:
        try:
            from openai import OpenAI  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "openai package is required: pip install openai"
            ) from exc
        return OpenAI(api_key=api_key)

    # ------------------------------------------------------------------
    # Public API (mirrors GeminiTextClient)
    # ------------------------------------------------------------------

    async def complete(self, prompt: str) -> str:
        model = await self._resolve_model_name()
        response: Any = await asyncio.to_thread(
            self._client.chat.completions.create,
            model=model,
            messages=[{"role": "user", "content": prompt}],
        )
        return self._parse_response(response)

    # ------------------------------------------------------------------
    # Model resolution
    # ------------------------------------------------------------------

    async def _resolve_model_name(self) -> str:
        if self._resolved_model is not None:
            return self._resolved_model

        requested = self._requested_model.lower()
        if requested not in _AUTO_MODEL_VALUES:
            self._resolved_model = self._requested_model
            self.model = self._resolved_model
            return self._resolved_model

        # Auto-discovery via models.list()
        try:
            self._resolved_model = await asyncio.to_thread(self._discover_latest_model)
        except Exception as exc:
            self._resolved_model = _FALLBACK_MODELS[0]
            _log.warning(
                "Auto-discovery OpenAI model thất bại (%s). Dùng fallback: %s",
                exc,
                self._resolved_model,
            )

        self.model = self._resolved_model
        return self._resolved_model

    def _discover_latest_model(self) -> str:
        """Gọi models.list() để chọn GPT tốt nhất hỗ trợ chat completion."""
        try:
            all_models = list(self._client.models.list())
        except Exception as exc:
            raise RuntimeError(f"models.list() thất bại: {exc}") from exc

        candidates: list[str] = []
        for item in all_models:
            name: str = getattr(item, "id", "") or ""
            if not re.match(r"^gpt-", name):
                continue
            # Bỏ qua instruct / embedding / dall-e / whisper
            if any(x in name for x in ("instruct", "embed", "dall", "whisper", "tts", "vision")):
                continue
            candidates.append(name)

        if not candidates:
            raise ValueError("Không tìm thấy GPT chat-completion model nào trong API.")

        return max(candidates, key=self._model_rank)

    @staticmethod
    def _model_rank(name: str) -> tuple[int, ...]:
        """Ưu tiên số version cao hơn, rồi preview/turbo > base."""
        numbers = tuple(int(t) for t in re.findall(r"\d+", name))
        bonus = 1 if any(t in name for t in ("turbo", "preview", "o")) else 0
        return numbers + (bonus,)

    # ------------------------------------------------------------------
    # Response parsing
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_response(response: Any) -> str:
        try:
            text: str = response.choices[0].message.content or ""
            if text.strip():
                return text.strip()
        except (AttributeError, IndexError):
            pass
        raise ValueError("OpenAI response does not contain text content")
