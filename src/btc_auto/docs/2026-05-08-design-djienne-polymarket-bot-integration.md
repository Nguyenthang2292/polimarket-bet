# Design: Integrate `djienne/Polymarket-bot` Into `btc_auto`

**Date:** 2026-05-08  
**Status:** Proposed, ready for implementation planning  
**Scope:** Port useful strategy, realtime data, sizing, and resilience ideas from `djienne/Polymarket-bot` into the existing `src/btc_auto` module as native, feature-flagged components.

**References:**

- Source repo: <https://github.com/djienne/Polymarket-bot>
- Source commit inspected: `877f4d84a98b1259127a2bed1bb682d7f64a6aff`
- Temporary local inspection clone used during design: `tmp/external/Polymarket-bot`
- Key source files:
  - `core/gabagool.py`
  - `core/smart_ape.py`
  - `core/analyzer.py`
  - `core/scanner.py`
  - `core/local_orderbook.py`
  - `core/alpha.py`
  - `core/kelly.py`
  - `core/auto_optimizer.py`
  - `core/resilience.py`
  - `api/public/websocket_feed.py`
  - `core/executor.py`

---

## 1. Summary

`djienne/Polymarket-bot` is not a small library. It is a full runner with its own config, scanner, private API wrapper, order queue, fill manager, UI, web API, persistence files, and strategy engines. Importing it wholesale would duplicate `btc_auto` responsibilities and create conflicting executors.

The useful parts should be ported selectively:

| Upstream feature | `btc_auto` integration target | Decision |
| --- | --- | --- |
| Gabagool pair-cost arbitrage and accumulation | Existing `ArbOpportunity`/`DCAOpportunity`, plus optional pair accumulator | Port algorithm/state ideas, not engine runtime |
| Smart Ape BTC 15m strategy | New native `SmartApeStrategy` before primary/momentum ranking | Port as strategy plugin |
| WebSocket scanner and local orderbook | Optional realtime book/tick cache feeding `MarketSignalLayer` and entry prices | Port adapter, keep REST fallback |
| Binance lead-lag oracle | `MarketSignalLayer`/Smart Ape feature source | Port as optional signal source |
| KellySizer with trade history | Extend existing `calculate_kelly_size()` with historical stats | Port history model, keep current sizing API |
| AutoOptimizer | Native adaptive config recommender | Shadow/semi-auto first, full-auto gated |
| Resilience, validator, circuit breaker | Shared `btc_auto` safety utilities around external calls/orders | Port small utilities |
| Upstream executor/private client/UI/web server | Current `BTCExecutor`, GUI panel, settings | Do not port |

---

## 2. Current `btc_auto` Baseline

Runtime flow today:

```text
BTCAutoRuntimeMixin._tick()
  -> BTCMarketFinder.find_symbol_candidates()
  -> CandidateSelector.select_best_opportunity(markets)
       -> _check_arb()
       -> _check_dca()
       -> BTCSignalEngine.get_signal()
       -> MarketSignalLayer.evaluate()
       -> PrimaryProbabilityEngine.evaluate()
       -> EV / Bayesian / Brownian / longshot gates
       -> rank opportunity
  -> ratio gate
  -> VisionOrderFilter.evaluate()
  -> BTCExecutor.place_order()
```

Existing overlap:

- `src/btc_auto/candidate_selector.py` already has pair-cost arb, DCA state lookup, fee-aware EV, Bayesian/Brownian gates, and a unified ranker.
- `src/btc_auto/executor.py` already owns signed CLOB order building, min-notional handling, market-like FOK retry, GTC/FOK routing, DCA/arb order paths, and trade persistence.
- `src/btc_auto/market_signal_layer.py` already has orderbook imbalance, tick velocity, probability spike, spot/Polymarket divergence, Deribit PCR, Fear & Greed, and signal fusion.
- `src/btc_auto/ev_engine.py` already has EV, CLOB fee model, Brownian probability, Nash routing, Bayesian update, and Kelly sizing.

Therefore the integration should add missing strategy/state/realtime capabilities around this pipeline, not replace it.

---

## 3. Non-Goals

- No full import of `djienne/Polymarket-bot`.
- No second event loop runner inside `btc_auto`.
- No replacement of `BTCExecutor`.
- No migration to upstream `py-clob-client`; this repo already uses `py-clob-client-v2` and `SignedOrderBuilder`.
- No upstream Textual UI, FastAPI server, wallet encryption module, or JSON file persistence as live-trading source of truth.
- No mandatory WebSocket dependency for baseline operation. Realtime feed must fail back to current REST polling.

---

## 4. Target Architecture

Add a native strategy/realtime layer around the existing selector:

```text
BTCAutoRuntimeMixin
  -> BTCMarketFinder
  -> RealtimeMarketFeed(optional)
       -> LocalOrderbookCache
       -> ProbabilityTickBuffer
       -> BinanceLeadLagSource(optional)
  -> CandidateSelector
       -> PairCostArbStrategy(existing)
       -> PairAccumulatorStrategy(new optional)
       -> DCAStrategy(existing)
       -> SmartApeStrategy(new optional)
       -> BTCSignalEngine + MarketSignalLayer + PrimaryProbabilityEngine
       -> Risk gates
       -> Sizing policy
  -> BTCExecutor
```

Priority order should remain deterministic:

```text
1. Immediate pair-cost arbitrage
2. Pair accumulator rebalance/lock opportunities
3. DCA opportunities
4. Smart Ape opportunities
5. Primary probability / momentum opportunities
```

This keeps "risk-free or quasi-locked" opportunities above directional trades while preserving the current fallback path.

---

## 5. Proposed Files

