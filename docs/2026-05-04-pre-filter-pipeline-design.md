# Pre-filter Pipeline Design

## Status

Proposed

## Problem

The current live trading runtime scans markets in a single tier: fetch all
sports markets from the Gamma API, sort by static liquidity + volume, take the
top N, then run each through Grok/Gemini enrichment. The enrichment cycle takes
~10 minutes because the Grok web client is a hard constraint.

This creates a blind spot of up to 10 minutes where a market with sudden price
movement, volume spike, or approaching game time goes undetected. For
short-term scalping and event-driven trading, 10 minutes is enough for the
opportunity to expire.

## Goal

Reduce opportunity detection latency from ~10 minutes to ~60 seconds for
markets showing abnormal activity, **without increasing Grok web client load**.

## Scope

This document covers the design of a two-tier scan architecture:

- **Tier 1 (Fast Scanner)**: Lightweight, frequent market monitoring using
  only the Polymarket Gamma API (no Grok/Gemini). Detects anomalies and
  flags candidates.
- **Tier 2 (Deep Scanner)**: Existing Grok/Gemini enrichment pipeline,
  unchanged but now prioritized by Tier 1 signals.

This document is design-only. It does not implement code.

## Assumptions

- Gamma API calls are cheap and fast (~1-3s per fetch, no rate limit concern
  at 1 call/minute).
- Grok web client remains the bottleneck and must not be called more
  frequently.
- Market snapshots fit comfortably in memory (hundreds of markets, not
  millions).
- The existing `LiveTradingRuntime` scan loop structure is preserved;
  Tier 1 runs alongside it, not replacing it.
- The operator accepts that Tier 1 cannot assess signal quality (direction,
  confidence) — it only detects that _something is happening_.

## Non-Goals

- Replacing or modifying the Grok/Gemini enrichment pipeline.
- Adding new external data sources (odds APIs, social feeds).
- Changing the execution or TP engine.
- Building a full real-time streaming infrastructure (WebSocket price feeds).

## Design Approaches

### Option 1 (Recommended): In-Process Fast Scanner Thread

Add a lightweight scanner thread inside the existing headless process. It runs
a fast loop (~60s) that fetches market snapshots from the Gamma API, computes
anomaly scores against a rolling window, and pushes flagged markets into a
priority queue consumed by the existing deep scan cycle.

Pros:

- Smallest deployment change — same container, same process.
- Direct access to the existing `PolymarketClient` and event bus.
- Priority queue naturally integrates with the existing `run_cycle()`.

Cons:

- Adds a second thread to a currently single-threaded scan model.
- Slightly increases Gamma API call volume (~1 extra call/minute).

### Option 2: Separate Sidecar Process

Run Tier 1 as a standalone process that writes flagged market IDs to a shared
file or Redis queue, consumed by the main headless process.

Pros:

- Full isolation; Tier 1 crash does not affect Tier 2.
- Can be scaled or restarted independently.

Cons:

- Requires IPC mechanism (file, socket, Redis).
- Deployment complexity increases.
- Overkill for the current single-EC2 setup.

### Option 3: Webhook/Polling From External Service

Use an external monitoring service that polls Polymarket and sends webhooks
to the bot when anomalies are detected.

Pros:

- Completely decoupled.

Cons:

- Requires building and hosting a separate service.
- Latency added by network round-trip.
- Far exceeds the scope of this improvement.

## Recommended Option

**Option 1: In-Process Fast Scanner Thread.** It solves the problem with
minimal infrastructure change and fits the existing single-container model.

## Final Design

### 1. Architecture Overview

```
                          ┌─────────────────────────┐
                          │   Polymarket Gamma API  │
                          └────────┬────────────────┘
                                   │
                     ┌─────────────┴─────────────┐
                     │                           │
              ┌──────▼──────┐            ┌───────▼───────┐
              │  Tier 1     │            │  Tier 2       │
              │  Fast Scan  │            │  Deep Scan    │
              │  ~60s cycle │            │  ~600s cycle  │
              │  Gamma only │            │  Grok+Gemini  │
              └──────┬──────┘            └───────▲───────┘
                     │                           │
                     │   priority_queue          │
                     └───────────────────────────┘
```

Two loops run concurrently:

- **Fast Scanner** (new): fetches market snapshots every ~60s, computes
  anomaly scores, pushes flagged market IDs into a shared priority queue.
- **Deep Scanner** (existing `run_cycle()`): on each 600s cycle, drains
  the priority queue first, then falls back to the current static
  liquidity+volume ranking for remaining slots.

### 2. Tier 1: Fast Scanner

#### 2.1 Market Snapshot Store

