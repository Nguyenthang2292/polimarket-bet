from __future__ import annotations

import csv
from datetime import datetime, timezone
import os
from typing import Any

import dearpygui.dearpygui as dpg

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel
from src.paper_trading.replay import MartingaleReplayEngine
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager


class PaperPanel(BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        repository: PaperRepository | None = None,
        session_manager: PaperSessionManager | None = None,
        replay_engine: MartingaleReplayEngine | None = None,
        enabled: bool = True,
    ) -> None:
        super().__init__(bus, tag="panel_paper")
        self._repository = repository
        self._session_manager = session_manager
        self._replay_engine = replay_engine
        self._session_payload: dict[str, Any] | None = None
        self._enabled = enabled
        self._cached_closed_positions: list[dict[str, Any]] = []

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("PAPER TRADING", color=(255, 159, 67))
            dpg.add_separator()
            dpg.add_text("", tag="paper_mode_notice", color=(255, 159, 67))

            with dpg.group(horizontal=True):
                dpg.add_button(label="New Session", callback=self._on_new_session, width=140, tag="paper_btn_new_session")
                dpg.add_button(label="Export CSV", callback=self._on_export_csv, width=140, tag="paper_btn_export_csv")

            dpg.add_spacer(height=8)

            dpg.add_text("Session Info", color=(255, 214, 10))
            dpg.add_text("-", tag="paper_session_info")

            dpg.add_spacer(height=8)
            dpg.add_text("Open Positions", color=(123, 237, 159))
            with dpg.table(
                tag="paper_open_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                width=-1,
            ):
                for label in ["Market", "Side", "Entry", "Stake", "Current", "Unreal PnL", "Age"]:
                    dpg.add_table_column(label=label)

            dpg.add_spacer(height=8)
            dpg.add_text("Closed Positions", color=(76, 201, 240))
            with dpg.table(
                tag="paper_closed_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                width=-1,
            ):
                for label in ["Market", "Side", "Entry", "Exit", "PnL", "Outcome", "Duration"]:
                    dpg.add_table_column(label=label)

            dpg.add_spacer(height=8)
            dpg.add_text("Martingale Strategy Replay", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_input_text(tag="paper_replay_from", default_value=datetime.now(timezone.utc).strftime("%Y-%m-01"), width=140)
                dpg.add_input_text(tag="paper_replay_to", default_value=datetime.now(timezone.utc).strftime("%Y-%m-%d"), width=140)
                dpg.add_button(label="Run Replay", callback=self._on_run_replay, width=120, tag="paper_btn_run_replay")

            with dpg.table(
                tag="paper_replay_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                width=-1,
            ):
                for label in ["Strategy", "Total PnL", "Max DD", "Win Rate", "Max Consec Loss"]:
                    dpg.add_table_column(label=label)

        self._bus.subscribe("PAPER_DATA_UPDATED", self._on_paper_data_updated)
        self._bus.subscribe("PAPER_RESOLVED", self._on_paper_resolved)
        self._apply_mode_state()
        self._refresh_from_repository()

    def show(self) -> None:
        super().show()
        self._apply_mode_state()
        self._refresh_from_repository()

    @staticmethod
    def _is_mode_enabled() -> bool:
        return bool(settings.paper_mode)

    def _apply_mode_state(self) -> None:
        enabled = self._is_mode_enabled()
        notice = "" if enabled else "Paper mode is disabled. Enable 'Paper Mode' in Control tab to use this panel."
        if dpg.does_item_exist("paper_mode_notice"):
            dpg.set_value("paper_mode_notice", notice)

        for tag in ["paper_btn_new_session", "paper_btn_export_csv", "paper_btn_run_replay", "paper_replay_from", "paper_replay_to"]:
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=enabled)

    def _on_paper_data_updated(self, payload: dict[str, Any] | None) -> None:
        payload = payload or {}
        session = payload.get("session")
        open_positions = payload.get("open_positions", [])
        self._session_payload = session
        self._render_session_info(session)
        self._render_open_positions(open_positions)
        self._render_closed_positions()

    def _on_paper_resolved(self, payload: dict[str, Any] | None) -> None:
        if payload:
            self._bus.publish(
                "LOG_LINE",
                {
                    "level": "info",
                    "message": (
                        f"paper resolved: market={payload.get('market_id')} "
                        f"outcome={payload.get('outcome')} pnl={payload.get('pnl_realized')}"
                    ),
                },
            )
            session_id = payload.get("session_id")
            if isinstance(session_id, str):
                self._reload_closed_positions(session_id)
        self._refresh_from_repository()

    def _refresh_from_repository(self) -> None:
        if not self._is_mode_enabled() or self._repository is None:
            self._render_session_info(None)
            self._render_open_positions([])
            self._cached_closed_positions = []
            self._render_closed_positions()
            return

        repo_is_available = True
        is_storage_available = getattr(self._repository, "is_storage_available", None)
        if callable(is_storage_available):
            repo_is_available = bool(is_storage_available())
        if not repo_is_available:
            dpg.set_value(
                "paper_session_info",
                "Paper tables are missing in DynamoDB. Run bootstrap_database() before using Paper Mode.",
            )
            self._render_open_positions([])
            self._cached_closed_positions = []
            self._render_closed_positions()
            return

        session = self._repository.get_active_session()
        if session is None:
            self._render_session_info(None)
            self._render_open_positions([])
            self._cached_closed_positions = []
            self._render_closed_positions()
            return
        self._session_payload = session.model_dump()
        open_positions = [item.model_dump() for item in self._repository.list_open_positions(session_id=session.session_id)]
        self._reload_closed_positions(session.session_id)
        self._render_session_info(self._session_payload)
        self._render_open_positions(open_positions)
        self._render_closed_positions()

    def _render_session_info(self, session: dict[str, Any] | None) -> None:
        if not self._is_mode_enabled():
            dpg.set_value("paper_session_info", "Paper mode is disabled")
            return

        if not session:
            dpg.set_value("paper_session_info", "No active paper session")
            return
        text = (
            f"Starting: {float(session.get('starting_bankroll', 0)):.2f} USDC | "
            f"Current: {float(session.get('current_bankroll', 0)):.2f} USDC | "
            f"Trades: {int(session.get('total_trades', 0))} | "
            f"Wins: {int(session.get('wins', 0))} | Losses: {int(session.get('losses', 0))} | "
            f"Win Rate: {float(session.get('win_rate', 0))*100:.1f}% | "
            f"Total PnL: {float(session.get('total_pnl', 0)):+.2f} | "
            f"Profit Factor: {float(session.get('profit_factor', 0)):.2f} | "
            f"Sharpe: {float(session.get('sharpe_ratio', 0)):.2f} | "
            f"Max DD: {float(session.get('max_drawdown', 0))*100:.2f}%"
        )
        dpg.set_value("paper_session_info", text)

    def _render_open_positions(self, positions: list[dict[str, Any]]) -> None:
        dpg.delete_item("paper_open_table", children_only=True, slot=1)
        now = datetime.now(timezone.utc)
        for position in positions:
            with dpg.table_row(parent="paper_open_table"):
                dpg.add_text(str(position.get("market_id", "-")))
                dpg.add_text(str(position.get("side", "-")))
                dpg.add_text(f"{float(position.get('entry_price', 0)):.4f}")
                dpg.add_text(f"{float(position.get('stake_usdc', 0)):.2f}")
                dpg.add_text(f"{float(position.get('current_price', 0)):.4f}")
                pnl = float(position.get("unrealized_pnl", 0))
                color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
                dpg.add_text(f"{pnl:+.2f}", color=color)
                dpg.add_text(self._compute_age(position.get("opened_at"), now))

    def _render_closed_positions(self) -> None:
        dpg.delete_item("paper_closed_table", children_only=True, slot=1)
        for position in self._cached_closed_positions[-200:]:
            with dpg.table_row(parent="paper_closed_table"):
                dpg.add_text(str(position.get("market_id", "-")))
                dpg.add_text(str(position.get("side", "-")))
                dpg.add_text(f"{float(position.get('entry_price', 0)):.4f}")
                dpg.add_text(f"{float(position.get('exit_price', 0) or 0):.4f}")
                pnl = float(position.get("pnl_realized", 0) or 0.0)
                color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
                dpg.add_text(f"{pnl:+.2f}", color=color)
                dpg.add_text(str(position.get("resolve_outcome") or "-"))
                opened_at = self._parse_datetime(position.get("opened_at"))
                resolved_at = self._parse_datetime(position.get("resolved_at"))
                dpg.add_text(self._compute_duration(opened_at, resolved_at) if opened_at else "-")

    def _on_new_session(self, *_args) -> None:
        if not self._is_mode_enabled():
            self._bus.publish("LOG_LINE", {"level": "warning", "message": "Paper mode is disabled"})
            return
        if self._session_manager is None:
            return
        if dpg.does_item_exist("paper_confirm_modal"):
            dpg.delete_item("paper_confirm_modal")
        with dpg.window(label="Confirm", modal=True, tag="paper_confirm_modal", width=420, height=140):
            dpg.add_text("Archive current session and start a new one?")
            dpg.add_spacer(height=8)
            with dpg.group(horizontal=True):
                dpg.add_button(label="Confirm", width=110, callback=self._do_create_new_session)
                dpg.add_button(label="Cancel", width=110, callback=lambda *_: dpg.delete_item("paper_confirm_modal"))

    def _do_create_new_session(self, *_args) -> None:
        if dpg.does_item_exist("paper_confirm_modal"):
            dpg.delete_item("paper_confirm_modal")
        if not self._is_mode_enabled():
            return
        if self._session_manager is None:
            return
        try:
            self._session_manager.create_new_session("Paper Session", settings.paper_starting_bankroll)
            self._cached_closed_positions = []
            self._refresh_from_repository()
            self._bus.publish("LOG_LINE", {"level": "info", "message": "New paper session created"})
        except Exception as exc:
            self._bus.publish("LOG_LINE", {"level": "error", "message": f"new session failed: {exc}"})

    def _on_export_csv(self, *_args) -> None:
        if not self._is_mode_enabled():
            self._bus.publish("LOG_LINE", {"level": "warning", "message": "Paper mode is disabled"})
            return
        if self._repository is None:
            return
        session = self._repository.get_active_session()
        if session is None:
            self._bus.publish("LOG_LINE", {"level": "warning", "message": "No active session to export"})
            return
        closed = self._repository.list_closed_positions(session_id=session.session_id)
        export_dir = os.path.join(os.getcwd(), "exports")
        os.makedirs(export_dir, exist_ok=True)
        file_name = f"paper_trading_export_{session.session_id}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
        file_path = os.path.join(export_dir, file_name)

        with open(file_path, "w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(
                [
                    "market_id",
                    "question",
                    "side",
                    "entry_price",
                    "exit_price",
                    "stake_usdc",
                    "pnl_realized",
                    "outcome",
                    "opened_at",
                    "resolved_at",
                    "duration",
                ],
            )
            for position in closed:
                writer.writerow(
                    [
                        position.market_id,
                        position.question,
                        position.side,
                        position.entry_price,
                        position.exit_price,
                        position.stake_usdc,
                        position.pnl_realized,
                        position.resolve_outcome.value if position.resolve_outcome else "",
                        position.opened_at.isoformat(),
                        position.resolved_at.isoformat() if position.resolved_at else "",
                        self._compute_duration(position.opened_at, position.resolved_at),
                    ],
                )

        self._bus.publish("LOG_LINE", {"level": "info", "message": f"Exported CSV: {file_path}"})

    def _on_run_replay(self, *_args) -> None:
        if not self._is_mode_enabled():
            self._bus.publish("LOG_LINE", {"level": "warning", "message": "Paper mode is disabled"})
            return
        if self._repository is None or self._replay_engine is None:
            return
        dpg.delete_item("paper_replay_table", children_only=True, slot=1)
        session = self._repository.get_active_session()
        if session is None:
            return
        try:
            from_dt = datetime.fromisoformat(str(dpg.get_value("paper_replay_from"))).replace(tzinfo=timezone.utc)
            to_dt = datetime.fromisoformat(str(dpg.get_value("paper_replay_to"))).replace(tzinfo=timezone.utc)
        except Exception:
            self._bus.publish("LOG_LINE", {"level": "warning", "message": "Invalid replay date format. Use YYYY-MM-DD"})
            return

        results = self._replay_engine.run_replay(
            from_dt=from_dt,
            to_dt=to_dt,
            session_id=session.session_id,
            starting_bankroll=session.starting_bankroll,
            base_stake=max(1.0, session.starting_bankroll * 0.01),
            max_steps=5,
            max_exposure_pct=10.0,
        )
        for result in results:
            with dpg.table_row(parent="paper_replay_table"):
                dpg.add_text(result.strategy)
                dpg.add_text(f"{result.total_pnl:+.2f}")
                dpg.add_text(f"{result.max_drawdown*100:.2f}%")
                dpg.add_text(f"{result.win_rate*100:.1f}%")
                dpg.add_text(str(result.max_consecutive_losses))

    @staticmethod
    def _compute_age(opened_at_raw: Any, now: datetime) -> str:
        if not opened_at_raw:
            return "-"
        try:
            dt = datetime.fromisoformat(str(opened_at_raw).replace("Z", "+00:00"))
            minutes = int((now - dt).total_seconds() // 60)
            if minutes < 60:
                return f"{minutes}m"
            hours = minutes // 60
            if hours < 24:
                return f"{hours}h"
            days, remaining_hours = divmod(hours, 24)
            return f"{days}d {remaining_hours}h"
        except Exception:
            return "-"

    @staticmethod
    def _compute_duration(start: datetime, end: datetime | None) -> str:
        if end is None:
            return "-"
        delta = end - start
        total_seconds = int(delta.total_seconds())
        hours, rem = divmod(total_seconds, 3600)
        minutes, _ = divmod(rem, 60)
        if hours < 24:
            return f"{hours}h {minutes}m"
        days, hours = divmod(hours, 24)
        return f"{days}d {hours}h"

    def _reload_closed_positions(self, session_id: str) -> None:
        if self._repository is None:
            return
        positions = self._repository.list_closed_positions(session_id=session_id)
        self._cached_closed_positions = []
        for position in positions:
            item = position.model_dump()
            if position.resolve_outcome is not None:
                item["resolve_outcome"] = position.resolve_outcome.value
            self._cached_closed_positions.append(item)

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except Exception:
            return None
