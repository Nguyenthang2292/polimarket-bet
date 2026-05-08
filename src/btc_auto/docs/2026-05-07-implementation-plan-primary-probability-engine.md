# Implementation Plan: Primary Probability Engine for `btc_auto`

**Date:** 2026-05-07  
**Status:** Proposed implementation plan  
**Decision:** Use a Black-Scholes/EWMA/logit probability engine as the primary probability source for `btc_auto`.

References:

- [joicodev/polymarket-bot README](https://github.com/joicodev/polymarket-bot)
- [System Architecture](https://joicodev-polymarket-bot-81.mintlify.app/concepts/overview)
- [How Predictions Work](https://joicodev-polymarket-bot-81.mintlify.app/concepts/how-predictions-work)
- [Default config](https://raw.githubusercontent.com/joicodev/polymarket-bot/main/config/default.json)

---

## 1. Goal

Make `btc_auto` use an explicit probability model for BTC up/down markets:

```text
current BTC price + strike price + time remaining + EWMA volatility
    -> Black-Scholes binary probability
    -> logit-space momentum/reversion adjustment
    -> abstention checks
    -> primary trade probability
```

This probability becomes the main input for:

- candidate direction: UP/DOWN/NEUTRAL
- EV gate
- Bayesian posterior
- Kelly sizing
- trade logs and later calibration

Existing ML and Brownian logic should remain available as confirmation/fallback. They should no longer be required for every trade when the primary engine has enough strike/time/price data.

---

## 2. Current State

Relevant current modules:

| File | Current role | Change needed |
|------|--------------|---------------|
| `src/btc_auto/__init__.py` | Config dataclasses and `SignalResult` | Add `PrimaryProbabilityConfig`; include in `BTCAutoConfig.from_mapping()` and `as_dict()` |
| `src/btc_auto/market_finder.py` | Finds active up/down markets and maps symbols | Add strike fields to `Market`; resolve strike via Vatic/parse fallback |
| `src/btc_auto/signal_engine.py` | Builds indicator score and optional ML result from OHLCV | Keep as technical context; expose latest candles already exists |
| `src/btc_auto/candidate_selector.py` | Applies arb/DCA, signal, longshot, EV, Bayesian, Brownian gates | Run primary probability before legacy direction gate; make it the probability source |
| `src/btc_auto/ev_engine.py` | Pure math for EV/Kelly/Bayesian/Brownian | Either add probability math here or create dedicated pure module |
| `src/btc_auto/executor.py` | Places orders and sizes positions | Update Kelly probability source priority |
| `tests/` | Unit/integration tests | Add pure math, selector, config, and settlement telemetry tests |

Important current behavior to preserve:

- `ArbOpportunity` and `DCAOpportunity` ranking stays before momentum/probability opportunities.
- `BTCExecutor` signing/order submission stays unchanged.
- Existing `ev_gate`, `bayesian_gate`, `brownian_gate`, `nash`, and `sizing` config remains backward compatible.
- If the new engine is disabled, current behavior should remain unchanged.

---

## 3. Target Architecture

### 3.1 Pipeline

Current momentum path should become:

```text
MarketFinder
    -> CandidateSelector
        -> SignalEngine gets OHLCV/ML/technical breakdown
        -> PrimaryProbabilityEngine uses market strike + candles/current price + close time
        -> direction/probability chosen from primary engine
        -> Longshot filter
        -> EV gate
        -> Bayesian update
        -> Brownian/ML confirmation or fallback
        -> TradeOpportunity
            -> Executor
                -> Kelly sizing from posterior/primary probability
```

The key structural change is in `CandidateSelector`: do not skip immediately when the legacy indicator signal is `NEUTRAL` if the primary probability engine is enabled and has enough data. Instead, the primary engine decides the direction and confidence.

### 3.2 Probability Source Priority

Use this priority everywhere a trade probability is needed:

1. `posterior_probability`
2. `primary_probability`
3. `ml_probability`
4. `bm_probability`
5. `signal.score / 100.0`
6. fixed sizing fallback

`posterior_probability` may use `primary_probability` as prior. `ml_probability` and `bm_probability` should not overwrite a valid primary probability unless the config explicitly says to require/allow confirmation.

---

## 4. New Config

Add to `src/btc_auto/__init__.py`:

```python
@dataclass(slots=True)
class PrimaryProbabilityConfig:
    enabled: bool = True

    # Data sources
    price_source: str = "latest_candle_close"  # later: "chainlink_ws"
    strike_source: str = "vatic_then_parse"
    max_stale_price_sec: float = 10.0
    min_observations: int = 50

    # Volatility / Black-Scholes
    ewma_lambda: float = 0.94
    min_sigma_annual: float = 0.01
    max_sigma_annual: float = 5.0
    seconds_per_year: float = 365.0 * 24.0 * 3600.0

    # Logit adjustment
    momentum_lookback: int = 30
    reversion_lookback: int = 60
    logit_momentum_weight: float = 150.0
    logit_reversion_weight: float = 80.0
    near_expiry_guard_sec: float = 5.0

    # Direction and abstention
    direction_threshold: float = 0.60
    dead_zone: float = 0.10
    sigma_multiplier: float = 2.0
    min_edge_pp: float = 0.10
    min_margin_pp: float = 0.15
    min_ev_threshold: float = 0.05

    # Confirmation/fallback
    fallback_to_brownian: bool = True
    fallback_to_ml: bool = True
    require_confirmation: bool = False
    confirmation_max_divergence_pp: float = 0.25
```

Add field:

```python
@dataclass(slots=True)
class BTCAutoConfig:
    # ...
    primary_probability: PrimaryProbabilityConfig = field(default_factory=PrimaryProbabilityConfig)
```

Parsing rules:

- Clamp probabilities to `[0.0, 1.0]`.
- Clamp `ewma_lambda` to `[0.0, 0.999]`.
- Clamp `direction_threshold` to `[0.50, 0.99]`.
- Clamp observation windows to at least `2`.
- Preserve defaults when `primary_probability` section is absent.

`as_dict()` must include the full section so UI/config snapshots can show the active probability settings.

---

## 5. New Data Contracts

Create `src/btc_auto/primary_probability.py`.

Keep this module pure: no HTTP, no DB, no CCXT, no order placement.

```python
@dataclass(slots=True)
class PriceObservation:
    timestamp: datetime
    price: float


@dataclass(slots=True)
class PrimaryProbabilityInput:
    symbol: str
    current_price: float
    strike_price: float
    closes_at: datetime
    observations: list[PriceObservation]
    market_up_price: float
    market_down_price: float


@dataclass(slots=True)
class PrimaryProbabilityResult:
    up_probability: float
    trade_probability: float
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    score: int
    base_probability: float
    final_probability: float
    sigma_annual: float
    mean_sigma_annual: float
    momentum_roc: float
    reversion_signal: float
    time_remaining_sec: float
    edge_pp: float
    margin_pp: float
    ev: float
    ev_roi: float
    passes: bool
    skip_reason: str
    probability_source: str = "primary_probability"
```

Rationale:

- `up_probability` is always probability that BTC closes above strike.
- `trade_probability` is probability for the selected side. For DOWN, this is `1.0 - up_probability`.
- `direction` is derived from `up_probability`, not from indicator votes.
- `skip_reason` is a stable machine-readable string for logs/tests.

---

## 6. Probability Math

### 6.1 EWMA Volatility

Use per-second EWMA variance, then annualize for Black-Scholes.

```python
r_i = ln(price_i / price_{i-1})
dt_i = max((ts_i - ts_{i-1}).total_seconds(), 1.0)
var_per_second_i = r_i ** 2 / dt_i
ewma_var = lambda * ewma_var + (1 - lambda) * var_per_second_i
sigma_annual = sqrt(ewma_var * seconds_per_year)
```

If using 1-minute OHLCV candles, convert each candle close into a `PriceObservation`; `dt_i` will naturally be around 60 seconds.

Use crypto time (`365 * 24 * 3600`) by default because BTC trades continuously. Keep `seconds_per_year` configurable.

### 6.2 Black-Scholes Binary Probability

For UP:

```python
T = max(time_remaining_sec, 1.0) / seconds_per_year
d2 = (ln(S / K) - 0.5 * sigma ** 2 * T) / (sigma * sqrt(T))
base_up_probability = normal_cdf(d2)
```

Implementation notes:

- Implement `normal_cdf()` with `math.erf()` to avoid a new dependency.
- Clamp input probability before `logit()`: `p = min(max(p, 1e-6), 1 - 1e-6)`.
- If `S <= 0`, `K <= 0`, `sigma <= 0`, or `time_remaining_sec <= 0`, return abstention.

### 6.3 Logit Momentum/Reversion

Use logit space so adjustments are additive in odds space:

```python
final_logit = logit(base_up_probability)
final_logit += logit_momentum_weight * momentum_roc
final_logit += logit_reversion_weight * reversion_signal
final_up_probability = sigmoid(final_logit)
```

Definitions:

```python
momentum_roc = current_price / price_n_bars_ago - 1.0
ema_or_sma = moving average over reversion_lookback
reversion_signal = (ema_or_sma - current_price) / current_price
```

This sign convention means:

- price rising recently -> momentum supports UP
- price below mean -> reversion supports UP
- price above mean -> reversion supports DOWN

Near-expiry guard:

- If `time_remaining_sec <= near_expiry_guard_sec`, skip momentum/reversion and use Black-Scholes base probability only.

---

## 7. Abstention Rules

Run abstention inside `PrimaryProbabilityEngine.evaluate()`. Return `passes=False` and a stable `skip_reason`.

| Reason | Condition |
|--------|-----------|
| `disabled` | config disabled |
| `missing_strike` | no usable strike price |
| `invalid_price` | current/strike price <= 0 |
| `expired` | time remaining <= 0 |
| `insufficient_observations` | observations < `min_observations` |
| `dead_zone` | `abs(up_probability - 0.5) < dead_zone` |
| `sigma_anomaly` | current sigma > `sigma_multiplier * mean_sigma` |
| `direction_neutral` | neither UP nor DOWN crosses threshold |
| `edge_too_small` | `abs(trade_probability - entry_price) < min_edge_pp` |
| `margin_too_small` | model/market margin below `min_margin_pp` |
| `ev_too_small` | EV < `min_ev_threshold` |
| `confirmation_divergence` | primary conflicts with required ML/Brownian confirmation |

Recommended ordering:

1. data validity
2. observation count
3. sigma anomaly
4. probability/direction
5. market edge/margin
6. EV
7. optional confirmation

This order makes skip reasons more actionable.

---

## 8. Strike Price Resolution

### 8.1 Market model

Add to `Market` in `src/btc_auto/market_finder.py`:

```python
strike_price: float | None = None
strike_source: str | None = None
```

### 8.2 Provider

Create `src/btc_auto/strike_provider.py`:

```python
class BTCStrikeProvider:
    async def get_strike(self, *, closes_at: datetime, symbol: str) -> StrikeResult | None:
        ...
```

Data source priority:

1. Vatic API aligned to the market close/open epoch.
2. Parse numeric strike from `market.question` if present.
3. Return `None` and let primary engine abstain/fallback.

Vatic docs in the source project describe endpoint family:

```text
https://api.vatic.trading/api/v1/targets/timestamp
```

Implementation should inspect the actual response schema defensively:

- accept numeric fields such as `target`, `strike`, `price`, `value`
- accept nested `data`
- reject non-positive values
- cache by `(symbol, epoch)` to avoid repeat calls

### 8.3 Wiring

Option A - preferred for clarity:

- `BTCMarketFinder` accepts optional `strike_provider`.
- During `_parse_market()`, build the market without strike.
- In `find_active_markets()`, after parse, enrich markets with strikes asynchronously.

Option B - smaller first patch:

- Keep `BTCMarketFinder` sync-ish and add `CandidateSelector` strike resolution before primary evaluation.

Recommendation: Option A if the patch is still small. Option B if minimizing surface area for first rollout.

---

## 9. CandidateSelector Changes

Main changes are in `select_best_opportunity()`.

### 9.1 Current issue

Current selector does:

```python
signal = await signal_engine.get_signal()
if signal.direction == "NEUTRAL":
    continue
```

With primary probability enabled, this would wrongly block valid Black-Scholes opportunities when the technical indicator stack is neutral.

### 9.2 New flow

Pseudo-code:

```python
signal = await signal_engine.get_signal()
candles = signal_engine.latest_candles()

primary_result = None
if self._config.primary_probability.enabled:
    primary_result = self._primary_engine.evaluate(
        build_input_from_market_signal_and_candles(...)
    )
    _write_primary_breakdown(signal, primary_result)

    if not primary_result.passes:
        if not _can_fallback(primary_result):
            continue
    else:
        signal.direction = primary_result.direction
        signal.score = primary_result.score
        signal.breakdown["primary_probability"] = primary_result.trade_probability
        signal.breakdown["posterior_probability"] = primary_result.trade_probability
        signal.breakdown["probability_source"] = "primary_probability"

if signal.direction == "NEUTRAL":
    continue
```

### 9.3 Entry price

After primary direction is set:

```python
entry_price = market.yes_price if signal.direction == "UP" else market.no_price
trade_probability = (
    primary_result.trade_probability
    if primary_result and primary_result.passes
    else existing_probability_fallback(...)
)
```

### 9.4 EV gate

Change EV probability lookup:

```python
probability = _resolve_probability(signal.breakdown)

if self._config.ev_gate.enabled and probability is not None:
    ev_result = calculate_ev(entry_price, probability, self._config.ev_gate.min_ev_threshold, fee_rate=fee_rate)
```

`_resolve_probability()` should use the priority in section 3.2.

### 9.5 Bayesian gate

Use primary probability as prior:

```python
prior = _resolve_probability(signal.breakdown)
if self._config.bayesian_gate.enabled and prior is not None:
    bayes = update_bayesian(prior=prior, signal=signal, market=market, config=self._config.bayesian_gate)
    signal.breakdown["bayesian_prior"] = bayes.prior
    signal.breakdown["posterior_probability"] = bayes.posterior
```

### 9.6 Brownian/ML confirmation

When `require_confirmation=False`:

- keep ML/Brownian fields as telemetry
- do not block a passing primary probability result

When `require_confirmation=True`:

- block if ML/Brownian strongly disagrees:

```python
abs(primary_trade_probability - confirmation_probability) > confirmation_max_divergence_pp
```

Direction disagreement should also block.

---

## 10. Executor Changes

Update `_compute_order_amount()` in `src/btc_auto/executor.py`.

Current priority:

```python
posterior_probability -> ml_probability -> signal_score
```

New priority:

```python
posterior_probability
    -> primary_probability
    -> ml_probability
    -> bm_probability
    -> signal_score
```

Also persist more signal metadata in `_persist_trade()`:

```python
"probability_source": signal.breakdown.get("probability_source"),
"primary_probability": signal.breakdown.get("primary_probability"),
"posterior_probability": signal.breakdown.get("posterior_probability"),
"primary_base_probability": signal.breakdown.get("primary_base_probability"),
"primary_sigma_annual": signal.breakdown.get("primary_sigma_annual"),
"primary_skip_reason": signal.breakdown.get("primary_skip_reason"),
```

DynamoDB items are schemaless, so this is a backward-compatible item extension.

---

## 11. Logging and Breakdown Fields

Add these fields to `signal.breakdown` whenever primary engine runs:

```python
primary_enabled
primary_passes
primary_skip_reason
primary_probability
primary_up_probability
primary_trade_probability
primary_base_probability
primary_final_probability
primary_direction
primary_score
primary_sigma_annual
primary_mean_sigma_annual
primary_momentum_roc
primary_reversion_signal
primary_time_remaining_sec
primary_edge_pp
primary_margin_pp
primary_ev
primary_ev_roi
probability_source
```

Logging prefix:

```text
[BTCA][PRIMARY]
```

Example:

```text
[BTCA][PRIMARY] symbol=BTC/USDT strike=64200.50 spot=64280.10 t_rem=74s p_up=0.6812 dir=UP p_trade=0.6812 price=0.55 edge=0.1312 ev=0.1312 pass=true
```

For abstention:

```text
[BTCA][PRIMARY] symbol=BTC/USDT skip=dead_zone p_up=0.5271 t_rem=182s sigma=0.4231
```

---

## 12. File-by-File Implementation Plan

### Step 1 - Add pure probability module

File: `src/btc_auto/primary_probability.py`

Implement:

- dataclasses from section 5
- `_clamp_probability()`
- `_normal_cdf()`
- `_logit()`
- `_sigmoid()`
- `build_observations_from_candles(candles)`
- `compute_ewma_sigma(observations, config)`
- `compute_black_scholes_binary_probability(...)`
- `compute_momentum_roc(...)`
- `compute_reversion_signal(...)`
- `PrimaryProbabilityEngine.evaluate(...)`

Acceptance:

- No imports from DB, HTTP, CLOB, CCXT, executor, or market finder.
- Deterministic tests can call every function directly.

### Step 2 - Add config

File: `src/btc_auto/__init__.py`

Implement:

- `PrimaryProbabilityConfig`
- `BTCAutoConfig.primary_probability`
- parse in `from_mapping()`
- serialize in `as_dict()`

Acceptance:

- Missing config uses defaults.
- Invalid config values are clamped.
- Existing config tests still pass.

### Step 3 - Add strike resolution

File: `src/btc_auto/market_finder.py`

Implement:

- `Market.strike_price`
- `Market.strike_source`
- optional provider injection or parse-only first patch

New file: `src/btc_auto/strike_provider.py`

Implement:

- `StrikeResult`
- `BTCStrikeProvider`
- Vatic fetch with defensive parsing
- in-memory TTL/cache by `(symbol, epoch)`
- parse fallback helper

Acceptance:

- If Vatic fails, market discovery still returns markets with `strike_price=None`.
- Primary engine abstains/fallbacks on missing strike; bot does not crash.

### Step 4 - Wire primary engine into CandidateSelector

File: `src/btc_auto/candidate_selector.py`

Implement:

- instantiate or inject `PrimaryProbabilityEngine`
- build primary input from market + candles
- run primary engine before the legacy `signal.direction == "NEUTRAL"` skip
- write breakdown fields
- if primary passes, override `signal.direction` and `signal.score`
- change EV/Bayesian probability resolution to source priority
- keep Brownian as fallback/confirmation

Acceptance:

- A neutral technical signal can still become a trade if primary probability passes.
- A primary abstention with no fallback produces no trade and logs a reason.
- Existing arb/DCA priority remains unchanged.

### Step 5 - Update executor probability priority and persistence

File: `src/btc_auto/executor.py`

Implement:

- update Kelly probability lookup priority
- add primary probability fields to persisted trade item

Acceptance:

- Kelly uses `posterior_probability` when Bayesian runs.
- Kelly uses `primary_probability` when Bayesian disabled.
- If no probability exists, fixed fallback remains available.

### Step 6 - Optional calibration/risk follow-up

Files:

- `src/btc_auto/primary_metrics.py`
- `src/btc_auto/session_manager.py`
- `src/btc_auto/executor.py`

Implement later, after primary engine is stable:

- Brier score and log loss from settled trades
- Brier-tiered Kelly alpha
- drawdown-level sizing throttle
- cold streak abstention

Do not include in first live patch unless there is already enough settled trade history.

---

## 13. Tests

### 13.1 Pure math tests

File: `tests/btc_auto/test_primary_probability.py`

Cases:

- `normal_cdf(0) == 0.5`
- Black-Scholes returns `> 0.5` when `S > K`
- Black-Scholes returns `< 0.5` when `S < K`
- probability clamps away from exact 0/1 before logit
- EWMA sigma increases after larger returns
- near-expiry guard ignores momentum/reversion
- dead zone abstains
- insufficient observations abstains
- sigma anomaly abstains
- edge/margin/EV rules abstain

### 13.2 Config tests

File: `tests/btc_auto/test_config.py` or existing config test file

Cases:

- default `BTCAutoConfig().primary_probability.enabled is True`
- invalid `ewma_lambda` is clamped
- `as_dict()` includes `primary_probability`
- missing section is backward compatible

### 13.3 Market/strike tests

File: `tests/btc_auto/test_strike_provider.py`

Cases:

- parse numeric strike from known question shapes
- Vatic payload variants parse correctly
- invalid/missing response returns `None`
- provider caches by symbol/epoch

### 13.4 Candidate selector tests

File: `tests/btc_auto/test_candidate_selector_primary_probability.py`

Cases:

- technical signal NEUTRAL + primary PASS -> opportunity is selected
- primary PASS + EV fail -> no opportunity
- primary abstain + no fallback -> no opportunity
- primary missing strike + fallback Brownian enabled -> existing Brownian path can still select
- `posterior_probability` uses `primary_probability` as Bayesian prior
- arb/DCA still outrank primary momentum opportunities

### 13.5 Executor tests

File: `tests/btc_auto/test_executor.py`

Cases:

- Kelly priority picks `posterior_probability`
- then `primary_probability`
- then `ml_probability`
- then `bm_probability`
- persisted trade includes primary probability fields

---

## 14. Rollout Plan

### Phase 1 - Shadow mode

Config:

```yaml
btc_auto:
  primary_probability:
    enabled: true
    require_confirmation: false
```

But keep selector behavior initially configurable with a temporary flag if needed:

```yaml
primary_probability:
  decision_mode: shadow  # "shadow" | "primary"
```

In shadow mode:

- compute and log primary probability
- write breakdown fields
- do not override direction or probability source

Use this for 1-2 trading sessions to inspect:

- skip reason distribution
- p_up distribution
- difference from market price
- difference from ML/Brownian

### Phase 2 - Primary with fallback

Switch:

```yaml
decision_mode: primary
fallback_to_brownian: true
fallback_to_ml: true
require_confirmation: false
```

Primary engine decides direction when it passes. Missing strike/data can still fallback.

### Phase 3 - Confirmation and sizing throttle

Enable only if shadow data shows enough false positives:

```yaml
require_confirmation: true
confirmation_max_divergence_pp: 0.25
```

Then add Brier-tiered Kelly alpha once settled-trade telemetry is reliable.

---

## 15. Acceptance Criteria

Implementation is complete when:

- `PrimaryProbabilityEngine` has deterministic unit tests.
- `BTCAutoConfig` round-trips the new config section.
- `Market` can carry `strike_price` and missing strike is safe.
- Candidate selector can use primary probability as the main direction/probability source.
- EV, Bayesian, and Kelly use the source priority from section 3.2.
- Logs include `[BTCA][PRIMARY]` pass/skip reasons.
- Existing tests for EV, Brownian, candidate selector, executor, and config still pass.
- With `primary_probability.enabled=false`, behavior matches the current pipeline.

---

## 16. Risks and Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Strike API schema differs from docs | Primary engine abstains too often | Defensive parser, parse fallback, cache, clear logs |
| OHLCV close is stale for 5-minute markets | Bad probability near close | `max_stale_price_sec`, later Chainlink WS price feed |
| Volatility units mismatch | Probabilities too extreme or too flat | Pure tests with known values; log sigma and mean sigma |
| Primary overrides useful ML signals incorrectly | Regression in live quality | Shadow mode first; optional confirmation gate |
| `min_ev_threshold` semantics conflict with existing EV gate | Too many/few trades | Document per-share EV vs ROI; keep config explicit |
| Too many fields in trade item | Noisy storage | Store only key primary fields in executor; keep full details in logs |

---

## 17. Non-Goals for First Patch

- Do not rewrite executor/order signing.
- Do not replace ML model training.
- Do not remove Brownian gate.
- Do not implement daily report generator yet.
- Do not require Chainlink WebSocket in the first patch; use latest candle close first, then add high-frequency price feed after baseline tests pass.
- Do not make Brier-tiered Kelly live until enough settled predictions are recorded.

---

## 18. Decision Log

| Decision | Chosen option | Reason | Alternatives |
|----------|---------------|--------|--------------|
| Primary source | Black-Scholes + EWMA + logit adjustment | Explicitly models strike and time-to-expiry | ML-only, Brownian-only |
| First price source | Latest OHLCV close | Minimal integration with current `BTCSignalEngine` | Chainlink WS immediately |
| Strike source | Vatic then parse fallback | Matches source bot while keeping graceful failure | Parse-only, hardcoded strike |
| Integration point | `CandidateSelector` | Has market, close time, market prices, signal breakdown, and candles | `SignalEngine`, executor |
| ML/Brownian role | Confirmation/fallback | Preserves existing work and reduces rollout risk | Remove them, blend all probabilities |
| Persistence | Add key probability fields to trade item | Enables later calibration without schema migration | Separate metrics table immediately |
| Rollout | Shadow -> primary with fallback -> confirmation | Lets logs validate calibration before live reliance | Big-bang switch |

