from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from src.multi_agent import AgentOrchestrator
from src.enrichment.provider_mesh.key_pool import KeyPool
from src.multi_agent.bootstrap import (
    REQUIRED_EXECUTION_ENV_KEYS,
    REQUIRED_RUNTIME_ENV_KEYS,
    build_execution_gateway as _bootstrap_build_execution_gateway,
    fetch_initial_capital as _bootstrap_fetch_initial_capital,
    build_open_positions_provider as _bootstrap_build_open_positions_provider,
    build_telegram_notifier as _bootstrap_build_telegram_notifier,
    install_signal_handlers as _bootstrap_install_signal_handlers,
    load_control_config as _bootstrap_load_control_config,
    load_env as _bootstrap_load_env,
    load_multi_agent_payload as _bootstrap_load_multi_agent_payload,
    parse_gemini_keys,
    project_root as _bootstrap_project_root,
    resolve_gemini_key_string as _bootstrap_resolve_gemini_key_string,
    validate_runtime_env as _bootstrap_validate_runtime_env,
)
from src.multi_agent.gemini_client import GeminiAgentClient

LOGGER = logging.getLogger(__name__)

_REQUIRED_RUNTIME_ENV_KEYS: tuple[str, ...] = REQUIRED_RUNTIME_ENV_KEYS
_REQUIRED_EXECUTION_ENV_KEYS: tuple[str, ...] = REQUIRED_EXECUTION_ENV_KEYS


def _resolve_gemini_key_string() -> str:
    return _bootstrap_resolve_gemini_key_string()


def _project_root() -> Path:
    return _bootstrap_project_root()


def _load_multi_agent_payload(config_path: Path):
    return _bootstrap_load_multi_agent_payload(config_path)


def _validate_runtime_env() -> None:
    _bootstrap_validate_runtime_env(_REQUIRED_RUNTIME_ENV_KEYS)


def _build_telegram_notifier():
    return _bootstrap_build_telegram_notifier()


def _parse_int_env(name: str, default: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _build_execution_gateway(config):
    return _bootstrap_build_execution_gateway(config)


def _build_open_positions_provider(config):
    return _bootstrap_build_open_positions_provider(config)


async def _fetch_initial_capital() -> float:
    return await _bootstrap_fetch_initial_capital()


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    _bootstrap_install_signal_handlers(stop_event, logger=LOGGER)


async def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    root = _bootstrap_load_env()
    _validate_runtime_env()

    config_path = Path(os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml")))
    config = await _bootstrap_load_control_config(config_path)

    gemini_keys = parse_gemini_keys()
    if not gemini_keys:
        raise RuntimeError("No Gemini API keys found - set GEMINI_API_KEYS or GEMINI_TEXT_API_KEY")
    gemini_client = GeminiAgentClient(
        key_pool=KeyPool(gemini_keys),
        model=config.gemini.model,
        fallback_models=config.gemini.fallback_models,
    )

    notifier = _build_telegram_notifier()
    execution_gateway = _build_execution_gateway(config)
    open_positions_provider = _build_open_positions_provider(config)
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)

    orchestrator = AgentOrchestrator(
        config=config,
        gemini_client=gemini_client,
        telegram_notifier=notifier,
        stop_event=stop_event,
        execution_gateway=execution_gateway,
        open_positions_provider=open_positions_provider,
    )

    LOGGER.info(
        "multi_agent_headless_starting",
        extra={
            "config_path": str(config_path),
            "telegram_enabled": bool(notifier is not None and notifier.enabled),
        },
    )
    try:
        await orchestrator.start()
        await stop_event.wait()
    finally:
        await orchestrator.stop()
        LOGGER.info("multi_agent_headless_stopped")


if __name__ == "__main__":
    asyncio.run(main())
