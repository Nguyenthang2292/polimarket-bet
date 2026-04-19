from __future__ import annotations

import importlib
import sys
import types
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.gui.event_bus import AppEventBus


class _Ctx:
    def __init__(self, on_enter=None, on_exit=None) -> None:
        self._on_enter = on_enter
        self._on_exit = on_exit

    def __enter__(self):
        if callable(self._on_enter):
            self._on_enter()
        return self

    def __exit__(self, exc_type, exc, tb):
        if callable(self._on_exit):
            self._on_exit()
        return False


class FakeDPG:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.configured: dict[str, dict[str, object]] = {}
        self.exists: set[str] = set()
        self.row_counts: dict[str, int] = defaultdict(int)
        self.parent_texts: dict[str, list[str]] = defaultdict(list)
        self._parent_stack: list[str] = []

    def does_item_exist(self, tag: str) -> bool:
        return tag in self.exists

    def set_value(self, tag: str, value: object) -> None:
        self.exists.add(tag)
        self.values[tag] = value

    def get_value(self, tag: str) -> object:
        return self.values.get(tag, "")

    def configure_item(self, tag: str, **kwargs: object) -> None:
        self.exists.add(tag)
        self.configured.setdefault(tag, {}).update(kwargs)

    def enable_item(self, tag: str) -> None:
        self.configure_item(tag, enabled=True)

    def disable_item(self, tag: str) -> None:
        self.configure_item(tag, enabled=False)

    def delete_item(self, tag: str, **kwargs: object) -> None:
        children_only = bool(kwargs.get("children_only"))
        if not children_only:
            self.exists.discard(tag)
            return
        self.parent_texts[tag] = []
        if kwargs.get("slot") == 1:
            self.row_counts[tag] = 0

    def add_text(self, text: str = "", tag: str | None = None, parent: str | None = None, **_kwargs: object) -> None:
        if tag is not None:
            self.exists.add(tag)
            self.values[tag] = text
        target_parent = parent or (self._parent_stack[-1] if self._parent_stack else "")
        if target_parent:
            self.parent_texts[target_parent].append(text)

    def add_spacer(self, **_kwargs: object) -> None:
        return None

    def add_separator(self, **_kwargs: object) -> None:
        return None

    def add_button(self, label: str = "", tag: str | None = None, **_kwargs: object) -> None:
        if tag is not None:
            self.exists.add(tag)
            self.values.setdefault(tag, label)

    def add_input_text(self, tag: str | None = None, default_value: str = "", **_kwargs: object) -> None:
        if tag is not None:
            self.exists.add(tag)
            self.values.setdefault(tag, default_value)

    def add_input_int(self, tag: str | None = None, default_value: int = 0, **_kwargs: object) -> None:
        if tag is not None:
            self.exists.add(tag)
            self.values.setdefault(tag, int(default_value))

    def add_combo(
        self,
        items: list[str] | tuple[str, ...] | None = None,
        tag: str | None = None,
        default_value: str = "",
        **_kwargs: object,
    ) -> None:
        _ = items
        if tag is not None:
            self.exists.add(tag)
            self.values.setdefault(tag, default_value)

    def add_table_column(self, **_kwargs: object) -> None:
        return None

    def add_child_window(self, tag: str | None = None, **_kwargs: object) -> None:
        if tag is not None:
            self.exists.add(tag)

    def set_y_scroll(self, _tag: str, _value: float) -> None:
        return None

    def child_window(self, **kwargs: object) -> _Ctx:
        tag = str(kwargs.get("tag") or "")
        if tag:
            self.exists.add(tag)
        return _Ctx()

    def group(self, **_kwargs: object) -> _Ctx:
        return _Ctx()

    def tab_bar(self, **kwargs: object) -> _Ctx:
        tag = str(kwargs.get("tag") or "")
        if tag:
            self.exists.add(tag)
        return _Ctx()

    def tab(self, **kwargs: object) -> _Ctx:
        tag = str(kwargs.get("tag") or "")
        if tag:
            self.exists.add(tag)
        return _Ctx()

    def table(self, **kwargs: object) -> _Ctx:
        tag = str(kwargs.get("tag") or "")
        if tag:
            self.exists.add(tag)
        return _Ctx()

    def table_row(self, **kwargs: object) -> _Ctx:
        parent = str(kwargs.get("parent") or "")

        def _enter() -> None:
            self.row_counts[parent] += 1
            self._parent_stack.append(parent)

        def _exit() -> None:
            if self._parent_stack:
                self._parent_stack.pop()

        return _Ctx(on_enter=_enter, on_exit=_exit)


