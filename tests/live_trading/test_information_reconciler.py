from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from src.events.schemas import EnrichedSignalEvent, ExecutionResultEvent, MarketCandidateEvent, TradeDecisionEvent
from src.live_trading.information_ledger import InformationTradeLedger
from src.live_trading.information_reconciler import (
    InformationSettlementReconciler,
    _resolve_yes_outcome_from_market_payload,
)


def _seed_open_record(ledger: InformationTradeLedger, record_id: str = "rec-1") -> TradeDecisionEvent:
    candidate = MarketCandidateEvent(
        market_id="m1",
        condition_id="c1",
        token_yes="t_yes",
        token_no="t_no",
        sport="soccer",
        market_question="q",
        spread=0.0,
        liquidity=100.0,
        volume=100.0,
        resolve_time=datetime.now(timezone.utc),
        implied_prob_yes=0.45,
    )
    signal = EnrichedSignalEvent(
        market_id="m1",
        predicted_yes_probability=0.55,
        enrichment_status="success",
    )
    decision = TradeDecisionEvent(
        event_id=record_id,
        market_id="m1",
        action="ENTER",
        side="YES",
        stake_usdc=10.0,
        profile="test",
        sizing_mode="fixed",
        reasons=["ok"],
        model_yes_probability=0.55,
        market_yes_probability=0.45,
        information_entropy_bits=0.99,
        information_kl_bits=0.02,
        information_ev_per_share=0.1,
        information_gate_passed=True,
        information_gate_reason="passed",
    )
    ledger.record_entry_decision(candidate, signal, decision)
    ledger.record_execution_result(
        decision,
        ExecutionResultEvent(
            market_id="m1",
            success=True,
            order_id="ord-1",
            fill_price=0.5,
            fill_size=10.0,
        ),
    )
    return decision


def test_resolve_yes_outcome_from_market_payload_maps_labels() -> None:
    yes_market = {"resolved": True, "outcome": "0", "outcomes": ["Yes", "No"]}
    no_market = {"resolved": True, "outcome": "1", "outcomes": ["Yes", "No"]}
    unknown_market = {"resolved": True, "outcome": "0", "outcomes": ["Team A", "Team B"]}

    assert _resolve_yes_outcome_from_market_payload(yes_market) == 1
    assert _resolve_yes_outcome_from_market_payload(no_market) == 0
    assert _resolve_yes_outcome_from_market_payload(unknown_market) is None


def test_reconciler_settles_open_record(tmp_path) -> None:
    ledger = InformationTradeLedger(str(tmp_path / "reconciler.sqlite3"))
    decision = _seed_open_record(ledger)

    class _Provider:
        async def resolve_market_outcome(self, market_id: str) -> int | None:
            _ = market_id
            return 1

    reconciler = InformationSettlementReconciler(
        ledger=ledger,
        provider=_Provider(),
        interval_sec=1,
        max_records_per_cycle=10,
    )
    asyncio.run(reconciler.reconcile_once())

    with ledger._get_connection() as conn:
        row = conn.execute("SELECT settlement_status, pnl_usdc FROM information_trade_ledger WHERE id = ?", (decision.event_id,)).fetchone()
        assert row["settlement_status"] == "SETTLED"
        assert row["pnl_usdc"] == 5.0


def test_reconciler_run_stops_on_request(tmp_path) -> None:
    ledger = InformationTradeLedger(str(tmp_path / "reconciler-stop.sqlite3"))

    class _Provider:
        async def resolve_market_outcome(self, market_id: str) -> int | None:
            _ = market_id
            return None

    reconciler = InformationSettlementReconciler(
        ledger=ledger,
        provider=_Provider(),
        interval_sec=1,
        max_records_per_cycle=10,
    )

    async def _run_and_stop() -> None:
        task = asyncio.create_task(reconciler.run())
        await asyncio.sleep(0.05)
        reconciler.request_stop()
        await asyncio.wait_for(task, timeout=1.0)

    asyncio.run(_run_and_stop())
