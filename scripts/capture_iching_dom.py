"""One-time script: submits a test divination and saves result HTML for parser design."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Protocol, TypedDict, cast

from playwright.async_api import TimeoutError as PlaywrightTimeoutError  # type: ignore[import-not-found]
from playwright.async_api import async_playwright  # type: ignore[import-not-found]


class _LineSpec(TypedDict):
    solid: str
    dong: bool


class _LocatorProtocol(Protocol):
    async def count(self) -> int: ...


class _PageProtocol(Protocol):
    async def goto(self, url: str, *, wait_until: str) -> object: ...

    async def check(self, selector: str) -> object: ...

    async def select_option(self, selector: str, value: str) -> object: ...

    async def click(self, selector: str) -> object: ...

    async def wait_for_load_state(self, state: str) -> object: ...

    async def wait_for_selector(self, selector: str, *, timeout: int) -> object: ...

    async def content(self) -> str: ...

    def locator(self, selector: str) -> _LocatorProtocol: ...

    async def inner_html(self, selector: str) -> str: ...


class _BrowserProtocol(Protocol):
    async def new_page(self) -> _PageProtocol: ...

    async def close(self) -> object: ...


class _ChromiumProtocol(Protocol):
    async def launch(self, *, headless: bool) -> _BrowserProtocol: ...


class _PlaywrightProtocol(Protocol):
    chromium: _ChromiumProtocol


async def main() -> None:
    async with cast(Any, async_playwright)() as p_any:
        p: _PlaywrightProtocol = cast(_PlaywrightProtocol, p_any)
        browser: _BrowserProtocol = await p.chromium.launch(headless=True)
        page: _PageProtocol = await browser.new_page()

        await page.goto("https://simkinhdich.com/boi-dich/luc-hao", wait_until="domcontentloaded")

        await page.check("#IsTietKhi")

        test_lines: list[_LineSpec] = [
            {"solid": "1", "dong": False},
            {"solid": "0", "dong": False},
            {"solid": "1", "dong": True},
            {"solid": "1", "dong": False},
            {"solid": "0", "dong": False},
            {"solid": "1", "dong": False},
        ]
        for i, line in enumerate(test_lines, 1):
            await page.select_option(f"#Hao{i}", line["solid"])
            if line["dong"]:
                await page.check(f"#HaoDong{i}")

        await page.click("[name='submitsearch']")
        await page.wait_for_load_state("networkidle")

        try:
            await page.wait_for_selector("div.ketqualapque", timeout=60000)
        except PlaywrightTimeoutError:
            print("Timeout waiting for div.ketqualapque; saving debug snapshot anyway")

        html = await page.content()
        out = Path("scripts/iching_result_sample.html")
        out.write_text(html, encoding="utf-8")
        print(f"Saved {len(html)} chars to {out}")

        container_count = await page.locator("div.ketqualapque").count()
        table_count = await page.locator("div.ketqualapque table.tbl-lap-que").count()
        print(f"Found containers={container_count}, tables={table_count}")

        if container_count > 0:
            result_html = await page.inner_html("div.ketqualapque")
            result_out = Path("scripts/iching_result_section.html")
            result_out.write_text(result_html, encoding="utf-8")
            print(f"Result section saved to {result_out}")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
