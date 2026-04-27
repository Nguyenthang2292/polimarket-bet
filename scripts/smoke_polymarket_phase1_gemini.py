from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import traceback
from typing import Any

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports" / "smoke_logs"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    return str(value)


def _write_jsonl(log_path: Path, event: str, **payload: Any) -> None:
    record = {
        "ts": _utc_now().isoformat(),
        "event": event,
        **payload,
    }
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=_json_default) + "\n")


def _resolve_gemini_key_string() -> str:
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEYS", "GEMINI_TEXT_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def _build_gemini_client(model: str):
    from src.enrichment.gemini_text_client import GeminiTextClient
    from src.enrichment.rotating_gemini_client import RotatingGeminiClient

    gemini_key_string = _resolve_gemini_key_string()
    if not gemini_key_string:
        raise RuntimeError(
            "Missing Gemini key: set GEMINI_API_KEYS, GEMINI_TEXT_API_KEYS, or GEMINI_TEXT_API_KEY",
        )
    if "," in gemini_key_string:
        return RotatingGeminiClient.from_key_string(gemini_key_string, model=model)
    return GeminiTextClient(api_key=gemini_key_string, model=model)


async def _run(log_path: Path) -> None:
    from src.config import settings
    from src.enrichment.data_gatherer import DataGatherer
    from src.enrichment.prompt_builder import MarketPromptBuilder
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.ingestion.polymarket_client import PolymarketClient

    _write_jsonl(
        log_path,
        "env.loaded",
        dotenv_path=ROOT / ".env",
        gemini_key_source="configured" if _resolve_gemini_key_string() else "missing",
        serpapi_key_present=bool(str(settings.serpapi_api_key).strip()),
        polymarket_api_key_present=bool(str(settings.polymarket_api_key).strip()),
        gemini_model=str(settings.gemini_text_model),
    )

    market_client = PolymarketClient()
    started = time.perf_counter()
    _write_jsonl(log_path, "polymarket.fetch.start")
    markets = await market_client.fetch_sports_markets()
    fetch_duration_ms = round((time.perf_counter() - started) * 1000, 2)

    if not markets:
        raise RuntimeError("Polymarket returned no sports markets")

    sorted_markets = sorted(
        markets,
        key=lambda item: (item.liquidity, item.volume, item.resolve_time.timestamp()),
        reverse=True,
    )
    selected = sorted_markets[0]
    _write_jsonl(
        log_path,
        "polymarket.fetch.done",
        duration_ms=fetch_duration_ms,
        market_count=len(markets),
        selected_market=selected.model_dump(mode="json"),
        top_markets=[
            {
                "market_id": item.market_id,
                "sport": item.sport,
                "question": item.market_question,
                "liquidity": item.liquidity,
                "volume": item.volume,
                "resolve_time": item.resolve_time,
                "implied_prob_yes": item.implied_prob_yes,
            }
            for item in sorted_markets[:5]
        ],
    )

    gemini_client = _build_gemini_client(model=str(settings.gemini_text_model))
    pytrends_adapter = PyTrendsAdapter(
        alpha_api_key=settings.google_trends_alpha_api_key,
        alpha_bearer_token=settings.google_trends_alpha_bearer_token,
    )

    prompt = MarketPromptBuilder.build_gemini_search_prompt(event=selected)
    keywords = DataGatherer._build_keywords(selected)
    _write_jsonl(
        log_path,
        "phase1.gemini_search.start",
        market_id=selected.market_id,
        keywords=keywords,
        prompt=prompt,
    )

    trend_task = asyncio.create_task(pytrends_adapter.get_trend_context(keywords=keywords))
    started = time.perf_counter()
    narrative: str | None = None
    last_error: Exception | None = None
    for attempt in range(1, 3):
        try:
            narrative = await gemini_client.complete_with_search(prompt)
            break
        except Exception as exc:
            last_error = exc
            _write_jsonl(
                log_path,
                "phase1.gemini_search.attempt_failed",
                market_id=selected.market_id,
                attempt=attempt,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            if attempt < 2:
                await asyncio.sleep(3.0)

    trend_context = await trend_task
    gather_duration_ms = round((time.perf_counter() - started) * 1000, 2)

    if narrative is None and last_error is not None:
        raise last_error

    gathered = {
        "serp_results": [],
        "narrative": narrative,
        "trend_context": asdict(trend_context),
        "source_used": "gemini_search",
        "degraded": False,
        "missing_sources": [],
        "penalty_applied": 0.0,
        "fallback_used": False,
    }

    _write_jsonl(
        log_path,
        "phase1.gather.done",
        duration_ms=gather_duration_ms,
        result=gathered,
    )

    _write_jsonl(
        log_path,
        "phase1.gemini_search.success",
        market_id=selected.market_id,
        narrative_chars=len(narrative or ""),
        trend_summary=trend_context.summary,
        degraded=False,
        fallback_used=False,
    )


def main() -> int:
    load_dotenv(ROOT / ".env", override=False)
    timestamp = _utc_now().strftime("%Y%m%dT%H%M%SZ")
    log_path = REPORT_DIR / f"smoke_polymarket_phase1_gemini_{timestamp}.jsonl"
    _write_jsonl(log_path, "run.start", cwd=ROOT, script=Path(__file__).name)

    try:
        asyncio.run(_run(log_path))
    except Exception as exc:
        _write_jsonl(
            log_path,
            "run.error",
            error_type=type(exc).__name__,
            error=str(exc),
            traceback=traceback.format_exc(),
        )
        print(log_path)
        return 1

    _write_jsonl(log_path, "run.success")
    print(log_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
