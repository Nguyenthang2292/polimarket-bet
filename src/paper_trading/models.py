from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import uuid

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PaperPositionState(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    RESOLVED = "RESOLVED"


class PaperResolveOutcome(str, Enum):
    WIN = "WIN"
    LOSS = "LOSS"
    PUSH = "PUSH"


class PaperSessionStatus(str, Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class PaperPosition(BaseModel):
    pk: str | None = None
    sk: str | None = None
    position_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    market_id: str
    condition_id: str
    question: str = ""
    sport: str = "unknown"
    side: str
    entry_price: float
    stake_usdc: float
    shares: float
    state: PaperPositionState = PaperPositionState.OPEN
    current_price: float | None = None
    unrealized_pnl: float = 0.0
    exit_price: float | None = None
    pnl_realized: float | None = None
    resolve_outcome: PaperResolveOutcome | None = None
    resolve_result: str | None = None
    decision_id: str | None = None
    edge_score: float | None = None
    final_confidence: float | None = None
    implied_prob_market: float | None = None
    implied_prob_grok: float | None = None
    opened_at: datetime = Field(default_factory=utc_now)
    closed_at: datetime | None = None
    resolved_at: datetime | None = None
    resolve_time: datetime | None = None   # market expiry / end time
    ttl: int | None = None


class PaperPriceSnapshot(BaseModel):
    pk: str | None = None
    sk: str | None = None
    market_id: str
    yes_price: float | None = None
    no_price: float | None = None
    mid_price: float | None = None
    liquidity: float | None = None
    snapshot_at: datetime = Field(default_factory=utc_now)
    ttl: int | None = None


class PaperSession(BaseModel):
    pk: str | None = None
    sk: str = "META"
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = "Paper Session"
    starting_bankroll: float
    current_bankroll: float
    allocated_usdc: float = 0.0
    available_usdc: float
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    total_pnl: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    sharpe_ratio: float = 0.0
    max_drawdown: float = 0.0
    bankroll_history: list[float] = Field(default_factory=list)
    status: PaperSessionStatus = PaperSessionStatus.ACTIVE
    started_at: datetime = Field(default_factory=utc_now)
    last_updated_at: datetime = Field(default_factory=utc_now)
    ttl: int | None = None


class ReplayResult(BaseModel):
    strategy: str
    total_pnl: float
    max_drawdown: float
    win_rate: float
    max_consecutive_losses: int
    bankroll_curve: list[float] = Field(default_factory=list)
