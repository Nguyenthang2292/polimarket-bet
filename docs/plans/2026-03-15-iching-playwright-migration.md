# I Ching Playwright Migration Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace Selenium + Chrome + Gemini OCR pipeline with Playwright headless (self-bundled Chromium) + BeautifulSoup DOM parsing ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â zero Chrome system dependency, zero Gemini cost per divination.

**Architecture:** Playwright async fills the same form fields (`Hao1-6`, `HaoDong1-6`, `IsTietKhi`) on `simkinhdich.com/boi-dich/luc-hao`, waits for `div.ketqualapque` to be populated by JavaScript, then extracts page HTML. BeautifulSoup parses `table.tbl-lap-que` rows directly into `IChingResult` ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â no screenshot, no AI call. ECS Fargate uses `mcr.microsoft.com/playwright/python` base image which bundles Chromium.

**Tech Stack:** `playwright>=1.44` (async API), `beautifulsoup4>=4.12`, Python 3.12, ECS Fargate

---

## Context & Key Constraints

- **URL:** `https://simkinhdich.com/boi-dich/luc-hao`
- **Form fields confirmed:** `Hao1`ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Å“`Hao6` (select: `"1"` = solid, `"0"` = broken), `HaoDong1`ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Å“`HaoDong6` (checkbox), `IsTietKhi` (checkbox)
- **Result containers:** `div.ketqualapque` ÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢ `table.tbl-lap-que` (confirmed in page HTML)
- **httpx POST:** Does NOT work (server 500 ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â requires full browser session lifecycle)
- **Existing `web_automation.py`:** Kept as fallback/reference, not deleted
- **`result_extractor.py`:** Kept (still usable if DOM parsing fails), not deleted
- **`IChingResult` / `HaoInfo` data models:** Unchanged

---

## [DONE] Task 1: Add Dependencies

**Files:**
- Modify: `pyproject.toml`

**Step 1: Add playwright and beautifulsoup4**

In `pyproject.toml`, add to `dependencies`:

```toml
dependencies = [
    ...
    "playwright>=1.44",
    "beautifulsoup4>=4.12",
]
```

**Step 2: Sync dependencies**

```bash
uv sync
```

Expected: Resolves playwright and beautifulsoup4 without conflict.

**Step 3: Install Playwright browser**

```bash
.venv/Scripts/playwright install chromium --with-deps
```

Expected: Downloads Chromium (~150MB). Prints "Chromium X.X installed."

**Step 4: Verify install**

```bash
.venv/Scripts/python -c "from playwright.async_api import async_playwright; print('ok')"
.venv/Scripts/python -c "from bs4 import BeautifulSoup; print('ok')"
```

Expected: Both print `ok`.

**Step 5: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "deps: add playwright and beautifulsoup4 for iching DOM migration"
```

---

## [DONE] Task 2: DOM Inspection â€” Capture Live Result HTML

> **Purpose:** We know the result containers (`div.ketqualapque`, `table.tbl-lap-que`) but NOT the exact table row/cell structure. This task captures real HTML to inform the parser design.

**Files:**
- Create (temporary): `scripts/capture_iching_dom.py`

**Step 1: Create capture script**

```python
# scripts/capture_iching_dom.py
"""One-time script: submits a test divination and saves result HTML for parser design."""
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        await page.goto("https://simkinhdich.com/boi-dich/luc-hao", wait_until="networkidle")

        # Tick IsTietKhi
        await page.check("#IsTietKhi")

        # Fill 6 hao: test pattern (hao3 dong)
        test_lines = [
            {"solid": "1", "dong": False},  # hao1 (bottom)
            {"solid": "0", "dong": False},  # hao2
            {"solid": "1", "dong": True},   # hao3 ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â dong (red)
            {"solid": "1", "dong": False},  # hao4
            {"solid": "0", "dong": False},  # hao5
            {"solid": "1", "dong": False},  # hao6 (top)
        ]
        for i, line in enumerate(test_lines, 1):
            await page.select_option(f"#Hao{i}", line["solid"])
            if line["dong"]:
                await page.check(f"#HaoDong{i}")

        # Submit
        await page.click("[name='submitsearch']")

        # Wait for result to appear
        await page.wait_for_selector("div.ketqualapque table.tbl-lap-que", timeout=15000)

        # Save full HTML
        html = await page.content()
        out = Path("scripts/iching_result_sample.html")
        out.write_text(html, encoding="utf-8")
        print(f"Saved {len(html)} chars to {out}")

        # Also print just the result section
        result_html = await page.inner_html("div.ketqualapque")
        Path("scripts/iching_result_section.html").write_text(result_html, encoding="utf-8")
        print("Result section saved to scripts/iching_result_section.html")

        await browser.close()