An in-memory rolling window of market snapshots, keyed by `market_id`.

```python
@dataclass
class MarketSnapshot:
    market_id: str
    implied_prob_yes: float
    volume: float
    liquidity: float
    spread: float
    game_start_time: datetime | None
    captured_at: datetime
```

The store keeps the last N snapshots per market (default N=10, covering
~10 minutes of history at 60s intervals).

```python
class MarketSnapshotStore:
    def __init__(self, max_snapshots_per_market: int = 10):
        self._snapshots: dict[str, deque[MarketSnapshot]] = {}
        self._max = max_snapshots_per_market

    def push(self, snapshot: MarketSnapshot) -> None: ...
    def get_history(self, market_id: str) -> list[MarketSnapshot]: ...
    def prune_stale(self, max_age_sec: float) -> int: ...
```

#### 2.2 Anomaly Scoring

Each fast scan cycle computes an anomaly score per market by comparing the
latest snapshot against its rolling history.

**Signals scored (all derived from Gamma API data only):**

| Signal | Weight | Description |
|--------|--------|-------------|
| `price_delta` | 0.35 | Absolute change in `implied_prob_yes` vs. average of last N snapshots. Normalized to 0-1 range. |
| `volume_spike` | 0.30 | Ratio of current volume to rolling average. A 2x spike scores 1.0. |
| `event_proximity` | 0.20 | Time until `game_start_time`. Markets within 60 min score highest. |
| `spread_compression` | 0.15 | Tighter spread vs. history suggests increased interest. |

```python
@dataclass
class AnomalyScore:
    market_id: str
    total_score: float           # 0.0 - 1.0
    price_delta_score: float
    volume_spike_score: float
    event_proximity_score: float
    spread_compression_score: float
    reasons: list[str]           # human-readable flags
```

**Thresholds:**

- `FAST_SCAN_FLAG_THRESHOLD`: minimum total score to flag (default: 0.40).
- `FAST_SCAN_URGENT_THRESHOLD`: score above which the deep scan is woken
  immediately instead of waiting for the next 600s cycle (default: 0.70).

#### 2.3 Scoring Functions

**price_delta:**

```
avg_price = mean(snapshot.implied_prob_yes for snapshot in history)
delta = abs(current.implied_prob_yes - avg_price)
score = min(delta / PRICE_DELTA_CEILING, 1.0)
```

Default `PRICE_DELTA_CEILING` = 0.10 (a 10-cent move scores 1.0).

**volume_spike:**

```
avg_volume = mean(snapshot.volume for snapshot in history)
if avg_volume == 0: score = 1.0 if current.volume > 0 else 0.0
else: score = min((current.volume / avg_volume - 1.0) / VOLUME_SPIKE_FACTOR, 1.0)
```

Default `VOLUME_SPIKE_FACTOR` = 1.0 (a 2x increase scores 1.0).

**event_proximity:**

```
if game_start_time is None: score = 0.0
else:
    hours_until = (game_start_time - now).total_seconds() / 3600
    if hours_until <= 0: score = 0.0   # already started — handled by existing filter
    elif hours_until <= 1.0: score = 1.0 - (hours_until / 1.0)
    elif hours_until <= 2.0: score = 0.3
    else: score = 0.0
```

**spread_compression:**

```
avg_spread = mean(snapshot.spread for snapshot in history)
if avg_spread == 0: score = 0.0
else: score = min(max(1.0 - current.spread / avg_spread, 0.0), 1.0)
```

#### 2.4 Fast Scanner Loop

```python
class FastScanner:
    def __init__(
        self,
        market_client: MarketClientLike,
        snapshot_store: MarketSnapshotStore,
        priority_queue: PriorityQueue,
        wake_deep_scan: Callable[[], None],
        interval_sec: float = 60.0,
        flag_threshold: float = 0.40,
        urgent_threshold: float = 0.70,
    ): ...

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await self._scan_once()
            except Exception as exc:
                logger.warning("fast_scanner.cycle_failed", error=str(exc))
            await asyncio.sleep(self.interval_sec)

    async def _scan_once(self) -> None:
        markets = await self._market_client.fetch_sports_markets()
        now = datetime.now(timezone.utc)
        has_urgent = False

        for market in markets:
            snapshot = MarketSnapshot(
                market_id=market.market_id,
                implied_prob_yes=market.implied_prob_yes,
                volume=market.volume,
                liquidity=market.liquidity,
                spread=market.spread,
                game_start_time=market.game_start_time,
                captured_at=now,
            )
            self._snapshot_store.push(snapshot)

            history = self._snapshot_store.get_history(market.market_id)
            if len(history) < 2:
                continue  # need at least 2 snapshots for delta

            score = self._compute_anomaly_score(market.market_id, snapshot, history)
            if score.total_score >= self._flag_threshold:
                self._priority_queue.put(score)
                logger.info(
                    "fast_scanner.market_flagged",
                    market_id=market.market_id,
                    score=round(score.total_score, 3),
                    reasons=score.reasons,
                )
                if score.total_score >= self._urgent_threshold:
                    has_urgent = True

        self._snapshot_store.prune_stale(max_age_sec=900.0)

        if has_urgent:
            self._wake_deep_scan()
            logger.info("fast_scanner.urgent_wake_sent")
```

