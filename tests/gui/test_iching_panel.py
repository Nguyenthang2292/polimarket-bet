from __future__ import annotations

import os
from typing import Any, Literal, cast

import pytest

# Ensure settings-backed panel package imports do not fail during test collection.
os.environ.setdefault("POLYMARKET_PRIVATE_KEY", "0xdeadbeef")
os.environ.setdefault("POLYMARKET_FUNDER_ADDRESS", "0xfunder")
os.environ.setdefault("POLYMARKET_API_KEY", "test-api-key")
os.environ.setdefault("POLYMARKET_API_SECRET", "test-secret")
os.environ.setdefault("POLYMARKET_API_PASSPHRASE", "test-pass")
os.environ.setdefault("GROK_API_KEY", "test-grok-key")

import src.gui.panels.base as base_panel_module
import src.gui.panels.iching as iching_module
from src.gui.event_bus import AppEventBus


class _FakeDPG:
    mvTable_SizingStretchProp = 0

    class _Ctx:
        def __enter__(self) -> "_FakeDPG._Ctx":
            return self

        def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> Literal[False]:
            return False

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.configured: dict[str, dict[str, Any]] = {}
        self.created: dict[str, dict[str, Any]] = {}

    def does_item_exist(self, _tag: str) -> bool:
        return True

    def set_value(self, tag: str, value: Any) -> None:
        self.values[tag] = value

    def get_value(self, tag: str) -> Any:
        return self.values.get(tag)

    def configure_item(self, tag: str, **kwargs: Any) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def add_dynamic_texture(self, _w: int, _h: int, _data: Any, tag: str) -> None:
        self.values[tag] = "texture"

    def add_input_text(self, *args: Any, **kwargs: Any) -> None:
        tag = kwargs.get("tag")
        if tag is not None:
            self.created[str(tag)] = dict(kwargs)
            self.values.setdefault(tag, kwargs.get("default_value", ""))

    def add_checkbox(self, *args: Any, **kwargs: Any) -> None:
        tag = kwargs.get("tag")
        if tag is not None:
            self.created[str(tag)] = dict(kwargs)
            self.values.setdefault(tag, kwargs.get("default_value", False))

    def add_button(self, *args: Any, **kwargs: Any) -> None:
        tag = kwargs.get("tag")
        if tag is not None:
            self.created[str(tag)] = dict(kwargs)
            self.values.setdefault(tag, kwargs.get("label", ""))

    def add_text(self, *args: Any, **kwargs: Any) -> None:
        tag = kwargs.get("tag")
        if tag is not None:
            self.created[str(tag)] = dict(kwargs)
            default = args[0] if args else kwargs.get("default_value", "")
            self.values.setdefault(tag, default)

    def add_spacer(self, *args: Any, **kwargs: Any) -> None:
        return None

    def add_separator(self, *args: Any, **kwargs: Any) -> None:
        return None

    def add_table_column(self, *args: Any, **kwargs: Any) -> None:
        return None

    def add_image(self, *args: Any, **kwargs: Any) -> None:
        return None

    def bind_item_theme(self, *args: Any, **kwargs: Any) -> None:
        return None

    def group(self, *args: Any, **kwargs: Any) -> "_FakeDPG._Ctx":
        return _FakeDPG._Ctx()

    def child_window(self, *args: Any, **kwargs: Any) -> "_FakeDPG._Ctx":
        return _FakeDPG._Ctx()

    def table(self, *args: Any, **kwargs: Any) -> "_FakeDPG._Ctx":
        return _FakeDPG._Ctx()

    def table_row(self, *args: Any, **kwargs: Any) -> "_FakeDPG._Ctx":
        return _FakeDPG._Ctx()

    def table_cell(self, *args: Any, **kwargs: Any) -> "_FakeDPG._Ctx":
        return _FakeDPG._Ctx()

    def texture_registry(self, *args: Any, **kwargs: Any) -> "_FakeDPG._Ctx":
        return _FakeDPG._Ctx()


def _patch_fake_dpg(monkeypatch: pytest.MonkeyPatch, fake_dpg: _FakeDPG) -> None:
    monkeypatch.setattr(iching_module, "dpg", fake_dpg)
    monkeypatch.setattr(base_panel_module, "dpg", fake_dpg)


