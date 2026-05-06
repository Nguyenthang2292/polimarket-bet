from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline import bayesian_updater as bayesian_updater_module
from src.pipeline.bayesian_updater import BayesianStateStore, BayesianUpdater, posterior_from_likelihood


def _candidate(market_id: str = "mkt-1", implied_prob_yes: float = 0.35) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.02,
        liquidity=10_000.0,
        volume=20_000.0,
        resolve_time=datetime(2026, 12, 31, tzinfo=timezone.utc),
        implied_prob_yes=implied_prob_yes,
    )


def _signal(
    market_id: str = "mkt-1",
    *,
    predicted_yes_probability: float | None = 0.60,
    confidence_score: float = 0.80,
    agreement_ratio: float = 0.70,
    source_quality: float = 0.75,
    raw_analysis: str = "jobs report weaker than expected",
) -> EnrichedSignalEvent:
    return EnrichedSignalEvent(
        market_id=market_id,
        enrichment_status="success",
        enrichment_source="serp",
        predicted_yes_probability=predicted_yes_probability,
        confidence_score=confidence_score,
        agreement_ratio=agreement_ratio,
        source_quality=source_quality,
        raw_analysis=raw_analysis,
    )


@pytest.fixture(autouse=True)
def _default_bayes_env(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = (
        "BAYES_MIN_PROB",
        "BAYES_MAX_PROB",
        "BAYES_RELIABILITY_MIN",
        "BAYES_RELIABILITY_MAX",
        "BAYES_WEIGHT_CONFIDENCE",
        "BAYES_WEIGHT_AGREEMENT",
        "BAYES_WEIGHT_SOURCE_QUALITY",
        "BAYES_MAX_SINGLE_UPDATE_PP",
        "BAYES_MARKET_REANCHOR_WARNING_PP",
        "BAYES_UPDATE_LOG_SIZE",
        "BAYES_STATE_TTL_SEC",
    )
    for key in keys:
        monkeypatch.delenv(key, raising=False)


def test_posterior_from_likelihood_matches_reference_formula() -> None:
    posterior = posterior_from_likelihood(
        prior=0.35,
        p_evidence_if_yes=0.70,
        p_evidence_if_no=0.25,
    )
    assert posterior == pytest.approx(0.6012, abs=1e-4)


def test_reliability_one_matches_raw_model_probability(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "1.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    updater = BayesianUpdater(BayesianStateStore())

    updated = updater.update_signal(candidate=_candidate(implied_prob_yes=0.35), signal=_signal(predicted_yes_probability=0.60))
    assert updated.bayesian_posterior_yes_probability == pytest.approx(0.60, abs=1e-6)


def test_reliability_zero_preserves_prior(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "0.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "0.0")
    updater = BayesianUpdater(BayesianStateStore())

    updated = updater.update_signal(candidate=_candidate(implied_prob_yes=0.35), signal=_signal(predicted_yes_probability=0.60))
    assert updated.bayesian_posterior_yes_probability == pytest.approx(0.35, abs=1e-6)


def test_reliability_between_zero_and_one_shrinks_toward_prior(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "0.50")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "0.50")
    updater = BayesianUpdater(BayesianStateStore())

    updated = updater.update_signal(candidate=_candidate(implied_prob_yes=0.35), signal=_signal(predicted_yes_probability=0.60))
    assert updated.bayesian_posterior_yes_probability is not None
    assert 0.35 < updated.bayesian_posterior_yes_probability < 0.60


def test_negative_evidence_moves_posterior_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "1.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    updater = BayesianUpdater(BayesianStateStore())

    updated = updater.update_signal(candidate=_candidate(implied_prob_yes=0.60), signal=_signal(predicted_yes_probability=0.40))
    assert updated.bayesian_posterior_yes_probability is not None
    assert updated.bayesian_posterior_yes_probability < 0.60


def test_duplicate_evidence_does_not_increment_update_count() -> None:
    updater = BayesianUpdater(BayesianStateStore())
    candidate = _candidate()
    signal = _signal(raw_analysis="same evidence bundle")

    first = updater.update_signal(candidate=candidate, signal=signal)
    second = updater.update_signal(candidate=candidate, signal=signal)

    assert first.bayesian_duplicate_evidence is False
    assert second.bayesian_duplicate_evidence is True
    assert first.bayesian_update_count == 1
    assert second.bayesian_update_count == 1
    assert second.bayesian_posterior_yes_probability == pytest.approx(first.bayesian_posterior_yes_probability)


def test_different_evidence_hashes_compound_updates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "1.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    updater = BayesianUpdater(BayesianStateStore())
    candidate = _candidate(implied_prob_yes=0.35)

    first = updater.update_signal(
        candidate=candidate,
        signal=_signal(predicted_yes_probability=0.60, raw_analysis="evidence A"),
    )
    second = updater.update_signal(
        candidate=candidate,
        signal=_signal(predicted_yes_probability=0.70, raw_analysis="evidence B"),
    )

    assert first.bayesian_update_count == 1
    assert second.bayesian_update_count == 2
    assert second.bayesian_prior_yes_probability == pytest.approx(first.bayesian_posterior_yes_probability)
    assert second.bayesian_posterior_yes_probability == pytest.approx(0.70, abs=1e-6)
    assert second.bayesian_evidence_hash != first.bayesian_evidence_hash


def test_single_update_cap_applies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "1.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    monkeypatch.setenv("BAYES_MAX_SINGLE_UPDATE_PP", "0.10")
    updater = BayesianUpdater(BayesianStateStore())

    updated = updater.update_signal(candidate=_candidate(implied_prob_yes=0.20), signal=_signal(predicted_yes_probability=0.95))
    assert updated.bayesian_posterior_capped is True
    assert updated.bayesian_posterior_yes_probability == pytest.approx(0.30, abs=1e-6)


def test_missing_predicted_probability_passes_through() -> None:
    updater = BayesianUpdater(BayesianStateStore())
    signal = _signal(predicted_yes_probability=None)
    updated = updater.update_signal(candidate=_candidate(), signal=signal)
    assert updated.bayesian_posterior_yes_probability is None
    assert updated.bayesian_update_count == 0


def test_probabilities_are_clamped_at_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "1.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    updater = BayesianUpdater(BayesianStateStore())
    updated = updater.update_signal(candidate=_candidate(implied_prob_yes=1.0), signal=_signal(predicted_yes_probability=0.0))
    assert updated.bayesian_posterior_yes_probability is not None
    assert 0.01 <= updated.bayesian_posterior_yes_probability <= 0.99


def test_invalid_weight_configuration_falls_back_to_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_WEIGHT_CONFIDENCE", "-1")
    monkeypatch.setenv("BAYES_WEIGHT_AGREEMENT", "0")
    monkeypatch.setenv("BAYES_WEIGHT_SOURCE_QUALITY", "0")
    updater = BayesianUpdater(BayesianStateStore())
    updated = updater.update_signal(candidate=_candidate(), signal=_signal())
    assert updated.bayesian_reliability is not None
    assert 0.0 <= updated.bayesian_reliability <= 1.0


def test_zero_sum_weight_configuration_falls_back_to_default_weights(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "0.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    monkeypatch.setenv("BAYES_WEIGHT_CONFIDENCE", "0")
    monkeypatch.setenv("BAYES_WEIGHT_AGREEMENT", "0")
    monkeypatch.setenv("BAYES_WEIGHT_SOURCE_QUALITY", "0")
    updater = BayesianUpdater(BayesianStateStore())

    updated = updater.update_signal(
        candidate=_candidate(),
        signal=_signal(confidence_score=1.0, agreement_ratio=0.0, source_quality=0.0),
    )
    assert updated.bayesian_reliability == pytest.approx(0.50, abs=1e-6)


def test_state_store_prune_removes_stale_entries() -> None:
    store = BayesianStateStore()
    updater = BayesianUpdater(store)
    updater.update_signal(candidate=_candidate(market_id="old"), signal=_signal(market_id="old", raw_analysis="old evidence"))
    state = store.get("old")
    assert state is not None
    state.updated_at = datetime.now(timezone.utc) - timedelta(seconds=10_000)
    removed = store.prune_stale(1.0)
    assert removed == 1


def test_ttl_reset_allows_same_evidence_to_be_applied_again() -> None:
    store = BayesianStateStore()
    updater = BayesianUpdater(store)
    candidate = _candidate(market_id="ttl-1", implied_prob_yes=0.35)
    signal = _signal(market_id="ttl-1", predicted_yes_probability=0.60, raw_analysis="same evidence")

    first = updater.update_signal(candidate=candidate, signal=signal)
    state = store.get("ttl-1")
    assert state is not None
    state.updated_at = datetime.now(timezone.utc) - timedelta(seconds=10_000)
    removed = store.prune_stale(1.0)
    assert removed == 1

    second = updater.update_signal(candidate=candidate, signal=signal)
    assert first.bayesian_duplicate_evidence is False
    assert second.bayesian_duplicate_evidence is False
    assert second.bayesian_update_count == 1


def test_repeated_strong_updates_remain_within_probability_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "1.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    store = BayesianStateStore()
    updater = BayesianUpdater(store)
    candidate = _candidate(market_id="clamp-1", implied_prob_yes=0.5)

    last = None
    for idx in range(12):
        last = updater.update_signal(
            candidate=candidate,
            signal=_signal(
                market_id="clamp-1",
                predicted_yes_probability=1.0,
                raw_analysis=f"unique evidence {idx}",
            ),
        )

    assert last is not None
    assert last.bayesian_posterior_yes_probability is not None
    assert 0.01 <= last.bayesian_posterior_yes_probability <= 0.99
    state = store.get("clamp-1")
    assert state is not None
    assert 0.01 <= state.posterior_yes <= 0.99


def test_market_anchor_gap_warning_emits_metadata_without_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAYES_RELIABILITY_MIN", "1.0")
    monkeypatch.setenv("BAYES_RELIABILITY_MAX", "1.0")
    monkeypatch.setenv("BAYES_MARKET_REANCHOR_WARNING_PP", "0.05")
    store = BayesianStateStore()
    updater = BayesianUpdater(store)
    warning_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def _fake_warning(*args: object, **kwargs: object) -> None:
        warning_calls.append((args, kwargs))

    monkeypatch.setattr(bayesian_updater_module.logger, "warning", _fake_warning)

    updater.update_signal(
        candidate=_candidate(market_id="anchor-1", implied_prob_yes=0.85),
        signal=_signal(market_id="anchor-1", predicted_yes_probability=0.85, raw_analysis="anchor init"),
    )
    updated = updater.update_signal(
        candidate=_candidate(market_id="anchor-1", implied_prob_yes=0.20),
        signal=_signal(market_id="anchor-1", predicted_yes_probability=0.20, raw_analysis="anchor move"),
    )

    assert updated.bayesian_market_anchor_gap is not None
    assert updated.bayesian_market_anchor_gap > 0.05
    assert updated.bayesian_update_count == 2
    assert any(call[0] and call[0][0] == "bayesian_updater.market_anchor_gap_high" for call in warning_calls)
