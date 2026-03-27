from __future__ import annotations

import asyncio
from unittest.mock import MagicMock
from moto import mock_aws

from src.db.engine import ensure_tables_exist
from src.events.schemas import TradeDecisionEvent
from src.execution.trade_executor import ExecutionQuote
from src.paper_trading.executor import PaperTradeExecutor
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager


@mock_aws
def test_execute_enter_creates_paper_position() -> None:
    ensure_tables_exist(prefix="test-bot")
    repo = PaperRepository(prefix="test-bot")
    session_manager = PaperSessionManager(repository=repo)
    session_manager.load_or_create()
    executor = PaperTradeExecutor(repository=repo, session_manager=session_manager)

    decision = TradeDecisionEvent(
        market_id="mkt-1",
        action="ENTER",
        side="YES",
        stake_usdc=50.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["edge"],
    )
    quote = ExecutionQuote(token_id="token-yes", price=0.5)

    result = asyncio.run(executor.execute_enter(decision, quote))

    assert result.success is True
    assert result.fill_size == 100.0
    open_positions = repo.list_open_positions()
    assert len(open_positions) == 1
    assert open_positions[0].market_id == "mkt-1"


def test_execute_enter_does_not_deduct_when_save_fails() -> None:
    repository = MagicMock()
    repository.save_position.side_effect = RuntimeError("ddb failed")
    session_manager = MagicMock()
    session_manager.get_active_session.return_value = MagicMock(session_id="s-1", available_usdc=1000.0)

    executor = PaperTradeExecutor(repository=repository, session_manager=session_manager)
    decision = TradeDecisionEvent(
        market_id="mkt-1",
        action="ENTER",
        side="YES",
        stake_usdc=10.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["edge"],
    )
    quote = ExecutionQuote(token_id="token-yes", price=0.5)

    result = asyncio.run(executor.execute_enter(decision, quote))

    assert result.success is False
    session_manager.deduct_stake.assert_not_called()
    repository.delete_position.assert_not_called()
