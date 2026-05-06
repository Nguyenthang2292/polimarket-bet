# Design: Directional EV Hard Gate

## Understanding Summary

- **What:** An Expected Value gate in `DecisionEngine.decide()` that blocks trade execution when the EV of the intended buy side is below threshold.
- **Why:** Per `section-1-ev.md`, takers who market-buy lose on average. The gate enforces "only trade sufficient positive EV" before scoring and risk evaluation.
- **Who:** Runs on every market candidate that passes enrichment, before scoring and risk evaluation.
- **Key constraint:** `confidence_score` is a signal-quality metric, not a probability. It must not be used as `your_probability` for EV.
- **Important update:** EV is directional. The gate supports buying either YES or NO tokens.
- **Non-goals:** Re-ranking priority queue, ML probability calibration, separate EV dashboard.

---

## Confirmed Assumptions

| Assumption | Source |
|---|---|
| `signal.predicted_yes_probability` is a calibrated 0-1 probability (avg of Grok + Gemini) | `dual_signal_extractor.py:222` |
| `candidate.implied_prob_yes` is the market-implied YES probability | `runtime.py:576` |
| The implied NO price is `1 - candidate.implied_prob_yes` | Polymarket binary market convention |
| The model's NO probability is `1 - signal.predicted_yes_probability` | Binary complement |
| Both fields are present at the `DecisionEngine.decide()` call site | `runtime.py:741-744` |
| Default EV threshold is `0.0` | Configurable via env |

---

## Decision Log

| Decision | Alternatives Considered | Rationale |
|---|---|---|
| Gate lives inside `DecisionEngine.decide()` | Pre-gate in `runtime.py`; standalone `EvGate` class | All "should we trade?" logic is already in `DecisionEngine`. Consistent with existing `score_gate` and `risk_gate` pattern. |
| EV formula uses `predicted_yes_probability` | `confidence_score`, blend of both | `predicted_yes_probability` is the only field with event probability semantics. |
| Gate is directional | YES-only EV gate | YES-only blocks valid bearish opportunities where buying NO has positive EV. |
| Intended side is resolved before scoring from model-vs-market edge | Wait for `ScoringEngine.compute()` | Side logic is the same sign as score edge and is cheap to compute before scoring. |
| Gate position: after enrichment check, before `_scorer.compute()` | After scoring; after risk gate | EV is cheap and fail-fast. |
| Configurable via env var (`EV_GATE_ENABLED`, `EV_MIN_THRESHOLD`) | Hard-coded; YAML control config | Matches existing env helper pattern. |

---

## Final Design

### Directional EV Formula

Generic contract EV:

```text
EV = your_probability * profit_per_contract - (1 - your_probability) * cost_per_contract
   = your_probability * (1 - token_price) - (1 - your_probability) * token_price
```

YES contract:

```text
side = YES
token_price = candidate.implied_prob_yes
your_probability = signal.predicted_yes_probability
EV_YES = predicted_yes_probability - implied_prob_yes
```

NO contract:

```text
side = NO
token_price = 1 - candidate.implied_prob_yes
your_probability = 1 - signal.predicted_yes_probability
EV_NO = implied_prob_yes - predicted_yes_probability
```

Side selection:

```text
if predicted_yes_probability >= implied_prob_yes:
    evaluate buying YES
else:
    evaluate buying NO
```

So the gate evaluates the contract the bot would naturally prefer from the model-vs-market edge. With the default threshold `0.0`, both positive YES edges and positive NO edges are allowed to proceed to the score gate.

### Example Sport Market

Market: "Lakers beat Warriors?"

Case A - buy YES:

```text
market YES price = 0.62
model YES probability = 0.70
YES EV = 0.70 - 0.62 = 0.08
```

The YES token has positive EV, so the EV gate passes.

Case B - buy NO:

```text
market YES price = 0.62
market NO price = 0.38
model YES probability = 0.55
model NO probability = 0.45
NO EV = 0.45 * (1 - 0.38) - 0.55 * 0.38
      = 0.279 - 0.209
      = 0.07
```

The YES edge is negative, but the NO token has positive EV. The EV gate passes and the score gate can choose side `NO`.

### Gate Location in `DecisionEngine.decide()`

Updated gate order:

```text
1. enrichment_status check
2. EV gate
3. score_gate
4. risk_gate
5. sizing + execution
```

