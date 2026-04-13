from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from src.execution.market_close_executor import PositionCloseResult
from src.execution.wallet_position_provider import WalletPosition

DUST_QTY = 1e-4
STALE_QUOTE_SECONDS = 10.0
METRIC_WINDOWS_SEC = (60, 300, 3600)


@dataclass(slots=True)
class TokenRuntime:
    token_id: str
    state: str = "IDLE"
    cycle_id: int = 0
    idempotency_key: str | None = None
    t_detected: datetime | None = None
    t_submit_ack: datetime | None = None
    t_first_fill: datetime | None = None
    t_full_fill: datetime | None = None
    retry_count: int = 0
    first_failure_at: datetime | None = None
    last_error: str = ""
    last_attempt_at: datetime | None = None
    next_attempt_at: datetime | None = None
    degraded_alerted: bool = False
    stale_quote_used: bool = False


@dataclass(slots=True)
class LatencySample:
    recorded_at: datetime
    ack_ms: float | None
    first_fill_ms: float | None
    full_fill_ms: float | None
    sla_b_hit: bool
    sla_c_hit: bool
    stale_quote_used: bool


@dataclass(slots=True)
class ExecutionRequest:
    token_id: str
    cycle_id: int
    position: WalletPosition
    idempotency_key: str | None
    stale_quote_used: bool


@dataclass(slots=True)
class ExecutionOutcome:
    token_id: str
    cycle_id: int
    position: WalletPosition
    result: PositionCloseResult
    completed_at: datetime
