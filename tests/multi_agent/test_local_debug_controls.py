from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.multi_agent.debug_recorder import DebugEventRecorder
from src.multi_agent.debug_runtime import LocalDebugApp

from .mock_orchestrator import MockOrchestrator


@dataclass
class _EnsembleConfig:
    execution_enabled: bool = False


@dataclass
class _Config:
    ensemble: _EnsembleConfig


@pytest.mark.asyncio
async def test_local_debug_controls_force_eval_and_toggle_agent() -> None:
    orch = MockOrchestrator(["sniper", "news_reader"])
    app = LocalDebugApp(
        orchestrator=orch,
        config=_Config(ensemble=_EnsembleConfig(execution_enabled=False)),
        config_path="cfg.yaml",
        log_level="INFO",
    )

    await app._handle_command("force_eval:1")
    assert orch.evaluate_calls == ["sniper"]

    await app._handle_command("toggle_agent:1")
    assert orch.pause_calls == ["sniper"]

    await app._handle_command("toggle_agent:1")
    assert orch.resume_calls == ["sniper"]


@pytest.mark.asyncio
async def test_local_debug_controls_reset_and_cycle() -> None:
    orch = MockOrchestrator(["sniper"])
    app = LocalDebugApp(
        orchestrator=orch,
        config=_Config(ensemble=_EnsembleConfig(execution_enabled=True)),
        config_path="cfg.yaml",
        log_level="INFO",
    )

    await app._handle_command("reset_capital")
    assert orch.reset_calls == ["all"]

    current = app._filter_state.active_filter
    await app._handle_command("cycle_filter")
    assert app._filter_state.active_filter != current


def test_last_action_expires_after_ttl() -> None:
    orch = MockOrchestrator(["sniper"])
    app = LocalDebugApp(
        orchestrator=orch,
        config=_Config(ensemble=_EnsembleConfig(execution_enabled=False)),
        config_path="cfg.yaml",
        log_level="INFO",
    )
    app._set_last_action("hello")
    assert app._current_last_action() == "hello"
    app._last_action_at -= 10.0
    assert app._current_last_action() is None


# ---------------------------------------------------------------------------
# 6-agent boundary: key mapping and unused keys
# ---------------------------------------------------------------------------

def _make_app(agent_names: list[str]) -> LocalDebugApp:
    orch = MockOrchestrator(agent_names)
    return LocalDebugApp(
        orchestrator=orch,
        config=_Config(ensemble=_EnsembleConfig(execution_enabled=False)),
        config_path="cfg.yaml",
        log_level="INFO",
    )


def test_agent_key_map_exactly_six() -> None:
    names = ["a1", "a2", "a3", "a4", "a5", "a6"]
    app = _make_app(names)
    key_map = app._agent_key_map()
    assert len(key_map) == 6
    assert [k for k, _ in key_map] == [1, 2, 3, 4, 5, 6]
    assert [n for _, n in key_map] == names


def test_agent_key_map_more_than_six_truncates() -> None:
    names = ["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8"]
    app = _make_app(names)
    key_map = app._agent_key_map()
    assert len(key_map) == 6
    assert app._agent_name_by_key_index(7) is None


def test_agent_key_map_fewer_than_six() -> None:
    app = _make_app(["only"])
    assert app._agent_name_by_key_index(1) == "only"
    assert app._agent_name_by_key_index(2) is None


@pytest.mark.asyncio
async def test_force_eval_unused_key_is_noop() -> None:
    app = _make_app(["sniper"])
    await app._handle_command("force_eval:6")
    assert "no-op" in (app._current_last_action() or "")


# ---------------------------------------------------------------------------
# _decode_key: shift-symbol mapping
# ---------------------------------------------------------------------------

def test_decode_key_shift_symbols() -> None:
    app = _make_app(["sniper"])
    assert app._decode_key("!") == "toggle_agent:1"
    assert app._decode_key("@") == "toggle_agent:2"
    assert app._decode_key("#") == "toggle_agent:3"
    assert app._decode_key("$") == "toggle_agent:4"
    assert app._decode_key("%") == "toggle_agent:5"
    assert app._decode_key("^") == "toggle_agent:6"


def test_decode_key_digits_in_range() -> None:
    app = _make_app(["sniper"])
    for i in range(1, 7):
        assert app._decode_key(str(i)) == f"force_eval:{i}"


def test_decode_key_digit_zero_and_seven_ignored() -> None:
    app = _make_app(["sniper"])
    assert app._decode_key("0") is None
    assert app._decode_key("7") is None


def test_decode_key_unknown_char_ignored() -> None:
    app = _make_app(["sniper"])
    assert app._decode_key("x") is None
    assert app._decode_key("") is None


# ---------------------------------------------------------------------------
# categorize_message: all five categories
# ---------------------------------------------------------------------------

def test_categorize_message_signals() -> None:
    for event in ("raw_signal", "raw_signal_skip", "gemini_filter_result"):
        cat = DebugEventRecorder.categorize_message(f"{event} market=m1", "INFO")
        assert cat == "signals", f"{event!r} should be 'signals', got {cat!r}"


def test_categorize_message_thresholds() -> None:
    for event in ("threshold_check", "vote_check", "weight_check", "avg_conf_check",
                  "consensus_check", "consensus_opened", "consensus_closed"):
        cat = DebugEventRecorder.categorize_message(f"{event} market=m1", "INFO")
        assert cat == "thresholds", f"{event!r} should be 'thresholds', got {cat!r}"


def test_categorize_message_execution() -> None:
    for event in ("execution_attempt", "execution_dry_run", "execution_success",
                  "execution_failed", "execution_circuit_open"):
        cat = DebugEventRecorder.categorize_message(f"{event} market=m1", "INFO")
        assert cat == "execution", f"{event!r} should be 'execution', got {cat!r}"


def test_categorize_message_errors() -> None:
    cat = DebugEventRecorder.categorize_message("some error message", "ERROR")
    assert cat == "errors"
    cat = DebugEventRecorder.categorize_message("critical failure", "CRITICAL")
    assert cat == "errors"


def test_categorize_message_all_fallback() -> None:
    cat = DebugEventRecorder.categorize_message("orchestrator started", "INFO")
    assert cat == "all"