class _FakeController:
    def __init__(self) -> None:
        self.calls: list[tuple[bool, Path]] = []
        self.wallets_query_calls: list[dict[str, Any]] = []
        self.positions_query_calls: list[dict[str, Any]] = []
        self.wallets_snapshot: dict[str, Any] = {
            "items": [],
            "wallets": [],
            "total": 0,
            "page": 1,
            "page_size": 50,
            "has_more": False,
            "sort": [],
            "filter": {"search": "", "preset": "all"},
        }
        self.positions_snapshot: dict[str, Any] = {
            "items": [],
            "positions": [],
            "total": 0,
            "page": 1,
            "page_size": 50,
            "has_more": False,
            "sort": [],
            "filter": {"search": "", "preset": "all"},
        }

    def toggle_enabled(self, enabled: bool, config_path: Path) -> None:
        self.calls.append((bool(enabled), Path(config_path)))

    def query_wallets_page(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        self.wallets_query_calls.append(dict(query_payload))
        payload = dict(self.wallets_snapshot)
        payload["items"] = list(payload.get("items") or [])
        payload["wallets"] = list(payload.get("wallets") or payload["items"])
        payload["sort"] = list(query_payload.get("sort") or payload.get("sort") or [])
        payload["filter"] = dict(query_payload.get("filter") or payload.get("filter") or {"search": "", "preset": "all"})
        return payload

    def query_positions_page(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        self.positions_query_calls.append(dict(query_payload))
        payload = dict(self.positions_snapshot)
        payload["items"] = list(payload.get("items") or [])
        payload["positions"] = list(payload.get("positions") or payload["items"])
        payload["sort"] = list(query_payload.get("sort") or payload.get("sort") or [])
        payload["filter"] = dict(query_payload.get("filter") or payload.get("filter") or {"search": "", "preset": "all"})
        return payload


def _install_dpg_stub() -> None:
    sys.modules["dearpygui"] = types.ModuleType("dearpygui")
    sys.modules["dearpygui.dearpygui"] = types.ModuleType("dearpygui.dearpygui")


def _make_panel() -> tuple[Any, FakeDPG, _FakeController, AppEventBus]:
    _install_dpg_stub()
    panel_module: Any = importlib.import_module("src.gui.panels.wallet_copy")
    ui_module: Any = importlib.import_module("src.gui.panels.wallet_copy_parts.wallet_copy_ui_mixin")
    runtime_module: Any = importlib.import_module("src.gui.panels.wallet_copy_parts.wallet_copy_runtime_mixin")
    base_module: Any = importlib.import_module("src.gui.panels.base")

    fake_dpg = FakeDPG()
    ui_module.dpg = fake_dpg
    runtime_module.dpg = fake_dpg
    base_module.dpg = fake_dpg

    bus = AppEventBus()
    controller = _FakeController()
    panel = panel_module.WalletCopyPanel(
        bus=bus,
        controller=controller,
        control_config_path=Path("control_config.yaml"),
    )
    return panel, fake_dpg, controller, bus


def test_build_wallet_copy_panel_renders_status_tabs_tables() -> None:
    panel, fake_dpg, _, bus = _make_panel()
    panel.build()

    assert "panel_wallet_copy" in fake_dpg.exists
    assert "wc_status_text" in fake_dpg.exists
    assert "wc_btn_start" in fake_dpg.exists
    assert "wc_btn_stop" in fake_dpg.exists
    assert "wc_wallets_table" in fake_dpg.exists
    assert "wc_wallets_sort_roi_90d" in fake_dpg.exists
    assert "wc_wallets_sort_roi_30d" in fake_dpg.exists
    assert "wc_wallets_sort_roi_7d" in fake_dpg.exists
    assert "wc_wallets_sort_dir_desc" in fake_dpg.exists
    assert "wc_wallets_sort_dir_asc" in fake_dpg.exists
    assert "wc_positions_table" in fake_dpg.exists
    assert "wc_log_container" in fake_dpg.exists

    assert "WALLET_COPY_RUNTIME_STATUS" in bus._subscribers
    assert "WALLET_COPY_WALLETS_UPDATE" in bus._subscribers
    assert "WALLET_COPY_POSITIONS_UPDATE" in bus._subscribers
    assert "LOG_LINE" in bus._subscribers


def test_runtime_status_event_updates_status_text_and_color() -> None:
    panel, fake_dpg, _, _ = _make_panel()
    panel.build()

    panel._on_runtime_status({"state": "RUNNING", "reason": "started", "enabled": True})

    assert "RUNNING" in str(fake_dpg.values["wc_status_text"])
    assert "started" in str(fake_dpg.values["wc_status_text"])
    assert fake_dpg.configured["wc_status_text"]["color"] == (100, 220, 100)
    assert fake_dpg.configured["wc_btn_start"]["enabled"] is False
    assert fake_dpg.configured["wc_btn_stop"]["enabled"] is True


def test_start_stop_callbacks_lock_buttons_and_call_controller() -> None:
    panel, fake_dpg, controller, _ = _make_panel()
    panel.build()

    panel._on_start()
    assert controller.calls[0][0] is True
    assert panel._wc_btn_locked is True
    assert fake_dpg.configured["wc_btn_start"]["enabled"] is False
    assert fake_dpg.configured["wc_btn_stop"]["enabled"] is False

    panel._on_runtime_status({"state": "RUNNING", "reason": "ok", "enabled": True})
    panel._on_stop()
    assert controller.calls[1][0] is False
    assert panel._wc_btn_locked is True


def test_log_line_scope_wallet_copy_only() -> None:
    panel, _, _, _ = _make_panel()
    panel.build()

    panel._on_log_line({"scope": "other", "level": "info", "message": "ignore"})
    panel._on_log_line({"scope": "wallet_copy", "level": "info", "message": "accept"})

    assert len(panel._wc_logs) == 1
    assert "accept" in panel._wc_logs[0][1]


def test_log_filter_info_warning_error() -> None:
    panel, fake_dpg, _, _ = _make_panel()
    panel.build()

    panel._on_log_line({"scope": "wallet_copy", "level": "info", "message": "line info"})
    panel._on_log_line({"scope": "wallet_copy", "level": "warning", "message": "line warning"})
    panel._on_log_line({"scope": "wallet_copy", "level": "error", "message": "line error"})

    panel._set_log_filter("WARNING")
    warning_lines = fake_dpg.parent_texts["wc_log_container"]
    assert len(warning_lines) == 2
    assert "[WARNING]" in warning_lines[0]
    assert "[ERROR]" in warning_lines[1]

    panel._set_log_filter("ERROR")
    error_lines = fake_dpg.parent_texts["wc_log_container"]
    assert len(error_lines) == 1
    assert "[ERROR]" in error_lines[0]

    panel._set_log_filter("INFO")
    info_lines = fake_dpg.parent_texts["wc_log_container"]
    assert len(info_lines) == 3
    assert "[INFO]" in info_lines[0]


def test_wallets_update_replaces_rows() -> None:
    panel, fake_dpg, controller, _ = _make_panel()
    panel.build()

    first_items = [
        {
            "address": "0x1",
            "score": 12.3,
            "win_rate": 0.61,
            "roi_90d": 0.1,
            "total_trades": 20,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        },
        {
            "address": "0x2",
            "score": 10.0,
            "win_rate": 0.5,
            "roi_90d": 0.2,
            "total_trades": 11,
            "tracked": False,
            "disqualified": True,
            "reason": "risk",
        },
    ]
    controller.wallets_snapshot = {
        "items": first_items,
        "wallets": first_items,
        "total": 2,
        "page": 1,
        "page_size": 50,
        "has_more": False,
        "sort": [],
        "filter": {"search": "", "preset": "all"},
    }
    panel._on_wallets_update({"items": []})
    assert fake_dpg.row_counts["wc_wallets_table"] == 2

    second_items = [
        {
            "address": "0x3",
            "score": 9.0,
            "win_rate": 0.4,
            "roi_90d": -0.1,
            "total_trades": 8,
            "tracked": False,
            "disqualified": False,
            "reason": "",
        }
    ]
    controller.wallets_snapshot = {
        "items": second_items,
        "wallets": second_items,
        "total": 1,
        "page": 1,
        "page_size": 50,
        "has_more": False,
        "sort": [],
        "filter": {"search": "", "preset": "all"},
    }
    panel._on_wallets_update({"items": []})
    assert fake_dpg.row_counts["wc_wallets_table"] == 1


def test_wallets_table_renders_roi_30d_and_roi_7d_columns() -> None:
    panel, fake_dpg, controller, _ = _make_panel()
    panel.build()

    items = [
        {
            "address": "0x1",
            "score": 12.3,
            "win_rate": 0.61,
            "roi_90d": 0.2,
            "roi_30d": 0.3,
            "roi_7d": 0.1,
            "total_trades": 20,
            "tracked": True,
            "disqualified": False,
            "reason": "",
        }
    ]
    controller.wallets_snapshot = {
        "items": items,
        "wallets": items,
        "total": 1,
        "page": 1,
        "page_size": 50,
        "has_more": False,
        "sort": [],
        "filter": {"search": "", "preset": "all"},
    }

    panel._on_wallets_update({"items": []})

    cells = fake_dpg.parent_texts["wc_wallets_table"]
    assert "30.00%" in cells
    assert "10.00%" in cells


def test_wallets_sort_roi_30d_toggles_desc_then_asc() -> None:
    panel, _, controller, _ = _make_panel()
    panel.build()
    controller.wallets_query_calls.clear()

    panel._on_wallets_toggle_sort("roi_30d")
    panel._on_wallets_toggle_sort("roi_30d")

    assert len(controller.wallets_query_calls) == 2
    assert controller.wallets_query_calls[0]["sort"][0] == {"column": "roi_30d", "direction": "desc"}
    assert controller.wallets_query_calls[1]["sort"][0] == {"column": "roi_30d", "direction": "asc"}


def test_wallets_sort_arrow_buttons_set_direction() -> None:
    panel, _, controller, _ = _make_panel()
    panel.build()
    controller.wallets_query_calls.clear()

    panel._on_wallets_toggle_sort("roi_90d")
    panel._on_wallets_apply_sort_direction("desc")
    panel._on_wallets_apply_sort_direction("asc")

    assert len(controller.wallets_query_calls) == 2
    assert controller.wallets_query_calls[0]["sort"][0] == {"column": "roi_90d", "direction": "desc"}
    assert controller.wallets_query_calls[1]["sort"][0] == {"column": "roi_90d", "direction": "asc"}


def test_positions_update_replaces_rows() -> None:
    panel, fake_dpg, controller, _ = _make_panel()
    panel.build()

    first_items = [
        {
            "market_id": "m1",
            "side": "YES",
            "stake_usdc": 2.0,
            "wallet": "0xw1",
            "status": "RUNNING",
            "opened_at": "2026-01-01T00:00:00+00:00",
            "closes_at": "2026-01-01T01:00:00+00:00",
            "pnl_usdc": 0.5,
        },
        {
            "market_id": "m2",
            "side": "NO",
            "stake_usdc": 1.0,
            "wallet": "0xw2",
            "status": "STOPPED",
            "opened_at": "2026-01-01T00:00:00+00:00",
            "closes_at": "2026-01-01T02:00:00+00:00",
            "pnl_usdc": -0.2,
        },
    ]
    controller.positions_snapshot = {
        "items": first_items,
        "positions": first_items,
        "total": 2,
        "page": 1,
        "page_size": 50,
        "has_more": False,
        "sort": [],
        "filter": {"search": "", "preset": "all"},
    }
    panel._on_positions_update({"items": []})
    assert fake_dpg.row_counts["wc_positions_table"] == 2

    second_items = [
        {
            "market_id": "m3",
            "side": "YES",
            "stake_usdc": 3.0,
            "wallet": "0xw3",
            "status": "ERROR",
            "opened_at": "2026-01-01T00:00:00+00:00",
            "closes_at": "2026-01-01T03:00:00+00:00",
            "pnl_usdc": 0.0,
        }
    ]
    controller.positions_snapshot = {
        "items": second_items,
        "positions": second_items,
        "total": 1,
        "page": 1,
        "page_size": 50,
        "has_more": False,
        "sort": [],
        "filter": {"search": "", "preset": "all"},
    }
    panel._on_positions_update({"items": []})
    assert fake_dpg.row_counts["wc_positions_table"] == 1
