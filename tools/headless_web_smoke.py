"""Smoke-test Grok/Gemini browser clients with EC2-like auth material.

Examples:
    python tools/headless_web_smoke.py --provider grok --headed
    python tools/headless_web_smoke.py --provider gemini --headless
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

from dotenv import load_dotenv

from src.enrichment.gemini_web_client import GeminiWebClient
from src.enrichment.grok_web_client import GrokWebClient
from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.web_session_manager import WebSessionManager
from src.events.schemas import MarketCandidateEvent


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one browser-client smoke test and write logs.")
    parser.add_argument("--provider", required=True, choices=("grok", "gemini"))
    parser.add_argument("--cookie-path", default="", help="Playwright storage_state path.")
    parser.add_argument("--profile-dir", default="", help="Persistent browser profile path.")
    parser.add_argument("--headless", action="store_true", help="Force headless browser mode.")
    parser.add_argument("--headed", action="store_true", help="Force headed browser mode.")
    parser.add_argument("--timeout-sec", type=float, default=120.0)
    parser.add_argument("--cleanup-every", type=int, default=1)
    parser.add_argument("--keep-last", type=int, default=1)
    parser.add_argument(
        "--delete-new-conversation",
        action="store_true",
        help="After a successful prompt, delete only the newest visible conversation for selector smoke testing.",
    )
    parser.add_argument("--log-dir", default="logs")
    return parser.parse_args()


def _resolve_path(raw: str, env_name: str, default: str) -> Path | None:
    value = raw.strip() or os.getenv(env_name, "").strip() or default
    return Path(value) if value else None


def _headless(args: argparse.Namespace) -> bool:
    if args.headed and args.headless:
        raise ValueError("Use only one of --headed or --headless.")
    if args.headed:
        return False
    if args.headless:
        return True
    raw = os.getenv("WEB_CLIENT_HEADLESS", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _sample_event() -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id="smoke-headless-browser-web-client",
        condition_id="smoke-condition",
        token_yes="0x-smoke-yes",
        token_no="0x-smoke-no",
        sport="NBA",
        market_question="Will the Golden State Warriors win their next NBA game?",
        market_title="Golden State Warriors next game winner",
        event_title="Golden State Warriors upcoming NBA game",
        spread=0.04,
        liquidity=10_000.0,
        volume=25_000.0,
        resolve_time=datetime.now(timezone.utc) + timedelta(days=7),
        implied_prob_yes=0.52,
        outcome_labels=["Yes", "No"],
    )


def _log_path(log_dir: Path, provider: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return log_dir / f"headless_web_smoke_{provider}_{stamp}.json"


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    load_dotenv()
    provider = args.provider
    event = _sample_event()
    log: dict[str, Any] = {
        "provider": provider,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "headless": _headless(args),
        "credential_material": {},
        "steps": [],
    }

    cookie_path = _resolve_path(
        args.cookie_path,
        "GROK_COOKIE_PATH" if provider == "grok" else "GEMINI_COOKIE_PATH",
        f".cookies/{provider}.json",
    )
    profile_dir = _resolve_path(
        args.profile_dir,
        "GROK_PROFILE_DIR" if provider == "grok" else "GEMINI_PROFILE_DIR",
        "",
    )

    log["credential_material"] = {
        "cookie_path": str(cookie_path) if cookie_path else None,
        "cookie_exists": bool(cookie_path and cookie_path.exists()),
        "profile_dir": str(profile_dir) if profile_dir else None,
        "profile_exists": bool(profile_dir and profile_dir.exists()),
        "using": "profile" if profile_dir else "cookie",
    }

    session = WebSessionManager(
        provider=provider,
        cookie_path=cookie_path,
        profile_dir=profile_dir,
        base_url="https://grok.com" if provider == "grok" else "https://gemini.google.com",
        headless=log["headless"],
        stealth=True,
        conv_cleanup_every_n=args.cleanup_every,
        conv_keep_last_n=args.keep_last,
        cleanup_timeout_sec=15.0,
    )
    client: GrokWebClient | GeminiWebClient
    if provider == "grok":
        client = GrokWebClient(session_manager=session, response_timeout_sec=args.timeout_sec)
    else:
        client = GeminiWebClient(session_manager=session, response_timeout_sec=args.timeout_sec)

    try:
        await client.astart()
        log["steps"].append({"name": "astart", "status": "ok"})

        if provider == "grok":
            grok_client = cast(GrokWebClient, client)
            messages, tools = MarketPromptBuilder.build_search_prompt(event=event, max_search_results=5)
            prompt_preview = "\n\n".join(
                f"{item.get('role', 'user').capitalize()}: {item.get('content', '')}" for item in messages
            )
            log["prompt_preview"] = prompt_preview
            log["tools"] = tools
            result = await grok_client.chat_complete_with_tools(
                model=await grok_client.get_latest_model(),
                messages=messages,
                tools=tools,
            )
        elif provider == "gemini":
            gemini_client = cast(GeminiWebClient, client)
            prompt = MarketPromptBuilder.build_gemini_search_prompt(event)
            log["prompt_preview"] = prompt
            result = await gemini_client.complete_with_search(prompt)
        else:
            raise ValueError(f"Unknown provider or client type mismatch: {provider}")

        log["steps"].append({"name": "prompt", "status": "ok"})
        log["response"] = result
        log["response_chars"] = len(result)

        if args.delete_new_conversation:
            page = await session.get_page()
            await session._open_sidebar_if_needed(page)  # noqa: SLF001
            rows = await session._conversation_rows(page)  # noqa: SLF001
            deleted = bool(rows and await session._delete_conversation_row(rows[0]))  # noqa: SLF001
            log["steps"].append({"name": "delete_new_conversation", "status": "ok", "deleted": deleted})
        else:
            await session.maybe_cleanup()
            log["steps"].append(
                {
                    "name": "cleanup",
                    "status": "ok",
                    "cleanup_every": args.cleanup_every,
                    "keep_last": args.keep_last,
                }
            )
        log["status"] = "ok"
        return log
    except Exception as exc:  # noqa: BLE001
        log["status"] = "error"
        log["error_type"] = type(exc).__name__
        log["error"] = str(exc)
        log["traceback"] = traceback.format_exc()
        try:
            page = await session.get_page()
            log["page"] = {"url": page.url, "title": await page.title()}
        except Exception:
            pass
        return log
    finally:
        await client.aclose()
        log["finished_at"] = datetime.now(timezone.utc).isoformat()


def main() -> int:
    args = _parse_args()
    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = _log_path(log_dir, args.provider)
    log = asyncio.run(_run(args))
    path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[log] {path.resolve()}")
    if log.get("status") == "ok":
        response_path = path.with_suffix(".response.txt")
        response_path.write_text(str(log.get("response", "")), encoding="utf-8")
        print(f"[response] {response_path.resolve()}")
        return 0
    print(f"[error] {log.get('error_type')}: {log.get('error')}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