| File | Responsibility |
| --- | --- |
| `src/btc_auto/strategies/__init__.py` | Strategy package exports |
| `src/btc_auto/strategies/models.py` | `StrategyDecision`, `StrategyState`, shared literals |
| `src/btc_auto/strategies/pair_accumulator.py` | Native Gabagool-style state machine and rebalance decisions |
| `src/btc_auto/strategies/smart_ape.py` | BTC 15m Smart Ape target-market detection and decision logic |
| `src/btc_auto/realtime_feed.py` | Polymarket WebSocket adapter with REST fallback status |
| `src/btc_auto/orderbook_cache.py` | Local orderbook mirror and best bid/ask/depth helpers |
| `src/btc_auto/lead_lag.py` | Optional Binance trade stream / lead-lag signal source |
| `src/btc_auto/adaptive_optimizer.py` | AutoOptimizer-style parameter recommendations |
| `src/btc_auto/sizing_history.py` | Trade-history-backed Kelly statistics |
| `src/btc_auto/resilience.py` | Circuit breaker, retry, and order validator utilities |

Tests:

| Test file | Coverage |
| --- | --- |
| `tests/btc_auto/strategies/test_pair_accumulator.py` | Pair-cost, balance, lock, rebalance, stale state |
| `tests/btc_auto/strategies/test_smart_ape.py` | Market matching, window, payout ratio, asymmetry caps |
| `tests/btc_auto/test_orderbook_cache.py` | Snapshot/delta, best bid/ask, stale detection |
| `tests/btc_auto/test_realtime_feed.py` | Fake websocket messages, reconnect, REST fallback |
| `tests/btc_auto/test_adaptive_optimizer.py` | Shadow recommendations and bounded parameter changes |
| `tests/btc_auto/test_sizing_history.py` | Historical Kelly stats and conservative fallback |
| `tests/btc_auto/test_candidate_selector_strategies.py` | Strategy priority and executor-neutral opportunity selection |

---

## 6. Data Contracts

### 6.1 Strategy Decision

```python
@dataclass(slots=True)
class StrategyDecision:
    strategy: Literal[
        "arb",
        "pair_accumulator",
        "dca",
        "smart_ape",
        "primary_probability",
        "momentum",
    ]
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    outcome: Literal["YES", "NO"] | None
    token_id: str | None
    price: float
    amount_usdc: float
    score: int
    confidence: float
    priority: int
    reason: str
    metadata: dict[str, Any]
```

`CandidateSelector` can map a `StrategyDecision` into existing `TradeOpportunity`, `ArbOpportunity`, or a new `StrategyOpportunity`.

### 6.2 Pair Accumulator State

```python
@dataclass(slots=True)
class PairAccumulatorState:
    market_id: str
    yes_token: str
    no_token: str
    qty_yes: float
    cost_yes: float
    qty_no: float
    cost_no: float
    pending_qty_yes: float = 0.0
    pending_qty_no: float = 0.0
    is_locked: bool = False
```

Live persistence should use the same storage style as existing `btc_auto_dca_state` rather than upstream JSON files.

`PairAccumulatorState` must also expose computed properties (mirroring upstream `GabagoolPosition`):

```python
# Upstream: GabagoolPosition computed properties — port these as @property on PairAccumulatorState

@property
def avg_price_yes(self) -> float:
    return self.cost_yes / self.qty_yes if self.qty_yes > 0 else 0.0

@property
def avg_price_no(self) -> float:
    return self.cost_no / self.qty_no if self.qty_no > 0 else 0.0

@property
def pair_cost(self) -> float:
    # Core arb metric: sum of average fill prices on both sides
    if self.qty_yes > 0 and self.qty_no > 0:
        return self.avg_price_yes + self.avg_price_no
    return 2.0  # worst case — no edge

@property
def hedged_qty(self) -> float:
    return min(self.qty_yes, self.qty_no)

@property
def locked_profit(self) -> float:
    # Only valid once is_locked = True
    if not self.is_locked:
        return 0.0
    return self.hedged_qty - (self.cost_yes + self.cost_no)

def check_and_lock(self, max_pair_cost: float) -> None:
    total_cost = self.cost_yes + self.cost_no
    if self.pair_cost < max_pair_cost and self.hedged_qty > total_cost:
        self.is_locked = True
```

Add `created_at: datetime` and `updated_at: datetime` fields to `PairAccumulatorState` for kill-switch timing (upstream uses `datetime.now()` on creation). Persist them alongside the other fields.

### 6.3 Realtime Snapshot

```python
@dataclass(slots=True)
class RealtimeMarketSnapshot:
    market_id: str
    yes_token: str
    no_token: str
    best_bid_yes: float | None
    best_ask_yes: float | None
    best_bid_no: float | None
    best_ask_no: float | None
    updated_at: datetime
    source: Literal["websocket", "rest", "market_snapshot"]
```

`CandidateSelector._resolve_entry_price_for_signal()` should prefer this cache when fresh, then fall back to existing CLOB `/price`, then market snapshot.

### 6.4 StrategyOpportunity

The existing `Opportunity` union (`ArbOpportunity | DCAOpportunity | TradeOpportunity`) does not carry strategy metadata. Add a fourth member for Phase 3:

```python
@dataclass(slots=True)
class StrategyOpportunity:
    """Wraps a StrategyDecision into the Opportunity union."""
    market: Market
    decision: StrategyDecision
    fee_rate: float
    candles: list[list[float]] = field(default_factory=list)

# Update union in candidate_selector.py:
Opportunity = ArbOpportunity | DCAOpportunity | TradeOpportunity | StrategyOpportunity
```

`BTCExecutor` handles `StrategyOpportunity` the same as `TradeOpportunity` (FOK/GTC path); it additionally persists `decision.strategy` and `decision.metadata` in the trade record.

---

## 7. Config Additions

Add these sections to `BTCAutoConfig` with all features defaulting to safe/off or shadow:

