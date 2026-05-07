from __future__ import annotations

import asyncio
import os
import threading
from dataclasses import dataclass
from typing import Any, Callable

import structlog

from src.gui.event_bus import AppEventBus
from src.live_trading.headless_mod.tp import _build_tp_position_service
from src.live_trading.comms.telegram_bridge import TelegramBridge
from src.live_trading.prefilter.fast_scanner import FastScanner
from src.live_trading.prefilter.market_snapshot_store import MarketSnapshotStore

logger = structlog.get_logger()


@dataclass
class HeadlessRuntimeContext:
    bus: AppEventBus | None = None
    enrichment_service: Any | None = None
    sentiment_service: Any | None = None
    stop_event: asyncio.Event | None = None
    drain_task: asyncio.Task[None] | None = None
    bridge: Any | None = None
    summary_task: asyncio.Task[None] | None = None
    command_task: asyncio.Task[None] | None = None
    fast_scan_control_task: asyncio.Task[None] | None = None
    order_cap_control_task: asyncio.Task[None] | None = None
    runtime: Any | None = None
    tp_position_service: Any | None = None
    runtime_started: bool = False


@dataclass(frozen=True)
class HeadlessRuntimeDeps:
    validate_env: Callable[[], None]
    log_signal: Callable[[dict[str, Any] | None], None]
    log_status: Callable[[dict[str, Any] | None], None]
    build_enrichment_service: Callable[[], Any]
    build_sentiment_service: Callable[[], Any | None]
    build_dynamo_reader: Callable[[], Any]
    build_open_orders_fetcher: Callable[[], Any]
    resolve_take_profit_runtime_config: Callable[[], dict[str, bool | float | int]]
    install_signal_handlers: Callable[[asyncio.Event], None]
    drain_bus_loop: Callable[[AppEventBus, asyncio.Event], Any]
    resolve_scan_interval: Callable[[], float]
    resolve_telegram_chat_id: Callable[[], int | None]
    telegram_command_listener_enabled: Callable[[], bool]
    build_live_command_handlers: Callable[[Any, Any | None], dict[str, Any]]
    maybe_set_live_bot_commands: Callable[[Any, int | None], None]
    use_headless_grok: Callable[[], bool]
    use_headless_gemini: Callable[[], bool]
    run_fast_scan_controller: Callable[..., Any]
    run_order_cap_controller: Callable[..., Any]
    send_startup_failure_alert: Callable[[Any, BaseException], None]


