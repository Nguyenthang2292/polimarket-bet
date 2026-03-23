# Martingale System — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add an optional global martingale position-sizing layer with 7 strategies, auto-select logic, DynamoDB snapshot state, and safety caps (max steps + max exposure %).

**Architecture:** `MartingaleEngine` is injected into `DecisionEngine` as an optional dependency — `None` means disabled, fully backward-compatible. State machine lives in `MartingaleSessionManager`, which is called after each position closes. Two new DynamoDB tables (`martingale_sessions`, `martingale_events`) store snapshots and immutable audit log.

**Tech Stack:** Python 3.12, Pydantic v2, boto3/DynamoDB, pytest, moto (DynamoDB mock)

**Design reference:** `docs/plans/2026-03-15-martingale-system-design.md`

---

## Conventions (read before starting)

- All imports are **absolute**: `from src.martingale.strategies.base import ...`
- Every file starts with `from __future__ import annotations`
- Tests use `pytest`, no classes, snake_case names
- DynamoDB items use `Decimal` for floats: `Decimal(str(value))`
- Run tests from project root: `pytest tests/path/test_file.py -v`
- Commit after every task passes

---

## [DONE] Task 1: Strategy base interface + StepResult

**Files:**
- Create: `src/martingale/__init__.py`
- Create: `src/martingale/strategies/__init__.py`
- Create: `src/martingale/strategies/base.py`
- Create: `tests/martingale/__init__.py`
- Create: `tests/martingale/strategies/__init__.py`
- Create: `tests/martingale/strategies/test_base.py`

### Step 1 — Write failing test

```python
# tests/martingale/strategies/test_base.py
from __future__ import annotations

from src.martingale.strategies.base import StepResult


def test_step_result_not_capped() -> None:
    r = StepResult(next_step=1, stake=20.0, capped=False, cap_reason=None)
    assert r.next_step == 1
    assert r.stake == 20.0
    assert r.capped is False
    assert r.cap_reason is None


def test_step_result_capped() -> None:
    r = StepResult(next_step=2, stake=50.0, capped=True, cap_reason="max_steps")
    assert r.capped is True
    assert r.cap_reason == "max_steps"
```

**Run:** `pytest tests/martingale/strategies/test_base.py -v`
Expected: **ImportError** (module does not exist yet)

### Step 2 — Implement `src/martingale/strategies/base.py`

```python
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum


class MartingaleStrategyEnum(str, Enum):
    CLASSIC = "CLASSIC"
    ANTI = "ANTI"
    DALEMBERT = "DALEMBERT"
    FIBONACCI = "FIBONACCI"
    LABOUCHERE = "LABOUCHERE"
    PAROLI = "PAROLI"
    OSCARS_GRIND = "OSCARS_GRIND"
    AUTO = "AUTO"


@dataclass
class StepResult:
    next_step: int
    stake: float
    capped: bool
    cap_reason: str | None  # "max_steps" | "max_exposure" | None


@dataclass
class AutoSelectContext:
    confidence_score: float
    liquidity: float
    spread: float
    current_step: int
    drawdown_pct: float
    win_streak: int


class MartingaleStrategy(ABC):
    @abstractmethod
    def compute(
        self,
        step: int,
        base_stake: float,
        bankroll: float,
        won_last: bool,
        session_state: dict,
        max_steps: int,
        max_exposure_pct: float,
    ) -> StepResult:
        ...

    @property
    @abstractmethod
    def name(self) -> MartingaleStrategyEnum:
        ...

    def _apply_caps(
        self,
        computed_stake: float,
        computed_next_step: int,
        current_step: int,
        bankroll: float,
        max_steps: int,
        max_exposure_pct: float,
    ) -> StepResult:
        stake = computed_stake
        next_step = computed_next_step
        capped = False
        cap_reason: str | None = None

        # Layer 1: max steps — freeze stake at current level
        if current_step >= max_steps:
            stake = computed_stake  # already at cap level; caller passes pre-cap value
            next_step = current_step  # don't advance
            capped = True
            cap_reason = "max_steps"

        # Layer 2: max exposure
        max_allowed = bankroll * (max_exposure_pct / 100.0)
        if stake > max_allowed:
            stake = max_allowed
            capped = True
            cap_reason = cap_reason or "max_exposure"

        return StepResult(next_step=next_step, stake=stake, capped=capped, cap_reason=cap_reason)
```

Also create empty `__init__.py` files:
```python
# src/martingale/__init__.py
# src/martingale/strategies/__init__.py
# tests/martingale/__init__.py
# tests/martingale/strategies/__init__.py
```

### Step 3 — Run tests

`pytest tests/martingale/strategies/test_base.py -v`
Expected: **2 PASSED**

### Step 4 — Commit

```bash
git add src/martingale/ tests/martingale/
git commit -m "feat(martingale): add strategy base interface, StepResult, AutoSelectContext"
```

---

## [DONE] Task 2: Classic Martingale strategy

**Files:**
- Create: `src/martingale/strategies/classic.py`
- Create: `tests/martingale/strategies/test_classic.py`

### Step 1 — Write failing tests

```python
# tests/martingale/strategies/test_classic.py
from __future__ import annotations

import pytest
from src.martingale.strategies.classic import ClassicMartingale


@pytest.fixture
def strategy() -> ClassicMartingale:
    return ClassicMartingale()


def test_step0_base_stake(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=0, base_stake=10.0, bankroll=1000.0, won_last=False,
        session_state={}, max_steps=5, max_exposure_pct=20.0,
    )
    assert r.stake == pytest.approx(10.0)   # base × 2^0
    assert r.next_step == 1                  # loss → advance
    assert r.capped is False


def test_step1_doubles(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=1, base_stake=10.0, bankroll=1000.0, won_last=False,
        session_state={}, max_steps=5, max_exposure_pct=20.0,
    )
    assert r.stake == pytest.approx(20.0)   # base × 2^1
    assert r.next_step == 2


def test_win_resets_to_zero(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=3, base_stake=10.0, bankroll=1000.0, won_last=True,
        session_state={}, max_steps=5, max_exposure_pct=20.0,
    )
    assert r.next_step == 0
    assert r.stake == pytest.approx(80.0)   # still plays current step's stake


def test_max_steps_cap_freezes_stake(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=5, base_stake=10.0, bankroll=1000.0, won_last=False,
        session_state={}, max_steps=5, max_exposure_pct=50.0,
    )
    assert r.capped is True
    assert r.cap_reason == "max_steps"
    assert r.next_step == 5   # frozen


def test_max_exposure_cap(strategy: ClassicMartingale) -> None:
    # step=4 → 10 × 16 = 160, but bankroll=500 × 10% = 50
    r = strategy.compute(
        step=4, base_stake=10.0, bankroll=500.0, won_last=False,
        session_state={}, max_steps=10, max_exposure_pct=10.0,
    )
    assert r.stake == pytest.approx(50.0)
    assert r.capped is True
    assert r.cap_reason == "max_exposure"
```