```python
@dataclass(slots=True)
class RealtimeFeedConfig:
    enabled: bool = False
    ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    max_reconnect_attempts: int = 3
    stale_after_sec: float = 5.0
    subscribe_batch_delay_ms: int = 20

@dataclass(slots=True)
class PairAccumulatorConfig:
    enabled: bool = False
    max_pair_cost: float = 0.975
    min_improvement: float = 0.001
    balance_ratio_threshold: float = 1.30
    max_position_usdc: float = 500.0
    kill_switch_minutes: int = 15
    trend_filter_enabled: bool = True

@dataclass(slots=True)
class SmartApeConfig:
    enabled: bool = False
    mode: Literal["shadow", "confirm", "active"] = "shadow"
    window_minutes: int = 2
    min_payout_ratio: float = 1.50
    max_position_usdc: float = 200.0
    asymmetry_cap: float = 1.50
    require_primary_confirmation: bool = True

@dataclass(slots=True)
class AdaptiveOptimizerConfig:
    enabled: bool = False
    mode: Literal["shadow", "semi_auto", "full_auto"] = "shadow"
    interval_seconds: float = 30.0
    max_param_change_pct: float = 10.0

@dataclass(slots=True)
class HistoricalKellyConfig:
    enabled: bool = False
    min_sample_size: int = 10
    lookback_trades: int = 50
    max_size_multiplier: float = 2.0
    min_edge: float = 0.02
```

---

## 8. Strategy Details

### 8.1 Gabagool Integration

Current `btc_auto` already has immediate pair-cost arb:

```text
yes_price + no_price < arb.max_combined_price
```

Upstream Gabagool adds value in a different area: accumulated hedging over time. Port that as `PairAccumulatorStrategy`, not as another arb path.

Rules:

- Track per-market YES/NO average cost and quantities.
- If both legs are present and average pair cost is below threshold, mark locked.
- If one side is overweight, favor the opposite side when it improves pair cost.
- Use pending quantities but only mark locked after confirmed fills.
- Use current `BTCExecutor.place_order()` or a small strategy-aware wrapper; do not use upstream queue/executor.
- Add kill switch logging first. Actual forced liquidation should be a separate implementation step because current executor is BUY-oriented.

**Upstream reference — `PairAccumulatorStrategy.evaluate()` core logic:**

```python
# From upstream gabagool.py — adapt to btc_auto (no upstream executor/queue)

def evaluate(
    self,
    market: Market,
    state: PairAccumulatorState | None,
    yes_ask: float,
    no_ask: float,
) -> StrategyDecision | None:

    # --- Kill switch ---
    if state is not None and not state.is_locked:
        age_min = (datetime.now(timezone.utc) - state.created_at).total_seconds() / 60
        if age_min > self._config.kill_switch_minutes:
            _LOGGER.warning(
                "[PAIR_ACC] kill_switch market=%s age=%.1fmin — log only, no forced sell",
                market.market_id, age_min,
            )
            return None  # Phase 1-5: log only; full liquidation added later

    # --- Pair cost improvement candidates ---
    improvement_yes = state.pair_cost - (state.avg_price_yes + yes_ask) if state else 0.0
    improvement_no  = state.pair_cost - (state.avg_price_no  + no_ask)  if state else 0.0

    new_pair_cost_yes = (state.avg_price_yes * state.qty_yes + yes_ask) / (state.qty_yes + 1) + state.avg_price_no if state else yes_ask + no_ask
    new_pair_cost_no  = state.avg_price_yes + (state.avg_price_no * state.qty_no + no_ask) / (state.qty_no + 1) if state else yes_ask + no_ask

    buy_yes_candidate = new_pair_cost_yes < state.pair_cost - self._config.min_improvement if state else (yes_ask + no_ask) < self._config.max_pair_cost
    buy_no_candidate  = new_pair_cost_no  < state.pair_cost - self._config.min_improvement if state else (yes_ask + no_ask) < self._config.max_pair_cost

    # --- Balance ratio enforcement (upstream: balance_ratio_threshold=1.30) ---
    ratio = ((state.qty_yes if state else 0.0) + 1) / ((state.qty_no if state else 0.0) + 1)

    if buy_yes_candidate and buy_no_candidate:
        side: Literal["YES", "NO"] = (
            "NO"  if ratio > self._config.balance_ratio_threshold else
            "YES" if 1 / ratio > self._config.balance_ratio_threshold else
            ("YES" if improvement_yes > improvement_no else "NO")
        )
    elif buy_yes_candidate and ratio < self._config.balance_ratio_threshold:
        side = "YES"
    elif buy_no_candidate and 1 / ratio < self._config.balance_ratio_threshold:
        side = "NO"
    else:
        return None

    price = yes_ask if side == "YES" else no_ask
    return StrategyDecision(
        strategy="pair_accumulator",
        direction="NEUTRAL",
        outcome=side,
        token_id=market.yes_token if side == "YES" else market.no_token,
        price=price,
        amount_usdc=self._config.max_position_usdc,  # sized down by executor/Kelly
        score=80,
        confidence=max(0.0, 1.0 - (state.pair_cost if state else yes_ask + no_ask)),
        priority=2,
        reason=f"pair_acc side={side} pair_cost={state.pair_cost if state else yes_ask+no_ask:.4f}",
        metadata={
            "pair_cost": state.pair_cost if state else yes_ask + no_ask,
            "balance_ratio": ratio,
            "improvement_yes": improvement_yes,
            "improvement_no": improvement_no,
        },
    )
```

Drop upstream RSI/OBI filters for Phase 1 — existing `MarketSignalLayer` already covers orderbook imbalance. Trend filter can be re-added in Phase 3 via `signal.breakdown["obi"]`.

### 8.2 Smart Ape Integration

