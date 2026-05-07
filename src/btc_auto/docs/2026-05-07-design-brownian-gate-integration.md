# Design: Brownian Motion Gate Integration

**Date:** 2026-05-07  
**Status:** Proposed  
**Reference:** [gengar_polymarket_bot/strategy.py](https://github.com/JLowo/gengar_polymarket_bot/blob/main/strategy.py)

---

## 1. Problem Statement

Module `btc_auto` hiện tại có hai pain points chính:

- **B — Quá nhiều lệnh sai:** EV gate + Bayesian gate lọc dựa trên pattern kỹ thuật (RSI, MACD, EMA) và ML ensemble, nhưng thiếu ngữ cảnh vật lý: *BTC đã di chuyển bao nhiêu % trong khoảng thời gian còn lại của market?*
- **C — ML probability không đủ tin cậy:** `ml_probability` từ XGBoost/LSTM là xác suất thống kê thuần túy, không có cơ sở stochastic process. Khi ML cold-start, toàn bộ symbol bị block tại [`candidate_selector.py:153`](../candidate_selector.py).

**Giải pháp:** Tích hợp **Brownian Motion probability model** từ Gengar làm một gate độc lập, chạy sau Bayesian gate. Khi ML có data → BM là secondary filter. Khi ML cold-start → BM là primary probability source.

---

## 2. Thuật toán

### 2.1 Brownian Motion Model

Nguồn gốc từ `estimate_true_probability()` trong [Gengar strategy.py](https://github.com/JLowo/gengar_polymarket_bot/blob/main/strategy.py):

```python
# Gengar's original (reference, không copy trực tiếp)
def estimate_true_probability(btc_delta_pct, seconds_remaining, vol=0.12):
    time_factor = max(seconds_remaining, 1) / 300  # normalize vs 300s reference window
    effective_vol = vol * math.sqrt(time_factor)
    z_score = abs(btc_delta_pct) / effective_vol
    prob = 0.5 * (1 + math.erf(z_score / math.sqrt(2)))
    return min(max(prob, 0.01), 0.99)
```

**Ý tưởng cốt lõi:** BTC price movement là random walk. Nếu BTC đã di chuyển nhiều σ so với expected volatility trong thời gian còn lại, xác suất tiếp tục direction đó cao hơn 50%.

**Adaptation cho btc_auto:**

1. `time_remaining_sec` lấy từ `market.closes_at` (không dùng reference cứng 300s)
2. `realized_vol` tính từ OHLCV candles thực tế (adaptive, không cố định 0.12)
3. `btc_delta_pct` = `(closes[-1] - closes[0]) / closes[0]` — decimal fraction (**không nhân 100**)
4. Directional alignment: nếu BTC delta ngược chiều signal, penalize probability

> ⚠️ **Lưu ý đơn vị:** `btc_delta_pct` phải là decimal (0.06 cho 6%), không phải 6.0. Nếu nhầm, `z_score = 50` → erf bão hòa → prob = 1.0 mọi lúc (silent bug).

### 2.2 Adaptive Realized Volatility

```python
# Tính annualized realized vol từ log-returns của OHLCV candles
def compute_realized_vol(candles: list[list[float]], window: int = 20) -> float:
    closes = [float(c[4]) for c in candles[-window:]]
    if len(closes) < 2:
        return 0.12  # fallback về Gengar default
    log_returns = [math.log(closes[i] / closes[i-1]) for i in range(1, len(closes))]
    mean = sum(log_returns) / len(log_returns)
    variance = sum((r - mean)**2 for r in log_returns) / max(len(log_returns) - 1, 1)
    std = math.sqrt(variance)
    # Annualize: sqrt(minutes_per_year) cho 1m candles = sqrt(1440 * 252)
    return max(0.01, std * math.sqrt(1440 * 252))
```

### 2.3 Directional Alignment

BM model chỉ đo magnitude, không đo direction. Cần check alignment thủ công:

```python
# direction = "UP" hoặc "DOWN" từ signal
directional_delta = btc_delta_pct * (1.0 if direction == "UP" else -1.0)

if directional_delta > 0:
    # BTC đang di chuyển CÙNG chiều signal → dùng full BM prob
    bm_prob = estimate_brownian_probability(abs(btc_delta_pct), time_remaining_sec, vol)
else:
    # BTC đang đi NGƯỢC chiều signal → BM không support, cap tại 0.50
    bm_prob = min(0.50, estimate_brownian_probability(abs(btc_delta_pct), time_remaining_sec, vol))
```

---

## 3. Config Changes

### 3.1 New: `BrownianGateConfig`

Thêm vào `src/btc_auto/__init__.py`:

```python
@dataclass(slots=True)
class BrownianGateConfig:
    enabled: bool = True
    min_bm_probability: float = 0.65      # Gengar dùng 0.80; thấp hơn vì btc_auto có medium-duration markets
    margin_of_safety: float = 0.85        # Entry chỉ khi market_price <= bm_prob * 0.85
    min_btc_delta_pct: float = 0.005      # Tối thiểu 0.5% BTC move để BM có ý nghĩa (decimal: 0.005)
    realized_vol_window: int = 20         # Số candles để tính realized vol
    reference_vol: float = 0.12          # Fallback vol nếu không đủ candles (Gengar default)
```

### 3.2 Thêm vào `BTCAutoConfig`

```python
@dataclass(slots=True)
class BTCAutoConfig:
    # ... existing fields ...
    brownian_gate: BrownianGateConfig = field(default_factory=BrownianGateConfig)
```

Thêm vào `from_mapping()` và `as_dict()` theo pattern hiện tại.

---

## 4. Interface Changes

### 4.1 `TradeOpportunity` — thêm `candles`

Trong `src/btc_auto/candidate_selector.py`:

```python
@dataclass(slots=True)
class TradeOpportunity:
    symbol: str
    market: Market
    signal: SignalResult
    score: int
    fee_rate: float = 0.0
    priority_boost: bool = False
    candles: list[list[float]] = field(default_factory=list)  # NEW: OHLCV từ signal engine
```

### 4.2 `BTCSignalEngine` — expose `latest_candles`

Trong `src/btc_auto/signal_engine.py`, thêm field và property:

```python
class BTCSignalEngine:
    def __init__(self, ...):
        # ... existing ...
        self._latest_candles: list[list[float]] = []  # NEW

    async def get_signal(self) -> SignalResult:
        candles = await self._fetch_ohlcv()
        self._latest_candles = candles          # NEW: cache trước khi process
        return self.get_signal_from_candles(candles)

    def latest_candles(self) -> list[list[float]]:  # NEW
        return self._latest_candles
```

### 4.3 `CandidateSelector` — đọc candles từ engine

```python
# Sau khi gọi signal_engine.get_signal(), lấy candles:
signal = await signal_engine.get_signal()
candles = signal_engine.latest_candles() if hasattr(signal_engine, "latest_candles") else []
self.last_engines[symbol] = signal_engine
```

---

## 5. New Functions in `ev_engine.py`

### 5.1 Data Classes

```python
@dataclass(slots=True)
class BrownianResult:
    bm_probability: float
    realized_vol: float
    btc_delta_pct: float
    time_remaining_sec: float
    directional_aligned: bool
    passes_probability: bool
    passes_margin_of_safety: bool
    passes: bool
    skip_reason: str   # "delta_too_small" | "prob_below_min" | "margin_violated" | ""
```

### 5.2 `compute_realized_vol()`

```python
def compute_realized_vol(candles: list[list[float]], window: int = 20) -> float:
    """
    Tính annualized realized volatility từ log-returns của OHLCV.
    Kế thừa ý tưởng adaptive vol từ Gengar strategy.py (realized_vol parameter).
    """
    import math
    closes = [float(c[4]) for c in candles[-window:] if len(c) >= 5]
    if len(closes) < 2:
        return 0.12
    log_returns = [
        math.log(closes[i] / closes[i - 1])
        for i in range(1, len(closes))
        if closes[i - 1] > 0
    ]
    if not log_returns:
        return 0.12
    n = len(log_returns)
    mean = sum(log_returns) / n
    variance = sum((r - mean) ** 2 for r in log_returns) / max(n - 1, 1)
    std = math.sqrt(variance)
    # Annualize cho 1-minute candles (1440 min/day × 252 trading days)
    return max(0.01, std * math.sqrt(1440 * 252))
```

### 5.3 `estimate_brownian_probability()`

```python
def estimate_brownian_probability(
    btc_delta_pct: float,        # decimal fraction: 0.06 = 6% (KHÔNG nhân 100)
    time_remaining_sec: float,
    realized_vol: float = 0.12,  # annualized
) -> float:
    """
    Ước lượng xác suất directional movement dựa trên Brownian Motion model.

    Adapted từ gengar_polymarket_bot/strategy.py::estimate_true_probability().
    Thay đổi: time_factor dùng time_remaining_sec thực thay vì reference cứng 300s.

    Tham chiếu:
        https://github.com/JLowo/gengar_polymarket_bot/blob/main/strategy.py
    """
    import math
    if time_remaining_sec <= 0 or realized_vol <= 0:
        return 0.5

    # Scale vol theo sqrt(time) — BM chuẩn
    # 300s là reference window từ Gengar; adaptive bằng cách dùng time_remaining thực
    time_factor = max(float(time_remaining_sec), 1.0) / 300.0
    effective_vol = float(realized_vol) * math.sqrt(time_factor)

    if effective_vol <= 0:
        return 0.5

    z_score = abs(float(btc_delta_pct)) / effective_vol
    prob = 0.5 * (1.0 + math.erf(z_score / math.sqrt(2.0)))
    return max(0.01, min(0.99, prob))
```

### 5.4 `check_brownian_gate()`

```python
def check_brownian_gate(
    *,
    direction: str,                    # "UP" | "DOWN"
    candles: list[list[float]],
    time_remaining_sec: float,
    entry_price: float,                # market ask price
    config: Any,                       # BrownianGateConfig
) -> BrownianResult:
    """
    Chạy BM gate check đầy đủ: tính realized vol, btc_delta_pct,
    directional alignment, probability và margin of safety.

    Inspired by gengar_polymarket_bot/strategy.py::get_skip_reason().
    Ref: https://github.com/JLowo/gengar_polymarket_bot/blob/main/strategy.py
    """
    min_delta = _as_float(getattr(config, "min_btc_delta_pct", 0.005), 0.005)
    ref_vol = _as_float(getattr(config, "reference_vol", 0.12), 0.12)
    vol_window = int(getattr(config, "realized_vol_window", 20))
    min_prob = _as_float(getattr(config, "min_bm_probability", 0.65), 0.65)
    mos = _as_float(getattr(config, "margin_of_safety", 0.85), 0.85)

    # Tính btc_delta_pct từ candles (decimal fraction)
    closes = [float(c[4]) for c in candles if len(c) >= 5]
    if len(closes) < 2:
        return BrownianResult(
            bm_probability=0.5, realized_vol=ref_vol, btc_delta_pct=0.0,
            time_remaining_sec=time_remaining_sec, directional_aligned=False,
            passes_probability=False, passes_margin_of_safety=False,
            passes=False, skip_reason="insufficient_candles",
        )

    raw_delta = (closes[-1] - closes[0]) / max(closes[0], 1e-9)  # decimal, không *100

    if abs(raw_delta) < min_delta:
        return BrownianResult(
            bm_probability=0.5, realized_vol=ref_vol, btc_delta_pct=raw_delta,
            time_remaining_sec=time_remaining_sec, directional_aligned=False,
            passes_probability=False, passes_margin_of_safety=False,
            passes=False, skip_reason="delta_too_small",
        )

    realized_vol = compute_realized_vol(candles, window=vol_window)

    # Directional alignment check
    directional_delta = raw_delta * (1.0 if str(direction).upper() == "UP" else -1.0)
    aligned = directional_delta > 0

    bm_prob = estimate_brownian_probability(abs(raw_delta), time_remaining_sec, realized_vol)
    if not aligned:
        bm_prob = min(0.50, bm_prob)

    passes_prob = bm_prob >= min_prob
    passes_mos = entry_price <= bm_prob * mos  # Margin of Safety từ Gengar
    passes = passes_prob and passes_mos

    skip_reason = ""
    if not passes_prob:
        skip_reason = "prob_below_min"
    elif not passes_mos:
        skip_reason = "margin_of_safety_violated"

    return BrownianResult(
        bm_probability=round(bm_prob, 6),
        realized_vol=round(realized_vol, 6),
        btc_delta_pct=round(raw_delta, 6),
        time_remaining_sec=time_remaining_sec,
        directional_aligned=aligned,
        passes_probability=passes_prob,
        passes_margin_of_safety=passes_mos,
        passes=passes,
        skip_reason=skip_reason,
    )
```

---

## 6. Gate Chain Update — `candidate_selector.py`

### 6.1 Vị trí trong pipeline

```
EV gate → Bayesian gate → [NEW] BM gate → TradeOpportunity
```

### 6.2 Logic C+D

Sau khi Bayesian gate pass, thêm:

```python
if self._config.brownian_gate.enabled:
    from datetime import timezone
    now = datetime.now(timezone.utc)
    closes_at = opportunity_market.closes_at
    time_remaining = max(0.0, (closes_at - now).total_seconds())

    bm_result = check_brownian_gate(
        direction=signal.direction,
        candles=candles,                    # từ signal_engine.latest_candles()
        time_remaining_sec=time_remaining,
        entry_price=entry_price,
        config=self._config.brownian_gate,
    )

    signal.breakdown["bm_probability"] = float(bm_result.bm_probability)
    signal.breakdown["bm_realized_vol"] = float(bm_result.realized_vol)
    signal.breakdown["bm_btc_delta_pct"] = float(bm_result.btc_delta_pct)
    signal.breakdown["bm_directional_aligned"] = 1.0 if bm_result.directional_aligned else 0.0
    signal.breakdown["bm_passes"] = 1.0 if bm_result.passes else 0.0
    signal.breakdown["bm_skip_reason"] = bm_result.skip_reason

    _LOGGER.info(
        "[BTCA][BM] symbol=%s delta=%.4f vol=%.4f t_rem=%.0fs bm_prob=%.4f "
        "aligned=%s passes_prob=%s passes_mos=%s skip=%s",
        symbol, bm_result.btc_delta_pct, bm_result.realized_vol,
        bm_result.time_remaining_sec, bm_result.bm_probability,
        bm_result.directional_aligned, bm_result.passes_probability,
        bm_result.passes_margin_of_safety, bm_result.skip_reason,
    )

    # Mode D: BM làm primary probability source khi ML cold-start
    if ml_probability is None and bm_result.passes:
        signal.breakdown["ml_probability"] = float(bm_result.bm_probability)
        ml_probability = bm_result.bm_probability
        _LOGGER.info(
            "[BTCA][BM] symbol=%s bm_as_primary_prob=%.4f reason=ml_cold_start",
            symbol, bm_result.bm_probability,
        )

    # Mode C: BM là secondary filter
    if not bm_result.passes:
        _LOGGER.info(
            "[BTCA][BM] symbol=%s bm_gate=BLOCK reason=%s",
            symbol, bm_result.skip_reason,
        )
        continue
```

---

## 7. File Changes Summary

| File | Thay đổi |
|------|---------|
| `src/btc_auto/__init__.py` | Thêm `BrownianGateConfig`; thêm field `brownian_gate` vào `BTCAutoConfig`; cập nhật `from_mapping()` và `as_dict()` |
| `src/btc_auto/ev_engine.py` | Thêm `BrownianResult`, `compute_realized_vol()`, `estimate_brownian_probability()`, `check_brownian_gate()` |
| `src/btc_auto/signal_engine.py` | Thêm `_latest_candles` field và `latest_candles()` method vào `BTCSignalEngine` |
| `src/btc_auto/candidate_selector.py` | Thêm `candles` field vào `TradeOpportunity`; đọc candles từ engine; thêm BM gate block sau Bayesian gate |
| `tests/btc_auto/` | Thêm test cases cho `check_brownian_gate()` và cold-start fallback path |

---

## 8. Ví dụ Tính Toán

### Scenario A: Market ngắn 90 giây, BTC tăng mạnh
```
closes      = [60000, 60100, 60200, 60300, 60360]
btc_delta   = (60360 - 60000) / 60000 = 0.006 (0.6%)
time_rem    = 90s
time_factor = 90 / 300 = 0.3
realized_vol ≈ 0.15 (annualized từ candles)
effective_vol = 0.15 × √0.3 = 0.082
z_score     = 0.006 / 0.082 = 0.073
bm_prob     ≈ 0.529

→ Dưới ngưỡng 0.65 → BLOCK (delta quá nhỏ so với vol)
```

### Scenario B: Market 5 phút, BTC tăng 2%
```
btc_delta   = 0.02
time_rem    = 300s
time_factor = 1.0
effective_vol = 0.12 × 1.0 = 0.12
z_score     = 0.02 / 0.12 = 0.167
bm_prob     ≈ 0.566

→ Vẫn dưới 0.65, nhưng gần hơn. Với realized_vol thấp hơn (0.08):
effective_vol = 0.08, z_score = 0.25, bm_prob ≈ 0.599
```

### Scenario C: Market 5 phút, BTC tăng 5%, vol thấp
```
btc_delta   = 0.05
time_rem    = 300s
realized_vol = 0.08
effective_vol = 0.08
z_score     = 0.05 / 0.08 = 0.625
bm_prob     ≈ 0.734

entry_price = 0.60
mos_check   = 0.60 ≤ 0.734 × 0.85 = 0.624 → PASS

→ BM gate PASS
```

---

## 9. Decision Log

| Quyết định | Lý do | Phương án bị từ chối |
|-----------|-------|----------------------|
| **BM là separate gate, không blend với ML** | ML probability và BM probability đo hai frameworks khác nhau (statistical pattern vs. physical process). Blend chúng không có cơ sở lý thuyết | Weighted blend (B) |
| **AND gate C+D thay vì AND gate cứng (A)** | `bm_prob ≥ 0.80` của Gengar chỉ hợp lý cho 10–240s scalping. Market 10 phút → BTC delta nhỏ so với remaining time → BM cho ~0.55, AND gate block gần hết. Dùng `0.65` adaptive hơn | AND gate cứng (A) |
| **Candles truyền qua `TradeOpportunity`** | Clean interface, không cần thay đổi contract của `SignalEngineLike` Protocol. Candles đã có trong engine, chỉ cần expose qua property | Fetch candles lại lần 2 trong selector, hoặc tính vol cố định |
| **`btc_delta_pct` là decimal fraction (0.06)** | Công thức BM cần `z_score = delta / effective_vol` có giá trị hợp lý (0.1–2.0). Nếu delta = 6.0 (percentage), z_score = 50, erf bão hòa → silent bug | Percentage units (*100) |
| **reference_vol = 0.12 fallback** | Giữ đúng default của Gengar. Adaptive vol từ candles override khi đủ data | Static vol cố định không adaptive |
| **Margin of Safety = 0.85** | Trực tiếp từ Gengar's "entry only when market_price ≤ model_prob × 0.85". Tạo 15% buffer chống overpriced markets | No margin of safety multiplier |
| **CLOB circuit breaker defer** | Out of scope lần này; không ảnh hưởng signal quality | Implement ngay |

---

## 10. Testing Plan

```python
# test_ev_engine.py additions

def test_estimate_brownian_probability_unit_check():
    # 5% delta, 300s, vol=0.12 → z=0.417 → prob≈0.662
    prob = estimate_brownian_probability(0.05, 300.0, 0.12)
    assert 0.65 < prob < 0.70

def test_brownian_probability_saturates_large_delta():
    # 50% delta → prob phải gần 1.0 nhưng không đạt 1.0
    prob = estimate_brownian_probability(0.50, 300.0, 0.12)
    assert prob > 0.99

def test_brownian_gate_blocks_small_delta():
    result = check_brownian_gate(
        direction="UP", candles=flat_candles, time_remaining_sec=300,
        entry_price=0.60, config=BrownianGateConfig(min_btc_delta_pct=0.01),
    )
    assert result.skip_reason == "delta_too_small"

def test_brownian_gate_direction_misalignment_caps_prob():
    # BTC đang xuống nhưng signal UP → bm_prob bị cap tại 0.50
    result = check_brownian_gate(direction="UP", candles=downtrend_candles, ...)
    assert result.bm_probability <= 0.50

def test_bm_as_primary_when_ml_cold_start():
    # ml_probability is None → BM inject vào breakdown["ml_probability"]
    ...
```

---

## 11. Non-Goals (Lần Này)

- CLOB circuit breaker (executor-level)
- Thay đổi XGBoost/LSTM ensemble
- Thay đổi Nash execution routing
- WebSocket real-time price feed (Gengar dùng Binance WS; btc_auto dùng REST OHLCV)
- Telegram notifications (có trong Gengar, không trong scope)
