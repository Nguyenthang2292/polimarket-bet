# Design: Integrate `Parallax-Trading/polymarket-copy-trading-bot` Into `btc_auto`

**Date:** 2026-05-08
**Status:** Proposed, review issues addressed, ready for implementation planning
**Scope:** Port the useful BTC 5-minute arb, copy-trade feed, order lifecycle, and settlement ideas from the Parallax Node.js bot into the native Python `src/btc_auto` module.

**References:**

- Source repo: <https://github.com/Parallax-Trading/polymarket-copy-trading-bot>
- Source commit inspected: `2cabd7f608aa6cd05ae0ed5948bd949c42c1ae0b`
- Temporary local inspection clone: `tmp/parallax-polymarket-copy-trading-bot`
- Key source files:
  - `src/trader.js`
  - `src/market.js`
  - `src/clob.js`
  - `src/onchain.js`
  - `src/pnl.js`
  - `src/copy/activityFeed.js`
  - `src/copy/copyTrader.js`
  - `src/copy-trader.js`
  - `src/config.js`

**Live API check during design:**

- `GET https://data-api.polymarket.com/trades?user=0xcfb103c37c0234f524c632d964ed31f117b5f694&limit=3&takerOnly=false` returned `200`.
- Payload included the fields needed for a copy feed: `proxyWallet`, `side`, `asset`, `conditionId`, `size`, `price`, `timestamp`, `title`, `slug`, `outcome`, `outcomeIndex`, and `transactionHash`.

---

## 1. Summary

Parallax is not a library to import directly. It is a Node.js runner with its own wallet boot, EIP-712 order signing, CLOB auth, WebSocket feed, on-chain merge/redeem calls, config, and process lifecycle.

`btc_auto` already owns most of those responsibilities in Python:

- `BTCMarketFinder` discovers active BTC markets from Gamma.
- `CandidateSelector` already has arb, DCA, EV, Brownian, Bayesian, primary probability, market signal layer, and strategy opportunities.
- `BTCExecutor` already owns signed CLOB order placement, FOK/GTC behavior, tick-size handling, min-notional handling, resilience checks, and persistence.
- `RealtimeMarketFeed` already supports CLOB market WebSocket messages plus REST `/books` fallback.
- `src.wallet_copy` already has a separate copy-trading runtime, repository, signal generator, GUI panel, and Telegram controls.

Therefore the integration should be selective:

| Parallax feature | `btc_auto` integration target | Decision |
| --- | --- | --- |
| BTC 5-minute window slug scheduler | New `BTCWindowScheduler` helper | Port |
| Dual-sided maker ladder | New optional `DualSideLadderStrategy` | Port later, disabled by default |
| Immediate dual-side FOK arb | Existing `ArbOpportunity` and `BTCExecutor.place_arb_order()` | Strengthen using realtime depth |
| Combined ask stop and inventory cap | Existing `resilience.py` plus new arb lifecycle guard | Port |
| On-chain merge/redeem | New optional settlement service | Design only until Python dependency choice is approved |
| Public wallet `/trades` polling | New `ParallaxActivityFeed` adapter | Port as signal feed |
| Copy execution caps/slippage/staleness | Strategy decision guards before `BTCExecutor` | Port |
| Parallax CLOB order signing | Current `BTCExecutor` | Do not port |
| `web3.prc` price gate | Existing risk/session health checks | Do not port |

---

## 2. Current `btc_auto` Baseline

Current runtime path:

```text
BTCAutoRuntimeMixin._tick()
  -> BTCMarketFinder.find_symbol_candidates()
  -> CandidateSelector.select_best_opportunity(markets)
       -> _check_arb()
       -> _check_dca()
       -> _check_strategies()
       -> BTCSignalEngine / PrimaryProbabilityEngine / MarketSignalLayer
       -> EV / Brownian / Bayesian / longshot gates
       -> rank opportunity
  -> VisionOrderFilter
  -> BTCExecutor
```

Relevant existing capabilities:

