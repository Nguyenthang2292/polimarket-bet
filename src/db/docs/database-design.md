# Database Design — PoliMarket Bet

## Overview

The system uses **AWS DynamoDB** as the primary data store and **AWS SQS** as the messaging backbone for an event-driven trading pipeline. All tables share a consistent composite key schema and use on-demand (PAY_PER_REQUEST) billing.

---

## DynamoDB

### Key Schema Convention

Every table uses the same physical key structure:

| Attribute | DynamoDB Type | Role |
|-----------|--------------|------|
| `pk` | String (S) | Partition key (HASH) |
| `sk` | String (S) | Sort key (RANGE) |

Billing mode: `PAY_PER_REQUEST` — no capacity provisioning required.

### Physical Table Names

Tables are named at runtime using the pattern:

```
{DYNAMODB_TABLE_PREFIX}-{logical_name_with_dashes}
```

Default prefix: `polymarket-bot`

| Logical name | Physical name (default) |
|---|---|
| `market_snapshots` | `polymarket-bot-market-snapshots` |
| `external_signals` | `polymarket-bot-external-signals` |
| `opportunities` | `polymarket-bot-opportunities` |
| `risk_profile_configs` | `polymarket-bot-risk-profile-configs` |
| `trade_decisions` | `polymarket-bot-trade-decisions` |
| `positions` | `polymarket-bot-positions` |

---

### Tables

#### `market_snapshots`

Raw point-in-time snapshot of a Polymarket market pulled by the ingestion worker.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | String (UUID) | Yes | Primary identifier |
| `market_id` | String | Yes | Polymarket market ID |
| `condition_id` | String | Yes | On-chain condition ID |
| `token_yes` | String | Yes | YES outcome token address |
| `token_no` | String | Yes | NO outcome token address |
| `sport` | String | Yes | Sport / event category |
| `spread` | Float | Yes | Ask–bid spread at snapshot time |
| `liquidity` | Float | Yes | Available liquidity (USDC) |
| `volume` | Float | Yes | Trading volume (USDC) |
| `resolve_time` | DateTime (ISO-8601) | Yes | Scheduled market resolution |
| `raw_payload` | String | No | Serialised raw API response |
| `created_at` | DateTime (ISO-8601) | Yes | UTC timestamp (auto) |

**Key pattern**
```
pk = "SNAPSHOT#{market_id}"
sk = "{created_at ISO}#{id}"
```

---

#### `external_signals`

Enriched AI signal produced by the Grok / Gemini analysis step.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | String (UUID) | Yes | Primary identifier |
| `market_id` | String | Yes | Polymarket market ID |
| `grok_status` | Enum | Yes | `success` \| `timeout` \| `error` |
| `agreement_ratio` | Float [0,1] | No | Fraction of sources that agree |
| `confidence_score` | Float [0,1] | No | Model confidence |
| `source_quality` | Float [0,1] | No | Quality score of retrieved sources |
| `raw_payload_ref` | String | No | Reference key to raw analysis blob |
| `created_at` | DateTime (ISO-8601) | Yes | UTC timestamp (auto) |

**Key pattern**
```
pk = "SIGNAL#{market_id}"
sk = "{created_at ISO}#{id}"
```

---

#### `opportunities`

Scored trading opportunity derived by comparing market implied probability with AI estimate.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | String (UUID) | Yes | Primary identifier |
| `market_id` | String | Yes | Polymarket market ID |
| `side` | String | Yes | `YES` or `NO` |
| `implied_prob_market` | Float | Yes | Market's implied probability |
| `implied_prob_grok` | Float | Yes | AI-estimated probability |
| `edge_score` | Float | Yes | `implied_prob_grok − implied_prob_market` |
| `final_confidence` | Float | Yes | Combined confidence score |
| `rank` | Integer | No | Rank within a scored batch |
| `created_at` | DateTime (ISO-8601) | Yes | UTC timestamp (auto) |

**Key pattern**
```
pk = "OPP#{market_id}"
sk = "{created_at ISO}#{id}"
```

---

#### `risk_profile_configs`

