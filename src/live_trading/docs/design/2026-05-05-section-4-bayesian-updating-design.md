# Design: Bayesian Probability Updating

## Understanding Summary

- **What:** Add a Bayesian probability updater that converts new enrichment evidence into a posterior YES probability before EV, longshot, score, risk, and sizing logic run.
- **Why:** Per `section-4-bayesian-updating.md`, the edge comes from updating faster when evidence changes. The bot should not treat every scan as an isolated probability estimate if the market is being observed repeatedly.
- **Who:** Runs for every successfully enriched market candidate in live/paper decision flow, before `DecisionEngine.decide()` consumes the signal.
- **Key constraint:** `confidence_score` is not an event probability. It can scale update reliability, but it must not replace `predicted_yes_probability`.
- **Probability availability:** If neither posterior nor raw `predicted_yes_probability` is available, `DecisionEngine` should return `SKIP` with a clear missing-probability reason before EV/longshot/scoring. Do not fall back to `confidence_score` as a probability.
- **Integration constraint:** `DecisionEngine` is currently constructed per candidate in live runtime, so Bayesian state must live outside `DecisionEngine`.
- **Non-goals:** No new trading side rule, no Kelly change, no external data fetch, no mandatory database migration, and no LLM prompt expansion for explicit likelihood fields in the first pass.

---

## Confirmed Assumptions

| Assumption | Source |
|---|---|
| `signal.predicted_yes_probability` is the model's fair YES probability estimate | `EnrichedSignalEvent` schema and `dual_signal_extractor.py` merge logic |
| `candidate.implied_prob_yes` is the market YES price/probability | `MarketCandidateEvent` schema and existing EV gate design |
| `confidence_score`, `agreement_ratio`, and `source_quality` are quality/reliability inputs | `EnrichedSignalEvent` and `ScoringEngine.compute()` |
| Existing EV, longshot, scoring, and Kelly code should consume the updated probability | Section 1-3 designs |
| Live runtime constructs a fresh `DecisionEngine` for each candidate | `src/live_trading/runtime.py` |
| Paper runtime also constructs `DecisionEngine` during candidate processing | `src/paper_trading/runtime.py` |
| Current event schema has no explicit `P(E|YES)` / `P(E|NO)` fields | `EnrichedSignalEvent` schema |
| Existing runtime already keeps short in-memory market history patterns | `MarketSnapshotStore` |

---

## Design Problem

The source formula is:

```text
P(H|E) = P(E|H) * P(H) / (P(E|H) * P(H) + P(E|not H) * P(not H))
```

The codebase does not currently receive `P(E|YES)` or `P(E|NO)` directly. It receives:

```text
market prior candidate.implied_prob_yes
model evidence summary signal.predicted_yes_probability
quality metadata confidence_score, agreement_ratio, source_quality
raw evidence text raw_analysis/raw_payload_ref
```

So the first implementation should interpret each new enrichment result as an evidence bundle that implies a likelihood ratio. That lets the bot apply Bayesian updating without changing LLM prompts immediately.

---

## Decision Log

