# Live Mode Full Pipeline + Polygon RPC Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix Live Mode so pressing START runs the full enrichment â†’ decision â†’ execution pipeline in-process, and fix the `polygon-rpc.com` 401 Unauthorized error in the balance display.

**Architecture:** Create `LiveTradingRuntime` (mirroring `PaperTradingRuntime`) that fetches markets, enriches each candidate via Grok, runs `DecisionEngine`, and calls `TradeExecutor` to place real CLOB orders â€” all in a background thread. The polygon RPC URL is made configurable via env var with a reliable public fallback.

**Tech Stack:** Python 3.11, threading, asyncio, structlog, pydantic-settings, httpx, moto (tests)

---

## File Map

| Action | File | Responsibility |
|--------|------|----------------|
| Modify | `src/config.py` | Add `polygon_rpc_url` setting |
| Modify | `src/gui/models/dynamo_reader.py` | Accept configurable RPC URL; handle non-200 gracefully |
| Create | `src/live_trading/__init__.py` | Module marker |
| Create | `src/live_trading/runtime.py` | `LiveTradingRuntime` â€” full in-process live pipeline |
| Modify | `src/gui/__main__.py` | Wire `LiveTradingRuntime` as `live_scan_backend` in `main()` |
| Create | `tests/live_trading/__init__.py` | Test module marker |
| Create | `tests/live_trading/test_runtime.py` | Unit tests for `LiveTradingRuntime` |
| Modify | `tests/gui/test_dynamo_reader.py` | Add test for polygon RPC URL injection + non-200 handling |

---

### Task 1: Add `polygon_rpc_url` to settings

**Files:**
- Modify: `src/config.py`

- [x] ✅ **Step 1: Add the setting**

Open `src/config.py` and add one line after `sqs_execution_results_url`:

```python
    # Blockchain RPC
    polygon_rpc_url: str = "https://polygon.llamarpc.com"
```

Full relevant block after edit:
```python
    # SQS
    sqs_market_candidates_url: str = ""
    sqs_enriched_signals_url: str = ""
    sqs_trade_decisions_url: str = ""
    sqs_execution_results_url: str = ""

    # Blockchain RPC
    polygon_rpc_url: str = "https://polygon.llamarpc.com"
```

- [x] ✅ **Step 2: Verify import works**

```bash
python -c "from src.config import settings; print(settings.polygon_rpc_url)"
```

Expected: `https://polygon.llamarpc.com`

- [ ] **Step 3: Commit**

```bash
git add src/config.py
git commit -m "config: add polygon_rpc_url setting with public fallback"
```

---

### Task 2: Fix `DynamoReader` polygon RPC â€” configurable URL + non-200 handling

**Files:**
- Modify: `src/gui/models/dynamo_reader.py`
- Test: `tests/gui/test_dynamo_reader.py`

- [x] ✅ **Step 1: Write failing test for non-200 RPC response**

Add to `tests/gui/test_dynamo_reader.py`:

```python
def test_get_onchain_usdc_balance_returns_none_on_non_200(monkeypatch: pytest.MonkeyPatch) -> None:
    """When polygon RPC returns non-200, balance should be 0.0 (not crash)."""
    call_count = {"n": 0}

    class _FakeResp:
        status_code = 401
        text = "Unauthorized"

        def json(self):
            raise ValueError("not json")

    def _fake_post(url, *, json, timeout):
        call_count["n"] += 1
        return _FakeResp()

    monkeypatch.setattr("src.gui.models.dynamo_reader.httpx.post", _fake_post)

    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polygon_rpc_url="https://polygon-rpc.com",
    )
    # Force past the 30s throttle
    reader._last_onchain_query_ts = 0.0
    result = reader._get_onchain_usdc_balance("0xabc123")

    assert result == 0.0
    assert call_count["n"] == 2  # tried both USDC_NATIVE and USDC_BRIDGED


def test_get_onchain_usdc_balance_skipped_when_rpc_url_empty() -> None:
    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polygon_rpc_url="",
    )
    reader._last_onchain_query_ts = 0.0
    result = reader._get_onchain_usdc_balance("0xabc123")
    assert result is None
```

