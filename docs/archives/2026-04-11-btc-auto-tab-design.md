# BTC Auto Trading Tab — Design Document

**Date:** 2026-04-11  
**Status:** Validated Design (Pre-Implementation)  
**Author:** Brainstorming session

---

## 1. Understanding Summary

| # | Hạng mục | Chi tiết |
|---|----------|----------|
| 1 | **Mục tiêu** | Tab auto trade Polymarket BTC Up/Down 5-min |
| 2 | **Entry filter** | CCXT signal (score ≥ 65) → confirm Polymarket selected-side ratio đạt ngưỡng% (`UP -> YES`, `DOWN -> NO`) |
| 3 | **Signal engine** | Binance BTC/USDT, composite scoring từ nhiều chỉ báo kỹ thuật |
| 4 | **Scoring config** | Trọng số config trong UI + preset profiles: Momentum / Trend / Volatility |
| 5 | **Sizing** | Fixed USDC/lệnh hoặc Kelly Criterion — chọn trong UI |
| 6 | **Session** | Manual start từ UI, auto-stop khi đạt TP% hoặc SL% |
| 7 | **TP / SL** | % trên vốn ban đầu session → cancel tất cả, stop ngay |
| 8 | **Concurrency** | 1 lệnh tại một thời điểm — chờ kết quả 5 phút mới xét tiếp |
| 9 | **Market** | Auto-discover BTC Up/Down 5-min active market trên Polymarket |
| 10 | **Persistence** | Session state lưu DynamoDB |

---

## 2. Assumptions

| ID | Assumption |
|----|------------|
| A1 | Poll Binance CCXT mỗi **30 giây** để lấy candle data mới nhất (1m timeframe, 50 candles) |
| A2 | Score ngưỡng vào lệnh default **≥ 65/100** |
| A3 | Polymarket selected-side ratio: default min **52%**, max **75%** (`UP -> YES`, `DOWN -> NO`, tránh EV thấp khi quá lệch) |
| A4 | Session state lưu DynamoDB với prefix `btc_auto_*` |
| A5 | Sử dụng CLOB client hiện có (`src/execution/clob_client.py`) để execute |
| A6 | Không trade trực tiếp trên Binance — chỉ lấy data CCXT, execute trên Polymarket |
| A7 | Fractional Kelly (50% Kelly) để giảm variance |
| A8 | Candle timeframe: 1 phút (đủ granular cho 5-min market) |

---

## 3. Non-Goals

- Không trade BTC futures/spot trực tiếp trên Binance
- Không chạy nhiều session song song
- Không tích hợp LLM enrichment (Grok/Gemini) vào signal này
- Không auto-restart session sau khi TP/SL hit
- Không hỗ trợ altcoin khác ngoài BTC

---

## 4. Design Decision: Approach Chọn

**Approach 1 — Modular Architecture** được chọn.

| Lý do |
|-------|
| Consistent với kiến trúc hiện tại (`paper_trading/`, `hedge/` đều tách module riêng) |
| Testable độc lập (unit test từng component) |
| Signal engine có thể tái sử dụng cho asset khác sau này |
| Panel GUI giữ vai trò thin layer, không chứa business logic |

---

## 5. Architecture Overview

```
src/
├── btc_auto/
│   ├── __init__.py
│   ├── signal_engine.py      # CCXT fetch + composite indicator scoring
│   ├── session_manager.py    # State machine session (IDLE/RUNNING/STOPPED)
│   ├── market_finder.py      # Polymarket auto-discover BTC 5-min markets
│   └── executor.py           # Order placement via CLOB client
│
└── gui/panels/
    └── btc_auto.py           # DearPyGUI panel (thin UI layer)
```

