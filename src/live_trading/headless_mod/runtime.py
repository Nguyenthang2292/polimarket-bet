from __future__ import annotations

import asyncio
import inspect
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
    control_server_stop: Callable[[], None] | None = None
    control_server_thread: threading.Thread | None = None
    fast_scan_control_task: asyncio.Task[None] | None = None
    order_cap_control_task: asyncio.Task[None] | None = None
    runtime: Any | None = None
    tp_position_service: Any | None = None
    revalidation_service: Any | None = None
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
        context.stop_event = asyncio.Event()

        context.enrichment_service = deps.build_enrichment_service()
        context.sentiment_service = deps.build_sentiment_service()
        dynamo_reader = deps.build_dynamo_reader()
        open_orders_fetcher = deps.build_open_orders_fetcher()
        open_position_counter = (
            open_orders_fetcher.fetch_open_order_count
            if open_orders_fetcher is not None
            else None
        )
        context.tp_position_service, context.revalidation_service = _build_tp_position_service(
            settings=settings,
            bus=context.bus,
            open_orders_fetcher=open_orders_fetcher,
            resolve_take_profit_runtime_config=deps.resolve_take_profit_runtime_config,
            enrichment_service=context.enrichment_service,
        )

        deps.install_signal_handlers(context.stop_event)
        context.drain_task = asyncio.create_task(deps.drain_bus_loop(context.bus, context.stop_event))

        enrichment_service = context.enrichment_service
        if enrichment_service is None:
            raise RuntimeError("enrichment service was not built")
        await enrichment_service.astart()
        
        if context.revalidation_service:
            await context.revalidation_service.start()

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
        from src.live_trading.runtime import LiveTradingRuntime

        def _is_market_closing(market_id: str) -> bool:
            if context.tp_position_service and context.tp_position_service.is_market_cancelling(market_id):
                return True
            if context.revalidation_service and context.revalidation_service._close_coordinator.is_market_closing(market_id):
                return True
            return False

        tp_cancelling_guard: Any | None = None
        if context.tp_position_service is not None and context.revalidation_service is None:
            tp_cancelling_guard = context.tp_position_service.is_market_cancelling
        elif context.tp_position_service is not None or context.revalidation_service is not None:
            tp_cancelling_guard = _is_market_closing

        runtime = LiveTradingRuntime(
            bus=context.bus,
            tp_cancelling=tp_cancelling_guard,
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

        # Always start LiveControlServer even if notifier is disabled,
        # as it's the new standard for runtime control via Hermes.
        from src.live_trading.headless_mod.control import LiveControlServer
        control_server = LiveControlServer(
            runtime=context.runtime,
            tp_position_service=context.tp_position_service,
        )
        control_ready = threading.Event()
        control_state: dict[str, Any] = {}

        def _run_control_server_thread() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            server_stop_event = asyncio.locks.Event()

            def _stop_control_server() -> None:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(server_stop_event.set)

            control_state["stop"] = _stop_control_server
            control_ready.set()
            try:
                loop.run_until_complete(control_server.run(server_stop_event))
            except Exception:
                logger.exception("live_control_server.thread_failed")
            finally:
                loop.close()

        context.control_server_thread = threading.Thread(
            target=_run_control_server_thread,
            name="live-control-server",
            daemon=True,
        )
        context.control_server_thread.start()
        if not control_ready.wait(timeout=5.0):
            logger.warning("live_control_server.thread_start_timeout")
        context.control_server_stop = control_state.get("stop")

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
            astop = getattr(context.runtime, "astop", None)
            if callable(astop):
                stop_result = astop()
                if inspect.isawaitable(stop_result):
                    await stop_result
                else:
                    context.runtime.stop()
            else:
                context.runtime.stop()
        if context.revalidation_service is not None:
            await context.revalidation_service.stop()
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
        if context.control_server_stop is not None:
            context.control_server_stop()
        if context.control_server_thread is not None:
            await asyncio.to_thread(context.control_server_thread.join, 10.0)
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