Port `SmartApeEngine` as a pure strategy evaluator.

Input:

- `Market` from `BTCMarketFinder`.
- Realtime or REST best ask prices.
- `closes_at` and parsed 15-minute market window.
- Optional Binance lead-lag signal.
- Optional primary probability result.

Decision:

- Only eligible for BTC 15-minute Up/Down markets.
- Trade only inside the first `window_minutes` of the round.
- Require `1 / (yes_ask + no_ask) >= min_payout_ratio`.
- Prefer cheaper side while respecting asymmetry cap.
- In `shadow`, write breakdown only.
- In `confirm`, can block/boost current signal but cannot create a trade.
- In `active`, can create `StrategyOpportunity` after EV/Brownian/primary confirmation.

**Upstream reference — market identification and core decision:**

```python
# From upstream smart_ape.py — port is_target_market() verbatim

_BTC_15M_PATTERNS = [
    re.compile(r"bitcoin.{0,30}(up|down).{0,30}15.?min", re.IGNORECASE),
    re.compile(r"btc.{0,30}(up|down).{0,30}15.?min",     re.IGNORECASE),
    re.compile(r"15.?min.{0,30}bitcoin.{0,30}(up|down)",  re.IGNORECASE),
]

def is_target_market(question: str) -> bool:
    q = question.lower()
    if "bitcoin" in q or "btc" in q:
        if "up" in q and "down" in q:
            if "15" in q or "fifteen" in q:
                return True
    for pat in _BTC_15M_PATTERNS:
        if pat.search(question):
            return True
    return False


# Core payout + asymmetry logic (upstream smart_ape.py — adapt to btc_auto types)

def evaluate(
    self,
    market: Market,
    yes_ask: float,
    no_ask: float,
    round_start: datetime | None,
    existing: SmartApePosition | None,  # in-memory or from repository
) -> StrategyDecision | None:

    if not is_target_market(market.question):
        return None

    # --- Window guard: only trade in first window_minutes of round ---
    now = datetime.now(timezone.utc)
    if round_start is not None:
        elapsed_min = (now - round_start).total_seconds() / 60
        if elapsed_min > self._config.window_minutes:
            return None  # outside window

    # --- Payout ratio filter (upstream formula verbatim) ---
    total_price = yes_ask + no_ask
    payout_ratio = 1.0 / total_price if total_price > 0 else 0.0
    if payout_ratio < self._config.min_payout_ratio:
        return None

    # --- Asymmetry cap (upstream: max 1.5× imbalance) ---
    qty_yes = existing.qty_yes if existing else 0.0
    qty_no  = existing.qty_no  if existing else 0.0

    if yes_ask < no_ask:
        # YES is cheaper → prefer YES unless already 1.5× heavier
        if qty_yes >= qty_no * self._config.asymmetry_cap:
            return None
        side: Literal["YES", "NO"] = "YES"
        price = yes_ask
    else:
        if qty_no >= qty_yes * self._config.asymmetry_cap:
            return None
        side = "NO"
        price = no_ask

    return StrategyDecision(
        strategy="smart_ape",
        direction="UP" if side == "YES" else "DOWN",
        outcome=side,
        token_id=market.yes_token if side == "YES" else market.no_token,
        price=price,
        amount_usdc=self._config.max_position_usdc,
        score=70,
        confidence=payout_ratio - 1.0,
        priority=4,
        reason=f"smart_ape payout={payout_ratio:.3f} side={side}",
        metadata={
            "payout_ratio": payout_ratio,
            "yes_ask": yes_ask,
            "no_ask": no_ask,
            "asymmetry_cap": self._config.asymmetry_cap,
            "window_minutes": self._config.window_minutes,
        },
    )
```

Note: `round_start` is inferred from `market.closes_at - timedelta(minutes=15)` when not directly available in `Market`. Add optional `round_start: datetime | None` to the `Market` dataclass in Phase 2.

### 8.3 Realtime Feed

Upstream scanner is event-driven and owns all market discovery. In this repo, market discovery should stay with `BTCMarketFinder`. Port only the realtime market data adapter:

- Subscribe to token IDs returned by the current scan.
- Maintain local orderbooks by token.
- Expose fresh best bid/ask and top-depth metrics.
- Feed `MarketSignalLayer`, `_resolve_entry_price_for_signal()`, arb/DCA pair-cost checks, and Smart Ape.
- If WebSocket is down or stale, emit a status and use REST fallback.

**Upstream reference — message types and connection lifecycle:**

```python
# Upstream websocket_feed.py message dataclasses — use verbatim in realtime_feed.py

@dataclass(slots=True)
class PriceUpdate:
    token_id: str
    price: float
    timestamp: datetime

@dataclass(slots=True)
class BookUpdate:
    token_id: str
    bids: list[tuple[float, float]]
    asks: list[tuple[float, float]]
    timestamp: datetime
```

Connection and subscribe flow (adapted — remove `ssl.CERT_NONE` bypass for production; use proper cert):

```python
# From upstream websocket_feed.py — connect() and subscribe() adapted

WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

async def _connect(self) -> bool:
    try:
        self._ws = await websockets.connect(
            WS_URL,
            ping_interval=30,
            ping_timeout=10,
            close_timeout=5,
            open_timeout=10,
        )
        self._reconnect_attempts = 0
        return True
    except Exception as exc:
        _LOGGER.warning("[RTF] connect failed: %s", exc)
        return False

async def subscribe(self, token_ids: list[str]) -> None:
    if not self._ws:
        return
    for token_id in token_ids:
        if token_id not in self._subscriptions:
            await self._ws.send(json.dumps({"type": "subscribe", "channel": "price", "token_id": token_id}))
            self._subscriptions.add(token_id)
            await asyncio.sleep(0.02)  # upstream rate-limit guard
```

