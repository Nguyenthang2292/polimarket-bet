from __future__ import annotations

from datetime import datetime
from enum import Enum as PyEnum
import uuid

from sqlalchemy import DateTime, Enum, Float, Integer, Numeric, String, Text
from sqlalchemy.orm import DeclarativeBase, mapped_column, Mapped


class Base(DeclarativeBase):
    pass


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    condition_id: Mapped[str] = mapped_column(String(100), nullable=False)
    token_yes: Mapped[str] = mapped_column(String(100), nullable=False)
    token_no: Mapped[str] = mapped_column(String(100), nullable=False)
    sport: Mapped[str] = mapped_column(String(50), nullable=False)
    spread: Mapped[float] = mapped_column(Numeric(10, 6), nullable=False)
    liquidity: Mapped[float] = mapped_column(Numeric(20, 6), nullable=False)
    volume: Mapped[float] = mapped_column(Numeric(20, 6), nullable=False)
    resolve_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    raw_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class GrokStatus(str, PyEnum):
    SUCCESS = "success"
    TIMEOUT = "timeout"
    ERROR = "error"


class ExternalSignal(Base):
    __tablename__ = "external_signals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    grok_status: Mapped[GrokStatus] = mapped_column(Enum(GrokStatus), nullable=False)
    agreement_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_payload_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Opportunity(Base):
    __tablename__ = "opportunities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    implied_prob_market: Mapped[float] = mapped_column(Float, nullable=False)
    implied_prob_grok: Mapped[float] = mapped_column(Float, nullable=False)
    edge_score: Mapped[float] = mapped_column(Float, nullable=False)
    final_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class RiskProfileConfig(Base):
    __tablename__ = "risk_profile_configs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    max_loss_day_pct: Mapped[float] = mapped_column(Float, nullable=False)
    max_stake_trade_pct: Mapped[float] = mapped_column(Float, nullable=False)
    max_open_positions: Mapped[int] = mapped_column(Integer, nullable=False)
    kelly_fraction: Mapped[float] = mapped_column(Float, nullable=False)
    kelly_cap_pct: Mapped[float] = mapped_column(Float, nullable=False)


class TradeAction(str, PyEnum):
    ENTER = "ENTER"
    SKIP = "SKIP"
    EXIT = "EXIT"


class TradeDecision(Base):
    __tablename__ = "trade_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    action: Mapped[TradeAction] = mapped_column(Enum(TradeAction), nullable=False)
    reasons: Mapped[str] = mapped_column(Text, nullable=False)
    profile: Mapped[str] = mapped_column(String(50), nullable=False)
    sizing_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    stake_usdc: Mapped[float | None] = mapped_column(Numeric(20, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class PositionState(str, PyEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    PENDING = "PENDING"


class Position(Base):
    __tablename__ = "positions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id: Mapped[str | None] = mapped_column(String(200), nullable=True, unique=True)
    market_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entry_price: Mapped[float] = mapped_column(Numeric(10, 6), nullable=False)
    size: Mapped[float] = mapped_column(Numeric(20, 6), nullable=False)
    pnl_unrealized: Mapped[float] = mapped_column(Numeric(20, 6), default=0, nullable=False)
    state: Mapped[PositionState] = mapped_column(Enum(PositionState), nullable=False, default=PositionState.PENDING)
    exit_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
