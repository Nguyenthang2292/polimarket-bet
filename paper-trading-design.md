# Paper Trading Mode — Design Document

**Project**: `polimarket-bet`
**Date**: 2026-03-27
**Status**: Design Complete — Ready for Implementation

---

## 1. Overview

Paper Trading Mode lets the bot run the full trading pipeline with real Polymarket data and AI signals (Grok/Gemini) but **simulates order execution** instead of sending real orders. All simulated trades are persisted to dedicated DynamoDB tables, tracked through market resolution, and used to validate martingale strategies — without financial risk.

### Goals
- Validate decision-making quality before committing real capital
- Track simulated position PnL over time (unrealized and realized)
- Test all 7 martingale strategies against real market outcomes
- Enable replay: compare strategies against the same historical outcome sequence

### Non-Goals
- Manual trade entry from GUI
- Mirroring real account balance
- Running paper mode and live mode simultaneously on the same instance
- Cross-instance comparison (paper vs real) — deferred to future

---

## 2. Architecture

### Core Principle: Pipeline Interceptor

When `PAPER_MODE=true`, a single swap happens at the execution stage. Everything upstream — ingestion, enrichment (Grok/Gemini), scoring, risk gate, decision engine — runs **identically**. Only execution is intercepted.

```
┌─────────────────────────────────────────────────────────────────┐
│                     EXISTING PIPELINE (unchanged)                │
│                                                                  │
│  Polymarket API → Ingestion → SQS → Enrichment (Grok/Gemini)   │
│       → SQS → Scoring → Risk Gate → Decision Engine → SQS      │
│                                        ↓                         │
│                              TradeDecisionEvent                  │
└─────────────────────────────────────────────────────────────────┘
                                        ↓
              ┌─────────────────────────────────────────┐
              │         PAPER_MODE fork (new)            │
              │                                          │
              │  PAPER_MODE=false → TradeExecutor        │
              │  PAPER_MODE=true  → PaperTradeExecutor   │
              │                         ↓                │
              │              paper-positions (DynamoDB)  │
              └─────────────────────────────────────────┘
                                        ↓
                             ExecutionResultEvent (same schema)
                                        ↓
                             MartingaleEngine (source="paper")
                                        ↓
                          paper-martingale-sessions (DynamoDB)

┌──────────────────────────────────────────────────────┐
│               BACKGROUND DAEMON (new)                 │
│                                                       │
│  PaperMarketResolver (5-min interval)                 │
│  ├── Price snapshot → paper-price-snapshots           │
│  └── Resolution check → close positions, calc PnL    │
└──────────────────────────────────────────────────────┘
```

---

## 3. Configuration

Add to `src/config.py` (Pydantic BaseSettings):

```python
# Paper Trading
PAPER_MODE: bool = False
PAPER_STARTING_BANKROLL: float = 1000.0        # USDC
PAPER_SNAPSHOT_INTERVAL_SEC: int = 300         # 5 minutes
PAPER_DATA_TTL_DAYS: int = 90                  # DynamoDB TTL
```

Add to `.env.example`:
```
PAPER_MODE=false
PAPER_STARTING_BANKROLL=1000.0
PAPER_SNAPSHOT_INTERVAL_SEC=300
PAPER_DATA_TTL_DAYS=90
```

Toggle also exposed in GUI CTRL panel (see Section 7).

---

## 4. Database Schema

### 4.1 Table: `polymarket-bot-paper-positions`

Tracks each simulated trade from entry to resolution.

