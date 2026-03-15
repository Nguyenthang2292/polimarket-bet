from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class OscarsGrind(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.OSCARS_GRIND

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
        session_profit: float = session_state.get("session_profit", 0.0)
        target_profit: float = session_state.get("target_profit", base_stake)

        effective = min(step, max(0, max_steps - 1))
        stake = base_stake * (1 + effective)

        if won_last:
            # Only advance step if next stake wouldn't overshoot the recovery target
            next_stake = base_stake * (1 + effective + 1)
            deficit = target_profit - session_profit
            if deficit > 0 and next_stake > deficit:
                next_step = step  # don't advance: would overshoot
            else:
                next_step = step + 1
        else:
            next_step = step  # no advance on loss

        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
