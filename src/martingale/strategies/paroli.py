from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class Paroli(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.PAROLI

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
        effective = min(step, 3, max(0, max_steps - 1))
        stake = base_stake * (2**effective)

        if won_last:
            next_step = 0 if step >= 3 else step + 1
        else:
            next_step = 0

        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
