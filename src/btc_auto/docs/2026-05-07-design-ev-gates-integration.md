# Design: EV Gates Integration — `btc_auto` Module

**Date:** 2026-05-07  
**Status:** Approved for implementation  
**Scope:** Add 5 mathematical filter/gates from sections 1–5 into the existing `btc_auto` pipeline

---

## 1. Understanding Summary

- **Cái được xây:** 5 filter/gate độc lập (EV, Longshot, Bayesian, Nash, Kelly fix) tích hợp vào pipeline `btc_auto` hiện tại theo kiểu additive — không phá vỡ logic cũ
- **Tại sao:** Pipeline hiện tại thiếu lớp kiểm tra mathematical edge trước khi đặt lệnh. Kelly đã có nhưng dùng `signal.score / 100` làm win probability thay vì ML calibrated probability
- **Ai dùng:** Bot chạy tự động — không có human-in-the-loop
- **Key constraint:** Không thêm external API calls mới; chỉ dùng data đã có trong signal + market object
- **Backward compatible:** Khi tất cả gates disabled, behavior giống hệt hiện tại

---

## 2. Non-Goals

- Không thay đổi ML training pipeline (`ml/trainer.py`, `ml/backtester.py`)
- Không thêm persistent state giữa các session (Bayesian tracker là per-trade, không tích lũy qua nhiều cycles)
- Không thay đổi DB schema (`btc_auto_trades` table)
- Không thêm external API calls mới

---

## 3. Pipeline Architecture

### Pipeline Hiện Tại

```
signal_engine → ML gate → vision_filter → market_finder → candidate_selector → executor
```

### Pipeline Mới

```
signal_engine
    → ML gate (existing)
    → [BLOCK nếu không có ml_result]          ← Rule mới, inline
        → market_finder (existing)
            → [Longshot Filter]                ← Gate 2: lọc markets theo price zone
                → candidate_selector
                    → [EV Gate]                ← Gate 1: tính EV từ price + posterior
                    → [Bayesian Updater]        ← Gate 3: refine probability per-trade
                    → select best opportunity
                        → executor
                            → [Nash Router]    ← Gate 4: chọn execution mode
                            → [Kelly Fix]      ← Gate 5: dùng posterior_probability
```

### Vị Trí Cụ Thể Trong Code

| Gate | Plugs Into | Method |
|------|-----------|--------|
| ML block | `candidate_selector.py` | `select_best_opportunity()` — early return nếu signal không có `ml_probability` |
| Longshot Filter | `candidate_selector.py` | `select_best_opportunity()` — lọc markets list trước loop |
| EV Gate | `candidate_selector.py` | Trong loop tạo opportunities — skip nếu EV ≤ 0 |
| Bayesian Updater | `candidate_selector.py` | Sau EV pass — cập nhật probability, lưu vào `signal.breakdown` |
| Nash Router | `executor.py` | `place_order()` — override execution_mode từ config |
| Kelly Fix | `executor.py` | `_compute_order_amount()` — lấy `posterior_probability` từ breakdown |

---

## 4. File Mới: `ev_engine.py`

File chứa toàn bộ math dưới dạng pure functions và dataclasses. Không import infrastructure (no DB, no HTTP, no CCXT).

### 4.1 Data Contracts

```python
@dataclass(slots=True)
class EVResult:
    ev: float             # Expected value per dollar risked
    roi: float            # ROI % nếu thắng
    passes: bool          # True nếu EV > min_ev_threshold
    your_probability: float
    market_price: float

@dataclass(slots=True)
class LongshotResult:
    passes: bool
    is_near_certainty: bool    # price > nearcertainty_min (e.g. 0.90)
    is_longshot: bool          # price < longshot_max (e.g. 0.10)
    mispricing_pct: float      # ước tính % mispricing theo Section 2 formula
    priority_boost: bool       # True nếu near-certainty → được ưu tiên ranking

@dataclass(slots=True)
class BayesianEvidence:
    label: str
    likelihood_ratio: float    # LR > 1 = evidence ủng hộ; < 1 = evidence phản đối

@dataclass(slots=True)
class BayesianResult:
    prior: float
    posterior: float
    evidence_log: list[BayesianEvidence]

@dataclass(slots=True)
class NashResult:
    recommended_mode: str   # "limit_gtc" | "market_like_fok"
    reason: str             # log-friendly explanation
    is_maker_zone: bool     # True nếu price trong [maker_zone_min, maker_zone_max]
```

### 4.2 EV Gate (`calculate_ev`)

Implement công thức từ Section 1:

```
EV = (your_probability × profit_per_dollar) - (lose_probability × cost_per_dollar)
   = (p × (1 - price)) - ((1 - p) × price)
```

**Input:**

