# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false
from __future__ import annotations

from typing import Any

import dearpygui.dearpygui as dpg

from .wallet_copy_pagination import (
    apply_snapshot_to_state,
    clear_sort,
    jump_page,
    next_page,
    prev_page,
    set_sort_direction,
    set_page_size,
    set_preset,
    set_search,
    toggle_sort,
)


class WalletCopyRuntimeMixin:
    """Runtime/event callbacks plus pagination/search/filter/sort handlers."""

    def _on_runtime_status(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        state = str(data.get("state") or "").upper()
        reason = str(data.get("reason") or "")
        enabled = data.get("enabled")
        if not state:
            state = "DISABLED" if enabled is False else "STOPPED"

        self._wc_status = state
        self._wc_status_reason = reason
        self._wc_btn_locked = False
        self._refresh_status_bar()
        self._refresh_status_buttons()

    def _on_wallets_update(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        self._wc_last_wallets_meta = dict(data)
        self._reload_wallets_page(preserve_state=True)

    def _on_positions_update(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        self._wc_last_positions_meta = dict(data)
        self._reload_positions_page(preserve_state=True)

    def _on_log_line(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if str(data.get("scope") or "") != "wallet_copy":
            return
        message = str(data.get("message") or "")
        level = str(data.get("level") or "info")
        self._append_wc_log(message, level)

    def _on_start(self, _sender: Any = None, _app_data: Any = None) -> None:
        if self._wc_btn_locked:
            return
        self._wc_btn_locked = True
        self._refresh_status_buttons()
        self._controller.toggle_enabled(True, self._config_path)

    def _on_stop(self, _sender: Any = None, _app_data: Any = None) -> None:
        if self._wc_btn_locked:
            return
        self._wc_btn_locked = True
        self._refresh_status_buttons()
        self._controller.toggle_enabled(False, self._config_path)

    # Wallets controls
    def _on_wallets_search_change(self, _sender: Any, app_data: Any) -> None:
        value = str(app_data or "")
        self._wc_wallets_pending_search = value
        if not self._ready_for_search_apply("wallets"):
            return
        self._apply_wallets_search_now()

    def _apply_wallets_search_now(self) -> None:
        if set_search(self._wc_wallets_state, self._wc_wallets_pending_search):
            self._reload_wallets_page(preserve_state=False)

    def _on_wallets_preset(self, preset: str) -> None:
        if set_preset(self._wc_wallets_state, preset):
            self._reload_wallets_page(preserve_state=False)

    def _on_wallets_page_size_change(self, _sender: Any, app_data: Any) -> None:
        if set_page_size(self._wc_wallets_state, app_data):
            self._reload_wallets_page(preserve_state=False)

    def _on_wallets_prev_page(self) -> None:
        if prev_page(self._wc_wallets_state):
            self._reload_wallets_page(preserve_state=False)

    def _on_wallets_next_page(self) -> None:
        if next_page(self._wc_wallets_state):
            self._reload_wallets_page(preserve_state=False)

    def _on_wallets_jump_page(self, _sender: Any, app_data: Any) -> None:
        if jump_page(self._wc_wallets_state, app_data):
            self._reload_wallets_page(preserve_state=False)

    def _on_wallets_toggle_sort(self, column: str) -> None:
        self._wc_wallets_sort_target = str(column or "").strip() or self._wc_wallets_sort_target
        if toggle_sort(self._wc_wallets_state, column):
            self._reload_wallets_page(preserve_state=False)
        else:
            self._refresh_wallets_state_view()

    def _on_wallets_set_sort_direction(self, column: str, direction: str) -> None:
        self._wc_wallets_sort_target = str(column or "").strip() or self._wc_wallets_sort_target
        if set_sort_direction(self._wc_wallets_state, column, direction):
            self._reload_wallets_page(preserve_state=False)
        else:
            self._refresh_wallets_state_view()

    def _on_wallets_apply_sort_direction(self, direction: str) -> None:
        target = str(getattr(self, "_wc_wallets_sort_target", "") or "").strip()
        if not target:
            sort_state = list(getattr(self._wc_wallets_state, "sort", []) or [])
            target = str(sort_state[0].get("column") or "").strip() if sort_state else "score"
            self._wc_wallets_sort_target = target
        self._on_wallets_set_sort_direction(target, direction)

    def _on_wallets_clear_sort(self) -> None:
        if clear_sort(self._wc_wallets_state):
            self._reload_wallets_page(preserve_state=False)

    def _reload_wallets_page(self, *, preserve_state: bool) -> None:
        _ = preserve_state
        self._wc_wallets_loading = True
        self._wc_wallets_error = ""
        self._refresh_wallets_state_view()
        payload = self._wc_wallets_state.to_query_payload()
        try:
            snapshot = self._controller.query_wallets_page(payload)
            data = self._payload_dict(snapshot)
            apply_snapshot_to_state(self._wc_wallets_state, data)
            items = data.get("items")
            self._wc_wallets = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
            self._wc_wallets_error = ""
        except Exception as exc:
            self._wc_wallets = []
            self._wc_wallets_error = str(exc)
        finally:
            self._wc_wallets_loading = False
            self._refresh_wallets_table()
            self._refresh_wallets_state_view()

    # Positions controls
    def _on_positions_search_change(self, _sender: Any, app_data: Any) -> None:
        value = str(app_data or "")
        self._wc_positions_pending_search = value
        if not self._ready_for_search_apply("positions"):
            return
        self._apply_positions_search_now()

    def _apply_positions_search_now(self) -> None:
        if set_search(self._wc_positions_state, self._wc_positions_pending_search):
            self._reload_positions_page(preserve_state=False)

    def _on_positions_preset(self, preset: str) -> None:
        if set_preset(self._wc_positions_state, preset):
            self._reload_positions_page(preserve_state=False)

    def _on_positions_page_size_change(self, _sender: Any, app_data: Any) -> None:
        if set_page_size(self._wc_positions_state, app_data):
            self._reload_positions_page(preserve_state=False)

    def _on_positions_prev_page(self) -> None:
        if prev_page(self._wc_positions_state):
            self._reload_positions_page(preserve_state=False)

    def _on_positions_next_page(self) -> None:
        if next_page(self._wc_positions_state):
            self._reload_positions_page(preserve_state=False)

    def _on_positions_jump_page(self, _sender: Any, app_data: Any) -> None:
        if jump_page(self._wc_positions_state, app_data):
            self._reload_positions_page(preserve_state=False)

    def _on_positions_toggle_sort(self, column: str) -> None:
        if toggle_sort(self._wc_positions_state, column):
            self._reload_positions_page(preserve_state=False)

    def _on_positions_clear_sort(self) -> None:
        if clear_sort(self._wc_positions_state):
            self._reload_positions_page(preserve_state=False)

    def _reload_positions_page(self, *, preserve_state: bool) -> None:
        _ = preserve_state
        self._wc_positions_loading = True
        self._wc_positions_error = ""
        self._refresh_positions_state_view()
        payload = self._wc_positions_state.to_query_payload()
        try:
            snapshot = self._controller.query_positions_page(payload)
            data = self._payload_dict(snapshot)
            apply_snapshot_to_state(self._wc_positions_state, data)
            items = data.get("items")
            self._wc_positions = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
            self._wc_positions_error = ""
        except Exception as exc:
            self._wc_positions = []
            self._wc_positions_error = str(exc)
        finally:
            self._wc_positions_loading = False
            self._refresh_positions_table()
            self._refresh_positions_state_view()

    def _refresh_status_buttons(self) -> None:
        """Fallback stub; UI mixin provides complete logic."""
        if not dpg.does_item_exist("wc_btn_start") or not dpg.does_item_exist("wc_btn_stop"):
            return
        if self._wc_btn_locked:
            dpg.disable_item("wc_btn_start")
            dpg.disable_item("wc_btn_stop")
