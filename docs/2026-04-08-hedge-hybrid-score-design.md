# HEDGE Step 2 Redesign: Hybrid Score V2 (EV + HRS + Monte Carlo + Sizing Modes)

## Status

Approved for implementation

## Date

2026-04-08

## Source of decisions

Operator choices confirmed in brainstorming:

1. Keep 2-leg hedge flow (buy both outcomes).
2. Step 2 recommendation uses Hybrid score, not `worst_case_net` hard gate.
3. Keep base Hybrid weighting: EV 70% + HRS 30%.
4. Keep Gemini probability estimate anchored to market baseline for model probability.
5. Add Monte Carlo in all three roles:
   - risk overlay
   - decision-score input
   - sizing selector / sizing refinement
6. Keep total capital fixed; new modes only redistribute capital between the 2 legs.
7. Add sizing modes:
   - `balanced`
   - `aggressive`
   - `safestest`
8. Use `market_prob` to decide which leg is high-win-rate vs low-win-rate for sizing mode logic.
9. `aggressive` allocates more capital to the lower `market_prob` leg.
10. `safestest` allocates more capital to the higher `market_prob` leg and targets breakeven-or-near-breakeven if that leg wins.
11. GUI must show 2-leg sizing in both USDC and percent of total capital.
12. Final score is Hybrid plus Monte Carlo adjustment.
13. Execute enable rule uses final score, not worst-case hard gate.
14. Recommendation thresholds:
    - `>= 0.68`: Strong Hedge
    - `0.48 - 0.67`: Marginal Hedge
    - `< 0.48`: Hedge Exists
15. EV score transform remains sigmoid.
16. Sigmoid slope remains `k = 20`.

## Problem statement

Current Step 2 behavior assumes both legs use equal volume and relies on a deterministic recommendation that cannot express operator risk posture. In practice:

- equal-volume sizing hides meaningful capital-allocation choices
- `worst_case_net > 0` is too strict for live 2-leg hedge conditions with fee/slippage
- the operator cannot choose between upside-seeking vs capital-protection hedge posture
- the UI shows only point estimates, not the distribution of likely outcomes

The redesign upgrades Step 2 from a strict equal-size, worst-case-gated calculator into a fixed-capital decision engine with:

- probability-aware deterministic EV
- operator-selectable sizing mode
- Monte Carlo risk distribution
- final recommendation driven by both deterministic score and simulated risk

## Understanding summary

- Step 1 HRS remains unchanged.
- Step 2 becomes `Hybrid V2`, not just EV plus HRS.
- Total capital stays fixed and is redistributed across the 2 legs.
- `market_prob` determines which leg is treated as high-probability or low-probability for sizing.
- Monte Carlo is additive, not a full replacement for deterministic logic.
- GUI must expose mode, leg USDC allocation, and leg percent allocation clearly.
- `worst_case_net` remains visible for operator awareness, but it is no longer the hard execute gate.

## Assumptions

- `market_prob` is derived from live entry prices used in the Step 2 calculation snapshot, not from static Gamma prices.
- The existing Step 2 input remains `stake_per_outcome`, and total capital remains `2 x stake_per_outcome`.
- Gemini probability output is still normalized and clamped around market baseline before becoming `model_prob`.
- Monte Carlo must be fast enough for interactive UI use; deterministic fallback is required when MC is unavailable.
- `safestest` is best-effort under a fixed total-capital constraint; exact breakeven may be impossible in some quote/reserve regimes.
- Existing fee/slippage accounting remains in place and must be included in both deterministic and MC paths.

## Goals

- Preserve 2-leg hedge execution architecture.
- Make Step 2 recommendation aligned with "should we enter now?" decision.
- Keep Step 1 HRS unchanged.
- Add operator-selectable asymmetric sizing while keeping total capital fixed.
- Add Monte Carlo-based risk visibility and score adjustment.
- Show both USDC and percent sizing on the GUI.
- Keep `worst_case_net` visible for operator awareness, but do not hard-block execution with it.

## Non-goals

- No switch to a 1-leg directional strategy.
- No auto-trading without operator action.
- No removal of fee/slippage accounting.
- No change to Step 1 HRS formula.
- No increase of total capital as part of `aggressive` or `safestest`.
- No replacement of deterministic scoring with a Monte Carlo-only optimizer.

