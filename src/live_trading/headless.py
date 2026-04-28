from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import structlog

from src.gui.event_bus import AppEventBus
from src.multi_agent.bootstrap import (
    build_telegram_notifier as _bootstrap_build_telegram_notifier,
    install_signal_handlers as _bootstrap_install_signal_handlers,
    load_env as _bootstrap_load_env,
)
from src.notifications import TelegramNotifier
from src.observability.logging_setup import configure_logging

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
    from src.enrichment.provider_breaker_instances import build_circuit_breaker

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
    provider_circuit = build_circuit_breaker() if settings.provider_circuit_enabled else None

    data_gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
        provider_circuit=provider_circuit,
    )
    gemini_extractor = SignalExtractor(
        gemini_client=gemini_client,
        provider_circuit=provider_circuit,
    )
    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
        grok_search_max_results=settings.grok_search_max_results,
        provider_circuit=provider_circuit,
    )
    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        event_bus=None,
        signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
        enrichment_backoff_ttl_sec=settings.enrichment_backoff_ttl_sec,
        provider_circuit=provider_circuit,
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


def _send_startup_failure_alert(notifier: TelegramNotifier | None, exc: BaseException) -> None:
    if notifier is None or not notifier.enabled:
        return
    notifier.send_async(
        "[LIVE-BOT] Startup failed\n"
        "Stage: bootstrap\n"
        f"Error: {type(exc).__name__}: {exc}",
        level="error",
    )
    notifier.flush(timeout_sec=3.0)


