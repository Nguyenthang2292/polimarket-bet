# Design: Aulekator Signal Layer Integration for `btc_auto`

**Date:** 2026-05-08  
**Status:** Approach A selected, design ready for implementation planning  
**Scope:** Port useful algorithms from `aulekator/Polymarket-BTC-15-Minute-Trading-Bot` into the existing `src/btc_auto` pipeline as native, testable signal components.

**References:**

- Source repo: <https://github.com/aulekator/Polymarket-BTC-15-Minute-Trading-Bot>
- Source commit inspected: `69985e574bec8330829a2e73280a62d3057e9eb3`
- Key source files:
  - `core/strategy_brain/signal_processors/orderbook_processor.py`
  - `core/strategy_brain/signal_processors/tick_velocity_processor.py`
  - `core/strategy_brain/signal_processors/spike_detector.py`
  - `core/strategy_brain/signal_processors/divergence_processor.py`
  - `core/strategy_brain/signal_processors/deribit_pcr_processor.py`
  - `core/strategy_brain/signal_processors/sentiment_processor.py`
  - `core/strategy_brain/fusion_engine/signal_fusion.py`
  - `feedback/learning_engine.py`

---

## 1. Understanding Summary

- **What is being built:** A native `btc_auto` signal layer that ports Aulekator's market microstructure and sentiment algorithms without importing the external bot runtime.
- **Why it exists:** The current `btc_auto` has strong probability/risk gates, but its base signal layer is mostly OHLCV technical indicators. The external repo adds Polymarket-native order-flow signals that can improve entry selection.
- **Who uses it:** The existing GUI/runtime-driven `btc_auto` bot. There is no requirement to run a new NautilusTrader bot, Redis controller, or separate runner.
- **Key constraints:** Keep executor, session manager, market finder, EV/Brownian/PrimaryProbability/Kelly gates intact. New signals must fail neutral and must not block the polling loop.
- **Explicit non-goals:** No full repo import, no NautilusTrader dependency, no Redis mode switch, no monkey patches, no replacement of `BTCExecutor`.
- **Implementation style:** Additive, feature-flagged, tested with pure functions plus mocked HTTP. Initial rollout should be shadow/confirm before active fusion.

---

## 2. Current `btc_auto` Baseline

### 2.1 Runtime Flow

Current runtime path in the GUI worker:

```text
BTCAutoRuntimeMixin._tick()
  -> BTCMarketFinder.find_symbol_candidates()
  -> CandidateSelector.select_best_opportunity(markets)
       -> BTCSignalEngine.get_signal()
       -> PrimaryProbabilityEngine.evaluate()
       -> EV gate / Bayesian gate / Brownian gate
       -> rank opportunity
  -> runtime ratio gate
  -> VisionOrderFilter.evaluate()
  -> BTCExecutor.place_order()
```

### 2.2 Existing Strengths

The existing module already covers several areas that overlap with the external repo:

| Existing `btc_auto` component | Capability |
| --- | --- |
| `BTCSignalEngine` | RSI, EMA, MACD, volume, Bollinger weighted technical signal |
| `PrimaryProbabilityEngine` | Binary option probability from strike, spot, volatility, momentum, reversion |
| `ev_engine.py` | EV, CLOB fee handling, Brownian gate, Bayesian update, Nash routing, Kelly sizing |
| `CandidateSelector` | Multi-symbol market selection, arb/DCA detection, EV/Bayes/Brownian filtering |
| `BTCExecutor` | Signed CLOB limit/market-like order handling, min notional handling, DCA/arb order paths |
| `ml/` | Optional XGBoost/LSTM/Bayesian ensemble, backtest, trainer, online update |

### 2.3 Gap To Fill

The external repo's highest-value additions are not its runtime architecture. The valuable part is the signal set:

