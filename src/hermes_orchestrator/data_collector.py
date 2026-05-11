from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, cast

import httpx

from src.db.engine import get_table


@dataclass
class PerformanceSnapshot:
    """Internal metrics read from DynamoDB or runtime storage."""

    agent_win_rates: dict[str, float]
    agent_pnl_usdc: dict[str, float]
    agent_trade_counts: dict[str, int]
    ensemble_drawdown_pct: float
    consecutive_losses: int
    open_positions_count: int
    balance_usdc: float | None
    runtime_status: dict[str, Any] = field(default_factory=dict)


@dataclass
class MarketContext:
    """External market data for orchestration context."""

    btc_price_usd: float
    btc_24h_change_pct: float
    fear_greed_index: int
    fear_greed_label: str
    btc_funding_rate: float
    btc_realized_vol_24h: float


def build_dynamo_reader_from_env() -> Any:
    from src.gui.models.dynamo_reader import DynamoReader

    table_prefix = os.getenv("DYNAMODB_TABLE_PREFIX", "").strip()
    if not table_prefix:
        raise ValueError("DYNAMODB_TABLE_PREFIX is required")
    return DynamoReader(
        table_prefix=table_prefix,
        region=os.getenv("AWS_REGION", "ap-southeast-1"),
        polymarket_host=os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com"),
        polymarket_api_key=os.getenv("POLYMARKET_API_KEY", ""),
        polymarket_api_secret=os.getenv("POLYMARKET_API_SECRET", ""),
        polymarket_api_passphrase=os.getenv("POLYMARKET_API_PASSPHRASE", ""),
        polymarket_funder_address=os.getenv("POLYMARKET_FUNDER_ADDRESS", ""),
        polymarket_private_key=os.getenv("POLYMARKET_PRIVATE_KEY", ""),
        polymarket_signature_type=int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "2")),
        polygon_rpc_url=os.getenv("POLYGON_RPC_URL", ""),
    )


