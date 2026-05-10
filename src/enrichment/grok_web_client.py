from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import structlog

from src.enrichment.grok_client import GrokClient
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.web_session_manager import WebSessionManager
from src.enrichment.exceptions import GrokAPIError, GrokCaptchaError

logger = structlog.get_logger()

_GROK_RESPONSE_SELECTORS = (
    ".prose",
    "[data-testid*='assistant']",
    "[data-message-author-role='assistant']",
    "article [data-testid*='markdown']",
    "div.markdown",
)

_GROK_INPUT_SELECTORS = (
    "textarea[placeholder*='Ask Grok']",
    "div[contenteditable='true']",
    "[contenteditable='true']",
    "[role='textbox']",
)

_GROK_SUBMIT_SELECTORS = (
    "button[aria-label='Submit']",
    "button[aria-label*='Submit']",
    "button[aria-label*='Send']",
    "button[type='submit']",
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
        await self._start_session_with_captcha_guard()
        if self.fallback_client:
            # Preflight fallback API
            try:
                await self.fallback_client.get_latest_model()
            except Exception as exc:
                logger.error("grok_web_client.fallback_preflight_failed", error=str(exc))
                raise

    async def _start_session_with_captcha_guard(self) -> None:
        try:
            await self.session_manager.start()
            return
        except GrokCaptchaError as exc:
            if not self._should_switch_to_virtual_display():
                raise
            logger.warning(
                "grok_web_client.startup_captcha_switch_to_virtual_display",
                previous_headless=True,
                display=str(os.getenv("DISPLAY", "")).strip() or None,
                error=str(exc),
            )
            self.session_manager.headless = False
        await self.session_manager.start()

    def _should_switch_to_virtual_display(self) -> bool:
        if not self.session_manager.headless:
            return False
        if not _str_flag("GROK_AUTO_HEADFUL_ON_STARTUP_CAPTCHA", True):
            return False
        return True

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
                logger.error("grok_web_client.web_failed_no_fallback", error=str(exc))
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

        page_url = page.url if hasattr(page, "url") else "unavailable"
        logger.info(
            "grok_web_client.request_started",
            prompt_chars=len(prompt),
            page_url=page_url,
        )

        before = await page.locator("body").inner_text(timeout=10_000)
        await self._submit_prompt(page, prompt)
        logger.info(
            "grok_web_client.prompt_submitted",
            prompt_chars=len(prompt),
        )

        elapsed_start = time.monotonic()
        try:
            last_response = await self._wait_for_response(page, before=before, prompt=prompt)
        except GrokAPIError as exc:
            elapsed = time.monotonic() - elapsed_start
            logger.error(
                "grok_web_client.response_timeout",
                prompt_chars=len(prompt),
                elapsed_sec=round(elapsed, 1),
                timeout_sec=self.response_timeout_sec,
                page_url=page_url,
                error=str(exc),
            )
            raise

        elapsed = time.monotonic() - elapsed_start
        logger.info(
            "grok_web_client.response_detected",
            prompt_chars=len(prompt),
            response_chars=len(last_response),
            elapsed_sec=round(elapsed, 1),
        )
        
        await self.session_manager.maybe_cleanup()
        return last_response

    async def _submit_prompt(self, page: Any, prompt: str) -> None:
        last_error: Exception | None = None
        for selector in _GROK_INPUT_SELECTORS:
            try:
                editor = page.locator(selector).last
                await editor.click(timeout=10_000)
                await editor.fill(prompt, timeout=10_000)
                break
            except Exception as exc:
                last_error = exc
        else:
            raise GrokAPIError(f"Could not find Grok input editor: {last_error}")

        for selector in _GROK_SUBMIT_SELECTORS:
            try:
                button = page.locator(selector).last
                if await button.is_visible(timeout=1_000):
                    await button.click(timeout=5_000)
                    return
            except Exception:
                continue
        await page.keyboard.press("Enter")

    async def _wait_for_response(self, page: Any, *, before: str, prompt: str) -> str:
        deadline = asyncio.get_running_loop().time() + self.response_timeout_sec
        last_body = before
        last_response = ""
        stable_count = 0
        extraction_prompt = _is_signal_extraction_prompt(prompt)
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(2.0)
            await self.session_manager.ensure_auth()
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
            except GrokAPIError:
                pass
            try:
                last_body = await page.locator("body").inner_text(timeout=10_000)
            except Exception:
                pass
        if last_response and not extraction_prompt:
            return last_response
        raise GrokAPIError(f"Timed out waiting for Grok response. Last body chars={len(last_body)}")

    async def _extract_latest_response(self, page: Any, *, before: str = "", prompt: str = "") -> str:
        for selector in _GROK_RESPONSE_SELECTORS:
            try:
                responses = await page.locator(selector).all()
            except Exception:
                continue
            for response in reversed(responses):
                try:
                    text = (await response.inner_text(timeout=2_000)).strip()
                except Exception:
                    continue
                if text and not self._is_response_noise(text) and not self._is_prompt_echo(text, prompt):
                    return text
        if before:
            body = await page.locator("body").inner_text(timeout=10_000)
            delta = body[len(before):] if body.startswith(before) else body
            marker_index = delta.rfind(prompt)
            if prompt and marker_index >= 0:
                delta = delta[marker_index + len(prompt):]
            lines = [line.strip() for line in delta.splitlines() if line.strip()]
            filtered = [
                line
                for line in lines
                if line != prompt
                and line not in {"Fast", "Upgrade", "Share", "Cookies Settings"}
                and not self._is_response_noise(line)
                and not self._is_prompt_echo(line, prompt)
                and not line.startswith("By clicking")
            ]
            if filtered:
                return "\n".join(filtered).strip()
        raise GrokAPIError("Could not find Grok response in page")

    @staticmethod
    def _is_response_noise(text: str) -> bool:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return True
        if all(_is_grok_progress_line(line) for line in lines):
            return True
        return False

    @staticmethod
    def _is_prompt_echo(text: str, prompt: str) -> bool:
        normalized = " ".join(text.replace("\xa0", " ").split())
        normalized_prompt = " ".join(prompt.replace("\xa0", " ").split())
        if normalized_prompt and normalized.startswith(normalized_prompt[:120]):
            return True
        return normalized.startswith("System: ") and " User: " in normalized and "Instructions:" in normalized

    def _flatten_messages(self, messages: list[dict[str, Any]]) -> str:
        lines = []
        for msg in messages:
            role = msg.get("role", "user").capitalize()
            content = msg.get("content", "")
            lines.append(f"{role}: {content}")
        return "\n\n".join(lines)

    def reset_pin(self) -> None:
        self._pin_to_api = False

    async def capture_timeout_diagnostics(
        self,
        *,
        market_id: str,
        timeout_sec: float,
        elapsed_sec: float,
        prompt: str = "",
        is_extraction_prompt: bool = False,
    ) -> dict[str, Any] | None:
        diagnostics: dict[str, Any] = {
            "market_id": market_id,
            "provider": "grok",
            "elapsed_sec": round(elapsed_sec, 1),
            "timeout_sec": timeout_sec,
            "prompt_chars": len(prompt),
            "is_extraction_prompt": is_extraction_prompt,
            "page_url": None,
            "page_title": None,
            "body_text_length": None,
            "body_text_preview": None,
            "screenshot_path": None,
        }
        screenshot_path = None
        try:
            page = await self.session_manager.get_page()
            if hasattr(page, "url"):
                diagnostics["page_url"] = str(page.url)
            if hasattr(page, "title"):
                try:
                    diagnostics["page_title"] = await page.title()
                except Exception:
                    pass
            try:
                body_text = await page.locator("body").inner_text(timeout=5_000)
                diagnostics["body_text_length"] = len(body_text)
                diagnostics["body_text_preview"] = body_text[-500:] if len(body_text) > 500 else body_text
            except Exception:
                pass

            screenshot_dir = Path("logs")
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            ts = int(time.time())
            screenshot_path = screenshot_dir / f"grok_timeout_{market_id}_{ts}.png"
            try:
                await page.screenshot(path=str(screenshot_path), full_page=False)
                diagnostics["screenshot_path"] = str(screenshot_path)
            except Exception:
                pass
        except Exception:
            pass

        json_dir = Path("logs")
        json_dir.mkdir(parents=True, exist_ok=True)
        ts = int(time.time())
        json_path = json_dir / f"grok_timeout_{market_id}_{ts}.json"
        safe_diagnostics = _sanitize_timeout_diagnostics(diagnostics)
        try:
            json_path.write_text(json.dumps(safe_diagnostics, indent=2, default=str))
        except Exception:
            pass

        return safe_diagnostics


def _str_flag(name: str, default: bool) -> bool:
    value = str(os.getenv(name, "")).strip().lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


_SENSITIVE_PATTERNS = (
    "api_key",
    "api-key",
    "password",
    "secret",
    "token",
    "cookie",
    "cookies",
    "session",
    "credential",
    "private",
    ".env",
)

_SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"(?i)\b(bearer\s+)[a-z0-9._\-]+"),
    re.compile(r"(?i)\b(set-cookie|cookie)\s*:\s*[^\n]+"),
    re.compile(r"(?i)\b(api[_-]?key|token|secret|password|session|authorization)\b\s*[:=]\s*([^\s,;]+)"),
    re.compile(r'(?i)"(api[_-]?key|token|secret|password|cookie|session|authorization)"\s*:\s*"[^"]*"'),
)


