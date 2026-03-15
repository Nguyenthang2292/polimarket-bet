from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from moto import mock_aws

from src.db.engine import ensure_tables_exist
from src.db.models import MartingaleEventType, MartingaleSessionStatus
from src.martingale.engine import MartingaleEngine
from src.martingale.repository import MartingaleRepository
from src.martingale.session_manager import MartingaleSessionManager


@pytest.fixture
def mgr():
    with mock_aws():
        ensure_tables_exist(prefix="test")
        repo = MartingaleRepository(prefix="test")
        engine = MartingaleEngine()
        yield MartingaleSessionManager(repo=repo, engine=engine, profile="balanced")


def _position(pnl: float, position_id: str = "pos-001"):
    pos = MagicMock()
    pos.position_id = position_id
    pos.realized_pnl = pnl
    return pos


def test_first_loss_creates_active_session(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    assert session is not None
    assert session.status == MartingaleSessionStatus.ACTIVE
    assert session.accumulated_pnl == pytest.approx(-10.0)


def test_first_win_no_session_created(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(15.0), bankroll=1000.0, base_stake=10.0)
    assert mgr._repo.get_active_session() is None


def test_second_loss_advances_step(mgr: MartingaleSessionManager) -> None:
    # first loss: step 0 → 1 (saved); second loss: step 1 → 2 (saved)
    mgr.on_position_closed(position=_position(-10.0, "pos-001"), bankroll=1000.0, base_stake=10.0)
    mgr.on_position_closed(position=_position(-10.0, "pos-002"), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    assert session is not None
    assert session.step == 2


def test_recovery_completes_session(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0, "pos-001"), bankroll=1000.0, base_stake=10.0)
    mgr.on_position_closed(position=_position(15.0, "pos-002"), bankroll=1000.0, base_stake=10.0)
    assert mgr._repo.get_active_session() is None


def test_session_started_event_written(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    assert session is not None
    events = mgr._repo.get_events(session.session_id)
    assert any(e.event_type == MartingaleEventType.SESSION_STARTED for e in events)


def test_session_reset_event_written(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0, "pos-001"), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    assert session is not None
    session_id = session.session_id
    mgr.on_position_closed(position=_position(20.0, "pos-002"), bankroll=1000.0, base_stake=10.0)
    events = mgr._repo.get_events(session_id)
    assert any(e.event_type == MartingaleEventType.SESSION_RESET for e in events)
