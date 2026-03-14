# Polymarket Auto Betting Bot — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a fully-automated sports betting bot on Polymarket that scans markets, enriches with Grok AI signals, scores opportunities, manages risk, and executes orders end-to-end.

**Architecture:** Event-driven pipeline across 6 Python services communicating via AWS SQS. Each service is independently deployable on ECS Fargate. Fail-closed on any external API error — no trade placed if data is missing or stale.

**Tech Stack:** Python 3.12, pytest, pydantic v2, SQLAlchemy 2 + Alembic, httpx (async), boto3, structlog, asyncio, PostgreSQL 15, AWS SQS/S3/Secrets Manager/CloudWatch/EventBridge, Docker/ECS Fargate.

---

## Phase 1 — Foundation

### Task 1: Python project scaffold

**Files:**
- Create: `pyproject.toml`
- Create: `src/__init__.py`
- Create: `src/config.py`
- Create: `tests/__init__.py`
- Create: `tests/conftest.py`

**Step 1: Create `pyproject.toml`**

```toml
[build-system]
requires = ["setuptools>=68", "wheel"]
build-backend = "setuptools.backends.legacy:build"

[project]
name = "polimarket-bet"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "pydantic>=2.7",
    "pydantic-settings>=2.3",
    "httpx>=0.27",
    "boto3>=1.34",
    "sqlalchemy>=2.0",
    "alembic>=1.13",
    "structlog>=24.1",
    "python-dotenv>=1.0",
    "tenacity>=8.3",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.2",
    "pytest-asyncio>=0.23",
    "pytest-cov>=5.0",
    "moto[sqs,s3,secretsmanager]>=5.0",
    "respx>=0.21",
    "factory-boy>=3.3",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

**Step 2: Create `src/config.py`**

```python
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from enum import Enum


class RiskProfile(str, Enum):
    LIGHT = "light"
    BALANCED = "balanced"
    AGGRESSIVE = "aggressive"


class SizingMode(str, Enum):
    PERCENT = "percent"
    KELLY = "kelly"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Polymarket
    polymarket_host: str = "https://clob.polymarket.com"
    polymarket_chain_id: int = 137
    polymarket_private_key: str
    polymarket_funder_address: str
    polymarket_signature_type: int = 2
    polymarket_api_key: str
    polymarket_api_secret: str
    polymarket_api_passphrase: str

    # Grok
    grok_api_key: str
    grok_base_url: str = "https://api.x.ai"
    grok_timeout_seconds: float = 15.0

    # AWS
    aws_region: str = "ap-southeast-1"
    aws_secrets_manager_prefix: str = "polymarket-bot"

    # Runtime
    env: str = "dev"
    log_level: str = "info"
    dry_run: bool = True
    risk_profile: RiskProfile = RiskProfile.AGGRESSIVE
    sizing_mode: SizingMode = SizingMode.PERCENT
    confidence_threshold: float = 0.60

    # DB
    database_url: str = "postgresql+psycopg2://bot:bot@localhost:5432/botdb"

    # SQS
    sqs_market_candidates_url: str = ""
    sqs_enriched_signals_url: str = ""
    sqs_trade_decisions_url: str = ""
    sqs_execution_results_url: str = ""


settings = Settings()
```

**Step 3: Create `tests/conftest.py`**

```python
import pytest
from unittest.mock import patch


@pytest.fixture(autouse=True)
def mock_settings_env(monkeypatch):
    """Provide safe test defaults for all env vars."""
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "0xdeadbeef")
    monkeypatch.setenv("POLYMARKET_FUNDER_ADDRESS", "0xfunder")
    monkeypatch.setenv("POLYMARKET_API_KEY", "test-api-key")
    monkeypatch.setenv("POLYMARKET_API_SECRET", "test-secret")
    monkeypatch.setenv("POLYMARKET_API_PASSPHRASE", "test-pass")
    monkeypatch.setenv("GROK_API_KEY", "test-grok-key")
    monkeypatch.setenv("DRY_RUN", "true")
```

**Step 4: Install dependencies**

```bash
pip install -e ".[dev]"
```

**Step 5: Run sanity test**

```bash
pytest tests/ -v
```
Expected: 0 tests collected, no errors.

**Step 6: Commit**

```bash
git add pyproject.toml src/ tests/
git commit -m "feat: project scaffold with config and test setup"
```

---

### Task 2: Database schema and migrations

**Files:**
- Create: `src/db/models.py`
- Create: `src/db/engine.py`
- Create: `alembic.ini`
- Create: `alembic/env.py`
- Create: `alembic/versions/001_initial_schema.py`
- Create: `tests/db/test_models.py`

**Step 1: Write failing test**

```python
# tests/db/test_models.py
import pytest
from sqlalchemy import create_engine, inspect
from src.db.engine import get_engine
from src.db.models import Base, MarketSnapshot, ExternalSignal, Opportunity
from src.db.models import RiskProfileConfig, TradeDecision, Position


def test_all_tables_created():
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


def test_market_snapshot_columns():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    cols = {c["name"] for c in inspector.get_columns("market_snapshots")}
    assert {"id", "market_id", "condition_id", "token_yes", "token_no",
            "sport", "spread", "liquidity", "volume", "resolve_time",
            "created_at"}.issubset(cols)
```

**Step 2: Run test — expect FAIL**

```bash
pytest tests/db/test_models.py -v
```
Expected: `ModuleNotFoundError: No module named 'src.db'`

**Step 3: Create `src/db/models.py`**

```python
from datetime import datetime
from decimal import Decimal
from enum import Enum as PyEnum
import uuid