class DataCollector:
    FEAR_GREED_URL = "https://api.alternative.me/fng/?limit=1"
    BTC_PRICE_URL = (
        "https://api.coingecko.com/api/v3/simple/price"
        "?ids=bitcoin&vs_currencies=usd&include_24hr_change=true"
    )

    def __init__(
        self,
        dynamo_reader: Any,
        *,
        target: str = "multi_agent",
        live_controller: Any | None = None,
    ) -> None:
        if dynamo_reader is None:
            raise ValueError("dynamo_reader is required; do not run with fake performance data")
        self._dynamo = dynamo_reader
        self._target = target
        self._live_controller = live_controller

    async def collect(self) -> tuple[PerformanceSnapshot, MarketContext]:
        if self._target == "btc_auto":
            perf = await self._collect_btc_auto_performance()
        elif self._target == "live_trading":
            perf = await self._collect_live_trading_performance()
        else:
            perf = await self._collect_performance()
        ctx = await self._collect_market_context()
        return perf, ctx

    async def _collect_balance_usdc(self) -> float | None:
        if not hasattr(self._dynamo, "get_account_balance_allowance"):
            raise RuntimeError("DynamoReader.get_account_balance_allowance() is required")

        balance_payload = await asyncio.to_thread(self._dynamo.get_account_balance_allowance)
        if not isinstance(balance_payload, dict) or balance_payload.get("account_balance") is None:
            return None
        return float(cast(dict[str, Any], balance_payload)["account_balance"])

    async def _collect_open_positions_count(self) -> int:
        if not hasattr(self._dynamo, "get_open_positions"):
            return 0
        open_positions = await asyncio.to_thread(self._dynamo.get_open_positions)
        return len(open_positions or []) if isinstance(open_positions, list) else 0

    async def _collect_performance(self) -> PerformanceSnapshot:
        if not hasattr(self._dynamo, "get_multi_agent_performance"):
            raise RuntimeError("DynamoReader.get_multi_agent_performance(since_hours=24) is required")
        if not hasattr(self._dynamo, "get_open_positions"):
            raise RuntimeError("DynamoReader.get_open_positions() is required")

        metrics = await asyncio.to_thread(self._dynamo.get_multi_agent_performance, since_hours=24)
        if not isinstance(metrics, dict):
            raise RuntimeError("DynamoReader.get_multi_agent_performance() must return a mapping")

        balance_usdc = await self._collect_balance_usdc()
        open_count = await self._collect_open_positions_count()

        agent_win_rates_raw = metrics.get("agent_win_rates") or {}
        agent_pnl_raw = metrics.get("agent_pnl_usdc") or {}
        agent_trade_counts_raw = metrics.get("agent_trade_counts") or {}

        if not isinstance(agent_win_rates_raw, dict):
            raise RuntimeError("metrics.agent_win_rates must be a mapping")
        if not isinstance(agent_pnl_raw, dict):
            raise RuntimeError("metrics.agent_pnl_usdc must be a mapping")
        if not isinstance(agent_trade_counts_raw, dict):
            raise RuntimeError("metrics.agent_trade_counts must be a mapping")

        return PerformanceSnapshot(
            agent_win_rates={str(k): float(v) for k, v in agent_win_rates_raw.items()},
            agent_pnl_usdc={str(k): float(v) for k, v in agent_pnl_raw.items()},
            agent_trade_counts={str(k): int(v) for k, v in agent_trade_counts_raw.items()},
            ensemble_drawdown_pct=float(metrics.get("ensemble_drawdown_pct", 0.0)),
            consecutive_losses=int(metrics.get("consecutive_losses", 0)),
            open_positions_count=open_count,
            balance_usdc=balance_usdc,
        )

    async def _collect_btc_auto_performance(self) -> PerformanceSnapshot:
        balance_usdc = await self._collect_balance_usdc()

        session = await asyncio.to_thread(self._read_latest_btc_session)
        wins = int(_plain_number(session.get("trades_won"), 0))
        losses = int(_plain_number(session.get("trades_lost"), 0))
        trade_count = max(wins + losses, 0)
        win_rate = float(wins / trade_count) if trade_count > 0 else 0.0
        pnl_pct = float(_plain_number(session.get("pnl_pct"), 0.0))
        initial = float(_plain_number(session.get("capital_initial"), 0.0))
        current = float(_plain_number(session.get("capital_current"), initial))
        active_position = session.get("active_position")

        stopped_reason = str(session.get("stopped_reason") or "").upper()
        consecutive_losses = 1 if stopped_reason == "SL_HIT" else 0

        return PerformanceSnapshot(
            agent_win_rates={"btc_auto": win_rate},
            agent_pnl_usdc={"btc_auto": current - initial},
            agent_trade_counts={"btc_auto": trade_count},
            ensemble_drawdown_pct=max(0.0, -pnl_pct),
            consecutive_losses=consecutive_losses,
            open_positions_count=1 if isinstance(active_position, dict) else 0,
            balance_usdc=balance_usdc,
        )

    async def _collect_live_trading_performance(self) -> PerformanceSnapshot:
        from src.hermes_orchestrator.live_controller import LiveTradingController

        balance_usdc = await self._collect_balance_usdc()
        open_count = await self._collect_open_positions_count()

        controller = self._live_controller or LiveTradingController()
        status = await asyncio.to_thread(controller.status)
        runtime_status = {
            "ok": status.ok,
            "message": status.message,
            "error_code": status.error_code,
            "data": status.data or {},
        }
        live_metrics = _extract_live_trading_metrics(runtime_status, default_open_positions=open_count)

        return PerformanceSnapshot(
            agent_win_rates={"live_trading": live_metrics["win_rate"]},
            agent_pnl_usdc={"live_trading": live_metrics["pnl_usdc"]},
            agent_trade_counts={"live_trading": int(live_metrics["trade_count"])},
            ensemble_drawdown_pct=live_metrics["drawdown_pct"],
            consecutive_losses=int(live_metrics["consecutive_losses"]),
            open_positions_count=int(live_metrics["open_positions_count"]),
            balance_usdc=balance_usdc,
            runtime_status=runtime_status,
        )

    def _read_latest_btc_session(self) -> dict[str, Any]:
        table_prefix = os.getenv("DYNAMODB_TABLE_PREFIX", "polymarket-bot")
        try:
            table = get_table("btc_auto_sessions", prefix=table_prefix)
            pointer = table.get_item(Key={"pk": "BTC_SESSION_LATEST", "sk": "META"}).get("Item")
            if not isinstance(pointer, dict):
                return {}
            session_id = str(_plain_value(pointer).get("session_id") or "")
            if not session_id:
                return {}
            item = table.get_item(Key={"pk": f"BTC_SESSION#{session_id}", "sk": "META"}).get("Item")
            if not isinstance(item, dict):
                return {}
            return cast(dict[str, Any], _plain_value(item))
        except Exception:
            return {}

    async def _collect_market_context(self) -> MarketContext:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                fg = await client.get(self.FEAR_GREED_URL)
                btc = await client.get(self.BTC_PRICE_URL)
                fg.raise_for_status()
                btc.raise_for_status()
            fg_data = fg.json()["data"][0]
            btc_data = btc.json()["bitcoin"]
        except Exception:
            return MarketContext(
                btc_price_usd=0.0,
                btc_24h_change_pct=0.0,
                fear_greed_index=50,
                fear_greed_label="Neutral",
                btc_funding_rate=0.0,
                btc_realized_vol_24h=0.0,
            )

        return MarketContext(
            btc_price_usd=_plain_number(btc_data.get("usd"), 0.0) if isinstance(btc_data, dict) else 0.0,
            btc_24h_change_pct=(
                _plain_number(btc_data.get("usd_24h_change"), 0.0) if isinstance(btc_data, dict) else 0.0
            ),
            fear_greed_index=int(_plain_number(fg_data.get("value"), 50)) if isinstance(fg_data, dict) else 50,
            fear_greed_label=(
                str(fg_data.get("value_classification") or "Neutral") if isinstance(fg_data, dict) else "Neutral"
            ),
            btc_funding_rate=0.0,
            btc_realized_vol_24h=0.0,
        )


