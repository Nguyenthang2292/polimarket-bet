from __future__ import annotations

import asyncio
import logging
import os
import subprocess
from typing import Literal, cast

from src.hermes_orchestrator.config_writer import ConfigWriter
from src.hermes_orchestrator.data_collector import DataCollector, build_dynamo_reader_from_env
from src.hermes_orchestrator.event_monitor import EventMonitor
from src.hermes_orchestrator.gemini_reasoner import GeminiReasoner
from src.hermes_orchestrator.hard_limit_validator import HardLimitValidator
from src.hermes_orchestrator.live_controller import LiveTradingController

_LOGGER = logging.getLogger(__name__)

DEFAULT_PERIODIC_INTERVAL_SEC = 900
ALLOWED_RESTART_SERVICES = {"polimarket-agent.service", "live-trading.service", "btc-auto.service"}
TARGETS = {"multi_agent", "btc_auto", "live_trading"}
Target = Literal["multi_agent", "btc_auto", "live_trading"]


class HermesOrchestrator:
    def __init__(self) -> None:
        config_path = os.getenv("MULTI_AGENT_CONFIG_PATH", "./control_config.yaml")
        gemini_key = self._resolve_gemini_key()
        target_raw = os.getenv("HERMES_ORCHESTRATOR_TARGET", "multi_agent").strip().lower()
        if target_raw not in TARGETS:
            raise ValueError(f"Unsupported HERMES_ORCHESTRATOR_TARGET: {target_raw!r}")
        self._target = cast(Target, target_raw)
        self._apply_mode = os.getenv("HERMES_ORCHESTRATOR_APPLY_MODE", "write_then_restart")
        restart_raw = os.getenv("HERMES_ORCHESTRATOR_RESTART_SERVICES", "").strip()
        self._restart_services = [item.strip() for item in restart_raw.split(",") if item.strip()]
        unknown_restart_services = sorted(set(self._restart_services) - ALLOWED_RESTART_SERVICES)
        if unknown_restart_services:
            raise ValueError(f"Unsupported restart services: {unknown_restart_services}")
        if self._apply_mode == "write_then_restart" and not self._restart_services:
            raise ValueError("HERMES_ORCHESTRATOR_RESTART_SERVICES is required")
        self._periodic_interval_sec = max(
            int(os.getenv("HERMES_ORCHESTRATOR_INTERVAL_SEC", str(DEFAULT_PERIODIC_INTERVAL_SEC))),
            60,
        )
        self._cycle_lock = asyncio.Lock()

        self._writer = ConfigWriter(config_path)
        self._collector = DataCollector(dynamo_reader=build_dynamo_reader_from_env(), target=self._target)
        self._reasoner = GeminiReasoner(api_key=gemini_key, target=self._target)
        self._live_controller = LiveTradingController() if self._target == "live_trading" else None
        self._monitor = EventMonitor(
            data_collector=self._collector,
            on_emergency=self._run_cycle,
            poll_interval_sec=max(int(os.getenv("HERMES_ORCHESTRATOR_EVENT_POLL_SEC", "60")), 15),
            drawdown_trigger_pct=float(os.getenv("HERMES_ORCHESTRATOR_DRAWDOWN_TRIGGER_PCT", "15.0")),
            consecutive_loss_trigger=int(os.getenv("HERMES_ORCHESTRATOR_CONSECUTIVE_LOSS_TRIGGER", "5")),
            throttle_sec=max(int(os.getenv("HERMES_ORCHESTRATOR_EVENT_THROTTLE_SEC", "300")), 60),
        )

    async def run(self) -> None:
        _LOGGER.info(
            "hermes_orchestrator.started target=%s restart_services=%s",
            self._target,
            self._restart_services,
        )
        asyncio.create_task(self._monitor.run(), name="hermes-orchestrator-event-monitor")
        while True:
            await self._run_cycle()
            await asyncio.sleep(self._periodic_interval_sec)

    async def _run_cycle(self) -> None:
        if self._cycle_lock.locked():
            _LOGGER.info("orchestrator.cycle_skipped reason=cycle_already_running")
            return
        async with self._cycle_lock:
            await self._run_cycle_locked()

    async def _run_cycle_locked(self) -> None:
        try:
            perf, ctx = await self._collector.collect()
            current = self._writer.read()
            patch = await self._reasoner.propose_patch(perf, ctx, current)
            if not patch:
                _LOGGER.info("orchestrator.no_changes_proposed")
                return

            validator = HardLimitValidator(current, balance_usdc=perf.balance_usdc, target=self._target)
            result = validator.validate(patch)
            if not result.valid:
                _LOGGER.warning("orchestrator.patch_rejected violations=%s", result.violations)
                return

            applied = self._writer.apply_patch(patch)
            if not applied:
                return
            live_apply_failed = False
            if self._live_controller is not None:
                live_result = await asyncio.to_thread(self._live_controller.apply_patch, patch)
                live_apply_failed = not live_result.ok
                if live_apply_failed:
                    _LOGGER.warning(
                        "orchestrator.live_patch_hot_apply_failed failed_actions=%s messages=%s",
                        live_result.failed_actions,
                        live_result.messages,
                    )

            if (result.requires_restart or live_apply_failed) and self._apply_mode == "write_then_restart":
                self._restart_targets()
            _LOGGER.info("orchestrator.patch_applied keys=%s", list(patch.keys()))
        except Exception:
            _LOGGER.exception("orchestrator.cycle_failed")

    def _restart_targets(self) -> None:
        for service in self._restart_services:
            subprocess.run(
                ["sudo", "/bin/systemctl", "restart", service],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            _LOGGER.info("orchestrator.restarted_service service=%s", service)

    @staticmethod
    def _resolve_gemini_key() -> str:
        for name in ("GEMINI_TEXT_API_KEY", "GEMINI_TEXT_API_KEYS", "GEMINI_API_KEYS"):
            for item in os.getenv(name, "").split(","):
                key = item.strip()
                if key:
                    return key
        return ""