| Decision | Alternatives Considered | Rationale |
|---|---|---|
| Add a dedicated `BayesianUpdater` before `DecisionEngine` | Put logic inside EV gate; modify `ScoringEngine`; only document formula | The updater changes the event probability used by every downstream gate, not just EV. |
| Store state in live/paper runtime, not `DecisionEngine` | Make `DecisionEngine` stateful | Live runtime constructs `DecisionEngine` per candidate, so state would be lost. |
| Preserve raw model probability and expose posterior separately | Overwrite `predicted_yes_probability` immediately | Keeping both values makes event logs and tests explainable. |
| Use inferred likelihood ratio for v1 | Add LLM fields `p_evidence_if_yes` and `p_evidence_if_no` immediately | Current schema lacks explicit likelihoods. Inferred LR gives a low-blast-radius implementation. |
| Reliability shrinks the LR, not the posterior directly | Linear blend between prior and model probability | LR shrinkage keeps the math Bayesian in odds space and handles both YES/NO evidence symmetrically. |
| Detect duplicate evidence by hash | Always update on every scan | Reapplying the same evidence every cycle compounds probability incorrectly. |
| Initial prior defaults to market YES price | Initial prior defaults to 50% or first model probability | Market price is the available pre-evidence prior. The model probability is evidence-derived. |
| Add optional schema fields to `EnrichedSignalEvent` | New event type; no schema change | Optional fields avoid breaking existing callers while preserving metadata. |
| Downstream probability resolved by helper | Update every direct `signal.predicted_yes_probability` read manually without abstraction | A helper prevents drift between EV, longshot, scoring, and Kelly. |
| Missing effective probability returns `SKIP` before probability gates | Reuse current `confidence_score or 0.5` fallback everywhere | `confidence_score` is signal quality, not an event probability. A neutral/confidence fallback can create synthetic edge. |
| Clamp posterior before every state write | Clamp only prior/model inputs | Repeated updates can push state to odds extremes. Stored state must remain inside configured probability bounds. |
| Use full SHA256 evidence hash | 16-character prefix | Full digest costs effectively nothing and removes avoidable collision discussion. |
| Expose reliability weights through env vars | Hard-code `0.50/0.25/0.25` | The weights are operator heuristics, not empirically calibrated constants. |

---

## Final Design

### Effective Probability Contract

Add optional Bayesian metadata to `EnrichedSignalEvent`:

```python
base_predicted_yes_probability: float | None = None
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
```

Add validators so probability fields remain in `[0, 1]`, likelihood ratios are positive when present, and `bayesian_update_count >= 0`.

Downstream code resolves model probability through a single helper:

```python
def _effective_yes_probability(signal: EnrichedSignalEvent) -> float | None:
    if signal.bayesian_posterior_yes_probability is not None:
        return signal.bayesian_posterior_yes_probability
    return signal.predicted_yes_probability


def _probability_source(signal: EnrichedSignalEvent) -> str:
    return "bayesian" if signal.bayesian_posterior_yes_probability is not None else "raw"
```

`DecisionEngine.decide()` then uses this value for:

- EV gate
- longshot bias gate
- `ScoringEngine.compute(implied_prob_grok=...)`
- score gate reason strings
- Kelly YES/NO win probability

`signal.predicted_yes_probability` remains the raw extractor/model estimate.

If `_effective_yes_probability(signal)` returns `None`, `DecisionEngine` should return:

```text
action=SKIP
reason=missing predicted_yes_probability
```

This intentionally removes the existing inconsistent fallback where scoring and Kelly use `confidence_score or 0.5` as an event probability while EV and longshot skip. The new contract is stricter: probability-sensitive logic needs a real model probability or Bayesian posterior.

Gate reason strings should make the probability source explicit:

```text
model_yes=0.540 probability_source=bayesian raw_model_yes=0.600 market_yes=0.350
```

When no posterior is present:

```text
model_yes=0.600 probability_source=raw market_yes=0.350
```

### Bayesian State Shape

Add `src/pipeline/bayesian_updater.py`.

```python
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
    reason: str | None = None
```

```python
@dataclass
class BayesianMarketState:
    market_id: str
    posterior_yes: float
    last_evidence_hash: str | None
    update_count: int
    updated_at: datetime
    log: deque[BayesianUpdateResult]
```

```python
class BayesianStateStore:
    def push_result(self, result: BayesianUpdateResult) -> None: ...
    def get(self, market_id: str) -> BayesianMarketState | None: ...
    def prune_stale(self, max_age_sec: float) -> int: ...
```

This mirrors the in-memory `MarketSnapshotStore` pattern and avoids persistence scope in v1.

### Initial Prior

For the first update on a market:

```text
prior_yes = clamp(candidate.implied_prob_yes, BAYES_MIN_PROB, BAYES_MAX_PROB)
```