Reconnect and permanent fallback (upstream pattern — adapt max_reconnect from `RealtimeFeedConfig`):

```python
# From upstream websocket_feed.py — _reconnect() logic

async def _reconnect(self) -> bool:
    self._reconnect_attempts += 1
    if self._reconnect_attempts > self._config.max_reconnect_attempts:
        self._connection_failed_permanently = True
        _LOGGER.warning("[RTF] max reconnects — REST-only fallback active")
        return False
    wait = min(10.0, 2.0 ** self._reconnect_attempts)
    await asyncio.sleep(wait)
    ok = await self._connect()
    if ok:
        for token_id in list(self._subscriptions):
            await self._ws.send(json.dumps({"type": "subscribe", "channel": "price", "token_id": token_id}))
    return ok
```

Staleness detection: expose `is_fresh(token_id)` returning `False` when `updated_at < now - stale_after_sec`. `RealtimeMarketFeed.get_snapshot(token_id)` returns `None` (not a stale snapshot) when not fresh — callers fall back to REST.

### 8.4 Historical Kelly

Current `calculate_kelly_size()` uses a direct probability edge. Upstream `KellySizer` adds trade-history adjustment. Combine them conservatively:

```text
direct_amount = calculate_kelly_size(primary_or_posterior_probability)
history_multiplier = sizing_history.recommended_multiplier(strategy)
final_amount = min(direct_amount * history_multiplier, max_single_bet_usdc)
```

Fallback:

- If fewer than `min_sample_size` historical trades, multiplier is `1.0`.
- If historical edge is below `min_edge`, multiplier is `1.0` or lower, never higher.
- Historical Kelly never creates a trade by itself; it only sizes an already-approved trade.

**Upstream reference — `KellySizer.calculate_kelly()` algorithm (port verbatim into `HistoricalKellySizer`):**

```python
# From upstream kelly.py — core algorithm; replace JSON persistence with DynamoDB-style repo

def calculate_kelly(self, trades: list[TradeRecord]) -> KellyStats:
    recent = trades[-self._config.lookback_trades:]
    stats = KellyStats()

    if len(recent) < self._config.min_sample_size:
        stats.sample_size = len(recent)
        stats.recommended_multiplier = 1.0
        return stats

    wins   = [t for t in recent if t.pnl_usdc > 0]
    losses = [t for t in recent if t.pnl_usdc <= 0]
    stats.sample_size = len(recent)
    stats.win_rate = len(wins) / len(recent)

    if wins:
        stats.avg_win  = sum(t.pnl_usdc / t.size_usdc for t in wins)  / len(wins)
    if losses:
        stats.avg_loss = abs(sum(t.pnl_usdc / t.size_usdc for t in losses)) / len(losses)

    loss_rate = 1.0 - stats.win_rate
    stats.edge = (stats.win_rate * stats.avg_win) - (loss_rate * stats.avg_loss)

    if stats.avg_loss > 0:
        odds = stats.avg_win / stats.avg_loss
        stats.kelly_fraction = ((stats.win_rate * odds) - loss_rate) / odds if odds > 0 else 0.0
    else:
        stats.kelly_fraction = 0.0

    adjusted = stats.kelly_fraction * 0.25  # quarter-Kelly (conservative, matches upstream fraction=0.25)

    if stats.edge < self._config.min_edge:
        stats.recommended_multiplier = 1.0
    elif adjusted <= 0:
        stats.recommended_multiplier = 0.5
    else:
        stats.recommended_multiplier = min(1.0 + adjusted, self._config.max_size_multiplier)

    return stats
```

Upstream also offers strategy-specific bonuses:

```python
# upstream kelly.py get_gabagool_size() pair_cost bonus — port as optional enhancement in Phase 6
if pair_cost < 0.97:
    edge_bonus = (0.97 - pair_cost) * 5      # +5% per 0.01 below 0.97
    size *= (1 + min(edge_bonus, 0.30))       # cap at +30%

# upstream kelly.py get_smart_ape_size() payout bonus
if payout_ratio > 1.8:
    edge_bonus = (payout_ratio - 1.8) * 0.5
    size *= (1 + min(edge_bonus, 0.30))
```

These bonuses are Phase 6 material — do not enable until shadow logs show stable behavior.

**Persistence**: replace upstream JSON file with a DynamoDB-backed `TradeHistoryRepository` compatible with existing `btc_auto_dca_state` pattern. Schema:

```python
@dataclass(slots=True)
class TradeRecord:
    strategy: Literal["arb", "pair_accumulator", "dca", "smart_ape", "primary_probability", "momentum"]
    timestamp: datetime
    size_usdc: float
    pnl_usdc: float
    pair_cost: float | None = None      # gabagool / arb
    payout_ratio: float | None = None   # smart_ape
```

### 8.5 Adaptive Optimizer

Port upstream `AutoOptimizer` as a recommender, not a silent mutator at first.

Inputs:

- Current scanner stats.
- Realtime feed health.
- Volatility from existing candles.
- Pair accumulator state.
- Recent trade outcomes.

Outputs:

- Suggested changes for `arb.max_combined_price`, `pair_accumulator.min_improvement`, `smart_ape.window_minutes`, `smart_ape.min_payout_ratio`, and selected signal thresholds.
- In `shadow`, only logs suggestions.
- In `semi_auto`, exposes suggestions in GUI/config events.
- In `full_auto`, applies bounded changes only if session is running and no trade is currently being placed.

**Upstream reference — optimizer mode enum and parameter adjustment pattern:**

```python
# From upstream auto_optimizer.py — adapt enum name; upstream uses OptimizerMode

class AdaptiveOptimizerMode(str, Enum):
    SHADOW    = "shadow"
    SEMI_AUTO = "semi_auto"
    FULL_AUTO = "full_auto"


@dataclass(slots=True)
class OptimizerSuggestion:
    param: str           # e.g. "arb.max_combined_price"
    current: float
    suggested: float
    reason: str
    confidence: float    # 0–1; only apply in full_auto if >= threshold
```