### 3. Tier 2 Integration: Priority Queue

#### 3.1 Priority Queue

A thread-safe priority queue shared between the Fast Scanner and the Deep
Scanner. Items are `AnomalyScore` objects, ordered by `total_score` descending.

```python
class PrefilterPriorityQueue:
    def __init__(self, max_size: int = 100):
        self._queue: list[AnomalyScore] = []
        self._lock: threading.Lock = threading.Lock()
        self._seen: dict[str, float] = {}  # market_id -> best score

    def put(self, score: AnomalyScore) -> None:
        with self._lock:
            existing = self._seen.get(score.market_id, 0.0)
            if score.total_score > existing:
                self._seen[score.market_id] = score.total_score
                heapq.heappush(self._queue, score)

    def drain(self, limit: int) -> list[AnomalyScore]:
        """Return top-N flagged markets and clear the queue."""
        with self._lock:
            # Sort by score descending, take top limit
            top = heapq.nlargest(limit, self._queue)
            self._queue.clear()
            self._seen.clear()
            return top
```

#### 3.2 Deep Scanner Changes

Modify `run_cycle()` in `LiveTradingRuntime`:

```python
async def run_cycle(self) -> None:
    # ... existing pre-checks (paper_mode, tp_cancelling) ...

    markets = await self._market_client.fetch_sports_markets()
    # ... existing time window filter ...

    tradable_markets = [m for m in markets if _candidate_is_tradable(m)]
    tradable_by_id = {m.market_id: m for m in tradable_markets}

    # --- NEW: drain priority queue ---
    flagged = self._prefilter_queue.drain(limit=self._market_limit)
    priority_candidates = []
    for score in flagged:
        market = tradable_by_id.pop(score.market_id, None)
        if market is not None:
            priority_candidates.append(market)

    # --- Fill remaining slots with static ranking ---
    remaining_slots = max(self._market_limit - len(priority_candidates), 0)
    static_candidates = sorted(
        tradable_by_id.values(),
        key=lambda m: (m.liquidity, m.volume),
        reverse=True,
    )[:remaining_slots]

    candidates = priority_candidates + static_candidates
    # ... rest of existing enrichment loop ...
```

This means:

- Priority markets from Tier 1 are enriched **first**.
- Remaining slots are filled with the existing static ranking.
- If Tier 1 has no flags, behavior is **identical** to current.

#### 3.3 Urgent Wake

When a market scores above `urgent_threshold`, the Fast Scanner calls
`wake_deep_scan()` which sets the `_wake_event` on the runtime, causing
the deep scan to run immediately instead of waiting for the 600s timer.

```python
# In headless.py main(), pass wake callback to FastScanner:
fast_scanner = FastScanner(
    market_client=market_client,
    snapshot_store=snapshot_store,
    priority_queue=prefilter_queue,
    wake_deep_scan=lambda: runtime._wake_event.set(),
    ...
)
```

This is the mechanism that reduces detection latency from 600s to ~60s for
urgent signals.

### 4. Configuration

New settings in `src/config.py`:

```python
# Pre-filter (Tier 1)
fast_scan_enabled: bool = True
fast_scan_interval_sec: int = 60
fast_scan_flag_threshold: float = 0.40
fast_scan_urgent_threshold: float = 0.70
fast_scan_snapshot_window: int = 10
fast_scan_price_delta_weight: float = 0.35
fast_scan_volume_spike_weight: float = 0.30
fast_scan_event_proximity_weight: float = 0.20
fast_scan_spread_compression_weight: float = 0.15
fast_scan_price_delta_ceiling: float = 0.10
fast_scan_volume_spike_factor: float = 1.0
```

All overridable via `.env` or `control_config.yaml`.

### 5. Headless Integration

Changes to `src/live_trading/headless.py`:

```python
async def main(...) -> None:
    # ... existing setup ...

    # NEW: build pre-filter components
    from src.live_trading.fast_scanner import FastScanner
    from src.live_trading.prefilter_queue import PrefilterPriorityQueue
    from src.live_trading.market_snapshot_store import MarketSnapshotStore

    prefilter_queue = PrefilterPriorityQueue()
    snapshot_store = MarketSnapshotStore(
        max_snapshots_per_market=settings.fast_scan_snapshot_window,
    )

    runtime = LiveTradingRuntime(
        # ... existing args ...
        prefilter_queue=prefilter_queue,  # NEW
    )

    fast_scanner = FastScanner(
        market_client=market_client,
        snapshot_store=snapshot_store,
        priority_queue=prefilter_queue,
        wake_deep_scan=lambda: runtime._wake_event.set(),
        interval_sec=settings.fast_scan_interval_sec,
        flag_threshold=settings.fast_scan_flag_threshold,
        urgent_threshold=settings.fast_scan_urgent_threshold,
    )

    fast_scan_task = None
    if settings.fast_scan_enabled:
        fast_scan_task = asyncio.create_task(
            fast_scanner.run(stop_event),
            name="fast-scanner",
        )

    # ... existing runtime.start() ...

    # In finally block:
    if fast_scan_task is not None:
        fast_scan_task.cancel()
```

### 6. Observability

#### 6.1 Logging

Fast Scanner emits structured logs:

- `fast_scanner.cycle_complete`: markets_scanned, flagged_count, urgent_count
- `fast_scanner.market_flagged`: market_id, total_score, reasons
- `fast_scanner.urgent_wake_sent`: market_ids

#### 6.2 Telegram Alerts

Integrate with existing `TelegramBridge`:

- On urgent wake: notify operator with market names and scores.
- Include in the periodic summary: Tier 1 stats (flagged count, urgent
  count, top market).

#### 6.3 Event Bus

Publish `FAST_SCAN_FLAG_EVENT` on the event bus for GUI display:

```python
{
    "market_id": "...",
    "total_score": 0.75,
    "price_delta_score": 0.8,
    "volume_spike_score": 0.6,
    "event_proximity_score": 0.9,
    "reasons": ["price +0.07 in 5min", "game starts in 45min"],
}
```

### 7. Data Flow Summary

```
Every ~60s:
  Gamma API → MarketSnapshotStore → AnomalyScorer
                                        │
                              score >= 0.40?
                             ┌──yes──┐
                             │       │
                  score >= 0.70?   push to queue
                  ┌──yes──┐
                  │       │
            wake deep scan │
                           │
Every ~600s (or on urgent wake):
  Deep Scan drains queue → priority candidates first
                         → static ranking fills remaining slots
                         → Grok/Gemini enrichment
                         → trade decision
```

### 8. Edge Cases

- **First 2 minutes after startup**: snapshot history is too short to compute
  meaningful deltas. Fast Scanner silently skips scoring until at least 2
  snapshots exist per market. Deep scan continues with static ranking.
- **Gamma API failure in Tier 1**: logged as warning, cycle skipped. Does not
  affect Tier 2 which fetches independently.
- **Queue overflow**: capped at 100 entries. Lowest-score entries are
  discarded when full.
- **Same market flagged repeatedly**: queue deduplicates by `market_id`,
  keeping only the highest score.
- **Urgent wake during active deep scan**: `_wake_event.set()` is a no-op
  if the deep scan is already running. The flagged market enters the queue
  and is picked up on the next cycle.
- **Fast scan disabled at runtime**: setting `fast_scan_enabled=false` in
  `control_config.yaml` stops the task gracefully. Deep scan reverts to
  pure static ranking.

### 9. Testing Strategy

Unit tests:

- `MarketSnapshotStore`: push, history retrieval, stale pruning.
- `AnomalyScorer`: each signal component scored correctly in isolation.
- `PrefilterPriorityQueue`: put, drain, deduplication, ordering.
- `FastScanner._scan_once()`: mock market data, verify flagged output.
- `run_cycle()` priority integration: verify flagged markets are enriched
  before static candidates.

Integration test:

- Start Fast Scanner + Deep Scanner with mock Gamma data.
- Inject a volume spike in one market.
- Verify that market appears in priority candidates within 2 fast scan
  cycles (~120s).
- Verify urgent wake triggers immediate deep scan.

### 10. Rollout Plan

Phase 1: Core infrastructure

- `MarketSnapshotStore`
- `AnomalyScorer` with all 4 signal components
- `PrefilterPriorityQueue`
- Unit tests

Phase 2: Fast Scanner integration

- `FastScanner` loop
- Headless wiring (`headless.py`)
- Config settings

Phase 3: Deep Scanner priority integration

- Modify `run_cycle()` to drain queue
- Urgent wake mechanism
- Integration tests