from sqlalchemy import (
    Column, String, Numeric, DateTime, Boolean, Integer,
    Float, Text, ForeignKey, Enum
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    market_id = Column(String(100), nullable=False, index=True)
    condition_id = Column(String(100), nullable=False)
    token_yes = Column(String(100), nullable=False)
    token_no = Column(String(100), nullable=False)
    sport = Column(String(50), nullable=False)
    spread = Column(Numeric(10, 6), nullable=False)
    liquidity = Column(Numeric(20, 6), nullable=False)
    volume = Column(Numeric(20, 6), nullable=False)
    resolve_time = Column(DateTime, nullable=False)
    raw_payload = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class GrokStatus(str, PyEnum):
    SUCCESS = "success"
    TIMEOUT = "timeout"
    ERROR = "error"


class ExternalSignal(Base):
    __tablename__ = "external_signals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    market_id = Column(String(100), nullable=False, index=True)
    grok_status = Column(Enum(GrokStatus), nullable=False)
    agreement_ratio = Column(Float, nullable=True)
    confidence_score = Column(Float, nullable=True)
    source_quality = Column(Float, nullable=True)
    raw_payload_ref = Column(String(500), nullable=True)  # S3 key
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Opportunity(Base):
    __tablename__ = "opportunities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    market_id = Column(String(100), nullable=False, index=True)
    side = Column(String(10), nullable=False)  # YES / NO
    implied_prob_market = Column(Float, nullable=False)
    implied_prob_grok = Column(Float, nullable=False)
    edge_score = Column(Float, nullable=False)
    final_confidence = Column(Float, nullable=False)
    rank = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class RiskProfileConfig(Base):
    __tablename__ = "risk_profile_configs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(50), unique=True, nullable=False)
    max_loss_day_pct = Column(Float, nullable=False)
    max_stake_trade_pct = Column(Float, nullable=False)
    max_open_positions = Column(Integer, nullable=False)
    kelly_fraction = Column(Float, nullable=False)
    kelly_cap_pct = Column(Float, nullable=False)


class TradeAction(str, PyEnum):
    ENTER = "ENTER"
    SKIP = "SKIP"
    EXIT = "EXIT"


class TradeDecision(Base):
    __tablename__ = "trade_decisions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    market_id = Column(String(100), nullable=False, index=True)
    action = Column(Enum(TradeAction), nullable=False)
    reasons = Column(Text, nullable=False)  # JSON list
    profile = Column(String(50), nullable=False)
    sizing_mode = Column(String(20), nullable=False)
    stake_usdc = Column(Numeric(20, 6), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class PositionState(str, PyEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    PENDING = "PENDING"


class Position(Base):
    __tablename__ = "positions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id = Column(String(200), nullable=True, unique=True)
    market_id = Column(String(100), nullable=False, index=True)
    entry_price = Column(Numeric(10, 6), nullable=False)
    size = Column(Numeric(20, 6), nullable=False)
    pnl_unrealized = Column(Numeric(20, 6), default=0)
    state = Column(Enum(PositionState), nullable=False, default=PositionState.PENDING)
    exit_reason = Column(String(100), nullable=True)
    opened_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    closed_at = Column(DateTime, nullable=True)
```

**Step 4: Create `src/db/engine.py`**

```python
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from src.config import settings


def get_engine():
    return create_engine(settings.database_url, pool_pre_ping=True)


def get_session_factory():
    engine = get_engine()
    return sessionmaker(bind=engine, expire_on_commit=False)
```

**Step 5: Run test — expect PASS**

```bash
pytest tests/db/test_models.py -v
```

**Step 6: Seed default risk profiles**

Create `src/db/seed.py`:

```python
from sqlalchemy.orm import Session
from src.db.models import RiskProfileConfig


PROFILES = [
    RiskProfileConfig(
        name="light",
        max_loss_day_pct=2.0,
        max_stake_trade_pct=1.0,
        max_open_positions=3,
        kelly_fraction=0.25,
        kelly_cap_pct=2.0,
    ),
    RiskProfileConfig(
        name="balanced",
        max_loss_day_pct=5.0,
        max_stake_trade_pct=3.0,
        max_open_positions=7,
        kelly_fraction=0.5,
        kelly_cap_pct=5.0,
    ),
    RiskProfileConfig(
        name="aggressive",
        max_loss_day_pct=10.0,
        max_stake_trade_pct=7.0,
        max_open_positions=15,
        kelly_fraction=0.75,
        kelly_cap_pct=10.0,
    ),
]


def seed_risk_profiles(session: Session) -> None:
    for profile in PROFILES:
        exists = session.query(RiskProfileConfig).filter_by(name=profile.name).first()
        if not exists:
            session.add(profile)
    session.commit()
```

**Step 7: Commit**

```bash
git add src/db/ tests/db/ alembic.ini alembic/
git commit -m "feat: database models and seed data for all core entities"
```

---

### Task 3: SQS event contracts (Pydantic schemas)

**Files:**
- Create: `src/events/schemas.py`
- Create: `tests/events/test_schemas.py`

**Step 1: Write failing test**

```python
# tests/events/test_schemas.py
import pytest
from datetime import datetime
from src.events.schemas import (
    MarketCandidateEvent, EnrichedSignalEvent,
    TradeDecisionEvent, ExecutionResultEvent
)


def test_market_candidate_event_serializes():
    event = MarketCandidateEvent(
        market_id="mkt-001",
        condition_id="cond-001",
        token_yes="0xYES",
        token_no="0xNO",
        sport="soccer",
        spread=0.02,
        liquidity=50000.0,
        volume=10000.0,
        resolve_time=datetime(2026, 4, 1),
        implied_prob_yes=0.65,
    )
    data = event.model_dump()
    assert data["market_id"] == "mkt-001"
    assert data["sport"] == "soccer"


def test_enriched_signal_event_rejects_bad_ratio():
    with pytest.raises(ValueError):
        EnrichedSignalEvent(
            market_id="mkt-001",
            grok_status="success",
            agreement_ratio=1.5,  # invalid: must be 0-1
            confidence_score=0.8,
            source_quality=0.7,
        )


def test_trade_decision_event_valid():
    event = TradeDecisionEvent(
        market_id="mkt-001",
        action="ENTER",
        side="YES",
        stake_usdc=50.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["agreement_ratio >= 0.60", "edge_score positive"],
    )
    assert event.action == "ENTER"
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/events/test_schemas.py -v
```

**Step 3: Create `src/events/schemas.py`**

```python
from datetime import datetime
from typing import Optional, List, Literal
from pydantic import BaseModel, Field, field_validator
import uuid


class MarketCandidateEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    condition_id: str
    token_yes: str
    token_no: str
    sport: str
    spread: float
    liquidity: float
    volume: float
    resolve_time: datetime
    implied_prob_yes: float
    created_at: datetime = Field(default_factory=datetime.utcnow)


class EnrichedSignalEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    grok_status: Literal["success", "timeout", "error"]
    agreement_ratio: Optional[float] = None
    confidence_score: Optional[float] = None
    source_quality: Optional[float] = None
    raw_payload_ref: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)

    @field_validator("agreement_ratio", "confidence_score", "source_quality")
    @classmethod
    def must_be_unit_interval(cls, v):
        if v is not None and not (0.0 <= v <= 1.0):
            raise ValueError("Must be between 0 and 1")
        return v


class TradeDecisionEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    action: Literal["ENTER", "SKIP", "EXIT"]
    side: Optional[Literal["YES", "NO"]] = None
    stake_usdc: Optional[float] = None
    profile: str
    sizing_mode: str
    reasons: List[str]
    created_at: datetime = Field(default_factory=datetime.utcnow)


class ExecutionResultEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market_id: str
    order_id: Optional[str] = None
    success: bool
    fill_price: Optional[float] = None
    fill_size: Optional[float] = None
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
```

**Step 4: Run — expect PASS**

```bash
pytest tests/events/test_schemas.py -v
```

**Step 5: Commit**

```bash
git add src/events/ tests/events/
git commit -m "feat: pydantic event contracts for all pipeline stages"
```

---

### Task 4: SQS messaging adapter

**Files:**
- Create: `src/messaging/sqs.py`
- Create: `tests/messaging/test_sqs.py`

**Step 1: Write failing test**

```python
# tests/messaging/test_sqs.py
import pytest
import json
from unittest.mock import MagicMock, patch
from src.messaging.sqs import SQSPublisher, SQSConsumer
from src.events.schemas import MarketCandidateEvent
from datetime import datetime


@pytest.fixture
def mock_sqs_client():
    client = MagicMock()
    client.send_message.return_value = {"MessageId": "msg-001"}
    return client


def test_publisher_sends_json(mock_sqs_client):
    publisher = SQSPublisher(client=mock_sqs_client, queue_url="https://sqs/test")
    event = MarketCandidateEvent(
        market_id="m1", condition_id="c1", token_yes="0xY", token_no="0xN",
        sport="nba", spread=0.01, liquidity=1000.0, volume=500.0,
        resolve_time=datetime(2026, 5, 1), implied_prob_yes=0.7,
    )
    publisher.publish(event)
    mock_sqs_client.send_message.assert_called_once()
    call_kwargs = mock_sqs_client.send_message.call_args[1]
    body = json.loads(call_kwargs["MessageBody"])
    assert body["market_id"] == "m1"


def test_publisher_raises_on_client_error(mock_sqs_client):
    from botocore.exceptions import ClientError
    mock_sqs_client.send_message.side_effect = ClientError(
        {"Error": {"Code": "QueueDoesNotExist", "Message": "Queue not found"}},
        "SendMessage"
    )
    publisher = SQSPublisher(client=mock_sqs_client, queue_url="https://sqs/bad")
    event = MarketCandidateEvent(
        market_id="m1", condition_id="c1", token_yes="0xY", token_no="0xN",
        sport="nba", spread=0.01, liquidity=1000.0, volume=500.0,
        resolve_time=datetime(2026, 5, 1), implied_prob_yes=0.7,
    )
    with pytest.raises(ClientError):
        publisher.publish(event)
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/messaging/test_sqs.py -v
```

**Step 3: Create `src/messaging/sqs.py`**

```python
import json
import boto3
from typing import Any
from pydantic import BaseModel
import structlog

logger = structlog.get_logger()


class SQSPublisher:
    def __init__(self, queue_url: str, client=None):
        self.queue_url = queue_url
        self.client = client or boto3.client("sqs")

    def publish(self, event: BaseModel) -> str:
        body = event.model_dump_json()
        response = self.client.send_message(
            QueueUrl=self.queue_url,
            MessageBody=body,
        )
        msg_id = response["MessageId"]
        logger.info("sqs.published", queue=self.queue_url, message_id=msg_id,
                    event_type=type(event).__name__)
        return msg_id


class SQSConsumer:
    def __init__(self, queue_url: str, client=None, max_messages: int = 10,
                 wait_seconds: int = 20):
        self.queue_url = queue_url
        self.client = client or boto3.client("sqs")
        self.max_messages = max_messages
        self.wait_seconds = wait_seconds

    def receive(self) -> list[dict]:
        response = self.client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=self.max_messages,
            WaitTimeSeconds=self.wait_seconds,
        )
        return response.get("Messages", [])

    def delete(self, receipt_handle: str) -> None:
        self.client.delete_message(
            QueueUrl=self.queue_url,
            ReceiptHandle=receipt_handle,
        )
```

**Step 4: Run — expect PASS**

```bash
pytest tests/messaging/ -v
```

**Step 5: Commit**

```bash
git add src/messaging/ tests/messaging/
git commit -m "feat: SQS publisher and consumer adapters"
```

---

## Phase 2 — Market Ingestion Service

### Task 5: Polymarket API client

**Files:**
- Create: `src/ingestion/polymarket_client.py`
- Create: `tests/ingestion/test_polymarket_client.py`

**Step 1: Write failing tests**

```python
# tests/ingestion/test_polymarket_client.py
import pytest
import respx
import httpx
from datetime import datetime
from src.ingestion.polymarket_client import PolymarketClient, PolymarketAPIError


GAMMA_BASE = "https://gamma-api.polymarket.com"
SAMPLE_MARKET = {
    "id": "mkt-001",
    "conditionId": "cond-001",
    "clobTokenIds": ["0xYES", "0xNO"],
    "tags": [{"id": "soccer"}],
    "spread": 0.02,
    "liquidity": 50000.0,
    "volume24hr": 10000.0,
    "endDate": "2026-04-01T00:00:00Z",
    "bestBid": 0.63,
    "bestAsk": 0.65,
}


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_success():
    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[SAMPLE_MARKET])
    )
    client = PolymarketClient()
    markets = await client.fetch_sports_markets()
    assert len(markets) == 1
    assert markets[0].market_id == "mkt-001"
    assert markets[0].sport == "soccer"
    assert markets[0].implied_prob_yes == pytest.approx(0.64, abs=0.01)


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_http_error():
    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(503)
    )
    client = PolymarketClient()
    with pytest.raises(PolymarketAPIError):
        await client.fetch_sports_markets()


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_filters_non_sports():
    non_sports = {**SAMPLE_MARKET, "tags": [{"id": "politics"}]}
    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[SAMPLE_MARKET, non_sports])
    )
    client = PolymarketClient()
    markets = await client.fetch_sports_markets()
    assert len(markets) == 1  # politics filtered out
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/ingestion/test_polymarket_client.py -v
```

**Step 3: Create `src/ingestion/polymarket_client.py`**

```python
import httpx
import structlog
from datetime import datetime
from typing import Optional
from src.events.schemas import MarketCandidateEvent

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
SPORTS_TAGS = {
    "soccer", "football", "basketball", "baseball", "hockey",
    "tennis", "mma", "boxing", "golf", "nba", "nfl", "nhl",
    "mlb", "cricket", "rugby",
}


