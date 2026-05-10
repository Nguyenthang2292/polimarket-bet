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
    enrichment_status: Literal["success", "error", "failed", "degraded"]
    agreement_ratio: float | None = None
    confidence_score: float | None = None
    predicted_yes_probability: float | None = None
    base_predicted_yes_probability: float | None = None
    source_quality: float | None = None
    bayesian_prior_yes_probability: float | None = None
    bayesian_posterior_yes_probability: float | None = None
    bayesian_likelihood_ratio: float | None = None
    bayesian_adjusted_likelihood_ratio: float | None = None
    bayesian_reliability: float | None = None
    bayesian_update_count: int = 0
    bayesian_evidence_hash: str | None = None
    bayesian_duplicate_evidence: bool = False
    bayesian_posterior_capped: bool = False
    bayesian_market_anchor_gap: float | None = None
    enrichment_source: Literal[
        "serp",
        "grok",
        "gemini_search",
        "pytrends_only",
        "serp_gemini",
        "sentiment",
    ] | None = None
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

    @field_validator(
        "agreement_ratio",
        "confidence_score",
        "predicted_yes_probability",
        "base_predicted_yes_probability",
        "source_quality",
        "bayesian_prior_yes_probability",
        "bayesian_posterior_yes_probability",
        "bayesian_reliability",
        "bayesian_market_anchor_gap",
    )
    @classmethod
    def must_be_unit_interval(cls, value: float | None) -> float | None:
        if value is not None and not (0.0 <= value <= 1.0):
            raise ValueError("Must be between 0 and 1")
        return value

    @field_validator("bayesian_likelihood_ratio", "bayesian_adjusted_likelihood_ratio")
    @classmethod
    def must_be_positive_ratio(cls, value: float | None) -> float | None:
        if value is not None and value <= 0.0:
            raise ValueError("Must be greater than 0")
        return value

    @field_validator("bayesian_update_count")
    @classmethod
    def must_be_non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("Must be non-negative")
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
    execution_role: Literal["MAKER", "TAKER"] | None = None
    execution_order_type: Literal["GTC", "GTD", "FAK", "FOK"] | None = None
    execution_price_mode: Literal["post_only", "marketable_limit"] | None = None
    market_category: Literal["finance", "sports", "entertainment", "other"] | None = None
    nash_target_maker_ratio: float | None = None
    nash_observed_maker_ratio: float | None = None
    nash_observed_taker_ratio: float | None = None
    nash_observed_contrarian_ratio: float | None = None
    nash_contrarian: bool = False
    nash_crowd_regime: Literal["rational", "neutral", "emotional"] | None = None
    nash_reason: str | None = None
    model_yes_probability: float | None = None
    market_yes_probability: float | None = None
    edge_score: float | None = None
    final_confidence: float | None = None
    information_entropy_bits: float | None = None
    information_kl_bits: float | None = None
    information_ev_per_share: float | None = None
    information_gate_passed: bool | None = None
    information_gate_reason: str | None = None
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator(
        "nash_target_maker_ratio",
        "nash_observed_maker_ratio",
        "nash_observed_taker_ratio",
        "nash_observed_contrarian_ratio",
        "final_confidence",
        "model_yes_probability",
        "market_yes_probability",
    )
    @classmethod
    def must_be_unit_interval(cls, value: float | None) -> float | None:
        if value is not None and not (0.0 <= value <= 1.0):
            raise ValueError("Must be between 0 and 1")
        return value

    @field_validator("edge_score")
    @classmethod
    def edge_score_in_bounds(cls, value: float | None) -> float | None:
        if value is not None and not (-1.0 <= value <= 1.0):
            raise ValueError("Must be between -1 and 1")
        return value

    @model_validator(mode="after")
    def validate_execution_consistency(self) -> TradeDecisionEvent:
        role = self.execution_role
        order_type = self.execution_order_type
        price_mode = self.execution_price_mode

        if role == "MAKER" and order_type is not None and order_type not in {"GTC", "GTD"}:
            raise ValueError("MAKER execution_role requires execution_order_type in {GTC, GTD}")
        if role == "TAKER" and order_type is not None and order_type not in {"FAK", "FOK"}:
            raise ValueError("TAKER execution_role requires execution_order_type in {FAK, FOK}")
        if price_mode == "post_only" and role != "MAKER":
            raise ValueError("execution_price_mode=post_only requires execution_role=MAKER")
        if price_mode == "marketable_limit" and role != "TAKER":
            raise ValueError("execution_price_mode=marketable_limit requires execution_role=TAKER")
        return self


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
