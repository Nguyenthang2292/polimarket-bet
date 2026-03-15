import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from src.execution.position_manager import PositionManager, ExitReason


def make_open_position(resolve_time_offset_hours=48, pnl=0.0):
    pos = MagicMock()
    pos.state = "OPEN"
    pos.entry_price = 0.60
    pos.size = 100.0
    pos.pnl_unrealized = pnl
    pos.resolve_time = datetime.now(timezone.utc) + timedelta(hours=resolve_time_offset_hours)
    return pos


def test_time_exit_triggers_near_resolve():
    mgr = PositionManager(resolve_buffer_hours=2)
    pos = make_open_position(resolve_time_offset_hours=1)  # 1hr to resolve
    reason = mgr.should_exit(pos, current_price=0.65, profit_target_pct=20.0)
    assert reason == ExitReason.TIME_EXIT


def test_profit_exit_triggers_at_target():
    mgr = PositionManager(resolve_buffer_hours=2)
    pos = make_open_position(resolve_time_offset_hours=48)
    pos.entry_price = 0.50
    reason = mgr.should_exit(pos, current_price=0.65, profit_target_pct=20.0)
    assert reason == ExitReason.PROFIT_EXIT


def test_no_exit_when_neither_triggered():
    mgr = PositionManager(resolve_buffer_hours=2)
    pos = make_open_position(resolve_time_offset_hours=48)
    pos.entry_price = 0.60
    reason = mgr.should_exit(pos, current_price=0.62, profit_target_pct=20.0)
    assert reason is None