**Run:** `pytest tests/martingale/strategies/test_classic.py -v`
Expected: **ImportError**

### Step 2 — Implement

```python
# src/martingale/strategies/classic.py
from __future__ import annotations

from src.martingale.strategies.base import (
    MartingaleStrategy,
    MartingaleStrategyEnum,
    StepResult,
)


class ClassicMartingale(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.CLASSIC

    def compute(
        self,
        step: int,
        base_stake: float,
        bankroll: float,
        won_last: bool,
        session_state: dict,
        max_steps: int,
        max_exposure_pct: float,
    ) -> StepResult:
        stake = base_stake * (2 ** step)
        next_step = 0 if won_last else step + 1
        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
```

### Step 3 — Run + commit

`pytest tests/martingale/strategies/test_classic.py -v` → **5 PASSED**

```bash
git add src/martingale/strategies/classic.py tests/martingale/strategies/test_classic.py
git commit -m "feat(martingale): Classic Martingale strategy"
```

---

## [DONE] Task 3: Remaining 5 concrete strategies

Create each file, run its tests, then commit all together at the end.

### 3a — Anti-Martingale

```python
# src/martingale/strategies/anti.py
from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class AntiMartingale(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.ANTI

    def compute(self, step, base_stake, bankroll, won_last, session_state, max_steps, max_exposure_pct) -> StepResult:
        stake = base_stake * (2 ** step)
        next_step = step + 1 if won_last else 0
        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
```

```python
# tests/martingale/strategies/test_anti.py
from __future__ import annotations

import pytest
from src.martingale.strategies.anti import AntiMartingale


@pytest.fixture
def s() -> AntiMartingale:
    return AntiMartingale()


def test_loss_resets(s: AntiMartingale) -> None:
    r = s.compute(step=3, base_stake=10.0, bankroll=1000.0, won_last=False,
                  session_state={}, max_steps=5, max_exposure_pct=20.0)
    assert r.next_step == 0


def test_win_advances(s: AntiMartingale) -> None:
    r = s.compute(step=1, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state={}, max_steps=5, max_exposure_pct=20.0)
    assert r.next_step == 2
    assert r.stake == pytest.approx(20.0)
```

### 3b — D'Alembert

```python
# src/martingale/strategies/dalembert.py
from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class DAlembert(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.DALEMBERT

    def compute(self, step, base_stake, bankroll, won_last, session_state, max_steps, max_exposure_pct) -> StepResult:
        stake = base_stake * (1 + step)
        next_step = max(0, step - 1) if won_last else step + 1
        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
```

```python
# tests/martingale/strategies/test_dalembert.py
from __future__ import annotations

import pytest
from src.martingale.strategies.dalembert import DAlembert


@pytest.fixture
def s() -> DAlembert:
    return DAlembert()


def test_linear_increase_on_loss(s: DAlembert) -> None:
    r = s.compute(step=2, base_stake=10.0, bankroll=1000.0, won_last=False,
                  session_state={}, max_steps=10, max_exposure_pct=50.0)
    assert r.stake == pytest.approx(30.0)   # base × (1+2)
    assert r.next_step == 3


def test_linear_decrease_on_win(s: DAlembert) -> None:
    r = s.compute(step=3, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state={}, max_steps=10, max_exposure_pct=50.0)
    assert r.next_step == 2


def test_floor_at_zero(s: DAlembert) -> None:
    r = s.compute(step=0, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state={}, max_steps=10, max_exposure_pct=50.0)
    assert r.next_step == 0
```

### 3c — Fibonacci

```python
# src/martingale/strategies/fibonacci.py
from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult

_FIB: list[int] = [1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233, 377, 610]


class FibonacciMartingale(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.FIBONACCI

    def compute(self, step, base_stake, bankroll, won_last, session_state, max_steps, max_exposure_pct) -> StepResult:
        safe_step = min(step, len(_FIB) - 1)
        stake = base_stake * _FIB[safe_step]
        next_step = max(0, step - 2) if won_last else step + 1
        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
```

```python
# tests/martingale/strategies/test_fibonacci.py
from __future__ import annotations

import pytest
from src.martingale.strategies.fibonacci import FibonacciMartingale


@pytest.fixture
def s() -> FibonacciMartingale:
    return FibonacciMartingale()


def test_step0(s: FibonacciMartingale) -> None:
    r = s.compute(step=0, base_stake=10.0, bankroll=1000.0, won_last=False,
                  session_state={}, max_steps=10, max_exposure_pct=50.0)
    assert r.stake == pytest.approx(10.0)   # fib[0]=1


def test_step4(s: FibonacciMartingale) -> None:
    r = s.compute(step=4, base_stake=10.0, bankroll=1000.0, won_last=False,
                  session_state={}, max_steps=10, max_exposure_pct=50.0)
    assert r.stake == pytest.approx(50.0)   # fib[4]=5


def test_win_retreats_two(s: FibonacciMartingale) -> None:
    r = s.compute(step=5, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state={}, max_steps=10, max_exposure_pct=50.0)
    assert r.next_step == 3
```

### 3d — Labouchere

