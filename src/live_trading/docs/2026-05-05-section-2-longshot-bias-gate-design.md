# Design: Longshot Bias EV Premium Gate

## Understanding Summary

- **What:** A `longshot_bias_gate` in `DecisionEngine.decide()` that raises the minimum EV required when the intended buy side is a cheap token.
- **Why:** The section-1 EV gate checks model-vs-market edge. The longshot trap is a structural price-zone bias: cheap contracts are systematically overpriced, so a tiny positive model edge is not enough.
- **Who:** Runs on every enriched candidate after the EV gate and before `score_gate`.
- **Key constraint:** The gate operates on the `token_price` of the intended buy side. A NO token at 8c is a longshot in the same way a YES token at 8c is a longshot.
- **Sports context:** Sports prediction markets are especially exposed to longshot bias because fan interest tends to overprice underdogs and lottery-like outcomes.
- **Non-goals:** No prefilter re-ranking, no ML calibration, no score formula rewrite, and no Telegram-specific wiring.

---

## Corrected Design Notes

This version fixes three issues in the first draft:

1. Directional EV already simplifies to absolute edge for the chosen side. If `model_yes >= market_yes`, YES EV is `model_yes - market_yes`; otherwise NO EV is `market_yes - model_yes`.
2. A negative near-certainty threshold is not useful with directional side selection because the chosen side's EV is non-negative by construction.
3. `_publish_paper_signal_event()` emits `PAPER_SIGNAL_EVENT`, not `LIVE_SIGNAL_EVENT`. Any Telegram forwarding must be verified in the runtime bridge and is not assumed by this design.

---

## Confirmed Assumptions

| Assumption | Source |
|---|---|
| Cheap contracts are structurally overpriced: 5c wins 4.18%, not 5% | `section-2-long-short-trap.md` |
| Contracts above 80c/90c are structurally better than cheap longshots | `section-2-long-short-trap.md` |
| `signal.predicted_yes_probability` is the calibrated model YES probability | section-1 EV design |
| `candidate.implied_prob_yes` is the market YES price/probability | section-1 EV design |
| `_resolve_ev_contract()` and `_calculate_ev()` already exist in `decision_engine.py` | `src/pipeline/decision_engine.py` |
| `score_gate` still applies after this gate | `DecisionEngine.decide()` |

---

## Decision Log

| Decision | Alternatives Considered | Rationale |
|---|---|---|
| Separate longshot gate after EV gate | Bake into `EV_MIN_THRESHOLD`; modify score gate | Separate gate gives a clear skip reason and can be toggled independently. |
| Reuse directional EV helpers | Duplicate side/EV formulas in the longshot block | Reuse prevents YES/NO drift between section-1 and section-2 logic. |
| Longshot zone requires an EV premium | Hard block cheap tokens; use same 0.05 as score gate | A premium preserves exceptional model conviction while filtering marginal longshot edges. |
| Default `LONGSHOT_MIN_EV=0.07` | `0.05`; `0.10` | `0.05` mostly duplicates the existing score edge gate. `0.07` adds a real premium without making cheap-token trades impossible. |
| Near-certainty zone defaults to pass-through | Negative threshold; structural bonus | Negative thresholds are dead code with directional EV. A structural bonus would conflict with the EV gate order unless EV gate is also redesigned. |
| Gate is independent of `EV_GATE_ENABLED` | Read variables from the EV gate block | Re-resolving side/EV lets this gate still protect cheap tokens when EV gate is disabled for experiments. |

---

## Final Design

### Directional Contract Resolution

Use the same helper semantics as section-1:

```text
if predicted_yes_probability >= implied_prob_yes:
    side = YES
    your_probability = predicted_yes_probability
    token_price = implied_prob_yes
    ev = predicted_yes_probability - implied_prob_yes
else:
    side = NO
    your_probability = 1 - predicted_yes_probability
    token_price = 1 - implied_prob_yes
    ev = implied_prob_yes - predicted_yes_probability
```

Implementation should call `_resolve_ev_contract()` and `_calculate_ev()` instead of duplicating this logic.

### Price Zones

```text
token_price < LONGSHOT_PRICE_CEILING             -> longshot zone       default: < 0.10
token_price > NEAR_CERTAINTY_PRICE_FLOOR         -> near-certainty zone default: > 0.90
otherwise                                        -> middle zone
```

### Required EV By Zone

| Zone | Default required EV | Behaviour |
|---|---:|---|
| longshot | `LONGSHOT_MIN_EV=0.07` | Block unless the model edge is strong enough to overcome longshot bias. |
| middle | `0.0` | Pass-through; score gate handles normal edge quality. |
| near-certainty | `NEAR_CERTAINTY_MIN_EV=0.0` | Pass-through by default. Optional positive threshold can be configured, but no negative-EV rescue is allowed. |

