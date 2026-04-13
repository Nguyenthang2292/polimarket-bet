from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.btc_auto.session_manager import BTCSessionManager, _parse_iso


class _FakeTable:
    def __init__(self) -> None:
        self.items: list[dict[str, object]] = []
        self._by_key: dict[tuple[str, str], dict[str, object]] = {}
        self.put_error: str | None = None
        self.get_error: str | None = None

    def put_item(self, *, Item):
        if self.put_error:
            raise RuntimeError(self.put_error)
        self.items.append(dict(Item))
        pk = str(Item.get("pk") or "")
        sk = str(Item.get("sk") or "")
        if pk and sk:
            self._by_key[(pk, sk)] = dict(Item)
        return {}

    def get_item(self, *, Key):
        if self.get_error:
            raise RuntimeError(self.get_error)
        pk = str(Key.get("pk") or "")
        sk = str(Key.get("sk") or "")
        item = self._by_key.get((pk, sk))
        return {"Item": dict(item)} if item is not None else {}

    def set_item(self, item: dict[str, object]) -> None:
        self.put_item(Item=item)

    def update_item(self, **_kwargs):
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


def test_session_freezes_absolute_tp_and_sl_thresholds() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)

    state = manager.get_state()
    assert state.tp_target_value == pytest.approx(110.0)
    assert state.sl_floor_value == pytest.approx(85.0)

    state.capital_initial = 250.0
    reason = manager.on_trade_result(10.0)

    assert reason == "TP_HIT"
    assert manager.get_state().status == "STOPPED"


def test_update_runtime_thresholds_recomputes_target_values() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)
    manager.on_trade_result(5.0)

    manager.update_runtime_thresholds(tp_pct=30.0, sl_pct=40.0)
    state = manager.get_state()

    assert state.tp_target_pct == pytest.approx(30.0)
    assert state.sl_floor_pct == pytest.approx(40.0)
    assert state.tp_target_value == pytest.approx(130.0)
    assert state.sl_floor_value == pytest.approx(60.0)
    assert state.pnl_pct == pytest.approx(5.0)


def test_stop_session_noop_when_idle() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.stop_session("MANUAL")
    assert manager.get_state().status == "IDLE"


def test_unresolved_positions_deepcopy_and_version_clamp() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)
    payload = [{"order_id": "o1", "meta": {"x": 1}}]
    manager.set_unresolved_positions(payload, version=0)

    stored = manager.get_unresolved_positions()
    assert stored == payload
    assert manager.get_state().unresolved_version == 1

    stored[0]["meta"]["x"] = 999
    assert manager.get_unresolved_positions()[0]["meta"]["x"] == 1


def test_append_unresolved_dedup_and_queue_limit() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)

    assert manager.append_unresolved_position({"order_id": "a"}, max_queue=2) is True
    assert manager.append_unresolved_position({"position": {"order_id": "a"}}, max_queue=2) is False
    assert manager.append_unresolved_position({"order_id": "b"}, max_queue=2) is True
    assert manager.append_unresolved_position({"order_id": "c"}, max_queue=2) is True

    unresolved = manager.get_unresolved_positions()
    assert [item.get("order_id") for item in unresolved] == ["b", "c"]


def test_remove_unresolved_by_order_id_behaviour() -> None:
    manager = BTCSessionManager(table=_FakeTable())
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)
    manager.set_unresolved_positions([{"order_id": "x"}, {"order_id": "y"}])

    assert manager.remove_unresolved_by_order_id("") is False
    assert manager.remove_unresolved_by_order_id("unknown") is False
    assert manager.remove_unresolved_by_order_id("x") is True
    assert [item.get("order_id") for item in manager.get_unresolved_positions()] == ["y"]


def test_load_latest_uses_pointer_item_without_scan() -> None:
    table = _FakeTable()
    started = datetime(2026, 4, 13, 10, 0, tzinfo=timezone.utc).isoformat()
    table.set_item({"pk": "BTC_SESSION_LATEST", "sk": "META", "session_id": "btc_1", "updated_at": started})
    table.set_item(
        {
            "pk": "BTC_SESSION#btc_1",
            "sk": "META",
            "session_id": "btc_1",
            "status": "running",
            "capital_initial": 100.0,
            "capital_current": 110.0,
            "pnl_pct": 10.0,
            "tp_target_pct": 10.0,
            "sl_floor_pct": 15.0,
            "trades_won": 1,
            "trades_lost": 0,
            "active_position": {"order_id": "abc"},
            "unresolved_positions": [{"order_id": "u1"}],
            "unresolved_version": 2,
            "started_at": started,
        }
    )

    manager = BTCSessionManager(table=table)
    state = manager.get_state()
    assert state.session_id == "btc_1"
    assert state.status == "RUNNING"
    assert state.capital_current == 110.0
    assert state.unresolved_version == 2
    assert state.started_at is not None


def test_load_latest_handles_resource_not_found_gracefully() -> None:
    table = _FakeTable()
    table.get_error = "ResourceNotFoundException"
    manager = BTCSessionManager(table=table)
    assert manager._storage_available is False  # noqa: SLF001
    assert manager.get_state().status == "IDLE"


def test_persist_turns_off_storage_after_put_error() -> None:
    table = _FakeTable()
    table.put_error = "ResourceNotFoundException"
    manager = BTCSessionManager(table=table)
    manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0)
    assert manager._storage_available is False  # noqa: SLF001


@pytest.mark.parametrize(
    "value,expected_is_none",
    [
        (None, True),
        ("invalid-date", True),
        ("2026-04-13T10:00:00Z", False),
    ],
)
def test_parse_iso_handles_invalid_and_valid_values(value: object, expected_is_none: bool) -> None:
    result = _parse_iso(value)
    assert (result is None) is expected_is_none
