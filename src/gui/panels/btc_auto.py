# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false, reportUnknownParameterType=false, reportUnknownLambdaType=false
from __future__ import annotations

import threading
from collections import deque
from pathlib import Path
from typing import Any, cast

import dearpygui.dearpygui as dpg

from src.btc_auto import BTCAutoConfig
from src.btc_auto.candidate_selector import CandidateSelector
from src.btc_auto.parallax_activity_feed import ParallaxActivityFeed
from src.btc_auto.executor import BTCExecutor, Position
from src.btc_auto.market_finder import BTCMarketFinder
from src.btc_auto.market_signal_layer import MarketSignalLayer
from src.btc_auto.ml.auto_orchestrator import AutoMLOrchestrator, AutoMLRuntimeState
from src.btc_auto.realtime_feed import RealtimeMarketFeed
from src.btc_auto.session_manager import BTCSessionManager
from src.btc_auto.signal_engine import BTCSignalEngine
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy
from src.btc_auto.strategies.pair_accumulator import PairAccumulatorStrategy
from src.btc_auto.strategies.smart_ape import SmartApeStrategy
from src.btc_auto.vision_filter import VisionOrderFilter
from src.config import settings
from src.execution.order_builder import SignedOrderBuilder
from src.gui.event_bus import AppEventBus
from src.gui.models.control_proxy import ControlProxy
from src.gui.panels.btc_auto_parts import btc_auto_state_mapper as _mapper
from src.gui.panels.btc_auto_parts.btc_auto_constants import (
    BTCA_TP_LOG_COLORS as _BTCA_TP_LOG_COLORS,
    BTCA_TP_LOG_LIMIT as _BTCA_TP_LOG_LIMIT,
    LOG_LIMIT as _LOG_LIMIT,
    utc_now as _utc_now,
)
from src.gui.panels.btc_auto_parts.btc_auto_ml_mixin import BTCAutoMLMixin
from src.gui.panels.btc_auto_parts.btc_auto_runtime_mixin import BTCAutoRuntimeMixin
from src.gui.panels.btc_auto_parts.btc_auto_tp_mixin import BTCAutoTPMixin
from src.gui.panels.btc_auto_parts.btc_auto_ui_mixin import BTCAutoUIMixin
from src.gui.panels.base import BasePanel

_BTCBacktester: Any | None
_MLSignalEngine: Any | None
_BTCMLTrainer: Any | None

try:
    from src.btc_auto.ml.backtester import BTCBacktester as _BTCBacktester
    from src.btc_auto.ml.ml_signal_engine import MLSignalEngine as _MLSignalEngine
    from src.btc_auto.ml.trainer import BTCMLTrainer as _BTCMLTrainer
except Exception:  # pragma: no cover - optional ML stack
    _BTCBacktester = None
    _MLSignalEngine = None
    _BTCMLTrainer = None

_OPTIONAL_ML_SYMBOLS = (_BTCBacktester, _MLSignalEngine, _BTCMLTrainer)


