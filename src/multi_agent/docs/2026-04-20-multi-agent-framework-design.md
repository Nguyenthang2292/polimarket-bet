# Multi-Agent Competitive Framework — Design

**Date:** 2026-04-20  
**Status:** Design validated; Task 1-10 core framework implemented on 2026-04-20  
**Scope:** Orchestrator + 6 Agents + EnsembleVoter  

---

## Implementation Tracker

- [x] Task 1-10 (core framework) completed in codebase:
- [x] `models`, `base_agent`, `event_bus`, `capital_tracker`, `health_monitor`
- [x] `signal_store`, `signal_history_repo`, `ensemble_voter`, `orchestrator`
- [x] `control_config.yaml` extended with `multi_agent` schema
- [x] Unit + integration tests for `tests/btc_auto/multi_agent` passing
- [x] Task 19-33 (Telegram control + monitoring) completed in codebase (2026-04-22):
- [x] `telegram_router`, callback-aware listener, single-listener wiring cho `RUN_MODE=all`
- [x] Full `/agents` + `/ensemble` command matrix + interactive inline keyboard
- [x] `alert_throttler`, `config_updater`, live config apply, force-evaluate publish
- [x] Unit tests (`tests/multi_agent/*`, `tests/notifications/*`) + integration flow evaluate -> consensus -> alert

---

## Understanding Summary

- **Xây gì:** Full multi-agent competitive framework — 1 Orchestrator + 6 trading agents + 1 EnsembleVoter, toàn bộ chạy trong cùng asyncio runtime
- **Tại sao:** Tổng hợp tín hiệu từ nhiều strategy độc lập, EnsembleVoter chỉ vào lệnh khi có consensus ≥ ngưỡng động
- **Cho ai:** Internal Polymarket trading bot
- **Ràng buộc:** Hard capital limit per agent (configurable); poll CLOB API (không có WebSocket); tái dụng event bus từ `WalletCopyRuntime`
- **Non-goal:** Thiết kế chi tiết algorithm của từng agent — đây là framework/orchestration layer

---

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                     AgentOrchestrator                        │
│  ┌──────────────┐  ┌──────────────┐  ┌────────────────────┐  │
│  │CapitalTracker│  │HealthMonitor │  │TelegramController  │  │
│  └───────────── ┘  └──────────────┘  └────────────────────┘  │
│                          │                                   │
│              ┌───────────▼──────────────┐                    │
│              │         EventBus         │                    │
│              └──┬────┬────┬────┬────┬───┘                    │
│                 │    │    │    │    │                        │
│  [NewsAgent] [ArbAgent] [SniperAgent] [ReaderAgent]          │
│  [WhaleAgent] [CopycatAgent]                                 │
│                 │    │    │    │    │   (publish SignalEvent)│
│              └──┴────┴────┴────┴────┴───┘                    │
│                           │                                  │
│              ┌────────────▼─────────────┐                    │
│              │       EnsembleVoter      │                    │
│              │  SignalStore (TTL/decay) │                    │
│              │  ConsensusEvaluator      │                    │
│              │  ExecutionTrigger (2x)   │                    │
│              └────────────┬─────────────┘                    │
│                           │ persist                          │
│              ┌────────────▼─────────────┐                    │
│              │  SignalHistoryRepository │                    │
│              │       (DynamoDB)         │                    │
│              └──────────────────────────┘                    │
└──────────────────────────────────────────────────────────────┘
```

## Component Specifications

### 1. Models — `src/btc_auto/multi_agent/models.py`

```python
from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

class SignalDirection(str, Enum):
    YES = "YES"
    NO = "NO"

