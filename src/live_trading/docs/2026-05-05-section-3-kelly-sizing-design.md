# Design: Side-Aware Kelly Sizing

## Understanding Summary

- **What:** Redesign the `sizing_mode="kelly"` branch so Kelly sizing is computed from the intended contract side, not always from the YES market price.
- **Why:** Section-3 Kelly sizing answers the bankroll question after a trade has passed EV, longshot, score, and risk gates. Wrong-side Kelly sizing can materially overstate or understate stake size.
- **Who:** Runs inside `DecisionEngine.decide()` only after the trade is approved by all gates.
- **Key constraints:** No external I/O, no network calls, no database writes, and target latency is under 1ms per decision.
- **Fallback behavior:** If Kelly inputs/config are invalid or full Kelly is non-positive, fall back to percent sizing and log a warning.
- **Non-goals:** No new risk profile schema migration, no martingale redesign, no changes to EV/longshot/score/risk gate order.

---

## Confirmed Decisions

| Decision | Value |
|---|---|
| Kelly branch scope | Redesign the full `sizing_mode="kelly"` branch |
| Side handling | Use intended side: YES uses YES price/probability, NO uses NO price/probability |
| Default Kelly fraction | `0.50` (half-Kelly) |
| Hard cap | Configurable, default `15%` |
| Effective cap | `min(KELLY_HARD_CAP_PCT, profile.kelly_cap_pct)` |
| `f* <= 0` behavior | Fall back to percent sizing |
| Invalid config behavior | Fail open to percent sizing and log warning |
| Performance target | Under 1ms, in-process only |
| Scale assumption | Current workload: up to a few hundred markets per cycle, single process |

---

## Current State

`DecisionEngine.decide()` currently computes Kelly like this:

```python
odds = 1 / candidate.implied_prob_yes if candidate.implied_prob_yes > 0 else 2.0
stake = self._sizer.compute_kelly(
    bankroll=self.bankroll,
    win_prob=predicted_yes_probability,
    odds=odds,
    kelly_fraction=profile.kelly_fraction,
    kelly_cap_pct=profile.kelly_cap_pct,
)
```

Problems:

- The code always uses `candidate.implied_prob_yes`.
- The code always uses `predicted_yes_probability`.
- For `side="NO"`, this sizes against the wrong contract.
- `PositionSizer.compute_kelly()` only returns a float, so `DecisionEngine` cannot explain cap/fallback behavior in decision reasons.
- `f* <= 0` currently returns `0.0`, and the later stake-zero block turns that into `SKIP`. The desired behavior is percent fallback.

---

## Design Approaches

### Recommended: Structured Kelly Result

Add a structured Kelly sizing method in `src/risk/sizing.py` that returns both the stake and calculation metadata.

Pros:

- Keeps math in `PositionSizer`, not scattered through `DecisionEngine`.
- Gives enough metadata for logs/reasons/tests.
- Makes fallback behavior explicit and testable.
- Preserves `compute_percent()` and can keep existing `compute_kelly()` for compatibility.

Cons:

- Adds a small dataclass and a new method.

### Alternative: Inline Kelly In DecisionEngine

Move all Kelly math into the `sizing_mode == "kelly"` branch.

Pros:

- Fewer files changed.
- Very direct implementation.

Cons:

- Bloats `DecisionEngine`.
- Harder to test the sizing formula independently.
- Duplicates config validation and fallback logic around decision flow.

### Alternative: Replace PositionSizer API Entirely

Replace `compute_kelly()` with a new side-aware API.

Pros:

- Cleaner long-term public API.

Cons:

- Higher blast radius because existing tests/callers may depend on the current method.
- Not needed for this scope.

Decision: use the structured-result approach and keep old APIs unless cleanup is explicitly requested later.

---

## Final Design

### Contract Resolution

Use the already established side-selection semantics:

```text
if score.side == "YES":
    token_price = candidate.implied_prob_yes
    win_prob = predicted_yes_probability
else:
    token_price = 1.0 - candidate.implied_prob_yes
    win_prob = 1.0 - predicted_yes_probability
```