| Existing component | Overlap with Parallax |
| --- | --- |
| `ArbOpportunity` | Can already express dual-side YES+NO buys when combined price is below threshold |
| `BTCExecutor.place_arb_order()` | Already places both legs through the existing signed order path |
| `RealtimeMarketFeed` | Already reads CLOB book snapshots and can fetch `/books` when cache is stale |
| `OrderValidator` / `CircuitBreaker` | Covers part of Parallax rule 8 |
| `StrategyOpportunity` | Can carry copy-trade or ladder decisions without changing the momentum path |
| `src.wallet_copy` | Has slower position-based wallet copy, persistence, scoring, GUI, and Telegram runtime |

Main gaps:

- No explicit 5-minute market window scheduler aligned to `btc-updown-5m-<unix_ts>`.
- Existing arb checks use prices from market snapshots unless realtime feed is injected; they do not reason about top-of-book depth for equal-size paired fills.
- No maker ladder state machine.
- No on-chain merge/redeem service for matched outcome pairs.
- Existing `src.wallet_copy.monitor` detects new positions via `/positions`; Parallax's `/trades` poller is faster and captures buy increments directly.

---

## 3. Non-Goals

- Do not import the Node.js runtime.
- Do not add a second CLOB order signer.
- Do not bypass `BTCExecutor`.
- Do not make on-chain merge/redeem active in the first implementation.
- Do not move all of `src.wallet_copy` into `src/btc_auto`.
- Do not copy Parallax's `web3.prc` gate. It is an opaque dependency and does not belong in this Python risk model.
- Do not enable maker ladders by default. Resting orders materially change live risk and cancellation requirements.

---

## 4. Target Architecture

Add a native Parallax-inspired layer around the current selector/executor:

```text
BTCAutoRuntimeMixin
  -> BTCWindowScheduler(optional)
  -> BTCMarketFinder
  -> RealtimeMarketFeed
  -> ParallaxActivityFeed(optional)
       -> CopyTradeSignalBuffer
  -> CandidateSelector
       -> immediate pair arb (existing, enhanced by realtime depth)
       -> DualSideLadderStrategy(optional)
       -> CopyTradeStrategy(optional)
       -> existing DCA / Smart Ape / momentum / primary probability
  -> BTCExecutor
  -> ParallaxSettlementService(optional, disabled first)
```

The rule is simple: Parallax can create strategy decisions; `BTCExecutor` remains the only component allowed to submit orders.

---

## 5. Proposed Files

| File | Responsibility |
| --- | --- |
| `src/btc_auto/parallax_models.py` | Shared dataclasses for wallet trade events, ladder state, arb lifecycle, settlement events |
| `src/btc_auto/window_scheduler.py` | `current_window_ts()`, `next_window_ts()`, `slug_for(ts)`, `ms_until(ts)` |
| `src/btc_auto/parallax_activity_feed.py` | Public Data API `/trades` polling with dedup, staleness, and target-wallet filtering |
| `src/btc_auto/strategies/copy_trade.py` | Converts wallet trade events into `StrategyOpportunity` decisions |
| `src/btc_auto/strategies/dual_side_ladder.py` | Optional maker ladder and top-of-book taker arb decision logic |
| `src/btc_auto/settlement.py` | Optional merge/redeem service interface; concrete on-chain implementation later |
| `src/btc_auto/parallax_pnl.py` | Strategy-level PnL accounting for buys, merges, redeems, and rolling loss |

Tests:

| Test file | Coverage |
| --- | --- |
| `tests/btc_auto/test_window_scheduler.py` | 5-minute timestamp/slug alignment |
| `tests/btc_auto/test_parallax_activity_feed.py` | `/trades` normalization, dedup, first-poll warmup, buy-only filtering |
| `tests/btc_auto/strategies/test_copy_trade.py` | staleness, slippage, caps, size modes, dry-run decisions |
| `tests/btc_auto/strategies/test_dual_side_ladder.py` | ladder levels, combined ask trigger, depth sizing, inventory caps |
| `tests/btc_auto/test_parallax_settlement.py` | interface behavior with fake on-chain client |
| `tests/btc_auto/test_candidate_selector_parallax.py` | priority, disabled defaults, strategy opportunity output |
| `tests/btc_auto/test_parallax_pnl.py` | rolling window, per-market PnL, hourly loss circuit breaker |

