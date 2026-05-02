from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.enrichment.exceptions import (
    GeminiBrowserRateLimitError,
    GeminiCaptchaError,
    GrokSessionExpiredError,
)
from src.enrichment.web_session_manager import WebSessionManager


def _cookie_file(tmp_path: Path) -> Path:
    path = tmp_path / "cookies.json"
    path.write_text(json.dumps({"cookies": []}), encoding="utf-8")
    return path


def _page_with_visible_selectors(visible: set[str], *, url: str = "https://grok.com/") -> MagicMock:
    page = MagicMock()
    page.url = url
    page.add_init_script = AsyncMock()
    page.close = AsyncMock()
    page.goto = AsyncMock()

    def locator(selector: str) -> MagicMock:
        item = MagicMock()
        item.is_visible = AsyncMock(return_value=selector in visible)
        return item

    page.locator.side_effect = locator
    return page


@pytest.mark.asyncio
async def test_web_session_manager_start(tmp_path: Path) -> None:
    cookie_path = _cookie_file(tmp_path)
    with patch("src.enrichment.web_session_manager.async_playwright") as mock_pw:
        mock_cm = AsyncMock()
        mock_pw.return_value = mock_cm
        mock_instance = AsyncMock()
        mock_cm.start.return_value = mock_instance

        mock_browser = AsyncMock()
        mock_instance.chromium.launch.return_value = mock_browser
        mock_context = AsyncMock()
        mock_browser.new_context.return_value = mock_context
        mock_page = _page_with_visible_selectors(set())
        mock_context.new_page.return_value = mock_page

        manager = WebSessionManager(
            provider="grok",
            base_url="https://grok.com",
            cookie_path=cookie_path,
            headless=True,
        )
        await manager.start()

        assert manager._page == mock_page
        mock_browser.new_context.assert_called_once_with(storage_state=str(cookie_path))
        mock_page.goto.assert_called_once_with(
            "https://grok.com",
            wait_until="domcontentloaded",
            timeout=60000,
        )


@pytest.mark.asyncio
async def test_web_session_manager_start_fails_fast_without_cookie_file(tmp_path: Path) -> None:
    missing_cookie = tmp_path / "missing.json"
    manager = WebSessionManager(
        provider="grok",
        base_url="https://grok.com",
        cookie_path=missing_cookie,
    )

    with patch("src.enrichment.web_session_manager.async_playwright") as mock_pw:
        with pytest.raises(GrokSessionExpiredError, match="Cookie storage state file not found"):
            await manager.start()

    mock_pw.assert_not_called()


@pytest.mark.asyncio
async def test_web_session_manager_prefers_profile_over_cookie(tmp_path: Path) -> None:
    cookie_path = tmp_path / "missing.json"
    profile_dir = tmp_path / "profile"
    with patch("src.enrichment.web_session_manager.async_playwright") as mock_pw:
        mock_cm = AsyncMock()
        mock_pw.return_value = mock_cm
        mock_instance = AsyncMock()
        mock_cm.start.return_value = mock_instance

        mock_context = AsyncMock()
        mock_instance.chromium.launch_persistent_context.return_value = mock_context
        mock_page = _page_with_visible_selectors(set())
        mock_context.new_page.return_value = mock_page

        manager = WebSessionManager(
            provider="grok",
            base_url="https://grok.com",
            cookie_path=cookie_path,
            profile_dir=profile_dir,
        )
        await manager.start()

    mock_instance.chromium.launch_persistent_context.assert_called_once()
    mock_instance.chromium.launch.assert_not_called()


@pytest.mark.asyncio
async def test_web_session_manager_ensure_auth_redirect() -> None:
    manager = WebSessionManager(provider="grok", base_url="https://grok.com")
    manager._page = _page_with_visible_selectors(set(), url="https://grok.com/login")

    with pytest.raises(GrokSessionExpiredError, match="Redirected to login page"):
        await manager.ensure_auth()


