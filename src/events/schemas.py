from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
import uuid

from pydantic import BaseModel, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MarketCandidateEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    condition_id: str
    token_yes: str
    token_no: str
    sport: str
    spread: float
    liquidity: float
    volume: float
    resolve_time: datetime
    implied_prob_yes: float
    created_at: datetime = Field(default_factory=utc_now)


class EnrichedSignalEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    grok_status: Literal["success", "timeout", "error"]
    agreement_ratio: float | None = None
    confidence_score: float | None = None
    source_quality: float | None = None
    grok_model: str | None = None
    raw_analysis: str | None = None
    raw_payload_ref: str | None = None
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("agreement_ratio", "confidence_score", "source_quality")
    @classmethod
    def must_be_unit_interval(cls, value: float | None) -> float | None:
        if value is not None and not (0.0 <= value <= 1.0):
            raise ValueError("Must be between 0 and 1")
        return value


class TradeDecisionEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    action: Literal["ENTER", "SKIP", "EXIT"]
    side: Literal["YES", "NO"] | None = None
    stake_usdc: float | None = None
    profile: str
    sizing_mode: str
    reasons: list[str]
    created_at: datetime = Field(default_factory=utc_now)


class ExecutionResultEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    order_id: str | None = None
    order_status: str | None = None
    success: bool
    fill_price: float | None = None
    fill_size: float | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
