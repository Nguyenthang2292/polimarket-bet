from __future__ import annotations

from dataclasses import asdict
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

import src.gui.panels.base as base_panel_module
import src.gui.panels.manual_signal as manual_signal_module
from src.gui.event_bus import AppEventBus
from src.manual_signal.models import TimeCheckResult


class _FakeDPG:
    def __init__(self, *, width: int = 640) -> None:
        self.values: dict[str, Any] = {}
        self.configured: dict[str, dict[str, Any]] = {}
        self._width = width

    def does_item_exist(self, _tag: str) -> bool:
        return True

    def set_value(self, tag: str, value: Any) -> None:
        self.values[tag] = value

    def get_value(self, tag: str) -> Any:
        return self.values.get(tag)

    def configure_item(self, tag: str, **kwargs: Any) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def bind_item_theme(self, _tag: str, _theme: str) -> None:
        return None

    def get_item_rect_size(self, _tag: str) -> list[int]:
        return [self._width, 220]


class _FakeRunner:
    def run_in_thread(self, _raw_input: str) -> None:
        return None


def _patch_fake_dpg(monkeypatch, fake_dpg: _FakeDPG) -> None:
    monkeypatch.setattr(manual_signal_module, "dpg", fake_dpg)
    monkeypatch.setattr(base_panel_module, "dpg", fake_dpg)


def test_on_iching_keeps_full_text_and_wraps_to_box_width(monkeypatch) -> None:
    fake_dpg = _FakeDPG(width=700)
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    interpretation = "A" * 2000

    panel._on_iching(
        {
            "verdict": "no",
            "interpretation": interpretation,
        }
    )

    assert fake_dpg.values["ms_iching_verdict"] == "Verdict: NO"
    assert fake_dpg.values["ms_iching_interp"] == interpretation
    assert fake_dpg.configured["ms_iching_verdict"]["color"] == (247, 37, 133)
    assert fake_dpg.configured["ms_iching_interp"]["wrap"] == 676


def test_on_iching_uses_default_wrap_when_box_size_unavailable(monkeypatch) -> None:
    class _NoRectDPG(_FakeDPG):
        def get_item_rect_size(self, _tag: str) -> list[int]:
            raise RuntimeError("not ready")

    fake_dpg = _NoRectDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_iching({"verdict": "yes", "interpretation": "full text"})

    assert fake_dpg.values["ms_iching_verdict"] == "Verdict: YES"
    assert fake_dpg.values["ms_iching_interp"] == "full text"
    assert fake_dpg.configured["ms_iching_verdict"]["color"] == (123, 237, 159)
    assert fake_dpg.configured["ms_iching_interp"]["wrap"] == 400


def test_panel_has_live_scan_method() -> None:
    from src.gui.panels.manual_signal import ManualSignalPanel

    assert hasattr(ManualSignalPanel, "_on_find_live_bets")
    assert hasattr(ManualSignalPanel, "_on_live_scan_result")


def test_panel_subscribes_live_scan_events() -> None:
    from src.gui.panels.manual_signal import ManualSignalPanel

    bus = AppEventBus()
    _ = ManualSignalPanel(bus=bus, runner=MagicMock(), proxy=MagicMock())
    assert "MANUAL_SIGNAL_LIVE_SCAN_RESULT" in bus._subscribers
    assert "MANUAL_SIGNAL_MARKET_LOOKUP" in bus._subscribers


def test_panel_subscribes_time_check_event() -> None:
    bus = AppEventBus()

    _ = manual_signal_module.ManualSignalPanel(bus=bus, runner=MagicMock(), proxy=MagicMock())

    assert "MANUAL_SIGNAL_TIME_CHECK_RESULT" in bus._subscribers


