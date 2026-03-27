from __future__ import annotations

from moto import mock_aws

from src.db.engine import ensure_tables_exist
from src.paper_trading.models import PaperPosition, PaperPositionState, utc_now
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager


@mock_aws
def test_load_or_create_creates_active_session() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")
    manager = PaperSessionManager(repository=repo)

    session = manager.load_or_create()
    assert session.available_usdc == session.starting_bankroll
    assert session.current_bankroll == session.starting_bankroll


@mock_aws
def test_deduct_stake_and_resolution_updates_bankroll() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")
    manager = PaperSessionManager(repository=repo)
    session = manager.load_or_create()

    manager.deduct_stake(100.0)
    updated = manager.get_active_session()
    assert updated.allocated_usdc == 100.0
    assert updated.available_usdc == updated.current_bankroll - 100.0

    now = utc_now()
    closed_position = PaperPosition(
        session_id=session.session_id,
        market_id="mkt-1",
        condition_id="cond-1",
        side="YES",
        entry_price=0.5,
        stake_usdc=100.0,
        shares=200.0,
        state=PaperPositionState.RESOLVED,
        exit_price=0.6,
        pnl_realized=20.0,
        opened_at=now,
        resolved_at=now,
    )
    repo.save_position(closed_position)

    resolved_session = manager.record_resolution(
        stake_usdc=100.0,
        pnl_realized=20.0,
        win=True,
        session_id=session.session_id,
    )
    assert resolved_session.current_bankroll == session.starting_bankroll + 20.0
    assert resolved_session.total_trades == 1
    assert resolved_session.wins == 1
