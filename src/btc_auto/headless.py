from __future__ import annotations

import asyncio
import logging
import os
import signal
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from src.btc_auto import BTCAutoConfig
from src.btc_auto.candidate_selector import CandidateSelector
from src.btc_auto.market_finder import BTCMarketFinder
from src.btc_auto.market_signal_layer import MarketSignalLayer
from src.btc_auto.parallax_activity_feed import ParallaxActivityFeed
from src.btc_auto.realtime_feed import RealtimeMarketFeed
from src.btc_auto.session_manager import BTCSessionManager
from src.btc_auto.signal_engine import BTCSignalEngine
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy
from src.btc_auto.strategies.pair_accumulator import PairAccumulatorStrategy
from src.btc_auto.strategies.smart_ape import SmartApeStrategy
from src.btc_auto.vision_filter import VisionOrderFilter
from src.gui.models.dynamo_reader import DynamoReader
from src.gui.panels.btc_auto_parts import btc_auto_state_mapper as state_mapper
from src.gui.panels.btc_auto_parts.btc_auto_constants import RUNTIME_EVENT
from src.gui.panels.btc_auto_parts.btc_auto_runtime_mixin import BTCAutoRuntimeMixin
from src.multi_agent.bootstrap import load_env
from src.observability.logging_setup import configure_logging

if TYPE_CHECKING:
    from src.btc_auto.executor import Position

LOGGER = logging.getLogger(__name__)


class _NoopAutoMLOrchestrator:
    def heartbeat(self, _now: Any) -> None:
        return None

    def is_entry_locked(self) -> bool:
        return False

    def on_session_started(self) -> None:
        return None

    def on_session_stopped(self) -> None:
        return None

    def on_auto_settings_changed(self) -> None:
        return None


class _HeadlessEventBus:
    def __init__(self) -> None:
        self._runtime: _HeadlessBTCAutoRuntime | None = None

    def bind_runtime(self, runtime: "_HeadlessBTCAutoRuntime") -> None:
        self._runtime = runtime

    def publish(self, event_name: Any, payload: Any) -> None:
        if self._runtime is None:
            return
        if str(event_name) == RUNTIME_EVENT:
            self._runtime._on_runtime_event(payload)