For later updates:

```text
prior_yes = clamp(previous_state.posterior_yes, BAYES_MIN_PROB, BAYES_MAX_PROB)
```

Reason:

- The market price is the available pre-evidence prior when the bot first sees a market.
- Once the bot has a posterior, the next evidence item should update that posterior.
- The market can still move independently; EV is measured against current `candidate.implied_prob_yes` after the posterior is computed.

### Market Re-Anchoring Guard

Chaining the previous posterior as the next prior can anchor the bot to stale beliefs when the market reprices sharply between scans. In v1, do not reset state automatically because a market move can itself be noisy or crowd-driven. Instead, compute and expose an anchor gap:

```text
market_anchor_gap = abs(prior_yes - clamp(candidate.implied_prob_yes))
```

If the gap is above `BAYES_MARKET_REANCHOR_WARNING_PP`, log a warning and include `bayesian_market_anchor_gap` in signal metadata:

```text
bayesian_market_anchor_gap=0.420 warning_threshold=0.350
```

Default:

```text
BAYES_MARKET_REANCHOR_WARNING_PP=0.35
```

This gives operators visibility into stale-prior risk without silently re-anchoring to a market price that may be exactly where the opportunity exists. A future v2 can add `BAYES_MARKET_REANCHOR_RESET_ENABLED` if live results show stale posterior sizing is a real problem.

### Explicit Likelihood Formula

Keep a pure helper for section-4 math and future explicit evidence fields:

```python
def posterior_from_likelihood(
    *,
    prior: float,
    p_evidence_if_yes: float,
    p_evidence_if_no: float,
) -> float:
    numerator = p_evidence_if_yes * prior
    denominator = numerator + p_evidence_if_no * (1.0 - prior)
    return numerator / denominator
```

Example from the source doc:

```text
prior = 0.35
P(weak_jobs | cut) = 0.70
P(weak_jobs | no_cut) = 0.25
posterior = 0.245 / (0.245 + 0.1625) = 0.6012
```

### Inferred Likelihood Ratio For Current Schema

Because current enrichment returns a fair probability rather than explicit likelihood terms, infer the raw likelihood ratio in odds space:

```text
prior_odds = prior_yes / (1 - prior_yes)
model_odds = raw_model_yes / (1 - raw_model_yes)
raw_lr = model_odds / prior_odds
```

Then shrink the evidence by reliability:

```text
adjusted_lr = raw_lr ** reliability
posterior_odds = prior_odds * adjusted_lr
posterior_yes = posterior_odds / (1 + posterior_odds)
```

Properties:

- If `reliability = 1.0`, posterior equals `raw_model_yes`.
- If `reliability = 0.0`, posterior equals `prior_yes`.
- If `raw_model_yes > prior_yes`, LR is above `1` and posterior moves up.
- If `raw_model_yes < prior_yes`, LR is below `1` and posterior moves down.

Important limitation:

```text
This v1 approach treats predicted_yes_probability as if it were already
P(YES | current evidence). The inferred LR therefore measures how much
the model disagrees with the prior, not the true diagnostic strength of
one independent evidence item. It is a pragmatic odds-space shrinkage
heuristic. True Bayesian updating requires explicit P(E|YES) and
P(E|NO) fields.
```

The design still keeps the exact `posterior_from_likelihood()` helper so v2 can switch to true evidence likelihoods without rewriting downstream gates.

### Reliability Score

Reliability is a bounded quality weight, not a probability:

```text
raw_reliability =
    BAYES_WEIGHT_CONFIDENCE     * confidence_score
  + BAYES_WEIGHT_AGREEMENT      * agreement_ratio
  + BAYES_WEIGHT_SOURCE_QUALITY * source_quality
```

Default weights:

```text
BAYES_WEIGHT_CONFIDENCE=0.50
BAYES_WEIGHT_AGREEMENT=0.25
BAYES_WEIGHT_SOURCE_QUALITY=0.25
```