---

## 6. Data Contracts

### 6.1 Window

```python
@dataclass(slots=True)
class BTCWindow:
    slug: str
    window_open_ts: int
    window_close_ts: int
    opens_at: datetime
    closes_at: datetime
```

Parallax computes market slugs as:

```text
btc-updown-5m-<window_open_unix_ts>
```

Port this exactly, but use it as an optional fast path. `BTCMarketFinder` remains the source of truth when Gamma returns richer market metadata.

### 6.2 Wallet Trade Event

```python
@dataclass(slots=True)
class WalletTradeEvent:
    target_wallet: str
    token_id: str
    condition_id: str
    side: Literal["BUY", "SELL"]
    outcome: Literal["YES", "NO"]
    price: float
    size_shares: float
    amount_usdc: float
    timestamp: datetime
    age_ms: float
    tx_hash: str
    slug: str | None = None
    question: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
```

Normalize Data API fields:

| Data API field | Local field |
| --- | --- |
| `proxyWallet` | `target_wallet` |
| `asset` | `token_id` |
| `conditionId` | `condition_id` |
| `side` | `side` |
| `outcome` / `outcomeIndex` | `outcome` |
| `price` | `price` |
| `size` | `size_shares` |
| `price * size` | `amount_usdc` |
| `timestamp` | `timestamp` |
| `transactionHash` | `tx_hash` |
| `slug` / `eventSlug` | `slug` |
| `title` | `question` |

Outcome normalization:

- Use the `outcome` string directly when it is present and equals `"YES"` or `"NO"`.
- Fall back to `outcomeIndex == 0 -> "YES"` and `outcomeIndex == 1 -> "NO"`.
- Reject or quarantine events that cannot be normalized to one of the two outcomes.

### 6.3 Copy Decision

Copy trades should use `StrategyDecision` rather than `TradeOpportunity`:

```python
StrategyDecision(
    strategy="copy_trade",
    direction="UP" if event.outcome == "YES" else "DOWN",
    outcome=event.outcome,
    token_id=event.token_id,
    price=max_price,
    amount_usdc=our_amount_usdc,
    score=copy_score,
    confidence=copy_confidence,
    priority=3,
    reason="parallax_copy target=... price=... age_ms=...",
    metadata={
        "target_wallet": event.target_wallet,
        "source_tx_hash": event.tx_hash,
        "target_price": event.price,
        "target_amount_usdc": event.amount_usdc,
        "max_slippage": config.copy_trade.max_slippage,
        "size_mode": config.copy_trade.size_mode,
    },
)
```

### 6.4 Ladder State

```python
@dataclass(slots=True)
class DualSideLadderState:
    market_id: str
    condition_id: str
    yes_token: str
    no_token: str
    phase: Literal["INIT", "LIVE", "CLOSING", "CANCELLED", "RESOLVING", "DONE", "HALTED"]
    total_spent_usdc: float = 0.0
    qty_yes: float = 0.0
    qty_no: float = 0.0
    open_order_ids: set[str] = field(default_factory=set)
    merged_usdc: float = 0.0
    redeemed_usdc: float = 0.0
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
```

Persist this using the same table-prefix pattern as DCA/pair accumulator state, not JSON files.

### 6.5 Parallax PnL

`parallax_pnl.py` owns strategy-level accounting for copy trade, taker arb, ladder, merge, and redeem events. It is also the source of the hourly loss circuit breaker.

```python
@dataclass(slots=True)
class ParallaxPnLEvent:
    market_id: str
    condition_id: str
    strategy: Literal["parallax_arb", "parallax_ladder", "copy_trade", "settlement"]
    event_type: Literal["buy", "sell", "merge", "redeem", "fee", "mark"]
    amount_usdc: float
    realized_pnl_usdc: float
    timestamp: datetime
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass(slots=True)
class ParallaxRollingPnL:
    window_seconds: int = 3600
    realized_loss_usdc: float = 0.0
    realized_profit_usdc: float = 0.0
    events: deque[ParallaxPnLEvent] = field(default_factory=deque)
```

