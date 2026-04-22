# CopycatSignalProvider & ArbitrageSignalProvider — Design

Date: 2026-04-21  
Last updated: 2026-04-22  
Status: Implemented

Related:

- `src/multi_agent/docs/2026-04-20-multi-agent-runtime-provider-mapping.md`

---

## 1. Context & Mục tiêu

Hai provider cuối cùng cần implement để hoàn thiện multi-agent runtime:

| Agent | Provider file | Trạng thái |
|---|---|---|
| `copycat` | `src/multi_agent/providers/copycat_signal_provider.py` | ✅ Implemented |
| `arbitrage` | `src/multi_agent/providers/arbitrage_signal_provider.py` | ✅ Implemented |

Cả hai provider đều:

- Là async callable `() → dict[str, Any] | None` (trả 1 signal tốt nhất hoặc None)
- Được inject vào agent qua `raw_signal_provider` parameter
- Không thay đổi core logic của `CopycatAgent` / `ArbitrageAgent`

---

## 2. CopycatSignalProvider

### 2.1 Cơ chế tổng thể

```
WalletActivityMonitor
  ↓ (detect NewPositionEvent)
  ├─→ signal_queue (WalletCopyRuntime, existing)
  └─→ EventBus.publish(event)          ← thêm mới

CopycatSignalProvider
  ↑ subscribe("NewPositionEvent", handler)  ← init time
  buffer: list[NewPositionEvent]            ← accumulate giữa các cycle
  __call__() → pick best → clear buffer → return dict | None
```

**Lý do chọn EventBus fan-out:**  
Không share queue trực tiếp giữa 2 runtime. Provider độc lập, không phụ thuộc vào `WalletCopyRuntime` đang chạy. Nếu monitor chưa chạy, buffer rỗng → provider trả `None` → agent trả `None` (graceful degradation).

### 2.2 Ranking logic

Mỗi cycle, `__call__()` drain toàn bộ buffer, pick signal tốt nhất theo:

```
score(event) = event.wallet_score * event.size_usdc
```

Sau khi pick, buffer bị clear. Events không được chọn bị bỏ (tránh stale signals từ nhiều cycles trước).

### 2.3 Config

```python
@dataclass
class CopycatSignalProviderConfig:
    min_wallet_score: float = 60.0    # bỏ qua wallet dưới ngưỡng score
    max_buffer_size: int = 100        # giới hạn buffer để tránh unbounded growth
    event_type: str = "NewPositionEvent"  # khớp với EventBus routing
```

### 2.4 Schema output

```json
{
  "market_id": "<market_id>",
  "direction": "YES|NO",
  "confidence": 0.0,
  "size": 120.5,
  "wallet": "<wallet_address>"
}
```

- `confidence = min(wallet_score / 100.0, 1.0)` — normalized từ score
- `size = event.size_usdc` — pass-through để agent dùng position sizing

### 2.5 Edge cases

| Tình huống | Hành vi |
|---|---|
| Buffer rỗng | Trả `None` |
| Monitor chưa chạy / EventBus chưa publish | Buffer rỗng → `None` |
| Tất cả events dưới `min_wallet_score` | Bị filter tại `_handle_event` → buffer rỗng → `None` |
| Buffer overflow (`> max_buffer_size`) | Drop oldest (FIFO eviction) |
| `max_buffer_size=0` | Clamps to 1 internally — `max_size = max(int(cfg.max_buffer_size), 1)` — một event luôn được chứa |
| Nhiều events cùng cycle | Pick best by score, discard rest |

### 2.6 File cần tạo/sửa

| File | Thay đổi |
|---|---|
| `src/multi_agent/providers/copycat_signal_provider.py` | **MỚI** — `CopycatSignalProvider` + config |
| `src/wallet_copy/monitor.py` | **SỬA** — inject optional `event_bus`, publish sau khi push vào queue |
| `src/multi_agent/orchestrator.py` | **SỬA** — khởi tạo provider, pass `self._event_bus` |

---

## 3. ArbitrageSignalProvider

### 3.1 Cơ chế tổng thể

```
PolymarketGammaClient.fetch_markets(active_only=True)
  ↓ list[RawMarket]  (bao gồm no_price, best_bid, best_ask — xem §3.4)
  ↓ filter: liquidity >= min_liquidity
  ↓ score mỗi market theo composite = P1*w1 + P2*w2
  ↓ sort descending
  ↓ pick top-1 nếu composite >= min_spread_pct
  → return dict | None
```

### 3.2 Phương pháp tính spread

