from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Literal, cast

import structlog
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from src.enrichment.exceptions import (
    GeminiBrowserRateLimitError,
    GeminiCaptchaError,
    GeminiSessionExpiredError,
    GrokBrowserRateLimitError,
    GrokCaptchaError,
    GrokSessionExpiredError,
    TwitterBrowserRateLimitError,
    TwitterCaptchaError,
    TwitterSessionExpiredError,
)

logger = structlog.get_logger()

Provider = Literal["grok", "gemini", "twitter"]

_AUTH_SELECTORS: dict[Provider, tuple[str, ...]] = {
    "grok": (
        "text=Sign in to Grok",
        "text=Log in to Grok",
        "a[href*='login']",
        "button:has-text('Sign in')",
    ),
    "gemini": (
        "text=Sign in",
        "a[href*='signin']",
        "button:has-text('Sign in')",
    ),
    "twitter": (
        "text=Sign in to X",
        "text=Sign in to Twitter",
        "a[href*='login']",
        "a[href*='i/flow/login']",
        "button:has-text('Sign in')",
    ),
}

_CAPTCHA_SELECTORS: dict[Provider, tuple[str, ...]] = {
    "grok": (
        "iframe[src*='recaptcha']",
        "iframe[src*='turnstile']",
        "text=Verify you are human",
        "text=Checking if the site connection is secure",
        "text=Performing security verification",
        "text=verifies you are not a bot",
        "text=malicious bots",
        "text=Cloudflare",
    ),
    "gemini": (
        "iframe[src*='recaptcha']",
        "iframe[src*='challenge']",
        "text=Verify you are human",
        "text=unusual traffic",
    ),
    "twitter": (
        "iframe[src*='captcha']",
        "iframe[src*='challenge']",
        "text=Verify you are human",
        "text=unusual activity",
        "text=Suspicious activity",
    ),
}

_RATE_LIMIT_SELECTORS: dict[Provider, tuple[str, ...]] = {
    "grok": (
        "text=rate limit",
        "text=usage limit",
        "text=message limit",
        "text=High Demand",
        "text=heavy usage",
        "text=try again later",
        "text=too many requests",
    ),
    "gemini": (
        "text=rate limit",
        "text=daily limit",
        "text=try again later",
        "text=too many requests",
        "text=limit reached",
    ),
    "twitter": (
        "text=rate limit",
        "text=try again later",
        "text=too many requests",
        "text=You are rate limited",
        "text=This request looks like it might be automated",
    ),
}

_CONVERSATION_SELECTORS: dict[Provider, tuple[str, ...]] = {
    "grok": (
        "a[href*='/c/']",
        "[data-testid*='conversation']",
        "[aria-label*='Conversation']",
        "nav a[href*='/chat/']",
    ),
    "gemini": (
        "a[data-test-id='conversation']",
        "a.conversation",
        "[aria-label*='Chat']",
        "nav a[href*='/app/']",
    ),
}

_DELETE_SELECTORS: dict[Provider, tuple[str, ...]] = {
    "grok": (
        "button:has-text('Delete')",
        "button:has-text('Archive')",
        "[aria-label*='Delete']",
        "[aria-label*='Archive']",
        "[role='menuitem']:has-text('Delete')",
        "[role='menuitem']:has-text('Archive')",
    ),
    "gemini": (
        "button:has-text('Delete')",
        "button:has-text('Xoá')",
        "button:has-text('Xóa')",
        "button:has-text('Archive')",
        "[aria-label*='Delete']",
        "[aria-label*='Xoá']",
        "[aria-label*='Xóa']",
        "[aria-label*='Archive']",
        "[role='menuitem']:has-text('Xoá')",
        "[role='menuitem']:has-text('Xóa')",
    ),
}

_MENU_SELECTORS: dict[Provider, tuple[str, ...]] = {
    "grok": (
        "button[aria-label*='More']",
        "button[aria-label*='Options']",
        "svg[aria-label*='More']",
        "button[data-testid*='more']",
    ),
    "gemini": (
        "button[aria-label*='More']",
        "button[aria-label*='Options']",
        "button[aria-label^='Lựa chọn khác cho']",
        "button[data-test-id='actions-menu-button']",
        "svg[aria-label*='More']",
        "button[data-test-id*='more']",
    ),
}

_SIDEBAR_TOGGLE_SELECTORS: dict[Provider, tuple[str, ...]] = {
    "grok": (
        "button[aria-label*='sidebar']",
        "button[aria-label*='Sidebar']",
        "button[aria-label*='Menu']",
    ),
    "gemini": (
        "button[aria-label='Trình đơn chính']",
        "button[aria-label*='Main menu']",
        "button[aria-label*='menu']",
    ),
}