def test_on_analyze_keeps_live_bets_results_until_next_scan(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    class _CaptureRunner:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def run_in_thread(self, raw_input: str) -> None:
            self.calls.append(raw_input)

    runner = _CaptureRunner()
    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=runner)

    fake_dpg.values["ms_match_input"] = "https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06"
    fake_dpg.values["ms_live_bets_status"] = "Found 3 live bets"
    fake_dpg.values["ms_live_bets_log"] = "fetched=10 | returned=3"
    fake_dpg.values["ms_conclusion"] = "CONCLUSION: old"

    panel._on_analyze(None, None)

    assert runner.calls == ["https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06"]
    assert fake_dpg.values["ms_status_text"] == "Analyzing..."
    assert fake_dpg.values["ms_live_bets_status"] == "Found 3 live bets"
    assert fake_dpg.values["ms_live_bets_log"] == "fetched=10 | returned=3"
    assert fake_dpg.values["ms_conclusion"] == "CONCLUSION: --"


def test_on_analyze_rejects_gamma_link(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    class _CaptureRunner:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def run_in_thread(self, raw_input: str) -> None:
            self.calls.append(raw_input)

    runner = _CaptureRunner()
    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=runner)

    fake_dpg.values["ms_match_input"] = "https://gamma-api.polymarket.com/markets/1881444"
    panel._on_analyze(None, None)

    assert runner.calls == []
    assert "valid polymarket.com market link" in fake_dpg.values["ms_status_text"]


def test_on_analyze_does_not_restart_when_runner_busy(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    class _BusyRunner:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def is_running(self) -> bool:
            return True

        def run_in_thread(self, raw_input: str) -> bool:
            self.calls.append(raw_input)
            return True

    runner = _BusyRunner()
    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=runner)

    fake_dpg.values["ms_match_input"] = "https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06"
    fake_dpg.values["ms_live_bets_status"] = "Found 3 live bets"
    fake_dpg.values["ms_live_bets_log"] = "fetched=10 | returned=3"

    panel._on_analyze(None, None)

    assert runner.calls == []
    assert fake_dpg.values["ms_status_text"] == "Analysis already running..."
    assert fake_dpg.values["ms_live_bets_status"] == "Found 3 live bets"
    assert fake_dpg.values["ms_live_bets_log"] == "fetched=10 | returned=3"


def test_on_check_time_shows_error_when_input_empty(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())

    panel._on_check_time(None, None)

    assert fake_dpg.configured["ms_time_check_result_box"]["show"] is True
    assert fake_dpg.configured["ms_time_check_error"]["show"] is True
    assert "Vui long nhap link Polymarket" in fake_dpg.values["ms_time_check_error"]