Adjustment logic (upstream adjusts Gabagool `max_pair_cost` based on spread/volatility; Smart Ape `window_minutes` based on BTC momentum):

```python
# Upstream auto_optimizer.py pattern — adapt input sources to btc_auto equivalents

def _suggest_pair_cost(self, realized_vol: float, avg_spread: float) -> OptimizerSuggestion | None:
    # Tighten threshold in high-vol / wide-spread conditions
    current = self._config.pair_accumulator.max_pair_cost
    if realized_vol > 0.5 and avg_spread > 0.02:
        suggested = max(0.96, current - 0.005)
    elif realized_vol < 0.2 and avg_spread < 0.005:
        suggested = min(0.985, current + 0.003)
    else:
        return None
    change_pct = abs(suggested - current) / current * 100
    if change_pct > self._config.max_param_change_pct:
        return None
    return OptimizerSuggestion("pair_accumulator.max_pair_cost", current, suggested,
                               f"vol={realized_vol:.3f} spread={avg_spread:.4f}", 0.7)

def _suggest_smart_ape_window(self, btc_momentum_roc: float) -> OptimizerSuggestion | None:
    # Widen window when BTC is trending; tighten in choppy conditions
    current = self._config.smart_ape.window_minutes
    if abs(btc_momentum_roc) > 0.005:
        suggested = min(5, current + 1)
    elif abs(btc_momentum_roc) < 0.001:
        suggested = max(1, current - 1)
    else:
        return None
    if suggested == current:
        return None
    return OptimizerSuggestion("smart_ape.window_minutes", float(current), float(suggested),
                               f"btc_roc={btc_momentum_roc:.4f}", 0.6)
```

`apply(suggestions)` in `full_auto` mode must:
1. Assert no order is currently in-flight (check `BTCExecutor._pending` or session lock).
2. Apply each suggestion only if `confidence >= 0.65`.
3. Log every applied change at `WARNING` level for audit.
4. Never change more than one parameter family per cycle.

---

## 9. Integration Points

### 9.1 `BTCAutoPanel`

Add construction hooks:

```python
self._realtime_feed = RealtimeMarketFeed(self._config.realtime_feed)
self._candidate_selector = CandidateSelector(
    ...,
    realtime_feed=self._realtime_feed,
    smart_ape_strategy=SmartApeStrategy(self._config.smart_ape),
    pair_accumulator=PairAccumulatorStrategy(...),
)
```

Start/stop the realtime feed with the same worker lifecycle as the current auto session. It should not start globally when `btc_auto` is disabled.

### 9.2 `BTCMarketFinder`

No ownership change. Add only a richer output path if needed:

- Keep parsing active markets via Gamma.
- Preserve `Market` dataclass.
- Add optional `round_start`/`window_minutes` parsing later if Smart Ape needs it. Until then, Smart Ape can infer from question and `closes_at`.

### 9.3 `CandidateSelector`

Add optional constructor dependencies:

```python
realtime_feed: RealtimeMarketFeed | None = None
pair_accumulator: PairAccumulatorStrategy | None = None
smart_ape_strategy: SmartApeStrategy | None = None
sizing_history: HistoricalKellySizer | None = None
```

Evaluation order:

1. Fetch fee.
2. Enrich market with realtime best ask if fresh.
3. Check existing immediate arb.
4. Check pair accumulator.
5. Check existing DCA.
6. Check Smart Ape.
7. Run existing momentum/primary probability path.

### 9.4 `BTCExecutor`

Keep executor authoritative.

Allowed changes:

- Add optional `strategy` and `metadata` fields to persisted trade payload.
- Reuse current FOK/GTC path for all strategy decisions.
- Add order validation/circuit breaker wrapper before `_submit_order()`.

Disallowed changes:

- No upstream `OrderExecutor`.
- No upstream private API client.
- No duplicate order queue until current executor has a real concurrency bottleneck.

**Upstream reference — resilience utilities to wrap `_submit_order()`:**

