# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false, reportUnknownArgumentType=false
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import dearpygui.dearpygui as dpg

from .wallet_copy_pagination import total_pages

_LOG_COLORS: dict[str, tuple[int, int, int]] = {
    "info": (200, 200, 200),
    "warning": (220, 180, 60),
    "error": (220, 80, 80),
    "debug": (120, 120, 120),
}

_STATUS_COLORS: dict[str, tuple[int, int, int]] = {
    "RUNNING": (100, 220, 100),
    "STOPPED": (160, 160, 160),
    "ERROR": (220, 80, 80),
    "DISABLED": (120, 120, 120),
}

_ALLOWED_LOG_FILTERS = {"INFO", "WARNING", "ERROR"}
_LEVEL_ORDER: dict[str, int] = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3}
_FILTER_TAGS = [("wc_filter_info", "INFO"), ("wc_filter_warn", "WARNING"), ("wc_filter_error", "ERROR")]


_RGBA = tuple[int, int, int, int]


class WalletCopyUIMixin:
    """Build WCOPY UI: status + paged wallets/positions + log stream."""

    def build(self, visible: bool = True) -> None:
        self._ensure_wc_button_themes()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            self._build_status_bar()
            dpg.add_separator()
            with dpg.tab_bar(tag="wc_tab_bar"):
                with dpg.tab(label="Wallets", tag="wc_tab_wallets"):
                    self._build_wallets_panel()
                with dpg.tab(label="Positions", tag="wc_tab_positions"):
                    self._build_positions_panel()
                with dpg.tab(label="Log", tag="wc_tab_log"):
                    self._build_log_panel()

        if not self._subscriptions_bound:
            self._bus.subscribe("WALLET_COPY_RUNTIME_STATUS", self._on_runtime_status)
            self._bus.subscribe("WALLET_COPY_WALLETS_UPDATE", self._on_wallets_update)
            self._bus.subscribe("WALLET_COPY_POSITIONS_UPDATE", self._on_positions_update)
            self._bus.subscribe("LOG_LINE", self._on_log_line)
            self._subscriptions_bound = True

        self._refresh_status_bar()
        self._refresh_status_buttons()
        self._highlight_active_filter()
        self._refresh_wallets_state_view()
        self._refresh_positions_state_view()
        self._reload_wallets_page(preserve_state=False)
        self._reload_positions_page(preserve_state=False)
        self._refresh_log_view()
        self._bind_wc_button_themes()

    def show(self) -> None:
        dpg.configure_item(self._tag, show=True)
        self._refresh_status_bar()
        self._refresh_status_buttons()
        self._refresh_wallets_state_view()
        self._refresh_positions_state_view()
        self._refresh_log_view()

    # Status bar
    def _build_status_bar(self) -> None:
        with dpg.group(horizontal=True):
            dpg.add_text("WALLET COPY", color=(180, 180, 180))
            dpg.add_spacer(width=8)
            dpg.add_text("DISABLED", tag="wc_status_text", color=_STATUS_COLORS["DISABLED"])
            dpg.add_spacer(width=12)
            dpg.add_button(label="START", tag="wc_btn_start", width=64, callback=self._on_start)
            dpg.add_spacer(width=4)
            dpg.add_button(label="STOP", tag="wc_btn_stop", width=64, callback=self._on_stop)

    def _refresh_status_bar(self) -> None:
        status = str(self._wc_status or "DISABLED").upper()
        reason = str(self._wc_status_reason or "")
        color = _STATUS_COLORS.get(status, (180, 180, 180))
        text = status if not reason else f"{status} | {reason}"
        if dpg.does_item_exist("wc_status_text"):
            dpg.set_value("wc_status_text", text)
            dpg.configure_item("wc_status_text", color=color)

    def _refresh_status_buttons(self) -> None:
        if not dpg.does_item_exist("wc_btn_start") or not dpg.does_item_exist("wc_btn_stop"):
            return
        if self._wc_btn_locked:
            dpg.disable_item("wc_btn_start")
            dpg.disable_item("wc_btn_stop")
            return
        status = str(self._wc_status or "DISABLED").upper()
        start_enabled = status in {"STOPPED", "DISABLED", "ERROR"}
        stop_enabled = status == "RUNNING"
        dpg.configure_item("wc_btn_start", enabled=start_enabled)
        dpg.configure_item("wc_btn_stop", enabled=stop_enabled)

    # Wallets panel
    def _build_wallets_panel(self) -> None:
        with dpg.group(horizontal=True):
            dpg.add_input_text(
                tag="wc_wallets_search",
                hint="Search wallets...",
                width=240,
                callback=self._on_wallets_search_change,
            )
            dpg.add_button(label="Apply", tag="wc_wallets_search_apply", width=56, callback=lambda: self._apply_wallets_search_now())
            dpg.add_spacer(width=8)
            dpg.add_text("Preset:")
            dpg.add_button(label="ALL", tag="wc_wallets_preset_all", callback=lambda: self._on_wallets_preset("all"))
            dpg.add_button(label="TRACKED", tag="wc_wallets_preset_tracked", callback=lambda: self._on_wallets_preset("tracked"))
            dpg.add_button(label="DISQUAL", tag="wc_wallets_preset_disqualified", callback=lambda: self._on_wallets_preset("disqualified"))
            dpg.add_button(label="HIGH SCORE", tag="wc_wallets_preset_high_score", callback=lambda: self._on_wallets_preset("high_score"))

        with dpg.group(horizontal=True):
            dpg.add_text("Sort:")
            dpg.add_button(label="Score", tag="wc_wallets_sort_score", callback=lambda: self._on_wallets_toggle_sort("score"))
            dpg.add_button(label="WinRate", tag="wc_wallets_sort_win_rate", callback=lambda: self._on_wallets_toggle_sort("win_rate"))
            dpg.add_button(label="ROI90d", tag="wc_wallets_sort_roi_90d", callback=lambda: self._on_wallets_toggle_sort("roi_90d"))
            dpg.add_button(label="ROI30d", tag="wc_wallets_sort_roi_30d", callback=lambda: self._on_wallets_toggle_sort("roi_30d"))
            dpg.add_button(label="ROI7d", tag="wc_wallets_sort_roi_7d", callback=lambda: self._on_wallets_toggle_sort("roi_7d"))
            dpg.add_button(label="Trades", tag="wc_wallets_sort_total_trades", callback=lambda: self._on_wallets_toggle_sort("total_trades"))
            dpg.add_button(label="↓", tag="wc_wallets_sort_dir_desc", callback=lambda: self._on_wallets_apply_sort_direction("desc"))
            dpg.add_button(label="↑", tag="wc_wallets_sort_dir_asc", callback=lambda: self._on_wallets_apply_sort_direction("asc"))
            dpg.add_button(label="Clear", tag="wc_wallets_sort_clear", callback=lambda: self._on_wallets_clear_sort())
            dpg.add_text("", tag="wc_wallets_sort_target_text", color=(180, 180, 180))
            dpg.add_text("", tag="wc_wallets_sort_summary", color=(160, 160, 160))

        with dpg.group(horizontal=True):
            dpg.add_button(label="< Prev", tag="wc_wallets_prev", callback=lambda: self._on_wallets_prev_page())
            dpg.add_button(label="Next >", tag="wc_wallets_next", callback=lambda: self._on_wallets_next_page())
            dpg.add_input_int(tag="wc_wallets_jump_page", width=72, min_value=1, min_clamped=True, callback=self._on_wallets_jump_page)
            dpg.add_text("", tag="wc_wallets_page_label", color=(180, 180, 180))
            dpg.add_combo(items=["25", "50", "100"], default_value="50", tag="wc_wallets_page_size", width=90, callback=self._on_wallets_page_size_change)

        dpg.add_text("", tag="wc_wallets_state_text", color=(160, 160, 160))

        with dpg.table(
            tag="wc_wallets_table",
            header_row=True,
            resizable=True,
            scrollY=True,
            scrollX=False,
            borders_outerH=True,
            borders_innerH=True,
            borders_innerV=True,
            borders_outerV=True,
            height=350,
        ):
            dpg.add_table_column(label="address", width_fixed=False)
            dpg.add_table_column(label="score", width_fixed=True, init_width_or_weight=70)
            dpg.add_table_column(label="win_rate", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="roi_90d", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="roi_30d", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="roi_7d", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="total_trades", width_fixed=True, init_width_or_weight=90)
            dpg.add_table_column(label="tracked", width_fixed=True, init_width_or_weight=70)
            dpg.add_table_column(label="disqualified", width_fixed=True, init_width_or_weight=90)
            dpg.add_table_column(label="reason", width_fixed=False)
            dpg.add_table_column(label="wallet_pos", width_fixed=False)
            dpg.add_table_column(label="copy_pos", width_fixed=False)
            dpg.add_table_column(label="time_left", width_fixed=True, init_width_or_weight=70)

    def _refresh_wallets_state_view(self) -> None:
        state = self._wc_wallets_state
        pages = total_pages(state.total, state.page_size)
        page_label = f"Page {state.page}/{pages} | Total {state.total}"
        if dpg.does_item_exist("wc_wallets_page_label"):
            dpg.set_value("wc_wallets_page_label", page_label)
        if dpg.does_item_exist("wc_wallets_page_size"):
            dpg.set_value("wc_wallets_page_size", str(state.page_size))

        if self._wc_wallets_loading:
            text, color = "Loading wallets...", (255, 214, 10)
        elif self._wc_wallets_error:
            text, color = f"Error: {self._wc_wallets_error}", (220, 80, 80)
        elif state.total <= 0:
            text, color = "No wallets match current filter.", (160, 160, 160)
        else:
            text, color = "", (160, 160, 160)
        if dpg.does_item_exist("wc_wallets_state_text"):
            dpg.set_value("wc_wallets_state_text", text)
            dpg.configure_item("wc_wallets_state_text", color=color)

        sort_summary = self._format_sort_summary(state.sort)
        if dpg.does_item_exist("wc_wallets_sort_summary"):
            dpg.set_value("wc_wallets_sort_summary", sort_summary)
        active_target = str(getattr(self, "_wc_wallets_sort_target", "") or "").strip()
        if state.sort:
            first_column = str(state.sort[0].get("column") or "").strip()
            if first_column:
                active_target = first_column
                self._wc_wallets_sort_target = first_column
        if dpg.does_item_exist("wc_wallets_sort_target_text"):
            dpg.set_value("wc_wallets_sort_target_text", f"Target: {active_target or '-'}")

        if dpg.does_item_exist("wc_wallets_search"):
            dpg.set_value("wc_wallets_search", state.search)
        self._refresh_wallets_preset_buttons()

    def _refresh_wallets_preset_buttons(self) -> None:
        preset = str(self._wc_wallets_state.preset or "all")
        for name in ("all", "tracked", "disqualified", "high_score"):
            tag = f"wc_wallets_preset_{name}"
            if not dpg.does_item_exist(tag):
                continue
            dpg.configure_item(tag, enabled=(name != preset))

    def _refresh_wallets_table(self) -> None:
        if not dpg.does_item_exist("wc_wallets_table"):
            return
        dpg.delete_item("wc_wallets_table", children_only=True, slot=1)
        for wallet in self._wc_wallets:
            address = str(wallet.get("address") or "")
            score = _safe_float(wallet.get("score"), 0.0)
            win_rate = _safe_float(wallet.get("win_rate"), 0.0)
            roi_90d = _safe_float(wallet.get("roi_90d"), 0.0)
            roi_30d = _safe_float(wallet.get("roi_30d"), 0.0)
            roi_7d = _safe_float(wallet.get("roi_7d"), 0.0)
            total_trades = _safe_int(wallet.get("total_trades"), 0)
            tracked = bool(wallet.get("tracked"))
            disqualified = bool(wallet.get("disqualified"))
            reason = str(wallet.get("reason") or "")
            wallet_pos = str(wallet.get("wallet_pos") or "-")
            copy_pos = str(wallet.get("copy_pos") or "-")
            time_left = str(wallet.get("time_left") or "-")
            with dpg.table_row(parent="wc_wallets_table"):
                dpg.add_text(self._truncate(address, 26))
                dpg.add_text(f"{score:.2f}")
                dpg.add_text(f"{win_rate:.2%}")
                dpg.add_text(f"{roi_90d:.2%}")
                dpg.add_text(f"{roi_30d:.2%}")
                dpg.add_text(f"{roi_7d:.2%}")
                dpg.add_text(str(total_trades))
                dpg.add_text("TRUE" if tracked else "FALSE", color=(100, 220, 100) if tracked else (160, 160, 160))
                dpg.add_text("TRUE" if disqualified else "FALSE", color=(220, 80, 80) if disqualified else (160, 160, 160))
                dpg.add_text(self._truncate(reason, 34))
                dpg.add_text(self._truncate(wallet_pos, 30))
                dpg.add_text(self._truncate(copy_pos, 24))
                dpg.add_text(time_left, color=(100, 220, 100) if time_left != "-" else (160, 160, 160))

    # Positions panel
    def _build_positions_panel(self) -> None:
        with dpg.group(horizontal=True):
            dpg.add_input_text(
                tag="wc_positions_search",
                hint="Search positions...",
                width=240,
                callback=self._on_positions_search_change,
            )
            dpg.add_button(label="Apply", tag="wc_positions_search_apply", width=56, callback=lambda: self._apply_positions_search_now())
            dpg.add_spacer(width=8)
            dpg.add_text("Preset:")
            dpg.add_button(label="ALL", tag="wc_positions_preset_all", callback=lambda: self._on_positions_preset("all"))
            dpg.add_button(label="OPEN", tag="wc_positions_preset_open", callback=lambda: self._on_positions_preset("open"))
            dpg.add_button(label="CLOSED", tag="wc_positions_preset_closed", callback=lambda: self._on_positions_preset("closed"))
            dpg.add_button(label="UNRESOLVED", tag="wc_positions_preset_unresolved", callback=lambda: self._on_positions_preset("unresolved"))

        with dpg.group(horizontal=True):
            dpg.add_text("Sort:")
            dpg.add_button(label="Opened", tag="wc_positions_sort_opened_at", callback=lambda: self._on_positions_toggle_sort("opened_at"))
            dpg.add_button(label="Stake", tag="wc_positions_sort_stake_usdc", callback=lambda: self._on_positions_toggle_sort("stake_usdc"))
            dpg.add_button(label="PnL", tag="wc_positions_sort_pnl_usdc", callback=lambda: self._on_positions_toggle_sort("pnl_usdc"))
            dpg.add_button(label="Clear", tag="wc_positions_sort_clear", callback=lambda: self._on_positions_clear_sort())
            dpg.add_text("", tag="wc_positions_sort_summary", color=(160, 160, 160))

        with dpg.group(horizontal=True):
            dpg.add_button(label="< Prev", tag="wc_positions_prev", callback=lambda: self._on_positions_prev_page())
            dpg.add_button(label="Next >", tag="wc_positions_next", callback=lambda: self._on_positions_next_page())
            dpg.add_input_int(tag="wc_positions_jump_page", width=72, min_value=1, min_clamped=True, callback=self._on_positions_jump_page)
            dpg.add_text("", tag="wc_positions_page_label", color=(180, 180, 180))
            dpg.add_combo(items=["25", "50", "100"], default_value="50", tag="wc_positions_page_size", width=90, callback=self._on_positions_page_size_change)

        dpg.add_text("", tag="wc_positions_state_text", color=(160, 160, 160))

        with dpg.table(
            tag="wc_positions_table",
            header_row=True,
            resizable=True,
            scrollY=True,
            scrollX=False,
            borders_outerH=True,
            borders_innerH=True,
            borders_innerV=True,
            borders_outerV=True,
            height=350,
        ):
            dpg.add_table_column(label="market_id", width_fixed=False)
            dpg.add_table_column(label="side", width_fixed=True, init_width_or_weight=60)
            dpg.add_table_column(label="stake_usdc", width_fixed=True, init_width_or_weight=90)
            dpg.add_table_column(label="wallet", width_fixed=False)
            dpg.add_table_column(label="status", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="opened_at", width_fixed=True, init_width_or_weight=90)
            dpg.add_table_column(label="closes_at", width_fixed=True, init_width_or_weight=90)
            dpg.add_table_column(label="pnl_usdc", width_fixed=True, init_width_or_weight=90)

    def _refresh_positions_state_view(self) -> None:
        state = self._wc_positions_state
        pages = total_pages(state.total, state.page_size)
        page_label = f"Page {state.page}/{pages} | Total {state.total}"
        if dpg.does_item_exist("wc_positions_page_label"):
            dpg.set_value("wc_positions_page_label", page_label)
        if dpg.does_item_exist("wc_positions_page_size"):
            dpg.set_value("wc_positions_page_size", str(state.page_size))

        if self._wc_positions_loading:
            text, color = "Loading positions...", (255, 214, 10)
        elif self._wc_positions_error:
            text, color = f"Error: {self._wc_positions_error}", (220, 80, 80)
        elif state.total <= 0:
            text, color = "No positions match current filter.", (160, 160, 160)
        else:
            text, color = "", (160, 160, 160)
        if dpg.does_item_exist("wc_positions_state_text"):
            dpg.set_value("wc_positions_state_text", text)
            dpg.configure_item("wc_positions_state_text", color=color)

        sort_summary = self._format_sort_summary(state.sort)
        if dpg.does_item_exist("wc_positions_sort_summary"):
            dpg.set_value("wc_positions_sort_summary", sort_summary)

        if dpg.does_item_exist("wc_positions_search"):
            dpg.set_value("wc_positions_search", state.search)
        self._refresh_positions_preset_buttons()

    def _refresh_positions_preset_buttons(self) -> None:
        preset = str(self._wc_positions_state.preset or "all")
        for name in ("all", "open", "closed", "unresolved"):
            tag = f"wc_positions_preset_{name}"
            if not dpg.does_item_exist(tag):
                continue
            dpg.configure_item(tag, enabled=(name != preset))

    def _refresh_positions_table(self) -> None:
        if not dpg.does_item_exist("wc_positions_table"):
            return
        dpg.delete_item("wc_positions_table", children_only=True, slot=1)
        now = datetime.now(timezone.utc)
        for row in self._wc_positions:
            side = str(row.get("side") or "").upper()
            status = str(row.get("status") or "-").upper()
            stake = _safe_float(row.get("stake_usdc"), 0.0)
            pnl = _safe_float(row.get("pnl_usdc"), None)
            closes_text, closes_color = self._compute_time_to_close(row.get("closes_at"), now)
            with dpg.table_row(parent="wc_positions_table"):
                dpg.add_text(self._truncate(row.get("market_id"), 22))
                dpg.add_text(side, color=(100, 220, 100) if side == "YES" else (220, 80, 80) if side == "NO" else (180, 180, 180))
                dpg.add_text(f"{stake:.2f}")
                dpg.add_text(self._truncate(row.get("wallet"), 24))
                dpg.add_text(status, color=_STATUS_COLORS.get(status, (180, 180, 180)))
                dpg.add_text(self._format_timestamp(row.get("opened_at")))
                dpg.add_text(closes_text, color=closes_color if closes_color is not None else (180, 180, 180))
                if pnl is None:
                    dpg.add_text("-", color=(160, 160, 160))
                else:
                    dpg.add_text(f"{pnl:+.2f}", color=(100, 220, 100) if pnl >= 0 else (220, 80, 80))

    # Log panel
    def _build_log_panel(self) -> None:
        with dpg.group(horizontal=True):
            dpg.add_button(label="INFO", tag="wc_filter_info", width=64, callback=lambda: self._set_log_filter("INFO"))
            dpg.add_spacer(width=4)
            dpg.add_button(label="WARNING", tag="wc_filter_warn", width=84, callback=lambda: self._set_log_filter("WARNING"))
            dpg.add_spacer(width=4)
            dpg.add_button(label="ERROR", tag="wc_filter_error", width=64, callback=lambda: self._set_log_filter("ERROR"))
        dpg.add_child_window(tag="wc_log_container", autosize_x=True, height=360, border=False)

    def _set_log_filter(self, level: str) -> None:
        target = str(level or "").upper()
        self._wc_log_filter = target if target in _ALLOWED_LOG_FILTERS else "INFO"
        self._highlight_active_filter()
        self._refresh_log_view()

    def _highlight_active_filter(self) -> None:
        active = str(self._wc_log_filter or "INFO").upper()
        for tag, level in _FILTER_TAGS:
            if not dpg.does_item_exist(tag):
                continue
            dpg.configure_item(tag, enabled=(level != active))

    def _refresh_log_view(self) -> None:
        if not dpg.does_item_exist("wc_log_container"):
            return
        dpg.delete_item("wc_log_container", children_only=True)
        min_order = _LEVEL_ORDER.get(str(self._wc_log_filter or "INFO").upper(), 1)
        for level, line, color in self._wc_logs:
            if _LEVEL_ORDER.get(level.upper(), 0) < min_order:
                continue
            dpg.add_text(line, color=color, parent="wc_log_container")
        self._scroll_log_to_end()

    def _append_wc_log(self, message: str, level: str) -> None:
        normalized = _normalize_log_level(level)
        color = _LOG_COLORS.get(normalized, _LOG_COLORS["info"])
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        line = f"{ts} [{normalized.upper()}] {message}"
        self._wc_logs.append((normalized.upper(), line, color))
        min_order = _LEVEL_ORDER.get(str(self._wc_log_filter or "INFO").upper(), 1)
        if dpg.does_item_exist("wc_log_container") and _LEVEL_ORDER.get(normalized.upper(), 0) >= min_order:
            dpg.add_text(line, color=color, parent="wc_log_container")
            self._scroll_log_to_end()

    @staticmethod
    def _scroll_log_to_end() -> None:
        try:
            dpg.set_y_scroll("wc_log_container", 10_000_000.0)
        except Exception:
            pass

    @staticmethod
    def _format_sort_summary(sort: list[dict[str, str]]) -> str:
        if not sort:
            return "Sort: default"
        chunks = [f"{item.get('column')}:{item.get('direction')}" for item in sort if item.get("column")]
        return "Sort: " + ", ".join(chunks)

    # Button themes (matching BTCA/IQUE style)
    def _ensure_wc_button_themes(self) -> None:
        required = ("theme", "theme_component", "add_theme_color", "does_item_exist")
        if not all(hasattr(dpg, name) for name in required):
            return

        mv_button = int(getattr(dpg, "mvButton", 0))
        mv_text = int(getattr(dpg, "mvThemeCol_Text", 0))

        def _make(tag: str, base: _RGBA, hov: _RGBA, act: _RGBA, txt: _RGBA) -> None:
            if dpg.does_item_exist(tag):
                return
            r, g, b, _ = base
            tr, tg, tb, _ = txt
            with dpg.theme(tag=tag):
                with dpg.theme_component(mv_button, enabled_state=True):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, base)
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, hov)
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, act)
                    dpg.add_theme_color(mv_text, txt)
                with dpg.theme_component(mv_button, enabled_state=False):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (r, g, b, 100))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (r, g, b, 100))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (r, g, b, 100))
                    dpg.add_theme_color(mv_text, (tr, tg, tb, 100))

        _make("wc_btn_theme_green", (39, 174, 96, 255), (46, 204, 113, 255), (30, 150, 80, 255), (0, 0, 0, 255))
        _make("wc_btn_theme_red", (200, 40, 90, 255), (230, 55, 110, 255), (165, 28, 72, 255), (255, 255, 255, 255))
        _make("wc_btn_theme_cyan", (56, 181, 214, 255), (76, 201, 240, 255), (40, 160, 190, 255), (0, 0, 0, 255))
        _make("wc_btn_theme_orange", (255, 140, 0, 255), (255, 165, 0, 255), (200, 100, 0, 255), (0, 0, 0, 255))
        _make("wc_btn_theme_blue", (50, 100, 180, 255), (65, 120, 210, 255), (38, 80, 155, 255), (255, 255, 255, 255))
        _make("wc_btn_theme_dim", (60, 65, 75, 255), (75, 82, 95, 255), (48, 52, 62, 255), (200, 200, 200, 255))

    def _bind_wc_button_themes(self) -> None:
        if not hasattr(dpg, "bind_item_theme"):
            return

        def _bind(tag: str, theme: str) -> None:
            if dpg.does_item_exist(tag) and dpg.does_item_exist(theme):
                dpg.bind_item_theme(tag, theme)

        # Status bar
        _bind("wc_btn_start", "wc_btn_theme_green")
        _bind("wc_btn_stop", "wc_btn_theme_red")

        # Wallets – Apply
        _bind("wc_wallets_search_apply", "wc_btn_theme_cyan")

        # Wallets – Preset
        for name in ("all", "tracked", "disqualified", "high_score"):
            _bind(f"wc_wallets_preset_{name}", "wc_btn_theme_blue")

        # Wallets – Sort
        for name in ("score", "win_rate", "roi_90d", "roi_30d", "roi_7d", "total_trades"):
            _bind(f"wc_wallets_sort_{name}", "wc_btn_theme_orange")
        _bind("wc_wallets_sort_dir_desc", "wc_btn_theme_orange")
        _bind("wc_wallets_sort_dir_asc", "wc_btn_theme_orange")
        _bind("wc_wallets_sort_clear", "wc_btn_theme_dim")

        # Wallets – Pagination
        _bind("wc_wallets_prev", "wc_btn_theme_dim")
        _bind("wc_wallets_next", "wc_btn_theme_dim")

        # Positions – Apply
        _bind("wc_positions_search_apply", "wc_btn_theme_cyan")

        # Positions – Preset
        for name in ("all", "open", "closed", "unresolved"):
            _bind(f"wc_positions_preset_{name}", "wc_btn_theme_blue")

        # Positions – Sort
        for name in ("opened_at", "stake_usdc", "pnl_usdc"):
            _bind(f"wc_positions_sort_{name}", "wc_btn_theme_orange")
        _bind("wc_positions_sort_clear", "wc_btn_theme_dim")

        # Positions – Pagination
        _bind("wc_positions_prev", "wc_btn_theme_dim")
        _bind("wc_positions_next", "wc_btn_theme_dim")

        # Log filter
        _bind("wc_filter_info", "wc_btn_theme_cyan")
        _bind("wc_filter_warn", "wc_btn_theme_orange")
        _bind("wc_filter_error", "wc_btn_theme_red")


def _safe_float(value: Any, default: float | None) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _normalize_log_level(value: str) -> str:
    level = str(value or "info").strip().lower()
    if level in {"warn", "warning"}:
        return "warning"
    if level in {"err", "error"}:
        return "error"
    if level == "debug":
        return "debug"
    return "info"
