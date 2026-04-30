from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

import structlog

from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.rotating_gemini_client import RotatingGeminiClient
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.web_session_manager import WebSessionManager
from src.enrichment.exceptions import GeminiAPIError

logger = structlog.get_logger()

_GEMINI_RESPONSE_SELECTORS = (
    ".model-response-text",
    "message-content",
    "[data-test-id*='response']",
    "[data-testid*='response']",
    ".markdown",
)

_GEMINI_SEARCH_CONTROL_SELECTORS = (
    "button[aria-label*='Search']",
    "button[aria-label*='Google Search']",
    "button:has-text('Search')",
    "button:has-text('Google Search')",
    "[role='button'][aria-label*='Search']",
)


class GeminiWebClient:
    def __init__(
        self,
        *,
        session_manager: WebSessionManager,
        fallback_client: GeminiTextClient | RotatingGeminiClient | None = None,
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
            try:
                await self._preflight_fallback_client(self.fallback_client)
            except Exception as exc:
                logger.error("gemini_web_client.fallback_preflight_failed", error=str(exc))
                raise

    async def aclose(self) -> None:
        await self.session_manager.aclose()

    async def complete_with_search(self, prompt: str) -> str:
        fallback_client = self.fallback_client
        api_func = None if fallback_client is None else (
            lambda: fallback_client.complete_with_search(prompt)
        )
        return await self._execute_with_fallback(
            lambda: self._complete_web(prompt, use_search=True),
            api_func,
        )

    async def complete(self, prompt: str) -> str:
        fallback_client = self.fallback_client
        api_func = None if fallback_client is None else (
            lambda: fallback_client.complete(prompt)
        )
        return await self._execute_with_fallback(
            lambda: self._complete_web(prompt, use_search=False),
            api_func,
        )

    async def _preflight_fallback_client(self, client: GeminiTextClient | RotatingGeminiClient) -> None:
        preflight = getattr(client, "preflight", None)
        if callable(preflight):
            await preflight()
            return
        resolve_model = getattr(client, "_resolve_model_name", None)
        if callable(resolve_model):
            await resolve_model()

    async def _execute_with_fallback(
        self,
        web_func: Callable[[], Awaitable[str]],
        api_func: Callable[[], Awaitable[str]] | None,
    ) -> str:
        self.last_metadata = DegradeMetadata()

        if self._pin_to_api and api_func is not None:
            logger.info("gemini_web_client.using_pinned_api")
            return await self._execute_api_fallback(api_func)

        async with self._lock:
            try:
                await self.session_manager.maybe_reload_cookies()
                return await web_func()
            except Exception as exc:
                from src.enrichment.provider_circuit import is_provider_operator_error
                if is_provider_operator_error(exc):
                    self.last_metadata = DegradeMetadata()
                    raise

                if api_func is not None:
                    logger.warning("gemini_web_client.web_failed_falling_back", error=str(exc))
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

    async def _complete_web(self, prompt: str, use_search: bool = False) -> str:
        page = await self.session_manager.get_page()
        await self.session_manager.start_new_conversation()

        if use_search and not await self._enable_search_control_if_available(page):
            prompt += "\n\nInstructions: Use Google Search to provide up-to-date information."

        # Fill input and submit
        # Selectors for Gemini
        input_selector = ".ql-editor" # Common for Gemini rich text input
        await page.fill(input_selector, prompt)
        await page.keyboard.press("Enter")

        # Wait for response
        # Gemini shows "Gemini is typing" or similar
        try:
            # Wait for the send button to become enabled again or stop button to disappear
            await page.wait_for_selector("button[aria-label*='Stop']", state="detached", timeout=self.response_timeout_sec * 1000)
        except Exception:
            pass

        last_response = await self._extract_latest_response(page)
        
        await self.session_manager.maybe_cleanup()
        return last_response

    async def _enable_search_control_if_available(self, page: Any) -> bool:
        for selector in _GEMINI_SEARCH_CONTROL_SELECTORS:
            try:
                locator = page.locator(selector)
                control = getattr(locator, "first", locator)
                if not await control.is_visible(timeout=500):
                    continue
                pressed = await control.get_attribute("aria-pressed")
                if pressed != "true":
                    await control.click(timeout=1000)
                return True
            except Exception:
                continue
        logger.warning("gemini_web_client.search_control_unavailable")
        return False

    async def _extract_latest_response(self, page: Any) -> str:
        for selector in _GEMINI_RESPONSE_SELECTORS:
            try:
                responses = await page.locator(selector).all()
            except Exception:
                continue
            for response in reversed(responses):
                text = (await response.inner_text()).strip()
                if text:
                    return text
        raise GeminiAPIError("Could not find Gemini response in page")

    def reset_pin(self) -> None:
        self._pin_to_api = False