#### P1 — Implied spread (yes+no ≠ 1.0)

Gamma API trả `outcomePrices = ["yes_price", "no_price"]` — giá mid của 2 token riêng biệt từ CLOB. Do order book YES và NO được quote độc lập, tổng `yes_price + no_price` có thể ≠ 1.0.

```
p1_spread = abs(yes_price + no_price - 1.0)
p1_score  = min(p1_spread / P1_NORM, 1.0)
```

- `P1_NORM = 0.05` (default): spread 5% → confidence = 1.0
- Mispricing direction (xem `_infer_direction`):
  - `implied_yes = 1.0 - no_price`
  - Nếu `yes_price < implied_yes` → YES underpriced → direction = `YES`
  - Nếu `yes_price > implied_yes` → YES overpriced → direction = `NO`
  - Tie (`yes_price == implied_yes`): fallback → `YES` nếu `yes_price < 0.5`, ngược lại `NO`

#### P2 — Bid/Ask spread của YES token

```
p2_spread = max(best_ask_yes - best_bid_yes, 0.0)
p2_score  = min(p2_spread / P2_NORM, 1.0)
```

- `P2_NORM = 0.10` (default): spread 10% → confidence = 1.0
- Direction: giống P1 (dùng `yes_price` vs 0.5 làm fallback nếu P1 inconclusive)
- Nếu `best_bid = 0` và `best_ask = 0` (Gamma không trả): P2 score = 0.0

#### Composite score

```
weighted   = p1_weight * p1_score + p2_weight * p2_score
composite  = weighted / (p1_weight + p2_weight)   # normalize → [0, 1]
```

Config defaults: `p1_weight=0.6, p2_weight=0.4` (sum = 1.0, tương đương unnormalized với defaults này).

Chia cho `total_weight` đảm bảo composite luôn trong [0, 1] dù operator dùng custom weights tùy ý (e.g. `p1=2.0, p2=1.0`).

**Mode switch:** Nếu `p2_weight=0` → chỉ dùng P1. Nếu `p1_weight=0` → chỉ dùng P2.

### 3.3 Config

```python
@dataclass
class ArbitrageSignalProviderConfig:
    p1_weight: float = 0.6          # weight cho implied spread
    p2_weight: float = 0.4          # weight cho bid/ask spread
    p1_norm: float = 0.05           # spread 5% = P1 score 1.0
    p2_norm: float = 0.10           # spread 10% = P2 score 1.0
    min_spread_pct: float = 0.02    # composite score tối thiểu để emit signal
    min_liquidity: float = 1_000.0  # bỏ qua market thanh khoản thấp
    top_n: int = 1                  # số candidates trả về (hiện tại = 1)
```

### 3.4 Schema output

```json
{
  "market_id": "<market_id>",
  "direction": "YES|NO",
  "confidence": 0.0,
  "size": 0.0,
  "spread_pct": 0.0
}
```

- `confidence = composite_score` (đã normalize về [0, 1])
- `size = 0.0` — ArbitrageAgent không biết position size, để Gemini filter quyết định
- `spread_pct = composite_score` — metadata cho agent/voter

### 3.5 Edge cases

| Tình huống | Hành vi |
|---|---|
| Gamma trả `[]` | Provider trả `None` |
| Không market nào pass `min_liquidity` | Provider trả `None` |
| Best composite < `min_spread_pct` | Provider trả `None` (tránh signal nhiễu) |
| `best_bid=0, best_ask=0` | P2 score = 0.0, chỉ dùng P1 |
| `outcomePrices` không có index 1 | `no_price` fallback = `1.0 - yes_price` → P1 spread = 0 |
| `p1_weight + p2_weight = 0` | Raise `ValueError` tại init |
| `yes_price == implied_yes` (tie) | Fallback direction: `YES` nếu `yes_price < 0.5`, ngược lại `NO` |
| `top_n=0` | Clamps to 1 internally — `top_n = max(int(cfg.top_n), 1)` — luôn xét ít nhất 1 candidate |

### 3.6 File cần tạo/sửa

| File | Thay đổi |
|---|---|
| `src/multi_agent/providers/arbitrage_signal_provider.py` | **MỚI** — `ArbitrageSignalProvider` + config |
| `src/ingestion/gamma_client.py` | **SỬA** — thêm `no_price`, `best_bid`, `best_ask` vào `RawMarket` + `_parse_raw` |
| `src/multi_agent/orchestrator.py` | **SỬA** — khởi tạo provider, wire vào `ArbitrageAgent` |

---

## 4. Thay đổi RawMarket

