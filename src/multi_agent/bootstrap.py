from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from src.enrichment.provider_mesh.key_pool import KeyPool, parse_key_string
from src.multi_agent.models import MultiAgentConfig
from src.notifications import TelegramNotifier

LOGGER = logging.getLogger(__name__)

REQUIRED_RUNTIME_ENV_KEYS: tuple[str, ...] = (
    # GEMINI_API_KEYS is resolved separately with fallback to GEMINI_TEXT_API_KEY
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_FUNDER_ADDRESS",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
)
REQUIRED_EXECUTION_ENV_KEYS: tuple[str, ...] = REQUIRED_RUNTIME_ENV_KEYS


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def resolve_gemini_key_string() -> str:
    """Try GEMINI_API_KEYS first, fall back to GEMINI_TEXT_API_KEY."""
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def parse_gemini_keys() -> list[str]:
    return parse_key_string(resolve_gemini_key_string())


def build_key_pool() -> KeyPool:
    keys = parse_gemini_keys()
    if not keys:
        raise RuntimeError("No Gemini API keys found - set GEMINI_API_KEYS or GEMINI_TEXT_API_KEY")
    return KeyPool(keys)


def load_env(env_path: Path | None = None) -> Path:
    root = project_root()
    dotenv_path = env_path if env_path is not None else (root / ".env")
    load_dotenv(dotenv_path=dotenv_path, override=False)
    return root


def parse_int_env(name: str, default: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def load_multi_agent_payload(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        LOGGER.warning("multi_agent_config_load_failed", extra={"error": str(exc)})
        return {}
    if not isinstance(raw, dict):
        return {}
    multi_agent_raw = raw.get("multi_agent")
    if not isinstance(multi_agent_raw, dict):
        return {}
    return {str(key): value for key, value in multi_agent_raw.items()}


def validate_runtime_env(required_keys: tuple[str, ...] = REQUIRED_RUNTIME_ENV_KEYS) -> None:
    missing = [key for key in required_keys if not str(os.getenv(key, "")).strip()]
    if missing:
        raise RuntimeError(f"Missing required env keys: {', '.join(missing)}")


def build_telegram_notifier() -> TelegramNotifier | None:
    bot_token = str(os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
    chat_id = str(os.getenv("TELEGRAM_CHAT_ID", "")).strip()
    if not bot_token or not chat_id:
        return None
    return TelegramNotifier(bot_token=bot_token, chat_id=chat_id)


def build_execution_gateway(config: MultiAgentConfig):
    ensemble_cfg = getattr(config, "ensemble", None)
    if not bool(getattr(ensemble_cfg, "execution_enabled", False)):
        return None
    missing = [
        key for key in REQUIRED_EXECUTION_ENV_KEYS if not str(os.getenv(key, "")).strip()
    ]
    if missing:
        LOGGER.warning(
            "multi_agent_execution_gateway_missing_credentials",
            extra={"missing_keys": missing},
        )
        return None

    from src.execution.clob_client import CLOBClient
    from src.execution.order_builder import SignedOrderBuilder
    from src.execution.quote_resolver import PolymarketQuoteResolver
    from src.execution.trade_executor import TradeExecutor
    from src.multi_agent.execution_gateway import PolymarketExecutionGateway

    host = str(os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")).strip()
    if not host:
        host = "https://clob.polymarket.com"
    chain_id = parse_int_env("POLYMARKET_CHAIN_ID", 137)
    signature_type = parse_int_env("POLYMARKET_SIGNATURE_TYPE", 2)

    try:
        order_builder = SignedOrderBuilder(
            host=host,
            chain_id=chain_id,
            private_key=str(os.getenv("POLYMARKET_PRIVATE_KEY", "")).strip(),
            api_key=str(os.getenv("POLYMARKET_API_KEY", "")).strip(),
            api_secret=str(os.getenv("POLYMARKET_API_SECRET", "")).strip(),
            api_passphrase=str(os.getenv("POLYMARKET_API_PASSPHRASE", "")).strip(),
            signature_type=signature_type,
            funder_address=str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip(),
        )
        clob_client = CLOBClient(
            host=host,
            chain_id=chain_id,
            private_key=str(os.getenv("POLYMARKET_PRIVATE_KEY", "")).strip(),
            api_key=str(os.getenv("POLYMARKET_API_KEY", "")).strip(),
            api_secret=str(os.getenv("POLYMARKET_API_SECRET", "")).strip(),
            api_passphrase=str(os.getenv("POLYMARKET_API_PASSPHRASE", "")).strip(),
            funder_address=str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip(),
            signature_type=signature_type,
            dry_run=False,
        )
    except Exception as exc:
        LOGGER.exception(
            "multi_agent_execution_gateway_init_failed",
            extra={"error": str(exc)},
        )
        return None

    trade_executor = TradeExecutor(order_builder=order_builder, clob_client=clob_client)
    quote_resolver = PolymarketQuoteResolver()
    LOGGER.info("multi_agent_execution_gateway_enabled")
    return PolymarketExecutionGateway(
        quote_resolver=quote_resolver,
        trade_executor=trade_executor,
    )


def build_open_positions_provider(config: MultiAgentConfig):
    ensemble_cfg = getattr(config, "ensemble", None)
    if not bool(getattr(ensemble_cfg, "execution_enabled", False)):
        return None

    user_address = str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip()
    if not user_address:
        LOGGER.warning("multi_agent_open_positions_provider_missing_user_address")
        return None

    from src.execution.positions_api_provider import PositionsApiProvider

    host = str(os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")).strip()
    if not host:
        host = "https://clob.polymarket.com"

    return PositionsApiProvider(user_address=user_address, clob_host=host)


async def fetch_initial_capital() -> float:
    """Fetch USDC balance from the funder wallet to use as total_capital."""
    funder_address = str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip()
    if not funder_address:
        return 0.0
    rpc_url = str(os.getenv("POLYGON_RPC_URL", "")).strip()
    try:
        from src.wallet_copy.balance_fetcher import BalanceFetcher

        kwargs = {"polygon_rpc_url": rpc_url} if rpc_url else {}
        balance = await BalanceFetcher(**kwargs).get_usdc_balance(funder_address)
        return float(balance) if balance is not None and balance > 0.0 else 0.0
    except Exception:
        LOGGER.warning("multi_agent_initial_capital_fetch_failed", exc_info=True)
        return 0.0


async def load_control_config(config_path: Path) -> MultiAgentConfig:
    config_payload = load_multi_agent_payload(config_path)
    if not config_payload.get("total_capital"):
        balance = await fetch_initial_capital()
        if balance > 0.0:
            config_payload["total_capital"] = balance
            LOGGER.info("multi_agent_total_capital_from_balance capital=%.2f", balance)
    return MultiAgentConfig.from_mapping(config_payload)


def install_signal_handlers(stop_event: asyncio.Event, logger: logging.Logger | None = None) -> None:
    loop = asyncio.get_running_loop()
    active_logger = logger or LOGGER

    def _request_shutdown(sig_name: str) -> None:
        if stop_event.is_set():
            return
        active_logger.info("multi_agent_shutdown_requested", extra={"signal": sig_name})
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown, sig.name)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_args, name=sig.name: _request_shutdown(name))