def _resolve_telegram_chat_id() -> int | None:
    raw = str(os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _build_live_command_handlers(runtime: Any) -> dict[str, Any]:
    def _open_providers(snapshot: dict[str, Any] | Any) -> list[str]:
        if not isinstance(snapshot, dict):
            return []
        return sorted(
            str(provider)
            for provider, state in snapshot.items()
            if isinstance(state, dict) and bool(state.get("open"))
        )

    def _status(_args: list[str]) -> str:
        snapshot = getattr(runtime, "_provider_circuit_snapshot", lambda: {})()
        lines = [
            "[LIVE-BOT] Manual status",
            f"Scan enabled: {bool(getattr(runtime, 'is_scan_enabled')())}",
        ]
        for provider in ("grok", "gemini"):
            item = snapshot.get(provider, {}) if isinstance(snapshot, dict) else {}
            if bool(item.get("open")):
                retry = float(item.get("retry_after_sec") or 0.0)
                lines.append(f"{provider.upper()}: LOCKED {item.get('reason') or '-'} retry={retry / 60.0:.0f}m")
            else:
                lines.append(f"{provider.upper()}: IDLE")
        return "\n".join(lines)

    def _scan_now(_args: list[str]) -> str:
        trigger = getattr(runtime, "trigger_scan_now")
        result = trigger(reset_provider_circuits=True)
        reset_providers = result.get("reset_providers") if isinstance(result, dict) else []
        reset_text = ", ".join(str(item).upper() for item in reset_providers) if reset_providers else "no open circuit"
        scan_enabled = bool(result.get("scan_enabled")) if isinstance(result, dict) else False
        wake_signal_sent = bool(result.get("wake_signal_sent", True)) if isinstance(result, dict) else True
        logger.info(
            "live.manual_scan_command_received",
            scan_enabled=scan_enabled,
            wake_signal_sent=wake_signal_sent,
            reset_providers=sorted(str(item) for item in reset_providers),
            open_providers_after=_open_providers(getattr(runtime, "_provider_circuit_snapshot", lambda: {})()),
        )
        return "\n".join(
            [
                "[LIVE-BOT] Manual scan triggered",
                f"Provider circuits reset: {reset_text}",
                f"Action: scan wake signal: {'sent' if wake_signal_sent else 'not_sent'}",
            ]
        )

    def _provider_reset(args: list[str]) -> str:
        raw_provider = str(args[0]).strip().lower() if args else "all"
        if raw_provider not in {"all", "grok", "gemini"}:
            return "Usage: /provider_reset [all|grok|gemini]"
        provider = None if raw_provider == "all" else raw_provider
        snapshot_before = getattr(runtime, "_provider_circuit_snapshot", lambda: {})()
        reset = getattr(runtime, "reset_provider_circuit")(provider)
        snapshot_after = getattr(runtime, "_provider_circuit_snapshot", lambda: {})()
        reset_text = ", ".join(str(item).upper() for item in reset) if reset else "no open circuit"
        logger.info(
            "live.manual_provider_reset_command_received",
            requested_provider=raw_provider,
            reset_providers=sorted(str(item) for item in reset),
            open_providers_before=_open_providers(snapshot_before),
            open_providers_after=_open_providers(snapshot_after),
        )
        return "\n".join(
            [
                "[LIVE-BOT] Provider circuit reset",
                f"Requested: {raw_provider.upper()}",
                f"Reset: {reset_text}",
            ]
        )

    def _help(_args: list[str]) -> str:
        return "\n".join(
            [
                "[LIVE-BOT] Commands",
                "/scan_now - reset provider circuits and wake the next scan immediately",
                "/provider_reset [all|grok|gemini] - clear provider circuit state only",
                "/live_status - show scan/provider circuit state",
            ]
        )

    return {
        "scan_now": _scan_now,
        "provider_reset": _provider_reset,
        "live_status": _status,
        "help": _help,
    }


def _maybe_set_live_bot_commands(notifier: TelegramNotifier, chat_id: int | None) -> None:
    set_my_commands = getattr(notifier, "set_my_commands", None)
    if not callable(set_my_commands):
        return
    try:
        set_my_commands(
            [
                {"command": "scan_now", "description": "Reset provider circuits and scan now"},
                {"command": "provider_reset", "description": "Clear Grok/Gemini provider circuit"},
                {"command": "live_status", "description": "Show live scan/provider state"},
            ],
            scope_chat_id=chat_id,
        )
    except Exception as exc:
        logger.warning("live_headless_set_bot_commands_failed", error=str(exc))


async def main(
    *,
    notifier: TelegramNotifier | None = None,
    validate_env: bool = True,
) -> None:
    if validate_env:
        _validate_env()

    from src.config import settings
    from src.live_trading.telegram_bridge import TelegramBridge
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

    bridge: TelegramBridge | None = None
    summary_task: asyncio.Task[None] | None = None
    command_task: asyncio.Task[None] | None = None
    runtime: LiveTradingRuntime | None = None
    runtime_started = False
    try:
        runtime = LiveTradingRuntime(
            bus=bus,
            iching_filter=None,
            enrichment_service=enrichment_service,
            dynamo_reader=dynamo_reader,
            open_position_counter=open_position_counter,
            poll_seconds=settings.paper_scan_interval_sec,
            market_limit=settings.paper_scan_market_limit,
            execution_market_cooldown_ttl_sec=settings.execution_market_cooldown_ttl_sec,
            execution_transient_cooldown_ttl_sec=settings.execution_transient_cooldown_ttl_sec,
            provider_circuit=getattr(enrichment_service, "provider_circuit", None),
        )
        if notifier is not None and notifier.enabled:
            bridge = TelegramBridge(
                notifier=notifier,
                summary_interval_sec=float(os.getenv("TELEGRAM_SUMMARY_INTERVAL_SEC", "900")),
                dynamo_reader=dynamo_reader,
                provider_circuit_alert_ttl_sec=settings.provider_circuit_alert_ttl_sec,
            )
            bridge.attach(bus)
            bridge.install_log_handler()
            summary_task = asyncio.create_task(bridge.run_summary_loop(stop_event))
            bot_token = str(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
            chat_id = _resolve_telegram_chat_id()
            if bot_token and chat_id is not None:
                from src.notifications.telegram_command_listener import TelegramCommandListener

                _maybe_set_live_bot_commands(notifier, chat_id)
                listener = TelegramCommandListener(
                    bot_token=bot_token,
                    authorized_chat_id=chat_id,
                    notifier=notifier,
                    command_handlers=_build_live_command_handlers(runtime),
                )
                command_task = asyncio.create_task(listener.run(stop_event), name="live-telegram-commands")
                logger.info("live_headless_command_listener_started")

        logger.info(
            "live_headless_starting",
            iching_filter=False,
            poll_seconds=settings.paper_scan_interval_sec,
            market_limit=settings.paper_scan_market_limit,
        )
        runtime.start()
        runtime.set_scan_enabled(True)
        runtime_started = True
        await stop_event.wait()
    except Exception as exc:
        if not runtime_started:
            _send_startup_failure_alert(notifier, exc)
        raise
    finally:
        if bridge is not None:
            bridge.mark_shutdown_expected()
        if runtime_started and runtime is not None:
            logger.info("live_headless_stopping")
            runtime.stop()
        stop_event.set()
        if summary_task is not None:
            await summary_task
        if command_task is not None:
            await command_task
        await drain_task
        if bridge is not None:
            bridge.uninstall_log_handler()
        if runtime_started:
            logger.info("live_headless_stopped")


def main_sync() -> None:
    _bootstrap_load_env()
    configure_logging()
    notifier = _bootstrap_build_telegram_notifier()
    try:
        _validate_env()
    except Exception as exc:
        _send_startup_failure_alert(notifier, exc)
        if notifier is not None and notifier.enabled:
            notifier.close()
        raise
    try:
        asyncio.run(main(notifier=notifier, validate_env=False))
    finally:
        if notifier is not None and notifier.enabled:
            notifier.flush(timeout_sec=3.0)
            notifier.close()


if __name__ == "__main__":
    main_sync()