Rules:

- Track realized PnL per market and as a rolling hourly total.
- `ParallaxArbConfig.max_loss_per_hour_usdc` halts new Parallax arb and ladder orders when rolling realized loss exceeds the limit.
- Copy-trade spend caps are separate from loss caps; a spend cap firing is not the same as a realized-loss circuit breaker.
- PnL state should be recoverable from persisted trade/settlement rows after restart.

---

## 7. Config Additions

Add a `parallax` config section under `BTCAutoConfig` with all features off by default:

```python
@dataclass(slots=True)
class ParallaxWindowConfig:
    enabled: bool = False
    market_window_seconds: int = 300
    fetch_before_open_sec: int = 30
    start_after_open_sec: int = 2
    stop_buying_before_close_sec: int = 15

@dataclass(slots=True)
class ParallaxArbConfig:
    enabled: bool = False
    mode: Literal["shadow", "taker", "ladder"] = "shadow"
    target_edge: float = 0.02
    max_spend_per_market_usdc: float = 25.0
    max_taker_fill_usdc: float = 5.0
    max_loss_per_hour_usdc: float = 100.0
    max_inventory_imbalance_usdc: float = 10.0
    combined_ask_stop: float = 1.02
    ladder_levels: list[float] = field(default_factory=lambda: [0.45, 0.48, 0.50, 0.52, 0.55])
    ladder_size_per_level_usdc: float = 1.0

@dataclass(slots=True)
class ParallaxCopyTradeConfig:
    enabled: bool = False
    targets: tuple[str, ...] = ()
    poll_ms: int = 1000
    dedup_cache_size: int = 5000
    size_mode: Literal["fixed", "ratio", "mirror"] = "fixed"
    fixed_usdc: float = 1.0
    ratio: float = 0.10
    max_usdc_per_trade: float = 5.0
    max_usdc_per_market: float = 20.0
    max_usdc_per_hour: float = 50.0
    max_usdc_total: float = 100.0
    max_slippage: float = 0.03
    min_price: float = 0.02
    max_price: float = 0.97
    stale_ms: int = 8000
    dry_run: bool = True

@dataclass(slots=True)
class ParallaxSettlementConfig:
    enabled: bool = False
    merge_enabled: bool = False
    redeem_enabled: bool = False
    merge_threshold_usdc: float = 15.0
    redeem_delay_after_close_sec: int = 320
```

Recommended initial YAML:

```yaml
btc_auto:
  parallax:
    window:
      enabled: false
    arb:
      enabled: false
      mode: shadow
    copy_trade:
      enabled: false
      dry_run: true
    settlement:
      enabled: false
```

---

## 8. Strategy Details

### 8.1 BTC 5-Minute Window Scheduler

Parallax's `market.js` is useful because it aligns to exact 5-minute boundaries:

```text
current = floor(now / 300) * 300
next = current + 300
slug = "btc-updown-5m-" + next
```

In `btc_auto`, this should be a helper, not a replacement for `BTCMarketFinder`.

Use cases:

- Prefer the exact upcoming 5-minute BTC market when `parallax.window.enabled=true`.
- Let the runtime prefetch the next market before open.
- Let `DualSideLadderStrategy` know when to stop posting buys.

Failure mode:

- If Gamma does not have the slug yet, fall back to current `BTCMarketFinder.find_symbol_candidates()`.

### 8.2 Immediate Dual-Side Taker Arb

Parallax's safest useful rule is:

```text
best_ask_yes + best_ask_no < 1 - target_edge
```

`btc_auto` already has `ArbOpportunity`, and Parallax mode must enhance that same existing arb path rather than adding a second arb priority slot. This avoids two independent checks firing against the same YES/NO market in one selector tick.

- Use `RealtimeMarketFeed.get_snapshot()` first when `parallax.arb.enabled=true`.
- Fall back to the current market-snapshot arb behavior only when realtime depth is unavailable.
- Require both asks to be fresh.
- Compute equal pair shares from top-of-book size.
- Cap by `max_taker_fill_usdc` and remaining market budget.
- Add `max_shares: float | None = None` to `ArbOpportunity`; `BTCExecutor.place_arb_order()` must use it as an upper bound when present.
- Place via existing `BTCExecutor.place_arb_order()`.
- Do not mark locked/merged until fills are confirmed by executor result or wallet reconciliation.

