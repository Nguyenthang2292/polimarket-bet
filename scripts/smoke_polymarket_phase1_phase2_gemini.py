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


async def _phase1_gather_with_gemini(log_path: Path, event, gemini_client, pytrends_adapter):
    from src.enrichment.data_gatherer import DataGatherer, GatheredData
    from src.enrichment.prompt_builder import MarketPromptBuilder

    prompt = MarketPromptBuilder.build_gemini_search_prompt(event=event)
    keywords = DataGatherer._build_keywords(event)
    _write_jsonl(
        log_path,
        "phase1.gemini_search.start",
        market_id=event.market_id,
        keywords=keywords,
        prompt=prompt,
    )

    trend_task = asyncio.create_task(pytrends_adapter.get_trend_context(keywords=keywords))
    started = time.perf_counter()
    grounded_narrative: str | None = None
    last_error: Exception | None = None
    for attempt in range(1, 3):
        try:
            grounded_narrative = await gemini_client.complete_with_search(prompt)
            break
        except Exception as exc:
            last_error = exc
            _write_jsonl(
                log_path,
                "phase1.gemini_search.attempt_failed",
                market_id=event.market_id,
                attempt=attempt,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            if attempt < 2:
                await asyncio.sleep(3.0)

    trend_context = await trend_task
    duration_ms = round((time.perf_counter() - started) * 1000, 2)

    if grounded_narrative is None and last_error is not None:
        raise last_error

    gathered = GatheredData(
        serp_results=[],
        narrative=grounded_narrative,
        trend_context=trend_context,
        source_used="gemini_search",
        degraded=False,
        missing_sources=[],
        penalty_applied=0.0,
        fallback_used=False,
    )
    _write_jsonl(
        log_path,
        "phase1.gather.done",
        duration_ms=duration_ms,
        result=asdict(gathered),
    )
    return gathered


async def _phase2_extract_signal(log_path: Path, event, gathered, gemini_client):
    from src.enrichment.prompt_builder import MarketPromptBuilder
    from src.enrichment.signal_extractor import SignalExtractor

    synthesis_prompt = MarketPromptBuilder.build_synthesis_prompt(
        event=event,
        serp_results=gathered.serp_results,
        trend_context=gathered.trend_context,
        narrative=gathered.narrative,
        source_used=gathered.source_used,
    )
    _write_jsonl(
        log_path,
        "phase2.synthesis.start",
        market_id=event.market_id,
        prompt=synthesis_prompt,
    )
    started = time.perf_counter()
    synthesis_analysis = await gemini_client.complete(synthesis_prompt)
    synthesis_duration_ms = round((time.perf_counter() - started) * 1000, 2)
    _write_jsonl(
        log_path,
        "phase2.synthesis.done",
        duration_ms=synthesis_duration_ms,
        analysis=synthesis_analysis,
        analysis_chars=len(synthesis_analysis),
    )

    extraction_messages = MarketPromptBuilder.build_extraction_prompt(synthesis_analysis)
    extraction_prompt = "\n\n".join(message["content"] for message in extraction_messages)
    _write_jsonl(
        log_path,
        "phase2.extraction.start",
        market_id=event.market_id,
        prompt=extraction_prompt,
    )
    started = time.perf_counter()
    raw_payload = await gemini_client.complete(extraction_prompt)
    extraction_duration_ms = round((time.perf_counter() - started) * 1000, 2)
    parsed_signal = SignalExtractor._parse_signal_payload(raw_payload)
    is_valid = SignalExtractor._is_valid_signal(parsed_signal)
    if not is_valid:
        raise RuntimeError("Phase 2 returned invalid signal values")

    _write_jsonl(
        log_path,
        "phase2.extraction.done",
        duration_ms=extraction_duration_ms,
        raw_payload=raw_payload,
        parsed_signal=parsed_signal,
    )
    return {
        "agreement_ratio": float(parsed_signal["agreement_ratio"]),
        "confidence_score": float(parsed_signal["confidence_score"]),
        "predicted_yes_probability": float(parsed_signal["predicted_yes_probability"]),
        "source_quality": float(parsed_signal["source_quality"]),
        "raw_payload": raw_payload,
        "synthesis_analysis": synthesis_analysis,
    }


async def _run(log_path: Path) -> None:
    from src.config import settings
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.events.schemas import EnrichedSignalEvent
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

    gathered = await _phase1_gather_with_gemini(
        log_path=log_path,
        event=selected,
        gemini_client=gemini_client,
        pytrends_adapter=pytrends_adapter,
    )
    signal = await _phase2_extract_signal(
        log_path=log_path,
        event=selected,
        gathered=gathered,
        gemini_client=gemini_client,
    )

    enriched = EnrichedSignalEvent(
        market_id=selected.market_id,
        enrichment_status="success",
        enrichment_source=gathered.source_used,
        agreement_ratio=signal["agreement_ratio"],
        confidence_score=signal["confidence_score"],
        predicted_yes_probability=signal["predicted_yes_probability"],
        source_quality=signal["source_quality"],
        raw_payload_ref=gathered.narrative,
        raw_analysis=signal["synthesis_analysis"],
        degraded=gathered.degraded,
        missing_sources=list(gathered.missing_sources),
        penalty_applied=gathered.penalty_applied,
        fallback_used=gathered.fallback_used,
    )
    _write_jsonl(
        log_path,
        "pipeline.result",
        enriched_signal=enriched.model_dump(mode="json"),
    )


def main() -> int:
    load_dotenv(ROOT / ".env", override=False)
    timestamp = _utc_now().strftime("%Y%m%dT%H%M%SZ")
    log_path = REPORT_DIR / f"smoke_polymarket_phase1_phase2_gemini_{timestamp}.jsonl"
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