Defaults when metadata is missing:

```text
confidence_score -> 0.50
agreement_ratio  -> 0.50
source_quality   -> 0.50
```

Apply operator bounds:

```text
reliability = clamp(raw_reliability, BAYES_RELIABILITY_MIN, BAYES_RELIABILITY_MAX)
```

Default bounds:

```text
BAYES_RELIABILITY_MIN=0.0
BAYES_RELIABILITY_MAX=0.85
```

Rationale:

- High-quality evidence can move the bot quickly.
- The cap prevents a single LLM enrichment from fully replacing prior state unless the operator explicitly allows it.
- The score remains symmetric for YES and NO evidence.
- The default weights are heuristics. Exposing them as env vars lets operators tune update aggressiveness without code changes.

Weight validation:

- If all configured weights are non-negative and their sum is positive, normalize them to sum to `1.0`.
- If any weight is negative or the sum is zero, use defaults and log a warning.

### Single-Update Movement Cap

After computing the posterior, cap a single evidence move:

```text
delta = posterior_yes - prior_yes
if abs(delta) > BAYES_MAX_SINGLE_UPDATE_PP:
    posterior_yes = prior_yes + sign(delta) * BAYES_MAX_SINGLE_UPDATE_PP

posterior_yes = clamp(posterior_yes, BAYES_MIN_PROB, BAYES_MAX_PROB)
```

Default:

```text
BAYES_MAX_SINGLE_UPDATE_PP=0.25
```

Reason:

- The source example shows a large 25 point update.
- Larger jumps should be possible only by explicit config change.
- This protects the downstream EV gate from one malformed or overconfident enrichment response.
- The final clamp must run before storing `posterior_yes` in `BayesianMarketState`, not only before reading it as a future prior.

### Evidence Identity And Duplicate Protection

Compute an evidence hash from the most specific available evidence source:

```text
1. raw_payload_ref, when present
2. normalized raw_analysis, when present
3. fallback tuple:
   market_id
   enrichment_source
   predicted_yes_probability rounded to 4 decimals
   confidence_score rounded to 4 decimals
   agreement_ratio rounded to 4 decimals
   source_quality rounded to 4 decimals
```

Use the full `sha256(...).hexdigest()` value.

If the hash matches `state.last_evidence_hash`:

```text
posterior_yes = state.posterior_yes
duplicate_evidence = true
update_count does not increment
```

The returned signal still gets Bayesian metadata so downstream logs can show that no new update was applied.

### Runtime Integration

Add one long-lived updater to live runtime:

```python
self._bayesian_store = BayesianStateStore()
self._bayesian_updater = BayesianUpdater(self._bayesian_store)
```

Call it after successful enrichment and before constructing `DecisionEngine`:

```text
candidate fetched
signal enriched
if BAYESIAN_UPDATING_ENABLED:
    signal = self._bayesian_updater.update_signal(candidate, signal)
decision = DecisionEngine(...).decide(candidate, signal, profile, sizing_mode)
```

For paper runtime, use the same integration point where enriched signals are passed into `DecisionEngine`.

Prune stale Bayesian state once per scan:

```python
self._bayesian_store.prune_stale(_float_env("BAYES_STATE_TTL_SEC", 3600.0))
```

### Gate Order

```text
1. fetch market candidate
2. enrich signal
3. Bayesian probability update
4. DecisionEngine enrichment_status check
5. effective probability availability check
6. EV gate
7. longshot_bias_gate
8. score_gate
9. risk_gate
10. sizing + execution
```

The Bayesian updater is not a gate. It does not return SKIP. It only updates the probability that later gates consume.

---

## Example

Market:

```text
candidate.implied_prob_yes = 0.35
signal.predicted_yes_probability = 0.60
confidence_score = 0.80
agreement_ratio = 0.70
source_quality = 0.75
```