- `market_price: float` — YES hoặc NO price của contract trên Polymarket (0.0–1.0)
- `your_probability: float` — ML ensemble probability sau Bayesian update
- `min_ev_threshold: float` — từ config, default = 0.0 (positive EV only)

**Logic:**

```python
def calculate_ev(market_price, your_probability, min_ev_threshold=0.0) -> EVResult:
    profit = 1.0 - market_price
    cost = market_price
    ev = (your_probability * profit) - ((1 - your_probability) * cost)
    roi = (ev / cost * 100) if cost > 0 else 0.0
    return EVResult(
        ev=round(ev, 6),
        roi=round(roi, 4),
        passes=ev > min_ev_threshold,
        your_probability=your_probability,
        market_price=market_price,
    )
```

**Gate behavior:**

- `passes=True` → opportunity tiếp tục vào Bayesian step
- `passes=False` → opportunity bị drop, log `reason=EV_NEGATIVE`

### 4.3 Longshot Filter (`check_longshot`)

Implement Section 2 — lọc theo price zone trước khi tính EV.

**Thresholds (configurable):**

- `longshot_max_price = 0.10` — price < 0.10 → block
- `nearcertainty_min_price = 0.90` — price > 0.90 → priority boost (không block)

**Mispricing estimate formula** (từ Section 2):

```
Nếu price < 0.10:
    mispricing_pct = -16 × (0.10 - price) / 0.10
```

**Logic:**

```python
def check_longshot(market_price, longshot_max, nearcertainty_min) -> LongshotResult:
    is_longshot = market_price < longshot_max
    is_near_certainty = market_price > nearcertainty_min
    mispricing = (-16 * (longshot_max - market_price) / longshot_max) if is_longshot else 0.0
    return LongshotResult(
        passes=not is_longshot,
        is_near_certainty=is_near_certainty,
        is_longshot=is_longshot,
        mispricing_pct=round(mispricing, 2),
        priority_boost=is_near_certainty,
    )
```

**Gate behavior:**

- `is_longshot=True` → market bị drop khỏi candidates list, log `reason=LONGSHOT_TRAP`
- `is_near_certainty=True` → market được boost ranking (score tiebreaker)

### 4.4 Bayesian Updater (`update_bayesian`)

Implement Section 4 — cập nhật per-trade probability từ evidence thị trường.

**Prior:** `ml_result.probability` (đã pass EV gate)

**Evidence sources và Likelihood Ratios:**

| Evidence | Điều kiện | LR (ủng hộ signal) | LR (phản đối signal) |
|----------|-----------|-------------------|---------------------|
| Market consensus | YES price > 0.80 khi bet YES | 2.5 | — |
| Market consensus | YES price < 0.20 khi bet YES | — | 0.4 |
| Market consensus | Mid zone 0.20–0.80 | 1.0 (no update) | — |
| Volume spike | vol_ratio ≥ 1.5 và confirms direction | 1.8 | — |
| Volume spike | vol_ratio ≥ 1.5 và contradicts direction | — | 0.6 |
| RSI alignment | RSI < 40 khi UP, RSI > 60 khi DOWN | 1.5 | — |
| RSI divergence | RSI > 60 khi UP, RSI < 40 khi DOWN | — | 0.7 |

**Bayesian update formula** (standard):

```
posterior = (LR × prior) / (LR × prior + (1 - prior))
```

Áp dụng tuần tự cho từng evidence (chain updates).

**Inputs từ signal.breakdown** (đã có sẵn):

- `signal.breakdown["rsi_value"]` — RSI hiện tại
- `signal.breakdown["volume_value"]` — volume ratio
- `signal.direction` — UP hoặc DOWN
- `market.yes_price` hoặc `market.no_price` — entry price

**Output:**

- `BayesianResult.posterior` → ghi vào `signal.breakdown["posterior_probability"]`
- `BayesianResult.evidence_log` → ghi vào `signal.breakdown["bayesian_evidence"]` (list of dicts)

### 4.5 Nash Router (`route_execution_mode`)

Implement Section 5 — chọn execution mode dựa trên price zone.

**Logic:**

```python
def route_execution_mode(
    entry_price: float,
    maker_zone_min: float = 0.40,
    maker_zone_max: float = 0.60,
    config_override: str | None = None,
) -> NashResult:
    if config_override is not None:
        return NashResult(
            recommended_mode=config_override,
            reason="config_override",
            is_maker_zone=False,
        )
    in_maker_zone = maker_zone_min <= entry_price <= maker_zone_max
    mode = "limit_gtc" if in_maker_zone else "market_like_fok"
    reason = "price_in_maker_zone" if in_maker_zone else "price_outside_maker_zone"
    return NashResult(recommended_mode=mode, reason=reason, is_maker_zone=in_maker_zone)
```

**Rationale:**

