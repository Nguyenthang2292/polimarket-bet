from __future__ import annotations

import importlib
import sys
import types
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace


class _Ctx:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeDPG:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.configured: dict[str, dict[str, object]] = {}
        self.shown: list[str] = []
        self.hidden: list[str] = []
        self.created_tables: list[str] = []
        self.table_rows: dict[str, int] = {}
        self.deleted: list[tuple[str, bool, int | None]] = []

    def set_value(self, tag: str, value: object) -> None:
        self.values[tag] = value

    def get_value(self, tag: str) -> object:
        return self.values.get(tag, "")

    def configure_item(self, tag: str, **kwargs: object) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def show_item(self, tag: str) -> None:
        self.shown.append(tag)

    def hide_item(self, tag: str) -> None:
        self.hidden.append(tag)

    def does_item_exist(self, tag: str) -> bool:
        return True

    def delete_item(self, tag: str, children_only: bool = False, slot: int | None = None) -> None:
        self.deleted.append((tag, children_only, slot))
        if children_only:
            self.table_rows[tag] = 0

    def add_text(self, text: str = "", tag: str | None = None, **kwargs: object):
        if tag is not None:
            self.values[tag] = text
        return None

    def add_separator(self, **kwargs: object) -> None:
        return None

    def add_spacer(self, **kwargs: object) -> None:
        return None

    def add_button(self, **kwargs: object) -> None:
        return None

    def add_input_text(self, tag: str | None = None, default_value: str = "", **kwargs: object) -> None:
        if tag is not None:
            self.values[tag] = default_value

    def add_table_column(self, **kwargs: object) -> None:
        return None

    def child_window(self, **kwargs: object) -> _Ctx:
        return _Ctx()

    def group(self, **kwargs: object) -> _Ctx:
        return _Ctx()

    def window(self, **kwargs: object) -> _Ctx:
        return _Ctx()

    def table(self, tag: str | None = None, **kwargs: object) -> _Ctx:
        if tag is not None and tag not in self.created_tables:
            self.created_tables.append(tag)
        return _Ctx()

    def table_row(self, parent: str | None = None, **kwargs: object) -> _Ctx:
        if parent is not None:
            self.table_rows[parent] = self.table_rows.get(parent, 0) + 1
        return _Ctx()


def _install_dpg_stub() -> None:
    sys.modules["dearpygui"] = types.ModuleType("dearpygui")
    sys.modules["dearpygui.dearpygui"] = types.ModuleType("dearpygui.dearpygui")


def _load_module():
    _install_dpg_stub()
    return importlib.import_module("src.gui.panels.paper")


def _make_panel(enabled: bool = True):
    module = _load_module()
    fake_dpg = FakeDPG()
    setattr(module, "dpg", fake_dpg)
    base_module = importlib.import_module("src.gui.panels.base")
    setattr(base_module, "dpg", fake_dpg)
    module.settings.paper_mode = enabled
    panel = module.PaperPanel(
        module.AppEventBus(),
        repository=None,
        session_manager=None,
        replay_engine=None,
        enabled=enabled,
    )
    return module, panel, fake_dpg


def _sample_session() -> dict[str, object]:
    return {
        "starting_bankroll": 1000,
        "current_bankroll": 1125.5,
        "total_trades": 7,
        "wins": 5,
        "losses": 2,
        "win_rate": 5 / 7,
        "total_pnl": 125.5,
        "profit_factor": 2.4,
        "sharpe_ratio": 1.3,
        "max_drawdown": 0.08,
        "session_id": "session-1",
    }


def _sample_open_position() -> dict[str, object]:
    return {
        "market_id": "market-open",
        "side": "YES",
        "entry_price": 0.42,
        "stake_usdc": 15.0,
        "current_price": 0.55,
        "unrealized_pnl": 1.95,
        "opened_at": (datetime.now(timezone.utc) - timedelta(minutes=42)).isoformat(),
    }


