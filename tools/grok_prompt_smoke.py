"""Smoke-test Grok web UI with exported cookies.

Examples:
    python tools/grok_prompt_smoke.py --prompt "Reply with exactly: PONG"
    python tools/grok_prompt_smoke.py --headed --prompt "Reply with exactly: PONG"
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright  # type: ignore[import-not-found]

GROK_URL = "https://grok.com"
BLOCKED_MARKERS = (
    "Performing security verification",
    "Just a moment",
    "verifies you are not a bot",
    "Cloudflare",
)
UI_NOISE = {
    "Fast",
    "Upgrade",
    "Upgrade to SuperGrok",
    "Cookies Settings",
    "Reject All Accept All Cookies",
    "Explore Ping-Pong History",
    "Share",
}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send one prompt through Grok web UI using exported cookies.")
    parser.add_argument("--prompt", required=True, help="Prompt to send to Grok.")
    parser.add_argument("--cookie-path", default=".cookies/grok.json", help="Playwright storage state cookie path.")
    parser.add_argument("--headed", action="store_true", help="Run headed Chrome instead of headless.")
    parser.add_argument("--timeout-sec", type=float, default=90.0, help="Max wait for a response.")
    return parser.parse_args()


def _is_blocked(title: str, body: str) -> bool:
    text = f"{title}\n{body}"
    return any(marker in text for marker in BLOCKED_MARKERS)


def _extract_answer(*, before: str, after: str, prompt: str) -> str:
    delta = after[len(before) :] if after.startswith(before) else after
    marker_index = delta.rfind(prompt)
    if marker_index >= 0:
        delta = delta[marker_index + len(prompt) :]

    lines = [line.strip() for line in delta.splitlines() if line.strip()]
    filtered: list[str] = []
    for line in lines:
        if line == prompt or line in UI_NOISE:
            continue
        if line.startswith("By clicking"):
            continue
        if line.startswith("Explore "):
            continue
        if line.endswith("ms") and line[:-2].isdigit():
            continue
        if line.endswith("s") and line[:-1].replace(".", "", 1).isdigit():
            continue
        filtered.append(line)
    return "\n".join(filtered).strip()


def _dismiss_cookie_banner(page: Page) -> None:
    for label in ("Reject All", "Accept All Cookies"):
        try:
            button = page.get_by_text(label, exact=True)
            if button.count() > 0 and button.first.is_visible(timeout=1_000):
                button.first.click(timeout=2_000)
                page.wait_for_timeout(500)
                return
        except Exception:
            continue


def main() -> int:
    args = _parse_args()
    cookie_path = Path(args.cookie_path)
    if not cookie_path.exists():
        print(f"[error] Cookie file not found: {cookie_path}", file=sys.stderr)
        return 1

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chrome",
            headless=not args.headed,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            storage_state=str(cookie_path),
            viewport={"width": 1280, "height": 800},
            locale="en-US",
            timezone_id="Asia/Bangkok",
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined });")
        page = context.new_page()
        try:
            page.goto(GROK_URL, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(5_000)
            title = page.title()
            body = page.locator("body").inner_text(timeout=10_000)
            if _is_blocked(title, body):
                print(
                    "[error] Grok is still behind Cloudflare/security verification in this browser mode.",
                    file=sys.stderr,
                )
                print(f"[info] title={title!r} url={page.url}")
                return 2

            _dismiss_cookie_banner(page)
            editor = page.locator('div[contenteditable="true"]').last
            editor.click(timeout=15_000)
            before = page.locator("body").inner_text(timeout=10_000)
            editor.fill(args.prompt)
            page.get_by_label("Submit").click(timeout=15_000)

            deadline = time.monotonic() + args.timeout_sec
            after = ""
            while time.monotonic() < deadline:
                page.wait_for_timeout(2_000)
                after = page.locator("body").inner_text(timeout=10_000)
                answer = _extract_answer(before=before, after=after, prompt=args.prompt)
                if answer:
                    print(answer)
                    return 0

            debug_path = Path("tmp/grok_prompt_smoke_timeout.txt")
            debug_path.parent.mkdir(exist_ok=True)
            debug_path.write_text(after, encoding="utf-8")
            print(f"[error] Timed out waiting for Grok response. Debug saved to {debug_path}", file=sys.stderr)
            return 3
        finally:
            browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
