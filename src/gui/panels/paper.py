from __future__ import annotations

import csv
import os
from datetime import datetime, timezone
from typing import Any

import dearpygui.dearpygui as dpg

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel
from src.paper_trading.replay import MartingaleReplayEngine
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager


class PaperPanel(BasePanel):
    LOG_LIMIT = 20
    SIGNAL_LIMIT = 20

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
        self._engine_state: dict[str, Any] = {
            "engine_state": "RUNNING" if enabled else "STOPPED",
            "scan_state": "IDLE",
            "last_updated_at": None,
        }
        self._api_status: dict[str, dict[str, Any]] = {
            "grok": {"status": "IDLE", "message": None, "updated_at": None},
            "gemini": {"status": "IDLE", "message": None, "updated_at": None},
        }
        self._current_signal: dict[str, Any] | None = None
        self._latest_signals: list[dict[str, Any]] = []
        self._paper_logs: list[dict[str, Any]] = []

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("PAPER TRADING", color=(255, 159, 67))
            dpg.add_separator()
            dpg.add_text("", tag="paper_mode_notice", color=(255, 159, 67))

            with dpg.group(horizontal=True):
                dpg.add_button(label="New Session", callback=self._on_new_session, width=140, tag="paper_btn_new_session")
                dpg.add_button(label="Export CSV", callback=self._on_export_csv, width=140, tag="paper_btn_export_csv")

            dpg.add_spacer(height=8)

            with dpg.group(horizontal=True):
                dpg.add_text("Paper Engine:", color=(76, 201, 240))
                dpg.add_text("RUNNING" if self._enabled else "STOPPED", tag="paper_engine_status")
                dpg.add_spacer(width=12)
                dpg.add_text("Scan:", color=(76, 201, 240))
                dpg.add_text("IDLE", tag="paper_scan_state")
                dpg.add_spacer(width=12)
                dpg.add_text("Grok:", color=(76, 201, 240))
                dpg.add_text("IDLE", tag="paper_api_grok_status")
                dpg.add_spacer(width=12)
                dpg.add_text("Gemini:", color=(76, 201, 240))
                dpg.add_text("IDLE", tag="paper_api_gemini_status")

            dpg.add_spacer(height=8)
            dpg.add_text("Current Signal", color=(255, 214, 10))
            with dpg.child_window(tag="paper_signal_card", border=True, width=-1, height=180):
                with dpg.group(horizontal=True):
                    with dpg.group():
                        dpg.add_text("Market")
                        dpg.add_text("-", tag="paper_signal_market")
                        dpg.add_text("Phase")
                        dpg.add_text("-", tag="paper_signal_phase")
                        dpg.add_text("Profile")
                        dpg.add_text("-", tag="paper_signal_profile")
                    with dpg.group():
                        dpg.add_text("Action")
                        dpg.add_text("-", tag="paper_signal_action")
                        dpg.add_text("Confidence")
                        dpg.add_text("-", tag="paper_signal_confidence")
                        dpg.add_text("Agreement")
                        dpg.add_text("-", tag="paper_signal_agreement")
                        dpg.add_text("Source Q")
                        dpg.add_text("-", tag="paper_signal_source_quality")
                dpg.add_text("Summary")
                dpg.add_text("-", tag="paper_signal_summary", wrap=-1)
                dpg.add_text("Reasons")
                dpg.add_input_text(
                    tag="paper_signal_reasons",
                    default_value="-",
                    multiline=True,
                    readonly=True,
                    width=-1,
                    height=72,
                )

            dpg.add_spacer(height=8)
            dpg.add_text("Latest Signals", color=(255, 214, 10))
            with dpg.table(
                tag="paper_latest_signals_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                width=-1,
            ):
                for label in [
                    "Time",
                    "Market",
                    "Phase",
                    "Action",
                    "Confidence",
                    "Agreement",
                    "Source Q",
                    "Profile",
                    "Reason Summary",
                ]:
                    dpg.add_table_column(label=label)

            dpg.add_spacer(height=8)
            dpg.add_text("Paper Logs", color=(123, 237, 159))
            dpg.add_input_text(
                tag="paper_logs_panel",
                default_value="",
                multiline=True,
                readonly=True,
                width=-1,
                height=160,
            )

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

        self._bus.subscribe("PAPER_STATUS", self._on_paper_status)
        self._bus.subscribe("PAPER_API_STATUS", self._on_paper_api_status)
        self._bus.subscribe("PAPER_SIGNAL_EVENT", self._on_paper_signal_event)
        self._bus.subscribe("PAPER_LOG_LINE", self._on_paper_log_line)
        self._bus.subscribe("LOG_LINE", self._on_log_line)
        self._bus.subscribe("PAPER_DATA_UPDATED", self._on_paper_data_updated)
        self._bus.subscribe("PAPER_RESOLVED", self._on_paper_resolved)
        self._apply_mode_state()
        self._render_monitoring_state()
        self._refresh_from_repository()

    def show(self) -> None:
        super().show()
        self._apply_mode_state()
        self._render_monitoring_state()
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

        if not enabled:
            self._engine_state["engine_state"] = "STOPPED"
            self._engine_state["scan_state"] = "IDLE"
            for provider in ("grok", "gemini"):
                self._api_status[provider]["status"] = "IDLE"
                self._api_status[provider]["message"] = None
                self._api_status[provider]["updated_at"] = None

    def _render_monitoring_state(self) -> None:
        self._render_engine_state()
        self._render_api_statuses()
        self._render_current_signal()
        self._render_latest_signals()
        self._render_paper_logs()
    def _on_paper_status(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        engine_state = self._normalize_engine_state(data)
        scan_state = self._normalize_scan_state(data)
        if engine_state:
            self._engine_state["engine_state"] = engine_state
        if scan_state:
            self._engine_state["scan_state"] = scan_state
        self._engine_state["last_updated_at"] = self._normalize_timestamp(
            data.get("last_updated_at") or data.get("updated_at") or data.get("timestamp"),
        )
        self._render_engine_state()

    def _on_paper_api_status(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        api = str(data.get("api") or data.get("provider") or "").lower()
        if api in self._api_status:
            self._set_api_status(api, data)
        else:
            for provider in ("grok", "gemini"):
                if provider in data:
                    self._set_api_status(provider, data.get(provider))
        self._render_api_statuses()

    def _on_paper_signal_event(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        signal = self._normalize_signal_record(data)
        self._current_signal = signal
        self._latest_signals.append(signal)
        self._latest_signals = self._latest_signals[-self.SIGNAL_LIMIT :]
        self._render_current_signal()
        self._render_latest_signals()

    def _on_paper_log_line(self, payload: dict[str, Any] | None) -> None:
        self._append_paper_log(payload)

    def _on_log_line(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        if not data.get("paper_mode") and str(data.get("scope") or "").lower() != "paper":
            return
        self._append_paper_log(data)

    def _on_paper_data_updated(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        session = data.get("session")
        open_positions = data.get("open_positions", [])
        self._session_payload = session
        self._render_session_info(session)
        self._render_open_positions(open_positions)
        self._render_closed_positions()

    def _on_paper_resolved(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if data:
            self._append_paper_log(
                {
                    "level": "info",
                    "message": (
                        f"paper resolved: market={data.get('market_id')} "
                        f"outcome={data.get('outcome')} pnl={data.get('pnl_realized')}"
                    ),
                    "paper_mode": True,
                    "market_id": data.get("market_id"),
                }
            )
            session_id = data.get("session_id")
            if isinstance(session_id, str):
                self._reload_closed_positions(session_id)
        self._refresh_from_repository()

    def _append_paper_log(self, payload: dict[str, Any] | None) -> None:
        entry = self._normalize_log_record(payload)
        if entry is None:
            return
        self._paper_logs.append(entry)
        self._paper_logs = self._paper_logs[-self.LOG_LIMIT :]
        self._render_paper_logs()

    def _set_api_status(self, provider: str, payload: Any) -> None:
        entry = self._normalize_api_status(payload)
        if entry is None:
            return
        self._api_status[provider] = entry

    def _render_engine_state(self) -> None:
        engine_state = str(self._engine_state.get("engine_state") or "STOPPED").upper()
        scan_state = str(self._engine_state.get("scan_state") or "IDLE").upper()
        self._set_text_value("paper_engine_status", engine_state)
        self._set_text_color("paper_engine_status", self._status_color(engine_state))
        self._set_text_value("paper_scan_state", scan_state)
        self._set_text_color("paper_scan_state", self._status_color(scan_state))

    def _render_api_statuses(self) -> None:
        for provider in ("grok", "gemini"):
            status = str(self._api_status[provider]["status"] or "IDLE").upper()
            self._set_text_value(f"paper_api_{provider}_status", status)
            self._set_text_color(f"paper_api_{provider}_status", self._status_color(status))

    def _render_current_signal(self) -> None:
        signal = self._current_signal or {}
        self._set_text_value("paper_signal_market", signal.get("market_id", "-"))
        self._set_text_value("paper_signal_phase", signal.get("phase", "-"))
        self._set_text_value("paper_signal_profile", signal.get("profile", "-"))
        self._set_text_value("paper_signal_action", signal.get("action", "-"))
        self._set_text_color("paper_signal_action", self._action_color(signal.get("action")))
        self._set_text_value("paper_signal_confidence", self._format_ratio(signal.get("confidence_score")))
        self._set_text_value("paper_signal_agreement", self._format_ratio(signal.get("agreement_ratio")))
        self._set_text_value("paper_signal_source_quality", self._format_ratio(signal.get("source_quality")))
        self._set_text_value("paper_signal_summary", signal.get("summary") or "-")
        self._set_text_value("paper_signal_reasons", self._format_reasons(signal.get("reasons")))

    def _render_latest_signals(self) -> None:
        dpg.delete_item("paper_latest_signals_table", children_only=True, slot=1)
        for signal in self._latest_signals[-self.SIGNAL_LIMIT :]:
            with dpg.table_row(parent="paper_latest_signals_table"):
                dpg.add_text(signal.get("display_time", "-"))
                dpg.add_text(str(signal.get("market_id", "-")))
                dpg.add_text(str(signal.get("phase", "-")))
                dpg.add_text(str(signal.get("action", "-")))
                dpg.add_text(self._format_ratio(signal.get("confidence_score")))
                dpg.add_text(self._format_ratio(signal.get("agreement_ratio")))
                dpg.add_text(self._format_ratio(signal.get("source_quality")))
                dpg.add_text(str(signal.get("profile", "-")))
                dpg.add_text(str(signal.get("summary_short", "-")))

    def _render_paper_logs(self) -> None:
        lines = [self._format_log_record(entry) for entry in self._paper_logs[-self.LOG_LIMIT :]]
        self._set_text_value("paper_logs_panel", "\n".join(lines))
    def _on_new_session(self, *_args) -> None:
        if not self._is_mode_enabled():
            self._append_paper_log({"level": "warning", "message": "Paper mode is disabled", "paper_mode": True})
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
            self._append_paper_log({"level": "info", "message": "New paper session created", "paper_mode": True})
        except Exception as exc:
            self._append_paper_log({"level": "error", "message": f"new session failed: {exc}", "paper_mode": True})

    def _on_export_csv(self, *_args) -> None:
        if not self._is_mode_enabled():
            self._append_paper_log({"level": "warning", "message": "Paper mode is disabled", "paper_mode": True})
            return
        if self._repository is None:
            return
        session = self._repository.get_active_session()
        if session is None:
            self._append_paper_log({"level": "warning", "message": "No active session to export", "paper_mode": True})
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

        self._append_paper_log({"level": "info", "message": f"Exported CSV: {file_path}", "paper_mode": True})

    def _on_run_replay(self, *_args) -> None:
        if not self._is_mode_enabled():
            self._append_paper_log({"level": "warning", "message": "Paper mode is disabled", "paper_mode": True})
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
            self._append_paper_log({"level": "warning", "message": "Invalid replay date format. Use YYYY-MM-DD", "paper_mode": True})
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

    def _normalize_engine_state(self, data: dict[str, Any]) -> str:
        scope = str(data.get("scope") or "").lower()
        if data.get("paper_mode") is False:
            return "STOPPED"
        if isinstance(data.get("running"), bool):
            return "RUNNING" if data["running"] else "STOPPED"
        if isinstance(data.get("active"), bool):
            return "RUNNING" if data["active"] else "STOPPED"
        value = data.get("engine_state")
        if value is None and scope in {"", "engine"}:
            value = data.get("state") or data.get("status")
        if value is None:
            return str(self._engine_state.get("engine_state") or "STOPPED").upper()
        normalized = str(value).upper()
        return "RUNNING" if normalized in {"RUNNING", "ACTIVE", "ON", "TRUE"} else "STOPPED"

    def _normalize_scan_state(self, data: dict[str, Any]) -> str:
        scope = str(data.get("scope") or "").lower()
        value = data.get("scan_state") or data.get("phase")
        if value is None and scope in {"", "scan"}:
            value = data.get("state")
        if value is None:
            return str(self._engine_state.get("scan_state") or "IDLE").upper()
        return str(value).upper()

    def _normalize_api_status(self, payload: Any) -> dict[str, Any] | None:
        if payload is None:
            return None
        if isinstance(payload, str):
            return {"status": payload.upper(), "message": None, "updated_at": None}
        if not isinstance(payload, dict):
            return {"status": str(payload).upper(), "message": None, "updated_at": None}
        status = payload.get("status") or payload.get("state") or payload.get("api_status") or payload.get("value") or "IDLE"
        return {
            "status": str(status).upper(),
            "message": payload.get("message"),
            "updated_at": self._normalize_timestamp(payload.get("updated_at") or payload.get("timestamp")),
        }

    def _normalize_signal_record(self, payload: dict[str, Any]) -> dict[str, Any]:
        reasons = payload.get("reasons")
        if reasons is None and payload.get("reason") is not None:
            reasons = [payload.get("reason")]
        formatted_reasons = self._format_reasons(reasons, as_list=True)
        summary = str(payload.get("summary") or payload.get("message") or self._build_signal_summary(payload))
        return {
            "timestamp": self._normalize_timestamp(payload.get("timestamp") or payload.get("created_at") or payload.get("updated_at")),
            "display_time": self._format_timestamp(payload.get("timestamp") or payload.get("created_at") or payload.get("updated_at")),
            "market_id": str(payload.get("market_id") or "-"),
            "phase": str(payload.get("phase") or payload.get("scan_state") or payload.get("status") or "DECIDED").upper(),
            "action": self._normalize_action(payload.get("action")),
            "confidence_score": self._coerce_float(payload.get("confidence_score")),
            "agreement_ratio": self._coerce_float(payload.get("agreement_ratio")),
            "source_quality": self._coerce_float(payload.get("source_quality")),
            "profile": str(payload.get("profile") or payload.get("risk_profile") or "-"),
            "reasons": formatted_reasons,
            "summary": summary,
            "summary_short": self._truncate(summary, 90),
        }

    def _normalize_log_record(self, payload: Any) -> dict[str, Any] | None:
        if payload is None:
            return None
        if isinstance(payload, str):
            data = {"message": payload}
        elif isinstance(payload, dict):
            data = payload
        else:
            data = {"message": str(payload)}
        message = str(data.get("message") or data.get("summary") or data.get("event") or "").strip()
        if not message:
            return None
        level = str(data.get("level") or "info").upper()
        return {
            "timestamp": self._format_timestamp(data.get("timestamp") or data.get("created_at") or data.get("updated_at")),
            "level": level,
            "message": message,
            "scope": str(data.get("scope") or "paper"),
            "market_id": data.get("market_id"),
        }

    def _format_log_record(self, entry: dict[str, Any]) -> str:
        prefix = f"{entry['timestamp']} " if entry.get("timestamp") else ""
        market = f" [market={entry['market_id']}]" if entry.get("market_id") else ""
        return f"{prefix}[{entry['level']}] {entry['message']}{market}"

    @staticmethod
    def _build_signal_summary(payload: dict[str, Any]) -> str:
        action = str(payload.get("action") or "HOLD").upper()
        market_id = str(payload.get("market_id") or "-")
        confidence = payload.get("confidence_score")
        agreement = payload.get("agreement_ratio")
        parts = [f"{action} {market_id}"]
        if confidence is not None:
            parts.append(f"confidence={float(confidence):.1%}")
        if agreement is not None:
            parts.append(f"agreement={float(agreement):.1%}")
        return " | ".join(parts)

    @staticmethod
    def _format_reasons(reasons: Any, as_list: bool = False) -> str | list[str]:
        if reasons is None:
            return [] if as_list else "-"
        if isinstance(reasons, str):
            values = [reasons]
        elif isinstance(reasons, (list, tuple)):
            values = [str(item) for item in reasons if str(item).strip()]
        else:
            values = [str(reasons)]
        values = [value.strip() for value in values if value.strip()]
        if as_list:
            return values
        if not values:
            return "-"
        return "\n".join(f"- {item}" for item in values)

    @staticmethod
    def _normalize_action(value: Any) -> str:
        if value is None:
            return "-"
        return str(value).upper()

    @staticmethod
    def _coerce_float(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except Exception:
            return None

    def _format_ratio(self, value: Any) -> str:
        numeric = self._coerce_float(value)
        if numeric is None:
            return "-"
        return f"{numeric:.1%}"

    @staticmethod
    def _truncate(value: Any, max_len: int) -> str:
        text = str(value or "-")
        if len(text) <= max_len:
            return text
        return f"{text[: max_len - 3]}..."

    @staticmethod
    def _payload_dict(payload: dict[str, Any] | None) -> dict[str, Any]:
        if payload is None:
            return {}
        if isinstance(payload, dict):
            return payload
        return {}

    @staticmethod
    def _normalize_timestamp(value: Any) -> str | None:
        if value is None:
            return None
        dt = PaperPanel._parse_datetime(value)
        if dt is None:
            return str(value)
        return dt.isoformat()

    @staticmethod
    def _format_timestamp(value: Any) -> str:
        dt = PaperPanel._parse_datetime(value)
        if dt is None:
            return "-" if value is None else str(value)
        return dt.astimezone(timezone.utc).strftime("%H:%M:%S")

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
    @staticmethod
    def _status_color(status: str) -> tuple[int, int, int]:
        palette = {
            "RUNNING": (123, 237, 159),
            "OK": (123, 237, 159),
            "IDLE": (160, 160, 160),
            "STOPPED": (247, 37, 133),
            "ERROR": (247, 37, 133),
            "SCANNING": (255, 214, 10),
            "ENRICHING": (76, 201, 240),
            "DECIDING": (255, 159, 67),
            "EXECUTING": (123, 237, 159),
            "SKIPPED": (160, 160, 160),
        }
        return palette.get(str(status).upper(), (220, 220, 220))

    @staticmethod
    def _action_color(action: Any) -> tuple[int, int, int]:
        value = str(action or "-").upper()
        palette = {
            "ENTER": (123, 237, 159),
            "EXIT": (255, 159, 67),
            "SKIP": (160, 160, 160),
        }
        return palette.get(value, (220, 220, 220))

    @staticmethod
    def _set_text_color(tag: str, color: tuple[int, int, int]) -> None:
        if dpg.does_item_exist(tag):
            dpg.configure_item(tag, color=color)

    @staticmethod
    def _set_text_value(tag: str, value: Any) -> None:
        if dpg.does_item_exist(tag):
            dpg.set_value(tag, value)
