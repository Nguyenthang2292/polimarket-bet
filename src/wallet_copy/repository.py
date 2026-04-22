from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, cast

from boto3.dynamodb.conditions import Key

from src.db.engine import get_table

from .models import CopyPosition, NewPositionEvent, WalletProfile, WalletTrade
from .pagination import build_positions_page, build_wallets_page
from .query_models import PageSnapshot, TableQuery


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
            "roi_30d": profile.roi_30d,
            "roi_7d": profile.roi_7d,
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
        return self._wallet_profile_from_item(item)

    def list_all_wallet_profiles(self) -> list[WalletProfile]:
        items = self._scan_all(self._wallet_profiles)
        profiles: list[WalletProfile] = []
        for raw_item in items:
            item = cast(dict[str, Any], _to_plain(raw_item))
            if str(item.get("sk") or "") != "#PROFILE":
                continue
            profile = self._wallet_profile_from_item(item)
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
        total = 0
        response = self._wallet_profiles.scan(Select="COUNT")
        total += int(response.get("Count", 0) or 0)
        while "LastEvaluatedKey" in response:
            response = self._wallet_profiles.scan(
                Select="COUNT", ExclusiveStartKey=response["LastEvaluatedKey"]
            )
            total += int(response.get("Count", 0) or 0)
        return total

    def get_wallet_position_summary(self) -> dict[str, dict[str, Any]]:
        """Return per-wallet position summary for Wallets table enrichment."""
        copy_by_wallet: dict[str, dict[str, Any]] = {}
        for item in self.get_copy_positions_snapshot():
            wallet = str(item.get("source_wallet") or "")
            if wallet and wallet not in copy_by_wallet:
                copy_by_wallet[wallet] = item

        trades_by_wallet: dict[str, list[dict[str, Any]]] = {}
        for raw_item in self._scan_all(self._wallet_trades):
            item = cast(dict[str, Any], _to_plain(raw_item))
            if str(item.get("outcome") or "").upper() != "OPEN":
                continue
            if item.get("closed_at"):
                continue
            wallet = str(item.get("wallet_address") or "")
            if wallet:
                trades_by_wallet.setdefault(wallet, []).append(item)

        now = utc_now()
        result: dict[str, dict[str, Any]] = {}
        for wallet in set(copy_by_wallet) | set(trades_by_wallet):
            copy_text, time_left_sec = _format_copy_pos(copy_by_wallet.get(wallet), now)
            result[wallet] = {
                "wallet_pos": _format_wallet_pos(trades_by_wallet.get(wallet, [])),
                "copy_pos": copy_text,
                "time_left_sec": time_left_sec,
            }
        return result

    def query_wallets_page(self, query: TableQuery) -> PageSnapshot:
        profiles = self.list_all_wallet_profiles()
        position_summary = self.get_wallet_position_summary()
        rows = []
        for profile in profiles:
            row = self._wallet_profile_to_row(profile)
            summary = position_summary.get(profile.address, {})
            row["wallet_pos"] = str(summary.get("wallet_pos") or "-")
            row["copy_pos"] = str(summary.get("copy_pos") or "-")
            row["time_left"] = _format_time_left(int(summary.get("time_left_sec") or 0))
            rows.append(row)
        return build_wallets_page(rows, query)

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

    def get_recent_trades_for_wallet(
        self,
        wallet_address: str,
        *,
        within_minutes: int,
    ) -> list[WalletTrade]:
        cutoff = utc_now() - timedelta(minutes=max(int(within_minutes), 0))
        recent_trades: list[WalletTrade] = []
        for item in self._query_wallet_trades(wallet_address):
            trade = self._wallet_trade_from_item(item)
            if trade is None:
                continue
            if trade.opened_at >= cutoff:
                recent_trades.append(trade)
        return recent_trades

    # ------------------------------------------------------------------
    # copy_positions + unresolved queue
    # ------------------------------------------------------------------

    def record_copy_position_open(self, *, event: NewPositionEvent, position: Any) -> None:
        order_id = str(getattr(position, "order_id", "") or "")
        if not order_id:
            return
        closes_at_val = getattr(position, "closes_at", None)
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
            "status": "PENDING",
            "opened_at": utc_now().isoformat(),
            "closes_at": closes_at_val.isoformat() if isinstance(closes_at_val, datetime) else None,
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
            KeyConditionExpression=Key("status").eq("PENDING"),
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

    def get_copy_positions_snapshot(self) -> list[dict[str, Any]]:
        """Return all non-CLOSED copy positions as plain dicts for UI snapshot."""
        items = self._scan_all(self._copy_positions)
        result: list[dict[str, Any]] = []
        for raw_item in items:
            item = cast(dict[str, Any], _to_plain(raw_item))
            if str(item.get("sk") or "") != "#POS":
                continue
            status = str(item.get("status") or "").upper()
            if status == "CLOSED":
                continue
            result.append(item)
        result.sort(key=lambda x: str(x.get("opened_at") or ""), reverse=True)
        return result

    def query_positions_page(self, query: TableQuery) -> PageSnapshot:
        rows = self.list_position_rows()
        return build_positions_page(rows, query)

    def list_position_rows(self) -> list[dict[str, Any]]:
        items = self._scan_all(self._copy_positions)
        rows: list[dict[str, Any]] = []
        for raw_item in items:
            item = cast(dict[str, Any], _to_plain(raw_item))
            sk = str(item.get("sk") or "")
            if sk == "#POS":
                rows.append(self._position_item_to_row(item))
                continue
            if sk == "#UNRESOLVED":
                nested = item.get("position")
                if isinstance(nested, dict):
                    unresolved_item = cast(dict[str, Any], _to_plain(nested))
                    row = self._position_item_to_row(unresolved_item)
                    row["status"] = "UNRESOLVED"
                    rows.append(row)
        rows.sort(key=lambda x: str(x.get("opened_at") or ""), reverse=True)
        return rows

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

    @staticmethod
    def _wallet_profile_to_row(profile: WalletProfile) -> dict[str, Any]:
        return {
            "address": profile.address,
            "score": float(profile.score),
            "win_rate": float(profile.win_rate),
            "roi_90d": float(profile.roi_90d),
            "roi_30d": float(profile.roi_30d),
            "roi_7d": float(profile.roi_7d),
            "total_trades": int(profile.total_trades),
            "tracked": str(profile.is_tracked or "").upper() == "TRUE",
            "disqualified": bool(profile.is_disqualified),
            "reason": profile.disqualify_reason or "",
        }

    @staticmethod
    def _wallet_profile_from_item(item: dict[str, Any]) -> WalletProfile:
        first_seen = _parse_iso(item.get("first_seen_at")) or utc_now()
        last_active = _parse_iso(item.get("last_active_at")) or first_seen
        return WalletProfile(
            address=str(item.get("address") or ""),
            display_name=str(item.get("display_name")) if item.get("display_name") else None,
            win_rate=float(item.get("win_rate") or 0.0),
            roi_90d=float(item.get("roi_90d") or 0.0),
            roi_30d=float(item.get("roi_30d") or 0.0),
            roi_7d=float(item.get("roi_7d") or 0.0),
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

    @staticmethod
    def _wallet_trade_from_item(item: dict[str, Any]) -> WalletTrade | None:
        opened_at = _parse_iso(item.get("opened_at"))
        if opened_at is None:
            return None
        side = str(item.get("side") or "").upper()
        outcome = str(item.get("outcome") or "").upper()
        market_id = str(item.get("market_id") or "")
        wallet_address = str(item.get("wallet_address") or "")
        if side not in {"YES", "NO"}:
            return None
        if outcome not in {"WIN", "LOSS", "OPEN"}:
            return None
        if not market_id or not wallet_address:
            return None

        raw_source = str(item.get("data_source") or "").strip().lower()
        data_source = "clob_api" if raw_source == "clob_api" else "dune"
        side_value = cast("Literal['YES', 'NO']", side)
        outcome_value = cast("Literal['WIN', 'LOSS', 'OPEN']", outcome)
        data_source_value = cast("Literal['dune', 'clob_api']", data_source)

        pnl_raw = item.get("pnl_usdc")
        pnl_value: float | None = None
        if pnl_raw is not None:
            try:
                pnl_value = float(pnl_raw)
            except (TypeError, ValueError):
                pnl_value = None

        trade_id = str(item.get("id") or f"{wallet_address}#{market_id}#{opened_at.isoformat()}")
        closed_at = _parse_iso(item.get("closed_at"))
        try:
            return WalletTrade(
                id=trade_id,
                wallet_address=wallet_address,
                market_id=market_id,
                side=side_value,
                entry_price=float(item.get("entry_price") or 0.0),
                exit_price=(
                    float(item.get("exit_price"))
                    if item.get("exit_price") is not None
                    else None
                ),
                size=float(item.get("size") or 0.0),
                stake_usdc=float(item.get("stake_usdc") or 0.0),
                outcome=outcome_value,
                pnl_usdc=pnl_value,
                opened_at=opened_at,
                closed_at=closed_at,
                data_source=data_source_value,
            )
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _position_item_to_row(item: dict[str, Any]) -> dict[str, Any]:
        side = str(item.get("side") or item.get("outcome") or "").upper()
        stake_usdc = item.get("our_stake_usdc")
        if stake_usdc is None:
            stake_usdc = item.get("amount_usdc")
        if stake_usdc is None:
            stake_usdc = item.get("source_stake_usdc")

        try:
            stake_value = float(stake_usdc or 0.0)
        except (TypeError, ValueError):
            stake_value = 0.0

        pnl_raw = item.get("pnl_usdc")
        try:
            pnl_value = float(pnl_raw) if pnl_raw is not None else None
        except (TypeError, ValueError):
            pnl_value = None

        return {
            "market_id": str(item.get("market_id") or ""),
            "side": side,
            "stake_usdc": stake_value,
            "wallet": str(item.get("source_wallet") or item.get("wallet") or ""),
            "status": str(item.get("status") or "").upper(),
            "opened_at": item.get("opened_at"),
            "closes_at": item.get("closes_at") or item.get("event_detected_at"),
            "pnl_usdc": pnl_value,
        }


def _format_wallet_pos(trades: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for trade in sorted(trades, key=lambda t: str(t.get("opened_at") or ""), reverse=True):
        side = str(trade.get("side") or "").upper()
        stake = float(trade.get("stake_usdc") or 0.0)
        if side and stake > 0:
            parts.append(f"{side} ${stake:.0f}")
    return " / ".join(parts) if parts else "-"


def _format_copy_pos(item: dict[str, Any] | None, now: datetime) -> tuple[str, int]:
    if item is None:
        return "-", 0
    side = str(item.get("side") or "").upper()
    stake = float(item.get("our_stake_usdc") or 0.0)
    status = str(item.get("status") or "PENDING").upper()
    pnl_raw = item.get("pnl_usdc")
    pnl_str = f" {float(pnl_raw):+.1f}" if pnl_raw is not None else ""
    label = f"{side} ${stake:.0f}{pnl_str} {status}" if side else f"${stake:.0f} {status}"
    closes_at = _parse_iso(item.get("closes_at"))
    if closes_at is None:
        return label, 0
    remaining = max(int((closes_at - now).total_seconds()), 0)
    return label, remaining


def _format_time_left(seconds: int) -> str:
    if seconds <= 0:
        return "-"
    h, rem = divmod(int(seconds), 3600)
    m = rem // 60
    return f"{h}h{m:02d}m" if h > 0 else f"{m}m"