```python
# From upstream resilience.py — port retry_async, CircuitBreaker, OrderValidator into
# src/btc_auto/resilience.py  (standalone, no dependency on upstream modules)

# --- Retry decorator (adapted: remove structlog dependency → use standard logging) ---
def retry_async(max_attempts: int = 3, base_delay: float = 0.1, max_delay: float = 5.0):
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            last_exc: BaseException | None = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    last_exc = exc
                    if attempt < max_attempts:
                        delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                        _LOGGER.warning("[resilience] retry %d/%d %s after %.2fs: %s",
                                        attempt, max_attempts, func.__name__, delay, exc)
                        await asyncio.sleep(delay)
            raise last_exc  # type: ignore[misc]
        return wrapper
    return decorator


# --- Circuit breaker (three-state: CLOSED → OPEN → HALF_OPEN) ---
class CircuitState(Enum):
    CLOSED    = "closed"
    OPEN      = "open"
    HALF_OPEN = "half_open"

class CircuitBreaker:
    def __init__(self, name: str, failure_threshold: int = 5,
                 success_threshold: int = 2, timeout_sec: float = 30.0) -> None:
        self.name = name
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._successes = 0
        self._last_failure: datetime | None = None
        self._lock = asyncio.Lock()
        # thresholds
        self._failure_threshold = failure_threshold
        self._success_threshold = success_threshold
        self._timeout_sec = timeout_sec

    async def __call__(self, func, *args, **kwargs):
        if not await self._allow():
            raise RuntimeError(f"[CircuitBreaker] {self.name} OPEN — call rejected")
        try:
            result = await func(*args, **kwargs)
            await self._on_success()
            return result
        except Exception:
            await self._on_failure()
            raise

    # _allow / _on_success / _on_failure follow the state machine in upstream resilience.py
    # (CLOSED→OPEN on failure_threshold failures; OPEN→HALF_OPEN after timeout_sec;
    #  HALF_OPEN→CLOSED on success_threshold successes; HALF_OPEN→OPEN on failure)


# --- Order validator (pre-execution checks before _submit_order) ---
@dataclass(slots=True)
class OrderValidationError(Exception):
    errors: list[str]

class OrderValidator:
    def __init__(self, max_order_usdc: float = 500.0, min_order_usdc: float = 1.0,
                 max_slippage_pct: float = 2.0, max_position_usdc: float = 1000.0) -> None:
        self.max_order_usdc = max_order_usdc
        self.min_order_usdc = min_order_usdc
        self.max_slippage_pct = max_slippage_pct
        self.max_position_usdc = max_position_usdc

    def validate(self, *, price: float, qty: float,
                 expected_price: float | None = None,
                 balance: float | None = None,
                 current_position_usdc: float = 0.0) -> None:
        errors: list[str] = []
        value = price * qty
        if not (0.0 < price < 1.0):
            errors.append(f"price out of range: {price}")
        if value < self.min_order_usdc:
            errors.append(f"order too small: ${value:.2f}")
        if value > self.max_order_usdc:
            errors.append(f"order too large: ${value:.2f}")
        if balance is not None and value > balance:
            errors.append(f"insufficient balance: ${value:.2f} > ${balance:.2f}")
        if current_position_usdc + value > self.max_position_usdc:
            errors.append(f"position limit: ${current_position_usdc + value:.2f} > ${self.max_position_usdc:.2f}")
        if expected_price is not None and expected_price > 0:
            slip = abs(price - expected_price) / expected_price * 100
            if slip > self.max_slippage_pct:
                errors.append(f"slippage {slip:.2f}% > {self.max_slippage_pct}%")
        if errors:
            raise OrderValidationError(errors)
```

Usage in `BTCExecutor._submit_order()`:

```python
# Wrap the existing _submit_order call site:
self._order_validator.validate(price=price, qty=qty, expected_price=expected_ask, balance=balance)
result = await self._order_circuit(self._raw_submit_order, payload, order_type)
```

`_order_validator` and `_order_circuit` are constructed in `BTCExecutor.__init__()` from config defaults; both are optional/disabled when `resilience.enabled = False`.

---

## 10. Trade-Offs

| Decision | Pros | Cons | Mitigation |
| --- | --- | --- | --- |
| Native port instead of full import | Fits current config/executor/tests; avoids duplicated runtime | More initial coding | Port one component at a time |
| WebSocket optional | Keeps current stable REST behavior | Lower latency only when enabled | Shadow mode and stale fallback |
| Smart Ape as strategy plugin | Clean priority/risk handling | Requires new opportunity type | Reuse existing `SignalResult` breakdown and executor path |
| DynamoDB-style state for live accumulator | Survives restart and matches current DCA pattern | More infrastructure than JSON | Keep in-memory fake repository for tests |
| Historical Kelly as multiplier | Avoids overbetting from noisy history | Less aggressive than upstream | Allow config to tune cap later |
| Optimizer shadow-first | Safer in live trading | Slower to realize gains | Add full-auto only after enough logged recommendations |

---

## 11. Implementation Plan

### Phase 1: Pure Strategy Models

- Add `src/btc_auto/strategies/models.py`.
- Add `SmartApeStrategy.evaluate()`.
- Add `PairAccumulatorStrategy.evaluate()`.
- Add pure unit tests.
- No runtime wiring yet.

### Phase 2: Realtime Data Shadow Mode

- Add `OrderbookCache` and `RealtimeMarketFeed`.
- Subscribe only to current candidate market token IDs.
- Feed status and fresh best ask into breakdown metadata.
- Tests use fake websocket/message source.

### Phase 3: CandidateSelector Wiring

- Inject optional strategies and realtime feed.
- Add `StrategyOpportunity` if existing opportunity union becomes too awkward.
- Preserve existing arb/DCA/momentum behavior when new configs are disabled.

### Phase 4: Smart Ape Confirm/Active

- `shadow`: log decision only.
- `confirm`: block or boost existing BTC 15m decisions.
- `active`: create opportunity after existing EV/Brownian/primary checks.

### Phase 5: Pair Accumulator State

- Add repository compatible with existing `btc_auto_dca_state` style.
- Persist pending and filled quantities.
- Update state from placed order metadata and settlement/fill hooks available in current runtime.

### Phase 6: Historical Kelly and Adaptive Optimizer

- Record trade outcomes by strategy.
- Add historical multiplier to existing sizing.
- Add optimizer recommendations in logs/UI first.
- Enable bounded `full_auto` only after tests and shadow logs are reviewed.

---

## 12. Test Plan

Required before enabling active mode:

- Pure strategy tests for all decision branches.
- Candidate selector tests proving disabled configs preserve current behavior.
- Realtime cache tests for stale snapshots and fallback.
- Executor tests proving strategy metadata persists without changing signed order payload semantics.
- Integration tests with fake CLOB/Gamma/Binance clients.
- No live API tests in unit suite; network tests must stay behind `integration` marker.

Suggested focused commands:

```bash
pytest tests/btc_auto/test_candidate_selector.py -q
pytest tests/btc_auto/test_executor.py -q
pytest tests/btc_auto/strategies -q
pytest tests/btc_auto/test_orderbook_cache.py -q
```

---

## 13. Rollout Defaults

Initial config should be conservative:

```yaml
btc_auto:
  realtime_feed:
    enabled: false
  pair_accumulator:
    enabled: false
  smart_ape:
    enabled: false
    mode: shadow
  adaptive_optimizer:
    enabled: false
    mode: shadow
  historical_kelly:
    enabled: false
```

Recommended rollout:

1. Enable `realtime_feed.enabled=true` with all strategy modes still disabled.
2. Enable `smart_ape.enabled=true`, `mode=shadow`.
3. Move Smart Ape to `confirm`.
4. Enable pair accumulator in dry-run/shadow.
5. Turn on historical Kelly only after at least 50 settled strategy-tagged trades.
6. Consider active/full-auto only after shadow logs show stable behavior.

---

## 14. Main Risks

- **Realtime book correctness:** A stale or malformed WebSocket update can produce bad entry prices. Mitigate with timestamp freshness and REST fallback.
- **Partial fills:** Pair accumulator must not mark profit as locked on pending orders. Lock only on confirmed fills/settlement state.
- **Strategy duplication:** Existing arb/DCA already covers part of Gabagool. Keep pair accumulator separate and disabled by default.
- **Overfitting Kelly/optimizer:** Historical signals may be noisy. Require sample size and cap multipliers.
- **Dependency drift:** Upstream uses `websockets`, `orjson`, `sortedcontainers`, and old `py-clob-client`. Add only `websockets` if realtime feed is implemented; keep `orjson`/`sortedcontainers` optional and do not add old CLOB client.

---

## 15. ADR

### Context

We want the useful trading ideas from `djienne/Polymarket-bot`, but this repo already has a working `btc_auto` domain with config, GUI runtime, market finding, signal gates, signed order execution, and persistence.

### Decision

Port algorithms and data-source adapters into native `btc_auto` modules. Do not import or run the external bot.

### Rationale

1. The upstream executor, config, UI, and scanner conflict with existing ownership in `btc_auto`.
2. Existing `btc_auto` has stronger probability/EV/risk gates than the upstream runner; replacing it would lose tested behavior.
3. Feature-flagged native components can be rolled out in shadow/confirm/active stages.

### Trade-Offs

- We give up the speed of copying a full repo.
- We gain testability, compatibility, and a safer live-trading path.
- Implementation takes more work, but each phase can ship independently.

### Revisit Trigger

Reconsider full event-driven runtime only if REST polling plus optional feed cannot meet latency requirements after measuring live cycle latency and missed opportunities.

---

## 16. Upstream Dependency Audit

| Upstream import | Used in | Decision |
| --- | --- | --- |
| `websockets` | `websocket_feed.py` | **Add** to `pyproject.toml` when `realtime_feed.py` is implemented (Phase 2). Already in Python ecosystem; no conflict. |
| `orjson` | `websocket_feed.py` (fast JSON) | **Optional.** Fall back to `json` if not installed. Do not add as hard dependency. |
| `sortedcontainers` | `local_orderbook.py` (sorted bid/ask) | **Optional.** `OrderbookCache` gracefully degrades to `dict` + `sorted()`. Do not add as hard dependency. |
| `py-clob-client` (old, unpinned) | `executor.py`, `resilience.py` | **Do not add.** This repo already uses `py-clob-client-v2` and `SignedOrderBuilder`. |
| `structlog` | `resilience.py` (logging) | **Do not add.** Replace with `logging.getLogger(__name__)` in ported code. |
| `CoinGecko REST` | `auto_optimizer.py` (volatility) | **Avoid** direct CoinGecko dependency. Feed `realized_vol` from existing `ev_engine.compute_realized_vol(candles)` instead. |
| `Binance REST/WS` | `alpha.py`, `auto_optimizer.py` | **Optional.** `lead_lag.py` is optional; existing `BTCSignalEngine` CCXT feed already covers BTC price. |

Minimum addition for Phase 2: `websockets>=13.0` pinned in `pyproject.toml` under an `[optional-dependencies]` group named `realtime`.

---

## 17. Design Review Notes

### Strengths

1. **Layered opt-in** — every new component defaults `enabled=false` or `mode=shadow`. Safe to ship incrementally without behavioral regression.
2. **Executor is untouched** — all strategy paths still converge on the existing signed CLOB order builder and FOK/GTC router. No duplicate execution paths.
3. **Data contracts are typed** — `StrategyDecision`, `PairAccumulatorState`, `RealtimeMarketSnapshot` use `dataclass(slots=True)` matching the codebase convention.
4. **Kelly is conservative** — quarter-Kelly multiplier cap and `min_sample_size` guard prevent over-sizing from noisy history.

### Gaps identified during review

| Gap | Severity | Recommendation |
| --- | --- | --- |
| `StrategyOpportunity` not in original union — `BTCExecutor` would need an `isinstance` branch | Medium | Add to Section 6.4 (done above) and extend executor in Phase 3. |
| `round_start` not in `Market` dataclass — Smart Ape window guard falls back to inferring from `closes_at - 15min`, which is correct only for confirmed 15m markets | Low | Add `round_start: datetime \| None = None` to `Market` in Phase 2. |
| Kill switch can only log (executor is BUY-only) — upstream liquidates; we can't yet | Medium | Document explicitly; add SELL path in a separate Phase 5b after executor is extended. |
| `AdaptiveOptimizer` full_auto needs a session-lock check — no such lock exists today | Medium | Add `_is_order_in_flight: bool` flag to `BTCExecutor`; expose as read-only property. |
| Upstream `ssl.CERT_NONE` in WS connect is a security issue | High | Use default SSL context in `RealtimeMarketFeed._connect()`; removed from design code above. |
| No `StrategyOpportunity` path in existing `BTCExecutor.place_order()` dispatch | Medium | Phase 3 task: add `isinstance(opportunity, StrategyOpportunity)` branch mapping to `TradeOpportunity`-style FOK/GTC path. |
