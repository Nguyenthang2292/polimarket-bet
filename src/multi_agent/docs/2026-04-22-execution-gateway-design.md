# Phase D — Execution Gateway Wiring cho EnsembleVoter

Date: 2026-04-22  
Last updated: 2026-04-22  
Status: Implemented  
Related:

- `src/multi_agent/ensemble_voter.py` — TODO đã được thay thế
- `src/multi_agent/execution_gateway.py` — MỚI
- `src/execution/trade_executor.py` — dùng nguyên trạng
- `src/execution/quote_resolver.py` — dùng nguyên trạng
- `src/multi_agent/docs/2026-04-20-multi-agent-runtime-provider-mapping.md` — Phase D trong roadmap

---

## 1. Vấn đề cụ thể

`EnsembleVoter._execute_consensus()` hiện tại dừng tại:

```python
await self._signal_repo.save_consensus(decision)
# TODO: execution gateway wiring in Task 11+
```

`ConsensusDecision` được log và persist DynamoDB nhưng không có lệnh trade nào được đặt. `TradeExecutor` và `PolymarketQuoteResolver` tồn tại sẵn nhưng chưa được nối vào `EnsembleVoter`.

---

## 2. Design Overview

```
EnsembleVoter._execute_consensus(ConsensusDecision)
  │
  ├─→ CapitalTracker.reserve()          [đã có]
  ├─→ _active_consensuses.add()         [đã có]
  ├─→ signal_repo.save_consensus()      [đã có — audit trail]
  │
  └─→ ExecutionGateway.execute(TradeDecisionEvent)    ← THÊM MỚI
        │
        ├─→ PolymarketQuoteResolver.resolve()  → ExecutionQuote
        └─→ TradeExecutor.execute_enter()      → ExecutionResultEvent
              ├── success → log, capital giữ nguyên
              └── failure → release capital, remove from active_consensuses
```

**Không inject trực tiếp `TradeExecutor` vào `EnsembleVoter`** — dùng Protocol `ExecutionGateway` để tách dependency. `EnsembleVoter` chỉ cần biết 1 method `execute(decision) → result`.

---

## 3. Files thay đổi

| File | Thay đổi |
|---|---|
| `src/multi_agent/execution_gateway.py` | **MỚI** — `ExecutionGateway` Protocol + `PolymarketExecutionGateway` |
| `src/multi_agent/ensemble_voter.py` | Inject `ExecutionGateway | None`, bổ sung logic sau `save_consensus()` |
| `src/multi_agent/models.py` | Thêm `execution_enabled: bool = False` vào `EnsembleConfig` |
| `src/multi_agent/orchestrator.py` | Nhận optional `execution_gateway`, pass vào `EnsembleVoter` |
| `src/entrypoint.py` | Wire `PolymarketExecutionGateway` nếu có credentials |

---

## 4. ExecutionGateway Protocol + Concrete Class

```python
# src/multi_agent/execution_gateway.py

from __future__ import annotations
from typing import Protocol
from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent


class ExecutionGateway(Protocol):
    async def execute(self, decision: TradeDecisionEvent) -> ExecutionResultEvent: ...


class PolymarketExecutionGateway:
    def __init__(
        self,
        quote_resolver: PolymarketQuoteResolver,
        trade_executor: TradeExecutor,
    ) -> None:
        self._resolver = quote_resolver
        self._executor = trade_executor

    async def execute(self, decision: TradeDecisionEvent) -> ExecutionResultEvent:
        # QuoteResolutionError propagates → caller xử lý
        quote = await self._resolver.resolve(decision)
        return await self._executor.execute_enter(decision, quote)
```

`QuoteResolutionError` không bị catch ở đây — để nó bubble up vào `_execute_consensus` để xử lý thống nhất với các lỗi khác.

---

## 5. ConsensusDecision → TradeDecisionEvent mapping

```python
def _to_trade_decision(decision: ConsensusDecision) -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id=decision.market_id,
        action="ENTER",
        side=decision.direction.value,          # "YES" | "NO"
        stake_usdc=decision.ensemble_size,
        profile="ensemble",
        sizing_mode="fixed_ensemble",
        reasons=[f"agent:{a}" for a in decision.contributing_agents],
    )
```

---

## 6. `_execute_consensus` sau khi update

