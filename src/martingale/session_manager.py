from __future__ import annotations

from src.db.models import MartingaleEvent, MartingaleEventType, MartingaleSession, MartingaleSessionStatus, utc_now
from src.martingale.engine import MartingaleEngine
from src.martingale.repository import MartingaleRepository
from src.martingale.strategies.base import MartingaleStrategyEnum


class MartingaleSessionManager:
    def __init__(
        self,
        repo: MartingaleRepository,
        engine: MartingaleEngine,
        profile: str,
        source: str = "live",
        strategy: str = MartingaleStrategyEnum.CLASSIC.value,
        max_steps: int = 5,
        max_exposure_pct: float = 10.0,
    ) -> None:
        self._repo = repo
        self._engine = engine
        self._profile = profile
        self._source = source
        self._strategy = strategy
        self._max_steps = max_steps
        self._max_exposure_pct = max_exposure_pct

    def on_position_closed(
        self,
        position,
        bankroll: float,
        base_stake: float,
        auto_ctx=None,
    ) -> None:
        pnl: float = position.realized_pnl
        session = self._repo.get_active_session()

        if session is None:
            if pnl >= 0:
                return

            session = MartingaleSession(
                source=self._source,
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
            session.step = result.next_step
            session.current_stake = result.stake
            self._repo.save_session(session)
            self._repo.append_event(
                MartingaleEvent(
                    source=self._source,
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
                )
            )
            return

        step_before = session.step
        stake_before = session.current_stake
        session.accumulated_pnl += pnl

        if session.accumulated_pnl >= 0:
            session.completed_at = utc_now()
            session.status = MartingaleSessionStatus.COMPLETED
            self._repo.save_session(session)
            self._repo.append_event(
                MartingaleEvent(
                    source=self._source,
                    session_id=session.session_id,
                    event_type=MartingaleEventType.SESSION_RESET,
                    position_id=position.position_id,
                    realized_pnl=pnl,
                    accumulated_pnl=session.accumulated_pnl,
                    step_before=step_before,
                    step_after=0,
                    stake_before=stake_before,
                    stake_after=base_stake,
                )
            )
            return

        session_dict = session.model_dump()
        session_dict["strategy"] = session.strategy
        # Sync accumulated_pnl into strategy_state so Oscar's Grind can read session_profit
        if "session_profit" in session_dict.get("strategy_state", {}):
            session_dict["strategy_state"]["session_profit"] = session.accumulated_pnl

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
        self._repo.append_event(
            MartingaleEvent(
                source=self._source,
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
            )
        )