Phase 4: Observability

- Logging
- Telegram alerts
- Event bus integration

Phase 5: Tuning

- Deploy with `fast_scan_enabled=true`
- Monitor flag rate, false positive rate
- Tune weights and thresholds based on real data

## Decision Log

### Decision 1

Chosen: In-process thread (Option 1).

Alternatives: Sidecar process, external webhook service.

Why: Simplest deployment, direct access to existing components, fits
single-container EC2 model.

### Decision 2

Chosen: Anomaly scoring uses 4 Gamma-derived signals only.

Alternatives: Add external data (odds APIs, Twitter sentiment).

Why: YAGNI. Gamma API already provides price, volume, liquidity, spread,
and game start time — sufficient for detecting abnormal activity without
adding new dependencies.

### Decision 3

Chosen: Priority queue with urgent wake.

Alternatives: Replace the 600s cycle entirely with a dynamic interval.

Why: Preserving the 600s cycle keeps Grok load constant and predictable.
Urgent wake adds responsiveness without changing the steady-state load.

### Decision 4

Chosen: Tier 1 cannot trigger trades directly.

Alternatives: Fast-path execution for high-score markets.

Why: Tier 1 has no signal quality assessment (no Grok/Gemini analysis).
Trading on price momentum alone is reckless for binary outcome markets.
Tier 1 only _prioritizes_ which markets Tier 2 should analyze first.

### Decision 5

Chosen: All scoring weights and thresholds are configurable.

Alternatives: Hardcoded weights.

Why: Optimal weights are unknown until real production data is collected.
Configuration allows tuning without redeployment.

## Risks

- **False positives**: noisy markets with high volume but no tradable
  signal could dominate the priority queue, displacing real opportunities.
  Mitigation: tune thresholds post-launch, add a `min_liquidity` filter.
- **Gamma API rate limiting**: unlikely at 1 call/minute, but if enforced,
  Tier 1 interval must increase. Monitor for 429 responses.
- **Urgent wake storm**: many markets flagged urgent simultaneously could
  cause rapid deep scan cycles, increasing Grok load. Mitigation: add a
  cooldown (minimum 120s between urgent wakes).

## Implementation Notes For Handoff

New files to create:

- `src/live_trading/market_snapshot_store.py`
- `src/live_trading/anomaly_scorer.py`
- `src/live_trading/prefilter_queue.py`
- `src/live_trading/fast_scanner.py`

Files to modify:

- `src/live_trading/runtime.py` — `run_cycle()` priority queue drain
- `src/live_trading/headless.py` — wire FastScanner into main()
- `src/config.py` — new settings
- `.env.example` — new env vars

---

## Direction B: Event Countdown Prioritization

### Status

Proposed

### Problem

The current candidate ranking uses a static formula: sort by
`(liquidity, volume)` descending, take top N. This is blind to time — a
market with a game starting in 25 minutes and moderate liquidity ranks below
a market with high liquidity but no game for 6 hours.

For event-driven trading, the most valuable entry window is the **pre-game
period** (roughly 30–90 minutes before kickoff). Price discovery accelerates,
volume concentrates, and the bot should dedicate its Grok budget to these
markets first. The current static ranking does not reflect this.

### Goal

Reorder the candidate window in every deep scan cycle so that markets with
approaching `game_start_time` are enriched ahead of distant or untimed
markets, **without adding a new thread or changing Grok call frequency**.

### Scope

Direction B is a pure ranking improvement inside `run_cycle()`. It requires:

- A `CountdownPrioritizer` module that computes a time-based priority score
  per candidate.
- A combined ranking formula that blends countdown score with the existing
  static `(liquidity, volume)` score.
- Configuration weights so the operator can tune the balance.

No new threads, no snapshot history, no separate API calls. Direction B
runs entirely within the existing deep scan cycle using data already present
on `MarketCandidateEvent`.

### Non-Goals

- Changing scan frequency or Grok call volume.
- Predicting game outcomes or signal direction.
- Replacing Direction A (both can be active simultaneously).

### Final Design

#### B.1 Countdown Priority Tiers

Markets are assigned a countdown score based on `game_start_time` relative
to `now` at the moment `run_cycle()` builds the candidate window.

| Tier | Condition | Score | Rationale |
|------|-----------|-------|-----------|
| `IMMINENT` | 0 – 30 min before start | 1.00 | Highest volatility window; must not miss |
| `APPROACHING` | 30 – 60 min before start | 0.80 | Pre-game momentum building |
| `UPCOMING` | 60 – 120 min before start | 0.50 | Worth prioritizing over static markets |
| `DISTANT` | > 120 min before start | 0.10 | Low urgency; static ranking preferred |
| `LIVE_EARLY` | Already started, ≤ 1/3 elapsed | 0.60 | Live market, still tradable |
| `NO_GAME_TIME` | `game_start_time` is None | 0.00 | Fall back to static ranking entirely |