## Final decision model

### 1) Step 1 remains unchanged

`HRS = uncertainty_score * 0.60 + mispricing_symmetry * 0.40`

Step 1 label remains HRS-only.

### 2) Market-implied baseline probabilities

Use live entry prices from the Step 2 calculation snapshot:

- `p_mkt_a_raw = entry_price_a`
- `p_mkt_b_raw = entry_price_b`
- `sum_raw = p_mkt_a_raw + p_mkt_b_raw`
- `p_mkt_a = p_mkt_a_raw / sum_raw`
- `p_mkt_b = p_mkt_b_raw / sum_raw`

If `sum_raw <= 0`, fail closed.

These `market_prob` values are the only probabilities used to decide:

- which leg is `high_prob_leg`
- which leg is `low_prob_leg`
- how `aggressive` and `safestest` sizing are oriented

### 3) Gemini probability estimate anchored to market baseline

Gemini meta-judge receives:

- normalized market baseline (`p_mkt_a`, `p_mkt_b`)
- Step 1 features (`HRS`, uncertainty, symmetry, source details)
- optional time-left context

Gemini returns:

- `p_gemini_a` in `[0,1]`
- `p_gemini_b` in `[0,1]`
- `confidence` in `[0,1]`
- `reasoning_short`

Guardrails:

- normalize Gemini output so `p_gemini_a + p_gemini_b = 1`
- clamp drift from market baseline:
  - `delta_cap = 0.03 + 0.12 * HRS`
  - `p_model_a = clamp(p_gemini_a, p_mkt_a - delta_cap, p_mkt_a + delta_cap)`
  - `p_model_b = 1 - p_model_a`

This keeps model belief anchored to market while allowing larger deviation when HRS is high.

### 4) Total capital and per-leg stake

Keep the existing Step 2 capital convention:

- `stake_per_outcome` remains the operator input
- `total_capital = 2.0 * stake_per_outcome`

Sizing modes redistribute that fixed total:

- `stake_a = total_capital * w_a`
- `stake_b = total_capital * w_b`
- `w_a + w_b = 1`

### 5) Sizing modes

#### `balanced`

- `w_a = 0.5`
- `w_b = 0.5`

This preserves the current equal-volume behavior.

#### `aggressive`

Let:

- `edge = abs(p_mkt_a - p_mkt_b)`
- `tilt = clamp(base_tilt + edge_multiplier * edge, tilt_min, tilt_max)`

Recommended defaults:

- `base_tilt = 0.05`
- `edge_multiplier = 0.50`
- `tilt_min = 0.05`
- `tilt_max = 0.20`

If leg A is the low-probability leg:

- `w_a = 0.5 + tilt`
- `w_b = 0.5 - tilt`

If leg B is the low-probability leg:

- `w_b = 0.5 + tilt`
- `w_a = 0.5 - tilt`

This increases upside if the low-probability leg wins, at the cost of worse loss if it loses.

#### `safestest`

Identify the higher `market_prob` leg as `high_prob_leg`.

Let:

- `stake_h = total_capital * w_h`
- `stake_l = total_capital * (1 - w_h)`
- `fee_rate_h`, `fee_rate_l` be deterministic fee reserve rates per USDC stake
- `slip_rate_h`, `slip_rate_l` be deterministic slippage reserve rates per USDC stake

Target:

- `net_if_high_prob_wins ~= 0`

Closed-form target weight:

`w_h_star = (1 + fee_rate_l + slip_rate_l) / (1 / entry_price_h - fee_rate_h - slip_rate_h + fee_rate_l + slip_rate_l)`

Denominator guard:

- compute `denominator = 1 / entry_price_h - fee_rate_h - slip_rate_h + fee_rate_l + slip_rate_l`
- if `denominator <= 0`, closed-form is undefined — skip `w_h_star` and proceed directly to best-effort fallback

Rules:

- if `denominator > 0` and `w_h_star` falls inside `[min_high_prob_weight, max_high_prob_weight]`, use it
- otherwise choose the feasible `w_h` that minimizes `abs(net_if_high_prob_wins)`
- enforce `w_h >= 0.5`

Recommended defaults:

- `min_high_prob_weight = 0.50`
- `max_high_prob_weight = 0.95`

This mode is best-effort under a fixed capital constraint. Exact breakeven may be impossible.

### 6) Deterministic expected value in 2-leg space

From the selected sizing mode and deterministic calculator snapshot:

- `net_if_a_wins`
- `net_if_b_wins`
- `total_capital`
- `p_model_a`
- `p_model_b`

Compute:

- `ev_net = p_model_a * net_if_a_wins + p_model_b * net_if_b_wins`
- `ev_roi = ev_net / total_capital`

If `total_capital <= 0`, fail closed.

### 7) EV score (sigmoid)

- `ev_score = 1 / (1 + exp(-20 * ev_roi))`

Properties:

- `ev_roi = 0` => `ev_score = 0.5`
- positive EV increases score smoothly
- negative EV decreases score smoothly

### 8) Base Hybrid score

- `base_hybrid_score = 0.70 * ev_score + 0.30 * HRS`

This preserves the original Hybrid design as the deterministic core.

### 9) Monte Carlo layer

Monte Carlo runs after:

- live quotes are resolved
- deterministic reserves are computed
- a sizing mode is chosen

Each simulation path samples:

- `p_true_a` around `p_model_a`
- outcome winner from sampled probability
- realized slippage around deterministic reserve
- realized fee jitter around deterministic fee reserve
- realized `net_pnl`

Recommended probability sampling:

- sample `p_true_a` from a truncated normal centered at `p_model_a`
- standard deviation:
  - `sigma_prob = prob_sigma_min + prob_sigma_hrs * (1 - HRS) + prob_sigma_drift * abs(p_model_a - p_mkt_a)`
- clamp sampled probability back into `[p_mkt_a - delta_cap, p_mkt_a + delta_cap]`

Recommended reserve perturbation:

- slippage multiplier sampled from triangular distribution:
  - min `0.5`
  - mode `1.0`
  - max `1.5`
- fee jitter sampled in a narrow band around deterministic reserve:
  - `fee_jitter_pct = +/- 10%`

Monte Carlo outputs:

- `mc_expected_pnl`
- `mc_expected_roi`
- `mc_prob_profit`
- `mc_prob_breakeven_or_better`
- `mc_p5_pnl`
- `mc_p50_pnl`
- `mc_p95_pnl`
- `mc_cvar_95`
- `mc_max_draw_proxy`
- `mc_risk_score`

`mc_risk_score` must be normalized to `[0,1]`. It should increase when:

- probability of profit improves
- lower-tail loss improves
- CVaR improves
- variance stays controlled

Concrete formula:

```
mc_p50_roi       = mc_p50_pnl / total_capital
mc_cvar_roi      = mc_cvar_95 / total_capital

mc_p50_component = 1 / (1 + exp(-10 * mc_p50_roi))
mc_tail_component = 1 / (1 + exp(-10 * mc_cvar_roi))

mc_risk_score = clamp(
    0.50 * mc_prob_profit
    + 0.30 * mc_p50_component
    + 0.20 * mc_tail_component,
    0.0, 1.0
)
```

Defaults: `k_p50 = 10`, `k_tail = 10`.  
`mc_cvar_95` is the expected PnL of the worst 5% paths (negative = loss). Higher (less negative) is better.

### 10) Monte Carlo roles

Monte Carlo is used in all three roles:

#### Risk overlay

Show PnL distribution, not just point outcomes.

#### Decision-score input

Use `mc_risk_score` to adjust deterministic Hybrid.

#### Sizing selector / refinement

Within each sizing mode, Monte Carlo may scan candidate allocations around the deterministic target and choose the best candidate for that mode objective:

- `balanced`: maximize `final_hybrid_score`
- `aggressive`: maximize upside percentile with tail-loss penalty
- `safestest`: minimize `abs(mc_p50_pnl_if_high_prob_wins)` or maximize probability of breakeven-or-better when the high-probability leg wins

**Execution ordering when MC refinement changes sizing:**

