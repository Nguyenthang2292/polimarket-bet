from __future__ import annotations

import asyncio
import json
import re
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
    "[class*='response'] message-content",
    "[class*='response'] .markdown",
)

_GEMINI_SEARCH_CONTROL_SELECTORS = (
    "button[aria-label*='Search']",
    "button[aria-label*='Google Search']",
    "button[aria-label*='Tìm kiếm']",
    "button:has-text('Search')",
    "button:has-text('Google Search')",
    "button:has-text('Tìm kiếm')",
    "[role='button'][aria-label*='Search']",
    "[role='button'][aria-label*='Tìm kiếm']",
)

_GEMINI_INPUT_SELECTORS = (
    "rich-textarea .ql-editor",
    "rich-textarea div[contenteditable='true']",
    ".ql-editor",
    "textarea",
    "[aria-label*='Enter a prompt']",
    "[aria-label*='Message Gemini']",
    "div[contenteditable='true'][role='textbox']",
    "div[contenteditable='true']",
    "[role='textbox']",
)

_GEMINI_SEND_SELECTORS = (
    "button[aria-label*='Send message']",
    "button[aria-label*='Send']",
    "button[aria-label*='Submit']",
    "button[aria-label*='Gửi']",
    "button[data-testid*='send']",
    "button:has-text('Send')",
    "button.send-button",
    "button[type='submit']",
)


