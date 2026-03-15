from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel


class PositionsPanel(BasePanel):
    def __init__(self, bus: AppEventBus) -> None:
        super().__init__(bus, tag="panel_positions")

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("POSITIONS AND PNL", color=(181, 228, 140))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            with dpg.group(horizontal=True):
                dpg.add_text("Open Positions:")
                dpg.add_text("-", tag="pos_count", color=(123, 237, 159))
                dpg.add_spacer(width=20)
                dpg.add_text("Daily PnL:")
                dpg.add_text("-", tag="pos_pnl", color=(123, 237, 159))
                dpg.add_spacer(width=20)
                dpg.add_text("Martingale Step:")
                dpg.add_text("-", tag="pos_mart_step")

            dpg.add_spacer(height=4)

            with dpg.group(horizontal=True):
                dpg.add_text("Bankroll (USDC):")
                dpg.add_input_float(tag="pos_bankroll", default_value=0.0, width=120, step=0)

            dpg.add_spacer(height=12)

            with dpg.table(
                tag="positions_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                width=-1,
            ):
                dpg.add_table_column(label="Market ID")
                dpg.add_table_column(label="Side")
                dpg.add_table_column(label="Entry")
                dpg.add_table_column(label="Size")
                dpg.add_table_column(label="PnL")
                dpg.add_table_column(label="State")
                dpg.add_table_column(label="Age")

        self._bus.subscribe("DATA_UPDATED", self._on_data_updated)
        self._bus.subscribe("AWS_STATUS", self._on_aws_status)

    def _on_data_updated(self, payload: dict[str, Any]) -> None:
        positions = payload.get("positions", [])
        session = payload.get("martingale_session")

        dpg.set_value("pos_count", str(len(positions)))

        if session:
            step = session.get("step", 0)
            max_steps = session.get("max_steps", "?")
            dpg.set_value("pos_mart_step", f"{step}/{max_steps}")
        else:
            dpg.set_value("pos_mart_step", "-")

        dpg.delete_item("positions_table", children_only=True, slot=1)
        now = datetime.now(timezone.utc)

        for position in positions:
            with dpg.table_row(parent="positions_table"):
                dpg.add_text(str(position.get("market_id", "-")))
                dpg.add_text(str(position.get("side", "-")))
                dpg.add_text(f"{float(position.get('entry_price', 0)):.4f}")
                dpg.add_text(f"{float(position.get('size', 0)):.2f}")

                pnl = float(position.get("pnl_unrealized", 0))
                pnl_color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
                dpg.add_text(f"{pnl:+.2f}", color=pnl_color)

                dpg.add_text(str(position.get("state", "-")))

                opened = position.get("opened_at")
                if opened:
                    try:
                        dt = datetime.fromisoformat(str(opened).replace("Z", "+00:00"))
                        age_minutes = int((now - dt).total_seconds() // 60)
                        dpg.add_text(f"{age_minutes}m")
                    except Exception:
                        dpg.add_text("-")
                else:
                    dpg.add_text("-")

    def _on_aws_status(self, payload: dict[str, Any]) -> None:
        metrics = payload.get("metrics", {})
        pnl = metrics.get("DailyPnL")
        if pnl is None:
            return

        color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
        dpg.set_value("pos_pnl", f"{pnl:+.2f} USDC")
        dpg.configure_item("pos_pnl", color=color)