@pytest.mark.asyncio
async def test_web_session_manager_ensure_auth_captcha() -> None:
    manager = WebSessionManager(provider="gemini", base_url="https://gemini.google.com")
    manager._page = _page_with_visible_selectors(
        {"iframe[src*='recaptcha']"},
        url="https://gemini.google.com/app",
    )

    with pytest.raises(GeminiCaptchaError, match="CAPTCHA detected"):
        await manager.ensure_auth()


@pytest.mark.asyncio
async def test_web_session_manager_ensure_auth_rate_limit() -> None:
    manager = WebSessionManager(provider="gemini", base_url="https://gemini.google.com")
    manager._page = _page_with_visible_selectors(
        {"text=daily limit"},
        url="https://gemini.google.com/app",
    )

    with pytest.raises(GeminiBrowserRateLimitError, match="browser rate limit"):
        await manager.ensure_auth()


@pytest.mark.asyncio
async def test_maybe_reload_cookies_ignores_changed_file_before_context(tmp_path: Path) -> None:
    cookie_path = _cookie_file(tmp_path)
    manager = WebSessionManager(provider="grok", base_url="https://grok.com", cookie_path=cookie_path)

    await manager.maybe_reload_cookies()

    assert manager._last_cookie_mtime == 0.0


@pytest.mark.asyncio
async def test_maybe_reload_cookies_adds_new_cookies(tmp_path: Path) -> None:
    cookie_path = _cookie_file(tmp_path)
    cookie_path.write_text(json.dumps({"cookies": [{"name": "sid", "value": "1", "domain": ".grok.com", "path": "/"}]}), encoding="utf-8")

    manager = WebSessionManager(provider="grok", base_url="https://grok.com", cookie_path=cookie_path)
    manager._last_cookie_mtime = 0.0
    manager._context = AsyncMock()

    await manager.maybe_reload_cookies()

    manager._context.add_cookies.assert_awaited_once()
    assert manager._last_cookie_mtime == pytest.approx(cookie_path.stat().st_mtime)


@pytest.mark.asyncio
async def test_cleanup_runs_on_cadence_and_keeps_recent_rows() -> None:
    manager = WebSessionManager(
        provider="grok",
        base_url="https://grok.com",
        conv_cleanup_every_n=2,
        conv_keep_last_n=2,
    )
    manager._page = MagicMock()
    rows = [object(), object(), object(), object()]
    manager._conversation_rows = AsyncMock(return_value=rows)  # type: ignore[method-assign]
    manager._delete_conversation_row = AsyncMock(return_value=True)  # type: ignore[method-assign]

    await manager.maybe_cleanup()
    manager._conversation_rows.assert_not_called()

    await manager.maybe_cleanup()
    manager._conversation_rows.assert_awaited_once()
    assert manager._delete_conversation_row.await_args_list == [
        ((rows[2],),),
        ((rows[3],),),
    ]


@pytest.mark.asyncio
async def test_cleanup_disabled_never_runs() -> None:
    manager = WebSessionManager(
        provider="grok",
        base_url="https://grok.com",
        conv_cleanup_every_n=0,
    )
    manager._page = MagicMock()
    manager._cleanup_conversations_unlocked = AsyncMock()  # type: ignore[method-assign]

    await manager.maybe_cleanup()
    await manager.maybe_cleanup()

    manager._cleanup_conversations_unlocked.assert_not_called()


@pytest.mark.asyncio
async def test_cleanup_selector_drift_does_not_fail_request() -> None:
    manager = WebSessionManager(provider="gemini", base_url="https://gemini.google.com", conv_cleanup_every_n=1)
    page = MagicMock()
    page.locator.side_effect = RuntimeError("selector drift")
    manager._page = page

    await manager.maybe_cleanup()

    assert manager._success_count == 1