_DEFAULT_NAVIGATION_TIMEOUT_MS = 60_000


def _navigation_timeout_ms() -> int:
    raw = str(os.getenv("WEB_CLIENT_NAVIGATION_TIMEOUT_MS", "")).strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return _DEFAULT_NAVIGATION_TIMEOUT_MS


class WebSessionManager:
    def __init__(
        self,
        *,
        provider: Provider,
        cookie_path: Path | None = None,
        profile_dir: Path | None = None,
        base_url: str,
        headless: bool = True,
        stealth: bool = True,
        conv_cleanup_every_n: int = 20,
        conv_keep_last_n: int = 3,
        cleanup_timeout_sec: float = 10.0,
    ) -> None:
        self.provider = provider
        self.cookie_path = cookie_path
        self.profile_dir = profile_dir
        self.base_url = base_url
        self.headless = headless
        self.stealth = stealth
        self.conv_cleanup_every_n = max(int(conv_cleanup_every_n), 0)
        self.conv_keep_last_n = max(int(conv_keep_last_n), 0)
        self.cleanup_timeout_sec = max(float(cleanup_timeout_sec), 1.0)

        self._playwright: Any = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._lock = asyncio.Lock()
        self._last_cookie_mtime: float = 0.0
        self._success_count = 0

    async def start(self) -> None:
        async with self._lock:
            if self._page is not None:
                return
            self._validate_auth_material()
            try:
                await self._start_unlocked()
            except Exception:
                await self._close_unlocked()
                raise

    async def _start_unlocked(self) -> None:
        logger.info("web_session_manager.starting", provider=self.provider, headless=self.headless)
        self._playwright = await async_playwright().start()

        launch_args = ["--disable-blink-features=AutomationControlled"] if self.stealth else []
        if self.profile_dir is not None:
            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=self.headless,
                args=launch_args,
            )
            self._browser = None
        else:
            assert self.cookie_path is not None
            self._browser = await self._playwright.chromium.launch(headless=self.headless, args=launch_args)
            self._last_cookie_mtime = self.cookie_path.stat().st_mtime
            browser = self._browser
            assert browser is not None
            self._context = await browser.new_context(storage_state=str(self.cookie_path))

        context = self._context
        assert context is not None
        self._page = await context.new_page()
        if self.stealth:
            await self._page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})",
            )

        await self._page.goto(
            self.base_url,
            wait_until="domcontentloaded",
            timeout=_navigation_timeout_ms(),
        )
        await self.ensure_auth()
        logger.info("web_session_manager.started", provider=self.provider)

    def _validate_auth_material(self) -> None:
        if self.profile_dir is not None:
            return
        cookie_path = self.cookie_path
        if cookie_path is None:
            self._raise_auth_error("No browser profile or cookie storage state configured")
        else:
            if not cookie_path.exists():
                self._raise_auth_error(f"Cookie storage state file not found: {cookie_path}")

    async def aclose(self) -> None:
        async with self._lock:
            await self._close_unlocked()
            logger.info("web_session_manager.closed", provider=self.provider)

    async def _close_unlocked(self) -> None:
        if self._page is not None:
            await self._page.close()
            self._page = None
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    async def get_page(self) -> Page:
        if self._page is None:
            await self.start()
        if self._page is None:
            raise RuntimeError("web session page was not initialized")
        return self._page

    async def ensure_auth(self) -> None:
        if self._page is None:
            return

        provider = cast(Provider, self.provider)

        url = self._page.url.lower()
        if "login" in url or "signin" in url or "sign-in" in url:
            logger.error(
                "web_session_manager.auth_failed",
                provider=self.provider,
                url=self._page.url,
                error="redirected_to_login_page",
            )
            self._raise_auth_error(f"Redirected to login page: {self._page.url}")

        if await self._any_visible(_AUTH_SELECTORS[provider]):
            logger.error(
                "web_session_manager.auth_failed",
                provider=self.provider,
                url=self._page.url,
                error="sign_in_prompt_detected",
            )
            self._raise_auth_error(f"{self.provider} sign-in prompt detected")
        if await self._any_visible(_CAPTCHA_SELECTORS[provider]):
            logger.error(
                "web_session_manager.captcha_detected",
                provider=self.provider,
                url=self._page.url,
                error="captcha_detected",
            )
            self._raise_captcha_error("CAPTCHA detected")
        if await self._any_visible(_RATE_LIMIT_SELECTORS[provider]):
            logger.error(
                "web_session_manager.rate_limit_detected",
                provider=self.provider,
                url=self._page.url,
                error="browser_rate_limit_detected",
            )
            self._raise_rate_limit_error(f"{self.provider} browser rate limit detected")

    async def _any_visible(self, selectors: tuple[str, ...]) -> bool:
        page = self._page
        if page is None:
            return False
        for selector in selectors:
            try:
                if await page.locator(selector).is_visible(timeout=500):
                    return True
            except Exception:
                logger.debug(
                    "web_session_manager.selector_check_failed",
                    provider=self.provider,
                    selector=selector,
                )
        return False

    def _raise_auth_error(self, message: str) -> None:
        if self.provider == "grok":
            raise GrokSessionExpiredError(message)
        if self.provider == "twitter":
            raise TwitterSessionExpiredError(message)
        raise GeminiSessionExpiredError(message)

    def _raise_captcha_error(self, message: str) -> None:
        if self.provider == "grok":
            raise GrokCaptchaError(message)
        if self.provider == "twitter":
            raise TwitterCaptchaError(message)
        raise GeminiCaptchaError(message)

    def _raise_rate_limit_error(self, message: str) -> None:
        if self.provider == "grok":
            raise GrokBrowserRateLimitError(message)
        if self.provider == "twitter":
            raise TwitterBrowserRateLimitError(message)
        raise GeminiBrowserRateLimitError(message)

    async def maybe_reload_cookies(self) -> None:
        if self.cookie_path is None or self.profile_dir is not None:
            return
        if not self.cookie_path.exists():
            self._raise_auth_error(f"Cookie storage state file not found: {self.cookie_path}")

        current_mtime = self.cookie_path.stat().st_mtime
        if current_mtime <= self._last_cookie_mtime:
            return

        async with self._lock:
            if self._context is None:
                return
            logger.info("web_session_manager.reloading_cookies", provider=self.provider)
            state = json.loads(self.cookie_path.read_text(encoding="utf-8"))
            cookies = state.get("cookies") if isinstance(state, dict) else None
            if isinstance(cookies, list) and cookies:
                await self._context.add_cookies(cookies)
            self._last_cookie_mtime = current_mtime
            logger.info("web_session_manager.reloaded_cookies", provider=self.provider)

    async def start_new_conversation(self) -> None:
        page = await self.get_page()
        if self.provider == "gemini" and "gemini.google.com" in page.url.lower():
            await self.ensure_auth()
            return
        wait_until: Literal["commit", "domcontentloaded"] = (
            "commit" if self.provider == "gemini" else "domcontentloaded"
        )
        await page.goto(
            self.base_url if self.provider == "grok" else f"{self.base_url.rstrip('/')}/app",
            wait_until=wait_until,
            timeout=_navigation_timeout_ms(),
        )
        await self.ensure_auth()

    async def maybe_cleanup(self) -> None:
        self._success_count += 1
        if self.conv_cleanup_every_n <= 0:
            return
        if self._success_count % self.conv_cleanup_every_n != 0:
            return

        async with self._lock:
            if self._page is None:
                return
            try:
                await asyncio.wait_for(self._cleanup_conversations_unlocked(), timeout=self.cleanup_timeout_sec)
            except Exception as exc:
                logger.warning(
                    "web_session_manager.cleanup_failed",
                    provider=self.provider,
                    error=str(exc),
                )

    async def _cleanup_conversations_unlocked(self) -> None:
        page = self._page
        if page is None:
            return

        logger.info("web_session_manager.cleanup_started", provider=self.provider)
        await self._open_sidebar_if_needed(page)
        rows = await self._conversation_rows(page)
        delete_count = max(len(rows) - self.conv_keep_last_n, 0)
        if delete_count <= 0:
            logger.info(
                "web_session_manager.cleanup_skipped",
                provider=self.provider,
                conversation_count=len(rows),
                keep_last=self.conv_keep_last_n,
            )
            return

        deleted = 0
        for row in rows[self.conv_keep_last_n :]:
            if await self._delete_conversation_row(row):
                deleted += 1

        logger.info(
            "web_session_manager.cleanup_completed",
            provider=self.provider,
            conversation_count=len(rows),
            keep_last=self.conv_keep_last_n,
            deleted=deleted,
        )

    async def _conversation_rows(self, page: Page) -> list[Any]:
        provider = cast(Provider, self.provider)
        for selector in _CONVERSATION_SELECTORS[provider]:
            try:
                locator = page.locator(selector)
                count = await locator.count()
                if count > 0:
                    rows: list[Any] = []
                    for index in range(count):
                        row = locator.nth(index)
                        if await self._is_system_conversation_row(row):
                            continue
                        rows.append(row)
                    return rows
            except Exception as exc:
                logger.warning(
                    "web_session_manager.cleanup_selector_failed",
                    provider=self.provider,
                    selector=selector,
                    error=str(exc),
                )
        logger.warning("web_session_manager.cleanup_no_conversation_selector", provider=self.provider)
        return []

    async def _is_system_conversation_row(self, row: Any) -> bool:
        try:
            text = (await row.inner_text(timeout=300)).strip().lower()
        except Exception:
            return False
        return text in {"new conversation", "cuộc trò chuyện mới"}

    async def _open_sidebar_if_needed(self, page: Page) -> None:
        try:
            rows = await self._visible_conversation_count(page)
            if rows > 0:
                return
        except Exception:
            pass
        provider = cast(Provider, self.provider)
        for selector in _SIDEBAR_TOGGLE_SELECTORS[provider]:
            try:
                toggle = page.locator(selector).first
                if await toggle.is_visible(timeout=500):
                    await toggle.click(timeout=1000)
                    await asyncio.sleep(0.5)
                    return
            except Exception:
                continue

    async def _visible_conversation_count(self, page: Page) -> int:
        provider = cast(Provider, self.provider)
        for selector in _CONVERSATION_SELECTORS[provider]:
            locator = page.locator(selector)
            count = await locator.count()
            visible = 0
            for index in range(count):
                try:
                    if await locator.nth(index).is_visible(timeout=100):
                        visible += 1
                except Exception:
                    continue
            if visible > 0:
                return visible
        return 0

    async def _delete_conversation_row(self, row: Any) -> bool:
        page = self._page
        if page is None:
            return False
        row_text = ""
        try:
            row_text = (await row.inner_text(timeout=500)).strip()
        except Exception:
            row_text = ""

        # 1. Try to hover to reveal hidden buttons
        try:
            await row.hover(timeout=1500)
        except Exception:
            pass

        # 2. Try direct delete from within the row
        provider = cast(Provider, self.provider)
        for selector in _DELETE_SELECTORS[provider]:
            try:
                button = row.locator(selector).first
                if await button.is_visible(timeout=500):
                    await button.click(timeout=1000, force=True)
                    await self._confirm_delete_if_needed()
                    return True
            except Exception:
                continue

        # 3. Try to open menu then delete from page (menus are often portals)
        if await self._open_row_menu(row=row, row_text=row_text):
            for delete_selector in _DELETE_SELECTORS[provider]:
                try:
                    # Search in the whole page because menu is likely outside row DOM
                    delete_button = page.locator(delete_selector).first
                    if await delete_button.is_visible(timeout=500):
                        await delete_button.click(timeout=1000, force=True)
                        await self._confirm_delete_if_needed()
                        return True
                except Exception:
                    continue

        logger.warning("web_session_manager.cleanup_delete_control_missing", provider=self.provider)
        return False

    async def _open_row_menu(self, *, row: Any, row_text: str) -> bool:
        page = self._page
        if page is None:
            return False

        provider = cast(Provider, self.provider)
        for menu_selector in _MENU_SELECTORS[provider]:
            try:
                menu_button = row.locator(menu_selector).first
                if await menu_button.is_visible(timeout=500):
                    await menu_button.click(timeout=1000)
                    await asyncio.sleep(0.5)
                    return True
            except Exception:
                continue

        if provider == "gemini":
            try:
                opened = await row.evaluate(
                    """el => {
                        const container = el.closest('div, li, bard-sidenav-conversation') || el.parentElement;
                        const button = container?.querySelector(
                            "button[data-test-id='actions-menu-button'], button[aria-label^='Lựa chọn khác cho']"
                        );
                        if (!button) return false;
                        button.click();
                        return true;
                    }"""
                )
                if opened:
                    await asyncio.sleep(0.5)
                    return True
            except Exception:
                pass

        row_label = row_text[:40].strip()
        for menu_selector in _MENU_SELECTORS[provider]:
            try:
                buttons = page.locator(menu_selector)
                count = await buttons.count()
                for index in range(count):
                    button = buttons.nth(index)
                    aria = (await button.get_attribute("aria-label")) or ""
                    if provider == "gemini" and not aria.startswith("Lựa chọn khác cho"):
                        continue
                    if row_label and row_label not in aria:
                        continue
                    if await button.is_visible(timeout=100):
                        await button.click(timeout=1000)
                    else:
                        await button.evaluate("el => el.click()")
                    await asyncio.sleep(0.5)
                    return True
            except Exception:
                continue
        return False

    async def _confirm_delete_if_needed(self) -> None:
        page = self._page
        if page is None:
            return
        for selector in (
            "button:has-text('Delete')",
            "button:has-text('Xoá')",
            "button:has-text('Xóa')",
            "button:has-text('Archive')",
            "button:has-text('Confirm')",
            "button:has-text('Xác nhận')",
        ):
            try:
                button = page.locator(selector).first
                if await button.is_visible(timeout=500):
                    await button.click(timeout=1000, force=True)
                    return
            except Exception:
                continue