- Polymarket order book imbalance.
- Polymarket probability tick velocity.
- Polymarket probability spike/reversion.
- BTC spot momentum vs Polymarket probability divergence.
- Deribit short-dated options put/call sentiment.
- Fear & Greed sentiment.
- Weighted signal fusion.
- Performance-based signal weight learning.

These should become native `btc_auto` signals, not a second bot.

---

## 3. Design Decision

Selected approach: **A. Port algorithms into a native `btc_auto` signal layer.**

Rejected approaches:

| Alternative | Rejection reason |
| --- | --- |
| Import the external 7-phase bot | Would duplicate runtime, pull Nautilus/Redis assumptions, and compete with `BTCExecutor`/GUI session state. |
| Only add orderbook/tick gates | Lowest risk, but leaves fusion and signal attribution underused. |
| Replace `BTCSignalEngine` | Too disruptive. The existing technical, ML, EV, and probability code should stay authoritative until new signals are calibrated. |

---

## 4. Target Architecture

### 4.1 New Layer

Add a **Market Signal Layer** inside `src/btc_auto`, evaluated by `CandidateSelector` for each candidate market.

```text
CandidateSelector
  -> BTCSignalEngine.get_signal()
  -> MarketSignalLayer.evaluate(market, signal, candles)
       -> OrderBookImbalanceSignal
       -> TickVelocitySignal
       -> ProbabilitySpikeSignal
       -> SpotPolyDivergenceSignal
       -> DeribitPCRSignal
       -> FearGreedSignal
       -> SignalFusion
  -> PrimaryProbabilityEngine.evaluate()
  -> External signal policy: shadow / confirm / fusion
  -> EV / Bayesian / Brownian gates
  -> rank opportunity
```

### 4.2 Proposed Files

| File | Responsibility |
| --- | --- |
| `src/btc_auto/market_signal_layer.py` | Orchestrates new external/microstructure signals and fusion. |
| `src/btc_auto/market_signal_models.py` | Pure dataclasses and type aliases. |
| `src/btc_auto/market_signal_sources.py` | Async HTTP fetchers and caches for CLOB book, Deribit, sentiment. |
| `src/btc_auto/market_signal_algorithms.py` | Pure algorithm functions for imbalance, velocity, spike, divergence, fusion. |
| `tests/btc_auto/test_market_signal_algorithms.py` | Pure unit tests. |
| `tests/btc_auto/test_market_signal_layer.py` | Layer tests with fake sources. |
| `tests/btc_auto/test_candidate_selector_market_signals.py` | Integration tests around `CandidateSelector`. |

This split keeps network code out of pure algorithms and makes the risky logic testable without live APIs.

---

## 5. Data Contracts

### 5.1 Direction Mapping

Use the existing `btc_auto` direction vocabulary:

```python
Direction = Literal["UP", "DOWN", "NEUTRAL"]
```

Do not introduce `BULLISH`/`BEARISH` into public `btc_auto` APIs. External repo semantics map as:

| External repo direction | `btc_auto` direction |
| --- | --- |
| `BULLISH` | `UP` |
| `BEARISH` | `DOWN` |
| `NEUTRAL` | `NEUTRAL` |

### 5.2 Market Signal

```python
@dataclass(slots=True)
class MarketSignal:
    source: str
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    confidence: float          # 0.0..1.0, signal confidence only
    score: float               # 0.0..100.0, derived from confidence and strength
    weight: float
    metadata: dict[str, Any]
```

Important: `confidence` is **not** automatically a calibrated win probability. It may inform fusion and Bayesian evidence, but it should not directly feed EV unless explicitly calibrated later.

### 5.3 Fusion Result

```python
@dataclass(slots=True)
class MarketSignalFusionResult:
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    score: float
    confidence: float
    signals: list[MarketSignal]
    up_contribution: float
    down_contribution: float
    total_contribution: float
    actionable: bool
    metadata: dict[str, Any]
```

### 5.4 Rolling Price Sample

