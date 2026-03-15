# Martingale System — Design Document

> **Status:** Design complete, pending implementation
> **Date:** 2026-03-15
> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

---

## Understanding Summary

- **What:** An optional global position-sizing layer that activates on a realized loss and adjusts subsequent stakes according to one of 7 configurable martingale strategies
- **Why:** Improve capital recovery after losing streaks while keeping risk bounded via safety caps
- **Who:** The DecisionEngine (consumes) and the Execution Result Consumer (updates state)
- **Key constraints:** Only realized PnL counts toward recovery; two independent safety caps (max steps + max exposure %); one active session at a time globally
- **Non-goals (V1):** Per-sport / per-market scope, UI dashboard, ML-based auto-select

---

## Assumptions

| # | Assumption |
|---|-----------|
| 1 | A session starts when the first closed position with `realized_pnl < 0` is detected and no session is currently `ACTIVE` |
| 2 | While a session is active, every new trade uses the stake computed by the active strategy |
| 3 | When `max_steps` is reached, stake is frozen at that step's value (trading does not stop) |
| 4 | `base_stake` = output of existing `PositionSizer.compute_percent()` or `compute_kelly()` — martingale is a multiplier on top |
| 5 | Only one session is active at any time (global scope) |
| 6 | Labouchere `sequence` and Oscar's Grind `session_profit` live in `strategy_state: dict` — no separate table |
| 7 | `MartingaleEngine` is injected into `DecisionEngine` as an optional dependency (`None` = disabled, backward-compatible) |

---

## Strategies

### 1. Classic Martingale

Double stake on every loss. Recover all losses in one win.

```
stake(step)  = base × 2^step
step on loss = step + 1
step on win  = 0
strategy_state = {}
```

**Risk:** Exponential growth — 10 losses = 1024× base.

---

### 2. Anti-Martingale (Reverse Martingale)

Double on wins (ride streaks), reset on loss. Protects capital when losing.

```
stake(step)  = base × 2^step
step on win  = step + 1
step on loss = 0
strategy_state = {"win_streak": <int>}
```

---

### 3. D'Alembert

Linear increase on loss, linear decrease on win. Slower and safer than Classic.

```
stake(step)  = base × (1 + step)
step on loss = step + 1
step on win  = max(0, step − 1)
strategy_state = {}
```

---

### 4. Fibonacci

Stake follows Fibonacci sequence. Slower escalation than Classic.

```
fib = [1, 1, 2, 3, 5, 8, 13, 21, 34, 55, ...]
stake(step)  = base × fib[step]
step on loss = step + 1
step on win  = max(0, step − 2)   # retreat 2 steps on win
strategy_state = {}
```

---

### 5. Labouchere (Cancellation System)

Stake = sum of first + last element of a sequence. Win → remove both ends. Loss → append stake to tail.

```
initial sequence = [base, base, base]   # or user-configured
stake            = sequence[0] + sequence[-1]
on win           = remove sequence[0] and sequence[-1]
                   if len(sequence) == 0 → session complete
on loss          = sequence.append(stake)
strategy_state   = {"sequence": [<float>, ...]}
```

**Step counter:** used only for cap enforcement — `len(sequence) − len(initial_sequence)`.

---

### 6. Paroli

Ride a winning streak up to 3 wins, then reset. Base stake on any loss.

```
stake(step)  = base × 2^step         # step ∈ {0, 1, 2, 3}
on win:
  if step < 3  → step + 1
  if step == 3 → 0                   # target reached, reset
on loss      → 0
strategy_state = {"win_streak": <int>}
```

---

### 7. Oscar's Grind

Only increase stake after a win. Target: recover exactly 1 unit of profit per session. Stake is clamped so it never overshoots the target.

```
on loss: keep current stake, step unchanged
on win:  step + 1 (increase by 1 unit next trade)
         BUT clamp: stake_next = min(base × (1 + step), deficit + 1 unit)

strategy_state = {
  "session_profit": <float>,    # running realized PnL in this session
  "target_profit":  <float>,    # = base (1 unit target)
}
```

---

### 8. AUTO (Meta-strategy)

