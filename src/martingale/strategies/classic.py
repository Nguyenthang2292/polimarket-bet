from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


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
        effective = min(step, max(0, max_steps - 1))
        stake = base_stake * (2**effective)
        next_step = 0 if won_last else step + 1
        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