asyncio.run(main())
```

**Step 2: Run it**

```bash
.venv/Scripts/python scripts/capture_iching_dom.py
```

Expected:
```
Saved XXXXX chars to scripts/iching_result_sample.html
Result section saved to scripts/iching_result_section.html
```

**Step 3: Inspect result section**

Open `scripts/iching_result_section.html` in browser. Identify:
- Exact `<tr>` structure per hÃƒÆ’Ã‚Â o row
- Column order (HÃƒÆ’Ã‚Â o, T/Ãƒâ€ Ã‚Â¯, LÃƒÂ¡Ã‚Â»Ã‚Â¥c ThÃƒÆ’Ã‚Â¢n, Can Chi, P.ThÃƒÂ¡Ã‚ÂºÃ‚Â§n, T.K for left table; LÃƒÂ¡Ã‚Â»Ã‚Â¥c ThÃƒÆ’Ã‚Â¢n, Can Chi, LÃƒÂ¡Ã‚Â»Ã‚Â¥c ThÃƒÆ’Ã‚Âº for right)
- How "hÃƒÆ’Ã‚Â o Ãƒâ€žÃ¢â‚¬ËœÃƒÂ¡Ã‚Â»Ã¢â€žÂ¢ng" (red text) is marked in HTML (CSS class? `style="color:red"`?)
- Where NhÃƒÂ¡Ã‚ÂºÃ‚Â­t thÃƒÂ¡Ã‚ÂºÃ‚Â§n / NguyÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¡t lÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¡nh are in the HTML

> **STOP HERE:** Document your findings in a comment at top of `dom_parser.py` before proceeding.

**Step 4: Commit capture script**

```bash
git add scripts/
git commit -m "chore: add iching DOM capture script for parser design"
```

---

## [DONE] Task 3: Implement `dom_parser.py`

> **Read `scripts/iching_result_section.html` carefully before writing this.**

**Files:**
- Create: `iching/core/dom_parser.py`
- Create: `tests/iching/test_dom_parser.py`

**Step 1: Write failing tests first**

Create `tests/iching/__init__.py` (empty file), then:

```python
# tests/iching/test_dom_parser.py
"""Tests for IChingDomParser ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â all use static HTML fixtures, no network calls."""
from pathlib import Path
import pytest
from modules.iching.core.dom_parser import IChingDomParser
from modules.iching.core.data_models import IChingResult, HaoInfo


# --- Fixtures: replace with actual HTML snippets from scripts/iching_result_section.html ---

SAMPLE_RESULT_HTML = """
<div class="container-cus ketqualapque">
  <!-- PASTE ACTUAL HTML FROM scripts/iching_result_section.html HERE -->
</div>
"""


def test_parse_returns_iching_result():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    assert isinstance(result, IChingResult)


def test_parse_nhat_than_and_nguyet_lenh():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    assert result.nhat_than  # non-empty string
    assert result.nguyet_lenh  # non-empty string


def test_parse_que_trai_has_6_haos():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    assert len(result.que_trai) == 6
    hao_numbers = {h.hao for h in result.que_trai}
    assert hao_numbers == {1, 2, 3, 4, 5, 6}


def test_parse_que_phai_has_6_haos():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    assert len(result.que_phai) == 6


def test_parse_the_vi_tri_is_valid():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    assert result.the_vi_tri is None or 1 <= result.the_vi_tri <= 6


def test_parse_ung_vi_tri_is_valid():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    assert result.ung_vi_tri is None or 1 <= result.ung_vi_tri <= 6


def test_parse_hao3_is_dong():
    """Test data has hao3 as dong (red)."""
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    hao3_trai = next((h for h in result.que_trai if h.hao == 3), None)
    assert hao3_trai is not None
    assert hao3_trai.is_dong is True


def test_parse_non_dong_hao_is_false():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    non_dong = [h for h in result.que_trai if h.hao != 3]
    assert all(not h.is_dong for h in non_dong)


