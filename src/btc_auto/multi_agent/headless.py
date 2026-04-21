from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from src.btc_auto.multi_agent import AgentOrchestrator, MultiAgentConfig
from src.btc_auto.multi_agent.gemini_client import GeminiAgentClient
from src.enrichment.provider_mesh.key_pool import KeyPool, parse_key_string
from src.notifications import TelegramNotifier

LOGGER = logging.getLogger(__name__)

_REQUIRED_RUNTIME_ENV_KEYS: tuple[str, ...] = (
    "GEMINI_API_KEYS",
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_FUNDER_ADDRESS",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
)


def _project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_multi_agent_payload(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        LOGGER.warning("multi_agent_headless_config_load_failed", extra={"error": str(exc)})
        return {}
    if not isinstance(raw, dict):
        return {}
    multi_agent_raw = raw.get("multi_agent")
    if not isinstance(multi_agent_raw, dict):
        return {}
    return {str(key): value for key, value in multi_agent_raw.items()}


def _validate_runtime_env() -> None:
    missing = [key for key in _REQUIRED_RUNTIME_ENV_KEYS if not str(os.getenv(key, "")).strip()]
    if missing:
        raise RuntimeError(f"Missing required env keys: {', '.join(missing)}")


def _build_telegram_notifier() -> TelegramNotifier | None:
    bot_token = str(os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
    chat_id = str(os.getenv("TELEGRAM_CHAT_ID", "")).strip()
    if not bot_token or not chat_id:
        return None
    return TelegramNotifier(bot_token=bot_token, chat_id=chat_id)


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def _request_shutdown(sig_name: str) -> None:
        if stop_event.is_set():
            return
        LOGGER.info("multi_agent_headless_shutdown_requested", extra={"signal": sig_name})
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown, sig.name)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_args, name=sig.name: _request_shutdown(name))


async def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    root = _project_root()
    load_dotenv(dotenv_path=root / ".env", override=False)
    _validate_runtime_env()

    config_path = Path(os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml")))
    config_payload = _load_multi_agent_payload(config_path)
    config = MultiAgentConfig.from_mapping(config_payload)

    gemini_keys = parse_key_string(os.getenv("GEMINI_API_KEYS", ""))
    if not gemini_keys:
        raise RuntimeError("GEMINI_API_KEYS is empty")
    gemini_client = GeminiAgentClient(
        key_pool=KeyPool(gemini_keys),
        model=config.gemini.model,
    )

    notifier = _build_telegram_notifier()
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)

    orchestrator = AgentOrchestrator(
        config=config,
        gemini_client=gemini_client,
        telegram_notifier=notifier,
        stop_event=stop_event,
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
