from __future__ import annotations

from datetime import timedelta

from moto import mock_aws

from src.db.engine import ensure_tables_exist
from src.paper_trading.models import PaperPosition, PaperPriceSnapshot, PaperSession, utc_now
from src.paper_trading.repository import PaperRepository


@mock_aws
def test_save_and_get_active_session() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")

    now = utc_now()
    session = PaperSession(
        session_id="session-1",
        name="Test",
        starting_bankroll=1000.0,
        current_bankroll=1000.0,
        available_usdc=1000.0,
        started_at=now,
        last_updated_at=now,
    )
    repo.save_session(session)

    active = repo.get_active_session()
    assert active is not None
    assert active.session_id == "session-1"


@mock_aws
def test_save_position_and_list_open() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")

    position = PaperPosition(
        session_id="session-1",
        market_id="mkt-1",
        condition_id="cond-1",
        side="YES",
        entry_price=0.6,
        stake_usdc=100.0,
        shares=166.6667,
    )
    repo.save_position(position)

    open_positions = repo.list_open_positions()
    assert len(open_positions) == 1
    assert open_positions[0].market_id == "mkt-1"


@mock_aws
def test_get_position_finds_non_first_item() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")

    first = PaperPosition(
        session_id="session-1",
        market_id="mkt-1",
        condition_id="cond-1",
        side="YES",
        entry_price=0.6,
        stake_usdc=100.0,
        shares=166.6667,
    )
    second = PaperPosition(
        session_id="session-1",
        market_id="mkt-2",
        condition_id="cond-2",
        side="NO",
        entry_price=0.4,
        stake_usdc=50.0,
        shares=125.0,
    )
    repo.save_position(first)
    repo.save_position(second)

    loaded = repo.get_position(second.position_id)
    assert loaded is not None
    assert loaded.position_id == second.position_id


@mock_aws
def test_save_snapshot_and_get_history() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")

    now = utc_now()
    snapshot = PaperPriceSnapshot(
        market_id="mkt-1",
        yes_price=0.62,
        no_price=0.38,
        mid_price=0.61,
        liquidity=10000.0,
        snapshot_at=now,
    )
    repo.save_price_snapshot(snapshot)

    history = repo.get_price_history(
        "mkt-1",
        from_dt=now - timedelta(minutes=1),
        to_dt=now + timedelta(minutes=1),
    )
    assert len(history) == 1
    assert history[0].market_id == "mkt-1"