Static configuration for the three trading risk profiles. Pre-seeded at startup; uses a conditional write to avoid overwriting existing records.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | String (UUID) | Yes | Primary identifier |
| `name` | String | Yes | `light` \| `balanced` \| `aggressive` |
| `max_loss_day_pct` | Decimal | Yes | Maximum daily drawdown (%) |
| `max_stake_trade_pct` | Decimal | Yes | Maximum stake per trade (%) |
| `max_open_positions` | Integer | Yes | Maximum concurrent open positions |
| `kelly_fraction` | Decimal | Yes | Fraction of Kelly criterion to apply |
| `kelly_cap_pct` | Decimal | Yes | Hard cap on Kelly stake (%) |

**Key pattern** (fixed — all profiles share one partition)
```
pk = "RISK_PROFILE"
sk = {name}          # e.g. "light", "balanced", "aggressive"
```

**Seeded values**

| Profile | max_loss_day | max_stake_trade | max_open | kelly_fraction | kelly_cap |
|---|---|---|---|---|---|
| `light` | 2 % | 1 % | 3 | 0.25 | 2 % |
| `balanced` | 5 % | 3 % | 7 | 0.50 | 5 % |
| `aggressive` | 10 % | 7 % | 15 | 0.75 | 10 % |

---

#### `trade_decisions`

Record of every decision (ENTER / SKIP / EXIT) emitted by the decision engine.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | String (UUID) | Yes | Primary identifier |
| `market_id` | String | Yes | Polymarket market ID |
| `action` | Enum | Yes | `ENTER` \| `SKIP` \| `EXIT` |
| `reasons` | List[String] | Yes | Human-readable rationale |
| `profile` | String | Yes | Risk profile used |
| `sizing_mode` | String | Yes | `percent` or `kelly` |
| `stake_usdc` | Float | No | Computed stake amount (USDC) |
| `created_at` | DateTime (ISO-8601) | Yes | UTC timestamp (auto) |

**Key pattern**
```
pk = "DECISION#{market_id}"
sk = "{created_at ISO}#{id}"
```

---

#### `positions`

Lifecycle record for an open or closed trading position.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | String (UUID) | Yes | Primary identifier |
| `order_id` | String | No | Exchange order ID (set after fill) |
| `market_id` | String | Yes | Polymarket market ID |
| `entry_price` | Float | Yes | Fill price at entry |
| `size` | Float | Yes | Position size (shares) |
| `pnl_unrealized` | Float | Yes | Current unrealized PnL (default 0) |
| `state` | Enum | Yes | `PENDING` \| `OPEN` \| `CLOSED` |
| `exit_reason` | String | No | Reason for closing the position |
| `opened_at` | DateTime (ISO-8601) | Yes | UTC timestamp (auto) |
| `closed_at` | DateTime (ISO-8601) | No | Set when state → CLOSED |

**Key pattern**
```
pk = "POSITION#{market_id}"
sk = "{opened_at ISO}#{id}"
```

---

## SQS Messaging

The pipeline is fully decoupled via four SQS queues. Messages are serialised as JSON using Pydantic's `model_dump_json()`.

```
Ingestion ──► [market-candidates] ──► Enrichment ──► [enriched-signals] ──► Decision
                                                                                │
                                                                    [trade-decisions]
                                                                                │
                                                                          Execution
                                                                                │
                                                                  [execution-results]
```

### Queue Summary

| Config key | Direction | Producer | Consumer |
|---|---|---|---|
| `SQS_MARKET_CANDIDATES_URL` | → | Ingestion worker | Enrichment worker |
| `SQS_ENRICHED_SIGNALS_URL` | → | Enrichment worker | Decision engine |
| `SQS_TRADE_DECISIONS_URL` | → | Decision engine | Execution worker |
| `SQS_EXECUTION_RESULTS_URL` | → | Execution worker | Monitoring / audit |

Consumer settings: long-polling with `WaitTimeSeconds=20`, batch of up to 10 messages.

---

### Event Schemas

#### `MarketCandidateEvent`

Published when the ingestion worker identifies a candidate market.

```python
event_id:       str          # UUID (auto)
market_id:      str
condition_id:   str
token_yes:      str
token_no:       str
sport:          str
spread:         float
liquidity:      float
volume:         float
resolve_time:   datetime     # ISO-8601 UTC
implied_prob_yes: float
created_at:     datetime     # ISO-8601 UTC (auto)
```

#### `EnrichedSignalEvent`

Published after Grok / Gemini analysis completes (or fails).

