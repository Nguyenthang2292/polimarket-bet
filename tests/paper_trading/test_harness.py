from src.paper_trading.harness import PaperTradingSession


def test_paper_session_tracks_enter() -> None:
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter(market_id="m1", stake=200.0, entry_price=0.60, side="YES")
    assert len(session.open_positions) == 1
    assert session.open_positions[0]["market_id"] == "m1"


def test_paper_session_tracks_exit_profit() -> None:
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter("m1", stake=200.0, entry_price=0.60, side="YES")
    session.record_exit("m1", exit_price=0.75, reason="PROFIT_EXIT")
    assert len(session.open_positions) == 0
    assert len(session.closed_positions) == 1
    pnl = session.closed_positions[0]["pnl"]
    assert pnl > 0


def test_paper_session_bankroll_updates() -> None:
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter("m1", stake=200.0, entry_price=0.60, side="YES")
    session.record_exit("m1", exit_price=0.80, reason="PROFIT_EXIT")
    assert session.current_bankroll > 10_000


def test_paper_session_summary() -> None:
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter("m1", stake=100.0, entry_price=0.55, side="YES")
    session.record_exit("m1", exit_price=0.70, reason="PROFIT_EXIT")
    summary = session.summary()
    assert summary["total_trades"] == 1
    assert summary["win_rate"] >= 0
    assert "total_pnl" in summary
