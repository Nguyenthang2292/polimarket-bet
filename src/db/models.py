from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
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


@dataclass(frozen=True)
class DynamoTableDefinition:
    logical_name: str
    partition_key: str = "pk"
    sort_key: str = "sk"


TABLE_DEFINITIONS: dict[str, DynamoTableDefinition] = {
    "market_snapshots": DynamoTableDefinition(logical_name="market_snapshots"),
    "external_signals": DynamoTableDefinition(logical_name="external_signals"),
    "opportunities": DynamoTableDefinition(logical_name="opportunities"),
    "risk_profile_configs": DynamoTableDefinition(logical_name="risk_profile_configs"),
    "trade_decisions": DynamoTableDefinition(logical_name="trade_decisions"),
    "positions": DynamoTableDefinition(logical_name="positions"),
}