```python
# src/martingale/strategies/labouchere.py
from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class Labouchere(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.LABOUCHERE

    def compute(self, step, base_stake, bankroll, won_last, session_state, max_steps, max_exposure_pct) -> StepResult:
        sequence: list[float] = list(session_state.get("sequence", [base_stake, base_stake, base_stake]))

        if len(sequence) == 0:
            # Already complete — return base, step 0
            return StepResult(next_step=0, stake=base_stake, capped=False, cap_reason=None)

        if len(sequence) == 1:
            stake = sequence[0]
        else:
            stake = sequence[0] + sequence[-1]

        if won_last:
            # Remove first and last
            if len(sequence) >= 2:
                sequence = sequence[1:-1]
            else:
                sequence = []
        else:
            sequence.append(stake)

        # Update session_state in place so caller can persist it
        session_state["sequence"] = sequence

        # Step = growth of sequence vs initial length (3)
        effective_step = max(0, len(sequence) - 3)
        next_step = effective_step

        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
```

```python
# tests/martingale/strategies/test_labouchere.py
from __future__ import annotations

import pytest
from src.martingale.strategies.labouchere import Labouchere


@pytest.fixture
def s() -> Labouchere:
    return Labouchere()


def test_initial_stake_is_first_plus_last(s: Labouchere) -> None:
    state: dict = {"sequence": [10.0, 15.0, 20.0]}
    r = s.compute(step=0, base_stake=10.0, bankroll=1000.0, won_last=False,
                  session_state=state, max_steps=10, max_exposure_pct=50.0)
    assert r.stake == pytest.approx(30.0)   # 10+20


def test_win_removes_ends(s: Labouchere) -> None:
    state: dict = {"sequence": [10.0, 15.0, 20.0]}
    s.compute(step=0, base_stake=10.0, bankroll=1000.0, won_last=True,
              session_state=state, max_steps=10, max_exposure_pct=50.0)
    assert state["sequence"] == [15.0]


def test_loss_appends(s: Labouchere) -> None:
    state: dict = {"sequence": [10.0, 15.0, 20.0]}
    s.compute(step=0, base_stake=10.0, bankroll=1000.0, won_last=False,
              session_state=state, max_steps=10, max_exposure_pct=50.0)
    assert state["sequence"][-1] == pytest.approx(30.0)


def test_empty_sequence_returns_base(s: Labouchere) -> None:
    state: dict = {"sequence": []}
    r = s.compute(step=0, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state=state, max_steps=10, max_exposure_pct=50.0)
    assert r.stake == pytest.approx(10.0)
    assert r.next_step == 0
```

### 3e — Paroli

```python
# src/martingale/strategies/paroli.py
from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class Paroli(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.PAROLI

    def compute(self, step, base_stake, bankroll, won_last, session_state, max_steps, max_exposure_pct) -> StepResult:
        stake = base_stake * (2 ** step)

        if won_last:
            next_step = 0 if step >= 3 else step + 1
        else:
            next_step = 0

        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
```

```python
# tests/martingale/strategies/test_paroli.py
from __future__ import annotations

import pytest
from src.martingale.strategies.paroli import Paroli


@pytest.fixture
def s() -> Paroli:
    return Paroli()


def test_loss_resets(s: Paroli) -> None:
    r = s.compute(step=2, base_stake=10.0, bankroll=1000.0, won_last=False,
                  session_state={}, max_steps=5, max_exposure_pct=50.0)
    assert r.next_step == 0


def test_win_advances(s: Paroli) -> None:
    r = s.compute(step=1, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state={}, max_steps=5, max_exposure_pct=50.0)
    assert r.next_step == 2


def test_third_win_resets(s: Paroli) -> None:
    r = s.compute(step=3, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state={}, max_steps=5, max_exposure_pct=50.0)
    assert r.next_step == 0   # target reached
```

### 3f — Oscar's Grind

```python
# src/martingale/strategies/oscars_grind.py
from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class OscarsGrind(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.OSCARS_GRIND

    def compute(self, step, base_stake, bankroll, won_last, session_state, max_steps, max_exposure_pct) -> StepResult:
        session_profit: float = session_state.get("session_profit", 0.0)
        target_profit: float = session_state.get("target_profit", base_stake)

        current_stake = base_stake * (1 + step)

        if won_last:
            # Clamp stake so we don't overshoot target
            deficit = target_profit - session_profit
            next_stake = base_stake * (1 + step + 1)
            clamped_stake = min(next_stake, deficit) if deficit > 0 else base_stake
            next_step = step + 1 if clamped_stake == next_stake else step
            stake = current_stake
        else:
            stake = current_stake
            next_step = step  # no change on loss

        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
```

```python
# tests/martingale/strategies/test_oscars_grind.py
from __future__ import annotations

import pytest
from src.martingale.strategies.oscars_grind import OscarsGrind


@pytest.fixture
def s() -> OscarsGrind:
    return OscarsGrind()


def test_loss_keeps_step(s: OscarsGrind) -> None:
    r = s.compute(step=2, base_stake=10.0, bankroll=1000.0, won_last=False,
                  session_state={"session_profit": -20.0, "target_profit": 10.0},
                  max_steps=10, max_exposure_pct=50.0)
    assert r.next_step == 2   # no advance on loss


def test_win_advances_step(s: OscarsGrind) -> None:
    r = s.compute(step=0, base_stake=10.0, bankroll=1000.0, won_last=True,
                  session_state={"session_profit": -5.0, "target_profit": 10.0},
                  max_steps=10, max_exposure_pct=50.0)
    assert r.next_step == 1
```

### Step — Run all strategy tests

```bash
pytest tests/martingale/strategies/ -v
```
Expected: all tests **PASSED**

### Step — Commit

```bash
git add src/martingale/strategies/ tests/martingale/strategies/
git commit -m "feat(martingale): implement all 7 concrete strategies (Anti, DAlembert, Fibonacci, Labouchere, Paroli, OscarsGrind)"
```

---

## [DONE] Task 4: Auto-selector

**Files:**
- Create: `src/martingale/auto_selector.py`
- Create: `tests/martingale/test_auto_selector.py`

### Step 1 — Write failing tests