Reliability:

```text
0.50 * 0.80 + 0.25 * 0.70 + 0.25 * 0.75 = 0.7625
```

Raw likelihood ratio:

```text
prior_odds = 0.35 / 0.65 = 0.5385
model_odds = 0.60 / 0.40 = 1.5000
raw_lr = 1.5000 / 0.5385 = 2.7857
```

Adjusted likelihood ratio:

```text
adjusted_lr = 2.7857 ^ 0.7625 = 2.1841
```

Posterior:

```text
posterior_odds = 0.5385 * 2.1841 = 1.1760
posterior_yes = 1.1760 / 2.1760 = 0.5404
```

Downstream EV gate now evaluates the bot's probability as `54.0%`, not the raw `60.0%`.

If the same enrichment payload repeats in the next scan, the hash matches and the posterior remains `54.0%` instead of compounding again.

---

## Data Flow

```text
MarketCandidateEvent
        |
        v
EnrichmentService -> EnrichedSignalEvent
        |
        v
BayesianUpdater
        |
        | adds posterior metadata
        v
DecisionEngine
        |
        | _effective_yes_probability(signal)
        v
probability availability check
        |
        v
EV gate -> longshot gate -> score gate -> risk gate -> sizing
```

Decision event metadata should include:

```text
predicted_yes_probability              raw model probability
effective_yes_probability              posterior when present, otherwise raw model probability
base_predicted_yes_probability         preserved raw extractor probability in Bayesian-updated signals
bayesian_prior_yes_probability         prior before evidence
bayesian_posterior_yes_probability     probability consumed downstream
bayesian_likelihood_ratio              raw LR
bayesian_adjusted_likelihood_ratio     reliability-adjusted LR
bayesian_reliability                   LR exponent
bayesian_update_count                  count of non-duplicate updates
bayesian_duplicate_evidence            duplicate evidence flag
bayesian_posterior_capped              whether the single-update cap applied
bayesian_market_anchor_gap             abs(prior - current market price)
```

---

## Implementation Sketch

```python
class BayesianUpdater:
    def __init__(self, state_store: BayesianStateStore) -> None:
        self._state_store = state_store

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
        state = self._state_store.get(candidate.market_id)
        prior_yes = (
            _clamp_probability(state.posterior_yes)
            if state is not None
            else current_market_yes
        )
        market_anchor_gap = abs(prior_yes - current_market_yes)
        evidence_hash = _evidence_hash(signal)

        if state is not None and state.last_evidence_hash == evidence_hash:
            return signal.model_copy(
                update={
                    "base_predicted_yes_probability": signal.predicted_yes_probability,
                    "bayesian_prior_yes_probability": prior_yes,
                    "bayesian_posterior_yes_probability": state.posterior_yes,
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
        posterior_yes = _posterior_from_lr(prior_yes, adjusted_lr)
        posterior_yes, capped = _cap_single_update(prior_yes, posterior_yes)
        posterior_yes = _clamp_probability(posterior_yes)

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
            update_count=(state.update_count + 1 if state else 1),
            capped=capped,
            market_anchor_gap=market_anchor_gap,
        )
        self._state_store.push_result(result)

        return signal.model_copy(
            update={
                "base_predicted_yes_probability": signal.predicted_yes_probability,
                "bayesian_prior_yes_probability": prior_yes,
                "bayesian_posterior_yes_probability": posterior_yes,
                "bayesian_likelihood_ratio": raw_lr,
                "bayesian_adjusted_likelihood_ratio": adjusted_lr,
                "bayesian_reliability": reliability,
                "bayesian_update_count": result.update_count,
                "bayesian_evidence_hash": evidence_hash,
                "bayesian_duplicate_evidence": False,
                "bayesian_posterior_capped": capped,
                "bayesian_market_anchor_gap": market_anchor_gap,
            }
        )
```

---

## Eventing And Observability

Add one compact reason string when Bayesian metadata is present:

```text
bayes prior=0.350 raw=0.600 posterior=0.540 lr=2.786 adj_lr=2.184 reliability=0.763 updates=1 duplicate=false capped=false anchor_gap=0.000
```

Do not make this reason a SKIP reason. It is explanatory metadata for ENTER/SKIP decisions produced by downstream gates.

Publish structured fields in paper/live signal event payloads when present. Existing consumers that ignore unknown fields continue to work.

Concrete payload updates:

- Update `DecisionEngine._publish_paper_signal_event()` so `PAPER_SIGNAL_EVENT` includes the Bayesian fields listed in the Data Flow section.
- Update any live runtime signal publication path that builds its own hardcoded payload instead of reusing `DecisionEngine._publish_paper_signal_event()`.
- Keep `predicted_yes_probability` as the raw extractor value and add `effective_yes_probability` for the value consumed by gates.

Downstream gate reasons should distinguish raw-vs-posterior probability:

```text
EV below threshold=0.0100 side=YES ROI=2.9% (model_yes=0.360 probability_source=bayesian raw_model_yes=0.600 market_yes=0.350 token_price=0.350 threshold=0.0200)
```

For raw-only signals:

```text
EV below threshold=0.0100 side=YES ROI=2.9% (model_yes=0.360 probability_source=raw market_yes=0.350 token_price=0.350 threshold=0.0200)
```

Log warning and fail open only when the updater itself raises unexpectedly:

```text
bayesian_updater_failed_open market_id=... error=...
```

Fail open means the original `signal.predicted_yes_probability` continues downstream.

---

## Config Reference

| Env Var | Type | Default | Description |
|---|---|---:|---|
| `BAYESIAN_UPDATING_ENABLED` | bool | `true` | Disable updater entirely when `false`. |
| `BAYES_MIN_PROB` | float | `0.01` | Lower clamp for odds math. |
| `BAYES_MAX_PROB` | float | `0.99` | Upper clamp for odds math. |
| `BAYES_RELIABILITY_MIN` | float | `0.0` | Minimum LR exponent. |
| `BAYES_RELIABILITY_MAX` | float | `0.85` | Maximum LR exponent. |
| `BAYES_WEIGHT_CONFIDENCE` | float | `0.50` | Weight for `confidence_score` in reliability. |
| `BAYES_WEIGHT_AGREEMENT` | float | `0.25` | Weight for `agreement_ratio` in reliability. |
| `BAYES_WEIGHT_SOURCE_QUALITY` | float | `0.25` | Weight for `source_quality` in reliability. |
| `BAYES_MAX_SINGLE_UPDATE_PP` | float | `0.25` | Maximum absolute posterior move per new evidence item. |
| `BAYES_MARKET_REANCHOR_WARNING_PP` | float | `0.35` | Log warning when `abs(prior - current_market_price)` exceeds this value. |
| `BAYES_STATE_TTL_SEC` | float | `3600.0` | Remove market state after no updates for this many seconds. |
| `BAYES_UPDATE_LOG_SIZE` | int | `20` | Per-market in-memory update log length. |

Suggested `.env.example` block:

```text
BAYESIAN_UPDATING_ENABLED=true
BAYES_MIN_PROB=0.01
BAYES_MAX_PROB=0.99
BAYES_RELIABILITY_MIN=0.0
BAYES_RELIABILITY_MAX=0.85
BAYES_WEIGHT_CONFIDENCE=0.50
BAYES_WEIGHT_AGREEMENT=0.25
BAYES_WEIGHT_SOURCE_QUALITY=0.25
BAYES_MAX_SINGLE_UPDATE_PP=0.25
BAYES_MARKET_REANCHOR_WARNING_PP=0.35
BAYES_STATE_TTL_SEC=3600.0
BAYES_UPDATE_LOG_SIZE=20
```

---

## Error Handling

