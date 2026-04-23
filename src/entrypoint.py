from __future__ import annotations

import asyncio
import logging
import os


LOGGER = logging.getLogger(__name__)


async def _run_all() -> None:
    from pathlib import Path

    from dotenv import load_dotenv

    from src.enrichment.provider_mesh.key_pool import KeyPool, parse_key_string
    from src.multi_agent import AgentOrchestrator, MultiAgentConfig
    from src.multi_agent.gemini_client import GeminiAgentClient
    from src.multi_agent import headless as multi_headless
    from src.multi_agent.telegram_controller import MultiAgentTelegramController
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

    multi_headless._validate_runtime_env()
    wallet_headless._validate_runtime_env()

    multi_config_path = Path(os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml")))
    wallet_config_path = Path(os.getenv("WCOPY_CONTROL_CONFIG_PATH", str(root / "control_config.yaml")))
    multi_payload = multi_headless._load_multi_agent_payload(multi_config_path)
    wallet_payload = wallet_headless._load_wallet_copy_payload(wallet_config_path)

    multi_config = MultiAgentConfig.from_mapping(multi_payload)
    wallet_config = WalletCopyConfig.from_mapping(wallet_payload)

    for _gemini_var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEY"):
        _raw = str(os.getenv(_gemini_var, "")).strip()
        if _raw:
            break
    else:
        _raw = ""
    gemini_keys = parse_key_string(_raw)
    if not gemini_keys:
        raise RuntimeError("No Gemini API keys found — set GEMINI_API_KEYS or GEMINI_TEXT_API_KEY")
    gemini_client = GeminiAgentClient(
        key_pool=KeyPool(gemini_keys),
        model=multi_config.gemini.model,
    )

    multi_notifier = multi_headless._build_telegram_notifier()
    execution_gateway = multi_headless._build_execution_gateway(multi_config)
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
    )

    # external_router=True disables the internal listener inside WalletCopyRuntime so
    # there is exactly one getUpdates long-poll in the process (the router below).
    def _multi_agent_status_provider() -> dict[str, object]:
        snapshot = orchestrator.get_status()
        if not isinstance(snapshot, dict):
            return {}
        return snapshot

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

    router: TelegramCommandRouter | None = None
    if wallet_bot_token and wallet_chat_id and wallet_notifier is not None:
        router = TelegramCommandRouter(
            bot_token=wallet_bot_token,
            authorized_chat_id=int(wallet_chat_id),
            notifier=wallet_notifier,
        )
        router.register_commands(wallet_runtime.get_telegram_handlers())
        ma_controller = MultiAgentTelegramController(
            orchestrator,
            config_path=multi_config_path,
        )
        router.register_commands(ma_controller.get_telegram_handlers())
        router.register_callbacks(ma_controller.get_callback_handlers())

    LOGGER.info(
        "entrypoint_run_all_starting",
        extra={
            "multi_config_path": str(multi_config_path),
            "wallet_config_path": str(wallet_config_path),
            "wallet_copy_enabled": bool(wallet_config.enabled),
            "router_enabled": router is not None,
        },
    )

    wallet_task: asyncio.Task[None] | None = None
    router_task: asyncio.Task[None] | None = None
    stop_wait_task: asyncio.Task[bool] | None = None
    wallet_stop_requested = False
    try:
        await orchestrator.start()
        wallet_task = asyncio.create_task(wallet_runtime.run(), name="wallet-copy-runtime")
        if router is not None:
            router_task = asyncio.create_task(router.run(stop_event), name="telegram-router")
        stop_wait_task = asyncio.create_task(stop_event.wait(), name="run-all-stop-wait")

        watch_tasks: set[asyncio.Task] = {wallet_task, stop_wait_task}
        if router_task is not None:
            watch_tasks.add(router_task)
        done, pending = await asyncio.wait(watch_tasks, return_when=asyncio.FIRST_COMPLETED)
        if stop_wait_task in done:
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
    raise ValueError(f"Unknown RUN_MODE: {mode!r}. Expected: wcopy | multi_agent | all")


if __name__ == "__main__":
    main()