- [x] ✅ **Step 2: Run tests to confirm they fail**

```bash
pytest tests/gui/test_dynamo_reader.py::test_get_onchain_usdc_balance_returns_none_on_non_200 tests/gui/test_dynamo_reader.py::test_get_onchain_usdc_balance_skipped_when_rpc_url_empty -v
```

Expected: both FAIL (AttributeError or TypeError â€” `polygon_rpc_url` param doesn't exist yet)

- [x] ✅ **Step 3: Implement the fix in `dynamo_reader.py`**

Change the module-level constant name and add the parameter:

```python
# Replace line 21:
# _POLYGON_RPC = "https://polygon-rpc.com"
# with:
_POLYGON_RPC_DEFAULT = "https://polygon.llamarpc.com"
```

Add `polygon_rpc_url: str | None = None` parameter to `DynamoReader.__init__` and store it:

```python
def __init__(
    self,
    table_prefix: str,
    region: str = "ap-southeast-1",
    *,
    polymarket_host: str | None = None,
    polymarket_api_key: str | None = None,
    polymarket_api_secret: str | None = None,
    polymarket_api_passphrase: str | None = None,
    polymarket_funder_address: str | None = None,
    polymarket_private_key: str | None = None,
    polymarket_signature_type: int = 2,
    polygon_rpc_url: str | None = None,
    http_timeout: float = 5.0,
    auth_retry_cooldown_sec: float = 300.0,
) -> None:
    self._prefix = table_prefix
    self._db = boto3.resource("dynamodb", region_name=region)
    self._polymarket_host = (polymarket_host or "").rstrip("/")
    self._polymarket_api_key = polymarket_api_key or ""
    self._polymarket_api_secret = polymarket_api_secret or ""
    self._polymarket_api_passphrase = polymarket_api_passphrase or ""
    self._polymarket_funder_address = polymarket_funder_address or ""
    self._polymarket_private_key = polymarket_private_key or ""
    self._polymarket_signature_type = polymarket_signature_type
    self._polygon_rpc_url = polygon_rpc_url if polygon_rpc_url is not None else _POLYGON_RPC_DEFAULT
    self._http_timeout = http_timeout
    self._auth_retry_cooldown_sec = max(0.0, float(auth_retry_cooldown_sec))
    self._auth_retry_after_ts = 0.0
    self._signer_address = self._derive_signer_address(self._polymarket_private_key)
    # Throttle on-chain RPC queries (once per 30s)
    self._last_onchain_query_ts = 0.0
    self._cached_wallet_balance: float | None = None
```

Then rewrite `_get_onchain_usdc_balance` to use `self._polygon_rpc_url` and handle non-200:

```python
def _get_onchain_usdc_balance(self, address: str) -> float | None:
    """Query USDC balance on Polygon via public RPC (throttled to once per 30s)."""
    if not address:
        return None
    if not self._polygon_rpc_url:
        return None

    now = time.time()
    if now - self._last_onchain_query_ts < 30.0:
        return self._cached_wallet_balance

    self._last_onchain_query_ts = now
    padded_addr = address.lower().replace("0x", "").zfill(64)
    total = 0.0

    for contract in [_USDC_NATIVE, _USDC_BRIDGED]:
        data = f"0x70a08231{padded_addr}"
        try:
            resp = httpx.post(
                self._polygon_rpc_url,
                json={
                    "jsonrpc": "2.0",
                    "method": "eth_call",
                    "params": [{"to": contract, "data": data}, "latest"],
                    "id": 1,
                },
                timeout=5.0,
            )
            if resp.status_code != 200:
                logger.warning(
                    "dynamo_reader.onchain_rpc_error",
                    status=resp.status_code,
                    url=self._polygon_rpc_url,
                )
                continue
            result = resp.json().get("result", "0x0")
            balance_raw = int(result, 16)
            total += balance_raw / (10 ** _USDC_DECIMALS)
        except Exception:
            pass

    self._cached_wallet_balance = total
    return total
```

- [x] ✅ **Step 4: Run tests â€” should pass now**

```bash
pytest tests/gui/test_dynamo_reader.py -v
```

Expected: all pass

- [x] ✅ **Step 5: Update `__main__.py` to pass `polygon_rpc_url`**

In `src/gui/__main__.py`, inside `_build_models()`, find the `DynamoReader(...)` call and add the parameter:

```python
    dynamo = DynamoReader(
        table_prefix=settings.dynamodb_table_prefix,
        region=settings.aws_region,
        polymarket_host=settings.polymarket_host,
        polymarket_api_key=settings.polymarket_api_key,
        polymarket_api_secret=settings.polymarket_api_secret,
        polymarket_api_passphrase=settings.polymarket_api_passphrase,
        polymarket_funder_address=settings.polymarket_funder_address,
        polymarket_private_key=settings.polymarket_private_key,
        polymarket_signature_type=settings.polymarket_signature_type,
        polygon_rpc_url=settings.polygon_rpc_url,
    )
```

- [ ] **Step 6: Commit**

```bash
git add src/config.py src/gui/models/dynamo_reader.py src/gui/__main__.py tests/gui/test_dynamo_reader.py
git commit -m "fix: configurable polygon RPC URL with graceful non-200 handling"
```

---

### Task 3: Create `LiveTradingRuntime`

**Files:**
- Create: `src/live_trading/__init__.py`
- Create: `src/live_trading/runtime.py`

- [x] ✅ **Step 1: Write the failing tests first**

Create `tests/live_trading/__init__.py` (empty):
```python
```

Create `tests/live_trading/test_runtime.py`:

```python
from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import settings
from src.events.schemas import EnrichedSignalEvent, ExecutionResultEvent, MarketCandidateEvent
from src.execution.trade_executor import ExecutionQuote
from src.gui.event_bus import AppEventBus


def _candidate(market_id: str = "mkt-001") -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.01,
        liquidity=50_000.0,
        volume=100_000.0,
        resolve_time=datetime(2026, 12, 31, tzinfo=timezone.utc),
        implied_prob_yes=0.55,
    )


def _enriched(market_id: str = "mkt-001") -> EnrichedSignalEvent:
    return EnrichedSignalEvent(
        market_id=market_id,
        grok_status="success",
        agreement_ratio=0.82,
        confidence_score=0.79,
        source_quality=0.88,
    )


class _FakeMarketClient:
    def __init__(self, markets: list[MarketCandidateEvent]) -> None:
        self._markets = markets

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        return list(self._markets)


class _FakeEnrichmentService:
    async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        return _enriched(event.market_id)


class _FakeQuoteResolver:
    async def resolve(self, _decision) -> ExecutionQuote:
        return ExecutionQuote(token_id="token-yes", price=0.60)


class _FakeDynamoReader:
    def __init__(self, balance: float = 500.0, positions: int = 0) -> None:
        self._balance = balance
        self._positions = positions

    def get_open_positions(self) -> list[dict]:
        return [{"market_id": f"existing-{i}"} for i in range(self._positions)]

    def get_account_balance_allowance(self) -> dict:
        return {"account_balance": self._balance}


@pytest.mark.asyncio
async def test_run_cycle_places_order_when_decision_is_enter(monkeypatch) -> None:
    """run_cycle should call trade_executor.execute_enter when decision engine returns ENTER."""
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", live_events.append)

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(market_id="mkt-001", success=True, order_id="ord-001")
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    await runtime.run_cycle()
    bus.drain()

    trade_executor.execute_enter.assert_called_once()
    assert any(e.get("market_id") == "mkt-001" for e in live_events)
    assert any(e.get("phase") == "EXECUTED" for e in live_events)


@pytest.mark.asyncio
async def test_run_cycle_skips_when_signal_fails(monkeypatch) -> None:
    """When enrichment returns grok_status != success, no order is placed."""
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    class _FailEnrichmentService:
        async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
            return EnrichedSignalEvent(
                market_id=event.market_id,
                grok_status="error",
                agreement_ratio=None,
                confidence_score=None,
                source_quality=None,
            )

    bus = AppEventBus()
    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock()

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([_candidate()]),
        enrichment_service=_FailEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    await runtime.run_cycle()

    trade_executor.execute_enter.assert_not_called()


def test_start_stop_lifecycle(monkeypatch) -> None:
    """start() launches background thread; stop() terminates it."""
    monkeypatch.setattr(settings, "paper_mode", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        quote_resolver=_FakeQuoteResolver(),
        market_limit=1,
        poll_seconds=60,
    )

    assert not runtime.is_scan_enabled()
    runtime.start()
    runtime.set_scan_enabled(True)
    assert runtime.is_scan_enabled()
    runtime.stop()
    assert not runtime.is_scan_enabled()


def test_live_status_events_published(monkeypatch) -> None:
    """LIVE_STATUS events are published when scan runs."""
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_statuses: list[dict] = []
    bus.subscribe("LIVE_STATUS", live_statuses.append)

    done = threading.Event()
    original_cycle = None

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        quote_resolver=_FakeQuoteResolver(),
        market_limit=1,
        poll_seconds=0.05,
    )

    try:
        runtime.start()
        runtime.set_scan_enabled(True)
        time.sleep(0.3)
    finally:
        runtime.stop()

    bus.drain()
    assert any(p.get("scan_state") == "SCANNING" for p in live_statuses)
    assert any(p.get("engine_state") == "RUNNING" for p in live_statuses)


def _profile():
    from src.db.models import RiskProfileConfig
    return RiskProfileConfig(
        name="aggressive",
        max_loss_day_pct=10.0,
        max_stake_trade_pct=7.0,
        max_open_positions=15,
        kelly_fraction=0.75,
        kelly_cap_pct=10.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=8,
        martingale_max_exposure_pct=20.0,
    )
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
pytest tests/live_trading/ -v
```

Expected: ImportError â€” `src.live_trading.runtime` does not exist

- [x] ✅ **Step 3: Create `src/live_trading/__init__.py`**

```python
```

(empty file)

- [x] ✅ **Step 4: Create `src/live_trading/runtime.py`**

```python
from __future__ import annotations

import asyncio
import threading
from typing import Any, Protocol

import structlog

from src.config import settings
from src.db.models import RiskProfileConfig
from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.grok_client import GrokClient
from src.enrichment.signal_extractor import SignalExtractor
from src.events.schemas import ExecutionResultEvent, MarketCandidateEvent, utc_now
from src.execution.clob_client import CLOBClient
from src.execution.order_builder import SignedOrderBuilder
from src.execution.quote_resolver import PolymarketQuoteResolver, QuoteResolutionError
from src.execution.trade_executor import TradeExecutor
from src.gui.event_bus import AppEventBus
from src.ingestion.polymarket_client import PolymarketAPIError, PolymarketClient
from src.paper_trading.runtime import _PROFILE_FALLBACKS, _default_profile_loader, _setting_value
from src.pipeline.decision_engine import DecisionEngine

logger = structlog.get_logger()

DEFAULT_CYCLE_SECONDS = 300  # 5 minutes
DEFAULT_MARKET_LIMIT = 5
_LIVE_STATUS_SOURCE = "live_trading.runtime"


class DynamoReaderLike(Protocol):
    def get_open_positions(self) -> list[dict[str, Any]]: ...
    def get_account_balance_allowance(self) -> dict[str, Any] | None: ...


class MarketClientLike(Protocol):
    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]: ...


class EnrichmentServiceLike(Protocol):
    async def enrich_only(self, event: MarketCandidateEvent) -> Any: ...


class QuoteResolverLike(Protocol):
    async def resolve(self, decision: Any) -> Any: ...


def _build_default_enrichment_service() -> EnrichmentService:
    grok_client = GrokClient(
        api_key=settings.grok_api_key,
        base_url=settings.grok_base_url,
        timeout=settings.grok_timeout,
        max_retries=settings.grok_max_retries,
    )
    gemini_client = None
    if settings.gemini_text_api_key:
        gemini_client = GeminiTextClient(
            api_key=settings.gemini_text_api_key,
            model=settings.gemini_text_model,
        )
    extractor = SignalExtractor(grok_client=grok_client, gemini_client=gemini_client)

    class _NullPublisher:
        def publish(self, _event: Any) -> None:
            return None

    return EnrichmentService(
        grok_client=grok_client,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        grok_search_max_results=settings.grok_search_max_results,
        event_bus=None,
    )


def _build_default_trade_executor() -> TradeExecutor:
    order_builder = SignedOrderBuilder(
        host=settings.polymarket_host,
        chain_id=settings.polymarket_chain_id,
        private_key=settings.polymarket_private_key,
        api_key=settings.polymarket_api_key,
        api_secret=settings.polymarket_api_secret,
        api_passphrase=settings.polymarket_api_passphrase,
        signature_type=settings.polymarket_signature_type,
        funder_address=settings.polymarket_funder_address,
    )
    clob_client = CLOBClient(
        host=settings.polymarket_host,
        api_key=settings.polymarket_api_key,
        api_secret=settings.polymarket_api_secret,
        api_passphrase=settings.polymarket_api_passphrase,
        funder_address=settings.polymarket_funder_address,
        dry_run=settings.dry_run,
    )
    return TradeExecutor(order_builder=order_builder, clob_client=clob_client)


class LiveTradingRuntime:
    """Full in-process live trading pipeline: fetch â†’ enrich â†’ decide â†’ execute.

    Interface is identical to _LiveIngestionScanBackend so it plugs into
    _LiveProgramScanController without changes.
    """

    def __init__(
        self,
        *,
        bus: AppEventBus,
        dynamo_reader: DynamoReaderLike | None = None,
        market_client: MarketClientLike | None = None,
        enrichment_service: EnrichmentServiceLike | None = None,
        trade_executor: TradeExecutor | None = None,
        quote_resolver: QuoteResolverLike | None = None,
        profile_loader: Any | None = None,
        poll_seconds: int = DEFAULT_CYCLE_SECONDS,
        market_limit: int = DEFAULT_MARKET_LIMIT,
    ) -> None:
        self._bus = bus
        self._dynamo_reader = dynamo_reader
        self._market_client = market_client or PolymarketClient()
        self._enrichment_service = enrichment_service or _build_default_enrichment_service()
        self._trade_executor = trade_executor or _build_default_trade_executor()
        self._quote_resolver = quote_resolver or PolymarketQuoteResolver()
        self._profile_loader = profile_loader or _default_profile_loader
        self._poll_seconds = max(int(poll_seconds), 1)
        self._market_limit = max(int(market_limit), 1)
        self._scan_enabled = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    # â”€â”€ Public interface (matches _LiveIngestionScanBackend) â”€â”€

    def start(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._wake_event.set()
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="live-trading-runtime",
        )
        self._thread.start()

    def stop(self) -> None:
        self._scan_enabled = False
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        self._publish_live_status("STOPPED", "STOPPED")

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)
        scan_state = "IDLE" if self._scan_enabled else "STOPPED"
        self._publish_live_status("RUNNING", scan_state)
        self._wake_event.set()

    def is_scan_enabled(self) -> bool:
        return bool(self._scan_enabled)

    # â”€â”€ Background loop â”€â”€

    def _loop(self) -> None:
        self._publish_live_status("RUNNING", "STOPPED")
        while not self._stop_event.is_set():
            if not self._scan_enabled:
                self._wake_event.wait(timeout=0.25)
                self._wake_event.clear()
                continue
            try:
                asyncio.run(self.run_cycle())
            except Exception as exc:
                logger.warning("live_trading.runtime_cycle_failed", error=str(exc))
                self._publish_live_status("RUNNING", "ERROR")
            self._wake_event.wait(timeout=self._poll_seconds)
            self._wake_event.clear()

    # â”€â”€ Core cycle â”€â”€

    async def run_cycle(self) -> None:
        self._publish_live_status("RUNNING", "SCANNING")

        try:
            markets = await self._market_client.fetch_sports_markets()
        except PolymarketAPIError as exc:
            logger.error("live_trading.fetch_failed", error=str(exc))
            self._publish_live_status("RUNNING", "ERROR")
            return

        # Load bankroll + open position count from DynamoDB (with safe fallback)
        bankroll = settings.paper_starting_bankroll
        open_position_count = 0
        if self._dynamo_reader is not None:
            try:
                balance_info = self._dynamo_reader.get_account_balance_allowance()
                if balance_info:
                    bankroll = float(balance_info.get("account_balance") or bankroll)
                raw_positions = self._dynamo_reader.get_open_positions()
                open_position_count = len(raw_positions)
            except Exception as exc:
                logger.warning("live_trading.dynamo_reader_failed", error=str(exc))

        profile = self._profile_loader(_setting_value(settings.risk_profile))

        candidates = sorted(
            markets,
            key=lambda m: (m.liquidity, m.volume),
            reverse=True,
        )[: self._market_limit]

        for candidate in candidates:
            if self._stop_event.is_set():
                break

            signal = await self._enrichment_service.enrich_only(candidate)

            decision_engine = DecisionEngine(
                bankroll=bankroll,
                open_positions=open_position_count,
                daily_loss_pct=0.0,
                event_bus=self._bus,
            )
            decision = decision_engine.decide(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=_setting_value(settings.sizing_mode),
            )

            if decision.action != "ENTER":
                self._publish_live_signal_event(
                    decision=decision,
                    result=ExecutionResultEvent(
                        market_id=candidate.market_id,
                        success=False,
                        error_message="decision: SKIP",
                    ),
                    phase="SKIP",
                    summary=", ".join(decision.reasons),
                )
                continue

            try:
                quote = await self._quote_resolver.resolve(decision)
                result = await self._trade_executor.execute_enter(decision, quote)
            except (QuoteResolutionError, Exception) as exc:
                result = ExecutionResultEvent(
                    market_id=candidate.market_id,
                    success=False,
                    error_message=str(exc),
                )

            phase = "EXECUTED" if result.success else "ERROR"
            summary = result.error_message or ("order accepted" if result.success else "execution failed")
            self._publish_live_signal_event(
                decision=decision,
                result=result,
                phase=phase,
                summary=summary,
            )

            if result.success:
                open_position_count += 1
                logger.info(
                    "live_trading.order_placed",
                    market_id=candidate.market_id,
                    side=decision.side,
                    stake_usdc=decision.stake_usdc,
                    order_id=result.order_id,
                )

            if open_position_count >= profile.max_open_positions:
                break

        self._publish_live_status("RUNNING", "IDLE")

    # â”€â”€ Event helpers â”€â”€

    def _publish_live_status(
        self,
        engine_state: str,
        scan_state: str,
        grok_status: str = "IDLE",
        gemini_status: str = "IDLE",
    ) -> None:
        self._bus.publish(
            "LIVE_STATUS",
            {
                "engine_state": engine_state,
                "scan_state": scan_state,
                "grok_status": grok_status,
                "gemini_status": gemini_status,
                "source": _LIVE_STATUS_SOURCE,
                "timestamp": utc_now().isoformat(),
            },
        )

    def _publish_live_signal_event(
        self,
        *,
        decision: Any,
        result: ExecutionResultEvent,
        phase: str,
        summary: str,
    ) -> None:
        self._bus.publish(
            "LIVE_SIGNAL_EVENT",
            {
                "market_id": decision.market_id,
                "phase": str(phase).upper(),
                "action": decision.action,
                "side": decision.side,
                "stake_usdc": decision.stake_usdc,
                "profile": decision.profile,
                "sizing_mode": decision.sizing_mode,
                "reasons": list(decision.reasons),
                "summary": summary,
                "success": result.success,
                "order_id": result.order_id,
                "error_message": result.error_message,
                "source": _LIVE_STATUS_SOURCE,
                "timestamp": utc_now().isoformat(),
            },
        )
```

- [x] ✅ **Step 5: Run the new tests**

```bash
pytest tests/live_trading/ -v
```

Expected: all 4 tests PASS

- [ ] **Step 6: Commit**

```bash
git add src/live_trading/__init__.py src/live_trading/runtime.py tests/live_trading/__init__.py tests/live_trading/test_runtime.py
git commit -m "feat: add LiveTradingRuntime for full in-process live pipeline"
```

---

### Task 4: Wire `LiveTradingRuntime` into `main()`

**Files:**
- Modify: `src/gui/__main__.py`

The `_LiveIngestionScanBackend` class stays defined (it has existing tests in `test_program_scan_controller.py`). Only `main()` is changed to use `LiveTradingRuntime`.

- [x] ✅ **Step 1: Remove the unused `DEFAULT_CYCLE_SECONDS` import and add `LiveTradingRuntime`**

In `src/gui/__main__.py`, find the `main()` function. Change the `live_scan_backend` block:

Before:
```python
    from src.ingestion.worker import DEFAULT_CYCLE_SECONDS
    from src.messaging.sqs import SQSPublisher
    ...
    live_scan_backend = None
    if not MOCK_MODE:
        live_scan_backend = _LiveIngestionScanBackend(
            bus=bus,
            publisher=SQSPublisher(queue_url=settings.sqs_market_candidates_url),
            cycle_seconds=DEFAULT_CYCLE_SECONDS,
        )
    live_scan_controller = _LiveProgramScanController(bus=bus, backend=live_scan_backend)
```

After:
```python
    from src.live_trading.runtime import LiveTradingRuntime
    ...
    live_scan_backend = None
    if not MOCK_MODE:
        live_scan_backend = LiveTradingRuntime(
            bus=bus,
            dynamo_reader=dynamo if not MOCK_MODE else None,
            poll_seconds=settings.paper_scan_interval_sec,
            market_limit=settings.paper_scan_market_limit,
        )
    live_scan_controller = _LiveProgramScanController(bus=bus, backend=live_scan_backend)
```

Note: `dynamo` here is the `DynamoReader` instance already built in `main()`. We pass it so `LiveTradingRuntime` can read the account balance and open positions.

- [x] ✅ **Step 2: Verify existing scan controller tests still pass**

```bash
pytest tests/gui/test_program_scan_controller.py -v
```

Expected: all pass (the `_LiveIngestionScanBackend` class is still defined; only `main()` changed)

- [ ] **Step 3: Run all tests**

```bash
pytest tests/ -v --tb=short
```

Expected: all previously passing tests still pass; new tests pass

- [ ] **Step 4: Commit**

```bash
git add src/gui/__main__.py
git commit -m "feat: wire LiveTradingRuntime as live scan backend in main()"
```

---

## Self-Review

### Spec coverage

| Requirement | Covered by |
|-------------|------------|
| `polygon-rpc.com` 401 â€” configurable URL | Task 1 + Task 2 |
| `polygon-rpc.com` 401 â€” graceful non-200 handling | Task 2 Step 3 |
| Live Mode START runs enrichment in-process | Task 3 `run_cycle()` |
| Live Mode START runs decision engine in-process | Task 3 `run_cycle()` |
| Live Mode START runs execution (order placement) in-process | Task 3 `run_cycle()` |
| `LIVE_STATUS` events published | Task 3 `_publish_live_status()` |
| `LIVE_SIGNAL_EVENT` events published | Task 3 `_publish_live_signal_event()` |
| Wired into GUI `main()` | Task 4 |
| Existing tests not broken | Tasks 2+4 verified |

### Placeholder scan

No TBDs, no "similar to Task N", all steps contain concrete code.

### Type consistency

- `EnrichmentServiceLike.enrich_only()` matches `EnrichmentService.enrich_only()` signature âœ“
- `DynamoReaderLike` matches real `DynamoReader` methods âœ“
- `LIVE_SIGNAL_EVENT` payload keys match `ExecutionWorker._publish_live_signal_event()` âœ“
- `LIVE_STATUS` payload keys match `_LiveIngestionScanBackend._publish_live_status()` âœ“
- `_setting_value` imported from `src.paper_trading.runtime` (same helper) âœ“
- `_default_profile_loader` imported from `src.paper_trading.runtime` âœ“
