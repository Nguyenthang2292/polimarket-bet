# Design: Information Theory Hard Gate + Live Ledger

## Understanding Summary

- **What:** Tích hợp thesis "Information Theory on Polymarket" vào `src/live_trading` bằng một hard gate entropy/KL và một live ledger để lưu calibration/P&L sau settlement.
- **Why:** Live trading hiện đã có EV gate, longshot gate, Bayesian update, scoring, risk gate và Kelly sizing, nhưng chưa có lớp đo "edge in bits" hoặc kho dữ liệu sau settlement để kiểm chứng calibration/P&L của model.
- **Who:** Dành cho live trading operator và runtime pipeline, đặc biệt các quyết định vào lệnh sau enrichment/Bayesian update.
- **Key constraints:** Chỉ tạo design doc trong scope này; không implement code. Gate phải là hard gate ngay từ đầu khi enabled. Calibration/P&L sau settlement nằm trong scope thiết kế.
- **Non-goals:** Không rewrite execution, không thay thế `ScoringEngine`, không thêm auto-hedge, không build MaxEnt solver phức tạp, không đưa KL vào `FastScanner` MVP vì prefilter chưa có `p_model`.
- **Rollout stance:** Gate mặc định theo yêu cầu là hard gate, nhưng vẫn cần config rõ và test để có thể disable trong regression hoặc recovery.

## Assumptions

- Performance: entropy/KL/EV gate chạy in-process, không network I/O, target dưới 1ms mỗi decision.
- Scale: workload hiện tại là vài chục đến vài trăm market mỗi cycle, single-process runtime.
- Security/privacy: không thêm secret mới; không ghi raw private analysis vào ledger ngoài các metric cần cho calibration.
- Reliability: khi `INFORMATION_GATE_ENABLED=true`, gate fail-closed. Nếu gate lỗi bất ngờ, trả `SKIP` có reason thay vì tiếp tục execution.
- Maintenance: công thức toán nằm trong pure module, gate nằm trong policy module, ledger nằm trong live trading module.
- Persistence: ledger cần tồn tại qua restart vì settlement có thể đến muộn; SQLite file-backed đủ cho MVP.

## Confirmed Decisions

| Decision | Value |
|---|---|
| Scope | Chỉ tạo design doc |
| Integration approach | Additive Gate + Live Ledger |
| Entropy/KL mode | Hard gate, không chỉ shadow metric |
| Gate location | Trong `DecisionEngine.decide()` sau Bayesian update, trước `ScoringEngine` |
| Ledger requirement | Có, lưu entry/execution/settlement để tính calibration/P&L |
| Ledger storage | SQLite file-backed cho MVP |
| Prefilter scope | Không đưa KL vào prefilter MVP |
| Calibration basis | Tính theo YES probability (`p_model`) và realized YES outcome, không theo trade side |
| Early close P&L | Chỉ dùng observed payload thật; không suy đoán |
| Ledger write-before-execute | Required khi gate enabled và decision ENTER |

## Current State

Luồng live trading chính nằm trong `src/live_trading/core/runtime.py`:

```text
fetch_sports_markets
-> time/liquidity/price filter
-> optional prefilter priority queue
-> enrichment
-> BayesianUpdater
-> DecisionEngine.decide()
-> I-Ching filter
-> Nash policy
-> quote resolver
-> TradeExecutor.execute_enter()
-> LIVE_SIGNAL_EVENT
```

Các thành phần liên quan hiện có:

- `DecisionEngine` đã có EV gate, longshot gate, `ScoringEngine`, `RiskGate`, Kelly sizing.
- `BayesianUpdater` đã tạo `bayesian_posterior_yes_probability`, `base_predicted_yes_probability`, reliability và evidence hash.
- `TradeDecisionEvent` đã có `model_yes_probability`, `market_yes_probability`, `edge_score`, `final_confidence`.
- `FastScanner`/`AnomalyScorer` chỉ có market price/history/liquidity/volume, chưa có model probability.
- Live trading chính phát event execution nhưng chưa có ledger settlement/calibration riêng.
- Wallet-copy runtime có P&L/settlement flow riêng, nhưng đó là subsystem khác và không nên tái dùng trực tiếp cho live trading core.

## Recommended Architecture

```text
market fetch/filter
  -> enrichment
  -> BayesianUpdater
  -> InformationMetricsGate
  -> ScoringEngine
  -> RiskGate
  -> Kelly sizing
  -> Nash assignment
  -> quote/execution
  -> Live Information Ledger
  -> settlement reconciliation
  -> calibration/P&L update
```

