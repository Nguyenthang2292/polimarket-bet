from __future__ import annotations

from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum, StepResult


class Labouchere(MartingaleStrategy):
    @property
    def name(self) -> MartingaleStrategyEnum:
        return MartingaleStrategyEnum.LABOUCHERE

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
        sequence: list[float] = list(session_state.get("sequence", [base_stake, base_stake, base_stake]))

        if len(sequence) == 0:
            return StepResult(next_step=0, stake=base_stake, capped=False, cap_reason=None)

        if len(sequence) == 1:
            stake = sequence[0]
        else:
            stake = sequence[0] + sequence[-1]

        if won_last:
            if len(sequence) >= 2:
                sequence = sequence[1:-1]
            else:
                sequence = []
        else:
            sequence.append(stake)

        session_state["sequence"] = sequence

        effective_step = max(0, len(sequence) - 3)
        next_step = effective_step

        return self._apply_caps(stake, next_step, step, bankroll, max_steps, max_exposure_pct)
