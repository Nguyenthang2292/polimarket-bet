from __future__ import annotations

import pytest
from moto import mock_aws

from src.db.engine import ensure_tables_exist
from src.db.models import MartingaleSession, MartingaleSessionStatus
from src.martingale.repository import MartingaleRepository


@pytest.fixture
def repo():
    with mock_aws():
        ensure_tables_exist(prefix="test")
        yield MartingaleRepository(prefix="test")


def _make_session(**kwargs) -> MartingaleSession:
    defaults: dict[str, object] = dict(
        strategy="CLASSIC",
        base_stake=10.0,
        current_stake=10.0,
        max_steps=5,
        max_exposure_pct=10.0,
        profile="balanced",
        trigger_position_id="pos-001",
    )
    defaults.update(kwargs)
    return MartingaleSession.model_validate(defaults)


def test_get_active_session_returns_none_when_empty(repo: MartingaleRepository) -> None:
    assert repo.get_active_session() is None


def test_save_and_retrieve_active_session(repo: MartingaleRepository) -> None:
    session = _make_session()
    repo.save_session(session)
    retrieved = repo.get_active_session()
    assert retrieved is not None
    assert retrieved.session_id == session.session_id
    assert retrieved.status == MartingaleSessionStatus.ACTIVE


def test_completed_session_not_returned(repo: MartingaleRepository) -> None:
    session = _make_session(status=MartingaleSessionStatus.COMPLETED)
    repo.save_session(session)
    assert repo.get_active_session() is None


def test_append_event_stored(repo: MartingaleRepository) -> None:
    from src.db.models import MartingaleEvent, MartingaleEventType

    session = _make_session()
    repo.save_session(session)
    event = MartingaleEvent(
        session_id=session.session_id,
        event_type=MartingaleEventType.SESSION_STARTED,
        position_id="pos-001",
        realized_pnl=-5.0,
        accumulated_pnl=-5.0,
        step_before=0,
        step_after=1,
        stake_before=10.0,
        stake_after=20.0,
    )
    repo.append_event(event)
    events = repo.get_events(session.session_id)
    assert len(events) == 1
    assert events[0].event_type == MartingaleEventType.SESSION_STARTED
