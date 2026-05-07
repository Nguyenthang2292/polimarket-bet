from __future__ import annotations

import asyncio
import logging
from typing import Any

import structlog

from src.gui.event_bus import AppEventBus
from src.multi_agent.bootstrap import install_signal_handlers as _bootstrap_install_signal_handlers
from src.notifications import TelegramNotifier

from src.live_trading.headless_mod.config import (
    _resolve_fast_scan_enabled,
    _resolve_order_cap_from_control_config,
)

logger = structlog.get_logger()


async def _run_order_cap_controller(
    *,
    stop_event: asyncio.Event,
    poll_sec: float = 5.0,
) -> None:
    from src.config import settings as _settings

    active_cap: float | None = None
    delay = max(float(poll_sec), 0.5)
    default_cap = float(getattr(_settings, "order_max_usdc", 500.0))
    while not stop_event.is_set():
        cap, from_control = _resolve_order_cap_from_control_config(default_cap)
        if cap != active_cap:
            _settings.order_max_usdc = cap
            logger.info(
                "headless.order_cap_updated",
                order_max_usdc=cap,
                source="control_config" if from_control else "settings",
            )
            active_cap = cap
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            continue


async def _cancel_fast_scan_task(task: asyncio.Task[None] | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


async def _run_fast_scan_controller(
    *,
    stop_event: asyncio.Event,
    fast_scanner: Any,
    default_enabled: bool,
    poll_sec: float = 5.0,
) -> None:
    fast_scan_task: asyncio.Task[None] | None = None
    active_enabled: bool | None = None
    active_from_control: bool | None = None
    delay = max(float(poll_sec), 0.5)
    try:
        while not stop_event.is_set():
            enabled, from_control = _resolve_fast_scan_enabled(default_enabled)
            if (
                enabled != active_enabled
                or from_control != active_from_control
                or (enabled and (fast_scan_task is None or fast_scan_task.done()))
            ):
                if enabled:
                    if fast_scan_task is None or fast_scan_task.done():
                        fast_scan_task = asyncio.create_task(
                            fast_scanner.run(stop_event),
                            name="fast-scanner",
                        )
                    logger.info(
                        "headless.fast_scan_enabled",
                        enabled=True,
                        source="control_config" if from_control else "settings",
                    )
                else:
                    await _cancel_fast_scan_task(fast_scan_task)
                    fast_scan_task = None
                    logger.info(
                        "headless.fast_scan_enabled",
                        enabled=False,
                        source="control_config" if from_control else "settings",
                    )
                active_enabled = enabled
                active_from_control = from_control
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                continue
    finally:
        await _cancel_fast_scan_task(fast_scan_task)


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
        side=payload.get("side"),
        stake_usdc=payload.get("stake_usdc"),
        sizing_mode=payload.get("sizing_mode"),
        edge_score=payload.get("edge_score"),
        final_confidence=payload.get("final_confidence"),
        effective_yes_prob=payload.get("effective_yes_probability"),
        predicted_yes_prob=payload.get("predicted_yes_probability"),
        market_yes_prob=payload.get("market_yes_probability"),
        agreement=payload.get("agreement_ratio"),
        confidence=payload.get("confidence_score"),
        bayes_prior=payload.get("bayesian_prior_yes_probability"),
        bayes_posterior=payload.get("bayesian_posterior_yes_probability"),
        bayes_lr=payload.get("bayesian_likelihood_ratio"),
        bayes_adj_lr=payload.get("bayesian_adjusted_likelihood_ratio"),
        bayes_reliability=payload.get("bayesian_reliability"),
        bayes_updates=payload.get("bayesian_update_count"),
        bayes_duplicate=payload.get("bayesian_duplicate_evidence"),
        bayes_capped=payload.get("bayesian_posterior_capped"),
        execution_role=payload.get("execution_role"),
        market_category=payload.get("market_category"),
        nash_crowd_regime=payload.get("nash_crowd_regime"),
        nash_contrarian=payload.get("nash_contrarian"),
        nash_target_maker=payload.get("nash_target_maker_ratio"),
        nash_observed_maker=payload.get("nash_observed_maker_ratio"),
        nash_reason=payload.get("nash_reason"),
        enrichment_status=payload.get("enrichment_status"),
        degraded=payload.get("degraded"),
        fallback_used=payload.get("fallback_used"),
        success=payload.get("success"),
        order_id=payload.get("order_id"),
        order_status=payload.get("order_status"),
        error_message=payload.get("error_message"),
        summary=payload.get("summary"),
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
