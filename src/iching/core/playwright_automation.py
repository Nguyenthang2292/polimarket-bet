"""Playwright-based I Ching automation client."""

from __future__ import annotations

import importlib
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Protocol, cast
from urllib.parse import urljoin

from src.iching._config import ICHING_URL, IMAGES_DIR
from src.iching.core.data_models import IChingResult
from src.iching.core.dom_parser import IChingDomParser
from src.iching.utils.helpers import clean_images_folder

_log = logging.getLogger(__name__)

_RESULT_CONTAINER_SELECTOR = "div.ketqualapque"
_RESULT_TABLE_SELECTOR = "div.ketqualapque table.tbl-lap-que"
_DEFAULT_TIMEOUT_MS = 20_000


class _LocatorLike(Protocol):
    async def count(self) -> int: ...


class _APIResponseLike(Protocol):
    @property
    def ok(self) -> bool: ...

    @property
    def status(self) -> int: ...

    async def body(self) -> bytes: ...


class _APIRequestContextLike(Protocol):
    async def get(self, url: str) -> _APIResponseLike: ...


class _BrowserContextLike(Protocol):
    @property
    def request(self) -> _APIRequestContextLike: ...


class _PageLike(Protocol):
    @property
    def context(self) -> _BrowserContextLike: ...

    def locator(self, selector: str) -> _LocatorLike: ...

    async def goto(self, url: str, *, wait_until: str) -> Any: ...
    async def check(self, selector: str) -> Any: ...
    async def select_option(self, selector: str, value: str) -> Any: ...
    async def click(self, selector: str) -> Any: ...
    async def wait_for_load_state(self, state: str) -> Any: ...
    async def wait_for_selector(self, selector: str, *, timeout: int) -> Any: ...
    async def content(self) -> str: ...
    async def get_attribute(self, selector: str, name: str) -> str | None: ...
    async def screenshot(self, *, path: str | Path, full_page: bool = False) -> bytes: ...


class _BrowserLike(Protocol):
    async def new_page(self) -> _PageLike: ...
    async def close(self) -> Any: ...


class _ChromiumLike(Protocol):
    async def launch(self, *, headless: bool) -> _BrowserLike: ...


class _PlaywrightLike(Protocol):
    @property
    def chromium(self) -> _ChromiumLike: ...


class _AsyncPlaywrightContext(Protocol):
    async def __aenter__(self) -> _PlaywrightLike: ...
    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> Any: ...