**Config extension:**
```yaml
# control_config.yaml — thêm section mới
btc_auto:
  enabled: false
  signal:
    ccxt_exchange: binance
    symbol: BTC/USDT
    timeframe: 1m
    candles_lookback: 50
    poll_interval_sec: 30
    score_threshold: 65
    preset_profile: momentum  # momentum | trend | volatility | custom
    weights:
      rsi: 30
      ema_cross: 25
      macd: 20
      volume: 15
      bollinger: 10
  entry:
    poly_ratio_min: 52        # selected-side % min để vào lệnh (UP=YES, DOWN=NO)
    poly_ratio_max: 75        # selected-side % max để vào lệnh (UP=YES, DOWN=NO)
  sizing:
    mode: fixed               # fixed | kelly
    fixed_amount_usdc: 10
    kelly_fraction: 0.5       # Fractional Kelly multiplier
  session:
    tp_pct: 10.0              # Stop khi lãi ≥ 10% vốn ban đầu
    sl_pct: 15.0              # Stop khi lỗ ≥ 15% vốn ban đầu
```

---

## 6. Component Design

### 6.1 BTCSignalEngine (`signal_engine.py`)

**Nhiệm vụ:** Fetch OHLCV từ Binance, tính composite score UP/DOWN.

```python
@dataclass
class SignalResult:
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    score: int                    # 0–100
    breakdown: dict[str, float]   # {"rsi": 0.72, "ema_cross": 0.85, ...}
    timestamp: datetime
```

**Scoring Algorithm:**

Mỗi indicator trả về:
- `direction`: +1 (UP) / -1 (DOWN) / 0 (NEUTRAL)
- `confidence`: 0.0–1.0

```
contribution_i = direction_i × confidence_i × weight_i
raw_score = Σ contribution_i  (range: -1.0 → +1.0)
normalized = (raw_score + 1) / 2 × 100  (range: 0 → 100)
```

| Score | Kết quả |
|-------|---------|
| ≥ 65 | Signal UP |
| ≤ 35 | Signal DOWN |
| 36–64 | NEUTRAL — bỏ qua |

**Indicators:**

| Indicator | Logic UP | Logic DOWN | Default Weight |
|-----------|----------|------------|----------------|
| RSI(14) | RSI < 35 (oversold) | RSI > 65 (overbought) | 30% |
| EMA Cross (9/21) | EMA9 > EMA21 | EMA9 < EMA21 | 25% |
| MACD (12/26/9) | MACD line > Signal line | MACD line < Signal line | 20% |
| Volume Spike | Volume > 1.5× MA20 + price rising | Volume > 1.5× MA20 + price falling | 15% |
| Bollinger Bands (20,2) | Price ≤ Lower band | Price ≥ Upper band | 10% |

**Preset Profiles:**

| Profile | RSI | EMA | MACD | Volume | BB |
|---------|-----|-----|------|--------|----|
| Momentum | 30% | 25% | 20% | 25% | 0% |
| Trend | 15% | 35% | 30% | 5% | 15% |
| Volatility | 20% | 10% | 15% | 20% | 35% |
| Custom | config UI | config UI | config UI | config UI | config UI |

**Public interface:**
```python
class BTCSignalEngine:
    def __init__(self, config: BtcAutoConfig): ...
    
    async def get_signal(self) -> SignalResult:
        """Fetch latest candles, compute composite score, return signal."""
    
    def update_weights(self, weights: dict[str, float]) -> None:
        """Hot-reload weights từ UI config."""
```

---

### 6.2 BTCSessionManager (`session_manager.py`)

**Nhiệm vụ:** Quản lý lifecycle session, track PnL, trigger TP/SL.

**State Machine:**
```
IDLE ──(press Start)──► RUNNING ──(TP/SL hit)──► STOPPED
  ▲                                                   │
  └───────────────(press Start again)─────────────────┘
```

```python
@dataclass
class SessionState:
    session_id: str
    status: Literal["IDLE", "RUNNING", "STOPPED"]
    capital_initial: float        # USDC vốn ban đầu
    capital_current: float        # USDC hiện tại
    pnl_pct: float                # % so với vốn ban đầu
    tp_target_pct: float
    sl_floor_pct: float
    trades_won: int
    trades_lost: int
    active_position: Position | None
    started_at: datetime | None
    stopped_reason: str | None    # "TP_HIT" | "SL_HIT" | "MANUAL"
```

**Key methods:**
```python
class BTCSessionManager:
    def start_session(self, capital: float, tp_pct: float, sl_pct: float) -> None
    def stop_session(self, reason: str) -> None
    def on_trade_result(self, pnl_usdc: float) -> StopReason | None
        # Returns stop reason nếu TP/SL triggered, else None
    def get_state(self) -> SessionState
    def _persist(self) -> None  # Lưu DynamoDB
```