class PolymarketAPIError(Exception):
    pass


class PolymarketClient:
    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{GAMMA_BASE}/markets", params={
                "active": True, "closed": False,
            })
            if response.status_code != 200:
                raise PolymarketAPIError(
                    f"Gamma API returned {response.status_code}: {response.text[:200]}"
                )
            raw_markets = response.json()

        results = []
        for m in raw_markets:
            tags = {t.get("id", "").lower() for t in m.get("tags", [])}
            if not tags.intersection(SPORTS_TAGS):
                continue
            try:
                event = self._parse_market(m)
                if event:
                    results.append(event)
            except Exception as e:
                logger.warning("ingestion.parse_error", market_id=m.get("id"), error=str(e))

        logger.info("ingestion.fetched", count=len(results))
        return results

    def _parse_market(self, m: dict) -> Optional[MarketCandidateEvent]:
        tokens = m.get("clobTokenIds", [])
        if len(tokens) < 2:
            return None

        bid = float(m.get("bestBid", 0))
        ask = float(m.get("bestAsk", 1))
        implied_prob_yes = (bid + ask) / 2

        sport = next(
            (t["id"].lower() for t in m.get("tags", [])
             if t.get("id", "").lower() in SPORTS_TAGS),
            "unknown"
        )

        return MarketCandidateEvent(
            market_id=str(m["id"]),
            condition_id=str(m.get("conditionId", "")),
            token_yes=tokens[0],
            token_no=tokens[1],
            sport=sport,
            spread=float(m.get("spread", 0)),
            liquidity=float(m.get("liquidity", 0)),
            volume=float(m.get("volume24hr", 0)),
            resolve_time=datetime.fromisoformat(
                m["endDate"].replace("Z", "+00:00")
            ),
            implied_prob_yes=implied_prob_yes,
        )
```

**Step 4: Run — expect PASS**

```bash
pytest tests/ingestion/test_polymarket_client.py -v
```

**Step 5: Create ingestion worker**

Create `src/ingestion/worker.py`:

```python
import asyncio
import structlog
from src.ingestion.polymarket_client import PolymarketClient, PolymarketAPIError
from src.messaging.sqs import SQSPublisher
from src.config import settings

logger = structlog.get_logger()


async def run_ingestion_cycle(publisher: SQSPublisher) -> int:
    client = PolymarketClient()
    try:
        markets = await client.fetch_sports_markets()
    except PolymarketAPIError as e:
        logger.error("ingestion.api_error", error=str(e))
        return 0

    for market in markets:
        publisher.publish(market)

    logger.info("ingestion.cycle_complete", published=len(markets))
    return len(markets)


async def main():
    publisher = SQSPublisher(queue_url=settings.sqs_market_candidates_url)
    while True:
        await run_ingestion_cycle(publisher)
        await asyncio.sleep(300)  # every 5 minutes
```

**Step 6: Commit**

```bash
git add src/ingestion/ tests/ingestion/
git commit -m "feat: Polymarket market ingestion with sports filtering"
```

---

## Phase 3 — Signal Enrichment Service (Grok)

### Task 6: Grok API adapter — strict fail-closed

**Files:**
- Create: `src/enrichment/grok_client.py`
- Create: `tests/enrichment/test_grok_client.py`

**Step 1: Write failing tests**

```python
# tests/enrichment/test_grok_client.py
import pytest
import respx
import httpx
from src.enrichment.grok_client import GrokClient, GrokSignal, GrokEnrichmentError


GROK_BASE = "https://api.x.ai"


def make_grok_response(agreement=0.72, confidence=0.80, quality=0.85):
    return {
        "choices": [{
            "message": {
                "content": f'{{"agreement_ratio": {agreement}, "confidence_score": {confidence}, "source_quality": {quality}}}'
            }
        }]
    }


@respx.mock
@pytest.mark.asyncio
async def test_grok_returns_signal_on_success():
    respx.post(f"{GROK_BASE}/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=make_grok_response())
    )
    client = GrokClient(api_key="test-key", base_url=GROK_BASE)
    signal = await client.enrich(market_id="mkt-001", market_description="Will Team A win?")
    assert signal.agreement_ratio == pytest.approx(0.72)
    assert signal.confidence_score == pytest.approx(0.80)
    assert signal.grok_status == "success"


@respx.mock
@pytest.mark.asyncio
async def test_grok_raises_on_timeout():
    respx.post(f"{GROK_BASE}/v1/chat/completions").mock(
        side_effect=httpx.TimeoutException("timeout")
    )
    client = GrokClient(api_key="test-key", base_url=GROK_BASE, timeout=1.0)
    with pytest.raises(GrokEnrichmentError, match="timeout"):
        await client.enrich(market_id="mkt-001", market_description="Will Team A win?")


@respx.mock
@pytest.mark.asyncio
async def test_grok_raises_on_bad_json():
    respx.post(f"{GROK_BASE}/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={
            "choices": [{"message": {"content": "not valid json {"}}]
        })
    )
    client = GrokClient(api_key="test-key", base_url=GROK_BASE)
    with pytest.raises(GrokEnrichmentError, match="parse"):
        await client.enrich(market_id="mkt-001", market_description="desc")


@respx.mock
@pytest.mark.asyncio
async def test_grok_raises_on_http_error():
    respx.post(f"{GROK_BASE}/v1/chat/completions").mock(
        return_value=httpx.Response(429, text="rate limit")
    )
    client = GrokClient(api_key="test-key", base_url=GROK_BASE)
    with pytest.raises(GrokEnrichmentError):
        await client.enrich(market_id="mkt-001", market_description="desc")
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/enrichment/test_grok_client.py -v
```

**Step 3: Create `src/enrichment/grok_client.py`**

```python
import json
import httpx
import structlog
from dataclasses import dataclass
from typing import Literal

logger = structlog.get_logger()

ENRICHMENT_PROMPT = """You are a sports betting signal extractor.
Given the market description below, search your knowledge of recent news,
team performance, and public sentiment.

Return ONLY valid JSON with these exact keys:
- agreement_ratio: float 0-1 (how much sources agree on outcome)
- confidence_score: float 0-1 (overall signal confidence)
- source_quality: float 0-1 (quality/recency of available data)

Market: {market_description}"""


class GrokEnrichmentError(Exception):
    pass


@dataclass
class GrokSignal:
    market_id: str
    grok_status: Literal["success", "timeout", "error"]
    agreement_ratio: float | None = None
    confidence_score: float | None = None
    source_quality: float | None = None


