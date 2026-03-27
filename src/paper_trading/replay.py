from __future__ import annotations

from datetime import datetime

from src.martingale.strategies.anti import AntiMartingale
from src.martingale.strategies.base import MartingaleStrategy, MartingaleStrategyEnum
from src.martingale.strategies.classic import ClassicMartingale
from src.martingale.strategies.dalembert import DAlembert
from src.martingale.strategies.fibonacci import FibonacciMartingale
from src.martingale.strategies.labouchere import Labouchere
from src.martingale.strategies.oscars_grind import OscarsGrind
from src.martingale.strategies.paroli import Paroli
from src.paper_trading.models import ReplayResult
from src.paper_trading.repository import PaperRepository


class MartingaleReplayEngine:
    def __init__(self, repository: PaperRepository) -> None:
        self._repository = repository

    def run_replay(
        self,
        from_dt: datetime,
        to_dt: datetime,
        *,
        session_id: str | None = None,
        starting_bankroll: float = 1000.0,
        base_stake: float = 10.0,
        max_steps: int = 5,
        max_exposure_pct: float = 10.0,
    ) -> list[ReplayResult]:
        closed_positions = self._repository.list_closed_positions(
            from_dt=from_dt,
            to_dt=to_dt,
            session_id=session_id,
        )
        if not closed_positions:
            return []

        results: list[ReplayResult] = []
        for strategy_name, strategy in self._strategy_registry().items():
            bankroll = starting_bankroll
            bankroll_curve = [bankroll]
            strategy_state: dict = {}
            step = 0
            current_stake = base_stake
            wins = 0
            max_consecutive_losses = 0
            current_consecutive_losses = 0

            for position in closed_positions:
                roi = 0.0
                if position.stake_usdc > 0 and position.pnl_realized is not None:
                    roi = position.pnl_realized / position.stake_usdc

                synthetic_pnl = current_stake * roi
                bankroll += synthetic_pnl
                bankroll_curve.append(bankroll)

                if synthetic_pnl > 0:
                    wins += 1
                    current_consecutive_losses = 0
                    won = True
                elif synthetic_pnl < 0:
                    current_consecutive_losses += 1
                    max_consecutive_losses = max(max_consecutive_losses, current_consecutive_losses)
                    won = False
                else:
                    won = True

                step_result = strategy.compute(
                    step=step,
                    base_stake=base_stake,
                    bankroll=bankroll,
                    won_last=won,
                    session_state=strategy_state,
                    max_steps=max_steps,
                    max_exposure_pct=max_exposure_pct,
                )
                step = step_result.next_step
                current_stake = step_result.stake

            total_pnl = bankroll - starting_bankroll
            win_rate = wins / len(closed_positions) if closed_positions else 0.0
            max_drawdown = self._compute_max_drawdown(bankroll_curve)
            results.append(
                ReplayResult(
                    strategy=strategy_name,
                    total_pnl=total_pnl,
                    max_drawdown=max_drawdown,
                    win_rate=win_rate,
                    max_consecutive_losses=max_consecutive_losses,
                    bankroll_curve=bankroll_curve,
                ),
            )
        return results

    @staticmethod
    def _strategy_registry() -> dict[str, MartingaleStrategy]:
        return {
            MartingaleStrategyEnum.CLASSIC.value: ClassicMartingale(),
            MartingaleStrategyEnum.ANTI.value: AntiMartingale(),
            MartingaleStrategyEnum.FIBONACCI.value: FibonacciMartingale(),
            MartingaleStrategyEnum.DALEMBERT.value: DAlembert(),
            MartingaleStrategyEnum.PAROLI.value: Paroli(),
            MartingaleStrategyEnum.OSCARS_GRIND.value: OscarsGrind(),
            MartingaleStrategyEnum.LABOUCHERE.value: Labouchere(),
        }

    @staticmethod
    def _compute_max_drawdown(curve: list[float]) -> float:
        if not curve:
            return 0.0
        peak = curve[0]
        max_dd = 0.0
        for value in curve:
            if value > peak:
                peak = value
            if peak <= 0:
                continue
            drawdown = (peak - value) / peak
            max_dd = max(max_dd, drawdown)
        return max_dd