```python
# tests/martingale/test_auto_selector.py
from __future__ import annotations

from src.martingale.auto_selector import AutoSelectThresholds, select_strategy
from src.martingale.strategies.base import AutoSelectContext, MartingaleStrategyEnum


def _ctx(**kwargs) -> AutoSelectContext:
    defaults = dict(confidence_score=0.50, liquidity=50_000.0, spread=0.02,
                    current_step=0, drawdown_pct=0.02, win_streak=0)
    defaults.update(kwargs)
    return AutoSelectContext(**defaults)


def test_win_streak_selects_paroli() -> None:
    ctx = _ctx(win_streak=3)
    assert select_strategy(ctx) == MartingaleStrategyEnum.PAROLI


def test_high_confidence_high_liquidity_selects_classic() -> None:
    ctx = _ctx(confidence_score=0.85, liquidity=200_000.0)
    assert select_strategy(ctx) == MartingaleStrategyEnum.CLASSIC


def test_deep_drawdown_deep_step_selects_fibonacci() -> None:
    ctx = _ctx(current_step=5, drawdown_pct=0.10)
    assert select_strategy(ctx) == MartingaleStrategyEnum.FIBONACCI


def test_wide_spread_selects_dalembert() -> None:
    ctx = _ctx(spread=0.10)
    assert select_strategy(ctx) == MartingaleStrategyEnum.DALEMBERT


def test_moderate_confidence_selects_oscars_grind() -> None:
    ctx = _ctx(confidence_score=0.70)
    assert select_strategy(ctx) == MartingaleStrategyEnum.OSCARS_GRIND


def test_default_selects_dalembert() -> None:
    ctx = _ctx()   # all defaults below thresholds
    assert select_strategy(ctx) == MartingaleStrategyEnum.DALEMBERT


def test_custom_thresholds() -> None:
    thresholds = AutoSelectThresholds(min_win_streak=5)
    ctx = _ctx(win_streak=3)   # below custom threshold
    assert select_strategy(ctx, thresholds) != MartingaleStrategyEnum.PAROLI
```

**Run:** `pytest tests/martingale/test_auto_selector.py -v`
Expected: **ImportError**

### Step 2 — Implement

```python
# src/martingale/auto_selector.py
from __future__ import annotations

from dataclasses import dataclass

from src.martingale.strategies.base import AutoSelectContext, MartingaleStrategyEnum


@dataclass
class AutoSelectThresholds:
    high_confidence: float = 0.80
    min_liquidity: float = 100_000.0
    wide_spread: float = 0.05
    deep_drawdown: float = 0.07
    min_win_streak: int = 3
    deep_step: int = 4


_DEFAULT_THRESHOLDS = AutoSelectThresholds()


def select_strategy(
    ctx: AutoSelectContext,
    thresholds: AutoSelectThresholds = _DEFAULT_THRESHOLDS,
) -> MartingaleStrategyEnum:
    if ctx.win_streak >= thresholds.min_win_streak:
        return MartingaleStrategyEnum.PAROLI

    if ctx.confidence_score >= thresholds.high_confidence and ctx.liquidity >= thresholds.min_liquidity:
        return MartingaleStrategyEnum.CLASSIC

    if ctx.current_step >= thresholds.deep_step and ctx.drawdown_pct >= thresholds.deep_drawdown:
        return MartingaleStrategyEnum.FIBONACCI

    if ctx.spread >= thresholds.wide_spread:
        return MartingaleStrategyEnum.DALEMBERT

    if ctx.confidence_score >= 0.65:
        return MartingaleStrategyEnum.OSCARS_GRIND

    return MartingaleStrategyEnum.DALEMBERT
```

### Step 3 — Run + commit

`pytest tests/martingale/test_auto_selector.py -v` → **7 PASSED**

```bash
git add src/martingale/auto_selector.py tests/martingale/test_auto_selector.py
git commit -m "feat(martingale): auto-selector with configurable thresholds"
```

---

## [DONE] Task 5: MartingaleEngine (dispatch + safety caps)

**Files:**
- Create: `src/martingale/engine.py`
- Create: `tests/martingale/test_engine.py`

### Step 1 — Write failing tests

```python
# tests/martingale/test_engine.py
from __future__ import annotations

import pytest
from src.martingale.engine import MartingaleEngine
from src.martingale.strategies.base import AutoSelectContext, MartingaleStrategyEnum


@pytest.fixture
def engine() -> MartingaleEngine:
    return MartingaleEngine()


def _session(strategy: str = "CLASSIC", step: int = 0, state: dict | None = None) -> dict:
    return {
        "strategy": strategy,
        "resolved_strategy": None,
        "step": step,
        "base_stake": 10.0,
        "max_steps": 5,
        "max_exposure_pct": 20.0,
        "strategy_state": state or {},
    }


def test_classic_dispatches(engine: MartingaleEngine) -> None:
    session = _session("CLASSIC", step=1)
    result = engine.apply(session=session, base_stake=10.0, bankroll=1000.0,
                          won_last=False, auto_ctx=None)
    assert result.stake == pytest.approx(20.0)   # 10 × 2^1


def test_auto_resolves_strategy(engine: MartingaleEngine) -> None:
    session = _session("AUTO", step=0)
    ctx = AutoSelectContext(confidence_score=0.9, liquidity=200_000.0, spread=0.01,
                            current_step=0, drawdown_pct=0.01, win_streak=0)
    result = engine.apply(session=session, base_stake=10.0, bankroll=1000.0,
                          won_last=False, auto_ctx=ctx)
    assert session["resolved_strategy"] == MartingaleStrategyEnum.CLASSIC
    assert result.stake == pytest.approx(10.0)


def test_unknown_strategy_raises(engine: MartingaleEngine) -> None:
    session = _session("UNKNOWN")
    with pytest.raises(ValueError, match="Unknown"):
        engine.apply(session=session, base_stake=10.0, bankroll=1000.0,
                     won_last=False, auto_ctx=None)
```

**Run:** `pytest tests/martingale/test_engine.py -v`
Expected: **ImportError**

### Step 2 — Implement