class GrokClient:
    def __init__(self, api_key: str, base_url: str = "https://api.x.ai",
                 timeout: float = 15.0):
        self.api_key = api_key
        self.base_url = base_url
        self.timeout = timeout

    async def enrich(self, market_id: str, market_description: str) -> GrokSignal:
        prompt = ENRICHMENT_PROMPT.format(market_description=market_description)
        payload = {
            "model": "grok-3",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/v1/chat/completions",
                    json=payload,
                    headers=headers,
                )
        except httpx.TimeoutException as e:
            logger.warning("grok.timeout", market_id=market_id)
            raise GrokEnrichmentError(f"Grok timeout: {e}") from e
        except httpx.HTTPError as e:
            raise GrokEnrichmentError(f"Grok HTTP error: {e}") from e

        if response.status_code != 200:
            raise GrokEnrichmentError(
                f"Grok API {response.status_code}: {response.text[:200]}"
            )

        try:
            content = response.json()["choices"][0]["message"]["content"]
            data = json.loads(content)
        except (KeyError, json.JSONDecodeError) as e:
            raise GrokEnrichmentError(f"Grok parse error: {e}") from e

        return GrokSignal(
            market_id=market_id,
            grok_status="success",
            agreement_ratio=float(data["agreement_ratio"]),
            confidence_score=float(data["confidence_score"]),
            source_quality=float(data["source_quality"]),
        )
```

**Step 4: Run — expect PASS**

```bash
pytest tests/enrichment/test_grok_client.py -v
```

**Step 5: Create enrichment worker**

Create `src/enrichment/worker.py`:

```python
import asyncio
import json
import structlog
from src.enrichment.grok_client import GrokClient, GrokEnrichmentError
from src.events.schemas import MarketCandidateEvent, EnrichedSignalEvent
from src.messaging.sqs import SQSPublisher, SQSConsumer
from src.config import settings

logger = structlog.get_logger()


async def process_candidate(
    candidate: MarketCandidateEvent,
    grok: GrokClient,
    publisher: SQSPublisher,
) -> None:
    description = f"Sport: {candidate.sport}. Market ID: {candidate.market_id}. Resolve: {candidate.resolve_time}."
    try:
        signal = await grok.enrich(candidate.market_id, description)
        event = EnrichedSignalEvent(
            market_id=candidate.market_id,
            grok_status=signal.grok_status,
            agreement_ratio=signal.agreement_ratio,
            confidence_score=signal.confidence_score,
            source_quality=signal.source_quality,
        )
    except GrokEnrichmentError as e:
        logger.error("enrichment.failed", market_id=candidate.market_id, error=str(e))
        event = EnrichedSignalEvent(
            market_id=candidate.market_id,
            grok_status="error",
        )

    publisher.publish(event)
```

**Step 6: Commit**

```bash
git add src/enrichment/ tests/enrichment/
git commit -m "feat: Grok enrichment adapter with strict fail-closed error handling"
```

---

## Phase 4 — Scoring and Risk Service

### Task 7: Confidence scoring engine

**Files:**
- Create: `src/scoring/engine.py`
- Create: `tests/scoring/test_engine.py`

**Step 1: Write failing tests**

```python
# tests/scoring/test_engine.py
import pytest
from src.scoring.engine import ScoringEngine, OpportunityScore


def test_edge_score_calculation():
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.60,
        implied_prob_grok=0.75,
        agreement_ratio=0.72,
        source_quality=0.85,
        signal_stability=0.80,
        liquidity=100_000,
    )
    assert score.edge_score == pytest.approx(0.15, abs=0.001)


def test_final_confidence_weighted_sum():
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.60,
        implied_prob_grok=0.75,
        agreement_ratio=0.80,
        source_quality=0.90,
        signal_stability=0.85,
        liquidity=200_000,
    )
    assert 0.0 <= score.final_confidence <= 1.0
    # High inputs should yield high confidence
    assert score.final_confidence > 0.75


def test_agreement_ratio_gate_blocks():
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.60,
        implied_prob_grok=0.80,
        agreement_ratio=0.55,  # below 0.60 gate
        source_quality=0.90,
        signal_stability=0.85,
        liquidity=200_000,
    )
    assert score.passes_gate is False


def test_agreement_ratio_gate_passes():
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.55,
        implied_prob_grok=0.72,
        agreement_ratio=0.65,
        source_quality=0.80,
        signal_stability=0.75,
        liquidity=50_000,
    )
    assert score.passes_gate is True


def test_low_liquidity_penalizes_confidence():
    engine = ScoringEngine()
    score_high_liq = engine.compute("m", 0.55, 0.72, 0.70, 0.80, 0.75, 500_000)
    score_low_liq = engine.compute("m", 0.55, 0.72, 0.70, 0.80, 0.75, 500)
    assert score_high_liq.final_confidence > score_low_liq.final_confidence
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/scoring/test_engine.py -v
```

**Step 3: Create `src/scoring/engine.py`**

```python
import math
from dataclasses import dataclass


AGREEMENT_GATE = 0.60

# Weights for final_confidence — must sum to 1.0
W_AGREEMENT = 0.35
W_SOURCE_QUALITY = 0.25
W_SIGNAL_STABILITY = 0.25
W_LIQUIDITY_QUALITY = 0.15

# Liquidity sigmoid midpoint (USDC)
LIQUIDITY_MIDPOINT = 50_000


@dataclass
class OpportunityScore:
    market_id: str
    edge_score: float
    final_confidence: float
    passes_gate: bool
    side: str  # "YES" if grok > market, else "NO"


def _liquidity_quality(liquidity: float) -> float:
    """Sigmoid-normalised liquidity score in [0, 1]."""
    x = liquidity / LIQUIDITY_MIDPOINT
    return 1 / (1 + math.exp(-3 * (x - 1)))


class ScoringEngine:
    def compute(
        self,
        market_id: str,
        implied_prob_market: float,
        implied_prob_grok: float,
        agreement_ratio: float,
        source_quality: float,
        signal_stability: float,
        liquidity: float,
    ) -> OpportunityScore:
        edge_score = implied_prob_grok - implied_prob_market
        liq_quality = _liquidity_quality(liquidity)

        final_confidence = (
            W_AGREEMENT * agreement_ratio
            + W_SOURCE_QUALITY * source_quality
            + W_SIGNAL_STABILITY * signal_stability
            + W_LIQUIDITY_QUALITY * liq_quality
        )

        passes_gate = agreement_ratio >= AGREEMENT_GATE

        return OpportunityScore(
            market_id=market_id,
            edge_score=edge_score,
            final_confidence=final_confidence,
            passes_gate=passes_gate,
            side="YES" if edge_score >= 0 else "NO",
        )
```

**Step 4: Run — expect PASS**

```bash
pytest tests/scoring/test_engine.py -v
```

**Step 5: Commit**

```bash
git add src/scoring/ tests/scoring/
git commit -m "feat: confidence scoring engine with gate and liquidity quality"
```

---

### Task 8: Risk gate and position sizing

**Files:**
- Create: `src/risk/gate.py`
- Create: `src/risk/sizing.py`
- Create: `tests/risk/test_gate.py`
- Create: `tests/risk/test_sizing.py`

**Step 1: Write failing tests**

```python
# tests/risk/test_gate.py
import pytest
from src.risk.gate import RiskGate, RiskGateResult
from src.db.models import RiskProfileConfig

AGGRESSIVE_PROFILE = RiskProfileConfig(
    name="aggressive",
    max_loss_day_pct=10.0,
    max_stake_trade_pct=7.0,
    max_open_positions=15,
    kelly_fraction=0.75,
    kelly_cap_pct=10.0,
)


def test_gate_passes_when_within_limits():
    gate = RiskGate()
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=5,
        daily_loss_pct=2.0,
        spread=0.02,
        liquidity=50_000,
    )
    assert result.approved is True


def test_gate_rejects_when_max_positions_reached():
    gate = RiskGate()
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=15,  # at max
        daily_loss_pct=2.0,
        spread=0.02,
        liquidity=50_000,
    )
    assert result.approved is False
    assert "max_open_positions" in result.rejection_reason


def test_gate_rejects_when_daily_loss_exceeded():
    gate = RiskGate()
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=3,
        daily_loss_pct=11.0,  # above 10% cap
        spread=0.02,
        liquidity=50_000,
    )
    assert result.approved is False
    assert "daily_loss" in result.rejection_reason


def test_gate_rejects_high_spread():
    gate = RiskGate(max_spread=0.05)
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=3,
        daily_loss_pct=2.0,
        spread=0.10,  # too wide
        liquidity=50_000,
    )
    assert result.approved is False
    assert "spread" in result.rejection_reason
```

```python
# tests/risk/test_sizing.py
import pytest
from src.risk.sizing import PositionSizer


def test_percent_mode_basic():
    sizer = PositionSizer()
    stake = sizer.compute_percent(
        bankroll=10_000.0,
        stake_pct=3.0,
        min_stake=5.0,
        max_stake=500.0,
    )
    assert stake == pytest.approx(300.0)