- 40¢–60¢ = balanced liquidity pool, nhiều limit orders đang active → `limit_gtc` có khả năng fill tốt và tiết kiệm fee (fee đạt đỉnh 1.80% ở vùng này nên maker phù hợp)
- Ngoài vùng → thanh khoản thấp hơn, `market_like_fok` đảm bảo fill

### 4.6 Kelly Fix (`calculate_kelly_bet`)

Sửa lỗi hiện tại trong `executor.py:298` — thay `signal.score / 100` bằng `posterior_probability`.

**Formula** (Section 3, quarter-Kelly):

```
b = (1 - price) / price        # net odds
f* = (b × p - q) / b           # full Kelly fraction
adjusted = f* × kelly_fraction  # quarter-Kelly mặc định = 0.25
bet = min(adjusted × bankroll, max_single_bet_usdc)
```

**Input priority:**

1. `signal.breakdown["posterior_probability"]` — nếu Bayesian gate đã chạy
2. `signal.breakdown["ml_probability"]` — nếu Bayesian disabled
3. `None` → fallback sang `fixed_amount_usdc` (không dùng Kelly)

---

## 5. Config Changes: `__init__.py`

Thêm 3 dataclasses mới và tích hợp vào `BTCAutoConfig`:

```python
@dataclass(slots=True)
class EVGateConfig:
    enabled: bool = True
    min_ev_threshold: float = 0.0    # EV > 0 = positive EV only

@dataclass(slots=True)  
class LongshotConfig:
    enabled: bool = True
    longshot_max_price: float = 0.10         # block nếu price < threshold
    nearcertainty_min_price: float = 0.90    # priority boost nếu price > threshold

@dataclass(slots=True)
class NashConfig:
    enabled: bool = True
    maker_zone_min: float = 0.40
    maker_zone_max: float = 0.60
    # Khi None, Nash tự quyết; khi set, override toàn bộ
    force_mode: str | None = None            # "limit_gtc" | "market_like_fok" | None

@dataclass(slots=True)
class BayesianGateConfig:
    enabled: bool = True
    # Likelihood ratios — configurable để tune sensitivity
    lr_market_consensus_support: float = 2.5
    lr_market_consensus_against: float = 0.4
    lr_volume_spike_support: float = 1.8
    lr_volume_spike_against: float = 0.6
    lr_rsi_alignment: float = 1.5
    lr_rsi_divergence: float = 0.7
```

**Tích hợp vào `BTCAutoConfig`:**

```python
@dataclass(slots=True)
class BTCAutoConfig:
    # ... existing fields ...
    ev_gate: EVGateConfig = field(default_factory=EVGateConfig)
    longshot: LongshotConfig = field(default_factory=LongshotConfig)
    nash: NashConfig = field(default_factory=NashConfig)
    bayesian_gate: BayesianGateConfig = field(default_factory=BayesianGateConfig)
```

---

## 6. Modifications: `candidate_selector.py`

Thêm vào `select_best_opportunity()`:

### Step 1 — ML Block Gate (đầu method)

```python
# Lấy ml_probability từ signal.breakdown
ml_prob = signal.breakdown.get("ml_probability")
if ml_prob is None and self._config.ev_gate.enabled:
    _LOGGER.info("[BTCA][EV] symbol=%s BLOCK reason=no_ml_probability", symbol)
    continue
```

### Step 2 — Longshot Filter (trước loop hoặc đầu loop)

```python
entry_price = float(market.yes_price if signal.direction == "UP" else market.no_price)
if self._config.longshot.enabled:
    longshot = check_longshot(entry_price, ...)
    if not longshot.passes:
        _LOGGER.info("[BTCA][LONGSHOT] symbol=%s BLOCK price=%.4f mispricing=%.1f%%", ...)
        continue
```

### Step 3 — EV Gate (sau Longshot pass)

```python
if self._config.ev_gate.enabled and ml_prob is not None:
    ev_result = calculate_ev(entry_price, ml_prob, self._config.ev_gate.min_ev_threshold)
    signal.breakdown["ev"] = ev_result.ev
    signal.breakdown["ev_roi"] = ev_result.roi
    if not ev_result.passes:
        _LOGGER.info("[BTCA][EV] symbol=%s BLOCK ev=%.6f", symbol, ev_result.ev)
        continue
```

### Step 4 — Bayesian Update (sau EV pass)

```python
if self._config.bayesian_gate.enabled and ml_prob is not None:
    bayes = update_bayesian(prior=ml_prob, signal=signal, market=market, config=self._config.bayesian_gate)
    signal.breakdown["posterior_probability"] = bayes.posterior
    signal.breakdown["bayesian_prior"] = bayes.prior
```

### Step 5 — Priority Boost từ near-certainty

```python
# Trong _ranking_key(): thêm near_certainty_boost vào sort key
```

---

## 7. Modifications: `executor.py`

### Nash Router — trong `place_order()`