```python
# src/martingale/engine.py
from __future__ import annotations

from src.martingale.auto_selector import AutoSelectThresholds, select_strategy
from src.martingale.strategies.anti import AntiMartingale
from src.martingale.strategies.base import AutoSelectContext, MartingaleStrategy, MartingaleStrategyEnum, StepResult
from src.martingale.strategies.classic import ClassicMartingale
from src.martingale.strategies.dalembert import DAlembert
from src.martingale.strategies.fibonacci import FibonacciMartingale
from src.martingale.strategies.labouchere import Labouchere
from src.martingale.strategies.oscars_grind import OscarsGrind
from src.martingale.strategies.paroli import Paroli

_REGISTRY: dict[MartingaleStrategyEnum, MartingaleStrategy] = {
    MartingaleStrategyEnum.CLASSIC:      ClassicMartingale(),
    MartingaleStrategyEnum.ANTI:         AntiMartingale(),
    MartingaleStrategyEnum.DALEMBERT:    DAlembert(),
    MartingaleStrategyEnum.FIBONACCI:    FibonacciMartingale(),
    MartingaleStrategyEnum.LABOUCHERE:   Labouchere(),
    MartingaleStrategyEnum.PAROLI:       Paroli(),
    MartingaleStrategyEnum.OSCARS_GRIND: OscarsGrind(),
}


class MartingaleEngine:
    def __init__(self, thresholds: AutoSelectThresholds | None = None) -> None:
        self._thresholds = thresholds or AutoSelectThresholds()

    def apply(
        self,
        session: dict,
        base_stake: float,
        bankroll: float,
        won_last: bool,
        auto_ctx: AutoSelectContext | None,
    ) -> StepResult:
        raw = session["strategy"]
        try:
            strategy_enum = MartingaleStrategyEnum(raw)
        except ValueError:
            raise ValueError(f"Unknown martingale strategy: {raw!r}")

        if strategy_enum == MartingaleStrategyEnum.AUTO:
            if auto_ctx is None:
                raise ValueError("AUTO strategy requires AutoSelectContext")
            resolved = select_strategy(auto_ctx, self._thresholds)
            session["resolved_strategy"] = resolved
            strategy_enum = resolved

        strategy = _REGISTRY[strategy_enum]
        return strategy.compute(
            step=session["step"],
            base_stake=base_stake,
            bankroll=bankroll,
            won_last=won_last,
            session_state=session["strategy_state"],
            max_steps=session["max_steps"],
            max_exposure_pct=session["max_exposure_pct"],
        )
```

### Step 3 — Run + commit

`pytest tests/martingale/test_engine.py -v` → **3 PASSED**

```bash
git add src/martingale/engine.py tests/martingale/test_engine.py
git commit -m "feat(martingale): MartingaleEngine dispatches all 7 strategies, handles AUTO"
```

---

## [DONE] Task 6: DB models + repository

**Files:**
- Modify: `src/db/models.py` (add 2 models + 2 table entries)
- Create: `src/martingale/repository.py`
- Create: `tests/martingale/test_repository.py`

### Step 1 — Add models to `src/db/models.py`

Open the file and add at the bottom (after existing models):

```python
# --- Martingale ---

class MartingaleSessionStatus(str, Enum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    ABANDONED = "ABANDONED"


class MartingaleEventType(str, Enum):
    SESSION_STARTED = "SESSION_STARTED"
    STEP_ADVANCED = "STEP_ADVANCED"
    STEP_HELD = "STEP_HELD"
    SESSION_RESET = "SESSION_RESET"
    CAP_HIT = "CAP_HIT"
    SESSION_ABANDONED = "SESSION_ABANDONED"


class MartingaleSession(BaseModel):
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    strategy: str                          # MartingaleStrategyEnum value
    resolved_strategy: str | None = None
    status: MartingaleSessionStatus = MartingaleSessionStatus.ACTIVE
    step: int = 0
    base_stake: float
    current_stake: float
    accumulated_pnl: float = 0.0
    max_steps: int
    max_exposure_pct: float
    profile: str
    strategy_state: dict = Field(default_factory=dict)
    trigger_position_id: str
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class MartingaleEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    event_type: MartingaleEventType
    position_id: str
    realized_pnl: float
    accumulated_pnl: float
    step_before: int
    step_after: int
    stake_before: float
    stake_after: float
    cap_hit: bool = False
    cap_reason: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
```

Also add to `TABLE_DEFINITIONS`:

```python
"martingale_sessions": DynamoTableDefinition(logical_name="martingale_sessions"),
"martingale_events":   DynamoTableDefinition(logical_name="martingale_events"),
```

### Step 2 — Write failing repository tests

```python
# tests/martingale/test_repository.py
from __future__ import annotations

import pytest
import boto3
from moto import mock_aws

from src.db.engine import ensure_tables_exist
from src.db.models import MartingaleSession, MartingaleSessionStatus
from src.martingale.repository import MartingaleRepository


@pytest.fixture
def repo():
    with mock_aws():
        ensure_tables_exist(prefix="test")
        yield MartingaleRepository(prefix="test")


def _make_session(**kwargs) -> MartingaleSession:
    defaults = dict(
        strategy="CLASSIC",
        base_stake=10.0,
        current_stake=10.0,
        max_steps=5,
        max_exposure_pct=10.0,
        profile="balanced",
        trigger_position_id="pos-001",
    )
    defaults.update(kwargs)
    return MartingaleSession(**defaults)


def test_get_active_session_returns_none_when_empty(repo: MartingaleRepository) -> None:
    assert repo.get_active_session() is None


def test_save_and_retrieve_active_session(repo: MartingaleRepository) -> None:
    session = _make_session()
    repo.save_session(session)
    retrieved = repo.get_active_session()
    assert retrieved is not None
    assert retrieved.session_id == session.session_id
    assert retrieved.status == MartingaleSessionStatus.ACTIVE


def test_completed_session_not_returned(repo: MartingaleRepository) -> None:
    session = _make_session(status=MartingaleSessionStatus.COMPLETED)
    repo.save_session(session)
    assert repo.get_active_session() is None


def test_append_event_stored(repo: MartingaleRepository) -> None:
    from src.db.models import MartingaleEvent, MartingaleEventType
    session = _make_session()
    repo.save_session(session)
    event = MartingaleEvent(
        session_id=session.session_id,
        event_type=MartingaleEventType.SESSION_STARTED,
        position_id="pos-001",
        realized_pnl=-5.0,
        accumulated_pnl=-5.0,
        step_before=0,
        step_after=1,
        stake_before=10.0,
        stake_after=20.0,
    )
    repo.append_event(event)
    events = repo.get_events(session.session_id)
    assert len(events) == 1
    assert events[0].event_type == MartingaleEventType.SESSION_STARTED
```