def test_percent_mode_clamped_to_max():
    sizer = PositionSizer()
    stake = sizer.compute_percent(
        bankroll=100_000.0,
        stake_pct=3.0,
        min_stake=5.0,
        max_stake=200.0,
    )
    assert stake == 200.0


def test_kelly_mode_basic():
    sizer = PositionSizer()
    # Kelly = (bp - q) / b  where b=odds-1, p=win_prob, q=1-p
    stake = sizer.compute_kelly(
        bankroll=10_000.0,
        win_prob=0.65,
        odds=2.0,      # decimal odds
        kelly_fraction=0.5,
        kelly_cap_pct=5.0,
    )
    assert stake > 0
    assert stake <= 10_000.0 * 0.05  # capped at 5%


def test_kelly_mode_negative_edge_returns_zero():
    sizer = PositionSizer()
    stake = sizer.compute_kelly(
        bankroll=10_000.0,
        win_prob=0.30,  # terrible edge
        odds=1.5,
        kelly_fraction=0.5,
        kelly_cap_pct=5.0,
    )
    assert stake == 0.0
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/risk/ -v
```

**Step 3: Create `src/risk/gate.py`**

```python
from dataclasses import dataclass, field
from src.db.models import RiskProfileConfig


@dataclass
class RiskGateResult:
    approved: bool
    rejection_reason: str = ""


class RiskGate:
    def __init__(self, max_spread: float = 0.05, min_liquidity: float = 10_000):
        self.max_spread = max_spread
        self.min_liquidity = min_liquidity

    def evaluate(
        self,
        profile: RiskProfileConfig,
        current_open_positions: int,
        daily_loss_pct: float,
        spread: float,
        liquidity: float,
    ) -> RiskGateResult:
        if current_open_positions >= profile.max_open_positions:
            return RiskGateResult(False, f"max_open_positions={profile.max_open_positions} reached")
        if daily_loss_pct >= profile.max_loss_day_pct:
            return RiskGateResult(False, f"daily_loss={daily_loss_pct:.1f}% >= cap {profile.max_loss_day_pct}%")
        if spread > self.max_spread:
            return RiskGateResult(False, f"spread={spread:.4f} > max {self.max_spread}")
        if liquidity < self.min_liquidity:
            return RiskGateResult(False, f"liquidity={liquidity:.0f} < min {self.min_liquidity}")
        return RiskGateResult(True)
```

**Step 4: Create `src/risk/sizing.py`**

```python
class PositionSizer:
    def compute_percent(
        self,
        bankroll: float,
        stake_pct: float,
        min_stake: float,
        max_stake: float,
    ) -> float:
        raw = bankroll * (stake_pct / 100.0)
        return float(max(min_stake, min(max_stake, raw)))

    def compute_kelly(
        self,
        bankroll: float,
        win_prob: float,
        odds: float,       # decimal odds (e.g. 2.0 = evens)
        kelly_fraction: float,
        kelly_cap_pct: float,
    ) -> float:
        b = odds - 1  # net odds
        q = 1 - win_prob
        full_kelly = (b * win_prob - q) / b if b > 0 else 0.0
        if full_kelly <= 0:
            return 0.0
        fractional = full_kelly * kelly_fraction
        cap = bankroll * (kelly_cap_pct / 100.0)
        return float(min(bankroll * fractional, cap))
```

**Step 5: Run — expect PASS**

```bash
pytest tests/risk/ -v
```

**Step 6: Commit**

```bash
git add src/risk/ tests/risk/
git commit -m "feat: risk gate and Kelly/percent position sizing"
```

---

## Phase 5 — Execution and Position Manager

### Task 9: Polymarket CLOB order execution

**Files:**
- Create: `src/execution/clob_client.py`
- Create: `tests/execution/test_clob_client.py`

**Step 1: Write failing tests**

```python
# tests/execution/test_clob_client.py
import pytest
import respx
import httpx
from src.execution.clob_client import CLOBClient, OrderResult, CLOBError


CLOB_BASE = "https://clob.polymarket.com"


@respx.mock
@pytest.mark.asyncio
async def test_place_order_success():
    respx.post(f"{CLOB_BASE}/order").mock(
        return_value=httpx.Response(200, json={
            "orderID": "ord-001",
            "status": "MATCHED",
            "fillPrice": 0.65,
            "fillSize": 100.0,
        })
    )
    client = CLOBClient(
        host=CLOB_BASE,
        api_key="k", api_secret="s", api_passphrase="p",
        private_key="0xdead", funder="0xfund", chain_id=137,
        dry_run=False,
    )
    result = await client.place_market_order(
        token_id="0xYES", side="BUY", size_usdc=65.0
    )
    assert result.order_id == "ord-001"
    assert result.success is True
    assert result.fill_price == pytest.approx(0.65)


@pytest.mark.asyncio
async def test_place_order_dry_run_does_not_call_api():
    client = CLOBClient(
        host=CLOB_BASE,
        api_key="k", api_secret="s", api_passphrase="p",
        private_key="0xdead", funder="0xfund", chain_id=137,
        dry_run=True,
    )
    result = await client.place_market_order(
        token_id="0xYES", side="BUY", size_usdc=65.0
    )
    assert result.success is True
    assert result.order_id.startswith("dry-run-")


@respx.mock
@pytest.mark.asyncio
async def test_place_order_api_error_raises():
    respx.post(f"{CLOB_BASE}/order").mock(
        return_value=httpx.Response(401, json={"error": "unauthorized"})
    )
    client = CLOBClient(
        host=CLOB_BASE,
        api_key="k", api_secret="s", api_passphrase="p",
        private_key="0xdead", funder="0xfund", chain_id=137,
        dry_run=False,
    )
    with pytest.raises(CLOBError):
        await client.place_market_order(token_id="0xYES", side="BUY", size_usdc=65.0)
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/execution/test_clob_client.py -v
```

**Step 3: Create `src/execution/clob_client.py`**

```python
import uuid
import hmac
import hashlib
import time
import json
import httpx
import structlog
from dataclasses import dataclass

logger = structlog.get_logger()


class CLOBError(Exception):
    pass


@dataclass
class OrderResult:
    order_id: str
    success: bool
    fill_price: float | None = None
    fill_size: float | None = None
    error: str | None = None


class CLOBClient:
    def __init__(
        self,
        host: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        private_key: str,
        funder: str,
        chain_id: int,
        dry_run: bool = True,
        timeout: float = 10.0,
    ):
        self.host = host
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_passphrase = api_passphrase
        self.private_key = private_key
        self.funder = funder
        self.chain_id = chain_id
        self.dry_run = dry_run
        self.timeout = timeout

    def _sign(self, method: str, path: str, body: str = "") -> dict:
        ts = str(int(time.time() * 1000))
        msg = ts + method.upper() + path + body
        sig = hmac.new(
            self.api_secret.encode(), msg.encode(), hashlib.sha256
        ).hexdigest()
        return {
            "POLY-API-KEY": self.api_key,
            "POLY-SIGNATURE": sig,
            "POLY-TIMESTAMP": ts,
            "POLY-PASSPHRASE": self.api_passphrase,
        }

    async def place_market_order(
        self, token_id: str, side: str, size_usdc: float
    ) -> OrderResult:
        if self.dry_run:
            logger.info("clob.dry_run_order", token_id=token_id, side=side, size=size_usdc)
            return OrderResult(
                order_id=f"dry-run-{uuid.uuid4()}",
                success=True,
                fill_price=None,
                fill_size=size_usdc,
            )

        payload = {
            "tokenID": token_id,
            "side": side,
            "size": size_usdc,
            "orderType": "MARKET",
            "funderAddress": self.funder,
        }
        body_str = json.dumps(payload)
        headers = self._sign("POST", "/order", body_str)
        headers["Content-Type"] = "application/json"

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.host}/order",
                content=body_str,
                headers=headers,
            )

        if response.status_code != 200:
            raise CLOBError(
                f"CLOB order failed {response.status_code}: {response.text[:300]}"
            )

        data = response.json()
        return OrderResult(
            order_id=data["orderID"],
            success=True,
            fill_price=data.get("fillPrice"),
            fill_size=data.get("fillSize"),
        )
```

**Step 4: Run — expect PASS**

```bash
pytest tests/execution/test_clob_client.py -v
```

**Step 5: Commit**

```bash
git add src/execution/ tests/execution/
git commit -m "feat: CLOB order execution with dry-run and HMAC signing"
```

---

### Task 10: Position lifecycle manager

**Files:**
- Create: `src/execution/position_manager.py`
- Create: `tests/execution/test_position_manager.py`

**Step 1: Write failing tests**

```python
# tests/execution/test_position_manager.py
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from src.execution.position_manager import PositionManager, ExitReason