Reason:

- At this point `score` is available and has already selected the intended side.
- This avoids a second side decision drifting from `ScoringEngine`.
- It matches the section-1 directional EV semantics.

### Kelly Formula

```text
b = (1 - token_price) / token_price
q = 1 - win_prob
full_kelly = win_prob - (q / b)
adjusted_fraction = full_kelly * kelly_fraction
effective_cap_fraction = min(env_cap_pct, profile_cap_pct) / 100
stake = bankroll * min(adjusted_fraction, effective_cap_fraction)
```

This is the standard Kelly formula:

```text
f* = (b * p - q) / b
```

written in normalized form as:

```text
full_kelly = win_prob - ((1 - win_prob) / b)
```

Both forms are algebraically equivalent, but the normalized form avoids making the final `/ b` look like an accidental extra divisor during review.

Input guards:

- `bankroll > 0`
- `0 < token_price < 1`
- `0 <= win_prob <= 1`
- `0 < kelly_fraction <= 1`
- `0 <= profile.kelly_cap_pct`
- `0 <= KELLY_HARD_CAP_PCT`

If any guard fails, Kelly falls back to percent sizing.

Boundary note:

- `win_prob=0` is valid input but will naturally produce non-positive Kelly and trigger percent fallback.
- `win_prob=1` is valid input and can produce a large Kelly fraction, which must still be capped.

### Kelly Fraction Resolution

Use this priority:

```text
kelly_fraction = profile.kelly_fraction if valid else KELLY_FRACTION_DEFAULT
```

Default:

```text
KELLY_FRACTION_DEFAULT=0.50
```

Rationale:

- Risk profiles already have `kelly_fraction`.
- The global default only protects missing/invalid profile values.
- User-selected operating default is half-Kelly.

### Hard Cap Resolution

Use both caps:

```text
env_cap_pct = KELLY_HARD_CAP_PCT default 15.0
profile_cap_pct = profile.kelly_cap_pct
effective_cap_pct = min(env_cap_pct, profile_cap_pct)
```

Rationale:

- Env cap is an operator-level emergency brake.
- Profile cap remains strategy-specific.
- `min()` preserves the stricter control.

### Percent Fallback

Fallback stake uses the existing percent sizing behavior. Current `PositionSizer.compute_percent()` accepts both `stake_pct` and `max_stake`; passing `max_stake = bankroll * stake_pct / 100` is redundant with the raw percent calculation, but it preserves the current behavior exactly.

```python
stake = self._sizer.compute_percent(
    bankroll=self.bankroll,
    stake_pct=profile.max_stake_trade_pct,
    min_stake=5.0,
    max_stake=self.bankroll * profile.max_stake_trade_pct / 100,
)
```

Implementation should wrap this in a small local helper in `DecisionEngine` to avoid duplicating the fallback call across invalid-config and non-positive-Kelly paths.

Fallback reasons should be appended to `reasons`, but fallback should not create an immediate `SKIP`.

Example reasons:

```text
kelly_fallback=percent reason=non_positive_full_kelly
kelly_fallback=percent reason=invalid_config KELLY_HARD_CAP_PCT=-1
```

### Decision Reasons

For successful Kelly sizing, append a compact reason before creating `TradeDecisionEvent`:

```text
kelly side=NO token_price=0.400 win_prob=0.550 full=0.250 adjusted=0.125 cap=0.150 capped=false stake=1250.00
```

Then keep the existing score reason:

```text
edge_score=-0.100, confidence=0.800
```

The exact ordering can be:

```text
1. kelly sizing reason, when sizing_mode == "kelly"
2. score/confidence reason
```

### Sizing Result Shape

Add a dataclass in `src/risk/sizing.py`:

```python
@dataclass(frozen=True)
class KellySizingResult:
    stake: float
    side: str
    token_price: float
    win_prob: float
    full_kelly_fraction: float
    adjusted_fraction: float
    effective_cap_pct: float
    capped: bool
    fallback_used: bool
    fallback_stake: float | None = None
    fallback_reason: str | None = None
```

