from __future__ import annotations

from datetime import timedelta

from moto import mock_aws

from src.db.engine import ensure_tables_exist
from src.paper_trading.models import PaperPosition, PaperPositionState, PaperSession, utc_now
from src.paper_trading.replay import MartingaleReplayEngine
from src.paper_trading.repository import PaperRepository


@mock_aws
def test_replay_returns_all_strategies() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")
    now = utc_now()

    session = PaperSession(
        session_id="session-1",
        name="Replay",
        starting_bankroll=1000.0,
        current_bankroll=1000.0,
        available_usdc=1000.0,
        started_at=now,
        last_updated_at=now,
    )
    repo.save_session(session)

    win_position = PaperPosition(
        session_id="session-1",
        market_id="mkt-1",
        condition_id="cond-1",
        side="YES",
        entry_price=0.5,
        stake_usdc=100.0,
        shares=200.0,
        state=PaperPositionState.RESOLVED,
        pnl_realized=20.0,
        opened_at=now - timedelta(hours=2),
        resolved_at=now - timedelta(hours=1),
    )
    loss_position = PaperPosition(
        session_id="session-1",
        market_id="mkt-2",
        condition_id="cond-2",
        side="NO",
        entry_price=0.6,
        stake_usdc=100.0,
        shares=166.67,
        state=PaperPositionState.RESOLVED,
        pnl_realized=-30.0,
        opened_at=now - timedelta(hours=1),
        resolved_at=now,
    )
    repo.save_position(win_position)
    repo.save_position(loss_position)

    engine = MartingaleReplayEngine(repository=repo)
    results = engine.run_replay(
        from_dt=now - timedelta(days=1),
        to_dt=now + timedelta(days=1),
        session_id="session-1",
    )
    assert len(results) == 7
    assert {result.strategy for result in results} == {
        "CLASSIC",
        "ANTI",
        "FIBONACCI",
        "DALEMBERT",
        "PAROLI",
        "OSCARS_GRIND",
        "LABOUCHERE",
    }
