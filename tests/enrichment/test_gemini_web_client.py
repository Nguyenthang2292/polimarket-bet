import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock
from src.enrichment.gemini_web_client import GeminiWebClient
from src.enrichment.exceptions import GeminiAPIError, GeminiSessionExpiredError

@pytest.mark.asyncio
async def test_gemini_web_client_success():
    mock_session = AsyncMock()
    mock_page = AsyncMock()
    mock_session.get_page.return_value = mock_page
    
    # Mock finding response
    # locator() is synchronous
    mock_page.locator = MagicMock()
    mock_locator = AsyncMock()
    mock_page.locator.return_value = mock_locator
    mock_response = AsyncMock()
    mock_response.inner_text.return_value = "Gemini response"
    mock_locator.all.return_value = [mock_response]

    client = GeminiWebClient(session_manager=mock_session)
    result = await client.complete(prompt="hi")

    assert result == "Gemini response"
    assert client.last_metadata.fallback_used is False
    mock_session.start_new_conversation.assert_not_called()

@pytest.mark.asyncio
async def test_gemini_web_client_transient_fallback():
    mock_session = AsyncMock()
    mock_session.maybe_reload_cookies.side_effect = Exception("network error")
    
    fallback_client = AsyncMock()
    fallback_client.complete.return_value = "API response"
    
    client = GeminiWebClient(session_manager=mock_session, fallback_client=fallback_client)
    result = await client.complete(prompt="hi")

    assert result == "API response"
    assert client.last_metadata.fallback_used is True
    assert client._pin_to_api is True


@pytest.mark.asyncio
async def test_gemini_web_client_astart_preflights_api_readiness_method():
    mock_session = AsyncMock()

    class _Fallback:
        def __init__(self) -> None:
            self.preflight = AsyncMock()
            self._resolve_search_model_name = AsyncMock(return_value="gemini-search")

    fallback_client = _Fallback()

    client = GeminiWebClient(session_manager=mock_session, fallback_client=fallback_client)
    await client.astart()

    mock_session.start.assert_awaited_once()
    fallback_client.preflight.assert_awaited_once()
    fallback_client._resolve_search_model_name.assert_not_called()


@pytest.mark.asyncio
async def test_gemini_web_client_auth_error_no_fallback():
    mock_session = AsyncMock()
    mock_session.maybe_reload_cookies.side_effect = GeminiSessionExpiredError("expired")
    fallback_client = AsyncMock()

    client = GeminiWebClient(session_manager=mock_session, fallback_client=fallback_client)

    with pytest.raises(GeminiSessionExpiredError):
        await client.complete(prompt="hi")

    fallback_client.complete.assert_not_called()
    assert client.last_metadata.fallback_used is False


@pytest.mark.asyncio
async def test_gemini_web_client_fallback_failure_resets_metadata():
    mock_session = AsyncMock()
    mock_session.maybe_reload_cookies.side_effect = Exception("network error")
    fallback_client = AsyncMock()
    fallback_client.complete.side_effect = GeminiAPIError("api failed")

    client = GeminiWebClient(session_manager=mock_session, fallback_client=fallback_client)

    with pytest.raises(GeminiAPIError):
        await client.complete(prompt="hi")

    assert client.last_metadata.fallback_used is False


@pytest.mark.asyncio
async def test_gemini_complete_with_search_uses_ui_control_when_available():
    mock_session = AsyncMock()
    page = MagicMock()
    page.fill = AsyncMock()
    page.keyboard.press = AsyncMock()
    page.wait_for_selector = AsyncMock()
    mock_session.get_page.return_value = page

    search_control = AsyncMock()
    search_control.is_visible.return_value = True
    search_control.get_attribute.return_value = "false"
    search_holder = MagicMock()
    search_holder.first = search_control

    response = AsyncMock()
    response.inner_text.return_value = "Gemini response"
    response_locator = AsyncMock()
    response_locator.all.return_value = [response]

    empty_locator = AsyncMock()
    empty_locator.all.return_value = []

    def locator(selector: str):
        if selector == "button[aria-label*='Search']":
            return search_holder
        if selector == ".model-response-text":
            return response_locator
        return empty_locator

    page.locator.side_effect = locator
    client = GeminiWebClient(session_manager=mock_session)

    result = await client.complete_with_search("hi")

    assert result == "Gemini response"
    search_control.click.assert_awaited_once()
    page.fill.assert_awaited_once_with("rich-textarea .ql-editor", "hi", timeout=2000)


@pytest.mark.asyncio
async def test_gemini_search_control_timeout_continues_with_prompt_instruction(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("src.enrichment.gemini_web_client._SEARCH_CONTROL_TIMEOUT_SEC", 0.01)
    mock_session = AsyncMock()
    page = MagicMock()
    page.fill = AsyncMock()
    page.keyboard.press = AsyncMock()
    mock_session.get_page.return_value = page

    search_control = AsyncMock()

    async def slow_visible(*_args, **_kwargs):
        await asyncio.sleep(10)
        return True

    search_control.is_visible.side_effect = slow_visible
    search_holder = MagicMock()
    search_holder.first = search_control

    response = AsyncMock()
    response.inner_text.return_value = "Gemini response"
    response_locator = AsyncMock()
    response_locator.all.return_value = [response]

    body_locator = AsyncMock()
    body_locator.inner_text.return_value = "before"

    empty_locator = AsyncMock()
    empty_locator.all.return_value = []

    def locator(selector: str):
        if selector == "button[aria-label*='Search']":
            return search_holder
        if selector == ".model-response-text":
            return response_locator
        if selector == "body":
            return body_locator
        return empty_locator

    page.locator.side_effect = locator
    client = GeminiWebClient(session_manager=mock_session)

    result = await client.complete_with_search("hi")

    assert result == "Gemini response"
    filled_prompt = page.fill.await_args.args[1]
    assert "Use Google Search" in filled_prompt


@pytest.mark.asyncio
async def test_gemini_response_selector_variant():
    page = MagicMock()
    empty_locator = AsyncMock()
    empty_locator.all.return_value = []
    variant_locator = AsyncMock()
    response = AsyncMock()
    response.inner_text.return_value = " Variant response "
    variant_locator.all.return_value = [response]

    def locator(selector: str):
        if selector == "message-content":
            return variant_locator
        return empty_locator

    page.locator.side_effect = locator
    client = GeminiWebClient(session_manager=AsyncMock())

    assert await client._extract_latest_response(page) == "Variant response"


@pytest.mark.asyncio
async def test_gemini_response_extraction_skips_unreadable_candidates():
    page = MagicMock()
    first_locator = AsyncMock()
    unreadable = AsyncMock()
    unreadable.inner_text.side_effect = TimeoutError("element timed out")
    first_locator.all.return_value = [unreadable]

    second_locator = AsyncMock()
    response = AsyncMock()
    response.inner_text.return_value = "Usable response"
    second_locator.all.return_value = [response]

    empty_locator = AsyncMock()
    empty_locator.all.return_value = []

    def locator(selector: str):
        if selector == ".model-response-text":
            return first_locator
        if selector == "message-content":
            return second_locator
        return empty_locator

    page.locator.side_effect = locator
    client = GeminiWebClient(session_manager=AsyncMock())

    assert await client._extract_latest_response(page) == "Usable response"
    unreadable.inner_text.assert_awaited_once_with(timeout=1000)
    response.inner_text.assert_awaited_once_with(timeout=1000)
