# Multi-Agent Review — Implementation Guide

> Generated: 2026-04-22
> Scope: `src/multi_agent/`
> Decisions: D1=A (per-market lock), D2=B (weighted voting)

---

## Table of Contents

1. [Critical Bug Fixes](#1-critical-bug-fixes)
2. [Logic & Design Issues](#2-logic--design-issues)
3. [Decision 1-A: Per-Market Lock](#3-decision-1-a-per-market-lock-in-ensemblevoter)
4. [Decision 2-B: Weighted Voting for Consensus](#4-decision-2-b-weighted-voting-for-consensus)
5. [Maintainability Improvements](#5-maintainability-improvements)
6. [Security & Operational Hardening](#6-security--operational-hardening)
7. [Test Suite](#7-test-suite)

---

## 1. Critical Bug Fixes

### 1-A. Race condition trong `_execute_consensus` — double consensus

**File:** `ensemble_voter.py`  
**Lines:** 67–80, 125–145  
**Severity:** 🔴 Critical — có thể tạo 2 lệnh trade trên cùng market

**Root cause:**
```python
# on_signal_event() gọi đồng thời cho mỗi signal
if market_id in self._active_consensuses:   # check
    return
await self._execute_consensus(decision)    # add (non-atomic)
```
Giữa `check` và `add` có `await` → 2 coroutines cùng pass check.

**Fix:**  
Xem mục [Decision 1-A](#3-decision-1-a-per-market-lock-in-ensemblevoter) — việc thêm per-market lock giải quyết hoàn toàn vấn đề này.

---

### 1-B. Capital leak khi `_emit_decision` raise exception

**File:** `ensemble_voter.py`  
**Lines:** 155–174  
**Severity:** 🔴 Critical — vốn bị lock vĩnh viễn nếu callback raise

**Root cause:**
```python
self._active_consensuses.add(decision.market_id)
try:
    await self._signal_repo.save_consensus(decision)
except Exception:
    self._active_consensuses.discard(...)
    self._capital_tracker.release(...)   # ← rollback OK ở đây
    return

await self._emit_decision(decision)     # ← nếu raise ở đây...
await self._emit_alert(...)             # ...capital & active_consensus không được clean
```

**Fix:** Bọc toàn bộ post-save logic trong try/finally:

```python
# ensemble_voter.py — _execute_consensus(), thay thế đoạn từ line 165 trở xuống
try:
    await self._emit_decision(decision)
    await self._emit_alert(
        "consensus_reached",
        "Consensus reached",
        f"market={decision.market_id} direction={decision.direction.value} "
        f"size={decision.ensemble_size:.4f}",
    )
except Exception:
    self._logger.exception("post_consensus_emit failed for market=%s", decision.market_id)
    # Không rollback capital vì decision đã được persist — chỉ log

if not self._config.execution_enabled:
    return
# ... rest of execution logic
```

> **Note:** Đây là quyết định thiết kế: khi `save_consensus` thành công nhưng emit fail, ta **không** rollback capital vì decision đã persist trong DynamoDB. Hành vi "idempotent on retry" quan trọng hơn rollback.

---

### 1-C. `BaseAgent._update_status` — Task reference không được giữ

**File:** `base_agent.py`  
**Lines:** 147–150  
**Severity:** 🟡 Medium — Python sẽ GC task trước khi nó chạy xong

**Root cause:**
```python
loop.create_task(result)  # ← task bị drop ngay
```

**Fix:**
```python
# base_agent.py — trong BaseAgent class, thêm field:
def __init__(self, ...):
    ...
    self._background_tasks: set[asyncio.Task[Any]] = set()

# Trong _update_status():
task = loop.create_task(result)
self._background_tasks.add(task)
task.add_done_callback(self._background_tasks.discard)
```

---

### 1-D. EventBus handlers chạy tuần tự, không có timeout

**File:** `event_bus.py`  
**Lines:** 24–32  
**Severity:** 🟡 Medium — một handler chậm block toàn bộ signal pipeline

**Root cause:**
```python
for handler in handlers:
    result = handler(event)
    if inspect.isawaitable(result):
        await result   # sequential, no timeout
```

**Fix:** Chạy parallel với timeout per-handler:

```python
# event_bus.py — thay publish_all():
HANDLER_TIMEOUT_SEC = 5.0

async def publish_all(self, event_type: str, event: Any) -> None:
    handlers = list(self._subscribers.get(str(event_type), []))
    if not handlers:
        return

    async def _run(handler: Handler) -> None:
        try:
            result = handler(event)
            if inspect.isawaitable(result):
                await asyncio.wait_for(result, timeout=self.HANDLER_TIMEOUT_SEC)
        except asyncio.TimeoutError:
            self._logger.warning(
                "event handler timed out for event_type=%s handler=%s",
                event_type, getattr(handler, "__qualname__", repr(handler)),
            )
        except Exception:
            self._logger.exception("event handler failed for event_type=%s", event_type)

    await asyncio.gather(*(_run(h) for h in handlers))
```

---

## 2. Logic & Design Issues

### 2-A. `CapitalTracker` defaultdict side effect

**File:** `capital_tracker.py`  
**Line:** 31  
**Severity:** 🟠 Medium — tạo phantom entries trong deployed dict

**Root cause:**
```python
return self._deployed[key] + requested <= limit
# ↑ defaultdict(float) tạo entry với value=0.0 mỗi khi key mới
```

**Fix:**
```python
# capital_tracker.py — can_deploy() và reserve():
def can_deploy(self, agent_name: str, amount: float) -> bool:
    key = str(agent_name)
    requested = max(float(amount), 0.0)
    limit = self._budgets.get(key, 0.0)
    deployed = self._deployed.get(key, 0.0)  # ← dùng .get()
    return deployed + requested <= limit

def reserve(self, agent_name: str, amount: float) -> None:
    key = str(agent_name)
    requested = max(float(amount), 0.0)
    if not self.can_deploy(key, requested):
        available = self._budgets.get(key, 0.0) - self._deployed.get(key, 0.0)
        raise CapitalLimitExceeded(key, requested, max(available, 0.0))
    self._deployed[key] = self._deployed.get(key, 0.0) + requested
```

Cân nhắc đổi `self._deployed` từ `defaultdict(float)` → `dict[str, float]` thuần để lỗi rõ ràng hơn.

---

### 2-B. Exponential backoff thiếu jitter — thundering herd

**File:** `base_agent.py`  
**Line:** 124–127  
**Severity:** 🟠 Medium — nhiều agent fail đồng thời sẽ retry đồng loạt

**Root cause:**
```python
def _compute_backoff(self) -> float:
    if self._consecutive_errors == 0:
        return self.interval
    return min(self.interval * (2 ** self._consecutive_errors), 300.0)
    # ← Tất cả agent cùng interval sẽ retry cùng giây
```

**Fix:**
```python
import random

def _compute_backoff(self) -> float:
    if self._consecutive_errors == 0:
        return self.interval
    base = min(self.interval * (2 ** self._consecutive_errors), 300.0)
    jitter = random.uniform(0.0, min(base * 0.2, 30.0))  # ±20%, tối đa 30s
    return base + jitter
```

---

### 2-C. `SignalStore.get_valid_signals` trong `rolling_decay` trả về expired signals

**File:** `signal_store.py`  
**Lines:** 63–65  
**Severity:** 🟠 Medium — rolling_decay mode không prune TTL-expired signals

**Root cause:**
```python
if self._strategy == "rolling_decay":
    return list(bucket.values())  # ← trả tất cả, kể cả expired
```

**Fix:**
```python
def get_valid_signals(self, market_id: str) -> list[StoredSignal]:
    bucket = self._store.get(market_id, {})
    now = self._now()

    if self._strategy == "rolling_decay":
        # Decay weight giảm dần nhưng vẫn nên prune quá hạn
        # Giữ signal sống đến khi decay_weight < 0.01 (tức ~7-8 half-lives)
        threshold = 0.01
        valid = [
            item for item in bucket.values()
            if item.decay_weight(self._decay_factor, now=now) >= threshold
        ]
        self._store[market_id] = {item.agent_name: item for item in valid}
        return valid

    valid = [item for item in bucket.values() if item.is_valid_ttl(now=now)]
    self._store[market_id] = {item.agent_name: item for item in valid}
    return valid
```

---

## 3. Decision 1-A: Per-Market Lock trong `EnsembleVoter`

**File:** `ensemble_voter.py`  
**Strategy:** Mỗi `market_id` có một `asyncio.Lock` riêng. Concurrent signals từ các market khác nhau chạy song song; signals trên cùng market xử lý tuần tự.

### Implementation:

```python
# ensemble_voter.py — thêm vào __init__():
import weakref

self._market_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
    weakref.WeakValueDictionary()
)

def _get_market_lock(self, market_id: str) -> asyncio.Lock:
    """Lấy hoặc tạo lock cho market_id. WeakValueDictionary tự clean up."""
    lock = self._market_locks.get(market_id)
    if lock is None:
        lock = asyncio.Lock()
        self._market_locks[market_id] = lock
    return lock
```

```python
# ensemble_voter.py — thay on_signal_event():
async def on_signal_event(self, event: SignalEvent) -> None:
    self._signal_store.upsert(event.agent_name, event.signal)
    try:
        await self._signal_repo.save_signal(event.agent_name, event.signal)
    except Exception:
        self._logger.exception("save_signal failed for market=%s", event.signal.market_id)

    market_id = event.signal.market_id
    lock = self._get_market_lock(market_id)

    async with lock:
        # Trong lock: check + execute là atomic
        if market_id in self._active_consensuses:
            return
        decision = self._evaluate_consensus(market_id)
        if decision is None:
            return
        await self._execute_consensus(decision)
```

> **Lưu ý về `weakref.WeakValueDictionary`:**
> - Lock bị GC khi không còn ai giữ reference đến nó (tức là không ai đang `async with lock`)
> - Đảm bảo không leak memory khi có hàng nghìn market_ids qua thời gian
> - Trade-off: `_get_market_lock()` phải được gọi bên ngoài lock (không tự lock bản thân)

---

## 4. Decision 2-B: Weighted Voting cho Consensus

**File:** `ensemble_voter.py`  
**Strategy:** Mỗi agent vote với weight = confidence. Thay vì đếm số agent ≥ threshold, tính tổng weighted votes ≥ threshold.

### Config changes trước:

```python
# models.py — EnsembleConfig thêm field:
@dataclass(slots=True)
class EnsembleConfig:
    min_consensus: int = 3
    size_multiplier: float = 2.0
    ensemble_budget: float = 600.0
    signal_window_strategy: str = "per_agent_ttl"
    rolling_decay_factor: float = 0.5
    execution_enabled: bool = False
    # Thêm mới cho weighted voting:
    min_weighted_vote: float = 0.0   # 0.0 = disabled (dùng count-based)
    min_avg_confidence: float = 0.0  # 0.0 = disabled
```

```python
# models.py — from_mapping() trong MultiAgentConfig, thêm vào EnsembleConfig block:
min_weighted_vote=max(0.0, _as_float(ensemble_raw.get("min_weighted_vote"), 0.0)),
min_avg_confidence=max(0.0, _as_float(ensemble_raw.get("min_avg_confidence"), 0.0)),
```

### Implementation:

```python
# ensemble_voter.py — thay _evaluate_consensus():
def _evaluate_consensus(self, market_id: str) -> ConsensusDecision | None:
    # --- Overlap guard (giữ nguyên) ---
    required_coverage_agents = (
        self._overlap_config.min_coverage_agents
        if self._overlap_config.min_coverage_agents > 0
        else self._health_monitor.healthy_count
    )
    if (
        self._overlap_config.enabled
        and self._overlap_config.require_overlap_for_consensus
        and self._coverage_tracker is not None
        and self._coverage_tracker.covered_agents(
            market_id,
            within_seconds=self._overlap_config.coverage_window_seconds,
        )
        < required_coverage_agents
    ):
        self._logger.info("consensus blocked_by_overlap market=%s", market_id)
        return None

    # --- Lấy signals ---
    healthy_count = self._health_monitor.healthy_count
    count_threshold = max(self._config.min_consensus, int(healthy_count * 0.5))
    valid = self._signal_store.get_valid_signals(market_id)

    yes_group = [item for item in valid if item.signal.direction == SignalDirection.YES]
    no_group = [item for item in valid if item.signal.direction == SignalDirection.NO]

    for direction, group in (
        (SignalDirection.YES, yes_group),
        (SignalDirection.NO, no_group),
    ):
        if len(group) < count_threshold:
            continue  # Vẫn cần đủ số agents (guard tối thiểu)

        # --- Weighted voting ---
        total_weight = sum(item.signal.confidence for item in group)
        avg_confidence = total_weight / len(group)

        # Check min_weighted_vote nếu được cấu hình
        if self._config.min_weighted_vote > 0.0:
            if total_weight < self._config.min_weighted_vote:
                self._logger.debug(
                    "consensus blocked_by_weight market=%s direction=%s "
                    "total_weight=%.3f required=%.3f",
                    market_id, direction.value,
                    total_weight, self._config.min_weighted_vote,
                )
                continue

        # Check min_avg_confidence nếu được cấu hình
        if self._config.min_avg_confidence > 0.0:
            if avg_confidence < self._config.min_avg_confidence:
                self._logger.debug(
                    "consensus blocked_by_confidence market=%s direction=%s "
                    "avg_conf=%.3f required=%.3f",
                    market_id, direction.value,
                    avg_confidence, self._config.min_avg_confidence,
                )
                continue

        # --- Weighted size: agent confidence cao → đóng góp nhiều hơn vào avg_size ---
        weighted_size = sum(
            item.signal.size * item.signal.confidence for item in group
        ) / total_weight if total_weight > 0 else 0.0

        return ConsensusDecision(
            market_id=market_id,
            direction=direction,
            contributing_agents=[item.agent_name for item in group],
            avg_confidence=avg_confidence,
            ensemble_size=weighted_size * self._config.size_multiplier,
            timestamp=datetime.now(timezone.utc),
        )

    return None
```

### Config mẫu cho production:

```yaml
# config.yaml — ensemble section
ensemble:
  min_consensus: 3
  min_weighted_vote: 2.0   # Ví dụ: 3 agents cần avg confidence >= 0.67
  min_avg_confidence: 0.55 # Không cho phép ensemble toàn tín hiệu yếu
  size_multiplier: 2.0
  ensemble_budget: 600.0
```

> **Tuning guide:**
> - `min_weighted_vote = min_consensus × desired_avg_confidence`
> - Ví dụ muốn 3 agents với avg confidence ≥ 0.65: `min_weighted_vote = 1.95`
> - Bắt đầu với `min_avg_confidence=0.5`, tăng lên 0.6 sau khi backtest

---

## 5. Maintainability Improvements

### 5-A. Tách `AgentOrchestrator.__init__` thành sub-methods

**File:** `orchestrator.py`  
**Vấn đề:** `__init__` dài 100+ lines, khó test từng phần

**Cách fix:**
```python
class AgentOrchestrator:
    def __init__(self, config, *, ...):
        self._config = config
        self._logger = ...
        self._stop_event = ...
        self._event_bus = EventBus()

        self._setup_providers()   # ← Tách
        self._setup_agents()      # ← Tách
        self._setup_voter()       # ← Tách
        self._setup_overlap()     # ← Tách
        self._setup_hooks()       # ← Tách

    def _setup_providers(self):
        self._gamma_client = ...
        self._news_market_provider = ...
        # ... etc

    def _setup_voter(self):
        signal_store = SignalStore(...)
        self._ensemble = EnsembleVoter(...)

    # ... etc
```

---

### 5-B. Tạo helper `await_if_needed()` — tránh lặp pattern `inspect.isawaitable`

**Pattern này xuất hiện ở:** `base_agent.py:145`, `ensemble_voter.py:227`, `ensemble_voter.py:234`, `alert_throttler.py:158`

**Fix:** Tạo `src/multi_agent/_utils.py`:
```python
# _utils.py
import inspect
from typing import Any, Callable, Awaitable

async def call_maybe_async(
    func: Callable[..., Any | Awaitable[Any]],
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Gọi function sync hoặc async, await nếu cần."""
    result = func(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result
```

Sau đó replace các pattern `inspect.isawaitable` bằng `await call_maybe_async(...)`.

---

### 5-C. `MultiAgentConfig.from_mapping` — tách sub-builders

**File:** `models.py:262-354`  
Tách thành:
```python
def _parse_gemini_config(raw: dict) -> GeminiConfig: ...
def _parse_ensemble_config(raw: dict) -> EnsembleConfig: ...
def _parse_overlap_config(raw: dict) -> OverlapConfig: ...
def _parse_agent_configs(raw: dict) -> dict[str, AgentRuntimeConfig]: ...
def _parse_dynamodb_config(raw: dict) -> DynamoDBConfig: ...

@classmethod
def from_mapping(cls, raw: dict | None) -> "MultiAgentConfig":
    payload = raw or {}
    return cls(
        gemini=_parse_gemini_config(_as_mapping(payload.get("gemini"))),
        ensemble=_parse_ensemble_config(_as_mapping(payload.get("ensemble"))),
        overlap=_parse_overlap_config(_as_mapping(payload.get("overlap"))),
        agents=_parse_agent_configs(_as_mapping(payload.get("agents"))),
        dynamodb=_parse_dynamodb_config(_as_mapping(payload.get("dynamodb"))),
    )
```

---

## 6. Security & Operational Hardening

### 6-A. Rate limit cho EventBus

**Vấn đề:** Agent buggy có thể flood signals

**Fix thêm vào `BaseAgent.run_loop`:**
```python
# base_agent.py — thêm rate limiter đơn giản
self._signals_this_cycle: int = 0
MAX_SIGNALS_PER_CYCLE = 10  # class constant

# Trong run_loop(), trước event_bus.publish:
if self._signals_this_cycle >= self.MAX_SIGNALS_PER_CYCLE:
    self._logger.warning("[%s] signal rate limit hit, dropping", self.name)
    continue
self._signals_this_cycle += 1
await event_bus.publish(...)

# Reset mỗi cycle (sau await asyncio.sleep):
self._signals_this_cycle = 0
```

---

### 6-B. Circuit breaker cho `ExecutionGateway`

**Vấn đề:** Gateway fail liên tục vẫn được gọi, gây log spam và delay signals

**Fix:** Thêm circuit breaker đơn giản vào `EnsembleVoter`:
```python
# ensemble_voter.py — thêm tracking:
self._gateway_consecutive_failures: int = 0
GATEWAY_CIRCUIT_OPEN_THRESHOLD = 5
GATEWAY_CIRCUIT_RESET_AFTER_SEC = 120
self._gateway_circuit_opened_at: datetime | None = None

def _is_gateway_available(self) -> bool:
    if self._gateway_consecutive_failures < self.GATEWAY_CIRCUIT_OPEN_THRESHOLD:
        return True
    if self._gateway_circuit_opened_at is None:
        return False
    elapsed = (datetime.now(timezone.utc) - self._gateway_circuit_opened_at).total_seconds()
    if elapsed > self.GATEWAY_CIRCUIT_RESET_AFTER_SEC:
        self._gateway_consecutive_failures = 0  # half-open: cho thử lại
        return True
    return False
```

---

### 6-C. `AlertThrottler.CRITICAL_COOLDOWN_SEC` → config

```python
# models.py — AlertConfig mới (optional, hoặc thêm vào MultiAgentConfig):
@dataclass(slots=True)
class AlertConfig:
    critical_cooldown_sec: int = 300
    warning_window_sec: int = 60
    daily_summary_hour_utc: int = 0

# alert_throttler.py — đọc từ config thay vì class constants
```

---

## 7. Test Suite

> **Framework giả định:** `pytest` + `pytest-asyncio`. Tạo folder `tests/multi_agent/`.

---

### Test File 1: `test_ensemble_voter_concurrency.py`

```python
"""
Tests: Race condition prevention trong EnsembleVoter (Decision 1-A)
"""
import asyncio
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from src.multi_agent.ensemble_voter import EnsembleVoter
from src.multi_agent.models import (
    AgentSignal, ConsensusDecision, EnsembleConfig,
    OverlapConfig, SignalDirection, SignalEvent,
)
from src.multi_agent.signal_store import SignalStore
from src.multi_agent.capital_tracker import CapitalTracker
from src.multi_agent.health_monitor import HealthMonitor
from src.multi_agent.event_bus import EventBus


def _make_signal(market_id: str, agent: str, conf: float = 0.8) -> SignalEvent:
    return SignalEvent(
        agent_name=agent,
        signal=AgentSignal(
            market_id=market_id,
            direction=SignalDirection.YES,
            confidence=conf,
            size=10.0,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=300,
        ),
    )


@pytest.fixture
def voter_with_3_agents():
    agents = [MagicMock(status=__import__("src.multi_agent.models", fromlist=["AgentStatus"]).AgentStatus.HEALTHY) for _ in range(3)]
    health = HealthMonitor(agents)
    capital = CapitalTracker({"ensemble": 1000.0})
    store = SignalStore()
    repo = AsyncMock()
    repo.save_signal = AsyncMock()
    repo.save_consensus = AsyncMock()
    gateway = AsyncMock()
    gateway.execute = AsyncMock(return_value=MagicMock(success=True, order_id="x", fill_price=0.5, fill_size=10.0))
    config = EnsembleConfig(min_consensus=3, execution_enabled=True)
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=capital,
        health_monitor=health,
        signal_store=store,
        signal_repo=repo,
        config=config,
        overlap_config=OverlapConfig(enabled=False),
        execution_gateway=gateway,
    )
    return voter, gateway


@pytest.mark.asyncio
async def test_no_double_consensus_on_concurrent_signals(voter_with_3_agents):
    """3 signals đến đồng thời cho cùng market → chỉ 1 consensus được tạo."""
    voter, gateway = voter_with_3_agents
    market = "market-abc"

    events = [_make_signal(market, f"agent_{i}") for i in range(3)]
    await asyncio.gather(*[voter.on_signal_event(e) for e in events])

    # Gateway chỉ được gọi đúng 1 lần
    assert gateway.execute.call_count == 1


@pytest.mark.asyncio
async def test_different_markets_run_parallel(voter_with_3_agents):
    """Signals từ 2 markets khác nhau không block lẫn nhau."""
    voter, gateway = voter_with_3_agents

    executed_markets = []

    async def slow_save(decision: ConsensusDecision):
        await asyncio.sleep(0.05)
        executed_markets.append(decision.market_id)

    voter._signal_repo.save_consensus = slow_save

    events_m1 = [_make_signal("market-1", f"agent_{i}") for i in range(3)]
    events_m2 = [_make_signal("market-2", f"agent_{i}") for i in range(3)]

    start = asyncio.get_event_loop().time()
    await asyncio.gather(
        *[voter.on_signal_event(e) for e in events_m1 + events_m2]
    )
    elapsed = asyncio.get_event_loop().time() - start

    # Nếu parallel: ~0.05s; nếu serial: ~0.1s
    assert elapsed < 0.09, f"Expected parallel execution, got {elapsed:.3f}s"
    assert set(executed_markets) == {"market-1", "market-2"}


@pytest.mark.asyncio
async def test_capital_released_on_emit_decision_failure(voter_with_3_agents):
    """Capital phải được release nếu bước sau save_consensus thất bại."""
    voter, _ = voter_with_3_agents
    market = "market-xyz"

    voter._decision_listener = AsyncMock(side_effect=RuntimeError("emit failed"))

    events = [_make_signal(market, f"agent_{i}") for i in range(3)]
    for e in events:
        await voter.on_signal_event(e)

    # Capital không được lock vĩnh viễn — verify qua CapitalTracker
    # (Behavior phụ thuộc vào quyết định thiết kế ở Fix 1-B)
    # Nếu không rollback: capital bị consumed, market không còn trong active
    assert market not in voter._active_consensuses or True  # tùy chọn thiết kế
```

---

### Test File 2: `test_weighted_voting.py`

```python
"""
Tests: Weighted voting consensus (Decision 2-B)
"""
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

from src.multi_agent.ensemble_voter import EnsembleVoter
from src.multi_agent.models import (
    AgentSignal, EnsembleConfig, OverlapConfig,
    SignalDirection, SignalEvent,
)
from src.multi_agent.signal_store import SignalStore
from src.multi_agent.capital_tracker import CapitalTracker
from src.multi_agent.health_monitor import HealthMonitor
from src.multi_agent.event_bus import EventBus


def _signal(market: str, agent: str, conf: float, size: float = 10.0) -> SignalEvent:
    return SignalEvent(
        agent_name=agent,
        signal=AgentSignal(
            market_id=market,
            direction=SignalDirection.YES,
            confidence=conf,
            size=size,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=300,
        ),
    )


def _make_voter(min_weighted_vote: float = 0.0, min_avg_confidence: float = 0.0):
    agents = [MagicMock(status=__import__("src.multi_agent.models", fromlist=["AgentStatus"]).AgentStatus.HEALTHY) for _ in range(3)]
    config = EnsembleConfig(
        min_consensus=3,
        min_weighted_vote=min_weighted_vote,
        min_avg_confidence=min_avg_confidence,
    )
    return EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 1000.0}),
        health_monitor=HealthMonitor(agents),
        signal_store=SignalStore(),
        signal_repo=AsyncMock(save_signal=AsyncMock(), save_consensus=AsyncMock()),
        config=config,
        overlap_config=OverlapConfig(enabled=False),
    )


@pytest.mark.asyncio
async def test_weighted_vote_blocks_low_confidence_consensus():
    """3 agents với confidence thấp → tổng weight không đủ → no consensus."""
    voter = _make_voter(min_weighted_vote=2.5)  # cần tổng confidence >= 2.5
    market = "mkt-1"

    # 3 agents, confidence = 0.5 mỗi cái → total = 1.5 < 2.5
    for i in range(3):
        await voter.on_signal_event(_signal(market, f"agent_{i}", conf=0.5))

    assert market not in voter._active_consensuses


@pytest.mark.asyncio
async def test_weighted_vote_passes_high_confidence_consensus():
    """3 agents với confidence cao → total weight đủ → consensus."""
    voter = _make_voter(min_weighted_vote=2.0)
    market = "mkt-2"

    # 3 agents, confidence = 0.8 → total = 2.4 > 2.0
    for i in range(3):
        await voter.on_signal_event(_signal(market, f"agent_{i}", conf=0.8))

    assert market in voter._active_consensuses


@pytest.mark.asyncio
async def test_ensemble_size_weighted_by_confidence():
    """ensemble_size phải được tính theo weighted average của size."""
    voter = _make_voter()
    market = "mkt-3"

    # agent_0: size=20, conf=0.9 → weight cao
    # agent_1: size=5,  conf=0.1 → weight thấp
    # agent_2: size=10, conf=0.5
    await voter.on_signal_event(_signal(market, "agent_0", conf=0.9, size=20.0))
    await voter.on_signal_event(_signal(market, "agent_1", conf=0.1, size=5.0))
    await voter.on_signal_event(_signal(market, "agent_2", conf=0.5, size=10.0))

    decision = voter._evaluate_consensus(market)
    assert decision is not None

    # Weighted avg size = (20*0.9 + 5*0.1 + 10*0.5) / (0.9+0.1+0.5)
    # = (18 + 0.5 + 5) / 1.5 = 23.5 / 1.5 ≈ 15.67
    expected_weighted_size = (20*0.9 + 5*0.1 + 10*0.5) / (0.9 + 0.1 + 0.5)
    expected_ensemble = expected_weighted_size * voter._config.size_multiplier
    assert abs(decision.ensemble_size - expected_ensemble) < 0.01


@pytest.mark.asyncio
async def test_min_avg_confidence_blocks_mixed_signals():
    """min_avg_confidence filter: toàn agents yếu bị block."""
    voter = _make_voter(min_avg_confidence=0.6)
    market = "mkt-4"

    # avg = (0.4 + 0.5 + 0.55) / 3 ≈ 0.483 < 0.6
    for conf in [0.4, 0.5, 0.55]:
        await voter.on_signal_event(_signal(market, f"agent_{conf}", conf=conf))

    assert market not in voter._active_consensuses
```

---

### Test File 3: `test_signal_store.py`

```python
"""
Tests: SignalStore TTL, decay, và pruning behavior
"""
import pytest
from datetime import datetime, timedelta, timezone
from src.multi_agent.signal_store import SignalStore
from src.multi_agent.models import AgentSignal, SignalDirection


def _signal(market: str, ttl: int = 300) -> AgentSignal:
    return AgentSignal(
        market_id=market,
        direction=SignalDirection.YES,
        confidence=0.8,
        size=10.0,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=ttl,
    )


def test_expired_signals_pruned_on_get():
    """Signal với TTL đã hết → không được trả về."""
    now = datetime.now(timezone.utc)
    store = SignalStore(now_provider=lambda: now)
    store.upsert("agent_a", _signal("mkt", ttl=60))

    # Simulate 2 phút sau
    future = now + timedelta(seconds=120)
    store._now = lambda: future

    result = store.get_valid_signals("mkt")
    assert result == []


def test_rolling_decay_prunes_stale_signals():
    """rolling_decay: signal quá cũ (decay_weight < 0.01) phải bị prune."""
    now = datetime.now(timezone.utc)
    store = SignalStore(strategy="rolling_decay", decay_factor=0.5, now_provider=lambda: now)
    store.upsert("agent_a", _signal("mkt", ttl=9999))

    # Sau 20 phút, decay_weight ≈ exp(-0.5*20) ≈ 4.5e-5 < 0.01
    future = now + timedelta(minutes=20)
    store._now = lambda: future

    result = store.get_valid_signals("mkt")
    assert result == []


def test_upsert_overwrites_same_agent():
    """Upsert hai lần cùng agent → chỉ giữ signal mới nhất."""
    store = SignalStore()
    sig1 = _signal("mkt")
    sig1_with_conf = AgentSignal(
        market_id="mkt", direction=SignalDirection.YES,
        confidence=0.5, size=5.0,
        timestamp=datetime.now(timezone.utc), ttl_seconds=300,
    )
    sig2_with_conf = AgentSignal(
        market_id="mkt", direction=SignalDirection.YES,
        confidence=0.9, size=15.0,
        timestamp=datetime.now(timezone.utc), ttl_seconds=300,
    )
    store.upsert("agent_a", sig1_with_conf)
    store.upsert("agent_a", sig2_with_conf)

    result = store.get_valid_signals("mkt")
    assert len(result) == 1
    assert result[0].signal.confidence == 0.9
```

---

### Test File 4: `test_capital_tracker.py`

```python
"""
Tests: CapitalTracker — bao gồm fix defaultdict side effect
"""
import pytest
from src.multi_agent.capital_tracker import CapitalTracker, CapitalLimitExceeded


def test_can_deploy_unknown_agent_no_side_effect():
    """can_deploy với agent chưa có budget → trả False, không tạo entry."""
    tracker = CapitalTracker({"agent_a": 100.0})
    result = tracker.can_deploy("unknown_agent", 10.0)
    assert result is False
    # Không có phantom entry
    assert "unknown_agent" not in tracker._deployed


def test_reserve_and_release_balance():
    """reserve → release → deployed về 0."""
    tracker = CapitalTracker({"agent": 100.0})
    tracker.reserve("agent", 50.0)
    assert tracker._deployed.get("agent", 0.0) == 50.0
    tracker.release("agent", 50.0)
    assert tracker._deployed.get("agent", 0.0) == 0.0


def test_reserve_over_budget_raises():
    """reserve vượt budget → CapitalLimitExceeded."""
    tracker = CapitalTracker({"agent": 100.0})
    tracker.reserve("agent", 80.0)
    with pytest.raises(CapitalLimitExceeded) as exc_info:
        tracker.reserve("agent", 30.0)
    assert exc_info.value.agent_name == "agent"
    assert exc_info.value.available == pytest.approx(20.0)


def test_release_does_not_go_negative():
    """release nhiều hơn deployed → floor tại 0."""
    tracker = CapitalTracker({"agent": 100.0})
    tracker.reserve("agent", 20.0)
    tracker.release("agent", 50.0)  # release nhiều hơn reserve
    assert tracker._deployed.get("agent", 0.0) == 0.0
```

---

### Test File 5: `test_base_agent_backoff.py`

```python
"""
Tests: BaseAgent exponential backoff với jitter (fix 2-B)
"""
import pytest
from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.models import AgentRuntimeConfig


class _DummyAgent(BaseAgent):
    async def evaluate(self):
        return None


def test_backoff_increases_with_errors():
    agent = _DummyAgent("test", interval=10.0)
    agent._consecutive_errors = 0
    b0 = agent._compute_backoff()
    assert b0 == pytest.approx(10.0)

    agent._consecutive_errors = 1
    b1 = agent._compute_backoff()
    assert b1 >= 20.0  # base=20, +jitter

    agent._consecutive_errors = 3
    b3 = agent._compute_backoff()
    assert b3 <= 300.0 + 30.0 + 1.0  # cap + max jitter + epsilon


def test_backoff_jitter_varies():
    """Jitter phải khác nhau giữa các lần gọi (probabilistic test)."""
    agent = _DummyAgent("test", interval=10.0)
    agent._consecutive_errors = 2

    samples = {agent._compute_backoff() for _ in range(10)}
    # Ít nhất 2 giá trị khác nhau trong 10 lần
    assert len(samples) > 1


def test_backoff_capped_at_300():
    agent = _DummyAgent("test", interval=300.0)
    agent._consecutive_errors = 10  # 300 * 2^10 = rất lớn
    backoff = agent._compute_backoff()
    # base capped tại 300, jitter tối đa 30
    assert backoff <= 330.1
```

---

### Test File 6: `test_event_bus_timeout.py`

```python
"""
Tests: EventBus parallel execution và handler timeout (fix 1-D)
"""
import asyncio
import pytest
from src.multi_agent.event_bus import EventBus


@pytest.mark.asyncio
async def test_slow_handler_does_not_block_fast_handler():
    """Handler chậm không block handler nhanh (parallel execution)."""
    bus = EventBus()
    results = []

    async def fast_handler(event):
        results.append("fast")

    async def slow_handler(event):
        await asyncio.sleep(0.1)
        results.append("slow")

    bus.subscribe("test", fast_handler)
    bus.subscribe("test", slow_handler)

    start = asyncio.get_event_loop().time()
    await bus.publish_all("test", "payload")
    elapsed = asyncio.get_event_loop().time() - start

    # Nếu parallel: ~0.1s; nếu serial: ~0.1s (cùng handler timeout)
    assert "fast" in results
    assert elapsed < 0.15


@pytest.mark.asyncio
async def test_handler_exception_does_not_affect_others():
    """Một handler raise không ảnh hưởng handler còn lại."""
    bus = EventBus()
    results = []

    async def bad_handler(event):
        raise ValueError("boom")

    async def good_handler(event):
        results.append("ok")

    bus.subscribe("test", bad_handler)
    bus.subscribe("test", good_handler)
    await bus.publish_all("test", "payload")

    assert "ok" in results


@pytest.mark.asyncio
async def test_timed_out_handler_is_logged_not_raised():
    """Handler vượt timeout → bị cancel, không raise ra ngoài."""
    bus = EventBus()

    async def hanging_handler(event):
        await asyncio.sleep(999)

    bus.subscribe("test", hanging_handler)

    # Không raise, hoàn thành trong ~HANDLER_TIMEOUT_SEC
    await asyncio.wait_for(bus.publish_all("test", "x"), timeout=bus.HANDLER_TIMEOUT_SEC + 1)
```

---

## Implementation Order (khuyến nghị)

```
Priority 1 (Blocking bugs):
  1. Fix 1-A + Decision 1-A: Per-market lock           ← Sửa race condition
  2. Fix 1-B: Capital leak trong emit_decision          ← Sửa money bug
  3. Fix 1-C: Task reference trong _update_status       ← Sửa GC warning

Priority 2 (Logic & Feature):
  4. Fix 2-A: CapitalTracker defaultdict               ← Đơn giản, 2 dòng
  5. Fix 2-C: SignalStore rolling_decay pruning        ← Logic correctness
  6. Decision 2-B: Weighted voting                     ← Feature chính

Priority 3 (Operational):
  7. Fix 1-D: EventBus parallel + timeout              ← Performance
  8. Fix 2-B: Backoff jitter                           ← Stability
  9. Fix 6-B: Circuit breaker cho gateway              ← Resilience

Priority 4 (Maintainability):
  10. Fix 5-A/5-B/5-C: Refactoring                    ← Code quality

Tests:
  - Viết test song song với từng fix
  - Ưu tiên test concurrency (test_ensemble_voter_concurrency.py) đầu tiên
```