def make_open_position(resolve_time_offset_hours=48, pnl=0.0):
    pos = MagicMock()
    pos.state = "OPEN"
    pos.entry_price = 0.60
    pos.size = 100.0
    pos.pnl_unrealized = pnl
    pos.resolve_time = datetime.now(timezone.utc) + timedelta(hours=resolve_time_offset_hours)
    return pos


def test_time_exit_triggers_near_resolve():
    mgr = PositionManager(resolve_buffer_hours=2)
    pos = make_open_position(resolve_time_offset_hours=1)  # 1hr to resolve
    reason = mgr.should_exit(pos, current_price=0.65, profit_target_pct=20.0)
    assert reason == ExitReason.TIME_EXIT


def test_profit_exit_triggers_at_target():
    mgr = PositionManager(resolve_buffer_hours=2)
    pos = make_open_position(resolve_time_offset_hours=48)
    pos.entry_price = 0.50
    reason = mgr.should_exit(pos, current_price=0.65, profit_target_pct=20.0)
    assert reason == ExitReason.PROFIT_EXIT


def test_no_exit_when_neither_triggered():
    mgr = PositionManager(resolve_buffer_hours=2)
    pos = make_open_position(resolve_time_offset_hours=48)
    pos.entry_price = 0.60
    reason = mgr.should_exit(pos, current_price=0.62, profit_target_pct=20.0)
    assert reason is None
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/execution/test_position_manager.py -v
```

**Step 3: Create `src/execution/position_manager.py`**

```python
from datetime import datetime, timezone
from enum import Enum


class ExitReason(str, Enum):
    TIME_EXIT = "TIME_EXIT"
    PROFIT_EXIT = "PROFIT_EXIT"
    SAFETY_EXIT = "SAFETY_EXIT"


class PositionManager:
    def __init__(self, resolve_buffer_hours: float = 2.0):
        self.resolve_buffer_hours = resolve_buffer_hours

    def should_exit(self, position, current_price: float, profit_target_pct: float) -> ExitReason | None:
        now = datetime.now(timezone.utc)
        resolve_time = position.resolve_time
        if resolve_time.tzinfo is None:
            resolve_time = resolve_time.replace(tzinfo=timezone.utc)

        hours_to_resolve = (resolve_time - now).total_seconds() / 3600
        if hours_to_resolve <= self.resolve_buffer_hours:
            return ExitReason.TIME_EXIT

        if position.entry_price > 0:
            gain_pct = (current_price - position.entry_price) / position.entry_price * 100
            if gain_pct >= profit_target_pct:
                return ExitReason.PROFIT_EXIT

        return None
```

**Step 4: Run — expect PASS**

```bash
pytest tests/execution/test_position_manager.py -v
```

**Step 5: Commit**

```bash
git add src/execution/position_manager.py tests/execution/test_position_manager.py
git commit -m "feat: position lifecycle manager with time and profit exits"
```

---

## Phase 6 — Pipeline Orchestration

### Task 11: Decision engine (wires scoring + risk + sizing)

**Files:**
- Create: `src/pipeline/decision_engine.py`
- Create: `tests/pipeline/test_decision_engine.py`

**Step 1: Write failing tests**

```python
# tests/pipeline/test_decision_engine.py
import pytest
from unittest.mock import MagicMock
from src.pipeline.decision_engine import DecisionEngine
from src.events.schemas import MarketCandidateEvent, EnrichedSignalEvent, TradeDecisionEvent
from src.db.models import RiskProfileConfig
from datetime import datetime


PROFILE = RiskProfileConfig(
    name="balanced",
    max_loss_day_pct=5.0,
    max_stake_trade_pct=3.0,
    max_open_positions=7,
    kelly_fraction=0.5,
    kelly_cap_pct=5.0,
)


def make_candidate(market_id="m1", implied_prob_yes=0.55, liquidity=50_000):
    return MarketCandidateEvent(
        market_id=market_id, condition_id="c1",
        token_yes="0xY", token_no="0xN", sport="nba",
        spread=0.02, liquidity=liquidity, volume=10_000,
        resolve_time=datetime(2026, 6, 1), implied_prob_yes=implied_prob_yes,
    )


def make_signal(agreement=0.72, confidence=0.80, quality=0.85, status="success"):
    return EnrichedSignalEvent(
        market_id="m1", grok_status=status,
        agreement_ratio=agreement, confidence_score=confidence,
        source_quality=quality,
    )


def test_enter_decision_when_all_gates_pass():
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.55),
        signal=make_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "ENTER"
    assert decision.stake_usdc is not None
    assert decision.stake_usdc > 0


