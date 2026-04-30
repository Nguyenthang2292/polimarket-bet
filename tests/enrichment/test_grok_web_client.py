import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.enrichment.grok_web_client import GrokWebClient, _is_grok_progress_line
from src.enrichment.exceptions import GrokAPIError, GrokCaptchaError, GrokSessionExpiredError, GrokTimeoutError

@pytest.mark.asyncio
async def test_grok_web_client_success():
    mock_session = AsyncMock()
    mock_page = AsyncMock()
    mock_session.get_page.return_value = mock_page
    
    # Mock finding response
    # locator() is synchronous
    mock_page.locator = MagicMock()
    mock_locator = AsyncMock()
    mock_page.locator.return_value = mock_locator
    mock_response = AsyncMock()
    mock_response.inner_text.return_value = "Grok response"
    mock_locator.all.return_value = [mock_response]

    client = GrokWebClient(session_manager=mock_session)
    result = await client.chat_complete(model="web-default", messages=[{"role": "user", "content": "hi"}])

    assert result == "Grok response"
    assert client.last_metadata.fallback_used is False
    mock_session.start_new_conversation.assert_called()

@pytest.mark.asyncio
async def test_grok_web_client_auth_error_no_fallback():
    mock_session = AsyncMock()
    # Simulate auth error in web path
    mock_session.maybe_reload_cookies.side_effect = GrokSessionExpiredError("expired")
    
    fallback_client = AsyncMock()
    client = GrokWebClient(session_manager=mock_session, fallback_client=fallback_client)

    with pytest.raises(GrokSessionExpiredError):
        await client.chat_complete(model="web-default", messages=[{"role": "user", "content": "hi"}])
    
    fallback_client.chat_complete.assert_not_called()

@pytest.mark.asyncio
async def test_grok_web_client_transient_fallback():
    mock_session = AsyncMock()
    # Simulate transient error in web path
    mock_session.maybe_reload_cookies.side_effect = Exception("network error")
    
    fallback_client = AsyncMock()
    fallback_client.chat_complete.return_value = "API response"
    
    client = GrokWebClient(session_manager=mock_session, fallback_client=fallback_client)
    result = await client.chat_complete(model="web-default", messages=[{"role": "user", "content": "hi"}])

    assert result == "API response"
    assert client.last_metadata.fallback_used is True
    assert client._pin_to_api is True

@pytest.mark.asyncio
async def test_grok_web_client_pin_scope():
    mock_session = AsyncMock()
    mock_session.maybe_reload_cookies.side_effect = Exception("network error")
    
    fallback_client = AsyncMock()
    fallback_client.chat_complete.return_value = "API response"
    
    client = GrokWebClient(session_manager=mock_session, fallback_client=fallback_client)
    
    # First call triggers fallback and pinning
    await client.chat_complete(model="web-default", messages=[{"role": "user", "content": "hi"}])
    assert client._pin_to_api is True
    
    # Second call should use API directly without trying web
    mock_session.maybe_reload_cookies.reset_mock()
    await client.chat_complete(model="web-default", messages=[{"role": "user", "content": "hi again"}])
    mock_session.maybe_reload_cookies.assert_not_called()
    
    # After reset_pin, should try web again
    client.reset_pin()
    assert client._pin_to_api is False
    await client.chat_complete(model="web-default", messages=[{"role": "user", "content": "hi third"}])
    mock_session.maybe_reload_cookies.assert_called()


@pytest.mark.asyncio
async def test_grok_web_client_response_selector_variant():
    page = MagicMock()
    empty_locator = AsyncMock()
    empty_locator.all.return_value = []
    variant_locator = AsyncMock()
    response = AsyncMock()
    response.inner_text.return_value = " Variant response "
    variant_locator.all.return_value = [response]

    def locator(selector: str):
        if selector == "[data-testid*='assistant']":
            return variant_locator
        return empty_locator

    page.locator.side_effect = locator
    client = GrokWebClient(session_manager=AsyncMock())

    assert await client._extract_latest_response(page) == "Variant response"


def test_grok_progress_lines_are_filtered() -> None:
    assert _is_grok_progress_line("Identifying next opponent • 2s")
    assert _is_grok_progress_line("Searched 𝕏")
    assert _is_grok_progress_line("Warriors next game OR upcoming")
    assert _is_grok_progress_line("2 posts")
    assert not _is_grok_progress_line("The market is materially mispriced based on current form.")


@pytest.mark.asyncio
async def test_grok_web_client_fallback_failure_resets_metadata():
    mock_session = AsyncMock()
    mock_session.maybe_reload_cookies.side_effect = Exception("network error")
    fallback_client = AsyncMock()
    fallback_client.chat_complete.side_effect = GrokAPIError("api failed")

    client = GrokWebClient(session_manager=mock_session, fallback_client=fallback_client)

    with pytest.raises(GrokAPIError):
        await client.chat_complete(model="web-default", messages=[{"role": "user", "content": "hi"}])

    assert client.last_metadata.fallback_used is False


@pytest.mark.asyncio
async def test_grok_startup_captcha_auto_switches_to_headed():
    mock_session = AsyncMock()
    mock_session.headless = True
    mock_session.start.side_effect = [GrokCaptchaError("captcha"), None]

    client = GrokWebClient(session_manager=mock_session)
    await client.astart()

    assert mock_session.headless is False
    assert mock_session.start.await_count == 2


@pytest.mark.asyncio
async def test_grok_startup_captcha_no_switch_when_guard_disabled():
    mock_session = AsyncMock()
    mock_session.headless = True
    mock_session.start.side_effect = GrokCaptchaError("captcha")

    client = GrokWebClient(session_manager=mock_session)
    with patch.dict(os.environ, {"GROK_AUTO_HEADFUL_ON_STARTUP_CAPTCHA": "false"}, clear=False):
        with pytest.raises(GrokCaptchaError):
            await client.astart()

    assert mock_session.headless is True
    assert mock_session.start.await_count == 1