def test_parse_que_phai_has_luc_thu():
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    for hao in result.que_phai:
        assert hao.luc_thu is not None  # right table always has luc_thu


def test_parse_raises_on_empty_html():
    parser = IChingDomParser()
    with pytest.raises(ValueError, match="ketqualapque"):
        parser.parse("<html><body></body></html>")
```

**Step 2: Run failing tests**

```bash
.venv/Scripts/pytest tests/iching/test_dom_parser.py -v 2>&1 | head -30
```

Expected: `ModuleNotFoundError: No module named 'modules.iching.core.dom_parser'`

**Step 3: Implement `dom_parser.py`**

> Adjust CSS selectors and parsing logic based on actual HTML observed in Task 2.

```python
# iching/core/dom_parser.py
"""
Parse IChingResult directly from HTML DOM returned by Playwright.
Replaces the Gemini OCR approach ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â no AI API call needed.

DOM structure (from inspection of simkinhdich.com/boi-dich/luc-hao result):
  div.ketqualapque
    ÃƒÂ¢Ã¢â‚¬Â Ã‚Â³ [info section: NhÃƒÂ¡Ã‚ÂºÃ‚Â­t thÃƒÂ¡Ã‚ÂºÃ‚Â§n, NguyÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¡t lÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¡nh]
    ÃƒÂ¢Ã¢â‚¬Â Ã‚Â³ table.tbl-lap-que  (left / que-trai)
    ÃƒÂ¢Ã¢â‚¬Â Ã‚Â³ table.tbl-lap-que  (right / que-phai)

!!! UPDATE THIS DOCSTRING after running Task 2 inspection !!!
"""
from __future__ import annotations

import re
from typing import Optional

from bs4 import BeautifulSoup, Tag

from modules.iching.core.data_models import HaoInfo, IChingResult


# Text patterns for hao dong detection ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â update based on actual HTML
_DONG_CSS_CLASS = "haodong"      # Adjust if website uses different class
_DONG_COLOR_PATTERN = re.compile(r"color\s*:\s*red", re.IGNORECASE)


