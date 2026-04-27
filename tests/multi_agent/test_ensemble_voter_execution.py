from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.multi_agent.capital_tracker import CapitalTracker
from src.multi_agent.ensemble_voter import EnsembleVoter, _to_trade_decision
from src.multi_agent.event_bus import EventBus
from src.multi_agent.health_monitor import HealthMonitor
from src.multi_agent.models import (
    AgentStatus,
    ConsensusDecision,
    EnsembleConfig,
    OverlapConfig,
    SignalDirection,
)
from src.multi_agent.signal_store import SignalStore


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _NoopSignalRepo:
    async def save_signal(self, agent_name: str, signal: Any) -> None: ...
    async def save_consensus(self, decision: Any) -> None: ...


class _FailingSignalRepo:
    async def save_signal(self, agent_name: str, signal: Any) -> None: ...
    async def save_consensus(self, decision: Any) -> None:
        raise RuntimeError("dynamo down")


class _FakeGateway:
    def __init__(
        self,
        *,
        success: bool = True,
        exc: Exception | None = None,
    ) -> None:
        self.success = success
        self.exc = exc
        self.calls: list[TradeDecisionEvent] = []

    async def execute(self, decision: TradeDecisionEvent) -> ExecutionResultEvent:
        self.calls.append(decision)
        if self.exc is not None:
            raise self.exc
        return ExecutionResultEvent(
            market_id=decision.market_id,
            success=self.success,
            order_id="ord-1" if self.success else None,
            error_message=None if self.success else "clob rejected",
        )


@dataclass
class _FakeAgent:
    name: str
    status: AgentStatus = AgentStatus.HEALTHY


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_voter(
    *,
    execution_enabled: bool = False,
    gateway: _FakeGateway | None = None,
    signal_repo: Any = None,
    budget: float = 1_000.0,
) -> tuple[EnsembleVoter, CapitalTracker]:
    capital = CapitalTracker({"ensemble": budget})
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=capital,
        health_monitor=HealthMonitor(
            [_FakeAgent("news_reader"), _FakeAgent("sniper")]
        ),
        signal_store=SignalStore(),
        signal_repo=signal_repo or _NoopSignalRepo(),  # type: ignore[arg-type]
        config=EnsembleConfig(
            min_consensus=2,
            size_multiplier=1.0,
            execution_enabled=execution_enabled,
        ),
        overlap_config=OverlapConfig(enabled=False),
        execution_gateway=gateway,  # type: ignore[arg-type]
    )
    return voter, capital


def _decision(market_id: str = "m1", size: float = 50.0) -> ConsensusDecision:
    return ConsensusDecision(
        market_id=market_id,
        direction=SignalDirection.YES,
        contributing_agents=["news_reader", "sniper"],
        avg_confidence=0.8,
        ensemble_size=size,
        timestamp=datetime.now(timezone.utc),
    )


def _deployed(capital: CapitalTracker) -> float:
    return capital.get_status()["ensemble"].deployed


# ---------------------------------------------------------------------------
# _to_trade_decision mapping
# ---------------------------------------------------------------------------

def test_to_trade_decision_maps_all_fields_correctly() -> None:
    consensus = ConsensusDecision(
        market_id="m-test",
        direction=SignalDirection.NO,
        contributing_agents=["sniper", "whale_hunter"],
        avg_confidence=0.75,
        ensemble_size=120.0,
        timestamp=datetime.now(timezone.utc),
    )

    trade = _to_trade_decision(consensus)

    assert trade.market_id == "m-test"
    assert trade.action == "ENTER"
    assert trade.side == "NO"
    assert trade.stake_usdc == pytest.approx(120.0)
    assert trade.profile == "ensemble"
    assert trade.sizing_mode == "fixed_ensemble"
    assert trade.reasons == ["agent:sniper", "agent:whale_hunter"]


# ---------------------------------------------------------------------------
# Dry-run: execution_enabled=False (default)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_execute_consensus_dry_run_does_not_call_gateway() -> None:
    gateway = _FakeGateway()
    voter, _ = _build_voter(execution_enabled=False, gateway=gateway)

    await voter._execute_consensus(_decision())

    assert gateway.calls == []


