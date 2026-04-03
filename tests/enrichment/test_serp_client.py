from __future__ import annotations

import httpx
import pytest
import respx

from src.enrichment.exceptions import SerpAPIAuthError, SerpAPIQuotaError
from src.enrichment.serp_client import SerpApiClient


SERP_BASE = "https://serpapi.com/search"


def _client() -> SerpApiClient:
    return SerpApiClient(api_key="test-serp-key", max_results=3, timeout=10.0)


@respx.mock
@pytest.mark.asyncio
async def test_search_news_returns_serp_results_in_expected_shape() -> None:
    respx.get(SERP_BASE).mock(
        return_value=httpx.Response(
            200,
            json={
                "news_results": [
                    {
                        "title": "Breaking update",
                        "snippet": "Important injury update",
                        "source": "ESPN",
                        "link": "https://example.com/news",
                        "date": "2026-04-01",
                    }
                ]
            },
        ),
    )

    results = await _client().search_news("soccer mkt-001")

    assert len(results) == 1
    result = results[0]
    assert result.title == "Breaking update"
    assert result.snippet == "Important injury update"
    assert result.source == "ESPN"
    assert result.link == "https://example.com/news"
    assert result.published_date == "2026-04-01"


@respx.mock
@pytest.mark.asyncio
async def test_search_news_raises_quota_error_on_http_429() -> None:
    respx.get(SERP_BASE).mock(
        return_value=httpx.Response(429, json={"error": "Too many requests"}),
    )

    with pytest.raises(SerpAPIQuotaError):
        await _client().search_news("soccer mkt-001")


@respx.mock
@pytest.mark.asyncio
async def test_search_news_raises_quota_error_on_body_text_signal() -> None:
    """HTTP 200 với body chứa 'Your account has run out' cũng phải raise quota error.

    SerpAPI đôi khi trả HTTP 200 thay vì 429 khi quota hết — code đã handle
    trường hợp này nhưng cần có test riêng vì đây là path khác với HTTP 429.
    """
    respx.get(SERP_BASE).mock(
        return_value=httpx.Response(
            200,
            json={"error": "Your account has run out of searches."},
        ),
    )

    with pytest.raises(SerpAPIQuotaError):
        await _client().search_news("soccer")


@respx.mock
@pytest.mark.asyncio
async def test_search_news_raises_auth_error_on_http_401() -> None:
    respx.get(SERP_BASE).mock(
        return_value=httpx.Response(401, text="Unauthorized"),
    )

    with pytest.raises(SerpAPIAuthError):
        await _client().search_news("soccer")


@respx.mock
@pytest.mark.asyncio
async def test_search_news_prioritizes_news_results_over_organic_results() -> None:
    respx.get(SERP_BASE).mock(
        return_value=httpx.Response(
            200,
            json={
                "news_results": [
                    {
                        "title": "News title",
                        "snippet": "News snippet",
                        "source": "Reuters",
                        "link": "https://example.com/news-priority",
                        "date": "2026-04-02",
                    }
                ],
                "organic_results": [
                    {
                        "title": "Organic title",
                        "snippet": "Organic snippet",
                        "source": "Blog",
                        "link": "https://example.com/organic",
                        "date": "2026-03-31",
                    }
                ],
            },
        ),
    )

    results = await _client().search_news("soccer mkt-001")

    assert len(results) == 1
    assert results[0].title == "News title"
    assert results[0].link == "https://example.com/news-priority"