Budget source:

- Taker arb maintains a lightweight per-market spend tracker keyed by `market_id`, reset each window.
- `remaining_budget = max_spend_per_market_usdc - confirmed_spent_for_market`, where confirmed spend includes filled taker arb orders and any ladder state spend for that same market.
- Update confirmed spend only after executor fill confirmation or wallet reconciliation.

Circuit breakers:

- If the market's `DualSideLadderState.phase == "HALTED"`, `_check_arb()` returns `None` for the rest of the window.
- `combined > combined_ask_stop` transitions the market state to `HALTED`; this is a persistent per-window halt, not a one-tick skip.
- Rolling realized hourly loss above `max_loss_per_hour_usdc` halts all new Parallax arb and ladder orders until the rolling window recovers or the session is reset.

Pseudo-flow:

```python
state = parallax_state.get(market_id)
if state is not None and state.phase == "HALTED":
    return None
if parallax_pnl.realized_loss_last_hour() > config.parallax.arb.max_loss_per_hour_usdc:
    return None

snap = await realtime_feed.get_snapshot(market_id, yes_token, no_token)
if snap is None or snap.best_ask_yes is None or snap.best_ask_no is None:
    return current_snapshot_based_arb_check(market)

combined = snap.best_ask_yes + snap.best_ask_no
if combined > config.parallax.arb.combined_ask_stop:
    mark_market_phase(market_id, "HALTED")
    return None
if combined >= 1.0 - config.parallax.arb.target_edge:
    return None

remaining_budget = max(0.0, config.parallax.arb.max_spend_per_market_usdc - confirmed_spent_for_market)
shares = min(
    snap.top_ask_depth_yes,
    snap.top_ask_depth_no,
    config.parallax.arb.max_taker_fill_usdc / combined,
    remaining_budget / combined,
)
if shares <= 0:
    return None

return ArbOpportunity(
    market=market,
    yes_price=snap.best_ask_yes,
    no_price=snap.best_ask_no,
    combined_price=combined,
    fee_rate=fee_rate,
    max_shares=shares,
    expected_profit_usdc=(1.0 - combined) * shares,
)
```

### 8.3 Maker Ladder

Parallax posts GTC BUY orders on both sides across a ladder. This can create edge but has more live risk than taker arb.

Port in staged phases only:

- `mode="shadow"` logs desired ladder.
- `mode="taker"` only executes immediate paired FOK arb.
- `mode="ladder"` can post GTC buys.

Rules:

- Never post sell orders.
- Do not post after `window_close - stop_buying_before_close_sec`.
- Track all open order IDs by market.
- Cancel market orders at close.
- Sync actual balances from wallet/positions provider before merge/redeem.
- Enforce `max_spend_per_market_usdc` before every order.
- Enforce `max_inventory_imbalance_usdc` as a strict initial rollout threshold without Parallax's upstream `* 2` multiplier. The default `10.0` USDC is intentionally much more conservative than the upstream JavaScript bot.
- Transition the market state to `HALTED` when combined asks exceed `combined_ask_stop` or inventory imbalance exceeds `max_inventory_imbalance_usdc`.

Executor requirements:

- `BTCExecutor` needs a public `cancel_market(condition_id)` or equivalent wrapper around current CLOB client.
- GTC ladder orders must persist `strategy="parallax_ladder"` metadata.
- If `BTCExecutor` cannot guarantee cancel-by-market, ladder mode must stay disabled.

### 8.4 Copy Trade Feed

Parallax's `copy/activityFeed.js` is higher signal than the current position delta monitor for fast copy trades:

- `/trades` gives individual fills.
- Dedup by `transactionHash + asset`.
- First poll warms the cache and emits nothing.
- Emit only new `BUY` trades.
- Skip if a previous request for the same target is still in flight.
- Reuse a single `httpx.AsyncClient` instance per feed. Do not create a new client per request; `AsyncClient` maintains HTTP/1.1 keepalive connections by default.

