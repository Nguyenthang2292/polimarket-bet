from __future__ import annotations

from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from src.config import settings
from src.execution.position_sync_service import PositionSyncService


class _FakeTable:
    def __init__(self, items: list[dict] | None = None) -> None:
        self._items = list(items or [])
        self.updated: list[dict] = []
        self.raise_conditional = False

    def scan(self, **kwargs):
        return {"Items": list(self._items)}

    def update_item(self, **kwargs):
        if self.raise_conditional:
            raise ClientError(
                {"Error": {"Code": "ConditionalCheckFailedException", "Message": "state mismatch"}},
                "UpdateItem",
            )
        self.updated.append(kwargs)
        return {"Attributes": {}}


class _FakeFetcher:
    def __init__(
        self,
        *,
        orders: list[dict] | None = None,
        configured: bool = True,
        failed: bool = False,
        raise_exc: bool = False,
    ) -> None:
        self._orders = list(orders or [])
        self._configured = configured
        self._failed = failed
        self._raise_exc = raise_exc

    def is_configured(self) -> bool:
        return self._configured

    @property
    def last_fetch_failed(self) -> bool:
        return self._failed

    def fetch_open_orders(self) -> list[dict]:
        if self._raise_exc:
            raise RuntimeError("fetch failed")
        return list(self._orders)


class _FakeTradesReader:
    def __init__(self, *, trades: list[dict] | None = None, failed: bool = False) -> None:
        self._trades = list(trades or [])
        self._failed = failed

    @property
    def last_fetch_failed(self) -> bool:
        return self._failed

    def fetch_trades(self) -> list[dict]:
        return list(self._trades)


class _FakeDynamoReader:
    def __init__(self, balance: float = 1000.0) -> None:
        self._balance = balance

    def get_account_balance_allowance(self) -> dict:
        return {"account_balance": self._balance}


def _build_service(
    monkeypatch,
    *,
    table: _FakeTable,
    fetcher: _FakeFetcher,
    trades_reader: _FakeTradesReader,
    martingale_manager=None,
) -> PositionSyncService:
    monkeypatch.setattr("src.execution.position_sync_service.get_table", lambda *_args, **_kwargs: table)
    return PositionSyncService(
        open_orders_fetcher=fetcher,  # type: ignore[arg-type]
        trades_reader=trades_reader,  # type: ignore[arg-type]
        dynamo_reader=_FakeDynamoReader(),  # type: ignore[arg-type]
        martingale_manager=martingale_manager,  # type: ignore[arg-type]
        poll_seconds=1.0,
    )


def test_reconcile_returns_zero_when_no_open_positions(monkeypatch) -> None:
    service = _build_service(
        monkeypatch,
        table=_FakeTable(items=[]),
        fetcher=_FakeFetcher(orders=[]),
        trades_reader=_FakeTradesReader(trades=[]),
    )
    assert service._reconcile_cycle() == 0


def test_reconcile_returns_zero_when_orders_api_error(monkeypatch) -> None:
    table = _FakeTable(items=[{"pk": "POSITION#m1", "sk": "ORDER#o1", "order_id": "o1", "state": "OPEN"}])
    service = _build_service(
        monkeypatch,
        table=table,
        fetcher=_FakeFetcher(orders=[], failed=True),
        trades_reader=_FakeTradesReader(trades=[]),
    )
    assert service._reconcile_cycle() == 0
    assert table.updated == []


def test_reconcile_returns_zero_when_trades_api_error(monkeypatch) -> None:
    table = _FakeTable(items=[{"pk": "POSITION#m1", "sk": "ORDER#o1", "order_id": "o1", "state": "OPEN"}])
    service = _build_service(
        monkeypatch,
        table=table,
        fetcher=_FakeFetcher(orders=[{"id": "o1"}]),
        trades_reader=_FakeTradesReader(trades=[], failed=True),
    )
    assert service._reconcile_cycle() == 0
    assert table.updated == []


def test_reconcile_closes_position_when_order_not_live(monkeypatch) -> None:
    table = _FakeTable(items=[{"pk": "POSITION#m1", "sk": "ORDER#o1", "market_id": "m1", "order_id": "o1", "state": "OPEN"}])
    service = _build_service(
        monkeypatch,
        table=table,
        fetcher=_FakeFetcher(orders=[{"id": "o2"}]),
        trades_reader=_FakeTradesReader(
            trades=[
                {"order_id": "o1", "side": "BUY", "price": "0.5", "size": "10"},
                {"order_id": "o1", "side": "SELL", "price": "0.7", "size": "10"},
            ]
        ),
    )

    closed = service._reconcile_cycle()
    assert closed == 1
    assert len(table.updated) == 1


def test_reconcile_keeps_position_when_order_still_live(monkeypatch) -> None:
    table = _FakeTable(items=[{"pk": "POSITION#m1", "sk": "ORDER#o1", "market_id": "m1", "order_id": "o1", "state": "OPEN"}])
    service = _build_service(
        monkeypatch,
        table=table,
        fetcher=_FakeFetcher(orders=[{"id": "o1"}]),
        trades_reader=_FakeTradesReader(trades=[]),
    )

    closed = service._reconcile_cycle()
    assert closed == 0
    assert table.updated == []


def test_trigger_martingale_not_called_when_disabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "martingale_enabled", False)
    table = _FakeTable(items=[{"pk": "POSITION#m1", "sk": "ORDER#o1", "market_id": "m1", "order_id": "o1", "state": "OPEN"}])
    martingale_manager = MagicMock()
    service = _build_service(
        monkeypatch,
        table=table,
        fetcher=_FakeFetcher(orders=[]),
        trades_reader=_FakeTradesReader(trades=[]),
        martingale_manager=martingale_manager,
    )

    service._reconcile_cycle()
    martingale_manager.on_position_closed.assert_not_called()


def test_trigger_martingale_called_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "martingale_enabled", True)
    monkeypatch.setattr(settings, "paper_starting_bankroll", 1000.0)
    table = _FakeTable(items=[{"pk": "POSITION#m1", "sk": "ORDER#o1", "market_id": "m1", "order_id": "o1", "state": "OPEN"}])
    martingale_manager = MagicMock()
    service = _build_service(
        monkeypatch,
        table=table,
        fetcher=_FakeFetcher(orders=[]),
        trades_reader=_FakeTradesReader(trades=[]),
        martingale_manager=martingale_manager,
    )

    service._reconcile_cycle()
    martingale_manager.on_position_closed.assert_called_once()


def test_close_position_skips_conditional_check_failed(monkeypatch) -> None:
    table = _FakeTable(items=[])
    table.raise_conditional = True
    service = _build_service(
        monkeypatch,
        table=table,
        fetcher=_FakeFetcher(orders=[]),
        trades_reader=_FakeTradesReader(trades=[]),
    )

    updated = service._close_position_in_db(
        {"pk": "POSITION#m1", "sk": "ORDER#o1", "market_id": "m1", "order_id": "o1"},
        realized_pnl=1.23,
    )
    assert updated is False
