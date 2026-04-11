# BTC Auto ML Signal Enhancement — Design Document

**Date:** 2026-04-11  
**Status:** Validated Design (Pre-Implementation)  
**Depends on:** `2026-04-11-btc-auto-tab-design.md`

---

## 1. Understanding Summary

| # | Hạng mục | Chi tiết |
|---|----------|----------|
| 1 | **Mục tiêu** | Tăng win rate bằng ML layer bổ sung vào BTCSignalEngine |
| 2 | **Cơ chế** | AND gate: Indicator score ≥ threshold **VÀ** ML P(WIN) ≥ threshold → vào lệnh |
| 3 | **Data** | CCXT Binance historical OHLCV 1m → Backtester → WIN/LOSS labels |
| 4 | **Label logic** | Signal UP + close[t+5] > close[t] = WIN; ngược lại = LOSS |
| 5 | **Models** | XGBoost (tabular) + LSTM (sequence) + Bayesian (uncertainty) → Weighted Average |
| 6 | **Lifecycle** | Pre-trained offline từ backtester; Online update mỗi 10 live trades |
| 7 | **Ensemble** | Weighted average: XGBoost=0.50, LSTM=0.35, Bayesian=0.15 |

---

## 2. Assumptions

| ID | Assumption |
|----|------------|
| A1 | Initial training: **6 tháng** OHLCV 1m từ Binance (~260K candles) |
| A2 | Feature set: 5 indicator values + 5×3 lag features (t-1,t-3,t-5) + 4 time encoding = **39 features** |
| A3 | Label window: **5 candles 1m = 5 phút** (match BTC 5-min Polymarket market) |
| A4 | ML probability threshold default: **P ≥ 0.60** |
| A5 | Model files lưu local: `models/btc_ml/` |
| A6 | Online update: mini-batch mỗi **10 live trades** (không update từng trade — quá noisy) |
| A7 | LSTM sequence length: **20 candles** (20 phút lookback) |
| A8 | Bayesian: **Beta-Binomial** per feature bucket (discretized) — CPU-only, không cần GPU |
| A9 | LSTM backend: **PyTorch CPU** (không cần GPU) |
| A10 | Cold start: chỉ dùng pre-trained từ backtester cho đến khi tích lũy đủ live trades |
| A11 | Ensemble weights: cố định mặc định, user config được từ UI |
| A12 | XGBoost online update: warm-start retrain trên rolling window (backtester data + live buffer) |

---

## 3. Non-Goals

- Không dùng GPU / cloud training
- Không tích hợp external data (funding rate, on-chain, news)
- Không A/B test model versions tự động
- Không serve model qua API riêng biệt
- Không thay thế indicator scoring hiện tại — ML chỉ là gate bổ sung

---

## 4. Architecture Overview

```
src/btc_auto/ml/
├── __init__.py              # MLConfig, MLSignalResult, FeatureVector dataclasses
├── backtester.py            # Fetch OHLCV lịch sử + tạo WIN/LOSS labels
├── feature_builder.py       # Feature engineering (indicators, lags, time encoding)
├── ensemble.py              # WeightedEnsemble: aggregate 3 model probabilities
├── trainer.py               # Offline training + Online update orchestrator
├── ml_signal_engine.py      # Main interface cho BTCSignalEngine
└── models/
    ├── xgboost_model.py     # XGBoost classifier wrapper
    ├── lstm_model.py        # PyTorch LSTM classifier
    └── bayesian_model.py    # Beta-Binomial Bayesian tracker
```

**Integration point:** `BTCSignalEngine.get_signal()` gọi `MLSignalEngine.predict(features)` sau khi tính indicator score. Cả hai phải pass → entry.

