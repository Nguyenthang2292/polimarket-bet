from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from typing import Literal

from src.config import settings
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, TradeDecisionEvent
from src.execution.trade_executor import ExecutionQuote

ExecutionRole = Literal["MAKER", "TAKER"]
ExecutionOrderType = Literal["GTC", "GTD", "FAK", "FOK"]
MarketCategory = Literal["finance", "sports", "entertainment", "other"]
CrowdRegime = Literal["rational", "neutral", "emotional"]

_FINANCE_KEYWORDS = (
    "fed",
    "fomc",
    "cpi",
    "inflation",
    "rate",
    "recession",
    "bitcoin",
    "btc",
    "ethereum",
    "eth",
    "stock",
    "nasdaq",
    "s&p",
    "gdp",
    "unemployment",
    "trump tariff",
)
_ENTERTAINMENT_KEYWORDS = (
    "oscars",
    "grammy",
    "box office",
    "movie",
    "album",
    "spotify",
    "celebrity",
    "tv",
    "emmy",
)


@dataclass(frozen=True)
class NashPolicyAssignment:
    action: Literal["ENTER", "SKIP"]
    execution_role: ExecutionRole | None
    execution_order_type: ExecutionOrderType | None
    market_category: MarketCategory
    target_maker_ratio: float
    observed_maker_ratio: float
    observed_taker_ratio: float
    observed_contrarian_ratio: float
    contrarian: bool
    crowd_regime: CrowdRegime
    reason: str


@dataclass(frozen=True)
class NashRecordedAssignment:
    market_category: MarketCategory
    execution_role: ExecutionRole
    contrarian: bool


@dataclass(frozen=True)
class NashRatioSnapshot:
    total_count: int
    maker_count: int
    taker_count: int
    contrarian_count: int
    maker_ratio: float
    taker_ratio: float
    contrarian_ratio: float


@dataclass
class NashExecutionState:
    window_size: int
    assignments: deque[NashRecordedAssignment]

    @classmethod
    def create(cls, window_size: int) -> NashExecutionState:
        normalized = max(int(window_size), 1)
        return cls(window_size=normalized, assignments=deque(maxlen=normalized))

    def snapshot(self, category: MarketCategory) -> NashRatioSnapshot:
        filtered = [entry for entry in self.assignments if entry.market_category == category]
        total_count = len(filtered)
        maker_count = sum(1 for entry in filtered if entry.execution_role == "MAKER")
        taker_count = sum(1 for entry in filtered if entry.execution_role == "TAKER")
        contrarian_count = sum(1 for entry in filtered if entry.contrarian)

        def _ratio(count: int) -> float:
            return (count / total_count) if total_count > 0 else 0.0

        return NashRatioSnapshot(
            total_count=total_count,
            maker_count=maker_count,
            taker_count=taker_count,
            contrarian_count=contrarian_count,
            maker_ratio=_ratio(maker_count),
            taker_ratio=_ratio(taker_count),
            contrarian_ratio=_ratio(contrarian_count),
        )

    def record(self, assignment: NashPolicyAssignment) -> None:
        if assignment.action != "ENTER" or assignment.execution_role not in {"MAKER", "TAKER"}:
            return
        self.assignments.append(
            NashRecordedAssignment(
                market_category=assignment.market_category,
                execution_role=assignment.execution_role,
                contrarian=assignment.contrarian,
            ),
        )


