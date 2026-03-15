"""Tests for PlaywrightIChingClient (all mocked, no network)."""

from __future__ import annotations

import pytest

from src.iching.core.data_models import IChingResult
from src.iching.core.playwright_automation import PlaywrightIChingClient


LINE_INFO_ALL_SOLID = [{"is_solid": True, "is_red": False}] * 6
LINE_INFO_HAO3_DONG = [
    {"is_solid": True, "is_red": False},
    {"is_solid": False, "is_red": False},
    {"is_solid": True, "is_red": True},
    {"is_solid": False, "is_red": False},
    {"is_solid": True, "is_red": False},
    {"is_solid": False, "is_red": False},
]


def test_init_sets_url() -> None:
    client = PlaywrightIChingClient(url="https://example.com/que")
    assert client.url == "https://example.com/que"


@pytest.mark.asyncio
async def test_requires_6_lines() -> None:
    client = PlaywrightIChingClient()
    with pytest.raises(ValueError, match="exactly 6"):
        await client.fetch_result([{"is_solid": True, "is_red": False}] * 5)


@pytest.mark.asyncio
async def test_fetch_result_returns_iching_result(mock_playwright_page) -> None:
    client = PlaywrightIChingClient()
    result = await client.fetch_result(LINE_INFO_HAO3_DONG, _page=mock_playwright_page)
    assert isinstance(result, IChingResult)


@pytest.mark.asyncio
async def test_form_fills_solid_hao(mock_playwright_page) -> None:
    client = PlaywrightIChingClient()
    await client.fetch_result(LINE_INFO_ALL_SOLID, _page=mock_playwright_page)

    calls = [str(c) for c in mock_playwright_page.select_option.call_args_list]
    assert sum("'1'" in c for c in calls) == 6


@pytest.mark.asyncio
async def test_form_fills_dong_hao(mock_playwright_page) -> None:
    client = PlaywrightIChingClient()
    await client.fetch_result(LINE_INFO_HAO3_DONG, _page=mock_playwright_page)

    # IsTietKhi + HaoDong3
    assert mock_playwright_page.check.call_count >= 2
