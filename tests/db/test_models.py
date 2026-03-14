from sqlalchemy import create_engine, inspect

from src.db.engine import get_engine
from src.db.models import (
    Base,
    ExternalSignal,
    MarketSnapshot,
    Opportunity,
    Position,
    RiskProfileConfig,
    TradeDecision,
)


def test_all_tables_created() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    assert "market_snapshots" in tables
    assert "external_signals" in tables
    assert "opportunities" in tables
    assert "risk_profile_configs" in tables
    assert "trade_decisions" in tables
    assert "positions" in tables


def test_market_snapshot_columns() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    cols = {c["name"] for c in inspector.get_columns("market_snapshots")}
    assert {
        "id",
        "market_id",
        "condition_id",
        "token_yes",
        "token_no",
        "sport",
        "spread",
        "liquidity",
        "volume",
        "resolve_time",
        "created_at",
    }.issubset(cols)
