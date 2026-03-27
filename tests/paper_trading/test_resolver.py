from __future__ import annotations

from unittest.mock import MagicMock

from src.gui.event_bus import AppEventBus
from src.paper_trading.models import PaperPosition
from src.paper_trading.resolver import PaperMarketResolver


def test_update_snapshots_writes_one_snapshot_per_market() -> None:
    repo = MagicMock()
    resolver = PaperMarketResolver(
        session_manager=MagicMock(),
        repository=repo,
        event_bus=AppEventBus(),
        interval_sec=60,
    )
    positions = [
        PaperPosition(
            session_id="s-1",
            market_id="mkt-1",
            condition_id="cond-1",
            side="YES",
            entry_price=0.5,
            stake_usdc=100.0,
            shares=200.0,
        ),
        PaperPosition(
            session_id="s-1",
            market_id="mkt-1",
            condition_id="cond-2",
            side="NO",
            entry_price=0.5,
            stake_usdc=50.0,
            shares=100.0,
        ),
    ]
    markets = {"mkt-1": {"bestBid": 0.48, "bestAsk": 0.52, "liquidity": 10000}}

    resolver._update_snapshots(positions, markets)

    assert repo.save_price_snapshot.call_count == 1
    assert repo.save_position.call_count == 2
