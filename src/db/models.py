from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class GrokStatus(str, Enum):
    SUCCESS = "success"
    TIMEOUT = "timeout"
    ERROR = "error"


class TradeAction(str, Enum):
    ENTER = "ENTER"
    SKIP = "SKIP"
    EXIT = "EXIT"


class PositionState(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    PENDING = "PENDING"


class MarketSnapshot(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    condition_id: str
    token_yes: str
    token_no: str
    sport: str
    spread: float
    liquidity: float
    volume: float
    resolve_time: datetime
    raw_payload: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ExternalSignal(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    grok_status: GrokStatus
    agreement_ratio: float | None = None
    confidence_score: float | None = None
    predicted_yes_probability: float | None = None
    source_quality: float | None = None
    raw_payload_ref: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Opportunity(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    side: str
    implied_prob_market: float
    implied_prob_grok: float
    edge_score: float
    final_confidence: float
    rank: int | None = None
    created_at: datetime = Field(default_factory=utc_now)


class RiskProfileConfig(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    max_loss_day_pct: float
    max_stake_trade_pct: float
    max_open_positions: int
    kelly_fraction: float
    kelly_cap_pct: float
    martingale_strategy: str = "CLASSIC"
    martingale_max_steps: int = 5
    martingale_max_exposure_pct: float = 10.0


class TradeDecision(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    action: TradeAction
    reasons: list[str]
    profile: str
    sizing_mode: str
    stake_usdc: float | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Position(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    order_id: str | None = None
    market_id: str
    entry_price: float
    size: float
    pnl_unrealized: float = 0.0
    state: PositionState = PositionState.PENDING
    exit_reason: str | None = None
    opened_at: datetime = Field(default_factory=utc_now)
    closed_at: datetime | None = None


class MartingaleSessionStatus(str, Enum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    ABANDONED = "ABANDONED"


class MartingaleEventType(str, Enum):
    SESSION_STARTED = "SESSION_STARTED"
    STEP_ADVANCED = "STEP_ADVANCED"
    STEP_HELD = "STEP_HELD"
    SESSION_RESET = "SESSION_RESET"
    CAP_HIT = "CAP_HIT"
    SESSION_ABANDONED = "SESSION_ABANDONED"


class MartingaleSession(BaseModel):
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source: str = "live"
    strategy: str
    resolved_strategy: str | None = None
    status: MartingaleSessionStatus = MartingaleSessionStatus.ACTIVE
    step: int = 0
    base_stake: float
    current_stake: float
    accumulated_pnl: float = 0.0
    max_steps: int
    max_exposure_pct: float
    profile: str
    strategy_state: dict[str, Any] = Field(default_factory=dict)
    trigger_position_id: str
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class MartingaleEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source: str = "live"
    session_id: str
    event_type: MartingaleEventType
    position_id: str
    realized_pnl: float
    accumulated_pnl: float
    step_before: int
    step_after: int
    stake_before: float
    stake_after: float
    cap_hit: bool = False
    cap_reason: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


@dataclass(frozen=True)
class DynamoGlobalSecondaryIndexDefinition:
    name: str
    partition_key: str
    sort_key: str | None = None
    projection_type: str = "ALL"


@dataclass(frozen=True)
class DynamoTableDefinition:
    logical_name: str
    partition_key: str = "pk"
    sort_key: str = "sk"
    gsis: tuple[DynamoGlobalSecondaryIndexDefinition, ...] = ()


TABLE_DEFINITIONS: dict[str, DynamoTableDefinition] = {
    "market_snapshots": DynamoTableDefinition(logical_name="market_snapshots"),
    "external_signals": DynamoTableDefinition(logical_name="external_signals"),
    "opportunities": DynamoTableDefinition(logical_name="opportunities"),
    "risk_profile_configs": DynamoTableDefinition(logical_name="risk_profile_configs"),
    "trade_decisions": DynamoTableDefinition(logical_name="trade_decisions"),
    "positions": DynamoTableDefinition(logical_name="positions"),
    "martingale_sessions": DynamoTableDefinition(logical_name="martingale_sessions"),
    "martingale_events": DynamoTableDefinition(logical_name="martingale_events"),
    "paper_positions": DynamoTableDefinition(
        logical_name="paper_positions",
        gsis=(
            DynamoGlobalSecondaryIndexDefinition(
                name="gsi_session_id",
                partition_key="session_id",
                sort_key="opened_at",
            ),
            DynamoGlobalSecondaryIndexDefinition(
                name="gsi_state",
                partition_key="state",
                sort_key="opened_at",
            ),
        ),
    ),
    "paper_price_snapshots": DynamoTableDefinition(logical_name="paper_price_snapshots"),
    "paper_sessions": DynamoTableDefinition(
        logical_name="paper_sessions",
        gsis=(
            DynamoGlobalSecondaryIndexDefinition(
                name="gsi_status",
                partition_key="status",
                sort_key="last_updated_at",
            ),
        ),
    ),
    "btc_auto_sessions": DynamoTableDefinition(
        logical_name="btc_auto_sessions",
        gsis=(
            DynamoGlobalSecondaryIndexDefinition(
                name="gsi_status",
                partition_key="status",
                sort_key="started_at",
            ),
        ),
    ),
    "btc_auto_trades": DynamoTableDefinition(
        logical_name="btc_auto_trades",
        gsis=(
            DynamoGlobalSecondaryIndexDefinition(
                name="gsi_session_id",
                partition_key="session_id",
                sort_key="placed_at",
            ),
            DynamoGlobalSecondaryIndexDefinition(
                name="gsi_status",
                partition_key="status",
                sort_key="placed_at",
            ),
        ),
    ),
    "btc_auto_dca_state": DynamoTableDefinition(logical_name="btc_auto_dca_state"),
    "wallet_profiles": DynamoTableDefinition(
        logical_name="wallet_profiles",
        partition_key="address",
        sort_key="sk",
        gsis=(
            DynamoGlobalSecondaryIndexDefinition(
                name="score-index",
                partition_key="is_tracked",
                sort_key="score",
            ),
        ),
    ),
    "wallet_trades": DynamoTableDefinition(
        logical_name="wallet_trades",
        partition_key="wallet_address",
        sort_key="id",
        gsis=(
            DynamoGlobalSecondaryIndexDefinition(
                name="market-index",
                partition_key="market_id",
                sort_key="opened_at",
            ),
        ),
    ),
    "copy_positions": DynamoTableDefinition(
        logical_name="copy_positions",
        partition_key="id",
        sort_key="sk",
        gsis=(
            DynamoGlobalSecondaryIndexDefinition(
                name="wallet-index",
                partition_key="source_wallet",
                sort_key="opened_at",
            ),
            DynamoGlobalSecondaryIndexDefinition(
                name="status-index",
                partition_key="status",
                sort_key="opened_at",
            ),
        ),
    ),
}