Selects one of the 7 concrete strategies at session start based on market conditions. See [Auto-Select Logic](#auto-select-logic).

```
strategy          = "AUTO"
resolved_strategy = <one of the 7 above>    # persisted after selection
strategy_state    = <state of resolved strategy>
```

---

## Safety Caps

Applied after every stake computation. Both layers are enforced independently — the smaller result wins:

```python
# Layer 1: max steps
if step >= max_steps:
    stake = previous_stake   # freeze, do not increase
    cap_hit = True
    cap_reason = "max_steps"

# Layer 2: max exposure
max_allowed = bankroll * (max_exposure_pct / 100)
if stake > max_allowed:
    stake = max_allowed
    cap_hit = True
    cap_reason = "max_exposure"
```

Default values per risk profile:

| Profile | max_steps | max_exposure_pct |
|---------|-----------|-----------------|
| `light` | 3 | 5.0 % |
| `balanced` | 5 | 10.0 % |
| `aggressive` | 8 | 20.0 % |

All values are overridable per session.

---

## Auto-Select Logic

### Input: `AutoSelectContext`

```python
@dataclass
class AutoSelectContext:
    confidence_score: float   # from EnrichedSignalEvent
    liquidity:        float   # from MarketCandidateEvent
    spread:           float   # from MarketCandidateEvent
    current_step:     int     # from active session (0 if no session)
    drawdown_pct:     float   # abs(accumulated_pnl) / bankroll
    win_streak:       int     # from strategy_state
```

### Decision Tree

```python
def select_strategy(ctx: AutoSelectContext, thresholds: AutoSelectThresholds) -> MartingaleStrategyEnum:
    # Riding a winning streak → press it safely
    if ctx.win_streak >= thresholds.min_win_streak:
        return PAROLI

    # High confidence + deep liquidity → aggressive recovery
    if ctx.confidence_score >= thresholds.high_confidence and ctx.liquidity >= thresholds.min_liquidity:
        return CLASSIC

    # Deep in the hole after many steps → slow down escalation
    if ctx.current_step >= thresholds.deep_step and ctx.drawdown_pct >= thresholds.deep_drawdown:
        return FIBONACCI

    # Wide spread = poor market conditions → linear, conservative
    if ctx.spread >= thresholds.wide_spread:
        return DALEMBERT

    # Moderate confidence → target-driven conservative grind
    if ctx.confidence_score >= 0.65:
        return OSCARS_GRIND

    # Default
    return DALEMBERT
```

### Configurable Thresholds: `AutoSelectThresholds`

```python
@dataclass
class AutoSelectThresholds:
    high_confidence: float = 0.80
    min_liquidity:   float = 100_000.0
    wide_spread:     float = 0.05
    deep_drawdown:   float = 0.07
    min_win_streak:  int   = 3
    deep_step:       int   = 4
```

Stored in `risk_profile_configs` (new fields) or overridden per session.

---

## Database Schema

### Table: `martingale_sessions`

**Key pattern:**
```
pk = "MARTINGALE_SESSION#GLOBAL"
sk = "{started_at ISO}#{session_id}"
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `session_id` | String (UUID) | Yes | Primary identifier |
| `strategy` | Enum | Yes | Configured strategy (may be `AUTO`) |
| `resolved_strategy` | Enum | No | Actual strategy when `strategy=AUTO` |
| `status` | Enum | Yes | `ACTIVE` \| `COMPLETED` \| `ABANDONED` |
| `step` | Integer | Yes | Current step (0 = base) |
| `base_stake` | Float | Yes | Base stake at session start |
| `current_stake` | Float | Yes | Stake for next trade |
| `accumulated_pnl` | Float | Yes | Running sum of realized PnL in session |
| `max_steps` | Integer | Yes | Safety cap — max step count |
| `max_exposure_pct` | Float | Yes | Safety cap — max % of bankroll |
| `profile` | String | Yes | Risk profile at session start |
| `strategy_state` | Map (JSON) | Yes | Strategy-specific auxiliary state |
| `trigger_position_id` | String | Yes | Loss position that triggered session |
| `started_at` | DateTime | Yes | UTC start timestamp |
| `completed_at` | DateTime | No | UTC reset timestamp |

**`strategy_state` by strategy:**
```
CLASSIC / DALEMBERT / FIBONACCI  →  {}
ANTI / PAROLI                    →  {"win_streak": <int>}
LABOUCHERE                       →  {"sequence": [<float>, ...]}
OSCARS_GRIND                     →  {"session_profit": <float>, "target_profit": <float>}
AUTO                             →  {<resolved strategy's state>}
```

---

### Table: `martingale_events`

Immutable audit log. One row per state transition.

**Key pattern:**
```
pk = "MARTINGALE_EVENT#{session_id}"
sk = "{created_at ISO}#{event_id}"
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_id` | String (UUID) | Yes | Primary identifier |
| `session_id` | String | Yes | FK → martingale_sessions |
| `event_type` | Enum | Yes | `SESSION_STARTED` \| `STEP_ADVANCED` \| `STEP_HELD` \| `SESSION_RESET` \| `CAP_HIT` \| `SESSION_ABANDONED` |
| `position_id` | String | Yes | Closed position that triggered event |
| `realized_pnl` | Float | Yes | PnL of triggering position |
| `accumulated_pnl` | Float | Yes | Running session PnL after event |
| `step_before` | Integer | Yes | Step before transition |
| `step_after` | Integer | Yes | Step after transition |
| `stake_before` | Float | Yes | Stake before transition |
| `stake_after` | Float | Yes | Stake after transition |
| `cap_hit` | Boolean | Yes | True if safety cap applied |
| `cap_reason` | String | No | `max_steps` \| `max_exposure` |
| `created_at` | DateTime | Yes | UTC timestamp |

---

## Integration Points

### Point 1 — `DecisionEngine` (stake computation)

```
PositionSizer.compute_percent/kelly()  →  base_stake
        ↓
MartingaleEngine.apply(session, base_stake, bankroll)  →  adjusted_stake
        ↓
TradeDecisionEvent.stake_usdc = adjusted_stake
```

`MartingaleEngine` is injected as optional (`None` = disabled):

```python
class DecisionEngine:
    def __init__(
        self,
        bankroll: float,
        open_positions: int,
        daily_loss_pct: float,
        martingale_engine: MartingaleEngine | None = None,
    ): ...
```

### Point 2 — Execution Result Consumer (session state machine)

```
Position closed (realized_pnl known)
        ↓
MartingaleSessionManager.on_position_closed(position, bankroll)
        ↓
    pnl < 0 and no ACTIVE session?
        → create session, write SESSION_STARTED event
    ACTIVE session exists?
        → update accumulated_pnl
        → accumulated_pnl >= 0?
              Yes → mark COMPLETED, write SESSION_RESET event
              No  → compute next step/stake, write STEP_ADVANCED or STEP_HELD + CAP_HIT
```

---

## Component Map

```
src/
└── martingale/
    ├── __init__.py
    ├── strategies/
    │   ├── base.py           # MartingaleStrategy ABC, StepResult, AutoSelectContext
    │   ├── classic.py
    │   ├── anti.py
    │   ├── dalembert.py
    │   ├── fibonacci.py
    │   ├── labouchere.py
    │   ├── paroli.py
    │   └── oscars_grind.py
    ├── auto_selector.py      # AutoSelectThresholds + select_strategy()
    ├── engine.py             # MartingaleEngine.apply() — strategy dispatch + safety caps
    ├── session_manager.py    # MartingaleSessionManager.on_position_closed()
    └── repository.py         # DynamoDB CRUD for martingale_sessions + martingale_events

tests/
└── martingale/
    ├── strategies/
    │   ├── test_classic.py
    │   ├── test_anti.py
    │   ├── test_dalembert.py
    │   ├── test_fibonacci.py
    │   ├── test_labouchere.py
    │   ├── test_paroli.py
    │   └── test_oscars_grind.py
    ├── test_auto_selector.py
    ├── test_engine.py          # safety cap enforcement
    └── test_session_manager.py # state machine transitions
```

---

## Implementation Plan

### Task 1 — Strategy base + 7 implementations

**Files:**
- `src/martingale/strategies/base.py`
- `src/martingale/strategies/classic.py`
- `src/martingale/strategies/anti.py`
- `src/martingale/strategies/dalembert.py`
- `src/martingale/strategies/fibonacci.py`
- `src/martingale/strategies/labouchere.py`
- `src/martingale/strategies/paroli.py`
- `src/martingale/strategies/oscars_grind.py`
- `tests/martingale/strategies/test_classic.py` (+ one per strategy)

**Acceptance criteria:**
- Each strategy returns correct `StepResult` for win/loss scenarios
- Safety caps applied correctly (max_steps freeze, max_exposure clamp)
- All edge cases covered: step=0, sequence empty (Labouchere), target hit (Oscar's)

---

### Task 2 — Auto-selector

**Files:**
- `src/martingale/auto_selector.py`
- `tests/martingale/test_auto_selector.py`

**Acceptance criteria:**
- Each branch of the decision tree is tested
- `AutoSelectThresholds` defaults produce deterministic output
- `resolved_strategy` is set correctly on session

---

### Task 3 — MartingaleEngine (dispatch + caps)

**Files:**
- `src/martingale/engine.py`
- `tests/martingale/test_engine.py`

**Acceptance criteria:**
- `apply()` delegates to correct strategy
- `AUTO` → auto_selector → resolves concrete strategy
- `cap_hit=True` when either cap triggered
- `capped` result takes lower of the two caps

---

### Task 4 — DB models + repository

**Files:**
- Update `src/db/models.py` — add `MartingaleSession`, `MartingaleEvent` Pydantic models + 2 table definitions
- `src/martingale/repository.py`
- `tests/martingale/test_repository.py` (moto mock_aws)

**Acceptance criteria:**
- `get_active_session()` returns `None` when no ACTIVE session exists
- `save_session()` upserts correctly
- `append_event()` writes immutable event row
- `TABLE_DEFINITIONS` includes both new tables

---

### Task 5 — Session state machine

**Files:**
- `src/martingale/session_manager.py`
- `tests/martingale/test_session_manager.py`

**Acceptance criteria:**
- First loss → creates ACTIVE session + `SESSION_STARTED` event
- Subsequent loss → advances step + `STEP_ADVANCED` event
- Cap hit → `STEP_HELD` + `CAP_HIT` event
- `accumulated_pnl >= 0` → COMPLETED + `SESSION_RESET` event
- No session when pnl > 0 on first trade → nothing created

---

### Task 6 — DecisionEngine integration

**Files:**
- Update `src/pipeline/decision_engine.py`
- Update `tests/pipeline/test_decision_engine.py`

**Acceptance criteria:**
- `martingale_engine=None` → existing tests pass unchanged
- `martingale_engine` injected → `adjusted_stake` used in `TradeDecisionEvent`
- Stake in decision reflects current session step

---

### Task 7 — Update config + risk profile seed data

**Files:**
- Update `src/config.py` — add `martingale_strategy`, `martingale_max_steps`, `martingale_max_exposure_pct`
- Update `src/db/seed.py` — add martingale defaults per profile

**Acceptance criteria:**
- `Settings` loads martingale config from env
- Seed data includes `max_steps` and `max_exposure_pct` per profile

---

## Decision Log

| # | Decision | Alternatives considered | Reason |
|---|---------|------------------------|--------|
| 1 | Global sequence | Per-sport, per-market | Simplest V1; extend scope later without breaking changes |
| 2 | All 7 strategies upfront | Incremental rollout | Shared interface defined once; avoids future refactors |
| 3 | max_steps + max_exposure_pct combined | Single cap only | Two independent layers; either can save the account |
| 4 | Per-profile default, per-session override | Global config | Flexible without over-engineering |
| 5 | Only realized PnL for recovery | Realized + unrealized | Prevents premature reset from open positions that may still lose |
| 6 | `strategy_state: dict` | Sparse columns, separate table | Zero schema changes for new strategies; no need to query internals |
| 7 | Decision tree with configurable thresholds for AUTO | ML model, rule engine | YAGNI; easy to test, tune, and explain |
| 8 | `MartingaleEngine` injected as optional | Always enabled | Backward-compatible with all 16 existing tasks and tests |
| 9 | Two tables: `martingale_sessions` + `martingale_events` | Single table or embed in positions | Different lifecycles (mutable vs immutable); clean audit trail |