Native Python design:

```python
class ParallaxActivityFeed:
    def __init__(self, targets, poll_ms, data_api_base, dedup_cache_size): ...
    async def poll_once(self) -> list[WalletTradeEvent]: ...
    async def run(self, queue: asyncio.Queue[WalletTradeEvent]) -> None: ...
```

This should be usable in two modes:

1. `btc_auto` strategy source: copy events become `StrategyOpportunity`.
2. `src.wallet_copy` upgrade path: the existing wallet-copy runtime can replace its `/positions` monitor with this faster feed later.

### 8.5 Copy Trade Execution Guard

Parallax copy execution applies useful guards:

- buy-only
- stale trade rejection
- min/max price band
- max slippage vs target fill price
- fixed/ratio/mirror sizing
- per-trade, per-market, per-hour, total spend caps
- dry-run mode

All three sizing modes (`fixed`, `ratio`, and `mirror`) are subject to `max_usdc_per_trade`, `max_usdc_per_market`, `max_usdc_per_hour`, and `max_usdc_total`. `mirror` matches the source wallet amount only before caps are applied.

In `btc_auto`, these belong before `BTCExecutor`:

```text
WalletTradeEvent
  -> CopyTradeStrategy.evaluate()
       -> reject if stale/price/cap/slippage fail
       -> compute amount_usdc
       -> StrategyDecision(strategy="copy_trade")
  -> CandidateSelector ranker
  -> BTCExecutor.place_strategy_order()
```

Do not call CLOB order submission directly from the feed. The feed should only produce events.

### 8.6 Settlement: Merge And Redeem

Parallax's `onchain.js` can merge matched Up+Down positions into USDC and redeem after resolution. This is valuable but should not be first-phase runtime code.

Reasons:

- Current Python dependencies do not include `web3.py` or `eth-account`.
- Merge/redeem touches Polygon contracts, approvals, gas, and wallet custody.
- `BTCExecutor` is currently order-oriented; settlement has different failure and retry semantics.

Design interface first:

```python
class SettlementService(Protocol):
    async def get_token_balances(self, token_ids: list[str]) -> dict[str, float]: ...
    async def merge_positions(self, condition_id: str, amount_shares: float) -> str: ...
    async def redeem_positions(self, condition_id: str) -> str: ...
```

Concrete implementation can be added later as `Web3SettlementService` behind `parallax.settlement.enabled`.

Until then:

- Record mergeable/redeemable state.
- Emit runtime alerts.
- Do not auto-send on-chain transactions.

---

## 9. Integration Points

### 9.1 `BTCAutoConfig`

Add `parallax` config dataclasses and roundtrip support in:

- `BTCAutoConfig.from_mapping()`
- `BTCAutoConfig.as_dict()`
- GUI config mapper if/when controls are exposed

`ladder_levels` must round-trip as a YAML/JSON list. Add a `_coerce_float_list()` helper in `from_mapping()` and emit a plain list from `as_dict()`.

All defaults must be inactive or dry-run.

### 9.2 `BTCAutoRuntimeMixin`

When Parallax mode is enabled:

- Start `ParallaxActivityFeed` as a background task.
- Feed events into an in-memory queue owned by the runtime.
- Pass the queue or a `CopyTradeStrategy` adapter into `CandidateSelector`.
- Stop feed on runtime stop.

Do not start copy feed globally when `btc_auto` is disabled.

### 9.3 `CandidateSelector`

Add optional dependencies:

```python
copy_trade_strategy: CopyTradeStrategy | None = None
dual_side_ladder_strategy: DualSideLadderStrategy | None = None
window_scheduler: BTCWindowScheduler | None = None
```

Priority order:

```text
1. Existing immediate arb, optionally enhanced by Parallax realtime top-of-book depth
2. Pair accumulator
3. DCA
4. Copy trade strategy
5. Smart Ape
6. Momentum / primary probability
```

There must not be a separate Parallax arb check after the existing arb check. `_check_arb()` is the single code path for both snapshot-based and realtime-depth arb evaluation.

