"""I Ching CLI entrypoint (Playwright-based workflow)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import traceback
from pathlib import Path


def find_project_root(start_path: Path) -> Path:
    """Find project root by marker files."""
    marker_files = ["pyproject.toml", "setup.py", ".git", ".project_root"]
    for parent in start_path.resolve().parents:
        for marker in marker_files:
            if (parent / marker).exists():
                return parent
    return start_path.parent.parent.parent.parent


if __name__ == "__main__":
    current_file = Path(__file__).resolve()
    project_root = find_project_root(current_file)
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

from src.iching._logging import log_error, log_info
from src.iching.core.hexagram import prepare_hexagram
from src.iching.core.playwright_automation import PlaywrightIChingClient
from src.iching.utils.helpers import ensure_utf8_stdout


async def _run(*, no_fallback: bool = False) -> None:
    line_info = prepare_hexagram()
    client = PlaywrightIChingClient(enable_legacy_image_fallback=not no_fallback)
    result = await client.fetch_result(line_info)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))


def main(*, no_fallback: bool = False) -> None:
    ensure_utf8_stdout()
    log_info("=== BAT DAU QUY TRINH I CHING (PLAYWRIGHT) ===")
    try:
        asyncio.run(_run(no_fallback=no_fallback))
        log_info("=== HOAN THANH QUY TRINH ===")
    except Exception as exc:
        log_error(f"Loi khi xu ly I Ching: {exc}")
        traceback.print_exc()
        raise SystemExit(1) from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="I Ching CLI (Playwright + DOM parser)")
    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help="Disable legacy Gemini image fallback when result is image-only",
    )
    args = parser.parse_args()
    main(no_fallback=args.no_fallback)