class _HeadlessBTCAutoRuntime(BTCAutoRuntimeMixin):
    def __init__(self, control_config_path: Path) -> None:
        self._control_config_path = control_config_path
        self._config = self._load_config()
        self._latest_signal: dict[str, Any] = {}
        self._latest_ratio: float | None = None
        self._latest_ratio_outcome: str | None = None
        self._selected_symbol = str(self._config.signal.symbol)
        self._last_scanned_symbols: list[str] = []
        self._candidate_count = 0
        self._ml_live_trade_count = 0
        self._entry_locked_by_auto_ml = False
        self._worker_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

        self._bus = _HeadlessEventBus()
        self._bus.bind_runtime(self)
        self._auto_ml_orchestrator = _NoopAutoMLOrchestrator()

        self._session_manager = BTCSessionManager(table_prefix=os.getenv("DYNAMODB_TABLE_PREFIX", "polymarket-bot"))
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = self._make_signal_engine(self._config.signal.symbol)
        self._market_finder = BTCMarketFinder(config=self._config)
        self._candidate_selector = self._build_candidate_selector()
        self._vision_filter = self._build_vision_filter(self._config)

        from src.btc_auto.executor import BTCExecutor

        self._executor = BTCExecutor(
            config=self._config,
            clob_client=self._build_clob_client(),
            order_builder=self._build_order_builder(),
            table_prefix=os.getenv("DYNAMODB_TABLE_PREFIX", "polymarket-bot"),
        )

    def _load_config(self) -> BTCAutoConfig:
        return state_mapper.load_config(self._control_config_path)

    def _build_ml_engine(self, config: BTCAutoConfig) -> Any | None:
        if not bool(config.ml.enabled):
            return None
        try:
            from src.btc_auto.ml.ml_signal_engine import MLSignalEngine
        except Exception:
            LOGGER.warning("btc_auto_headless.ml_engine_unavailable", exc_info=True)
            return None
        try:
            engine = MLSignalEngine(config.ml)
            loaded = engine.load_models()
            if not loaded:
                LOGGER.warning(
                    "btc_auto_headless.ml_models_missing",
                    extra={"error": getattr(engine, "last_error", "")},
                )
                return None
            return engine
        except Exception:
            LOGGER.warning("btc_auto_headless.ml_engine_init_failed", exc_info=True)
            return None

    def _make_signal_engine(self, symbol: str) -> BTCSignalEngine:
        return BTCSignalEngine(
            config=self._config,
            ml_signal_engine=self._ml_engine,
            symbol_override=symbol,
        )

    def _build_candidate_selector(self) -> CandidateSelector:
        realtime_feed = (
            RealtimeMarketFeed(cast(Any, self._config.realtime_feed))
            if bool(self._config.realtime_feed.enabled)
            else None
        )
        copy_trade_feed = (
            ParallaxActivityFeed(
                targets=self._config.parallax.copy_trade.targets,
                poll_ms=int(self._config.parallax.copy_trade.poll_ms),
                dedup_cache_size=int(self._config.parallax.copy_trade.dedup_cache_size),
            )
            if bool(self._config.parallax.copy_trade.enabled) and bool(self._config.parallax.copy_trade.targets)
            else None
        )
        copy_trade_strategy = (
            CopyTradeStrategy(self._config.parallax.copy_trade)
            if bool(self._config.parallax.copy_trade.enabled)
            else None
        )
        pair_accumulator = (
            PairAccumulatorStrategy(cast(Any, self._config.pair_accumulator))
            if bool(self._config.pair_accumulator.enabled)
            else None
        )
        smart_ape_strategy = (
            SmartApeStrategy(cast(Any, self._config.smart_ape))
            if bool(self._config.smart_ape.enabled)
            else None
        )

        clob_base = str(os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")).strip()
        if not clob_base:
            clob_base = "https://clob.polymarket.com"
        return CandidateSelector(
            config=self._config,
            signal_engine_factory=lambda symbol: self._make_signal_engine(symbol),
            gamma_base_url="https://gamma-api.polymarket.com",
            clob_base_url=clob_base,
            table_prefix=os.getenv("DYNAMODB_TABLE_PREFIX", "polymarket-bot"),
            market_signal_layer=MarketSignalLayer(
                self._config.market_signal_layer,
                clob_base_url=clob_base,
            ),
            realtime_feed=realtime_feed,
            copy_trade_feed=copy_trade_feed,
            copy_trade_strategy=copy_trade_strategy,
            pair_accumulator=pair_accumulator,
            smart_ape_strategy=smart_ape_strategy,
        )

    def _build_vision_filter(self, config: BTCAutoConfig) -> VisionOrderFilter:
        return VisionOrderFilter(config=config)

    def _save_config(self, config: BTCAutoConfig) -> None:
        state_mapper.save_config(self._control_config_path, config)

    def _append_log(self, message: str, *, level: str | None = None) -> None:
        level_name = str(level or "").strip().lower()
        if level_name == "error":
            LOGGER.error(message)
        elif level_name == "warning":
            LOGGER.warning(message)
        elif level_name == "debug":
            LOGGER.debug(message)
        else:
            LOGGER.info(message)

    def _sync_ui_from_state(self) -> None:
        return None

    def _render_auto_ml_status(self) -> None:
        return None

    def _refresh_start_stop_buttons(self) -> None:
        return None

    @staticmethod
    def _parse_iso(value: Any) -> Any:
        return state_mapper.parse_iso(value)

    @staticmethod
    def _position_from_state(payload: dict[str, Any]) -> Any:
        return state_mapper.position_from_state(payload)

    @staticmethod
    def _position_to_dict(position: Any, *, symbol: str | None = None) -> dict[str, Any]:
        return state_mapper.position_to_dict(position, symbol=symbol)

    @staticmethod
    def _payload_dict(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        mapping = cast(dict[object, Any], payload)
        return {str(k): v for k, v in mapping.items()}

    @staticmethod
    def _build_order_builder() -> Any | None:
        try:
            from src.execution.order_builder import SignedOrderBuilder
        except Exception:
            LOGGER.warning("btc_auto_headless.order_builder_import_failed", exc_info=True)
            return None

        private_key = str(os.getenv("POLYMARKET_PRIVATE_KEY", "")).strip()
        api_key = str(os.getenv("POLYMARKET_API_KEY", "")).strip()
        api_secret = str(os.getenv("POLYMARKET_API_SECRET", "")).strip()
        api_passphrase = str(os.getenv("POLYMARKET_API_PASSPHRASE", "")).strip()
        funder = str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip()
        if not all([private_key, api_key, api_secret, api_passphrase, funder]):
            return None

        host = str(os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")).strip()
        if not host:
            host = "https://clob.polymarket.com"
        chain_id = int(os.getenv("POLYMARKET_CHAIN_ID", "137"))
        signature_type = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "2"))

        try:
            return SignedOrderBuilder(
                host=host,
                chain_id=chain_id,
                private_key=private_key,
                api_key=api_key,
                api_secret=api_secret,
                api_passphrase=api_passphrase,
                signature_type=signature_type,
                funder_address=funder,
            )
        except Exception:
            LOGGER.warning("btc_auto_headless.order_builder_init_failed", exc_info=True)
            return None

    @staticmethod
    def _build_clob_client() -> Any | None:
        try:
            from src.execution.clob_client import CLOBClient
        except Exception:
            LOGGER.warning("btc_auto_headless.clob_client_import_failed", exc_info=True)
            return None

        private_key = str(os.getenv("POLYMARKET_PRIVATE_KEY", "")).strip()
        api_key = str(os.getenv("POLYMARKET_API_KEY", "")).strip()
        api_secret = str(os.getenv("POLYMARKET_API_SECRET", "")).strip()
        api_passphrase = str(os.getenv("POLYMARKET_API_PASSPHRASE", "")).strip()
        funder = str(os.getenv("POLYMARKET_FUNDER_ADDRESS", "")).strip()
        if not all([private_key, api_key, api_secret, api_passphrase, funder]):
            return None

        host = str(os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")).strip()
        if not host:
            host = "https://clob.polymarket.com"
        chain_id = int(os.getenv("POLYMARKET_CHAIN_ID", "137"))
        signature_type = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "2"))
        try:
            return CLOBClient(
                host=host,
                chain_id=chain_id,
                private_key=private_key,
                api_key=api_key,
                api_secret=api_secret,
                api_passphrase=api_passphrase,
                funder_address=funder,
                signature_type=signature_type,
                dry_run=False,
            )
        except Exception:
            LOGGER.warning("btc_auto_headless.clob_client_init_failed", exc_info=True)
            return None

    def _resolve_starting_capital(self) -> float:
        override = str(os.getenv("BTC_AUTO_CAPITAL_USDC", "")).strip()
        if override:
            try:
                value = float(override)
                if value > 0:
                    return value
            except ValueError:
                LOGGER.warning("btc_auto_headless.invalid_capital_override value=%s", override)

        try:
            reader = DynamoReader(
                table_prefix=os.getenv("DYNAMODB_TABLE_PREFIX", "polymarket-bot"),
                region=os.getenv("AWS_REGION", "ap-southeast-1"),
                polymarket_host=os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com"),
                polymarket_api_key=os.getenv("POLYMARKET_API_KEY", ""),
                polymarket_api_secret=os.getenv("POLYMARKET_API_SECRET", ""),
                polymarket_api_passphrase=os.getenv("POLYMARKET_API_PASSPHRASE", ""),
                polymarket_funder_address=os.getenv("POLYMARKET_FUNDER_ADDRESS", ""),
                polymarket_private_key=os.getenv("POLYMARKET_PRIVATE_KEY", ""),
                polymarket_signature_type=int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "2")),
                polygon_rpc_url=os.getenv("POLYGON_RPC_URL", ""),
            )
            payload = reader.get_account_balance_allowance() or {}
            balance = payload.get("account_balance") if isinstance(payload, dict) else None
            if balance is not None and float(balance) > 0:
                return float(balance)
        except Exception:
            LOGGER.warning("btc_auto_headless.balance_fetch_failed", exc_info=True)

        return 1.0

    def start(self) -> None:
        self._config = self._load_config()
        if not bool(self._config.enabled):
            LOGGER.warning("btc_auto_headless.disabled_in_config path=%s", self._control_config_path)
            return
        if hasattr(self._executor, "update_config") and callable(getattr(self._executor, "update_config")):
            self._executor.update_config(self._config)
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = self._make_signal_engine(self._config.signal.symbol)
        self._market_finder = BTCMarketFinder(config=self._config)
        self._candidate_selector = self._build_candidate_selector()
        self._vision_filter = self._build_vision_filter(self._config)
        self._selected_symbol = str(self._config.signal.symbol)
        self._last_scanned_symbols = []
        self._candidate_count = 0
        self._ml_live_trade_count = 0

        capital = self._resolve_starting_capital()
        self._session_manager.start_session(
            capital=capital,
            tp_pct=float(self._config.session.tp_pct),
            sl_pct=float(self._config.session.sl_pct),
            config_snapshot=self._config.as_dict(),
        )
        self._append_log(f"session started capital={capital:.2f} poll={self._config.signal.poll_interval_sec}s")
        self._auto_ml_orchestrator.on_session_started()
        self._start_worker()

    def stop(self, reason: str = "MANUAL") -> None:
        self._stop_event.set()
        self._session_manager.stop_session(reason)
        self._auto_ml_orchestrator.on_session_stopped()
        self._stop_worker()


def _install_signal_handlers(runtime: _HeadlessBTCAutoRuntime) -> None:
    def _handle(_signum: int, _frame: Any) -> None:
        runtime.stop("SIGNAL")

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)


async def main() -> None:
    root = load_env()
    control_config_path = Path(
        os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml"))
    )
    runtime = _HeadlessBTCAutoRuntime(control_config_path)
    _install_signal_handlers(runtime)
    runtime.start()
    try:
        while not runtime._stop_event.is_set():
            await asyncio.sleep(1.0)
    finally:
        runtime.stop("SHUTDOWN")


def main_sync() -> None:
    load_env()
    configure_logging()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main_sync()
