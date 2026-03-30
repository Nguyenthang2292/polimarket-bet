from __future__ import annotations

from datetime import datetime

from src.config import settings
from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.trade_executor import ExecutionQuote
from src.paper_trading.models import PaperPosition, PaperPositionState, utc_now
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager


class PaperTradeExecutor:
    def __init__(
        self,
        repository: PaperRepository,
        session_manager: PaperSessionManager,
    ) -> None:
        self._repository = repository
        self._session_manager = session_manager

    async def execute_enter(
        self,
        decision: TradeDecisionEvent,
        quote: ExecutionQuote,
        resolve_time: datetime | None = None,
    ) -> ExecutionResultEvent:
        if decision.action != "ENTER":
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message=f"Unsupported action: {decision.action}",
            )
        if decision.side not in {"YES", "NO"}:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Missing decision side.",
            )
        if not decision.stake_usdc or decision.stake_usdc <= 0:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Invalid stake for ENTER action.",
            )
        if quote.price <= 0:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Invalid quote price.",
            )

        session = self._session_manager.get_active_session()
        if decision.stake_usdc > session.available_usdc:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Insufficient paper bankroll.",
            )

        opened_at = utc_now()
        shares = decision.stake_usdc / quote.price
        position = PaperPosition(
            session_id=session.session_id,
            market_id=decision.market_id,
            condition_id=quote.token_id,
            side=decision.side,
            entry_price=quote.price,
            stake_usdc=decision.stake_usdc,
            shares=shares,
            state=PaperPositionState.OPEN,
            current_price=quote.price,
            unrealized_pnl=0.0,
            decision_id=decision.event_id,
            opened_at=opened_at,
            resolve_time=resolve_time,
            ttl=int(opened_at.timestamp()) + settings.paper_data_ttl_days * 86400,
        )

        try:
            self._repository.save_position(position)
        except Exception as exc:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message=f"Failed to persist paper position: {exc}",
            )

        try:
            self._session_manager.deduct_stake(decision.stake_usdc)
        except Exception as exc:
            self._repository.delete_position(
                market_id=position.market_id,
                position_id=position.position_id,
            )
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message=f"Failed to deduct paper stake: {exc}",
            )

        return ExecutionResultEvent(
            market_id=decision.market_id,
            order_id=f"PAPER-{position.position_id}",
            success=True,
            fill_price=quote.price,
            fill_size=shares,
        )
