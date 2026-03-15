# Local Dashboard UI — Design Spec

**Date:** 2026-03-15
**Status:** Approved
**Scope:** Local developer dashboard for controlling, testing, and monitoring the Polymarket auto-betting bot

---

## 1. Goals

| Goal | Description |
|------|-------------|
| Control | Kill switch, circuit breaker reset, risk profile switching, dry run toggle, martingale on/off + strategy selection |
| Testing | Run individual pipeline stages (ingestion, enrichment, scoring, risk gate) locally and inspect output |
| AWS Monitoring | Real-time view of SQS queue depths, ECS task status, CloudWatch metrics, DynamoDB records |

All three goals are equally important and must be supported from day one.

---

## 2. Tech Stack

| Decision | Choice | Rationale |
|----------|--------|-----------|
| UI framework | **Dear PyGui** | GPU-rendered, dark mode by default, developer-tool aesthetic, no extra web server needed |
| Language | Python (matches existing codebase) | Direct import of `src.*` modules without subprocess overhead |
| AWS access | boto3 (direct) | Same credentials as production — no adapter layer needed |
| DB access | DynamoDB via boto3 | Read positions, sessions, decisions, signals directly |
| Entry point | `python -m src.gui` / `uv run python -m src.gui` | Consistent with existing project tooling |

---

## 3. Architecture — MVC + Event Bus

Three fully decoupled layers. Adding a new panel only requires creating a new View module and subscribing to existing events.

```
┌─────────────────────────────────────────────────────────────┐
│  MODEL LAYER                                                 │
│  DynamoReader │ AWSReader │ LogCapture │ ControlProxy        │
└──────────────────────────┬──────────────────────────────────┘
                           │ publish(event_type, payload)
┌──────────────────────────▼──────────────────────────────────┐
│  EVENT BUS (AppEventBus)                                     │
│  Thread-safe pub/sub — BackgroundPoller fires every 2s      │
└──────────────────────────┬──────────────────────────────────┘
                           │ subscribe(event_type, callback)
┌──────────────────────────▼──────────────────────────────────┐
│  VIEW LAYER (Dear PyGui)                                     │
│  ControlPanel │ AWSPanel │ PipelinePanel │ LogPanel │ PositionsPanel │
└─────────────────────────────────────────────────────────────┘
```

### Event Types

| Event | Published by | Consumed by |
|-------|-------------|-------------|
| `DATA_UPDATED` | BackgroundPoller | AWSPanel, PositionsPanel |
| `CONTROL_ACTION` | ControlPanel (user click) | ControlProxy |
| `PIPELINE_RUN` | PipelinePanel (user click) | PipelinePanel (output console) |
| `LOG_LINE` | LogCapture | LogPanel |
| `AWS_STATUS` | AWSReader | AWSPanel |

---

## 4. File Structure

```
src/
  gui/
    __init__.py
    app.py                  # DPG viewport init, sidebar wiring, manual render loop
    event_bus.py            # AppEventBus — thread-safe publish/subscribe
    poller.py               # BackgroundPoller — 2s interval daemon thread
    models/
      __init__.py
      dynamo_reader.py      # Read positions, sessions, decisions, signals from DynamoDB
      aws_reader.py         # SQS ApproximateNumberOfMessages, ECS task list, CloudWatch metrics
      log_capture.py        # Intercept structlog output → emit LOG_LINE events
      control_proxy.py      # Wrap KillSwitch, CircuitBreaker, Settings mutations
    panels/
      __init__.py
      control.py            # ⚙ Control Panel
      aws.py                # ☁ AWS Panel
      pipeline.py           # ▶ Pipeline Test Panel
      logs.py               # ≡ Log Panel
      positions.py          # 📊 Positions & PnL Panel
```

---

## 5. Panel Specifications

### 5.1 ⚙ Control Panel

**Purpose:** Direct runtime control of the bot.