Copy trades should not outrank true paired arb, but they can outrank directional momentum because they are external wallet signals with explicit caps.

### 9.4 `BTCExecutor`

Required changes:

- Add strategy metadata to persisted trade rows.
- Add `cancel_market(condition_id)` wrapper if maker ladder is implemented.
- Extend `ArbOpportunity`/`place_arb_order()` to respect `max_shares` for depth-capped paired fills.

Existing executor behavior to reuse:

- `place_strategy_order()` already covers copy trades.
- The executor already has in-flight order guards; expose a public wrapper only if the new strategy integration needs one.

Disallowed changes:

- No direct port of Parallax's EIP-712 signing.
- No direct Node process bridge.
- No second CLOB client inside `btc_auto`.

### 9.5 `src.wallet_copy`

There is already a wallet-copy runtime outside `src/btc_auto`.

Recommended relationship:

- Keep `src.wallet_copy` as the full GUI/Telegram copy-trading product.
- Let `src.btc_auto.parallax_activity_feed` be a reusable low-level feed.
- In a later PR, `src.wallet_copy.monitor` can optionally consume the new feed to reduce latency.

This avoids moving a large mature module while still integrating Parallax's best idea into `btc_auto`.

---

## 10. Risk Controls

| Risk | Control |
| --- | --- |
| Partial dual-leg fills | Use FOK for taker arb; never mark pair locked until both legs return success |
| Resting ladder orders survive close | Require cancel-by-market support before enabling `mode="ladder"` |
| Copying stale trades | Enforce `stale_ms`, first-poll warmup, and dedup |
| Copy slippage | Fetch current best ask before order; require `best_ask <= target_price + max_slippage` |
| Target wallet spoof/noise | Allow explicit targets only; keep `dry_run=true` default |
| Over-spend from bursts | Per-target in-flight guard, per-market/hour/total caps |
| Hourly realized loss | `ParallaxPnL` rolling window halts Parallax arb/ladder when `max_loss_per_hour_usdc` is exceeded |
| On-chain settlement failure | Settlement disabled first; alert-only until Web3 implementation is tested |
| Conflicting strategies | Deterministic rank order and one active position/session guard |

---

## 11. Implementation Plan

### Phase 1: Data Models And Scheduler

- Add `parallax_models.py`.
- Add `window_scheduler.py`.
- Add `parallax_pnl.py` with rolling hourly loss accounting.
- Add Parallax config dataclasses, including list coercion for `ladder_levels`.
- Add unit tests for slug/window alignment and event normalization helpers.
- No runtime behavior change.

### Phase 2: Public `/trades` Activity Feed

- Add `ParallaxActivityFeed`.
- Implement first-poll warmup.
- Implement FIFO dedup.
- Normalize Data API payload into `WalletTradeEvent`.
- Unit test with mocked `httpx.AsyncClient`.
- Add optional live integration test gated by `RUN_POLYMARKET_DATA_LIVE=1`.

### Phase 3: Copy Trade Strategy

- Add `CopyTradeStrategy`.
- Add config and guards for staleness, price range, slippage, and spend caps.
- Return `StrategyOpportunity`.
- Wire into `CandidateSelector` in dry-run/shadow first.

### Phase 4: Top-Of-Book Taker Arb Enhancement

- Extend the existing `_check_arb()` path to optionally use realtime depth from `RealtimeMarketFeed`.
- Cap equal-share size by both top ask sizes.
- Pass depth-capped `max_shares` through `ArbOpportunity` into `BTCExecutor.place_arb_order()`.
- Implement per-market taker spend tracking and `HALTED` phase behavior.
- Keep existing market snapshot arb as fallback.

### Phase 5: Maker Ladder Shadow

- Add `DualSideLadderStrategy` that only emits desired order intents in `shadow`.
- Add open-order state model.
- Do not submit GTC ladder orders yet.

### Phase 6: Maker Ladder Active

- Add executor cancel-by-market support.
- Add state persistence and close-window cancellation.
- Enable `mode="ladder"` only after tests prove cancellation and budget accounting.