def _plain_number(value: Any, default: float) -> float:
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _plain_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        mapping = cast(dict[Any, Any], value)
        return {str(key): _plain_value(item) for key, item in mapping.items()}
    if isinstance(value, list):
        return [_plain_value(item) for item in value]
    return value


def _extract_live_trading_metrics(
    runtime_status: dict[str, Any],
    *,
    default_open_positions: int,
) -> dict[str, float]:
    data = runtime_status.get("data")
    data = data if isinstance(data, dict) else {}
    ok = bool(runtime_status.get("ok"))
    scan_state = str(data.get("scan_state") or "").strip().upper()
    engine_state = str(data.get("engine_state") or "").strip().upper()
    error_code = str(runtime_status.get("error_code") or "").strip()

    pnl_usdc = _first_number(data, ("pnl_usdc", "session_pnl_usdc", "realized_pnl_usdc"), 0.0)
    trade_count = int(_first_number(data, ("trade_count", "session_trade_count", "closed_trades_count"), 0.0))
    wins = _first_number(data, ("wins", "trades_won"), 0.0)
    losses = _first_number(data, ("losses", "trades_lost"), 0.0)
    win_rate = _first_number(data, ("win_rate", "session_win_rate"), 0.0)
    if not win_rate and wins + losses > 0:
        win_rate = wins / (wins + losses)
    if trade_count <= 0 and wins + losses > 0:
        trade_count = int(wins + losses)

    drawdown_pct = _first_number(data, ("drawdown_pct", "daily_loss_pct", "ensemble_drawdown_pct"), 0.0)
    consecutive_losses = int(_first_number(data, ("consecutive_losses", "loss_streak"), 0.0))
    if not ok or error_code or scan_state == "ERROR" or engine_state == "ERROR":
        drawdown_pct = max(drawdown_pct, 100.0)
        consecutive_losses = max(consecutive_losses, 1)

    open_positions_count = int(_first_number(data, ("open_positions_count", "open_orders_count"), default_open_positions))
    return {
        "win_rate": float(win_rate),
        "pnl_usdc": float(pnl_usdc),
        "trade_count": float(trade_count),
        "drawdown_pct": max(float(drawdown_pct), 0.0),
        "consecutive_losses": float(max(consecutive_losses, 0)),
        "open_positions_count": float(max(open_positions_count, 0)),
    }


def _first_number(data: dict[str, Any], keys: tuple[str, ...], default: float) -> float:
    for key in keys:
        if key not in data:
            continue
        return _plain_number(data.get(key), default)
    return float(default)