| Field | Type | Description |
|-------|------|-------------|
| `pk` | str | `PAPER#{market_id}` |
| `sk` | str | `POS#{position_id}` |
| `position_id` | str | UUID |
| `session_id` | str | Links to paper-sessions |
| `market_id` | str | Polymarket market ID |
| `condition_id` | str | Polymarket condition ID |
| `question` | str | Market question text |
| `sport` | str | Sport category |
| `side` | str | `YES` or `NO` |
| `entry_price` | float | Price at time of entry (0.0–1.0) |
| `stake_usdc` | float | Amount wagered |
| `shares` | float | `stake / entry_price` |
| `state` | str | `OPEN` / `CLOSED` / `RESOLVED` |
| `current_price` | float | Latest price from snapshot |
| `unrealized_pnl` | float | Updated each snapshot cycle |
| `exit_price` | float | Price at close (null if open) |
| `pnl_realized` | float | Final PnL (null if open) |
| `resolve_outcome` | str | `WIN` / `LOSS` / `PUSH` (null if open) |
| `resolve_result` | str | Actual market resolution (e.g., `YES`) |
| `decision_id` | str | Source TradeDecision ID |
| `edge_score` | float | Scoring engine edge at entry |
| `final_confidence` | float | Confidence at entry |
| `implied_prob_market` | float | Market probability at entry |
| `implied_prob_grok` | float | Grok probability at entry |
| `opened_at` | datetime | UTC timestamp of entry |
| `closed_at` | datetime | UTC timestamp of close (null if open) |
| `resolved_at` | datetime | UTC timestamp of resolution (null if open) |
| `ttl` | int | Unix epoch: `opened_at + 90 days` |

**Indexes**:
- GSI: `session_id` (to query all positions per session)
- GSI: `state` (to query all OPEN positions for resolver)

---

### 4.2 Table: `polymarket-bot-paper-price-snapshots`

Stores price history for unrealized PnL tracking.

| Field | Type | Description |
|-------|------|-------------|
| `pk` | str | `PAPER#{market_id}` |
| `sk` | str | `SNAP#{iso_timestamp}` |
| `market_id` | str | Polymarket market ID |
| `yes_price` | float | Best ask for YES token |
| `no_price` | float | Best ask for NO token |
| `mid_price` | float | `(best_bid + best_ask) / 2` |
| `liquidity` | float | Current market liquidity |
| `snapshot_at` | datetime | UTC timestamp |
| `ttl` | int | Unix epoch: `snapshot_at + 90 days` |

---

### 4.3 Table: `polymarket-bot-paper-sessions`

Tracks aggregate state of a paper trading session.

| Field | Type | Description |
|-------|------|-------------|
| `pk` | str | `SESSION#{session_id}` |
| `sk` | str | `META` |
| `session_id` | str | UUID |
| `name` | str | Optional user label (e.g., "Test Run 1") |
| `starting_bankroll` | float | Initial USDC |
| `current_bankroll` | float | Updated after each trade |
| `allocated_usdc` | float | Staked in open positions |
| `available_usdc` | float | `current_bankroll - allocated_usdc` |
| `total_trades` | int | Closed trade count |
| `wins` | int | Profitable closed trades |
| `losses` | int | Unprofitable closed trades |
| `total_pnl` | float | Sum of all realized PnL |
| `win_rate` | float | `wins / total_trades` |
| `profit_factor` | float | `gross_profit / gross_loss` |
| `sharpe_ratio` | float | Rolling Sharpe (recalculated on each close) |
| `max_drawdown` | float | Maximum bankroll drawdown |
| `bankroll_history` | list[float] | Bankroll snapshots for equity curve |
| `status` | str | `ACTIVE` / `ARCHIVED` |
| `started_at` | datetime | UTC |
| `last_updated_at` | datetime | UTC |
| `ttl` | int | Unix epoch: `started_at + 90 days` |

**Note**: Existing `martingale_sessions` and `martingale_events` tables are reused with a `source: "paper"` field added to distinguish paper entries.

---

## 5. New Modules

All new code lives inside `src/paper_trading/`:

```
src/paper_trading/
├── __init__.py
├── harness.py          # (existing — to be refactored/replaced)
├── executor.py         # PaperTradeExecutor
├── resolver.py         # PaperMarketResolver (background daemon)
├── session.py          # PaperSessionManager
├── replay.py           # MartingaleReplayEngine
├── models.py           # Pydantic models for paper trading tables
└── repository.py       # DynamoDB read/write for all paper tables
```