`TickVelocitySignal` cannot rely on Nautilus quote ticks in this project. Use polling snapshots:

```python
@dataclass(slots=True)
class ProbabilitySample:
    market_id: str
    token_id: str
    timestamp: datetime
    yes_price: float
    no_price: float
```

The layer keeps an in-memory bounded buffer by `market_id`.

---

## 6. Algorithms To Port

### 6.1 Order Book Imbalance

Source concept: Aulekator's `OrderBookImbalanceProcessor`.

Input:

- `market.yes_token`.
- CLOB `/book?token_id=<yes_token>` response.
- Top N bid/ask levels.

Computation:

```text
bid_volume_usdc = sum(price * size for top bids)
ask_volume_usdc = sum(price * size for top asks)
imbalance = (bid_volume_usdc - ask_volume_usdc) / (bid_volume_usdc + ask_volume_usdc)
```

Direction:

| Condition | Direction |
| --- | --- |
| `imbalance >= +threshold` | `UP` |
| `imbalance <= -threshold` | `DOWN` |
| otherwise | no signal |

Default thresholds:

```yaml
orderbook:
  enabled: true
  imbalance_threshold: 0.30
  wall_threshold: 0.20
  min_book_volume_usdc: 50.0
  top_levels: 10
  cache_seconds: 3.0
  timeout_seconds: 3.0
```

Notes:

- Fetch YES book only. Positive imbalance means demand for YES, therefore `UP`.
- If total book volume is too low, return neutral.
- Detect wall by checking any single top-level order whose USD value exceeds `wall_threshold * total_volume`.
- Wall boosts confidence but should not flip direction.

### 6.2 Tick Velocity

Source concept: Aulekator's `TickVelocityProcessor`.

Input:

- Rolling `ProbabilitySample` buffer per market.
- Current YES probability from Gamma snapshot or CLOB best price.

Computation:

```text
velocity_60s = (current_yes - yes_60s_ago) / yes_60s_ago
velocity_30s = (current_yes - yes_30s_ago) / yes_30s_ago
acceleration = velocity_30s - (velocity_60s - velocity_30s)
```

Direction:

| Condition | Direction |
| --- | --- |
| primary velocity > threshold | `UP` |
| primary velocity < -threshold | `DOWN` |
| below threshold | no signal |

Default thresholds:

```yaml
tick_velocity:
  enabled: true
  sample_window_seconds: 120
  velocity_threshold_60s: 0.015
  velocity_threshold_30s: 0.010
  min_samples: 3
  max_target_time_error_seconds: 20
```

Adaptation from external repo:

- The external bot gets quote ticks. This project polls candidates every `signal.poll_interval_sec`.
- With the current default `poll_interval_sec=30`, 30s/60s velocity can work but will be coarse.
- If active fusion is enabled, recommended `poll_interval_sec <= 15` for more stable velocity.

### 6.3 Probability Spike / Reversion

Source concept: Aulekator's `SpikeDetectionProcessor`.

Input:

- Rolling YES probability samples.
- Current YES price.

Detection modes:

| Mode | Logic | Direction |
| --- | --- | --- |
| MA deviation | YES price deviates from recent mean by `deviation_threshold` | Fade the spike: high YES -> `DOWN`, low YES -> `UP` |
| Short velocity | YES price moves quickly while not already at MA extreme | Follow short momentum |

Default thresholds:

```yaml
probability_spike:
  enabled: true
  ma_lookback_samples: 20
  deviation_threshold: 0.05
  velocity_threshold: 0.03
  min_confidence: 0.55
```

Guardrails:

- Do not run if fewer than `ma_lookback_samples`.
- Keep this weight lower than orderbook/tick velocity because it can conflict with late-market trend following.

### 6.4 Spot vs Polymarket Divergence

Source concept: Aulekator's corrected `PriceDivergenceProcessor`.

Input:

