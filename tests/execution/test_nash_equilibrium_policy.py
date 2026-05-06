from __future__ import annotations

from datetime import datetime, timezone

from src.config import settings
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, TradeDecisionEvent
from src.execution.nash_equilibrium import (
    NashEquilibriumPolicy,
    NashExecutionState,
    NashPolicyAssignment,
    NashRecordedAssignment,
    apply_nash_assignment,
    assignment_with_actual_quote_role,
    is_contrarian,
    resolve_market_category,
)
from src.execution.trade_executor import ExecutionQuote


def _candidate(*, implied_prob_yes: float = 0.62, spread: float = 0.03, liquidity: float = 50000.0) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id="mkt-1",
        condition_id="cond-1",
        token_yes="yes",
        token_no="no",
        sport="nba",
        spread=spread,
        liquidity=liquidity,
        volume=1000.0,
        resolve_time=datetime.now(timezone.utc),
        implied_prob_yes=implied_prob_yes,
    )


def _signal() -> EnrichedSignalEvent:
    return EnrichedSignalEvent(
        market_id="mkt-1",
        enrichment_status="success",
        predicted_yes_probability=0.65,
        confidence_score=0.8,
        source_quality=0.8,
        agreement_ratio=0.8,
    )


def _decision(*, side: str = "YES", edge_score: float = 0.10, final_confidence: float = 0.8) -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id="mkt-1",
        action="ENTER",
        side=side,  # type: ignore[arg-type]
        stake_usdc=100.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["ok"],
        edge_score=edge_score,
        final_confidence=final_confidence,
    )


def test_resolve_market_category_sports_default() -> None:
    assert resolve_market_category(_candidate()) == "sports"


def test_resolve_market_category_finance_from_trump_tariff_keyword() -> None:
    candidate = _candidate()
    candidate.market_question = "Will Trump tariff policy increase inflation?"
    assert resolve_market_category(candidate) == "finance"


def test_policy_warmup_prefers_maker() -> None:
    state = NashExecutionState.create(window_size=100)
    policy = NashEquilibriumPolicy(state)

    assignment = policy.assign(candidate=_candidate(), signal=_signal(), decision=_decision())

    assert assignment.action == "ENTER"
    assert assignment.execution_role == "MAKER"
    assert assignment.execution_order_type == "GTC"