```python
if self._config.nash.enabled:
    nash = route_execution_mode(
        entry_price=raw_entry_price,
        maker_zone_min=self._config.nash.maker_zone_min,
        maker_zone_max=self._config.nash.maker_zone_max,
        config_override=self._config.nash.force_mode,
    )
    # Override execution mode cho lần place này (không mutate config)
    effective_mode = nash.recommended_mode
    _LOGGER.info("[BTCA][NASH] price=%.4f mode=%s reason=%s", raw_entry_price, nash.recommended_mode, nash.reason)
else:
    effective_mode = self._config.entry.execution_mode
```

### Kelly Fix — trong `_compute_order_amount()`

```python
# Thay signal.score / 100.0 bằng:
p = (
    signal.breakdown.get("posterior_probability")
    or signal.breakdown.get("ml_probability")
    or (signal.score / 100.0)  # fallback cuối cùng nếu cả hai gates đều disabled
)
```

---

## 8. Logging Convention

Tất cả gates log với prefix cố định để dễ grep:

| Gate | Prefix | Key fields |
|------|--------|-----------|
| ML Block | `[BTCA][MLBLOCK]` | symbol, reason |
| Longshot | `[BTCA][LONGSHOT]` | symbol, price, mispricing_pct |
| EV | `[BTCA][EV]` | symbol, ev, roi, passes |
| Bayesian | `[BTCA][BAYES]` | symbol, prior, posterior, evidence |
| Nash | `[BTCA][NASH]` | price, mode, reason |
| Kelly | `[BTCA][KELLY]` | prob_source, p, kelly_full, kelly_adj, bet |

---

## 9. Decision Log

| # | Quyết định | Alternatives | Lý do chọn |
|---|-----------|--------------|-----------|
| 1 | Approach 1 (single `ev_engine.py`) | Multi-file, middleware | Ít fragmentation, toàn bộ math test được tại một chỗ |
| 2 | `your_probability` = `ml_result.probability` | signal.score/100, separate estimator | ML ensemble đã calibrated, signal score chỉ là directional proxy |
| 3 | Không có ML → block trade | Skip gate, degrade gracefully | Đảm bảo mọi trade đều có EV được tính toán; không đặt lệnh mù |
| 4 | Bayesian per-trade (không persistent) | Persistent cross-ticks | ML ensemble đã có bayesian_model; thêm runtime tracker là redundant nếu persistent |
| 5 | Nash = price zone gate | Probabilistic 70/30 | Deterministic, debuggable, đồng bộ với fee structure của Polymarket |
| 6 | Longshot: block < 0.10, boost > 0.90 | Block < 0.05, penalty score | Ngưỡng từ tài liệu Section 2 có empirical backing (data từ Polymarket) |
| 7 | Kelly dùng `posterior_probability` với fallback chain | Hard require ML prob | Graceful khi Bayesian gate disabled, vẫn dùng được ML prob trực tiếp |

---

## 10. Assumptions

- `ml_result.probability` nằm trong `signal.breakdown["ml_probability"]` (đã được ghi bởi `signal_engine.py:141`)
- `signal.breakdown["rsi_value"]` và `signal.breakdown["volume_value"]` luôn có khi signal được tính từ đủ candles
- Market object luôn có `yes_price` và `no_price` là float hợp lệ
- `ev_gate.enabled=True` mặc định nhưng khi ML cold start + blocked, các trades trong giai đoạn warmup sẽ không được thực hiện (chấp nhận được)

---

## 11. Implementation Plan (Ordered)

```
Step 1: Tạo src/btc_auto/ev_engine.py
    - EVResult, LongshotResult, BayesianEvidence, BayesianResult, NashResult dataclasses
    - calculate_ev()
    - check_longshot()
    - update_bayesian()
    - route_execution_mode()
    - calculate_kelly_size() — helper để test Kelly logic isolated

Step 2: Modify src/btc_auto/__init__.py
    - Thêm EVGateConfig, LongshotConfig, NashConfig, BayesianGateConfig
    - Thêm vào BTCAutoConfig
    - Cập nhật from_mapping() và as_dict()

Step 3: Modify src/btc_auto/candidate_selector.py
    - Import gates từ ev_engine
    - Thêm ML block gate
    - Thêm Longshot filter
    - Thêm EV gate
    - Thêm Bayesian updater
    - Cập nhật _ranking_key() cho near-certainty boost

Step 4: Modify src/btc_auto/executor.py
    - Import route_execution_mode từ ev_engine
    - Thêm Nash router trong place_order()
    - Fix _compute_order_amount() — posterior_probability fallback chain

Step 5: Tests
    - tests/btc_auto/test_ev_engine.py — unit test tất cả pure functions
    - tests/btc_auto/test_candidate_selector_gates.py — integration test với mock signal/market
```
