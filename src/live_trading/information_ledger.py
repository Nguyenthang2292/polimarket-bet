from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from src.events.schemas import EnrichedSignalEvent, ExecutionResultEvent, MarketCandidateEvent, TradeDecisionEvent, utc_now


class InformationTradeLedger:
    _MIGRATED_COLUMNS: dict[str, str] = {
        "entry_confidence_score": "REAL",
        "entry_agreement_ratio": "REAL",
        "entry_source_quality": "REAL",
        "entry_edge_score": "REAL",
        "entry_final_confidence": "REAL",
        "entry_probability_source": "TEXT",
        "bayesian_prior_yes_probability": "REAL",
        "bayesian_posterior_yes_probability": "REAL",
        "last_revalidated_at": "TEXT",
        "last_revalidation_status": "TEXT",
        "last_revalidation_reason": "TEXT",
        "close_reason": "TEXT",
        "close_order_id": "TEXT",
    }

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        db_file = Path(self.db_path)
        db_file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS information_trade_ledger (
                    id TEXT PRIMARY KEY,
                    market_id TEXT NOT NULL,
                    condition_id TEXT,
                    side TEXT NOT NULL,
                    token_id TEXT,
                    order_id TEXT,
                    decision_event_id TEXT UNIQUE,
                    signal_event_id TEXT,
                    entry_confidence_score REAL,
                    entry_agreement_ratio REAL,
                    entry_source_quality REAL,
                    entry_edge_score REAL,
                    entry_final_confidence REAL,
                    entry_probability_source TEXT,
                    bayesian_prior_yes_probability REAL,
                    bayesian_posterior_yes_probability REAL,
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
                    last_revalidated_at TEXT,
                    last_revalidation_status TEXT,
                    last_revalidation_reason TEXT,
                    close_reason TEXT,
                    close_order_id TEXT,
                    error_message TEXT
                )
                """
            )
            self._ensure_schema_columns(conn)
            conn.commit()

    def _ensure_schema_columns(self, conn: sqlite3.Connection) -> None:
        existing_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(information_trade_ledger)").fetchall()
        }
        for column_name, column_type in self._MIGRATED_COLUMNS.items():
            if column_name in existing_columns:
                continue
            conn.execute(f"ALTER TABLE information_trade_ledger ADD COLUMN {column_name} {column_type}")

    def list_tracked_open_positions(self) -> list[sqlite3.Row]:
        """Returns records that are ORDER_POSTED or OPEN and not yet SETTLED or EARLY_CLOSED."""
        with self._get_connection() as conn:
            return conn.execute(
                """
                SELECT * FROM information_trade_ledger 
                WHERE settlement_status IN ('OPEN', 'ORDER_POSTED')
                AND entry_status != 'ORDER_FAILED'
                """
            ).fetchall()

    def record_revalidation(
        self,
        record_id: str,
        status: str,
        reason: str | None = None,
    ) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                UPDATE information_trade_ledger SET
                    last_revalidated_at = ?,
                    last_revalidation_status = ?,
                    last_revalidation_reason = ?
                WHERE id = ?
                """,
                (utc_now().isoformat(), status, reason, record_id),
            )
            conn.commit()

    def record_early_close(
        self,
        record_id: str,
        close_order_id: str | None,
        close_reason: str,
        settlement_status: str = "EARLY_CLOSED",
    ) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                UPDATE information_trade_ledger SET
                    close_order_id = ?,
                    close_reason = ?,
                    settlement_status = ?,
                    settled_at = ?
                WHERE id = ?
                """,
                (close_order_id, close_reason, settlement_status, utc_now().isoformat(), record_id),
            )
            conn.commit()

    def record_entry_decision(
        self,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        decision: TradeDecisionEvent,
    ) -> str:
        record_id = decision.event_id
        token_id = candidate.token_yes if decision.side == "YES" else candidate.token_no
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO information_trade_ledger (
                    id, market_id, condition_id, side, token_id,
                    decision_event_id, signal_event_id,
                    entry_confidence_score, entry_agreement_ratio, entry_source_quality,
                    entry_edge_score, entry_final_confidence, entry_probability_source,
                    bayesian_prior_yes_probability, bayesian_posterior_yes_probability,
                    p_market, p_model, entropy_bits, kl_bits, ev_per_share,
                    stake_usdc, entry_status, created_at, settlement_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    candidate.market_id,
                    candidate.condition_id,
                    decision.side,
                    token_id,
                    decision.event_id,
                    signal.event_id,
                    # entry snapshot fields from signal/decision when available
                    signal.confidence_score if getattr(signal, 'confidence_score', None) is not None else None,
                    signal.agreement_ratio if getattr(signal, 'agreement_ratio', None) is not None else None,
                    signal.source_quality if getattr(signal, 'source_quality', None) is not None else None,
                    getattr(decision, 'edge_score', None),
                    getattr(decision, 'final_confidence', None),
                    ("bayesian" if getattr(signal, 'bayesian_posterior_yes_probability', None) is not None else "raw"),
                    signal.bayesian_prior_yes_probability if getattr(signal, 'bayesian_prior_yes_probability', None) is not None else None,
                    signal.bayesian_posterior_yes_probability if getattr(signal, 'bayesian_posterior_yes_probability', None) is not None else None,
                    decision.market_yes_probability or 0.0,
                    decision.model_yes_probability or 0.0,
                    decision.information_entropy_bits or 0.0,
                    decision.information_kl_bits or 0.0,
                    decision.information_ev_per_share or 0.0,
                    decision.stake_usdc,
                    "ENTRY_DECIDED",
                    utc_now().isoformat(),
                    "OPEN",
                ),
            )
            conn.commit()
        return record_id

    def record_execution_result(
        self,
        decision: TradeDecisionEvent,
        result: ExecutionResultEvent,
        quote: Any | None = None,
    ) -> None:
        record_id = decision.event_id
        status = "ORDER_POSTED" if result.success else "ORDER_FAILED"
        settlement_status = "OPEN" if result.success else "ORDER_FAILED"
        
        quote_price = getattr(quote, "price", None) if quote else None

        with self._get_connection() as conn:
            conn.execute(
                """
                UPDATE information_trade_ledger SET
                    order_id = ?,
                    quote_price = ?,
                    fill_price = ?,
                    fill_size = ?,
                    entry_status = ?,
                    executed_at = ?,
                    settlement_status = ?,
                    error_message = ?
                WHERE id = ?
                """,
                (
                    result.order_id,
                    quote_price,
                    result.fill_price,
                    result.fill_size,
                    status,
                    utc_now().isoformat(),
                    settlement_status,
                    result.error_message,
                    record_id,
                ),
            )
            conn.commit()

    def record_settlement(
        self,
        record_id: str,
        realized_yes_outcome: int,
        pnl_usdc: float | None = None,
        settlement_source: str = "manual",
    ) -> None:
        """
        Updates the record with settlement data.
        realized_yes_outcome: 1 for YES, 0 for NO.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT p_model, side, fill_price, fill_size, stake_usdc FROM information_trade_ledger WHERE id = ?",
                (record_id,),
            ).fetchone()
            
            if not row:
                return

            p_model = row["p_model"]
            side = row["side"]
            fill_price = row["fill_price"]
            fill_size = row["fill_size"]

            # Calibration metrics
            y = float(realized_yes_outcome)
            brier_score = (p_model - y) ** 2
            
            import math
            # log_loss = -log(p_model if y == 1 else 1 - p_model)
            eps = 1e-15
            p_clipped = max(min(p_model, 1.0 - eps), eps)
            log_loss = -math.log(p_clipped if y == 1 else 1.0 - p_clipped)
            
            calibration_bucket = f"{int(p_model * 10) / 10:.1f}"

            settlement_status = "SETTLED"
            # P&L calculation if not provided
            if pnl_usdc is None:
                if fill_price is not None and fill_size is not None:
                    cost = fill_price * fill_size
                    # if side == YES, win if realized_yes_outcome == 1
                    # if side == NO, win if realized_yes_outcome == 0
                    won = (side == "YES" and realized_yes_outcome == 1) or (side == "NO" and realized_yes_outcome == 0)
                    payout = fill_size if won else 0.0
                    pnl_usdc = payout - cost
                else:
                    # Do not fabricate P&L when execution fill data is missing.
                    pnl_usdc = None
                    settlement_status = "UNRESOLVED_PNL"

            conn.execute(
                """
                UPDATE information_trade_ledger SET
                    realized_yes_outcome = ?,
                    pnl_usdc = ?,
                    brier_score = ?,
                    log_loss = ?,
                    calibration_bucket = ?,
                    settled_at = ?,
                    settlement_status = ?,
                    settlement_source = ?
                WHERE id = ?
                """,
                (
                    realized_yes_outcome,
                    pnl_usdc,
                    brier_score,
                    log_loss,
                    calibration_bucket,
                    utc_now().isoformat(),
                    settlement_status,
                    settlement_source,
                    record_id,
                ),
            )
            conn.commit()

    def list_open_records(self, limit: int = 100) -> list[sqlite3.Row]:
        with self._get_connection() as conn:
            return conn.execute(
                "SELECT * FROM information_trade_ledger WHERE settlement_status = 'OPEN' LIMIT ?",
                (limit,),
            ).fetchall()

    def mark_unresolved(self, record_id: str, error_message: str | None = None) -> None:
        with self._get_connection() as conn:
            conn.execute(
                "UPDATE information_trade_ledger SET settlement_status = 'UNRESOLVED', error_message = ? WHERE id = ?",
                (error_message, record_id),
            )
            conn.commit()
