from __future__ import annotations

from unittest.mock import MagicMock

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.paper_trading.models import PaperPosition, PaperSession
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


def test_resolver_start_stop_publishes_engine_status(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    bus = AppEventBus()
    statuses: list[dict] = []
    logs: list[dict] = []
    bus.subscribe("PAPER_STATUS", lambda payload: statuses.append(payload))
    bus.subscribe("PAPER_LOG_LINE", lambda payload: logs.append(payload))

    resolver = PaperMarketResolver(
        session_manager=MagicMock(),
        repository=MagicMock(),
        event_bus=bus,
        interval_sec=60,
    )
    resolver._thread.start = MagicMock()
    resolver._thread.join = MagicMock()

    resolver.start()
    resolver.stop()

    bus.drain()

    assert [item["state"] for item in statuses] == ["RUNNING", "STOPPED"]
    assert any(item["message"] == "paper resolver starting" for item in logs)
    assert any(item["message"] == "paper resolver stopping" for item in logs)
    resolver._thread.start.assert_called_once()
    resolver._thread.join.assert_called_once()


def test_resolver_run_cycle_publishes_scan_snapshot_and_logs(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    bus = AppEventBus()
    statuses: list[dict] = []
    logs: list[dict] = []
    updates: list[dict] = []
    signal_events: list[dict] = []
    bus.subscribe("PAPER_STATUS", lambda payload: statuses.append(payload))
    bus.subscribe("PAPER_LOG_LINE", lambda payload: logs.append(payload))
    bus.subscribe("PAPER_DATA_UPDATED", lambda payload: updates.append(payload))
    bus.subscribe("PAPER_SIGNAL_EVENT", lambda payload: signal_events.append(payload))

    session = PaperSession(
        starting_bankroll=1000.0,
        current_bankroll=1000.0,
        available_usdc=1000.0,
    )
    position = PaperPosition(
        session_id=session.session_id,
        market_id="mkt-1",
        condition_id="cond-1",
        side="YES",
        entry_price=0.5,
        stake_usdc=100.0,
        shares=200.0,
    )
    repository = MagicMock()
    repository.list_open_positions.side_effect = [[position], [position]]
    session_manager = MagicMock()
    session_manager.get_active_session.return_value = session

    resolver = PaperMarketResolver(
        session_manager=session_manager,
        repository=repository,
        event_bus=bus,
        interval_sec=60,
    )
    resolver._fetch_markets = MagicMock(
        return_value={
            "mkt-1": {
                "bestBid": 0.48,
                "bestAsk": 0.52,
                "liquidity": 10000,
                "status": "open",
            }
        }
    )

    resolver._run_cycle()
    bus.drain()

    assert updates
    assert any(item["state"] == "SCANNING" and item["open_positions"] == 1 for item in statuses)
    assert any(item["state"] == "IDLE" and item["open_positions"] == 1 for item in statuses)
    assert any(item["message"] == "paper scan cycle started" for item in logs)
    assert any(item["message"] == "paper markets fetched" for item in logs)
    assert any(item["message"] == "paper scan cycle completed" for item in logs)
    assert any(item["phase"] == "SCANNING" and item["market_id"] == "mkt-1" for item in signal_events)