```python
event_id:          str                              # UUID (auto)
market_id:         str
grok_status:       "success" | "timeout" | "error"
agreement_ratio:   float | None                     # validated [0, 1]
confidence_score:  float | None                     # validated [0, 1]
source_quality:    float | None                     # validated [0, 1]
grok_model:        str | None
raw_analysis:      str | None
raw_payload_ref:   str | None
created_at:        datetime                         # ISO-8601 UTC (auto)
```

#### `TradeDecisionEvent`

Published by the decision engine for every evaluated opportunity.

```python
event_id:     str                        # UUID (auto)
market_id:    str
action:       "ENTER" | "SKIP" | "EXIT"
side:         "YES" | "NO" | None
stake_usdc:   float | None
profile:      str
sizing_mode:  str
reasons:      list[str]
created_at:   datetime                   # ISO-8601 UTC (auto)
```

#### `ExecutionResultEvent`

Published by the execution worker after attempting to fill an order.

```python
event_id:      str           # UUID (auto)
market_id:     str
order_id:      str | None
success:       bool
fill_price:    float | None
fill_size:     float | None
error_message: str | None
created_at:    datetime      # ISO-8601 UTC (auto)
```

---

## Configuration Reference

All values are read from environment variables (`.env` file):

```dotenv
# DynamoDB
AWS_REGION=ap-southeast-1
DYNAMODB_TABLE_PREFIX=polymarket-bot
DYNAMODB_ENDPOINT_URL=           # empty = AWS; set to http://localhost:8000 for local

# SQS
SQS_MARKET_CANDIDATES_URL=
SQS_ENRICHED_SIGNALS_URL=
SQS_TRADE_DECISIONS_URL=
SQS_EXECUTION_RESULTS_URL=
```

---

## Design Decisions

| Decision | Rationale |
|---|---|
| Single composite key (`pk` / `sk`) on all tables | Uniform schema simplifies `ensure_tables_exist` provisioning loop; no GSIs needed for current access patterns |
| PAY_PER_REQUEST billing | Workload is bursty and unpredictable; avoids over-provisioning |
| UUID primary keys | Globally unique, sortable by prefix pattern, no hot-partition risk |
| Pydantic models for all entities | Type-safe serialisation/deserialisation; validators enforce domain invariants (e.g. unit-interval scores) |
| SQS long-polling (20 s) | Reduces empty-receive calls; maximum batch size of 10 keeps per-message processing latency low |
| Conditional write for seed data | `attribute_not_exists(pk)` guard makes seeding idempotent — safe to run on every cold start |
| `strategy_state: dict` for martingale auxiliary state | Avoids sparse columns anti-pattern; each strategy owns its own keys inside the blob without schema changes |
| Global martingale session scope | Single active session per account simplifies state machine; per-sport/per-market scope deferred to future versions |
| Separate `martingale_sessions` and `martingale_events` tables | Sessions have mutable lifecycle state; events are immutable audit log — different access patterns warrant separate tables |

---

## Martingale System

### Overview

The martingale system is an optional position-sizing layer that activates when a loss is detected and adjusts subsequent stake sizes according to a configured strategy. It operates globally across the account (one active session at a time).

**Activation:** A closed position with `realized_pnl < 0` and no active session → new session created.

**Reset:** `sum(realized_pnl in session) >= 0` → session marked `COMPLETED`, step counter reset to 0.

**Safety caps (two independent layers):**
- `max_steps`: stake stops increasing beyond this step (held at last computed value)
- `max_exposure_pct`: stake is clamped to `bankroll × max_exposure_pct / 100`

---

### Supported Strategies

| Strategy | Stake formula | Step on loss | Step on win |
|----------|--------------|--------------|-------------|
| `CLASSIC` | `base × 2^step` | `step + 1` | `0` |
| `ANTI` | `base × 2^step` | `0` | `step + 1` |
| `DALEMBERT` | `base × (1 + step)` | `step + 1` | `max(0, step − 1)` |
| `FIBONACCI` | `base × fib[step]` | `step + 1` | `max(0, step − 2)` |
| `LABOUCHERE` | `sequence[0] + sequence[-1]` | append stake to sequence | remove head + tail |
| `PAROLI` | `base × 2^step` (max step 3) | `0` | `min(step+1, 3)` → `0` at step 3 |
| `OSCARS_GRIND` | `base × (1 + step)`, clamped to target | keep step | `step + 1` if below target |
| `AUTO` | delegates to `auto_selector` | — | — |