Recommended new method:

```python
def compute_side_aware_kelly(
    self,
    *,
    bankroll: float,
    side: str,
    token_price: float,
    win_prob: float,
    kelly_fraction: float,
    profile_cap_pct: float,
    hard_cap_pct: float,
) -> KellySizingResult:
    ...
```

The method should not call `compute_percent()`. It should report fallback intent through `fallback_used=True`; `DecisionEngine` performs the actual percent fallback so the fallback stake remains aligned with profile percent sizing.

Caller responsibility:

- `DecisionEngine` computes the side-aware `token_price` and `win_prob` before calling `compute_side_aware_kelly()`.
- For `NO`, that means `token_price = 1.0 - candidate.implied_prob_yes`.
- `PositionSizer` still validates `token_price`, but it should not infer market direction from YES probability.

Fallback convention:

- `stake` is the Kelly stake. When `fallback_used=True`, set `stake=0.0`.
- `fallback_stake` is `None` inside `PositionSizer` because the sizer does not know the percent fallback policy.
- `DecisionEngine` computes the percent fallback stake and may include it in the final reason string.
- Never use `NaN` for fallback stake or fractions; use `0.0` and explicit `fallback_used=True`.

---

## Data Flow

```text
MarketCandidateEvent + EnrichedSignalEvent
        |
        v
enrichment gate
        |
        v
EV gate
        |
        v
longshot_bias_gate
        |
        v
score_gate -> score.side
        |
        v
risk_gate
        |
        v
side-aware Kelly sizing
        |
        v
optional martingale adjustment
        |
        v
final exposure cap after martingale
        |
        v
TradeDecisionEvent(action="ENTER")
```

Martingale note:

- Kelly cap applies to the base stake before martingale adjustment.
- Martingale can increase the stake after Kelly sizing.
- Therefore the implementation must apply a final exposure cap after martingale using the same effective Kelly cap when `sizing_mode == "kelly"`.
- If martingale pushes stake above the effective cap, clamp to `bankroll * effective_cap_pct / 100` and append a reason such as `kelly_post_martingale_cap applied=true cap_pct=...`.

---

## Error Handling

| Case | Behavior |
|---|---|
| `predicted_yes_probability is None` | Kelly uses the existing resolved fallback `predicted_yes_probability = confidence_score or 0.5`. |
| `score.side == "NO"` | Use `token_price = 1 - implied_prob_yes` and `win_prob = 1 - predicted_yes_probability`. |
| `candidate.implied_prob_yes is None` | Do not call `compute_side_aware_kelly()`; fallback to percent sizing and log warning. |
| `candidate.implied_prob_yes <= 0` or `candidate.implied_prob_yes >= 1` | Do not call `compute_side_aware_kelly()`; fallback to percent sizing and log warning. |
| `token_price <= 0` or `token_price >= 1` | Kelly fallback to percent sizing. |
| `full_kelly_fraction <= 0` | Kelly fallback to percent sizing. |
| `KELLY_HARD_CAP_PCT` invalid | Kelly fallback to percent sizing and log warning. |
| `profile.kelly_cap_pct` invalid | Kelly fallback to percent sizing and log warning. |
| `profile.kelly_fraction` invalid | Use default half-Kelly if possible; otherwise fallback percent. |
| Unexpected exception | Log warning, fallback percent sizing. |

---

## Config Reference

| Env Var | Type | Default | Description |
|---|---:|---:|---|
| `KELLY_FRACTION_DEFAULT` | float | `0.50` | Used when profile Kelly fraction is missing/invalid. |
| `KELLY_HARD_CAP_PCT` | float | `15.0` | Operator-level cap; effective cap is `min(env, profile)`. |

Existing profile fields remain active:

| Field | Description |
|---|---|
| `profile.kelly_fraction` | Strategy-specific Kelly multiplier. |
| `profile.kelly_cap_pct` | Strategy-specific maximum stake percentage. |
| `profile.max_stake_trade_pct` | Percent sizing fallback stake percentage. |

---

## Testing Strategy

Add or update focused tests:

1. `PositionSizer` computes YES Kelly with token price and win probability.
2. `PositionSizer` computes NO Kelly using NO price/probability passed by caller.
3. Kelly applies half-Kelly when profile fraction is valid.
4. Kelly effective cap uses `min(KELLY_HARD_CAP_PCT, profile.kelly_cap_pct)`.
5. Kelly caps stake when adjusted fraction exceeds effective cap.
6. Kelly returns fallback metadata when `full_kelly_fraction <= 0`.
7. `DecisionEngine` with `sizing_mode="kelly"` sizes YES side from YES token.
8. `DecisionEngine` with `sizing_mode="kelly"` sizes NO side from NO token.
9. Invalid `KELLY_HARD_CAP_PCT` falls back to percent sizing and appends a fallback reason.
10. Invalid `candidate.implied_prob_yes` falls back before calling `compute_side_aware_kelly()`.
11. `win_prob=0` falls back without treating input validation as an exception.
12. Martingale cannot push final Kelly-mode stake above the effective cap.
13. Existing percent sizing behavior remains unchanged.

Run:

```powershell
rtk python -m pytest tests/pipeline tests/risk -q
```

If `tests/risk` does not exist yet, create focused sizing tests under `tests/risk/test_sizing.py`.

---

## Implementation Checklist

- [ ] Add `KellySizingResult` dataclass in `src/risk/sizing.py`.
- [ ] Add `compute_side_aware_kelly()` to `PositionSizer`.
- [ ] Keep `compute_kelly()` unless a later cleanup explicitly removes it.
- [ ] Add env examples: `KELLY_FRACTION_DEFAULT=0.50`, `KELLY_HARD_CAP_PCT=15.0`.
- [ ] Replace the `sizing_mode == "kelly"` branch in `DecisionEngine.decide()`.
- [ ] Resolve token price and win probability from `score.side`.
- [ ] Guard `candidate.implied_prob_yes` before calling `compute_side_aware_kelly()`.
- [ ] Use `min(KELLY_HARD_CAP_PCT, profile.kelly_cap_pct)` as effective cap.
- [ ] Fallback to percent sizing when Kelly result reports fallback.
- [ ] Append concise Kelly sizing or fallback reason to `TradeDecisionEvent.reasons`.
- [ ] Preserve martingale adjustment after base stake calculation.
- [ ] Re-apply the effective Kelly cap after martingale adjustment when `sizing_mode == "kelly"`.
- [ ] Add `PositionSizer` tests and `DecisionEngine` Kelly branch tests.
- [ ] Run `tests/pipeline` and sizing tests.

---

## Decision Log

| Decision | Alternatives Considered | Rationale |
|---|---|---|
| Redesign full Kelly branch | Small patch to existing `compute_kelly()` | Side-aware sizing changes branch semantics enough to warrant a clear redesign. |
| Use `score.side` for side resolution | Re-resolve side from raw model/market edge | `score.side` is the approved trade side after scoring. |
| Use half-Kelly default | Quarter-Kelly; full Kelly | User selected half-Kelly. |
| Configurable hard cap default 15% | Fixed 5%; profile-only cap | User selected configurable cap, default 15%. |
| Effective cap is `min(env, profile)` | Env-only; profile-only | Preserves both operator and strategy controls. |
| `f* <= 0` falls back to percent sizing | SKIP; stake zero | User selected percent fallback. |
| Invalid config falls back to percent sizing | SKIP; raise exception | User selected fail-open behavior. |
| Structured result dataclass | Return float only | Needed for reasons, fallback metadata, and focused tests. |
| Re-apply Kelly cap after martingale | Allow martingale to exceed Kelly cap | Kelly cap is an exposure constraint, so final stake must respect it even after martingale adjustment. |