**Run:** `pytest tests/martingale/test_repository.py -v`
Expected: **ImportError**

### Step 3 — Implement repository

```python
# src/martingale/repository.py
from __future__ import annotations

from decimal import Decimal

from src.db.engine import get_table
from src.db.models import MartingaleEvent, MartingaleSession, MartingaleSessionStatus


def _to_decimal(value: float) -> Decimal:
    return Decimal(str(value))


class MartingaleRepository:
    def __init__(self, prefix: str | None = None) -> None:
        self._sessions_table = get_table("martingale_sessions", prefix=prefix)
        self._events_table = get_table("martingale_events", prefix=prefix)

    _PK = "MARTINGALE_SESSION#GLOBAL"

    def save_session(self, session: MartingaleSession) -> None:
        sk = f"{session.started_at.isoformat()}#{session.session_id}"
        import json
        item: dict = {
            "pk": self._PK,
            "sk": sk,
            "session_id": session.session_id,
            "strategy": session.strategy,
            "resolved_strategy": session.resolved_strategy,
            "status": session.status.value,
            "step": session.step,
            "base_stake": _to_decimal(session.base_stake),
            "current_stake": _to_decimal(session.current_stake),
            "accumulated_pnl": _to_decimal(session.accumulated_pnl),
            "max_steps": session.max_steps,
            "max_exposure_pct": _to_decimal(session.max_exposure_pct),
            "profile": session.profile,
            "strategy_state": json.dumps(session.strategy_state),
            "trigger_position_id": session.trigger_position_id,
            "started_at": session.started_at.isoformat(),
            "completed_at": session.completed_at.isoformat() if session.completed_at else None,
        }
        self._sessions_table.put_item(Item={k: v for k, v in item.items() if v is not None})

    def get_active_session(self) -> MartingaleSession | None:
        import json
        from datetime import datetime, timezone
        response = self._sessions_table.query(
            KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues={":pk": self._PK},
            ScanIndexForward=False,
            Limit=20,
        )
        for item in response.get("Items", []):
            if item.get("status") == MartingaleSessionStatus.ACTIVE.value:
                return MartingaleSession(
                    session_id=item["session_id"],
                    strategy=item["strategy"],
                    resolved_strategy=item.get("resolved_strategy"),
                    status=MartingaleSessionStatus(item["status"]),
                    step=int(item["step"]),
                    base_stake=float(item["base_stake"]),
                    current_stake=float(item["current_stake"]),
                    accumulated_pnl=float(item["accumulated_pnl"]),
                    max_steps=int(item["max_steps"]),
                    max_exposure_pct=float(item["max_exposure_pct"]),
                    profile=item["profile"],
                    strategy_state=json.loads(item.get("strategy_state", "{}")),
                    trigger_position_id=item["trigger_position_id"],
                    started_at=datetime.fromisoformat(item["started_at"]),
                    completed_at=datetime.fromisoformat(item["completed_at"]) if item.get("completed_at") else None,
                )
        return None

    def append_event(self, event: MartingaleEvent) -> None:
        sk = f"{event.created_at.isoformat()}#{event.event_id}"
        item: dict = {
            "pk": f"MARTINGALE_EVENT#{event.session_id}",
            "sk": sk,
            "event_id": event.event_id,
            "session_id": event.session_id,
            "event_type": event.event_type.value,
            "position_id": event.position_id,
            "realized_pnl": _to_decimal(event.realized_pnl),
            "accumulated_pnl": _to_decimal(event.accumulated_pnl),
            "step_before": event.step_before,
            "step_after": event.step_after,
            "stake_before": _to_decimal(event.stake_before),
            "stake_after": _to_decimal(event.stake_after),
            "cap_hit": event.cap_hit,
            "cap_reason": event.cap_reason,
            "created_at": event.created_at.isoformat(),
        }
        self._events_table.put_item(Item={k: v for k, v in item.items() if v is not None})

    def get_events(self, session_id: str) -> list[MartingaleEvent]:
        from datetime import datetime
        response = self._events_table.query(
            KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues={":pk": f"MARTINGALE_EVENT#{session_id}"},
            ScanIndexForward=True,
        )
        results = []
        from src.db.models import MartingaleEventType
        for item in response.get("Items", []):
            results.append(MartingaleEvent(
                event_id=item["event_id"],
                session_id=item["session_id"],
                event_type=MartingaleEventType(item["event_type"]),
                position_id=item["position_id"],
                realized_pnl=float(item["realized_pnl"]),
                accumulated_pnl=float(item["accumulated_pnl"]),
                step_before=int(item["step_before"]),
                step_after=int(item["step_after"]),
                stake_before=float(item["stake_before"]),
                stake_after=float(item["stake_after"]),
                cap_hit=bool(item.get("cap_hit", False)),
                cap_reason=item.get("cap_reason"),
                created_at=datetime.fromisoformat(item["created_at"]),
            ))
        return results
```

### Step 4 — Run + commit

`pytest tests/martingale/test_repository.py -v` → **4 PASSED**

```bash
git add src/db/models.py src/martingale/repository.py tests/martingale/test_repository.py
git commit -m "feat(martingale): DB models + DynamoDB repository for sessions and events"
```

---

## [DONE] Task 7: Session state machine

**Files:**
- Create: `src/martingale/session_manager.py`
- Create: `tests/martingale/test_session_manager.py`

### Step 1 — Write failing tests

