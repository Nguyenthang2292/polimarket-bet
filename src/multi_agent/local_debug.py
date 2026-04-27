from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path

from src.multi_agent import AgentOrchestrator
from src.multi_agent.bootstrap import (
    build_execution_gateway,
    build_key_pool,
    build_open_positions_provider,
    build_telegram_notifier,
    install_signal_handlers,
    load_control_config,
    load_env,
    project_root,
    validate_runtime_env,
)
from src.multi_agent.debug_runtime import LocalDebugApp
from src.multi_agent.debug_render import CliLogHandler
from src.multi_agent.gemini_client import GeminiAgentClient

LOGGER = logging.getLogger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Multi-agent local debug CLI")
    default_config = os.getenv("MULTI_AGENT_CONFIG_PATH") or str(project_root() / "control_config.yaml")
    parser.add_argument(
        "--config",
        default=default_config,
        help="Path to control_config.yaml",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("LOG_LEVEL", "INFO"),
        help="Python log level",
    )
    parser.add_argument(
        "--refresh-ms",
        type=int,
        default=int(os.getenv("MULTI_AGENT_DEBUG_REFRESH_MS", "750") or "750"),
        help="Dashboard refresh interval in milliseconds",
    )
    parser.add_argument(
        "--agent",
        default=str(os.getenv("MULTI_AGENT_DEBUG_AGENT", "")).strip(),
        help="Focus log view on one agent name",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        default=str(os.getenv("MULTI_AGENT_DEBUG_COMPACT", "")).strip().lower() in {"1", "true", "yes"},
        help="Start in compact dashboard mode",
    )
    parser.add_argument(
        "--logs-only",
        action="store_true",
        default=str(os.getenv("MULTI_AGENT_DEBUG_LOGS_ONLY", "")).strip().lower() in {"1", "true", "yes"},
        help="Disable dashboard and stream colored logs only",
    )
    parser.add_argument(
        "--logs-scope",
        choices=("app", "all"),
        default=str(os.getenv("MULTI_AGENT_DEBUG_LOGS_SCOPE", "app")).strip().lower() or "app",
        help="When --logs-only is enabled, stream only app logs or all logs",
    )
    parser.add_argument(
        "--logs-detail",
        choices=("summary", "normal", "verbose"),
        default=str(os.getenv("MULTI_AGENT_DEBUG_LOGS_DETAIL", "summary")).strip().lower() or "summary",
        help="When --logs-only is enabled, control scan log verbosity",
    )
    return parser


def _install_logs_only_routing(
    log_level: str,
    *,
    logs_scope: str,
    logs_detail: str = "summary",
) -> tuple[list[logging.Handler], int]:
    root_logger = logging.getLogger()
    saved_handlers = list(root_logger.handlers)
    saved_level = root_logger.level
    handler = CliLogHandler(
        include_non_app=str(logs_scope).strip().lower() == "all",
        detail=str(logs_detail).strip().lower() or "summary",
    )
    handler.setLevel(getattr(logging, str(log_level).upper(), logging.INFO))
    root_logger.handlers = [handler]
    root_logger.setLevel(getattr(logging, str(log_level).upper(), logging.INFO))
    return saved_handlers, saved_level


def _restore_log_routing(saved_handlers: list[logging.Handler], saved_level: int) -> None:
    root_logger = logging.getLogger()
    root_logger.handlers = list(saved_handlers)
    root_logger.setLevel(saved_level)


async def _run_logs_only(
    *,
    orchestrator: AgentOrchestrator,
    stop_event: asyncio.Event,
    config_path: Path,
    log_level: str,
    logs_scope: str,
    logs_detail: str,
) -> None:
    saved_handlers, saved_level = _install_logs_only_routing(
        log_level,
        logs_scope=logs_scope,
        logs_detail=logs_detail,
    )
    try:
        LOGGER.info(
            "local_debug_logs_only_starting config=%s log_level=%s logs_scope=%s logs_detail=%s",
            str(config_path),
            str(log_level).upper(),
            str(logs_scope).lower(),
            str(logs_detail).lower(),
        )
        await orchestrator.start()
        await stop_event.wait()
    finally:
        await orchestrator.stop()
        LOGGER.info("local_debug_logs_only_stopped")
        _restore_log_routing(saved_handlers, saved_level)


async def _run(args: argparse.Namespace) -> None:
    logging.basicConfig(
        level=str(args.log_level).upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())
    logging.getLogger("httpcore").setLevel(os.getenv("HTTPCORE_LOG_LEVEL", "WARNING").upper())
    logging.getLogger("anyio").setLevel(os.getenv("ANYIO_LOG_LEVEL", "WARNING").upper())

    root = load_env()
    validate_runtime_env()
    config_path = Path(str(args.config).strip()) if str(args.config).strip() else (root / "control_config.yaml")
    config = await load_control_config(config_path)

    gemini_client = GeminiAgentClient(
        key_pool=build_key_pool(),
        model=config.gemini.model,
        fallback_models=config.gemini.fallback_models,
    )

    notifier = build_telegram_notifier()
    execution_gateway = build_execution_gateway(config)
    open_positions_provider = build_open_positions_provider(config)
    stop_event = asyncio.Event()
    install_signal_handlers(stop_event, logger=LOGGER)

    orchestrator = AgentOrchestrator(
        config=config,
        gemini_client=gemini_client,
        telegram_notifier=notifier,
        stop_event=stop_event,
        execution_gateway=execution_gateway,
        open_positions_provider=open_positions_provider,
    )

    app = LocalDebugApp(
        orchestrator=orchestrator,
        config=config,
        config_path=str(config_path),
        log_level=str(args.log_level),
        refresh_ms=int(args.refresh_ms),
        focused_agent=str(args.agent or "").strip().lower() or None,
        compact=bool(args.compact),
        max_log_lines=max(int(os.getenv("MULTI_AGENT_DEBUG_MAX_LOG_LINES", "400") or "400"), 50),
        default_filter=str(os.getenv("MULTI_AGENT_DEBUG_FILTER", "all")).strip().lower() or "all",
    )
    if bool(args.logs_only):
        await _run_logs_only(
            orchestrator=orchestrator,
            stop_event=stop_event,
            config_path=config_path,
            log_level=str(args.log_level),
            logs_scope=str(args.logs_scope),
            logs_detail=str(args.logs_detail),
        )
        return
    await app.run()


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    try:
        asyncio.run(_run(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
