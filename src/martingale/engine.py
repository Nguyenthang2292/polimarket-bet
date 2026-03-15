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
    MartingaleStrategyEnum.CLASSIC: ClassicMartingale(),
    MartingaleStrategyEnum.ANTI: AntiMartingale(),
    MartingaleStrategyEnum.DALEMBERT: DAlembert(),
    MartingaleStrategyEnum.FIBONACCI: FibonacciMartingale(),
    MartingaleStrategyEnum.LABOUCHERE: Labouchere(),
    MartingaleStrategyEnum.PAROLI: Paroli(),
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
        except ValueError as exc:
            raise ValueError(f"Unknown martingale strategy: {raw!r}") from exc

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
