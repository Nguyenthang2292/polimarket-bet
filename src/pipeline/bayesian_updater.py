from __future__ import annotations

import hashlib
import os
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import structlog

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent


logger = structlog.get_logger()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _float_env(name: str, default: float) -> float:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _probability_bounds() -> tuple[float, float]:
    min_prob = _float_env("BAYES_MIN_PROB", 0.01)
    max_prob = _float_env("BAYES_MAX_PROB", 0.99)
    if not (0.0 < min_prob < max_prob < 1.0):
        return 0.01, 0.99
    return min_prob, max_prob


def _clamp_probability(value: float) -> float:
    low, high = _probability_bounds()
    return _clamp(value, low, high)


def _resolve_weights() -> tuple[float, float, float]:
    default = (0.50, 0.25, 0.25)
    confidence = _float_env("BAYES_WEIGHT_CONFIDENCE", default[0])
    agreement = _float_env("BAYES_WEIGHT_AGREEMENT", default[1])
    source_quality = _float_env("BAYES_WEIGHT_SOURCE_QUALITY", default[2])
    values = (confidence, agreement, source_quality)
    if any(weight < 0 for weight in values):
        logger.warning("bayesian_updater.invalid_reliability_weights_negative")
        return default
    total = sum(values)
    if total <= 0:
        logger.warning("bayesian_updater.invalid_reliability_weights_sum_zero")
        return default
    return (
        confidence / total,
        agreement / total,
        source_quality / total,
    )


def _resolve_reliability(signal: EnrichedSignalEvent) -> float:
    confidence_w, agreement_w, source_w = _resolve_weights()
    confidence = signal.confidence_score if signal.confidence_score is not None else 0.5
    agreement = signal.agreement_ratio if signal.agreement_ratio is not None else 0.5
    source_quality = signal.source_quality if signal.source_quality is not None else 0.5
    raw_reliability = (confidence_w * confidence) + (agreement_w * agreement) + (source_w * source_quality)
    min_rel = _float_env("BAYES_RELIABILITY_MIN", 0.0)
    max_rel = _float_env("BAYES_RELIABILITY_MAX", 0.85)
    if min_rel > max_rel:
        min_rel, max_rel = 0.0, 0.85
    return _clamp(raw_reliability, min_rel, max_rel)


def _max_single_update_pp() -> float:
    return max(_float_env("BAYES_MAX_SINGLE_UPDATE_PP", 0.25), 0.0)


def posterior_from_likelihood(
    *,
    prior: float,
    p_evidence_if_yes: float,
    p_evidence_if_no: float,
) -> float:
    numerator = p_evidence_if_yes * prior
    denominator = numerator + p_evidence_if_no * (1.0 - prior)
    if denominator <= 0:
        return prior
    return numerator / denominator


def _posterior_from_likelihood_ratio(prior: float, likelihood_ratio: float) -> float:
    prior_odds = prior / (1.0 - prior)
    posterior_odds = prior_odds * likelihood_ratio
    return posterior_odds / (1.0 + posterior_odds)


def _inferred_likelihood_ratio(prior_yes: float, model_yes: float) -> float:
    prior_odds = prior_yes / (1.0 - prior_yes)
    model_odds = model_yes / (1.0 - model_yes)
    if prior_odds <= 0:
        return 1.0
    return model_odds / prior_odds


def _cap_single_update(prior_yes: float, posterior_yes: float) -> tuple[float, bool]:
    delta = posterior_yes - prior_yes
    max_delta = _max_single_update_pp()
    if abs(delta) <= max_delta:
        return posterior_yes, False
    if delta > 0:
        return prior_yes + max_delta, True
    return prior_yes - max_delta, True


def _normalize_analysis(text: str) -> str:
    return " ".join(text.split()).strip().lower()


def _round_for_hash(value: float | None) -> str:
    if value is None:
        return "none"
    return f"{value:.4f}"


def _evidence_hash(signal: EnrichedSignalEvent) -> str:
    if signal.raw_payload_ref:
        payload = f"raw_payload_ref:{signal.raw_payload_ref.strip()}"
    elif signal.raw_analysis:
        payload = f"raw_analysis:{_normalize_analysis(signal.raw_analysis)}"
    else:
        payload = (
            f"market_id:{signal.market_id}|"
            f"source:{signal.enrichment_source}|"
            f"pred:{_round_for_hash(signal.predicted_yes_probability)}|"
            f"conf:{_round_for_hash(signal.confidence_score)}|"
            f"agree:{_round_for_hash(signal.agreement_ratio)}|"
            f"quality:{_round_for_hash(signal.source_quality)}"
        )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _market_anchor_warning_pp() -> float:
    return max(_float_env("BAYES_MARKET_REANCHOR_WARNING_PP", 0.35), 0.0)


@dataclass(frozen=True)
class BayesianUpdateResult:
    market_id: str
    prior_yes: float
    raw_model_yes: float
    posterior_yes: float
    likelihood_ratio: float
    adjusted_likelihood_ratio: float
    reliability: float
    evidence_hash: str
    duplicate_evidence: bool
    update_count: int
    capped: bool
    market_anchor_gap: float
    updated_at: datetime = field(default_factory=_utc_now)


@dataclass
class BayesianMarketState:
    market_id: str
    posterior_yes: float
    last_evidence_hash: str | None
    update_count: int
    updated_at: datetime
    log: deque[BayesianUpdateResult]
    last_result: BayesianUpdateResult | None = None