**Config extension** (`control_config.yaml`):
```yaml
btc_auto:
  ml:
    enabled: false
    probability_threshold: 0.60
    sequence_length: 20          # candles lookback cho LSTM
    online_update_batch_size: 10 # số live trades trước khi update
    ensemble_weights:
      xgboost: 0.50
      lstm: 0.35
      bayesian: 0.15
    model_dir: models/btc_ml
    backtester:
      months_history: 6
      symbol: BTC/USDT
      timeframe: 1m
```

---

## 5. Component Design

### 5.1 Feature Builder (`feature_builder.py`)

**Nhiệm vụ:** Chuyển OHLCV candles thành feature vector 39 chiều.

**Feature set:**

| Group | Features | Count |
|-------|----------|-------|
| Indicator (t=0) | RSI, EMA_delta, MACD_hist, BB_position, Volume_ratio | 5 |
| Lag t-1 | RSI, EMA_delta, MACD_hist, BB_position, Volume_ratio | 5 |
| Lag t-3 | RSI, EMA_delta, MACD_hist, BB_position, Volume_ratio | 5 |
| Lag t-5 | RSI, EMA_delta, MACD_hist, BB_position, Volume_ratio | 5 |
| Price momentum | return_1m, return_5m, return_15m | 3 |
| Time encoding | hour_sin, hour_cos, dow_sin, dow_cos | 4 |
| Volatility | ATR_5, BB_width | 2 |
| Candle shape | body_ratio, upper_wick, lower_wick | 3 |
| **Total** | | **32** |

**Feature definitions:**

```python
# EMA delta: normalized separation between EMA9 and EMA21
ema_delta = (ema9 - ema21) / abs(ema21 + 1e-9)

# BB position: where price sits within the band (-1 to +1)
bb_position = (close - middle) / (2 * std + 1e-9)

# Volume ratio: current vs 20-bar SMA
volume_ratio = volume / (sma20_volume + 1e-9)

# Time encoding: preserve cyclical nature of time
hour_sin = sin(2π × hour / 24)
hour_cos = cos(2π × hour / 24)
dow_sin  = sin(2π × day_of_week / 7)
dow_cos  = cos(2π × day_of_week / 7)

# Candle shape
body_ratio   = abs(close - open) / (high - low + 1e-9)
upper_wick   = (high - max(open, close)) / (high - low + 1e-9)
lower_wick   = (min(open, close) - low) / (high - low + 1e-9)
```

**Public interface:**
```python
@dataclass(slots=True)
class FeatureVector:
    values: np.ndarray          # shape (32,) — tabular features
    sequence: np.ndarray        # shape (20, 32) — sequence cho LSTM
    timestamp: datetime

class FeatureBuilder:
    def build(self, candles: list[list[float]]) -> FeatureVector:
        """Requires >= 26 candles (max lag + sequence length)."""
```

---

### 5.2 Backtester (`backtester.py`)

**Nhiệm vụ:** Fetch historical OHLCV, chạy signal logic, tạo labeled dataset.

**Algorithm:**

```
FOR each candle t in historical data (sliding window):
    1. Build features at t using FeatureBuilder
    2. Run BTCSignalEngine indicator logic on candles[:t]
    3. IF signal == NEUTRAL → skip (no label)
    4. ELSE:
       label = 1 (WIN) if:
           signal == UP   AND close[t+5] > close[t]  OR
           signal == DOWN AND close[t+5] < close[t]
       label = 0 (LOSS) otherwise
    5. Append (features, label, signal_direction, timestamp)
```

**Output:** `pd.DataFrame` với columns:
```
[feature_0..feature_31, label, signal_direction, timestamp, score]
```

**Lưu file:** `models/btc_ml/backtester_data.parquet`

**Public interface:**
```python
@dataclass
class BacktestResult:
    df: pd.DataFrame
    win_rate: float           # overall win rate
    n_samples: int
    n_up: int
    n_down: int
    date_range: tuple[datetime, datetime]

class BTCBacktester:
    async def run(
        self,
        months: int = 6,
        progress_callback: Callable[[float], None] | None = None,
    ) -> BacktestResult:
        """Fetch + label. Calls progress_callback(0.0..1.0) for UI progress bar."""
```