`AUTO` selects a concrete strategy at session start based on `confidence_score`, `liquidity`, `spread`, `current_step`, `drawdown_pct`, and `win_streak`.

---

### Table: `martingale_sessions`

One row per martingale session (activation → reset).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `session_id` | String (UUID) | Yes | Primary identifier |
| `strategy` | Enum | Yes | Configured strategy (may be `AUTO`) |
| `resolved_strategy` | Enum | No | Actual strategy used when `strategy=AUTO` |
| `status` | Enum | Yes | `ACTIVE` \| `COMPLETED` \| `ABANDONED` |
| `step` | Integer | Yes | Current step (0 = base stake) |
| `base_stake` | Float | Yes | Base stake at session start (from PositionSizer) |
| `current_stake` | Float | Yes | Stake to apply on next trade |
| `accumulated_pnl` | Float | Yes | Running sum of realized PnL in this session |
| `max_steps` | Integer | Yes | Safety cap — maximum step count |
| `max_exposure_pct` | Float | Yes | Safety cap — maximum stake as % of bankroll |
| `profile` | String | Yes | Risk profile active at session start |
| `strategy_state` | Map (JSON) | Yes | Strategy-specific auxiliary state (see below) |
| `trigger_position_id` | String | Yes | ID of the loss position that triggered the session |
| `started_at` | DateTime (ISO-8601) | Yes | UTC timestamp when session started |
| `completed_at` | DateTime (ISO-8601) | No | UTC timestamp when session reset |

**`strategy_state` schema by strategy:**

```
CLASSIC / DALEMBERT / FIBONACCI  →  {}
ANTI / PAROLI                    →  {"win_streak": <int>}
LABOUCHERE                       →  {"sequence": [<float>, ...]}
OSCARS_GRIND                     →  {"session_profit": <float>, "target_profit": <float>}
AUTO                             →  {<resolved strategy's state>}
```

**Key pattern:**
```
pk = "MARTINGALE_SESSION#GLOBAL"
sk = "{started_at ISO}#{session_id}"
```

Query active session: scan partition `MARTINGALE_SESSION#GLOBAL`, filter `status = ACTIVE`, take latest by `sk`.

---

### Table: `martingale_events`

Immutable audit log. One row per state transition.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_id` | String (UUID) | Yes | Primary identifier |
| `session_id` | String | Yes | FK → martingale_sessions |
| `event_type` | Enum | Yes | `SESSION_STARTED` \| `STEP_ADVANCED` \| `STEP_HELD` \| `SESSION_RESET` \| `CAP_HIT` \| `SESSION_ABANDONED` |
| `position_id` | String | Yes | Closed position that triggered this event |
| `realized_pnl` | Float | Yes | PnL of the triggering position |
| `accumulated_pnl` | Float | Yes | Running session PnL after this event |
| `step_before` | Integer | Yes | Step before transition |
| `step_after` | Integer | Yes | Step after transition |
| `stake_before` | Float | Yes | Stake before transition |
| `stake_after` | Float | Yes | Stake after transition |
| `cap_hit` | Boolean | Yes | True if safety cap was applied |
| `cap_reason` | String | No | `max_steps` \| `max_exposure` |
| `created_at` | DateTime (ISO-8601) | Yes | UTC timestamp |

**Key pattern:**
```
pk = "MARTINGALE_EVENT#{session_id}"
sk = "{created_at ISO}#{event_id}"
```

---

### Physical table names (additions)

| Logical name | Physical name (default) |
|---|---|
| `martingale_sessions` | `polymarket-bot-martingale-sessions` |
| `martingale_events` | `polymarket-bot-martingale-events` |

---

### Auto-Select Thresholds (configurable per risk profile)

| Threshold | Default | Effect |
|-----------|---------|--------|
| `high_confidence` | 0.80 | Above → prefer CLASSIC |
| `min_liquidity` | 100,000 USDC | Below → avoid CLASSIC |
| `wide_spread` | 0.05 | Above → prefer DALEMBERT |
| `deep_drawdown` | 0.07 (7%) | Above + deep step → prefer FIBONACCI |
| `min_win_streak` | 3 | Above → prefer PAROLI |
| `deep_step` | 4 | Above + deep drawdown → prefer FIBONACCI |