The EV gate is inserted after `predicted_yes_probability` is resolved and before `self._scorer.compute()`.

### Implementation Sketch

```python
ev_enabled = _str_flag("EV_GATE_ENABLED", True)
ev_threshold = _float_env("EV_MIN_THRESHOLD", 0.0)

if ev_enabled:
    model_yes = signal.predicted_yes_probability
    market_yes = candidate.implied_prob_yes

    if model_yes >= market_yes:
        side = "YES"
        token_price = market_yes
        your_probability = model_yes
    else:
        side = "NO"
        token_price = 1.0 - market_yes
        your_probability = 1.0 - model_yes

    ev = (your_probability * (1.0 - token_price)) - ((1.0 - your_probability) * token_price)
    roi = (ev / token_price * 100.0) if token_price > 0 else 0.0

    if ev < ev_threshold:
        reasons.append(
            f"EV below threshold={ev:.4f} side={side} ROI={roi:.1f}% "
            f"(model_yes={model_yes:.3f}, market_yes={market_yes:.3f}, "
            f"token_price={token_price:.3f}, threshold={ev_threshold:.4f})"
        )
        decision = self._skip(candidate.market_id, profile, reasons)
        self._publish_paper_signal_event(
            candidate=candidate,
            signal=signal,
            profile=profile,
            sizing_mode=sizing_mode,
            decision=decision,
            reasons=reasons,
            score=score,
            summary="; ".join(reasons),
        )
        return decision
```

> **Note on Telegram:** The `_publish_paper_signal_event()` call publishes a `LIVE_SIGNAL_EVENT` onto the event bus. `TelegramBridge` is subscribed to this event in `headless.py:969` and will forward the SKIP reason automatically — no additional notification code is required.

### Config Reference

| Env Var | Type | Default | Description |
|---|---|---|---|
| `EV_GATE_ENABLED` | bool | `true` | Set to `false` to disable gate entirely. |
| `EV_MIN_THRESHOLD` | float | `0.0` | Minimum EV required for the intended buy side. Raise to require a larger edge, e.g. `0.02`. |

### Error Handling

| Case | Behaviour |
|---|---|
| `predicted_yes_probability` is `None` | EV gate skips and logs a warning. Scoring keeps the legacy fallback to `confidence_score or 0.5`. |
| `implied_prob_yes` is `0.0` | YES token price is zero and ROI is guarded. NO token price is one. |
| `implied_prob_yes` is `1.0` | YES token price is one. NO token price is zero and ROI is guarded. |
| Gate raises an unexpected exception | Log warning and fail open so downstream score/risk gates still run. |

### Testing Strategy

1. **YES positive EV passes:** `model_yes=0.20`, `market_yes=0.12` -> evaluate YES, EV `0.08`, reaches score gate.
2. **NO positive EV passes:** `model_yes=0.10`, `market_yes=0.20` -> evaluate NO, EV `0.10`, reaches score gate and can enter side `NO`.
3. **EV threshold blocks NO:** `EV_MIN_THRESHOLD=0.05`, `model_yes=0.08`, `market_yes=0.12` -> NO EV `0.04`, returns `SKIP`, reason includes `side=NO`.
4. **EV threshold blocks YES:** `EV_MIN_THRESHOLD=0.10`, `model_yes=0.20`, `market_yes=0.12` -> YES EV `0.08`, returns `SKIP`, reason includes `side=YES`.
5. **Gate disabled:** `EV_GATE_ENABLED=false` allows otherwise-low EV markets to reach score gate.

---

## Implementation Checklist

> `_str_flag` and `_float_env` are already present in `decision_engine.py:18-25` — no move required.

- [ ] Insert EV check in `DecisionEngine.decide()` after `predicted_yes_probability` resolution (line ~69), before `self._scorer.compute()`
- [ ] Compute directional EV for both YES and NO token buys
- [ ] Include side, model YES probability, market YES probability, token price, ROI, and threshold in skip reason
- [ ] Call `self._skip()` then `self._publish_paper_signal_event()` on gate failure (matches existing SKIP pattern)
- [ ] Add tests in `tests/pipeline/test_decision_engine_ev.py`
- [ ] Set `EV_GATE_ENABLED=true` and `EV_MIN_THRESHOLD=0.0` in `.env.example`