class IChingDomParser:
    """Parse IChingResult from the HTML of div.ketqualapque."""

    def parse(self, html: str) -> IChingResult:
        """
        Parse full page HTML or ketqualapque section HTML.

        Raises:
            ValueError: If required DOM structure not found.
        """
        soup = BeautifulSoup(html, "html.parser")

        result_div = soup.select_one("div.ketqualapque")
        if result_div is None:
            raise ValueError("ketqualapque div not found ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â result may not have rendered yet")

        nhat_than = self._extract_info_field(result_div, "NhÃƒÂ¡Ã‚ÂºÃ‚Â­t thÃƒÂ¡Ã‚ÂºÃ‚Â§n")
        nguyet_lenh = self._extract_info_field(result_div, "NguyÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¡t lÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¡nh")

        tables = result_div.select("table.tbl-lap-que")
        if len(tables) < 2:
            raise ValueError(f"Expected 2 tbl-lap-que tables, found {len(tables)}")

        que_trai = self._parse_que_trai(tables[0])
        que_phai = self._parse_que_phai(tables[1])

        the_vi_tri = next((h.hao for h in que_trai if h.luc_than == "ThÃƒÂ¡Ã‚ÂºÃ‚Â¿"), None)
        ung_vi_tri = next((h.hao for h in que_trai if h.luc_than == "ÃƒÂ¡Ã‚Â»Ã‚Â¨ng"), None)
        tk_vi_tri = self._extract_tk(result_div)

        return IChingResult(
            nhat_than=nhat_than,
            nguyet_lenh=nguyet_lenh,
            que_trai=que_trai,
            que_phai=que_phai,
            the_vi_tri=the_vi_tri,
            ung_vi_tri=ung_vi_tri,
            tk_vi_tri=tk_vi_tri if tk_vi_tri else None,
        )

    def _extract_info_field(self, root: Tag, label: str) -> str:
        """Find a label:value pair in the info section. ADJUST based on actual HTML."""
        # Common pattern: <span>NhÃƒÂ¡Ã‚ÂºÃ‚Â­t thÃƒÂ¡Ã‚ÂºÃ‚Â§n:</span> <span>SÃƒÂ¡Ã‚Â»Ã‚Â­u-ThÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¢</span>
        # or <td>NhÃƒÂ¡Ã‚ÂºÃ‚Â­t thÃƒÂ¡Ã‚ÂºÃ‚Â§n</td><td>SÃƒÂ¡Ã‚Â»Ã‚Â­u-ThÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¢</td>
        # UPDATE THIS after Task 2 inspection
        text = root.get_text()
        match = re.search(rf"{re.escape(label)}\s*[:\s]\s*([^\n\r,]+)", text)
        if match:
            return match.group(1).strip()
        return ""

    def _parse_que_trai(self, table: Tag) -> list[HaoInfo]:
        """Parse left hexagram table. Rows are bottom-to-top (hao1 last in HTML)."""
        rows = table.select("tr")[1:]  # skip header row
        # Adjust slice/order based on actual table direction
        haos: list[HaoInfo] = []
        for hao_num, row in enumerate(reversed(rows), 1):
            cells = row.select("td")
            if len(cells) < 3:
                continue
            # ADJUST column indices based on actual HTML:
            # Typical: [Hao#, T/U, LucThan, CanChi, PThan, TK]
            luc_than = self._cell_text(cells, 2)
            can_chi = self._cell_text(cells, 3)
            phuc_than_text = self._cell_text(cells, 4)
            phuc_than = phuc_than_text if phuc_than_text and phuc_than_text != "-" else None
            is_dong = self._is_dong_cell(row)
            haos.append(HaoInfo(
                hao=hao_num,
                luc_than=luc_than,
                can_chi=can_chi,
                is_dong=is_dong,
                phuc_than=phuc_than,
            ))
        return haos

    def _parse_que_phai(self, table: Tag) -> list[HaoInfo]:
        """Parse right hexagram table. Has luc_thu column."""
        rows = table.select("tr")[1:]
        haos: list[HaoInfo] = []
        for hao_num, row in enumerate(reversed(rows), 1):
            cells = row.select("td")
            if len(cells) < 3:
                continue
            # ADJUST column indices based on actual HTML:
            # Typical: [LucThan, CanChi, LucThu, TK, Hao#]
            luc_than = self._cell_text(cells, 0)
            can_chi = self._cell_text(cells, 1)
            luc_thu = self._cell_text(cells, 2)
            haos.append(HaoInfo(
                hao=hao_num,
                luc_than=luc_than,
                can_chi=can_chi,
                luc_thu=luc_thu if luc_thu else None,
                is_dong=False,  # synced from que_trai downstream
            ))
        return haos

    def _is_dong_cell(self, row: Tag) -> bool:
        """Detect hao dong: red text or specific CSS class. ADJUST based on actual HTML."""
        # Check for color:red inline style
        style = row.get("style", "")
        if _DONG_COLOR_PATTERN.search(str(style)):
            return True
        # Check CSS class on row or any cell
        row_classes = " ".join(row.get("class", []))
        if _DONG_CSS_CLASS in row_classes:
            return True
        # Check cells for red styling
        for cell in row.select("td"):
            cell_style = cell.get("style", "")
            if _DONG_COLOR_PATTERN.search(str(cell_style)):
                return True
            cell_classes = " ".join(cell.get("class", []))
            if _DONG_CSS_CLASS in cell_classes:
                return True
        return False

    def _extract_tk(self, root: Tag) -> list[int]:
        """Extract TK positions. ADJUST based on actual HTML."""
        # Placeholder ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â update after inspection
        return []

    @staticmethod
    def _cell_text(cells: list[Tag], index: int) -> str:
        if index >= len(cells):
            return ""
        return cells[index].get_text(strip=True)