```python
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum


class CountdownTier(str, Enum):
    IMMINENT = "IMMINENT"
    APPROACHING = "APPROACHING"
    UPCOMING = "UPCOMING"
    DISTANT = "DISTANT"
    LIVE_EARLY = "LIVE_EARLY"
    NO_GAME_TIME = "NO_GAME_TIME"


@dataclass(frozen=True)
class CountdownPriority:
    market_id: str
    tier: CountdownTier
    score: float                  # 0.0 – 1.0
    minutes_until_start: float | None


_TIER_SCORES: dict[CountdownTier, float] = {
    CountdownTier.IMMINENT:      1.00,
    CountdownTier.APPROACHING:   0.80,
    CountdownTier.UPCOMING:      0.50,
    CountdownTier.DISTANT:       0.10,
    CountdownTier.LIVE_EARLY:    0.60,
    CountdownTier.NO_GAME_TIME:  0.00,
}
```

#### B.2 CountdownPrioritizer

A stateless module; no instance state required beyond config.

```python
class CountdownPrioritizer:
    def score(
        self,
        market: MarketCandidateEvent,
        now: datetime | None = None,
    ) -> CountdownPriority:
        current = now or datetime.now(timezone.utc)
        gst = market.game_start_time

        if gst is None:
            return CountdownPriority(
                market_id=market.market_id,
                tier=CountdownTier.NO_GAME_TIME,
                score=0.0,
                minutes_until_start=None,
            )

        if gst.tzinfo is None:
            gst = gst.replace(tzinfo=timezone.utc)

        minutes_until = (gst - current).total_seconds() / 60

        if minutes_until < 0:
            # Already started — check elapsed fraction
            resolve_ts = market.resolve_time
            if resolve_ts.tzinfo is None:
                resolve_ts = resolve_ts.replace(tzinfo=timezone.utc)
            total_duration = (resolve_ts - gst).total_seconds()
            elapsed = abs(minutes_until) * 60
            fraction = elapsed / total_duration if total_duration > 0 else 1.0
            if fraction <= 1.0 / 3:
                tier = CountdownTier.LIVE_EARLY
            else:
                # More than 1/3 elapsed — filtered out by existing time window
                # filter; this branch should rarely be reached.
                tier = CountdownTier.DISTANT
        elif minutes_until <= 30:
            tier = CountdownTier.IMMINENT
        elif minutes_until <= 60:
            tier = CountdownTier.APPROACHING
        elif minutes_until <= 120:
            tier = CountdownTier.UPCOMING
        else:
            tier = CountdownTier.DISTANT

        return CountdownPriority(
            market_id=market.market_id,
            tier=tier,
            score=_TIER_SCORES[tier],
            minutes_until_start=minutes_until,
        )
```

#### B.3 Combined Ranking Formula

The candidate window is sorted by a blended score that combines the countdown
priority with the normalized static score `(liquidity, volume)`.

```python
COUNTDOWN_WEIGHT = 0.60   # configurable: countdown_priority_weight
STATIC_WEIGHT    = 0.40   # 1.0 - countdown_priority_weight

def _combined_score(
    market: MarketCandidateEvent,
    countdown: CountdownPriority,
    max_liquidity: float,
    max_volume: float,
) -> float:
    norm_liq = market.liquidity / max_liquidity if max_liquidity > 0 else 0.0
    norm_vol = market.volume / max_volume if max_volume > 0 else 0.0
    static_score = (norm_liq + norm_vol) / 2.0
    return COUNTDOWN_WEIGHT * countdown.score + STATIC_WEIGHT * static_score
```

Normalization uses `max_liquidity` and `max_volume` across all tradable
candidates in the current cycle — computed once before sorting.

#### B.4 Changes to `run_cycle()`

Replace the current single-key sort:

```python
# BEFORE (current):
candidates = sorted(
    tradable_markets,
    key=lambda m: (m.liquidity, m.volume),
    reverse=True,
)[:self._market_limit]
```

With the blended sort:

```python
# AFTER (Direction B):
now = datetime.now(timezone.utc)
max_liq = max((m.liquidity for m in tradable_markets), default=1.0)
max_vol = max((m.volume for m in tradable_markets), default=1.0)
prioritizer = CountdownPrioritizer()

scored = []
for market in tradable_markets:
    cp = prioritizer.score(market, now=now)
    score = _combined_score(market, cp, max_liq, max_vol)
    scored.append((score, cp, market))

scored.sort(key=lambda x: x[0], reverse=True)
candidates = [market for _, _, market in scored[:self._market_limit]]

# Log tier distribution for observability
tier_counts: dict[str, int] = {}
for _, cp, _ in scored[:self._market_limit]:
    tier_counts[cp.tier] = tier_counts.get(cp.tier, 0) + 1
logger.info(
    "live.countdown_ranking_applied",
    candidate_count=len(candidates),
    tier_distribution=tier_counts,
    countdown_weight=COUNTDOWN_WEIGHT,
)
```

#### B.5 Interaction With `start_window_hours`

The existing `filter_markets_for_live_trading` uses `sports_start_window_hours`
(default 1.0h) to keep only markets starting within 1 hour. This means
`UPCOMING` (60–120 min) markets are currently **filtered out before reaching
the ranking step**.

To allow Direction B to benefit from prioritizing `UPCOMING` markets,
`sports_start_window_hours` should be extended to at least 2 hours when
Direction B is enabled. The `DISTANT` tier (> 120 min) is still deprioritized
by its low score (0.10) so the Grok budget naturally flows to closer markets.

Recommended `.env` change when enabling Direction B:

```bash
SPORTS_START_WINDOW_HOURS=2
COUNTDOWN_PRIORITY_WEIGHT=0.60
```

#### B.6 Configuration

New settings in `src/config.py`:

```python
# Direction B: Event Countdown Prioritization
countdown_priority_enabled: bool = True
countdown_priority_weight: float = 0.60  # blending weight vs. static score
countdown_imminent_minutes: float = 30.0
countdown_approaching_minutes: float = 60.0
countdown_upcoming_minutes: float = 120.0
```

All overridable via `.env` or `control_config.yaml`.

#### B.7 Interaction With Direction A (Combined Mode)

When both Direction A (pre-filter pipeline) and Direction B (event countdown)
are active, the two mechanisms operate at different layers:

```
Deep scan cycle start
       │
       ▼
Direction A: drain priority queue (anomaly-flagged markets)
       │
       ▼
Remaining slots: apply Direction B countdown ranking
       │
       ▼
Grok/Gemini enrichment
```

Direction A takes precedence for anomaly-detected markets. Direction B
governs the ordering of the remaining static candidates. This means:

- A market flagged by Tier 1 (anomaly) that is also `IMMINENT` will enter
  via Direction A's priority queue and be enriched first.
- A market with no anomaly but `IMMINENT` countdown will rank top among
  the static candidates.
- There is no double-counting — each market appears only once in the
  candidate window regardless of how many signals fired.