1. `HedgeSizingStrategyEngine` produces the deterministic target allocation.
2. `HedgeDecisionEngine` computes `ev_net`, `ev_roi`, `ev_score`, `base_hybrid_score` using that allocation.
3. `HedgeMonteCarloEngine` may scan candidate allocations within the mode bounds.
4. If MC refinement selects a different allocation, **`HedgeDecisionEngine` must re-run** with the refined allocation before computing `base_hybrid_score` and `final_hybrid_score`.
5. The final allocation, deterministic scores, and MC stats must all be mutually consistent before they are emitted.

### 11) Final score

Use a two-stage score:

- `base_hybrid_score = 0.70 * ev_score + 0.30 * HRS`
- `final_hybrid_score = (1 - mc_weight) * base_hybrid_score + mc_weight * mc_risk_score`

Recommended default:

- `mc_weight = 0.20`

This keeps deterministic Hybrid as the core and uses Monte Carlo as a risk-aware adjustment layer.

### 12) Final label mapping

- `final_hybrid_score >= 0.68` => `Strong Hedge`
- `0.48 <= final_hybrid_score < 0.68` => `Marginal Hedge`
- `final_hybrid_score < 0.48` => `Below Threshold` (displayed as: "Hedge Exists – Score Too Low")

> Rationale for label change: "Hedge Exists" alone is ambiguous when the execute button is disabled. The sub-label "Score Too Low" clarifies that an opportunity was detected but the score did not meet the execute threshold.

`No Hedge` is reserved for invalid/system states only:

- missing probability payload
- stale/invalid quotes
- calculation error
- Monte Carlo input failure without deterministic fallback
- division-by-zero or malformed sizing state

## Execute enable rule

Execute button state:

- enabled when `final_hybrid_score >= 0.48`
- disabled when `final_hybrid_score < 0.48`

Important:

- remove hard gate `worst_case_net <= 0` from execution blocker logic
- keep mandatory recalc before execution
- recalc recomputes:
  - market probabilities
  - sizing mode output
  - deterministic EV
  - Monte Carlo adjustment when available
- if Monte Carlo is unavailable during recalc:
  - fall back to `base_hybrid_score`
  - mark payload with `mc_status = "fallback"`
  - in fallback mode `final_hybrid_score = base_hybrid_score`; the same execute threshold (`0.48`) applies
  - note: `base_hybrid_score` and the normal `final_hybrid_score` (with MC contribution) may diverge at the threshold boundary; this is expected and acceptable during MC-unavailable periods

## UI contract changes (Step 2 block)

Add or update these Step 2 fields:

- `Sizing mode: balanced|aggressive|safestest`
- `Market baseline: p_a=..., p_b=...`
- `Gemini prob: p_a=..., p_b=... (conf=...)`
- `Model prob (anchored): p_a=..., p_b=...`
- `Leg A: ... USDC (...%)`
- `Leg B: ... USDC (...%)`
- `EV ROI: ...%`
- `EV Score(sigmoid k=20): ...`
- `Base Hybrid Score: ...`
- `MC Risk Score: ...`
- `Final Hybrid Score: ...`
- `MC Prob Profit: ...%`
- `MC P5/P50/P95 PnL: ... / ... / ... USDC`
- `MC CVaR95: ... USDC`
- `recommendation: Strong|Marginal|Exists`
- `worst-case: ... USDC` (reference only, not gate)

Color direction:

- score and sizing fields: matrix green theme for primary values
- recommendation colors remain semantic
- percent sizing should be visually paired with USDC sizing
- worst-case negative stays warning/loss color with `(reference)` hint

### Quick Hedge popup

Popup must show:

- selected sizing mode
- leg A sizing in USDC and percent
- leg B sizing in USDC and percent
- base Hybrid score
- MC risk score
- final Hybrid score
- execute-allowed status
- worst-case net as reference

## Data model changes

## HedgeResearchSnapshot (extend)

Add fields:

- `market_prob_a: float`
- `market_prob_b: float`
- `gemini_prob_a: float`
- `gemini_prob_b: float`
- `gemini_confidence: float`
- `model_prob_a: float`
- `model_prob_b: float`
- `probability_note: str | None`

## HedgeCalculationSnapshot (extend)

Add fields:

- `sizing_mode: str`
- `stake_a: float`
- `stake_b: float`
- `sizing_weight_a: float`
- `sizing_weight_b: float`
- `market_prob_a: float`
- `market_prob_b: float`
- `ev_net: float`
- `ev_roi: float`
- `ev_score: float`
- `base_hybrid_score: float`
- `mc_risk_score: float | None`
- `final_hybrid_score: float`
- `hybrid_label: str`
- `execute_allowed: bool`
- `mc_status: str`
- `mc_expected_pnl: float | None`
- `mc_expected_roi: float | None`
- `mc_prob_profit: float | None`
- `mc_prob_breakeven_or_better: float | None`
- `mc_p5_pnl: float | None`
- `mc_p50_pnl: float | None`
- `mc_p95_pnl: float | None`
- `mc_cvar_95: float | None`
- `mc_max_draw_proxy: float | None`
- `sizing_note: str | None`

Compatibility:

- keep existing fields (`stake_per_outcome`, `worst_case_net`, `best_case_net`, `executable`) for transition
- deprecate `executable` meaning in code paths and migrate to `execute_allowed`

## Event payload updates

### `HEDGE_RESEARCH_RESULT`

Must include:

- existing HRS payload
- baseline market probabilities
- Gemini probabilities and confidence
- anchored model probabilities

### `HEDGE_CALC_RESULT`

Must include:

- existing net scenarios
- sizing mode
- per-leg stake USDC
- per-leg stake percent
- EV / base Hybrid / final Hybrid fields
- Monte Carlo fields
- `execute_allowed`
- `hybrid_label`
- `mc_status`

### `HEDGE_EXEC_ERROR`

When blocked by score:

- error text: `Execution blocked: final_hybrid_score < threshold`
- include:
  - threshold
  - current final score
  - base score
  - mc status
  - sizing mode

## Service-layer changes

## Research orchestrator

- extend Gemini prompt schema to return probability fields
- apply normalization and bounds
- emit enriched research payload

## Calculator / decision engines

Split Step 2 logic into pure modules:

### `HedgeSizingStrategyEngine`

Responsibilities:

- derive `balanced`, `aggressive`, and `safestest` allocation
- keep total capital fixed
- emit per-leg stake USDC and percent

### `HedgeDecisionEngine`

Responsibilities:

- compute deterministic:
  - `ev_net`
  - `ev_roi`
  - `ev_score`
  - `base_hybrid_score`

### `HedgeMonteCarloEngine`

Responsibilities:

- simulate PnL distribution
- compute Monte Carlo summary stats
- compute `mc_risk_score`
- optionally refine sizing inside the selected sizing mode

Inputs:

- quote snapshot
- reserves
- selected sizing mode
- research snapshot probabilities and HRS

Outputs:

- MC statistics
- optional refined sizing
- `final_hybrid_score`
- `hybrid_label`
- `execute_allowed`

## Execution service

- recalc before placement stays mandatory
- replace `worst_case_net <= 0` block with `final_hybrid_score < execute_threshold`
- include sizing mode and per-leg sizing details in execution logging and errors

## Configuration

Add or extend runtime config:

```yaml
hedge:
  hybrid:
    ev_weight: 0.70
    hrs_weight: 0.30
    mc_weight: 0.20
    execute_threshold: 0.48
    strong_threshold: 0.68
    ev_sigmoid_k: 20.0
    delta_cap_min: 0.03
    delta_cap_max: 0.15
  sizing:
    default_mode: balanced
    aggressive:
      base_tilt: 0.05
      edge_multiplier: 0.50
      tilt_min: 0.05
      tilt_max: 0.20
    safestest:
      min_high_prob_weight: 0.50
      max_high_prob_weight: 0.95
      breakeven_tolerance_usdc: 0.25
  monte_carlo:
    enabled: true
    interactive_paths: 1000  # 400 yields only ~20 tail samples for CVaR-95; 1000 is the recommended minimum
    candidate_steps_per_side: 4
    prob_sigma_min: 0.01
    prob_sigma_hrs: 0.06
    prob_sigma_drift: 0.25
    slippage_multiplier_min: 0.50
    slippage_multiplier_mode: 1.00
    slippage_multiplier_max: 1.50
    fee_jitter_pct: 0.10
```

## Observability

Log per decision:

