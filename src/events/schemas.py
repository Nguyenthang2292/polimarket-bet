from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
import uuid

from pydantic import BaseModel, Field, field_validator, model_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MarketCandidateEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    condition_id: str
    token_yes: str
    token_no: str
    sport: str
    market_question: str | None = None
    market_title: str | None = None
    event_title: str | None = None
    spread: float
    liquidity: float
    volume: float
    resolve_time: datetime
    implied_prob_yes: float
    created_at: datetime = Field(default_factory=utc_now)
    game_start_time: datetime | None = None  # kickoff/tip-off time from gameStartTime
    outcome_labels: list[str] = Field(default_factory=list)


class EnrichedSignalEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    enrichment_status: Literal["success", "error"]
    agreement_ratio: float | None = None
    confidence_score: float | None = None
    predicted_yes_probability: float | None = None
    source_quality: float | None = None
    enrichment_source: Literal["serp", "grok", "gemini_search", "pytrends_only", "serp_gemini"] | None = None
    raw_analysis: str | None = None
    raw_payload_ref: str | None = None
    degraded: bool = False
    missing_sources: list[str] = Field(default_factory=list)
    penalty_applied: float = 0.0
    fallback_used: bool = False
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _apply_legacy_field_aliases(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "enrichment_status" not in payload and "grok_status" in payload:
            payload["enrichment_status"] = payload["grok_status"]
        if "enrichment_source" not in payload and "grok_model" in payload:
            payload["enrichment_source"] = payload["grok_model"]
        return payload

    @field_validator("agreement_ratio", "confidence_score", "predicted_yes_probability", "source_quality")
    @classmethod
    def must_be_unit_interval(cls, value: float | None) -> float | None:
        if value is not None and not (0.0 <= value <= 1.0):
            raise ValueError("Must be between 0 and 1")
        return value

    @property
    def grok_status(self) -> str:
        return self.enrichment_status

    @property
    def grok_model(self) -> str | None:
        return self.enrichment_source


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