class NashEquilibriumPolicy:
    def __init__(self, state: NashExecutionState) -> None:
        self._state = state

    def assign(
        self,
        *,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        decision: TradeDecisionEvent,
    ) -> NashPolicyAssignment:
        _ = signal
        category = resolve_market_category(candidate)
        snapshot = self._state.snapshot(category)
        regime = resolve_crowd_regime(candidate, category)
        target = resolve_target_maker_ratio(category, regime)
        contrarian = is_contrarian(candidate, decision)
        contrarian_cap = resolve_contrarian_cap(target, regime)

        edge_score = decision.edge_score
        final_confidence = decision.final_confidence

        if edge_score is None or final_confidence is None:
            return _maker_assignment(
                category=category,
                regime=regime,
                target=target,
                snapshot=snapshot,
                contrarian=contrarian,
                reason="nash role=MAKER reason=missing_score_metadata",
            )

        if not bool(settings.nash_equilibrium_enabled):
            return _maker_assignment(
                category=category,
                regime=regime,
                target=target,
                snapshot=snapshot,
                contrarian=contrarian,
                reason="nash role=MAKER reason=disabled",
            )

        exceptional = abs(edge_score) >= float(settings.nash_contrarian_exceptional_edge)
        if contrarian and snapshot.contrarian_ratio >= contrarian_cap and not exceptional:
            return NashPolicyAssignment(
                action="SKIP",
                execution_role=None,
                execution_order_type=None,
                market_category=category,
                target_maker_ratio=target,
                observed_maker_ratio=snapshot.maker_ratio,
                observed_taker_ratio=snapshot.taker_ratio,
                observed_contrarian_ratio=snapshot.contrarian_ratio,
                contrarian=contrarian,
                crowd_regime=regime,
                reason=(
                    "nash_contrarian_budget_exhausted "
                    f"observed={snapshot.contrarian_ratio:.3f} cap={contrarian_cap:.3f} "
                    f"category={category} regime={regime}"
                ),
            )

        if snapshot.total_count < int(settings.nash_min_window_observations):
            return _maker_assignment(
                category=category,
                regime=regime,
                target=target,
                snapshot=snapshot,
                contrarian=contrarian,
                reason="nash role=MAKER reason=warmup_window",
            )

        if snapshot.maker_ratio < target:
            return _maker_assignment(
                category=category,
                regime=regime,
                target=target,
                snapshot=snapshot,
                contrarian=contrarian,
                reason="nash role=MAKER reason=maker_rebalance",
            )

        taker_worthy = (
            abs(edge_score) >= float(settings.nash_taker_min_edge)
            and final_confidence >= float(settings.nash_taker_min_confidence)
            and candidate.spread <= float(settings.nash_taker_max_spread)
        )
        if taker_worthy:
            return NashPolicyAssignment(
                action="ENTER",
                execution_role="TAKER",
                execution_order_type="FAK",
                market_category=category,
                target_maker_ratio=target,
                observed_maker_ratio=snapshot.maker_ratio,
                observed_taker_ratio=snapshot.taker_ratio,
                observed_contrarian_ratio=snapshot.contrarian_ratio,
                contrarian=contrarian,
                crowd_regime=regime,
                reason=(
                    "nash role=TAKER "
                    f"category={category} regime={regime} target_maker={target:.3f} "
                    f"observed_maker={snapshot.maker_ratio:.3f}"
                ),
            )

        return _maker_assignment(
            category=category,
            regime=regime,
            target=target,
            snapshot=snapshot,
            contrarian=contrarian,
            reason="nash role=MAKER reason=taker_not_worthy",
        )


def apply_nash_assignment(
    decision: TradeDecisionEvent,
    assignment: NashPolicyAssignment,
) -> TradeDecisionEvent:
    update = {
        "execution_role": assignment.execution_role,
        "execution_order_type": assignment.execution_order_type,
        "execution_price_mode": (
            "post_only"
            if assignment.execution_role == "MAKER"
            else "marketable_limit"
            if assignment.execution_role == "TAKER"
            else None
        ),
        "market_category": assignment.market_category,
        "nash_target_maker_ratio": assignment.target_maker_ratio,
        "nash_observed_maker_ratio": assignment.observed_maker_ratio,
        "nash_observed_taker_ratio": assignment.observed_taker_ratio,
        "nash_observed_contrarian_ratio": assignment.observed_contrarian_ratio,
        "nash_contrarian": assignment.contrarian,
        "nash_crowd_regime": assignment.crowd_regime,
        "nash_reason": assignment.reason,
        "reasons": [*decision.reasons, assignment.reason],
    }
    if assignment.action == "SKIP":
        update.update(
            {
                "action": "SKIP",
                "side": None,
                "stake_usdc": None,
                "sizing_mode": "none",
            },
        )
    return decision.model_copy(update=update)