| Widget | Action | Notes |
|--------|--------|-------|
| Kill Switch button (red) | Calls `KillSwitch.activate()` — requires confirm dialog | **Local-process only.** Sets `_forced=True` on the in-memory instance. Does NOT write to SSM — remote ECS tasks are unaffected. To halt remote tasks, use SSM console directly. |
| Kill Switch status badge | Calls `KillSwitch.is_active()` — green INACTIVE / red ACTIVE | Returns `_forced=True` immediately if activated locally; otherwise polls SSM each cycle |
| Circuit Breaker status | Shows `CircuitBreaker.state` (CLOSED / OPEN / HALF_OPEN) + `_failures / failure_threshold` progress bar | |
| Circuit Breaker reset | Calls `CircuitBreaker.record_success()` — requires confirm dialog | Forces state back to CLOSED |
| Risk Profile selector | 3-way toggle: LIGHT / BALANCED / AGGRESSIVE | Mutates `settings.risk_profile` in-memory. **Ephemeral** — does not persist to `.env` or SSM. Resets on process restart. |
| Dry Run toggle | On/off switch | Mutates `settings.dry_run` in-memory. **Ephemeral.** |
| Martingale enabled toggle | On/off switch | Mutates `settings.martingale_enabled` in-memory. **Ephemeral.** |
| Martingale strategy selector | CLASSIC / ANTI / FIBONACCI / D'ALEMBERT / PAROLI / OSCAR'S GRIND / LABOUCHERE / AUTO | AUTO delegates to `auto_selector.py` — not a strategy class. Sets `settings.martingale_strategy = "AUTO"`. |

### 5.2 ☁ AWS Panel

**Purpose:** Real-time AWS infrastructure status.

| Widget | Data source | Detail |
|--------|-------------|--------|
| SQS Queue Depths (4 queues) | `sqs.get_queue_attributes(AttributeNames=["ApproximateNumberOfMessages"])` | market_candidates, enriched_signals, trade_decisions, execution_results |
| ECS Task Status list | `ecs.list_tasks()` + `ecs.describe_tasks()` | Task name + `lastStatus` field |
| CloudWatch metrics | `cloudwatch.get_metric_statistics()` — most recent value only | DecisionCount, GrokError, OrderFill, DailyPnL displayed as labeled numbers (no charting) |
| Refresh interval | 2 seconds via BackgroundPoller | |

> **Note:** No bar charts. Metric values are displayed as plain labeled numbers to keep implementation simple.

### 5.3 ▶ Pipeline Test Panel

**Purpose:** Run individual pipeline stages for local testing without SQS or ECS.

All async calls run via `asyncio.run()` inside a dedicated background thread (not the DPG main thread). Output is streamed to the panel's output console via `LOG_LINE` events.

| Button | Calls | Test inputs required |
|--------|-------|---------------------|
| Run Ingestion | `asyncio.run(run_ingestion_cycle(publisher, client))` | Uses `PolymarketClient()` directly. `publisher` is a no-op mock that captures results instead of sending to SQS. |
| Run Enrichment | `asyncio.run(EnrichmentService(grok_client, extractor, mock_publisher).process(event))` | `event` is a `MarketCandidateEvent` with hardcoded sample values (see defaults below). `mock_publisher` is a duck-typed object with a `.publish(event)` method that captures results instead of sending to SQS. |
| Run Scoring | `ScoringEngine().compute(market_id, implied_prob_market, implied_prob_grok, agreement_ratio, source_quality, signal_stability, liquidity)` | Panel shows 7 input fields with defaults: `market_id="test-market-001"`, `implied_prob_market=0.55`, `implied_prob_grok=0.65`, `agreement_ratio=0.75`, `source_quality=0.8`, `signal_stability=0.75`, `liquidity=50000.0` |
| Run Risk Gate | `RiskGate().evaluate(profile, current_open_positions, daily_loss_pct, spread, liquidity)` | `profile` loaded from DynamoDB `risk_profile_configs` table using current `settings.risk_profile`. Input fields for: `current_open_positions` (default 0), `daily_loss_pct` (default 0.0), `spread` (default 0.01), `liquidity` (default 50000.0). |
| Run Full Pipeline (dry run) | Chain ingestion → enrichment → scoring → risk gate in sequence | Enforces `settings.dry_run = True` for the duration. Shows decision output. |

### 5.4 ≡ Log Panel

**Purpose:** Real-time structured log viewer.

