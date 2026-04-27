from __future__ import annotations

import logging

from src.multi_agent.debug_recorder import DebugEventRecorder


def _make_record(name: str, level: int, msg: str) -> logging.LogRecord:
    return logging.LogRecord(
        name=name,
        level=level,
        pathname=__file__,
        lineno=10,
        msg=msg,
        args=(),
        exc_info=None,
    )


def test_debug_recorder_respects_maxlen() -> None:
    recorder = DebugEventRecorder(max_logs=3, max_signals=2)
    for idx in range(5):
        record = _make_record("multi_agent.sniper", logging.INFO, f"raw_signal market=m{idx}")
        recorder.record_log(record, rendered_line=f"line-{idx}", category="signals")
        recorder.record_signal({"market_id": f"m{idx}"})

    snapshot = recorder.snapshot()
    assert len(snapshot["logs"]) == 3
    assert snapshot["logs"][0]["rendered_line"] == "line-2"
    assert len(snapshot["signals"]) == 2
    assert snapshot["signals"][0]["market_id"] == "m3"


def test_debug_recorder_snapshot_empty_buffers() -> None:
    recorder = DebugEventRecorder()
    snapshot = recorder.snapshot()
    assert snapshot["logs"] == []
    assert snapshot["signals"] == []
    assert snapshot["scan_candidates"] == []


def test_debug_recorder_filter_and_focus() -> None:
    recorder = DebugEventRecorder()
    rec1 = _make_record("multi_agent.sniper", logging.INFO, "raw_signal market=m1")
    rec2 = _make_record("multi_agent.ensemble_voter", logging.INFO, "execution_attempt market=m1")
    recorder.record_log(rec1, rendered_line="sig", category="signals")
    recorder.record_log(rec2, rendered_line="exec", category="execution")

    signals = recorder.snapshot(log_filter="signals")
    assert [item["rendered_line"] for item in signals["logs"]] == ["sig"]

    focused = recorder.snapshot(log_filter="all", focused_agent="sniper")
    assert [item["rendered_line"] for item in focused["logs"]] == ["sig"]