```python
async def _execute_consensus(self, decision: ConsensusDecision) -> None:
    # [đã có] capital check + reserve
    if not self._capital_tracker.can_deploy("ensemble", decision.ensemble_size):
        self._logger.warning("ensemble capital limit reached for market=%s", decision.market_id)
        return
    try:
        self._capital_tracker.reserve("ensemble", decision.ensemble_size)
    except CapitalLimitExceeded:
        self._logger.warning("ensemble reserve failed for market=%s", decision.market_id)
        return

    self._active_consensuses.add(decision.market_id)

    # [đã có] audit trail — lưu trước khi execute
    try:
        self._logger.info(
            "CONSENSUS %s on %s size=%.4f avg_conf=%.4f contributors=%s",
            decision.direction.value,
            decision.market_id,
            decision.ensemble_size,
            decision.avg_confidence,
            len(decision.contributing_agents),
        )
        await self._signal_repo.save_consensus(decision)
    except Exception:
        self._active_consensuses.discard(decision.market_id)
        self._capital_tracker.release("ensemble", decision.ensemble_size)
        self._logger.exception("save_consensus failed market=%s", decision.market_id)
        return

    # [MỚI] execution gateway
    if self._execution_gateway is None or not self._config.execution_enabled:
        # dry-run mode — consensus logged + persisted, không trade thật
        self._logger.info("execution_gateway=none market=%s (dry-run)", decision.market_id)
        return

    trade_decision = _to_trade_decision(decision)
    try:
        result = await self._execution_gateway.execute(trade_decision)
    except Exception:
        self._active_consensuses.discard(decision.market_id)
        self._capital_tracker.release("ensemble", decision.ensemble_size)
        self._logger.exception("execution_gateway_error market=%s", decision.market_id)
        return

    if result.success:
        self._logger.info(
            "execution_success market=%s order_id=%s fill_price=%.4f fill_size=%.4f",
            decision.market_id,
            result.order_id,
            result.fill_price or 0.0,
            result.fill_size or 0.0,
        )
        # Capital giữ nguyên — release khi position close (ngoài scope Phase D)
    else:
        self._active_consensuses.discard(decision.market_id)
        self._capital_tracker.release("ensemble", decision.ensemble_size)
        self._logger.warning(
            "execution_failed market=%s error=%s", decision.market_id, result.error_message
        )
```

### Capital lifecycle

| Trạng thái | Capital | `_active_consensuses` |
|---|---|---|
| `save_consensus` fail | released | removed |
| `gateway=None` / `execution_enabled=False` | **giữ** | **giữ** (dry-run vẫn block double-execute) |
| `gateway.execute()` exception | released | removed |
| `execute()` → `result.success=False` | released | removed (cho phép retry cycle sau) |
| `execute()` → `result.success=True` | **giữ** | **giữ** |

> Lý do dry-run giữ capital: tránh consensus flood khi test. Operator muốn test không tốn capital có thể set `ensemble_budget` thấp.

---

## 7. EnsembleConfig — thêm `execution_enabled`

```python
@dataclass(slots=True)
class EnsembleConfig:
    min_consensus: int = 3
    size_multiplier: float = 2.0
    ensemble_budget: float = 600.0
    signal_window_strategy: str = "per_agent_ttl"
    rolling_decay_factor: float = 0.5
    execution_enabled: bool = False   # MỚI — default False, phải opt-in tường minh
```

Trong `from_mapping`:

```python
ensemble = EnsembleConfig(
    ...
    execution_enabled=_as_bool(ensemble_raw.get("execution_enabled"), False),
)
```

**Default `False`** — safety. Operator set `execution_enabled: true` trong `control_config.yaml` để bật live trading.

---

## 8. AgentOrchestrator — nhận optional gateway

```python
class AgentOrchestrator:
    def __init__(
        self,
        config: MultiAgentConfig,
        *,
        agent_factory: AgentFactory | None = None,
        signal_repo: SignalHistoryRepository | None = None,
        gemini_client: GeminiAgentClient | None = None,
        telegram_notifier: object | None = None,
        stop_event: asyncio.Event | None = None,
        execution_gateway: ExecutionGateway | None = None,   # MỚI
    ) -> None:
        ...
        self._ensemble = EnsembleVoter(
            ...
            execution_gateway=execution_gateway,   # pass through
        )
```

---

## 9. entrypoint.py — wire gateway khi có credentials

```python
# Trong _build_orchestrator() hoặc tương đương:

execution_gateway = None
if config.multi_agent.ensemble.execution_enabled:
    from src.execution.quote_resolver import PolymarketQuoteResolver
    from src.execution.trade_executor import TradeExecutor
    from src.multi_agent.execution_gateway import PolymarketExecutionGateway

    quote_resolver = PolymarketQuoteResolver()
    trade_executor = TradeExecutor(
        order_builder=order_builder,   # existing — đã có trong entrypoint
        clob_client=clob_client,       # existing
    )
    execution_gateway = PolymarketExecutionGateway(quote_resolver, trade_executor)

orchestrator = AgentOrchestrator(
    config=config.multi_agent,
    ...,
    execution_gateway=execution_gateway,
)
```

---

## 10. Edge cases