class BayesianStateStore:
    def __init__(self, max_updates_per_market: int | None = None) -> None:
        configured = max_updates_per_market if max_updates_per_market is not None else _int_env("BAYES_UPDATE_LOG_SIZE", 20)
        self._max_updates = max(1, int(configured))
        self._states: dict[str, BayesianMarketState] = {}

    def get(self, market_id: str) -> BayesianMarketState | None:
        return self._states.get(str(market_id))

    def push_result(self, result: BayesianUpdateResult) -> None:
        market_id = str(result.market_id)
        existing = self._states.get(market_id)
        if existing is None:
            log: deque[BayesianUpdateResult] = deque(maxlen=self._max_updates)
            log.append(result)
            self._states[market_id] = BayesianMarketState(
                market_id=market_id,
                posterior_yes=result.posterior_yes,
                last_evidence_hash=result.evidence_hash,
                update_count=result.update_count,
                updated_at=result.updated_at,
                log=log,
                last_result=result,
            )
            return
        existing.posterior_yes = result.posterior_yes
        existing.last_evidence_hash = result.evidence_hash
        existing.update_count = result.update_count
        existing.updated_at = result.updated_at
        existing.log.append(result)
        existing.last_result = result

    def prune_stale(self, max_age_sec: float) -> int:
        ttl = max(float(max_age_sec), 0.0)
        if ttl <= 0:
            return 0
        cutoff = _utc_now() - timedelta(seconds=ttl)
        removed = 0
        for market_id, state in list(self._states.items()):
            if state.updated_at < cutoff:
                self._states.pop(market_id, None)
                removed += 1
        return removed


class BayesianUpdater:
    def __init__(self, state_store: BayesianStateStore | None = None) -> None:
        self._store = state_store or BayesianStateStore()

    def update_signal(
        self,
        *,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
    ) -> EnrichedSignalEvent:
        if signal.enrichment_status != "success":
            return signal
        if signal.predicted_yes_probability is None:
            return signal

        raw_model_yes = _clamp_probability(signal.predicted_yes_probability)
        current_market_yes = _clamp_probability(candidate.implied_prob_yes)
        state = self._store.get(candidate.market_id)
        prior_yes = _clamp_probability(state.posterior_yes) if state is not None else current_market_yes
        evidence_hash = _evidence_hash(signal)
        market_anchor_gap = abs(prior_yes - current_market_yes)

        if market_anchor_gap > _market_anchor_warning_pp():
            logger.warning(
                "bayesian_updater.market_anchor_gap_high",
                market_id=candidate.market_id,
                prior_yes=prior_yes,
                market_yes=current_market_yes,
                anchor_gap=market_anchor_gap,
            )

        if state is not None and state.last_evidence_hash == evidence_hash:
            last = state.last_result
            return signal.model_copy(
                update={
                    "base_predicted_yes_probability": signal.predicted_yes_probability,
                    "bayesian_prior_yes_probability": prior_yes,
                    "bayesian_posterior_yes_probability": _clamp_probability(state.posterior_yes),
                    "bayesian_likelihood_ratio": last.likelihood_ratio if last is not None else None,
                    "bayesian_adjusted_likelihood_ratio": last.adjusted_likelihood_ratio if last is not None else None,
                    "bayesian_reliability": last.reliability if last is not None else None,
                    "bayesian_update_count": state.update_count,
                    "bayesian_evidence_hash": evidence_hash,
                    "bayesian_duplicate_evidence": True,
                    "bayesian_posterior_capped": False,
                    "bayesian_market_anchor_gap": market_anchor_gap,
                }
            )

        reliability = _resolve_reliability(signal)
        raw_lr = _inferred_likelihood_ratio(prior_yes, raw_model_yes)
        adjusted_lr = raw_lr**reliability
        posterior_yes = _posterior_from_likelihood_ratio(prior_yes, adjusted_lr)
        posterior_yes, capped = _cap_single_update(prior_yes, posterior_yes)
        posterior_yes = _clamp_probability(posterior_yes)
        update_count = (state.update_count + 1) if state is not None else 1

        result = BayesianUpdateResult(
            market_id=candidate.market_id,
            prior_yes=prior_yes,
            raw_model_yes=raw_model_yes,
            posterior_yes=posterior_yes,
            likelihood_ratio=raw_lr,
            adjusted_likelihood_ratio=adjusted_lr,
            reliability=reliability,
            evidence_hash=evidence_hash,
            duplicate_evidence=False,
            update_count=update_count,
            capped=capped,
            market_anchor_gap=market_anchor_gap,
        )
        self._store.push_result(result)

        return signal.model_copy(
            update={
                "base_predicted_yes_probability": signal.predicted_yes_probability,
                "bayesian_prior_yes_probability": prior_yes,
                "bayesian_posterior_yes_probability": posterior_yes,
                "bayesian_likelihood_ratio": raw_lr,
                "bayesian_adjusted_likelihood_ratio": adjusted_lr,
                "bayesian_reliability": reliability,
                "bayesian_update_count": update_count,
                "bayesian_evidence_hash": evidence_hash,
                "bayesian_duplicate_evidence": False,
                "bayesian_posterior_capped": capped,
                "bayesian_market_anchor_gap": market_anchor_gap,
            }
        )
