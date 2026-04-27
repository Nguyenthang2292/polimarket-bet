from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import structlog

from src.gui.event_bus import AppEventBus
from src.multi_agent.bootstrap import (
    install_signal_handlers as _bootstrap_install_signal_handlers,
    load_env as _bootstrap_load_env,
)

logger = structlog.get_logger()

_REQUIRED_KEYS: tuple[str, ...] = (
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
    "POLYMARKET_FUNDER_ADDRESS",
    "GROK_API_KEY",
)


def _resolve_gemini_key_string() -> str:
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEYS", "GEMINI_TEXT_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def _validate_env() -> None:
    missing = [key for key in _REQUIRED_KEYS if not str(os.getenv(key, "")).strip()]
    if missing:
        raise RuntimeError(f"Missing required env keys: {', '.join(missing)}")
    if not _resolve_gemini_key_string():
        raise RuntimeError(
            "Missing Gemini key: set GEMINI_API_KEYS, GEMINI_TEXT_API_KEYS, or GEMINI_TEXT_API_KEY"
        )


async def _drain_bus_loop(
    bus: AppEventBus,
    stop_event: asyncio.Event,
    interval: float = 0.1,
) -> None:
    delay = max(float(interval), 0.01)
    while not stop_event.is_set():
        bus.drain()
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except TimeoutError:
            continue
    bus.drain()


def _log_signal(payload: dict[str, Any] | None) -> None:
    if not payload:
        return
    logger.info(
        "headless.live_signal",
        market_id=payload.get("market_id"),
        action=payload.get("action"),
        phase=payload.get("phase"),
        confidence=payload.get("confidence_score"),
        agreement=payload.get("agreement_ratio"),
        summary=payload.get("summary"),
        success=payload.get("success"),
    )


def _log_status(payload: dict[str, Any] | None) -> None:
    if not payload:
        return
    logger.info(
        "headless.live_status",
        engine_state=payload.get("engine_state"),
        scan_state=payload.get("scan_state"),
        grok_status=payload.get("grok_status"),
        gemini_status=payload.get("gemini_status"),
    )


def _build_enrichment_service():
    from src.config import settings
    from src.enrichment.data_gatherer import DataGatherer
    from src.enrichment.enrichment_service import EnrichmentService
    from src.enrichment.gemini_text_client import GeminiTextClient
    from src.enrichment.grok_client import GrokClient
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.enrichment.rotating_gemini_client import RotatingGeminiClient
    from src.enrichment.serp_client import SerpApiClient
    from src.enrichment.dual_signal_extractor import DualSignalExtractor
    from src.enrichment.signal_extractor import SignalExtractor

    class _NullPublisher:
        def publish(self, _event: object) -> None:
            return None

    gemini_key_string = _resolve_gemini_key_string()
    gemini_client = (
        RotatingGeminiClient.from_key_string(
            gemini_key_string,
            model=str(settings.gemini_text_model),
        )
        if "," in gemini_key_string
        else GeminiTextClient(
            api_key=gemini_key_string,
            model=str(settings.gemini_text_model),
        )
    )

    grok_client = GrokClient(
        api_key=settings.grok_api_key,
        base_url=settings.grok_base_url,
        timeout=settings.grok_timeout,
        max_retries=settings.grok_max_retries,
    )
    serp_client = SerpApiClient(
        api_key=settings.serpapi_api_key,
        max_results=settings.serpapi_max_results,
        timeout=settings.serpapi_timeout,
    )
    pytrends_adapter = PyTrendsAdapter(
        alpha_api_key=settings.google_trends_alpha_api_key,
        alpha_bearer_token=settings.google_trends_alpha_bearer_token,
    )
    data_gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
    )
    gemini_extractor = SignalExtractor(gemini_client=gemini_client)
    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
        grok_search_max_results=settings.grok_search_max_results,
    )
    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        event_bus=None,
        signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
    )


def _build_dynamo_reader():
    from src.config import settings

    try:
        from src.gui.models.dynamo_reader import DynamoReader

        return DynamoReader(
            table_prefix=settings.dynamodb_table_prefix,
            region=settings.aws_region,
            polymarket_host=settings.polymarket_host,
            polymarket_api_key=settings.polymarket_api_key,
            polymarket_api_secret=settings.polymarket_api_secret,
            polymarket_api_passphrase=settings.polymarket_api_passphrase,
            polymarket_funder_address=settings.polymarket_funder_address,
            polymarket_private_key=settings.polymarket_private_key,
            polymarket_signature_type=settings.polymarket_signature_type,
            polygon_rpc_url=settings.polygon_rpc_url,
        )
    except Exception as exc:
        logger.warning("headless.dynamo_reader_unavailable", error=str(exc))
        return None


def _build_open_orders_fetcher():
    from src.config import settings

    try:
        from src.gui.models.open_orders_fetcher import OpenOrdersFetcher

        return OpenOrdersFetcher.from_runtime_settings(settings)
    except Exception as exc:
        logger.warning("headless.open_orders_fetcher_unavailable", error=str(exc))
        return None


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    _bootstrap_install_signal_handlers(stop_event, logger=logging.getLogger(__name__))


async def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    _bootstrap_load_env()
    _validate_env()

    from src.config import settings
    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    bus.subscribe("LIVE_SIGNAL_EVENT", _log_signal)
    bus.subscribe("LIVE_STATUS", _log_status)

    enrichment_service = _build_enrichment_service()
    dynamo_reader = _build_dynamo_reader()
    open_orders_fetcher = _build_open_orders_fetcher()
    open_position_counter = (
        open_orders_fetcher.fetch_open_order_count
        if open_orders_fetcher is not None
        else None
    )

    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)
    drain_task = asyncio.create_task(_drain_bus_loop(bus, stop_event))

    runtime = LiveTradingRuntime(
        bus=bus,
        iching_filter=None,
        enrichment_service=enrichment_service,
        dynamo_reader=dynamo_reader,
        open_position_counter=open_position_counter,
        poll_seconds=settings.paper_scan_interval_sec,
        market_limit=settings.paper_scan_market_limit,
    )

    logger.info(
        "live_headless_starting",
        iching_filter=False,
        poll_seconds=settings.paper_scan_interval_sec,
        market_limit=settings.paper_scan_market_limit,
    )
    runtime.start()
    runtime.set_scan_enabled(True)

    try:
        await stop_event.wait()
    finally:
        logger.info("live_headless_stopping")
        runtime.stop()
        stop_event.set()
        await drain_task
        logger.info("live_headless_stopped")


def main_sync() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    main_sync()
