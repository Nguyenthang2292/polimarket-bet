from __future__ import annotations

import logging

from rich.console import Console

from src.multi_agent.debug_recorder import DebugEventRecorder, DebugFilterState
from src.multi_agent.debug_render import CliLogHandler, ColorLogBridge, RichLiveLogHandler


class _FakeLive:
    def __init__(self) -> None:
        self.console = Console(record=True, width=120)


def _record(level: int, msg: str, logger_name: str = "multi_agent.sniper") -> logging.LogRecord:
    return logging.LogRecord(
        name=logger_name,
        level=level,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=(),
        exc_info=None,
    )


def test_rich_live_log_handler_records_without_direct_console_print() -> None:
    live = _FakeLive()
    recorder = DebugEventRecorder()
    state = DebugFilterState()
    handler = RichLiveLogHandler(live=live, recorder=recorder, filter_state=state)

    handler.emit(_record(logging.INFO, "raw_signal agent=sniper market=m1 direction=YES confidence=0.9"))

    output = live.console.export_text()
    assert output.strip() == ""
    snapshot = recorder.snapshot()
    assert snapshot["logs"]
    assert snapshot["signals"]


def test_rich_live_log_handler_respects_log_frozen() -> None:
    live = _FakeLive()
    recorder = DebugEventRecorder()
    state = DebugFilterState(log_frozen=True)
    handler = RichLiveLogHandler(live=live, recorder=recorder, filter_state=state)

    handler.emit(_record(logging.INFO, "raw_signal agent=sniper market=m1 direction=YES confidence=0.9"))

    output = live.console.export_text()
    assert output.strip() == ""
    # recorder still receives log for dashboard state
    assert recorder.snapshot()["logs"]


def test_rich_live_log_handler_suppresses_immediate_print_for_scan_noise() -> None:
    live = _FakeLive()
    recorder = DebugEventRecorder()
    state = DebugFilterState()
    handler = RichLiveLogHandler(live=live, recorder=recorder, filter_state=state)

    handler.emit(
        _record(
            logging.INFO,
            "market_candidate_skip agent=sniper market=m1 reason=low_liquidity",
            logger_name="multi_agent.providers.sniper_signal_provider",
        )
    )

    output = live.console.export_text()
    assert output.strip() == ""
    snapshot = recorder.snapshot()
    assert snapshot["logs"]


def test_rich_live_log_handler_warning_stays_in_snapshot_only() -> None:
    live = _FakeLive()
    recorder = DebugEventRecorder()
    state = DebugFilterState()
    handler = RichLiveLogHandler(live=live, recorder=recorder, filter_state=state)

    handler.emit(
        _record(
            logging.WARNING,
            "overlap_provider_candidate_fetch_timeout provider=NewsMarketProvider timeout=10.0s",
            logger_name="multi_agent.overlap_coordinator",
        )
    )

    output = live.console.export_text()
    assert output.strip() == ""
    snapshot = recorder.snapshot(log_filter="errors")
    assert snapshot["logs"] == []
    assert recorder.snapshot()["logs"]


def test_color_log_bridge_stable_style_per_logger() -> None:
    bridge = ColorLogBridge()
    rec1 = _record(logging.INFO, "message", logger_name="multi_agent.sniper")
    rec2 = _record(logging.INFO, "message", logger_name="multi_agent.sniper")
    line1 = bridge.format_record(rec1)
    line2 = bridge.format_record(rec2)
    assert line1.split("|")[2].strip() == line2.split("|")[2].strip()


def test_cli_log_handler_prints_to_console() -> None:
    console = Console(record=True, width=120)
    handler = CliLogHandler(console=console)

    handler.emit(_record(logging.WARNING, "execution_failed market=m1 reason=boom"))

    output = console.export_text()
    assert "execution_failed" in output


def test_cli_log_handler_summary_keeps_scan_boundaries() -> None:
    console = Console(record=True, width=120)
    handler = CliLogHandler(console=console)

    handler.emit(
        _record(
            logging.INFO,
            "market_scan_start agent=sniper fetch_limit=1000",
            logger_name="src.multi_agent.providers.sniper_signal_provider",
        )
    )
    handler.emit(
        _record(
            logging.INFO,
            "market_scan_done agent=sniper candidate_count=196",
            logger_name="src.multi_agent.providers.sniper_signal_provider",
        )
    )

    output = console.export_text()
    assert "market_scan_start" in output
    assert "market_scan_done" in output
    assert "sniper" in output


def test_cli_log_handler_summary_suppresses_candidate_noise() -> None:
    console = Console(record=True, width=120)
    handler = CliLogHandler(console=console)

    handler.emit(
        _record(
            logging.INFO,
            "market_candidate agent=sniper market=m1 yes_price=0.1000 liquidity=1000.00 score=0.4000",
            logger_name="src.multi_agent.providers.sniper_signal_provider",
        )
    )
    handler.emit(
        _record(
            logging.INFO,
            "market_candidate_skip agent=sniper market=m2 reason=low_liquidity",
            logger_name="src.multi_agent.providers.sniper_signal_provider",
        )
    )

    output = console.export_text()
    assert output.strip() == ""


def test_cli_log_handler_normal_keeps_candidates_but_not_skips() -> None:
    console = Console(record=True, width=120)
    handler = CliLogHandler(console=console, detail="normal")

    handler.emit(
        _record(
            logging.INFO,
            "market_candidate agent=sniper market=m1 yes_price=0.1000 liquidity=1000.00 score=0.4000",
            logger_name="src.multi_agent.providers.sniper_signal_provider",
        )
    )
    handler.emit(
        _record(
            logging.INFO,
            "market_candidate_skip agent=sniper market=m2 reason=low_liquidity",
            logger_name="src.multi_agent.providers.sniper_signal_provider",
        )
    )

    output = console.export_text()
    assert "market_candidate agent=sniper" in output
    assert "market_candidate_skip" not in output


def test_cli_log_handler_verbose_keeps_candidate_skips() -> None:
    console = Console(record=True, width=120)
    handler = CliLogHandler(console=console, detail="verbose")

    handler.emit(
        _record(
            logging.INFO,
            "market_candidate_skip agent=sniper market=m2 reason=low_liquidity",
            logger_name="src.multi_agent.providers.sniper_signal_provider",
        )
    )

    output = console.export_text()
    assert "market_candidate_skip" in output


def test_cli_log_handler_suppresses_non_app_logs_by_default() -> None:
    console = Console(record=True, width=120)
    handler = CliLogHandler(console=console)

    handler.emit(_record(logging.DEBUG, "sdk noise", logger_name="botocore.hooks"))

    output = console.export_text()
    assert output.strip() == ""


def test_cli_log_handler_can_include_non_app_logs() -> None:
    console = Console(record=True, width=120)
    handler = CliLogHandler(console=console, include_non_app=True, detail="verbose")

    handler.emit(_record(logging.DEBUG, "sdk noise", logger_name="botocore.hooks"))

    output = console.export_text()
    assert "sdk noise" in output