def test_skip_when_grok_failed():
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    signal = make_signal(status="error")
    signal.agreement_ratio = None
    signal.confidence_score = None
    decision = engine.decide(
        candidate=make_candidate(),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "SKIP"
    assert any("grok" in r.lower() for r in decision.reasons)


def test_skip_when_agreement_below_gate():
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(),
        signal=make_signal(agreement=0.50),
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "SKIP"


def test_skip_when_risk_gate_rejects():
    engine = DecisionEngine(bankroll=10_000, open_positions=7, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(),
        signal=make_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "SKIP"
    assert any("max_open_positions" in r for r in decision.reasons)
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/pipeline/test_decision_engine.py -v
```

**Step 3: Create `src/pipeline/decision_engine.py`**

```python
import structlog
from src.events.schemas import MarketCandidateEvent, EnrichedSignalEvent, TradeDecisionEvent
from src.db.models import RiskProfileConfig
from src.scoring.engine import ScoringEngine
from src.risk.gate import RiskGate
from src.risk.sizing import PositionSizer

logger = structlog.get_logger()


class DecisionEngine:
    def __init__(self, bankroll: float, open_positions: int, daily_loss_pct: float):
        self.bankroll = bankroll
        self.open_positions = open_positions
        self.daily_loss_pct = daily_loss_pct
        self._scorer = ScoringEngine()
        self._gate = RiskGate()
        self._sizer = PositionSizer()

    def decide(
        self,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        profile: RiskProfileConfig,
        sizing_mode: str,
    ) -> TradeDecisionEvent:
        reasons = []

        # Gate 1: Grok must succeed
        if signal.grok_status != "success" or signal.agreement_ratio is None:
            reasons.append("grok signal unavailable or failed")
            return self._skip(candidate.market_id, profile, reasons)

        # Gate 2: Scoring
        score = self._scorer.compute(
            market_id=candidate.market_id,
            implied_prob_market=candidate.implied_prob_yes,
            implied_prob_grok=signal.confidence_score or 0.5,
            agreement_ratio=signal.agreement_ratio,
            source_quality=signal.source_quality or 0.5,
            signal_stability=signal.agreement_ratio,  # proxy
            liquidity=candidate.liquidity,
        )

        if not score.passes_gate:
            reasons.append(f"agreement_ratio={signal.agreement_ratio:.2f} < 0.60 gate")
            return self._skip(candidate.market_id, profile, reasons)

        # Gate 3: Risk
        risk_result = self._gate.evaluate(
            profile=profile,
            current_open_positions=self.open_positions,
            daily_loss_pct=self.daily_loss_pct,
            spread=candidate.spread,
            liquidity=candidate.liquidity,
        )
        if not risk_result.approved:
            reasons.append(risk_result.rejection_reason)
            return self._skip(candidate.market_id, profile, reasons)

        # Sizing
        if sizing_mode == "kelly":
            odds = 1 / candidate.implied_prob_yes if candidate.implied_prob_yes > 0 else 2.0
            stake = self._sizer.compute_kelly(
                bankroll=self.bankroll,
                win_prob=signal.confidence_score or 0.5,
                odds=odds,
                kelly_fraction=profile.kelly_fraction,
                kelly_cap_pct=profile.kelly_cap_pct,
            )
        else:
            stake = self._sizer.compute_percent(
                bankroll=self.bankroll,
                stake_pct=profile.max_stake_trade_pct,
                min_stake=5.0,
                max_stake=self.bankroll * profile.max_stake_trade_pct / 100,
            )

        if stake <= 0:
            reasons.append("computed stake is zero — negative edge")
            return self._skip(candidate.market_id, profile, reasons)

        reasons.append(f"edge_score={score.edge_score:.3f}, confidence={score.final_confidence:.3f}")
        return TradeDecisionEvent(
            market_id=candidate.market_id,
            action="ENTER",
            side=score.side,
            stake_usdc=stake,
            profile=profile.name,
            sizing_mode=sizing_mode,
            reasons=reasons,
        )

    def _skip(self, market_id: str, profile: RiskProfileConfig, reasons: list) -> TradeDecisionEvent:
        return TradeDecisionEvent(
            market_id=market_id,
            action="SKIP",
            profile=profile.name,
            sizing_mode="none",
            reasons=reasons,
        )
```

**Step 4: Run — expect PASS**

```bash
pytest tests/pipeline/test_decision_engine.py -v
```

**Step 5: Commit**

```bash
git add src/pipeline/ tests/pipeline/
git commit -m "feat: decision engine wiring scoring, risk gate, and position sizing"
```

---

## Phase 7 — Control Plane and Circuit Breakers

### Task 12: Circuit breaker and kill switch

**Files:**
- Create: `src/control/circuit_breaker.py`
- Create: `src/control/kill_switch.py`
- Create: `tests/control/test_circuit_breaker.py`

**Step 1: Write failing tests**

```python
# tests/control/test_circuit_breaker.py
import pytest
from src.control.circuit_breaker import CircuitBreaker, CircuitState


def test_circuit_opens_after_threshold():
    cb = CircuitBreaker(failure_threshold=3, recovery_seconds=60)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CircuitState.CLOSED
    cb.record_failure()
    assert cb.state == CircuitState.OPEN


def test_circuit_closed_allows_entry():
    cb = CircuitBreaker(failure_threshold=3)
    assert cb.allows_entry() is True


def test_circuit_open_blocks_entry():
    cb = CircuitBreaker(failure_threshold=1)
    cb.record_failure()
    assert cb.allows_entry() is False


def test_success_resets_failure_count():
    cb = CircuitBreaker(failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    cb.record_success()
    # After success, failure count resets
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CircuitState.CLOSED  # not yet at threshold
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/control/test_circuit_breaker.py -v
```

**Step 3: Create `src/control/circuit_breaker.py`**

```python
import time
from enum import Enum
import structlog

logger = structlog.get_logger()


class CircuitState(str, Enum):
    CLOSED = "CLOSED"    # normal
    OPEN = "OPEN"        # blocking
    HALF_OPEN = "HALF_OPEN"


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 5, recovery_seconds: float = 300):
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self._failures = 0
        self._opened_at: float | None = None
        self.state = CircuitState.CLOSED

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self.state = CircuitState.OPEN
            self._opened_at = time.monotonic()
            logger.warning("circuit_breaker.opened", failures=self._failures)

    def record_success(self) -> None:
        self._failures = 0
        if self.state != CircuitState.CLOSED:
            self.state = CircuitState.CLOSED
            logger.info("circuit_breaker.closed")

    def allows_entry(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            elapsed = time.monotonic() - (self._opened_at or 0)
            if elapsed >= self.recovery_seconds:
                self.state = CircuitState.HALF_OPEN
                logger.info("circuit_breaker.half_open")
                return True
            return False
        return True  # HALF_OPEN: allow one probe
```

**Step 4: Create `src/control/kill_switch.py`**

```python
import boto3
import json
import structlog
from src.config import settings

logger = structlog.get_logger()

KILL_SWITCH_KEY = f"{settings.aws_secrets_manager_prefix}/kill-switch"


class KillSwitch:
    """Reads kill switch state from SSM Parameter Store or env."""

    def __init__(self, enabled: bool = False):
        self._forced = enabled

    def is_active(self) -> bool:
        if self._forced:
            return True
        try:
            ssm = boto3.client("ssm", region_name=settings.aws_region)
            resp = ssm.get_parameter(Name=KILL_SWITCH_KEY)
            val = resp["Parameter"]["Value"].strip().lower()
            return val == "true"
        except Exception:
            return False  # fail open for kill switch (don't block by default)

    def activate(self) -> None:
        self._forced = True
        logger.critical("kill_switch.activated")
```

**Step 5: Run — expect PASS**

```bash
pytest tests/control/ -v
```

**Step 6: Commit**

```bash
git add src/control/ tests/control/
git commit -m "feat: circuit breaker and kill switch control plane"
```

---

## Phase 8 — Observability

### Task 13: Structured logging and CloudWatch metrics

**Files:**
- Create: `src/observability/logging_setup.py`
- Create: `src/observability/metrics.py`
- Create: `tests/observability/test_metrics.py`

**Step 1: Write failing test**

```python
# tests/observability/test_metrics.py
import pytest
from unittest.mock import MagicMock, patch
from src.observability.metrics import MetricsPublisher


def test_publish_decision_throughput():
    mock_cw = MagicMock()
    publisher = MetricsPublisher(client=mock_cw, namespace="PolymarketBot/Test")
    publisher.record_decision(action="ENTER")
    mock_cw.put_metric_data.assert_called_once()
    call_args = mock_cw.put_metric_data.call_args[1]
    assert call_args["Namespace"] == "PolymarketBot/Test"
    metric_data = call_args["MetricData"][0]
    assert metric_data["MetricName"] == "DecisionCount"
    assert metric_data["Dimensions"][0]["Value"] == "ENTER"


def test_publish_grok_error_rate():
    mock_cw = MagicMock()
    publisher = MetricsPublisher(client=mock_cw, namespace="PolymarketBot/Test")
    publisher.record_grok_error()
    mock_cw.put_metric_data.assert_called_once()
    metric_data = mock_cw.put_metric_data.call_args[1]["MetricData"][0]
    assert metric_data["MetricName"] == "GrokError"
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/observability/test_metrics.py -v
```

**Step 3: Create `src/observability/metrics.py`**

```python
import boto3
from datetime import datetime, timezone
import structlog

logger = structlog.get_logger()


class MetricsPublisher:
    def __init__(self, namespace: str = "PolymarketBot", client=None):
        self.namespace = namespace
        self.client = client or boto3.client("cloudwatch")

    def _put(self, metric_name: str, value: float = 1.0,
             unit: str = "Count", dimensions: list | None = None):
        self.client.put_metric_data(
            Namespace=self.namespace,
            MetricData=[{
                "MetricName": metric_name,
                "Value": value,
                "Unit": unit,
                "Timestamp": datetime.now(timezone.utc),
                "Dimensions": dimensions or [],
            }],
        )

    def record_decision(self, action: str) -> None:
        self._put("DecisionCount", dimensions=[{"Name": "Action", "Value": action}])

    def record_grok_error(self) -> None:
        self._put("GrokError")

    def record_order_fill(self, success: bool) -> None:
        self._put("OrderFill", dimensions=[
            {"Name": "Success", "Value": str(success)}
        ])

    def record_daily_pnl(self, pnl_usdc: float) -> None:
        self._put("DailyPnL", value=pnl_usdc, unit="None")
```

**Step 4: Create `src/observability/logging_setup.py`**

```python
import structlog
import logging
from src.config import settings


def configure_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(level=level)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
    )
```

**Step 5: Run — expect PASS**

```bash
pytest tests/observability/ -v
```

**Step 6: Commit**

```bash
git add src/observability/ tests/observability/
git commit -m "feat: CloudWatch metrics publisher and structured JSON logging"
```

---

## Phase 9 — Dockerisation and ECS Wiring

### Task 14: Dockerfile and docker-compose for local dev

**Files:**
- Create: `Dockerfile`
- Create: `docker-compose.yml`
- Create: `.dockerignore`

**Step 1: Create `Dockerfile`**

```dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e ".[dev]"

COPY src/ ./src/
COPY alembic/ ./alembic/
COPY alembic.ini ./

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

CMD ["python", "-m", "src.ingestion.worker"]
```

**Step 2: Create `docker-compose.yml`**

```yaml
version: "3.9"

services:
  db:
    image: postgres:15-alpine
    environment:
      POSTGRES_USER: bot
      POSTGRES_PASSWORD: bot
      POSTGRES_DB: botdb
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U bot"]
      interval: 5s
      timeout: 3s
      retries: 5

  localstack:
    image: localstack/localstack:3.4
    environment:
      - SERVICES=sqs,s3,secretsmanager,ssm
      - DEFAULT_REGION=ap-southeast-1
    ports:
      - "4566:4566"

  ingestion:
    build: .
    command: python -m src.ingestion.worker
    env_file: .env
    environment:
      DATABASE_URL: postgresql+psycopg2://bot:bot@db:5432/botdb
    depends_on:
      db:
        condition: service_healthy

  enrichment:
    build: .
    command: python -m src.enrichment.worker
    env_file: .env
    environment:
      DATABASE_URL: postgresql+psycopg2://bot:bot@db:5432/botdb
    depends_on:
      db:
        condition: service_healthy

  scoring:
    build: .
    command: python -m src.pipeline.worker
    env_file: .env
    environment:
      DATABASE_URL: postgresql+psycopg2://bot:bot@db:5432/botdb
    depends_on:
      db:
        condition: service_healthy
```

**Step 3: Create `.dockerignore`**

```
.env
.git
__pycache__
*.pyc
*.pyo
.pytest_cache
docs/
```

**Step 4: Build and verify**

```bash
docker compose build
docker compose up db localstack -d
```
Expected: postgres and localstack start with no errors.

**Step 5: Commit**

```bash
git add Dockerfile docker-compose.yml .dockerignore
git commit -m "feat: Docker and compose setup for local multi-service dev"
```

---

## Phase 10 — Integration Tests

### Task 15: End-to-end pipeline integration test

**Files:**
- Create: `tests/integration/test_pipeline_e2e.py`

**Step 1: Write failing integration test**

```python
# tests/integration/test_pipeline_e2e.py
"""
E2E test: candidate event → enrichment → scoring → decision → SKIP or ENTER
Uses in-memory mocks for Grok and CLOB; real ScoringEngine and RiskGate.
"""
import pytest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from src.events.schemas import MarketCandidateEvent, EnrichedSignalEvent
from src.pipeline.decision_engine import DecisionEngine
from src.db.models import RiskProfileConfig
from src.enrichment.grok_client import GrokSignal


PROFILE = RiskProfileConfig(
    name="balanced",
    max_loss_day_pct=5.0,
    max_stake_trade_pct=3.0,
    max_open_positions=7,
    kelly_fraction=0.5,
    kelly_cap_pct=5.0,
)


@pytest.mark.asyncio
async def test_full_pipeline_enter_path():
    candidate = MarketCandidateEvent(
        market_id="e2e-001", condition_id="cond", token_yes="0xY", token_no="0xN",
        sport="nba", spread=0.02, liquidity=80_000, volume=20_000,
        resolve_time=datetime(2026, 6, 1), implied_prob_yes=0.52,
    )

    # Simulate Grok returning strong signal
    signal = EnrichedSignalEvent(
        market_id="e2e-001",
        grok_status="success",
        agreement_ratio=0.75,
        confidence_score=0.82,
        source_quality=0.88,
    )

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=1.0)
    decision = engine.decide(candidate, signal, PROFILE, "percent")

    assert decision.action == "ENTER"
    assert decision.stake_usdc is not None
    assert 0 < decision.stake_usdc <= 10_000 * 0.03


@pytest.mark.asyncio
async def test_full_pipeline_skip_on_grok_failure():
    candidate = MarketCandidateEvent(
        market_id="e2e-002", condition_id="cond", token_yes="0xY", token_no="0xN",
        sport="nba", spread=0.02, liquidity=80_000, volume=20_000,
        resolve_time=datetime(2026, 6, 1), implied_prob_yes=0.52,
    )

    signal = EnrichedSignalEvent(
        market_id="e2e-002",
        grok_status="timeout",
    )

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=1.0)
    decision = engine.decide(candidate, signal, PROFILE, "percent")

    assert decision.action == "SKIP"