`InformationMetricsGate` là lớp policy độc lập. Nó không thay `ScoringEngine`; nó quyết định market có đủ điều kiện thông tin để xét tiếp hay không.

Gate chạy sau Bayesian update để dùng xác suất cuối cùng:

```text
p_model = signal.bayesian_posterior_yes_probability
       or signal.predicted_yes_probability

p_market = candidate.implied_prob_yes
```

Nếu gate pass, `DecisionEngine` tiếp tục các gate hiện có. Nếu gate fail, `DecisionEngine` trả `SKIP` với reason rõ ràng và publish event như các skip khác.

Runtime chịu trách nhiệm ledger lifecycle:

```text
if decision.action == "ENTER":
    ledger.record_entry_decision(candidate, signal, decision)

result = execute_enter(...)
ledger.record_execution_result(decision, result, quote)
```

Settlement reconciler chạy background task, không block scan loop.

## Components

### 1. `src/pipeline/information_metrics.py`

Pure math module, không đọc env, không I/O.

API đề xuất:

```python
def clamp_probability(p: float, min_prob: float = 0.01, max_prob: float = 0.99) -> float: ...
def binary_entropy_bits(p: float) -> float: ...
def binary_kl_bits(p_model: float, p_market: float) -> float: ...
def resolve_information_side(p_model: float, p_market: float) -> str: ...
def expected_value_per_share(p_model: float, p_market: float, side: str) -> float: ...
```

Semantics:

- `binary_entropy_bits(0.5) == 1.0`.
- `binary_entropy_bits(p) == binary_entropy_bits(1-p)`.
- `binary_kl_bits(p, p) == 0`.
- EV dùng price approximation ban đầu từ `p_market`; executable-price refinement có thể dùng `quote` ở phase sau.

### 2. `src/pipeline/information_gate.py`

Policy module.

Types đề xuất:

```python
@dataclass(frozen=True)
class InformationGateConfig:
    enabled: bool
    min_kl_bits: float
    max_kl_bits: float
    min_entropy_bits: float
    max_entropy_bits: float
    require_ev_positive: bool
    prob_clip_min: float
    prob_clip_max: float

@dataclass(frozen=True)
class InformationMetrics:
    p_market: float
    p_model: float
    entropy_bits: float
    kl_bits: float
    ev_per_share: float
    side: str

@dataclass(frozen=True)
class InformationGateResult:
    approved: bool
    metrics: InformationMetrics | None
    reason: str
```

`InformationMetricsGate.evaluate(candidate, signal)` trả result deterministic, không raise ra ngoài.

### 3. `TradeDecisionEvent` extensions

Thêm optional fields để observability:

```python
information_entropy_bits: float | None = None
information_kl_bits: float | None = None
information_ev_per_share: float | None = None
information_gate_passed: bool | None = None
information_gate_reason: str | None = None
```

Các field này phục vụ `LIVE_SIGNAL_EVENT` và logs. Ledger vẫn là source of truth dài hạn cho calibration/P&L.

### 4. `src/live_trading/information_ledger.py`

SQLite-backed ledger cho live information trades.

API đề xuất:

```python
class InformationTradeLedger:
    def record_entry_decision(...): ...
    def record_execution_result(...): ...
    def record_settlement(...): ...
    def list_open_records(...): ...
```

Ledger phải idempotent theo `decision_event_id` và `order_id`.

### 5. Settlement Reconciler

Background worker chạy theo interval:

```text
open ledger records
-> query position/market settlement source
-> if resolved/closed: compute realized outcome + P&L + calibration
-> update ledger
```

Nguồn settlement có thể là:

- resolved market metadata nếu có outcome rõ;
- open/closed position provider nếu có realized P&L;
- execution/TP close payload nếu close trước settlement.

Nếu không đủ dữ liệu, giữ record `OPEN` hoặc `UNRESOLVED`.

## Gate Semantics

Config đề xuất:

```text
INFORMATION_GATE_ENABLED=true
INFORMATION_MIN_KL_BITS=0.05
INFORMATION_MAX_KL_BITS=0.30
INFORMATION_MIN_ENTROPY_BITS=0.20
INFORMATION_MAX_ENTROPY_BITS=0.98
INFORMATION_REQUIRE_EV_POSITIVE=true
INFORMATION_PROB_CLIP_MIN=0.01
INFORMATION_PROB_CLIP_MAX=0.99
```

Rules:

1. Nếu gate disabled: return approved với reason `information_gate_disabled`, không chặn flow.
2. Nếu thiếu `p_model`: fail `missing_model_probability`.
3. Nếu `p_market <= 0` hoặc `>= 1`: fail `invalid_market_probability`.
4. Nếu `entropy_bits < min_entropy_bits`: fail `entropy_below_min`.
5. Nếu `entropy_bits > max_entropy_bits`: fail `entropy_above_max`.
6. Nếu `kl_bits < min_kl_bits`: fail `kl_below_min`.
7. Nếu `kl_bits > max_kl_bits`: fail `kl_overconfidence_guard`.
8. Nếu `require_ev_positive` và `ev_per_share <= 0`: fail `ev_non_positive`.
9. Nếu tất cả qua: approved.

Reason string nên compact và machine-searchable:

```text
information_gate_failed reason=kl_below_min entropy=0.934 kl=0.012 min_kl=0.050 p_model=0.410 p_market=0.350
```

Pass reason:

```text
information_gate_passed entropy=0.934 kl=0.120 ev=0.200 side=YES
```

## Ledger Schema

SQLite table `information_trade_ledger`:

```text
id TEXT PRIMARY KEY
market_id TEXT NOT NULL
condition_id TEXT
side TEXT NOT NULL
token_id TEXT
order_id TEXT
decision_event_id TEXT UNIQUE
signal_event_id TEXT
p_market REAL NOT NULL
p_model REAL NOT NULL
entropy_bits REAL NOT NULL
kl_bits REAL NOT NULL
ev_per_share REAL NOT NULL
stake_usdc REAL
quote_price REAL
fill_price REAL
fill_size REAL
entry_status TEXT
created_at TEXT NOT NULL
executed_at TEXT
resolve_time TEXT
settlement_status TEXT NOT NULL
realized_yes_outcome INTEGER
pnl_usdc REAL
brier_score REAL
log_loss REAL
calibration_bucket TEXT
settled_at TEXT
settlement_source TEXT
error_message TEXT
```

Recommended statuses:

```text
ENTRY_DECIDED
ORDER_POSTED
ORDER_FAILED
OPEN
SETTLED
EARLY_CLOSED
UNRESOLVED
UNRESOLVED_PNL
```

P&L rule for held-to-settlement:

```text
cost = fill_price * fill_size
payout = fill_size if held side wins else 0
pnl_usdc = payout - cost
```

For early close:

- Prefer observed close payload P&L.
- If observed P&L absent, mark `UNRESOLVED_PNL`.
- Do not fabricate P&L from stale market price.

Calibration:

```text
y = 1 if YES resolved true else 0
brier_score = (p_model - y) ** 2
log_loss = -log(p_model if y == 1 else 1 - p_model)
calibration_bucket = floor(p_model * 10) / 10
```

Calibration always uses YES outcome and YES probability. Trade side only affects P&L.

## Runtime Integration Details

### `DecisionEngine.decide()`

Insert after effective probability resolution and Bayesian reason creation, before EV/longshot/scoring:

```text
information_result = information_gate.evaluate(candidate, signal)
if not information_result.approved:
    reasons.append(...)
    return SKIP
reasons.append("information_gate_passed ...")
```

The gate should be injectable for tests:

```python
DecisionEngine(..., information_gate: InformationMetricsGate | None = None)
```

If omitted, `DecisionEngine` constructs default gate from config.

### Live runtime

`LiveTradingRuntime.__init__` gets optional ledger/reconciler dependencies for tests. Production constructs them when `INFORMATION_LEDGER_ENABLED=true`.

Before execution:

```text
if decision.action == "ENTER":
    ledger.record_entry_decision(...)
```

If entry ledger write fails while information gate is enabled:

- do not execute;
- publish `LIVE_SIGNAL_EVENT` phase `SKIP` or `ERROR`;
- reason `information_ledger_entry_failed`.

After execution attempt:

```text
ledger.record_execution_result(decision, result, quote)
```

If this update fails after order placement, log critical. Reconciler must support repair by `order_id` when available.

### Event bus

`_publish_live_signal_event()` adds:

```text
information_entropy_bits
information_kl_bits
information_ev_per_share
information_gate_passed
information_gate_reason
```

Telegram summaries can remain unchanged for MVP; reasons already carry compact metrics.

## Settlement Reconciliation Design

The reconciler should be an independent async task:

```text
while running:
    open_records = ledger.list_open_records(limit=N)
    for record in open_records:
        try resolve/update
    sleep(interval)
```

Config:

```text
INFORMATION_LEDGER_ENABLED=true
INFORMATION_LEDGER_PATH=runtime/information_trade_ledger.sqlite3
INFORMATION_SETTLEMENT_RECONCILE_INTERVAL_SEC=300
INFORMATION_SETTLEMENT_MAX_RECORDS_PER_CYCLE=100
```

Resolution priority:

1. If execution failed: mark `ORDER_FAILED`.
2. If position close/TP event has observed P&L: mark `EARLY_CLOSED`.
3. If market has resolved outcome: compute held-to-settlement P&L and calibration.
4. If resolve time passed but no outcome/P&L: mark or keep `UNRESOLVED` with retry timestamp.

The first implementation can use existing providers if they expose enough data. If not, define a small protocol:

```python
class InformationSettlementProvider(Protocol):
    async def resolve_market_outcome(self, market_id: str, condition_id: str | None) -> bool | None: ...
    async def resolve_order_pnl(self, order_id: str) -> float | None: ...
```

## Error Handling

- Gate error with enabled gate: fail closed as `information_gate_error`.
- Gate disabled: no effect on existing trading semantics.
- Ledger entry write failure before execution: block execution.
- Ledger execution update failure after order post: log critical and keep runtime alive.
- Reconciler failure: log warning and retry next cycle.
- SQLite locked: use short timeout and retry; do not block scan loop indefinitely.
- Probability math: clip only inside metrics; include reason if raw probability needed future debugging.
- Existing tests: set `INFORMATION_GATE_ENABLED=false` or provide pass thresholds unless test explicitly targets the gate.

## Testing Plan

### Unit Tests

`tests/pipeline/test_information_metrics.py`

- Entropy at `0.5`, `0.95`.
- Entropy symmetry.
- KL zero when `p_model == p_market`.
- KL example around `p=0.55`, `q=0.35`.
- EV side semantics for YES and NO.

`tests/pipeline/test_information_gate.py`

- Passes valid KL/entropy/EV.
- Fails missing model probability.
- Fails invalid market probability.
- Fails low entropy.
- Fails high entropy.
- Fails low KL.
- Fails high KL overconfidence guard.
- Fails non-positive EV.

`tests/pipeline/test_decision_engine_information_gate.py`

- Gate fail returns `SKIP` before `ScoringEngine`.
- Gate pass keeps existing scoring/risk/Kelly flow.
- Decision reasons include compact metrics.
- `TradeDecisionEvent` carries information fields.

`tests/live_trading/test_information_ledger.py`

- Records entry, execution result, settlement.
- Idempotent by `decision_event_id`.
- Idempotent by `order_id`.
- Persists across reopen.
- Computes Brier/log loss/bucket.

### Integration Tests

`tests/live_trading/test_runtime_information_ledger.py`

- Runtime writes ledger before execution.
- If ledger entry write fails, executor is not called.
- Execution result updates ledger.
- `LIVE_SIGNAL_EVENT` includes information fields.
- Reconciler failure does not stop scan loop.

### Regression Tests

- Existing EV/longshot/Kelly tests remain valid with gate disabled.
- Existing live runtime tests either disable gate or create passing KL/entropy fixtures.
- No metrics/gate test performs network I/O.

## Rollout Plan

1. Implement pure metrics and gate with tests.
2. Add decision event fields and `DecisionEngine` integration.
3. Add live event payload fields.
4. Add SQLite ledger and tests.
5. Add runtime write-before-execute integration.
6. Add settlement provider protocol and reconciler.
7. Run existing pipeline/live tests with gate disabled.
8. Run new tests with gate enabled.
9. Enable gate in staging/live with conservative defaults.
10. Review calibration/P&L buckets before changing thresholds.

## Open Risks

- Live trading may not currently have a reliable market outcome source for all sports markets; settlement provider may need Gamma/CLOB/Data API mapping.
- P&L from maker orders that remain `LIVE` then fill later may require order heartbeat or fills reconciliation, not just immediate `ExecutionResultEvent`.
- `p_market` from `candidate.implied_prob_yes` is not necessarily executable price; future refinement should recompute EV with quote-side ask/bid after quote resolution.
- Hard `MAX_KL_BITS` can block rare true opportunities; this is intentional initial risk control but should be reviewed with calibration data.
- SQLite is enough for one process; if live runtime becomes multi-process, ledger needs DB locking review or migration to DynamoDB/Postgres.

## Final Design Summary

Add an information-theory hard gate to `DecisionEngine` and a persistent live ledger to `live_trading`.

The gate computes entropy, KL bits and EV from post-Bayesian model probability versus market probability. It fail-closes when enabled and blocks trades with insufficient information, excessive model divergence, invalid probability, unsuitable entropy band, or non-positive EV.

The ledger records every admitted live trade before execution, updates it with execution result, and later reconciles settlement to calculate realized P&L plus calibration metrics. This turns the thesis from a one-off document into a measurable live trading control loop: no trade passes only because it "feels" good, and every admitted prediction can later be audited against outcome and P&L.