def _sanitize_timeout_diagnostics(diagnostics: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in diagnostics.items():
        key_lower = key.lower()
        if any(pattern in key_lower for pattern in _SENSITIVE_PATTERNS):
            safe[key] = "[REDACTED]"
        elif isinstance(value, str):
            redacted = _redact_sensitive_text(value)
            if len(redacted) > 2000:
                safe[key] = redacted[:2000] + "...[truncated]"
            else:
                safe[key] = redacted
        else:
            safe[key] = value
    return safe


def _redact_sensitive_text(text: str) -> str:
    redacted = text
    redacted = _SENSITIVE_VALUE_PATTERNS[0].sub(r"\1[REDACTED]", redacted)
    redacted = _SENSITIVE_VALUE_PATTERNS[1].sub(lambda m: f"{m.group(1)}: [REDACTED]", redacted)
    redacted = _SENSITIVE_VALUE_PATTERNS[2].sub(lambda m: f"{m.group(1)}=[REDACTED]", redacted)
    redacted = _SENSITIVE_VALUE_PATTERNS[3].sub(lambda m: f"\"{m.group(1)}\":\"[REDACTED]\"", redacted)
    return redacted


def _is_signal_extraction_prompt(prompt: str) -> bool:
    normalized = prompt.lower()
    return "return valid json only" in normalized and "agreement_ratio" in normalized


def _is_usable_response(text: str, prompt: str) -> bool:
    cleaned = text.strip()
    if not cleaned:
        return False
    if cleaned == prompt.strip():
        return False
    if GrokWebClient._is_response_noise(cleaned):
        return False
    noise = {
        "Stop generating",
        "Thinking",
        "Searching web",
        "Searching X",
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


def _is_grok_progress_line(line: str) -> bool:
    normalized = " ".join(line.strip().split())
    if not normalized:
        return True
    progress_prefixes = (
        "Searching",
        "Searched",
        "Reading",
        "Read ",
        "Browsing",
        "Checking",
        "Identifying",
    )
    if normalized.startswith(progress_prefixes):
        return True
    if normalized.endswith((" results", " result", " posts", " post", " webpages", " webpage")):
        return True
    if " • " in normalized and normalized.endswith("s"):
        return True
    if re.search(r"\b\d+\s+(results?|posts?|webpages?)$", normalized):
        return True
    words = normalized.split()
    if (
        len(words) <= 12
        and not re.search(r"[.!?:;]", normalized)
        and (" OR " in normalized or " AND " in normalized or normalized.startswith('"') or re.search(r"\b20\d{2}\b", normalized))
    ):
        return True
    return False