_INPUT_ACTION_TIMEOUT_MS = 2_000
_SEND_ACTION_TIMEOUT_MS = 2_000
_RESPONSE_TEXT_TIMEOUT_MS = 1_000
_MAX_RESPONSE_CANDIDATES_PER_SELECTOR = 8
_SEARCH_CONTROL_TIMEOUT_SEC = 10.0
_READ_BODY_TIMEOUT_SEC = 15.0
_SUBMIT_PROMPT_TIMEOUT_SEC = 35.0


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
                logger.error("gemini_web_client.web_failed_no_fallback", error=str(exc))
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
        logger.info(
            "gemini_web_client.web_complete_started",
            prompt_chars=len(prompt),
            use_search=use_search,
        )
        # Gemini's SPA can hang when the already-authenticated app page is
        # navigated back to /app before every prompt. Startup has already
        # verified auth, so reuse the current app page for browser completions.

        search_enabled = True
        if use_search:
            try:
                search_enabled = await self._run_stage(
                    "enable_search_control",
                    self._enable_search_control_if_available(page),
                    timeout_sec=_SEARCH_CONTROL_TIMEOUT_SEC,
                )
            except GeminiAPIError as exc:
                logger.warning(
                    "gemini_web_client.search_control_unavailable",
                    error=str(exc),
                )
                search_enabled = False
        if use_search and not search_enabled:
            prompt += "\n\nInstructions: Use Google Search to provide up-to-date information."

        before = await self._run_stage(
            "read_body_before_submit",
            page.locator("body").inner_text(timeout=10_000),
            timeout_sec=_READ_BODY_TIMEOUT_SEC,
        )
        await self._run_stage(
            "submit_prompt",
            self._submit_prompt(page, prompt),
            timeout_sec=_SUBMIT_PROMPT_TIMEOUT_SEC,
        )

        last_response = await self._wait_for_response(page, before=before, prompt=prompt)
        
        await self.session_manager.maybe_cleanup()
        return last_response

    async def _run_stage(self, stage: str, awaitable: Awaitable[Any], *, timeout_sec: float) -> Any:
        try:
            return await asyncio.wait_for(awaitable, timeout=timeout_sec)
        except TimeoutError as exc:
            logger.error(
                "gemini_web_client.stage_timeout",
                stage=stage,
                timeout_sec=timeout_sec,
            )
            raise GeminiAPIError(f"Timed out during Gemini {stage} after {timeout_sec}s") from exc

    async def _submit_prompt(self, page: Any, prompt: str) -> None:
        last_error: Exception | None = None
        for selector in _GEMINI_INPUT_SELECTORS:
            try:
                fill = getattr(page, "fill", None)
                if callable(fill):
                    await fill(selector, prompt, timeout=_INPUT_ACTION_TIMEOUT_MS)
                    break
                editor = page.locator(selector).last
                await editor.click(timeout=_INPUT_ACTION_TIMEOUT_MS)
                await editor.fill(prompt, timeout=_INPUT_ACTION_TIMEOUT_MS)
                break
            except Exception as exc:
                last_error = exc
        else:
            raise GeminiAPIError(f"Could not find Gemini input editor: {last_error}")

        for selector in _GEMINI_SEND_SELECTORS:
            try:
                button = page.locator(selector).last
                await button.wait_for(state="visible", timeout=_SEND_ACTION_TIMEOUT_MS)
                disabled = await button.get_attribute("disabled")
                aria_disabled = await button.get_attribute("aria-disabled")
                if disabled is None and aria_disabled != "true":
                    await button.click(timeout=_SEND_ACTION_TIMEOUT_MS)
                    return
            except Exception:
                continue
        try:
            await page.keyboard.press("Control+Enter")
            return
        except Exception:
            pass
        await page.keyboard.press("Enter")

    async def _wait_for_response(self, page: Any, *, before: str, prompt: str) -> str:
        deadline = asyncio.get_running_loop().time() + self.response_timeout_sec
        last_body = before
        last_response = ""
        stable_count = 0
        extraction_prompt = _is_signal_extraction_prompt(prompt)
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(2.0)
            try:
                response = await self._extract_latest_response(page, before=before, prompt=prompt)
                if not _is_usable_response(response, prompt):
                    continue
                if extraction_prompt:
                    if _contains_signal_json(response):
                        return response
                    continue
                if response == last_response:
                    stable_count += 1
                else:
                    last_response = response
                    stable_count = 0
                if stable_count >= 2:
                    return response
            except GeminiAPIError:
                pass
            try:
                last_body = await page.locator("body").inner_text(timeout=10_000)
            except Exception:
                pass
        if last_response and not extraction_prompt:
            return last_response
        logger.warning(
            "gemini_web_client.response_timeout",
            last_body_chars=len(last_body),
            last_response_chars=len(last_response),
        )
        raise GeminiAPIError(f"Timed out waiting for Gemini response. Last body chars={len(last_body)}")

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

    async def _extract_latest_response(self, page: Any, *, before: str = "", prompt: str = "") -> str:
        for selector in _GEMINI_RESPONSE_SELECTORS:
            try:
                responses = await page.locator(selector).all()
            except Exception:
                continue
            for response in reversed(responses[-_MAX_RESPONSE_CANDIDATES_PER_SELECTOR:]):
                try:
                    text = (await response.inner_text(timeout=_RESPONSE_TEXT_TIMEOUT_MS)).strip()
                except Exception as exc:
                    logger.debug(
                        "gemini_web_client.response_candidate_unreadable",
                        selector=selector,
                        error=str(exc),
                    )
                    continue
                if _is_usable_response(text, prompt):
                    return text
        if before:
            body = await page.locator("body").inner_text(timeout=10_000)
            delta = body[len(before):] if body.startswith(before) else body
            response_markers = ("Gemini đã nói", "Gemini said")
            marker_index = max(delta.rfind(marker) for marker in response_markers)
            if marker_index < 0:
                raise GeminiAPIError("Could not find Gemini response in page")
            delta = delta[marker_index + len("Gemini đã nói"):]
            lines = [line.strip() for line in delta.splitlines() if line.strip()]
            filtered = [
                line
                for line in lines
                if line != prompt
                and line not in {"Gemini", "PRO", "Tools", "Công cụ", "Tư duy"}
                and not line.startswith("Gemini là AI")
                and not line.startswith("Gemini can make mistakes")
                and not line.startswith("Gemini đã trả lời")
                and not line.startswith("Google")
            ]
            if filtered:
                return "\n".join(filtered).strip()
        raise GeminiAPIError("Could not find Gemini response in page")

    def reset_pin(self) -> None:
        self._pin_to_api = False


def _is_signal_extraction_prompt(prompt: str) -> bool:
    normalized = prompt.lower()
    return "return valid json only" in normalized and "agreement_ratio" in normalized


def _is_usable_response(text: str, prompt: str) -> bool:
    cleaned = text.strip()
    if not cleaned:
        return False
    if cleaned == prompt.strip():
        return False
    noise = {
        "Ngừng tạo câu trả lời",
        "Stop generating",
        "Tư duy",
        "Thinking",
        "Tools",
        "Công cụ",
    }
    if cleaned in noise:
        return False
    return True


def _contains_signal_json(text: str) -> bool:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if not match:
        return False
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, dict):
        return False
    required = ("agreement_ratio", "confidence_score", "predicted_yes_probability", "source_quality")
    return all(isinstance(payload.get(key), (int, float)) for key in required)
