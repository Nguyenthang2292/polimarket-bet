from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.iching.core.data_models import HaoInfo, IChingResult


FAKE_RESULT = IChingResult(
    nhat_than="Suu-Tho",
    nguyet_lenh="Ty-Thuy",
    que_trai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy") for i in range(1, 7)],
    que_phai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy", luc_thu="Thanh Long") for i in range(1, 7)],
    the_vi_tri=1,
    ung_vi_tri=4,
)


@pytest.fixture
def mock_playwright_page() -> Generator[AsyncMock, None, None]:
    page = AsyncMock()
    locator = AsyncMock()
    locator.count = AsyncMock(return_value=1)
    page.locator = MagicMock(return_value=locator)
    page.content = AsyncMock(return_value="<div class='ketqualapque'></div>")
    page.wait_for_selector = AsyncMock()
    page.wait_for_load_state = AsyncMock()
    page.goto = AsyncMock()
    page.check = AsyncMock()
    page.select_option = AsyncMock()
    page.click = AsyncMock()

    with patch("src.iching.core.playwright_automation.IChingDomParser") as parser_cls:
        parser_cls.return_value.parse.return_value = FAKE_RESULT
        yield page
