from __future__ import annotations

import asyncio
import os
import logging
from copy import deepcopy
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from queue import Empty, Queue
from typing import Any, Awaitable, Callable, Protocol

from src.btc_auto.executor import BTCExecutor, Position
from src.btc_auto.session_manager import BTCSessionManager, SessionState
from src.config import settings
from src.db.engine import ensure_tables_exist

from .balance_fetcher import BalanceFetcher
from .control_repository import ControlStateRepository, WcopyControlState
from .decision import CopyTradeDecisionEngine, build_btca_config
from .models import WalletCopyConfig, WalletCopyMode, apply_aggressive_preset
from .monitor import WalletActivityMonitor
from .repository import WalletCopyRepository
from .query_models import TableQuery
from .scanner import DuneWalletScanner
from .scorer import WalletPerformanceScorer
from .signal_generator import CopySignalGenerator, PolymarketMarketSnapshotProvider
from src.notifications import TelegramNotifier
from src.notifications.telegram_command_listener import TelegramCommandListener

LOGGER = logging.getLogger(__name__)


_EVENT_WALLETS_UPDATE = "WALLET_COPY_WALLETS_UPDATE"
_EVENT_POSITIONS_UPDATE = "WALLET_COPY_POSITIONS_UPDATE"
_EVENT_LOG_LINE = "LOG_LINE"



class _EventBusLike(Protocol):
    def publish(self, event_type: str, payload: Any = None) -> None:
        ...


class _MonitorEventBusLike(Protocol):
    async def publish(self, event: Any) -> None:
        ...