```

**Step 4: Update SAMPLE_RESULT_HTML fixture with real HTML from Task 2**

Open `scripts/iching_result_section.html`, copy the content into `SAMPLE_RESULT_HTML` in the test file.

**Step 5: Adjust parser column indices and selectors**

Based on actual HTML structure observed, update `_parse_que_trai`, `_parse_que_phai`, `_is_dong_cell`, and `_extract_info_field` column indices and CSS patterns.

**Step 6: Run tests**

```bash
.venv/Scripts/pytest tests/iching/test_dom_parser.py -v
```

Expected: All 10 tests PASS.

**Step 7: Commit**

```bash
git add iching/core/dom_parser.py tests/iching/ scripts/
git commit -m "feat(iching): add DOM parser replacing Gemini OCR for result extraction"
```

---

## [DONE] Task 4: Implement `playwright_automation.py`

**Files:**
- Create: `iching/core/playwright_automation.py`
- Create: `tests/iching/test_playwright_automation.py`

**Step 1: Write failing tests (all mocked ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â no real network)**

```python
# tests/iching/test_playwright_automation.py
"""Tests for PlaywrightIChingClient ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â network calls mocked via AsyncMock."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from modules.iching.core.playwright_automation import PlaywrightIChingClient
from modules.iching.core.data_models import IChingResult


LINE_INFO_ALL_SOLID = [{"is_solid": True, "is_red": False}] * 6
LINE_INFO_HAO3_DONG = [
    {"is_solid": True,  "is_red": False},
    {"is_solid": False, "is_red": False},
    {"is_solid": True,  "is_red": True},   # dong
    {"is_solid": False, "is_red": False},
    {"is_solid": True,  "is_red": False},
    {"is_solid": False, "is_red": False},
]


def test_init_sets_url():
    client = PlaywrightIChingClient(url="https://example.com/que")
    assert client.url == "https://example.com/que"


def test_requires_6_lines():
    client = PlaywrightIChingClient()
    with pytest.raises(ValueError, match="6"):
        import asyncio
        asyncio.run(client.fetch_result([{"is_solid": True, "is_red": False}] * 5))


@pytest.mark.asyncio
async def test_fetch_result_returns_iching_result(mock_playwright_page):
    """fetch_result returns IChingResult when DOM parser succeeds."""
    client = PlaywrightIChingClient()
    result = await client.fetch_result(LINE_INFO_HAO3_DONG, _page=mock_playwright_page)
    assert isinstance(result, IChingResult)


@pytest.mark.asyncio
async def test_form_fills_solid_hao(mock_playwright_page):
    client = PlaywrightIChingClient()
    await client.fetch_result(LINE_INFO_ALL_SOLID, _page=mock_playwright_page)
    # select_option called 6 times with value "1"
    calls = [str(c) for c in mock_playwright_page.select_option.call_args_list]
    assert sum("'1'" in c for c in calls) == 6


@pytest.mark.asyncio
async def test_form_fills_dong_hao(mock_playwright_page):
    client = PlaywrightIChingClient()
    await client.fetch_result(LINE_INFO_HAO3_DONG, _page=mock_playwright_page)
    # check called for IsTietKhi + HaoDong3 = 2 times
    assert mock_playwright_page.check.call_count >= 2


# conftest.py fixture for mock_playwright_page
# Add to tests/iching/conftest.py:
```

Create `tests/iching/conftest.py`:

```python
# tests/iching/conftest.py
from unittest.mock import AsyncMock, MagicMock
import pytest
from modules.iching.core.data_models import HaoInfo, IChingResult


FAKE_RESULT = IChingResult(
    nhat_than="SÃƒÂ¡Ã‚Â»Ã‚Â­u-ThÃƒÂ¡Ã‚Â»Ã¢â‚¬Â¢",
    nguyet_lenh="TÃƒÆ’Ã‚Â½-ThÃƒÂ¡Ã‚Â»Ã‚Â§y",
    que_trai=[HaoInfo(hao=i, luc_than="ThÃƒÆ’Ã‚Âª TÃƒÆ’Ã‚Â i", can_chi="TÃƒÆ’Ã‚Â½-ThÃƒÂ¡Ã‚Â»Ã‚Â§y") for i in range(1, 7)],
    que_phai=[HaoInfo(hao=i, luc_than="ThÃƒÆ’Ã‚Âª TÃƒÆ’Ã‚Â i", can_chi="TÃƒÆ’Ã‚Â½-ThÃƒÂ¡Ã‚Â»Ã‚Â§y", luc_thu="Thanh Long") for i in range(1, 7)],
    the_vi_tri=1,
    ung_vi_tri=4,
)


@pytest.fixture
def mock_playwright_page():
    page = AsyncMock()
    page.content = AsyncMock(return_value="<div class='ketqualapque'></div>")
    # Make dom_parser.parse return FAKE_RESULT
    with __import__("unittest.mock", fromlist=["patch"]).patch(
        "modules.iching.core.playwright_automation.IChingDomParser"
    ) as MockParser:
        MockParser.return_value.parse.return_value = FAKE_RESULT
        yield page
```

**Step 2: Run failing tests**

```bash
.venv/Scripts/pytest tests/iching/test_playwright_automation.py -v 2>&1 | head -20
```

Expected: `ModuleNotFoundError: No module named 'modules.iching.core.playwright_automation'`

**Step 3: Implement `playwright_automation.py`**

```python
# iching/core/playwright_automation.py
"""
Playwright-based I Ching form automation.