**TP/SL Check Logic:**
```python
def _check_tp_sl(self) -> StopReason | None:
    pnl_pct = (self.capital_current - self.capital_initial) / self.capital_initial * 100
    if pnl_pct >= self.tp_target_pct:
        return "TP_HIT"
    if pnl_pct <= -self.sl_floor_pct:
        return "SL_HIT"
    return None
```

---

### 6.3 BTCMarketFinder (`market_finder.py`)

**Nhiệm vụ:** Auto-discover market BTC Up/Down 5-min đang active trên Polymarket.

**Logic:**
```python
class BTCMarketFinder:
    SEARCH_KEYWORDS = ["Bitcoin", "BTC", "5 minute", "5-minute", "up", "down"]
    
    async def find_active_market(self) -> Market | None:
        """
        1. Gọi Polymarket Gamma API: GET /markets?active=true&closed=false
        2. Filter: keyword match BTC + 5min + closes_at trong 2-7 phút tới
        3. Trả về market có closes_at sớm nhất còn đủ thời gian vào lệnh (≥ 90s)
        """
```

**Market validation:**
- `closes_at` còn ≥ 90 giây (đủ để lệnh được match)
- Có cả YES và NO outcome
- Liquidity YES + NO ≥ $50 (tránh illiquid market)

---

### 6.4 BTCExecutor (`executor.py`)

**Nhiệm vụ:** Translate signal thành order Polymarket, quản lý position.

```python
@dataclass
class Position:
    market_id: str
    outcome: Literal["YES", "NO"]    # YES = UP, NO = DOWN
    amount_usdc: float
    entry_price: float               # 0.0–1.0 (Polymarket price)
    closes_at: datetime
    order_id: str
    status: Literal["PENDING", "MATCHED", "SETTLED", "CANCELLED"]
```

**Sizing Engine:**

*Fixed mode:*
```python
amount = config.fixed_amount_usdc
```

*Kelly Criterion mode:*
```python
# p = estimated win probability từ signal score
p = signal.score / 100
q = 1 - p
# b = net odds (nếu mua YES ở giá 0.58, win $0.42 mỗi $0.58 cược)
b = (1 - entry_price) / entry_price
# Kelly fraction
kelly_full = (b * p - q) / b
kelly_frac = kelly_full * config.kelly_fraction  # default 0.5 (half-Kelly)
amount = min(kelly_frac * session.capital_current, config.max_single_bet_usdc)
```

**Public interface:**
```python
class BTCExecutor:
    async def place_order(self, market: Market, signal: SignalResult, 
                          sizing_mode: str, session: SessionState) -> Position
    async def cancel_all(self) -> None  # Dùng khi TP/SL hit
    async def get_position_result(self, position: Position) -> float  # PnL in USDC
```

---

## 7. Data Flow

```
┌─────────────────────────────────────────────────────────────────┐
│                        POLL LOOP (30s)                          │
│                                                                 │
│  [Binance CCXT]                                                 │
│       │ OHLCV 1m × 50 candles                                   │
│       ▼                                                         │
│  [BTCSignalEngine]                                              │
│       │ SignalResult (direction, score, breakdown)              │
│       │                                                         │
│  [Score Filter: score ≥ 65?] ──NO──► Log "SKIP (neutral)"      │
│       │ YES                                                     │
│       ▼                                                         │
│  [BTCMarketFinder] → Polymarket Gamma API                       │
│       │ Active market + YES price                               │
│       │                                                         │
│  [Ratio Filter: 52% ≤ YES ≤ 75%?] ──NO──► Log "SKIP (ratio)"  │
│       │ YES                                                     │
│       ▼                                                         │
│  [BTCSessionManager: session RUNNING?] ──NO──► Skip            │
│  [BTCSessionManager: no active position?] ──NO──► Skip         │
│       │ YES                                                     │
│       ▼                                                         │
│  [BTCExecutor.place_order()] → Polymarket CLOB                  │
│       │ Position created                                        │
│       │                                                         │
│  [Wait ~5 min until market closes_at]                           │
│       │                                                         │
│  [BTCExecutor.get_position_result()] → PnL USDC                 │
│       │                                                         │
│  [BTCSessionManager.on_trade_result(pnl)]                       │
│       │                                                         │
│  [TP/SL triggered?] ──YES──► cancel_all() + stop_session()     │
│       │ NO                                                       │
│       └──────────────────────────────────────────────────────►  │
│                        (next poll cycle)                        │
└─────────────────────────────────────────────────────────────────┘
```

