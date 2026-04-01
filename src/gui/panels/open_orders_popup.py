from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import webbrowser

import dearpygui.dearpygui as dpg

from src.gui.models.open_orders_fetcher import OpenOrdersFetcher

_WINDOW_TAG = "open_orders_popup_window"
_TABLE_TAG = "open_orders_popup_table"
_STATUS_TAG = "open_orders_popup_status"
_CONFIRM_TAG = "open_orders_cancel_confirm"


class OpenOrdersPopup:
    """Modal popup for listing and canceling currently open orders."""

    def __init__(self, fetcher: OpenOrdersFetcher) -> None:
        self._fetcher = fetcher
        self._orders: list[dict[str, Any]] = []

    def show(self) -> None:
        if not dpg.does_item_exist(_WINDOW_TAG):
            self._build_window()
        dpg.configure_item(_WINDOW_TAG, show=True)
        self.refresh()

    def refresh(self) -> None:
        self._orders = self._fetcher.fetch_open_orders()
        self._render_rows()
        dpg.set_value(_STATUS_TAG, f"Open orders: {len(self._orders)}")

    def _build_window(self) -> None:
        with dpg.window(
            label="Open Orders",
            modal=True,
            tag=_WINDOW_TAG,
            width=1020,
            height=560,
            no_resize=False,
            no_move=False,
        ):
            with dpg.group(horizontal=True):
                dpg.add_button(label="Refresh", callback=self._on_refresh_clicked, width=90)
                dpg.add_button(label="Close", callback=self._on_close_clicked, width=90)
            dpg.add_spacer(height=6)
            dpg.add_text("-", tag=_STATUS_TAG)
            dpg.add_spacer(height=6)
            with dpg.table(
                tag=_TABLE_TAG,
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                scrollY=True,
                width=-1,
                height=400,
            ):
                for label in ["Market", "Side", "Stake", "Price", "Fill %", "Age", "Action"]:
                    dpg.add_table_column(label=label)
            dpg.add_spacer(height=8)
            dpg.add_button(label="Open on Polymarket", callback=self._on_open_polymarket, width=180)

    def _render_rows(self) -> None:
        if dpg.does_item_exist(_TABLE_TAG):
            dpg.delete_item(_TABLE_TAG, children_only=True, slot=1)

        if not self._orders:
            with dpg.table_row(parent=_TABLE_TAG):
                dpg.add_text("No open orders")
                for _ in range(6):
                    dpg.add_text("")
            return

        for order in self._orders:
            market = str(order.get("question") or order.get("market_id") or order.get("asset_id") or "-")
            market_short = self._truncate(market, 35)
            side = self._normalize_side(order)
            price = self._coerce_float(order.get("price"))
            original_size = self._coerce_float(order.get("original_size"))
            matched = self._coerce_float(order.get("size_matched"))
            stake = None
            if price is not None and original_size is not None:
                stake = price * original_size
            fill_pct = None
            if original_size is not None and original_size > 0 and matched is not None:
                fill_pct = (matched / original_size) * 100.0
            age = self._format_age(order.get("created_at"))
            order_id = str(order.get("id") or "").strip()

            with dpg.table_row(parent=_TABLE_TAG):
                market_item = dpg.add_text(market_short)
                with dpg.tooltip(market_item):
                    dpg.add_text(market, wrap=420)
                dpg.add_text(side)
                dpg.add_text(self._format_money(stake))
                dpg.add_text(self._format_price(price))
                dpg.add_text(self._format_percent(fill_pct))
                dpg.add_text(age)
                dpg.add_button(
                    label="Cancel",
                    callback=self._on_cancel_clicked,
                    user_data=order_id,
                    enabled=bool(order_id),
                    width=70,
                )

    def _on_refresh_clicked(self, *_args: Any) -> None:
        self.refresh()

    def _on_close_clicked(self, *_args: Any) -> None:
        if dpg.does_item_exist(_WINDOW_TAG):
            dpg.configure_item(_WINDOW_TAG, show=False)

    def _on_cancel_clicked(self, _sender: Any, _app_data: Any, user_data: Any = None) -> None:
        order_id = str(user_data or "").strip()
        if not order_id:
            return
        if dpg.does_item_exist(_CONFIRM_TAG):
            dpg.delete_item(_CONFIRM_TAG)
        with dpg.window(
            label="Confirm Cancel",
            modal=True,
            tag=_CONFIRM_TAG,
            width=420,
            height=130,
            no_resize=True,
            no_move=True,
        ):
            dpg.add_text(f"Cancel order {self._truncate(order_id, 18)}?")
            dpg.add_spacer(height=8)
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="Yes",
                    width=90,
                    callback=self._confirm_cancel_order,
                    user_data=order_id,
                )
                dpg.add_button(label="No", width=90, callback=self._close_confirm_modal)

    def _confirm_cancel_order(self, _sender: Any, _app_data: Any, user_data: Any = None) -> None:
        order_id = str(user_data or "").strip()
        self._close_confirm_modal()
        if not order_id:
            return
        success = self._fetcher.cancel_order(order_id)
        dpg.set_value(_STATUS_TAG, "Order canceled" if success else f"Failed to cancel order: {self._truncate(order_id, 24)}")
        self.refresh()

    def _close_confirm_modal(self, _sender: Any = None, _app_data: Any = None, _user_data: Any = None) -> None:
        if dpg.does_item_exist(_CONFIRM_TAG):
            dpg.delete_item(_CONFIRM_TAG)

    @staticmethod
    def _on_open_polymarket(*_args: Any) -> None:
        webbrowser.open("https://polymarket.com/profile")

    @staticmethod
    def _coerce_float(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        value = str(text or "")
        return value if len(value) <= limit else f"{value[: max(0, limit - 3)]}..."

    @staticmethod
    def _normalize_side(order: dict[str, Any]) -> str:
        outcome = str(order.get("outcome") or "").strip().upper()
        if outcome:
            return outcome
        side = str(order.get("side") or "").strip().upper()
        if side in {"BUY", "YES"}:
            return "YES"
        if side in {"SELL", "NO"}:
            return "NO"
        return side or "-"

    @staticmethod
    def _format_money(value: float | None) -> str:
        if value is None:
            return "-"
        return f"${value:,.2f}"

    @staticmethod
    def _format_price(value: float | None) -> str:
        if value is None:
            return "-"
        return f"{value:.3f}"

    @staticmethod
    def _format_percent(value: float | None) -> str:
        if value is None:
            return "-"
        return f"{value:.1f}%"

    @staticmethod
    def _format_age(created_at: Any) -> str:
        value = str(created_at or "").strip()
        if not value:
            return "-"
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return "-"
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        seconds = max(0, int((datetime.now(timezone.utc) - parsed).total_seconds()))
        if seconds < 60:
            return f"{seconds}s"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes}m"
        hours = minutes // 60
        if hours < 24:
            return f"{hours}h"
        days = hours // 24
        return f"{days}d"