- BTC spot candles already fetched by `BTCSignalEngine`.
- Polymarket YES/NO prices from `Market`.

Signals:

| Condition | Direction |
| --- | --- |
| BTC spot momentum strongly up while YES probability is still near 50 | `UP` |
| BTC spot momentum strongly down while YES probability is still near 50 | `DOWN` |
| YES probability is very high but spot momentum does not confirm | `DOWN` fade |
| YES probability is very low but spot momentum does not confirm | `UP` fade |

Default thresholds:

```yaml
spot_poly_divergence:
  enabled: true
  momentum_threshold: 0.003
  high_prob_threshold: 0.68
  low_prob_threshold: 0.32
  neutral_min: 0.35
  neutral_max: 0.65
  min_confidence: 0.55
```

Important:

- Never compare Polymarket probability directly to BTC USD price.
- Use spot momentum and Polymarket probability zones only.

### 6.5 Deribit Put/Call Ratio

Source concept: Aulekator's `DeribitPCRProcessor`.

Input:

- Public Deribit BTC option summaries.
- Prefer short-dated contracts.

Default behavior:

```yaml
deribit_pcr:
  enabled: false
  cache_seconds: 300
  max_days_to_expiry: 2
  bullish_pcr_threshold: 1.20
  bearish_pcr_threshold: 0.70
  min_open_interest: 100.0
  min_confidence: 0.55
```

Why default disabled:

- It is an external public API.
- It is slower-moving than 15-minute Polymarket markets.
- It should first run in shadow mode and be validated before affecting live entry.

### 6.6 Fear & Greed Sentiment

Source concept: Aulekator's `SentimentProcessor`.

Default behavior:

```yaml
fear_greed:
  enabled: false
  cache_seconds: 900
  extreme_fear_threshold: 25
  extreme_greed_threshold: 75
  min_confidence: 0.50
```

Rationale:

- Daily sentiment is weak for 5m/15m contracts.
- If enabled, give it low weight and use it as Bayesian evidence, not a hard gate.

---

## 7. Fusion

### 7.1 Weighted Vote

Port the external repo's contribution-based vote, but normalize for `UP`/`DOWN`.

```text
contribution = weight * confidence * strength_factor
```

Where `strength_factor` can be approximated from score:

```text
strength_factor = clamp(score / 100, 0, 1)
```

Fusion:

```text
up_contribution = sum(contribution where direction == UP)
down_contribution = sum(contribution where direction == DOWN)
dominant = max(up_contribution, down_contribution)
score = dominant / (up_contribution + down_contribution) * 100
confidence = weighted average of supporting signal confidences
```

Default weights:

```yaml
fusion_weights:
  orderbook_imbalance: 0.30
  tick_velocity: 0.25
  spot_poly_divergence: 0.18
  probability_spike: 0.12
  deribit_pcr: 0.10
  fear_greed: 0.05
```

### 7.2 Policy Modes

The signal layer must support controlled rollout:

| Mode | Behavior |
| --- | --- |
| `shadow` | Compute and log signals only. No direction/score/gate changes. Recommended default for first implementation. |
| `confirm` | Strong opposing external fusion can block an existing trade. Strong aligned fusion can boost ranking. It cannot create a trade from neutral. |
| `fusion` | External fusion may create direction from neutral when primary probability allows fallback and downstream EV/Brownian gates still pass. It should not override a passing `PrimaryProbabilityEngine` by default. |

Recommended config:

```yaml
market_signal_layer:
  enabled: true
  mode: shadow
  min_fusion_score: 60.0
  min_fusion_confidence: 0.55
  block_on_strong_opposition: true
  allow_neutral_to_signal: false
  allow_override_primary_probability: false
```

---

## 8. Integration Points

### 8.1 `BTCAutoConfig`

Add config dataclasses to `src/btc_auto/__init__.py`:

```python
@dataclass(slots=True)
class MarketSignalLayerConfig:
    enabled: bool = True
    mode: Literal["shadow", "confirm", "fusion"] = "shadow"
    min_fusion_score: float = 60.0
    min_fusion_confidence: float = 0.55
    block_on_strong_opposition: bool = True
    allow_neutral_to_signal: bool = False
    allow_override_primary_probability: bool = False
    weights: MarketSignalWeights = field(default_factory=MarketSignalWeights)
    orderbook: OrderBookSignalConfig = field(default_factory=OrderBookSignalConfig)
    tick_velocity: TickVelocitySignalConfig = field(default_factory=TickVelocitySignalConfig)
    probability_spike: ProbabilitySpikeSignalConfig = field(default_factory=ProbabilitySpikeSignalConfig)
    spot_poly_divergence: SpotPolyDivergenceSignalConfig = field(default_factory=SpotPolyDivergenceSignalConfig)
    deribit_pcr: DeribitPCRSignalConfig = field(default_factory=DeribitPCRSignalConfig)
    fear_greed: FearGreedSignalConfig = field(default_factory=FearGreedSignalConfig)
```

Also update:

- `BTCAutoConfig.from_mapping()`.
- `BTCAutoConfig.as_dict()`.
- GUI state mapper should preserve unknown/current values even if UI does not expose controls immediately.

### 8.2 `CandidateSelector`

Add optional dependency:

```python
market_signal_layer: MarketSignalLayer | None = None
```

Pseudo-flow inside `select_best_opportunity()`:

```python
signal = await signal_engine.get_signal()
candles = signal_engine.latest_candles()

external = await self._market_signal_layer.evaluate(
    market=market,
    base_signal=signal,
    candles=candles,
    now=now,
)
self._merge_external_breakdown(signal, external)

primary_result = self._primary_engine.evaluate(...)
if primary_result.passes:
    signal.direction = primary_result.direction
    signal.score = primary_result.score
    signal.breakdown["probability_source"] = "primary_probability"

policy_result = self._apply_market_signal_policy(signal, external, primary_result)
if policy_result.blocked:
    continue
```

External signals should write breakdown keys with a stable prefix:

```text
external_enabled
external_mode
external_direction
external_score
external_confidence
external_actionable
external_up_contribution
external_down_contribution
external_sources
external_block_reason
external_orderbook_imbalance
external_orderbook_bid_usdc
external_orderbook_ask_usdc
external_tick_velocity_30s
external_tick_velocity_60s
external_probability_spike_deviation
external_spot_poly_momentum
external_deribit_pcr
external_fear_greed_score
```

### 8.3 Bayesian Evidence

Extend `update_bayesian()` only after the signal layer is present.

Do not feed raw external confidence directly as probability. Instead, use mild likelihood ratios:

```yaml
bayesian_gate:
  lr_orderbook_support: 1.6
  lr_orderbook_against: 0.65
  lr_tick_velocity_support: 1.5
  lr_tick_velocity_against: 0.70
  lr_spot_poly_support: 1.4
  lr_spot_poly_against: 0.75
  lr_probability_spike_support: 1.2
  lr_probability_spike_against: 0.80
```

Evidence application:

| External signal | Same direction as trade | Opposite direction |
| --- | --- | --- |
| Orderbook imbalance | support LR | against LR |
| Tick velocity | support LR | against LR |
| Spot/poly divergence | support LR | against LR |
| Probability spike | support LR | against LR |
| Deribit/FearGreed | support LR, low weight | against LR, low weight |

### 8.4 Ranking

In `confirm` mode, aligned external fusion can boost ranking but not bypass gates:

```text
score_boost = min(10, max(0, (external_score - min_fusion_score) * 0.25))
rank_score = min(100, signal.score + score_boost)
```

In `shadow` mode, ranking must be unchanged.

In `fusion` mode, a neutral base signal can become actionable only if:

- `allow_neutral_to_signal == true`.
- external fusion is actionable.
- primary probability is either disabled or skipped for an allowed fallback reason.
- EV/Brownian/Bayesian downstream gates pass.

---

## 9. Error Handling And Reliability

### 9.1 Fail-Neutral Rule

Any source failure returns no signal:

- HTTP timeout.
- non-200 response.
- malformed JSON.
- missing token id.
- insufficient samples.
- stale cache.

No exception from the new layer should escape `CandidateSelector.select_best_opportunity()`.

### 9.2 Latency Budget

Target:

- CLOB book: <= 3s timeout, cache 3s per token.
- Deribit PCR: <= 5s timeout, cache 300s.
- Fear & Greed: <= 5s timeout, cache 900s.
- Pure algorithms: negligible.

Candidate selector should fetch independent slow sources with `asyncio.gather(..., return_exceptions=True)` where useful.

### 9.3 Data Freshness

Reject signal inputs when:

- orderbook snapshot older than config cache window.
- tick samples do not include current market.
- target sample for 30s/60s velocity is outside `max_target_time_error_seconds`.
- market is too close to close if existing `market_selection.close_window_min_sec` blocks it.

---

## 10. Security And Privacy

- No new private keys or authenticated APIs.
- Do not persist full order books by default.
- Persist only summary fields in existing trade/session records if needed.
- Avoid logging token ids in full when logging source errors; truncate if necessary.

---

## 11. Testing Strategy

### 11.1 Pure Unit Tests

Add `tests/btc_auto/test_market_signal_algorithms.py`:

- Orderbook imbalance returns `UP` for bid-heavy book.
- Orderbook imbalance returns `DOWN` for ask-heavy book.
- Thin book returns no signal.
- Wall detection boosts confidence but does not flip direction.
- Tick velocity computes 30s/60s movement and acceleration.
- Tick velocity rejects insufficient samples.
- Probability spike fades MA deviation.
- Probability spike follows short momentum when not already extreme.
- Spot/poly divergence detects momentum mispricing.
- Spot/poly divergence fades unsupported extreme probability.
- Fusion chooses dominant contribution and computes score.
- Fusion returns neutral for no signals or low contribution.

### 11.2 Config Tests

Add to `tests/btc_auto/test_config_edge_cases.py` or new file:

- `MarketSignalLayerConfig` clamps invalid weights/thresholds.
- `mode` falls back to `shadow` when invalid.
- `as_dict()` round-trips all new config.
- UI state mapper preserves new config when UI only edits old fields.

### 11.3 CandidateSelector Integration Tests

Add `tests/btc_auto/test_candidate_selector_market_signals.py`:

- Shadow mode does not alter direction/score/ranking.
- Confirm mode blocks strong external opposition.
- Confirm mode allows aligned signal through existing EV/Brownian gates.
- Fusion mode can convert neutral to directional only when `allow_neutral_to_signal=true`.
- External-only signal cannot bypass EV when no probability source exists.
- Source exceptions are logged in breakdown and do not fail the cycle.

### 11.4 Regression Tests

Existing tests should still pass:

- `tests/btc_auto/test_candidate_selector.py`
- `tests/btc_auto/test_candidate_selector_gates.py`
- `tests/btc_auto/test_primary_probability.py`
- `tests/btc_auto/test_executor.py`
- GUI mapper/panel tests.

### 11.5 Live Validation Before Enablement

Run in `shadow` for at least several sessions and inspect:

- external direction distribution.
- alignment with final trade direction.
- blocked-trade hypothetical outcomes.
- latency per cycle.
- source error rates.
- PnL by source attribution.

Only then move to `confirm`, then optionally `fusion`.

---

## 12. Rollout Plan

### Phase 1: Pure Algorithms

- Add model dataclasses.
- Add pure algorithm functions.
- Add unit tests.
- No runtime integration yet.

### Phase 2: Source Layer

