"""
Compare LocalBuilder output against website (Playwright) output.

Usage:
  python scripts/validate_vs_website.py
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from src.iching.core.local_builder import an_que
from src.iching.core.playwright_automation import PlaywrightIChingClient

CASES: list[dict[str, Any]] = [
    {
        "name": "all_yang_static",
        "lines": [1, 1, 1, 1, 1, 1],
        "moving": [False, False, False, False, False, False],
    },
    {
        "name": "mixed_1",
        "lines": [1, 0, 1, 1, 0, 1],
        "moving": [False, True, False, False, False, True],
    },
    {
        "name": "mixed_2",
        "lines": [0, 1, 0, 1, 1, 0],
        "moving": [True, False, False, True, False, False],
    },
]

LOG_PATH = Path("scripts/diff_log.jsonl")


def _to_line_info(lines: list[int], moving: list[bool]) -> list[dict[str, bool]]:
    return [{"is_solid": bool(lines[i]), "is_red": bool(moving[i])} for i in range(6)]


def _diff_dict(local_dict: dict[str, Any], web_dict: dict[str, Any]) -> dict[str, dict[str, Any]]:
    diffs: dict[str, dict[str, Any]] = {}
    for key in sorted(set(local_dict.keys()) | set(web_dict.keys())):
        if local_dict.get(key) != web_dict.get(key):
            diffs[key] = {"local": local_dict.get(key), "website": web_dict.get(key)}
    return diffs


async def main() -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    now_dt = datetime.now()
    summary: list[dict[str, Any]] = []

    client = PlaywrightIChingClient(local_first=False, validate_local=False)

    with LOG_PATH.open("w", encoding="utf-8") as log_file:
        for case in CASES:
            name = case["name"]
            lines = case["lines"]
            moving = case["moving"]

            try:
                local_result = an_que(lines=lines, moving=moving, dt=now_dt)
                web_result = await client.fetch_result(_to_line_info(lines, moving))

                local_dict = local_result.to_dict()
                web_dict = web_result.to_dict()
                diff = _diff_dict(local_dict, web_dict)

                record: dict[str, Any] = {
                    "case": name,
                    "ok": len(diff) == 0,
                    "diff": diff,
                }
                log_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                summary.append(record)

                if diff:
                    print(f"[DIFF] {name}: {len(diff)} top-level fields differ")
                else:
                    print(f"[OK]   {name}")
            except Exception as exc:
                record = {
                    "case": name,
                    "ok": False,
                    "error": str(exc),
                }
                log_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                summary.append(record)
                print(f"[ERR]  {name}: {exc}")

    total = len(summary)
    passed = sum(1 for item in summary if item.get("ok"))
    failed = total - passed
    print(f"\nDone. total={total}, passed={passed}, failed={failed}")
    print(f"Diff log: {LOG_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