def test_on_check_time_rejects_gamma_link(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    fake_dpg.values["ms_match_input"] = "https://gamma-api.polymarket.com/markets/1881444"

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_check_time(None, None)

    assert fake_dpg.configured["ms_time_check_result_box"]["show"] is True
    assert fake_dpg.configured["ms_time_check_error"]["show"] is True
    assert "Link khong hop le" in fake_dpg.values["ms_time_check_error"]


def test_on_check_time_disables_button_and_starts_worker(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    fake_dpg.values["ms_match_input"] = "https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06"

    captured: dict[str, Any] = {}

    class _CaptureThread:
        def __init__(self, target: Any, args: tuple[Any, ...] | None = None, **_kwargs: Any) -> None:
            captured["target"] = target
            captured["args"] = args or ()

        def start(self) -> None:
            captured["started"] = True

    monkeypatch.setattr(manual_signal_module.threading, "Thread", _CaptureThread)

    panel = manual_signal_module.ManualSignalPanel(
        bus=AppEventBus(),
        runner=_FakeRunner(),
        time_checker=MagicMock(),
    )
    panel._on_check_time(None, None)

    assert fake_dpg.configured["ms_time_check_btn"]["enabled"] is False
    assert fake_dpg.configured["ms_time_check_btn"]["label"] == "Checking..."
    assert fake_dpg.configured["ms_time_check_result_box"]["show"] is False
    assert captured["target"] == panel._run_time_check
    assert captured["args"] == ("https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06",)
    assert captured["started"] is True


def test_run_time_check_publishes_success_payload(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    bus = AppEventBus()
    expected = TimeCheckResult(
        match_input="Team Home vs Team Away / League",
        found=True,
        period="2nd Half",
        minutes_remaining=30,
        match_confidence=0.9,
        polymarket_confirmed=True,
        polymarket_market_id="mkt-1",
        error=None,
    )
    time_checker = MagicMock()
    time_checker.check = AsyncMock(return_value=expected)

    panel = manual_signal_module.ManualSignalPanel(bus=bus, runner=_FakeRunner(), time_checker=time_checker)
    panel._run_time_check("Team Home vs Team Away / League")

    event_type, payload = bus._queue.get_nowait()
    assert event_type == "MANUAL_SIGNAL_TIME_CHECK_RESULT"
    assert payload == asdict(expected)


def test_on_time_check_result_updates_success_ui(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_time_check_result(
        {
            "match_input": "Team Home vs Team Away / League",
            "found": True,
            "period": "2nd Half",
            "minutes_remaining": 30,
            "match_confidence": 0.85,
            "polymarket_confirmed": True,
            "polymarket_market_id": "mkt-1",
            "error": None,
        }
    )

    assert fake_dpg.configured["ms_time_check_btn"]["enabled"] is True
    assert fake_dpg.configured["ms_time_check_btn"]["label"] == "Check Time Left"
    assert fake_dpg.configured["ms_time_check_result_box"]["show"] is True
    assert fake_dpg.values["ms_time_check_period"] == "Period: 2nd Half"
    assert fake_dpg.values["ms_time_check_minutes"] == "Minutes remaining: 30 min"
    assert fake_dpg.values["ms_time_check_confidence"] == "Match confidence: 85%"
    assert fake_dpg.configured["ms_time_check_error"]["show"] is False


def test_on_time_check_result_updates_error_ui(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_time_check_result(
        {
            "match_input": "Team Home vs Team Away / League",
            "found": False,
            "period": None,
            "minutes_remaining": None,
            "match_confidence": 0.0,
            "polymarket_confirmed": False,
            "polymarket_market_id": None,
            "error": "Khong tim thay tran dau dang dien ra",
        }
    )

    assert fake_dpg.configured["ms_time_check_result_box"]["show"] is True
    assert fake_dpg.configured["ms_time_check_error"]["show"] is True
    assert "Khong tim thay tran dau dang dien ra" in fake_dpg.values["ms_time_check_error"]


def test_reset_display_resets_time_check_section(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._reset_display()

    assert fake_dpg.configured["ms_time_check_result_box"]["show"] is False
    assert fake_dpg.configured["ms_time_check_btn"]["enabled"] is True
    assert fake_dpg.configured["ms_time_check_btn"]["label"] == "Check Time Left"


def test_live_scan_result_shows_diagnostics_when_empty(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_live_scan_result(
        {
            "candidates": [],
            "diagnostics": {
                "fetched": 12,
                "binary": 8,
                "elapsed_pass": 2,
                "momentum_pass": 0,
                "non_match_winner": 1,
                "returned": 0,
                "min_elapsed_pct": 0.6,
                "min_momentum": 0.6,
            },
        }
    )

    assert fake_dpg.values["ms_live_bets_status"] == "No suitable live bets found"
    assert "fetched=12" in fake_dpg.values["ms_live_bets_log"]
    assert "momentum_pass=0" in fake_dpg.values["ms_live_bets_log"]
    assert "non_match_winner=1" in fake_dpg.values["ms_live_bets_log"]


def test_live_scan_result_shows_error_details(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_live_scan_result(
        {
            "candidates": [],
            "diagnostics": {
                "fetch_error": "RuntimeError: network down",
            },
        }
    )

    assert fake_dpg.values["ms_live_bets_status"] == "Live scan failed"
    assert "network down" in fake_dpg.values["ms_live_bets_log"]


def test_read_live_scan_thresholds_clamps_values(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    fake_dpg.values["ms_live_bets_min_elapsed_pct_input"] = 130
    fake_dpg.values["ms_live_bets_max_elapsed_pct_input"] = -5
    fake_dpg.values["ms_live_bets_min_momentum_pct_input"] = 130
    fake_dpg.values["ms_live_bets_max_momentum_pct_input"] = -5

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    min_elapsed, max_elapsed, min_momentum, max_momentum, momentum_enabled = panel._read_live_scan_thresholds()

    assert min_elapsed == 0.0
    assert max_elapsed == 1.0
    assert min_momentum == 0.0
    assert max_momentum == 1.0
    assert momentum_enabled is True
    assert fake_dpg.values["ms_live_bets_min_elapsed_pct_input"] == 0.0
    assert fake_dpg.values["ms_live_bets_max_elapsed_pct_input"] == 100.0
    assert fake_dpg.values["ms_live_bets_min_momentum_pct_input"] == 0.0
    assert fake_dpg.values["ms_live_bets_max_momentum_pct_input"] == 100.0


def test_on_find_live_bets_uses_gui_thresholds(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    fake_dpg.values["ms_live_bets_min_elapsed_pct_input"] = 70.0
    fake_dpg.values["ms_live_bets_max_elapsed_pct_input"] = 92.0
    fake_dpg.values["ms_live_bets_momentum_enabled"] = True
    fake_dpg.values["ms_live_bets_min_momentum_pct_input"] = 35.0
    fake_dpg.values["ms_live_bets_max_momentum_pct_input"] = 65.0

    captured: dict[str, Any] = {}

    class _CaptureThread:
        def __init__(self, target: Any, kwargs: dict[str, Any] | None = None, **_unused: Any) -> None:
            captured["target"] = target
            captured["kwargs"] = kwargs or {}

        def start(self) -> None:
            captured["started"] = True

    monkeypatch.setattr(manual_signal_module.threading, "Thread", _CaptureThread)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_find_live_bets()

    assert captured.get("started") is True
    assert captured.get("target") == panel._run_live_scan
    kwargs = captured.get("kwargs", {})
    assert kwargs["min_elapsed_pct"] == pytest.approx(0.70)
    assert kwargs["max_elapsed_pct"] == pytest.approx(0.92)
    assert kwargs["min_momentum"] == pytest.approx(0.35)
    assert kwargs["max_momentum"] == pytest.approx(0.65)
    assert "elapsed in [70%, 92%]" in fake_dpg.values["ms_live_bets_log"]
    assert "momentum in [35%, 65%]" in fake_dpg.values["ms_live_bets_log"]


def test_read_live_scan_thresholds_disables_momentum_filter(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    fake_dpg.values["ms_live_bets_min_elapsed_pct_input"] = 20.0
    fake_dpg.values["ms_live_bets_max_elapsed_pct_input"] = 60.0
    fake_dpg.values["ms_live_bets_momentum_enabled"] = False
    fake_dpg.values["ms_live_bets_min_momentum_pct_input"] = 35.0
    fake_dpg.values["ms_live_bets_max_momentum_pct_input"] = 65.0

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    min_elapsed, max_elapsed, min_momentum, max_momentum, momentum_enabled = panel._read_live_scan_thresholds()

    assert min_elapsed == pytest.approx(0.20)
    assert max_elapsed == pytest.approx(0.60)
    assert min_momentum == pytest.approx(0.0)
    assert max_momentum == pytest.approx(1.0)
    assert momentum_enabled is False
    assert fake_dpg.configured["ms_live_bets_min_momentum_pct_input"]["enabled"] is False
    assert fake_dpg.configured["ms_live_bets_max_momentum_pct_input"]["enabled"] is False


def test_on_find_live_bets_disables_momentum_in_scan_kwargs(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)
    fake_dpg.values["ms_live_bets_min_elapsed_pct_input"] = 20.0
    fake_dpg.values["ms_live_bets_max_elapsed_pct_input"] = 60.0
    fake_dpg.values["ms_live_bets_momentum_enabled"] = False
    fake_dpg.values["ms_live_bets_min_momentum_pct_input"] = 35.0
    fake_dpg.values["ms_live_bets_max_momentum_pct_input"] = 65.0

    captured: dict[str, Any] = {}

    class _CaptureThread:
        def __init__(self, target: Any, kwargs: dict[str, Any] | None = None, **_unused: Any) -> None:
            captured["target"] = target
            captured["kwargs"] = kwargs or {}

        def start(self) -> None:
            captured["started"] = True

    monkeypatch.setattr(manual_signal_module.threading, "Thread", _CaptureThread)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_find_live_bets()

    kwargs = captured.get("kwargs", {})
    assert kwargs["min_momentum"] == pytest.approx(0.0)
    assert kwargs["max_momentum"] == pytest.approx(1.0)
    assert "momentum disabled" in fake_dpg.values["ms_live_bets_log"]


def test_run_live_scan_passes_thresholds_to_scanner(monkeypatch) -> None:
    fake_dpg = _FakeDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    scanner = MagicMock()
    scanner.scan_with_diagnostics = AsyncMock(
        return_value=(
            [],
            {
                "fetched": 0,
                "binary": 0,
                "elapsed_pass": 0,
                "momentum_pass": 0,
                "returned": 0,
                "min_elapsed_pct": 0.73,
                "max_elapsed_pct": 0.96,
                "min_momentum": 0.68,
                "max_momentum": 0.82,
                "fetch_error": None,
            },
        )
    )

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner(), scanner=scanner)
    panel._run_live_scan(min_elapsed_pct=0.73, max_elapsed_pct=0.96, min_momentum=0.68, max_momentum=0.82)

    scanner.scan_with_diagnostics.assert_awaited_once_with(
        min_elapsed_pct=0.73,
        max_elapsed_pct=0.96,
        min_momentum=0.68,
        max_momentum=0.82,
    )


def test_format_live_scan_diagnostics_includes_source_breakdown() -> None:
    text = manual_signal_module.ManualSignalPanel._format_live_scan_diagnostics(
        {
            "external_provider": "gemini_search -> sportradar",
            "external_source_by_market": {
                "mkt-1": "gemini_search",
                "mkt-2": "sportradar",
                "mkt-3": "gemini_search",
            },
            "returned": 2,
        }
    )

    assert "source_breakdown=gemini_search:2,sportradar:1" in text


def test_build_live_bet_label_includes_verification_source() -> None:
    label = manual_signal_module.ManualSignalPanel._build_live_bet_label(
        sport="TENNIS",
        market_id="mkt-1",
        teams_label="Tomas Barrios vs Iker Velasco",
        momentum_label="Iker Velasco 86%",
        elapsed_pct=0.81,
        verification_source="gemini_search",
    )

    assert "[TENNIS #mkt-1]" in label
    assert "verified: gemini_search" in label


def test_verification_source_theme_mapping() -> None:
    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())

    assert panel._verification_source_theme("gemini_search") == "ms_live_verified_theme_gemini"
    assert panel._verification_source_theme("sportradar") == "ms_live_verified_theme_sportradar"
    assert panel._verification_source_theme("unknown_provider") == "ms_live_verified_theme_default"
    assert panel._verification_source_theme(None) == "ms_live_verified_theme_default"


def test_format_live_verification_details_groups_markets_by_provider() -> None:
    details = manual_signal_module.ManualSignalPanel._format_live_verification_details(
        candidates_raw=[
            {
                "market_id": "1880944",
                "question": "Map Handicap: FaZe (-1.5) vs BIG (+1.5)",
            },
            {
                "market_id": "1872295",
                "question": "Tomas Barrios vs Iker Velasco",
            },
        ],
        diagnostics={
            "external_source_by_market": {
                "1880944": "gemini_search",
                "1872295": "sportradar",
            }
        },
    )

    assert "verified_markets:" in details
    assert "gemini_search -> 1880944: Map Handicap: FaZe (-1.5) vs BIG (+1.5)" in details
    assert "sportradar -> 1872295: Tomas Barrios vs Iker Velasco" in details
