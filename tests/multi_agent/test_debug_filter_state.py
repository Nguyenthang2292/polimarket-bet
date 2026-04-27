from __future__ import annotations

from src.multi_agent.debug_recorder import DebugFilterState, LOG_FILTERS


def test_filter_cycle_order() -> None:
    state = DebugFilterState(active_filter="all")
    seen = [state.active_filter]
    for _ in range(len(LOG_FILTERS) - 1):
        seen.append(state.cycle_filter())
    assert tuple(seen) == LOG_FILTERS
    assert state.cycle_filter() == "all"


def test_toggle_freeze_compact_and_focus() -> None:
    state = DebugFilterState()
    assert state.log_frozen is False
    assert state.toggle_freeze() is True
    assert state.toggle_freeze() is False

    assert state.compact_mode is False
    assert state.toggle_compact() is True

    assert state.focused_agent is None
    assert state.set_focus_agent(" sniper ") == "sniper"
    assert state.set_focus_agent("") is None


def test_cycle_panel_focus() -> None:
    state = DebugFilterState()
    assert state.panel_focus_index == 0
    assert state.cycle_panel_focus(3) == 1
    assert state.cycle_panel_focus(3) == 2
    assert state.cycle_panel_focus(3) == 0