- market id
- sizing mode
- stake A/B in USDC and percent
- HRS
- `p_mkt / p_gemini / p_model`
- EV ROI / EV score
- base Hybrid / MC risk / final Hybrid
- MC probability of profit
- MC tail metrics (`p5`, `cvar95`)
- worst-case net (reference)
- execute allowed
- MC status

Metrics:

- `hedge_base_hybrid_score`
- `hedge_final_hybrid_score`
- `hedge_mc_risk_score`
- `hedge_ev_roi`
- `hedge_mc_prob_profit`
- `hedge_execute_blocked_by_score_total`
- `hedge_execute_allowed_total`
- `hedge_sizing_mode_selected_total{mode=...}`

## Test plan

## Unit tests

- probability normalization and guardrails
- drift cap changes with HRS
- EV sigmoid monotonicity (`k=20`)
- base Hybrid formula correctness (70/30)
- final Hybrid formula correctness with MC weight
- aggressive tilt bounds and orientation toward the low-probability leg
- safestest closed-form target weight when solution is feasible
- safestest best-effort fallback when exact breakeven is infeasible
- total capital remains constant across all sizing modes
- label mapping boundaries: `0.48` and `0.68`
- execute_allowed threshold at `0.48`
- MC fallback behavior when simulations are unavailable

## Integration tests

- balanced mode produces identical capital split to legacy equal-volume mode
- aggressive mode shifts more capital to the low-market-probability leg
- safestest mode shifts more capital to the high-market-probability leg
- safestest best-effort output reduces `abs(net_if_high_prob_wins)` vs balanced mode
- case A: negative worst-case but final score >= threshold => execute enabled
- case B: positive worst-case but final score < threshold => execute disabled
- recalc before execute changes final score below threshold => blocked
- malformed Gemini probability payload => fail closed
- Monte Carlo unavailable => fallback to base Hybrid with `mc_status = fallback`

## UI tests

- Step 2 renders sizing mode
- Step 2 renders leg USDC sizing and percent sizing
- Step 2 renders MC score/distribution lines
- Execute button is driven by final Hybrid threshold
- Worst-case is shown as reference-only text
- Quick Hedge popup shows sizing percent for both legs

## Migration and rollout

Phase rollout:

1. Add new fields and engines behind feature flag `hedge_hybrid_v2`.
2. Render both old and new values in debug mode for validation.
3. Enable sizing mode selector and Monte Carlo diagnostics in Step 2.
4. Switch UI recommendation and execute rule to final Hybrid.
5. Remove old worst-case hard gate from execution path.

## Risks and mitigations

- Risk: probability instability from Gemini.
  - Mitigation: market-anchored cap, strict schema validation, fallback to baseline.
- Risk: Monte Carlo adds latency to an operator-facing UI.
  - Mitigation: interactive path cap, deterministic fallback, optional debug-only deep simulation.
- Risk: `aggressive` sizing drifts too close to a directional trade.
  - Mitigation: hard tilt cap and explicit UI display of leg percent allocation.
- Risk: `safestest` cannot hit exact breakeven under fixed capital.
  - Mitigation: best-effort solver plus operator-facing `sizing_note`.
- Risk: operator confusion during migration.
  - Mitigation: clear UI labels for mode, base score, MC score, final score, and worst-case `(reference only)`.

## Decision log

1. Keep 2-leg hedge; do not pivot to directional mode.
2. Replace Step 2 profitability hard gate with Hybrid decision score.
3. Keep deterministic score composition at EV 70% + HRS 30%.
4. Keep sigmoid EV score with `k=20`.
5. Add Monte Carlo as a risk overlay, score input, and sizing selector.
6. Keep total capital fixed and redistribute it across the 2 legs.
7. Use `market_prob` to determine high-probability vs low-probability leg for sizing.
8. Add `balanced`, `aggressive`, and `safestest` sizing modes.
9. Make `aggressive` favor the low-probability leg within capped tilt bounds.
10. Make `safestest` favor the high-probability leg and target breakeven-or-near-breakeven if it wins.
11. Show both USDC and percent sizing for both legs on the GUI and Quick Hedge popup.
12. Compute `final_hybrid_score` by blending deterministic Hybrid with `mc_risk_score`.
13. Enable execution when `final_hybrid_score >= 0.48`.
14. Keep `worst_case_net` visible for risk awareness, but not as execute blocker.