---

## 8. GUI Panel Layout (`btc_auto.py`)

```
┌─────────────────────────────────────────────────────────┐
│  BTC AUTO TRADER                        [●] IDLE        │
├──────────────────────────────────────────────────────────┤
│  SESSION CONFIG                                          │
│  Capital: [$100 USDC]  TP: [+10%]  SL: [-15%]          │
│  Sizing: [Fixed ▼]     Amount: [$10]                    │
├──────────────────────────────────────────────────────────┤
│  SIGNAL CONFIG                                          │
│  Profile: [Momentum ▼]                                  │
│  Poly Ratio: YES ≥ [52%]  YES ≤ [75%]                  │
│  Score Threshold: [65]                                  │
│  ─ Indicator Weights ──────────────────────────────     │
│  RSI    [30] ████████░░    EMA    [25] ██████░░░░       │
│  MACD   [20] █████░░░░░    Volume [15] ████░░░░░░       │
│  BB     [10] ███░░░░░░░                                 │
├──────────────────────────────────────────────────────────┤
│  SESSION STATUS                                         │
│  PnL: +$4.20 (+4.2%)   Trades: 3W / 1L                 │
│  TP: $110.00   SL: $85.00                               │
│  Progress: ████████░░░░░░░░░░ 42% to TP                │
├──────────────────────────────────────────────────────────┤
│  CURRENT SIGNAL                                         │
│  Direction: ▲ UP   Score: 72/100                        │
│  RSI:45(↑) EMA:cross(↑) MACD:(↑) Vol:norm BB:mid       │
│  Poly YES: 58%  →  ENTRY VALID ✓                       │
├──────────────────────────────────────────────────────────┤
│  ACTIVE POSITION                                        │
│  Market: BTC-UP-5MIN-14:35   Side: YES   $10            │
│  Entry: $0.58   Expires: 14:40   [PENDING]              │
├──────────────────────────────────────────────────────────┤
│         [▶ START SESSION]      [■ STOP]                 │
├──────────────────────────────────────────────────────────┤
│  LOG                                                    │
│  14:32:05 Signal UP (72pts) → YES=58% → ENTRY          │
│  14:30:00 Signal NEUTRAL (52pts) → SKIP                 │
│  14:27:30 RESULT: WIN +$6.80  PnL: +$4.20              │
└──────────────────────────────────────────────────────────┘
```

**UI Events:**
- `START SESSION` → validate config → `BTCSessionManager.start_session()` → start background worker thread
- `STOP` → `BTCSessionManager.stop_session("MANUAL")` → `BTCExecutor.cancel_all()`
- Profile dropdown change → update weight sliders → `BTCSignalEngine.update_weights()`
- Sizing mode toggle → show/hide Kelly vs Fixed inputs

**Background Worker Thread pattern** (consistent với codebase):
```python
def _start_worker(self):
    self._stop_event = threading.Event()
    self._thread = threading.Thread(target=self._run_loop, daemon=True)
    self._thread.start()

def _run_loop(self):
    while not self._stop_event.is_set():
        asyncio.run(self._tick())
        self._stop_event.wait(timeout=self._config.poll_interval_sec)
```

---

## 9. Error Handling

| Scenario | Hành động |
|----------|-----------|
| CCXT connection fail | Log warning, retry sau 30s. Không block session. |
| Polymarket API fail (market finder) | Log warning, skip cycle này. |
| Order place fail (CLOB) | Log error, skip lệnh này, tiếp tục session. |
| No active BTC 5-min market found | Log info "No market available", đợi cycle tiếp. |
| Market closes_at < 90s còn lại | Bỏ qua market đó, chờ market mới. |
| Bot crash giữa session | Resume từ DynamoDB state khi restart. |
| Kelly fraction tính âm (edge âm) | Fallback sang fixed amount, log cảnh báo. |