| Feature | Detail |
|---------|--------|
| Live stream | `LogCapture` injects a custom structlog processor that pushes rendered lines to a `queue.Queue`. The DPG render loop drains the queue each frame. |
| Level filter | Toggle buttons: DEBUG / INFO / WARN / ERROR |
| Text filter | Input field — substring match on full log line |
| Log format | `HH:MM:SS [LEVEL] logger_name key=value ...` |
| Max lines | Rolling buffer of 500 lines |

### 5.5 📊 Positions & PnL Panel

**Purpose:** Monitor open positions, daily P&L, and active Martingale session.

| Widget | Data source |
|--------|-------------|
| Open positions count | DynamoDB `{prefix}-positions` table — filter `state = "OPEN"` |
| Daily PnL (USDC) | CloudWatch `DailyPnL` metric — most recent value |
| Martingale step progress | DynamoDB `{prefix}-martingale_sessions` — active session `step` / `max_steps` |
| Bankroll | User-editable input field (no authoritative source in `settings` or DynamoDB — user enters current bankroll manually) |
| Positions table | Columns: market_id, side, entry_price, size, pnl_unrealized, state, age (now - opened_at) |

---

## 6. Real-time Update Strategy

### Background polling

```
BackgroundPoller (daemon thread, 2s interval)
  ├── DynamoReader.poll() → publish DATA_UPDATED
  ├── AWSReader.poll()    → publish AWS_STATUS
  └── errors are caught, logged, loop continues
```

### DPG thread safety

Dear PyGui is **not thread-safe**. All `dpg.set_value()` / `dpg.configure_item()` calls must happen on the main thread.

Implementation: use a manual render loop in `app.py`:

```python
while dpg.is_dearpygui_running():
    event_bus.drain()   # calls dpg.set_value() for queued updates — MAIN THREAD ONLY
    dpg.render_dearpygui_frame()
```

`event_bus.drain()` processes all pending events from `queue.Queue` and calls the registered DPG callbacks synchronously on the main thread. Background threads only call `event_bus.publish()` which puts items into the queue — never touches DPG directly.

---

## 7. Error Handling

| Scenario | Behavior |
|----------|----------|
| AWS credentials missing / expired | Warning banner at top of AWS panel; other panels unaffected |
| boto3 call fails during poll | Error badge on sidebar icon; error message in panel; polling resumes next cycle |
| Kill switch action | Confirm dialog: "Activate kill switch? This halts trading in this process only." |
| Circuit breaker reset | Confirm dialog before calling `record_success()` |
| Pipeline stage throws exception | Full traceback shown in Pipeline panel output console |
| structlog intercept unavailable | LogPanel shows "log capture unavailable"; app continues |
| DynamoDB table missing | PositionsPanel shows "no data" placeholder |

---

## 8. Mock Mode

Set `POLYMARKET_GUI_MOCK=1` to run the dashboard without real AWS credentials.

| Component | Mock behavior |
|-----------|--------------|
| `DynamoReader` | Returns hardcoded sample positions and martingale sessions |
| `AWSReader` | Returns fake SQS depths (12 / 5 / 3 / 0) and 4 fake ECS tasks |
| `ControlProxy` | Logs actions to console but does not call SSM or mutate live settings |
| Pipeline Test | `run_ingestion_cycle` uses a mock `PolymarketClient` returning 3 fake markets |

---

## 9. Dependencies

Add to `pyproject.toml`:

```toml
[project.optional-dependencies]
gui = [
    "dearpygui>=2.0.0",
]
```

Install with: `uv pip install -e ".[gui]"`

---

## 10. Known Limitations

| Limitation | Detail |
|-----------|--------|
| Kill switch is local-process only | `KillSwitch.activate()` sets an in-memory flag. Does not write to SSM. Remote ECS workers are not halted. |
| Settings mutations are ephemeral | Changes to `settings.dry_run`, `settings.risk_profile`, etc. live only in the current process. Restart resets to `.env` values. |
| Bankroll is manual | No authoritative bankroll source in the system. User must enter it manually. |
| No GUI automated tests | Visual panels are verified manually. |

---

## 11. Out of Scope

- Authentication / access control (local tool, single user)
- Persisting setting changes to `.env` or SSM
- Historical charting
- Mobile / web version
- Deployment to any remote server
