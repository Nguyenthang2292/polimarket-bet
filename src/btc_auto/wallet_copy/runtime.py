from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from src.btc_auto.executor import BTCExecutor, Position
from src.btc_auto.session_manager import BTCSessionManager, SessionState
from src.db.engine import ensure_tables_exist

from .decision import CopyTradeDecisionEngine, build_btca_config
from .models import WalletCopyConfig
from .monitor import WalletActivityMonitor
from .repository import WalletCopyRepository
from .scanner import DuneWalletScanner
from .scorer import WalletPerformanceScorer
from .signal_generator import CopySignalGenerator, PolymarketMarketSnapshotProvider

LOGGER = logging.getLogger(__name__)


class WalletCopyRuntime:
    def __init__(
        self,
        *,
        config: WalletCopyConfig,
        repo: WalletCopyRepository | None = None,
        scanner: DuneWalletScanner | None = None,
        scorer: WalletPerformanceScorer | None = None,
        monitor: WalletActivityMonitor | None = None,
        signal_generator: CopySignalGenerator | None = None,
        decision_engine: CopyTradeDecisionEngine | None = None,
        session_manager: BTCSessionManager | None = None,
        executor: BTCExecutor | None = None,
    ) -> None:
        self._config = config
        self._signal_queue: asyncio.Queue = asyncio.Queue()

        self._repo = repo or WalletCopyRepository(prefix=config.dynamodb_table_prefix)
        self._scorer = scorer or WalletPerformanceScorer()

        btca_config = build_btca_config(config.to_btca_like_config())
        self._session_manager = session_manager or BTCSessionManager(table_prefix=config.dynamodb_table_prefix)
        self._executor = executor or BTCExecutor(
            config=btca_config,
            table_prefix=config.dynamodb_table_prefix,
        )

        self._scanner = scanner or DuneWalletScanner(
            dune_api_key=config.dune_api_key,
            repo=self._repo,
            top_traders_query_id=config.dune_query_id_top_traders,
            wallet_trades_query_id=config.dune_query_id_wallet_trades,
        )

        self._monitor = monitor or WalletActivityMonitor(
            repo=self._repo,
            signal_queue=self._signal_queue,
            monitor_config=config.monitor,
        )

        self._signal_gen = signal_generator or CopySignalGenerator(
            repo=self._repo,
            market_client=PolymarketMarketSnapshotProvider(),
            signal_queue=self._signal_queue,
            config=config.signal,
        )

        self._decision = decision_engine or CopyTradeDecisionEngine(
            executor=self._executor,
            config=config,
        )

        self._background_tasks: list[asyncio.Task[Any]] = []
        self._stopping = False

    async def run(self) -> None:
        ensure_tables_exist(prefix=self._config.dynamodb_table_prefix)
        await self._ensure_session_started()

        seeded = await self._scanner.bootstrap(limit=self._config.scanner.top_wallet_limit)
        if seeded > 0:
            self._rescore_and_update_tracked()

        self._background_tasks = [
            asyncio.create_task(self._daily_rescan_loop(), name="wallet-copy-daily-rescan"),
            asyncio.create_task(self._monitor.run(), name="wallet-copy-monitor"),
        ]

        try:
            while not self._stopping:
                await self._reconcile_unresolved_positions()
                await self._process_entry_once()
                await asyncio.sleep(max(float(self._config.monitor.poll_interval_sec), 1.0))
        finally:
            self._monitor.stop()
            for task in self._background_tasks:
                task.cancel()
            await asyncio.gather(*self._background_tasks, return_exceptions=True)
            self._background_tasks = []

    async def stop(self) -> None:
        self._stopping = True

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
            return

        bankroll = float(self._session_manager.get_state().capital_current)
        position = await self._decision.decide_and_execute(
            event=event,
            session=state,
            bankroll=bankroll,
        )
        if position is None:
            return

        position_payload = self._position_to_dict(position)
        self._session_manager.set_active_position(position_payload)
        self._repo.record_copy_position_open(event=event, position=position)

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
            return

        self._session_manager.on_trade_result(float(pnl))
        self._repo.close_copy_position(order_id=position.order_id, pnl_usdc=float(pnl))
        self._session_manager.clear_active_position()

    async def _reconcile_unresolved_positions(self) -> None:
        unresolved_positions = self._repo.get_unresolved_positions()
        for payload in unresolved_positions:
            position = self._position_from_dict(payload)
            if position is None:
                continue
            pnl = await self._executor.get_position_result(position)
            if pnl is None:
                continue

            self._session_manager.on_trade_result(float(pnl))
            self._repo.close_copy_position(order_id=position.order_id, pnl_usdc=float(pnl))
            self._repo.remove_from_unresolved_queue(position.order_id)

    def _rescore_and_update_tracked(self) -> None:
        profiles = self._repo.list_all_wallet_profiles()
        updated = self._scorer.rank_and_select(
            profiles,
            min_score_to_track=self._config.scanner.min_score_to_track,
            track_top_n=self._config.scanner.track_top_n,
        )
        for profile in updated:
            self._repo.upsert_wallet_profile(profile)

    async def _daily_rescan_loop(self) -> None:
        while not self._stopping:
            interval_sec = max(float(self._config.scanner.rescan_interval_hours) * 3600.0, 1.0)
            await asyncio.sleep(interval_sec)
            try:
                await self._scanner.daily_rescan(limit=self._config.scanner.top_wallet_limit)
                self._rescore_and_update_tracked()
            except Exception as exc:
                LOGGER.warning("wallet_copy_daily_rescan_failed", extra={"error": str(exc)})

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