---

### 5.3 XGBoost Model (`models/xgboost_model.py`)

**Nhiệm vụ:** Binary classifier P(WIN) từ tabular feature vector.

**Architecture:**
- Input: `FeatureVector.values` — shape (32,)
- Output: P(WIN) ∈ (0, 1)
- Hyperparameters: `n_estimators=300, max_depth=5, learning_rate=0.05, subsample=0.8`

**Online update strategy (warm-start):**
```
Khi có đủ batch_size live trades:
  1. Load existing booster
  2. Merge: rolling_window = last 5000 backtester rows + all live trades
  3. retrain với xgb.train(..., xgb_model=existing_booster, num_boost_round=20)
  4. Save updated model
```

**Lưu file:** `models/btc_ml/xgboost.pkl` (pickle của booster object)

**Public interface:**
```python
class XGBoostMLModel:
    def predict_proba(self, features: np.ndarray) -> float:
        """Return P(WIN) for a single sample."""

    def update(self, X: np.ndarray, y: np.ndarray) -> None:
        """Warm-start retrain on merged dataset."""

    def save(self, path: Path) -> None
    def load(self, path: Path) -> None
```

---

### 5.4 LSTM Model (`models/lstm_model.py`)

**Nhiệm vụ:** Learn temporal patterns từ chuỗi 20 candles.

**Architecture (PyTorch CPU):**
```
Input:  (batch, seq_len=20, features=32)
LSTM:   hidden_size=64, num_layers=2, dropout=0.2
FC:     64 → 32 → 1
Output: sigmoid → P(WIN)
```

**Online update strategy:**
```
Replay buffer: deque(maxlen=200) live trade samples
Khi đủ batch_size:
  1. Sample mini-batch từ replay buffer
  2. 3 gradient descent steps (Adam, lr=1e-4)
  3. Save model state_dict
```

**Lưu file:** `models/btc_ml/lstm_state.pt`

**Public interface:**
```python
class LSTMMLModel:
    def predict_proba(self, sequence: np.ndarray) -> float:
        """sequence shape: (20, 32). Return P(WIN)."""

    def update(self, sequences: np.ndarray, labels: np.ndarray) -> None:
        """Mini-batch gradient update."""

    def save(self, path: Path) -> None
    def load(self, path: Path) -> None
```

---

### 5.5 Bayesian Model (`models/bayesian_model.py`)

**Nhiệm vụ:** Track win rate per feature state bucket — lightweight uncertainty quantifier.

**Design — Beta-Binomial tracker:**
```
Feature buckets (discretized):
  RSI:     low (<35) | mid (35-65) | high (>65)           → 3 states
  EMA:     bearish | neutral | bullish                    → 3 states
  MACD:    negative | zero | positive                     → 3 states
  BB:      below_lower | middle | above_upper             → 3 states
  Volume:  normal | spike                                  → 2 states

Total buckets = 3 × 3 × 3 × 3 × 2 = 162 buckets
```

**Each bucket stores:** `BetaParams(alpha=1.0, beta=1.0)` (uniform prior)

```python
# Predict:
P(WIN | bucket) = alpha / (alpha + beta)

# Online update (immediate, per-trade):
if WIN:  alpha += 1
if LOSS: beta  += 1
```

**Lưu file:** `models/btc_ml/bayesian_buckets.pkl`

**Public interface:**
```python
class BayesianMLModel:
    def predict_proba(self, features: np.ndarray) -> float:
        """Bucket lookup → Beta mean."""

    def update(self, features: np.ndarray, won: bool) -> None:
        """Immediate per-sample update (no batching needed)."""

    def save(self, path: Path) -> None
    def load(self, path: Path) -> None
```

---

### 5.6 Ensemble (`ensemble.py`)

**Nhiệm vụ:** Aggregate 3 model probabilities → final P(WIN).

