"""Playwright-based I Ching automation client."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from src.iching._config import ICHING_URL
from src.iching._logging import log_info, log_success, log_warn
from src.iching.core.data_models import IChingResult
from src.iching.core.dom_parser import IChingDomParser

_RESULT_CONTAINER_SELECTOR = "div.ketqualapque"
_RESULT_TABLE_SELECTOR = "div.ketqualapque table.tbl-lap-que"
_DEFAULT_TIMEOUT_MS = 20_000


class PlaywrightIChingClient:
    """Fill luc-hao form with Playwright and parse result from page DOM."""

    def __init__(
        self,
        url: str = ICHING_URL,
        *,
        timeout_ms: int = _DEFAULT_TIMEOUT_MS,
        enable_legacy_image_fallback: bool = True,
    ) -> None:
        self.url = url
        self.timeout_ms = timeout_ms
        self.enable_legacy_image_fallback = enable_legacy_image_fallback
        self._parser = IChingDomParser()

    async def fetch_result(self, line_info: list[dict[str, bool]], *, _page: Any = None) -> IChingResult:
        if len(line_info) != 6:
            raise ValueError(f"line_info must contain exactly 6 entries, got {len(line_info)}")

        if _page is not None:
            return await self._fill_and_parse(_page, line_info)

        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:  # pragma: no cover
            raise ImportError(
                "playwright package is required. Install with `pip install playwright` and `playwright install chromium`."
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
        await page.goto(self.url, wait_until="domcontentloaded")

        # Tick IsTietKhi if present.
        if await page.locator("#IsTietKhi").count() > 0:
            await page.check("#IsTietKhi")

        for idx, info in enumerate(line_info, start=1):
            value = "1" if bool(info.get("is_solid")) else "0"
            await page.select_option(f"#Hao{idx}", value)
            if bool(info.get("is_red")):
                await page.check(f"#HaoDong{idx}")

        await page.click("[name='submitsearch']")
        await page.wait_for_load_state("networkidle")
        await page.wait_for_selector(_RESULT_CONTAINER_SELECTOR, timeout=self.timeout_ms)

        html = await page.content()

        try:
            result = self._parser.parse(html)
            log_success("Parsed I Ching result from DOM table")
            return result
        except ValueError as exc:
            # Legacy fallback for image-only render (site currently serves PNG inside ketqualapque).
            if not self.enable_legacy_image_fallback:
                raise

            if "image-only" not in str(exc).lower():
                raise

            fallback = await self._parse_from_image_fallback(page)
            if fallback is None:
                raise
            log_warn("DOM table not available; parsed via legacy image fallback")
            return fallback

    async def _parse_from_image_fallback(self, page: Any) -> IChingResult | None:
        api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
        if not api_key:
            raise ValueError("Result is image-only and GEMINI_TEXT_API_KEY is not set for legacy fallback")

        try:
            from src.iching.core.result_extractor import IChingResultExtractor
        except Exception as exc:  # pragma: no cover
            raise RuntimeError("Legacy result extractor is unavailable") from exc

        img_src = await page.get_attribute("div.ketqualapque img", "src")
        if not img_src:
            raise ValueError("Result is image-only but no image src found")

        img_url = urljoin(self.url, img_src)
        response = await page.context.request.get(img_url)
        if not response.ok:
            raise RuntimeError(f"Failed to fetch result image from {img_url}: HTTP {response.status}")

        image_bytes = await response.body()

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp:
                tmp.write(image_bytes)
                tmp_path = tmp.name

            result = IChingResultExtractor(api_key=api_key).extract_from_image(tmp_path)
            if result is None:
                raise RuntimeError("Legacy image extractor returned no result")
            return result
        finally:
            if tmp_path and Path(tmp_path).exists():
                try:
                    Path(tmp_path).unlink()
                except OSError:
                    pass