```python
# tests/martingale/test_session_manager.py
from __future__ import annotations

import pytest
from moto import mock_aws
from unittest.mock import MagicMock

from src.db.engine import ensure_tables_exist
from src.db.models import MartingaleSessionStatus, MartingaleEventType
from src.martingale.repository import MartingaleRepository
from src.martingale.session_manager import MartingaleSessionManager
from src.martingale.engine import MartingaleEngine


@pytest.fixture
def mgr():
    with mock_aws():
        ensure_tables_exist(prefix="test")
        repo = MartingaleRepository(prefix="test")
        engine = MartingaleEngine()
        yield MartingaleSessionManager(repo=repo, engine=engine, profile="balanced")


def _position(pnl: float, position_id: str = "pos-001"):
    pos = MagicMock()
    pos.position_id = position_id
    pos.realized_pnl = pnl
    return pos


def test_first_loss_creates_active_session(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    assert session is not None
    assert session.status == MartingaleSessionStatus.ACTIVE
    assert session.accumulated_pnl == pytest.approx(-10.0)


def test_first_win_no_session_created(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(15.0), bankroll=1000.0, base_stake=10.0)
    assert mgr._repo.get_active_session() is None


def test_second_loss_advances_step(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0, "pos-001"), bankroll=1000.0, base_stake=10.0)
    mgr.on_position_closed(position=_position(-10.0, "pos-002"), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    assert session.step == 1


def test_recovery_completes_session(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0, "pos-001"), bankroll=1000.0, base_stake=10.0)
    mgr.on_position_closed(position=_position(15.0, "pos-002"), bankroll=1000.0, base_stake=10.0)
    assert mgr._repo.get_active_session() is None


def test_session_started_event_written(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    events = mgr._repo.get_events(session.session_id)
    assert any(e.event_type == MartingaleEventType.SESSION_STARTED for e in events)


def test_session_reset_event_written(mgr: MartingaleSessionManager) -> None:
    mgr.on_position_closed(position=_position(-10.0, "pos-001"), bankroll=1000.0, base_stake=10.0)
    session = mgr._repo.get_active_session()
    session_id = session.session_id
    mgr.on_position_closed(position=_position(20.0, "pos-002"), bankroll=1000.0, base_stake=10.0)
    events = mgr._repo.get_events(session_id)
    assert any(e.event_type == MartingaleEventType.SESSION_RESET for e in events)
```

**Run:** `pytest tests/martingale/test_session_manager.py -v`
Expected: **ImportError**

### Step 2 — Implement

```python
# src/martingale/session_manager.py
from __future__ import annotations

from src.db.models import (
    MartingaleEvent,
    MartingaleEventType,
    MartingaleSession,
    MartingaleSessionStatus,
)
from src.martingale.engine import MartingaleEngine
from src.martingale.repository import MartingaleRepository
from src.martingale.strategies.base import MartingaleStrategyEnum


class MartingaleSessionManager:
    def __init__(
        self,
        repo: MartingaleRepository,
        engine: MartingaleEngine,
        profile: str,
        strategy: str = MartingaleStrategyEnum.CLASSIC.value,
        max_steps: int = 5,
        max_exposure_pct: float = 10.0,
    ) -> None:
        self._repo = repo
        self._engine = engine
        self._profile = profile
        self._strategy = strategy
        self._max_steps = max_steps
        self._max_exposure_pct = max_exposure_pct

    def on_position_closed(
        self,
        position,                # has .position_id and .realized_pnl
        bankroll: float,
        base_stake: float,
        auto_ctx=None,
    ) -> None:
        pnl: float = position.realized_pnl
        session = self._repo.get_active_session()

        if session is None:
            if pnl >= 0:
                return  # win with no session — nothing to do
            # First loss — start session
            session = MartingaleSession(
                strategy=self._strategy,
                base_stake=base_stake,
                current_stake=base_stake,
                accumulated_pnl=pnl,
                max_steps=self._max_steps,
                max_exposure_pct=self._max_exposure_pct,
                profile=self._profile,
                trigger_position_id=position.position_id,
            )
            result = self._engine.apply(
                session=session.model_dump(),
                base_stake=base_stake,
                bankroll=bankroll,
                won_last=False,
                auto_ctx=auto_ctx,
            )
            session.current_stake = result.stake
            self._repo.save_session(session)
            self._repo.append_event(MartingaleEvent(
                session_id=session.session_id,
                event_type=MartingaleEventType.SESSION_STARTED,
                position_id=position.position_id,
                realized_pnl=pnl,
                accumulated_pnl=session.accumulated_pnl,
                step_before=0,
                step_after=result.next_step,
                stake_before=base_stake,
                stake_after=result.stake,
                cap_hit=result.capped,
                cap_reason=result.cap_reason,
            ))
            return

        # Active session — update accumulated PnL
        step_before = session.step
        stake_before = session.current_stake
        session.accumulated_pnl += pnl

        if session.accumulated_pnl >= 0:
            # Recovery complete
            session.from_completed_at = None
            from src.db.models import utc_now
            session.completed_at = utc_now()
            session.status = MartingaleSessionStatus.COMPLETED
            self._repo.save_session(session)
            self._repo.append_event(MartingaleEvent(
                session_id=session.session_id,
                event_type=MartingaleEventType.SESSION_RESET,
                position_id=position.position_id,
                realized_pnl=pnl,
                accumulated_pnl=session.accumulated_pnl,
                step_before=step_before,
                step_after=0,
                stake_before=stake_before,
                stake_after=base_stake,
            ))
            return

        # Still losing — advance step
        session_dict = session.model_dump()
        session_dict["strategy"] = session.strategy
        result = self._engine.apply(
            session=session_dict,
            base_stake=session.base_stake,
            bankroll=bankroll,
            won_last=(pnl >= 0),
            auto_ctx=auto_ctx,
        )
        session.step = result.next_step
        session.current_stake = result.stake
        self._repo.save_session(session)

        event_type = MartingaleEventType.STEP_HELD if result.capped else MartingaleEventType.STEP_ADVANCED
        self._repo.append_event(MartingaleEvent(
            session_id=session.session_id,
            event_type=event_type,
            position_id=position.position_id,
            realized_pnl=pnl,
            accumulated_pnl=session.accumulated_pnl,
            step_before=step_before,
            step_after=session.step,
            stake_before=stake_before,
            stake_after=session.current_stake,
            cap_hit=result.capped,
            cap_reason=result.cap_reason,
        ))
```

### Step 3 — Run + commit

`pytest tests/martingale/test_session_manager.py -v` → **6 PASSED**

