"""I Ching CLI entrypoint (Playwright-based workflow)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import traceback
from pathlib import Path

from dotenv import find_dotenv, load_dotenv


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

load_dotenv(find_dotenv(usecwd=True))  # noqa: E402

from src.iching.core.hexagram import prepare_hexagram  # noqa: E402
from src.iching.rag.chain import RAGChain  # noqa: E402
from src.iching.utils.helpers import ensure_utf8_stdout  # noqa: E402
from src.iching._config import KNOWLEDGE_DIR  # noqa: E402

try:  # noqa: E402
    from src.iching.core.playwright_automation import PlaywrightIChingClient  # noqa: E402
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    PlaywrightIChingClient = None

_log = logging.getLogger(__name__)  # noqa: E402


async def _run(*, no_fallback: bool = False, use_rag: bool = False) -> None:
    line_info = prepare_hexagram()
    if PlaywrightIChingClient is None:
        raise ImportError("PlaywrightIChingClient is unavailable. Install optional I Ching dependencies.")

    client = PlaywrightIChingClient(enable_legacy_image_fallback=not no_fallback)
    result = await client.fetch_result(line_info)

    if use_rag:
        api_key = os.environ["GEMINI_TEXT_API_KEY"]
        chain = RAGChain(knowledge_dir=KNOWLEDGE_DIR, gemini_api_key=api_key)
        rag_result = await chain.run(result)
        print(
            json.dumps(
                {
                    "hexagram": result.to_dict(),
                    "interpretation": rag_result.final_interpretation,
                    "steps": [{"topic": s.topic, "reasoning": s.reasoning} for s in rag_result.steps],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))


def main(*, no_fallback: bool = False, use_rag: bool = False) -> None:
    ensure_utf8_stdout()
    _log.info("=== BAT DAU QUY TRINH I CHING (PLAYWRIGHT) ===")
    try:
        asyncio.run(_run(no_fallback=no_fallback, use_rag=use_rag))
        _log.info("=== HOAN THANH QUY TRINH ===")
    except Exception as exc:
        _log.error(f"Loi khi xu ly I Ching: {exc}")
        traceback.print_exc()
        raise SystemExit(1) from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="I Ching CLI (Playwright + DOM parser)"
    )
    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help="Disable legacy Gemini image fallback when result is image-only",
    )
    parser.add_argument(
        "--rag",
        action="store_true",
        help="Run I Ching result through RAG sequential chain for deep interpretation",
    )
    args = parser.parse_args()
    main(no_fallback=args.no_fallback, use_rag=args.rag)