def _dpg_int(name: str, default: int = 0) -> int:
    value = getattr(dpg, name, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


_ = _dpg_int


class BTCAutoPanel(BTCAutoUIMixin, BTCAutoRuntimeMixin, BTCAutoTPMixin, BTCAutoMLMixin, BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        *,
        control_config_path: Path | None = None,
        clob_client: Any | None = None,
        proxy: ControlProxy | None = None,
        tp_service: object | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_btc_auto")
        self._control_config_path = control_config_path or Path("control_config.yaml")
        self._config = self._load_config()
        self._logs: deque[tuple[str, tuple[int, int, int]]] = deque(maxlen=_LOG_LIMIT)
        self._latest_signal: dict[str, Any] = {}
        self._latest_ml_predict: dict[str, Any] = {}
        self._latest_ratio: float | None = None
        self._latest_ratio_outcome: str | None = None
        self._selected_symbol: str = str(self._config.signal.symbol)
        self._last_scanned_symbols: list[str] = []
        self._candidate_count: int = 0
        self._ml_live_trade_count = 0
        self._ml_busy = False
        self._entry_locked_by_auto_ml = False
        self._worker_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._subscriptions_bound = False
        self._tp_subscriptions_bound = False

        self._tp_proxy = proxy
        self._tp_service = tp_service
        self._tp_engine_state = "STOPPED"
        self._tp_engine_reason = "-"
        self._tp_positions: list[dict[str, Any]] = []
        self._tp_expanded_rows: set[str] = set()
        self._tp_logs: deque[tuple[str, tuple[int, int, int]]] = deque(maxlen=_BTCA_TP_LOG_LIMIT)
        self._tp_locked = False

        self._session_manager = BTCSessionManager(table_prefix=settings.dynamodb_table_prefix)
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = self._make_signal_engine(self._config.signal.symbol)
        self._market_finder = BTCMarketFinder(config=self._config)
        self._candidate_selector = self._build_candidate_selector()
        self._vision_filter = self._build_vision_filter(self._config)
        self._auto_ml_state = AutoMLRuntimeState(
            enabled=bool(self._config.ml.auto_pipeline.enabled),
            interval_hours=float(self._config.ml.auto_pipeline.interval_hours),
            next_run_at=None,
            last_run_started_at=None,
            last_run_finished_at=None,
            last_run_status="DISABLED" if not self._config.ml.auto_pipeline.enabled else "IDLE",
            last_error=None,
            trading_locked=False,
            busy=False,
        )
        self._auto_ml_orchestrator = AutoMLOrchestrator(
            config_provider=lambda: self._config,
            event_publisher=self._bus.publish,
            logger=self._append_log,
            is_session_running=lambda: self._session_manager.get_state().status == "RUNNING",
            is_ml_busy=lambda: bool(self._ml_busy),
            run_pipeline=self._run_auto_ml_pipeline,
        )

        order_builder = self._build_order_builder()
        self._executor = BTCExecutor(
            config=self._config,
            clob_client=clob_client,
            order_builder=order_builder,
            table_prefix=settings.dynamodb_table_prefix,
        )

    @staticmethod
    def _runtime_log_level(message: str, level: str | None) -> str:
        normalized = str(level or "").strip().lower()
        if normalized in _BTCA_TP_LOG_COLORS:
            return normalized

        lower_message = str(message or "").lower()
        if "error" in lower_message or "failed" in lower_message or "traceback" in lower_message:
            return "error"
        if any(token in lower_message for token in ("skip", "blocked", "unavailable", "disabled", "deferred")):
            return "warning"
        if "debug" in lower_message:
            return "debug"
        return "info"

    def _append_log(self, message: str, *, level: str | None = None) -> None:
        text = f"{_utc_now().strftime('%H:%M:%S')} {message}"
        resolved_level = self._runtime_log_level(text, level)
        color = _BTCA_TP_LOG_COLORS.get(resolved_level, _BTCA_TP_LOG_COLORS["info"])
        self._logs.append((text, color))

    @staticmethod
    def _build_order_builder() -> SignedOrderBuilder | None:
        try:
            pk = settings.polymarket_private_key
            if not pk:
                return None
            return SignedOrderBuilder(
                host=settings.polymarket_host,
                chain_id=settings.polymarket_chain_id,
                private_key=pk,
                api_key=settings.polymarket_api_key,
                api_secret=settings.polymarket_api_secret,
                api_passphrase=settings.polymarket_api_passphrase,
                signature_type=settings.polymarket_signature_type,
                funder_address=settings.polymarket_funder_address,
            )
        except Exception:
            return None

    def _load_config(self) -> BTCAutoConfig:
        return _mapper.load_config(self._control_config_path)

    def _save_config(self, config: BTCAutoConfig) -> None:
        _mapper.save_config(self._control_config_path, config)

    def _collect_config_from_ui(self) -> BTCAutoConfig:
        return _mapper.collect_config_from_ui(dpg, self._config)

    def _read_weight_values(self) -> dict[str, float]:
        return _mapper.read_weight_values(dpg)

    @staticmethod
    def _position_to_dict(position: Position, *, symbol: str | None = None) -> dict[str, Any]:
        return _mapper.position_to_dict(position, symbol=symbol)

    @staticmethod
    def _position_from_state(payload: dict[str, Any]) -> Position:
        return _mapper.position_from_state(payload)

    @staticmethod
    def _parse_iso(value: Any):
        return _mapper.parse_iso(value)

    @staticmethod
    def _short_breakdown(breakdown: dict[str, Any]) -> str:
        return _mapper.short_breakdown(breakdown)

    @staticmethod
    def _profit_loss_color(value: float) -> tuple[int, int, int]:
        return _mapper.profit_loss_color(value)

    @staticmethod
    def _direction_color(value: Any) -> tuple[int, int, int]:
        return _mapper.direction_color(value)

    def _make_signal_engine(self, symbol: str | None = None) -> BTCSignalEngine:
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
        return CandidateSelector(
            config=self._config,
            signal_engine_factory=lambda symbol: self._make_signal_engine(symbol),
            gamma_base_url="https://gamma-api.polymarket.com",
            clob_base_url=settings.polymarket_host,
            table_prefix=settings.dynamodb_table_prefix,
            market_signal_layer=MarketSignalLayer(
                self._config.market_signal_layer,
                clob_base_url=settings.polymarket_host,
            ),
            realtime_feed=realtime_feed,
            copy_trade_feed=copy_trade_feed,
            copy_trade_strategy=copy_trade_strategy,
            pair_accumulator=pair_accumulator,
            smart_ape_strategy=smart_ape_strategy,
        )

    def _build_vision_filter(self, config: BTCAutoConfig) -> VisionOrderFilter:
        return VisionOrderFilter(config=config)