| Case | Behaviour |
|---|---|
| `BAYESIAN_UPDATING_ENABLED=false` | Pass original signal through unchanged. |
| `signal.enrichment_status != "success"` | Pass through unchanged; existing enrichment gate handles SKIP. |
| `predicted_yes_probability is None` | Updater passes through unchanged; `DecisionEngine` returns `SKIP` with `missing predicted_yes_probability` before EV/scoring. |
| `candidate.implied_prob_yes <= 0` or `>= 1` | Clamp prior to `[BAYES_MIN_PROB, BAYES_MAX_PROB]` before odds math. |
| `raw_model_yes <= 0` or `>= 1` | Clamp model probability before odds math, but preserve raw value in `base_predicted_yes_probability`. |
| Duplicate evidence hash | Do not increment update count and do not reapply LR. |
| Invalid env config | Use defaults and log a warning, not SKIP. Invalid reliability weights fall back to default weights. |
| Single update exceeds cap | Clamp move, mark `bayesian_posterior_capped=true`, continue. |
| Posterior reaches configured bound | Clamp before storing state and before returning signal metadata. |
| Market anchor gap exceeds warning threshold | Log warning and publish `bayesian_market_anchor_gap`; do not reset prior in v1. |
| Unexpected updater exception | Log warning and fail open with original signal. |

---

## Testing Strategy

Add focused tests in `tests/pipeline/test_bayesian_updater.py`:

1. **Exact likelihood formula:** `prior=0.35`, `p_evidence_if_yes=0.70`, `p_evidence_if_no=0.25` -> posterior `0.6012`.
2. **Inferred LR full reliability:** prior `0.35`, raw model `0.60`, reliability `1.0` -> posterior `0.60`.
3. **Reliability shrinks update:** same prior/model with reliability `< 1.0` -> posterior between `0.35` and `0.60`.
4. **Negative evidence moves down:** prior `0.60`, raw model `0.40` -> posterior below `0.60`.
5. **Single-update cap applies:** prior `0.20`, raw model `0.95`, high reliability -> posterior no more than `0.45` with default cap.
6. **Duplicate evidence does not compound:** same hash twice -> update count unchanged and posterior unchanged on second call.
7. **New evidence compounds once:** two different hashes both update from previous posterior.
8. **Missing predicted probability passes through:** no Bayesian fields are added or posterior is `None`.
9. **State prune removes stale market:** old state is removed by TTL.
10. **Invalid/clamped probabilities stay finite:** odds math never divides by zero.
11. **Reliability boundary extremes:** reliability `0.0` leaves posterior equal to prior; reliability max `0.85` keeps posterior between prior and raw model.
12. **Implied probability edge clamping:** `implied_prob_yes=0.0` and `1.0` clamp to configured bounds without throwing.
13. **TTL reset reapplies same evidence:** same evidence before and after state expiration updates twice, which is expected after state reset.
14. **Stored posterior is clamped:** repeated strong updates never store posterior outside `[BAYES_MIN_PROB, BAYES_MAX_PROB]`.
15. **Invalid reliability weights fall back:** negative or zero-sum weights use default reliability weights and log a warning.
16. **Market anchor warning:** large `abs(prior - current_market_price)` emits anchor-gap metadata without resetting state.

Add `DecisionEngine` integration tests:

1. **EV gate uses posterior:** raw model would pass but posterior below threshold blocks, or raw model would fail but posterior passes.
2. **Scoring uses posterior:** monkeypatch `ScoringEngine.compute()` and assert `implied_prob_grok` equals `bayesian_posterior_yes_probability`.
3. **Kelly uses posterior:** YES/NO win probability comes from effective posterior, not raw model probability.
4. **Event payload includes Bayesian fields:** paper/live payload contains prior, posterior, LR, reliability, and duplicate flag.
5. **Missing probability skips consistently:** no posterior and no raw `predicted_yes_probability` returns `SKIP` before EV/longshot/scoring; `confidence_score` is not used as probability.
6. **Reason strings show probability source:** EV/longshot/score reasons include `probability_source=bayesian` or `probability_source=raw`.
7. **Paper runtime integration:** paper mode calls the updater around `process()` output and passes the enriched `EnrichedSignalEvent` to `DecisionEngine`.