class WalletCopyRuntime:
    def __init__(
        self,
        *,
        config: WalletCopyConfig,
        repo: WalletCopyRepository | None = None,
        control_repo: ControlStateRepository | None = None,
        scanner: DuneWalletScanner | None = None,
        scorer: WalletPerformanceScorer | None = None,
        monitor: WalletActivityMonitor | None = None,
        monitor_event_bus: _MonitorEventBusLike | None = None,
        signal_generator: CopySignalGenerator | None = None,
        decision_engine: CopyTradeDecisionEngine | None = None,
        session_manager: BTCSessionManager | None = None,
        executor: BTCExecutor | None = None,
        event_bus: _EventBusLike | None = None,
        event_publisher: Callable[[str, Any], None] | None = None,
        telegram_notifier: TelegramNotifier | None = None,
        telegram_bot_token: str | None = None,
        telegram_authorized_chat_id: int | None = None,
        telegram_summary_interval_sec: float = 3600.0,
        multi_agent_status_provider: Callable[[], dict[str, Any] | None] | None = None,
        listener_confirm_window_sec: int = 30,
        listener_restart_delay_sec: float = 5.0,
        external_router: bool = False,
    ) -> None:
        self._base_config = deepcopy(config)
        self._config = self._build_mode_config(self._base_config, self._base_config.mode)
        self._signal_queue: asyncio.Queue = asyncio.Queue()
        self._runtime_started_at = datetime.now(timezone.utc)

        self._repo = repo or WalletCopyRepository(prefix=self._config.dynamodb_table_prefix)
        self._control_repo = control_repo
        self._scorer = scorer or WalletPerformanceScorer()

        btca_config = build_btca_config(self._config.to_btca_like_config())
        self._session_manager = session_manager or BTCSessionManager(
            table_prefix=self._config.dynamodb_table_prefix
        )
        self._executor = executor or BTCExecutor(
            config=btca_config,
            table_prefix=self._config.dynamodb_table_prefix,
        )

        self._scanner = scanner or DuneWalletScanner(
            dune_api_key=self._config.dune_api_key,
            repo=self._repo,
            top_traders_query_id=self._config.dune_query_id_top_traders,
            wallet_trades_query_id=self._config.dune_query_id_wallet_trades,
        )

        self._monitor = monitor or WalletActivityMonitor(
            repo=self._repo,
            signal_queue=self._signal_queue,
            monitor_config=self._config.monitor,
            event_bus=monitor_event_bus,
        )

        self._signal_gen = signal_generator or CopySignalGenerator(
            repo=self._repo,
            market_client=PolymarketMarketSnapshotProvider(),
            signal_queue=self._signal_queue,
            config=self._config.signal,
        )

        self._our_funder_address: str = str(
            getattr(settings, "polymarket_funder_address", "") or ""
        ).strip()
        self._balance_fetcher = BalanceFetcher(polygon_rpc_url=self._config.polygon_rpc_url)

        self._decision = decision_engine or CopyTradeDecisionEngine(
            executor=self._executor,
            config=self._config,
            balance_fetcher=self._balance_fetcher,
            our_funder_address=self._our_funder_address,
        )

        # Resolve event publishing dependency via explicit constructor injection.
        # Prefer event_bus.publish when a bus is provided, otherwise fall back to
        # a direct callable publisher for testability/backward compatibility.
        self._event_publisher: Callable[[str, Any], None] | None = (
            event_bus.publish if event_bus is not None else event_publisher
        )

        self._background_tasks: list[asyncio.Task[Any]] = []
        self._listener_supervisor_task: asyncio.Task[Any] | None = None
        self._stopping = False
        self._stop_event = asyncio.Event()
        self._paused = False
        self._command_lock = asyncio.Lock()
        self._tp_close_events: Queue[dict[str, Any]] = Queue()
        self._settled_order_ids: set[str] = set()
        self._telegram_notifier = telegram_notifier
        self._telegram_bot_token = str(telegram_bot_token or "").strip()
        self._telegram_authorized_chat_id = self._resolve_authorized_chat_id(
            explicit_chat_id=telegram_authorized_chat_id,
            notifier=telegram_notifier,
        )
        self._listener_confirm_window_sec = max(int(listener_confirm_window_sec), 1)
        self._listener_restart_delay_sec = max(float(listener_restart_delay_sec), 1.0)
        self._telegram_summary_interval_sec = max(float(telegram_summary_interval_sec), 0.01)
        self._summary_window_seconds = 3600.0
        self._telegram_signal_events: deque[datetime] = deque()
        self._telegram_trade_events: deque[datetime] = deque()
        self._telegram_trade_pnl_events: deque[tuple[datetime, float]] = deque()
        self._telegram_error_events: deque[datetime] = deque()
        self._multi_agent_status_provider = multi_agent_status_provider
        self._external_router = bool(external_router)
        self._command_listener: TelegramCommandListener | None = (
            None if self._external_router else self._build_command_listener()
        )

        self._metrics_signal_reject_total: dict[str, int] = defaultdict(int)
        self._metrics_tracked_count = 0
        self._metrics_open_positions = 0
        self._metrics_unresolved_count = 0
        self._metrics_daily_pnl_usdc = 0.0

    @staticmethod
    def _build_mode_config(base_config: WalletCopyConfig, mode: WalletCopyMode) -> WalletCopyConfig:
        snapshot = deepcopy(base_config)
        if str(mode).strip().lower() == "aggressive":
            return apply_aggressive_preset(snapshot)
        snapshot.mode = "balanced"
        return snapshot

    @staticmethod
    def _resolve_authorized_chat_id(
        *,
        explicit_chat_id: int | None,
        notifier: TelegramNotifier | None,
    ) -> int | None:
        if explicit_chat_id is not None:
            try:
                return int(explicit_chat_id)
            except (TypeError, ValueError):
                return None
        if notifier is None:
            return None
        raw_chat_id = getattr(notifier, "_chat_id", "")
        try:
            return int(str(raw_chat_id).strip())
        except (TypeError, ValueError):
            return None

    def _build_command_listener(self) -> TelegramCommandListener | None:
        notifier = self._telegram_notifier
        if notifier is None:
            return None
        if not bool(getattr(notifier, "enabled", False)):
            return None
        if not self._telegram_bot_token:
            return None
        if self._telegram_authorized_chat_id is None:
            return None
        return TelegramCommandListener(
            bot_token=self._telegram_bot_token,
            authorized_chat_id=int(self._telegram_authorized_chat_id),
            notifier=notifier,
            command_handlers={
                "pause": self._handle_command_pause,
                "resume": self._handle_command_resume,
                "mode": self._handle_command_mode,
                "status": self._handle_command_status,
                "kill": self._handle_command_kill,
                "restart": self._handle_command_restart,
                "help": self._handle_command_help,
            },
            long_poll_timeout_sec=30,
            confirm_window_sec=self._listener_confirm_window_sec,
        )

    def get_telegram_handlers(self) -> dict[str, Callable]:
        """Expose command handlers for use with an external TelegramCommandRouter."""
        return {
            "pause": self._handle_command_pause,
            "resume": self._handle_command_resume,
            "mode": self._handle_command_mode,
            "status": self._handle_command_status,
            "kill": self._handle_command_kill,
            "restart": self._handle_command_restart,
            "help": self._handle_command_help,
        }

    def _get_control_repo(self) -> ControlStateRepository:
        repo = self._control_repo
        if repo is None:
            repo = ControlStateRepository(prefix=self._config.dynamodb_table_prefix)
            self._control_repo = repo
        return repo

    def query_wallets_page(self, query_payload: dict[str, Any] | None = None) -> dict[str, Any]:
        query = TableQuery.from_mapping(query_payload or {})
        snapshot = self._repo.query_wallets_page(query)
        payload = snapshot.to_mapping()
        payload["wallets"] = list(payload.get("items") or [])
        return payload

    def query_positions_page(self, query_payload: dict[str, Any] | None = None) -> dict[str, Any]:
        query = TableQuery.from_mapping(query_payload or {})
        snapshot = self._repo.query_positions_page(query)
        payload = snapshot.to_mapping()
        payload["positions"] = list(payload.get("items") or [])
        return payload

    async def run(self) -> None:
        ensure_tables_exist(prefix=self._config.dynamodb_table_prefix)
        self._stop_event.clear()
        self._stopping = False
        self._load_control_state_on_startup()
        await self._ensure_session_started()
        self._runtime_started_at = datetime.now(timezone.utc)

        self._background_tasks = []
        if self._telegram_notifier is not None:
            self._background_tasks.append(
                asyncio.create_task(self._telegram_summary_loop(), name="wallet-copy-telegram-summary")
            )
        if self._command_listener is not None:
            self._listener_supervisor_task = asyncio.create_task(
                self._command_listener_supervisor_loop(),
                name="wallet-copy-command-listener",
            )
            self._background_tasks.append(self._listener_supervisor_task)
            LOGGER.info("wallet_copy_command_listener_started")

        LOGGER.info("wallet_copy_startup_sync_start")
        startup_summary = await self._hydrate_wallet_profiles_on_startup()
        LOGGER.info("wallet_copy_startup_sync_complete", extra=startup_summary)

        self._background_tasks.extend(
            [
                asyncio.create_task(self._daily_rescan_loop(), name="wallet-copy-daily-rescan"),
                asyncio.create_task(self._monitor.run(), name="wallet-copy-monitor"),
            ]
        )

        try:
            while not self._stopping and not self._stop_event.is_set():
                self._drain_tp_close_results()
                await self._reconcile_unresolved_positions()
                await self._process_entry_once()
                self._metrics_open_positions = 1 if self._has_active_position() else 0
                await asyncio.sleep(max(float(self._config.monitor.poll_interval_sec), 1.0))
        except Exception as exc:
            self._publish_runtime_log(f"wallet copy runtime error: {exc}", level="error")
            raise
        finally:
            self._stop_event.set()
            self._monitor.stop()
            for task in self._background_tasks:
                task.cancel()
            await asyncio.gather(*self._background_tasks, return_exceptions=True)
            self._background_tasks = []
            self._listener_supervisor_task = None
            self._shutdown_telegram_notifier()

    async def stop(self) -> None:
        self._stopping = True
        self._stop_event.set()

    async def _command_listener_supervisor_loop(self) -> None:
        listener = self._command_listener
        if listener is None:
            return
        while not self._stop_event.is_set():
            try:
                await listener.run(self._stop_event)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOGGER.warning(
                    "wallet_copy_command_listener_crashed",
                    extra={"error": str(exc)},
                    exc_info=True,
                )
                notifier = self._telegram_notifier
                if notifier is not None:
                    try:
                        notifier.send_async("⚠️ Listener crashed, restarting.", level="warning")
                    except Exception:
                        LOGGER.warning("wallet_copy_listener_restart_notice_failed", exc_info=True)
                await asyncio.sleep(self._listener_restart_delay_sec)

    def _load_control_state_on_startup(self) -> None:
        try:
            control_repo = self._get_control_repo()
            getter = getattr(control_repo, "get_or_none", None)
            state = getter() if callable(getter) else control_repo.get()
        except Exception as exc:
            LOGGER.warning(
                "wallet_copy_control_state_load_failed",
                extra={"error": str(exc)},
            )
            self._paused = False
            return

        if state is None:
            self._paused = False
            LOGGER.info(
                "wallet_copy_control_state_loaded",
                extra={"mode": self._config.mode, "paused": self._paused, "source": "config_default"},
            )
            return

        self._apply_mode_in_memory(state.mode)
        self._paused = bool(state.paused)
        LOGGER.info(
            "wallet_copy_control_state_loaded",
            extra={"mode": state.mode, "paused": state.paused, "updated_at": state.updated_at.isoformat()},
        )

    def _apply_mode_in_memory(self, mode: WalletCopyMode) -> None:
        target_mode = "aggressive" if str(mode).strip().lower() == "aggressive" else "balanced"
        self._config = self._build_mode_config(self._base_config, target_mode)

        if hasattr(self._decision, "_config"):
            setattr(self._decision, "_config", self._config)
        if hasattr(self._signal_gen, "_config"):
            setattr(self._signal_gen, "_config", self._config.signal)
        if hasattr(self._monitor, "_min_position_size_usdc"):
            setattr(self._monitor, "_min_position_size_usdc", float(self._config.monitor.min_source_position_usdc))
        if hasattr(self._monitor, "_poll_interval_sec"):
            setattr(self._monitor, "_poll_interval_sec", max(int(self._config.monitor.poll_interval_sec), 1))

        updater = getattr(self._executor, "update_config", None)
        if callable(updater):
            try:
                updater(build_btca_config(self._config.to_btca_like_config()))
            except Exception:
                LOGGER.warning("wallet_copy_executor_config_update_failed", exc_info=True)

    def _persist_control_state(self, *, mode: WalletCopyMode | None = None, paused: bool | None = None) -> None:
        target_mode = mode or self._config.mode
        target_paused = self._paused if paused is None else bool(paused)
        self._get_control_repo().set(
            WcopyControlState(
                mode=target_mode,
                paused=target_paused,
                updated_at=datetime.now(timezone.utc),
            )
        )

    async def _handle_command_pause(self, _args: list[str]) -> str:
        async with self._command_lock:
            previous = self._paused
            self._paused = True
            try:
                self._persist_control_state(paused=True)
            except Exception as exc:
                self._paused = previous
                return f"❌ State persist failed: {exc}"
            return "✅ Paused. Sẽ không mở lệnh mới."

    async def _handle_command_resume(self, _args: list[str]) -> str:
        async with self._command_lock:
            previous = self._paused
            self._paused = False
            try:
                self._persist_control_state(paused=False)
            except Exception as exc:
                self._paused = previous
                return f"❌ State persist failed: {exc}"
            return "✅ Resumed. Đang scan signals."

    async def _handle_command_mode(self, args: list[str]) -> str:
        if len(args) != 1:
            return "❌ Mode phải là `balanced` hoặc `aggressive`."
        raw_mode = str(args[0]).strip().lower()
        if raw_mode not in {"balanced", "aggressive"}:
            return "❌ Mode phải là `balanced` hoặc `aggressive`."
        target_mode: WalletCopyMode = "aggressive" if raw_mode == "aggressive" else "balanced"

        async with self._command_lock:
            previous_mode = self._config.mode
            self._apply_mode_in_memory(target_mode)
            try:
                self._persist_control_state(mode=target_mode)
            except Exception as exc:
                self._apply_mode_in_memory(previous_mode)
                return f"❌ State persist failed: {exc}"

            LOGGER.info("wallet_copy_mode_changed", extra={"mode": target_mode})
            return f"✅ Mode → {target_mode}. Preset gates đã áp dụng."

    async def _handle_command_status(self, _args: list[str]) -> str:
        now = datetime.now(timezone.utc)
        balance = await self._fetch_our_balance()
        balance_str = f"${balance:,.2f} USDC" if balance is not None else "N/A"
        lines = [
            f"Mode: {self._config.mode}",
            f"Paused: {self._paused}",
            f"Balance: {balance_str}",
            f"Tracked wallets: {self._count_tracked_wallets()}",
            f"Open positions: {1 if self._has_active_position() else 0}",
            f"Unresolved queue: {self._metrics_unresolved_count}",
            f"Daily PnL: ${float(self._metrics_daily_pnl_usdc):+.2f}",
            f"Uptime: {self._format_uptime(now)}",
        ]
        return "\n".join(lines)

    async def _handle_command_help(self, _args: list[str]) -> str:
        return "\n".join(
            [
                "Commands:",
                "/pause",
                "/resume",
                "/mode balanced|aggressive",
                "/status",
                "/kill",
                "/restart",
                "/help",
            ]
        )

    async def _handle_command_kill(self, _args: list[str]) -> str:
        async with self._command_lock:
            success_count, fail_count = await self._kill_open_positions()

            previous = self._paused
            self._paused = True
            try:
                self._persist_control_state(paused=True)
            except Exception as exc:
                self._paused = previous
                return f"❌ State persist failed: {exc}"

            if success_count == 0 and fail_count == 0:
                return "ℹ️ Không có open position để kill. Đã pause."
            return f"🚨 Killed {success_count} positions. Failed: {fail_count}. Paused."

    async def _handle_command_restart(self, _args: list[str]) -> str | None:
        notifier = self._telegram_notifier
        if notifier is not None:
            try:
                notifier.send("🔄 Restarting…", level="warning")
            except Exception:
                LOGGER.warning("wallet_copy_restart_sync_notice_failed", exc_info=True)
        asyncio.create_task(self._restart_process(), name="wallet-copy-restart")
        return None

    async def _restart_process(self) -> None:
        await asyncio.sleep(0.5)
        self._stopping = True
        self._stop_event.set()
        self._shutdown_telegram_notifier()
        os._exit(0)

    async def _kill_open_positions(self) -> tuple[int, int]:
        try:
            from src.execution.clob_client import CLOBClient
            from src.execution.market_close_executor import MarketCloseExecutor
            from src.execution.order_builder import SignedOrderBuilder
            from src.execution.positions_api_provider import PositionsApiProvider
        except Exception as exc:
            LOGGER.warning("wallet_copy_kill_dependency_import_failed", extra={"error": str(exc)})
            return (0, 1)

        provider = PositionsApiProvider(
            user_address=self._our_funder_address,
            clob_host=settings.polymarket_host,
            quote_stale_seconds=10.0,
        )
        positions = await asyncio.to_thread(provider.sync_positions)
        if not positions:
            self._clear_active_position_after_kill()
            return (0, 0)

        clob_client = CLOBClient(
            host=settings.polymarket_host,
            chain_id=settings.polymarket_chain_id,
            private_key=settings.polymarket_private_key,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            funder_address=settings.polymarket_funder_address,
            signature_type=settings.polymarket_signature_type,
            dry_run=bool(self._config.dry_run),
        )
        order_builder = SignedOrderBuilder(
            host=settings.polymarket_host,
            chain_id=settings.polymarket_chain_id,
            private_key=settings.polymarket_private_key,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            signature_type=settings.polymarket_signature_type,
            funder_address=settings.polymarket_funder_address,
        )
        close_executor = MarketCloseExecutor(
            clob_client=clob_client,
            order_builder=order_builder,
            event_bus=None,
            slippage_pct=float(settings.tp_pos_slippage_pct),
            max_retries=int(settings.tp_pos_retry_max),
            retry_backoff_sec=float(settings.tp_pos_retry_backoff_sec),
        )

        success_count = 0
        fail_count = 0
        epoch = int(datetime.now(timezone.utc).timestamp())
        for index, position in enumerate(positions, start=1):
            try:
                result = await close_executor.close_position(
                    position,
                    idempotency_key=f"wcopy-kill:{position.token_id}:{epoch}:{index}",
                )
            except Exception as exc:
                LOGGER.warning(
                    "wallet_copy_kill_close_failed",
                    extra={"token_id": position.token_id, "error": str(exc)},
                )
                fail_count += 1
                continue

            if result.success:
                success_count += 1
            else:
                fail_count += 1
                LOGGER.warning(
                    "wallet_copy_kill_close_not_success",
                    extra={"token_id": position.token_id, "error": result.error or "unknown"},
                )

        self._clear_active_position_after_kill()
        return success_count, fail_count

    def _clear_active_position_after_kill(self) -> None:
        state = self._session_manager.get_state()
        active_payload = state.active_position
        if isinstance(active_payload, dict):
            order_id = str(active_payload.get("order_id") or "").strip()
            if order_id:
                try:
                    self._repo.close_copy_position(order_id=order_id, pnl_usdc=0.0)
                except Exception:
                    LOGGER.warning("wallet_copy_kill_close_repo_update_failed", exc_info=True)
                self._settled_order_ids.add(order_id)
            self._session_manager.clear_active_position()
        self._metrics_open_positions = 1 if self._has_active_position() else 0
        self._publish_positions_snapshot()

    def enqueue_tp_close_result(self, payload: dict[str, Any]) -> None:
        """Nhánh C integration point — external push model.

        Called by _WalletCopyRuntimeController._on_tp_close_result() whenever
        a TP_POSITION_CLOSE_RESULT event arrives on the AppEventBus.
        _drain_tp_close_results() processes these each main-loop tick.

        Note: the main PositionTakeProfitService uses the btca DynamoDB prefix
        and does not scan copy-trade positions automatically. A dedicated TP
        service for the copy-trade prefix can be wired in Phase 2.
        """
        if isinstance(payload, dict):
            self._tp_close_events.put({str(k): v for k, v in payload.items()})

    async def _ensure_session_started(self) -> None:
        state = self._session_manager.get_state()
        if state.status == "IDLE":
            self._session_manager.start_session(
                capital=float(self._config.bankroll_usdc),
                tp_pct=float(self._config.exit.take_profit_pct),
                sl_pct=float(self._config.exit.stop_loss_pct),
            )

    async def _process_entry_once(self) -> None:
        await self._ensure_session_started()
        state = self._session_manager.get_state()
        if state.status != "RUNNING":
            return

        if state.active_position is not None:
            await self._handle_active_position_exit(state)
            return

        event = await self._signal_gen.next_signal()
        if event is None:
            reject_reason = getattr(self._signal_gen, "consume_last_reject_reason", lambda: None)()
            if reject_reason:
                reason = str(reject_reason)
                self._metrics_signal_reject_total[reason] += 1
                LOGGER.info(
                    "wallet_copy_signal_rejected",
                    extra={
                        "reason": reason,
                        "count": self._metrics_signal_reject_total[reason],
                    },
                )
            return

        if self._paused:
            LOGGER.info(
                "wallet_copy_signal_dropped_paused",
                extra={
                    "wallet": event.wallet_address,
                    "market_id": event.market_id,
                    "side": event.side,
                },
            )
            return

        wallet_short = str(event.wallet_address)[:10] + "..."
        self._publish_runtime_log(
            f"signal detected: wallet={wallet_short} market={event.market_id[:14]}... side={event.side}"
            f" size=${event.size_usdc:.1f} score={event.wallet_score:.1f}",
            level="signal",
        )

        position = await self._decision.decide_and_execute(
            event=event,
            session=state,
        )
        if position is None:
            decision_skip_context: dict[str, Any] | None = None
            consume_skip_context = getattr(self._decision, "consume_last_skip_context", None)
            if callable(consume_skip_context):
                try:
                    raw_context = consume_skip_context()
                except Exception:
                    raw_context = None
                if isinstance(raw_context, dict):
                    decision_skip_context = {str(k): v for k, v in raw_context.items()}
            skip_reason = str((decision_skip_context or {}).get("reason") or "")
            skip_info = getattr(self._executor, "get_last_skip_info", lambda: None)()
            LOGGER.info(
                "wallet_copy_order_skipped",
                extra={
                    "wallet": event.wallet_address,
                    "market_id": event.market_id,
                    "reason": skip_reason or (str(skip_info) if skip_info is not None else "decision_none"),
                    "details": decision_skip_context or {},
                },
            )
            if skip_reason:
                self._publish_runtime_log(
                    f"order skipped: reason={skip_reason} wallet={wallet_short} market={event.market_id[:14]}...",
                    level="warning",
                )
            return

        position_payload = self._position_to_dict(position)
        self._session_manager.set_active_position(position_payload)
        self._repo.record_copy_position_open(event=event, position=position)
        self._metrics_open_positions = 1
        self._publish_positions_snapshot()
        LOGGER.info(
            "wallet_copy_order_opened",
            extra={
                "wallet": event.wallet_address,
                "market_id": event.market_id,
                "order_id": position.order_id,
                "stake_usdc": float(position.amount_usdc),
            },
        )
        self._publish_runtime_log(
            f"order opened: wallet={wallet_short} market={event.market_id[:14]}..."
            f" side={event.side} stake=${float(position.amount_usdc):.2f} order={position.order_id[:10]}...",
            level="trade",
        )

    async def _handle_active_position_exit(self, state: SessionState) -> None:
        payload = state.active_position
        if not isinstance(payload, dict):
            return

        position = self._position_from_dict(payload)
        if position is None:
            self._session_manager.clear_active_position()
            return

        if datetime.now(timezone.utc) < position.closes_at:
            return

        pnl = await self._executor.get_position_result(position)
        if pnl is None:
            closes_at = position.closes_at
            elapsed = (datetime.now(timezone.utc) - closes_at).total_seconds()
            if elapsed >= float(self._config.exit.unresolved_grace_sec):
                self._repo.add_to_unresolved_queue(payload)
                self._session_manager.clear_active_position()
                self._metrics_unresolved_count += 1
                LOGGER.info(
                    "wallet_copy_unresolved_deferred",
                    extra={"order_id": position.order_id, "market_id": position.market_id},
                )
            return

        self._settle_position_once(
            order_id=position.order_id,
            pnl_usdc=float(pnl),
            source="resolve_time",
        )

    async def _reconcile_unresolved_positions(self) -> None:
        unresolved_positions = self._repo.get_unresolved_positions()
        reconciled = 0
        for payload in unresolved_positions:
            position = self._position_from_dict(payload)
            if position is None:
                continue
            pnl = await self._executor.get_position_result(position)
            if pnl is None:
                continue
            if self._settle_position_once(order_id=position.order_id, pnl_usdc=float(pnl), source="unresolved"):
                reconciled += 1

        self._metrics_unresolved_count = len(self._repo.get_unresolved_positions())
        if reconciled > 0:
            LOGGER.info(
                "wallet_copy_unresolved_reconciled",
                extra={"count": reconciled, "remaining": self._metrics_unresolved_count},
            )
            self._publish_positions_snapshot()

    def _drain_tp_close_results(self) -> None:
        processed = 0
        settled = 0
        while True:
            try:
                payload = self._tp_close_events.get_nowait()
            except Empty:
                break
            processed += 1
            if self._handle_tp_close_result(payload):
                settled += 1

        if processed > 0:
            LOGGER.info(
                "wallet_copy_tp_close_events_processed",
                extra={"processed": processed, "settled": settled},
            )

    def _handle_tp_close_result(self, payload: dict[str, Any]) -> bool:
        state = self._session_manager.get_state()
        active = state.active_position
        if not isinstance(active, dict):
            return False

        event_market_id = str(payload.get("market_id") or "").strip()
        event_order_id = str(payload.get("order_id") or payload.get("position_id") or "").strip()
        active_market_id = str(active.get("market_id") or "").strip()
        active_order_id = str(active.get("order_id") or "").strip()

        matched = False
        if event_market_id and active_market_id and event_market_id == active_market_id:
            matched = True
        elif event_order_id and active_order_id and event_order_id == active_order_id:
            matched = True
        if not matched:
            return False

        event_outcome = self._normalize_outcome(payload.get("outcome"))
        active_outcome = self._normalize_outcome(active.get("outcome"))
        if event_outcome and active_outcome and event_outcome != active_outcome:
            return False

        order_id = active_order_id or event_order_id
        pnl_usdc = self._compute_tp_pnl(payload=payload, active=active)
        return self._settle_position_once(order_id=order_id, pnl_usdc=pnl_usdc, source="tp_early_close")

    def _compute_tp_pnl(self, *, payload: dict[str, Any], active: dict[str, Any]) -> float:
        direct_pnl = self._safe_float(payload.get("pnl_usdc"), None)
        if direct_pnl is not None:
            return float(direct_pnl)

        fill_price = self._safe_float(payload.get("fill_price"), None)
        fill_size = self._safe_float(payload.get("fill_size"), None)
        amount_usdc = self._safe_float(active.get("amount_usdc"), 0.0) or 0.0
        if fill_price is not None and fill_size is not None and fill_size > 0:
            return float(fill_price) * float(fill_size) - amount_usdc
        return 0.0

    def _settle_position_once(self, *, order_id: str, pnl_usdc: float, source: str) -> bool:
        normalized_order_id = str(order_id or "").strip()
        if not normalized_order_id:
            return False
        if normalized_order_id in self._settled_order_ids:
            return False

        self._settled_order_ids.add(normalized_order_id)
        stop_reason = self._session_manager.on_trade_result(float(pnl_usdc))
        self._repo.close_copy_position(order_id=normalized_order_id, pnl_usdc=float(pnl_usdc))

        remove_unresolved = getattr(self._repo, "remove_from_unresolved_queue", None)
        if callable(remove_unresolved):
            try:
                remove_unresolved(normalized_order_id)
            except Exception:
                pass

        active = self._session_manager.get_state().active_position
        if isinstance(active, dict):
            active_order_id = str(active.get("order_id") or "").strip()
            if active_order_id == normalized_order_id:
                self._session_manager.clear_active_position()

        self._metrics_daily_pnl_usdc += float(pnl_usdc)
        self._metrics_open_positions = 1 if self._has_active_position() else 0
        self._metrics_unresolved_count = len(self._repo.get_unresolved_positions())
        self._publish_positions_snapshot()

        LOGGER.info(
            "wallet_copy_order_closed",
            extra={
                "order_id": normalized_order_id,
                "pnl_usdc": float(pnl_usdc),
                "source": source,
                "daily_pnl_usdc": self._metrics_daily_pnl_usdc,
            },
        )
        self._record_trade_pnl(float(pnl_usdc))
        self._publish_runtime_log(
            f"order closed: order={normalized_order_id[:10]}... pnl=${float(pnl_usdc):+.2f} source={source}",
            level="trade",
        )
        if stop_reason:
            LOGGER.info("wallet_copy_session_stopped", extra={"reason": stop_reason})
        return True

    def _publish_event(self, event: str, payload: Any) -> None:
        if self._event_publisher is not None:
            try:
                self._event_publisher(event, payload)
            except Exception:
                pass

    def _publish_runtime_log(self, message: str, *, level: str = "info") -> None:
        normalized_level = str(level or "info").strip().lower()
        self._publish_event(
            _EVENT_LOG_LINE,
            {
                "scope": "wallet_copy",
                "source": "wallet_copy_runtime",
                "level": normalized_level,
                "message": str(message),
            },
        )
        self._record_telegram_event(level=normalized_level)
        if normalized_level not in {"signal", "trade", "error"}:
            return
        notifier = self._telegram_notifier
        if notifier is None:
            return
        try:
            notifier.send_async(str(message), level=normalized_level)
        except Exception:
            LOGGER.warning("wallet_copy_telegram_send_async_failed", exc_info=True)

    def _record_telegram_event(self, *, level: str, pnl_usdc: float | None = None) -> None:
        now = datetime.now(timezone.utc)
        normalized = str(level or "").strip().lower()
        if normalized == "signal":
            self._telegram_signal_events.append(now)
        elif normalized == "trade":
            self._telegram_trade_events.append(now)
            if pnl_usdc is not None:
                self._telegram_trade_pnl_events.append((now, float(pnl_usdc)))
        elif normalized == "error":
            self._telegram_error_events.append(now)
        self._trim_summary_windows(now)

    def _trim_summary_windows(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self._summary_window_seconds)
        while self._telegram_signal_events and self._telegram_signal_events[0] < cutoff:
            self._telegram_signal_events.popleft()
        while self._telegram_trade_events and self._telegram_trade_events[0] < cutoff:
            self._telegram_trade_events.popleft()
        while self._telegram_error_events and self._telegram_error_events[0] < cutoff:
            self._telegram_error_events.popleft()
        while self._telegram_trade_pnl_events and self._telegram_trade_pnl_events[0][0] < cutoff:
            self._telegram_trade_pnl_events.popleft()

    def _record_trade_pnl(self, pnl_usdc: float) -> None:
        now = datetime.now(timezone.utc)
        self._telegram_trade_pnl_events.append((now, float(pnl_usdc)))
        self._trim_summary_windows(now)

    async def _telegram_summary_loop(self) -> None:
        next_sleep = min(self._telegram_summary_interval_sec, 60.0)
        while not self._stopping:
            await asyncio.sleep(next_sleep)
            if self._stopping:
                break
            try:
                await self._publish_periodic_summary()
            except Exception:
                LOGGER.warning("wallet_copy_periodic_summary_failed", exc_info=True)
            next_sleep = self._telegram_summary_interval_sec

    async def _publish_periodic_summary(self) -> None:
        notifier = self._telegram_notifier
        if notifier is None:
            return
        now = datetime.now(timezone.utc)
        self._trim_summary_windows(now)

        our_balance = await self._fetch_our_balance()
        top_wallets = self._get_top_tracked_wallets(n=3, now=now)
        multi_agent_lines = self._build_multi_agent_summary_lines(now=now)

        message = TelegramNotifier.format_periodic_summary(
            tracked_wallets=self._count_tracked_wallets(),
            signals_1h=len(self._telegram_signal_events),
            trades_1h=len(self._telegram_trade_events),
            pnl_1h=sum(value for _, value in self._telegram_trade_pnl_events),
            open_positions=1 if self._has_active_position() else 0,
            errors_1h=len(self._telegram_error_events),
            uptime=self._format_uptime(now),
            generated_at=now,
            our_balance_usdc=our_balance,
            top_wallets=top_wallets,
            multi_agent_lines=multi_agent_lines,
        )
        notifier.send_async(message, level="info")

    async def _fetch_our_balance(self) -> float | None:
        if not self._our_funder_address:
            return None
        try:
            return await self._balance_fetcher.get_usdc_balance(self._our_funder_address)
        except Exception:
            LOGGER.warning("wallet_copy_summary_balance_fetch_failed", exc_info=True)
            return None

    def _get_top_tracked_wallets(self, *, n: int = 3, now: datetime) -> list[dict]:
        try:
            profiles = self._repo.list_all_wallet_profiles()
        except Exception:
            return []
        tracked = [p for p in profiles if str(getattr(p, "is_tracked", "")).upper() == "TRUE"]
        tracked.sort(key=lambda p: float(getattr(p, "score", 0.0) or 0.0), reverse=True)
        result = []
        for profile in tracked[:n]:
            last_active = getattr(profile, "last_active_at", None)
            result.append({
                "address": str(getattr(profile, "address", "")),
                "score": float(getattr(profile, "score", 0.0) or 0.0),
                "win_rate": float(getattr(profile, "win_rate", 0.0) or 0.0),
                "roi_30d": float(getattr(profile, "roi_30d", 0.0) or 0.0),
                "total_trades": int(getattr(profile, "total_trades", 0) or 0),
                "last_active_str": self._format_relative_time(last_active, now) if last_active else "unknown",
            })
        return result

    def _build_multi_agent_summary_lines(self, *, now: datetime) -> list[str] | None:
        provider = self._multi_agent_status_provider
        if provider is None:
            return None
        try:
            status = provider()
        except Exception:
            LOGGER.warning("wallet_copy_multi_agent_status_provider_failed", exc_info=True)
            return ["🤖 Multi-agent: unavailable (status provider error)"]
        if not isinstance(status, dict):
            return None

        agents = status.get("agents", {})
        capital = status.get("capital", {})
        active = status.get("active_consensuses", [])
        recent = status.get("recent_consensus", [])

        healthy = degraded = failed = unknown = 0
        total = 0
        if isinstance(agents, dict):
            for meta in agents.values():
                total += 1
                state = str((meta or {}).get("status", "UNKNOWN")).strip().upper()
                if state == "HEALTHY":
                    healthy += 1
                elif state == "DEGRADED":
                    degraded += 1
                elif state == "FAILED":
                    failed += 1
                else:
                    unknown += 1

        ensemble_cap = capital.get("ensemble", {}) if isinstance(capital, dict) else {}
        deployed = float(ensemble_cap.get("deployed", 0.0) or 0.0)
        budget = float(ensemble_cap.get("budget_limit", 0.0) or 0.0)
        active_count = len(active) if isinstance(active, list) else 0

        last_consensus = "none"
        if isinstance(recent, list) and recent:
            latest = recent[0] if isinstance(recent[0], dict) else {}
            direction = str(latest.get("direction", "")).strip().upper() or "?"
            market = str(latest.get("market_id", "")).strip() or "unknown"
            if len(market) > 18:
                market = f"{market[:9]}...{market[-6:]}"
            ts = self._coerce_datetime(latest.get("timestamp"))
            if ts is not None:
                last_consensus = f"{direction} {market} ({self._format_relative_time(ts, now)})"
            else:
                last_consensus = f"{direction} {market}"

        lines = [
            f"🤖 Multi-agent: total={total} healthy={healthy} degraded={degraded} failed={failed} unknown={unknown}",
            f"   Active consensus: {active_count} | Ensemble cap: ${deployed:.0f}/${budget:.0f}",
            f"   Last consensus: {last_consensus}",
        ]
        return lines

    @staticmethod
    def _coerce_datetime(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str):
            return None
        raw = value.strip()
        if not raw:
            return None
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None

    @staticmethod
    def _format_relative_time(dt: datetime, now: datetime) -> str:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        elapsed_sec = max((now - dt).total_seconds(), 0)
        if elapsed_sec < 60:
            return "just now"
        if elapsed_sec < 3600:
            return f"{int(elapsed_sec // 60)}m ago"
        if elapsed_sec < 86400:
            return f"{int(elapsed_sec // 3600)}h ago"
        return f"{int(elapsed_sec // 86400)}d ago"

    def _count_tracked_wallets(self) -> int:
        try:
            profiles = self._repo.list_all_wallet_profiles()
        except Exception:
            return int(self._metrics_tracked_count)
        return sum(1 for profile in profiles if str(getattr(profile, "is_tracked", "")).upper() == "TRUE")

    def _format_uptime(self, now: datetime) -> str:
        elapsed = max((now - self._runtime_started_at).total_seconds(), 0.0)
        total_minutes = int(elapsed // 60)
        hours = total_minutes // 60
        minutes = total_minutes % 60
        if hours <= 0:
            return f"{minutes}m"
        return f"{hours}h{minutes:02d}m"

    def _shutdown_telegram_notifier(self) -> None:
        notifier = self._telegram_notifier
        if notifier is None:
            return
        try:
            notifier.flush(timeout_sec=5.0)
        except Exception:
            LOGGER.warning("wallet_copy_telegram_flush_failed", exc_info=True)
        try:
            notifier.close(timeout_sec=5.0)
        except Exception:
            LOGGER.warning("wallet_copy_telegram_close_failed", exc_info=True)

    def _publish_wallets_update(self) -> None:
        try:
            payload = self.query_wallets_page({"page": 1, "page_size": 50, "sort": [], "filter": {"preset": "all", "search": ""}})
            self._publish_event(_EVENT_WALLETS_UPDATE, payload)
        except Exception:
            pass

    def _publish_positions_snapshot(self) -> None:
        try:
            payload = self.query_positions_page({"page": 1, "page_size": 50, "sort": [], "filter": {"preset": "all", "search": ""}})
            self._publish_event(_EVENT_POSITIONS_UPDATE, payload)
        except Exception:
            pass

    def _publish_positions_update(self) -> None:
        """Backward compatible alias for older tests/call sites."""
        self._publish_positions_snapshot()

    def _rescore_and_update_tracked(self) -> None:
        profiles = self._repo.list_all_wallet_profiles()
        before_tracked = {
            profile.address
            for profile in profiles
            if str(profile.is_tracked).upper() == "TRUE"
        }

        updated = self._scorer.rank_and_select(
            profiles,
            min_score_to_track=self._config.scanner.min_score_to_track,
            track_top_n=self._config.scanner.track_top_n,
        )
        for profile in updated:
            self._repo.upsert_wallet_profile(profile)

        after_tracked = {
            profile.address
            for profile in updated
            if str(profile.is_tracked).upper() == "TRUE"
        }
        self._metrics_tracked_count = len(after_tracked)
        if before_tracked != after_tracked:
            LOGGER.info(
                "wallet_copy_tracked_wallets_changed",
                extra={
                    "before": len(before_tracked),
                    "after": len(after_tracked),
                    "added": max(len(after_tracked - before_tracked), 0),
                    "removed": max(len(before_tracked - after_tracked), 0),
                },
            )
        self._publish_wallets_update()

    async def _hydrate_wallet_profiles_on_startup(self) -> dict[str, int]:
        limit = self._config.scanner.top_wallet_limit
        seeded = await self._scanner.bootstrap(limit=limit)
        rescanned = 0

        if seeded > 0:
            self._rescore_and_update_tracked()
        else:
            # DB already has data — publish immediately so UI shows something,
            # then fetch fresh data from Dune and re-publish.
            self._rescore_and_update_tracked()
            try:
                updated = await self._scanner.daily_rescan(limit=limit)
            except Exception as exc:
                LOGGER.warning("wallet_copy_startup_rescan_failed", extra={"error": str(exc)})
                self._publish_runtime_log(f"wallet copy startup rescan failed: {exc}", level="warning")
            else:
                rescanned = len(updated)
                LOGGER.info(
                    "wallet_copy_startup_rescan_success",
                    extra={"updated_wallets": rescanned},
                )
                self._rescore_and_update_tracked()

        return {"wallets_seeded": int(seeded), "wallets_rescanned": int(rescanned)}

    async def _daily_rescan_loop(self) -> None:
        while not self._stopping:
            interval_sec = max(float(self._config.scanner.rescan_interval_hours) * 3600.0, 1.0)
            await asyncio.sleep(interval_sec)
            if self._stopping:
                break
            try:
                LOGGER.info("wallet_copy_daily_rescan_start")
                updated = await self._scanner.daily_rescan(limit=self._config.scanner.top_wallet_limit)
                self._rescore_and_update_tracked()
                LOGGER.info(
                    "wallet_copy_daily_rescan_success",
                    extra={"updated_wallets": len(updated)},
                )
            except Exception as exc:
                LOGGER.warning("wallet_copy_daily_rescan_failed", extra={"error": str(exc)})
                self._publish_runtime_log(f"wallet copy daily rescan failed: {exc}", level="warning")

    def _has_active_position(self) -> bool:
        state = self._session_manager.get_state()
        return isinstance(state.active_position, dict)

    @staticmethod
    def _normalize_outcome(value: Any) -> str:
        text = str(value or "").strip().upper()
        if text in {"YES", "UP", "LONG"}:
            return "YES"
        if text in {"NO", "DOWN", "SHORT"}:
            return "NO"
        return ""

    @staticmethod
    def _safe_float(value: Any, default: float | None) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _position_to_dict(position: Position) -> dict[str, Any]:
        return {
            "market_id": position.market_id,
            "outcome": position.outcome,
            "amount_usdc": float(position.amount_usdc),
            "entry_price": float(position.entry_price),
            "closes_at": position.closes_at.isoformat(),
            "order_id": position.order_id,
            "status": position.status,
        }

    @staticmethod
    def _position_from_dict(payload: dict[str, Any]) -> Position | None:
        try:
            closes_at_raw = str(payload.get("closes_at") or "")
            closes_at = datetime.fromisoformat(closes_at_raw.replace("Z", "+00:00"))
            if closes_at.tzinfo is None:
                closes_at = closes_at.replace(tzinfo=timezone.utc)
            order_id = str(payload.get("order_id") or "")
            market_id = str(payload.get("market_id") or "")
            outcome = str(payload.get("outcome") or "YES").upper()
            if not order_id or not market_id:
                return None
            return Position(
                market_id=market_id,
                outcome=("NO" if outcome == "NO" else "YES"),
                amount_usdc=float(payload.get("amount_usdc") or 0.0),
                entry_price=float(payload.get("entry_price") or 0.0),
                closes_at=closes_at,
                order_id=order_id,
                status="PENDING",
            )
        except Exception:
            return None