@pytest.mark.asyncio
async def test_execute_consensus_dry_run_logs_dry_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    voter, _ = _build_voter(execution_enabled=False)

    with caplog.at_level(logging.INFO, logger="multi_agent.ensemble_voter"):
        await voter._execute_consensus(_decision())

    assert any("execution_dry_run" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_execute_consensus_dry_run_keeps_capital_and_active_market() -> None:
    """Dry-run: capital reserved (không release), active_consensuses giữ nguyên."""
    voter, capital = _build_voter(execution_enabled=False)

    await voter._execute_consensus(_decision(size=50.0))

    assert _deployed(capital) == pytest.approx(50.0)
    assert "m1" in voter.active_markets


# ---------------------------------------------------------------------------
# gateway=None + execution_enabled=True
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_execute_consensus_gateway_none_logs_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    voter, _ = _build_voter(execution_enabled=True, gateway=None)

    with caplog.at_level(logging.WARNING, logger="multi_agent.ensemble_voter"):
        await voter._execute_consensus(_decision())

    assert any("execution gateway unavailable" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_execute_consensus_gateway_none_releases_capital_and_active_market() -> None:
    """Gateway không có nhưng execution_enabled=True: capital giữ, không crash."""
    voter, capital = _build_voter(execution_enabled=True, gateway=None)

    await voter._execute_consensus(_decision(size=50.0))

    assert _deployed(capital) == pytest.approx(0.0)
    assert "m1" not in voter.active_markets


# ---------------------------------------------------------------------------
# gateway → success (result.success=True)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_execute_consensus_success_keeps_capital_and_active_market() -> None:
    gateway = _FakeGateway(success=True)
    voter, capital = _build_voter(execution_enabled=True, gateway=gateway)

    await voter._execute_consensus(_decision(size=50.0))

    assert len(gateway.calls) == 1
    assert _deployed(capital) == pytest.approx(50.0)
    assert "m1" in voter.active_markets


@pytest.mark.asyncio
async def test_close_market_position_releases_capital_and_unlocks_market() -> None:
    gateway = _FakeGateway(success=True)
    voter, capital = _build_voter(execution_enabled=True, gateway=gateway)

    await voter._execute_consensus(_decision(size=50.0))
    closed = await voter.close_market_position("m1", source="unit_test")

    assert closed is True
    assert _deployed(capital) == pytest.approx(0.0)
    assert "m1" not in voter.active_markets


@pytest.mark.asyncio
async def test_close_market_position_returns_false_for_unknown_market() -> None:
    voter, _ = _build_voter(execution_enabled=False)

    closed = await voter.close_market_position("does-not-exist", source="unit_test")

    assert closed is False


@pytest.mark.asyncio
async def test_execute_consensus_success_passes_correct_trade_decision() -> None:
    gateway = _FakeGateway(success=True)
    voter, _ = _build_voter(execution_enabled=True, gateway=gateway)

    await voter._execute_consensus(_decision(market_id="m-abc", size=75.0))

    sent = gateway.calls[0]
    assert sent.market_id == "m-abc"
    assert sent.action == "ENTER"
    assert sent.side == "YES"
    assert sent.stake_usdc == pytest.approx(75.0)


# ---------------------------------------------------------------------------
# gateway → failure (result.success=False)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_execute_consensus_failure_releases_capital() -> None:
    gateway = _FakeGateway(success=False)
    voter, capital = _build_voter(execution_enabled=True, gateway=gateway)

    await voter._execute_consensus(_decision(size=50.0))

    assert _deployed(capital) == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_execute_consensus_failure_removes_active_market() -> None:
    gateway = _FakeGateway(success=False)
    voter, _ = _build_voter(execution_enabled=True, gateway=gateway)

    await voter._execute_consensus(_decision())

    assert "m1" not in voter.active_markets


@pytest.mark.asyncio
async def test_execute_consensus_failure_logs_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    gateway = _FakeGateway(success=False)
    voter, _ = _build_voter(execution_enabled=True, gateway=gateway)

    with caplog.at_level(logging.WARNING, logger="multi_agent.ensemble_voter"):
        await voter._execute_consensus(_decision())

    assert any("execution_failed" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# gateway → exception
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_execute_consensus_exception_releases_capital() -> None:
    gateway = _FakeGateway(exc=RuntimeError("network timeout"))
    voter, capital = _build_voter(execution_enabled=True, gateway=gateway)

    await voter._execute_consensus(_decision(size=50.0))

    assert _deployed(capital) == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_execute_consensus_exception_removes_active_market() -> None:
    gateway = _FakeGateway(exc=RuntimeError("network timeout"))
    voter, _ = _build_voter(execution_enabled=True, gateway=gateway)

    await voter._execute_consensus(_decision())

    assert "m1" not in voter.active_markets


@pytest.mark.asyncio
async def test_execute_consensus_exception_does_not_propagate() -> None:
    """Exception trong gateway phải bị swallow — không crash caller."""
    gateway = _FakeGateway(exc=RuntimeError("network timeout"))
    voter, _ = _build_voter(execution_enabled=True, gateway=gateway)

    # không raise
    await voter._execute_consensus(_decision())


# ---------------------------------------------------------------------------
# gateway circuit breaker
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_execute_consensus_circuit_breaker_opens_after_consecutive_failures() -> None:
    gateway = _FakeGateway(success=False)
    voter, _ = _build_voter(execution_enabled=True, gateway=gateway)

    for index in range(voter.GATEWAY_CIRCUIT_OPEN_THRESHOLD):
        await voter._execute_consensus(_decision(market_id=f"m{index}"))

    calls_before = len(gateway.calls)
    await voter._execute_consensus(_decision(market_id="m-breaker"))

    assert len(gateway.calls) == calls_before
    assert voter._gateway_consecutive_failures >= voter.GATEWAY_CIRCUIT_OPEN_THRESHOLD


@pytest.mark.asyncio
async def test_execute_consensus_circuit_breaker_resets_after_cooldown() -> None:
    gateway = _FakeGateway(success=True)
    voter, _ = _build_voter(execution_enabled=True, gateway=gateway)

    voter._gateway_consecutive_failures = voter.GATEWAY_CIRCUIT_OPEN_THRESHOLD
    voter._gateway_circuit_opened_at = datetime.now(timezone.utc) - timedelta(
        seconds=voter.GATEWAY_CIRCUIT_RESET_AFTER_SEC + 1.0
    )

    await voter._execute_consensus(_decision(market_id="m-reset"))

    assert len(gateway.calls) == 1
    assert voter._gateway_consecutive_failures == 0
    assert voter._gateway_circuit_opened_at is None


# ---------------------------------------------------------------------------
# save_consensus failure → execution không được gọi
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_execute_consensus_save_failure_continues_to_execution() -> None:
    gateway = _FakeGateway(success=True)
    voter, capital = _build_voter(
        execution_enabled=True,
        gateway=gateway,
        signal_repo=_FailingSignalRepo(),
    )

    await voter._execute_consensus(_decision(size=50.0))

    assert len(gateway.calls) == 1
    assert _deployed(capital) == pytest.approx(50.0)
    assert "m1" in voter.active_markets