| Scenario | Behavior |
|---|---|
| `execution_enabled=False` (default) | Dry-run — log + persist, không trade |
| `execution_gateway=None` và `execution_enabled=True` | Log warning, không crash — safety fallback |
| `QuoteResolutionError` (price out of range, token missing) | Exception catch → release capital → remove from active → retry cho phép cycle sau |
| `result.success=False` (CLOB reject) | Release capital → remove active → retry allowed |
| `result.success=True` sau đó position close ở nơi khác | Capital release nằm ngoài scope Phase D — cần Phase E (position lifecycle) |
| `_active_consensuses` không clear khi `success=True` | Double-execute guard giữ nguyên per session — đúng cho production |

---

## 11. Non-goals

- Không implement position lifecycle (EXIT, take profit) — đó là Phase E
- Không thay đổi `TradeExecutor` hay `PolymarketQuoteResolver` — dùng nguyên trạng
- Không thêm retry logic vào gateway — backoff đã có ở `BaseAgent.run_loop`
- Không expose execution result lên Telegram — Phase D chỉ wiring, notification là optional follow-up

---

## 12. Decision Log

| Quyết định | Alternatives | Lý do |
|---|---|---|
| Protocol `ExecutionGateway` (không inject `TradeExecutor` trực tiếp) | Inject `TradeExecutor` + `QuoteResolver` vào `EnsembleVoter` | Tách dependency, dễ mock trong test, `EnsembleVoter` không import `execution` package |
| `execution_enabled=False` default | Default True | Safety — không vô tình trade thật khi deploy staging |
| Dry-run giữ capital và `_active_consensuses` | Release khi dry-run | Tránh consensus flood; operator muốn test mà không tốn capital thì dùng `ensemble_budget` thấp |
| `save_consensus` trước `execute` | Execute trước rồi mới save | Audit trail tồn tại kể cả khi execution crash — không mất trace |
| `success=False` → release capital + remove active | Giữ lại để investigate | Cho phép retry tự nhiên qua agent cycle; operator thấy log `execution_failed` |
| `QuoteResolutionError` không catch trong gateway | Catch và trả `ExecutionResultEvent(success=False)` | Caller xử lý thống nhất mọi exception qua 1 try/except block |

---

## 13. Implementation order

1. **`src/multi_agent/execution_gateway.py`** — Protocol + `PolymarketExecutionGateway`. Không phụ thuộc gì thay đổi.
2. **`src/multi_agent/models.py`** — thêm `execution_enabled` vào `EnsembleConfig` + parse trong `from_mapping`. Không breaking.
3. **`src/multi_agent/ensemble_voter.py`** — inject gateway, thay thế TODO bằng logic đầy đủ. Core change.
4. **`src/multi_agent/orchestrator.py`** — thêm param `execution_gateway`, pass through. Mechanical.
5. **`src/entrypoint.py`** — wire gateway khi `execution_enabled=True`. Phụ thuộc tất cả trên xong.

---

## 14. Post-Implementation Notes (2026-04-22)

### Deviations from design (cải tiến)

| # | Design gốc | Implementation thực tế | Lý do tốt hơn |
|---|---|---|---|
| D1 | Wire gateway trong `entrypoint.py` | `_build_execution_gateway()` trong `headless.py` | `headless.py` là runtime layer đúng cho multi-agent; `entrypoint.py` chỉ delegate |
| D2 | `if gateway is None or not enabled` → 1 log | Tách thành 2 check riêng với log message khác nhau | Operator phân biệt "cố ý tắt" vs "misconfigured" |

### Files đã tạo/sửa thực tế

| File | Thay đổi |
|---|---|
| `src/multi_agent/execution_gateway.py` | MỚI — `ExecutionGateway` Protocol + `PolymarketExecutionGateway` |
| `src/multi_agent/ensemble_voter.py` | Thêm `execution_gateway` param, thay thế TODO bằng full logic |
| `src/multi_agent/models.py` | `execution_enabled: bool = False` trong `EnsembleConfig` + parse |
| `src/multi_agent/orchestrator.py` | `execution_gateway` param + pass-through |
| `src/multi_agent/headless.py` | `_build_execution_gateway()` — lazy import, env key check, init gateway |
| `src/entrypoint.py` | Gọi `_build_execution_gateway()` từ headless, pass vào `AgentOrchestrator` |

### `_build_execution_gateway()` trong headless.py

Thực tế tốt hơn design — có thêm:
- `_REQUIRED_EXECUTION_ENV_KEYS` check (Polymarket credentials) trước khi khởi tạo
- Lazy imports toàn bộ execution modules (không load khi `execution_enabled=False`)
- `try/except` toàn bộ init block → trả `None` thay vì crash khi credentials sai format
- Log `multi_agent_headless_execution_gateway_enabled` khi thành công

### Tests

| File | Tests | Coverage |
|---|---|---|
| `tests/multi_agent/test_execution_gateway.py` | 2 | `PolymarketExecutionGateway`: happy path, `QuoteResolutionError` propagation |
| `tests/multi_agent/test_ensemble_voter_execution.py` | 15 | `_to_trade_decision` mapping; dry-run; gateway=None; success; failure; exception; save_consensus failure |
