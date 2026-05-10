from __future__ import annotations

from dataclasses import dataclass

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.information_metrics import (
    binary_entropy_bits,
    binary_kl_bits,
    clamp_probability,
    expected_value_per_share,
    resolve_information_side,
)


@dataclass(frozen=True)
class InformationGateConfig:
    enabled: bool
    min_kl_bits: float
    max_kl_bits: float
    min_entropy_bits: float
    max_entropy_bits: float
    require_ev_positive: bool
    prob_clip_min: float
    prob_clip_max: float

    @classmethod
    def from_settings(cls, settings: any) -> InformationGateConfig:
        return cls(
            enabled=getattr(settings, "information_gate_enabled", False),
            min_kl_bits=getattr(settings, "information_min_kl_bits", 0.05),
            max_kl_bits=getattr(settings, "information_max_kl_bits", 0.30),
            min_entropy_bits=getattr(settings, "information_min_entropy_bits", 0.20),
            max_entropy_bits=getattr(settings, "information_max_entropy_bits", 0.98),
            require_ev_positive=getattr(settings, "information_require_ev_positive", True),
            prob_clip_min=getattr(settings, "information_prob_clip_min", 0.01),
            prob_clip_max=getattr(settings, "information_prob_clip_max", 0.99),
        )


@dataclass(frozen=True)
class InformationMetrics:
    p_market: float
    p_model: float
    entropy_bits: float
    kl_bits: float
    ev_per_share: float
    side: str


@dataclass(frozen=True)
class InformationGateResult:
    approved: bool
    metrics: InformationMetrics | None
    reason: str


class InformationMetricsGate:
    def __init__(self, config: InformationGateConfig) -> None:
        self.config = config

    def evaluate(
        self,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
    ) -> InformationGateResult:
        if not self.config.enabled:
            return InformationGateResult(approved=True, metrics=None, reason="information_gate_disabled")

        p_model_raw = (
            signal.bayesian_posterior_yes_probability
            if signal.bayesian_posterior_yes_probability is not None
            else signal.predicted_yes_probability
        )

        if p_model_raw is None:
            return InformationGateResult(approved=False, metrics=None, reason="missing_model_probability")

        p_market_raw = candidate.implied_prob_yes
        if not (0.0 < p_market_raw < 1.0):
            return InformationGateResult(
                approved=False,
                metrics=None,
                reason=f"invalid_market_probability p_market={p_market_raw:.3f}",
            )

        # Apply clipping for metrics calculation
        p_model = clamp_probability(p_model_raw, self.config.prob_clip_min, self.config.prob_clip_max)
        p_market = clamp_probability(p_market_raw, self.config.prob_clip_min, self.config.prob_clip_max)

        # Entropy gate must evaluate market uncertainty, not model certainty.
        entropy = binary_entropy_bits(p_market)
        kl = binary_kl_bits(p_model, p_market)
        side = resolve_information_side(p_model, p_market)
        ev = expected_value_per_share(p_model, p_market, side)

        metrics = InformationMetrics(
            p_market=p_market,
            p_model=p_model,
            entropy_bits=entropy,
            kl_bits=kl,
            ev_per_share=ev,
            side=side,
        )

        # Hard Gate Rules
        if entropy < self.config.min_entropy_bits:
            return InformationGateResult(
                approved=False,
                metrics=metrics,
                reason=(
                    f"entropy_below_min entropy={entropy:.3f} min={self.config.min_entropy_bits:.3f} "
                    f"p_model={p_model:.3f}"
                ),
            )

        if entropy > self.config.max_entropy_bits:
            return InformationGateResult(
                approved=False,
                metrics=metrics,
                reason=(
                    f"entropy_above_max entropy={entropy:.3f} max={self.config.max_entropy_bits:.3f} "
                    f"p_model={p_model:.3f}"
                ),
            )

        if kl < self.config.min_kl_bits:
            return InformationGateResult(
                approved=False,
                metrics=metrics,
                reason=(
                    f"kl_below_min kl={kl:.3f} min={self.config.min_kl_bits:.3f} "
                    f"p_model={p_model:.3f} p_market={p_market:.3f}"
                ),
            )

        if kl > self.config.max_kl_bits:
            return InformationGateResult(
                approved=False,
                metrics=metrics,
                reason=(
                    f"kl_overconfidence_guard kl={kl:.3f} max={self.config.max_kl_bits:.3f} "
                    f"p_model={p_model:.3f} p_market={p_market:.3f}"
                ),
            )

        if self.config.require_ev_positive and ev <= 0:
            return InformationGateResult(
                approved=False,
                metrics=metrics,
                reason=f"ev_non_positive ev={ev:.4f} side={side} p_model={p_model:.3f} p_market={p_market:.3f}",
            )

        return InformationGateResult(
            approved=True,
            metrics=metrics,
            reason=f"information_gate_passed entropy={entropy:.3f} kl={kl:.3f} ev={ev:.4f} side={side}",
        )