- Add async CLOB book fetcher with cache.
- Add in-memory probability sample buffer.
- Add optional Deribit/FearGreed fetchers, disabled by default.
- Add tests with fake transports.

### Phase 3: Config

- Add config dataclasses and mapping.
- Add `as_dict()` support.
- Update state mapper to preserve config.
- Do not expose every setting in GUI initially.

### Phase 4: Shadow Integration

- Instantiate layer inside `CandidateSelector`.
- Merge breakdown fields.
- Keep behavior unchanged when `mode=shadow`.
- Add integration tests proving no behavior changes.

### Phase 5: Confirm Mode

- Enable block-on-strong-opposition.
- Add score boost for aligned fusion.
- Extend Bayesian evidence with external signal LRs.

### Phase 6: Fusion Mode

- Allow neutral-to-signal only behind explicit config.
- Require downstream probability gate: primary, ML, or Brownian.
- Do not allow raw external confidence to become EV probability.

### Phase 7: Learning

- Add performance attribution by `external_sources`.
- Implement conservative weight optimizer only after enough settled trades.
- Store learned weights separately from static defaults.

---

## 13. Risks

| Risk | Mitigation |
| --- | --- |
| Orderbook imbalance can be spoofed | Use top-level wall detection only as confidence boost, not standalone certainty. Require EV/Brownian/primary confirmation. |
| Polling cadence too slow for tick velocity | Keep shadow first. Recommend `poll_interval_sec <= 15` if active. Reject stale/low-sample velocity. |
| External APIs add latency | Cache aggressively, fail neutral, use timeouts. |
| Raw confidence misused as probability | Explicitly prohibit direct EV use. Use Bayesian LR or downstream Brownian/primary probability. |
| Signal conflict increases churn | Use mode gating and block only strong opposition. |
| Too many config controls in GUI | Add config support first, GUI controls later. |

---

## 14. Decision Log

| Decision | Alternatives | Reason |
| --- | --- | --- |
| Port algorithms natively into `src/btc_auto` | Import external repo, create second runner | Keeps current executor/session/GUI architecture stable. |
| Add a Market Signal Layer under `CandidateSelector` | Replace `BTCSignalEngine`, modify executor | Candidate selection is where market, signal, candles, and gates meet. |
| Default to `shadow` mode | Enable active fusion immediately | Live trading risk requires measurement before behavior change. |
| Keep `PrimaryProbabilityEngine` authoritative | Let external confidence drive EV directly | Existing probability engine is more mathematically grounded and already tested. |
| Use Bayesian likelihood ratios for external evidence | Treat each source as calibrated probability | External source confidence is directional evidence, not calibrated win probability. |
| Use polling buffer for tick velocity | Add Nautilus quote stream | Avoids importing external runtime assumptions. |
| Disable Deribit/FearGreed by default | Enable all source algorithms | These signals are slower-moving and less directly tied to 15-minute Polymarket price action. |

---

## 15. Acceptance Criteria

Implementation is acceptable when:

- All new algorithms are covered by deterministic unit tests.
- `mode=shadow` produces no behavioral change in existing CandidateSelector tests.
- HTTP source failures never fail the trading cycle.
- Breakdown includes enough fields to audit each external signal decision.
- No new secret or authenticated dependency is required.
- Existing EV/Brownian/PrimaryProbability/Kelly behavior remains intact.
- Documentation and config defaults make it clear that active fusion is opt-in.

---

## 16. Implementation Handoff

Recommended first implementation PR:

1. Add `market_signal_models.py`.
2. Add `market_signal_algorithms.py`.
3. Add pure tests for orderbook, velocity, spike, divergence, and fusion.
4. Do not wire into runtime yet.

Second PR:

1. Add source/cache layer.
2. Add `MarketSignalLayer`.
3. Wire into `CandidateSelector` in `shadow` mode only.
4. Add integration tests proving no behavior change outside breakdown telemetry.