def test_policy_finance_keyword_uses_finance_target(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_finance_maker_target", 0.70)
    state = NashExecutionState.create(window_size=20)
    policy = NashEquilibriumPolicy(state)
    candidate = _candidate(liquidity=30_000.0, spread=0.04)
    candidate.market_question = "Will CPI beat forecast after new trump tariff?"

    assignment = policy.assign(candidate=candidate, signal=_signal(), decision=_decision())

    assert assignment.market_category == "finance"
    assert assignment.target_maker_ratio == 0.70


def test_policy_entertainment_keyword_uses_entertainment_target(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_entertainment_maker_target", 0.60)
    state = NashExecutionState.create(window_size=20)
    policy = NashEquilibriumPolicy(state)
    candidate = _candidate(liquidity=30_000.0, spread=0.04)
    candidate.market_question = "Will this movie win an oscars award?"

    assignment = policy.assign(candidate=candidate, signal=_signal(), decision=_decision())

    assert assignment.market_category == "entertainment"
    assert assignment.target_maker_ratio == 0.60


def test_policy_prefers_maker_when_observed_ratio_below_target(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_min_window_observations", 1)
    state = NashExecutionState.create(window_size=20)
    state.assignments.append(
        NashRecordedAssignment(
            market_category="sports",
            execution_role="TAKER",
            contrarian=False,
        ),
    )
    policy = NashEquilibriumPolicy(state)

    assignment = policy.assign(candidate=_candidate(), signal=_signal(), decision=_decision())

    assert assignment.action == "ENTER"
    assert assignment.execution_role == "MAKER"
    assert "maker_rebalance" in assignment.reason


def test_policy_assigns_taker_when_above_target_and_signal_strong(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_min_window_observations", 1)
    monkeypatch.setattr(settings, "nash_taker_min_edge", 0.08)
    monkeypatch.setattr(settings, "nash_taker_min_confidence", 0.70)
    monkeypatch.setattr(settings, "nash_taker_max_spread", 0.05)
    state = NashExecutionState.create(window_size=20)
    state.assignments.append(
        NashRecordedAssignment(
            market_category="sports",
            execution_role="MAKER",
            contrarian=False,
        ),
    )
    policy = NashEquilibriumPolicy(state)

    assignment = policy.assign(
        candidate=_candidate(spread=0.01),
        signal=_signal(),
        decision=_decision(edge_score=0.20, final_confidence=0.90),
    )

    assert assignment.action == "ENTER"
    assert assignment.execution_role == "TAKER"
    assert assignment.execution_order_type == "FAK"


def test_policy_keeps_maker_when_taker_signal_not_worthy(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_min_window_observations", 1)
    monkeypatch.setattr(settings, "nash_taker_min_edge", 0.08)
    state = NashExecutionState.create(window_size=20)
    state.assignments.append(
        NashRecordedAssignment(
            market_category="sports",
            execution_role="MAKER",
            contrarian=False,
        ),
    )
    policy = NashEquilibriumPolicy(state)

    assignment = policy.assign(
        candidate=_candidate(spread=0.01),
        signal=_signal(),
        decision=_decision(edge_score=0.03, final_confidence=0.90),
    )

    assert assignment.action == "ENTER"
    assert assignment.execution_role == "MAKER"
    assert "taker_not_worthy" in assignment.reason


def test_is_contrarian_true_when_against_clear_favorite(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_contrarian_min_market_gap", 0.10)

    value = is_contrarian(
        _candidate(implied_prob_yes=0.70),
        _decision(side="NO", edge_score=-0.10, final_confidence=0.80),
    )

    assert value is True


def test_is_contrarian_false_when_market_near_fifty_fifty(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_contrarian_min_market_gap", 0.10)

    value = is_contrarian(
        _candidate(implied_prob_yes=0.53),
        _decision(side="NO", edge_score=-0.10, final_confidence=0.80),
    )

    assert value is False


def test_policy_contrarian_budget_exhausted_skips(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_min_window_observations", 1)
    monkeypatch.setattr(settings, "nash_contrarian_min_market_gap", 0.10)
    monkeypatch.setattr(settings, "nash_contrarian_exceptional_edge", 0.12)

    state = NashExecutionState.create(window_size=10)
    state.assignments.extend(
        [
            NashRecordedAssignment(market_category="sports", execution_role="TAKER", contrarian=True),
            NashRecordedAssignment(market_category="sports", execution_role="MAKER", contrarian=True),
        ],
    )
    policy = NashEquilibriumPolicy(state)

    assignment = policy.assign(
        candidate=_candidate(implied_prob_yes=0.72),
        signal=_signal(),
        decision=_decision(side="NO", edge_score=-0.08, final_confidence=0.85),
    )

    assert assignment.action == "SKIP"
    assert "nash_contrarian_budget_exhausted" in assignment.reason


def test_policy_exceptional_contrarian_enters_even_when_budget_exhausted(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_min_window_observations", 1)
    monkeypatch.setattr(settings, "nash_contrarian_min_market_gap", 0.10)
    monkeypatch.setattr(settings, "nash_contrarian_exceptional_edge", 0.12)
    state = NashExecutionState.create(window_size=10)
    state.assignments.extend(
        [
            NashRecordedAssignment(market_category="sports", execution_role="TAKER", contrarian=True),
            NashRecordedAssignment(market_category="sports", execution_role="MAKER", contrarian=True),
            NashRecordedAssignment(market_category="sports", execution_role="MAKER", contrarian=False),
        ],
    )
    policy = NashEquilibriumPolicy(state)

    assignment = policy.assign(
        candidate=_candidate(implied_prob_yes=0.72, spread=0.02),
        signal=_signal(),
        decision=_decision(side="NO", edge_score=-0.20, final_confidence=0.90),
    )

    assert assignment.action == "ENTER"
    assert assignment.execution_role in {"MAKER", "TAKER"}
    assert "nash_contrarian_budget_exhausted" not in assignment.reason


def test_policy_missing_edge_score_forces_maker_with_reason() -> None:
    state = NashExecutionState.create(window_size=10)
    policy = NashEquilibriumPolicy(state)
    decision = _decision()
    decision.edge_score = None

    assignment = policy.assign(candidate=_candidate(), signal=_signal(), decision=decision)

    assert assignment.action == "ENTER"
    assert assignment.execution_role == "MAKER"
    assert "missing_score_metadata" in assignment.reason


def test_apply_nash_assignment_skip_overrides_decision() -> None:
    decision = _decision()
    assignment = NashPolicyAssignment(
        action="SKIP",
        execution_role=None,
        execution_order_type=None,
        market_category="sports",
        target_maker_ratio=0.65,
        observed_maker_ratio=0.50,
        observed_taker_ratio=0.50,
        observed_contrarian_ratio=0.20,
        contrarian=False,
        crowd_regime="neutral",
        reason="nash skip reason",
    )

    updated = apply_nash_assignment(decision, assignment)

    assert updated.action == "SKIP"
    assert updated.side is None
    assert updated.stake_usdc is None
    assert updated.sizing_mode == "none"
    assert updated.nash_reason == "nash skip reason"


def test_assignment_with_actual_quote_role_uses_quote_metadata() -> None:
    assignment = NashPolicyAssignment(
        action="ENTER",
        execution_role="TAKER",
        execution_order_type="FAK",
        market_category="sports",
        target_maker_ratio=0.65,
        observed_maker_ratio=0.70,
        observed_taker_ratio=0.30,
        observed_contrarian_ratio=0.10,
        contrarian=False,
        crowd_regime="neutral",
        reason="nash role=TAKER",
    )
    quote = ExecutionQuote(
        token_id="yes",
        price=0.63,
        execution_role="MAKER",
        order_type="GTC",
        post_only=True,
        price_source="nash_taker_fallback_best_bid",
    )

    actual = assignment_with_actual_quote_role(assignment, quote)

    assert actual.execution_role == "MAKER"
    assert actual.execution_order_type == "GTC"
    assert "actual_role=MAKER" in actual.reason


def test_record_skipped_assignment_does_not_change_state() -> None:
    state = NashExecutionState.create(window_size=5)
    skipped = NashPolicyAssignment(
        action="SKIP",
        execution_role=None,
        execution_order_type=None,
        market_category="sports",
        target_maker_ratio=0.65,
        observed_maker_ratio=0.50,
        observed_taker_ratio=0.50,
        observed_contrarian_ratio=0.20,
        contrarian=True,
        crowd_regime="neutral",
        reason="nash_contrarian_budget_exhausted",
    )

    state.record(skipped)

    assert len(state.assignments) == 0


def test_record_uses_actual_role_after_taker_fallback() -> None:
    state = NashExecutionState.create(window_size=5)
    planned_taker = NashPolicyAssignment(
        action="ENTER",
        execution_role="TAKER",
        execution_order_type="FAK",
        market_category="sports",
        target_maker_ratio=0.65,
        observed_maker_ratio=0.70,
        observed_taker_ratio=0.30,
        observed_contrarian_ratio=0.10,
        contrarian=False,
        crowd_regime="neutral",
        reason="nash role=TAKER",
    )
    maker_fallback_quote = ExecutionQuote(
        token_id="yes",
        price=0.63,
        execution_role="MAKER",
        order_type="GTC",
        post_only=True,
        price_source="nash_taker_fallback_best_bid",
    )

    state.record(assignment_with_actual_quote_role(planned_taker, maker_fallback_quote))
    snapshot = state.snapshot("sports")

    assert snapshot.total_count == 1
    assert snapshot.maker_count == 1
    assert snapshot.taker_count == 0