```python
@dataclass(slots=True)
class MLSignalResult:
    probability: float          # Final weighted average P(WIN)
    xgb_prob: float
    lstm_prob: float
    bayesian_prob: float
    passes_gate: bool           # probability >= threshold
    is_cold_start: bool         # True nếu chưa đủ live trades để online update

class WeightedEnsemble:
    def __init__(self, weights: EnsembleWeights):
        # weights.xgboost + weights.lstm + weights.bayesian must sum to 1.0
        ...

    def predict(
        self,
        xgb_prob: float,
        lstm_prob: float,
        bayesian_prob: float,
        threshold: float,
    ) -> MLSignalResult:
        probability = (
            self.weights.xgboost  * xgb_prob +
            self.weights.lstm     * lstm_prob +
            self.weights.bayesian * bayesian_prob
        )
        return MLSignalResult(
            probability=probability,
            xgb_prob=xgb_prob,
            lstm_prob=lstm_prob,
            bayesian_prob=bayesian_prob,
            passes_gate=probability >= threshold,
        )
```

---

### 5.7 ML Signal Engine (`ml_signal_engine.py`)

**Nhiệm vụ:** Main interface — load models, predict, coordinate online updates.

```python
class MLSignalEngine:
    def __init__(self, config: MLConfig) -> None:
        self._feature_builder = FeatureBuilder()
        self._xgb = XGBoostMLModel()
        self._lstm = LSTMMLModel(seq_len=config.sequence_length)
        self._bayesian = BayesianMLModel()
        self._ensemble = WeightedEnsemble(config.ensemble_weights)
        self._live_buffer: deque[TradeRecord] = deque(maxlen=500)
        self._models_loaded = False

    def load_models(self) -> bool:
        """Load all 3 models from disk. Returns True if successful."""

    def predict(self, feature_vector: FeatureVector) -> MLSignalResult:
        """Run all 3 models → weighted ensemble → gate check."""

    def on_trade_result(
        self,
        feature_vector: FeatureVector,
        signal_direction: str,
        won: bool,
    ) -> None:
        """Record live trade result. Trigger online update if buffer full."""

    def _trigger_online_update(self) -> None:
        """Background thread: update XGBoost (warm-start) + LSTM (gradient) + Bayesian (immediate)."""
```

---

### 5.8 Trainer (`trainer.py`)

**Nhiệm vụ:** Offline training sau khi backtester tạo data.

```python
class BTCMLTrainer:
    async def train_from_backtest(
        self,
        data: BacktestResult,
        progress_callback: Callable[[str, float], None] | None = None,
    ) -> None:
        """
        1. Split: 80% train / 20% validation
        2. Train XGBoost on tabular features
        3. Train LSTM on sequences (PyTorch, CPU, ~5-10 min)
        4. Initialize Bayesian buckets from training data
        5. Evaluate all 3 on validation set → log metrics
        6. Save all models
        """

    def evaluate(self, data: pd.DataFrame) -> TrainingMetrics:
        """Return win_rate, accuracy, precision, recall per model + ensemble."""
```

**Training metrics logged:**
```
XGBoost:  accuracy=0.58, precision=0.61, recall=0.55, AUC=0.63
LSTM:     accuracy=0.56, precision=0.59, recall=0.54, AUC=0.61
Bayesian: accuracy=0.54, precision=0.57, recall=0.52, AUC=0.58
Ensemble: accuracy=0.60, precision=0.63, recall=0.57, AUC=0.65
```

---

## 6. Data Flow