```

**Step 2: Run — expect PASS (these use real components, no mocks)**

```bash
pytest tests/integration/test_pipeline_e2e.py -v
```

**Step 3: Run full test suite**

```bash
pytest tests/ -v --tb=short
```
Expected: All green.

**Step 4: Commit**

```bash
git add tests/integration/
git commit -m "test: end-to-end pipeline integration tests"
```

---

## Phase 11 — Paper Trading and Go-Live Gate

### Task 16: Paper trading harness

**Files:**
- Create: `src/paper_trading/harness.py`
- Create: `tests/paper_trading/test_harness.py`

**Step 1: Write failing tests**

```python
# tests/paper_trading/test_harness.py
import pytest
from src.paper_trading.harness import PaperTradingSession


def test_paper_session_tracks_enter():
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter(market_id="m1", stake=200.0, entry_price=0.60, side="YES")
    assert len(session.open_positions) == 1
    assert session.open_positions[0]["market_id"] == "m1"


def test_paper_session_tracks_exit_profit():
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter("m1", stake=200.0, entry_price=0.60, side="YES")
    session.record_exit("m1", exit_price=0.75, reason="PROFIT_EXIT")
    assert len(session.open_positions) == 0
    assert len(session.closed_positions) == 1
    pnl = session.closed_positions[0]["pnl"]
    assert pnl > 0


def test_paper_session_bankroll_updates():
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter("m1", stake=200.0, entry_price=0.60, side="YES")
    session.record_exit("m1", exit_price=0.80, reason="PROFIT_EXIT")
    assert session.current_bankroll > 10_000


def test_paper_session_summary():
    session = PaperTradingSession(starting_bankroll=10_000)
    session.record_enter("m1", stake=100.0, entry_price=0.55, side="YES")
    session.record_exit("m1", exit_price=0.70, reason="PROFIT_EXIT")
    summary = session.summary()
    assert summary["total_trades"] == 1
    assert summary["win_rate"] >= 0
    assert "total_pnl" in summary
```

**Step 2: Run — expect FAIL**

```bash
pytest tests/paper_trading/test_harness.py -v
```

**Step 3: Create `src/paper_trading/harness.py`**

```python
from dataclasses import dataclass, field
from typing import List


class PaperTradingSession:
    def __init__(self, starting_bankroll: float):
        self.starting_bankroll = starting_bankroll
        self.current_bankroll = starting_bankroll
        self.open_positions: List[dict] = []
        self.closed_positions: List[dict] = []

    def record_enter(self, market_id: str, stake: float, entry_price: float, side: str):
        self.open_positions.append({
            "market_id": market_id,
            "stake": stake,
            "entry_price": entry_price,
            "side": side,
        })
        self.current_bankroll -= stake

    def record_exit(self, market_id: str, exit_price: float, reason: str):
        pos = next((p for p in self.open_positions if p["market_id"] == market_id), None)
        if not pos:
            raise ValueError(f"No open position for {market_id}")
        self.open_positions.remove(pos)

        shares = pos["stake"] / pos["entry_price"]
        proceeds = shares * exit_price
        pnl = proceeds - pos["stake"]
        self.current_bankroll += proceeds
        self.closed_positions.append({**pos, "exit_price": exit_price, "pnl": pnl, "reason": reason})

    def summary(self) -> dict:
        total = len(self.closed_positions)
        wins = sum(1 for p in self.closed_positions if p["pnl"] > 0)
        total_pnl = sum(p["pnl"] for p in self.closed_positions)
        return {
            "total_trades": total,
            "win_rate": wins / total if total > 0 else 0.0,
            "total_pnl": total_pnl,
            "current_bankroll": self.current_bankroll,
            "open_positions": len(self.open_positions),
        }
```

**Step 4: Run — expect PASS**

```bash
pytest tests/paper_trading/test_harness.py -v
```

**Step 5: Final full test run**

```bash
pytest tests/ -v --cov=src --cov-report=term-missing
```
Expected: All green. Aim for >80% coverage.

**Step 6: Commit**

```bash
git add src/paper_trading/ tests/paper_trading/
git commit -m "feat: paper trading harness for pre-live validation"
```

---

## Go-Live Readiness Checklist

Before switching `DRY_RUN=false` and `ENV=prod`:

```
[ ] Paper trading ran >= 48h with no circuit breaker trips
[ ] All risk profiles tested (light/balanced/aggressive) in paper mode
[ ] Kill switch tested: set SSM param to "true" → bot stops entries
[ ] Circuit breaker tested: inject 5 failures → entries blocked
[ ] Secrets rotation drilled in AWS Secrets Manager
[ ] CloudWatch alarms configured for: GrokError > 10/hr, DailyPnL < -5%
[ ] DLQ monitored — no stuck messages
[ ] CONFIDENCE_THRESHOLD=0.60 confirmed in prod env
[ ] Private key never logged (grep logs for key patterns)
[ ] Incident runbook written and tested
```

---

## Directory Structure (final)

```
polimarket-bet/
├── src/
│   ├── config.py
│   ├── db/
│   │   ├── engine.py
│   │   ├── models.py
│   │   └── seed.py
│   ├── events/
│   │   └── schemas.py
│   ├── messaging/
│   │   └── sqs.py
│   ├── ingestion/
│   │   ├── polymarket_client.py
│   │   └── worker.py
│   ├── enrichment/
│   │   ├── grok_client.py
│   │   └── worker.py
│   ├── scoring/
│   │   └── engine.py
│   ├── risk/
│   │   ├── gate.py
│   │   └── sizing.py
│   ├── execution/
│   │   ├── clob_client.py
│   │   └── position_manager.py
│   ├── pipeline/
│   │   └── decision_engine.py
│   ├── control/
│   │   ├── circuit_breaker.py
│   │   └── kill_switch.py
│   ├── observability/
│   │   ├── logging_setup.py
│   │   └── metrics.py
│   └── paper_trading/
│       └── harness.py
├── tests/             # mirrors src/ structure
├── alembic/
├── docs/plans/
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
└── .env.example
```