```python
@dataclass(frozen=True)
class RawMarket:
    market_id: str
    condition_id: str
    question: str
    yes_price: float
    no_price: float        # MỚI — outcomePrices[1], fallback = 1.0 - yes_price
    best_bid: float        # MỚI — bestBid từ Gamma, fallback = 0.0
    best_ask: float        # MỚI — bestAsk từ Gamma, fallback = 0.0
    liquidity: float
    volume: float
    closes_at: datetime
    token_yes: str
    token_no: str
    tags: frozenset[str] = field(default_factory=frozenset)
```

Trong `_parse_raw`:

```python
no_price = self._coerce_float(payload.get("outcomePrices"), index=1, default=round(1.0 - yes_price, 6))
best_bid  = self._coerce_float(payload.get("bestBid"),  default=0.0)
best_ask  = self._coerce_float(payload.get("bestAsk"),  default=0.0)
```

**Backward compatibility:** Tất cả caller của `RawMarket` hiện tại chỉ dùng `yes_price`, `liquidity`, `volume`, `closes_at`. Thêm fields mới không breaking.

---

## 5. Thay đổi WalletActivityMonitor

```python
class WalletActivityMonitor:
    def __init__(
        self,
        *,
        repo: WalletCopyRepository,
        signal_queue: asyncio.Queue[NewPositionEvent],
        monitor_config: WalletCopyMonitorConfig,
        event_bus: EventBus | None = None,   # MỚI — optional, backward compatible
        data_api_host: str = _DATA_API_HOST,
    ) -> None:
        ...
        self._event_bus = event_bus
```

Trong `run_once`, sau khi put vào queue:

```python
for event in events:
    await self._signal_queue.put(event)
    if self._event_bus is not None:
        await self._event_bus.publish(event)  # fan-out
```

`EventBus.publish()` dùng `type(event).__name__` = `"NewPositionEvent"` làm event_type khi không có attribute `event_type` trên dataclass.

---

## 6. Wiring trong AgentOrchestrator

```python
# Trong __init__:
self._copycat_provider = CopycatSignalProvider(event_bus=self._event_bus)
self._arbitrage_provider = ArbitrageSignalProvider(gamma_client=self._gamma_client)

# Trong _default_agent_factory:
if name == "copycat":
    return CopycatAgent(
        interval=cfg.interval_seconds,
        config=cfg,
        gemini_client=self._gemini_client,
        raw_signal_provider=self._copycat_provider,
        name=name,
    )
if name == "arbitrage":
    return ArbitrageAgent(
        interval=cfg.interval_seconds,
        config=cfg,
        gemini_client=self._gemini_client,
        raw_signal_provider=self._arbitrage_provider,
        name=name,
    )
```

`WalletActivityMonitor` được khởi tạo bên ngoài `AgentOrchestrator` (trong `WalletCopyRuntime` hoặc entrypoint). Cần pass `event_bus=orchestrator.event_bus` tại điểm khởi tạo đó. `AgentOrchestrator` cần expose `event_bus` property:

```python
@property
def event_bus(self) -> EventBus:
    return self._event_bus
```

---

## 7. Decision Log

| Quyết định | Alternatives | Lý do chọn |
|---|---|---|
| CopycatProvider dùng EventBus (B3) | B1: shared queue, B2: fan-out tại monitor | Không coupling trực tiếp, broadcast tự nhiên, graceful khi monitor chưa chạy |
| ArbitrageProvider chỉ Polymarket (Y) | X: cross-platform vs Kalshi/Manifold | Không cần external API, đủ signal từ Gamma, đơn giản hơn nhiều |
| Cả P1 và P2 với weighted config | Chỉ P1 hoặc chỉ P2 | Linh hoạt tune, có thể disable từng method qua weight=0 |
| Provider trả 1 dict (M2, best signal) | M1: trả list, agent iterate | Giữ nguyên CopycatAgent/ArbitrageAgent core không đổi |
| Buffer clear sau mỗi cycle | Keep events qua nhiều cycles | Tránh stale signal, mỗi cycle là snapshot mới |
| `no_price` fallback = `1.0 - yes_price` | Bỏ qua market | P1 gracefully = 0 thay vì crash hay bỏ market |

---

## 8. Implementation order