---

## 10. DynamoDB Schema

**Table:** `btc_auto_sessions` (hoặc prefix từ config)

```python
{
    "session_id": str,          # PK: "btc_<timestamp>"
    "status": str,              # IDLE | RUNNING | STOPPED
    "capital_initial": Decimal,
    "capital_current": Decimal,
    "tp_target_pct": Decimal,
    "sl_floor_pct": Decimal,
    "trades_won": int,
    "trades_lost": int,
    "started_at": str,          # ISO datetime
    "stopped_at": str | None,
    "stopped_reason": str | None,
    "config_snapshot": dict,    # Lưu toàn bộ config lúc start (audit trail)
}
```

**Table:** `btc_auto_trades`

```python
{
    "trade_id": str,            # PK
    "session_id": str,          # SK (để query theo session)
    "market_id": str,
    "outcome": str,             # YES | NO
    "amount_usdc": Decimal,
    "entry_price": Decimal,
    "exit_price": Decimal | None,
    "pnl_usdc": Decimal | None,
    "signal_score": int,
    "signal_direction": str,
    "status": str,              # PENDING | MATCHED | SETTLED | CANCELLED
    "placed_at": str,
    "settled_at": str | None,
}
```

---

## 11. Testing Strategy

| Layer | Test type | What to test |
|-------|-----------|--------------|
| `BTCSignalEngine` | Unit | RSI/EMA/MACD tính đúng; score normalization; weight presets |
| `BTCSessionManager` | Unit | State transitions; TP/SL trigger logic; PnL calculation |
| `BTCMarketFinder` | Unit (mock API) | Keyword filter; `closes_at` validation; liquidity check |
| `BTCExecutor` | Unit (mock CLOB) | Kelly formula; Fixed sizing; cancel_all flow |
| `BTCAutoPanel` | Integration | Worker thread start/stop; EventBus publish/subscribe |

---

## 12. Decision Log

| # | Quyết định | Alternatives | Lý do chọn |
|---|-----------|--------------|------------|
| D1 | Modular architecture (`src/btc_auto/`) | Inline panel, extend pipeline | Consistent với codebase; testable; SRP |
| D2 | Composite scoring với normalized 0–100 | Binary signal (up/down only) | Cho phép config threshold linh hoạt |
| D3 | Polymarket ratio filter: min 52%, max 75% | Chỉ min | Max tránh EV thấp khi market đã price-in |
| D4 | Half-Kelly (50%) | Full Kelly | Full Kelly có variance rất cao trong thực tế |
| D5 | 1 lệnh tại một thời điểm | Nhiều lệnh song song | Đơn giản; dễ track PnL; TP/SL rõ ràng |
| D6 | Auto-discover market | Hardcode market ID | BTC 5-min market thay đổi liên tục theo thời gian |
| D7 | Wait position result trước khi vào lệnh mới | Vào lệnh ngay khi có signal | Tránh compound risk; TP/SL tính chính xác |
| D8 | Preset profiles + custom weight | Chỉ custom | UX tốt hơn cho user không muốn config phức tạp |

---

## 13. Implementation Files To Create/Modify

### Files mới (tạo):
- `src/btc_auto/__init__.py`
- `src/btc_auto/signal_engine.py`
- `src/btc_auto/session_manager.py`
- `src/btc_auto/market_finder.py`
- `src/btc_auto/executor.py`
- `src/gui/panels/btc_auto.py`
- `tests/btc_auto/test_signal_engine.py`
- `tests/btc_auto/test_session_manager.py`

### Files sửa:
- `src/gui/app.py` — thêm `btc_auto` vào `PANELS` list
- `src/gui/__main__.py` — đăng ký `BTCAutoPanel` trong `PANEL_REGISTRY`
- `control_config.yaml` — thêm `btc_auto:` section
- `pyproject.toml` — thêm `ccxt` dependency nếu chưa có

---

*Document generated from brainstorming session — 2026-04-11*