async def run_headless_main(
    *,
    notifier: Any | None,
    validate_env: bool,
    deps: HeadlessRuntimeDeps,
    sports_only_market_client_factory: Callable[[Any], Any],
) -> None:
    if validate_env:
        deps.validate_env()

    from src.config import settings
    from src.ingestion.polymarket_client import PolymarketClient

    context = HeadlessRuntimeContext()
    try:
        context.bus = AppEventBus()
        context.bus.subscribe("LIVE_SIGNAL_EVENT", deps.log_signal)
        context.bus.subscribe("LIVE_STATUS", deps.log_status)

        context.enrichment_service = deps.build_enrichment_service()
        context.sentiment_service = deps.build_sentiment_service()
        dynamo_reader = deps.build_dynamo_reader()
        open_orders_fetcher = deps.build_open_orders_fetcher()
        open_position_counter = (
            open_orders_fetcher.fetch_open_order_count
            if open_orders_fetcher is not None
            else None
        )
        context.tp_position_service = _build_tp_position_service(
            settings=settings,
            bus=context.bus,
            open_orders_fetcher=open_orders_fetcher,
            resolve_take_profit_runtime_config=deps.resolve_take_profit_runtime_config,
        )

        context.stop_event = asyncio.Event()
        deps.install_signal_handlers(context.stop_event)
        context.drain_task = asyncio.create_task(deps.drain_bus_loop(context.bus, context.stop_event))

        enrichment_service = context.enrichment_service
        if enrichment_service is None:
            raise RuntimeError("enrichment service was not built")
        await enrichment_service.astart()

        sentiment_service = context.sentiment_service
        if sentiment_service is not None:
            await sentiment_service.astart()
        scan_interval = deps.resolve_scan_interval()

        from src.live_trading.prefilter.prefilter_queue import PrefilterPriorityQueue

        prefilter_queue = PrefilterPriorityQueue()
        snapshot_store = MarketSnapshotStore(
            max_snapshots_per_market=getattr(settings, "fast_scan_snapshot_window", 10),
        )
        market_client = sports_only_market_client_factory(PolymarketClient())
        from src.live_trading import runtime as live_runtime

        runtime = live_runtime.LiveTradingRuntime(
            bus=context.bus,
            tp_cancelling=(
                context.tp_position_service.is_market_cancelling
                if context.tp_position_service is not None
                else None
            ),
            iching_filter=None,
            market_client=market_client,
            enrichment_service=context.enrichment_service,
            dynamo_reader=dynamo_reader,
            open_position_counter=open_position_counter,
            poll_seconds=scan_interval,
            market_limit=settings.scan_market_limit,
            execution_market_cooldown_ttl_sec=settings.execution_market_cooldown_ttl_sec,
            execution_transient_cooldown_ttl_sec=settings.execution_transient_cooldown_ttl_sec,
            provider_circuit=getattr(context.enrichment_service, "provider_circuit", None),
            sentiment_service=context.sentiment_service,
            prefilter_queue=prefilter_queue,
        )
        context.runtime = runtime
        if notifier is not None and notifier.enabled:
            bridge = TelegramBridge(
                notifier=notifier,
                summary_interval_sec=float(os.getenv("TELEGRAM_SUMMARY_INTERVAL_SEC", "900")),
                dynamo_reader=dynamo_reader,
                provider_circuit_alert_ttl_sec=settings.provider_circuit_alert_ttl_sec,
            )
            bridge.attach(context.bus)
            bridge.install_log_handler()
            context.bridge = bridge
            context.summary_task = asyncio.create_task(bridge.run_summary_loop(context.stop_event))
            bot_token = str(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
            chat_id = deps.resolve_telegram_chat_id()
            if bot_token and chat_id is not None and deps.telegram_command_listener_enabled():
                from src.notifications.telegram_command_listener import TelegramCommandListener

                deps.maybe_set_live_bot_commands(notifier, chat_id)
                listener = TelegramCommandListener(
                    bot_token=bot_token,
                    authorized_chat_id=chat_id,
                    notifier=notifier,
                    command_handlers=deps.build_live_command_handlers(
                        context.runtime,
                        context.tp_position_service,
                    ),
                )
                context.command_task = asyncio.create_task(
                    listener.run(context.stop_event),
                    name="live-telegram-commands",
                )
                logger.info("live_headless_command_listener_started")
            elif bot_token and chat_id is not None:
                logger.info("live_headless_command_listener_disabled", reason="env_toggle")

        logger.info(
            "live_headless_starting",
            iching_filter=False,
            poll_seconds=scan_interval,
            market_limit=settings.scan_market_limit,
            use_headless_grok=deps.use_headless_grok(),
            use_headless_gemini=deps.use_headless_gemini(),
        )
        runtime.start()
        runtime.set_scan_enabled(True)
        fast_scanner = FastScanner(
            market_client=runtime._market_client,
            snapshot_store=snapshot_store,
            priority_queue=prefilter_queue,
            wake_deep_scan=lambda: getattr(runtime, "_wake_event", threading.Event()).set(),
            interval_sec=getattr(settings, "fast_scan_interval_sec", 60),
            flag_threshold=getattr(settings, "fast_scan_flag_threshold", 0.40),
            urgent_threshold=getattr(settings, "fast_scan_urgent_threshold", 0.70),
            price_delta_weight=getattr(settings, "fast_scan_price_delta_weight", 0.35),
            volume_spike_weight=getattr(settings, "fast_scan_volume_spike_weight", 0.30),
            event_proximity_weight=getattr(settings, "fast_scan_event_proximity_weight", 0.20),
            spread_compression_weight=getattr(settings, "fast_scan_spread_compression_weight", 0.15),
            price_delta_ceiling=getattr(settings, "fast_scan_price_delta_ceiling", 0.10),
            volume_spike_factor=getattr(settings, "fast_scan_volume_spike_factor", 1.0),
            countdown_bonus_enabled=bool(getattr(settings, "countdown_priority_enabled", False)),
            countdown_bonus_weight=0.15,
            countdown_imminent_minutes=getattr(settings, "countdown_imminent_minutes", 30.0),
            countdown_approaching_minutes=getattr(settings, "countdown_approaching_minutes", 60.0),
            countdown_upcoming_minutes=getattr(settings, "countdown_upcoming_minutes", 120.0),
            min_liquidity=getattr(settings, "fast_scan_min_liquidity", 10_000.0),
        )
        try:
            fast_scan_default_enabled = bool(getattr(settings, "fast_scan_enabled", False))
        except Exception:
            fast_scan_default_enabled = False
        context.fast_scan_control_task = asyncio.create_task(
            deps.run_fast_scan_controller(
                stop_event=context.stop_event,
                fast_scanner=fast_scanner,
                default_enabled=fast_scan_default_enabled,
            ),
            name="fast-scan-control",
        )
        context.order_cap_control_task = asyncio.create_task(
            deps.run_order_cap_controller(stop_event=context.stop_event),
            name="order-cap-control",
        )
        context.runtime_started = True
        await context.stop_event.wait()
    except Exception as exc:
        if not context.runtime_started:
            deps.send_startup_failure_alert(notifier, exc)
        raise
    finally:
        if context.bridge is not None:
            context.bridge.mark_shutdown_expected()
        if context.runtime_started and context.runtime is not None:
            logger.info("live_headless_stopping")
            context.runtime.stop()
        if context.tp_position_service is not None:
            context.tp_position_service.shutdown()

        if context.enrichment_service is not None:
            try:
                await context.enrichment_service.aclose()
            except Exception as exc:
                logger.warning("live_headless_enrichment_aclose_failed", error=str(exc))
        if context.sentiment_service is not None:
            try:
                await context.sentiment_service.aclose()
            except Exception as exc:
                logger.warning("live_headless_sentiment_aclose_failed", error=str(exc))

        if context.stop_event is not None:
            context.stop_event.set()
        if context.summary_task is not None:
            await context.summary_task
        if context.command_task is not None:
            await context.command_task
        if context.drain_task is not None:
            await context.drain_task
        if context.fast_scan_control_task is not None:
            await context.fast_scan_control_task
        if context.order_cap_control_task is not None:
            await context.order_cap_control_task
        if context.bridge is not None:
            context.bridge.uninstall_log_handler()
        if context.runtime_started:
            logger.info("live_headless_stopped")