This makes the gate a **cheap-token protection** layer. It does not try to promote near-certainties above the existing score gate.

### Gate Logic

```text
if not LONGSHOT_GATE_ENABLED:
    pass-through

if predicted_yes_probability is None:
    log warning and pass-through

side, your_probability, token_price = _resolve_ev_contract(
    predicted_yes_probability,
    candidate.implied_prob_yes,
)
ev = _calculate_ev(your_probability, token_price)

if token_price < LONGSHOT_PRICE_CEILING:
    required_ev = LONGSHOT_MIN_EV
    zone = "longshot"
elif token_price > NEAR_CERTAINTY_PRICE_FLOOR:
    required_ev = NEAR_CERTAINTY_MIN_EV
    zone = "near_certainty"
else:
    pass-through

if ev < required_ev:
    SKIP with reason:
    longshot_bias_gate: zone=... side=... token_price=... ev=... required_ev=...
```

### Gate Order

```text
1. enrichment_status check
2. EV gate
3. longshot_bias_gate
4. score_gate
5. risk_gate
6. sizing + execution
```

EV gate remains the broad "do we have positive EV?" check. Longshot gate then asks a narrower question: "if this is a cheap token, is the edge large enough to justify entering anyway?"

---

## Examples

### Longshot YES Blocked

Market: "Lakers win by 30+?"

```text
market_yes = 0.08
model_yes = 0.12
side = YES
token_price = 0.08
ev = 0.04
required_ev = 0.07
```

Result: SKIP. The model edge is positive, but too small for a longshot token.

### Longshot NO Blocked

Market: "Warriors beat Lakers?"

```text
market_yes = 0.92
model_yes = 0.88
side = NO
token_price = 0.08
ev = 0.04
required_ev = 0.07
```

Result: SKIP. Buying the 8c NO token is still a longshot, even though the direction is bearish on YES.

### Longshot NO Passes

```text
market_yes = 0.92
model_yes = 0.84
side = NO
token_price = 0.08
ev = 0.08
required_ev = 0.07
```

Result: pass-through to score gate.

### Near-Certainty Pass-Through

```text
market_yes = 0.92
model_yes = 0.94
side = YES
token_price = 0.92
ev = 0.02
required_ev = 0.0
```

Result: pass-through. The longshot gate does not block near-certainties by default. The later score gate may still reject if the edge is below `edge_score_gate`.

---

## Implementation Sketch

```python
if _str_flag("LONGSHOT_GATE_ENABLED", True):
    try:
        model_yes = signal.predicted_yes_probability
        if model_yes is None:
            logger.warning(
                "longshot_gate_skipped_missing_predicted_yes_probability",
                market_id=candidate.market_id,
            )
        else:
            side, your_probability, token_price = _resolve_ev_contract(
                model_yes,
                candidate.implied_prob_yes,
            )
            ev = _calculate_ev(your_probability, token_price)

            zone = None
            required_ev = 0.0
            if token_price < _float_env("LONGSHOT_PRICE_CEILING", 0.10):
                zone = "longshot"
                required_ev = _float_env("LONGSHOT_MIN_EV", 0.07)
            elif token_price > _float_env("NEAR_CERTAINTY_PRICE_FLOOR", 0.90):
                zone = "near_certainty"
                required_ev = _float_env("NEAR_CERTAINTY_MIN_EV", 0.0)

            if zone is not None and ev < required_ev:
                reason = (
                    f"longshot_bias_gate: zone={zone} side={side} "
                    f"token_price={token_price:.3f} ev={ev:.4f} "
                    f"required_ev={required_ev:.4f} "
                    f"(model_yes={model_yes:.3f}, market_yes={candidate.implied_prob_yes:.3f})"
                )
                reasons.append(reason)
                decision = self._skip(candidate.market_id, profile, reasons)
                self._publish_paper_signal_event(
                    candidate=candidate,
                    signal=signal,
                    profile=profile,
                    sizing_mode=sizing_mode,
                    decision=decision,
                    reasons=reasons,
                    score=score,
                    summary=reason,
                )
                self._publish_paper_log_line(
                    level="warning",
                    message=f"paper decision skipped for {candidate.market_id}: {reason}",
                    market_id=candidate.market_id,
                )
                return decision
    except Exception as exc:
        logger.warning(
            "longshot_gate_failed_open",
            market_id=candidate.market_id,
            error=str(exc),
        )
```

---

## Eventing And Telegram

On SKIP, `DecisionEngine` should follow the same pattern as the EV gate:

- create `TradeDecisionEvent(action="SKIP")`
- call `_publish_paper_signal_event()`
- call `_publish_paper_log_line()`
- return immediately

Current `DecisionEngine._publish_paper_signal_event()` publishes `PAPER_SIGNAL_EVENT`. Telegram forwarding is outside this design and must be verified in the runtime bridge if live operator notification is required.

---

## Config Reference

| Env Var | Type | Default | Description |
|---|---|---:|---|
| `LONGSHOT_GATE_ENABLED` | bool | `true` | Disable the gate entirely when `false`. |
| `LONGSHOT_PRICE_CEILING` | float | `0.10` | Intended token price below this is a longshot. |
| `LONGSHOT_MIN_EV` | float | `0.07` | Minimum EV required for cheap-token entries. |
| `NEAR_CERTAINTY_PRICE_FLOOR` | float | `0.90` | Intended token price above this is near-certainty. |
| `NEAR_CERTAINTY_MIN_EV` | float | `0.0` | Optional minimum EV for near-certainty entries. Keep non-negative. |

---

## Error Handling

| Case | Behaviour |
|---|---|
| `LONGSHOT_GATE_ENABLED=false` | Full pass-through. |
| `predicted_yes_probability is None` | Log warning and pass-through. Scoring keeps its existing fallback. |
| Middle-zone token price | Pass-through silently. |
| Gate raises unexpected exception | Log warning and fail open. Downstream score/risk gates still run. |
| `implied_prob_yes=0.0` or `1.0` | EV math remains valid; ROI is not needed for this gate. |

---

## Testing Strategy

Tests in `tests/pipeline/test_decision_engine_longshot.py`:

1. **Longshot YES blocked:** `model_yes=0.12`, `market_yes=0.08`, EV `0.04` -> SKIP, reason includes `zone=longshot side=YES`.
2. **Longshot YES passes:** `model_yes=0.16`, `market_yes=0.08`, EV `0.08` -> reaches score gate.
3. **Longshot NO blocked:** `model_yes=0.88`, `market_yes=0.92`, NO token price `0.08`, EV `0.04` -> SKIP, reason includes `zone=longshot side=NO`.
4. **Longshot NO passes:** `model_yes=0.84`, `market_yes=0.92`, EV `0.08` -> reaches score gate.
5. **Near-certainty YES default pass-through:** `model_yes=0.94`, `market_yes=0.92`, token price `0.92`, EV `0.02` -> reaches score gate.
6. **Near-certainty NO default pass-through:** `model_yes=0.06`, `market_yes=0.08`, NO token price `0.92`, EV `0.02` -> reaches score gate.
7. **Near-certainty optional threshold blocks:** `NEAR_CERTAINTY_MIN_EV=0.03`, `model_yes=0.94`, `market_yes=0.92`, EV `0.02` -> SKIP.
8. **Middle range pass-through:** `model_yes=0.52`, `market_yes=0.45`, token price `0.45` -> reaches score gate.
9. **Gate disabled ignores premium:** `LONGSHOT_GATE_ENABLED=false`, `LONGSHOT_MIN_EV=0.50`, cheap token EV `0.04` -> reaches score gate.
10. **Missing probability:** `predicted_yes_probability=None` -> warning logged, gate skips, downstream continues.

Use scorer monkeypatching where needed to assert that the longshot gate allowed execution to reach `ScoringEngine.compute()`, instead of relying on final ENTER/SKIP outcomes from later gates.

---

## Implementation Checklist

- [ ] Insert `longshot_bias_gate` after the EV gate and before `self._scorer.compute()`.
- [ ] Reuse `_resolve_ev_contract()` and `_calculate_ev()`.
- [ ] Block longshot zone when `token_price < LONGSHOT_PRICE_CEILING` and `ev < LONGSHOT_MIN_EV`.
- [ ] Support optional near-certainty threshold with non-negative `NEAR_CERTAINTY_MIN_EV`.
- [ ] Include `zone`, `side`, `token_price`, `ev`, `required_ev`, `model_yes`, and `market_yes` in skip reason.
- [ ] Publish SKIP via `_publish_paper_signal_event()` and `_publish_paper_log_line()`.
- [ ] Wrap gate in `try/except` and fail open.
- [ ] Add focused tests in `tests/pipeline/test_decision_engine_longshot.py`.
- [ ] Add env examples for `LONGSHOT_GATE_ENABLED`, `LONGSHOT_PRICE_CEILING`, `LONGSHOT_MIN_EV`, `NEAR_CERTAINTY_PRICE_FLOOR`, and `NEAR_CERTAINTY_MIN_EV`.