class AgentStatus(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"   # 1-2 consecutive errors
    FAILED = "FAILED"        # >= 3 consecutive errors

@dataclass
class AgentSignal:
    market_id: str
    direction: SignalDirection
    confidence: float           # 0.0 - 1.0
    size: float                 # suggested USD size
    timestamp: datetime
    ttl_seconds: int            # per-agent configurable
    metadata: dict = field(default_factory=dict)

@dataclass
class SignalEvent:
    agent_name: str
    signal: AgentSignal
    event_type: str = "agent_signal"

@dataclass
class ConsensusDecision:
    market_id: str
    direction: SignalDirection
    contributing_agents: list[str]
    avg_confidence: float
    ensemble_size: float        # = agent_avg_size * size_multiplier
    timestamp: datetime

@dataclass
class CapitalStatus:
    agent_name: str
    budget_limit: float
    deployed: float
    available: float
    utilization_pct: float
```

---

### 2. BaseAgent — `src/btc_auto/multi_agent/base_agent.py`

Interface chuẩn cho tất cả 6 agents. Mỗi agent chỉ cần implement `evaluate()`.

```python
from abc import ABC, abstractmethod
import asyncio
import logging
from datetime import datetime
from typing import Optional

class BaseAgent(ABC):
    """
    Abstract base for all competitive agents.
    Subclasses implement evaluate() only; run_loop() handles scheduling,
    error counting, status transitions, and event publishing.
    """

    DEGRADED_THRESHOLD = 1   # errors before DEGRADED
    FAILED_THRESHOLD = 3     # errors before FAILED

    def __init__(self, name: str, interval: float):
        self.name = name
        self.interval = interval           # seconds between evaluations
        self.status: AgentStatus = AgentStatus.HEALTHY
        self._consecutive_errors: int = 0
        self._last_evaluated: Optional[datetime] = None
        self._logger = logging.getLogger(f"agent.{name}")

    @abstractmethod
    async def evaluate(self) -> Optional[AgentSignal]:
        """
        Core agent logic. Return AgentSignal to publish, None to skip.
        Must not raise — internal exceptions are caught by run_loop.
        """
        ...

    async def run_loop(self, event_bus: "EventBus") -> None:
        """Main coroutine — runs forever until cancelled."""
        while True:
            try:
                signal = await self.evaluate()
                self._last_evaluated = datetime.utcnow()
                self._consecutive_errors = 0
                self._update_status(AgentStatus.HEALTHY)

                if signal is not None:
                    await event_bus.publish(SignalEvent(
                        agent_name=self.name,
                        signal=signal,
                    ))

            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._consecutive_errors += 1
                self._logger.exception(f"[{self.name}] evaluate() error #{self._consecutive_errors}: {e}")
                if self._consecutive_errors >= self.FAILED_THRESHOLD:
                    self._update_status(AgentStatus.FAILED)
                else:
                    self._update_status(AgentStatus.DEGRADED)

            backoff = self._compute_backoff()
            await asyncio.sleep(backoff)

    def _compute_backoff(self) -> float:
        """Exponential backoff on errors; normal interval when healthy."""
        if self._consecutive_errors == 0:
            return self.interval
        return min(self.interval * (2 ** self._consecutive_errors), 300.0)

    def _update_status(self, new_status: AgentStatus) -> None:
        if self.status != new_status:
            self._logger.info(f"[{self.name}] status {self.status} → {new_status}")
            self.status = new_status
```

---

### 3. EventBus — `src/btc_auto/multi_agent/event_bus.py`

Reuse pattern từ `wallet_copy/runtime.py`. Asyncio pub/sub, type-filtered subscription.

```python
import asyncio
from collections import defaultdict
from typing import Callable, Awaitable, Type

class EventBus:
    def __init__(self):
        self._subscribers: dict[str, list[Callable]] = defaultdict(list)

    def subscribe(self, event_type: str, handler: Callable[..., Awaitable]) -> None:
        self._subscribers[event_type].append(handler)

    async def publish(self, event) -> None:
        event_type = getattr(event, "event_type", type(event).__name__)
        for handler in self._subscribers.get(event_type, []):
            await handler(event)

    async def publish_all(self, event_type: str, event) -> None:
        """Broadcast to all subscribers, catching individual handler errors."""
        for handler in self._subscribers.get(event_type, []):
            try:
                await handler(event)
            except Exception as e:
                pass  # individual handler failure must not block others
```

---

### 4. CapitalTracker — `src/btc_auto/multi_agent/capital_tracker.py`

Enforce hard capital limit per agent. Orchestrator gọi `can_deploy()` trước khi execute.

```python
from collections import defaultdict
from typing import Dict

class CapitalLimitExceeded(Exception):
    def __init__(self, agent_name: str, requested: float, available: float):
        super().__init__(
            f"[{agent_name}] capital limit exceeded: requested ${requested:.2f}, "
            f"available ${available:.2f}"
        )
        self.agent_name = agent_name

class CapitalTracker:
    """
    Tracks deployed capital per agent and enforces configurable hard limits.
    Deployed capital is reduced when positions are closed or reset.
    """

    def __init__(self, budgets: Dict[str, float]):
        self._budgets = budgets                        # agent_name → limit
        self._deployed: Dict[str, float] = defaultdict(float)

    def can_deploy(self, agent_name: str, amount: float) -> bool:
        limit = self._budgets.get(agent_name, 0.0)
        return self._deployed[agent_name] + amount <= limit

    def reserve(self, agent_name: str, amount: float) -> None:
        if not self.can_deploy(agent_name, amount):
            available = self._budgets.get(agent_name, 0.0) - self._deployed[agent_name]
            raise CapitalLimitExceeded(agent_name, amount, available)
        self._deployed[agent_name] += amount

    def release(self, agent_name: str, amount: float) -> None:
        self._deployed[agent_name] = max(0.0, self._deployed[agent_name] - amount)

    def get_status(self) -> Dict[str, CapitalStatus]:
        result = {}
        for name, limit in self._budgets.items():
            deployed = self._deployed[name]
            result[name] = CapitalStatus(
                agent_name=name,
                budget_limit=limit,
                deployed=deployed,
                available=limit - deployed,
                utilization_pct=(deployed / limit * 100) if limit > 0 else 0.0,
            )
        return result
```

---

### 5. HealthMonitor — `src/btc_auto/multi_agent/health_monitor.py`

```python
from typing import List

class HealthMonitor:
    def __init__(self, agents: List[BaseAgent]):
        self._agents = agents

    @property
    def healthy_count(self) -> int:
        return sum(1 for a in self._agents if a.status == AgentStatus.HEALTHY)

    @property
    def total_count(self) -> int:
        return len(self._agents)

    def get_health_report(self) -> dict:
        return {
            a.name: {
                "status": a.status.value,
                "last_evaluated": a._last_evaluated.isoformat() if a._last_evaluated else None,
                "consecutive_errors": a._consecutive_errors,
            }
            for a in self._agents
        }
```

---

### 6. SignalStore — `src/btc_auto/multi_agent/signal_store.py`

Hỗ trợ hai strategy switchable qua config: `per_agent_ttl` và `rolling_decay`.

```python
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

@dataclass
class StoredSignal:
    agent_name: str
    signal: AgentSignal
    received_at: datetime
    expires_at: datetime        # only used in per_agent_ttl mode

    def age_seconds(self) -> float:
        return (datetime.utcnow() - self.received_at).total_seconds()

    def is_valid_ttl(self) -> bool:
        return datetime.utcnow() < self.expires_at

    def decay_weight(self, decay_factor: float = 0.5) -> float:
        age_minutes = self.age_seconds() / 60
        return math.exp(-decay_factor * age_minutes)


class SignalStore:
    """
    Stores the most recent signal per agent per market.
    Strategy: "per_agent_ttl" (default) | "rolling_decay" (configurable).
    """

    def __init__(self, strategy: str = "per_agent_ttl", decay_factor: float = 0.5):
        # market_id → agent_name → StoredSignal
        self._store: Dict[str, Dict[str, StoredSignal]] = {}
        self._strategy = strategy
        self._decay_factor = decay_factor

    def upsert(self, agent_name: str, signal: AgentSignal) -> None:
        market = signal.market_id
        if market not in self._store:
            self._store[market] = {}
        now = datetime.utcnow()
        from datetime import timedelta
        self._store[market][agent_name] = StoredSignal(
            agent_name=agent_name,
            signal=signal,
            received_at=now,
            expires_at=now + timedelta(seconds=signal.ttl_seconds),
        )

    def get_valid_signals(self, market_id: str) -> List[StoredSignal]:
        """Returns valid signals for a market according to active strategy."""
        bucket = self._store.get(market_id, {})
        if self._strategy == "per_agent_ttl":
            return [s for s in bucket.values() if s.is_valid_ttl()]
        elif self._strategy == "rolling_decay":
            # all signals contribute, but weight decays — caller interprets weight
            return list(bucket.values())
        return []

    def get_weighted_signals(self, market_id: str) -> List[tuple[StoredSignal, float]]:
        """For rolling_decay: return (signal, weight) pairs."""
        return [
            (s, s.decay_weight(self._decay_factor))
            for s in self.get_valid_signals(market_id)
        ]
```

---

### 7. EnsembleVoter — `src/btc_auto/multi_agent/ensemble_voter.py`

Central consensus logic. Subscribed ke EventBus, persist ke DynamoDB.

```python
import asyncio
import logging
from datetime import datetime
from typing import Optional

class EnsembleVoter:
    """
    Subscribes to all agent SignalEvents.
    Evaluates consensus after each new signal.
    Executes at size_multiplier * avg_agent_size when consensus reached.
    Persists all signals and decisions to DynamoDB.
    """

    def __init__(
        self,
        event_bus: EventBus,
        capital_tracker: CapitalTracker,
        health_monitor: HealthMonitor,
        signal_store: SignalStore,
        signal_repo: "SignalHistoryRepository",
        config: "EnsembleConfig",
    ):
        self._event_bus = event_bus
        self._capital_tracker = capital_tracker
        self._health_monitor = health_monitor
        self._signal_store = signal_store
        self._signal_repo = signal_repo
        self._config = config
        self._logger = logging.getLogger("ensemble_voter")
        self._active_consensuses: set[str] = set()  # market_ids with open position

        event_bus.subscribe("agent_signal", self.on_signal_event)

    async def on_signal_event(self, event: SignalEvent) -> None:
        self._signal_store.upsert(event.agent_name, event.signal)
        await self._signal_repo.save_signal(event.agent_name, event.signal)

        decision = self._evaluate_consensus(event.signal.market_id)
        if decision and event.signal.market_id not in self._active_consensuses:
            await self._execute_consensus(decision)

    def _evaluate_consensus(self, market_id: str) -> Optional[ConsensusDecision]:
        healthy = self._health_monitor.healthy_count
        min_consensus = max(self._config.min_consensus, int(healthy * 0.5))

        valid = self._signal_store.get_valid_signals(market_id)
        yes = [s for s in valid if s.signal.direction == SignalDirection.YES]
        no  = [s for s in valid if s.signal.direction == SignalDirection.NO]

        for direction, group in [(SignalDirection.YES, yes), (SignalDirection.NO, no)]:
            if len(group) >= min_consensus:
                avg_size = sum(s.signal.size for s in group) / len(group)
                avg_conf = sum(s.signal.confidence for s in group) / len(group)
                return ConsensusDecision(
                    market_id=market_id,
                    direction=direction,
                    contributing_agents=[s.agent_name for s in group],
                    avg_confidence=avg_conf,
                    ensemble_size=avg_size * self._config.size_multiplier,
                    timestamp=datetime.utcnow(),
                )
        return None

    async def _execute_consensus(self, decision: ConsensusDecision) -> None:
        agent_name = "ensemble"
        if not self._capital_tracker.can_deploy(agent_name, decision.ensemble_size):
            self._logger.warning(f"Ensemble capital limit reached for {decision.market_id}")
            return

        try:
            self._capital_tracker.reserve(agent_name, decision.ensemble_size)
            self._active_consensuses.add(decision.market_id)
            self._logger.info(
                f"CONSENSUS {decision.direction} on {decision.market_id} "
                f"size=${decision.ensemble_size:.2f} "
                f"agents={decision.contributing_agents}"
            )
            await self._signal_repo.save_consensus(decision)
            # TODO: plug in execution layer (py-clob-client)
        except CapitalLimitExceeded as e:
            self._logger.warning(str(e))
```

---

### 8. SignalHistoryRepository — `src/btc_auto/multi_agent/signal_history_repo.py`

DynamoDB persistence. TTL tự động expire records qua DynamoDB TTL attribute.

```python
import boto3
from datetime import datetime, timedelta
from decimal import Decimal

class SignalHistoryRepository:
    """
    Persists agent signals and ensemble decisions to DynamoDB.
    TTL attribute ensures automatic cleanup after signal_ttl_days.
    """

    def __init__(self, table_name: str, region: str, signal_ttl_days: int = 30):
        self._table = boto3.resource("dynamodb", region_name=region).Table(table_name)
        self._ttl_days = signal_ttl_days

    async def save_signal(self, agent_name: str, signal: AgentSignal) -> None:
        expire_at = int((datetime.utcnow() + timedelta(days=self._ttl_days)).timestamp())
        self._table.put_item(Item={
            "pk": f"SIGNAL#{signal.market_id}",
            "sk": f"{agent_name}#{signal.timestamp.isoformat()}",
            "agent_name": agent_name,
            "market_id": signal.market_id,
            "direction": signal.direction.value,
            "confidence": Decimal(str(signal.confidence)),
            "size": Decimal(str(signal.size)),
            "consensus_reached": False,
            "ttl": expire_at,
        })

    async def save_consensus(self, decision: ConsensusDecision) -> None:
        expire_at = int((datetime.utcnow() + timedelta(days=self._ttl_days)).timestamp())
        self._table.put_item(Item={
            "pk": f"CONSENSUS#{decision.market_id}",
            "sk": decision.timestamp.isoformat(),
            "market_id": decision.market_id,
            "direction": decision.direction.value,
            "contributing_agents": decision.contributing_agents,
            "avg_confidence": Decimal(str(decision.avg_confidence)),
            "ensemble_size": Decimal(str(decision.ensemble_size)),
            "ttl": expire_at,
        })
```

**DynamoDB Table Schema:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `pk` | String (PK) | `SIGNAL#{market_id}` hoặc `CONSENSUS#{market_id}` |
| `sk` | String (SK) | `{agent_name}#{timestamp_iso}` |
| `agent_name` | String | Tên agent |
| `market_id` | String | Polymarket market ID |
| `direction` | String | `"YES"` hoặc `"NO"` |
| `confidence` | Decimal | 0.0 – 1.0 |
| `size` | Decimal | USD size suggested |
| `consensus_reached` | Boolean | False cho agent signals |
| `ttl` | Number | Unix timestamp — DynamoDB auto-expire |

**GSI:** `agent_name-index` trên `agent_name` → query tất cả signals của một agent.

---

### 9. AgentOrchestrator — `src/btc_auto/multi_agent/orchestrator.py`

Main entry point. Khởi động tất cả coroutines, wire up event bus, expose Telegram controls.

```python
import asyncio
import logging
from typing import List

class AgentOrchestrator:
    """
    Wires all components together and starts the async runtime.
    Exposes start/stop/status controls via TelegramController.
    """

    def __init__(self, config: "MultiAgentConfig"):
        self._config = config
        self._logger = logging.getLogger("orchestrator")

        # Infrastructure
        self._event_bus = EventBus()
        budgets = {name: cfg.budget_limit for name, cfg in config.agents.items()}
        budgets["ensemble"] = config.ensemble.ensemble_budget
        self._capital_tracker = CapitalTracker(budgets)

        # Agents (only enabled ones)
        self._agents: List[BaseAgent] = self._build_agents()
        self._health_monitor = HealthMonitor(self._agents)

        # EnsembleVoter
        signal_store = SignalStore(
            strategy=config.ensemble.signal_window_strategy,
            decay_factor=config.ensemble.rolling_decay_factor,
        )
        signal_repo = SignalHistoryRepository(
            table_name=config.dynamodb.table_name,
            region=config.dynamodb.region,
            signal_ttl_days=config.dynamodb.signal_ttl_days,
        )
        self._ensemble = EnsembleVoter(
            event_bus=self._event_bus,
            capital_tracker=self._capital_tracker,
            health_monitor=self._health_monitor,
            signal_store=signal_store,
            signal_repo=signal_repo,
            config=config.ensemble,
        )

        self._tasks: List[asyncio.Task] = []

    def _build_agents(self) -> List[BaseAgent]:
        # Each agent reads its interval from config
        # Stub implementations — real agents implement evaluate()
        from .agents import (
            NewsAgent, ArbitrageAgent, SniperAgent,
            ReaderAgent, WhaleAgent, CopycatAgent,
        )
        cfg = self._config.agents
        mapping = {
            "news_reader":  (NewsAgent,      cfg.get("news_reader")),
            "arbitrage":    (ArbitrageAgent, cfg.get("arbitrage")),
            "sniper":       (SniperAgent,    cfg.get("sniper")),
            "reader":       (ReaderAgent,    cfg.get("reader")),
            "whale_hunter": (WhaleAgent,     cfg.get("whale_hunter")),
            "copycat":      (CopycatAgent,   cfg.get("copycat")),
        }
        agents = []
        for name, (cls, agent_cfg) in mapping.items():
            if agent_cfg and agent_cfg.enabled:
                agents.append(cls(name=name, interval=agent_cfg.interval_seconds, config=agent_cfg))
        return agents

    async def start(self) -> None:
        self._logger.info(f"Starting {len(self._agents)} agents")
        for agent in self._agents:
            task = asyncio.create_task(
                agent.run_loop(self._event_bus),
                name=f"agent_{agent.name}",
            )
            self._tasks.append(task)
        self._logger.info("AgentOrchestrator running")

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._logger.info("AgentOrchestrator stopped")

    def get_status(self) -> dict:
        return {
            "agents": self._health_monitor.get_health_report(),
            "capital": {
                name: vars(s)
                for name, s in self._capital_tracker.get_status().items()
            },
        }
```

---

### 10. Config Schema — `control_config.yaml` extension

```yaml
multi_agent:
  ensemble:
    min_consensus: 3              # absolute minimum
    size_multiplier: 2.0          # ensemble enters at 2x avg agent size
    ensemble_budget: 600          # capital allocated to EnsembleVoter itself
    signal_window_strategy: "per_agent_ttl"   # or "rolling_decay"
    rolling_decay_factor: 0.5     # only used when strategy = rolling_decay

  agents:
    news_reader:
      enabled: true
      interval_seconds: 300       # every 5 minutes
      budget_limit: 300           # configurable, not hardcoded
      signal_ttl_seconds: 1800    # signal valid for 30 min
      reuse: "enrichment"

    arbitrage:
      enabled: true
      interval_seconds: 120
      budget_limit: 300
      signal_ttl_seconds: 900
      reuse: "scoring"

    sniper:
      enabled: true
      interval_seconds: 30
      budget_limit: 300
      signal_ttl_seconds: 300     # sniper signals expire fast
      reuse: "signal_engine"

    reader:
      enabled: false              # disabled by default (needs RAG pipeline)
      interval_seconds: 600
      budget_limit: 300
      signal_ttl_seconds: 3600
      reuse: "iching_rag"

    whale_hunter:
      enabled: true
      interval_seconds: 60
      budget_limit: 300
      signal_ttl_seconds: 600
      reuse: "execution_dune"

    copycat:
      enabled: true
      interval_seconds: 30
      budget_limit: 300
      signal_ttl_seconds: 300
      reuse: "wallet_copy"

  dynamodb:
    table_name: "multi_agent_signals"
    region: "ap-southeast-1"
    signal_ttl_days: 30
```

---

## File Structure

```
src/btc_auto/multi_agent/
├── __init__.py
├── orchestrator.py              # AgentOrchestrator — main entry point
├── base_agent.py                # BaseAgent ABC
├── models.py                    # AgentSignal, SignalEvent, ConsensusDecision, ...
├── event_bus.py                 # Async pub/sub (reuse wallet_copy pattern)
├── capital_tracker.py           # Hard limit enforcement per agent
├── health_monitor.py            # Agent health tracking + healthy_count
├── signal_store.py              # TTL + rolling_decay strategies
├── ensemble_voter.py            # Consensus evaluation + execution trigger
├── signal_history_repo.py       # DynamoDB persistence
├── telegram_controller.py       # /status, /pause, /resume per agent
└── agents/
    ├── __init__.py
    ├── news_agent.py            # Reuses src/enrichment/enrichment_service.py
    ├── arbitrage_agent.py       # Reuses src/btc_auto/scoring/
    ├── sniper_agent.py          # Reuses src/btc_auto/signal_engine.py
    ├── reader_agent.py          # Reuses src/iching/ RAG pipeline
    ├── whale_agent.py           # Dune API + src/execution/
    └── copycat_agent.py         # Reuses src/btc_auto/wallet_copy/

tests/btc_auto/multi_agent/
├── test_base_agent.py           # run_loop, error handling, backoff
├── test_capital_tracker.py      # hard limit enforcement
├── test_health_monitor.py       # healthy_count, dynamic threshold
├── test_signal_store.py         # TTL expiry + decay weight
├── test_ensemble_voter.py       # consensus logic, min_consensus = max(3, n*0.5)
└── integration/
    └── test_orchestrator_flow.py  # full pipeline: signal → consensus → execute
```

---

## Data Flow — Signal Lifecycle

```
1. Timer fires (per agent interval)
        ↓
2. Agent.evaluate() → AgentSignal (or None)
        ↓
3. EventBus.publish(SignalEvent)
        ↓
4. EnsembleVoter.on_signal_event()
   ├── SignalStore.upsert()        (in-memory, TTL-aware)
   ├── SignalHistoryRepo.save()    (DynamoDB async)
   └── _evaluate_consensus()
            ↓
5. If consensus reached (>= max(3, healthy*0.5)):
   ├── CapitalTracker.reserve("ensemble", size)
   ├── Log + Telegram notification
   ├── SignalHistoryRepo.save_consensus()
   └── ExecutionGateway.execute(decision)
           └── Reuse src/execution/ pattern (same as WCOPY + BTCA)
               py-clob-client → headless browser → Polymarket CLOB
```

---

## Telegram Commands

Tái dụng pattern từ `WalletCopyRuntime`. Commands mới:

| Command | Action |
|---------|--------|
| `/agents status` | Health report + capital utilization tất cả agents |
| `/agents pause <name>` | Cancel coroutine của agent cụ thể |
| `/agents resume <name>` | Restart coroutine |
| `/agents capital` | Capital deployed per agent |
| `/ensemble status` | Recent consensuses, active positions |
| `/agents reset capital <name>` | Manual capital reset cho một agent cụ thể |
| `/agents reset capital all` | Reset toàn bộ capital counter (dùng khi cần emergency) |

---

## Implementation Sequence (recommended)

```
Phase 1 — Infrastructure (không có business logic)
  1. models.py
  2. event_bus.py
  3. capital_tracker.py
  4. health_monitor.py
  5. base_agent.py
  6. signal_store.py
  → Write tests trước (TDD)

Phase 2 — EnsembleVoter + DynamoDB
  7. signal_history_repo.py
  8. ensemble_voter.py
  → Integration test: publish SignalEvent → verify consensus detection

Phase 3 — Orchestrator
  9. orchestrator.py
  10. telegram_controller.py
  → Integration test: start 3 mock agents, verify ensemble fires at consensus

Phase 4 — Real agents (one at a time)
  11. sniper_agent.py    (reuse signal_engine — quickest)
  12. copycat_agent.py   (reuse wallet_copy — đã proven)
  13. news_agent.py      (reuse enrichment_service)
  14. whale_agent.py     (Dune API)
  15. arbitrage_agent.py (scoring/)
  16. reader_agent.py    (RAG — disabled by default)
```

---

## Decision Log

| # | Quyết định | Alternatives | Lý do |
|---|-----------|--------------|-------|
| 1 | Asyncio coroutines trong cùng process | Separate processes, multiprocessing | Nhẹ hơn, consistent với WalletCopyRuntime, không cần IPC |
| 2 | Event bus (pub/sub) | Shared dict, per-agent queues | Loose coupling; reuse pattern đã proven |
| 3 | Configurable signal window (per_agent_ttl / rolling_decay) | Fixed window | Sniper cần TTL ngắn; News cần TTL dài; decay là option nâng cao |
| 4 | Time-based polling | WebSocket, event-driven | Polymarket không có WebSocket API public |
| 5 | Hard capital limit via CapitalTracker | Soft limit warning only | Risk management — không muốn agent tự vượt ngân sách |
| 6 | Dynamic consensus = max(3, healthy*0.5) | Fixed threshold, suspend all | Graceful degradation — hệ thống hoạt động được dù 1-2 agents fail |
| 7 | DynamoDB cho signal history | File, PostgreSQL, in-memory | TTL auto-expire built-in; scalable; region flexible |
| 8 | New `multi_agent/` module tách biệt | Extend WalletCopyRuntime | SRP — wallet copy và multi-agent là hai concerns khác nhau |
| 9 | Budget là configurable | Hardcode $300 | $300 chỉ là example; cần flexible cho mỗi deployment |
| 10 | Execution layer reuse `src/execution/` (WCOPY + BTCA pattern) | Build mới từ đầu | Đã proven trong production; tránh duplicate execution logic |
| 11 | Capital reset: 24h auto + manual Telegram command | Chỉ manual hoặc chỉ auto | 24h auto đảm bảo không bị block mãi mãi; manual cho emergency override |
| 12 | DynamoDB table provision qua IaC (Terraform/CDK) | Create manually | Reproducible infra; dễ replicate sang staging/prod |
| 13 | IaC: AWS CDK Python, fallback boto3 script | Terraform | Cùng ngôn ngữ với project; tiện generate config từ control_config.yaml |
| 14 | `ExecutionGateway` thin wrapper | Direct import executor, route qua WalletCopyRuntime | Testable (mockable); ~20 LOC; không couple multi_agent với wallet_copy |
| 15 | Capital release event-driven (on position close) | 24h timer, cron job | Chính xác về accounting — capital freed ngay khi position đóng, không phải end-of-day |

---

## Open Questions

~~- [ ] Execution layer integration~~ → **Resolved:** Reuse `src/execution/` pattern (WCOPY + BTCA)  
~~- [ ] Capital reset~~ → **Resolved:** 24h auto reset + Telegram `/agents reset capital <name|all>`  
~~- [ ] DynamoDB table~~ → **Resolved:** Provision qua IaC (Terraform/CDK) trong repo

~~- [ ] IaC tool~~ → **Resolved:** AWS CDK (Python), fallback boto3 setup script nếu CDK chưa setup  
~~- [ ] ExecutionGateway~~ → **Resolved:** Thin wrapper `ExecutionGateway` (~20 LOC) wrap `src/execution/executor.py` — testable, không couple với wallet_copy  
~~- [ ] Capital reset~~ → **Resolved:** Event-driven — `CapitalTracker.release()` gọi khi position closed, không dùng timer. Chính xác hơn về accounting.

~~- [ ] Gemini filter nhận raw signal hay final signal~~ → **Resolved:** Nhận **raw signal data** để có đủ context

**Tất cả open questions đã resolved. Design hoàn chỉnh.**

---

## Part 2 — Sub-Agent LLM Integration & Deployment Design

*Session 2 — 2026-04-20*

---

### 11. GeminiAgentClient — `src/btc_auto/multi_agent/gemini_client.py`

Shared Gemini client, injected vào mọi agent qua constructor. Round-robin keys, web search cascade C→B→A.

```python
import asyncio
import json
import logging
from typing import Any

import google.generativeai as genai

from src.enrichment.provider_mesh.key_pool import KeyPool

_MODEL = "gemini-pro-3.1"
_SEARCH_TOOL = genai.protos.Tool(
    function_declarations=[
        genai.protos.FunctionDeclaration(
            name="search_web",
            description="Search the web for recent information about a topic",
            parameters=genai.protos.Schema(
                type=genai.protos.Type.OBJECT,
                properties={
                    "query": genai.protos.Schema(type=genai.protos.Type.STRING)
                },
                required=["query"],
            ),
        )
    ]
)


class GeminiAgentClient:
    """
    Shared Gemini client for all agents.
    - Round-robin API key rotation via KeyPool
    - Web search cascade: Function Calling → Grounding → SERP API
    - Single entry point: chat(system_prompt, user_message)
    """

    def __init__(self, key_pool: KeyPool, serp_client=None):
        self._keys = key_pool
        self._serp = serp_client      # fallback SERP API (provider_mesh)
        self._index = 0
        self._logger = logging.getLogger("gemini_client")

    def _next_key(self) -> str:
        key = self._keys.keys()[self._index % len(self._keys)]
        self._index += 1
        return key

    async def chat(
        self,
        system_prompt: str,
        user_message: str,
        enable_search: bool = True,
    ) -> str:
        """
        Primary path: Gemini Function Calling (search_web tool).
        Fallback 1: Gemini Grounding (built-in Google Search).
        Fallback 2: SERP API (provider_mesh).
        """
        if enable_search:
            try:
                return await self._chat_with_function_calling(system_prompt, user_message)
            except Exception as e:
                self._logger.warning(f"function_calling_failed: {e}, falling back to grounding")
            try:
                return await self._chat_with_grounding(system_prompt, user_message)
            except Exception as e:
                self._logger.warning(f"grounding_failed: {e}, falling back to serp")
            return await self._chat_with_serp_fallback(system_prompt, user_message)
        else:
            return await self._chat_plain(system_prompt, user_message)

    async def _chat_with_function_calling(self, system_prompt: str, user_message: str) -> str:
        genai.configure(api_key=self._next_key())
        model = genai.GenerativeModel(
            model_name=_MODEL,
            system_instruction=system_prompt,
            tools=[_SEARCH_TOOL],
        )
        chat = model.start_chat()
        response = await asyncio.to_thread(chat.send_message, user_message)

        # Handle tool call loop
        while response.candidates[0].content.parts[0].function_call.name:
            fc = response.candidates[0].content.parts[0].function_call
            if fc.name == "search_web":
                search_result = await self._execute_search(fc.args["query"])
                response = await asyncio.to_thread(
                    chat.send_message,
                    genai.protos.Content(parts=[
                        genai.protos.Part(function_response=genai.protos.FunctionResponse(
                            name="search_web",
                            response={"result": search_result},
                        ))
                    ])
                )
            else:
                break
        return response.text

    async def _chat_with_grounding(self, system_prompt: str, user_message: str) -> str:
        genai.configure(api_key=self._next_key())
        model = genai.GenerativeModel(
            model_name=_MODEL,
            system_instruction=system_prompt,
            tools=[genai.protos.Tool(google_search=genai.protos.GoogleSearch())],
        )
        response = await asyncio.to_thread(model.generate_content, user_message)
        return response.text

    async def _chat_plain(self, system_prompt: str, user_message: str) -> str:
        genai.configure(api_key=self._next_key())
        model = genai.GenerativeModel(model_name=_MODEL, system_instruction=system_prompt)
        response = await asyncio.to_thread(model.generate_content, user_message)
        return response.text

    async def _chat_with_serp_fallback(self, system_prompt: str, user_message: str) -> str:
        # Fetch via SERP, inject results into plain chat
        search_context = ""
        if self._serp:
            try:
                search_context = await self._serp.search(user_message[:200])
            except Exception:
                pass
        augmented = f"{user_message}\n\nWeb search context:\n{search_context}"
        return await self._chat_plain(system_prompt, augmented)

    async def _execute_search(self, query: str) -> str:
        if self._serp:
            return await self._serp.search(query)
        return f"[Search unavailable for: {query}]"
```

---

### 12. System Prompts & Agent Integration Patterns

#### 12a. Language Agents (Gemini = brain)

Gemini nhận raw market data + news/docs/on-chain context và trả về signal trực tiếp.

**NewsAgent** — `src/btc_auto/multi_agent/agents/news_agent.py`

```python
class NewsAgent(BaseAgent):
    SYSTEM_PROMPT = """
You are a Polymarket trading analyst specializing in news-driven market movements.
Given recent news headlines and current market odds, identify if there is a high-conviction
trading signal. Be concise and decisive.

You have access to web search — use it to verify breaking news before forming a view.

Always respond in valid JSON:
{
  "direction": "YES" | "NO" | "SKIP",
  "confidence": 0.0-1.0,
  "size_usd": <suggested position size>,
  "reasoning": "<1-2 sentences>"
}
Return SKIP if no clear edge exists.
"""

    async def evaluate(self) -> Optional[AgentSignal]:
        markets = await self._fetch_active_markets()
        for market in markets:
            prompt = (
                f"Market: {market.question}\n"
                f"Current YES price: {market.yes_price:.2%}\n"
                f"Resolution date: {market.end_date}\n"
                f"Search for recent news about this market and assess the signal."
            )
            raw = await self._gemini.chat(self.SYSTEM_PROMPT, prompt, enable_search=True)
            parsed = self._parse_json_response(raw)
            if parsed and parsed["direction"] != "SKIP":
                return AgentSignal(
                    market_id=market.id,
                    direction=SignalDirection(parsed["direction"]),
                    confidence=parsed["confidence"],
                    size=parsed["size_usd"],
                    timestamp=datetime.utcnow(),
                    ttl_seconds=self._config.signal_ttl_seconds,
                    metadata={"reasoning": parsed["reasoning"]},
                )
        return None
```

**WhaleAgent** — `src/btc_auto/multi_agent/agents/whale_agent.py`

```python
class WhaleAgent(BaseAgent):
    SYSTEM_PROMPT = """
You are a Polymarket smart-money tracker analyzing on-chain wallet behavior.
Given recent large wallet transactions (size > $500) from top-performing wallets,
identify if their collective positioning signals a high-conviction trade.

Use web search if you need broader context about the market topic.

Respond in valid JSON:
{
  "direction": "YES" | "NO" | "SKIP",
  "confidence": 0.0-1.0,
  "size_usd": <suggested size>,
  "whale_count": <number of whales aligned>,
  "reasoning": "<1-2 sentences>"
}
"""
```

**ReaderAgent** — `src/btc_auto/multi_agent/agents/reader_agent.py`

```python
class ReaderAgent(BaseAgent):
    SYSTEM_PROMPT = """
You are a Polymarket analyst specializing in official documents: SEC filings,
CBO reports, court rulings, and government publications.
Given retrieved document excerpts and the market question, determine the likely outcome
based on the documented evidence.

Respond in valid JSON:
{
  "direction": "YES" | "NO" | "SKIP",
  "confidence": 0.0-1.0,
  "size_usd": <suggested size>,
  "key_evidence": "<the specific text that drives the signal>",
  "reasoning": "<1-2 sentences>"
}
Only signal when document evidence is direct and unambiguous (confidence >= 0.7).
"""
```

---

#### 12b. Rule-Based Agents with Optional Gemini Filter

Rule-based logic chạy trước. Nếu `gemini_filter: true` trong config → pass **raw signal data** sang Gemini để confirm/reject/adjust.

**SniperAgent** — `src/btc_auto/multi_agent/agents/sniper_agent.py`

```python
class SniperAgent(BaseAgent):
    GEMINI_FILTER_PROMPT = """
You are a technical signal validator for Polymarket prediction markets.
Given raw technical indicators computed for a binary prediction market,
assess whether the signal is likely to be a genuine edge or noise.

Note: these are prediction market prices (0-1), not traditional price charts.
RSI/EMA/MACD interpretations differ from equity markets.

Input is JSON with indicator values and computed signal.
Respond in valid JSON:
{
  "valid": true | false,
  "confidence_adjustment": -0.3 to +0.3,
  "reasoning": "<1 sentence>"
}
"""

    async def evaluate(self) -> Optional[AgentSignal]:
        # Step 1: existing signal_engine rule-based logic
        raw_signal = await self._signal_engine.compute_async()
        if raw_signal is None:
            return None

        # Step 2: optional Gemini filter with raw data
        if self._config.gemini_filter and self._gemini:
            raw_data = json.dumps({
                "market_id": raw_signal.market_id,
                "yes_price": raw_signal.yes_price,
                "rsi": raw_signal.indicators.get("rsi"),
                "ema_cross": raw_signal.indicators.get("ema_cross"),
                "macd": raw_signal.indicators.get("macd"),
                "volume_spike": raw_signal.indicators.get("volume_spike"),
                "computed_direction": raw_signal.direction.value,
                "computed_confidence": raw_signal.confidence,
            })
            response = await self._gemini.chat(
                self.GEMINI_FILTER_PROMPT, raw_data, enable_search=False
            )
            verdict = self._parse_filter_response(response)
            if not verdict.valid:
                return None
            raw_signal.confidence = max(0.0, min(1.0,
                raw_signal.confidence + verdict.confidence_adjustment
            ))

        return AgentSignal(
            market_id=raw_signal.market_id,
            direction=raw_signal.direction,
            confidence=raw_signal.confidence,
            size=self._config.default_size,
            timestamp=datetime.utcnow(),
            ttl_seconds=self._config.signal_ttl_seconds,
        )
```

**ArbitrageAgent** — Gemini filter prompt:

```python
GEMINI_FILTER_PROMPT = """
You are an arbitrage opportunity validator for Polymarket.
Given a price discrepancy between Polymarket and another prediction market,
assess if this is a genuine arbitrage or likely to close before execution.

Respond in valid JSON:
{
  "valid": true | false,
  "urgency": "low" | "medium" | "high",
  "confidence_adjustment": -0.2 to +0.2,
  "reasoning": "<1 sentence>"
}
"""
```

**CopycatAgent** — Gemini filter prompt:

```python
GEMINI_FILTER_PROMPT = """
You are a copy-trade signal validator for Polymarket.
Given a wallet transaction and current market conditions,
assess if this wallet's move is worth copying right now.
Consider: market liquidity, time to resolution, recent wallet performance.

Respond in valid JSON:
{
  "valid": true | false,
  "confidence_adjustment": -0.2 to +0.2,
  "reasoning": "<1 sentence>"
}
"""
```

---

### 13. Headless Entrypoint — `src/btc_auto/multi_agent/headless.py`

Mirror chính xác pattern `wallet_copy/headless.py`: env validation → config load → signal handlers → run.

```python
from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.btc_auto.multi_agent import AgentOrchestrator, MultiAgentConfig
from src.btc_auto.multi_agent.gemini_client import GeminiAgentClient
from src.enrichment.provider_mesh.key_pool import KeyPool, parse_key_string
from src.notifications import TelegramNotifier

LOGGER = logging.getLogger(__name__)

_REQUIRED_ENV_KEYS: tuple[str, ...] = (
    "GEMINI_API_KEYS",
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_FUNDER_ADDRESS",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
)


def _project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_multi_agent_config(config_path: Path) -> dict:
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    return raw.get("multi_agent", {})


def _validate_env() -> None:
    missing = [k for k in _REQUIRED_ENV_KEYS if not os.getenv(k, "").strip()]
    if missing:
        raise RuntimeError(f"Missing required env keys: {', '.join(missing)}")


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def _shutdown(sig_name: str) -> None:
        if not stop_event.is_set():
            LOGGER.info("multi_agent_headless_shutdown_requested", extra={"signal": sig_name})
            stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _shutdown, sig.name)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_: _shutdown(sig.name))


async def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    root = _project_root()
    load_dotenv(dotenv_path=root / ".env", override=False)
    _validate_env()

    config_path = Path(os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml")))
    raw_config = _load_multi_agent_config(config_path)
    config = MultiAgentConfig.from_mapping(raw_config)

    # Build Gemini client with round-robin key pool
    gemini_keys = parse_key_string(os.getenv("GEMINI_API_KEYS", ""))
    gemini_client = GeminiAgentClient(key_pool=KeyPool(gemini_keys))

    # Build Telegram notifier
    notifier = None
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if bot_token and chat_id:
        notifier = TelegramNotifier(bot_token=bot_token, chat_id=chat_id)

    stop_event = asyncio.Event()
    orchestrator = AgentOrchestrator(
        config=config,
        gemini_client=gemini_client,
        telegram_notifier=notifier,
        stop_event=stop_event,
    )

    _install_signal_handlers(stop_event)
    LOGGER.info("multi_agent_headless_starting")

    try:
        await orchestrator.start()
        await stop_event.wait()
    finally:
        await orchestrator.stop()
        LOGGER.info("multi_agent_headless_stopped")


if __name__ == "__main__":
    asyncio.run(main())
```

---

### 14. Unified Entrypoint — `src/entrypoint.py`

`RUN_MODE` env var chọn service. Cho phép chạy cả hai đồng thời trên cùng EC2.

```python
"""
Unified process entrypoint.
RUN_MODE=wcopy         → run WalletCopy only
RUN_MODE=multi_agent   → run MultiAgent only
RUN_MODE=all           → run both concurrently (same EC2, saves cost)
"""
import asyncio
import os


async def _run_all() -> None:
    from src.btc_auto.wallet_copy.headless import main as wcopy_main
    from src.btc_auto.multi_agent.headless import main as multi_agent_main
    await asyncio.gather(wcopy_main(), multi_agent_main())


def main() -> None:
    mode = os.getenv("RUN_MODE", "wcopy").strip().lower()
    if mode == "wcopy":
        from src.btc_auto.wallet_copy.headless import main as run
        asyncio.run(run())
    elif mode == "multi_agent":
        from src.btc_auto.multi_agent.headless import main as run
        asyncio.run(run())
    elif mode == "all":
        asyncio.run(_run_all())
    else:
        raise ValueError(f"Unknown RUN_MODE: {mode!r}. Expected: wcopy | multi_agent | all")


if __name__ == "__main__":
    main()
```

---

### 15. Updated Config Schema

Bổ sung section `gemini` và field `gemini_filter` per agent vào `control_config.yaml`:

```yaml
multi_agent:
  gemini:
    model: "gemini-pro-3.1"
    api_keys_env: "GEMINI_API_KEYS"        # comma-separated in .env
    enable_search: true
    search_cascade:
      - "function_calling"                 # primary
      - "grounding"                        # fallback 1
      - "serp_api"                         # fallback 2

  ensemble:
    min_consensus: 3
    size_multiplier: 2.0
    ensemble_budget: 600
    signal_window_strategy: "per_agent_ttl"
    rolling_decay_factor: 0.5

  agents:
    news_reader:
      enabled: true
      interval_seconds: 300
      budget_limit: 300
      signal_ttl_seconds: 1800
      gemini_filter: false               # Gemini IS the brain, no separate filter
      enable_search: true

    arbitrage:
      enabled: true
      interval_seconds: 120
      budget_limit: 300
      signal_ttl_seconds: 900
      gemini_filter: true                # rule-based + Gemini validation
      enable_search: false

    sniper:
      enabled: true
      interval_seconds: 30
      budget_limit: 300
      signal_ttl_seconds: 300
      gemini_filter: true
      enable_search: false

    reader:
      enabled: false
      interval_seconds: 600
      budget_limit: 300
      signal_ttl_seconds: 3600
      gemini_filter: false
      enable_search: false               # uses RAG, not live search

    whale_hunter:
      enabled: true
      interval_seconds: 60
      budget_limit: 300
      signal_ttl_seconds: 600
      gemini_filter: false
      enable_search: true

    copycat:
      enabled: true
      interval_seconds: 30
      budget_limit: 300
      signal_ttl_seconds: 300
      gemini_filter: true
      enable_search: false

  dynamodb:
    table_name: "multi_agent_signals"
    region: "ap-southeast-1"
    signal_ttl_days: 30
```

---

### 16. Updated File Structure

```
src/
├── entrypoint.py                        # NEW — RUN_MODE=wcopy|multi_agent|all
└── btc_auto/
    └── multi_agent/
        ├── __init__.py
        ├── orchestrator.py
        ├── base_agent.py
        ├── models.py
        ├── event_bus.py
        ├── capital_tracker.py
        ├── health_monitor.py
        ├── signal_store.py
        ├── ensemble_voter.py
        ├── signal_history_repo.py
        ├── telegram_controller.py
        ├── gemini_client.py             # NEW — round-robin + search cascade
        ├── headless.py                  # NEW — AWS entrypoint (mirror wcopy pattern)
        └── agents/
            ├── __init__.py
            ├── news_agent.py            # SYSTEM_PROMPT + Gemini brain + web search
            ├── reader_agent.py          # SYSTEM_PROMPT + Gemini brain + RAG
            ├── whale_agent.py           # SYSTEM_PROMPT + Gemini brain + web search
            ├── sniper_agent.py          # signal_engine + optional GEMINI_FILTER_PROMPT
            ├── arbitrage_agent.py       # scoring/ + optional GEMINI_FILTER_PROMPT
            └── copycat_agent.py         # wallet_copy/ + optional GEMINI_FILTER_PROMPT

tests/btc_auto/multi_agent/
├── test_gemini_client.py                # NEW — mock Gemini, test cascade fallback
├── test_news_agent.py                   # NEW — mock GeminiAgentClient
├── test_sniper_agent.py                 # NEW — test filter enabled/disabled
└── integration/
    └── test_orchestrator_flow.py
```

---

### 17. Required Environment Variables

```bash
# Gemini (multi-agent)
GEMINI_API_KEYS=key1,key2,key3          # comma-separated, round-robin

# Polymarket (shared với wcopy)
POLYMARKET_PRIVATE_KEY=...
POLYMARKET_FUNDER_ADDRESS=...
POLYMARKET_API_KEY=...
POLYMARKET_API_SECRET=...
POLYMARKET_API_PASSPHRASE=...

# Telegram (shared với wcopy)
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...

# Runtime
RUN_MODE=all                            # wcopy | multi_agent | all
LOG_LEVEL=INFO
MULTI_AGENT_CONFIG_PATH=/app/control_config.yaml
```

---

### 18. Updated Decision Log (Part 2)

| # | Quyết định | Alternatives | Lý do |
|---|-----------|--------------|-------|
| 16 | Gemini = brain cho NewsAgent, ReaderAgent, WhaleAgent | Rule-based cho tất cả | Language agents cần NLU; rule-based không đủ cho news/docs/on-chain context |
| 17 | Gemini filter (optional) cho SniperAgent, ArbitrageAgent, CopycatAgent | Chỉ rule-based | Bật/tắt qua config — không force Gemini nếu rule-based đã đủ tốt |
| 18 | Gemini filter nhận raw signal data | Chỉ nhận final signal | Raw data cho Gemini đủ context để detect false positives |
| 19 | System prompt hardcode trong Python class | File .md/.txt, YAML | Đơn giản nhất; prompt là code, nên version cùng code |
| 20 | Web search cascade: Function Calling → Grounding → SERP API | Chọn 1 cố định | Resilience — function calling mạnh nhất, SERP là safety net |
| 21 | `GeminiAgentClient` shared, inject qua constructor | Global singleton | Testable (mockable per agent); isolate key rotation |
| 22 | `asyncio.to_thread()` cho Gemini SDK calls | Native async SDK | `google-generativeai` SDK sync-only; to_thread không block event loop |
| 23 | `RUN_MODE=all` chạy wcopy + multi_agent cùng asyncio.gather | 2 EC2 riêng | Tiết kiệm chi phí EC2; cả hai đều lightweight async |
| 24 | `multi_agent/headless.py` mirror `wallet_copy/headless.py` | Shared base class | YAGNI — 2 entrypoints đủ đơn giản, không cần abstraction |

---

### Part 2 Implementation Status (2026-04-20)

- [x] Task 11 - Implemented `GeminiAgentClient` (shared client + key rotation + search cascade + SERP fallback).
- [x] Task 12 - Implemented 6 agents under `multi_agent/agents` with language-agent and optional-filter patterns.
- [x] Task 13 - Implemented `multi_agent/headless.py` (env validation, config load, signal handling, graceful stop).
- [x] Task 14 - Implemented unified `src/entrypoint.py` (`RUN_MODE=wcopy|multi_agent|all`).
- [x] Task 15 - Updated config schema (`multi_agent.gemini`, `agents.*.gemini_filter`, `agents.*.enable_search`).
- [x] Task 16 - Updated file structure/exports for `agents` package and multi-agent module surface.
- [x] Task 17 - Updated `.env.example` for multi-agent env contract (`GEMINI_API_KEYS`, `RUN_MODE`, `MULTI_AGENT_CONFIG_PATH`).
- [x] Task 18 - Decision log synchronized with implemented Part 2 scope.

Short changelog (Part 2):

- Added shared Gemini integration layer for sub-agents.
- Added 6 concrete agent implementations and orchestrator wiring for Gemini injection.
- Added headless runtime + unified process entrypoint for deployment modes.
- Updated runtime config/env contracts for reproducible server startup.

---

## Part 3 — Telegram Control & Monitoring Module

*Session 3 — 2026-04-20*

### 19. Overview

Mở rộng `TelegramCommandListener` đã có để support **multi-agent control + monitoring** với:

- **25 commands** trên `/agents ...` và `/ensemble ...` namespace
- **Interactive `/help`** dùng inline keyboard
- **9 proactive alert types** với severity-based throttling
- **Router pattern** — 1 listener duy nhất dispatch updates cho wcopy và multi_agent
- **Authorization:** cùng `TELEGRAM_CHAT_ID` với wcopy (single operator)

---

### 20. Architecture

```
┌────────────────────────────────────────────────────────────────┐
│                   TelegramCommandRouter                        │
│             (src/notifications/telegram_router.py)             │
│                                                                │
│   getUpdates long-poll (single instance)                       │
│      ↓                                                         │
│   Update type?                                                 │
│   ├── message.text starts with "/" → dispatch to handler       │
│   └── callback_query → dispatch to callback handler            │
│                                                                │
│   Dispatch by prefix:                                          │
│   ├── /agents* or /ensemble*  →  MultiAgentTelegramHandler     │
│   ├── everything else         →  WCopyHandlers (existing)      │
│   └── callback data "ma:*"    →  MultiAgentCallbackHandler     │
└─────────┬──────────────────────────────────────────────────────┘
          │
┌─────────▼───────────────────────────────────────────────────────┐
│           MultiAgentTelegramHandler                             │
│       (src/btc_auto/multi_agent/telegram_controller.py)         │
│                                                                 │
│  ┌──────────────────┐  ┌────────────────┐  ┌──────────────────┐ │
│  │ CommandRegistry  │  │ AlertThrottler │  │ KeyboardBuilder  │ │
│  │  (25 commands)   │  │ (severity-based)│  │ (inline help)   │ │
│  └──────────────────┘  └────────┬───────┘  └──────────────────┘ │
│                                 │                               │
│                  EventBus subscriber (9 alert events)           │
└─────────────────────────────────────────────────────────────────┘
```

---

### 21. Extension: `TelegramCommandListener` — Add Callback Query Support

Extend existing listener để handle `callback_query` updates (cho inline keyboard).

```python
# Addition to src/notifications/telegram_command_listener.py

CallbackHandler = Callable[[str, dict], str | None | Awaitable[str | None]]
# Signature: (callback_data, raw_callback_payload) → reply text or None

class TelegramCommandListener:
    def __init__(
        self,
        *,
        bot_token: str,
        authorized_chat_id: int,
        notifier: TelegramNotifier,
        command_handlers: dict[str, CommandHandler],
        callback_handlers: dict[str, CallbackHandler] | None = None,  # NEW
        long_poll_timeout_sec: int = 30,
        confirm_window_sec: int = 30,
    ) -> None:
        ...
        self._callback_handlers = {
            str(k or "").strip().lower(): h
            for k, h in (callback_handlers or {}).items()
            if callable(h)
        }

    async def _handle_update(self, update: dict) -> None:
        # NEW: handle callback_query first
        callback = update.get("callback_query")
        if isinstance(callback, dict):
            await self._handle_callback_query(callback)
            return
        # existing message handling (unchanged)
        ...

    async def _handle_callback_query(self, callback: dict) -> None:
        data = str(callback.get("data") or "").strip()
        from_user = callback.get("from") or {}
        chat_id = int((from_user.get("id") if isinstance(from_user, dict) else 0) or 0)
        if not self._is_authorized(chat_id):
            return

        # Acknowledge callback immediately to remove loading spinner
        await self._answer_callback(callback.get("id") or "")

        # Prefix-based routing: "ma:help:control" → handler "ma"
        prefix = data.split(":", 1)[0] if ":" in data else data
        handler = self._callback_handlers.get(prefix.lower())
        if handler is None:
            return
        try:
            result = handler(data, callback)
            if asyncio.iscoroutine(result):
                result = await result
        except Exception:
            LOGGER.warning("telegram_callback_handler_failed", exc_info=True)
            return
        if result:
            await self._reply(str(result))

    async def _answer_callback(self, callback_id: str) -> None:
        if not callback_id:
            return
        url = f"https://api.telegram.org/bot{self._bot_token}/answerCallbackQuery"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(url, json={"callback_query_id": callback_id})
        except Exception:
            LOGGER.warning("telegram_answer_callback_failed", exc_info=True)
```

**Thiết kế:** callback data format `{namespace}:{action}:{arg}` — VD `ma:help:control`, `ma:pause:sniper`. Router dispatch theo `namespace` (prefix trước dấu `:`).

---

### 22. TelegramCommandRouter — `src/notifications/telegram_router.py`

Component mới, khởi tạo từ `src/entrypoint.py` khi `RUN_MODE=all`. Aggregate handlers từ tất cả services.

```python
from __future__ import annotations
import asyncio
from typing import Awaitable, Callable

from .telegram import TelegramNotifier
from .telegram_command_listener import TelegramCommandListener

CommandHandler = Callable[[list[str]], str | None | Awaitable[str | None]]
CallbackHandler = Callable[[str, dict], str | None | Awaitable[str | None]]


class TelegramCommandRouter:
    """
    Aggregates command handlers from multiple services and routes updates
    from a SINGLE long-poll listener. Used when RUN_MODE=all so wcopy and
    multi_agent share one bot token without getUpdates race.
    """

    def __init__(
        self,
        *,
        bot_token: str,
        authorized_chat_id: int,
        notifier: TelegramNotifier,
    ) -> None:
        self._commands: dict[str, CommandHandler] = {}
        self._callbacks: dict[str, CallbackHandler] = {}
        self._listener_args = {
            "bot_token": bot_token,
            "authorized_chat_id": authorized_chat_id,
            "notifier": notifier,
        }
        self._listener: TelegramCommandListener | None = None

    def register_commands(self, handlers: dict[str, CommandHandler]) -> None:
        """Called by each service at startup — names must not collide."""
        for name, handler in handlers.items():
            key = str(name or "").strip().lower().lstrip("/")
            if key in self._commands:
                raise ValueError(f"Telegram command collision: /{key}")
            self._commands[key] = handler

    def register_callbacks(self, handlers: dict[str, CallbackHandler]) -> None:
        """Callback data prefix → handler (e.g. 'ma' → multi_agent handler)."""
        for prefix, handler in handlers.items():
            key = str(prefix or "").strip().lower()
            if key in self._callbacks:
                raise ValueError(f"Telegram callback prefix collision: {key}")
            self._callbacks[key] = handler

    async def run(self, stop_event: asyncio.Event) -> None:
        self._listener = TelegramCommandListener(
            **self._listener_args,
            command_handlers=self._commands,
            callback_handlers=self._callbacks,
        )
        await self._listener.run(stop_event)
```

**Usage in entrypoint:**

```python
# src/entrypoint.py  (when RUN_MODE=all)
router = TelegramCommandRouter(
    bot_token=os.getenv("TELEGRAM_BOT_TOKEN"),
    authorized_chat_id=int(os.getenv("TELEGRAM_CHAT_ID")),
    notifier=shared_notifier,
)
router.register_commands(wcopy_runtime.get_telegram_handlers())
router.register_commands(multi_agent_orchestrator.get_telegram_handlers())
router.register_callbacks({"ma": multi_agent_orchestrator.handle_callback})
# Then: asyncio.gather(wcopy_runtime.run(), orchestrator.run(), router.run(stop_event))
```

---

### 23. Command Namespace & Name Mapping

Commands dùng **flat key** (không nested) do `TelegramCommandListener` chỉ parse first token sau `/`. Ta map tên đầy đủ (`agents status`) thành key flat (`agents_status`) bằng cách **parse trong handler**:

```python
# Workaround: register a single handler "/agents" that dispatches by first arg

self._commands["agents"] = self._dispatch_agents_command     # args = ["status", ...]
self._commands["ensemble"] = self._dispatch_ensemble_command # args = ["status", ...]
```

User gõ `/agents status` → listener parse → `command="agents"`, `args=["status"]` → handler `_dispatch_agents_command(args)` dispatch tiếp.

---

### 24. Full Command Set (25 commands)

#### Group 1 — Control (5)

| Command | Args | Action | Confirm |
|---------|------|--------|---------|
| `/agents pause` | `<name\|all>` | Cancel coroutine của agent | No |
| `/agents resume` | `<name\|all>` | Restart coroutine | No |
| `/agents kill` | — | Dừng toàn bộ multi_agent runtime | **Yes** |
| `/agents restart` | — | Restart toàn bộ multi_agent runtime | **Yes** |
| `/agents reset` | `capital <name\|all>` | Reset CapitalTracker counter | Yes if `all` |

#### Group 2 — Monitoring (4)

| Command | Args | Action |
|---------|------|--------|
| `/agents status` | — | Overview: mỗi agent 1 dòng — status icon + capital utilization |
| `/agents health` | — | Detailed: consecutive_errors, last_evaluated, last_signal |
| `/agents capital` | — | Table: agent / budget / deployed / available / % |
| `/ensemble status` | — | Active consensuses, recent decisions, ensemble capital |

#### Group 3 — Signal & Performance (3)

| Command | Args | Action |
|---------|------|--------|
| `/agents signals` | `[name] [limit=10]` | Recent signals (from DynamoDB) — per agent or all |
| `/agents performance` | `[24h\|7d\|30d]` | Win rate + PnL per agent over window |
| `/ensemble history` | `[limit=20]` | Recent consensus decisions với outcome |

#### Group 4 — Configuration & Debug (4)

| Command | Args | Action |
|---------|------|--------|
| `/agents config` | `<name>` | Show agent's full config block |
| `/agents set` | `<name> <param> <value>` | Live update + **persist** `control_config.yaml` |
| `/agents filter` | `<name> on\|off` | Shortcut for `set <name> gemini_filter on/off` |
| `/agents evaluate` | `<name>` | Force immediate `evaluate()` — **actually publishes** signal nếu có |

#### Help (1)

| Command | Args | Action |
|---------|------|--------|
| `/agents help` | — | Interactive menu với inline keyboard |

**`/ensemble status|history|help` = aliases** — cùng dispatcher.

---

### 25. Interactive `/help` — Inline Keyboard Design

```
┌─ /agents help ────────────────────────────┐
│                                           │
│ 🤖 Multi-Agent Control & Monitoring       │
│ Chọn nhóm commands bên dưới:              │
│                                           │
│ ┌───────────────┬───────────────┐         │
│ │ 🎛 Control     │ 📊 Monitor   │         │
│ └───────────────┴───────────────┘         │
│ ┌───────────────┬───────────────┐         │
│ │ 📈 Signals    │ ⚙️ Config    │         │
│ └───────────────┴───────────────┘         │
│ ┌───────────────────────────────┐         │
│ │       🏠 Agents quick status  │         │
│ └───────────────────────────────┘         │
└───────────────────────────────────────────┘

Click "Control" → callback data "ma:help:control":
┌─ Control commands ─────────────────────────┐
│ /agents pause <name|all>                   │
│ /agents resume <name|all>                  │
│ /agents kill            (requires confirm) │
│ /agents restart         (requires confirm) │
│ /agents reset capital <name|all>           │
│                                            │
│ ┌───────────────────────────────┐          │
│ │       ⬅ Back to menu         │          │
│ └───────────────────────────────┘          │
└────────────────────────────────────────────┘
```

**KeyboardBuilder code:**

```python
class KeyboardBuilder:
    @staticmethod
    def main_menu() -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "🎛 Control", "callback_data": "ma:help:control"},
                    {"text": "📊 Monitor", "callback_data": "ma:help:monitor"},
                ],
                [
                    {"text": "📈 Signals", "callback_data": "ma:help:signals"},
                    {"text": "⚙️ Config", "callback_data": "ma:help:config"},
                ],
                [
                    {"text": "🏠 Quick status", "callback_data": "ma:status:quick"},
                ],
            ]
        }

    @staticmethod
    def back_button() -> dict:
        return {
            "inline_keyboard": [[
                {"text": "⬅ Back to menu", "callback_data": "ma:help:main"}
            ]]
        }
```

---

### 26. Alert Throttler — Severity-based

```python
# src/btc_auto/multi_agent/alert_throttler.py

from enum import Enum
from datetime import datetime, timedelta
from collections import defaultdict
from dataclasses import dataclass, field

class AlertSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"

@dataclass
class Alert:
    event_type: str
    severity: AlertSeverity
    title: str
    detail: str
    timestamp: datetime = field(default_factory=datetime.utcnow)
    dedupe_key: str = ""             # used for per-event cooldown

# Mapping from 9 events → severity
EVENT_SEVERITY = {
    "agent_failed":           AlertSeverity.CRITICAL,
    "capital_limit_hit":      AlertSeverity.CRITICAL,
    "consensus_reached":      AlertSeverity.CRITICAL,
    "consensus_closed":       AlertSeverity.CRITICAL,
    "gemini_total_failure":   AlertSeverity.CRITICAL,
    "ensemble_capital_limit": AlertSeverity.CRITICAL,
    "agent_degraded":         AlertSeverity.WARNING,   # added (from Gemini cascade)
    "gemini_fallback":        AlertSeverity.WARNING,
    "agent_recovered":        AlertSeverity.INFO,
    "threshold_changed":      AlertSeverity.INFO,
    "daily_summary":          AlertSeverity.INFO,      # scheduled, not event
}


class AlertThrottler:
    """
    Severity-based alert delivery:
    - CRITICAL: flush immediately
    - WARNING: aggregate over 60s window, flush as a single grouped message
    - INFO:    queued, flushed in daily summary at 00:00 UTC
    """

    WARNING_WINDOW_SEC = 60
    DAILY_SUMMARY_HOUR_UTC = 0          # midnight UTC
    CRITICAL_COOLDOWN_SEC = 300         # same dedupe_key can't re-fire within 5 min

    def __init__(self, notifier: "TelegramNotifier"):
        self._notifier = notifier
        self._warning_buffer: list[Alert] = []
        self._info_buffer: list[Alert] = []
        self._last_critical: dict[str, datetime] = {}
        self._logger = logging.getLogger("alert_throttler")

    async def submit(self, alert: Alert) -> None:
        if alert.severity == AlertSeverity.CRITICAL:
            await self._handle_critical(alert)
        elif alert.severity == AlertSeverity.WARNING:
            self._warning_buffer.append(alert)
        else:  # INFO
            self._info_buffer.append(alert)

    async def _handle_critical(self, alert: Alert) -> None:
        key = alert.dedupe_key or alert.event_type
        last = self._last_critical.get(key)
        now = datetime.utcnow()
        if last and (now - last).total_seconds() < self.CRITICAL_COOLDOWN_SEC:
            return  # deduped
        self._last_critical[key] = now
        await self._notifier.send_async(self._format_critical(alert), level="error")

    async def run_flusher(self, stop_event: asyncio.Event) -> None:
        """Background coroutine: flush WARNING buffer every 60s, INFO daily."""
        while not stop_event.is_set():
            await asyncio.sleep(self.WARNING_WINDOW_SEC)
            await self._flush_warnings()
            if self._is_daily_summary_time():
                await self._flush_daily()

    async def _flush_warnings(self) -> None:
        if not self._warning_buffer:
            return
        buf, self._warning_buffer = self._warning_buffer, []
        grouped = self._group_by_event_type(buf)
        msg = "⚠️ *Warning Aggregation* (last 60s)\n\n" + self._format_grouped(grouped)
        await self._notifier.send_async(msg, level="warning")

    async def _flush_daily(self) -> None:
        if not self._info_buffer:
            return
        buf, self._info_buffer = self._info_buffer, []
        msg = "📊 *Daily Summary* " + datetime.utcnow().strftime("%Y-%m-%d") + "\n\n"
        msg += self._format_daily(buf)
        await self._notifier.send_async(msg, level="info")

    def _is_daily_summary_time(self) -> bool:
        now = datetime.utcnow()
        # Simple check: hit once per day between 00:00 and 00:01
        return now.hour == self.DAILY_SUMMARY_HOUR_UTC and now.minute == 0
```

**Event → Alert flow:**

- `EnsembleVoter.on_consensus_reached()` → `alert_throttler.submit(Alert("consensus_reached", CRITICAL, ...))`
- `BaseAgent._update_status(FAILED)` → submit CRITICAL alert
- `GeminiAgentClient._chat_with_serp_fallback()` (when reached) → submit WARNING "gemini_fallback"
- Daily summary: scheduled by `alert_throttler.run_flusher()`

---

### 27. Response Format Standards

**Markdown + emoji conventions:**

| Concept | Format |
|---------|--------|
| Healthy agent | `🟢 news_reader` |
| Degraded agent | `🟡 sniper` |
| Failed agent | `🔴 whale_hunter` |
| Critical alert | `🚨 ...` |
| Warning | `⚠️ ...` |
| Info | `ℹ️ ...` |
| Success | `✅ ...` |
| Failure | `❌ ...` |
| Capital 0-70% | `🟢` |
| Capital 70-90% | `🟡` |
| Capital > 90% | `🔴` |

**Example `/agents status` response:**

```
🤖 *Multi-Agent Status*  (as of 14:32:05 UTC)

🟢 news_reader    cap: 🟢 $127/$300  (42%)   last: 2m ago
🟢 arbitrage      cap: 🟢 $85/$300   (28%)   last: 1m ago
🟡 sniper         cap: 🟡 $245/$300  (81%)   err: 1
🔴 whale_hunter   cap: 🟢 $60/$300   (20%)   err: 3 FAILED
⚪ reader         disabled
🟢 copycat        cap: 🟢 $180/$300  (60%)   last: 30s ago

*Ensemble:* 2 active positions, $380/$600 (63%)
*Consensus threshold:* 3 (healthy=4)
```

**Auto-split long messages** — Telegram limit 4096 chars; router splits tại line boundary, send sequential.

---

### 28. Live Config Update — `/agents set` Persistence

```python
# src/btc_auto/multi_agent/config_updater.py

import yaml
import shutil
from pathlib import Path
from datetime import datetime

_LIVE_UPDATABLE_PARAMS = {
    "budget_limit",        # CapitalTracker.update_budget(name, value)
    "gemini_filter",       # agent reads flag at each evaluate()
    "signal_ttl_seconds",  # new signals use new TTL
    "enable_search",
}
_RESTART_REQUIRED_PARAMS = {
    "interval_seconds",    # changes asyncio sleep
    "enabled",             # use /agents pause/resume instead
}


class ConfigUpdater:
    def __init__(self, config_path: Path, orchestrator: "AgentOrchestrator"):
        self._path = Path(config_path)
        self._orchestrator = orchestrator

    def update(self, agent_name: str, param: str, value: str) -> str:
        if param in _RESTART_REQUIRED_PARAMS:
            return f"❌ Param `{param}` requires restart. Use /agents restart after YAML edit."
        if param not in _LIVE_UPDATABLE_PARAMS:
            return f"❌ Unknown param `{param}`. Valid: {sorted(_LIVE_UPDATABLE_PARAMS)}"

        # Atomic write: backup → modify → replace
        raw = yaml.safe_load(self._path.read_text(encoding="utf-8")) or {}
        agents_section = raw.setdefault("multi_agent", {}).setdefault("agents", {})
        if agent_name not in agents_section:
            return f"❌ Unknown agent `{agent_name}`"

        parsed = self._parse_value(param, value)
        old_value = agents_section[agent_name].get(param)
        agents_section[agent_name][param] = parsed

        backup = self._path.with_suffix(f".yaml.bak.{int(datetime.utcnow().timestamp())}")
        shutil.copy2(self._path, backup)
        tmp = self._path.with_suffix(".yaml.tmp")
        tmp.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        tmp.replace(self._path)

        # Apply to running orchestrator
        self._orchestrator.apply_live_config(agent_name, param, parsed)

        return f"✅ `{agent_name}.{param}` updated: `{old_value}` → `{parsed}` (backup: {backup.name})"

    @staticmethod
    def _parse_value(param: str, raw: str) -> object:
        raw = str(raw).strip()
        if param in {"gemini_filter", "enable_search"}:
            return raw.lower() in {"on", "true", "1", "yes"}
        if param in {"budget_limit", "signal_ttl_seconds"}:
            return float(raw) if "." in raw else int(raw)
        return raw
```

---

### 29. Force-Evaluate — `/agents evaluate <name>`

Không dryrun. Bypass schedule, trigger `agent.evaluate()` immediately. Signal (nếu có) được publish lên EventBus như bình thường — có thể trigger consensus.

```python
async def _handle_cmd_evaluate(self, args: list[str]) -> str:
    if not args:
        return "❌ Usage: /agents evaluate <name>"
    name = args[0].strip().lower()
    agent = self._orchestrator.get_agent(name)
    if agent is None:
        return f"❌ Unknown agent `{name}`"
    if agent.status == AgentStatus.FAILED:
        return f"❌ Agent `{name}` is FAILED — resume first."

    signal = None
    try:
        signal = await asyncio.wait_for(agent.evaluate(), timeout=30)
    except asyncio.TimeoutError:
        return f"⚠️ `{name}` evaluate() timeout after 30s"
    except Exception as e:
        return f"❌ `{name}` evaluate() error: {e}"

    if signal is None:
        return f"ℹ️ `{name}` evaluated — no signal produced"

    # Actually publish — may trigger consensus
    await self._event_bus.publish(SignalEvent(agent_name=name, signal=signal))
    return (
        f"✅ `{name}` published signal:\n"
        f"  market: `{signal.market_id}`\n"
        f"  direction: {signal.direction.value}\n"
        f"  confidence: {signal.confidence:.2f}\n"
        f"  size: ${signal.size:.2f}"
    )
```

---

### 30. Updated File Structure

```
src/
├── entrypoint.py                       # UPDATED — wire TelegramCommandRouter when RUN_MODE=all
├── notifications/
│   ├── telegram.py                     # existing
│   ├── telegram_command_listener.py    # UPDATED — add callback_query support
│   └── telegram_router.py              # NEW — aggregates handlers across services
└── btc_auto/
    └── multi_agent/
        ├── telegram_controller.py      # UPDATED — 25 commands + inline keyboard
        ├── alert_throttler.py          # NEW — severity-based alert delivery
        ├── config_updater.py           # NEW — /agents set YAML persistence
        └── keyboard_builder.py         # NEW — inline keyboard layouts

tests/
├── notifications/
│   ├── test_telegram_command_listener.py  # UPDATED — add callback_query tests
│   └── test_telegram_router.py            # NEW — collision detection, dispatch
└── btc_auto/multi_agent/
    ├── test_telegram_controller.py        # NEW — 25 command dispatch
    ├── test_alert_throttler.py            # NEW — severity routing, dedupe, aggregation
    ├── test_config_updater.py             # NEW — atomic write, backup, live apply
    └── test_keyboard_builder.py           # NEW — keyboard structure
```

---

### 31. Decision Log (Part 3)

| # | Quyết định | Alternatives | Lý do |
|---|-----------|--------------|-------|
| 25 | Namespace prefix `/agents` `/ensemble` | Single shared listener, separate bots | Rõ ràng, không xung đột với wcopy's `/pause`, `/status`; không cần bot thứ 2 |
| 26 | Full 4 command groups (~25) | MVP 2 groups | Operator cần đủ control + monitoring; scope rõ từ đầu |
| 27 | Interactive `/help` với inline keyboard | Flat help, hierarchical | UX tốt nhất; cần extend listener nhưng 1 lần |
| 28 | Router pattern (single listener, dispatch by prefix) | Shared listener, separate bots, webhook | Không cần refactor wcopy; không cần infra public HTTP |
| 29 | Severity-based throttling | Per-event cooldown, aggregation window | Critical ngay + Warning aggregate + Info daily — balance đúng |
| 30 | 9 alert events | Fewer alerts | Full observability; severity tránh spam |
| 31 | Extend `TelegramCommandListener` cho callback_query | Fork riêng cho multi_agent | Reuse auth, rate-limit, confirm flow đã proven |
| 32 | Register `/agents` + `/ensemble` là 2 command, dispatch subcommand trong handler | Register từng tên đầy đủ | Listener chỉ parse first token; workaround chuẩn |
| 33 | `/agents set` persist vào `control_config.yaml` với backup | Chỉ in-memory | Config thay đổi survive restart; backup tránh mất data |
| 34 | `/agents evaluate` actually publish signal | Dryrun only | User explicit ask; debug mode có `/agents set filter off` |
| 35 | Live-updatable params limited set (4 params) | Tất cả | Some params (interval) require asyncio restart — explicit error |

**Implementation status (2026-04-22):**
- Implemented: Decisions 25, 26, 27, 28, 29, 31, 32, 33, 34, 35.
- Deferred in current scope: none.

---

### 32. Implementation Sequence (Part 3)

```
Phase 5 — Telegram Extension (sau Phase 3 Orchestrator)
  1. Extend TelegramCommandListener với callback_query support + tests
  2. TelegramCommandRouter + collision detection tests
  3. Update entrypoint để dùng router khi RUN_MODE=all

Phase 6 — Multi-Agent Telegram Controller
  4. AlertThrottler + severity tests
  5. KeyboardBuilder
  6. MultiAgentTelegramHandler — 25 commands (subdivide by group)
  7. ConfigUpdater với atomic write

Phase 7 — Integration
  8. Wire AlertThrottler vào EventBus (9 event types)
  9. Wire ConfigUpdater vào Orchestrator.apply_live_config()
  10. End-to-end test: force evaluate → consensus → alert fired
```

**Sequence verification (2026-04-22):**
- [x] Listener callback support
- [x] Router
- [x] Entry-point wiring
- [x] Controller expansion
- [x] Alert wiring
- [x] Config updater + evaluate command

---

### 33. Open Questions (Part 3)

**Tất cả đã resolve:**

~~- [ ] Force-evaluate: dryrun hay publish~~ → **Publish signal** (không dryrun)  
~~- [ ] `/agents set` persistence~~ → **Persist vào `control_config.yaml`** với backup

**All open questions resolved.**