def test_panel_build_smoke(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel.build()

    assert fake_dpg.values["iq_match_status"] == "Status: Chua co tran"


def test_fetch_button_enabled_when_link_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    fake_dpg.values["iq_link_input"] = ""

    panel._update_fetch_button_state()

    assert fake_dpg.configured["iq_fetch_btn"]["enabled"] is True


def test_fetch_button_enabled_while_fetching(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    panel._is_fetching_market = True

    panel._update_fetch_button_state()

    assert fake_dpg.configured["iq_fetch_btn"]["enabled"] is True


def test_team_checkbox_mutex_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    panel._home_team = "Home"
    panel._away_team = "Away"

    fake_dpg.values["iq_team_home"] = True
    fake_dpg.values["iq_team_away"] = True
    panel._on_home_team_toggled(None, None)

    assert fake_dpg.values["iq_team_away"] is False
    assert fake_dpg.configured["iq_team_away"]["enabled"] is False

    fake_dpg.values["iq_team_home"] = False
    fake_dpg.values["iq_team_away"] = False
    panel._on_home_team_toggled(None, None)
    assert fake_dpg.configured["iq_team_away"]["enabled"] is True


def test_an_que_without_link_still_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    started: dict[str, bool] = {"value": False}

    class _Thread:
        def __init__(self, target: Any, daemon: bool = False) -> None:
            self._target = target
            self._daemon = daemon

        def start(self) -> None:
            started["value"] = True

    monkeypatch.setattr(iching_module.threading, "Thread", _Thread)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel._on_an_que_clicked(None, None)

    assert started["value"] is True


def test_match_context_format_when_team_selected() -> None:
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    panel._home_team = "Man City"
    panel._away_team = "Real Madrid"
    panel._selected_team = "Man City"

    context = panel._build_match_context()

    assert context == "Tran: Man City vs Real Madrid. Doi phan tich: Man City."


def test_rag_columns_independent_error_render(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel._on_model_result(
        {
            "model": "gemini",
            "error": None,
            "final_interpretation": "gemini text",
            "verdict": "YES",
        }
    )
    panel._on_model_result(
        {
            "model": "grok",
            "error": "timeout",
            "final_interpretation": "",
            "verdict": "UNKNOWN",
        }
    )

    assert fake_dpg.values["iq_gemini_text"] == "gemini text"
    assert fake_dpg.values["iq_gemini_verdict"] == "NEN DAT CUOC"
    assert "timeout" in str(fake_dpg.values["iq_grok_text"])
    assert fake_dpg.values["iq_grok_verdict"] == "KHONG XAC DINH"


def test_verdict_color_mapping_yes_no_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel._render_verdict("gemini", "YES")
    assert fake_dpg.values["iq_gemini_verdict"] == "NEN DAT CUOC"
    assert fake_dpg.configured["iq_gemini_verdict"]["color"] == (60, 220, 100)

    panel._render_verdict("gemini", "NO")
    assert fake_dpg.values["iq_gemini_verdict"] == "KHONG NEN DAT CUOC"
    assert fake_dpg.configured["iq_gemini_verdict"]["color"] == (255, 80, 80)

    panel._render_verdict("gemini", "UNKNOWN")
    assert fake_dpg.values["iq_gemini_verdict"] == "KHONG XAC DINH"
    assert fake_dpg.configured["iq_gemini_verdict"]["color"] == (255, 215, 0)


def test_sections_hidden_until_first_run(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel.build()

    assert fake_dpg.configured["iq_hexagram_section"]["show"] is False
    assert fake_dpg.configured["iq_rag_section"]["show"] is False


def test_wa_toggle_default_off(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel.build()

    assert fake_dpg.values["iq_wa_toggle"] is False


def test_wa_section_hidden_when_toggle_off(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel.build()

    assert fake_dpg.configured["iq_wa_section"]["show"] is False


def test_wa_toggle_disabled_when_runner_none(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)

    panel.build()

    assert fake_dpg.created["iq_wa_toggle"]["enabled"] is False


def test_an_que_triggers_wa_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    called: dict[str, Any] = {"count": 0, "home": "", "away": "", "league": ""}

    class _Runner:
        def run_in_thread(self, home_team: str, away_team: str, league: str = "") -> bool:
            called["count"] += 1
            called["home"] = home_team
            called["away"] = away_team
            called["league"] = league
            return True

    class _Thread:
        def __init__(self, target: Any, daemon: bool = False) -> None:
            self._target = target
            self._daemon = daemon

        def start(self) -> None:
            return None

    monkeypatch.setattr(iching_module.threading, "Thread", _Thread)
    panel = iching_module.IChingPanel(
        bus=AppEventBus(),
        gemini_client=None,
        grok_client=None,
        wa_runner=cast(Any, _Runner()),
    )
    panel._home_team = "Home"
    panel._away_team = "Away"
    panel._league = "League"
    panel._wa_enabled = True

    panel._on_an_que_clicked(None, None)

    assert called == {"count": 1, "home": "Home", "away": "Away", "league": "League"}


def test_an_que_with_wa_enabled_without_match_does_not_start_wa(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    called: dict[str, int] = {"count": 0}

    class _Runner:
        def run_in_thread(self, home_team: str, away_team: str, league: str = "") -> bool:
            called["count"] += 1
            return True

    class _Thread:
        def __init__(self, target: Any, daemon: bool = False) -> None:
            self._target = target
            self._daemon = daemon

        def start(self) -> None:
            return None

    monkeypatch.setattr(iching_module.threading, "Thread", _Thread)
    panel = iching_module.IChingPanel(
        bus=AppEventBus(),
        gemini_client=None,
        grok_client=None,
        wa_runner=cast(Any, _Runner()),
    )
    panel._wa_enabled = True

    panel._on_an_que_clicked(None, None)

    assert called["count"] == 0


def test_an_que_ignores_duplicate_click_while_analyzing(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    called: dict[str, int] = {"count": 0}

    class _Runner:
        def run_in_thread(self, home_team: str, away_team: str, league: str = "") -> bool:
            called["count"] += 1
            return True

    panel = iching_module.IChingPanel(
        bus=AppEventBus(),
        gemini_client=None,
        grok_client=None,
        wa_runner=cast(Any, _Runner()),
    )
    panel._wa_enabled = True
    panel._home_team = "Home"
    panel._away_team = "Away"
    panel._is_analyzing = True

    panel._on_an_que_clicked(None, None)

    assert called["count"] == 0


def test_wa_prediction_does_not_finish_iching_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    panel.build()
    panel._is_analyzing = True
    panel._is_wa_running = True

    panel._on_wa_prediction(
        {
            "recommended_team": "Team A",
            "weighted_score": 0.74,
            "sources_agreement": "majority",
        }
    )

    assert panel._is_analyzing is True
    assert panel._is_wa_running is False


def test_iching_finished_does_not_stop_wa_if_still_running(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    panel._is_analyzing = True
    panel._is_wa_running = True

    panel._on_analysis_finished(None)

    assert panel._is_analyzing is False
    assert panel._is_wa_running is True


def test_wa_source_cards_update_progressively(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    panel.build()

    panel._on_wa_started({})
    panel._on_wa_source_done(
        {
            "source": "grok",
            "predicted_winner": "Team A",
            "confidence": 0.72,
            "error": None,
        }
    )

    assert fake_dpg.values["iq_wa_grok_winner"] == "Winner: Team A"
    assert fake_dpg.values["iq_wa_grok_conf"] == "Confidence: 72%"
    assert fake_dpg.values["iq_wa_grok_status"] == "Status: Done"


def test_wa_error_rendered_without_breaking_iching(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    panel = iching_module.IChingPanel(bus=AppEventBus(), gemini_client=None, grok_client=None)
    panel.build()
    panel._is_analyzing = True
    panel._is_wa_running = True

    panel._on_wa_error({"error": "timeout"})

    assert panel._is_analyzing is True
    assert panel._is_wa_running is False
    assert "timeout" in str(fake_dpg.values["iq_wa_status"])
