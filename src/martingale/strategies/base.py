from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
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
    cap_reason: str | None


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

        if current_step >= max_steps:
            # stake is already computed at effective_step = min(step, max_steps-1) by each strategy
            next_step = current_step  # freeze: do not advance further
            capped = True
            cap_reason = "max_steps"

        max_allowed = bankroll * (max_exposure_pct / 100.0)
        if stake > max_allowed:
            stake = max_allowed
            capped = True
            cap_reason = cap_reason or "max_exposure"

        return StepResult(next_step=next_step, stake=stake, capped=capped, cap_reason=cap_reason)
