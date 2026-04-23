from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from src.wallet_copy import WalletCopyConfig, WalletCopyRuntime
from src.notifications import TelegramNotifier

LOGGER = logging.getLogger(__name__)

_DEFAULT_SUMMARY_INTERVAL_SEC = 3600
_REQUIRED_RUNTIME_ENV_KEYS: tuple[str, ...] = (
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_FUNDER_ADDRESS",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
    "DUNE_API_KEY",
)


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _load_wallet_copy_payload(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        LOGGER.warning("wallet_copy_headless_config_load_failed", extra={"error": str(exc)})
        return {}
    if not isinstance(raw, dict):
        return {}
    wallet_copy_raw = raw.get("wallet_copy")
    if not isinstance(wallet_copy_raw, dict):
        return {}
    return {str(key): value for key, value in wallet_copy_raw.items()}


def _parse_summary_interval_sec(raw_value: str | None) -> int:
    raw = str(raw_value or "").strip()
    if not raw:
        return _DEFAULT_SUMMARY_INTERVAL_SEC
    try:
        parsed = int(float(raw))
    except (TypeError, ValueError):
        return _DEFAULT_SUMMARY_INTERVAL_SEC
    return max(parsed, 60)


def _build_telegram_notifier() -> tuple[TelegramNotifier | None, str, int | None]:
    bot_token = str(os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
    chat_id_raw = str(os.getenv("TELEGRAM_CHAT_ID", "")).strip()
    if not bot_token or not chat_id_raw:
        LOGGER.warning("wallet_copy_headless_telegram_disabled_missing_env")
        return None, "", None

    try:
        authorized_chat_id = int(chat_id_raw)
    except (TypeError, ValueError):
        LOGGER.warning("wallet_copy_headless_telegram_disabled_invalid_chat_id")
        return None, "", None

    notifier = TelegramNotifier(bot_token=bot_token, chat_id=chat_id_raw)
    return notifier, bot_token, authorized_chat_id


def _validate_runtime_env() -> None:
    missing = [key for key in _REQUIRED_RUNTIME_ENV_KEYS if not str(os.getenv(key, "")).strip()]
    if missing:
        joined = ", ".join(missing)
        raise RuntimeError(f"Missing required runtime env keys: {joined}")


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def _request_shutdown(sig_name: str) -> None:
        if stop_event.is_set():
            return
        LOGGER.info("wallet_copy_headless_shutdown_requested", extra={"signal": sig_name})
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
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    root = _project_root()
    load_dotenv(dotenv_path=root / ".env", override=False)
    _validate_runtime_env()

    control_config_path = Path(os.getenv("WCOPY_CONTROL_CONFIG_PATH", str(root / "control_config.yaml")))
    wallet_copy_payload = _load_wallet_copy_payload(control_config_path)
    config = WalletCopyConfig.from_mapping(wallet_copy_payload)

    summary_interval_sec = _parse_summary_interval_sec(os.getenv("TELEGRAM_SUMMARY_INTERVAL_SEC"))
    notifier, telegram_bot_token, telegram_chat_id = _build_telegram_notifier()

    runtime = WalletCopyRuntime(
        config=config,
        telegram_notifier=notifier,
        telegram_bot_token=telegram_bot_token,
        telegram_authorized_chat_id=telegram_chat_id,
        telegram_summary_interval_sec=float(summary_interval_sec),
    )

    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)

    LOGGER.info(
        "wallet_copy_headless_starting",
        extra={
            "config_path": str(control_config_path),
            "wallet_copy_enabled": bool(config.enabled),
            "telegram_enabled": bool(notifier is not None and notifier.enabled),
            "summary_interval_sec": summary_interval_sec,
        },
    )

    runtime_task = asyncio.create_task(runtime.run(), name="wallet-copy-runtime")
    stop_wait_task = asyncio.create_task(stop_event.wait(), name="wallet-copy-stop-wait")

    done, pending = await asyncio.wait({runtime_task, stop_wait_task}, return_when=asyncio.FIRST_COMPLETED)

    if stop_wait_task in done:
        await runtime.stop()
        await runtime_task
    else:
        await runtime_task
        stop_wait_task.cancel()
        await asyncio.gather(stop_wait_task, return_exceptions=True)

    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)

    LOGGER.info("wallet_copy_headless_stopped")


if __name__ == "__main__":
    asyncio.run(main())
