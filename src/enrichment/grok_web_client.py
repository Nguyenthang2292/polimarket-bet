from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

import structlog

from src.enrichment.grok_client import GrokClient
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.web_session_manager import WebSessionManager
from src.enrichment.exceptions import GrokAPIError

logger = structlog.get_logger()

_GROK_RESPONSE_SELECTORS = (
    ".prose",
    "[data-testid*='assistant']",
    "[data-message-author-role='assistant']",
    "article [data-testid*='markdown']",
    "div.markdown",
)


class GrokWebClient:
    WEB_MODEL = "web-default"

    def __init__(
        self,
        *,
        session_manager: WebSessionManager,
        fallback_client: GrokClient | None = None,
        response_timeout_sec: float = 90.0,
    ) -> None:
        self.session_manager = session_manager
        self.fallback_client = fallback_client
        self.response_timeout_sec = response_timeout_sec
        self.last_metadata = DegradeMetadata()
        self._lock = asyncio.Lock()
        self._pin_to_api = False

    async def astart(self) -> None:
        await self.session_manager.start()
        if self.fallback_client:
            # Preflight fallback API
            try:
                await self.fallback_client.get_latest_model()
            except Exception as exc:
                logger.error("grok_web_client.fallback_preflight_failed", error=str(exc))
                raise

    async def aclose(self) -> None:
        await self.session_manager.aclose()

    async def get_latest_model(self) -> str:
        return self.WEB_MODEL

    async def chat_complete_with_tools(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> str:
        fallback_client = self.fallback_client
        api_func = None if fallback_client is None else (
            lambda: fallback_client.chat_complete_with_tools(model, messages, tools=tools)
        )
        return await self._execute_with_fallback(
            lambda: self._chat_complete_web(messages, tools=tools),
            api_func,
        )

    async def chat_complete(
        self,
        model: str,
        messages: list[dict[str, Any]],
        search_parameters: dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str:
        fallback_client = self.fallback_client
        api_func = None if fallback_client is None else (
            lambda: fallback_client.chat_complete(model, messages, search_parameters, response_format)
        )
        return await self._execute_with_fallback(
            lambda: self._chat_complete_web(messages),
            api_func,
        )

    async def _execute_with_fallback(
        self,
        web_func: Callable[[], Awaitable[str]],
        api_func: Callable[[], Awaitable[str]] | None,
    ) -> str:
        self.last_metadata = DegradeMetadata()
        
        if self._pin_to_api and api_func is not None:
            logger.info("grok_web_client.using_pinned_api")
            return await self._execute_api_fallback(api_func)

        async with self._lock:
            try:
                await self.session_manager.maybe_reload_cookies()
                return await web_func()
            except Exception as exc:
                from src.enrichment.provider_circuit import is_provider_operator_error
                if is_provider_operator_error(exc):
                    self.last_metadata = DegradeMetadata() # Reset before raise
                    raise

                if api_func is not None:
                    logger.warning("grok_web_client.web_failed_falling_back", error=str(exc))
                    self._pin_to_api = True
                    return await self._execute_api_fallback(api_func)
                self.last_metadata = DegradeMetadata()
                raise

    async def _execute_api_fallback(self, api_func: Callable[[], Awaitable[str]]) -> str:
        try:
            res = await api_func()
        except Exception:
            self.last_metadata = DegradeMetadata()
            raise
        self.last_metadata = DegradeMetadata(fallback_used=True)
        return res

    async def _chat_complete_web(self, messages: list[dict[str, Any]], tools: Any = None) -> str:
        page = await self.session_manager.get_page()
        await self.session_manager.start_new_conversation()
        
        prompt = self._flatten_messages(messages)
        if tools:
            prompt += "\n\nInstructions: Use available web search if needed to answer accurately."

        # Fill input and submit
        # Selectors are placeholder/typical for Grok
        input_selector = "textarea[placeholder*='Ask Grok']"
        await page.fill(input_selector, prompt)
        await page.keyboard.press("Enter")

        # Wait for response
        # Grok usually shows a stop button or similar while generating
        # We wait for the generation to finish
        try:
            await page.wait_for_selector("button[aria-label*='Stop']", state="detached", timeout=self.response_timeout_sec * 1000)
        except Exception:
            # Fallback check if stop button doesn't appear or we time out
            pass

        last_response = await self._extract_latest_response(page)
        
        await self.session_manager.maybe_cleanup()
        return last_response

    async def _extract_latest_response(self, page: Any) -> str:
        for selector in _GROK_RESPONSE_SELECTORS:
            try:
                responses = await page.locator(selector).all()
            except Exception:
                continue
            for response in reversed(responses):
                text = (await response.inner_text()).strip()
                if text:
                    return text
        raise GrokAPIError("Could not find Grok response in page")

    def _flatten_messages(self, messages: list[dict[str, Any]]) -> str:
        lines = []
        for msg in messages:
            role = msg.get("role", "user").capitalize()
            content = msg.get("content", "")
            lines.append(f"{role}: {content}")
        return "\n\n".join(lines)

    def reset_pin(self) -> None:
        self._pin_to_api = False