def _sample_closed_position() -> dict[str, object]:
    return {
        "market_id": "market-closed",
        "side": "NO",
        "entry_price": 0.61,
        "exit_price": 0.44,
        "pnl_realized": 2.8,
        "resolve_outcome": "NO",
        "opened_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }


def test_build_creates_paper_monitoring_sections() -> None:
    module, panel, fake_dpg = _make_panel(enabled=True)

    panel.build()

    assert fake_dpg.values["paper_engine_status"] == "RUNNING"
    assert fake_dpg.values["paper_api_grok_status"] == "IDLE"
    assert fake_dpg.values["paper_api_gemini_status"] == "IDLE"
    assert fake_dpg.values["paper_signal_market"] == "-"
    assert fake_dpg.values["paper_signal_reasons"] == "-"
    assert fake_dpg.values["paper_logs_panel"] == ""
    assert "paper_latest_signals_table" in fake_dpg.created_tables
    assert fake_dpg.table_rows.get("paper_latest_signals_table", 0) == 0


def test_paper_status_and_api_status_update_badges() -> None:
    module, panel, fake_dpg = _make_panel(enabled=True)
    panel.build()

    panel._on_paper_status({"engine_state": "STOPPED", "scan_state": "IDLE"})
    panel._on_paper_api_status({"api": "grok", "status": "RUNNING"})
    panel._on_paper_api_status({"api": "gemini", "status": "ERROR", "message": "timeout"})

    assert fake_dpg.values["paper_engine_status"] == "STOPPED"
    assert fake_dpg.values["paper_scan_state"] == "IDLE"
    assert fake_dpg.values["paper_api_grok_status"] == "RUNNING"
    assert fake_dpg.values["paper_api_gemini_status"] == "ERROR"
    assert panel._api_status["gemini"]["message"] == "timeout"


def test_scope_specific_status_events_do_not_cross_update_engine_and_scan() -> None:
    module, panel, fake_dpg = _make_panel(enabled=True)
    panel.build()

    panel._on_paper_status({"scope": "engine", "state": "RUNNING"})
    panel._on_paper_status({"scope": "scan", "state": "SCANNING"})

    assert fake_dpg.values["paper_engine_status"] == "RUNNING"
    assert fake_dpg.values["paper_scan_state"] == "SCANNING"

    panel._on_paper_status({"scope": "scan", "state": "IDLE"})

    assert fake_dpg.values["paper_engine_status"] == "RUNNING"
    assert fake_dpg.values["paper_scan_state"] == "IDLE"


def test_signal_event_updates_current_detail_and_caps_history() -> None:
    module, panel, fake_dpg = _make_panel(enabled=True)
    panel.build()

    for idx in range(21):
        panel._on_paper_signal_event(
            {
                "market_id": f"market-{idx}",
                "phase": "DECIDED",
                "action": "ENTER" if idx % 2 == 0 else "SKIP",
                "confidence_score": 0.5 + idx / 100,
                "agreement_ratio": 0.6 + idx / 100,
                "source_quality": 0.7,
                "profile": "BALANCED",
                "reasons": [f"reason-{idx}", "source quality ok"],
                "summary": f"summary-{idx}",
                "timestamp": f"2026-03-28T12:{idx:02d}:00Z",
            }
        )

    assert len(panel._latest_signals) == 20
    assert panel._latest_signals[0]["market_id"] == "market-1"
    assert panel._current_signal["market_id"] == "market-20"
    assert fake_dpg.values["paper_signal_market"] == "market-20"
    assert fake_dpg.values["paper_signal_action"] == "ENTER"
    assert "reason-20" in str(fake_dpg.values["paper_signal_reasons"])
    assert fake_dpg.table_rows["paper_latest_signals_table"] == 20


def test_paper_logs_keep_latest_20_lines() -> None:
    module, panel, fake_dpg = _make_panel(enabled=True)
    panel.build()

    for idx in range(21):
        panel._on_paper_log_line(
            {
                "level": "info",
                "message": f"paper log {idx}",
                "scope": "paper",
                "paper_mode": True,
            }
        )

    assert len(panel._paper_logs) == 20
    assert panel._paper_logs[0]["message"] == "paper log 1"
    assert "paper log 1" in str(fake_dpg.values["paper_logs_panel"])
    assert "paper log 20" in str(fake_dpg.values["paper_logs_panel"])


def test_general_log_lines_only_render_when_marked_paper() -> None:
    module, panel, fake_dpg = _make_panel(enabled=True)
    panel.build()

    panel._on_log_line({"message": "ignore me", "paper_mode": False})
    assert panel._paper_logs == []

    panel._on_log_line({"message": "paper only", "level": "warning", "paper_mode": True})
    assert panel._paper_logs[-1]["message"] == "paper only"
    assert "paper only" in str(fake_dpg.values["paper_logs_panel"])


def test_paper_data_updated_still_renders_existing_sections() -> None:
    module, panel, fake_dpg = _make_panel(enabled=True)
    panel.build()
    panel._cached_closed_positions = [_sample_closed_position()]

    panel._on_paper_data_updated(
        {
            "session": _sample_session(),
            "open_positions": [_sample_open_position()],
        }
    )

    assert "Starting: 1000.00 USDC" in str(fake_dpg.values["paper_session_info"])
    assert fake_dpg.table_rows["paper_open_table"] == 1
    assert fake_dpg.table_rows["paper_closed_table"] == 1
