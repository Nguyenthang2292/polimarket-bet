from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
import pytest

from src.events.schemas import EnrichedSignalEvent, ExecutionResultEvent, MarketCandidateEvent, TradeDecisionEvent
from src.live_trading.information_ledger import InformationTradeLedger


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "test_ledger.sqlite3")


@pytest.fixture
def ledger(db_path):
    return InformationTradeLedger(db_path)


@pytest.fixture
def sample_data():
    candidate = MarketCandidateEvent(
        market_id="m1", condition_id="c1", token_yes="t_yes", token_no="t_no",
        sport="soccer", market_question="q", spread=0.0, liquidity=100.0, volume=100.0,
        resolve_time=datetime.now(timezone.utc), implied_prob_yes=0.45
    )
    signal = EnrichedSignalEvent(
        market_id="m1", predicted_yes_probability=0.55, enrichment_status="success"
    )
    decision = TradeDecisionEvent(
        market_id="m1", action="ENTER", side="YES", stake_usdc=10.0,
        profile="test", sizing_mode="fixed",
        reasons=["passed"],
        model_yes_probability=0.55, market_yes_probability=0.45,
        information_entropy_bits=0.99, information_kl_bits=0.02, information_ev_per_share=0.1,
        information_gate_passed=True, information_gate_reason="passed"
    )
    return candidate, signal, decision


def test_record_entry_decision(ledger, sample_data):
    candidate, signal, decision = sample_data
    record_id = ledger.record_entry_decision(candidate, signal, decision)
    assert record_id == decision.event_id
    
    open_records = ledger.list_open_records()
    assert len(open_records) == 1
    assert open_records[0]["market_id"] == "m1"
    assert open_records[0]["p_model"] == 0.55
    assert open_records[0]["settlement_status"] == "OPEN"


def test_record_execution_result(ledger, sample_data):
    candidate, signal, decision = sample_data
    ledger.record_entry_decision(candidate, signal, decision)
    
    result = ExecutionResultEvent(
        market_id="m1", success=True, order_id="ord123", fill_price=0.46, fill_size=20.0
    )
    ledger.record_execution_result(decision, result)
    
    open_records = ledger.list_open_records()
    assert open_records[0]["order_id"] == "ord123"
    assert open_records[0]["fill_price"] == 0.46
    assert open_records[0]["entry_status"] == "ORDER_POSTED"


def test_record_settlement(ledger, sample_data):
    candidate, signal, decision = sample_data
    ledger.record_entry_decision(candidate, signal, decision)
    
    result = ExecutionResultEvent(
        market_id="m1", success=True, order_id="ord123", fill_price=0.50, fill_size=10.0
    )
    ledger.record_execution_result(decision, result)
    
    # YES won
    ledger.record_settlement(decision.event_id, realized_yes_outcome=1)
    
    with ledger._get_connection() as conn:
        row = conn.execute("SELECT * FROM information_trade_ledger").fetchone()
        assert row["settlement_status"] == "SETTLED"
        assert row["realized_yes_outcome"] == 1
        # cost = 0.5 * 10 = 5. payout = 10. P&L = 5.
        assert row["pnl_usdc"] == 5.0
        assert row["brier_score"] is not None
        assert row["log_loss"] is not None
        assert row["calibration_bucket"] == "0.5"


def test_record_settlement_marks_unresolved_pnl_without_fill_data(ledger, sample_data):
    candidate, signal, decision = sample_data
    ledger.record_entry_decision(candidate, signal, decision)

    # No execution fill data was recorded before settlement.
    ledger.record_settlement(decision.event_id, realized_yes_outcome=1)

    with ledger._get_connection() as conn:
        row = conn.execute("SELECT * FROM information_trade_ledger").fetchone()
        assert row["settlement_status"] == "UNRESOLVED_PNL"
        assert row["pnl_usdc"] is None
        assert row["realized_yes_outcome"] == 1
        assert row["brier_score"] is not None
        assert row["log_loss"] is not None


def test_idempotency(ledger, sample_data):
    candidate, signal, decision = sample_data
    ledger.record_entry_decision(candidate, signal, decision)
    # Second call with same decision_event_id should be ignored
    ledger.record_entry_decision(candidate, signal, decision)
    
    with ledger._get_connection() as conn:
        count = conn.execute("SELECT COUNT(*) FROM information_trade_ledger").fetchone()[0]
        assert count == 1


def test_init_migrates_legacy_schema_before_recording_entry(tmp_path, sample_data):
    db_path = tmp_path / "legacy_ledger.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE information_trade_ledger (
                id TEXT PRIMARY KEY,
                market_id TEXT NOT NULL,
                condition_id TEXT,
                side TEXT NOT NULL,
                token_id TEXT,
                order_id TEXT,
                decision_event_id TEXT UNIQUE,
                signal_event_id TEXT,
                p_market REAL NOT NULL,
                p_model REAL NOT NULL,
                entropy_bits REAL NOT NULL,
                kl_bits REAL NOT NULL,
                ev_per_share REAL NOT NULL,
                stake_usdc REAL,
                quote_price REAL,
                fill_price REAL,
                fill_size REAL,
                entry_status TEXT,
                created_at TEXT NOT NULL,
                executed_at TEXT,
                resolve_time TEXT,
                settlement_status TEXT NOT NULL,
                realized_yes_outcome INTEGER,
                pnl_usdc REAL,
                brier_score REAL,
                log_loss REAL,
                calibration_bucket TEXT,
                settled_at TEXT,
                settlement_source TEXT,
                error_message TEXT
            )
            """
        )

    ledger = InformationTradeLedger(str(db_path))
    candidate, signal, decision = sample_data

    ledger.record_entry_decision(candidate, signal, decision)

    with ledger._get_connection() as conn:
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(information_trade_ledger)").fetchall()
        }
        assert "entry_confidence_score" in columns
        assert "bayesian_prior_yes_probability" in columns
        assert "last_revalidated_at" in columns
        row = conn.execute("SELECT * FROM information_trade_ledger").fetchone()
        assert row["market_id"] == "m1"
        assert row["entry_probability_source"] == "raw"