```
┌──────────────────────────────────────────────────────────────────┐
│                    SIGNAL FLOW (LIVE)                            │
│                                                                  │
│  [Binance CCXT] → candles (last 26+)                            │
│         │                                                        │
│  [FeatureBuilder] → FeatureVector (values[32], sequence[20×32]) │
│         │                           │                            │
│  [BTCSignalEngine]          [MLSignalEngine]                     │
│  indicator_score (0-100)    ├─ XGBoostModel → P_xgb             │
│         │                   ├─ LSTMModel    → P_lstm             │
│         │                   └─ BayesianModel→ P_bayes            │
│         │                          │                             │
│         │                   [WeightedEnsemble]                   │
│         │                   P_final = 0.5×P_xgb                 │
│         │                           + 0.35×P_lstm               │
│         │                           + 0.15×P_bayes              │
│         │                          │                             │
│  [AND Gate]─────────────────────────                             │
│  indicator_score ≥ 65                                            │
│  AND P_final ≥ 0.60                                              │
│         │ PASS                                                   │
│  [BTCMarketFinder] → ratio filter                               │
│         │                                                        │
│  [BTCExecutor] → place order                                     │
│         │                                                        │
│  [on_trade_result()] → MLSignalEngine.on_trade_result()         │
│         │                                                        │
│  [Online Update Buffer] → every 10 trades:                       │
│  ├─ XGBoost: warm-start retrain                                  │
│  ├─ LSTM: mini-batch gradient step                               │
│  └─ Bayesian: already updated per-trade                          │
└──────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────┐
│              OFFLINE TRAINING FLOW (one-time setup)              │
│                                                                  │
│  [BTCBacktester]                                                 │
│  └─ Fetch 6mo OHLCV from Binance                                 │
│  └─ Slide window → compute features + labels                    │
│  └─ Save backtester_data.parquet                                 │
│         │                                                        │
│  [BTCMLTrainer]                                                  │
│  └─ 80/20 train/val split                                        │
│  └─ Train XGBoost (tabular)    → xgboost.pkl                    │
│  └─ Train LSTM (sequences)     → lstm_state.pt                  │
│  └─ Init Bayesian from data    → bayesian_buckets.pkl           │
│  └─ Log metrics to GUI / log                                     │
└──────────────────────────────────────────────────────────────────┘
```

---

## 7. GUI Additions (btc_auto.py)

**New section: ML CONFIG**

```
┌──────────────────────────────────────────────────────────────────┐
│  ML SIGNAL FILTER                                                │
│  [✓ Enabled]  ML Threshold: [60%]                               │
│                                                                  │
│  Weights: XGB [50%]  LSTM [35%]  Bayes [15%]                   │
│                                                                  │
│  Status: ● Trained (2026-04-11)  Live trades: 47               │
│  [▶ Run Backtester]  [🔁 Train Models]                          │
│  Backtest progress: ████████░░ 80%                              │
├──────────────────────────────────────────────────────────────────┤
│  ML SIGNAL (current)                                             │
│  P(WIN): 0.68  XGB:0.71  LSTM:0.65  Bayes:0.62  ✓ PASS        │
└──────────────────────────────────────────────────────────────────┘
```

**Events emitted on EventBus:**
- `"BTC_ML_BACKTEST_PROGRESS"` — `{progress: 0.0..1.0}`
- `"BTC_ML_TRAIN_COMPLETE"` — `{metrics: {...}}`
- `"BTC_ML_PREDICT"` — `{probability, xgb_prob, lstm_prob, bayesian_prob, passes_gate}`
- `"BTC_ML_UPDATED"` — `{trade_count, model: "xgboost"|"lstm"|"bayesian"}`

---

## 8. Error Handling

| Scenario | Hành động |
|----------|-----------|
| Models chưa train (cold start) | ML gate disabled, chỉ dùng indicator score |
| Model file corrupt/missing | Log warning, disable ML gate cho session này |
| XGBoost retrain fail | Giữ model cũ, log error, tiếp tục |
| LSTM gradient NaN | Reset LSTM về pre-trained state, log warning |
| Bayesian bucket overflow | Normalize: scale α,β về (α+β=100) giữ tỷ lệ |
| CCXT fetch fail trong backtester | Retry 3 lần, abort với error message rõ ràng |
| PyTorch not installed | Disable LSTM, dùng XGBoost + Bayesian only |

