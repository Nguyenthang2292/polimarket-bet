from __future__ import annotations

import asyncio
import contextvars
import inspect
import logging
from typing import Any, Awaitable, Callable

from src.enrichment.provider_mesh.key_pool import KeyPool

try:
    import google.generativeai as _legacy_genai  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional runtime dependency
    _legacy_genai = None

_DEFAULT_PRIMARY_MODEL = "gemini-3.1-pro-preview-customtools"
_DEFAULT_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.1-pro-preview",
    "gemini-3-pro-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
)


class GeminiAgentClient:
    """
    Shared Gemini client for multi-agent runtime.

    Features:
    - Round-robin key rotation via KeyPool
    - Search cascade: function-calling -> grounding -> SERP fallback
    - Async-safe wrapper around sync Gemini SDK calls via asyncio.to_thread
    """

    def __init__(
        self,
        key_pool: KeyPool,
        *,
        model: str = _DEFAULT_PRIMARY_MODEL,
        fallback_models: list[str] | tuple[str, ...] | None = None,
        serp_client: Any | None = None,
        event_hook: Callable[[str, str], Awaitable[None] | None] | None = None,
    ) -> None:
        self._keys = key_pool
        self._model = str(model).strip() or _DEFAULT_PRIMARY_MODEL
        self._fallback_models = self._normalize_model_candidates(
            fallback_models or _DEFAULT_FALLBACK_MODELS
        )
        self._model_candidates = self._normalize_model_candidates(
            [self._model, *self._fallback_models]
        )
        self._serp = serp_client
        self._index = 0
        self._logger = logging.getLogger("multi_agent.gemini_client")
        self._event_hook = event_hook
        self._model_override: contextvars.ContextVar[str | None] = contextvars.ContextVar(
            "gemini_model_override",
            default=None,
        )

    def set_event_hook(
        self,
        event_hook: Callable[[str, str], Awaitable[None] | None] | None,
    ) -> None:
        self._event_hook = event_hook

    def _next_key(self) -> str:
        keys = self._keys.keys()
        if not keys:
            raise RuntimeError("Gemini key pool is empty")
        key = keys[self._index % len(keys)]
        self._index += 1
        return key

    async def chat(
        self,
        system_prompt: str,
        user_message: str,
        enable_search: bool = True,
    ) -> str:
        if not enable_search:
            return await self._run_model_fallback(
                "plain",
                self._chat_plain,
                system_prompt,
                user_message,
            )

        try:
            return await self._run_model_fallback(
                "function_calling",
                self._chat_with_function_calling,
                system_prompt,
                user_message,
            )
        except Exception as exc:
            self._logger.warning(
                "gemini_function_calling_failed_fallback_grounding",
                extra={"error": str(exc)},
            )

        try:
            return await self._run_model_fallback(
                "grounding",
                self._chat_with_grounding,
                system_prompt,
                user_message,
            )
        except Exception as exc:
            self._logger.warning(
                "gemini_grounding_failed_fallback_serp",
                extra={"error": str(exc)},
            )

        try:
            return await self._chat_with_serp_fallback(system_prompt, user_message)
        except Exception as exc:
            await self._emit_event("gemini_total_failure", str(exc))
            raise

    async def _chat_with_function_calling(self, system_prompt: str, user_message: str) -> str:
        genai = self._require_legacy_genai()
        genai.configure(api_key=self._next_key())
        model = genai.GenerativeModel(
            model_name=self._resolve_model_name(),
            system_instruction=system_prompt,
            tools=self._build_function_calling_tools(genai),
        )
        chat = model.start_chat()
        response = await asyncio.to_thread(chat.send_message, user_message)
        for _ in range(3):
            function_call = self._extract_function_call(response)
            if function_call is None:
                break
            name, args = function_call
            if name != "search_web":
                break
            query = str(args.get("query", "")).strip()
            search_result = await self._execute_search(query)
            tool_feedback = (
                f"search_web query: {query}\n"
                f"search_web result:\n{search_result}\n"
                "Please provide final answer as plain text."
            )
            response = await asyncio.to_thread(chat.send_message, tool_feedback)
        return self._extract_text(response)

    async def _chat_with_grounding(self, system_prompt: str, user_message: str) -> str:
        genai = self._require_legacy_genai()
        genai.configure(api_key=self._next_key())
        model = genai.GenerativeModel(
            model_name=self._resolve_model_name(),
            system_instruction=system_prompt,
            tools=self._build_grounding_tools(genai),
        )
        response = await asyncio.to_thread(model.generate_content, user_message)
        return self._extract_text(response)

    async def _chat_plain(self, system_prompt: str, user_message: str) -> str:
        genai = self._require_legacy_genai()
        genai.configure(api_key=self._next_key())
        model = genai.GenerativeModel(
            model_name=self._resolve_model_name(),
            system_instruction=system_prompt,
        )
        response = await asyncio.to_thread(model.generate_content, user_message)
        return self._extract_text(response)

    async def _chat_with_serp_fallback(self, system_prompt: str, user_message: str) -> str:
        search_context = await self._execute_search(user_message[:200])
        augmented_message = (
            f"{user_message}\n\n"
            f"Web search context (SERP fallback):\n{search_context}"
        )
        self._logger.warning("gemini_serp_fallback_path_used")
        await self._emit_event("gemini_fallback", "SERP fallback path used")
        return await self._run_model_fallback(
            "serp_plain",
            self._chat_plain,
            system_prompt,
            augmented_message,
        )

    async def _run_model_fallback(
        self,
        path_name: str,
        runner: Callable[[str, str], Awaitable[str]],
        system_prompt: str,
        user_message: str,
    ) -> str:
        errors: list[str] = []
        last_error: Exception | None = None
        for index, model_name in enumerate(self._model_candidates):
            try:
                return await self._call_with_model_override(
                    model_name,
                    runner,
                    system_prompt,
                    user_message,
                )
            except Exception as exc:
                last_error = exc
                errors.append(f"{model_name}: {exc}")
                next_model = self._model_candidates[index + 1] if index + 1 < len(self._model_candidates) else None
                if next_model is not None:
                    self._logger.warning(
                        "gemini_model_attempt_failed_fallback path=%s model=%s fallback_to=%s error=%s",
                        path_name,
                        model_name,
                        next_model,
                        exc,
                    )
                    await self._emit_event(
                        "gemini_model_fallback",
                        f"path={path_name} model={model_name} fallback_to={next_model} error={exc}",
                    )
                else:
                    self._logger.warning(
                        "gemini_model_attempt_failed_exhausted path=%s model=%s error=%s",
                        path_name,
                        model_name,
                        exc,
                    )
        raise RuntimeError(
            f"Gemini {path_name} failed across models: {' | '.join(errors)}"
        ) from last_error

    async def _call_with_model_override(
        self,
        model_name: str,
        runner: Callable[[str, str], Awaitable[str]],
        system_prompt: str,
        user_message: str,
    ) -> str:
        token = self._model_override.set(model_name)
        try:
            return await runner(system_prompt, user_message)
        finally:
            self._model_override.reset(token)

    async def _emit_event(self, event_type: str, detail: str) -> None:
        hook = self._event_hook
        if hook is None:
            return
        try:
            result = hook(str(event_type), str(detail))
            if inspect.isawaitable(result):
                await result
        except Exception:
            self._logger.debug("gemini_event_hook_failed", exc_info=True)

    async def _execute_search(self, query: str) -> str:
        if self._serp is None:
            return f"[Search unavailable for query: {query}]"

        if hasattr(self._serp, "search"):
            result = await self._maybe_await(self._serp.search(query))
            return str(result)

        if hasattr(self._serp, "search_news"):
            results = await self._maybe_await(self._serp.search_news(query))
            return self._format_serp_results(results)

        return f"[Unsupported SERP client type for query: {query}]"

    @staticmethod
    async def _maybe_await(value: Any) -> Any:
        if asyncio.iscoroutine(value):
            return await value
        return value

    @staticmethod
    def _extract_text(response: Any) -> str:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip()

        candidates = getattr(response, "candidates", None)
        if isinstance(candidates, list):
            parts: list[str] = []
            for candidate in candidates:
                content = getattr(candidate, "content", None)
                content_parts = getattr(content, "parts", None)
                if not isinstance(content_parts, list):
                    continue
                for part in content_parts:
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text.strip())
            if parts:
                return "\n".join(parts)
        raise ValueError("Gemini response does not contain text")

    @staticmethod
    def _format_serp_results(results: Any) -> str:
        if not isinstance(results, list):
            return str(results)
        lines: list[str] = []
        for item in results[:5]:
            title = getattr(item, "title", None) if item is not None else None
            link = getattr(item, "link", None) if item is not None else None
            snippet = getattr(item, "snippet", None) if item is not None else None
            if isinstance(item, dict):
                title = title or item.get("title")
                link = link or item.get("link")
                snippet = snippet or item.get("snippet")
            lines.append(f"- {title or ''} | {link or ''} | {snippet or ''}".strip())
        return "\n".join(line for line in lines if line.strip()) or "[]"

    @staticmethod
    def _extract_function_call(response: Any) -> tuple[str, dict[str, Any]] | None:
        candidates = getattr(response, "candidates", None)
        if not isinstance(candidates, list) or not candidates:
            return None
        content = getattr(candidates[0], "content", None)
        parts = getattr(content, "parts", None)
        if not isinstance(parts, list) or not parts:
            return None
        function_call = getattr(parts[0], "function_call", None)
        if function_call is None:
            return None
        name = str(getattr(function_call, "name", "")).strip()
        if not name:
            return None
        raw_args = getattr(function_call, "args", {}) or {}
        if isinstance(raw_args, dict):
            args = {str(k): v for k, v in raw_args.items()}
        else:
            args = {}
        return name, args

    @staticmethod
    def _build_function_calling_tools(genai: Any) -> list[Any]:
        try:
            return [
                genai.protos.Tool(
                    function_declarations=[
                        genai.protos.FunctionDeclaration(
                            name="search_web",
                            description="Search the web for recent information",
                            parameters=genai.protos.Schema(
                                type=genai.protos.Type.OBJECT,
                                properties={
                                    "query": genai.protos.Schema(type=genai.protos.Type.STRING)
                                },
                                required=["query"],
                            ),
                        )
                    ]
                )
            ]
        except Exception:
            return []

    @staticmethod
    def _build_grounding_tools(genai: Any) -> list[Any]:
        try:
            return [genai.protos.Tool(google_search=genai.protos.GoogleSearch())]
        except Exception:
            return []

    def _resolve_model_name(self) -> str:
        return str(self._model_override.get() or self._model).strip() or _DEFAULT_PRIMARY_MODEL

    @staticmethod
    def _normalize_model_candidates(raw_models: list[str] | tuple[str, ...]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in raw_models:
            model_name = str(item or "").strip()
            if not model_name or model_name in seen:
                continue
            seen.add(model_name)
            normalized.append(model_name)
        return normalized or [_DEFAULT_PRIMARY_MODEL]

    @staticmethod
    def _require_legacy_genai() -> Any:
        if _legacy_genai is None:
            raise RuntimeError(
                "google.generativeai is unavailable; install compatible Gemini SDK or mock in tests"
            )
        return _legacy_genai