---

### 5.1 `executor.py` — PaperTradeExecutor

Implements the same interface as `TradeExecutor`. Swap-in when `PAPER_MODE=true`.

**Inputs**: `TradeDecisionEvent` + current market quote
**Outputs**: `ExecutionResultEvent` (same schema as real executor)

**Logic**:
1. Calculate `shares = stake_usdc / entry_price`
2. Check available bankroll — reject if insufficient
3. Write `PaperPosition` record to DynamoDB (state=`OPEN`)
4. Deduct stake from session bankroll
5. Return `ExecutionResultEvent` with `status="FILLED"` and paper order metadata

**Key distinction**: Returns a valid `ExecutionResultEvent` so the downstream `MartingaleEngine` operates normally without any changes.

---

### 5.2 `resolver.py` — PaperMarketResolver

Background daemon thread. Runs every `PAPER_SNAPSHOT_INTERVAL_SEC` (default 300s = 5 min).

**Job 1 — Price Snapshots**:
1. Query all `OPEN` paper positions
2. Fetch current market quotes from Polymarket Gamma API (reuses `PolymarketClient`)
3. Write `PriceSnapshot` record to `paper-price-snapshots`
4. Update `current_price` and `unrealized_pnl` on each open position
5. Publish `PAPER_DATA_UPDATED` event to `AppEventBus`

**Job 2 — Resolution Check**:
1. Query all `OPEN` paper positions
2. For each unique `market_id`, fetch market state from Polymarket API
3. If `resolved=true` and `resolution` is set:
   - Determine actual outcome: YES=1.0 / NO=0.0
   - Calculate `exit_price` based on side and outcome
   - Calculate `pnl_realized = (shares × exit_price) - stake_usdc`
   - Update position: state=`RESOLVED`, fill in all result fields
   - Update session: bankroll += proceeds, update win/loss counts
   - Recalculate aggregate metrics (win_rate, profit_factor, Sharpe, max_drawdown)
   - Update `bankroll_history` list
   - Publish `PAPER_RESOLVED` event to `AppEventBus` (triggers GUI notification)

**Startup**: Resolver is instantiated and `.start()` called in `src/gui/__main__.py` when `PAPER_MODE=true`.

---

### 5.3 `session.py` — PaperSessionManager

Manages session lifecycle and bankroll state.

**On app startup** (when `PAPER_MODE=true`):
1. Query DynamoDB for active session (`status=ACTIVE`)
2. If found: load session + reconstruct all `OPEN` positions in memory
3. If not found: create new session with `PAPER_STARTING_BANKROLL`

**Methods**:
- `get_active_session()` → current session data
- `create_new_session(name, starting_bankroll)` → archives current, creates fresh
- `deduct_stake(stake_usdc)` → updates bankroll on new position entry
- `record_resolution(pnl_realized, win)` → updates aggregate metrics
- `update_metrics()` → recalculates Sharpe, profit_factor, max_drawdown

**Sharpe Ratio calculation** (simplified, rolling):
```python
daily_returns = [bankroll_history[i+1]/bankroll_history[i] - 1 for i in range(len-1)]
sharpe = mean(daily_returns) / std(daily_returns) * sqrt(252)  # annualized
```

---

### 5.4 `replay.py` — MartingaleReplayEngine

On-demand strategy comparison engine.

**Input**: date range (from_dt, to_dt) → queries closed paper positions in that range
**Output**: comparison table across all 7 strategies

**Logic**:
1. Load all `RESOLVED` positions in date range (ordered by `opened_at`)
2. Extract outcome sequence: `[(stake, WIN/LOSS), ...]`
3. For each of the 7 strategies (`CLASSIC`, `ANTI`, `FIBONACCI`, `DALEMBERT`, `PAROLI`, `OSCARS_GRIND`, `LABOUCHERE`):
   - Instantiate strategy with same `base_stake` and `max_steps`
   - Replay each outcome through the strategy engine
   - Track: `total_pnl`, `max_drawdown`, `max_consecutive_losses`, `bankroll_curve`