def assignment_with_actual_quote_role(
    assignment: NashPolicyAssignment,
    quote: ExecutionQuote,
) -> NashPolicyAssignment:
    role = quote.execution_role
    if role not in {"MAKER", "TAKER"}:
        return assignment
    return replace(
        assignment,
        execution_role=role,
        execution_order_type=quote.order_type,
        reason=f"{assignment.reason}; actual_role={role} price_source={quote.price_source}",
    )


def resolve_market_category(candidate: MarketCandidateEvent) -> MarketCategory:
    sport = (candidate.sport or "").strip().lower()
    text = " ".join(
        part or ""
        for part in (
            candidate.market_question,
            candidate.market_title,
            candidate.event_title,
            candidate.sport,
        )
    ).lower()
    if any(keyword in text for keyword in _FINANCE_KEYWORDS):
        return "finance"
    if any(keyword in text for keyword in _ENTERTAINMENT_KEYWORDS):
        return "entertainment"
    if sport and sport not in {"unknown", "general"}:
        return "sports"
    default_category = str(settings.nash_default_category).strip().lower()
    if default_category in {"finance", "sports", "entertainment", "other"}:
        return default_category  # type: ignore[return-value]
    return "sports"


def resolve_crowd_regime(candidate: MarketCandidateEvent, category: MarketCategory) -> CrowdRegime:
    if (
        candidate.liquidity >= float(settings.nash_rational_liquidity_floor)
        and candidate.spread <= float(settings.nash_rational_spread_ceiling)
    ):
        return "rational"
    if category in {"sports", "entertainment"} and (
        candidate.liquidity < float(settings.nash_emotional_liquidity_ceiling)
        or candidate.spread >= float(settings.nash_emotional_spread_floor)
    ):
        return "emotional"
    return "neutral"


def resolve_target_maker_ratio(category: MarketCategory, regime: CrowdRegime) -> float:
    if category == "finance":
        base = float(settings.nash_finance_maker_target)
    elif category == "sports":
        base = float(settings.nash_sports_maker_target)
    elif category == "entertainment":
        base = float(settings.nash_entertainment_maker_target)
    else:
        base = float(settings.nash_other_maker_target)

    adjustment = float(settings.nash_regime_adjustment_pp)
    if regime == "rational":
        base += adjustment
    elif regime == "emotional":
        base -= adjustment

    return max(float(settings.nash_min_maker_target), min(base, float(settings.nash_max_maker_target)))


def resolve_contrarian_cap(target_maker_ratio: float, regime: CrowdRegime) -> float:
    cap = 1.0 - target_maker_ratio
    if regime == "rational":
        cap *= 0.70
    elif regime == "emotional":
        cap *= 1.15
    return max(0.10, min(cap, 0.45))


def is_contrarian(candidate: MarketCandidateEvent, decision: TradeDecisionEvent) -> bool:
    if decision.side not in {"YES", "NO"}:
        return False
    market_favorite_side = "YES" if candidate.implied_prob_yes >= 0.5 else "NO"
    market_favorite_gap = abs(candidate.implied_prob_yes - 0.5)
    return (
        decision.side != market_favorite_side
        and market_favorite_gap >= float(settings.nash_contrarian_min_market_gap)
    )


def _maker_assignment(
    *,
    category: MarketCategory,
    regime: CrowdRegime,
    target: float,
    snapshot: NashRatioSnapshot,
    contrarian: bool,
    reason: str,
) -> NashPolicyAssignment:
    return NashPolicyAssignment(
        action="ENTER",
        execution_role="MAKER",
        execution_order_type="GTC",
        market_category=category,
        target_maker_ratio=target,
        observed_maker_ratio=snapshot.maker_ratio,
        observed_taker_ratio=snapshot.taker_ratio,
        observed_contrarian_ratio=snapshot.contrarian_ratio,
        contrarian=contrarian,
        crowd_regime=regime,
        reason=(
            f"{reason} category={category} regime={regime} "
            f"target_maker={target:.3f} observed_maker={snapshot.maker_ratio:.3f}"
        ),
    )
