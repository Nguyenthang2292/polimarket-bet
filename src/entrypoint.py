from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path


LOGGER = logging.getLogger(__name__)
DEFAULT_MULTI_AGENT_STATUS_SNAPSHOT_PATH = "/runtime/multi_agent_status.json"


async def _run_all() -> None:
    from dotenv import load_dotenv

    from src.enrichment.provider_mesh.key_pool import KeyPool
    from src.multi_agent import AgentOrchestrator, MultiAgentConfig
    from src.multi_agent.gemini_client import GeminiAgentClient
    import src.multi_agent.headless as multi_headless
    from src.multi_agent.live_control_client import LiveControlClient
    from src.multi_agent.telegram_controller import MultiAgentTelegramController
    from src.notifications.telegram_commands import build_runtime_bot_commands
    from src.notifications.telegram_router import TelegramCommandRouter
    from src.wallet_copy import WalletCopyConfig, WalletCopyRuntime
    from src.wallet_copy import headless as wallet_headless

    root = Path(__file__).resolve().parents[1]
    load_dotenv(dotenv_path=root / ".env", override=False)

    # Must configure logging before any further work so that INFO/WARNING from
    # all sub-modules are visible (individual headless.main() calls do this for
    # single-mode runs, but _run_all() is its own entry point).
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    multi_headless._validate_runtime_env()
    wallet_headless._validate_runtime_env()

    multi_config_path = Path(os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml")))
    wallet_config_path = Path(os.getenv("WCOPY_CONTROL_CONFIG_PATH", str(root / "control_config.yaml")))
    multi_payload = multi_headless._load_multi_agent_payload(multi_config_path)
    wallet_payload = wallet_headless._load_wallet_copy_payload(wallet_config_path)

    if not multi_payload.get("total_capital"):
        balance = await multi_headless._fetch_initial_capital()
        if balance > 0.0:
            multi_payload["total_capital"] = balance
            LOGGER.info("entrypoint_total_capital_from_balance capital=%.2f", balance)
    multi_config = MultiAgentConfig.from_mapping(multi_payload)
    wallet_config = WalletCopyConfig.from_mapping(wallet_payload)

    gemini_keys = multi_headless.parse_gemini_keys()
    if not gemini_keys:
        raise RuntimeError("No Gemini API keys found — set GEMINI_API_KEYS or GEMINI_TEXT_API_KEY")
    gemini_client = GeminiAgentClient(
        key_pool=KeyPool(gemini_keys),
        model=multi_config.gemini.model,
        fallback_models=multi_config.gemini.fallback_models,
    )

    multi_notifier = multi_headless._build_telegram_notifier()
    execution_gateway = multi_headless._build_execution_gateway(multi_config)
    open_positions_provider = multi_headless._build_open_positions_provider(multi_config)
    wallet_notifier, wallet_bot_token, wallet_chat_id = wallet_headless._build_telegram_notifier()
    wallet_summary_interval_sec = wallet_headless._parse_summary_interval_sec(
        os.getenv("TELEGRAM_SUMMARY_INTERVAL_SEC")
    )

    stop_event = asyncio.Event()
    multi_headless._install_signal_handlers(stop_event)

    orchestrator = AgentOrchestrator(
        config=multi_config,
        gemini_client=gemini_client,
        telegram_notifier=multi_notifier,
        stop_event=stop_event,
        execution_gateway=execution_gateway,
        open_positions_provider=open_positions_provider,
    )

    # external_router=True disables the internal listener inside WalletCopyRuntime so
    # there is exactly one getUpdates long-poll in the process (the router below).
    def _multi_agent_status_provider() -> dict[str, object]:
        snapshot = orchestrator.get_status()
        if not isinstance(snapshot, dict):
            return {}
        return snapshot

    snapshot_path = Path(
        os.getenv(
            "MULTI_AGENT_STATUS_SNAPSHOT_PATH",
            DEFAULT_MULTI_AGENT_STATUS_SNAPSHOT_PATH,
        ).strip()
        or DEFAULT_MULTI_AGENT_STATUS_SNAPSHOT_PATH
    )
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    LOGGER.info("entrypoint_multi_agent_status_snapshot_path_ready path=%s", snapshot_path)

    def _write_multi_agent_status_snapshot(path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": _multi_agent_status_provider(),
        }
        tmp_path = path.with_name(f"{path.name}.tmp")
        tmp_path.write_text(json.dumps(payload, default=str, sort_keys=True), encoding="utf-8")
        tmp_path.replace(path)

    async def _multi_agent_status_snapshot_loop(stop: asyncio.Event) -> None:
        LOGGER.info("entrypoint_multi_agent_status_snapshot_enabled path=%s", snapshot_path)
        while not stop.is_set():
            try:
                await asyncio.to_thread(_write_multi_agent_status_snapshot, snapshot_path)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.warning("entrypoint_multi_agent_status_snapshot_failed", exc_info=True)
            try:
                await asyncio.wait_for(stop.wait(), timeout=10.0)
            except TimeoutError:
                continue

    wallet_runtime = WalletCopyRuntime(
        config=wallet_config,
        monitor_event_bus=orchestrator.event_bus,
        telegram_notifier=wallet_notifier,
        telegram_bot_token=wallet_bot_token,
        telegram_authorized_chat_id=wallet_chat_id,
        telegram_summary_interval_sec=float(wallet_summary_interval_sec),
        multi_agent_status_provider=_multi_agent_status_provider,
        external_router=True,
    )

    router_enabled = os.getenv("TELEGRAM_COMMAND_ROUTER_ENABLED", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    router: TelegramCommandRouter | None = None
    if router_enabled and wallet_bot_token and wallet_chat_id and wallet_notifier is not None:
        router = TelegramCommandRouter(
            bot_token=wallet_bot_token,
            authorized_chat_id=int(wallet_chat_id),
            notifier=wallet_notifier,
        )
        router.register_commands(wallet_runtime.get_telegram_handlers())
        live_control_client = LiveControlClient(
            socket_path=str(
                os.getenv("LIVE_TRADING_CONTROL_SOCKET_PATH", "/run/polimarket/live-trading-control.sock")
            ).strip(),
            timeout_sec=float(os.getenv("LIVE_TRADING_CONTROL_TIMEOUT_SEC", "5.0")),
        )
        ma_controller = MultiAgentTelegramController(
            orchestrator,
            config_path=multi_config_path,
            live_control_client=live_control_client,
        )
        router.register_commands(ma_controller.get_telegram_handlers())
        router.register_callbacks(ma_controller.get_callback_handlers())
        set_my_commands = getattr(wallet_notifier, "set_my_commands", None)
        if callable(set_my_commands):
            try:
                set_my_commands(
                    build_runtime_bot_commands(),
                    scope_chat_id=int(wallet_chat_id),
                )
            except Exception:
                LOGGER.warning("entrypoint_set_my_commands_failed", exc_info=True)

    LOGGER.info(
        "entrypoint_run_all_starting",
        extra={
            "multi_config_path": str(multi_config_path),
            "wallet_config_path": str(wallet_config_path),
            "wallet_copy_enabled": bool(wallet_config.enabled),
            "router_enabled": router is not None,
        },
    )

    orchestrator_start_task: asyncio.Task[None] | None = None
    wallet_task: asyncio.Task[None] | None = None
    router_task: asyncio.Task[None] | None = None
    snapshot_task: asyncio.Task[None] | None = None
    stop_wait_task: asyncio.Task[bool] | None = None
    wallet_stop_requested = False
    start_failed = False
    try:
        try:
            await asyncio.to_thread(_write_multi_agent_status_snapshot, snapshot_path)
            LOGGER.info("entrypoint_multi_agent_status_snapshot_seeded path=%s", snapshot_path)
        except Exception:
            LOGGER.warning("entrypoint_multi_agent_status_snapshot_seed_failed", exc_info=True)
        # Start command handling immediately; multi-agent startup can perform
        # expensive async discovery, and must not block Telegram control.
        if router is not None:
            router_task = asyncio.create_task(router.run(stop_event), name="telegram-router")
            await asyncio.sleep(0)
        orchestrator_start_task = asyncio.create_task(
            orchestrator.start(),
            name="multi-agent-start",
        )
        wallet_task = asyncio.create_task(wallet_runtime.run(), name="wallet-copy-runtime")
        snapshot_task = asyncio.create_task(
            _multi_agent_status_snapshot_loop(stop_event),
            name="multi-agent-status-snapshot",
        )
        stop_wait_task = asyncio.create_task(stop_event.wait(), name="run-all-stop-wait")

        watch_tasks: set[asyncio.Task] = {orchestrator_start_task, wallet_task, stop_wait_task}
        if router_task is not None:
            watch_tasks.add(router_task)
        if snapshot_task is not None:
            watch_tasks.add(snapshot_task)
        while True:
            done, pending = await asyncio.wait(watch_tasks, return_when=asyncio.FIRST_COMPLETED)
            if orchestrator_start_task in done:
                exc = orchestrator_start_task.exception()
                if exc is not None:
                    LOGGER.error("entrypoint_multi_agent_start_failed", exc_info=exc)
                    stop_event.set()
                    await wallet_runtime.stop()
                    wallet_stop_requested = True
                    await wallet_task
                    start_failed = True
                    break
                watch_tasks.remove(orchestrator_start_task)
                orchestrator_start_task = None
                if not watch_tasks:
                    break
                continue
            if snapshot_task is not None and snapshot_task in done:
                exc = snapshot_task.exception()
                if exc is not None:
                    LOGGER.error("entrypoint_multi_agent_status_snapshot_crashed", exc_info=exc)
                    stop_event.set()
                    await wallet_runtime.stop()
                    wallet_stop_requested = True
                    await wallet_task
                    start_failed = True
                    break
                watch_tasks.remove(snapshot_task)
                snapshot_task = None
                if not watch_tasks:
                    break
                continue
            break

        if start_failed:
            pass
        elif stop_wait_task in done:
            await wallet_runtime.stop()
            wallet_stop_requested = True
            await wallet_task
        elif router_task is not None and router_task in done:
            # Router crashed — log and trigger full shutdown so Docker restarts cleanly
            exc = router_task.exception() if not router_task.cancelled() else None
            LOGGER.error("entrypoint_router_task_crashed", exc_info=exc)
            stop_event.set()
            await wallet_runtime.stop()
            wallet_stop_requested = True
            await wallet_task
        else:
            await wallet_task
            stop_wait_task.cancel()
            await asyncio.gather(stop_wait_task, return_exceptions=True)

        for pending_task in pending:
            pending_task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        stop_event.set()
        if not wallet_stop_requested:
            await wallet_runtime.stop()
        if wallet_task is not None and not wallet_task.done():
            wallet_task.cancel()
            await asyncio.gather(wallet_task, return_exceptions=True)
        if router_task is not None and not router_task.done():
            router_task.cancel()
            await asyncio.gather(router_task, return_exceptions=True)
        if snapshot_task is not None and not snapshot_task.done():
            snapshot_task.cancel()
            await asyncio.gather(snapshot_task, return_exceptions=True)
        if orchestrator_start_task is not None and not orchestrator_start_task.done():
            orchestrator_start_task.cancel()
            await asyncio.gather(orchestrator_start_task, return_exceptions=True)
        if stop_wait_task is not None and not stop_wait_task.done():
            stop_wait_task.cancel()
            await asyncio.gather(stop_wait_task, return_exceptions=True)
        await orchestrator.stop()
        LOGGER.info("entrypoint_run_all_stopped")


def main() -> None:
    mode = os.getenv("RUN_MODE", "wcopy").strip().lower()
    if mode == "wcopy":
        from src.wallet_copy.headless import main as run

        asyncio.run(run())
        return
    if mode == "multi_agent":
        from src.multi_agent.headless import main as run

        asyncio.run(run())
        return
    if mode == "all":
        asyncio.run(_run_all())
        return
    if mode == "telegram_commands":
        from src.notifications.telegram_command_sidecar import main as run

        asyncio.run(run())
        return
    raise ValueError(
        f"Unknown RUN_MODE: {mode!r}. Expected: wcopy | multi_agent | all | telegram_commands"
    )


if __name__ == "__main__":
    main()
