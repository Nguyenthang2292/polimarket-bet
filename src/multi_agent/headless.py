from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from src.multi_agent import AgentOrchestrator, MultiAgentConfig
from src.multi_agent.gemini_client import GeminiAgentClient
from src.enrichment.provider_mesh.key_pool import KeyPool, parse_key_string
from src.notifications import TelegramNotifier

LOGGER = logging.getLogger(__name__)

_REQUIRED_RUNTIME_ENV_KEYS: tuple[str, ...] = (
    # GEMINI_API_KEYS is resolved separately with fallback to GEMINI_TEXT_API_KEY
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_FUNDER_ADDRESS",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
)
_REQUIRED_EXECUTION_ENV_KEYS: tuple[str, ...] = _REQUIRED_RUNTIME_ENV_KEYS


def _resolve_gemini_key_string() -> str:
    """Try GEMINI_API_KEYS first, fall back to GEMINI_TEXT_API_KEY."""
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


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


def _parse_int_env(name: str, default: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _build_execution_gateway(config: MultiAgentConfig):
    ensemble_cfg = getattr(config, "ensemble", None)
    if not bool(getattr(ensemble_cfg, "execution_enabled", False)):
        return None
    missing = [key for key in _REQUIRED_EXECUTION_ENV_KEYS if not str(os.getenv(key, "")).strip()]
    if missing:
        LOGGER.warning(
            "multi_agent_headless_execution_gateway_missing_credentials",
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
    chain_id = _parse_int_env("POLYMARKET_CHAIN_ID", 137)
    signature_type = _parse_int_env("POLYMARKET_SIGNATURE_TYPE", 2)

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
            "multi_agent_headless_execution_gateway_init_failed",
            extra={"error": str(exc)},
        )
        return None

    trade_executor = TradeExecutor(order_builder=order_builder, clob_client=clob_client)
    quote_resolver = PolymarketQuoteResolver()
    LOGGER.info("multi_agent_headless_execution_gateway_enabled")
    return PolymarketExecutionGateway(
        quote_resolver=quote_resolver,
        trade_executor=trade_executor,
    )


async def _fetch_initial_capital() -> float:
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
        LOGGER.warning("multi_agent_headless_initial_capital_fetch_failed", exc_info=True)
        return 0.0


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
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    root = _project_root()
    load_dotenv(dotenv_path=root / ".env", override=False)
    _validate_runtime_env()

    config_path = Path(os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml")))
    config_payload = _load_multi_agent_payload(config_path)
    if not config_payload.get("total_capital"):
        balance = await _fetch_initial_capital()
        if balance > 0.0:
            config_payload["total_capital"] = balance
            LOGGER.info("multi_agent_headless_total_capital_from_balance capital=%.2f", balance)
    config = MultiAgentConfig.from_mapping(config_payload)

    gemini_keys = parse_key_string(_resolve_gemini_key_string())
    if not gemini_keys:
        raise RuntimeError("No Gemini API keys found — set GEMINI_API_KEYS or GEMINI_TEXT_API_KEY")
    gemini_client = GeminiAgentClient(
        key_pool=KeyPool(gemini_keys),
        model=config.gemini.model,
        fallback_models=config.gemini.fallback_models,
    )

    notifier = _build_telegram_notifier()
    execution_gateway = _build_execution_gateway(config)
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)

    orchestrator = AgentOrchestrator(
        config=config,
        gemini_client=gemini_client,
        telegram_notifier=notifier,
        stop_event=stop_event,
        execution_gateway=execution_gateway,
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