4. Return `ReplayResult` list for GUI table rendering

**Reuses**: existing `src/martingale/strategies/` — no changes needed to martingale code.

---

### 5.5 `repository.py` — PaperRepository

All DynamoDB operations for paper trading tables. Follows the same pattern as `src/db/engine.py`.

**Methods**:
- `save_position(position)` / `get_position(position_id)` / `list_open_positions()`
- `save_price_snapshot(snapshot)` / `get_price_history(market_id, from_dt, to_dt)`
- `save_session(session)` / `get_active_session()` / `archive_session(session_id)`
- `list_closed_positions(from_dt, to_dt)` → used by replay engine

---

### 5.6 `models.py` — Pydantic Models

```python
class PaperPositionState(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    RESOLVED = "RESOLVED"

class PaperResolveOutcome(str, Enum):
    WIN = "WIN"
    LOSS = "LOSS"
    PUSH = "PUSH"

class PaperPosition(BaseModel): ...      # maps to paper-positions table
class PaperPriceSnapshot(BaseModel): ... # maps to paper-price-snapshots table
class PaperSession(BaseModel): ...       # maps to paper-sessions table
class ReplayResult(BaseModel): ...       # per-strategy replay output
```

---

## 6. Pipeline Integration Changes

### `src/execution/worker.py`

```python
if settings.paper_mode:
    executor = PaperTradeExecutor(session_manager=paper_session_manager)
else:
    executor = TradeExecutor(clob_client=clob_client, order_builder=order_builder)
```

### `src/martingale/engine.py`

Add `source: str = "live"` field to `MartingaleSession` and `MartingaleEvent` writes.
When called from `PaperTradeExecutor`, pass `source="paper"`.

### `src/gui/__main__.py`

```python
if settings.paper_mode:
    paper_session_manager = PaperSessionManager(repository=paper_repo)
    paper_session_manager.load_or_create()

    paper_resolver = PaperMarketResolver(
        session_manager=paper_session_manager,
        polymarket_client=polymarket_client,
        repository=paper_repo,
        event_bus=app_event_bus,
        interval_sec=settings.paper_snapshot_interval_sec,
    )
    paper_resolver.start()
```

### `src/gui/poller.py`

Add paper-mode branch to `BackgroundPoller._poll()`:
```python
if settings.paper_mode:
    session = self.paper_repo.get_active_session()
    open_positions = self.paper_repo.list_open_positions()
    self.event_bus.publish("PAPER_DATA_UPDATED", {
        "session": session,
        "open_positions": open_positions,
    })
```

### `src/db/seed.py`

Add creation of the 3 new paper trading tables:
- `polymarket-bot-paper-positions`
- `polymarket-bot-paper-price-snapshots`
- `polymarket-bot-paper-sessions`

---

## 7. GUI — PAPER Tab

**File**: `src/gui/panels/paper.py`
**Added to**: `src/gui/app.py` sidebar alongside CTRL / AWS / PIPE / LOGS / POS

### Layout