1. **Sửa `RawMarket`** — thêm `no_price`, `best_bid`, `best_ask` + `_parse_raw`. Ít rủi ro nhất, không breaking.
2. **Tạo `ArbitrageSignalProvider`** — độc lập, chỉ cần `PolymarketGammaClient`.
3. **Sửa `WalletActivityMonitor`** — thêm optional `event_bus`, backward compatible.
4. **Tạo `CopycatSignalProvider`** — phụ thuộc EventBus đã ready.
5. **Wire orchestrator** — thêm 2 provider + expose `event_bus` property.
6. **Điều chỉnh entrypoint** — pass `event_bus` vào `WalletActivityMonitor` init.

---

## 9. Post-Implementation Fixes (2026-04-22)

Sau khi implementation, 5 issues được phát hiện qua code review và fixed:

| # | Issue | Fix |
|---|---|---|
| F1 | Cả hai provider thiếu `_logger` — không log buffer overflow, filter drops, signal emitted | Thêm module-level `_logger = logging.getLogger(__name__)` vào cả hai file |
| F2 | `CopycatSignalProvider` không log khi event bị drop (min_score) hoặc buffer overflow | Thêm `_logger.debug(...)` trong `_handle_event()` cho từng trường hợp |
| F3 | `ArbitrageSignalProvider` không log khi no candidates / best score below threshold / signal emitted | Thêm `_logger.info/debug(...)` trong `__call__()` |
| F4 | §3.2 composite formula thiếu bước `/total_weight` — gây hiểu nhầm với custom weights | Sửa formula, giải thích lý do normalize |
| F5 | `_infer_direction` tie-break (`yes_price == implied_yes`) và `max_buffer_size=0`/`top_n=0` clamp không được document | Thêm vào §2.5 và §3.5 edge case tables; thêm §3.2 direction bullet |

### Decision Log bổ sung

| # | Quyết định | Lý do |
|---|---|---|
| F1-F3 | Module-level `_logger` (không phải instance var) | Convention nhất quán với toàn bộ `providers/` package |
| F2 | Log ở `DEBUG` (không `INFO`) cho filter/overflow drops | Expected hot path — không cần production noise |
| F3 | Log ở `INFO` cho `no_candidates` và `signal_emitted` | Operator cần biết provider có đang hoạt động không |
| F4 | Giữ nguyên implementation (normalize), chỉ sửa doc | Normalize luôn tốt hơn — [0,1] invariant không phụ thuộc operator weights |
| F5 | Tie-break fallback `yes_price < 0.5 → YES` | Semantic: thị trường có more uncertainty về YES → bet YES side khi price thấp |

## 10. Tests

| Test | Behaviour được lock |
|---|---|
| `test_copycat_returns_best_signal_from_buffer` | Ranking theo `wallet_score * size_usdc`, output schema |
| `test_copycat_returns_none_when_buffer_empty` | Empty buffer → `None` |
| `test_copycat_filters_low_score_wallets` | `wallet_score < min_wallet_score` → bị drop tại `_handle_event` |
| `test_copycat_clears_buffer_after_call` | Buffer cleared sau mỗi `__call__()` |
| `test_copycat_logs_candidates_drained` | `copycat_provider_candidates_drained=N` emitted tại INFO |
| `test_copycat_logs_event_dropped_below_min_score` | Drop log emitted tại DEBUG khi score thấp |
| `test_copycat_buffer_overflow_drops_oldest` | Buffer overflow → oldest dropped (FIFO) |
| `test_copycat_max_buffer_size_zero_clamps_to_one` | `max_buffer_size=0` → vẫn chứa 1 event |
| `test_copycat_dict_event_coercion` | Dict payload → coerced thành `NewPositionEvent` |
| `test_arbitrage_returns_signal_for_best_market` | P1/P2 scoring, output schema, direction logic |
| `test_arbitrage_returns_none_when_no_market_passes_liquidity` | Tất cả thấp hơn `min_liquidity` → `None` |
| `test_arbitrage_returns_none_below_min_spread` | Best score < `min_spread_pct` → `None` |
| `test_arbitrage_direction_yes_when_underpriced` | `yes_price < implied_yes` → direction = `YES` |
| `test_arbitrage_logs_no_candidates` | `arbitrage_provider no_candidates` emitted tại INFO |
| `test_arbitrage_logs_signal_emitted` | `arbitrage_provider_signal_emitted` emitted tại INFO |
| `test_arbitrage_composite_normalizes_with_custom_weights` | Custom weights `p1=2.0, p2=1.0` → composite ∈ [0, 1] |
| `test_arbitrage_direction_tie_break_yes_when_price_below_half` | `yes_price == implied_yes, yes_price < 0.5` → `YES` |
| `test_arbitrage_direction_tie_break_no_when_price_above_half` | `yes_price == implied_yes, yes_price > 0.5` → `NO` |