Run:

```powershell
rtk python -m pytest tests/pipeline/test_bayesian_updater.py tests/pipeline/test_decision_engine*.py -q
```

---

## Implementation Checklist

- [ ] Add Bayesian optional fields and validators to `EnrichedSignalEvent`.
- [ ] Add `_effective_yes_probability(signal)` helper in `decision_engine.py`.
- [ ] Replace direct downstream probability reads in EV, longshot, scoring, reasons, and Kelly with the helper result.
- [ ] Add a consistent missing-probability branch in `DecisionEngine`: if the helper returns `None`, return `SKIP` before EV/longshot/scoring and do not use `confidence_score` as probability.
- [ ] Add `src/pipeline/bayesian_updater.py` with pure formula helpers, state store, updater, and result dataclasses.
- [ ] Compute evidence hashes from `raw_payload_ref`, `raw_analysis`, or structured fallback fields.
- [ ] Use full SHA256 evidence hashes.
- [ ] Add duplicate-evidence protection.
- [ ] Add single-update movement cap.
- [ ] Clamp `posterior_yes` to `[BAYES_MIN_PROB, BAYES_MAX_PROB]` before every `BayesianMarketState` write.
- [ ] Expose and validate reliability weight env vars.
- [ ] Compute `bayesian_market_anchor_gap` and log warning when it exceeds `BAYES_MARKET_REANCHOR_WARNING_PP`.
- [ ] Add runtime-owned `BayesianStateStore` and `BayesianUpdater` in live runtime.
- [ ] Integrate the updater after enrichment and before `DecisionEngine.decide()`.
- [ ] Verify paper runtime `process()` returns `EnrichedSignalEvent` with `predicted_yes_probability`, quality fields, `raw_payload_ref`, and `raw_analysis`.
- [ ] Add the same integration point in paper runtime if paper mode uses enriched signals directly.
- [ ] Update `_publish_paper_signal_event()` to include Bayesian metadata fields and `effective_yes_probability`.
- [ ] Update live runtime signal payloads if they build a separate hardcoded event dict.
- [ ] Emit the compact Bayesian reason string when metadata is present.
- [ ] Update EV/longshot/score reason strings to include `probability_source` and raw-vs-posterior values.
- [ ] Add env examples for Bayesian config.
- [ ] Add focused updater unit tests.
- [ ] Add DecisionEngine tests proving posterior drives EV, score, and Kelly.
- [ ] Add DecisionEngine test proving missing probability skips consistently without confidence fallback.
- [ ] Add paper runtime integration test.
- [ ] Run targeted pipeline tests.

---

## Future Extension: Explicit Evidence Likelihoods

When prompt/schema changes are allowed, add explicit extractor fields:

```python
evidence_label: str | None
p_evidence_if_yes: float | None
p_evidence_if_no: float | None
```

Then `BayesianUpdater` can prefer direct likelihood math:

```text
LR = p_evidence_if_yes / p_evidence_if_no
```

and fall back to inferred LR only when explicit fields are missing. This keeps v1 small while leaving a clean path to the exact section-4 formula.

Other non-blocking extensions:

- **Market re-anchor reset:** Add `BAYES_MARKET_REANCHOR_RESET_ENABLED` and `BAYES_MARKET_REANCHOR_RESET_PP` if live results show stale posterior state is harming Kelly sizing.
- **Multiple evidence items per scan:** If enrichment later emits separate SERP/Grok/Gemini evidence items, update through a bounded evidence loop instead of treating the merged signal as one bundle.
- **Correlated evidence controls:** Add source-level deduplication or correlation penalties when repeated model/search outputs are likely based on the same news item.