---

## 9. File Structure & Dependencies

### New files:
```
src/btc_auto/ml/__init__.py
src/btc_auto/ml/backtester.py
src/btc_auto/ml/feature_builder.py
src/btc_auto/ml/ensemble.py
src/btc_auto/ml/trainer.py
src/btc_auto/ml/ml_signal_engine.py
src/btc_auto/ml/models/__init__.py
src/btc_auto/ml/models/xgboost_model.py
src/btc_auto/ml/models/lstm_model.py
src/btc_auto/ml/models/bayesian_model.py
models/btc_ml/                        (directory, gitignored)
tests/btc_auto/ml/test_feature_builder.py
tests/btc_auto/ml/test_backtester.py
tests/btc_auto/ml/test_ensemble.py
tests/btc_auto/ml/test_bayesian_model.py
```

### Modified files:
```
src/btc_auto/__init__.py              — thêm MLConfig dataclass
src/btc_auto/signal_engine.py         — accept optional MLSignalEngine, apply AND gate
src/gui/panels/btc_auto.py            — thêm ML CONFIG section + ML SIGNAL display
control_config.yaml                    — thêm btc_auto.ml section
pyproject.toml                         — thêm xgboost, torch (cpu), pandas, pyarrow
```

### New dependencies:
```toml
xgboost = ">=2.0"
torch = ">=2.1"          # CPU-only build
pandas = ">=2.0"
pyarrow = ">=14.0"       # cho parquet
```

---

## 10. Testing Strategy

| Layer | Test | What |
|-------|------|------|
| `FeatureBuilder` | Unit | Output shape (32,); values normalized; lag features correct |
| `BTCBacktester` | Unit (mock CCXT) | Labels correct; NEUTRAL filtered; output schema valid |
| `XGBoostModel` | Unit | predict_proba in [0,1]; warm-start doesn't raise; save/load round-trip |
| `LSTMModel` | Unit | predict_proba in [0,1]; gradient step doesn't NaN; save/load round-trip |
| `BayesianModel` | Unit | Prior = 0.5; update shifts correctly; bucket lookup deterministic |
| `WeightedEnsemble` | Unit | Weights sum check; threshold gate; cold start flag |
| `MLSignalEngine` | Integration | Full flow: features → predict → on_trade_result → online update triggers |
| `BTCAutoPanel ML` | Integration | Backtest button → progress events; Train button → train complete event |

---

## 11. Decision Log

| # | Quyết định | Alternatives | Lý do |
|---|-----------|--------------|-------|
| D1 | AND gate (không replace indicator) | Replace, weighted blend | Bảo tồn indicator logic; dễ debug; có thể disable ML độc lập |
| D2 | 3 models song song | 1 model, meta-learner | Mỗi model capture pattern khác nhau; robustness cao hơn |
| D3 | Weighted average ensemble | Majority vote, stacking | Đơn giản; user có thể config weights từ UI; ít overfit |
| D4 | XGBoost warm-start (rolling window) | Full retrain, partial_fit | XGBoost không có partial_fit; rolling window tránh forgetting |
| D5 | LSTM replay buffer | Full retrain mỗi batch | Tiết kiệm compute; đủ để adapt live patterns |
| D6 | Bayesian per-trade update | Batch update | Beta update O(1); không block main flow |
| D7 | PyTorch CPU cho LSTM | TensorFlow, numpy LSTM | Well-established; nhẹ hơn TF; native CPU inference |
| D8 | Cold start = disable ML gate | Use prior only | An toàn hơn: không gate dựa trên uninformed prior |
| D9 | Label window = 5 candles 1m | 3 candles, 10 candles | Match với BTC 5-min Polymarket market resolution |
| D10 | 32 features (không 39 như ban đầu) | 39, 50+ | YAGNI: candle shape + ATR thêm 5 feature có giá trị |

---

*Document generated from brainstorming session — 2026-04-11*
