from __future__ import annotations

import itertools
import logging
import os
from typing import Any, Literal

from src.hermes_orchestrator.gemini_reasoner import GeminiReasoner

_LOGGER = logging.getLogger(__name__)

AUTO_MODEL_VALUES = {"", "auto", "latest", "newest"}
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-pro"
DEEPSEEK_MODEL_FALLBACKS = ["deepseek-v4-pro", "deepseek-v4-flash"]


class DeepSeekReasoner(GeminiReasoner):
    """Hermes reasoner using DeepSeek V4 first, with optional Gemini fallback."""

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        *,
        api_keys: list[str] | None = None,
        base_url: str | None = None,
        client: Any | None = None,
        fallback_reasoner: GeminiReasoner | None = None,
        target: Literal["multi_agent", "btc_auto", "live_trading"] = "multi_agent",
    ) -> None:
        keys = [key.strip() for key in (api_keys or []) if key.strip()]
        if api_key.strip():
            keys.insert(0, api_key.strip())
        deduped_keys = list(dict.fromkeys(keys))
        if not deduped_keys and client is None:
            raise ValueError("DEEPSEEK_API_KEY is required")

        self._client_is_injected = client is not None
        self._clients = [client] if client is not None else [
            self._build_client(
                key,
                base_url=(base_url or os.getenv("DEEPSEEK_BASE_URL") or DEFAULT_DEEPSEEK_BASE_URL),
            )
            for key in deduped_keys
        ]
        self._counter = itertools.count()
        self._fallback_reasoner = fallback_reasoner
        requested_model = (
            model
            if model is not None
            else os.getenv("HERMES_ORCHESTRATOR_DEEPSEEK_MODEL")
            or os.getenv("DEEPSEEK_PRO_MODEL")
            or DEFAULT_DEEPSEEK_MODEL
        )
        self._requested_model = requested_model.strip()
        self._model = self._requested_model or DEFAULT_DEEPSEEK_MODEL
        self._resolved_model: str | None = None
        self._resolve_lock = None
        self._target = target

    async def propose_patch(self, perf: Any, ctx: Any, current_config: dict[str, Any]) -> dict[str, Any]:
        try:
            return await super().propose_patch(perf, ctx, current_config)
        except Exception:
            if self._fallback_reasoner is None:
                raise
            _LOGGER.warning(
                "deepseek_reasoner.primary_failed_falling_back provider=deepseek fallback=gemini",
                exc_info=True,
            )
            return await self._fallback_reasoner.propose_patch(perf, ctx, current_config)

    async def _generate_content(self, *, prompt: str, system_prompt: str, model: str) -> Any:
        client = self._pick_client()
        try:
            _LOGGER.info(
                "deepseek_api_call.started provider=deepseek operation=orchestrator_propose_patch call_source=hermes model=%s",
                model,
            )
            return await self._create_completion(client, prompt=prompt, system_prompt=system_prompt, model=model)
        except Exception as exc:
            if self._requested_model.lower() not in AUTO_MODEL_VALUES or not self._is_model_unavailable_error(exc):
                raise

            last_exc: Exception = exc
            for fallback in [item for item in DEEPSEEK_MODEL_FALLBACKS if item != model]:
                _LOGGER.warning(
                    "deepseek_reasoner.model_unavailable model=%s fallback_model=%s error=%s",
                    model,
                    fallback,
                    last_exc,
                )
                self._resolved_model = fallback
                self._model = fallback
                try:
                    return await self._create_completion(
                        self._pick_client(),
                        prompt=prompt,
                        system_prompt=system_prompt,
                        model=fallback,
                    )
                except Exception as fallback_exc:
                    if not self._is_model_unavailable_error(fallback_exc):
                        raise
                    last_exc = fallback_exc
            raise last_exc

    async def _create_completion(self, client: Any, *, prompt: str, system_prompt: str, model: str) -> Any:
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            stream=False,
            reasoning_effort=os.getenv("HERMES_ORCHESTRATOR_DEEPSEEK_REASONING_EFFORT", "high").strip() or "high",
            extra_body={"thinking": {"type": "enabled"}},
        )
        content = response.choices[0].message.content
        return _DeepSeekResponse(text=content or "")

    @staticmethod
    def _build_client(api_key: str, *, base_url: str) -> Any:
        try:
            from openai import AsyncOpenAI  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError("openai package is required for DeepSeekReasoner") from exc
        return AsyncOpenAI(api_key=api_key, base_url=base_url)

    async def _resolve_model_name(self) -> str:
        if self._resolved_model is not None:
            return self._resolved_model
        if self._requested_model.lower() not in AUTO_MODEL_VALUES:
            self._resolved_model = self._requested_model
        else:
            self._resolved_model = DEFAULT_DEEPSEEK_MODEL
        self._model = self._resolved_model
        return self._resolved_model

    def _pick_client(self) -> Any:
        return self._clients[next(self._counter) % len(self._clients)]


class _DeepSeekResponse:
    def __init__(self, *, text: str) -> None:
        self.text = text
