from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, cast

from boto3.dynamodb.conditions import Key

from src.db.engine import get_table

from .models import CopyPosition, NewPositionEvent, WalletProfile, WalletTrade


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_decimal(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        mapping = cast(dict[Any, Any], value)
        return {str(key): _to_decimal(inner) for key, inner in mapping.items()}
    if isinstance(value, list):
        items = cast(list[Any], value)
        return [_to_decimal(item) for item in items]
    return value


def _to_plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        mapping = cast(dict[Any, Any], value)
        return {str(key): _to_plain(inner) for key, inner in mapping.items()}
    if isinstance(value, list):
        items = cast(list[Any], value)
        return [_to_plain(item) for item in items]
    return value


def _parse_iso(value: Any) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _score_sort_key(score: float) -> str:
    bounded = max(0.0, min(float(score), 999.99))
    return f"{bounded:07.2f}"


class WalletCopyRepository:
    def __init__(self, *, prefix: str = "copy-trade", resource: Any | None = None) -> None:
        self._wallet_profiles = get_table("wallet_profiles", prefix=prefix, resource=resource)
        self._wallet_trades = get_table("wallet_trades", prefix=prefix, resource=resource)
        self._copy_positions = get_table("copy_positions", prefix=prefix, resource=resource)

    # ------------------------------------------------------------------
    # wallet_profiles
    # ------------------------------------------------------------------

    def upsert_wallet_profile(self, profile: WalletProfile) -> None:
        now = utc_now().isoformat()
        item: dict[str, Any] = {
            "address": profile.address,
            "sk": "#PROFILE",
            "display_name": profile.display_name,
            "win_rate": profile.win_rate,
            "roi_90d": profile.roi_90d,
            "total_trades": profile.total_trades,
            "avg_position_size_usdc": profile.avg_position_size_usdc,
            "sharpe_ratio": profile.sharpe_ratio,
            "market_diversity": profile.market_diversity,
            "avg_hold_duration_hours": profile.avg_hold_duration_hours,
            "first_seen_at": profile.first_seen_at.isoformat(),
            "last_active_at": profile.last_active_at.isoformat(),
            "score_value": profile.score,
            "score": _score_sort_key(profile.score),
            "is_tracked": str(profile.is_tracked or "FALSE").upper(),
            "is_disqualified": bool(profile.is_disqualified),
            "disqualify_reason": profile.disqualify_reason,
            "data_source": profile.data_source,
            "updated_at": now,
        }
        self._wallet_profiles.put_item(
            Item={key: _to_decimal(value) for key, value in item.items() if value is not None}
        )

    def get_wallet_profile(self, address: str) -> WalletProfile | None:
        response = self._wallet_profiles.get_item(Key={"address": address, "sk": "#PROFILE"})
        raw_item = response.get("Item")
        if not isinstance(raw_item, dict):
            return None
        item = cast(dict[str, Any], _to_plain(raw_item))

        first_seen = _parse_iso(item.get("first_seen_at")) or utc_now()
        last_active = _parse_iso(item.get("last_active_at")) or first_seen
        return WalletProfile(
            address=str(item.get("address") or address),
            display_name=str(item.get("display_name")) if item.get("display_name") else None,
            win_rate=float(item.get("win_rate") or 0.0),
            roi_90d=float(item.get("roi_90d") or 0.0),
            total_trades=int(item.get("total_trades") or 0),
            avg_position_size_usdc=float(item.get("avg_position_size_usdc") or 0.0),
            sharpe_ratio=float(item.get("sharpe_ratio") or 0.0),
            market_diversity=int(item.get("market_diversity") or 0),
            avg_hold_duration_hours=float(item.get("avg_hold_duration_hours") or 0.0),
            first_seen_at=first_seen,
            last_active_at=last_active,
            score=float(item.get("score_value") or 0.0),
            is_tracked=str(item.get("is_tracked") or "FALSE").upper(),
            is_disqualified=bool(item.get("is_disqualified", False)),
            disqualify_reason=str(item.get("disqualify_reason")) if item.get("disqualify_reason") else None,
            data_source=("clob" if str(item.get("data_source") or "dune") == "clob" else "dune"),
        )

    def list_all_wallet_profiles(self) -> list[WalletProfile]:
        items = self._scan_all(self._wallet_profiles)
        profiles: list[WalletProfile] = []
        for raw_item in items:
            item = cast(dict[str, Any], _to_plain(raw_item))
            if str(item.get("sk") or "") != "#PROFILE":
                continue
            profile = self.get_wallet_profile(str(item.get("address") or ""))
            if profile is not None:
                profiles.append(profile)
        return profiles

    def get_tracked_wallets(self, *, limit: int = 10) -> list[str]:
        response = self._wallet_profiles.query(
            IndexName="score-index",
            KeyConditionExpression=Key("is_tracked").eq("TRUE"),
            ScanIndexForward=False,
            Limit=max(int(limit), 1),
        )
        items = cast(list[dict[str, Any]], response.get("Items", []))
        addresses = [str(_to_plain(item).get("address") or "") for item in items]
        return [address for address in addresses if address]

    def count_wallet_profiles(self) -> int:
        response = self._wallet_profiles.scan(Select="COUNT")
        return int(response.get("Count", 0) or 0)

    # ------------------------------------------------------------------
    # wallet_trades
    # ------------------------------------------------------------------

    def upsert_wallet_trade(self, trade: WalletTrade) -> None:
        payload = asdict(trade)
        payload["opened_at"] = trade.opened_at.isoformat()
        payload["closed_at"] = trade.closed_at.isoformat() if trade.closed_at else None
        self._wallet_trades.put_item(
            Item={key: _to_decimal(value) for key, value in payload.items() if value is not None}
        )

    def bulk_insert_wallet_trades(self, trades: Iterable[WalletTrade]) -> None:
        with self._wallet_trades.batch_writer() as writer:
            for trade in trades:
                payload = asdict(trade)
                payload["opened_at"] = trade.opened_at.isoformat()
                payload["closed_at"] = trade.closed_at.isoformat() if trade.closed_at else None
                writer.put_item(Item={key: _to_decimal(value) for key, value in payload.items() if value is not None})

    def close_wallet_trade(self, wallet_address: str, market_id: str, closed_at: datetime) -> None:
        records = self._query_wallet_trades(wallet_address)
        open_records = [
            item
            for item in records
            if str(item.get("market_id") or "") == market_id
            and item.get("closed_at") in {None, ""}
        ]
        if not open_records:
            return
        target = sorted(open_records, key=lambda item: str(item.get("opened_at") or ""), reverse=True)[0]
        trade_id = str(target.get("id") or "")
        if not trade_id:
            return
        self._wallet_trades.update_item(
            Key={"wallet_address": wallet_address, "id": trade_id},
            UpdateExpression=(
                "SET closed_at = :closed_at, #status = :status, data_source = :source"
            ),
            ExpressionAttributeNames={"#status": "outcome"},
            ExpressionAttributeValues={
                ":closed_at": closed_at.isoformat(),
                ":status": "OPEN",
                ":source": "clob_api",
            },
        )

    def has_recent_wallet_trade(self, *, wallet_address: str, market_id: str, within_minutes: int) -> bool:
        cutoff = utc_now() - timedelta(minutes=max(int(within_minutes), 0))
        for item in self._query_wallet_trades(wallet_address):
            if str(item.get("market_id") or "") != market_id:
                continue
            opened_at = _parse_iso(item.get("opened_at"))
            if opened_at is None:
                continue
            if opened_at >= cutoff:
                return True
        return False

    # ------------------------------------------------------------------
    # copy_positions + unresolved queue
    # ------------------------------------------------------------------

    def record_copy_position_open(self, *, event: NewPositionEvent, position: Any) -> None:
        order_id = str(getattr(position, "order_id", "") or "")
        if not order_id:
            return
        payload: dict[str, Any] = {
            "id": order_id,
            "sk": "#POS",
            "source_wallet": event.wallet_address,
            "source_trade_id": f"{event.wallet_address}#{event.market_id}#{int(event.detected_at.timestamp())}",
            "market_id": event.market_id,
            "side": event.side,
            "source_stake_usdc": event.size_usdc,
            "our_stake_usdc": float(getattr(position, "amount_usdc", 0.0) or 0.0),
            "copy_ratio": (
                float(getattr(position, "amount_usdc", 0.0) or 0.0) / max(float(event.size_usdc), 1e-9)
            ),
            "order_id": order_id,
            "entry_price": float(getattr(position, "entry_price", event.entry_price) or event.entry_price),
            "fill_price": None,
            "status": "OPEN",
            "opened_at": utc_now().isoformat(),
            "event_detected_at": event.detected_at.isoformat(),
        }
        self._copy_positions.put_item(
            Item={key: _to_decimal(value) for key, value in payload.items() if value is not None}
        )

    def close_copy_position(self, *, order_id: str, pnl_usdc: float) -> None:
        now_iso = utc_now().isoformat()
        self._copy_positions.update_item(
            Key={"id": order_id, "sk": "#POS"},
            UpdateExpression=(
                "SET #status = :status, pnl_usdc = :pnl, closed_at = :closed_at"
            ),
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":status": "CLOSED",
                ":pnl": _to_decimal(float(pnl_usdc)),
                ":closed_at": now_iso,
            },
        )

    def has_open_copy_position(self, *, market_id: str, side: str) -> bool:
        response = self._copy_positions.query(
            IndexName="status-index",
            KeyConditionExpression=Key("status").eq("OPEN"),
        )
        items = cast(list[dict[str, Any]], response.get("Items", []))
        for raw_item in items:
            item = cast(dict[str, Any], _to_plain(raw_item))
            if str(item.get("market_id") or "") == market_id and str(item.get("side") or "").upper() == side.upper():
                return True
        return False

    def add_to_unresolved_queue(self, position: dict[str, Any]) -> None:
        order_id = str(position.get("order_id") or "").strip()
        if not order_id:
            return
        payload = {
            "id": order_id,
            "sk": "#UNRESOLVED",
            "status": "UNRESOLVED",
            "opened_at": utc_now().isoformat(),
            "position": position,
        }
        self._copy_positions.put_item(Item={key: _to_decimal(value) for key, value in payload.items() if value is not None})

    def get_unresolved_positions(self) -> list[dict[str, Any]]:
        response = self._copy_positions.query(
            IndexName="status-index",
            KeyConditionExpression=Key("status").eq("UNRESOLVED"),
            ScanIndexForward=True,
        )
        items = cast(list[dict[str, Any]], response.get("Items", []))
        unresolved: list[dict[str, Any]] = []
        for raw_item in items:
            item = cast(dict[str, Any], _to_plain(raw_item))
            position = item.get("position")
            if isinstance(position, dict):
                unresolved.append(cast(dict[str, Any], position))
        return unresolved

    def remove_from_unresolved_queue(self, order_id: str) -> None:
        self._copy_positions.delete_item(Key={"id": order_id, "sk": "#UNRESOLVED"})

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _scan_all(self, table: Any) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        response = table.scan()
        items.extend(cast(list[dict[str, Any]], response.get("Items", [])))
        while "LastEvaluatedKey" in response:
            response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
            items.extend(cast(list[dict[str, Any]], response.get("Items", [])))
        return items

    def _query_wallet_trades(self, wallet_address: str) -> list[dict[str, Any]]:
        response = self._wallet_trades.query(
            KeyConditionExpression=Key("wallet_address").eq(wallet_address),
            ScanIndexForward=False,
        )
        items = cast(list[dict[str, Any]], response.get("Items", []))
        return [cast(dict[str, Any], _to_plain(item)) for item in items]