```
┌─────────────────────────────────────────────────────────────────┐
│  PAPER TRADING                          [New Session] [Export CSV]│
├─────────────────────────────────────────────────────────────────┤
│  Session Info                                                     │
│  Starting: 1,000.00 USDC │ Current: 1,045.20 USDC               │
│  Trades: 23 │ Wins: 14 │ Losses: 9 │ Win Rate: 60.8%            │
│  Total PnL: +45.20 USDC │ Profit Factor: 1.82 │ Sharpe: 1.34   │
│  Max Drawdown: -8.20% │ Started: 2026-03-20 08:00 UTC           │
├─────────────────────────────────────────────────────────────────┤
│  Open Positions                                                   │
│  Market       │ Side │ Entry │ Stake │ Current │ Unreal PnL │ Age│
│  ABC123...    │ YES  │ 0.62  │ 50.00 │ 0.68    │ +4.84      │ 2d │
│  DEF456...    │ NO   │ 0.35  │ 30.00 │ 0.31    │ -3.43      │ 1d │
├─────────────────────────────────────────────────────────────────┤
│  Closed Positions                                   (scrollable)  │
│  Market       │ Side │ Entry │ Exit │ PnL    │ Outcome │ Duration│
│  GHI789...    │ YES  │ 0.55  │ 1.00 │ +40.91 │ WIN     │ 5d 2h  │
│  MNO345...    │ YES  │ 0.70  │ 0.00 │ -50.00 │ LOSS    │ 4d 1h  │
├─────────────────────────────────────────────────────────────────┤
│  Martingale Strategy Replay                                       │
│  From: [2026-03-01] To: [2026-03-27]  [Run Replay]              │
│                                                                   │
│  Strategy      │ Total PnL │ Max DD │ Win Rate │ Max Consec Loss │
│  CLASSIC       │ +120.50   │ -8.0%  │ 60.8%    │ 4              │
│  ANTI          │  +45.20   │ -3.1%  │ 60.8%    │ 4              │
│  FIBONACCI     │  +95.80   │ -6.5%  │ 60.8%    │ 4              │
│  DALEMBERT     │  +78.30   │ -5.0%  │ 60.8%    │ 4              │
│  PAROLI        │ +135.10   │ -9.2%  │ 60.8%    │ 4              │
│  OSCARS_GRIND  │  +88.40   │ -4.5%  │ 60.8%    │ 4              │
│  LABOUCHERE    │ +102.60   │ -7.1%  │ 60.8%    │ 4              │
└─────────────────────────────────────────────────────────────────┘
```

### GUI Events

| Event Name | Published by | Consumed by |
|------------|-------------|-------------|
| `PAPER_DATA_UPDATED` | `BackgroundPoller` | PAPER tab (refresh tables) |
| `PAPER_RESOLVED` | `PaperMarketResolver` | PAPER tab (highlight resolved row), LOGS tab |

### New Session Button
- Archives current session in DynamoDB (`status=ARCHIVED`)
- Prompts for new bankroll amount (default: `PAPER_STARTING_BANKROLL`)
- Creates new session record, resets GUI state

### Export CSV Button
- Exports all closed positions for current session to CSV
- File: `paper_trading_export_{session_id}_{date}.csv`
- Columns: market_id, question, side, entry_price, exit_price, stake, pnl_realized, outcome, opened_at, resolved_at, duration

---

## 8. Additional Features

### 8.1 Performance Metrics

Calculated and stored in `PaperSession`, updated after each position closes:

| Metric | Formula |
|--------|---------|
| **Win Rate** | `wins / total_trades` |
| **Profit Factor** | `sum(winning_pnl) / abs(sum(losing_pnl))` |
| **Sharpe Ratio** | `mean(daily_returns) / std(daily_returns) × √252` |
| **Max Drawdown** | `max((peak - trough) / peak)` over bankroll_history |
| **Avg Win** | `sum(winning_pnl) / wins` |
| **Avg Loss** | `sum(losing_pnl) / losses` |

### 8.2 Resolution Alert

When `PaperMarketResolver` detects a resolution:
1. Log structured event: `"paper_position_resolved" | market_id | pnl | outcome`
2. Publish `PAPER_RESOLVED` to `AppEventBus`
3. PAPER tab: row changes colour (green = WIN, red = LOSS) for 10 seconds
4. LOGS tab: shows resolution line (reuses existing log display)

### 8.3 CSV Export

Triggered by "Export CSV" button in PAPER tab.
- Queries `PaperRepository.list_closed_positions(session_id=current)`
- Writes to local file using Python `csv` module
- Saves to project root `/exports/` directory (created on first export)
- Shows success message in LOGS tab

### 8.4 Session Management