async def _save_result_screenshot(page: _PageLike) -> Path:
    """Chụp toàn bộ trang kết quả và lưu vào IMAGES_DIR."""
    clean_images_folder()
    IMAGES_DIR.mkdir(exist_ok=True, parents=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    screenshot_path = IMAGES_DIR / f"iching_result_{timestamp}.png"
    await page.screenshot(path=screenshot_path, full_page=True)
    _log.info(f"Đã lưu screenshot kết quả: {screenshot_path}")
    return screenshot_path


def _load_async_playwright() -> Callable[[], _AsyncPlaywrightContext]:
    try:
        module: ModuleType = importlib.import_module("playwright.async_api")
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise ImportError(
            "playwright package is required. Install with `pip install playwright` and `playwright install chromium`."
        ) from exc

    async_playwright_obj = getattr(module, "async_playwright", None)
    if not callable(async_playwright_obj):  # pragma: no cover
        raise RuntimeError("playwright.async_api.async_playwright is not callable")

    return cast(Callable[[], _AsyncPlaywrightContext], async_playwright_obj)


class PlaywrightIChingClient:
    """Fill luc-hao form with Playwright and parse result from page DOM."""

    def __init__(
        self,
        url: str = ICHING_URL,
        *,
        timeout_ms: int = _DEFAULT_TIMEOUT_MS,
        enable_legacy_image_fallback: bool = True,
        local_first: bool = True,
        validate_local: bool = False,
    ) -> None:
        self.url = url
        self.timeout_ms = timeout_ms
        self.enable_legacy_image_fallback = enable_legacy_image_fallback
        self.local_first = local_first
        self.validate_local = validate_local
        self._parser = IChingDomParser()

    async def fetch_result(
        self,
        line_info: list[dict[str, bool]],
        *,
        dt: datetime | None = None,
        _page: _PageLike | None = None,
    ) -> IChingResult:
        if len(line_info) != 6:
            raise ValueError(f"line_info must contain exactly 6 entries, got {len(line_info)}")

        if _page is not None:
            return await self._fill_and_parse(_page, line_info)

        if self.local_first:
            lines, moving = _line_info_to_lines_moving(line_info)
            return await get_iching_result(
                lines,
                moving,
                dt=dt,
                validate=self.validate_local,
                url=self.url,
                timeout_ms=self.timeout_ms,
                no_fallback=not self.enable_legacy_image_fallback,
            )

        async_playwright = _load_async_playwright()

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                return await self._fill_and_parse(page, line_info)
            finally:
                await browser.close()

    async def _fill_and_parse(self, page: _PageLike, line_info: list[dict[str, bool]]) -> IChingResult:
        _log.info(f"Navigating to {self.url}")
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
            _log.info("Parsed I Ching result from DOM table")
            await _save_result_screenshot(page)
            return result
        except ValueError as exc:
            # Legacy fallback for image-only render (site currently serves PNG inside ketqualapque).
            if not self.enable_legacy_image_fallback:
                raise

            if "image-only" not in str(exc).lower():
                raise

            await _save_result_screenshot(page)
            fallback = await self._parse_from_image_fallback(page)
            if fallback is None:
                raise
            _log.warning("DOM table not available; parsed via legacy image fallback")
            return fallback

    async def _parse_from_image_fallback(self, page: _PageLike) -> IChingResult | None:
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


def _line_info_to_lines_moving(line_info: list[dict[str, bool]]) -> tuple[list[int], list[bool]]:
    if len(line_info) != 6:
        raise ValueError(f"line_info must contain exactly 6 entries, got {len(line_info)}")

    lines = [1 if bool(item.get("is_solid")) else 0 for item in line_info]
    moving = [bool(item.get("is_red")) for item in line_info]
    return lines, moving


def _lines_moving_to_line_info(lines: list[int], moving: list[bool]) -> list[dict[str, bool]]:
    if len(lines) != 6:
        raise ValueError(f"lines must contain exactly 6 entries, got {len(lines)}")
    if len(moving) != 6:
        raise ValueError(f"moving must contain exactly 6 entries, got {len(moving)}")
    if any(v not in (0, 1) for v in lines):
        raise ValueError("lines must only contain 0 or 1")

    return [{"is_solid": bool(lines[i]), "is_red": bool(moving[i])} for i in range(6)]


def _log_diff(local_result: IChingResult, web_result: IChingResult) -> None:
    local_dict = local_result.to_dict()
    web_dict = web_result.to_dict()
    if local_dict == web_dict:
        _log.info("Validation(local vs website): no diff")
        return

    diff_payload: dict[str, dict[str, object]] = {}
    all_keys = sorted(set(local_dict.keys()) | set(web_dict.keys()))
    for key in all_keys:
        if local_dict.get(key) != web_dict.get(key):
            diff_payload[key] = {"local": local_dict.get(key), "website": web_dict.get(key)}

    _log.warning("Validation(local vs website) diff: %s", json.dumps(diff_payload, ensure_ascii=False))


async def _playwright_build(
    line_info: list[dict[str, bool]],
    *,
    url: str,
    timeout_ms: int,
    no_fallback: bool,
) -> IChingResult:
    client = PlaywrightIChingClient(
        url=url,
        timeout_ms=timeout_ms,
        enable_legacy_image_fallback=not no_fallback,
        local_first=False,
        validate_local=False,
    )
    return await client.fetch_result(line_info)


async def get_iching_result(
    lines: list[int],
    moving: list[bool],
    dt: datetime | None = None,
    *,
    validate: bool = False,
    url: str = ICHING_URL,
    timeout_ms: int = _DEFAULT_TIMEOUT_MS,
    no_fallback: bool = False,
) -> IChingResult:
    """
    Local-first builder with Playwright fallback.

    If validate=True, run website builder too and log field-level differences.
    """

    line_info = _lines_moving_to_line_info(lines, moving)

    try:
        from src.iching.core.local_builder import an_que

        local_result = an_que(lines, moving, dt)
        if validate:
            try:
                web_result = await _playwright_build(
                    line_info,
                    url=url,
                    timeout_ms=timeout_ms,
                    no_fallback=no_fallback,
                )
                _log_diff(local_result, web_result)
            except Exception as exc:  # pragma: no cover - best-effort validator
                _log.warning("Validation skipped due to website error: %s", exc)
        return local_result
    except Exception as exc:
        _log.warning("LocalBuilder failed (%s), falling back to Playwright", exc)
        return await _playwright_build(
            line_info,
            url=url,
            timeout_ms=timeout_ms,
            no_fallback=no_fallback,
        )
