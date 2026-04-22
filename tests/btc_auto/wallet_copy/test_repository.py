"""Tests locking repository behaviors changed in the 2026-04-15 fix:
  - record_copy_position_open() stores status="PENDING" (not "OPEN")
  - has_open_copy_position() queries by "PENDING" status
  - get_copy_positions_snapshot() excludes CLOSED items
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from src.wallet_copy.models import NewPositionEvent, WalletProfile, WalletTrade, utc_now
from src.wallet_copy.query_models import TableFilter, TableQuery
from src.wallet_copy.repository import WalletCopyRepository


# ---------------------------------------------------------------------------
# Fake DynamoDB infrastructure
# ---------------------------------------------------------------------------


class _FakeBatchWriter:
    def __init__(self, table: "_FakeTable") -> None:
        self._table = table

    def __enter__(self) -> "_FakeBatchWriter":
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def put_item(self, *, Item: dict[str, Any]) -> None:
        self._table.put_item(Item=Item)


class _FakeTable:
    """Minimal fake DynamoDB table that supports the operations used by WalletCopyRepository."""

    def __init__(self) -> None:
        self._items: list[dict[str, Any]] = []
        self.last_query_field: str | None = None
        self.last_query_value: str | None = None

    def _plain(self, value: Any) -> Any:
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, dict):
            return {k: self._plain(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._plain(v) for v in value]
        return value

    def put_item(self, *, Item: dict[str, Any]) -> None:
        self._items.append({k: self._plain(v) for k, v in Item.items()})

    def get_item(self, *, Key: dict[str, Any]) -> dict[str, Any]:
        items = list(Key.items())
        pk_field, pk_val = items[0]
        sk_field, sk_val = items[1] if len(items) > 1 else (None, None)
        for item in self._items:
            if str(item.get(pk_field, "")) != str(pk_val):
                continue
            if sk_field is not None and str(item.get(sk_field, "")) != str(sk_val):
                continue
            return {"Item": dict(item)}
        return {}

    def scan(self, **kwargs: Any) -> dict[str, Any]:
        if kwargs.get("Select") == "COUNT":
            return {"Count": len(self._items)}
        return {"Items": list(self._items)}

    def query(
        self,
        *,
        IndexName: str | None = None,
        KeyConditionExpression: Any = None,
        ScanIndexForward: bool = True,
        Limit: int = 1000,
        **kwargs: Any,
    ) -> dict[str, Any]:
        field, value = _extract_key_condition(KeyConditionExpression)
        self.last_query_field = field
        self.last_query_value = value
        results = [
            item for item in self._items if str(item.get(field, "")) == str(value)
        ]
        if not ScanIndexForward:
            results = list(reversed(results))
        return {"Items": results[:Limit]}

    def update_item(
        self,
        *,
        Key: dict[str, Any],
        UpdateExpression: str,
        ExpressionAttributeNames: dict[str, str] | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        attr_names = ExpressionAttributeNames or {}
        attr_values = ExpressionAttributeValues or {}
        items = list(Key.items())
        pk_field, pk_val = items[0]
        sk_field, sk_val = items[1] if len(items) > 1 else (None, None)
        for item in self._items:
            if str(item.get(pk_field, "")) != str(pk_val):
                continue
            if sk_field is not None and str(item.get(sk_field, "")) != str(sk_val):
                continue
            _apply_set_expression(item, UpdateExpression, attr_names, attr_values)
            break
        return {}

    def delete_item(self, *, Key: dict[str, Any]) -> None:
        items = list(Key.items())
        pk_field, pk_val = items[0]
        sk_field, sk_val = items[1] if len(items) > 1 else (None, None)
        self._items = [
            item
            for item in self._items
            if not (
                str(item.get(pk_field, "")) == str(pk_val)
                and (sk_field is None or str(item.get(sk_field, "")) == str(sk_val))
            )
        ]

    def batch_writer(self) -> _FakeBatchWriter:
        return _FakeBatchWriter(self)


class _FakeResource:
    def __init__(self) -> None:
        self._tables: dict[str, _FakeTable] = {}

    def Table(self, name: str) -> _FakeTable:
        if name not in self._tables:
            self._tables[name] = _FakeTable()
        return self._tables[name]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _extract_key_condition(cond: Any) -> tuple[str, str]:
    """Extract (field_name, value) from a boto3 Key().eq() condition."""
    if cond is None:
        return "", ""
    try:
        expr = cond.get_expression()
        values = expr.get("values", [])
        if len(values) >= 2:
            field = getattr(values[0], "name", str(values[0]))
            return str(field), str(values[1])
    except Exception:
        pass
    return "", ""


def _apply_set_expression(
    item: dict[str, Any],
    expression: str,
    attr_names: dict[str, str],
    attr_values: dict[str, Any],
) -> None:
    """Minimally parse a DynamoDB SET expression and apply it to item."""
    # e.g. "SET #status = :status, pnl_usdc = :pnl, closed_at = :closed_at"
    body = expression.strip()
    if body.upper().startswith("SET "):
        body = body[4:]
    for assignment in body.split(","):
        assignment = assignment.strip()
        if "=" not in assignment:
            continue
        lhs, rhs = assignment.split("=", 1)
        lhs = lhs.strip()
        rhs = rhs.strip()
        # Resolve attribute name aliases (#status → "status")
        field = attr_names.get(lhs, lhs)
        value = attr_values.get(rhs, rhs)
        item[field] = value


def _repo(resource: _FakeResource) -> WalletCopyRepository:
    return WalletCopyRepository(prefix="copy-trade", resource=resource)


def _event() -> NewPositionEvent:
    return NewPositionEvent(
        wallet_address="0xwallet",
        market_id="m1",
        token_id="t1",
        side="YES",
        size_usdc=1000.0,
        entry_price=0.6,
        detected_at=utc_now(),
        wallet_score=80.0,
        resolve_time=utc_now(),
    )


class _FakePosition:
    order_id = "oid-1"
    amount_usdc = 20.0
    entry_price = 0.61


# ---------------------------------------------------------------------------
# Tests — record_copy_position_open stores "PENDING"
# ---------------------------------------------------------------------------


def test_record_copy_position_open_stores_pending_status() -> None:
    resource = _FakeResource()
    repo = _repo(resource)
    repo.record_copy_position_open(event=_event(), position=_FakePosition())

    table = resource.Table("copy-trade-copy-positions")
    assert len(table._items) == 1
    assert table._items[0]["status"] == "PENDING"


def test_record_copy_position_open_does_not_store_open_status() -> None:
    resource = _FakeResource()
    repo = _repo(resource)
    repo.record_copy_position_open(event=_event(), position=_FakePosition())

    table = resource.Table("copy-trade-copy-positions")
    assert table._items[0].get("status") != "OPEN"


# ---------------------------------------------------------------------------
# Tests — has_open_copy_position queries "PENDING"
# ---------------------------------------------------------------------------


def test_has_open_copy_position_finds_pending_item() -> None:
    resource = _FakeResource()
    repo = _repo(resource)

    # Manually insert a PENDING item
    table = resource.Table("copy-trade-copy-positions")
    table._items.append({
        "id": "oid-1",
        "sk": "#POS",
        "market_id": "m1",
        "side": "YES",
        "status": "PENDING",
        "source_wallet": "0xwallet",
        "opened_at": utc_now().isoformat(),
    })

    assert repo.has_open_copy_position(market_id="m1", side="YES") is True


def test_has_open_copy_position_ignores_closed_item() -> None:
    resource = _FakeResource()
    repo = _repo(resource)

    table = resource.Table("copy-trade-copy-positions")
    table._items.append({
        "id": "oid-2",
        "sk": "#POS",
        "market_id": "m2",
        "side": "YES",
        "status": "CLOSED",
        "source_wallet": "0xwallet",
        "opened_at": utc_now().isoformat(),
    })

    assert repo.has_open_copy_position(market_id="m2", side="YES") is False


def test_has_open_copy_position_queries_by_pending_not_open() -> None:
    """The GSI query must use status='PENDING', not 'OPEN'."""
    resource = _FakeResource()
    repo = _repo(resource)
    repo.has_open_copy_position(market_id="m1", side="YES")

    table = resource.Table("copy-trade-copy-positions")
    assert table.last_query_value == "PENDING"


# ---------------------------------------------------------------------------
# Tests — get_copy_positions_snapshot
# ---------------------------------------------------------------------------


def test_get_copy_positions_snapshot_excludes_closed() -> None:
    resource = _FakeResource()
    repo = _repo(resource)

    table = resource.Table("copy-trade-copy-positions")
    table._items.extend([
        {"id": "a", "sk": "#POS", "market_id": "m1", "status": "PENDING", "opened_at": "2026-01-01T00:00:00"},
        {"id": "b", "sk": "#POS", "market_id": "m2", "status": "CLOSED", "opened_at": "2026-01-01T00:00:00"},
        {"id": "c", "sk": "#POS", "market_id": "m3", "status": "FILLED", "opened_at": "2026-01-01T00:00:00"},
    ])

    snapshot = repo.get_copy_positions_snapshot()
    market_ids = {item["market_id"] for item in snapshot}
    assert "m1" in market_ids
    assert "m3" in market_ids
    assert "m2" not in market_ids


def test_get_copy_positions_snapshot_skips_non_pos_rows() -> None:
    resource = _FakeResource()
    repo = _repo(resource)

    table = resource.Table("copy-trade-copy-positions")
    table._items.extend([
        {"id": "a", "sk": "#POS", "market_id": "m1", "status": "PENDING", "opened_at": "2026-01-01T00:00:00"},
        {"id": "b", "sk": "#UNRESOLVED", "market_id": "m1", "status": "UNRESOLVED", "opened_at": "2026-01-01T00:00:00"},
    ])

    snapshot = repo.get_copy_positions_snapshot()
    assert len(snapshot) == 1
    assert snapshot[0]["sk"] == "#POS"


def test_get_copy_positions_snapshot_empty_table() -> None:
    resource = _FakeResource()
    repo = _repo(resource)
    assert repo.get_copy_positions_snapshot() == []


def test_wallet_profile_roundtrip_preserves_roi_30d_and_roi_7d() -> None:
    resource = _FakeResource()
    repo = _repo(resource)
    profile = WalletProfile(
        address="0xabc",
        win_rate=0.77,
        roi_90d=1.2,
        roi_30d=0.45,
        roi_7d=0.08,
        total_trades=55,
        first_seen_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        last_active_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )

    repo.upsert_wallet_profile(profile)
    fetched = repo.get_wallet_profile("0xabc")

    assert fetched is not None
    assert fetched.roi_90d == 1.2
    assert fetched.roi_30d == 0.45
    assert fetched.roi_7d == 0.08


def test_query_wallets_page_includes_roi_30d_and_roi_7d_in_rows() -> None:
    resource = _FakeResource()
    repo = _repo(resource)
    repo.upsert_wallet_profile(
        WalletProfile(
            address="0xabc",
            win_rate=0.7,
            roi_90d=0.9,
            roi_30d=0.4,
            roi_7d=0.1,
            total_trades=20,
            first_seen_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            last_active_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )
    )

    snapshot = repo.query_wallets_page(
        TableQuery(page=1, page_size=50, filter=TableFilter(search="", preset="all"))
    )

    assert len(snapshot.items) == 1
    row = snapshot.items[0]
    assert row["roi_30d"] == 0.4
    assert row["roi_7d"] == 0.1


def test_get_recent_trades_for_wallet_filters_by_opened_at() -> None:
    resource = _FakeResource()
    repo = _repo(resource)
    now = utc_now()

    recent_trade = WalletTrade(
        id="t-recent",
        wallet_address="0xabc",
        market_id="m-recent",
        side="YES",
        entry_price=0.6,
        exit_price=None,
        size=10.0,
        stake_usdc=25.0,
        outcome="OPEN",
        pnl_usdc=None,
        opened_at=now,
        closed_at=None,
        data_source="dune",
    )
    old_trade = WalletTrade(
        id="t-old",
        wallet_address="0xabc",
        market_id="m-old",
        side="NO",
        entry_price=0.4,
        exit_price=0.5,
        size=10.0,
        stake_usdc=20.0,
        outcome="LOSS",
        pnl_usdc=-2.0,
        opened_at=now - timedelta(minutes=30),
        closed_at=now,
        data_source="dune",
    )
    repo.upsert_wallet_trade(recent_trade)
    repo.upsert_wallet_trade(old_trade)

    recent = repo.get_recent_trades_for_wallet("0xabc", within_minutes=15)

    assert [trade.id for trade in recent] == ["t-recent"]
    assert isinstance(recent[0], WalletTrade)


def test_get_recent_trades_for_wallet_skips_unparseable_rows() -> None:
    resource = _FakeResource()
    repo = _repo(resource)

    table = resource.Table("copy-trade-wallet-trades")
    table._items.append(
        {
            "id": "bad",
            "wallet_address": "0xabc",
            "market_id": "m1",
            "side": "YES",
            "outcome": "OPEN",
            "opened_at": "not-a-date",
        }
    )

    assert repo.get_recent_trades_for_wallet("0xabc", within_minutes=15) == []
