from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult

_FIB: list[int] = [1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233, 377, 610]


class FibonacciMartingale(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.FIBONACCI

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
        effective = min(step, max(0, max_steps - 1), len(_FIB) - 1)
        stake = base_stake * _FIB[effective]
        next_step = max(0, step - 2) if won_last else step + 1
        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