@pytest.mark.asyncio
async def test_cleanup_timeout_does_not_fail_request() -> None:
    manager = WebSessionManager(
        provider="grok",
        base_url="https://grok.com",
        conv_cleanup_every_n=1,
        cleanup_timeout_sec=1.0,
    )
    manager._page = MagicMock()

    async def slow_cleanup() -> None:
        await asyncio.sleep(2.0)

    manager._cleanup_conversations_unlocked = slow_cleanup  # type: ignore[method-assign]

    await manager.maybe_cleanup()

    assert manager._success_count == 1


@pytest.mark.asyncio
async def test_start_new_conversation_reuses_existing_gemini_app_page() -> None:
    manager = WebSessionManager(provider="gemini", base_url="https://gemini.google.com")
    page = _page_with_visible_selectors(set(), url="https://gemini.google.com/app")
    manager._page = page

    await manager.start_new_conversation()

    page.goto.assert_not_awaited()


@pytest.mark.asyncio
async def test_start_new_conversation_uses_commit_navigation_for_gemini_when_offsite() -> None:
    manager = WebSessionManager(provider="gemini", base_url="https://gemini.google.com")
    page = _page_with_visible_selectors(set(), url="about:blank")
    manager._page = page

    await manager.start_new_conversation()

    page.goto.assert_awaited_once_with(
        "https://gemini.google.com/app",
        wait_until="commit",
        timeout=60000,
    )


@pytest.mark.asyncio
async def test_start_new_conversation_keeps_domcontentloaded_for_grok() -> None:
    manager = WebSessionManager(provider="grok", base_url="https://grok.com")
    page = _page_with_visible_selectors(set(), url="https://grok.com")
    manager._page = page

    await manager.start_new_conversation()

    page.goto.assert_awaited_once_with(
        "https://grok.com",
        wait_until="domcontentloaded",
        timeout=60000,
    )


@pytest.mark.asyncio
async def test_conversation_rows_uses_first_matching_provider_selector() -> None:
    manager = WebSessionManager(provider="gemini", base_url="https://gemini.google.com")
    page = MagicMock()
    first_locator = MagicMock()
    first_locator.count = AsyncMock(return_value=0)
    second_locator = MagicMock()
    second_locator.count = AsyncMock(return_value=2)
    rows = [MagicMock(name="row0"), MagicMock(name="row1")]
    second_locator.nth.side_effect = rows
    page.locator.side_effect = [first_locator, second_locator]

    result = await manager._conversation_rows(page)

    assert result == rows


@pytest.mark.asyncio
async def test_delete_conversation_row_uses_menu_portal_fallback() -> None:
    manager = WebSessionManager(provider="grok", base_url="https://grok.com")
    page = MagicMock()
    manager._page = page

    row = MagicMock()
    row.hover = AsyncMock()

    hidden_direct = MagicMock()
    hidden_direct.is_visible = AsyncMock(return_value=False)
    menu_button = MagicMock()
    menu_button.is_visible = AsyncMock(return_value=True)
    menu_button.click = AsyncMock()

    def row_locator(selector: str) -> MagicMock:
        holder = MagicMock()
        holder.first = menu_button if "More" in selector else hidden_direct
        return holder

    row.locator.side_effect = row_locator

    delete_button = MagicMock()
    delete_button.is_visible = AsyncMock(return_value=True)
    delete_button.click = AsyncMock()
    page_holder = MagicMock()
    page_holder.first = delete_button
    page.locator.return_value = page_holder
    manager._confirm_delete_if_needed = AsyncMock()  # type: ignore[method-assign]

    assert await manager._delete_conversation_row(row) is True
    menu_button.click.assert_awaited_once()
    delete_button.click.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_conversation_row_missing_controls_returns_false() -> None:
    manager = WebSessionManager(provider="grok", base_url="https://grok.com")
    page = MagicMock()
    manager._page = page

    row = MagicMock()
    row.hover = AsyncMock()
    hidden = MagicMock()
    hidden.is_visible = AsyncMock(return_value=False)
    holder = MagicMock()
    holder.first = hidden
    row.locator.return_value = holder

    assert await manager._delete_conversation_row(row) is False