Replaces web_automation.py (Selenium) with:
- playwright.async_api (async, self-bundled Chromium)
- No system Chrome required
- Direct DOM extraction (no screenshot, no Gemini)
"""
from __future__ import annotations

import os
from typing import Any

from modules.common.ui.logging import log_error, log_info, log_success, log_warn
from modules.iching.core.data_models import IChingResult
from modules.iching.core.dom_parser import IChingDomParser

_DEFAULT_URL = os.environ.get("ICHING_URL", "https://simkinhdich.com/boi-dich/luc-hao")
_RESULT_SELECTOR = "div.ketqualapque table.tbl-lap-que"
_TIMEOUT_MS = 20_000


class PlaywrightIChingClient:
    """
    Fill the luc-hao form with Playwright headless Chromium and parse result from DOM.

    Usage:
        client = PlaywrightIChingClient()
        result = await client.fetch_result(line_info)
    """

    def __init__(self, url: str = _DEFAULT_URL) -> None:
        self.url = url
        self._parser = IChingDomParser()

    async def fetch_result(
        self,
        line_info: list[dict[str, bool]],
        *,
        _page: Any = None,  # injectable for tests
    ) -> IChingResult:
        """
        Submit the divination form and return parsed IChingResult.

        Args:
            line_info: List of 6 dicts {"is_solid": bool, "is_red": bool},
                       index 0 = hao1 (bottom), index 5 = hao6 (top).
            _page: Playwright Page object (injected in tests; created internally otherwise).

        Raises:
            ValueError: If line_info has fewer than 6 entries.
            RuntimeError: If the result DOM does not appear within timeout.
        """
        if len(line_info) < 6:
            raise ValueError(f"line_info must have at least 6 entries, got {len(line_info)}")

        if _page is not None:
            return await self._fill_and_parse(_page, line_info)

        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise ImportError(
                "playwright package is required. Install with: pip install playwright && playwright install chromium"
            ) from exc

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                return await self._fill_and_parse(page, line_info)
            finally:
                await browser.close()

    async def _fill_and_parse(self, page: Any, line_info: list[dict[str, bool]]) -> IChingResult:
        log_info(f"Navigating to {self.url}")
        await page.goto(self.url, wait_until="networkidle")

        # Tick IsTietKhi checkbox
        await page.check("#IsTietKhi")
        log_info("Checked IsTietKhi")

        # Fill each hao (line_info[0] = hao1 bottom, line_info[5] = hao6 top)
        for i, info in enumerate(line_info[:6], 1):
            value = "1" if info["is_solid"] else "0"
            await page.select_option(f"#Hao{i}", value)
            log_info(f"  Hao{i}: {'solid' if info['is_solid'] else 'broken'}")

            if info["is_red"]:
                await page.check(f"#HaoDong{i}")
                log_info(f"  HaoDong{i}: dong (red)")

        # Submit form
        await page.click("[name='submitsearch']")
        log_info("Submitted form, waiting for result DOM...")

        # Wait for JS to populate the result
        try:
            await page.wait_for_selector(_RESULT_SELECTOR, timeout=_TIMEOUT_MS)
        except Exception as exc:
            raise RuntimeError(
                f"Result DOM '{_RESULT_SELECTOR}' did not appear within {_TIMEOUT_MS}ms"
            ) from exc

        # Extract HTML and parse
        html = await page.content()
        log_success("Result DOM ready ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â parsing...")

        result = self._parser.parse(html)
        log_success(f"Parsed: Nhat than={result.nhat_than}, The={result.the_vi_tri}, Ung={result.ung_vi_tri}")
        return result
```

**Step 4: Run tests**

```bash
.venv/Scripts/pytest tests/iching/test_playwright_automation.py -v
```

Expected: All tests PASS.

**Step 5: Commit**

```bash
git add iching/core/playwright_automation.py tests/iching/
git commit -m "feat(iching): add PlaywrightIChingClient replacing Selenium web_automation"
```

---

## [DONE] Task 5: Wire into CLI and update `__init__.py` exports

**Files:**
- Modify: `iching/__init__.py`
- Modify: `iching/cli/main.py`

**Step 1: Add exports to `iching/__init__.py`**

```python
# Add to existing __all__ and imports in iching/__init__.py:
from modules.iching.core.playwright_automation import PlaywrightIChingClient
from modules.iching.core.dom_parser import IChingDomParser

# In __all__:
"PlaywrightIChingClient",
"IChingDomParser",
```

**Step 2: Read existing `iching/cli/main.py`**

Check current CLI entry point, then update it to call `PlaywrightIChingClient` instead of `fill_web_form`.

**Step 3: Update CLI to use Playwright path**

```python
# iching/cli/main.py ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â new async main
import asyncio
from modules.iching.core.hexagram import prepare_hexagram
from modules.iching.core.playwright_automation import PlaywrightIChingClient


async def _run() -> None:
    line_info = prepare_hexagram()
    client = PlaywrightIChingClient()
    result = await client.fetch_result(line_info)
    print(result.to_dict())


def main() -> None:
    asyncio.run(_run())
```

**Step 4: Smoke test locally**

```bash
.venv/Scripts/python -c "from iching.cli.main import main; main()"
```

Expected: Prints JSON of IChingResult (takes 10-20s for Playwright).

**Step 5: Commit**

```bash
git add iching/__init__.py iching/cli/main.py
git commit -m "feat(iching): wire PlaywrightIChingClient into CLI entry point"
```

---

## [DONE] Task 6: Update Dockerfile for Playwright

**Files:**
- Modify: `Dockerfile`
- Create: `Dockerfile.iching` (separate image for iching ECS task)

**Step 1: Create `Dockerfile.iching`**

```dockerfile
# Dockerfile.iching ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â ECS Fargate task for I Ching divination
# Uses official Playwright image: Chromium bundled, no system Chrome needed
FROM mcr.microsoft.com/playwright/python:v1.44.0-jammy

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e ".[dev]"

# Playwright browsers already in base image; install just chromium
RUN playwright install chromium

COPY src/ ./src/
COPY iching/ ./iching/

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

CMD ["python", "-m", "iching.cli.main"]
```

**Step 2: Build and verify**

```bash
docker build -f Dockerfile.iching -t iching-playwright:test .
```

Expected: Build succeeds. Image size ~1.5-2GB (Chromium included).

**Step 3: Test run in Docker**

```bash
docker run --rm \
  -e GEMINI_TEXT_API_KEY=... \
  -e ICHING_URL=https://simkinhdich.com/boi-dich/luc-hao \
  iching-playwright:test
```

Expected: Prints IChingResult JSON after ~15-20s.

**Step 4: Commit**

```bash
git add Dockerfile.iching
git commit -m "feat(iching): add Playwright-based Dockerfile for ECS Fargate deployment"
```

---

## [DONE] Task 7: Run Full Test Suite

**Step 1: Run all iching tests**

```bash
.venv/Scripts/pytest tests/iching/ -v --tb=short
```

Expected: All tests green.

**Step 2: Run full project tests**

```bash
.venv/Scripts/pytest tests/ -v --tb=short -x
```

Expected: No regressions.

**Step 3: Final commit**

```bash
git add .
git commit -m "feat(iching): complete Playwright + DOM parsing migration ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â remove Chrome/Gemini dependency"
```

---

## Summary of Changes

| | Before | After |
|---|---|---|
| Browser | System Chrome (Selenium) | Bundled Chromium (Playwright) |
| Result extraction | Screenshot ÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢ Gemini OCR | DOM parse ÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢ BeautifulSoup |
| AWS deployable | No (Chrome required) | Yes (ECS Fargate with playwright image) |
| Gemini API calls per divination | 1 | 0 |
| Latency (approx) | 45-90s | 15-25s |
| Existing `web_automation.py` | Active | Kept as legacy fallback |
| Existing `result_extractor.py` | Active | Kept as legacy fallback |

---

## Known Risks

| Risk | Mitigation |
|---|---|
| DOM parser column indices wrong | Task 2 captures real HTML before writing parser |
| Website changes result HTML structure | `IChingDomParser` is isolated ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â update one file |
| `wait_for_selector` times out | `_TIMEOUT_MS=20_000` configurable; add retry if needed |
| Playwright image size ~2GB | Acceptable for ECS Fargate; use `--slim` build if needed |