### Phase 7: Settlement Interface

- Add `SettlementService` protocol and fake implementation.
- Add repository fields for mergeable/redeemable state.
- Add alerts when matched pairs exceed `merge_threshold_usdc`.

### Phase 8: Web3 Settlement Implementation

- Decide dependency (`web3.py` + `eth-account`, or an isolated service).
- Implement approvals, balance checks, merge, redeem.
- Keep disabled by default and require explicit config.

---

## 12. Test Plan

Focused tests:

```bash
pytest -q tests/btc_auto/test_window_scheduler.py
pytest -q tests/btc_auto/test_parallax_activity_feed.py
pytest -q tests/btc_auto/strategies/test_copy_trade.py
pytest -q tests/btc_auto/strategies/test_dual_side_ladder.py
pytest -q tests/btc_auto/test_candidate_selector_parallax.py
pytest -q tests/btc_auto/test_parallax_pnl.py
```

Regression tests:

```bash
pytest -q tests/btc_auto/test_candidate_selector.py
pytest -q tests/btc_auto/test_executor.py
pytest -q tests/btc_auto/test_realtime_feed.py
pytest -q tests/gui/test_btc_auto_panel.py
```

Live checks must stay behind explicit env flags:

```bash
RUN_POLYMARKET_DATA_LIVE=1 pytest -q tests/btc_auto/test_parallax_activity_feed_live.py
```

---

## 13. Rollout Defaults

Initial rollout should be observability-only:

```yaml
btc_auto:
  parallax:
    window:
      enabled: false
    arb:
      enabled: false
      mode: shadow
    copy_trade:
      enabled: false
      dry_run: true
    settlement:
      enabled: false
      merge_enabled: false
      redeem_enabled: false
```

Rollout order:

1. Enable activity feed in dry-run and log accepted/skipped copy events.
2. Enable copy strategy in dry-run and verify sizing/slippage decisions.
3. Enable copy strategy active with small caps.
4. Enable top-of-book taker arb enhancement.
5. Enable ladder shadow.
6. Enable ladder active only after cancel-by-market is proven.
7. Add settlement alerting.
8. Add active merge/redeem only after Web3 implementation is tested on a dedicated wallet.

---

## 14. Dependency Audit

| Parallax dependency | Used for | Decision |
| --- | --- | --- |
| `@polymarket/clob-client` | CLOB order signing/submission | Do not port; use `BTCExecutor` |
| `ethers` | wallet, EIP-712, on-chain merge/redeem | Do not port directly; later use Python Web3 service |
| `axios` | HTTP | Use existing `httpx` |
| `ws` | WebSocket | Existing `RealtimeMarketFeed` already covers this |
| `web3.prc` | price gate | Do not port |
| `winston` | logging | Use Python `logging` |
| `dotenv` | config | Use `BTCAutoConfig` and existing settings mapper |

Possible future Python dependency:

| Dependency | Reason | Gate |
| --- | --- | --- |
| `web3.py` / `eth-account` | Polygon merge/redeem and approvals | Only if `parallax.settlement.enabled` moves beyond alert-only |

---

## 15. ADR

### Context

We want the practical parts of Parallax's BTC 5-minute arb and copy-trade bot, but this project already has a Python trading engine with GUI, config, CLOB execution, risk gates, tests, and a separate wallet-copy product.

### Decision

Port Parallax concepts as native `btc_auto` components:

- scheduler
- public trades feed
- copy-trade strategy
- top-of-book arb enhancement
- optional ladder state machine
- optional settlement service

Do not import or run the external Node.js bot.

### Rationale

1. Direct import would duplicate order signing and runtime ownership.
2. `BTCExecutor` already contains the tested CLOB path and must remain authoritative.
3. The fastest useful improvement is the `/trades` feed and deterministic copy-trade guards.
4. Maker ladder and merge/redeem are higher-risk and should be staged behind shadow/disabled defaults.

### Revisit Trigger

Revisit the design only if active copy-trade dry-run logs show that `/trades` latency is too high or if current `BTCExecutor` cannot support cancel-by-market required for ladder mode.