**Combined priority score (for Direction A's queue when both active):**

When computing the `AnomalyScore` in Direction A, inject the countdown score
as an additional bonus:

```python
# In AnomalyScorer._compute_anomaly_score():
countdown_bonus = countdown_prioritizer.score(market, now=now).score * 0.15
combined = weighted_sum + countdown_bonus
total_score = min(combined, 1.0)
```

This gives markets that are both anomalous AND approaching game time a
higher queue priority, ensuring they are enriched immediately.

#### B.8 Observability

Structured log emitted every deep scan cycle:

- `live.countdown_ranking_applied`: candidate_count, tier_distribution,
  countdown_weight
- `live.countdown_tier_skipped`: market_id, tier (when a market is filtered
  out by time window before reaching ranking)

Telegram summary addition: include top countdown tier in periodic summary:

```
[LIVE-BOT] Scan Summary
Cycles: 12 | Signals: 3
Upcoming events: 2 IMMINENT, 4 APPROACHING
```

#### B.9 Edge Cases

- **`game_start_time` is None**: score 0.0; market sorts purely on static
  `(liquidity, volume)`. Behavior identical to current.
- **`game_start_time` far in the future (> 2 hours)**: `DISTANT` score 0.10
  keeps these markets at the bottom of the ranking, effectively preserving
  current behavior for non-event markets.
- **Multiple markets in the same event**: each market (YES/NO outcome) is
  ranked independently. If two markets from the same match both score
  `IMMINENT`, both may appear in the candidate window depending on
  `scan_market_limit`.
- **All candidates are `DISTANT` or `NO_GAME_TIME`**: blended score reduces
  to a near-pure static ranking (countdown contributes ≤ 0.10). Behavior
  is functionally identical to the current sort.
- **`max_liquidity` or `max_volume` is 0**: both normalizations default to
  0.0 safely; no division by zero.
- **`sports_start_window_hours` not updated**: if operator enables Direction B
  but forgets to extend the time window, `UPCOMING` markets are never
  seen. The bot logs a warning at startup when `countdown_priority_enabled=true`
  and `sports_start_window_hours < 2.0`.

#### B.10 Testing Strategy

Unit tests:

- `CountdownPrioritizer.score()` returns correct tier for each time bucket.
- Edge case: `game_start_time=None` returns `NO_GAME_TIME` with score 0.0.
- Edge case: game already started at exactly 1/3 elapsed returns
  `LIVE_EARLY`.
- `_combined_score()` respects `COUNTDOWN_WEIGHT` and `STATIC_WEIGHT`.
- All-zero liquidity/volume handled without division by zero.

Integration test:

- Build candidate list with mixed tiers. Verify `IMMINENT` markets appear
  in top slots regardless of lower liquidity.
- Enable both Direction A and B. Inject an anomaly into an `APPROACHING`
  market. Verify it enters A's priority queue with boosted score.

Manual verification:

- Enable `countdown_priority_enabled=true`, set `SPORTS_START_WINDOW_HOURS=2`.
- Observe `live.countdown_ranking_applied` log every cycle.
- Verify `tier_distribution` includes `IMMINENT` and `APPROACHING` when
  a game is about to start.
- Verify `DISTANT` markets do not displace event markets in the candidate
  window.

#### B.11 Rollout Plan

Phase 1:

- `CountdownPrioritizer` + `CountdownPriority` model.
- Unit tests.

Phase 2:

- Integrate into `run_cycle()` candidate ranking.
- Add `countdown_priority_weight` config.
- Extend `sports_start_window_hours` to 2.0 in `.env`.

Phase 3:

- Observability (logging, Telegram summary).
- Deploy and monitor `tier_distribution` for 3–5 days.

Phase 4 (combined mode, if Direction A also implemented):

- Inject countdown bonus into `AnomalyScorer`.
- Verify combined priority in integration tests.

### Decision Log (Direction B)

#### Decision B-1

Chosen: Stateless `CountdownPrioritizer` inside `run_cycle()`.

Alternatives: Separate thread; pre-computed countdown stored in snapshot
store.

Why: Direction B needs no historical data — only `now` and
`game_start_time`. A stateless function inside the existing cycle is the
smallest possible change. No new thread, no new infrastructure.

#### Decision B-2

Chosen: Fixed tier boundaries (30 / 60 / 120 minutes), configurable via
settings.

Alternatives: Continuous decay function (e.g., exponential decay from 3h
to 0).

Why: Tier boundaries are easier to reason about operationally ("this
market is IMMINENT") and easier to tune. A smooth decay function produces
similar results but is harder to explain and debug.

#### Decision B-3

Chosen: `COUNTDOWN_WEIGHT=0.60` default.

Alternatives: 0.80 (near-pure countdown), 0.40 (balanced), 0.20
(countdown as minor tiebreaker).

Why: 0.60 ensures event proximity is the primary signal while keeping
liquidity and volume as a meaningful tiebreaker. Conservative starting
point — can be increased after observing results. Configurable without
redeployment.

#### Decision B-4

Chosen: `sports_start_window_hours` extended to 2.0 when Direction B is
enabled.

Alternatives: Add a separate `countdown_scan_window_hours` parameter.

Why: `sports_start_window_hours` already controls the time filter upstream
of the ranking step. Extending it is the simplest way to expose `UPCOMING`
markets to the ranking. A separate parameter would require two time-window
filters running simultaneously and would confuse the configuration surface.

### Risks (Direction B)

- **Grok budget on low-quality IMMINENT markets**: a market can be
  `IMMINENT` but have thin liquidity and no real signal. The static weight
  (0.40) mitigates this by preventing zero-liquidity markets from always
  winning. A `min_liquidity_for_countdown` floor should be added if this
  becomes a problem in production.
- **`sports_start_window_hours` expansion side-effects**: increasing the
  time window allows more markets into the candidate pool, potentially
  diluting quality. Monitor `live.candidate_window_selected.tradable_markets`
  after enabling.
- **Clock skew**: EC2 instance clock drift could misclassify tiers.
  NTP sync should be verified on the EC2 host (standard AWS instance
  setup; low risk in practice).

### Implementation Notes For Handoff (Direction B)

New files to create:

- `src/live_trading/countdown_prioritizer.py`

Files to modify:

- `src/live_trading/runtime.py` — replace static sort with blended sort
- `src/config.py` — new countdown settings
- `.env.example` — `COUNTDOWN_PRIORITY_WEIGHT`, `SPORTS_START_WINDOW_HOURS=2`
- `src/live_trading/anomaly_scorer.py` — countdown bonus (Phase 4, combined
  mode only)
