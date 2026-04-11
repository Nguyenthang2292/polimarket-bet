from __future__ import annotations

from src.btc_auto.session_manager import BTCSessionManager


class _FakeTable:
    def __init__(self) -> None:
        self.items: list[dict[str, object]] = []

    def put_item(self, *, Item):
        self.items.append(dict(Item))
        return {}

    def scan(self):
        return {"Items": list(self.items)}


def test_state_transitions() -> None:
    table = _FakeTable()
    manager = BTCSessionManager(table=table)

    assert manager.get_state().status == "IDLE"

    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)
    assert manager.get_state().status == "RUNNING"

    manager.stop_session("MANUAL")
    assert manager.get_state().status == "STOPPED"
    assert manager.get_state().stopped_reason == "MANUAL"

    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)
    assert manager.get_state().status == "RUNNING"


def test_tp_trigger() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)

    reason = manager.on_trade_result(11.0)
    assert reason == "TP_HIT"
    assert manager.get_state().status == "STOPPED"


def test_sl_trigger() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)

    reason = manager.on_trade_result(-16.0)
    assert reason == "SL_HIT"
    assert manager.get_state().status == "STOPPED"


def test_on_trade_result_updates_capital_and_counters() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=50.0, sl_pct=50.0)

    reason_one = manager.on_trade_result(5.0)
    reason_two = manager.on_trade_result(-2.0)
    state = manager.get_state()

    assert reason_one is None
    assert reason_two is None
    assert state.capital_current == 103.0
    assert state.trades_won == 1
    assert state.trades_lost == 1