**New Session flow**:
1. Current session status → `ARCHIVED` in DynamoDB
2. `bankroll_history`, all metrics preserved for replay
3. New session created with fresh bankroll
4. All open positions from old session remain in DynamoDB (they still resolve independently, but are no longer displayed in the active GUI session)

**App restart recovery**:
1. `PaperSessionManager.load_or_create()` queries for `status=ACTIVE` session
2. Loads session metadata + all `OPEN` positions
3. GUI populates with persisted state
4. `PaperMarketResolver` resumes monitoring from last snapshot

---

## 9. File Change Summary

### New Files
| File | Purpose |
|------|---------|
| `src/paper_trading/models.py` | Pydantic models |
| `src/paper_trading/repository.py` | DynamoDB operations |
| `src/paper_trading/executor.py` | Simulated order execution |
| `src/paper_trading/resolver.py` | Background price/resolution daemon |
| `src/paper_trading/session.py` | Session lifecycle + metrics |
| `src/paper_trading/replay.py` | Martingale strategy replay |
| `src/gui/panels/paper.py` | PAPER tab GUI panel |

### Modified Files
| File | Change |
|------|--------|
| `src/config.py` | Add 4 paper trading settings |
| `.env.example` | Add paper trading env vars |
| `src/execution/worker.py` | Swap executor based on `PAPER_MODE` |
| `src/martingale/engine.py` | Add `source` field to session/event writes |
| `src/gui/__main__.py` | Init session manager + resolver on startup |
| `src/gui/app.py` | Register PAPER tab in sidebar |
| `src/gui/poller.py` | Add paper data polling branch |
| `src/db/seed.py` | Create 3 new DynamoDB tables |

### Untouched Files
Everything else — ingestion, enrichment, scoring, risk gate, decision engine, CLOB client, all existing GUI panels, all existing martingale strategies.

---

## 10. Decision Log

| # | Decision | Alternatives | Reason |
|---|----------|-------------|--------|
| 1 | **DynamoDB** for storage | SQLite, both | Consistent with existing stack, no new infrastructure |
| 2 | **Automatic pipeline-driven** trades | Manual entry, both | Paper mode must mirror real behavior exactly |
| 3 | **Polling + price snapshots** every 5 min | Manual resolve, polling only | Richest dataset for unrealized PnL and martingale analysis |
| 4 | **Fixed bankroll** input by user | Mirror real account, env only | Simple, independent from real account |
| 5 | **Pipeline interceptor** architecture | Dual-write, separate instance | Minimal changes, clean toggle, YAGNI |
| 6 | **Live martingale + replay** both | Live only, replay only | Live validates real-time; replay compares strategies post-hoc |
| 7 | **Dedicated PAPER tab** | Mode switch, both | Clean separation; existing tabs unaffected |
| 8 | **5-min snapshot interval** | 2s, 30–60s | Sufficient for analysis, minimal DynamoDB cost |
| 9 | **90-day TTL** | Forever, shorter | Reasonable retention with auto-cleanup |
| 10 | **Features 1–4 in scope** (metrics, alerts, CSV, session reset) | All 5 | Practical value; paper vs real comparison deferred |
| 11 | **Reuse existing martingale tables** with `source` field | New separate tables | Avoids duplication; `source` field cleanly separates data |

---

## 11. Implementation Order (Suggested)

1. `src/paper_trading/models.py` — data models first
2. `src/paper_trading/repository.py` + `src/db/seed.py` — storage layer
3. `src/config.py` + `.env.example` — config
4. `src/paper_trading/session.py` — session management
5. `src/paper_trading/executor.py` — core execution interceptor
6. `src/execution/worker.py` — wire up executor swap
7. `src/paper_trading/resolver.py` — background daemon
8. `src/gui/__main__.py` + `src/gui/poller.py` — startup + polling
9. `src/gui/panels/paper.py` + `src/gui/app.py` — GUI tab
10. `src/paper_trading/replay.py` — martingale replay engine
11. CSV export + Session reset features
12. Tests

---

*Document generated from brainstorming session on 2026-03-27.*