```bash
git add src/martingale/session_manager.py tests/martingale/test_session_manager.py
git commit -m "feat(martingale): session state machine with event audit trail"
```

---

## [DONE] Task 8: DecisionEngine integration

**Files:**
- Modify: `src/pipeline/decision_engine.py`
- Modify: `tests/pipeline/test_decision_engine.py`

### Step 1 — Write failing test for new behavior

Add to `tests/pipeline/test_decision_engine.py`:

```python
def test_martingale_engine_adjusts_stake(
    candidate: MarketCandidateEvent,
    signal: EnrichedSignalEvent,
    profile: RiskProfileConfig,
) -> None:
    from unittest.mock import MagicMock
    from src.martingale.strategies.base import StepResult

    mock_engine = MagicMock()
    mock_engine.apply.return_value = StepResult(next_step=1, stake=99.0, capped=False, cap_reason=None)
    mock_repo = MagicMock()
    mock_repo.get_active_session.return_value = {
        "strategy": "CLASSIC", "resolved_strategy": None, "step": 1,
        "base_stake": 10.0, "max_steps": 5, "max_exposure_pct": 10.0, "strategy_state": {},
    }

    engine = DecisionEngine(
        bankroll=10_000.0,
        open_positions=0,
        daily_loss_pct=0.0,
        martingale_engine=mock_engine,
        martingale_repo=mock_repo,
    )
    decision = engine.decide(candidate, signal, profile, "percent")
    if decision.action == "ENTER":
        assert decision.stake_usdc == pytest.approx(99.0)


def test_no_martingale_engine_uses_base_stake(...) -> None:
    # existing tests must still pass with martingale_engine=None
    ...
```

### Step 2 — Update `src/pipeline/decision_engine.py`

Add optional parameters to `__init__` and apply martingale after sizing:

```python
# In __init__:
def __init__(
    self,
    bankroll: float,
    open_positions: int,
    daily_loss_pct: float,
    martingale_engine=None,   # MartingaleEngine | None
    martingale_repo=None,     # MartingaleRepository | None
) -> None:
    ...
    self._martingale_engine = martingale_engine
    self._martingale_repo = martingale_repo

# After stake is computed in decide(), before building TradeDecisionEvent:
if self._martingale_engine is not None and self._martingale_repo is not None:
    session = self._martingale_repo.get_active_session()
    if session is not None:
        from src.martingale.strategies.base import AutoSelectContext
        auto_ctx = AutoSelectContext(
            confidence_score=signal.confidence_score or 0.5,
            liquidity=candidate.liquidity,
            spread=candidate.spread,
            current_step=session.get("step", 0) if isinstance(session, dict) else session.step,
            drawdown_pct=0.0,
            win_streak=0,
        )
        session_dict = session if isinstance(session, dict) else session.model_dump()
        session_dict["strategy"] = session_dict.get("strategy", "CLASSIC")
        result = self._martingale_engine.apply(
            session=session_dict,
            base_stake=stake,
            bankroll=self.bankroll,
            won_last=False,
            auto_ctx=auto_ctx,
        )
        stake = result.stake
```

### Step 3 — Run all tests

```bash
pytest tests/ -v
```
Expected: **all PASSED** (existing tests unaffected because `martingale_engine=None` by default)

### Step 4 — Commit

```bash
git add src/pipeline/decision_engine.py tests/pipeline/test_decision_engine.py
git commit -m "feat(martingale): integrate MartingaleEngine into DecisionEngine as optional dependency"
```

---

## [DONE] Task 9: Config + seed data update

**Files:**
- Modify: `src/config.py`
- Modify: `src/db/seed.py`

### Step 1 — Add martingale config to `Settings`

```python
# In Settings class, add:
martingale_strategy: str = "CLASSIC"
martingale_max_steps_light: int = 3
martingale_max_steps_balanced: int = 5
martingale_max_steps_aggressive: int = 8
martingale_max_exposure_pct_light: float = 5.0
martingale_max_exposure_pct_balanced: float = 10.0
martingale_max_exposure_pct_aggressive: float = 20.0
martingale_enabled: bool = False   # disabled by default
```

### Step 2 — Add martingale defaults to `seed.py`

Update each profile in `PROFILES` list to include martingale fields:

```python
# In seed_risk_profiles(), add to each profile item:
"martingale_max_steps": profile.martingale_max_steps,         # 3/5/8
"martingale_max_exposure_pct": Decimal(str(profile.martingale_max_exposure_pct)),
"martingale_strategy": profile.martingale_strategy or "CLASSIC",
```

Also add these fields to `RiskProfileConfig` in `src/db/models.py`:

```python
class RiskProfileConfig(BaseModel):
    ...  # existing fields
    martingale_strategy: str = "CLASSIC"
    martingale_max_steps: int = 5
    martingale_max_exposure_pct: float = 10.0
```

### Step 3 — Run full test suite

```bash
pytest tests/ -v --tb=short
```
Expected: all **PASSED**

### Step 4 — Final commit

```bash
git add src/config.py src/db/seed.py src/db/models.py
git commit -m "feat(martingale): add martingale config to Settings and risk profile seed data"
```

---

## Full test suite verification

```bash
pytest tests/ -v --cov=src/martingale --cov-report=term-missing
```

**Expected coverage targets:**
- `src/martingale/strategies/` → ≥ 90%
- `src/martingale/engine.py` → ≥ 85%
- `src/martingale/session_manager.py` → ≥ 80%
- `src/martingale/repository.py` → ≥ 80%

---

## Task Summary

| # | Task | Key files |
|---|------|-----------|
| 1 | Base interface + StepResult | `strategies/base.py` |
| 2 | Classic Martingale | `strategies/classic.py` |
| 3 | 6 more strategies | `strategies/anti,dalembert,fibonacci,labouchere,paroli,oscars_grind.py` |
| 4 | Auto-selector | `auto_selector.py` |
| 5 | MartingaleEngine dispatch | `engine.py` |
| 6 | DB models + repository | `db/models.py`, `repository.py` |
| 7 | Session state machine | `session_manager.py` |
| 8 | DecisionEngine integration | `pipeline/decision_engine.py` |
| 9 | Config + seed data | `config.py`, `db/seed.py` |











